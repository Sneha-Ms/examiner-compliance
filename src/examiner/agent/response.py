"""The 11-section Examiner response: render, parse and validate (REQ-X07, REQ-X08) — ADR-027.

Format (specs §9, exact headings in this order):

    Compliance Review Scope:
    - [FACT] ...
    ...
    Human Review Required: YES — ...          <- the only heading with text on its line, set by code
    - [FACT] ...
    Sources and Citations:
    - [FACT] [POL-REM-005 v1.3 §4] ...

Every bullet starts with a tag: [FACT] (from a system of record), [MODEL OUTPUT] (risk score,
band, p_confirm) or [RECOMMENDATION] (a next step for the human reviewer) — POL-HRV-007 §5.
validate_response() is used for the template AND for any LLM rewrite.
"""

from __future__ import annotations

import re

from ..rag.answer import validate_citations
from .guardrails import EMAIL_RE, check_output_wording

HEADINGS = [
    "Compliance Review Scope:",
    "Controls Evaluated:",
    "Key Compliance Findings:",
    "Highest-Risk Exceptions:",
    "Evidence Summary:",
    "Applicable Policy Requirements:",
    "Remediation Status:",
    "Data or Evidence Gaps:",
    "Recommended Compliance Follow-Up:",
    "Human Review Required:",
    "Sources and Citations:",
]
HUMAN_REVIEW = "Human Review Required:"
HUMAN_REVIEW_LINE = ("Human Review Required: YES — decision support only. This is not a final "
                     "regulatory determination; a named reviewer must approve or reject it before any action.")
TAGS = ("[FACT]", "[MODEL OUTPUT]", "[RECOMMENDATION]")
# IDs the response may mention. An LLM rewrite may not add or drop any of them.
ID_RE = re.compile(r"\b(EXC-\d{5}|ISS-\d{3}|CTL-[A-Z]{3}-\d{3}|EVD-\d{5}-\d{2}|POL-[A-Z0-9]{2,4}-\d{3})\b")


def render(sections: dict[str, list[str]]) -> str:
    """sections: heading -> bullet texts (each already starting with a tag)."""
    blocks = []
    for heading in HEADINGS:
        first_line = HUMAN_REVIEW_LINE if heading == HUMAN_REVIEW else heading
        bullets = sections.get(heading) or []
        blocks.append("\n".join([first_line] + [f"- {b}" for b in bullets]))
    return "\n\n".join(blocks)


def parse_sections(text: str) -> list[tuple[str, list[str]]]:
    """[(heading, lines)] in the order the headings appear. Lines before the first heading
    are returned under the heading ''."""
    out: list[tuple[str, list[str]]] = [("", [])]
    for line in text.splitlines():
        stripped = line.strip()
        heading = next((h for h in HEADINGS if stripped.startswith(h)), None)
        if heading:
            out.append((heading, [stripped[len(heading):].strip()] if stripped != heading else []))
        elif stripped:
            out[-1][1].append(stripped)
    return out if out[0][1] else out[1:]


def section_text(text: str, heading: str) -> str:
    """The body of one section, as plain text (for gold_examiner_summary columns)."""
    for h, lines in parse_sections(text):
        if h == heading:
            return "\n".join(lines)
    return ""


def normalize_headings(text: str) -> str:
    """Strip markdown from heading lines only: "## Evidence Summary:" or "**Evidence Summary:**"
    becomes "Evidence Summary:". LLMs often style headings this way; without this the parser
    does not see the heading. Other lines (bullets, text) are not changed."""
    out = []
    for line in text.splitlines():
        plain = re.sub(r"^#+\s*", "", line.strip()).replace("**", "").replace("__", "").strip()
        out.append(plain if any(plain.startswith(h) for h in HEADINGS) else line)
    return "\n".join(out)


def set_human_review(text: str, bullets: list[str]) -> str:
    """Replace the Human Review section with the code's fixed line and bullets."""
    rebuilt = []
    for heading, lines in parse_sections(text):
        if heading == HUMAN_REVIEW:
            rebuilt.append("\n".join([HUMAN_REVIEW_LINE] + [f"- {b}" for b in bullets]))
        elif heading:
            rebuilt.append("\n".join([heading] + lines))
    return "\n\n".join(rebuilt)


def validate_response(text: str, allowed_citations: set[str], known_ids: set[str] | None = None,
                      required_ids: set[str] | None = None) -> list[str]:
    """Problems with a response ([] = valid)."""
    problems = []
    sections = parse_sections(text)
    found = [h for h, _ in sections]
    if found != HEADINGS:
        problems.append(f"headings are not the 11 required headings in order: {found}")
    for heading, lines in sections:
        for line in lines:
            if heading == HUMAN_REVIEW and line.startswith("YES"):
                continue  # the text on the Human Review heading line
            if not line.startswith("- "):
                problems.append(f"line outside a bullet in {heading or 'preamble'}: {line[:60]!r}")
            elif not line[2:].startswith(TAGS):
                problems.append(f"bullet without a FACT / MODEL OUTPUT / RECOMMENDATION tag: {line[:60]!r}")
    hr_line = next((ln for ln in text.splitlines() if ln.strip().startswith(HUMAN_REVIEW)), "")
    if "YES" not in hr_line:
        problems.append("Human Review Required is not YES")
    problems += validate_citations(text, allowed_citations, require_one=False)
    problems += [f"forbidden wording: {w!r}" for w in check_output_wording(text)]
    if EMAIL_RE.search(text):
        problems.append("an email address is in the response")
    ids = set(ID_RE.findall(text))
    if known_ids is not None and ids - known_ids:
        problems.append(f"IDs not in the tool outputs: {sorted(ids - known_ids)}")
    if required_ids and required_ids - ids:
        problems.append(f"IDs missing from the response: {sorted(required_ids - ids)}")
    return problems
