# Databricks notebook source
# MAGIC %md
# MAGIC # 08 · Gold dashboard table, dashboard views and governance
# MAGIC 1. `gold.gold_compliance_dashboard` for the period and the month before (replaceWhere → rerun-safe)
# MAGIC 2. `monitoring.model_metrics`: one row per version of `ml.exception_risk_model` (MlflowClient)
# MAGIC 3. One view per dashboard widget: `gold.v_dash_*`, `monitoring.v_platform_*` (`resources/dashboards/*.sql`)
# MAGIC 4. Governance (`notebooks/sql/governance.sql`): comments, owners, tags, retention, agent views,
# MAGIC    PII column masks, GRANTs for 4 groups (Designed if Free Edition cannot create the groups)
# MAGIC 5. Proof: the masks are attached, a non-exempt reader sees `***MASKED***`, and a Silver MERGE
# MAGIC    after the masks still inserts 0 and updates 0
# MAGIC 6. Audit: `system.access.audit` if readable, else our own `monitoring.agent_audit_log`
# MAGIC
# MAGIC Logic: `src/examiner/dashboard.py`, `src/examiner/governance.py`. Settings: `config/governance.yml`.

# COMMAND ----------

import os
import re
import sys

sys.path.append(os.path.abspath("../src"))
# Python imports a module once per session. After a Git pull, forget the old examiner modules,
# so this run uses the files now on disk (09 restarts Python instead, after its %pip install).
for module_name in [m for m in sys.modules if m == "examiner" or m.startswith("examiner.")]:
    del sys.modules[module_name]

from pyspark.errors import PySparkException

from examiner import dashboard
from examiner import governance as gov
from examiner.config import load_config, table
from examiner.controls.engine import table_version
from examiner.controls.logic import months_back
from examiner.monitoring import log_step, new_run_id, utc_now
from examiner.schemas import DATASETS
from examiner.scoring.rules import load_scoring_config
from examiner.transform import silver

for name in ("catalog", "as_of_date", "period"):
    dbutils.widgets.text(name, "", f"{name} (blank = config)")

cfg = load_config(overrides={n: dbutils.widgets.get(n) for n in ("catalog", "as_of_date", "period")})
catalog, period = cfg["catalog"], cfg["period"]
spark.conf.set("spark.sql.session.timeZone", "UTC")
gcfg = gov.load_governance_config()
user = spark.sql("SELECT current_user()").first()[0]
params = gov.sql_params(cfg, gcfg, user)
periods = [months_back(period, 1), period]
run_id = new_run_id("08_gold_governance")
print(f"catalog={catalog}  periods={periods}  owner={params['owner']}  "
      f"pipeline_identity={params['pipeline_identity']}  run_id={run_id}")

# COMMAND ----------

# MAGIC %md ## 1. `gold.gold_compliance_dashboard`
# MAGIC One row per period × control × business unit, plus one `ALL` row per period × control (the control
# MAGIC totals: controls evaluated / failed, exception rate). Repeat = `repeat_count_12m ≥ 1`. Overdue = the
# MAGIC linked issue is overdue. Trend = change from the month before. A second write replaces the same rows.

# COMMAND ----------

started = utc_now()
dash_table = table(cfg, "gold", "gold_compliance_dashboard")
written = dashboard.write_dashboard(spark, catalog, periods)
snapshot = lambda: sorted(repr(tuple(r)) for r in spark.table(dash_table).collect())  # noqa: E731 (repr: rows hold NULLs)
first = snapshot()
dashboard.write_dashboard(spark, catalog, periods)          # rerun: replaceWhere on the same periods
assert snapshot() == first, "gold_compliance_dashboard changed on rerun"
log_step(spark, catalog, run_id, "gold_compliance_dashboard", "SUCCESS", None, written, started)
print(f"{dash_table}: {written} rows for {periods}. Rerun OK: same rows.")

totals = spark.sql(f"""
    SELECT period, sum(controls_evaluated) AS controls_evaluated, sum(controls_failed) AS controls_failed,
           sum(exception_count) AS exceptions, sum(high_risk_count) AS high_risk,
           sum(repeat_exception_count) AS repeats, sum(overdue_remediation_count) AS overdue_linked,
           round(avg(avg_evidence_completeness), 4) AS avg_completeness
    FROM {dash_table} WHERE business_unit = 'ALL' GROUP BY period ORDER BY period""")
for r in totals.collect():
    print(f"{r['period']}: {r['controls_evaluated']} controls evaluated, {r['controls_failed']} failed, "
          f"{r['exceptions']} exceptions, {r['high_risk']} high-risk, {r['repeats']} repeat, "
          f"{r['overdue_linked']} linked to an overdue issue")
display(spark.sql(f"SELECT * FROM {dash_table} WHERE business_unit = 'ALL' ORDER BY period, control_id"))
display(spark.sql(f"SELECT * FROM {dash_table} WHERE business_unit <> 'ALL' ORDER BY period, control_id, business_unit"))

# COMMAND ----------

# MAGIC %md ## 2. `monitoring.model_metrics` (Unity Catalog model registry)

# COMMAND ----------

import mlflow
from mlflow import MlflowClient

started = utc_now()
mlflow.set_registry_uri("databricks-uc")
model_cfg = load_scoring_config()["model"]
model_name = f"{catalog}.ml.{model_cfg['name']}"
metrics = dashboard.model_metrics_rows(MlflowClient(), model_name, model_cfg["alias"], int(model_cfg["top_k"]))
dashboard.write_model_metrics(spark, catalog, metrics)
log_step(spark, catalog, run_id, "model_metrics", "SUCCESS", None, len(metrics), started)
champion = next((m for m in metrics if m["is_champion"]), None)
assert champion is not None, f"No version of {model_name} has the alias {model_cfg['alias']}"
print(f"{len(metrics)} versions of {model_name}; {model_cfg['alias']} = v{champion['version']} "
      f"(test AUC {champion['test_auc']:.3f}, CV AUC {champion['cv_auc_mean']:.3f}, "
      f"precision@{champion['top_k']} {champion['precision_at_k']:.2f}, recall@{champion['top_k']} "
      f"{champion['recall_at_k']:.2f}, {champion['train_rows']}/{champion['test_rows']} rows)")
display(spark.table(table(cfg, "monitoring", "model_metrics")).orderBy("version"))

# COMMAND ----------

# MAGIC %md ## 3. Dashboard views (one per widget)
# MAGIC The same SQL is in `resources/dashboards/*.sql`; the widget list is in `resources/dashboards/README.md`.
# MAGIC Each AI/BI widget is `SELECT * FROM <view>`.

# COMMAND ----------

started = utc_now()
view_rows = []
for sql_file in ("controls_dashboard.sql", "platform_dashboard.sql"):
    statements = gov.load_sql_file(os.path.join(gov.DASHBOARD_SQL_DIR, sql_file), params)
    gov.run_statements(spark, statements)
    for _, sql in statements:
        view = re.search(r"VIEW\s+(\S+)", sql).group(1)
        view_rows.append((sql_file, view, spark.table(view).count()))
log_step(spark, catalog, run_id, "dashboard_views", "SUCCESS", None, len(view_rows), started)
for f, v, n in view_rows:
    print(f"{f:24s} {v:70s} {n:5d} rows")

# COMMAND ----------

# MAGIC %md ## 4. Governance: `notebooks/sql/governance.sql`
# MAGIC Sections: `comments`, `owners`, `tags`, `retention`, `agent_views`, `masks`, `grants`.
# MAGIC First the groups. Free Edition has no account console, so the SDK can only create **workspace-local**
# MAGIC groups. Unity Catalog grants only to account-level groups, so each GRANT fails with
# MAGIC `PRINCIPAL_DOES_NOT_EXIST`: the GRANTs are then printed as **Designed** and the notebook continues.
# MAGIC Any error in another section stops the notebook.

# COMMAND ----------

started = utc_now()
groups = gov.ensure_groups(gcfg["groups"])
groups_ok = all(not s.startswith("FAILED") for s in groups.values())
for g, s in groups.items():
    print(f"group {g:20s} {s}")

statements = gov.load_sql_file(gov.GOVERNANCE_SQL_PATH, params)
results = gov.run_statements(spark, statements, designed_sections=gcfg["designed_on_error_sections"],
                             skip_sections=() if groups_ok else ("grants",))
by_section = {}
for r in results:
    by_section.setdefault(r["section"], {"OK": 0, "DESIGNED": 0})[r["status"]] += 1
for section, n in by_section.items():
    print(f"{section:12s} OK={n['OK']:3d}  Designed={n['DESIGNED']:3d}")

designed = [r for r in results if r["status"] == "DESIGNED"]
if designed:
    print(f"\nDesigned (not applied in this workspace): {designed[0]['error']}")
    if "PRINCIPAL_DOES_NOT_EXIST" in designed[0]["error"]:
        print("Why: the groups above are workspace-local; Unity Catalog grants need account-level groups "
              "(account console / SCIM, not in Free Edition). Production: groups from the identity provider.")
    for r in designed:
        print(f"  {r['statement']};")
log_step(spark, catalog, run_id, "governance", "SUCCESS", len(results),
         sum(r["status"] == "OK" for r in results), started,
         error=f"{len(designed)} statements Designed" if designed else None)

# COMMAND ----------

# MAGIC %md ## 5. Column masks on PII
# MAGIC `reference.mask_pii_string` / `reference.mask_pii_date`: clear values for the `pii_readers` group and
# MAGIC the pipeline identity (`governance.yml → pipeline_identity`, blank = you), `***MASKED***` (dates: NULL)
# MAGIC for everyone else.

# COMMAND ----------

display(spark.sql(f"""
    SELECT * FROM {catalog}.information_schema.column_masks
    WHERE table_schema = 'silver' ORDER BY table_name, column_name"""))
display(spark.sql(f"DESCRIBE TABLE EXTENDED {table(cfg, 'silver', 'silver_customer_account')}"))

# COMMAND ----------

# MAGIC %md ### What each reader sees
# MAGIC You run this notebook, and you are the pipeline identity, so the table shows you clear values.
# MAGIC One user cannot run a query as another user, and Free Edition has no second identity by default.
# MAGIC So the cell calls `reference.pii_mask_preview()`: the **same rule** as the mask, with the reader
# MAGIC and the group membership as parameters. (To see the real mask, add a second user to the workspace,
# MAGIC grant them `SELECT` on `silver`, and let them run `SELECT customer_name FROM silver.silver_customer_account`.)

# COMMAND ----------

display(spark.sql(gov.mask_preview_sql(catalog, "silver.silver_customer_account", "customer_name",
                                       "analyst.demo@example.com", in_pii_group=False)))
display(spark.sql(gov.mask_preview_sql(catalog, "silver.silver_customer_account", "customer_name",
                                       "analyst.demo@example.com", in_pii_group=True)))

# COMMAND ----------

# MAGIC %md ### The masks keep the Silver MERGE idempotent
# MAGIC `merge_latest()` compares target and source values. The pipeline identity reads clear values, so
# MAGIC nothing looks changed: a rerun must insert 0 and update 0 rows.

# COMMAND ----------

as_of = cfg["as_of"]
bronze = lambda d: spark.table(table(cfg, "bronze", f"bronze_{d}"))  # noqa: E731
for dataset, df in (("customer_account", silver.transform_customer_account(bronze("customer_account"), as_of)),
                    ("employee_access", silver.transform_employee_access(bronze("employee_access"), as_of))):
    res = silver.merge_latest(df, table(cfg, "silver", f"silver_{dataset}"), DATASETS[dataset]["business_key"])
    assert res == {"inserted": 0, "updated": 0}, f"silver_{dataset} MERGE after the mask: {res}"
    print(f"silver_{dataset}: MERGE after the mask -> inserted={res['inserted']}, updated={res['updated']}  OK")

# COMMAND ----------

# MAGIC %md ### Evidence versions after the masks (ADR-029)
# MAGIC Delta time travel is not supported on a table with a column mask. So:
# MAGIC - the record-level lineage of `silver_employee_access` resolves through Bronze: Bronze is insert-only
# MAGIC   (MERGE on `record_hash`), so the `hash=` in `lineage_ref` finds the exact source row, unchanged;
# MAGIC - the evidence tables have no mask: time travel on `gold_compliance_evidence` works (7-year retention);
# MAGIC - `DESCRIBE HISTORY` still works on the masked table, so 04 can still write `@v<version>` in `lineage_ref`.

# COMMAND ----------

access_version = table_version(spark, catalog, "silver.silver_employee_access")
print(f"DESCRIBE HISTORY on masked silver_employee_access: version {access_version}  OK (04 lineage_ref)")
try:
    with gov.quiet_spark_errors():           # the refusal is expected: no client error log lines
        spark.sql(f"SELECT count(*) FROM {table(cfg, 'silver', 'silver_employee_access')} VERSION AS OF 0").collect()
    print("Time travel on the masked table: allowed in this runtime")
except PySparkException as exc:
    if "COLUMN_MASKS_FEATURE_NOT_SUPPORTED" not in str(exc):
        raise                                # any other error is a real failure
    print(f"Time travel on the masked table: refused, as documented -> {str(exc).splitlines()[0][:160]}")

lineage = spark.sql(f"""SELECT lineage_ref FROM {table(cfg, 'gold', 'gold_compliance_evidence')}
                        WHERE evidence_id = 'EVD-10025-01'""").first()["lineage_ref"]
record_hash = re.search(r"hash=([0-9a-f]{64})", lineage).group(1)
source = spark.sql(f"""SELECT access_record_id, employee_id, application_name, access_status, termination_date,
                              batch_id, record_hash
                       FROM {table(cfg, 'bronze', 'bronze_employee_access')} WHERE record_hash = :h""",
                   args={"h": record_hash}).collect()
assert len(source) == 1, f"EVD-10025-01 lineage hash found {len(source)} Bronze rows"
print(f"EVD-10025-01 lineage -> Bronze row {source[0]['access_record_id']} ({source[0]['employee_id']}, "
      f"{source[0]['application_name']}, batch {source[0]['batch_id']})  OK")

evidence_table = table(cfg, "gold", "gold_compliance_evidence")
current_version = table_version(spark, catalog, "gold.gold_compliance_evidence")
# The last data write (04's MERGE). Later versions are metadata only: 08 sets comments and tags again.
merge_version = spark.sql(f"DESCRIBE HISTORY {evidence_table}").where("operation = 'MERGE'") \
                     .agg({"version": "max"}).first()[0]
then = spark.sql(f"SELECT count(*) FROM {evidence_table} VERSION AS OF {merge_version}").first()[0]
print(f"Time travel on {evidence_table}: version {merge_version} (last MERGE by 04) has {then} rows; "
      f"version {current_version} (now, after 08's comments and tags) has "
      f"{spark.table(evidence_table).count()} rows  OK")

# COMMAND ----------

# MAGIC %md ## 6. Audit
# MAGIC `system.access.audit` (Unity Catalog audit system table) if this workspace can read it. Otherwise:
# MAGIC Designed, and our own `monitoring.agent_audit_log` is the audit trail of the agent.

# COMMAND ----------

try:
    with gov.quiet_spark_errors():           # may be refused in Free Edition: fallback below
        audit = spark.sql(f"""
        SELECT event_time, user_identity.email AS user_email, service_name, action_name,
               coalesce(request_params['full_name_arg'], request_params['table_full_name'],
                        request_params['name'], request_params['catalog_name']) AS object,
               response.status_code AS status_code
        FROM system.access.audit
        WHERE event_date >= date_sub(current_date(), 7)
          AND (request_params['full_name_arg'] LIKE '{catalog}.%'
               OR request_params['table_full_name'] LIKE '{catalog}.%'
               OR request_params['name'] LIKE '{catalog}.%'
               OR request_params['catalog_name'] = '{catalog}')
        ORDER BY event_time DESC LIMIT 20""")
        audit.limit(1).collect()             # run it here, so a refusal is caught inside the block
    display(audit)
    audit_label = "Implemented (system.access.audit)"
except PySparkException as exc:              # not readable here; code errors still fail the cell
    audit_label = "Designed (system.access.audit not readable here)"
    print(f"system.access.audit: {str(exc).splitlines()[0][:160]}")
    print("Designed: in production the Unity Catalog audit system table is the access trail. "
          "Here: monitoring.agent_audit_log (last 20 agent steps below).")
    display(spark.sql(f"""SELECT event_timestamp, request_id, step_no, user_name, role, tool_name, status, latency_ms
                          FROM {table(cfg, 'monitoring', 'agent_audit_log')}
                          ORDER BY event_timestamp DESC, step_no DESC LIMIT 20"""))
print(f"Audit: {audit_label}")

# COMMAND ----------

# MAGIC %md ## 7. Summary

# COMMAND ----------

grants = [r for r in results if r["section"] == "grants"]
print(f"gold_compliance_dashboard: {written} rows ({', '.join(periods)}) · model_metrics: {len(metrics)} versions, "
      f"champion v{champion['version']} · views: {len(view_rows)}")
print(f"governance: {sum(r['status'] == 'OK' for r in results)} statements applied, {len(designed)} Designed · "
      f"GRANTs: {'applied' if grants and all(r['status'] == 'OK' for r in grants) else 'Designed'} · "
      f"masks: {sum(r['status'] == 'OK' and 'SET MASK' in r['statement'] for r in results)} columns · audit: {audit_label}")
