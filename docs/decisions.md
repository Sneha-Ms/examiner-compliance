# decisions.md — Architecture decision records

Format: context → decision → consequence. Do not edit an accepted ADR. To change it, add a
new ADR and mark the old one "Superseded by ADR-xxx".

---

### ADR-001 — Platform: Databricks Free Edition
- **Context:** Only Databricks Free Edition is available. It has serverless compute only, a daily quota, one Vector Search endpoint and limited model serving.
- **Decision:** Build everything on Free Edition. Label each feature Implemented / Simulated / Designed.
- **Consequence:** Small data volumes. No continuous streams. Production features (AI Gateway, dev/test/prod workspaces, SSO groups) are documented, not built.

### ADR-002 — Catalog name
- **Decision:** Use catalog `examiner_compliance` with 9 schemas.
- **Fallback:** If `CREATE CATALOG` is not allowed, use the default `workspace` catalog and keep the same 9 schema names. Only `config/environment.yml → catalog` changes.

### ADR-003 — Synthetic data and landing zone (drops changed by ADR-015)
- **Decision:** A Python generator (`src/examiner/datagen/`, seed 42) writes CSV/JSON files to the UC Volume `/Volumes/<catalog>/reference/landing/<dataset>/`. Transactions arrive as 3 file drops to demonstrate incremental loads and late arrivals.
- **Consequence:** Fully reproducible. The planted scenarios in `controls_spec.md` §3 are hard-coded in the generator.

### ADR-004 — Control definition split (template parameters changed by ADR-017)
- **Context:** The assessment requires a metadata-driven engine and a control catalogue with business fields.
- **Decision:** Business metadata (owner, severity, threshold, policy, active_flag) comes from the catalogue dataset through Bronze → Silver. Technical logic (population SQL, exception SQL template, entity key, expected evidence items) is in `config/control_rules.yml`, keyed by `control_id`. The engine joins them at run time and renders SQL templates with parameters (`{catalog}`, `{period_start}`, `{period_end}`, `{threshold_amount}`).
- **Consequence:** To add a control, add one catalogue row and one YAML block. No new notebook. Rule changes are versioned in Git (`rule_version`).

### ADR-005 — Stable exception IDs
- **Decision:** `exception_key = sha2(control_id||entity_id||period)`. MERGE on `exception_key`. `exception_id` is assigned one time. `reference.pinned_exception_ids` reserves `EXC-10025` and `EXC-10031`.
- **Consequence:** Reruns do not create new IDs. The demo request always finds EXC-10025.

### ADR-006 — Fields added beyond the required list
- **Decision:** Add `approval_id, approver_employee_id, evidence_id` (transactions); `related_transaction_id, due_date, days_late` (reports); `access_record_id, access_status, manager_id, employee_name` (access); `customer_name, date_of_birth, email, last_customer_activity_date` (customers).
- **Reason:** Controls need them (approval evidence, deadlines, recertification), and the PII columns show masking.

### ADR-007 — Hybrid risk scoring
- **Decision:** `final = 0.6 × rule_score + 0.4 × 100 × p_confirm`. The rule score is transparent and has regulatory floors. The ML model (logistic regression first; GBM if time) learns from historical reviewer outcomes. CRITICAL severity → band ≥ High.
- **Consequence:** Explainable (`top_risk_factors`). The model only prioritizes; it never decides.

### ADR-008 — Deterministic agent orchestrator
- **Context:** Compliance needs reproducible, auditable behaviour. Free Edition does not support Agent Bricks.
- **Decision:** A Python orchestrator calls the six tools in a planned order. The LLM is used only to write the narrative from tool outputs. The production path is the Mosaic AI Agent Framework (ResponsesAgent) + Model Serving + AI Gateway.
- **Consequence:** No free-form tool selection by the LLM in the prototype. Easier to test and to explain. The production path is in the README roadmap.

### ADR-009 — LLM availability fallback
- **Decision:** Use a Foundation Model API pay-per-token chat endpoint if Free Edition lists one. If not, use a template renderer that fills the 11-section format from tool outputs.
- **Consequence:** The demo works in both cases. The label changes (Implemented vs Simulated).

### ADR-010 — RAG design (fallback changed by ADR-015)
- **Decision:** Chunk by policy section (one section = one chunk, with a heading prefix). Store metadata columns. Use a Vector Search Delta Sync index with managed embeddings on `serving.policy_chunks`. Filter on `access_classification` at query time. Answer only if top score ≥ threshold; else "not found in approved documents". Fallback: BM25 (`rank_bm25`) in Python.
- **Consequence:** Citations are exact (title, version, section). Fits one endpoint.

### ADR-011 — Streaming trigger
- **Decision:** All streams use `trigger(availableNow=True)`. Near-real-time is shown by a second file drop, then a rerun.
- **Consequence:** Protects the daily quota. Production: `processingTime` trigger or a continuous pipeline.

### ADR-012 — Reproducible demo date
- **Decision:** `as_of_date = 2026-12-02` in config; "previous month" = 2026-11. All overdue and age calculations use `as_of_date`, not `current_date()`.

### ADR-013 — Code organization and tests
- **Decision:** Logic in the `src/examiner` package; notebooks are thin. Pure-Python logic (scoring, validators, guardrails, rule rendering) has pytest unit tests that run locally and in CI. Spark-dependent tests run in a Databricks notebook (`tests/run_tests`).

### ADR-014 — Exception status
- **Decision:** The system can set exception status only to OPEN, UNDER_REVIEW or ESCALATED. Only a human can set issue status to VALIDATED or CLOSED, recorded in `closed_by`. A negative test proves the agent and scoring code cannot write these values.

### ADR-015 — Lean scope for a Sunday 29 Nov submission
- **Context:** The submission is due Sunday afternoon. The build must fit in about 12 hours.
- **Decision:**
  - Build only what the assessment asks, at the smallest size that proves it.
  - Data volumes are reduced (`data_dictionary.md` §5). The data window is 2026-09 → 2026-11.
  - Transactions arrive in 2 drops, not 3. This partly supersedes ADR-003.
  - CTL-TXN-002 uses 2 sub-rules: structuring and high-risk geography. Rapid movement is Designed.
  - Expected reports come from one `reference.report_calendar` table, with due dates and source amounts set by the generator. No deadline-rule engine.
  - The ML training set is generated directly as labelled data. Controls are not replayed over history.
  - The RAG fallback is TF-IDF (scikit-learn), not BM25. This partly supersedes ADR-010.
  - Designed only: DLT version, Genie, row filters, real groups, dev/test/prod, model serving for the risk model, AI Gateway, Lakehouse Monitoring.
  - Deliverable docs are merged into fewer files (README, model_card, evaluation, governance, operations).
- **Consequence:** Every assessment section is still covered and demonstrable. The items that are only Designed are listed in the README productionization section.

### ADR-016 — Bronze and Silver ingestion details
- **Context:** The Bronze and Silver build needed some design choices that earlier ADRs do not cover.
- **Decision:**
  - **Bronze is all STRING.** Every business column is read as STRING with an explicit schema. A bad value never breaks the read. Bronze checks required columns and test-casts typed columns with `try_cast`; failing rows go to `bronze_quarantine` with an `error_reason`. Silver does the real casts.
  - **batch_id = file name.** Files are named `<SOURCE>-<yyyymmdd>-<seq>` (e.g. `CORE-20261130-01.json`). Bronze reads `_metadata.file_name`, so batch IDs are deterministic and sort in delivery order.
  - **Bronze MERGE on record_hash, insert only.** Exact duplicates in a file are dropped first (`dropDuplicates`), then `WHEN NOT MATCHED THEN INSERT`. A changed row (same business key, new hash) is a new Bronze row: Bronze keeps the history.
  - **Silver "latest wins"** = highest `bronze_batch_id` per business key (tie-break `record_hash`). The Silver MERGE updates a row only when a column changed (null-safe `<=>` on every column except `silver_processed_at`), so a rerun writes nothing.
  - **Late arrival** = a transaction in a later batch than the first batch that delivered its month. This tells the control engine which periods to rerun.
  - **foreachBatch on serverless:** the micro-batch function may run in a separate Python process that cannot see the repo folder, so `bronze.py` registers the `examiner` package with `cloudpickle.register_pickle_by_value`.
  - **Reference tables** (fx rates, matrices, report calendar, pinned IDs, attestations) and `ml.exception_training_set` are written straight to Delta by `01_generate_data`. They are not source feeds.
  - **The generator is pure Python** (no Spark), so it is unit-tested locally. The tests re-implement each control rule in Python and prove that only the planted rows fail.
- **Consequence:** Simple to explain and rerun-safe. The planted IDs are fixed in code, not dependent on random draws.

### ADR-017 — Control engine execution and sub-rule aggregation
- **Context:** ADR-004 splits business metadata and SQL logic. The engine needed rules for how one
  control with several sub-rules becomes test results and exceptions.
- **Decision:**
  - **Template parameters:** only `{catalog}`, `{period_start}`, `{period_end}`, `{as_of_date}`.
    `render()` rejects any other placeholder and any stray brace, and checks each value
    (plain identifier or ISO date). Thresholds are written in the YAML SQL. This replaces the
    parameter list of ADR-004 (`{threshold_amount}` is not used).
  - **One query per control:** `WITH population AS (...), hits_1 AS (<sub-rule 1>), ...` and the
    sub-rules joined with `UNION ALL`. Every branch returns the same standard columns
    (entity_id, source_record_id, business_unit, actual, variance, impact, timestamps, lineage).
  - **Entity grain:** `population_count = count(DISTINCT entity_id)` over the population and
    `exception_count` = distinct failing entities, so the rate compares like with like. For
    CTL-ACC-001/002 the entity is employee + application (the SoD population is employee-application
    pairs, not employees).
  - **Aggregation:** one exception per (control_id, entity_id, period). `exception_subtype` lists
    every failed sub-rule by priority; the first one is the primary. Severity = highest sub-rule
    severity (a sub-rule may set a lower severity than the control, e.g. a standard review overdue is
    MEDIUM). Detection confidence = highest. Impact = sum over distinct source records.
  - **Spark finds, Python assembles:** the SQL runs in Spark over the full Silver tables. The hits are
    collected (exceptions are rare by design: 59 in the demo) and `logic.py` (pure Python) does the
    aggregation, status, IDs, links, repeats and evidence. That logic is unit-tested without Spark.
  - **exception_key** = `sha2(concat_ws('||', control_id, entity_id, period), 256)`.
  - **New IDs:** max existing ID + 1, in the order (period, control_id, entity_id), never a pinned or
    used value. `test_run_id` = `TR-<period>-<UTC timestamp>`; all controls of one run share it.
  - **Inactive or undefined controls** are skipped and logged in `monitoring.pipeline_runs`
    (status `SKIPPED`). CTL-PRV-001 has a YAML block on purpose, so the active flag is the only
    reason it is skipped.
- **Consequence:** A new control or sub-rule is YAML only. At high volume, the same Python functions
  can run as a Spark `groupBy` / pandas UDF; the hits list is the only part that grows with data.

### ADR-018 — Issue linking
- **Context:** The risk score and the agent need the remediation issue behind an exception.
  `silver_compliance_issues` has `control_id` but no entity.
- **Decision:** Links are configured per control in `control_rules.yml → issue_links`: (sub-rule,
  optional `entity_like` SQL LIKE pattern) → issue_id. For an exception with several sub-rules,
  the sub-rules are checked in priority order and the first matching link wins. No match →
  `linked_issue_id = NULL`. ISS-301 links only to CTL-ACC-001 / TERMINATED_WITH_ACCESS. Issues
  that are already VALIDATED or CLOSED are not linked (ISS-305, ISS-307, ISS-311, ISS-312).
- **Consequence:** Links are explicit, reviewed in Git and explainable. In production, the GRC
  system would hold the link (exception_id on the issue), and this table would only propose it.

### ADR-019 — Evidence assembly
- **Context:** REQ-E01..E03 need traceable evidence, including evidence that is missing.
- **Decision:**
  - `evidence_items` per control in the YAML: one `SOURCE_RECORD` item (the failing rows) and
    `RELATED_RECORD` items, each with a lookup SQL that returns rows keyed by `entity_id`.
    No row → a `GAP` evidence row. `evidence_completeness` = items found / items expected.
  - CTL-ACC-001 expects the access record, the HR record (HR termination date, delivered joined to
    the IAM extract) and the manager attestation. EMP-1033 has no attestation → EVD-10025-03 = GAP, 67%.
  - Lookups are point-in-time: an attestation dated after the period end does not count
    (two 2026-10 access exceptions get a GAP for this reason).
  - `evidence_id` = `EVD-<exception number>-NN`, numbered in item order, then record ID.
  - `lineage_ref` = `<schema.table>@v<Delta version>|batch=<bronze_batch_id>|hash=<bronze_record_hash>`.
    Reference tables have no Bronze lineage (`batch=n/a|hash=n/a`). A GAP row stores the version
    of the table where the absence was seen.
  - `control_logic_applied` stores the rendered SQL (population CTE + sub-rule SQL) for source rows
    and the rendered lookup SQL for related and GAP rows.
  - Write: MERGE on `evidence_id`; old rows of the same exceptions that a rerun no longer produces
    are deleted (`WHEN NOT MATCHED BY SOURCE`). Evidence of exceptions that are not seen again is kept.
- **Consequence:** A reviewer can open the exact Silver row with `VERSION AS OF` and follow the
  hash back to Bronze. Missing evidence is a visible row, not a silent absence.

### ADR-020 — Risk scoring implementation
- **Context:** ADR-007 fixes the hybrid formula. This ADR sets the implementation details.
- **Decision:**
  - Features are computed for every open exception (any period) in one SQL query.
    `age_days` = `as_of_date` − date of `created_at` (first insert, kept on reruns), floor 0.
    `bu_open_exceptions` = open exceptions in the same business unit and period.
    `days_overdue` = from the linked issue in `silver_compliance_issues`.
  - The rule score is pure Python (`scoring/rules.py`); the band uses the rounded final score.
  - The model is trained inside `05_risk_scoring` (Free Edition, one job). Each training run registers
    a new UC model version and moves `champion`. The widget `train_model=false` scores with the
    existing champion only.
  - The model is logged with `serialization_format="cloudpickle"` (the Databricks default, set
    explicitly so that every MLflow version behaves the same), a signature and an input example.
  - Scoring loads the champion with `mlflow.sklearn.load_model` and calls `predict_proba` on a pandas
    DataFrame (no `spark_udf`, no serving endpoint).
  - `ml.exception_risk_scores`: MERGE on `exception_id` (one current score; history = Delta versions).
    Only `risk_score` and `risk_band` are merged back into the exceptions; never `status`.
- **Consequence:** Reruns give the same scores (deterministic training, seed 42), with a new model
  version number. Production: separate training job, validator-approved alias change (model card §10).


### ADR-021 — Retriever abstraction and TF-IDF fallback
- **Context:** Free Edition has one Vector Search endpoint, and provisioning can be slow or fail.
  Vector Search setup is timeboxed to 30 minutes. ADR-015 chose TF-IDF as the fallback.
- **Decision:**
  - One interface: `search(query, allowed_classifications, top_k, doc_id) -> (hits, backend)`.
    Two implementations: `VectorSearchRetriever` (Delta Sync index on `serving.policy_chunks`, managed
    embeddings `models.embedding`, TRIGGERED pipeline, endpoint `examiner-vs` reused if it exists) and
    `TfidfRetriever` (scikit-learn, word 1–2 grams, English stop words, cosine similarity).
  - `FallbackRetriever` wraps them. Setup (06): endpoint ONLINE → index exists → index ready → sync,
    polled every 20 s with a 20-minute timeout. On a timeout or any error it logs the reason in
    `monitoring.pipeline_runs` (status `FALLBACK`) and uses TF-IDF. A query-time error also falls back,
    for that query only. Every answer and eval row records the backend that served it.
  - The classification filter is part of the search in both backends (Vector Search `filters`;
    TF-IDF skips the chunk before scoring). A second check drops any hit outside the role.
  - 07 only connects to the index (no create, no sync). TF-IDF in 07 is built from the same
    `serving.policy_chunks` table, so both notebooks use the same chunks.
  - The index syncs only the columns that `search()` returns (`columns_to_sync`).
- **Consequence:** The demo works with or without Vector Search; the label is Implemented (Vector
  Search) or Simulated (TF-IDF). The rest of the code (answer, agent, eval) does not change.
  Superseded detail: the BM25 fallback of ADR-010 (already replaced by ADR-015).
- **Amendment (2026-11-28, first workspace run):** an index can be ONLINE (queryable) while a sync
  still runs, and the API refuses a new sync then ("Index is not ready to sync yet. Pipeline is in
  state RUNNING"). Setup now waits for `ONLINE_NO_PENDING_UPDATE` before it syncs, retries a refused
  sync until the timeout, and does not sync a new index (its first sync starts by itself). A
  `…FAILED` state is checked first, so `ONLINE_PIPELINE_FAILED` is no longer taken as ready.

### ADR-022 — min_score calibration
- **Context:** "Not found in approved documents" needs a score cut-off. Scores are on different
  scales per backend (TF-IDF cosine vs. Vector Search similarity).
- **Decision:**
  - One cut-off per backend in `rag.yml` (`tfidf.min_score`, `vector_search.min_score`).
  - Rule: the midpoint between the highest top-1 score of the out-of-scope question and the lowest
    top-1 score of the 5 required questions. `06_rag` §4 prints the top-5 scores and the suggestion.
  - TF-IDF (8 policy files, 2026-11-28): lowest positive top-1 = 0.155 (RAG-03 "transaction approval
    and release"), out-of-scope top-1 = 0.000 → **0.08** (margin 0.075 each side).
  - A higher cut-off (0.12) would remove more weak secondary passages (template citation accuracy
    0.8 instead of 0.6) but would leave only 0.035 below the weakest positive. We keep the midpoint:
    a missed policy is worse than an extra cited passage that a reviewer can ignore.
  - Vector Search: provisional 0.55 until the workspace run prints the scores; then set the midpoint.
  - **Amendment (2026-11-29, workspace run of 06 §4):** Vector Search (gte-large-en) lowest positive
    top-1 = 0.6118 (RAG-03), out-of-scope top-1 = 0.4618 (RAG-06) → **0.54** (margin 0.075 each side).
    The scores sit in a narrow band (an unrelated question still scores 0.46), so the cut-off is
    needed. RAG-07 (analyst, restricted topic) scores 0.5763 on allowed AML passages: the role filter,
    not the cut-off, keeps POL-AML-008 out.
- **Consequence:** Simple, explainable, the same rule for both backends. Limitation: TF-IDF cannot
  separate near-domain questions (e.g. "parental leave policy for employees" scores 0.19). The LLM's
  `NOT_FOUND` instruction is the second layer; semantic search should separate them better.

### ADR-023 — Role to access-classification mapping
- **Context:** POL-PRV-004 §2: analysts see PUBLIC and INTERNAL, managers also CONFIDENTIAL,
  RESTRICTED only the AML investigations role. Free Edition has no real groups (REQ-V03).
- **Decision:** `rag.yml → roles`: `compliance_analyst` = PUBLIC, INTERNAL; `compliance_manager` =
  + CONFIDENTIAL; `aml_investigator` = + RESTRICTED (cumulative). An unknown role is rejected (fail
  closed). The role is a parameter of every search (notebook widget). POL-AML-008 (RESTRICTED) exists
  only to prove the filter: tests and evals check that an analyst never retrieves it, and that an
  investigator does (positive control).
- **Consequence:** Simulated identity. Production: map the role from the caller's Unity Catalog group
  (or the serving endpoint's identity), and keep the filter inside the index query.

### ADR-024 — LLM output validation and template fallback
- **Context:** An LLM can cite a section it did not get, drop a citation or write a determination.
- **Decision:**
  - The chat model is called through `mlflow.deployments.get_deploy_client("databricks")` at
    temperature 0 (`src/examiner/llm.py`), passed into the code as a plain function (fake in tests).
  - RAG answer: no hit above `min_score` → "Not found in approved documents." with no LLM call. Else
    the LLM answers only from the passages and cites `[<doc_id> v<version> §<section>]`, or replies
    `NOT_FOUND`. Every bracket that names a policy must parse and be one of the retrieved passages, and
    there must be at least one. Otherwise, or if the call fails, the extractive template answer is used
    (the 2 best passages, 3 sentences each, every sentence cited). `generation = llm | template | none`.
  - Agent narrative: the LLM may only reword the template response. Its text must pass the same
    validator as the template: the 11 headings in order, a tag on every bullet, valid citations, no
    forbidden wording, no email, no new IDs and no dropped IDs. Then code sets the Human Review section.
    A rejected rewrite is audited (`llm_narrative`, `REJECTED`) and the template is used.
    (The agent rewrite is off by default since ADR-028; these rules apply when it is turned on.)
- **Consequence:** An LLM failure can make the text less fluent, never wrong or unsafe. The eval
  records which path produced each answer.

### ADR-025 — Agent data access: Db interface, fixed SELECTs, named parameters
- **Context:** REQ-X08 requires read-only tools that reject arbitrary SQL.
- **Decision:** Tools depend on a small `Db.query(sql, params) -> list[dict]` interface. `SparkDb`
  calls `spark.sql(sql, args=params)` with named markers (`:exception_id`). The 11 statements are
  constants in `tools.py`; only the catalog (from config, checked as an identifier), a fixed optional
  business-unit clause and the LIMIT from `agent.yml` are part of the text. `query()` refuses anything
  that is not one SELECT. Inputs are validated by regex before any query. Tests use a fake Db
  (SQLite in memory) that runs the same SQL, so the real statements are tested locally.
- **Consequence:** No user value is ever formatted into SQL (a test checks every recorded query).
  Production: the agent runs as a service principal with SELECT-only grants on gold / silver views.

### ADR-026 — run_control_test is read-only
- **Context:** REQ-X01 names a tool `run_control_test(control_id, period)`. Re-running a control would
  write Gold tables (test results, exceptions, evidence, notifications).
- **Decision:** The agent tool returns the latest **stored** result (`is_latest = TRUE`) for the control
  and period. It never re-runs the engine and never writes. Only notebook 04 (the engine, a scheduled job
  task) writes test results. The docstring says this.
- **Consequence:** The agent stays read-only and reproducible (the answer cites `test_run_id`). To get
  a fresh result, a human reruns 04 with the `period` parameter (REQ-C09).

### ADR-027 — Examiner response format and plan details
- **Decision:**
  - The response always has the 11 headings of specs §9, in order. Every bullet is tagged `[FACT]`,
    `[MODEL OUTPUT]` (risk score, band, priority, p_confirm) or `[RECOMMENDATION]`. Severity (rule result)
    and risk band (model output) are reported separately.
  - Every GAP row in scope is listed under "Data or Evidence Gaps"; so are IDs that were not found and
    tool calls that failed. An unknown ID is stated as not found; nothing is invented.
  - "Human Review Required: YES …" is written by code after any LLM step. Each completed request writes
    one `gold_examiner_summary` row with `human_review_status = PENDING_REVIEW`.
  - `record_human_review(summary_id, reviewer, decision, comment)` is not an agent tool (not in the
    allowlist). It updates only the review fields of one PENDING_REVIEW summary and is audited.
    Approving a summary does not close or change any issue or exception.
  - Policy searches: each control's policy ("<control name> requirements", filtered to the referenced
    document), each requested exception's failed sub-rules in words, critical escalation, human review,
    and (when present) overdue remediation and evidence gaps. A request with no domain and no ID is a
    policy question: only `search_policy(prompt)` runs.
  - A business unit is parsed only when it is named as one ("Wealth business unit"), so "compliance
    exceptions" does not select the Compliance BU.
- **Consequence:** The output is predictable and testable. Recommendations come from fixed rules
  (escalation, revised plan, missing evidence), not from the LLM.

### ADR-028 — Agent response: template by default, LLM rewrite optional
- **Context:** The workspace run (2026-11-29) measured the optional LLM rewrite of the
  agent response. It took 78 s of the 97 s scenario (61 s in AGT-01), rewrote ~3,500 tokens and
  changed little wording (e.g. "Reviewer to confirm" stayed). One of the two scenario rewrites was rejected
  by the validator (markdown headings; fixed since). The RAG answers, by contrast, take ~2.5 s and
  improve citation accuracy (0.60 template → 0.83 LLM).
- **Decision:**
  - `agent.yml → llm.enabled: false`. The agent response is the deterministic template: facts from the
    tools, recommendations from fixed rules, every bullet tagged, validated (ADR-024, ADR-027).
  - The LLM stays where it adds value: grounded policy answers in `06_rag` (ADR-024).
  - The rewrite code, its validator and tests stay. The 07 widget `use_llm` (`config` | `true` |
    `false`) turns it on for one run; `config` follows `agent.yml`.
  - Updates ADR-009 for the agent narrative: the template is the default, not only the fallback.
- **Consequence:** The scenario runs in about 20 s instead of ~97 s, with the same output every time,
  which suits a regulator-facing audit trail. The cost is less fluent wording. `generation =
  template` in `gold_examiner_summary` and the eval shows which path produced each response.
  Production: an LLM could write a short executive summary at the top (validated the same way)
  instead of rewriting the whole response.

### ADR-029 — PII column masks
- **Context:** REQ-V04 asks for a column mask on PII. Silver is rebuilt by `merge_latest()`, which
  compares every target column with the source. Delta time travel is not supported on a table with
  a table-level column mask (Databricks docs, "Row filters and column masks").
- **Decision:**
  - Masks on the 4 PII columns of Silver: `silver_customer_account.customer_name, email,
    date_of_birth` and `silver_employee_access.employee_name`. Functions in `reference`:
    `mask_pii_string` (else `***MASKED***`) and `mask_pii_date` (else NULL: a DATE column cannot hold text).
  - Clear values for the group `pii_readers` and for the **pipeline identity**
    (`governance.yml → pipeline_identity`, blank = the user who runs 08; prod = the job's service
    principal). The pipeline identity must see clear values: a masked target value looks changed to
    the MERGE, so every rerun would update every row. 08 and 09 rerun the MERGE after the masks and
    assert 0 inserted / 0 updated.
  - The mask body uses built-ins only (`is_account_group_member`, `current_user`): MERGE does not
    support masks with nested functions.
  - Bronze is not masked: no analyst, manager or agent has any Bronze grant (ADR-030). Bronze PII
    columns are tagged `pii=true`.
  - Record-level lineage of the masked tables resolves through Bronze, not time travel: Bronze is
    insert-only (MERGE on `record_hash`), so `hash=` in `lineage_ref` always finds the exact source
    row. The evidence tables (Gold) have no mask, so time travel on them works. `DESCRIBE HISTORY`
    still works on the masked tables (08 checks it), so 04 keeps writing `@v<version>`.
  - Demo: one user cannot query as another, so `reference.pii_mask_preview(value, reader, in_group)`
    is the same rule with the reader as a parameter (a unit test checks both bodies match).
  - Row filter on `business_unit`: Designed (SQL in `docs/governance.md` §5).
- **Consequence:** PII is masked for everyone except named readers and the pipeline, with no effect
  on idempotency. Time travel on the two masked Silver tables needs the mask dropped by an owner
  (audited), or ABAC policies in production (time travel with ABAC is in Beta on DBR 19).

### ADR-030 — Governance as one SQL file, GRANTs Designed when groups are missing
- **Context:** Free Edition has no account console and no SCIM, so groups may not be creatable, and
  UC grants need account-level principals.
- **Decision:**
  - All governance DDL is in `notebooks/sql/governance.sql` (sections comments, owners, tags,
    retention, agent_views, masks, grants), run by 08 through `examiner.governance` (`${...}`
    placeholders, every value checked against a safe pattern, split on `;`).
  - 08 first tries to create the 5 groups (`databricks-sdk`). If that fails, the grants section is
    skipped and printed as **Designed**; if a GRANT itself fails, that statement is Designed. An
    error in any other section stops 08.
  - Owner = the user who runs 08 (Free Edition). Production: a group (`data_engineer`).
  - Least privilege: analysts get no Bronze; the agent's service principal gets SELECT only on Gold,
    ML and serving (the PII-free views `serving.v_agent_control_catalogue`,
    `serving.v_agent_compliance_issues` and `policy_chunks`), nothing on Bronze or Silver. The
    prototype tools still read the two Silver tables directly (they run as the user); pointing them
    at the views is a table-name change in production.
  - Retention: `delta.logRetentionDuration` and `delta.deletedFileRetentionDuration` = 2,555 days on
    evidence, exceptions, the examiner summary and the agent audit log.
- **Consequence:** The same file is the deliverable (DEL-02), the runbook and the test subject (unit
  tests check the matrix). Whether the GRANTs ran or are Designed is printed by 08.

### ADR-031 — Dashboard data: one Gold table with ALL rows, one view per widget
- **Decision:**
  - `gold_compliance_dashboard` grain = period × control × business unit, plus a `business_unit =
    'ALL'` row per period × control. Control-level measures (controls_evaluated = 1,
    controls_failed, exception_rate) are only meaningful on ALL rows; unit rows have 0 / 0 / NULL
    there, so a SUM over all rows still counts each control once. Repeat = `repeat_count_12m ≥ 1`;
    overdue = the linked issue `is_overdue`; trend = change from the month before (NULL if that month
    was not tested). Written with `replaceWhere` on the periods (08 writes twice and compares).
  - `monitoring.model_metrics`: full refresh from the UC registry with `MlflowClient` (one row per
    version, champion flagged). The registry is the source of truth.
  - One SQL view per widget (`gold.v_dash_*`, `monitoring.v_platform_*`) in
    `resources/dashboards/*.sql`, created by 08. A widget is `SELECT * FROM <view>`.
  - The AI/BI dashboards are built in the UI from the views and exported to
    `resources/dashboards/*.lvdash.json` (manual step; the bundle block is ready, commented).
    *Update 2026-11-29:* exported and enabled; `bundle deploy -t dev` creates both dashboards.
- **Consequence:** The widget logic is versioned, tested and visible in UC lineage; the dashboard
  JSON only holds layout. A Genie space (Designed) can use the same views.

### ADR-032 — Asset Bundle, job and CI
- **Decision:**
  - `databricks.yml`: targets `dev` (default, development mode) and `prod` (Designed: other catalog,
    `/Shared` root path, `run_as` a service principal). The host is not in the file: the CLI takes
    it from `DATABRICKS_HOST` or the CLI profile. `warehouse_id` is looked up by name.
  - `resources/examiner_job.yml`: serverless notebook tasks 02 → 09 in a linear DAG (one task at a
    time, below the limit of 5), job parameters `catalog`, `as_of_date`, `period` → widgets,
    `max_concurrent_runs: 1`, 2-hour timeout, email-on-failure as a commented example. 00 and 01
    stay manual (setup, demo reset).
  - Every job notebook runs unattended: all widgets have defaults; 07 skips the review cell when
    `reviewer` is blank (a job never approves anything).
  - `09_tests` runs the repo's pytest suite in the workspace with `pytest.main()`, then integration
    and negative checks, writes `monitoring.test_runs` and fails the task on any FAIL.
  - `.github/workflows/ci.yml`: pytest on Python 3.11 on push and PR; `bundle validate` only when
    the `DATABRICKS_HOST` and `DATABRICKS_TOKEN` secrets exist (else a notice); a commented
    `deploy -t prod` job behind a GitHub environment with required reviewers.
- **Consequence:** One command deploys the job; CI stays green on forks without secrets; the
  production path (approval, service principal, separate catalog) is written down and ready.
