"""monitoring.pipeline_runs: one row per pipeline step (for the Examiner Platform dashboard)."""

from __future__ import annotations

from datetime import datetime, timezone

PIPELINE_RUNS_DDL = (
    "run_id STRING, step STRING, status STRING, rows_in BIGINT, rows_out BIGINT, "
    "started_at TIMESTAMP, ended_at TIMESTAMP, error STRING"
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_run_id(notebook: str) -> str:
    """e.g. 02_bronze-20261202T081500"""
    return f"{notebook}-{utc_now():%Y%m%dT%H%M%S}"


def log_step(spark, catalog: str, run_id: str, step: str, status: str,
             rows_in: int | None, rows_out: int | None, started_at: datetime,
             error: str | None = None) -> None:
    """Append one row. Append-only: the table is the run history."""
    row = [(run_id, step, status, rows_in, rows_out, started_at, utc_now(), error)]
    (spark.createDataFrame(row, PIPELINE_RUNS_DDL)
     .write.format("delta").mode("append")
     .saveAsTable(f"{catalog}.monitoring.pipeline_runs"))
