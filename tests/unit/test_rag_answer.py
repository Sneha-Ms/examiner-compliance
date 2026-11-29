"""REQ-A04 / REQ-A05 / REQ-A07: citations, "not found", LLM validation, template fallback, eval."""

import pytest

from examiner.rag import LOCAL_POLICIES_PATH, load_rag_config
from examiner.rag.answer import (answer_question, groundedness, parse_citations, split_statements,
                                 validate_citations)
from examiner.rag.chunker import load_policy_chunks
from examiner.rag.evaluation import EVAL_CASES, run_eval, suggest_min_score, summarize
from examiner.rag.retriever import FallbackRetriever, TfidfRetriever

NOT_FOUND = "Not found in approved documents."


@pytest.fixture(scope="module")
def rag():
    r = load_rag_config(catalog="examiner_compliance")
    r["backend"] = "tfidf"
    return r


@pytest.fixture(scope="module")
def retriever():
    return FallbackRetriever(None, TfidfRetriever(load_policy_chunks(LOCAL_POLICIES_PATH)))


# --- citation parser and validator ---------------------------------------------
def test_parse_citations():
    text = ("Review every 90 days [POL-ACC-002 v2.1 §3.2]. Two rules [POL-AML-001 v3.2 §4.1; "
            "POL-ACC-002 v2.1 §4.2] and a bad one [POL-REM-005 §6] and [see policy POL-X].")
    found, malformed = parse_citations(text)
    assert found == ["POL-ACC-002 v2.1 §3.2", "POL-AML-001 v3.2 §4.1", "POL-ACC-002 v2.1 §4.2"]
    assert malformed == ["POL-REM-005 §6", "see policy POL-X"]


def test_validate_citations():
    allowed = {"POL-ACC-002 v2.1 §3.2"}
    assert validate_citations("x [POL-ACC-002 v2.1 §3.2].", allowed) == []
    assert "not in the retrieved" in validate_citations("x [POL-ACC-002 v2.1 §3.3].", allowed)[0]
    assert validate_citations("x [POL-ACC-002 v2.0 §3.2].", allowed)  # wrong version
    assert validate_citations("no citation at all.", allowed) == ["no citation"]
    assert validate_citations("no citation at all.", allowed, require_one=False) == []


def test_groundedness_counts_cited_sentences():
    allowed = {"POL-ACC-002 v2.1 §3.2"}
    text = "Intro sentence. Review every 90 days [POL-ACC-002 v2.1 §3.2]. Fake [POL-ACC-002 v2.1 §9]."
    assert split_statements(text) == ["Intro sentence.", "Review every 90 days [POL-ACC-002 v2.1 §3.2].",
                                      "Fake [POL-ACC-002 v2.1 §9]."]
    assert groundedness(text, allowed) == pytest.approx(1 / 3, abs=1e-3)


# --- answer paths -----------------------------------------------------------------
def test_not_found_makes_no_llm_call(rag, retriever):
    def llm(_):
        raise AssertionError("the LLM must not be called")

    out = answer_question("What is the cafeteria menu for next week?", "compliance_analyst", retriever, rag, llm=llm)
    assert out["answer"] == NOT_FOUND and out["not_found"] and out["generation"] == "none"
    assert out["used"] == [] and out["citations"] == []


def test_template_answer_cites_every_sentence(rag, retriever):
    out = answer_question("What is the review frequency for privileged access?", "compliance_analyst",
                          retriever, rag, llm=None)
    assert out["generation"] == "template" and out["backend"] == "tfidf"
    assert "every 90 days [POL-ACC-002 v2.1 §3.2]" in out["answer"]
    allowed = {f"{h['doc_id']} v{h['version']} §{h['section']}" for h in out["used"]}
    assert groundedness(out["answer"], allowed) == 1.0


def test_valid_llm_answer_is_used(rag, retriever):
    def llm(messages):
        assert "exactly: NOT_FOUND" in messages[0]["content"]
        assert "[POL-ACC-002 v2.1 §3.2]" in messages[1]["content"]
        return "Privileged access must be recertified at least every 90 days [POL-ACC-002 v2.1 §3.2]."

    out = answer_question("What is the review frequency for privileged access?", "compliance_analyst",
                          retriever, rag, llm=llm)
    assert out["generation"] == "llm" and out["citations"] == ["POL-ACC-002 v2.1 §3.2"]


@pytest.mark.parametrize("llm_text", [
    "Every 90 days [POL-ACC-002 v2.1 §9.9].",       # citation not retrieved
    "Every 90 days [POL-AML-008 v1.0 §4].",          # restricted doc, not retrieved
    "Every 90 days.",                                 # no citation
    "Every 90 days [POL-ACC-002 §3.2].",             # malformed
])
def test_invalid_llm_answer_falls_back_to_template(rag, retriever, llm_text):
    out = answer_question("What is the review frequency for privileged access?", "compliance_analyst",
                          retriever, rag, llm=lambda _: llm_text)
    assert out["generation"] == "template" and out["fallback_reason"].startswith("llm answer rejected")
    assert "[POL-ACC-002 v2.1 §3.2]" in out["answer"]


def test_llm_unavailable_falls_back_to_template(rag, retriever):
    def llm(_):
        raise TimeoutError("endpoint timeout")

    out = answer_question("What is the escalation process for a critical exception?", "compliance_analyst",
                          retriever, rag, llm=llm)
    assert out["generation"] == "template" and "llm unavailable" in out["fallback_reason"]


def test_llm_not_found_reply(rag, retriever):
    out = answer_question("What is the review frequency for privileged access?", "compliance_analyst",
                          retriever, rag, llm=lambda _: "NOT_FOUND")
    assert out["answer"] == NOT_FOUND and out["generation"] == "llm"


# --- evaluation --------------------------------------------------------------------
def test_rag_eval_all_cases_pass_locally(rag, retriever):
    rows = run_eval(lambda q, role: answer_question(q, role, retriever, rag), rag["eval"])
    assert [r["pass_fail"] for r in rows] == ["PASS"] * len(EVAL_CASES)
    s = summarize(rows)
    assert s["retrieval_hit_rate"] == 1.0 and s["avg_groundedness"] == 1.0


def test_min_score_calibration_has_a_clear_margin(rag, retriever):
    """ADR-022: the configured TF-IDF cut-off sits inside the gap between negatives and positives."""
    rows = run_eval(lambda q, role: answer_question(q, role, retriever, rag), rag["eval"])
    cal = suggest_min_score({r["case_id"]: r["top_scores"][0] for r in rows})
    assert cal["margin"] > 0.1
    assert cal["highest_negative_top1"] < rag["tfidf"]["min_score"] < cal["lowest_positive_top1"]
    assert cal["suggested_min_score"] == rag["tfidf"]["min_score"]
