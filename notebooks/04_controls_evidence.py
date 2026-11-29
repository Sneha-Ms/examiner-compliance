# Databricks notebook source
# MAGIC %md
# MAGIC # 04 · Controls and evidence
# MAGIC One metadata-driven engine runs every active control for a period (ADR-004):
# MAGIC `silver_control_catalogue` (business metadata) ⨝ `config/control_rules.yml` (SQL logic).
# MAGIC
# MAGIC Writes (all idempotent, a rerun changes no counts and no IDs):
# MAGIC - `gold_control_test_results`: append with a new `test_run_id`, then `is_latest` per control + period
# MAGIC - `gold_compliance_exceptions`: MERGE on `exception_key`; pinned IDs (EXC-10025, EXC-10031); status only OPEN
# MAGIC - `gold_compliance_evidence`: SOURCE_RECORD, RELATED_RECORD and GAP rows with `lineage_ref`
# MAGIC - `monitoring.notifications`: one simulated alert per CRITICAL exception
# MAGIC
# MAGIC The previous period (2026-10) runs first, so repeat exceptions are counted in 2026-11.
# MAGIC Logic: `src/examiner/controls/` (`rules.py`, `logic.py`, `engine.py`).

# COMMAND ----------

import os
import sys

sys.path.append(os.path.abspath("../src"))

from examiner.config import load_config
from examiner.controls import engine
from examiner.controls.logic import SYSTEM_STATUSES, months_back
from examiner.controls.rules import load_rules
from examiner.monitoring import new_run_id

for name in ("catalog", "as_of_date", "period"):
    dbutils.widgets.text(name, "", f"{name} (blank = config)")
dbutils.widgets.dropdown("run_prior_period", "true", ["true", "false"], "Run the month before first")
dbutils.widgets.dropdown("rerun_check", "true", ["true", "false"], "Rerun the period to prove idempotency")

cfg = load_config(overrides={n: dbutils.widgets.get(n) for n in ("catalog", "as_of_date", "period")})
catalog, period = cfg["catalog"], cfg["period"]
spark.conf.set("spark.sql.session.timeZone", "UTC")
rules = load_rules()
run_id = new_run_id("04_controls_evidence")

# Repeat exceptions need the earlier period in the table first (PS-04c).
periods = ([months_back(period, 1)] if dbutils.widgets.get("run_prior_period") == "true" else []) + [period]
print(f"catalog={catalog}  as_of_date={cfg['as_of_date']}  periods={periods}  run_id={run_id}")
print(f"engine_version={rules['engine_version']}  controls in YAML={sorted(rules['controls'])}")

# COMMAND ----------

# MAGIC %md ## 1. Run the engine for each period
# MAGIC CTL-PRV-001 is inactive in the catalogue: it is skipped and logged in `monitoring.pipeline_runs`.

# COMMAND ----------

summaries = {}
for p in periods:
    print(f"\n=== Period {p} ===")
    summaries[p] = engine.run_period(spark, cfg, rules, p, run_id)

# COMMAND ----------

# MAGIC %md ## 2. Latest control test results

# COMMAND ----------

display(spark.sql(f"""
    SELECT period, control_id, control_name, population_count, exception_count,
           round(exception_rate, 4) AS exception_rate, threshold, test_status, test_run_id
    FROM {catalog}.gold.gold_control_test_results
    WHERE is_latest ORDER BY period, control_id
"""))

# COMMAND ----------

# MAGIC %md ## 3. Exceptions of the period (multi-sub-rule entities list all sub-rules, primary first)

# COMMAND ----------

display(spark.sql(f"""
    SELECT exception_id, control_id, entity_id, exception_subtype, severity, business_unit,
           linked_issue_id, repeat_count_12m, evidence_completeness, status, exception_description
    FROM {catalog}.gold.gold_compliance_exceptions
    WHERE period = '{period}' ORDER BY control_id, exception_id
"""))

# COMMAND ----------

# MAGIC %md ## 4. Evidence for EXC-10025 (terminated user EMP-1033, PS-04 / PS-09)

# COMMAND ----------

display(spark.sql(f"""
    SELECT evidence_id, evidence_type, evidence_item, source_table, source_record_id,
           actual_condition, variance, evidence_completeness, lineage_ref, policy_reference
    FROM {catalog}.gold.gold_compliance_evidence
    WHERE exception_id = 'EXC-10025' ORDER BY evidence_id
"""))

# COMMAND ----------

# MAGIC %md ## 5. Rerun check: the same period again changes no counts and no IDs
# MAGIC `gold_control_test_results` is a history table (REQ-C08): a rerun appends one row per
# MAGIC control with a new `test_run_id`. The latest results stay the same.

# COMMAND ----------

def snapshot():
    q = lambda sql: spark.sql(sql).collect()  # noqa: E731
    return {
        "exception_ids": {r[0]: r[1] for r in q(
            f"SELECT exception_key, exception_id FROM {catalog}.gold.gold_compliance_exceptions")},
        "evidence_ids": sorted(r[0] for r in q(
            f"SELECT evidence_id FROM {catalog}.gold.gold_compliance_evidence")),
        "notifications": q(f"SELECT count(*) FROM {catalog}.monitoring.notifications")[0][0],
        "latest_results": sorted(tuple(r) for r in q(f"""
            SELECT period, control_id, population_count, exception_count, test_status
            FROM {catalog}.gold.gold_control_test_results WHERE is_latest""")),
        "result_rows": q(f"SELECT count(*) FROM {catalog}.gold.gold_control_test_results")[0][0],
    }


if dbutils.widgets.get("rerun_check") == "true":
    before = snapshot()
    print(f"\n=== Rerun period {period} ===")
    engine.run_period(spark, cfg, rules, period, run_id)
    after = snapshot()
    assert after["exception_ids"] == before["exception_ids"], "Exception IDs changed on rerun"
    assert after["evidence_ids"] == before["evidence_ids"], "Evidence IDs changed on rerun"
    assert after["notifications"] == before["notifications"], "Notifications duplicated on rerun"
    assert after["latest_results"] == before["latest_results"], "Latest test results changed on rerun"
    n_controls = len(summaries[period]["results"])
    assert after["result_rows"] == before["result_rows"] + n_controls  # history: +1 row per control
    print(f"Rerun OK: {len(after['exception_ids'])} exceptions, {len(after['evidence_ids'])} evidence rows, "
          f"{after['notifications']} notifications, same IDs; test history +{n_controls} rows.")

# COMMAND ----------

# MAGIC %md ## 6. Check: planted ground truth for 2026-11 (`docs/controls_spec.md` §3)

# COMMAND ----------

if period == "2026-11":
    def latest(control_id, p="2026-11"):
        return spark.sql(f"""SELECT * FROM {catalog}.gold.gold_control_test_results
            WHERE is_latest AND period = '{p}' AND control_id = '{control_id}'""").first()

    def exceptions(control_id, p="2026-11"):
        return {r["entity_id"]: r for r in spark.sql(f"""SELECT * FROM {catalog}.gold.gold_compliance_exceptions
            WHERE period = '{p}' AND control_id = '{control_id}'""").collect()}

    def with_subtype(excs, subtype):
        return {e for e, r in excs.items() if subtype in r["exception_subtype"].split(",")}

    # Exception counts and key entities per control
    txn1 = exceptions("CTL-TXN-001")
    assert len(txn1) == 15 and "TXN-50012" in txn1, len(txn1)
    txn2 = exceptions("CTL-TXN-002")
    assert with_subtype(txn2, "STRUCTURING") == {"CUST-0042"}
    assert with_subtype(txn2, "HIGH_RISK_GEOGRAPHY") == {"CUST-0077"} and len(txn2) == 2
    assert set(exceptions("CTL-TXN-003")) == {"ACC-7781"}
    acc1 = exceptions("CTL-ACC-001")
    assert len(acc1) == 18, len(acc1)  # A 1 + B 10 + C 2 + D 5, no entity in two sub-rules
    assert with_subtype(acc1, "TERMINATED_WITH_ACCESS") == {"EMP-1033|PAYMENTS-HUB"}
    assert len(with_subtype(acc1, "PRIVILEGED_REVIEW_OVERDUE")) == 10
    assert len(with_subtype(acc1, "STANDARD_REVIEW_OVERDUE")) == 2
    assert len(with_subtype(acc1, "UNAUTHORIZED_ROLE")) == 5
    assert set(exceptions("CTL-ACC-002")) == {"EMP-2210|PAYMENTS-HUB", "EMP-1052|GL-LEDGER", "EMP-1088|CORE-BANKING"}
    reg = exceptions("CTL-REG-001")
    assert {e: r["exception_subtype"] for e, r in reg.items()} == {
        "LCTR|TXN-50077": "MISSING_REPORT", "REP-LCTR-0051": "LATE_SUBMISSION",
        "REP-EFTR-0033": "UNAPPROVED_SUBMISSION", "REP-OSFI-LIQ-2026-11": "UNRECONCILED_AMOUNT"}
    assert latest("CTL-REG-001", "2026-10")["test_status"] == "PASS"  # October reporting is clean

    # Test status
    assert latest("CTL-ACC-001")["test_status"] == "FAIL"
    assert latest("CTL-PRV-001") is None  # inactive: never tested

    # Pinned IDs, repeat, issue link
    exc = {r["exception_id"]: r for r in spark.sql(
        f"SELECT * FROM {catalog}.gold.gold_compliance_exceptions").collect()}
    e25, e31 = exc["EXC-10025"], exc["EXC-10031"]
    assert (e25["control_id"], e25["entity_id"], e25["period"]) == ("CTL-ACC-001", "EMP-1033|PAYMENTS-HUB", "2026-11")
    assert (e31["control_id"], e31["entity_id"], e31["period"]) == ("CTL-ACC-002", "EMP-2210|PAYMENTS-HUB", "2026-11")
    assert e25["severity"] == "CRITICAL" and e25["status"] == "OPEN"
    assert e25["repeat_count_12m"] >= 1  # also flagged in 2026-10 (PS-04c)
    assert e25["linked_issue_id"] == "ISS-301"
    iss301 = {(r["control_id"], r["exception_subtype"].split(",")[0])
              for r in exc.values() if r["linked_issue_id"] == "ISS-301"}
    assert iss301 == {("CTL-ACC-001", "TERMINATED_WITH_ACCESS")}, iss301

    # Evidence for EXC-10025: source + HR record + GAP (no manager attestation) -> 67%
    ev = {r["evidence_id"]: r for r in spark.sql(f"""SELECT * FROM {catalog}.gold.gold_compliance_evidence
        WHERE exception_id = 'EXC-10025'""").collect()}
    assert ev["EVD-10025-01"]["evidence_type"] == "SOURCE_RECORD"
    assert ev["EVD-10025-01"]["lineage_ref"].startswith("silver.silver_employee_access@v")
    assert ev["EVD-10025-02"]["evidence_item"] == "HR_RECORD"
    assert ev["EVD-10025-03"]["evidence_type"] == "GAP"
    assert ev["EVD-10025-03"]["evidence_item"] == "MANAGER_ATTESTATION"
    assert round(e25["evidence_completeness"], 2) == 0.67

    # Every exception has evidence; the system wrote only allowed statuses
    no_evidence = spark.sql(f"""SELECT e.exception_id FROM {catalog}.gold.gold_compliance_exceptions e
        LEFT ANTI JOIN {catalog}.gold.gold_compliance_evidence v ON v.exception_id = e.exception_id""").count()
    assert no_evidence == 0
    assert {r["status"] for r in exc.values()} <= set(SYSTEM_STATUSES)
    critical = sum(1 for r in exc.values() if r["severity"] == "CRITICAL")
    assert spark.table(f"{catalog}.monitoring.notifications").count() == critical

    print("All ground-truth checks passed for 2026-11.")
