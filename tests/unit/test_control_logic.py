"""Pure control logic (src/examiner/controls/logic.py): aggregation, status, IDs, links, evidence."""

import hashlib
from datetime import datetime
from decimal import Decimal

import pytest

from examiner.controls import logic
from examiner.controls.rules import load_rules

CONTROL = {"control_id": "CTL-ACC-001", "control_name": "Access recertification"}


def hit(entity, subtype, priority, record, impact="0", severity="HIGH", confidence=1.0, **extra):
    return {"entity_id": entity, "subtype": subtype, "priority": priority, "source_record_id": record,
            "business_unit": "Treasury Ops", "actual_condition": f"{subtype} on {record}",
            "variance": "v", "impact_amount_cad": Decimal(impact), "severity": severity,
            "detection_confidence": confidence, "expected_condition": f"expected {subtype}",
            "source_table": "silver.silver_employee_access", "control_logic": f"SQL {subtype}",
            "relevant_timestamps": {}, "bronze_batch_id": "IAM-20261130-01",
            "bronze_record_hash": f"hash-{record}", **extra}


# ---------------------------------------------------------------------------
# Test status
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("population, exceptions, threshold, expected", [
    (239, 18, "0.0100", "FAIL"),
    (1000, 10, "0.0100", "PASS"),     # rate = threshold -> PASS (FAIL only if rate > threshold)
    (1000, 11, "0.0100", "FAIL"),
    (23, 0, "0.0000", "PASS"),
    (239, 1, "0.0000", "FAIL"),
    (0, 0, "0.0100", "NO_POPULATION"),
])
def test_evaluate_test(population, exceptions, threshold, expected):
    rate, status = logic.evaluate_test(population, exceptions, Decimal(threshold))
    assert status == expected
    assert rate == (None if population == 0 else exceptions / population)


# ---------------------------------------------------------------------------
# Aggregation of sub-rules
# ---------------------------------------------------------------------------
def test_entity_failing_several_sub_rules_becomes_one_exception():
    hits = [
        hit("EMP-1|CRM", "UNAUTHORIZED_ROLE", 4, "ACR-2", impact="50", severity="HIGH"),
        hit("EMP-1|CRM", "PRIVILEGED_REVIEW_OVERDUE", 2, "ACR-1", impact="100", severity="HIGH"),
        hit("EMP-1|CRM", "TERMINATED_WITH_ACCESS", 1, "ACR-1", impact="100", severity="CRITICAL"),
        hit("EMP-2|CRM", "PRIVILEGED_REVIEW_OVERDUE", 2, "ACR-9", confidence=0.8),
    ]
    excs = logic.aggregate_hits(hits, CONTROL, "2026-11")
    assert [e["entity_id"] for e in excs] == ["EMP-1|CRM", "EMP-2|CRM"]  # exception_count = 2 entities
    e = excs[0]
    assert e["exception_subtype"] == "TERMINATED_WITH_ACCESS,PRIVILEGED_REVIEW_OVERDUE,UNAUTHORIZED_ROLE"
    assert e["primary_subtype"] == "TERMINATED_WITH_ACCESS"
    assert e["severity"] == "CRITICAL"                     # highest severity of the sub-rules
    assert e["impact_amount_cad"] == Decimal("150")        # ACR-1 counted once (100) + ACR-2 (50)
    assert e["status"] == "OPEN"
    assert e["exception_key"] == logic.exception_key("CTL-ACC-001", "EMP-1|CRM", "2026-11")
    assert excs[1]["detection_confidence"] == 0.8


def test_aggregation_does_not_depend_on_hit_order():
    hits = [hit("E|A", "B_RULE", 2, "R1"), hit("E|A", "A_RULE", 1, "R2"), hit("E|A", "C_RULE", 3, "R1")]
    first = logic.aggregate_hits(hits, CONTROL, "2026-11")
    second = logic.aggregate_hits(list(reversed(hits)), CONTROL, "2026-11")
    assert first == second and first[0]["exception_subtype"] == "A_RULE,B_RULE,C_RULE"


def test_detection_confidence_is_the_highest_sub_rule_confidence():
    hits = [hit("CUST-1", "STRUCTURING", 1, "T1", confidence=0.8),
            hit("CUST-1", "HIGH_RISK_GEOGRAPHY", 2, "T2", confidence=0.9)]
    assert logic.aggregate_hits(hits, CONTROL, "2026-11")[0]["detection_confidence"] == 0.9


def test_exception_key_is_sha256_of_the_three_parts():
    expected = hashlib.sha256(b"CTL-ACC-001||EMP-1033|PAYMENTS-HUB||2026-11").hexdigest()
    assert logic.exception_key("CTL-ACC-001", "EMP-1033|PAYMENTS-HUB", "2026-11") == expected
    assert logic.exception_key("CTL-ACC-001", "EMP-1033|PAYMENTS-HUB", "2026-10") != expected


# ---------------------------------------------------------------------------
# Exception IDs (ADR-005)
# ---------------------------------------------------------------------------
PINNED = {("CTL-ACC-001", "EMP-1033|PAYMENTS-HUB", "2026-11"): "EXC-10025",
          ("CTL-ACC-002", "EMP-2210|PAYMENTS-HUB", "2026-11"): "EXC-10031"}


def exc(control_id, entity_id, period):
    return {"control_id": control_id, "entity_id": entity_id, "period": period,
            "exception_key": logic.exception_key(control_id, entity_id, period)}


def test_first_ids_start_at_10001_in_a_fixed_order():
    new = [exc("CTL-TXN-001", "TXN-2", "2026-11"), exc("CTL-ACC-001", "EMP-9|CRM", "2026-11"),
           exc("CTL-TXN-001", "TXN-1", "2026-11"), exc("CTL-ACC-001", "EMP-9|CRM", "2026-10")]
    ids = logic.assign_exception_ids(new, [], PINNED)
    order = [ids[e["exception_key"]] for e in [new[3], new[1], new[2], new[0]]]  # period, control, entity
    assert order == ["EXC-10001", "EXC-10002", "EXC-10003", "EXC-10004"]
    assert ids == logic.assign_exception_ids(list(reversed(new)), [], PINNED)  # input order does not matter


def test_pinned_keys_get_their_reserved_ids():
    new = [exc("CTL-ACC-001", "EMP-1033|PAYMENTS-HUB", "2026-11"), exc("CTL-ACC-001", "EMP-1001|CRM", "2026-11")]
    ids = logic.assign_exception_ids(new, ["EXC-10001", "EXC-10016"], PINNED)
    assert ids[new[0]["exception_key"]] == "EXC-10025"
    assert ids[new[1]["exception_key"]] == "EXC-10017"  # max existing + 1


def test_new_ids_skip_pinned_values():
    existing = [f"EXC-{n}" for n in range(10001, 10024)]  # up to EXC-10023
    new = [exc("CTL-TXN-001", f"TXN-{n}", "2026-11") for n in range(10)]
    ids = sorted(logic.assign_exception_ids(new, existing, PINNED).values())
    assert "EXC-10025" not in ids and "EXC-10031" not in ids
    assert ids[:3] == ["EXC-10024", "EXC-10026", "EXC-10027"]
    assert len(set(ids) | set(existing)) == len(ids) + len(existing)  # no reuse


def test_rerun_keeps_ids():
    """The engine only asks for IDs of keys not yet in the table; the MERGE keeps the rest."""
    first = [exc("CTL-ACC-001", "EMP-1033|PAYMENTS-HUB", "2026-11"), exc("CTL-TXN-001", "TXN-1", "2026-11")]
    table = logic.assign_exception_ids(first, [], PINNED)
    rerun_new = [e for e in first if e["exception_key"] not in table]
    assert logic.assign_exception_ids(rerun_new, list(table.values()), PINNED) == {}
    # A later run with one more exception: old IDs untouched, the new one gets max + 1.
    extra = exc("CTL-TXN-001", "TXN-2", "2026-11")
    more = logic.assign_exception_ids([extra], list(table.values()), PINNED)
    assert more == {extra["exception_key"]: "EXC-10026"}  # max is EXC-10025 (pinned, in the table)


def test_bad_existing_id_is_rejected():
    with pytest.raises(ValueError):
        logic.assign_exception_ids([], ["EXC-1"], {})


# ---------------------------------------------------------------------------
# Issue links and repeats
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def control_rules():
    return load_rules()


def test_issue_link_follows_sub_rule_priority(control_rules):
    links = control_rules["controls"]["CTL-ACC-001"]["issue_links"]
    assert logic.link_issue(["TERMINATED_WITH_ACCESS"], "EMP-1033|PAYMENTS-HUB", links) == "ISS-301"
    assert logic.link_issue(["PRIVILEGED_REVIEW_OVERDUE"], "EMP-1|CRM", links) is None
    assert logic.link_issue(["PRIVILEGED_REVIEW_OVERDUE", "UNAUTHORIZED_ROLE"], "EMP-1|CRM", links) == "ISS-314"
    assert logic.link_issue(["TERMINATED_WITH_ACCESS", "UNAUTHORIZED_ROLE"], "EMP-1|CRM", links) == "ISS-301"


def test_issue_link_entity_pattern(control_rules):
    links = control_rules["controls"]["CTL-ACC-002"]["issue_links"]
    assert logic.link_issue(["SOD_CONFLICT"], "EMP-2210|PAYMENTS-HUB", links) == "ISS-302"
    assert logic.link_issue(["SOD_CONFLICT"], "EMP-1088|CORE-BANKING", links) == "ISS-310"
    assert logic.link_issue(["SOD_CONFLICT"], "EMP-1052|GL-LEDGER", links) is None


def test_repeat_count_counts_earlier_periods_in_12_months():
    history = {("CTL-ACC-001", "EMP-1033|PAYMENTS-HUB", "2026-10"),
               ("CTL-ACC-001", "EMP-1033|PAYMENTS-HUB", "2025-12"),
               ("CTL-ACC-001", "EMP-1033|PAYMENTS-HUB", "2025-10"),   # older than 12 months
               ("CTL-ACC-001", "EMP-1033|PAYMENTS-HUB", "2026-11"),   # same period: not a repeat
               ("CTL-ACC-002", "EMP-1033|PAYMENTS-HUB", "2026-10")}   # other control
    assert logic.repeat_count("CTL-ACC-001", "EMP-1033|PAYMENTS-HUB", "2026-11", history) == 2
    assert logic.repeat_count("CTL-ACC-001", "EMP-1001|CRM", "2026-11", history) == 0


def test_months_back():
    assert logic.months_back("2026-11", 1) == "2026-10"
    assert logic.months_back("2026-01", 1) == "2025-12"
    assert logic.months_back("2026-11", 12) == "2025-11"


# ---------------------------------------------------------------------------
# Evidence (PS-09: EMP-1033 has no manager attestation)
# ---------------------------------------------------------------------------
def test_evidence_for_exc_10025_has_a_gap_and_67_percent(control_rules):
    items = control_rules["controls"]["CTL-ACC-001"]["evidence_items"]
    exception = {"exception_id": "EXC-10025", "control_id": "CTL-ACC-001",
                 "entity_id": "EMP-1033|PAYMENTS-HUB", "period": "2026-11"}
    hits = [hit("EMP-1033|PAYMENTS-HUB", "TERMINATED_WITH_ACCESS", 1, "ACR-88267")]
    hr = {"source_table": "silver.silver_employee_access", "record_id": "EMP-1033:HR",
          "summary": "HR: EMP-1033 terminated on 2026-10-15", "record_timestamp": "2026-10-15",
          "bronze_batch_id": "IAM-20261130-01", "bronze_record_hash": "abc"}
    related = {"HR_RECORD": [hr, dict(hr, bronze_record_hash="abd")], "MANAGER_ATTESTATION": []}
    versions = {"silver.silver_employee_access": 4, "reference.manager_attestations": 0}
    logic_sql = {"HR_RECORD": "SQL HR", "MANAGER_ATTESTATION": "SQL ATT"}

    rows = logic.build_evidence(exception, hits, items, related, versions, logic_sql,
                                "POL-ACC-002 §3.1–3.4", datetime(2026, 12, 1))
    assert [(r["evidence_id"], r["evidence_type"], r["evidence_item"]) for r in rows] == [
        ("EVD-10025-01", "SOURCE_RECORD", "ACCESS_RECORD"),
        ("EVD-10025-02", "RELATED_RECORD", "HR_RECORD"),   # 2 HR rows for 1 record -> 1 evidence row
        ("EVD-10025-03", "GAP", "MANAGER_ATTESTATION"),
    ]
    assert {r["evidence_completeness"] for r in rows} == {0.6667}
    src, gap = rows[0], rows[2]
    assert src["lineage_ref"] == "silver.silver_employee_access@v4|batch=IAM-20261130-01|hash=hash-ACR-88267"
    assert src["control_logic_applied"].startswith("-- sub-rule TERMINATED_WITH_ACCESS")
    assert src["related_records"] == ["silver.silver_employee_access:EMP-1033:HR"]
    assert gap["source_record_id"] is None and gap["actual_condition"] == "Not found"
    assert gap["lineage_ref"] == "reference.manager_attestations@v0|batch=n/a|hash=n/a"
    assert all(r["review_status"] == "PENDING_REVIEW" and r["policy_reference"] for r in rows)


def test_evidence_complete_when_every_item_is_found(control_rules):
    items = control_rules["controls"]["CTL-ACC-002"]["evidence_items"]
    exception = {"exception_id": "EXC-10031", "control_id": "CTL-ACC-002",
                 "entity_id": "EMP-2210|PAYMENTS-HUB", "period": "2026-11"}
    hits = [hit("EMP-2210|PAYMENTS-HUB", "SOD_CONFLICT", 1, "ACR-88270"),
            hit("EMP-2210|PAYMENTS-HUB", "SOD_CONFLICT", 1, "ACR-88269")]
    att = {"source_table": "reference.manager_attestations", "record_id": "EMP-2210|PAYMENTS-HUB|EMP-1052",
           "summary": "Manager EMP-1052 attested", "record_timestamp": "2026-10-20",
           "bronze_batch_id": None, "bronze_record_hash": None}
    rows = logic.build_evidence(exception, hits, items, {"MANAGER_ATTESTATION": [att]},
                                {"silver.silver_employee_access": 1, "reference.manager_attestations": 0},
                                {"MANAGER_ATTESTATION": "SQL"}, "POL-ACC-002 §4.1", datetime(2026, 12, 1))
    assert [(r["evidence_id"], r["source_record_id"]) for r in rows] == [
        ("EVD-10031-01", "ACR-88269"), ("EVD-10031-02", "ACR-88270"),
        ("EVD-10031-03", "EMP-2210|PAYMENTS-HUB|EMP-1052")]
    assert rows[0]["evidence_completeness"] == 1.0
    assert not any(r["evidence_type"] == "GAP" for r in rows)
