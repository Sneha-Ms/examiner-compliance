"""Gold dashboard table and model metrics for 08_gold_governance (REQ-G04, REQ-V06, REQ-V07).

1. gold.gold_compliance_dashboard (dashboard_sql + write_dashboard)
   Grain: one row per period x control x business unit, plus one 'ALL' row per period x control.
   - 'ALL' rows carry the control-level measures: controls_evaluated = 1, controls_failed (0/1),
     exception_rate (from the latest test result), and the totals of the control.
   - Business-unit rows carry the exception measures of that unit. controls_evaluated and
     controls_failed are 0 there (a control is tested once, not per unit) and exception_rate
     is NULL (there is no population per unit).
   Dashboards filter business_unit = 'ALL' for control widgets and <> 'ALL' for unit widgets.
   Inputs: latest test results, exceptions, risk scores, evidence, issues.
   - repeat   = repeat_count_12m >= 1
   - overdue  = the linked issue has is_overdue = TRUE
   - trend    = exception_count - the same row of the previous month (NULL if that month was
                not tested)
   Written with replaceWhere on the periods, so a rerun replaces the same rows (idempotent).

2. monitoring.model_metrics (model_metrics_rows + write_model_metrics)
   One row per registered version of ml.exception_risk_model, read with MlflowClient:
   the metrics of the MLflow run behind each version, and which version has the alias.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from .datagen.common import to_tuples

DASHBOARD_DDL = (
    "period STRING, control_domain STRING, business_unit STRING, control_id STRING, "
    "controls_evaluated INT, controls_failed INT, exception_count BIGINT, exception_rate DOUBLE, "
    "critical_count BIGINT, high_count BIGINT, high_risk_count BIGINT, "
    "repeat_exception_count BIGINT, open_issue_count BIGINT, overdue_remediation_count BIGINT, "
    "avg_evidence_completeness DOUBLE, prev_period_exception_count BIGINT, trend_delta BIGINT"
)
DASHBOARD_COLUMNS = [c.split()[0] for c in DASHBOARD_DDL.split(", ")]

MODEL_METRICS_DDL = (
    "model_name STRING, version INT, run_id STRING, is_champion BOOLEAN, alias STRING, "
    "test_auc DOUBLE, cv_auc_mean DOUBLE, cv_auc_std DOUBLE, top_k INT, precision_at_k DOUBLE, "
    "recall_at_k DOUBLE, train_rows INT, test_rows INT, registered_at TIMESTAMP, captured_at TIMESTAMP"
)

PERIOD_RE = re.compile(r"^\d{4}-\d{2}$")


def _periods_sql(periods: list[str]) -> str:
    """"'2026-10', '2026-11'" after a format check (the values go into SQL text)."""
    for p in periods:
        if not PERIOD_RE.match(p):
            raise ValueError(f"Invalid period {p!r}")
    return ", ".join(f"'{p}'" for p in periods)


def dashboard_sql(catalog: str, periods: list[str]) -> str:
    """SELECT for gold_compliance_dashboard, for the given periods (columns = DASHBOARD_DDL)."""
    c = catalog
    return f"""
    WITH tests AS (      -- latest result per control and period (all periods: the trend needs the month before)
        SELECT period, control_id, control_domain, exception_rate, test_status
        FROM {c}.gold.gold_control_test_results WHERE is_latest
    ),
    ev AS (              -- evidence completeness per exception, from the evidence rows
        SELECT exception_id, max(evidence_completeness) AS evidence_completeness
        FROM {c}.gold.gold_compliance_evidence GROUP BY exception_id
    ),
    exc AS (             -- one row per exception: risk band, repeat, evidence, linked issue
        SELECT e.period, e.control_id, coalesce(e.business_unit, 'UNASSIGNED') AS business_unit,
               e.severity,
               coalesce(s.risk_band, e.risk_band) AS risk_band,
               coalesce(e.repeat_count_12m, 0) >= 1 AS is_repeat,
               coalesce(ev.evidence_completeness, e.evidence_completeness) AS evidence_completeness,
               CASE WHEN i.issue_status NOT IN ('VALIDATED', 'CLOSED') THEN i.issue_id END AS open_issue_id,
               coalesce(i.is_overdue, FALSE) AS linked_issue_overdue
        FROM {c}.gold.gold_compliance_exceptions e
        LEFT JOIN {c}.ml.exception_risk_scores s ON s.exception_id = e.exception_id
        LEFT JOIN ev ON ev.exception_id = e.exception_id
        LEFT JOIN {c}.silver.silver_compliance_issues i ON i.issue_id = e.linked_issue_id
    ),
    by_bu AS (           -- exception measures per business unit, and the control total ('ALL')
        SELECT period, control_id,
               CASE WHEN grouping(business_unit) = 1 THEN 'ALL' ELSE business_unit END AS business_unit,
               count(*) AS exception_count,
               sum(CASE WHEN severity = 'CRITICAL' THEN 1 ELSE 0 END) AS critical_count,
               sum(CASE WHEN severity = 'HIGH' THEN 1 ELSE 0 END) AS high_count,
               sum(CASE WHEN risk_band IN ('Critical', 'High') THEN 1 ELSE 0 END) AS high_risk_count,
               sum(CASE WHEN is_repeat THEN 1 ELSE 0 END) AS repeat_exception_count,
               count(DISTINCT open_issue_id) AS open_issue_count,
               sum(CASE WHEN linked_issue_overdue THEN 1 ELSE 0 END) AS overdue_remediation_count,
               avg(evidence_completeness) AS avg_evidence_completeness
        FROM exc
        GROUP BY GROUPING SETS ((period, control_id, business_unit), (period, control_id))
    ),
    dash_rows AS (
        -- 'ALL' row: one per tested control, also when it has no exceptions (a PASS)
        SELECT t.period, t.control_domain, 'ALL' AS business_unit, t.control_id,
               1 AS controls_evaluated, CASE WHEN t.test_status = 'FAIL' THEN 1 ELSE 0 END AS controls_failed,
               coalesce(b.exception_count, 0) AS exception_count, t.exception_rate,
               coalesce(b.critical_count, 0) AS critical_count, coalesce(b.high_count, 0) AS high_count,
               coalesce(b.high_risk_count, 0) AS high_risk_count,
               coalesce(b.repeat_exception_count, 0) AS repeat_exception_count,
               coalesce(b.open_issue_count, 0) AS open_issue_count,
               coalesce(b.overdue_remediation_count, 0) AS overdue_remediation_count,
               b.avg_evidence_completeness
        FROM tests t
        LEFT JOIN by_bu b ON b.period = t.period AND b.control_id = t.control_id AND b.business_unit = 'ALL'
        UNION ALL
        -- business-unit rows: exception measures only
        SELECT b.period, t.control_domain, b.business_unit, b.control_id,
               0, 0, b.exception_count, CAST(NULL AS DOUBLE),
               b.critical_count, b.high_count, b.high_risk_count, b.repeat_exception_count,
               b.open_issue_count, b.overdue_remediation_count, b.avg_evidence_completeness
        FROM by_bu b
        JOIN tests t ON t.period = b.period AND t.control_id = b.control_id
        WHERE b.business_unit <> 'ALL'
    )
    SELECT r.period, r.control_domain, r.business_unit, r.control_id,
           CAST(r.controls_evaluated AS INT) AS controls_evaluated,
           CAST(r.controls_failed AS INT) AS controls_failed,
           CAST(r.exception_count AS BIGINT) AS exception_count,
           CAST(r.exception_rate AS DOUBLE) AS exception_rate,
           CAST(r.critical_count AS BIGINT) AS critical_count,
           CAST(r.high_count AS BIGINT) AS high_count,
           CAST(r.high_risk_count AS BIGINT) AS high_risk_count,
           CAST(r.repeat_exception_count AS BIGINT) AS repeat_exception_count,
           CAST(r.open_issue_count AS BIGINT) AS open_issue_count,
           CAST(r.overdue_remediation_count AS BIGINT) AS overdue_remediation_count,
           CAST(round(r.avg_evidence_completeness, 4) AS DOUBLE) AS avg_evidence_completeness,
           -- previous month: NULL if that month was not tested, else its count (0 if none)
           CAST(CASE WHEN pt.control_id IS NULL THEN NULL ELSE coalesce(p.exception_count, 0) END AS BIGINT)
               AS prev_period_exception_count,
           CAST(CASE WHEN pt.control_id IS NULL THEN NULL
                     ELSE r.exception_count - coalesce(p.exception_count, 0) END AS BIGINT) AS trend_delta
    FROM dash_rows r
    LEFT JOIN tests pt
           ON pt.control_id = r.control_id
          AND pt.period = date_format(add_months(to_date(concat(r.period, '-01')), -1), 'yyyy-MM')
    LEFT JOIN dash_rows p
           ON p.control_id = r.control_id AND p.business_unit = r.business_unit AND p.period = pt.period
    WHERE r.period IN ({_periods_sql(periods)})
    """


def write_dashboard(spark, catalog: str, periods: list[str]) -> int:
    """Replace the rows of these periods (replaceWhere). Returns the number of rows written."""
    target = f"{catalog}.gold.gold_compliance_dashboard"
    spark.sql(f"CREATE TABLE IF NOT EXISTS {target} ({DASHBOARD_DDL}) USING DELTA "
              "COMMENT 'Compliance dashboard: one row per period, control and business unit (+ ALL)'")
    df = spark.sql(dashboard_sql(catalog, periods)).select(*DASHBOARD_COLUMNS)
    (df.write.format("delta").mode("overwrite")
     .option("replaceWhere", f"period IN ({_periods_sql(periods)})")
     .saveAsTable(target))
    return spark.table(target).where(f"period IN ({_periods_sql(periods)})").count()


# ----------------------------------------------------------------------------
# Model metrics (MLflow model registry in Unity Catalog)
# ----------------------------------------------------------------------------
def model_metrics_rows(client, model_name: str, alias: str, top_k: int) -> list[dict]:
    """One row per registered model version, newest first.

    client: an mlflow.MlflowClient (registry URI databricks-uc). The metric names are the ones
    05_risk_scoring logs (scoring/model.py: test_auc, cv_auc_mean, precision_at_<k>, ...).
    """
    try:
        champion = int(client.get_model_version_by_alias(model_name, alias).version)
    except Exception:  # noqa: BLE001 — no alias yet
        champion = None
    captured = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = []
    for v in client.search_model_versions(f"name='{model_name}'"):
        metrics = client.get_run(v.run_id).data.metrics if v.run_id else {}
        get = metrics.get
        version = int(v.version)
        rows.append({
            "model_name": model_name, "version": version, "run_id": v.run_id,
            "is_champion": version == champion, "alias": alias if version == champion else None,
            "test_auc": get("test_auc"), "cv_auc_mean": get("cv_auc_mean"), "cv_auc_std": get("cv_auc_std"),
            "top_k": top_k, "precision_at_k": get(f"precision_at_{top_k}"),
            "recall_at_k": get(f"recall_at_{top_k}"),
            "train_rows": int(get("train_rows")) if get("train_rows") is not None else None,
            "test_rows": int(get("test_rows")) if get("test_rows") is not None else None,
            "registered_at": datetime.fromtimestamp(v.creation_timestamp / 1000, timezone.utc).replace(tzinfo=None),
            "captured_at": captured,
        })
    return sorted(rows, key=lambda r: -r["version"])


def write_model_metrics(spark, catalog: str, rows: list[dict]) -> None:
    """Full refresh of a small table: the registry is the source of truth (idempotent)."""
    target = f"{catalog}.monitoring.model_metrics"
    (spark.createDataFrame(to_tuples(rows, MODEL_METRICS_DDL), MODEL_METRICS_DDL)
     .write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(target))
