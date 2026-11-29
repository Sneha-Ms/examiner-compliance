"""ADR-014 / REQ-R07: no engine or scoring function can produce the status CLOSED or VALIDATED.

Three layers of proof:
1. The status guard rejects human-only statuses.
2. Static scan: no code in controls/ or scoring/ contains the literal "CLOSED" or "VALIDATED",
   except the one constant that lists them as forbidden.
3. The SQL that the write functions send (captured with a fake Spark session) never sets a
   status on an existing exception, and new exceptions are only ever OPEN.
"""

import ast
import os
from datetime import datetime
from decimal import Decimal

import pytest

from examiner.config import load_config
from examiner.controls import engine, logic
from examiner.scoring import batch
from examiner.scoring.rules import load_scoring_config, score_exception

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "src", "examiner"))
HUMAN_ONLY = {"CLOSED", "VALIDATED"}


@pytest.mark.parametrize("status", ["CLOSED", "VALIDATED", "closed", "REMEDIATED", ""])
def test_status_guard_rejects_non_system_statuses(status):
    with pytest.raises(ValueError):
        logic.system_status(status)


@pytest.mark.parametrize("status", ["OPEN", "UNDER_REVIEW", "ESCALATED"])
def test_status_guard_allows_system_statuses(status):
    assert logic.system_status(status) == status


def _modules():
    for folder in ("controls", "scoring"):
        for name in sorted(os.listdir(os.path.join(SRC, folder))):
            if name.endswith(".py"):
                yield os.path.join(SRC, folder, name)


def test_no_human_only_status_literal_in_engine_or_scoring_code():
    found = []
    for path in _modules():
        tree = ast.parse(open(path, encoding="utf-8").read())
        allowed = set()
        for node in ast.walk(tree):  # the one place that lists them as forbidden
            if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "HUMAN_ONLY_STATUSES" for t in node.targets):
                allowed |= {id(n) for n in ast.walk(node.value)}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and id(node) not in allowed
                    and any(f"'{s}'" in node.value or node.value.strip() == s for s in HUMAN_ONLY)):
                found.append((os.path.basename(path), node.lineno, node.value[:60]))
    assert found == []


def test_new_exceptions_are_open():
    hits = [{"entity_id": "E|A", "subtype": "S", "priority": 1, "source_record_id": "R",
             "business_unit": "BU", "actual_condition": "a", "impact_amount_cad": Decimal("0"),
             "severity": "CRITICAL", "detection_confidence": 1.0}]
    excs = logic.aggregate_hits(hits, {"control_id": "CTL-ACC-001", "control_name": "n"}, "2026-11")
    assert {e["status"] for e in excs} == {"OPEN"}


def test_score_output_has_no_status():
    features = {f: 1 for f in ("severity_num", "impact_amount_cad", "control_criticality_num",
                               "repeat_count_12m", "age_days", "bu_open_exceptions",
                               "evidence_completeness", "days_overdue", "detection_confidence")}
    s = score_exception(features, 0.9, "CRITICAL", load_scoring_config())
    assert not any("status" in k for k in s) and s["human_review_required"] is True


# ---------------------------------------------------------------------------
# The SQL the writers send
# ---------------------------------------------------------------------------
class FakeSpark:
    """Records SQL statements instead of running them."""

    def __init__(self):
        self.statements = []

    def sql(self, statement):
        self.statements.append(statement)
        return self

    def createDataFrame(self, rows, schema):  # noqa: N802 (Spark API name)
        self.rows = rows
        return self

    def createOrReplaceTempView(self, name):  # noqa: N802
        pass


def _update_clauses(statements):
    """The SET part of every 'WHEN MATCHED THEN UPDATE SET ...' clause."""
    out = []
    for s in statements:
        for part in s.split("UPDATE SET")[1:]:
            out.append(part.split("WHEN NOT MATCHED")[0])
    return out


def _exception(status="OPEN"):
    return {"exception_id": "EXC-10025", "exception_key": "k", "control_id": "CTL-ACC-001",
            "entity_id": "EMP-1033|PAYMENTS-HUB", "period": "2026-11", "severity": "CRITICAL",
            "status": status, "owner": "IAM Operations", "created_at": datetime(2026, 12, 1)}


def test_exception_merge_never_updates_status():
    assert "status" not in engine.EXCEPTION_UPDATE_COLUMNS
    spark = FakeSpark()
    engine.merge_exceptions(spark, load_config(), [_exception()])
    clauses = _update_clauses(spark.statements)
    assert clauses and not any("status" in c for c in clauses)


@pytest.mark.parametrize("status", ["CLOSED", "VALIDATED"])
def test_exception_merge_refuses_human_only_status(status):
    with pytest.raises(ValueError):
        engine.merge_exceptions(FakeSpark(), load_config(), [_exception(status)])


def test_score_merge_back_touches_only_risk_columns():
    spark = FakeSpark()
    batch.merge_scores_back(spark, load_config())
    (clause,) = _update_clauses(spark.statements)
    assert "status" not in clause
    assert clause.strip() == "t.risk_score = s.risk_score, t.risk_band = s.risk_band"
