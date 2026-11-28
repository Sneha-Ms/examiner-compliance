# Databricks notebook source
# MAGIC %md
# MAGIC # 02 · Bronze ingestion
# MAGIC Landing files → 6 Bronze Delta tables + `bronze_quarantine`.
# MAGIC
# MAGIC - Every row gets `ingestion_timestamp, batch_id, source_file, source_system, record_hash`.
# MAGIC - Bad rows (missing key, bad date, bad amount) go to quarantine with an `error_reason`.
# MAGIC - MERGE on `record_hash`: exact duplicates are not inserted twice; a rerun inserts nothing.
# MAGIC - Transactions: Auto Loader + `trigger(availableNow=True)` — reads only new files, then stops.
# MAGIC - The other 5 datasets: plain batch read of the folder + the same MERGE.
# MAGIC
# MAGIC Logic: `src/examiner/ingest/bronze.py`.

# COMMAND ----------

import os
import sys

sys.path.append(os.path.abspath("../src"))

from examiner.config import load_config
from examiner.ingest import bronze
from examiner.monitoring import log_step, new_run_id, utc_now
from examiner.schemas import BATCH_DATASETS

for name in ("catalog", "as_of_date", "period"):
    dbutils.widgets.text(name, "", f"{name} (blank = config)")
cfg = load_config(overrides={n: dbutils.widgets.get(n) for n in ("catalog", "as_of_date", "period")})
catalog = cfg["catalog"]
spark.conf.set("spark.sql.session.timeZone", "UTC")  # all timestamps in UTC
run_id = new_run_id("02_bronze")
print(f"catalog={catalog}  run_id={run_id}")


def table_count(name):
    full = f"{catalog}.bronze.{name}"
    return spark.table(full).count() if spark.catalog.tableExists(full) else 0

# COMMAND ----------

# MAGIC %md ## 1. Batch datasets

# COMMAND ----------

for dataset in BATCH_DATASETS:
    started = utc_now()
    try:
        counts = bronze.load_batch_dataset(spark, cfg, dataset)
        log_step(spark, catalog, run_id, f"bronze_{dataset}", "SUCCESS",
                 counts["read"], counts["inserted"], started)
        print(f"{dataset:22s} read={counts['read']:5d}  inserted={counts['inserted']:5d}  "
              f"quarantined={counts['quarantined']:3d}")
    except Exception as e:
        log_step(spark, catalog, run_id, f"bronze_{dataset}", "FAILED", None, None, started, str(e)[:1000])
        raise

# COMMAND ----------

# MAGIC %md ## 2. Transactions: Auto Loader (incremental, `availableNow`)

# COMMAND ----------

started = utc_now()
before = table_count("bronze_transaction")
try:
    bronze.load_transactions_stream(spark, cfg)
    after = table_count("bronze_transaction")
    log_step(spark, catalog, run_id, "bronze_transaction", "SUCCESS", None, after - before, started)
    print(f"bronze_transaction: {before} -> {after} rows (+{after - before})")
except Exception as e:
    log_step(spark, catalog, run_id, "bronze_transaction", "FAILED", None, None, started, str(e)[:1000])
    raise

# COMMAND ----------

# MAGIC %md ## 3. Check: row counts per table and batch

# COMMAND ----------

display(spark.sql(f"""
    SELECT 'bronze_transaction' AS table_name, batch_id, count(*) AS row_count
    FROM {catalog}.bronze.bronze_transaction GROUP BY batch_id
    UNION ALL
    SELECT 'bronze_customer_account', batch_id, count(*) FROM {catalog}.bronze.bronze_customer_account GROUP BY batch_id
    UNION ALL
    SELECT 'bronze_employee_access', batch_id, count(*) FROM {catalog}.bronze.bronze_employee_access GROUP BY batch_id
    UNION ALL
    SELECT 'bronze_regulatory_reporting', batch_id, count(*) FROM {catalog}.bronze.bronze_regulatory_reporting GROUP BY batch_id
    UNION ALL
    SELECT 'bronze_control_catalogue', batch_id, count(*) FROM {catalog}.bronze.bronze_control_catalogue GROUP BY batch_id
    UNION ALL
    SELECT 'bronze_compliance_issues', batch_id, count(*) FROM {catalog}.bronze.bronze_compliance_issues GROUP BY batch_id
    ORDER BY table_name, batch_id
"""))

# COMMAND ----------

# MAGIC %md ## 4. Check: quarantine (malformed rows)

# COMMAND ----------

display(spark.sql(f"""
    SELECT source_table, error_reason, count(*) AS row_count
    FROM {catalog}.bronze.bronze_quarantine
    GROUP BY source_table, error_reason ORDER BY source_table, row_count DESC
"""))
