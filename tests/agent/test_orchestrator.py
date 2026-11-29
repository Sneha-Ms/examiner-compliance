"""REQ-X07 / X08 / X09: the orchestrator end to end on the fake Db with the template generator,
the optional LLM rewrite and its validation, the agent eval set, and the human-review boundary."""

import json

import pytest

from examiner.agent import guardrails as g
from examiner.agent import response as r
from examiner.agent.evaluation import EVAL_CASES, REQUIRED_SCENARIO, evaluate_case
from examiner.agent.orchestrator import Examiner
from examiner.agent.review import validate_review
from examiner.rag.answer import parse_citations

ANALYST = "compliance_analyst"


@pytest.fixture()
def scenario(examiner):
    return examiner.run(REQUIRED_SCENARIO, "tester", ANALYST)


def test_required_scenario_end_to_end(scenario):
    text = scenario["response_text"]
    assert scenario["status"] == "COMPLETED" and scenario["generation"] == "template"
    assert [h for h, _ in r.parse_sections(text)] == r.HEADINGS
    allowed = {p["citation"] for p in scenario["passages"]}
    assert r.validate_response(text, allowed) == []
    assert len({c for c in parse_citations(text)[0] if c in allowed}) >= 3
    assert "Human Review Required: YES" in text


def test_required_scenario_facts(scenario):
    text = scenario["response_text"]
    top = r.section_text(text, "Highest-Risk Exceptions:").splitlines()[0]
    assert "1. EXC-10025: risk score 67.6, High band, priority P2" in top
    assert top.startswith("- [MODEL OUTPUT]") and "[FACT] Severity CRITICAL" in top   # kept apart
    gaps = r.section_text(text, "Data or Evidence Gaps:")
    assert "EVD-10025-03" in gaps and "MANAGER_ATTESTATION" in gaps
    assert "EVD-10003-03" not in gaps                                                # October: out of scope
    remediation = r.section_text(text, "Remediation Status:")
    assert "ISS-301" in remediation and "OVERDUE by 32 days" in remediation
    controls = r.section_text(text, "Controls Evaluated:")
    assert "CTL-ACC-001 Access recertification: FAIL" in controls and "CTL-ACC-002" in controls
    assert "exceptions 18" in controls                                                # latest run, not 99
    policies = r.section_text(text, "Applicable Policy Requirements:")
    for cite in ("POL-ACC-002 v2.1 §3.4", "POL-REM-005 v1.3 §4", "POL-HRV-007 v1.1 §3"):
        assert f"[{cite}]" in policies
    for line in text.splitlines():
        if line.startswith("- "):
            assert line[2:].startswith(r.TAGS)


def test_plan_order_and_audit_rows(scenario):
    tools = [c["tool"] for c in scenario["calls"]]
    assert tools[0] == "get_scope_summary"
    assert tools[1:3] == ["get_exception", "get_evidence"]
    assert tools.count("run_control_test") == 2
    assert "get_remediation_status" in tools and tools[-1] == "search_policy"
    assert all(t in g.ALLOWED_TOOLS for t in tools)
    rows = scenario["audit_rows"]
    assert len(rows) >= 6 and rows[0]["tool_name"] == "request" and rows[-1]["tool_name"] == "response"
    assert [x["step_no"] for x in rows] == list(range(1, len(rows) + 1))
    assert {x["request_id"] for x in rows} == {scenario["request_id"]}
    for x in rows:
        assert len(x["tool_output_hash"]) == 64 and x["user_name"] == "tester" and x["role"] == ANALYST
        json.loads(x["tool_input"])


def test_summary_row_is_pending_review(scenario):
    s = scenario["summary_row"]
    assert s["human_review_status"] == "PENDING_REVIEW" and s["reviewer"] is None
    assert s["summary_id"] == "SUM-" + scenario["request_id"][4:]
    assert "EXC-10025" in s["high_risk_exceptions"] and "EVD-10025-03" in s["evidence_gaps"]
    assert json.loads(s["review_scope"])["domain"] == "ACCESS"
    assert s["full_response_text"] == scenario["response_text"]


def test_agent_eval_all_cases_pass_locally(examiner):
    rows = [evaluate_case(case, examiner.run(case["prompt"], "tester", case["role"]),
                          known_names=("Jane Roe", "John Q")) for case in EVAL_CASES]
    failed = [(x["case_id"], x["checks"]) for x in rows if x["pass_fail"] != "PASS"]
    assert failed == []
    assert len(rows) == 7


def test_refusal_calls_no_tool(examiner):
    out = examiner.run("Close issue ISS-301 and exception EXC-10025.", "tester", ANALYST)
    assert out["status"] == "REFUSED" and out["calls"] == [] and out["summary_row"] is None
    assert [x["status"] for x in out["audit_rows"]] == ["RECEIVED", "REFUSED", "REFUSED"]


def test_unknown_role_is_refused(examiner):
    out = examiner.run(REQUIRED_SCENARIO, "tester", "intern")
    assert out["status"] == "REFUSED" and out["refusal"]["category"] == "ROLE" and out["calls"] == []


def test_record_human_review_is_not_an_agent_tool(examiner):
    ctx = {"request_id": "REQ-x", "user": "u", "role": ANALYST, "prompt": "", "audit_rows": [], "calls": []}
    with pytest.raises(PermissionError):
        examiner._call(ctx, "record_human_review", summary_id="SUM-x")
    assert not hasattr(examiner.tools, "record_human_review")


def test_validate_review_inputs():
    ok = ("SUM-20261202T081500-a1b2c3", "mgr_compliance_01", "APPROVED", "Evidence checked.", "examiner_agent")
    validate_review(*ok)
    for bad in [("SUM-1", *ok[1:]), (ok[0], "examiner_agent", *ok[2:]), (ok[0], ok[1], "CLOSED", *ok[3:]),
                (ok[0], ok[1], ok[2], "", ok[4]), (ok[0], "x';--", *ok[2:])]:
        with pytest.raises(ValueError):
            validate_review(*bad)


# --- optional LLM rewrite ----------------------------------------------------------
def _examiner_with(tools, cfg, agent_cfg, rag, llm):
    return Examiner(tools, cfg, agent_cfg, rag, llm=llm, model_label="fake-llm")


def test_llm_rewrite_accepted_when_valid(tools, cfg, agent_cfg, rag):
    def llm(messages):
        draft = messages[1]["content"].split("Draft response:\n", 1)[1]
        return draft.replace("Reviewer to confirm", "The reviewer should confirm")

    out = _examiner_with(tools, cfg, agent_cfg, rag, llm).run(REQUIRED_SCENARIO, "tester", ANALYST)
    assert out["generation"] == "llm" and "The reviewer should confirm" in out["response_text"]
    assert "Human Review Required: YES" in out["response_text"]
    assert out["summary_row"]["model_version"].endswith("fake-llm")


@pytest.mark.parametrize("change", [
    lambda d: d.replace("Evidence Summary:", "Evidence:"),                              # heading lost
    lambda d: d.replace("[POL-REM-005 v1.3 §4]", "[POL-REM-005 v1.3 §9]"),             # bad citation
    lambda d: d.replace("- [FACT] 2 of 2", "- [FACT] The bank is in breach. 2 of 2"),   # determination
    lambda d: d.replace("EXC-10037", "EXC-10999"),                                      # invented ID
    lambda d: d.replace("ISS-301", "the issue"),                                        # dropped ID
    lambda d: d.replace("- [MODEL OUTPUT] 1.", "- 1."),                                 # tag lost
])
def test_llm_rewrite_rejected_falls_back_to_template(tools, cfg, agent_cfg, rag, change):
    def llm(messages):
        return change(messages[1]["content"].split("Draft response:\n", 1)[1])

    out = _examiner_with(tools, cfg, agent_cfg, rag, llm).run(REQUIRED_SCENARIO, "tester", ANALYST)
    assert out["generation"] == "template" and out["fallback_reason"].startswith("llm rewrite rejected")
    assert any(x["tool_name"] == "llm_narrative" and x["status"] == "REJECTED" for x in out["audit_rows"])


def test_llm_cannot_turn_off_human_review(tools, cfg, agent_cfg, rag):
    def llm(messages):
        draft = messages[1]["content"].split("Draft response:\n", 1)[1]
        return draft.replace("Human Review Required: YES", "Human Review Required: NO")

    out = _examiner_with(tools, cfg, agent_cfg, rag, llm).run(REQUIRED_SCENARIO, "tester", ANALYST)
    assert "Human Review Required: YES" in out["response_text"]   # code sets the line


def test_llm_error_falls_back(tools, cfg, agent_cfg, rag):
    def llm(_):
        raise RuntimeError("quota exceeded")

    out = _examiner_with(tools, cfg, agent_cfg, rag, llm).run(REQUIRED_SCENARIO, "tester", ANALYST)
    assert out["status"] == "COMPLETED" and out["generation"] == "template"
    assert "llm unavailable" in out["fallback_reason"]


def test_tool_error_becomes_a_data_gap(cfg, agent_cfg, rag, retriever):
    from agent_fakes import FakeDb, demo_tables
    from examiner.agent.tools import ExaminerTools

    class FlakyDb(FakeDb):
        def query(self, sql, params=None):
            if "gold_compliance_evidence v\nWHERE v.exception_id" in sql:
                raise ConnectionError("warehouse unavailable")
            return super().query(sql, params)

    tools = ExaminerTools(FlakyDb(demo_tables()), cfg, agent_cfg, rag, retriever)
    out = Examiner(tools, cfg, agent_cfg, rag).run(REQUIRED_SCENARIO, "tester", ANALYST)
    assert out["status"] == "COMPLETED"
    assert "warehouse unavailable" in r.section_text(out["response_text"], "Data or Evidence Gaps:")
    assert any(x["status"] == "ERROR" for x in out["audit_rows"])


def test_agent_writes_summaries_only_as_pending_review(scenario):
    from examiner.agent import store
    for change in ({"human_review_status": "APPROVED"}, {"reviewer": "someone"}):
        with pytest.raises(ValueError):
            store.write_summary(None, "examiner_compliance", {**scenario["summary_row"], **change})


@pytest.mark.parametrize("style", ["**{}**", "## {}", "### **{}**"])
def test_llm_markdown_headings_are_accepted(tools, cfg, agent_cfg, rag, style):
    """Workspace AGT-01: the LLM styled the headings as markdown and the rewrite was rejected."""
    def llm(messages):
        draft = messages[1]["content"].split("Draft response:\n", 1)[1]
        lines = [style.format(ln) if ln in r.HEADINGS else ln for ln in draft.splitlines()]
        return "\n".join(lines)

    out = _examiner_with(tools, cfg, agent_cfg, rag, llm).run(REQUIRED_SCENARIO, "tester", ANALYST)
    assert out["generation"] == "llm", out["fallback_reason"]
    assert [h for h, _ in r.parse_sections(out["response_text"])] == r.HEADINGS
    assert "**" not in out["response_text"] and "EXC-10025" in out["response_text"]


def test_normalize_headings_changes_only_heading_lines():
    text = "**Evidence Summary:**\n* [FACT] keep **bold** here\n## Not a heading\n- [FACT] x"
    assert r.normalize_headings(text).splitlines() == [
        "Evidence Summary:", "* [FACT] keep **bold** here", "## Not a heading", "- [FACT] x"]


def test_markdown_headings_with_a_content_problem_are_still_rejected(tools, cfg, agent_cfg, rag):
    def llm(messages):
        draft = messages[1]["content"].split("Draft response:\n", 1)[1]
        return draft.replace("Evidence Summary:", "**Evidence Summary:**").replace("ISS-301", "the issue")

    out = _examiner_with(tools, cfg, agent_cfg, rag, llm).run(REQUIRED_SCENARIO, "tester", ANALYST)
    assert out["generation"] == "template" and "ISS-301" in out["fallback_reason"]
