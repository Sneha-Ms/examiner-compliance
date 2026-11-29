"""Spark writes for the agent: audit log, summary, eval results.

The tools cannot reach these functions: only the notebook calls them, after a run.
- monitoring.agent_audit_log     append (one row per step: request, tool calls, LLM, response)
- gold.gold_examiner_summary     MERGE on summary_id, insert only (status PENDING_REVIEW)
- monitoring.agent_eval_results  append (one row per eval case per run)
"""

from __future__ import annotations

from ..datagen.common import to_tuples

AUDIT_DDL = (
    "request_id STRING, step_no INT, user_name STRING, role STRING, prompt STRING, "
    "tool_name STRING, tool_input STRING, tool_output_hash STRING, latency_ms BIGINT, "
    "status STRING, error STRING, event_timestamp TIMESTAMP"
)
SUMMARY_DDL = (
    "summary_id STRING, request_id STRING, requested_by STRING, review_scope STRING, "
    "controls_evaluated STRING, key_findings STRING, high_risk_exceptions STRING, "
    "evidence_summary STRING, applicable_policies STRING, remediation_status STRING, "
    "evidence_gaps STRING, recommended_follow_up STRING, human_review_status STRING, "
    "reviewer STRING, reviewed_at TIMESTAMP, review_comment STRING, citations ARRAY<STRING>, "
    "model_version STRING, generation STRING, generated_at TIMESTAMP, full_response_text STRING"
)
AGENT_EVAL_DDL = (
    "run_id STRING, case_id STRING, case_type STRING, scenario STRING, role STRING, "
    "expected_behaviour STRING, actual STRING, checks STRING, pass_fail STRING, "
    "request_id STRING, latency_ms BIGINT, generation STRING, evaluated_at TIMESTAMP"
)


def _ensure(spark, table: str, ddl: str, comment: str) -> None:
    spark.sql(f"CREATE TABLE IF NOT EXISTS {table} ({ddl}) USING DELTA COMMENT '{comment}'")


def write_audit(spark, catalog: str, rows: list[dict]) -> None:
    table = f"{catalog}.monitoring.agent_audit_log"
    _ensure(spark, table, AUDIT_DDL, "Examiner agent audit log: prompts, tool calls, hashes, latency")
    if rows:
        (spark.createDataFrame(to_tuples(rows, AUDIT_DDL), AUDIT_DDL)
         .write.format("delta").mode("append").saveAsTable(table))


def write_summary(spark, catalog: str, row: dict) -> None:
    """Insert the summary once (rerun-safe). The agent never updates it: only review.py does."""
    if row["human_review_status"] != "PENDING_REVIEW" or row.get("reviewer") is not None:
        raise ValueError("The agent writes summaries only as PENDING_REVIEW, without a reviewer")
    table = f"{catalog}.gold.gold_examiner_summary"
    _ensure(spark, table, SUMMARY_DDL, "Examiner review summaries. Human review required before use")
    spark.createDataFrame(to_tuples([row], SUMMARY_DDL), SUMMARY_DDL).createOrReplaceTempView("src_summary")
    spark.sql(f"""
        MERGE INTO {table} t USING src_summary s ON t.summary_id = s.summary_id
        WHEN NOT MATCHED THEN INSERT *
    """)


def write_agent_eval(spark, catalog: str, rows: list[dict], run_id: str, evaluated_at) -> None:
    table = f"{catalog}.monitoring.agent_eval_results"
    _ensure(spark, table, AGENT_EVAL_DDL, "Examiner agent evaluation results, one row per case per run")
    full = [{**r, "run_id": run_id, "evaluated_at": evaluated_at} for r in rows]
    (spark.createDataFrame(to_tuples(full, AGENT_EVAL_DDL), AGENT_EVAL_DDL)
     .write.format("delta").mode("append").saveAsTable(table))
