# data_dictionary.md — Tables and columns

Catalog: `examiner_compliance`. All data is synthetic. PII columns are tagged `pii=true`.

## 0. Common columns

**Bronze metadata (every Bronze table)**

| Column | Type | Meaning |
|---|---|---|
| ingestion_timestamp | TIMESTAMP | When the row was loaded |
| batch_id | STRING | Deterministic: `<source_system>-<file_date>-<seq>`, e.g. `CORE-20261130-01` |
| source_file | STRING | Full path of the landing file (`_metadata.file_path`) |
| source_system | STRING | CORE_BANKING, SWIFT, CARDS, IAM, HR, REG_REPORTING, GRC |
| record_hash | STRING | SHA-256 of business columns (nulls → `<NULL>`), separator `||` |
| _rescued_data | STRING | Auto Loader rescued column (malformed fields) |

**Silver lineage (every Silver table)**

| Column | Type | Meaning |
|---|---|---|
| bronze_record_hash | STRING | Link back to the Bronze row |
| bronze_batch_id | STRING | Batch that delivered the row |
| source_file | STRING | Carried from Bronze |
| silver_processed_at | TIMESTAMP | When Silver processed the row |
| is_late_arriving | BOOLEAN | Row arrived after its period was first processed |
| dq_flags | ARRAY<STRING> | Data-quality warnings that did not block the row |

---

## 1. Source datasets → Bronze → Silver

### customer_account (source: CORE_BANKING, CSV)

| Column | Type (Silver) | Notes |
|---|---|---|
| customer_id | STRING | `CUST-0001` … |
| account_id | STRING | `ACC-7001` … (business key) |
| customer_name | STRING | **PII**, synthetic, masked for non-managers |
| date_of_birth | DATE | **PII** |
| email | STRING | **PII** |
| risk_rating | STRING | LOW / MEDIUM / HIGH |
| country_code | STRING | ISO-2 |
| account_status | STRING | ACTIVE / DORMANT / CLOSED (standardized from mixed case and codes such as `A`, `D`) |
| account_open_date | DATE | |
| account_close_date | DATE | NULL if open |
| product_type | STRING | CHEQUING / SAVINGS / BUSINESS / INVESTMENT |
| last_customer_activity_date | DATE | Used to derive DORMANT (≥ 365 days) |

### transaction (source: CORE_BANKING + SWIFT, JSON files → Auto Loader)

| Column | Type (Silver) | Notes |
|---|---|---|
| transaction_id | STRING | Business key `TXN-50001` … |
| customer_id | STRING | FK |
| account_id | STRING | FK |
| transaction_timestamp | TIMESTAMP | UTC |
| transaction_date | DATE | Derived |
| transaction_type | STRING | CASH_DEPOSIT, CASH_WITHDRAWAL, WIRE_IN, WIRE_OUT, EFT_IN, EFT_OUT, CARD, TRANSFER |
| amount | DECIMAL(18,2) | Original currency |
| currency_code | STRING | CAD / USD / EUR / GBP |
| amount_cad | DECIMAL(18,2) | Derived via `reference.fx_rates` |
| country_code | STRING | Counterparty country |
| channel | STRING | BRANCH / ONLINE / ATM / WIRE / MOBILE |
| status | STRING | PENDING / COMPLETED / REVERSED / FAILED |
| source_system | STRING | CORE_BANKING / SWIFT / CARDS |
| approval_id | STRING | Added field (ADR-006); NULL = no approval |
| approver_employee_id | STRING | Added field |
| evidence_id | STRING | Added field; supporting document reference |
| is_orphan | BOOLEAN | Account not found in customer_account |

### employee_access (sources: IAM + HR, CSV)

| Column | Type (Silver) | Notes |
|---|---|---|
| access_record_id | STRING | Business key `ACR-88001` … |
| employee_id | STRING | `EMP-1001` … (pseudonymized ID) |
| employee_name | STRING | **PII** |
| employee_role | STRING | Payments Analyst, Teller, Treasury Manager, Developer, ... |
| business_unit | STRING | Treasury Ops, Retail Banking, Wealth, Technology, Compliance |
| access_role | STRING | VIEWER, PAYMENT_INITIATE, PAYMENT_APPROVE, ADMIN, DBA |
| application_name | STRING | PAYMENTS-HUB, CORE-BANKING, CRM, GL-LEDGER, REG-PORTAL |
| access_status | STRING | ACTIVE / REVOKED |
| access_granted_date | DATE | |
| access_review_date | DATE | Last recertification date |
| termination_date | DATE | From HR; NULL if employed |
| privileged_access_flag | STRING | Y / N |
| manager_id | STRING | Reviewer |

### regulatory_reporting (source: REG_REPORTING, CSV)

| Column | Type (Silver) | Notes |
|---|---|---|
| report_id | STRING | `REP-LCTR-0001`, `REP-EFTR-0001`, `REP-STR-0001`, `REP-OSFI-LIQ-2026-11` |
| report_type | STRING | LCTR / EFTR / STR / OSFI_CAPITAL / OSFI_LIQUIDITY |
| reporting_period | STRING | YYYY-MM |
| related_transaction_id | STRING | For LCTR / EFTR (added field) |
| reported_amount | DECIMAL(18,2) | |
| submission_status | STRING | SUBMITTED / PENDING / NOT_SUBMITTED / REJECTED |
| submission_timestamp | TIMESTAMP | |
| approval_status | STRING | APPROVED / PENDING / REJECTED |
| due_date | DATE | From `reference.report_calendar` |
| days_late | INT | Derived |

### control_catalogue (source: GRC, CSV)
Columns as in `controls_spec.md` §1, plus `frequency`, `remediation_action`.

### compliance_issues (source: GRC, CSV)

| Column | Type (Silver) | Notes |
|---|---|---|
| issue_id | STRING | `ISS-301` … |
| control_id | STRING | FK |
| exception_id | STRING | Optional link |
| issue_title | STRING | |
| issue_owner | STRING | Team or person |
| business_unit | STRING | |
| severity | STRING | |
| issue_status | STRING | OPEN / IN_PROGRESS / REMEDIATED / VALIDATED / CLOSED |
| opened_date | DATE | |
| target_remediation_date | DATE | |
| actual_remediation_date | DATE | |
| validation_status | STRING | NOT_STARTED / IN_PROGRESS / PASSED / FAILED |
| closed_by | STRING | Human user ID only; never the agent |
| is_overdue | BOOLEAN | Derived: as_of_date > target and status not in (VALIDATED, CLOSED) |
| days_overdue | INT | Derived |

### Quarantine
`bronze.bronze_quarantine`: `source_table, raw_payload, error_reason, source_file, batch_id, ingestion_timestamp, record_hash`.
`error_reason` examples: `MISSING:transaction_id`, `INVALID_DECIMAL:amount`, `INVALID_DATE:account_open_date`,
`INVALID_TIMESTAMP:transaction_timestamp`, `RESCUED_DATA`. Several reasons are joined with `; `.
`record_hash` makes the quarantine MERGE idempotent.

### Bronze column types
Bronze keeps every business column as **STRING**, as the source sent it (ADR-016). Silver casts the types.

### Derived Silver columns (beyond the lists above)

| Table | Column | Type | Meaning |
|---|---|---|---|
| silver_customer_account | account_status_source | STRING | Raw status code from the source (`A`, `Dormant`, ...) |
| silver_customer_account | days_since_customer_activity | INT | `as_of_date - last_customer_activity_date` |
| silver_customer_account | is_dormant_derived | BOOLEAN | ACTIVE in the source but inactive ≥ 365 days → status set to DORMANT |
| silver_transaction | transaction_period | STRING | `YYYY-MM` of `transaction_date` |
| silver_transaction | fx_rate_to_cad | DECIMAL(12,6) | Rate used for `amount_cad` |
| silver_transaction | is_cash | BOOLEAN | CASH_DEPOSIT or CASH_WITHDRAWAL |
| silver_transaction | is_international | BOOLEAN | `country_code <> 'CA'` |
| silver_employee_access | is_terminated | BOOLEAN | `termination_date IS NOT NULL` |
| silver_employee_access | review_age_days | INT | `as_of_date - access_review_date` |
| silver_regulatory_reporting | expected_report_key | STRING | Match key to `reference.report_calendar` (`LCTR\|TXN-50151`, `OSFI_LIQUIDITY\|2026-11`); NULL = no calendar entry (e.g. STR) |
| silver_control_catalogue | is_active | BOOLEAN | `active_flag = 'Y'` |

**is_late_arriving (transactions):** the row came in a later batch than the first batch that
delivered its month (`bronze_batch_id > min(bronze_batch_id) for the same transaction_period`).
After drop 2: 25 late rows + the TXN-50090 correction = 26.

**dq_flags values:** `ORPHAN_ACCOUNT, CUSTOMER_ACCOUNT_MISMATCH, MISSING_FX_RATE,
ACTIVITY_AFTER_ACCOUNT_CLOSE, UNMAPPED_<column>, MISSING_EMAIL, CLOSE_DATE_ON_OPEN_ACCOUNT,
MISSING_REVIEW_DATE, NO_CALENDAR_ENTRY, CLOSED_WITHOUT_CLOSER`.

---

## 2. Reference schema

| Table | Purpose |
|---|---|
| reference.fx_rates | currency_code, rate_date, rate_to_cad |
| reference.high_risk_countries | country_code, risk_reason (synthetic list) |
| reference.role_entitlement_matrix | employee_role, application_name, allowed_access_role |
| reference.sod_conflict_matrix | application_name, role_a, role_b, conflict_description |
| reference.report_calendar | expected_report_key, report_type, reporting_period, related_transaction_id, due_date, source_amount (one row per expected report) |
| reference.pinned_exception_ids | control_id, entity_id, period, exception_id |
| reference.manager_attestations | employee_id, application_name, attested_by, attested_date (EMP-1033 absent) |

---

## 3. Gold data products

### gold.gold_control_test_results
`test_run_id, control_id, control_name, control_domain, period, population_count,
exception_count, exception_rate, threshold, test_status (PASS/FAIL/NO_POPULATION),
executed_at, is_latest, engine_version, rule_version, run_parameters (JSON)`

- Append-only history: each run adds one row per active control. `test_run_id` =
  `TR-<period>-<UTC yyyymmddThhmmss>`. After the append, `is_latest` is TRUE only for the newest
  run of each control + period.
- `population_count` and `exception_count` count distinct entities. `exception_rate` is NULL
  when the status is NO_POPULATION.

### gold.gold_compliance_exceptions
`exception_id, exception_key, test_run_id, control_id, control_domain, exception_subtype,
entity_id, entity_type, business_unit, period, exception_description, severity, risk_score,
risk_band, evidence_ref, owner, status (OPEN / UNDER_REVIEW / ESCALATED — never CLOSED
by the system), linked_issue_id, impact_amount_cad, detection_confidence,
evidence_completeness, created_at, last_seen_run_id, repeat_count_12m`

| Column | Notes |
|---|---|
| exception_key | `sha2(concat_ws('\|\|', control_id, entity_id, period), 256)`; MERGE key |
| exception_id | `EXC-nnnnn`; set once on insert (pinned or max + 1), never changed |
| test_run_id / last_seen_run_id | First run that found it / latest run that found it |
| exception_subtype | Failed sub-rules, comma-separated, by priority (first = primary) |
| entity_type | TRANSACTION, CUSTOMER, ACCOUNT, EMPLOYEE_APPLICATION, REGULATORY_REPORT |
| severity | Highest severity of the failed sub-rules |
| evidence_ref | Comma-separated evidence IDs, e.g. `EVD-10025-01,EVD-10025-02,EVD-10025-03` |
| owner | `control_owner` from the catalogue |
| status | Set to OPEN on insert; a rerun never changes it |
| risk_score, risk_band | Written by `05_risk_scoring` only |
| evidence_completeness | Expected evidence items found / expected (0–1) |
| repeat_count_12m | Earlier periods in the last 12 months with the same control_id + entity_id |

### gold.gold_compliance_evidence
`evidence_id, exception_id, control_id, period, evidence_type (SOURCE_RECORD / RELATED_RECORD /
GAP), evidence_item, source_table, source_record_id, control_logic_applied, expected_condition,
actual_condition, variance, relevant_timestamps (MAP), related_records (ARRAY),
policy_reference, evidence_summary, evidence_timestamp, lineage_ref
(table@version + batch_id + record_hash), evidence_completeness, review_status`

| Column | Notes |
|---|---|
| evidence_id | `EVD-<exception number>-NN`, e.g. `EVD-10025-03` |
| evidence_item | Expected item name from `control_rules.yml` (e.g. `MANAGER_ATTESTATION`) |
| source_table | `schema.table`, e.g. `silver.silver_employee_access`; NULL record ID on GAP rows |
| control_logic_applied | Rendered SQL: population CTE + sub-rule SQL (source rows) or lookup SQL (related / GAP) |
| relevant_timestamps | e.g. `{termination_date, access_review_date, access_granted_date}` |
| related_records | Other records of the same evidence pack, as `table:record_id` |
| lineage_ref | `silver.silver_employee_access@v4\|batch=IAM-20261130-01\|hash=<sha256>`; reference tables: `batch=n/a\|hash=n/a` |
| review_status | `PENDING_REVIEW` (set by the system) |

### gold.gold_compliance_dashboard
`period, control_domain, business_unit, control_id, controls_evaluated,
controls_failed, exception_count, exception_rate, critical_count, high_count,
high_risk_count, repeat_exception_count, open_issue_count, overdue_remediation_count,
avg_evidence_completeness, prev_period_exception_count, trend_delta`

Written by `08_gold_governance` (`src/examiner/dashboard.py`, ADR-031) for the period and the month
before, with `replaceWhere` on `period` (a rerun replaces the same rows).

| Column | Notes |
|---|---|
| business_unit | The exception's unit (`UNASSIGNED` if NULL), or **`ALL`** = the control total for the period. Every tested control has an ALL row, also with 0 exceptions |
| controls_evaluated / controls_failed | ALL rows: 1 / (1 if the latest test is FAIL). Unit rows: 0 / 0, so a SUM over all rows counts each control once |
| exception_rate | ALL rows: from the latest test result. Unit rows: NULL (no population per unit) |
| critical_count / high_count | Exceptions with severity CRITICAL / HIGH |
| high_risk_count | Exceptions with risk band High or Critical (`ml.exception_risk_scores`) |
| repeat_exception_count | Exceptions with `repeat_count_12m >= 1` |
| open_issue_count | Distinct linked issues not VALIDATED / CLOSED |
| overdue_remediation_count | Exceptions whose linked issue has `is_overdue = TRUE` |
| avg_evidence_completeness | Mean completeness from `gold_compliance_evidence` (0–1) |
| prev_period_exception_count / trend_delta | Same row of the month before / the change. NULL if that month was not tested (2026-10 has no 2026-09) |

### gold.gold_examiner_summary
`summary_id, request_id, requested_by, review_scope (JSON), controls_evaluated,
key_findings, high_risk_exceptions, evidence_summary, applicable_policies,
remediation_status, evidence_gaps, recommended_follow_up, human_review_status
(PENDING_REVIEW / APPROVED / REJECTED), reviewer, reviewed_at, review_comment, citations,
model_version, generation, generated_at, full_response_text`

| Column | Notes |
|---|---|
| summary_id | `SUM-<yyyymmddThhmmss>-<6 hex>` = the request ID with `SUM-` instead of `REQ-` |
| review_scope | JSON: domain, period (+ how it was derived), business unit, requested IDs, role, allowed classifications |
| controls_evaluated … recommended_follow_up | The text of the matching response section (bullets with tags) |
| human_review_status | Written as `PENDING_REVIEW` by the agent (insert-only MERGE); only `record_human_review()` sets APPROVED / REJECTED |
| reviewer, reviewed_at, review_comment | Set by the human reviewer (NULL until then) |
| citations | ARRAY of `<doc_id> v<version> §<section>` |
| model_version | `orchestrator-1.0.0 + template` or `orchestrator-1.0.0 + <chat model>` |
| generation | `template` or `llm` (an LLM rewrite that fails validation is replaced by the template) |

---

## 4. Features, ML, serving, monitoring

| Table | Purpose |
|---|---|
| features.exception_features | One row per open exception: exception_id, control_id, control_domain, period, severity, business_unit, linked_issue_id + the nine factors (same names and types as the training set) + feature_timestamp. Full refresh each run |
| ml.exception_training_set | Historical exceptions + `review_outcome` label (CONFIRMED / DISMISSED). Columns: training_record_id, control_id, control_domain, severity, severity_num, impact_amount_cad, control_criticality_num, repeat_count_12m, age_days, bu_open_exceptions, evidence_completeness, days_overdue, detection_confidence, review_outcome, reviewed_by, review_date. Written by `01_generate_data` |
| ml.exception_risk_scores | exception_id, period, control_id, control_domain, severity, rule_score, ml_probability, risk_score, risk_band, top_risk_factors (ARRAY, e.g. `severity: 20.0`), recommended_priority (P1–P4), model_or_rule_version (`rules-1.0.0 + model-v<n>`), scoring_timestamp, human_review_required (always TRUE). MERGE on exception_id |
| ml.exception_risk_model | UC registered model (alias `champion`) |
| serving.policy_chunks | One row per policy `##` section (59 rows from 8 files). chunk_id (`<doc_id>-§<section>`, e.g. `POL-REM-005-§6`, primary key), doc_id, title, version, effective_date (DATE), owner, section, section_heading, access_classification, related_controls (ARRAY), chunk_text (starts with `<title> — §<section> <heading>`), source_file, chunk_hash (SHA-256 of the content columns), ingested_at. Change Data Feed on. MERGE on chunk_id: update only when chunk_hash changes; sections removed from a file are deleted |
| serving.policy_chunks_index | Vector Search Delta Sync index on policy_chunks (endpoint `examiner-vs`, managed embeddings `databricks-gte-large-en`, TRIGGERED, primary key chunk_id, embedding column chunk_text) |
| monitoring.agent_audit_log | request_id, step_no, user_name, role, prompt (emails masked), tool_name (`request`, the 6 tools, `guardrail`, `llm_narrative`, `response`, `record_human_review`), tool_input (JSON), tool_output_hash (SHA-256 of the output JSON), latency_ms, status (RECEIVED / OK / NOT_FOUND / INVALID_INPUT / ERROR / REFUSED / REJECTED / COMPLETED / APPROVED / REJECTED), error, event_timestamp. Append-only |
| monitoring.rag_eval_results | run_id, case_id, case_type (positive / out_of_scope / restricted), question, role, expected_answer, expected_sections, retrieved_sections, top_scores, generated_answer, citations, retrieval_hit, citation_accuracy, groundedness, backend, generation, fallback_reason, min_score, latency_ms, pass_fail, evaluated_at. Append-only |
| monitoring.agent_eval_results | run_id, case_id, case_type (scenario / refuse / not_found / restricted), scenario (prompt), role, expected_behaviour, actual (JSON), checks (JSON: check -> true/false), pass_fail, request_id, latency_ms, generation, evaluated_at. Append-only |
| monitoring.pipeline_runs | run_id, step, status, rows_in, rows_out, started_at, ended_at, error. Control steps: `control:<control_id>:<period>`; skipped controls have status SKIPPED and the reason in `error` |
| monitoring.model_metrics | One row per registered version of `ml.exception_risk_model` (08, full refresh from the UC registry): model_name, version, run_id, is_champion, alias, test_auc, cv_auc_mean, cv_auc_std, top_k, precision_at_k, recall_at_k, train_rows, test_rows, registered_at, captured_at |
| monitoring.test_runs | One row per check per run of 09: test_run_id (`09_tests-<UTC time>`), check_group (pytest / integration / negative), check_name, status (PASS / FAIL), detail, executed_at. Append-only |
| serving.v_agent_control_catalogue, serving.v_agent_compliance_issues | PII-free views for the agent's service principal (production grants, ADR-030) |
| gold.v_dash_* (8), monitoring.v_platform_* (9) | One view per dashboard widget (`resources/dashboards/`, ADR-031) |
| reference.mask_pii_string, mask_pii_date, pii_mask_preview | Column-mask functions on the PII columns of Silver, and the demo preview of the same rule (ADR-029) |
| monitoring.notifications | Simulated alerts, one per CRITICAL exception: notification_id (`NTF-<exception_id>`), exception_id, control_id, period, severity, channel, recipient (control owner), message, delivery_status (`SIMULATED`), created_at. Insert-only MERGE |

---

## 5. Synthetic data volumes (small: Free Edition quota)

| Dataset | Rows |
|---|---|
| customers / accounts | ~200 / ~300 |
| transactions | ~5,000 (2026-09-01 → 2026-11-30), 2 file drops (drop 2 = incremental + late + corrections) |
| employees / access rows | ~120 / ~300 |
| regulatory reports | ~60 (+ report_calendar of expected reports) |
| controls | 7 (6 active) |
| issues | ~20 |
| labelled exceptions for ML (`ml.exception_training_set`) | ~400, generated directly |
| policy documents | 8 (7 topics + 1 RESTRICTED) |

Random seed: `42` (reproducible).

Actual volumes with seed 42 (checked 2026-11-28): 200 customers / 299 valid accounts (+2 quarantined),
120 employees / 281 valid access rows (+2 quarantined), 5,016 transactions (drop 1: 5,136 lines incl.
100 duplicates and 45 malformed; drop 2: 41 lines), 59 reports, 58 expected reports, 7 controls,
20 issues, 400 training rows (202 CONFIRMED), 8 policies.

---

## 6. Landing zone layout and batch IDs

Volume: `/Volumes/<catalog>/reference/landing/`. The file name is the batch ID (ADR-016).

| Folder | Drop 1 files | Drop 2 files |
|---|---|---|
| customer_account/ | `CORE-20261130-01.csv` | — |
| employee_access/ | `IAM-20261130-01.csv` | — |
| control_catalogue/ | `GRC-20261130-01.csv` | — |
| compliance_issues/ | `GRC-20261201-01.csv` | — |
| regulatory_reporting/ | `REGRPT-20261201-01.csv` | — |
| transaction/ | `CORE-20261130-01.json` (JSON lines) | `CORE-20261201-01.json` |
| policies/ | 8 markdown files | — |
| _checkpoints/bronze_transaction/ | Auto Loader checkpoint | |

Reference tables and `ml.exception_training_set` are written straight to Delta (not source feeds).
