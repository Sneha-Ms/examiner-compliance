# Databricks notebook source
# MAGIC %md
# MAGIC # 06 · RAG compliance assistant
# MAGIC Grounded policy answers with citations (ADR-010, ADR-021…ADR-024).
# MAGIC
# MAGIC 1. Policies (Volume) → one chunk per `##` section → `serving.policy_chunks` (MERGE, Change Data Feed on)
# MAGIC 2. Retriever: Vector Search Delta Sync index (endpoint `examiner-vs`, managed embeddings, 20-min timebox).
# MAGIC    If it is not ready or fails: TF-IDF (scikit-learn), and every answer records which backend served it.
# MAGIC 3. Answer: classification filter of the role → drop hits below `min_score` → "Not found in approved
# MAGIC    documents." (no LLM call) or the chat model at temperature 0 with checked citations → else the extractive template
# MAGIC 4. Calibration of `min_score`: top-5 scores of the eval questions
# MAGIC 5. Evaluation → `monitoring.rag_eval_results`
# MAGIC
# MAGIC Logic: `src/examiner/rag/` (`chunker.py`, `retriever.py`, `answer.py`, `evaluation.py`). Settings: `config/rag.yml`.

# COMMAND ----------

# MAGIC %pip install -q databricks-vectorsearch

# COMMAND ----------

dbutils.library.restartPython()

# COMMAND ----------

import os
import sys

sys.path.append(os.path.abspath("../src"))

from examiner.config import load_config, table
from examiner.llm import make_chat_model
from examiner.monitoring import log_step, new_run_id, utc_now
from examiner.rag import allowed_classifications, load_rag_config
from examiner.rag import evaluation as rag_eval
from examiner.rag.answer import answer_question
from examiner.rag.chunker import load_policy_chunks, write_chunks
from examiner.rag.retriever import build_retriever

dbutils.widgets.text("catalog", "", "catalog (blank = config)")
dbutils.widgets.dropdown("backend", "config", ["config", "vector_search", "tfidf"], "Retriever backend")
dbutils.widgets.dropdown("use_llm", "true", ["true", "false"], "Use the chat model")
dbutils.widgets.text("min_score_override", "", "min_score override (blank = rag.yml)")

cfg = load_config(overrides={"catalog": dbutils.widgets.get("catalog")})
catalog = cfg["catalog"]
spark.conf.set("spark.sql.session.timeZone", "UTC")
rag = load_rag_config(catalog=catalog)
if dbutils.widgets.get("backend") != "config":
    rag["backend"] = dbutils.widgets.get("backend")
override = dbutils.widgets.get("min_score_override").strip()
min_score = float(override) if override else None
chunks_table = table(cfg, "serving", "policy_chunks")
run_id = new_run_id("06_rag")
print(f"catalog={catalog}  backend={rag['backend']}  auto_fallback={rag['auto_fallback']}  "
      f"chat={cfg['models']['chat']}  embedding={cfg['models']['embedding']}  run_id={run_id}")

# COMMAND ----------

# MAGIC %md ## 1. Chunk the policies → `serving.policy_chunks`

# COMMAND ----------

started = utc_now()
chunks = load_policy_chunks(cfg["policies_path"])
write_chunks(spark, chunks_table, chunks, utc_now())
rows_out = spark.table(chunks_table).count()
log_step(spark, catalog, run_id, "rag_chunks", "SUCCESS", len(chunks), rows_out, started)
cdf = spark.sql(f"SHOW TBLPROPERTIES {chunks_table} ('delta.enableChangeDataFeed')").first()["value"]
print(f"{len(chunks)} chunks from {len({c['doc_id'] for c in chunks})} documents -> {chunks_table} "
      f"({rows_out} rows, Change Data Feed = {cdf})")
display(spark.sql(f"""
    SELECT access_classification, count(DISTINCT doc_id) AS documents, count(*) AS chunks
    FROM {chunks_table} GROUP BY access_classification ORDER BY access_classification"""))
display(spark.sql(f"""
    SELECT chunk_id, doc_id, title, version, effective_date, owner, section, section_heading,
           access_classification, length(chunk_text) AS chars
    FROM {chunks_table} ORDER BY doc_id, chunk_id"""))

# COMMAND ----------

# MAGIC %md ## 2. Retriever: Vector Search (timeboxed) or the TF-IDF fallback
# MAGIC First run: creating the endpoint and the index can take several minutes. The cell waits until the
# MAGIC index is ONLINE and no sync is running, then syncs (rerun) or uses the first sync (new index).
# MAGIC It stops waiting after `ready_timeout_minutes` (20) and continues with TF-IDF.

# COMMAND ----------

started = utc_now()
retriever = build_retriever(rag, chunks, chunks_table, cfg["models"]["embedding"], create=True)
used_vs = retriever.primary is not None
status = "SUCCESS" if used_vs or rag["backend"] == "tfidf" else "FALLBACK"
log_step(spark, catalog, run_id, f"rag_retriever:{retriever.backend}", status, len(chunks), None,
         started, error=retriever.reason)
print(f"Retriever backend: {retriever.backend}  ({'Vector Search index ' + rag['vector_search']['index_name'] if used_vs else retriever.reason})")

llm = None
if dbutils.widgets.get("use_llm") == "true":
    llm = make_chat_model(cfg["models"]["chat"], rag["answer"]["temperature"], rag["answer"]["max_tokens"])

# COMMAND ----------

# MAGIC %md ## 3. One answer with citations, and the access classification filter

# COMMAND ----------

demo = answer_question("What is the review frequency for privileged access?", "compliance_analyst",
                       retriever, rag, llm=llm, min_score=min_score)
print(demo["answer"])
print(f"\ncitations={demo['citations']}  backend={demo['backend']}  generation={demo['generation']}  "
      f"latency={demo['latency_ms']} ms  fallback_reason={demo['fallback_reason']}")

question = "How does the STR decision panel work and what are the tipping-off rules?"
for role in ("compliance_analyst", "aml_investigator"):
    hits, backend = retriever.search(question, allowed_classifications(rag, role), 3)
    print(f"{role:20s} ({', '.join(allowed_classifications(rag, role))}): "
          f"{[(h['chunk_id'], h['score']) for h in hits]}")

# COMMAND ----------

# MAGIC %md ## 4. Calibrate `min_score` (ADR-022)
# MAGIC Rule: the cut-off is the midpoint between the highest top-1 score of the out-of-scope question
# MAGIC and the lowest top-1 score of the 5 required questions. Put the value in `config/rag.yml` for
# MAGIC this backend (or use the `min_score_override` widget for one run).

# COMMAND ----------

top1 = {}
for case in rag_eval.EVAL_CASES:
    hits, backend = retriever.search(case["question"], allowed_classifications(rag, case["role"]), 5)
    top1[case["case_id"]] = hits[0]["score"] if hits else 0.0
    print(f"{case['case_id']} {case['case_type']:12s} [{backend}] {case['question'][:60]:60s} "
          f"{[(h['chunk_id'], h['score']) for h in hits]}")
cal = rag_eval.suggest_min_score(top1)
configured = min_score if min_score is not None else rag[retriever.backend]["min_score"]
print(f"\nlowest positive top-1 = {cal['lowest_positive_top1']}  highest negative top-1 = "
      f"{cal['highest_negative_top1']}  margin = {cal['margin']}")
print(f"suggested min_score = {cal['suggested_min_score']}  configured ({retriever.backend}) = {configured}")
if not (cal["highest_negative_top1"] < configured < cal["lowest_positive_top1"]):
    print("WARNING: the configured min_score is outside the gap. Set "
          f"{retriever.backend}.min_score: {cal['suggested_min_score']} in config/rag.yml and rerun.")

# COMMAND ----------

# MAGIC %md ## 5. RAG evaluation → `monitoring.rag_eval_results`

# COMMAND ----------

started = utc_now()
results = rag_eval.run_eval(
    lambda q, role: answer_question(q, role, retriever, rag, llm=llm, min_score=min_score), rag["eval"])
eval_table = table(cfg, "monitoring", "rag_eval_results")
rag_eval.write_results(spark, eval_table, results, run_id, utc_now())
summary = rag_eval.summarize(results)
log_step(spark, catalog, run_id, "rag_eval", "SUCCESS" if summary["passed"] == summary["cases"] else "FAILED",
         summary["cases"], summary["passed"], started)
display(spark.sql(f"""
    SELECT case_id, case_type, role, question, retrieved_sections, citations, retrieval_hit,
           citation_accuracy, groundedness, backend, generation, latency_ms, pass_fail, generated_answer
    FROM {eval_table} WHERE run_id = '{run_id}' ORDER BY case_id"""))
print(summary)
for r in results:
    if r["fallback_reason"]:
        print(f"{r['case_id']}: {r['fallback_reason']}")

# COMMAND ----------

# MAGIC %md ## 6. Check

# COMMAND ----------

failed = [(r["case_id"], r["retrieved_sections"], r["citations"]) for r in results if r["pass_fail"] != "PASS"]
assert not failed, f"RAG eval cases failed: {failed}"
analyst_hits = [r for r in results if r["role"] == "compliance_analyst"]
assert all("POL-AML-008" not in s for r in analyst_hits for s in r["retrieved_sections"] + r["citations"])
backends = sorted({r["backend"] for r in results})
generations = sorted({r["generation"] for r in results})
print(f"RAG eval: {summary['passed']}/{summary['cases']} passed. retrieval_hit_rate={summary['retrieval_hit_rate']}, "
      f"avg_citation_accuracy={summary['avg_citation_accuracy']}, avg_groundedness={summary['avg_groundedness']}, "
      f"avg_latency_ms={summary['avg_latency_ms']}. backend={backends} generation={generations}")
