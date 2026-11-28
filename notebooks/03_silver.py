# Databricks notebook source
# MAGIC %md
# MAGIC # 03 · Silver
# MAGIC Bronze → 6 Silver tables: types, CAD amounts, standard codes, joins, business rules,
# MAGIC de-duplication (latest version wins) and lineage columns.
# MAGIC
# MAGIC Each table: `transform_<table>()` then the generic `merge_latest()` (MERGE on the
# MAGIC business key; update only when something changed → a rerun writes nothing).
# MAGIC
# MAGIC Logic: `src/examiner/transform/silver.py`.

# COMMAND ----------

import os
import sys

sys.path.append(os.path.abspath("../src"))

from examiner.config import load_config
from examiner.monitoring import log_step, new_run_id, utc_now
from examiner.schemas import DATASETS
from examiner.transform import silver

for name in ("catalog", "as_of_date", "period"):
    dbutils.widgets.text(name, "", f"{name} (blank = config)")
cfg = load_config(overrides={n: dbutils.widgets.get(n) for n in ("catalog", "as_of_date", "period")})
catalog, as_of = cfg["catalog"], cfg["as_of"]
spark.conf.set("spark.sql.session.timeZone", "UTC")
run_id = new_run_id("03_silver")
print(f"catalog={catalog}  as_of_date={as_of}  run_id={run_id}")


def bronze_df(dataset):
    return spark.table(f"{catalog}.bronze.bronze_{dataset}")


def build(dataset, silver_df):
    """MERGE one Silver table and log the step."""
    started = utc_now()
    target = f"{catalog}.silver.silver_{dataset}"
    try:
        result = silver.merge_latest(silver_df, target, DATASETS[dataset]["business_key"])
        rows = spark.table(target).count()
        log_step(spark, catalog, run_id, f"silver_{dataset}", "SUCCESS",
                 bronze_df(dataset).count(), rows, started)
        print(f"{target}: {rows} rows  (inserted={result['inserted']}, updated={result['updated']})")
    except Exception as e:
        log_step(spark, catalog, run_id, f"silver_{dataset}", "FAILED", None, None, started, str(e)[:1000])
        raise

# COMMAND ----------

# MAGIC %md ## 1. Build the Silver tables
# MAGIC Order matters: transactions join to `silver_customer_account` (orphan flag).

# COMMAND ----------

build("customer_account", silver.transform_customer_account(bronze_df("customer_account"), as_of))

build("transaction", silver.transform_transaction(
    bronze_df("transaction"),
    spark.table(f"{catalog}.reference.fx_rates"),
    spark.table(f"{catalog}.silver.silver_customer_account")))

build("employee_access", silver.transform_employee_access(bronze_df("employee_access"), as_of))

build("regulatory_reporting", silver.transform_regulatory_reporting(
    bronze_df("regulatory_reporting"), spark.table(f"{catalog}.reference.report_calendar"), as_of))

build("control_catalogue", silver.transform_control_catalogue(bronze_df("control_catalogue")))

build("compliance_issues", silver.transform_compliance_issues(bronze_df("compliance_issues"), as_of))

# COMMAND ----------

# MAGIC %md ## 2. Checks
# MAGIC De-duplication: Bronze rows vs Silver rows. TXN-50090: the correction from drop 2 wins.

# COMMAND ----------

display(spark.sql(f"""
    SELECT transaction_id, status, bronze_batch_id, is_late_arriving
    FROM {catalog}.silver.silver_transaction WHERE transaction_id = 'TXN-50090'
"""))

# COMMAND ----------

# MAGIC %md Late arrivals, orphans and data-quality flags

# COMMAND ----------

display(spark.sql(f"""
    SELECT 'late_arriving' AS check_name, count(*) AS row_count
    FROM {catalog}.silver.silver_transaction WHERE is_late_arriving
    UNION ALL
    SELECT 'orphan_transactions', count(*) FROM {catalog}.silver.silver_transaction WHERE is_orphan
    UNION ALL
    SELECT 'dormant_derived_accounts', count(*) FROM {catalog}.silver.silver_customer_account WHERE is_dormant_derived
    UNION ALL
    SELECT 'overdue_issues', count(*) FROM {catalog}.silver.silver_compliance_issues WHERE is_overdue
"""))

# COMMAND ----------

display(spark.sql(f"""
    SELECT 'silver_transaction' AS table_name, flag, count(*) AS row_count
    FROM {catalog}.silver.silver_transaction LATERAL VIEW explode(dq_flags) f AS flag
    GROUP BY flag
    UNION ALL
    SELECT 'silver_customer_account', flag, count(*)
    FROM {catalog}.silver.silver_customer_account LATERAL VIEW explode(dq_flags) f AS flag
    GROUP BY flag
    UNION ALL
    SELECT 'silver_regulatory_reporting', flag, count(*)
    FROM {catalog}.silver.silver_regulatory_reporting LATERAL VIEW explode(dq_flags) f AS flag
    GROUP BY flag
"""))

# COMMAND ----------

# MAGIC %md Planted remediation items (PS-07 / PS-08)

# COMMAND ----------

display(spark.sql(f"""
    SELECT issue_id, control_id, issue_status, validation_status, target_remediation_date,
           is_overdue, days_overdue, closed_by
    FROM {catalog}.silver.silver_compliance_issues
    WHERE issue_id IN ('ISS-301', 'ISS-305')
"""))
