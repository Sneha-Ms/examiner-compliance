# operations.md — CI/CD, rollback and runbook (REQ-V10, DEL-16, DEL-17)

Labels: **Implemented** = works in the Free Edition workspace / this repo; **Designed** = production.

## 1. CI/CD flow

```
feature branch ──► pull request ──► CI (GitHub Actions, .github/workflows/ci.yml)
                                     ├─ pytest on Python 3.11 (unit + agent tests, no Spark)      Implemented
                                     └─ databricks bundle validate -t dev (only if secrets exist)  Implemented
        review + merge to main
                 │
                 ▼
     databricks bundle deploy -t dev  ──► job run (02 → 09; 09 = tests in the workspace)          Implemented (CLI or UI)
                 │
     manual approval (GitHub environment "production", required reviewers)                         Designed
                 ▼
     databricks bundle deploy -t prod  (prod workspace + catalog, run_as service principal)        Designed (commented job in ci.yml)
```

| Piece | File | Notes |
|---|---|---|
| Bundle root | `databricks.yml` | targets `dev` (default, development mode) and `prod`; variables `catalog`, `as_of_date`, `period`, `warehouse_id` (lookup by name) |
| Job | `resources/examiner_job.yml` | 8 serverless notebook tasks, linear DAG, job parameters → widgets, `max_concurrent_runs: 1`, 2 h timeout |
| CI | `.github/workflows/ci.yml` | secrets `DATABRICKS_HOST`, `DATABRICKS_TOKEN` (PAT, dev only); prod would use the service principal's OAuth client ID / secret |
| Tests in the workspace | `notebooks/09_tests.py` | pytest suite + integration + negative tests → `monitoring.test_runs`; the task fails on any FAIL |

Local commands:
```bash
pip install -r requirements-dev.txt && pytest          # 348 tests, about 5 s
databricks auth login --host https://<workspace>.cloud.databricks.com
databricks bundle validate -t dev
databricks bundle deploy -t dev
databricks bundle run -t dev examiner_job              # or: Workflows UI → Run now
```

Branch rules (Designed): `main` protected, PR + 1 review + green CI required; no direct push.

## 2. Rollback

| What went wrong | Roll back with |
|---|---|
| Bad code or notebook | `git revert <commit>` → PR → CI → `databricks bundle deploy -t <target>` (the bundle makes the workspace match Git again) |
| Bad data written to a Delta table | `DESCRIBE HISTORY <table>` → `RESTORE TABLE <table> TO VERSION AS OF <n>` (or `TIMESTAMP AS OF`). Retention of 7 years on evidence, exceptions, summaries and the audit log (ADR-030) |
| Bad model version | Move the alias back: `MlflowClient().set_registered_model_alias("examiner_compliance.ml.exception_risk_model", "champion", <previous version>)`, then rerun 05 with `train_model=false` (scores with the old champion). `monitoring.model_metrics` shows every version |
| Bad configuration (thresholds, rules, scoring weights, RAG settings) | Config is YAML in Git (`config/*.yml`, `rule_version` on results): revert the commit and redeploy, then rerun the period |
| Bad governance change | `governance.sql` is idempotent: revert and rerun 08. A mask can be removed with `ALTER TABLE … ALTER COLUMN … DROP MASK` |

Notes:
- `RESTORE` is not supported on the two masked Silver tables' time travel path (ADR-029). For them,
  rerun 03 (Silver is rebuilt from Bronze, which is insert-only), or drop the mask, restore, set it again.
- A restore is a new Delta version: the history keeps the bad version for the audit.

## 3. Runbook

### 3.1 First setup (once)
1. Workspace → Create → **Git folder** with this repo.
2. Run `00_setup_uc` (catalog, 9 schemas, Volume).
3. Run `01_generate_data` with `drop = 1`, then `02_bronze`, `03_silver`.
4. Run `01_generate_data` with `drop = 2` (the incremental file: late rows + the TXN-50090 correction).
5. Deploy and run the job (§3.2). The first run of 06 creates the Vector Search endpoint and index
   (up to 20 minutes; it continues with TF-IDF if the index is not ready).

### 3.2 Daily run
- `databricks bundle run -t dev examiner_job`, or Workflows → `[dev …] examiner-compliance-pipeline` → **Run now**.
- Defaults: `catalog = examiner_compliance`, `as_of_date = 2026-12-02`, `period = 2026-11`.
- Check: every task green; 09 prints `Tests: N/N PASS`; `monitoring.v_platform_pipeline_failures` has
  no new FAILED row (FALLBACK / SKIPPED rows are expected: CTL-PRV-001 is inactive).

### 3.3 Rerun one period
- **Run now with different parameters** → `period = 2026-10` (or any `YYYY-MM`). 04 runs that month and
  the month before; exception IDs stay the same (MERGE on `exception_key`); test history gets new rows
  with a new `test_run_id`; 08 replaces the dashboard rows of those two months (`replaceWhere`).
- A late file for an old month: drop it in the landing folder, run the job. Auto Loader reads only the
  new file; Silver MERGE updates the changed rows; then rerun the affected period.

### 3.4 A task failed
1. Workflows → the run → the red task → read the error (the notebook output shows the failing cell).
2. `SELECT * FROM examiner_compliance.monitoring.pipeline_runs WHERE status = 'FAILED' ORDER BY started_at DESC`.
3. Fix the cause (code → PR → deploy; data → see 3.3), then **Repair run**: it reruns only the failed
   task and the tasks after it. Every task is idempotent, so a repair never duplicates data.
4. 09 failed: its table shows which check failed (`monitoring.test_runs`, `status = 'FAIL'`, `detail`).

### 3.5 Vector Search endpoint or index not ready
- Symptom: 06 prints `Retriever backend: tfidf (Vector Search not available, using TF-IDF: …)` and logs a
  `FALLBACK` row in `pipeline_runs`; each RAG answer records `backend = tfidf`.
- Nothing to do for the run: TF-IDF is calibrated (`rag.yml → tfidf.min_score`) and the evals still pass.
- To get Vector Search back: Compute → Vector Search → `examiner-vs` → check the endpoint is ONLINE and
  the index `serving.policy_chunks_index` has finished its sync; rerun 06 (it syncs), then 07.
- If the index is broken: delete the index (not the endpoint) and rerun 06 (creates it again).

### 3.6 LLM endpoint unavailable
- RAG (06): the answer falls back to the extractive template with citations (`generation = template`,
  `fallback_reason` says why). The agent (07) uses the template by default anyway (ADR-028).
- Check Serving → `databricks-meta-llama-3-3-70b-instruct`. If the model was renamed, change
  `config/environment.yml → models.chat` (PR + deploy).

### 3.7 Free Edition quota exceeded
- Symptom: tasks fail with a quota / compute-unavailable message, or compute stops for the day.
- Wait for the daily reset, then **Repair run** (idempotent). To save quota: run 06 with
  `backend = tfidf` and `use_llm = false`, and 05 with `train_model = false`.
- Data volumes are deliberately small (ADR-015); do not raise them for a demo.

### 3.8 Demo reset
1. `01_generate_data` with `reset = true`, `drop = 1` (deletes landing files, the stream checkpoint and
   the Bronze/Silver tables) → `02_bronze` → `03_silver`.
2. `01_generate_data` with `drop = 2`.
3. Run the job. Gold is not deleted: the MERGE keeps the same exception IDs (EXC-10025, EXC-10031 are
   pinned). 08 sets the column masks again on the new Silver tables.
4. Full reset (also Gold, ML scores, monitoring): drop those tables first, e.g.
   `DROP TABLE examiner_compliance.gold.gold_compliance_exceptions` (and the other Gold / ML /
   monitoring tables), then steps 1–3. The pinned IDs and the seed give the same numbers again.
5. Human-review demo: run 07 by hand with `reviewer = mgr_compliance_01`, a decision and a reason.

### 3.9 Contacts and alerts (Designed)
- Job failure → e-mail / Slack webhook to the platform on-call (`email_notifications` example in the job YAML).
- CRITICAL exception → `monitoring.notifications` today (Simulated); production: a Workflows
  notification or a webhook to the case-management system, still with human review.
