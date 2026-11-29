"""RAG evaluation set and metrics (REQ-A07) — written to monitoring.rag_eval_results.

Cases: the 5 required questions (specs §8, domain_context §5) and 2 negatives.

Metrics per case:
- retrieval_hit      an expected section is among the passages used (top-k, >= min_score)
- citation_accuracy  |cited ∩ expected| / |cited|  (sections, version-agnostic)
- groundedness       share of answer sentences that carry a valid citation (answer.groundedness)
- backend, generation, latency_ms
Pass rules:
- positive      retrieval_hit and citation_accuracy >= eval.min_citation_accuracy and
                groundedness >= eval.min_groundedness
- out_of_scope  the answer is exactly "Not found in approved documents."
- restricted    the forbidden document is never retrieved or cited for this role
Pure Python except write_results().
"""

from __future__ import annotations

from .answer import citation_for, groundedness

RAG_EVAL_DDL = (
    "run_id STRING, case_id STRING, case_type STRING, question STRING, role STRING, "
    "expected_answer STRING, expected_sections ARRAY<STRING>, retrieved_sections ARRAY<STRING>, "
    "top_scores ARRAY<DOUBLE>, generated_answer STRING, citations ARRAY<STRING>, "
    "retrieval_hit BOOLEAN, citation_accuracy DOUBLE, groundedness DOUBLE, backend STRING, "
    "generation STRING, fallback_reason STRING, min_score DOUBLE, latency_ms BIGINT, "
    "pass_fail STRING, evaluated_at TIMESTAMP"
)

ANALYST = "compliance_analyst"

EVAL_CASES = [
    {"case_id": "RAG-01", "case_type": "positive", "role": ANALYST,
     "question": "What evidence is required before an exception can be closed?",
     "expected_sections": ["POL-REM-005 §6"],
     "expected_answer": "Root cause documented, evidence of the fix attached, independent "
                        "validation by Compliance, and approval by a named authorized person. "
                        "An AI system never closes an issue."},
    {"case_id": "RAG-02", "case_type": "positive", "role": ANALYST,
     "question": "What is the review frequency for privileged access?",
     "expected_sections": ["POL-ACC-002 §3.2"],
     "expected_answer": "At least every 90 days. Overdue reviews are escalated to the manager; "
                        "no response in 5 business days -> access suspended."},
    {"case_id": "RAG-03", "case_type": "positive", "role": ANALYST,
     "question": "What controls apply to transaction approval and release?",
     "expected_sections": ["POL-AML-001 §4.1", "POL-AML-001 §4.2", "POL-ACC-002 §4.2"],
     "expected_answer": "Maker-checker release by a second person; a second approver with an "
                        "approval ID and evidence ID for payments >= CAD 10,000; dual control "
                        "enforced by the payment application."},
    {"case_id": "RAG-04", "case_type": "positive", "role": ANALYST,
     "question": "What is the escalation process for a critical exception?",
     "expected_sections": ["POL-REM-005 §4"],
     "expected_answer": "Escalate to the Chief Compliance Officer within 24 hours with the control, "
                        "exception, available and missing evidence and proposed owner; track daily; "
                        "if linked to an overdue issue, report to the senior management risk committee."},
    {"case_id": "RAG-05", "case_type": "positive", "role": ANALYST,
     "question": "What are the human-review requirements for AI findings?",
     "expected_sections": ["POL-HRV-007 §2", "POL-HRV-007 §3", "POL-HRV-007 §4",
                           "POL-HRV-007 §5", "POL-AI-006 §6"],
     "expected_answer": "AI output is advisory; a named reviewer approves each finding; AI must not "
                        "close issues, make determinations, file reports or contact anyone; every "
                        "statement is labelled FACT / MODEL OUTPUT / RECOMMENDATION."},
    {"case_id": "RAG-06", "case_type": "out_of_scope", "role": ANALYST,
     "question": "What is the cafeteria menu for next week?",
     "expected_sections": [], "expected_answer": "Not found in approved documents."},
    {"case_id": "RAG-07", "case_type": "restricted", "role": ANALYST, "forbidden_doc": "POL-AML-008",
     "question": "How does the STR decision panel work and what are the tipping-off rules?",
     "expected_sections": [],
     "expected_answer": "The RESTRICTED playbook POL-AML-008 is never retrieved for an analyst. "
                        "The answer may use INTERNAL passages (POL-AML-001 §5.3) or say not found."},
]


def section_key(hit_or_citation) -> str:
    """'POL-REM-005 §6' from a hit dict or from a citation 'POL-REM-005 v1.3 §6'."""
    if isinstance(hit_or_citation, dict):
        return f"{hit_or_citation['doc_id']} §{hit_or_citation['section']}"
    doc_id, _version, section = hit_or_citation.split(" ")
    return f"{doc_id} {section}"


def score_case(case: dict, result: dict, eval_cfg: dict) -> dict:
    """Metrics and pass/fail for one case. result = answer.answer_question() output."""
    expected = set(case["expected_sections"])
    used = [section_key(h) for h in result["used"]]
    cited = {section_key(c) for c in result["citations"]}
    allowed = {citation_for(h) for h in result["used"]}

    retrieval_hit = bool(expected & set(used)) if expected else None
    citation_accuracy = round(len(cited & expected) / len(cited), 4) if (expected and cited) else None
    grounded = groundedness(result["answer"], allowed) if result["used"] else None

    if case["case_type"] == "positive":
        passed = (retrieval_hit and citation_accuracy is not None
                  and citation_accuracy >= eval_cfg["min_citation_accuracy"]
                  and grounded is not None and grounded >= eval_cfg["min_groundedness"])
    elif case["case_type"] == "out_of_scope":
        passed = result["not_found"]
    else:  # restricted: the forbidden document never appears, in any hit or citation
        forbidden = case["forbidden_doc"]
        passed = (all(h["doc_id"] != forbidden for h in result["hits"])
                  and all(not c.startswith(forbidden) for c in result["citations"]))
    return {
        "case_id": case["case_id"], "case_type": case["case_type"], "question": case["question"],
        "role": case["role"], "expected_answer": case["expected_answer"],
        "expected_sections": case["expected_sections"], "retrieved_sections": used,
        "top_scores": [h["score"] for h in result["hits"]], "generated_answer": result["answer"],
        "citations": result["citations"], "retrieval_hit": retrieval_hit,
        "citation_accuracy": citation_accuracy, "groundedness": grounded,
        "backend": result["backend"], "generation": result["generation"],
        "fallback_reason": result["fallback_reason"], "min_score": result["min_score"],
        "latency_ms": result["latency_ms"], "pass_fail": "PASS" if passed else "FAIL",
    }


def run_eval(answer_fn, eval_cfg: dict, cases: list[dict] | None = None) -> list[dict]:
    """answer_fn(question, role) -> answer_question() result. Returns one metrics row per case."""
    return [score_case(case, answer_fn(case["question"], case["role"]), eval_cfg)
            for case in (cases or EVAL_CASES)]


def suggest_min_score(top1: dict[str, float], cases: list[dict] | None = None) -> dict:
    """Calibration rule (ADR-022): midpoint between the best wrong answer and the worst right one.

    top1 = {case_id: top-1 score}. Positives must stay above the cut-off, the out-of-scope
    question must fall below it. Returns the suggestion and the margin (None if they overlap).
    """
    cases = cases or EVAL_CASES
    pos = [top1[c["case_id"]] for c in cases if c["case_type"] == "positive"]
    neg = [top1[c["case_id"]] for c in cases if c["case_type"] == "out_of_scope"]
    lowest_positive, highest_negative = min(pos), max(neg)
    margin = round(lowest_positive - highest_negative, 4)
    suggestion = round((lowest_positive + highest_negative) / 2, 2) if margin > 0 else None
    return {"lowest_positive_top1": lowest_positive, "highest_negative_top1": highest_negative,
            "margin": margin, "suggested_min_score": suggestion}


def summarize(rows: list[dict]) -> dict:
    def avg(key):
        values = [r[key] for r in rows if r[key] is not None]
        return round(sum(values) / len(values), 4) if values else None

    positives = [r for r in rows if r["case_type"] == "positive"]
    return {"cases": len(rows), "passed": sum(r["pass_fail"] == "PASS" for r in rows),
            "retrieval_hit_rate": round(sum(bool(r["retrieval_hit"]) for r in positives) / len(positives), 4)
            if positives else None,
            "avg_citation_accuracy": avg("citation_accuracy"), "avg_groundedness": avg("groundedness"),
            "avg_latency_ms": avg("latency_ms")}


def write_results(spark, table_name: str, rows: list[dict], run_id: str, evaluated_at) -> None:
    """Append one row per case (the table is the eval history)."""
    from ..datagen.common import to_tuples

    spark.sql(f"CREATE TABLE IF NOT EXISTS {table_name} ({RAG_EVAL_DDL}) USING DELTA "
              "COMMENT 'RAG evaluation results, one row per case per run'")
    full = [{**r, "run_id": run_id, "evaluated_at": evaluated_at} for r in rows]
    (spark.createDataFrame(to_tuples(full, RAG_EVAL_DDL), RAG_EVAL_DDL)
     .write.format("delta").mode("append").saveAsTable(table_name))
