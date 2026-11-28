# Databricks notebook source
# MAGIC %md
# MAGIC # 01 · Generate synthetic data
# MAGIC Writes the synthetic source files to the landing Volume, and the reference and
# MAGIC ML training tables straight to Delta. All data is synthetic (seed 42, reproducible).
# MAGIC
# MAGIC **Demo flow**
# MAGIC 1. `drop = 1` → run `02_bronze`, `03_silver` (rerun `02_bronze`: no counts change)
# MAGIC 2. `drop = 2` → run `02_bronze`, `03_silver` (only new rows; TXN-50090 becomes COMPLETED)
# MAGIC
# MAGIC `reset = true` deletes the landing files, the stream checkpoint and the Bronze/Silver
# MAGIC tables first (clean demo restart). The generator logic is in `src/examiner/datagen/`.

# COMMAND ----------

import os
import shutil
import sys

sys.path.append(os.path.abspath("../src"))

from examiner.config import load_config
from examiner.datagen import REFERENCE_DDL, TRAINING_DDL, generate_all, write_landing_files
from examiner.datagen.common import to_tuples
from examiner.schemas import DATASETS

dbutils.widgets.text("catalog", "", "Catalog (blank = config)")
dbutils.widgets.dropdown("drop", "1", ["1", "2"], "Transaction file drop")
dbutils.widgets.dropdown("reset", "false", ["false", "true"], "Reset landing + Bronze/Silver")

cfg = load_config(overrides={"catalog": dbutils.widgets.get("catalog")})
catalog = cfg["catalog"]
drop = int(dbutils.widgets.get("drop"))
reset = dbutils.widgets.get("reset") == "true"
print(f"catalog={catalog}  drop={drop}  reset={reset}  landing={cfg['landing_path']}")

# COMMAND ----------

# MAGIC %md ## 1. Optional reset (demo restart)

# COMMAND ----------

if reset:
    for spec in DATASETS.values():
        dbutils.fs.rm(os.path.join(cfg["landing_path"], spec["folder"]), True)
    dbutils.fs.rm(cfg["checkpoint_path"], True)
    for layer in ("bronze", "silver"):
        for t in spark.sql(f"SHOW TABLES IN {catalog}.{layer}").collect():
            spark.sql(f"DROP TABLE IF EXISTS {catalog}.{layer}.{t.tableName}")
    print("Reset done: landing files, checkpoints, Bronze and Silver tables removed.")

# COMMAND ----------

# MAGIC %md ## 2. Generate all datasets in memory (pure Python, deterministic)

# COMMAND ----------

data = generate_all(seed=cfg["seed"], data_start=cfg["data_start"], data_end=cfg["data_end"])
print("customer_account rows :", len(data["customer_account"]))
print("employee_access rows  :", len(data["employee_access"]))
print("transactions drop 1/2 :", len(data["transaction_drop1"]), "/", len(data["transaction_drop2"]))
print("regulatory reports    :", len(data["regulatory_reporting"]))
print("controls / issues     :", len(data["control_catalogue"]), "/", len(data["compliance_issues"]))

# COMMAND ----------

# MAGIC %md ## 3. Write landing files for this drop

# COMMAND ----------

for path in write_landing_files(data, cfg["landing_path"], drop):
    print("wrote", path)

# COMMAND ----------

# MAGIC %md ## 4. Reference tables, ML training set and policies (drop 1 only)
# MAGIC Reference data is not a source feed, so it goes straight to Delta (overwrite = rerun-safe).

# COMMAND ----------

def write_table(rows, ddl, full_name, comment):
    df = spark.createDataFrame(to_tuples(rows, ddl), ddl)
    df.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(full_name)
    spark.sql(f"COMMENT ON TABLE {full_name} IS '{comment}'")
    print(f"{full_name}: {df.count()} rows")


REFERENCE_COMMENTS = {
    "fx_rates": "Monthly FX rates to CAD (synthetic)",
    "high_risk_countries": "Synthetic high-risk country list for CTL-TXN-002",
    "role_entitlement_matrix": "Allowed access role per job role and application (CTL-ACC-001)",
    "sod_conflict_matrix": "Conflicting role pairs per application (CTL-ACC-002)",
    "report_calendar": "Expected regulatory reports with due dates and source amounts (CTL-REG-001)",
    "pinned_exception_ids": "Reserved exception IDs for the demo (ADR-005)",
    "manager_attestations": "Manager recertification records (evidence for CTL-ACC-001)",
}

if drop == 1:
    for name, ddl in REFERENCE_DDL.items():
        write_table(data["reference"][name], ddl, f"{catalog}.reference.{name}", REFERENCE_COMMENTS[name])
    write_table(data["exception_training_set"], TRAINING_DDL, f"{catalog}.ml.exception_training_set",
                "Synthetic historical exceptions with reviewer outcome (label for the risk model)")

    # Copy the policy documents to the Volume (input for RAG in 06_rag).
    os.makedirs(cfg["policies_path"], exist_ok=True)
    policy_dir = os.path.abspath("../data/policies")
    for f in sorted(os.listdir(policy_dir)):
        if f.endswith(".md"):
            shutil.copy(os.path.join(policy_dir, f), os.path.join(cfg["policies_path"], f))
            print("copied policy", f)

# COMMAND ----------

# MAGIC %md ## 5. Landing zone content

# COMMAND ----------

for spec in DATASETS.values():
    folder = os.path.join(cfg["landing_path"], spec["folder"])
    if os.path.exists(folder):
        print(spec["folder"], "->", sorted(os.listdir(folder)))
