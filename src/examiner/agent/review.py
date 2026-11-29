"""Human review of an Examiner summary (POL-HRV-007 §3) — NOT an agent tool.

record_human_review() is deliberately outside the agent:
- it is not in guardrails.ALLOWED_TOOLS, so the orchestrator can never call it;
- a named human runs it (notebook 07, "human reviewer" cell) with a decision and a reason.

It changes only the review fields of ONE summary row: human_review_status, reviewer,
reviewed_at, review_comment. It does not close, validate or change any issue or exception:
approving a summary means "the reviewer accepts this analysis", nothing more.
"""

from __future__ import annotations

import json
import re

from ..monitoring import utc_now

DECISIONS = ("APPROVED", "REJECTED")
SUMMARY_ID_RE = re.compile(r"^SUM-\d{8}T\d{6}-[0-9a-f]{6}$")
REVIEWER_RE = re.compile(r"^[A-Za-z0-9._-]{3,64}$")


def validate_review(summary_id: str, reviewer: str, decision: str, comment: str,
                    agent_identity: str) -> None:
    """Raise ValueError for any input a human review must not accept."""
    if not isinstance(summary_id, str) or not SUMMARY_ID_RE.match(summary_id):
        raise ValueError(f"summary_id {summary_id!r} has an invalid format")
    if not isinstance(reviewer, str) or not REVIEWER_RE.match(reviewer):
        raise ValueError("reviewer must be a named user ID (3-64 letters, digits, . _ -)")
    if reviewer == agent_identity:
        raise ValueError("The agent cannot review its own output")
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}")
    if not isinstance(comment, str) or len(comment.strip()) < 5:
        raise ValueError("A short reason is required (POL-HRV-007 §3)")


def record_human_review(spark, catalog: str, summary_id: str, reviewer: str, decision: str,
                        comment: str, agent_identity: str = "examiner_agent") -> dict:
    """Set the review decision on a PENDING_REVIEW summary and audit it. Parameterized SQL only."""
    validate_review(summary_id, reviewer, decision, comment, agent_identity)
    table = f"{catalog}.gold.gold_examiner_summary"
    rows = spark.sql(f"SELECT human_review_status FROM {table} WHERE summary_id = :summary_id",
                     args={"summary_id": summary_id}).collect()
    if not rows:
        raise LookupError(f"{summary_id} not found")
    if rows[0]["human_review_status"] != "PENDING_REVIEW":
        raise ValueError(f"{summary_id} was already reviewed ({rows[0]['human_review_status']})")

    # reviewed_at is set by Spark (current_timestamp, session time zone UTC), not by a Python value.
    spark.sql(f"""
        UPDATE {table}
        SET human_review_status = :decision, reviewer = :reviewer,
            reviewed_at = current_timestamp(), review_comment = :comment
        WHERE summary_id = :summary_id AND human_review_status = 'PENDING_REVIEW'
    """, args={"decision": decision, "reviewer": reviewer, "comment": comment.strip(),
               "summary_id": summary_id})
    reviewed_at = spark.sql(f"SELECT reviewed_at FROM {table} WHERE summary_id = :summary_id",
                            args={"summary_id": summary_id}).first()[0]

    from .store import write_audit  # the review is audited like every agent step
    write_audit(spark, catalog, [{
        "request_id": "REQ-" + summary_id[4:], "step_no": None, "user_name": reviewer,
        "role": "human_reviewer", "prompt": None, "tool_name": "record_human_review",
        "tool_input": json.dumps({"summary_id": summary_id, "decision": decision}),
        "tool_output_hash": None, "latency_ms": 0, "status": decision, "error": None,
        "event_timestamp": utc_now()}])
    return {"summary_id": summary_id, "human_review_status": decision, "reviewer": reviewer,
            "reviewed_at": str(reviewed_at)}
