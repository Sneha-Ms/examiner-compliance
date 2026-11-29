"""Test doubles for the agent: a fake Db (SQLite in memory) and demo rows.

FakeDb runs the SAME fixed SQL as SparkDb. It only rewrites the 3-part table names
(examiner_compliance.gold.x -> gold__x), because SQLite has no catalogs. So the tests check
the real SQL text, the named parameters and the read-only rule.

The demo rows mirror the workspace numbers of 04 and 05 for the ACCESS domain, 2026-11
(EXC-10025: CTL-ACC-001, EMP-1033|PAYMENTS-HUB, CRITICAL, risk 67.6 High P2, ISS-301 overdue 32 days,
EVD-10025-03 GAP). Only a few of the 21 ACCESS exceptions are included.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime
from decimal import Decimal

from examiner.agent.db import Db, check_read_only
from examiner.controls.engine import EVIDENCE_DDL, EXCEPTIONS_DDL, TEST_RESULTS_DDL
from examiner.datagen.common import ddl_columns
from examiner.datagen.grc import CATALOGUE_COLUMNS, ISSUE_FIELDS, control_catalogue, compliance_issues
from examiner.scoring.batch import SCORES_DDL

TABLE_NAME_RE = re.compile(
    r"\b[a-z_]+\.(bronze|silver|gold|ml|serving|monitoring|reference|features|controls)\.([a-z_]+)\b")


def _to_sqlite(value):
    if isinstance(value, (list, dict)):
        return json.dumps(value)
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def _from_sqlite(value):
    if isinstance(value, str) and value[:1] in "[{":
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


class FakeDb(Db):
    def __init__(self, tables: dict[str, tuple[list[str], list[dict]]]):
        self.conn = sqlite3.connect(":memory:")
        self.queries: list[tuple[str, dict]] = []
        for name, (columns, rows) in tables.items():
            sqlite_name = name.replace(".", "__")
            self.conn.execute(f"CREATE TABLE {sqlite_name} ({', '.join(columns)})")
            for row in rows:
                self.conn.execute(
                    f"INSERT INTO {sqlite_name} VALUES ({', '.join('?' for _ in columns)})",
                    [_to_sqlite(row.get(c)) for c in columns])

    def query(self, sql, params=None):
        check_read_only(sql)
        self.queries.append((sql, dict(params or {})))
        cursor = self.conn.execute(TABLE_NAME_RE.sub(r"\1__\2", sql), params or {})
        columns = [d[0] for d in cursor.description]
        return [{c: _from_sqlite(v) for c, v in zip(columns, row)} for row in cursor.fetchall()]


# ----------------------------------------------------------------------------
# Demo rows
# ----------------------------------------------------------------------------
AS_OF = date(2026, 12, 2)
RUN_NOV = "TR-2026-11-20261201T090000"
RUN_NOV_OLD = "TR-2026-11-20261201T080000"
RUN_OCT = "TR-2026-10-20261201T085900"
EXECUTED = datetime(2026, 12, 1, 9, 0, 0)


def _test(run, control_id, name, domain, period, pop, exc, threshold, status, latest=True, at=EXECUTED):
    return {"test_run_id": run, "control_id": control_id, "control_name": name, "control_domain": domain,
            "period": period, "population_count": pop, "exception_count": exc,
            "exception_rate": round(exc / pop, 4) if pop else None, "threshold": Decimal(threshold),
            "test_status": status, "executed_at": at, "is_latest": latest, "engine_version": "1.0.0",
            "rule_version": "1.0.0", "run_parameters": "{}"}


TEST_RESULTS = [
    _test(RUN_NOV, "CTL-ACC-001", "Access recertification", "ACCESS", "2026-11", 239, 18, "0.0100", "FAIL"),
    _test(RUN_NOV, "CTL-ACC-002", "Segregation of duties", "ACCESS", "2026-11", 239, 3, "0.0000", "FAIL"),
    _test(RUN_NOV, "CTL-TXN-001", "Large transaction approval", "AML", "2026-11", 1578, 15, "0.0010", "FAIL"),
    # An older run of the same period: is_latest = FALSE, must never be returned.
    _test(RUN_NOV_OLD, "CTL-ACC-001", "Access recertification", "ACCESS", "2026-11", 239, 99, "0.0100",
          "FAIL", latest=False, at=datetime(2026, 12, 1, 8, 0, 0)),
    _test(RUN_OCT, "CTL-ACC-001", "Access recertification", "ACCESS", "2026-10", 239, 13, "0.0100", "FAIL"),
]


def _exc(exc_id, control_id, subtype, entity, bu, period, severity, risk, band, issue=None,
         repeat=0, completeness=1.0, domain="ACCESS", owner="IAM Operations"):
    return {"exception_id": exc_id, "exception_key": f"key-{exc_id}", "test_run_id": RUN_NOV,
            "control_id": control_id, "control_domain": domain, "exception_subtype": subtype,
            "entity_id": entity, "entity_type": "EMPLOYEE_APPLICATION", "business_unit": bu,
            "period": period, "exception_description": f"{control_id} ({subtype}): {entity}",
            "severity": severity, "risk_score": risk, "risk_band": band,
            "evidence_ref": f"EVD-{exc_id[4:]}-01", "owner": owner, "status": "OPEN",
            "linked_issue_id": issue, "impact_amount_cad": Decimal("0.00"), "detection_confidence": 1.0,
            "evidence_completeness": completeness, "created_at": EXECUTED, "last_seen_run_id": RUN_NOV,
            "repeat_count_12m": repeat}


EXCEPTIONS = [
    _exc("EXC-10025", "CTL-ACC-001", "TERMINATED_WITH_ACCESS", "EMP-1033|PAYMENTS-HUB", "Treasury Ops",
         "2026-11", "CRITICAL", 67.6, "High", issue="ISS-301", repeat=1, completeness=0.6667),
    _exc("EXC-10037", "CTL-ACC-001", "PRIVILEGED_REVIEW_OVERDUE", "EMP-1071|CORE-BANKING", "Technology",
         "2026-11", "HIGH", 41.62, "Medium"),
    _exc("EXC-10031", "CTL-ACC-002", "SOD_CONFLICT", "EMP-2210|PAYMENTS-HUB", "Treasury Ops",
         "2026-11", "HIGH", 40.1, "Medium", issue="ISS-302"),
    _exc("EXC-10032", "CTL-ACC-002", "SOD_CONFLICT", "EMP-1052|GL-LEDGER", "Treasury Ops",
         "2026-11", "HIGH", 33.2, "Low"),
    _exc("EXC-10040", "CTL-ACC-001", "UNAUTHORIZED_ROLE", "EMP-1090|CRM", "Wealth",
         "2026-11", "HIGH", 36.5, "Low", issue="ISS-314"),
    _exc("EXC-10045", "CTL-ACC-001", "STANDARD_REVIEW_OVERDUE", "EMP-1101|CRM", "Retail Banking",
         "2026-11", "MEDIUM", 22.4, "Low"),
    _exc("EXC-10046", "CTL-ACC-001", "STANDARD_REVIEW_OVERDUE", "EMP-1102|CRM", "Retail Banking",
         "2026-11", "MEDIUM", 21.9, "Low"),
    # October repeat of EMP-1033 (also linked to ISS-301) and one AML exception: out of scope.
    _exc("EXC-10003", "CTL-ACC-001", "TERMINATED_WITH_ACCESS", "EMP-1033|PAYMENTS-HUB", "Treasury Ops",
         "2026-10", "CRITICAL", 61.0, "High", issue="ISS-301", completeness=0.6667),
    _exc("EXC-10017", "CTL-TXN-001", "MISSING_APPROVAL", "TXN-50012", "Treasury Ops", "2026-11",
         "HIGH", 55.0, "Medium", issue="ISS-320", domain="AML", owner="Payments Operations"),
]


def _scores():
    out = []
    for e in EXCEPTIONS:
        priority = {"Critical": "P1", "High": "P2", "Medium": "P3", "Low": "P4"}[e["risk_band"]]
        out.append({"exception_id": e["exception_id"], "period": e["period"], "control_id": e["control_id"],
                    "control_domain": e["control_domain"], "severity": e["severity"],
                    "rule_score": 63.67 if e["exception_id"] == "EXC-10025" else e["risk_score"] - 2,
                    "ml_probability": 0.735 if e["exception_id"] == "EXC-10025" else 0.4,
                    "risk_score": e["risk_score"], "risk_band": e["risk_band"],
                    "top_risk_factors": ["severity: 20.0", "overdue_remediation: 15.0", "control_criticality: 10.0"],
                    "recommended_priority": priority, "model_or_rule_version": "rules-1.0.0 + model-v1",
                    "scoring_timestamp": EXECUTED, "human_review_required": True})
    return out


def _ev(evd, exc_id, item, etype, table, record, summary, expected, actual, completeness, period="2026-11",
        control_id="CTL-ACC-001"):
    return {"evidence_id": evd, "exception_id": exc_id, "control_id": control_id, "period": period,
            "evidence_type": etype, "evidence_item": item, "source_table": table, "source_record_id": record,
            "control_logic_applied": "WITH population AS (SELECT ...) SELECT ...",
            "expected_condition": expected, "actual_condition": actual, "variance": None,
            "relevant_timestamps": {"termination_date": "2026-10-15"}, "related_records": [],
            "policy_reference": "POL-ACC-002 §3.1–3.4", "evidence_summary": summary,
            "evidence_timestamp": EXECUTED,
            "lineage_ref": ("silver.silver_employee_access@v4|batch=IAM-20261130-01|hash="
                            "0a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0c1d2e3f4a5b6c7d8e9f0a1b"),
            "evidence_completeness": completeness, "review_status": "PENDING_REVIEW"}


LEAVER = "A leaver has no active access 1 business day after the termination date."
EVIDENCE = [
    _ev("EVD-10025-01", "EXC-10025", "ACCESS_RECORD", "SOURCE_RECORD", "silver.silver_employee_access",
        "ACR-88267", "ADMIN on PAYMENTS-HUB still ACTIVE", LEAVER,
        "termination_date = 2026-10-15; ADMIN on PAYMENTS-HUB still ACTIVE", 0.6667),
    _ev("EVD-10025-02", "EXC-10025", "HR_RECORD", "RELATED_RECORD", "silver.silver_employee_access",
        "EMP-1033", "HR: EMP-1033 terminated on 2026-10-15", LEAVER, "HR termination 2026-10-15", 0.6667),
    _ev("EVD-10025-03", "EXC-10025", "MANAGER_ATTESTATION", "GAP", "reference.manager_attestations", None,
        "GAP: no manager attestation for EMP-1033 on PAYMENTS-HUB", "A manager attestation exists for the access.",
        "No attestation record found", 0.6667),
    _ev("EVD-10031-01", "EXC-10031", "ACCESS_RECORD", "SOURCE_RECORD", "silver.silver_employee_access",
        "ACR-88269", "PAYMENT_INITIATE on PAYMENTS-HUB", "No conflicting roles", "PAYMENT_INITIATE + PAYMENT_APPROVE",
        1.0, control_id="CTL-ACC-002"),
    _ev("EVD-10003-03", "EXC-10003", "MANAGER_ATTESTATION", "GAP", "reference.manager_attestations", None,
        "GAP: no manager attestation", "A manager attestation exists for the access.", "No attestation record found",
        0.6667, period="2026-10"),
]


def _issues():
    rows = []
    for issue in compliance_issues():
        status = issue["issue_status"].upper().replace(" ", "_")
        validation = issue["validation_status"].upper().replace(" ", "_")
        overdue = AS_OF > issue["target_remediation_date"] and status not in ("VALIDATED", "CLOSED")
        rows.append({**issue, "issue_status": status, "validation_status": validation,
                     "is_overdue": overdue,
                     "days_overdue": (AS_OF - issue["target_remediation_date"]).days if overdue else 0})
    return rows


def demo_tables() -> dict:
    catalogue = [{**c, "threshold": Decimal(c["threshold"]), "is_active": c["active_flag"] == "Y"}
                 for c in control_catalogue()]
    return {
        "gold.gold_control_test_results": (ddl_columns(TEST_RESULTS_DDL), TEST_RESULTS),
        "gold.gold_compliance_exceptions": (ddl_columns(EXCEPTIONS_DDL), EXCEPTIONS),
        "gold.gold_compliance_evidence": (ddl_columns(EVIDENCE_DDL), EVIDENCE),
        "ml.exception_risk_scores": (ddl_columns(SCORES_DDL), _scores()),
        "silver.silver_control_catalogue": (CATALOGUE_COLUMNS + ["is_active"], catalogue),
        "silver.silver_compliance_issues": (ISSUE_FIELDS + ["exception_id", "is_overdue", "days_overdue"], _issues()),
    }
