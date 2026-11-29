"""REQ-X01…X06 against the fake Db: fixed SQL, named parameters, found: false, PII masking."""

import pytest

from agent_fakes import FakeDb, demo_tables
from examiner.agent import guardrails as g
from examiner.agent.db import check_read_only
from examiner.agent.tools import ExaminerTools


def test_run_control_test_returns_the_latest_stored_result(tools):
    out = tools.run_control_test("CTL-ACC-001", "2026-11")
    assert out["found"] and out["test_status"] == "FAIL"
    assert (out["population_count"], out["exception_count"], out["exception_rate"]) == (239, 18, 0.0753)
    assert out["threshold"] == 0.01 and out["test_run_id"] == "TR-2026-11-20261201T090000"  # not the old run (99)


def test_run_control_test_is_read_only(tools, db):
    tools.run_control_test("CTL-ACC-001", "2026-11")
    assert all(sql.lstrip().upper().startswith("SELECT") for sql, _ in db.queries)
    assert "does not re-run" in tools.run_control_test.__doc__


def test_get_exception_exc_10025(tools):
    e = tools.get_exception("EXC-10025")
    assert e["found"] and e["control_id"] == "CTL-ACC-001" and e["severity"] == "CRITICAL"
    assert (e["risk_score"], e["risk_band"], e["recommended_priority"]) == (67.6, "High", "P2")
    assert e["linked_issue_id"] == "ISS-301" and e["policy_reference"] == "POL-ACC-002 §3.1–3.4"
    assert e["human_review_required"] in (True, 1)


def test_get_evidence_exc_10025(tools):
    ev = tools.get_evidence("EXC-10025")
    assert [x["evidence_id"] for x in ev["evidence"]] == ["EVD-10025-01", "EVD-10025-02", "EVD-10025-03"]
    assert ev["gap_evidence_ids"] == ["EVD-10025-03"] and ev["evidence_completeness"] == 0.6667
    assert ev["evidence"][0]["lineage_ref"].startswith("silver.silver_employee_access@v4|batch=")


@pytest.mark.parametrize("call", [
    lambda t: t.get_exception("EXC-99999"),
    lambda t: t.get_evidence("EXC-99999"),
    lambda t: t.run_control_test("CTL-ACC-001", "2025-01"),
    lambda t: t.get_remediation_status(issue_id="ISS-999"),
    lambda t: t.get_remediation_status(control_id="CTL-XXX-999"),
])
def test_unknown_ids_return_found_false(tools, call):
    out = call(tools)
    assert out["found"] is False and "message" in out
    assert set(out) <= {"found", "message", "exception_id", "control_id", "period", "issue_id"}


def test_remediation_by_control_and_by_issue(tools):
    by_control = tools.get_remediation_status(control_id="CTL-ACC-001")
    assert [i["issue_id"] for i in by_control["issues"]] == ["ISS-301", "ISS-307", "ISS-314"]
    assert by_control["overdue_issue_ids"] == ["ISS-301"]
    one = tools.get_remediation_status(issue_id="ISS-301")["issues"][0]
    assert one["days_overdue"] == 32 and one["issue_owner"] == "IAM Operations"
    assert [x["exception_id"] for x in one["linked_exceptions"]] == ["EXC-10003", "EXC-10025"]
    with pytest.raises(g.InvalidInput):
        tools.get_remediation_status()
    with pytest.raises(g.InvalidInput):
        tools.get_remediation_status(control_id="CTL-ACC-001", issue_id="ISS-301")


def test_scope_summary_access_2026_11(tools):
    s = tools.get_scope_summary("2026-11", "ACCESS")
    assert s["controls_evaluated"] == ["CTL-ACC-001", "CTL-ACC-002"] == s["controls_failed"]
    assert s["top_exceptions"][0]["exception_id"] == "EXC-10025" and len(s["top_exceptions"]) == 5
    assert [i["issue_id"] for i in s["overdue_issues"]] == ["ISS-301"]
    assert [x["evidence_id"] for x in s["evidence_gaps"]] == ["EVD-10025-03"]   # not the October GAP
    assert s["by_severity"]["CRITICAL"] == 1 and s["high_risk_count"] == 1


def test_scope_summary_business_unit_filter(tools):
    s = tools.get_scope_summary("2026-11", "ACCESS", business_unit="Wealth")
    assert [e["exception_id"] for e in s["top_exceptions"]] == ["EXC-10040"]


def test_search_policy_filters_by_role(tools):
    out = tools.search_policy("STR decision panel and tipping-off", "compliance_analyst")
    assert all(p["doc_id"] != "POL-AML-008" for p in out["passages"])
    inv = tools.search_policy("STR decision panel and tipping-off", "aml_investigator")
    assert inv["passages"][0]["doc_id"] == "POL-AML-008" and inv["backend"] == "tfidf"
    with pytest.raises(ValueError):
        tools.search_policy("anything", "unknown_role")
    with pytest.raises(g.InvalidInput):
        tools.search_policy("x", "compliance_analyst", doc_id="POL-ACC-002' OR 1=1")


@pytest.mark.parametrize("call", [
    lambda t: t.get_exception("EXC-10025' OR '1'='1"),
    lambda t: t.get_evidence("EXC-10025; DROP TABLE x"),
    lambda t: t.run_control_test("CTL-ACC-001", "2026-11 --"),
    lambda t: t.get_scope_summary("2026-11", "ACCESS; DROP"),
    lambda t: t.get_scope_summary("2026-11", "ACCESS", business_unit="x' OR 1=1"),
])
def test_bad_inputs_never_reach_the_db(tools, db, call):
    with pytest.raises(g.InvalidInput):
        call(tools)
    assert db.queries == []


def test_values_are_bound_not_formatted(tools, db):
    tools.get_exception("EXC-10025")
    tools.get_scope_summary("2026-11", "ACCESS", business_unit="Wealth")
    tools.get_remediation_status(issue_id="ISS-301")
    for sql, params in db.queries:
        assert params, sql
        for value in params.values():
            assert str(value) not in sql            # the value travels only as a parameter
        assert all(f":{name}" in sql for name in params)


def test_db_is_read_only(db):
    for sql in ("DELETE FROM gold.x", "UPDATE t SET a = 1", "SELECT 1; DROP TABLE x",
                "SELECT 1 -- comment", "MERGE INTO t USING s ON 1=1"):
        with pytest.raises(PermissionError):
            check_read_only(sql)
        with pytest.raises(PermissionError):
            db.query(sql, {})


def test_pii_is_masked_in_tool_outputs(cfg, agent_cfg, rag, retriever):
    tables = demo_tables()
    cols, rows = tables["gold.gold_compliance_evidence"]
    rows = [dict(r) for r in rows]
    rows[1]["evidence_summary"] = "HR: EMP-1033 terminated; manager mail pat.lee@bank.example"
    tables["gold.gold_compliance_evidence"] = (cols, rows)
    out = ExaminerTools(FakeDb(tables), cfg, agent_cfg, rag, retriever).get_evidence("EXC-10025")
    text = str(out)
    assert "pat.lee@bank.example" not in text and g.EMAIL_MASK in text


def test_no_tool_selects_a_pii_column():
    from examiner.agent import tools as t
    sql = " ".join(v for k, v in vars(t).items() if k.startswith("SQL_"))
    for column in ("employee_name", "customer_name", "email", "date_of_birth"):
        assert column not in sql


def test_every_tool_sql_is_a_single_select():
    from examiner.agent import tools as t
    statements = {k: v for k, v in vars(t).items() if k.startswith("SQL_")}
    assert len(statements) == 11
    for name, sql in statements.items():
        check_read_only(sql)                                   # raises if not one SELECT
        for word in ("INSERT", "UPDATE", "DELETE", "MERGE", "DROP", "ALTER", "TRUNCATE"):
            assert word not in sql.upper().split(), name
