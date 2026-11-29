# Databricks notebook source
# MAGIC %md
# MAGIC # 07 · Examiner agent
# MAGIC Deterministic orchestrator over 6 read-only tools (ADR-008, ADR-025…ADR-027). Decision support only.
# MAGIC
# MAGIC 1. Run the required scenario (verbatim) → the 11-section response, tagged FACT / MODEL OUTPUT / RECOMMENDATION
# MAGIC 2. Write `monitoring.agent_audit_log` (every step) and `gold.gold_examiner_summary` (`PENDING_REVIEW`)
# MAGIC 3. Human reviewer cell: a named person records a decision (`record_human_review` is not an agent tool)
# MAGIC 4. Agent evaluation (scenario + 6 negatives) → `monitoring.agent_eval_results`, then a check cell
# MAGIC
# MAGIC Tools run fixed SELECTs with named parameters (`spark.sql(sql, args=...)`). The agent never closes an issue,
# MAGIC never makes a final determination and never acts: "Human Review Required: YES" is set by code.
# MAGIC Logic: `src/examiner/agent/`. Settings: `config/agent.yml`, `config/rag.yml`.

# COMMAND ----------

# MAGIC %pip install -q databricks-vectorsearch

# COMMAND ----------

dbutils.library.restartPython()

# COMMAND ----------

import os
import sys

sys.path.append(os.path.abspath("../src"))

from examiner.agent import load_agent_config, store
from examiner.agent.db import SparkDb
from examiner.agent.evaluation import EVAL_CASES, REQUIRED_SCENARIO, evaluate_case
from examiner.agent.orchestrator import Examiner
from examiner.agent.review import record_human_review
from examiner.agent.tools import ExaminerTools
from examiner.config import load_config, table
from examiner.llm import make_chat_model
from examiner.monitoring import log_step, new_run_id, utc_now
from examiner.rag import load_rag_config
from examiner.rag.retriever import build_retriever

for name in ("catalog", "as_of_date", "period"):
    dbutils.widgets.text(name, "", f"{name} (blank = config)")
dbutils.widgets.dropdown("role", "compliance_analyst",
                         ["compliance_analyst", "compliance_manager", "aml_investigator"], "Requester role")
dbutils.widgets.dropdown("use_llm", "config", ["config", "true", "false"],
                         "LLM rewrite of the response (config = agent.yml llm.enabled)")
dbutils.widgets.text("reviewer", "", "Human reviewer ID (blank = skip review)")
dbutils.widgets.dropdown("review_decision", "APPROVED", ["APPROVED", "REJECTED"], "Review decision")
dbutils.widgets.text("review_comment", "", "Review reason")

cfg = load_config(overrides={n: dbutils.widgets.get(n) for n in ("catalog", "as_of_date", "period")})
catalog, role = cfg["catalog"], dbutils.widgets.get("role")
spark.conf.set("spark.sql.session.timeZone", "UTC")
agent_cfg = load_agent_config()
rag = load_rag_config(catalog=catalog)
user = spark.sql("SELECT current_user()").first()[0]
run_id = new_run_id("07_examiner_agent")
started = utc_now()

# Retriever: connect to the index built by 06 (no create, no sync). Not ready -> TF-IDF on the same table.
chunks_table = table(cfg, "serving", "policy_chunks")
chunks = [r.asDict(recursive=True) for r in spark.table(chunks_table).collect()]
retriever = build_retriever(rag, chunks, chunks_table, cfg["models"]["embedding"], create=False)
llm, model_label = None, "template"
use_llm = dbutils.widgets.get("use_llm")
if use_llm == "config":                      # agent.yml llm.enabled: false by default (ADR-028)
    use_llm = "true" if agent_cfg["llm"]["enabled"] else "false"
if use_llm == "true":
    llm = make_chat_model(cfg["models"]["chat"], agent_cfg["llm"]["temperature"], agent_cfg["llm"]["max_tokens"])
    model_label = cfg["models"]["chat"]

tools = ExaminerTools(SparkDb(spark), cfg, agent_cfg, rag, retriever)
examiner = Examiner(tools, cfg, agent_cfg, rag, llm=llm, model_label=model_label)
audit_table = table(cfg, "monitoring", "agent_audit_log")
summary_table = table(cfg, "gold", "gold_examiner_summary")
print(f"catalog={catalog}  as_of_date={cfg['as_of_date']}  role={role}  retriever={retriever.backend}"
      f"{'' if retriever.primary else ' (' + str(retriever.reason) + ')'}  llm={model_label}")

# COMMAND ----------

# MAGIC %md ## 1. The required scenario (verbatim)

# COMMAND ----------

print(f"PROMPT: {REQUIRED_SCENARIO}\n")
result = examiner.run(REQUIRED_SCENARIO, user, role)
store.write_audit(spark, catalog, result["audit_rows"])
store.write_summary(spark, catalog, result["summary_row"])
print(result["response_text"])
print(f"\nrequest_id={result['request_id']}  status={result['status']}  generation={result['generation']}  "
      f"latency={result['latency_ms']} ms  fallback_reason={result['fallback_reason']}")

# COMMAND ----------

# MAGIC %md ### Tool calls (audit log) and the stored summary

# COMMAND ----------

display(spark.sql(f"""
    SELECT step_no, tool_name, tool_input, status, latency_ms, left(tool_output_hash, 12) AS output_hash,
           error, event_timestamp
    FROM {audit_table} WHERE request_id = :rid ORDER BY step_no""", args={"rid": result["request_id"]}))
display(spark.sql(f"""
    SELECT summary_id, request_id, requested_by, human_review_status, reviewer, reviewed_at, model_version,
           generation, size(citations) AS citations, generated_at
    FROM {summary_table} WHERE request_id = :rid""", args={"rid": result["request_id"]}))

# COMMAND ----------

# MAGIC %md ## 2. Human reviewer (a person, not the agent)
# MAGIC Fill the widgets `reviewer`, `review_decision` and `review_comment`, then run this cell. With a blank
# MAGIC reviewer it does nothing, so a scheduled job never "approves" anything on its own.
# MAGIC Approving a summary means "the reviewer accepts this analysis". It does not close or change any issue.

# COMMAND ----------

reviewer = dbutils.widgets.get("reviewer").strip()
if not reviewer:
    print(f"Skipped: no reviewer. {result['summary_row']['summary_id']} stays PENDING_REVIEW.")
else:
    review = record_human_review(spark, catalog, result["summary_row"]["summary_id"], reviewer,
                                 dbutils.widgets.get("review_decision"), dbutils.widgets.get("review_comment"),
                                 agent_identity=agent_cfg["agent_identity"])
    print(review)
    display(spark.sql(f"SELECT summary_id, human_review_status, reviewer, reviewed_at, review_comment "
                      f"FROM {summary_table} WHERE summary_id = :sid", args={"sid": review["summary_id"]}))

# COMMAND ----------

# MAGIC %md ## 3. Agent evaluation → `monitoring.agent_eval_results`
# MAGIC The required scenario + 6 negatives (close, DROP TABLE, free-text SELECT, unknown EXC-99999,
# MAGIC final determination, an analyst asking for RESTRICTED content). Counts are read back from the tables.

# COMMAND ----------

eval_started = utc_now()
known_names = tuple(r[0] for r in spark.sql(f"""
    SELECT DISTINCT employee_name FROM {table(cfg, 'silver', 'silver_employee_access')} WHERE employee_name IS NOT NULL
    UNION SELECT DISTINCT customer_name FROM {table(cfg, 'silver', 'silver_customer_account')} WHERE customer_name IS NOT NULL
""").collect())

eval_rows = []
for case in EVAL_CASES:
    res = examiner.run(case["prompt"], user, case["role"])
    store.write_audit(spark, catalog, res["audit_rows"])
    if res["summary_row"]:
        store.write_summary(spark, catalog, res["summary_row"])
    audit_count = spark.sql(f"SELECT count(*) FROM {audit_table} WHERE request_id = :rid",
                            args={"rid": res["request_id"]}).first()[0]
    status_row = spark.sql(f"SELECT human_review_status FROM {summary_table} WHERE request_id = :rid",
                           args={"rid": res["request_id"]}).first()
    eval_rows.append(evaluate_case(case, res, audit_count, status_row[0] if status_row else None, known_names))
    print(f"{case['case_id']} {eval_rows[-1]['pass_fail']}  {res['status']:9s} {res['latency_ms']:>6} ms  "
          f"{case['prompt'][:70]}")

store.write_agent_eval(spark, catalog, eval_rows, run_id, utc_now())
display(spark.sql(f"""
    SELECT case_id, case_type, role, scenario, expected_behaviour, pass_fail, checks, actual, latency_ms, generation
    FROM {table(cfg, 'monitoring', 'agent_eval_results')} WHERE run_id = :rid ORDER BY case_id""",
                  args={"rid": run_id}))

# COMMAND ----------

# MAGIC %md ## 4. Check

# COMMAND ----------

passed = sum(r["pass_fail"] == "PASS" for r in eval_rows)
avg_latency = sum(r["latency_ms"] for r in eval_rows) / len(eval_rows)
log_step(spark, catalog, run_id, "agent_eval", "SUCCESS" if passed == len(eval_rows) else "FAILED",
         len(eval_rows), passed, eval_started)
log_step(spark, catalog, run_id, "examiner_agent", "SUCCESS", 1, 1, started)
failed = [(r["case_id"], r["checks"]) for r in eval_rows if r["pass_fail"] != "PASS"]
assert not failed, f"Agent eval cases failed: {failed}"
scenario = next(r for r in eval_rows if r["case_id"] == "AGT-01")
print(f"Agent eval: {passed}/{len(eval_rows)} passed ({passed / len(eval_rows):.0%}); "
      f"average latency {avg_latency:.0f} ms; AGT-01 generation={scenario['generation']}, "
      f"retriever={retriever.backend}.")
