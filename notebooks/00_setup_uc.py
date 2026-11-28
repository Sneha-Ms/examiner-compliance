# Databricks notebook source
# MAGIC %md
# MAGIC # 00 · Setup Unity Catalog
# MAGIC Creates the catalog, the 9 schemas and the landing Volume.
# MAGIC
# MAGIC - Catalog name comes from `config/environment.yml` (ADR-002).
# MAGIC - If Free Edition does not allow `CREATE CATALOG`, set `catalog: workspace` in the config
# MAGIC   and run again. The 9 schema names stay the same.
# MAGIC - Safe to rerun: every statement uses `IF NOT EXISTS`.

# COMMAND ----------

import os
import sys

sys.path.append(os.path.abspath("../src"))

from examiner.config import load_config

dbutils.widgets.text("catalog", "", "Catalog (blank = config)")
cfg = load_config(overrides={"catalog": dbutils.widgets.get("catalog")})
catalog = cfg["catalog"]
print(f"Catalog: {catalog}")

# COMMAND ----------

# MAGIC %md ## 1. Catalog

# COMMAND ----------

existing = [r[0] for r in spark.sql("SHOW CATALOGS").collect()]
if catalog not in existing:
    try:
        spark.sql(f"CREATE CATALOG IF NOT EXISTS {catalog} "
                  "COMMENT 'Examiner compliance monitoring prototype (synthetic data only)'")
        print(f"Created catalog {catalog}")
    except Exception as e:
        raise RuntimeError(
            f"Cannot create catalog '{catalog}': {e}\n"
            "Fallback (ADR-002): set `catalog: workspace` in config/environment.yml and rerun."
        )
else:
    print(f"Catalog {catalog} already exists")

# COMMAND ----------

# MAGIC %md ## 2. Schemas (medallion layers + platform areas)

# COMMAND ----------

SCHEMA_COMMENTS = {
    "bronze": "Raw source data as delivered, with ingestion metadata and quarantine",
    "silver": "Typed, standardized, de-duplicated data with lineage columns",
    "gold": "Compliance data products: test results, exceptions, evidence, dashboard, summaries",
    "controls": "Control engine run state and rule snapshots",
    "features": "Feature tables for exception risk scoring",
    "ml": "Training set, risk scores and the registered risk model",
    "serving": "Policy chunks and the vector index for RAG; agent views",
    "monitoring": "Pipeline runs, agent audit log, evaluation results, notifications",
    "reference": "Lookups, pinned IDs and the landing Volume",
}

for schema in cfg["schemas"]:
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS {catalog}.{schema} "
              f"COMMENT '{SCHEMA_COMMENTS.get(schema, '')}'")
    print(f"Schema ready: {catalog}.{schema}")

# COMMAND ----------

# MAGIC %md ## 3. Landing Volume (source files, policies, stream checkpoints)

# COMMAND ----------

volume_schema, volume_name = cfg["landing_volume"].split(".")
spark.sql(f"CREATE VOLUME IF NOT EXISTS {catalog}.{volume_schema}.{volume_name} "
          "COMMENT 'Landing zone for synthetic source files and policy documents'")
print(f"Volume ready: {cfg['landing_path']}")

# COMMAND ----------

display(spark.sql(f"SHOW SCHEMAS IN {catalog}"))
