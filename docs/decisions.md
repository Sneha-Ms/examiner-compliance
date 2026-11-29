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

