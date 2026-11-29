"""Batch scoring on Databricks: features table, MLflow model registry, score writes.

Called by notebooks/05_risk_scoring.py:
1. build_features()      gold exceptions -> features.exception_features (the 9 factors)
2. log_and_register()    MLflow run + Unity Catalog model version + alias "champion"
3. load_champion()       models:/<catalog>.ml.exception_risk_model@champion
4. write_scores()        ml.exception_risk_scores (MERGE on exception_id)
5. merge_scores_back()   risk_score + risk_band into gold_compliance_exceptions (status untouched)
"""

from __future__ import annotations

from ..datagen.common import to_tuples
from . import FEATURE_COLUMNS

SCORES_DDL = (
    "exception_id STRING, period STRING, control_id STRING, control_domain STRING, "
    "severity STRING, rule_score DOUBLE, ml_probability DOUBLE, risk_score DOUBLE, "
    "risk_band STRING, top_risk_factors ARRAY<STRING>, recommended_priority STRING, "
    "model_or_rule_version STRING, scoring_timestamp TIMESTAMP, human_review_required BOOLEAN"
)

SEVERITY_CASE = ("CASE {col} WHEN 'LOW' THEN 1 WHEN 'MEDIUM' THEN 2 "
                 "WHEN 'HIGH' THEN 3 WHEN 'CRITICAL' THEN 4 END")


def features_sql(cfg: dict) -> str:
    """One row per open exception, with the same 9 feature columns as ml.exception_training_set.

    - age_days           = as_of_date - date the exception was first created (>= 0)
    - bu_open_exceptions = open exceptions in the same business unit and period
    - days_overdue       = days overdue of the linked issue (0 if no link)
    """
    c = cfg["catalog"]
    as_of = cfg["as_of"].isoformat()  # a date object from load_config: safe in SQL
    return f"""
        SELECT e.exception_id, e.control_id, e.control_domain, e.period, e.severity,
               e.business_unit, e.linked_issue_id,
               CAST({SEVERITY_CASE.format(col='e.severity')} AS INT) AS severity_num,
               CAST(coalesce(e.impact_amount_cad, 0) AS DECIMAL(18,2)) AS impact_amount_cad,
               CAST({SEVERITY_CASE.format(col='c.severity')} AS INT) AS control_criticality_num,
               CAST(coalesce(e.repeat_count_12m, 0) AS INT) AS repeat_count_12m,
               CAST(greatest(datediff(DATE'{as_of}', to_date(e.created_at)), 0) AS INT) AS age_days,
               CAST(count(*) OVER (PARTITION BY e.business_unit, e.period) AS INT) AS bu_open_exceptions,
               CAST(coalesce(e.evidence_completeness, 0) AS DOUBLE) AS evidence_completeness,
               CAST(coalesce(i.days_overdue, 0) AS INT) AS days_overdue,
               CAST(e.detection_confidence AS DOUBLE) AS detection_confidence,
               current_timestamp() AS feature_timestamp
        FROM {c}.gold.gold_compliance_exceptions e
        JOIN {c}.silver.silver_control_catalogue c ON c.control_id = e.control_id
        LEFT JOIN {c}.silver.silver_compliance_issues i ON i.issue_id = e.linked_issue_id
        WHERE e.status IN ('OPEN', 'UNDER_REVIEW', 'ESCALATED')
    """


def build_features(spark, cfg: dict):
    """Write features.exception_features (full refresh of a small table) and return it."""
    target = f"{cfg['catalog']}.features.exception_features"
    df = spark.sql(features_sql(cfg))
    df.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(target)
    return spark.table(target)


# ----------------------------------------------------------------------------
# MLflow (the notebook sets the experiment and the registry URI first)
# ----------------------------------------------------------------------------
def log_and_register(trained: dict, model_cfg: dict, model_name: str, seed: int,
                     scoring_version: str) -> tuple[int, str]:
    """Log params, metrics and coefficients; register in UC; set the alias. (version, run_id)."""
    import mlflow
    from mlflow import MlflowClient
    from mlflow.models import infer_signature

    pipe, X_train = trained["pipeline"], trained["X_train"]
    with mlflow.start_run(run_name=f"exception_risk_lr_rules-{scoring_version}") as run:
        mlflow.log_params({
            "model_type": "StandardScaler + LogisticRegression",
            "C": model_cfg["C"], "test_size": model_cfg["test_size"], "seed": seed,
            "features": ",".join(FEATURE_COLUMNS), "label": model_cfg["label_column"],
            "positive_label": model_cfg["positive_label"], "rules_version": scoring_version,
        })
        mlflow.log_metrics(trained["metrics"])
        mlflow.log_dict({"intercept": trained["intercept"], "coefficients": trained["coefficients"],
                         "note": "Coefficients on standardized features (log-odds per 1 std dev)."},
                        "coefficients.json")
        signature = infer_signature(X_train, pipe.predict(X_train))
        # cloudpickle = the Databricks default; set explicitly so every MLflow version agrees.
        info = mlflow.sklearn.log_model(pipe, artifact_path="model", signature=signature,
                                        input_example=X_train.head(3),
                                        serialization_format="cloudpickle")
    version = mlflow.register_model(info.model_uri, model_name).version
    MlflowClient().set_registered_model_alias(model_name, model_cfg["alias"], version)
    return int(version), run.info.run_id


def load_champion(model_name: str, alias: str):
    """(sklearn pipeline, version) for models:/<name>@<alias>."""
    import mlflow
    from mlflow import MlflowClient

    model = mlflow.sklearn.load_model(f"models:/{model_name}@{alias}")
    version = MlflowClient().get_model_version_by_alias(model_name, alias).version
    return model, int(version)


# ----------------------------------------------------------------------------
# Writes
# ----------------------------------------------------------------------------
def write_scores(spark, cfg: dict, scores: list[dict]) -> None:
    """MERGE on exception_id: one current score per exception (history = Delta versions)."""
    target = f"{cfg['catalog']}.ml.exception_risk_scores"
    spark.sql(f"CREATE TABLE IF NOT EXISTS {target} ({SCORES_DDL}) USING DELTA "
              "COMMENT 'Hybrid risk score per exception. Advisory: human review always required'")
    if not scores:
        return
    spark.createDataFrame(to_tuples(scores, SCORES_DDL), SCORES_DDL).createOrReplaceTempView("src_scores")
    spark.sql(f"""
        MERGE INTO {target} t USING src_scores s ON t.exception_id = s.exception_id
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
    """)


def merge_scores_back(spark, cfg: dict) -> None:
    """Copy risk_score and risk_band to the exceptions. Only these 2 columns: never status."""
    c = cfg["catalog"]
    spark.sql(f"""
        MERGE INTO {c}.gold.gold_compliance_exceptions t
        USING {c}.ml.exception_risk_scores s ON t.exception_id = s.exception_id
        WHEN MATCHED THEN UPDATE SET t.risk_score = s.risk_score, t.risk_band = s.risk_band
    """)
