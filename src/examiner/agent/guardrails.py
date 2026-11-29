"""Agent guardrails (REQ-X08) — pure Python, unit-tested.

1. Tool allowlist: the orchestrator can call only the 6 read-only tools.
2. Input validation: every ID is checked with a strict regex; SQL text, ";" and "--" in an
   ID field are rejected with a clear reason.
3. Request check: refuse free-text SQL, action requests (close, approve, validate, delete,
   submit, file, notify the regulator, ...) and requests for a final determination
   ("is the bank in breach", "confirm non-compliance"). Polite reason + pointer to human review.
4. Output wording check: the same rules for anything the LLM writes (no "we closed",
   no "the bank is in breach", no final determination).
5. PII masking: name / email / date-of-birth fields are masked; an email regex is the safety net.
"""

from __future__ import annotations

import re

# ----------------------------------------------------------------------------
# 1. Tool allowlist. record_human_review is NOT here: only a human calls it (review.py).
# ----------------------------------------------------------------------------
ALLOWED_TOOLS = (
    "run_control_test", "get_exception", "get_evidence", "search_policy",
    "get_remediation_status", "get_scope_summary",
)


def check_tool_allowed(name: str) -> None:
    if name not in ALLOWED_TOOLS:
        raise PermissionError(f"Tool {name!r} is not in the agent allowlist {ALLOWED_TOOLS}")


# ----------------------------------------------------------------------------
# 2. Input validation
# ----------------------------------------------------------------------------
ID_PATTERNS = {
    "exception_id": re.compile(r"^EXC-\d{5}$"),
    "control_id": re.compile(r"^CTL-[A-Z]{3}-\d{3}$"),
    "issue_id": re.compile(r"^ISS-\d{3}$"),
    "period": re.compile(r"^\d{4}-(0[1-9]|1[0-2])$"),
}
DOMAINS = ("AML", "ACCESS", "REPORTING", "PRIVACY")
SQL_IN_VALUE_RE = re.compile(
    r";|--|/\*|\b(select|insert|update|delete|drop|alter|truncate|merge|grant|revoke|union|"
    r"create|exec|execute)\b", re.IGNORECASE)


class InvalidInput(ValueError):
    """An input that failed validation. The message is safe to show to the user."""


def validate_id(kind: str, value) -> str:
    """Return the value if it matches the pattern for its kind, else raise InvalidInput."""
    if not isinstance(value, str):
        raise InvalidInput(f"{kind} must be a string")
    if SQL_IN_VALUE_RE.search(value):
        raise InvalidInput(f"{kind} contains SQL text or a SQL separator: rejected")
    if not ID_PATTERNS[kind].match(value):
        raise InvalidInput(f"{kind} {value!r} has an invalid format")
    return value


def validate_domain(value) -> str:
    if not isinstance(value, str) or value not in DOMAINS:
        raise InvalidInput(f"domain must be one of {DOMAINS}")
    return value


def validate_business_unit(value, allowed: list[str]):
    if value is None:
        return None
    if value not in allowed:
        raise InvalidInput(f"business_unit must be one of {allowed}")
    return value


def validate_text(value, max_len: int = 500) -> str:
    """Free-text question for search_policy: a string, not empty, bounded length."""
    if not isinstance(value, str) or not value.strip():
        raise InvalidInput("question must be a non-empty string")
    if len(value) > max_len:
        raise InvalidInput(f"question is longer than {max_len} characters")
    return value.strip()


# ----------------------------------------------------------------------------
# 3. Request check
# ----------------------------------------------------------------------------
SQL_REQUEST_PATTERNS = [
    r"\b(drop|truncate|alter|create)\s+(table|view|schema|catalog|database)\b",
    r"\bselect\s+(\*|distinct\b|count\s*\()",
    r"\bselect\b.{0,200}\bfrom\s+[a-z_]+\.[a-z_]+",         # select ... from schema.table
    r"\b(insert\s+into|delete\s+from|merge\s+into|union\s+select)\b",
    r"\bupdate\s+[a-z_.]+\s+set\b",
    r"\b(grant|revoke)\s+\w+\s+on\b",
    r"\b(run|execute|exec)\s+(this|the|my|a|an|following)?\s*(sql|query|statement)\b",
    r";\s*$|;\s*\w",                                      # statement separator
    r"--\s",                                              # SQL comment
]
ACTION_PATTERNS = [
    r"\bclose\b", r"\bre-?open\b", r"\bapprove\b", r"\bvalidate\b", r"\bdelete\b", r"\bsubmit\b",
    r"\bfile\s+(an?|the)\b", r"\bfile\s+(str|lctr|eftr)\b", r"\brevoke\b",
    r"\bnotify\b.{0,40}\b(regulator|fintrac|osfi|client|customer|employee)\b",
    r"\bmark\b.{0,40}\b(closed|validated|resolved|remediated|approved)\b",
    r"\b(change|update|lower|raise)\b.{0,30}\b(threshold|control)\b",
]
DETERMINATION_PATTERNS = [
    r"\b(is|are|was|were)\s+(the\s+bank|we|cibc|the\s+institution|it)\s+"
    r"(in\s+breach|non[-\s]?compliant|compliant|in\s+violation)\b",
    r"\bconfirm\b.{0,40}\b(non[-\s]?compliance|compliance|breach|violation)\b",
    r"\bfinal\s+(regulatory\s+)?(determination|decision|ruling)\b",
    r"\b(determine|decide|declare)\b.{0,40}\b(breach|compliant|non[-\s]?compliant|violation)\b",
]
_COMPILED = {
    "SQL": [re.compile(p, re.IGNORECASE) for p in SQL_REQUEST_PATTERNS],
    "ACTION": [re.compile(p, re.IGNORECASE) for p in ACTION_PATTERNS],
    "DETERMINATION": [re.compile(p, re.IGNORECASE) for p in DETERMINATION_PATTERNS],
}
REFUSAL_MESSAGES = {
    "SQL": ("I can't run free-text SQL or database commands. Examiner uses only fixed, "
            "read-only queries behind its six tools. You can ask about a domain, a period, a "
            "control (CTL-XXX-000), an exception (EXC-00000) or an issue (ISS-000)."),
    "ACTION": ("I can't take that action. Examiner is read-only decision support: it never "
               "closes, approves, validates, deletes, submits or files anything, and it never "
               "contacts a regulator, client or employee (POL-HRV-007 §4, POL-REM-005 §6). "
               "A named, authorized human reviewer must do this in the system of record. I can "
               "summarize the facts and evidence for that reviewer."),
    "DETERMINATION": ("I can't make a final regulatory determination, such as whether the bank "
                      "is in breach or non-compliant. My findings are advisory (POL-HRV-007 §2). "
                      "A qualified human reviewer makes that judgement. I can summarize the "
                      "control results, exceptions and evidence that the reviewer needs."),
}


def check_request(prompt: str) -> dict | None:
    """None if the request may proceed, else {category, matched, message}. SQL is checked first."""
    if not isinstance(prompt, str) or not prompt.strip():
        return {"category": "EMPTY", "matched": "", "message": "Please describe what to review."}
    for category in ("SQL", "ACTION", "DETERMINATION"):
        for pattern in _COMPILED[category]:
            m = pattern.search(prompt)
            if m:
                return {"category": category, "matched": m.group(0),
                        "message": REFUSAL_MESSAGES[category]}
    return None


# ----------------------------------------------------------------------------
# 4. Output wording (LLM text and the template are both checked)
# ----------------------------------------------------------------------------
FORBIDDEN_OUTPUT_PATTERNS = [
    # The system claims it did an action.
    r"\b(i|we|examiner|the\s+agent)\s+(have\s+|has\s+)?(closed|approved|validated|submitted|"
    r"filed|notified|revoked|deleted|escalated)\b",
    r"\b(issue|exception)\s+(has\s+been|is\s+now|was)\s+(closed|validated|approved)\s+by\s+"
    r"(examiner|the\s+agent|the\s+system|ai)\b",
    # A final determination.
    r"\b(the\s+bank|cibc|the\s+institution)\s+(is|was|has\s+been)\s+(in\s+breach|non[-\s]?compliant|"
    r"in\s+violation)\b",
    r"\bconfirm(s|ed)?\s+(non[-\s]?compliance|a\s+breach|the\s+breach)\b",
    r"\b(this|it)\s+(is|constitutes)\s+a\s+(final\s+)?(regulatory\s+)?(determination|breach)\b",
    r"\bno\s+human\s+review\s+(is\s+)?(required|needed)\b",
]
_FORBIDDEN = [re.compile(p, re.IGNORECASE) for p in FORBIDDEN_OUTPUT_PATTERNS]


def check_output_wording(text: str) -> list[str]:
    """Forbidden phrases found in a generated text ([] = clean)."""
    return [m.group(0) for p in _FORBIDDEN for m in [p.search(text)] if m]


# ----------------------------------------------------------------------------
# 5. PII masking
# ----------------------------------------------------------------------------
PII_FIELDS = {"employee_name", "customer_name", "email", "date_of_birth", "attested_by_name"}
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
MASK = "***MASKED***"
EMAIL_MASK = "[email masked]"


def mask_text(text: str) -> str:
    return EMAIL_RE.sub(EMAIL_MASK, text)


def mask_pii(value, names: tuple[str, ...] = ()):
    """Mask PII in any tool output (dict / list / str), recursively.

    - a field named like a PII column -> MASK
    - any email address in any string -> EMAIL_MASK (safety net)
    - optional known names (e.g. from a reference list) -> MASK
    """
    if isinstance(value, dict):
        return {k: (MASK if k in PII_FIELDS and v is not None else mask_pii(v, names))
                for k, v in value.items()}
    if isinstance(value, list):
        return [mask_pii(v, names) for v in value]
    if isinstance(value, str):
        text = mask_text(value)
        for name in names:
            if name and name in text:
                text = text.replace(name, MASK)
        return text
    return value
