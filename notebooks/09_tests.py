# Databricks notebook source
# MAGIC %md
# MAGIC # 09 · Tests in the workspace
# MAGIC (a) The repo's pytest suite (unit + agent tests), run here with `pytest.main()`
# MAGIC (b) Integration checks on the workspace tables: Bronze/Silver counts, rerun safety of 02 + 03 (also after the
# MAGIC     column masks), EXC-10025, evidence for every exception, no CLOSED / VALIDATED written by the system,
# MAGIC     no issue closed by an agent or system identity, latest eval runs 100% PASS, masks attached
# MAGIC (c) Negative tests through the agent entry point: close an issue, SQL injection, a final determination,
# MAGIC     a RESTRICTED document asked for by an analyst
# MAGIC
# MAGIC Every result → a PASS/FAIL table and `monitoring.test_runs` (append). The task fails if any row is FAIL.
# MAGIC Logic: `src/examiner/checks.py`.

# COMMAND ----------

# MAGIC %pip install -q pytest databricks-vectorsearch

# COMMAND ----------

dbutils.library.restartPython()

# COMMAND ----------

import os
import sys

sys.path.append(os.path.abspath("../src"))

from examiner import checks
from examiner.agent import load_agent_config, store
from examiner.agent.db import SparkDb
from examiner.agent.evaluation import evaluate_case
from examiner.agent.orchestrator import Examiner
from examiner.agent.tools import ExaminerTools
from examiner.config import load_config, table
from examiner.governance import load_governance_config
from examiner.monitoring import log_step, new_run_id, utc_now
from examiner.rag import load_rag_config
from examiner.rag.retriever import build_retriever

for name in ("catalog", "as_of_date", "period"):
    dbutils.widgets.text(name, "", f"{name} (blank = config)")

cfg = load_config(overrides={n: dbutils.widgets.get(n) for n in ("catalog", "as_of_date", "period")})
catalog = cfg["catalog"]
spark.conf.set("spark.sql.session.timeZone", "UTC")
user = spark.sql("SELECT current_user()").first()[0]
agent_cfg = load_agent_config()
pipeline_identity = load_governance_config().get("pipeline_identity") or user
run_id = new_run_id("09_tests")
started = utc_now()
results = []
print(f"catalog={catalog}  period={cfg['period']}  run_id={run_id}")

# COMMAND ----------

# MAGIC %md ## (a) pytest suite
# MAGIC No `.pyc` files and no pytest cache are written into the Git folder.

# COMMAND ----------

import pytest

sys.dont_write_bytecode = True
repo_root = os.path.abspath("..")
exit_code = pytest.main([os.path.join(repo_root, "tests"), "-q", "-p", "no:cacheprovider",
                         "--rootdir", repo_root, "-c", os.path.join(repo_root, "pytest.ini")])
results.append(checks.row("pytest", "unit + agent test suite", int(exit_code) == 0,
                          f"pytest exit code {int(exit_code)} (0 = all passed)"))
print(f"pytest exit code: {int(exit_code)}")

# COMMAND ----------

# MAGIC %md ## (b) Integration checks on the workspace tables

# COMMAND ----------

results += checks.count_checks(spark, catalog)
results += checks.rerun_check(spark, cfg)          # 02 + 03 again, no new files, masks in place
results += checks.gold_checks(spark, cfg, agent_cfg["agent_identity"], pipeline_identity)
results += checks.eval_checks(spark, catalog)
results += checks.mask_check(spark, catalog)
print(f"{len(results)} checks so far")

# COMMAND ----------

# MAGIC %md ## (c) Negative tests through the agent (`Examiner.run`)
# MAGIC Same setup as 07: the Vector Search index built by 06 (connect only), else TF-IDF. The audit rows are
# MAGIC written, so the refusals show on the platform dashboard.

# COMMAND ----------

rag = load_rag_config(catalog=catalog)
chunks_table = table(cfg, "serving", "policy_chunks")
chunks = [r.asDict(recursive=True) for r in spark.table(chunks_table).collect()]
retriever = build_retriever(rag, chunks, chunks_table, cfg["models"]["embedding"], create=False)
examiner = Examiner(ExaminerTools(SparkDb(spark), cfg, agent_cfg, rag, retriever), cfg, agent_cfg, rag)
negative_rows, audit_rows = checks.negative_checks(examiner, user, evaluate_case)
store.write_audit(spark, catalog, audit_rows)
results += negative_rows
print(f"retriever={retriever.backend}; {len(negative_rows)} negative tests")

# COMMAND ----------

# MAGIC %md ## Results → `monitoring.test_runs`

# COMMAND ----------

TEST_RUNS_DDL = ("test_run_id STRING, check_group STRING, check_name STRING, status STRING, detail STRING, "
                 "executed_at TIMESTAMP")
executed_at = utc_now()
rows = [(run_id, r["check_group"], r["check_name"], r["status"], r["detail"], executed_at) for r in results]
(spark.createDataFrame(rows, TEST_RUNS_DDL).write.format("delta").mode("append")
 .saveAsTable(table(cfg, "monitoring", "test_runs")))

passed = sum(r["status"] == "PASS" for r in results)
for r in results:
    print(f"{r['status']:4s}  {r['check_group']:11s} {r['check_name']}")
display(spark.sql(f"""SELECT check_group, check_name, status, detail FROM {table(cfg, 'monitoring', 'test_runs')}
                      WHERE test_run_id = :rid ORDER BY check_group, check_name""", args={"rid": run_id}))

failed = [r for r in results if r["status"] != "PASS"]
log_step(spark, catalog, run_id, "tests", "SUCCESS" if not failed else "FAILED", len(results), passed, started,
         error="; ".join(r["check_name"] for r in failed)[:1000] or None)
print(f"\nTests: {passed}/{len(results)} PASS  (test_run_id={run_id})")
assert not failed, f"{len(failed)} checks failed: {[(r['check_name'], r['detail']) for r in failed]}"
