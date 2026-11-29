# Databricks notebook source
# MAGIC %md
# MAGIC # 05 · Risk scoring
# MAGIC Hybrid score per open exception (ADR-007, `controls_spec.md` §4):
# MAGIC `risk_score = 0.6 × rule_score + 0.4 × 100 × p_confirm`
# MAGIC
# MAGIC 1. `features.exception_features`: the 9 factors (same names as `ml.exception_training_set`)
# MAGIC 2. Rule score: transparent weights from `config/scoring.yml` (`src/examiner/scoring/rules.py`)
# MAGIC 3. Model: StandardScaler + LogisticRegression on synthetic reviewer outcomes; MLflow tracking;
# MAGIC    Unity Catalog model `<catalog>.ml.exception_risk_model`, alias `champion`
# MAGIC 4. Score with the champion → `ml.exception_risk_scores` → `risk_score`, `risk_band` on the exceptions
# MAGIC
# MAGIC The score only ranks work for reviewers. `human_review_required` is always TRUE and this
# MAGIC notebook never changes an exception status.

# COMMAND ----------

import os
import sys

sys.path.append(os.path.abspath("../src"))

import mlflow

from examiner.config import load_config
from examiner.monitoring import log_step, new_run_id, utc_now
from examiner.scoring import FEATURE_COLUMNS, batch, model
from examiner.scoring.rules import load_scoring_config, score_exception

for name in ("catalog", "as_of_date", "period"):
    dbutils.widgets.text(name, "", f"{name} (blank = config)")
dbutils.widgets.dropdown("train_model", "true", ["true", "false"], "Train + register a new model version")

cfg = load_config(overrides={n: dbutils.widgets.get(n) for n in ("catalog", "as_of_date", "period")})
catalog, period = cfg["catalog"], cfg["period"]
spark.conf.set("spark.sql.session.timeZone", "UTC")
scoring = load_scoring_config()
model_cfg = scoring["model"]
model_name = f"{catalog}.ml.{model_cfg['name']}"
run_id = new_run_id("05_risk_scoring")
print(f"catalog={catalog}  as_of_date={cfg['as_of_date']}  model={model_name}@{model_cfg['alias']}")

# COMMAND ----------

# MAGIC %md ## 1. Features (one row per open exception)

# COMMAND ----------

started = utc_now()
features = batch.build_features(spark, cfg)
display(features.select("exception_id", "control_id", "period", *FEATURE_COLUMNS)
        .orderBy("period", "control_id", "exception_id"))

# COMMAND ----------

# MAGIC %md ## 2. Train the model and track it in MLflow (Unity Catalog registry)

# COMMAND ----------

user = spark.sql("SELECT current_user()").first()[0]
mlflow.set_experiment(f"/Users/{user}/{model_cfg['experiment']}")
mlflow.set_registry_uri("databricks-uc")

if dbutils.widgets.get("train_model") == "true":
    training = spark.table(f"{catalog}.ml.exception_training_set").toPandas()
    trained = model.train(training, model_cfg, seed=cfg["seed"])
    for k, v in trained["metrics"].items():
        print(f"{k:22s} {v:.4f}")
    print("Coefficients (standardized):")
    for c in trained["coefficients"]:
        print(f"  {c['feature']:24s} {c['coefficient']:+.3f}")
    version, mlflow_run_id = batch.log_and_register(trained, model_cfg, model_name, cfg["seed"], scoring["version"])
    print(f"Registered {model_name} version {version} (run {mlflow_run_id}); alias {model_cfg['alias']} -> v{version}")

# COMMAND ----------

# MAGIC %md ## 3. Score with the champion model (small pandas DataFrame, no Spark UDF)

# COMMAND ----------

champion, champion_version = batch.load_champion(model_name, model_cfg["alias"])
version_label = f"rules-{scoring['version']} + model-v{champion_version}"

rows = features.toPandas()
probabilities = model.predict_confirm_probability(champion, rows)
scored_at = utc_now()
scores = []
for record, p in zip(rows.to_dict("records"), probabilities):
    s = score_exception(record, p, record["severity"], scoring)
    scores.append({**s, "exception_id": record["exception_id"], "period": record["period"],
                   "control_id": record["control_id"], "control_domain": record["control_domain"],
                   "severity": record["severity"], "model_or_rule_version": version_label,
                   "scoring_timestamp": scored_at})

batch.write_scores(spark, cfg, scores)
batch.merge_scores_back(spark, cfg)
log_step(spark, catalog, run_id, "risk_scoring", "SUCCESS", len(rows), len(scores), started)
print(f"Scored {len(scores)} exceptions with {version_label}")

# COMMAND ----------

display(spark.sql(f"""
    SELECT s.exception_id, s.control_id, e.entity_id, s.period, s.severity, s.rule_score,
           s.ml_probability, s.risk_score, s.risk_band, s.recommended_priority,
           s.top_risk_factors, s.model_or_rule_version, s.human_review_required
    FROM {catalog}.ml.exception_risk_scores s
    JOIN {catalog}.gold.gold_compliance_exceptions e USING (exception_id)
    WHERE s.period = '{period}' ORDER BY s.risk_score DESC
"""))

# COMMAND ----------

# MAGIC %md ## 4. Check: EXC-10025 has the highest risk score in the ACCESS domain for 2026-11

# COMMAND ----------

if period == "2026-11":
    access = spark.sql(f"""
        SELECT exception_id, risk_score, risk_band, status FROM {catalog}.gold.gold_compliance_exceptions
        WHERE control_domain = 'ACCESS' AND period = '2026-11' ORDER BY risk_score DESC
    """).collect()
    top = access[0]
    assert top["exception_id"] == "EXC-10025", f"Top ACCESS exception is {top['exception_id']}"
    assert top["risk_band"] in ("Critical", "High")  # CRITICAL severity floor
    assert all(r["status"] in ("OPEN", "UNDER_REVIEW", "ESCALATED") for r in access)
    assert spark.sql(f"SELECT count(*) FROM {catalog}.ml.exception_risk_scores "
                     "WHERE NOT human_review_required").first()[0] == 0
    print(f"OK: EXC-10025 is the top ACCESS exception (risk_score {top['risk_score']}, {top['risk_band']}); "
          f"next: {access[1]['exception_id']} ({access[1]['risk_score']}).")
