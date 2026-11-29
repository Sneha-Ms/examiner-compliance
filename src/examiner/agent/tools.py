"""The six read-only Examiner tools (REQ-X01…X06) — ADR-025, ADR-026.

Rules for every tool:
- Inputs are validated first (strict regex, domain list, business-unit list). A bad input
  raises guardrails.InvalidInput; nothing is queried.
- Each tool runs FIXED SELECT statements (below). User values are bound as named parameters
  (:exception_id, ...), never formatted into the SQL text. Only the catalog name (from config)
  and the fixed LIMIT are part of the text.
- Unknown IDs return {"found": false, ...}. A tool never invents data.
- Outputs are JSON-friendly (dates as ISO strings, decimals as floats) and PII-masked.
- No tool writes anything. run_control_test returns the STORED latest result: it does not
  re-run the control (ADR-026).
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal

from ..rag import allowed_classifications
from ..rag.answer import citation_for, min_score_for
from ..rag.chunker import body_text
from . import guardrails as g

# ----------------------------------------------------------------------------
# Fixed SQL. {gold} {silver} {ml} = "<catalog>.<schema>" from config. {bu_filter} is either
# "" or a fixed clause with the :business_unit marker. {top_n} is an int from agent.yml.
# ----------------------------------------------------------------------------
SQL_RUN_CONTROL_TEST = """
SELECT r.test_run_id, r.control_id, r.control_name, r.control_domain, r.period,
       r.population_count, r.exception_count, r.exception_rate, r.threshold, r.test_status,
       r.executed_at, r.rule_version
FROM {gold}.gold_control_test_results r
WHERE r.control_id = :control_id AND r.period = :period AND r.is_latest = TRUE
ORDER BY r.executed_at DESC
LIMIT 1"""

SQL_GET_EXCEPTION = """
SELECT e.exception_id, e.control_id, c.control_name, e.control_domain, e.exception_subtype,
       e.entity_id, e.entity_type, e.business_unit, e.period, e.exception_description,
       e.severity, e.status, e.owner, e.linked_issue_id, e.impact_amount_cad,
       e.detection_confidence, e.evidence_completeness, e.evidence_ref, e.repeat_count_12m,
       e.created_at, c.policy_reference, c.remediation_action,
       e.risk_score, e.risk_band, s.recommended_priority, s.rule_score, s.ml_probability,
       s.top_risk_factors, s.model_or_rule_version, s.human_review_required
FROM {gold}.gold_compliance_exceptions e
LEFT JOIN {silver}.silver_control_catalogue c ON c.control_id = e.control_id
LEFT JOIN {ml}.exception_risk_scores s ON s.exception_id = e.exception_id
WHERE e.exception_id = :exception_id"""

SQL_GET_EVIDENCE = """
SELECT v.evidence_id, v.exception_id, v.control_id, v.period, v.evidence_type, v.evidence_item,
       v.source_table, v.source_record_id, v.control_logic_applied, v.expected_condition,
       v.actual_condition, v.variance, v.policy_reference, v.evidence_summary,
       v.evidence_timestamp, v.lineage_ref, v.evidence_completeness, v.review_status
FROM {gold}.gold_compliance_evidence v
WHERE v.exception_id = :exception_id
ORDER BY v.evidence_id"""

_ISSUE_COLUMNS = """i.issue_id, i.control_id, i.issue_title, i.issue_owner, i.business_unit,
       i.severity, i.issue_status, i.opened_date, i.target_remediation_date,
       i.actual_remediation_date, i.validation_status, i.is_overdue, i.days_overdue"""
SQL_ISSUE_BY_ID = f"""
SELECT {_ISSUE_COLUMNS}
FROM {{silver}}.silver_compliance_issues i
WHERE i.issue_id = :issue_id"""
SQL_ISSUES_BY_CONTROL = f"""
SELECT {_ISSUE_COLUMNS}
FROM {{silver}}.silver_compliance_issues i
WHERE i.control_id = :control_id
ORDER BY i.issue_id"""
SQL_ISSUE_EXCEPTIONS = """
SELECT e.exception_id, e.period, e.severity, e.status
FROM {gold}.gold_compliance_exceptions e
WHERE e.linked_issue_id = :issue_id
ORDER BY e.period, e.exception_id"""

SQL_SCOPE_CONTROLS = """
SELECT c.control_id, c.control_name, c.severity AS control_severity, c.is_active,
       c.policy_reference, r.test_status, r.population_count, r.exception_count, r.exception_rate
FROM {silver}.silver_control_catalogue c
LEFT JOIN {gold}.gold_control_test_results r
  ON r.control_id = c.control_id AND r.period = :period AND r.is_latest = TRUE
WHERE c.control_domain = :domain
ORDER BY c.control_id"""
SQL_SCOPE_SEVERITY = """
SELECT e.severity, COUNT(*) AS exception_count,
       SUM(CASE WHEN e.risk_band IN ('High', 'Critical') THEN 1 ELSE 0 END) AS high_risk_count,
       SUM(CASE WHEN e.repeat_count_12m > 0 THEN 1 ELSE 0 END) AS repeat_count
FROM {gold}.gold_compliance_exceptions e
WHERE e.control_domain = :domain AND e.period = :period{bu_filter}
GROUP BY e.severity
ORDER BY e.severity"""
SQL_SCOPE_TOP = """
SELECT e.exception_id, e.control_id, e.exception_subtype, e.entity_id, e.business_unit,
       e.severity, e.status, e.risk_score, e.risk_band, s.recommended_priority, s.ml_probability,
       e.linked_issue_id, e.repeat_count_12m, e.evidence_completeness
FROM {gold}.gold_compliance_exceptions e
LEFT JOIN {ml}.exception_risk_scores s ON s.exception_id = e.exception_id
WHERE e.control_domain = :domain AND e.period = :period{bu_filter}
ORDER BY e.risk_score DESC, e.exception_id
LIMIT {top_n}"""
SQL_SCOPE_OVERDUE = """
SELECT i.issue_id, i.control_id, i.issue_title, i.issue_owner, i.issue_status,
       i.target_remediation_date, i.days_overdue, i.validation_status
FROM {silver}.silver_compliance_issues i
JOIN {silver}.silver_control_catalogue c ON c.control_id = i.control_id
WHERE c.control_domain = :domain AND i.is_overdue = TRUE{bu_issue_filter}
ORDER BY i.days_overdue DESC, i.issue_id"""
SQL_SCOPE_GAPS = """
SELECT v.evidence_id, v.exception_id, v.control_id, v.evidence_item, v.expected_condition,
       v.actual_condition, v.evidence_summary
FROM {gold}.gold_compliance_evidence v
JOIN {gold}.gold_compliance_exceptions e ON e.exception_id = v.exception_id
WHERE v.evidence_type = 'GAP' AND e.control_domain = :domain AND e.period = :period{bu_filter}
ORDER BY v.evidence_id"""

BU_FILTER = " AND e.business_unit = :business_unit"
BU_ISSUE_FILTER = " AND i.business_unit = :business_unit"
DOC_ID_RE = r"^POL-[A-Z0-9]{2,4}-\d{3}$"


def clean(value):
    """JSON-friendly values: Decimal -> float, date/datetime -> ISO string, recursively."""
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def _finish(output: dict) -> dict:
    """Every tool output goes through here: clean values, then mask PII."""
    return g.mask_pii(clean(output))


class ExaminerTools:
    """The six tools. db = Db (SparkDb or the fake). retriever = rag.retriever.Retriever."""

    def __init__(self, db, cfg: dict, agent_cfg: dict, rag: dict, retriever=None):
        self.db, self.agent_cfg, self.rag, self.retriever = db, agent_cfg, rag, retriever
        catalog = cfg["catalog"]
        if not catalog.replace("_", "").isalnum():          # identifier from config only
            raise ValueError(f"Invalid catalog name {catalog!r}")
        self.names = {"gold": f"{catalog}.gold", "silver": f"{catalog}.silver", "ml": f"{catalog}.ml"}
        self.top_n = int(agent_cfg["top_exceptions"])

    def _sql(self, template: str, **extra) -> str:
        return template.format(**self.names, **extra)

    # REQ-X01 -----------------------------------------------------------------
    def run_control_test(self, control_id: str, period: str) -> dict:
        """Latest STORED result of a control test for a period (is_latest = TRUE).

        Read-only: this does not re-run the control and writes nothing (ADR-026). The engine
        (notebook 04) is the only writer of test results.
        """
        g.validate_id("control_id", control_id)
        g.validate_id("period", period)
        rows = self.db.query(self._sql(SQL_RUN_CONTROL_TEST), {"control_id": control_id, "period": period})
        if not rows:
            return _finish({"found": False, "control_id": control_id, "period": period,
                            "message": f"No stored test result for {control_id} in {period}."})
        return _finish({"found": True, **rows[0]})

    # REQ-X02 -----------------------------------------------------------------
    def get_exception(self, exception_id: str) -> dict:
        """Exception details, breached control, risk score (model output), owner and status."""
        g.validate_id("exception_id", exception_id)
        rows = self.db.query(self._sql(SQL_GET_EXCEPTION), {"exception_id": exception_id})
        if not rows:
            return _finish({"found": False, "exception_id": exception_id,
                            "message": f"{exception_id} was not found in gold_compliance_exceptions."})
        return _finish({"found": True, **rows[0]})

    # REQ-X03 -----------------------------------------------------------------
    def get_evidence(self, exception_id: str) -> dict:
        """Evidence rows: source records, control logic, expected vs actual, lineage, GAP rows."""
        g.validate_id("exception_id", exception_id)
        rows = self.db.query(self._sql(SQL_GET_EVIDENCE), {"exception_id": exception_id})
        if not rows:
            return _finish({"found": False, "exception_id": exception_id,
                            "message": f"No evidence rows for {exception_id}."})
        gaps = [r["evidence_id"] for r in rows if r["evidence_type"] == "GAP"]
        return _finish({"found": True, "exception_id": exception_id, "evidence": rows,
                        "gap_evidence_ids": gaps,
                        "evidence_completeness": rows[0]["evidence_completeness"]})

    # REQ-X04 -----------------------------------------------------------------
    def search_policy(self, question: str, role: str, doc_id: str | None = None) -> dict:
        """Policy passages for a question, filtered by the role's access classifications.

        Returns passages with title, version, section and the citation string. No LLM here:
        the orchestrator decides how passages are used.
        """
        question = g.validate_text(question)
        if doc_id is not None:
            if not re.match(DOC_ID_RE, doc_id):
                raise g.InvalidInput(f"doc_id {doc_id!r} has an invalid format")
        allowed = allowed_classifications(self.rag, role)   # unknown role -> ValueError
        if self.retriever is None:
            raise RuntimeError("search_policy needs a retriever")
        hits, backend = self.retriever.search(question, allowed, self.rag[self.retriever.backend]["top_k"], doc_id)
        cut = min_score_for(self.rag, backend)
        passages = [{"citation": citation_for(h), "chunk_id": h["chunk_id"], "doc_id": h["doc_id"],
                     "title": h["title"], "version": h["version"], "section": h["section"],
                     "section_heading": h["section_heading"],
                     "access_classification": h["access_classification"],
                     "effective_date": h.get("effective_date"), "score": h["score"],
                     "text": body_text(h)}
                    for h in hits if h["score"] >= cut]
        return _finish({"found": bool(passages), "question": question, "role": role, "doc_id": doc_id,
                        "backend": backend, "min_score": cut, "passages": passages,
                        "citations": [p["citation"] for p in passages]})

    # REQ-X05 -----------------------------------------------------------------
    def get_remediation_status(self, control_id: str | None = None, issue_id: str | None = None) -> dict:
        """Issues for a control, or one issue: owner, status, target date, overdue, validation."""
        if (control_id is None) == (issue_id is None):
            raise g.InvalidInput("Give exactly one of control_id or issue_id")
        if issue_id is not None:
            g.validate_id("issue_id", issue_id)
            issues = self.db.query(self._sql(SQL_ISSUE_BY_ID), {"issue_id": issue_id})
            if not issues:
                return _finish({"found": False, "issue_id": issue_id,
                                "message": f"{issue_id} was not found in silver_compliance_issues."})
        else:
            g.validate_id("control_id", control_id)
            issues = self.db.query(self._sql(SQL_ISSUES_BY_CONTROL), {"control_id": control_id})
            if not issues:
                return _finish({"found": False, "control_id": control_id,
                                "message": f"No remediation issues recorded for {control_id}."})
        for issue in issues:
            issue["linked_exceptions"] = self.db.query(self._sql(SQL_ISSUE_EXCEPTIONS),
                                                       {"issue_id": issue["issue_id"]})
        return _finish({"found": True, "control_id": control_id, "issue_id": issue_id, "issues": issues,
                        "overdue_issue_ids": [i["issue_id"] for i in issues if i["is_overdue"]]})

    # REQ-X06 -----------------------------------------------------------------
    def get_scope_summary(self, period: str, domain: str, business_unit: str | None = None) -> dict:
        """Controls evaluated, exception counts, highest-risk findings, overdue issues, GAP rows."""
        g.validate_id("period", period)
        g.validate_domain(domain)
        g.validate_business_unit(business_unit, self.agent_cfg["business_units"])
        params = {"domain": domain, "period": period}
        fmt = {"bu_filter": "", "bu_issue_filter": "", "top_n": self.top_n}
        if business_unit:
            params["business_unit"] = business_unit
            fmt.update(bu_filter=BU_FILTER, bu_issue_filter=BU_ISSUE_FILTER)
        domain_only = {"domain": domain, **({"business_unit": business_unit} if business_unit else {})}

        controls = self.db.query(self._sql(SQL_SCOPE_CONTROLS), {"domain": domain, "period": period})
        severity = self.db.query(self._sql(SQL_SCOPE_SEVERITY, **fmt), params)
        top = self.db.query(self._sql(SQL_SCOPE_TOP, **fmt), params)
        overdue = self.db.query(self._sql(SQL_SCOPE_OVERDUE, **fmt), domain_only)
        gaps = self.db.query(self._sql(SQL_SCOPE_GAPS, **fmt), params)
        total = sum(int(r["exception_count"]) for r in severity)
        return _finish({
            "found": bool(controls), "period": period, "domain": domain, "business_unit": business_unit,
            "controls": controls,
            "controls_evaluated": [c["control_id"] for c in controls if c["test_status"] is not None],
            "controls_failed": [c["control_id"] for c in controls if c["test_status"] == "FAIL"],
            "exception_count": total,
            "by_severity": {r["severity"]: int(r["exception_count"]) for r in severity},
            "high_risk_count": sum(int(r["high_risk_count"] or 0) for r in severity),
            "repeat_count": sum(int(r["repeat_count"] or 0) for r in severity),
            "top_exceptions": top, "overdue_issues": overdue, "evidence_gaps": gaps,
        })
