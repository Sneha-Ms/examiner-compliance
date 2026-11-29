"""Grounded policy answers with citations (REQ-A04, REQ-A05, REQ-A06) — ADR-010, ADR-024.

answer_question():
1. Search with the role's allowed classifications (the filter is inside the retriever).
2. Drop hits below min_score (calibrated per backend, ADR-022).
3. Nothing left -> exactly "Not found in approved documents." No LLM call.
4. Else ask the chat model (temperature 0) to answer ONLY from the passages and to cite
   every statement as [<doc_id> v<version> §<section>], or to reply NOT_FOUND.
5. Validate: every citation must be one of the retrieved passages, and there must be at
   least one. If not, or if the LLM is unavailable, use the extractive template answer
   (the best passages, each sentence with its citation). generation = llm | template | none.

Pure Python: the retriever and the chat model are passed in.
"""

from __future__ import annotations

import re
import time

from . import allowed_classifications
from .chunker import body_text

# [POL-REM-005 v1.3 §6]  -> ("POL-REM-005", "1.3", "6")
ONE_CITATION_RE = re.compile(r"^(POL-[A-Z0-9]{2,4}-\d{3}) v(\d+(?:\.\d+)*) §(\d+(?:\.\d+)*)$")
# Any [...] that mentions a policy ID is treated as a citation attempt and must be valid.
BRACKET_RE = re.compile(r"\[([^\[\]]*POL-[^\[\]]*)\]")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")

SYSTEM_PROMPT = """You are Examiner, a compliance policy assistant for a bank. Decision support only.
Rules:
1. Answer ONLY from the passages below. Do not use any other knowledge.
2. Cite every statement with the citation of its passage, exactly as written, for example [POL-REM-005 v1.3 §6]. Put one citation per bracket.
3. Use only the passages that directly answer the question. Some passages are only related to the topic: ignore them and do not cite them.
4. If the passages do not answer the question, reply with exactly: NOT_FOUND
5. Keep the answer short: at most 5 sentences or bullets. Do not make a final regulatory determination."""


def citation_for(hit: dict) -> str:
    """'POL-REM-005 v1.3 §6' (without brackets)."""
    return f"{hit['doc_id']} v{hit['version']} §{hit['section']}"


def parse_citations(text: str) -> tuple[list[str], list[str]]:
    """(valid-format citations, malformed brackets) found in a text, in order."""
    found, malformed = [], []
    for content in BRACKET_RE.findall(text):
        # "[A; B]" or "[A, B]" -> two citations
        for part in re.split(r"[;,]\s*(?=POL-)", content):
            part = part.strip()
            if ONE_CITATION_RE.match(part):
                found.append(part)
            else:
                malformed.append(part)
    return found, malformed


def validate_citations(text: str, allowed: set[str], require_one: bool = True) -> list[str]:
    """Problems with the citations of a text ([] = valid). allowed = citations of the retrieved set."""
    found, malformed = parse_citations(text)
    problems = [f"malformed citation [{m}]" for m in malformed]
    problems += [f"citation [{c}] is not in the retrieved passages" for c in found if c not in allowed]
    if require_one and not found:
        problems.append("no citation")
    return problems


def split_statements(text: str) -> list[str]:
    """Answer -> statements (one per sentence; bullets and lines split too)."""
    statements = []
    for line in text.splitlines():
        line = line.strip().lstrip("-*•").strip()
        if line:
            statements.extend(s.strip() for s in SENTENCE_SPLIT_RE.split(line) if s.strip())
    return statements


def groundedness(text: str, allowed: set[str]) -> float | None:
    """Share of statements that carry at least one citation, all of them valid."""
    statements = split_statements(text)
    if not statements:
        return None
    grounded = 0
    for s in statements:
        found, malformed = parse_citations(s)
        if found and not malformed and all(c in allowed for c in found):
            grounded += 1
    return round(grounded / len(statements), 4)


def sentences(text: str) -> list[str]:
    """Plain sentences of a passage body (lines joined first)."""
    return [s.strip() for s in SENTENCE_SPLIT_RE.split(" ".join(text.split())) if s.strip()]


def template_answer(hits: list[dict], n_passages: int, n_sentences: int) -> str:
    """Extractive answer: the best passages, each sentence followed by its citation."""
    lines = []
    for hit in hits[:n_passages]:
        cite = citation_for(hit)
        cited = [f"{s.rstrip('.')} [{cite}]." for s in sentences(body_text(hit))[:n_sentences]]
        lines.append(f"- {hit['section_heading']} ({hit['title']}): " + " ".join(cited))
    return "\n".join(lines)


def build_messages(question: str, hits: list[dict]) -> list[dict]:
    passages = "\n\n".join(f"[{citation_for(h)}] {h['title']} — §{h['section']} {h['section_heading']}\n"
                           f"{body_text(h)}" for h in hits)
    return [{"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Question: {question}\n\nPassages:\n{passages}"}]


def min_score_for(rag: dict, backend: str, override: float | None = None) -> float:
    return float(override) if override is not None else float(rag[backend]["min_score"])


def answer_question(question: str, role: str, retriever, rag: dict, llm=None,
                    min_score: float | None = None, doc_id: str | None = None) -> dict:
    """Answer one policy question for one role. Returns the answer and how it was made."""
    started = time.perf_counter()
    allowed = allowed_classifications(rag, role)          # unknown role -> ValueError
    not_found = rag["answer"]["not_found_text"]
    top_k = rag[retriever.backend]["top_k"]
    hits, backend = retriever.search(question, allowed, top_k, doc_id)
    cut = min_score_for(rag, backend, min_score)
    used = [h for h in hits if h["score"] >= cut]
    allowed_citations = {citation_for(h) for h in used}

    result = {"question": question, "role": role, "backend": backend, "min_score": cut,
              "hits": hits, "used": used, "generation": "none", "fallback_reason": None}
    if not used:
        result["answer"] = not_found                       # REQ-A05: no LLM call
    else:
        answer, generation, reason = None, "template", None
        if llm is None:
            reason = "llm not configured"
        else:
            try:
                text = llm(build_messages(question, used)).strip()
                if text.upper().startswith("NOT_FOUND"):
                    answer, generation = not_found, "llm"
                else:
                    problems = validate_citations(text, allowed_citations)
                    if problems:
                        reason = "llm answer rejected: " + "; ".join(problems)[:300]
                    else:
                        answer, generation = text, "llm"
            except Exception as exc:  # noqa: BLE001 — endpoint down, quota, timeout
                reason = f"llm unavailable: {type(exc).__name__}: {exc}"[:300]
        if answer is None:
            answer = template_answer(used, rag["answer"]["template_passages"],
                                     rag["answer"]["template_sentences"])
        result.update(answer=answer, generation=generation, fallback_reason=reason)

    result["not_found"] = result["answer"] == not_found
    result["citations"] = list(dict.fromkeys(parse_citations(result["answer"])[0]))
    result["latency_ms"] = int((time.perf_counter() - started) * 1000)
    return result
