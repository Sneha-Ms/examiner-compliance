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
`bronze.bronze_quarantine`: `source_table, raw_payload, error_reason, source_file, batch_id, ingestion_timestamp`.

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
executed_at, is_latest, engine_version, run_parameters (JSON)`

### gold.gold_compliance_exceptions
`exception_id, exception_key, test_run_id, control_id, exception_subtype, entity_id,
entity_type, business_unit, period, exception_description, severity, risk_score,
risk_band, evidence_ref, owner, status (OPEN / UNDER_REVIEW / ESCALATED — never CLOSED
by the system), linked_issue_id, impact_amount_cad, detection_confidence, created_at,
last_seen_run_id, repeat_count_12m`

### gold.gold_compliance_evidence
`evidence_id, exception_id, evidence_type (SOURCE_RECORD / RELATED_RECORD / GAP),
source_table, source_record_id, control_logic_applied, expected_condition,
actual_condition, variance, relevant_timestamps (MAP), related_records (ARRAY),
policy_reference, evidence_summary, evidence_timestamp, lineage_ref
(table@version + batch_id + record_hash), evidence_completeness, review_status`

### gold.gold_compliance_dashboard
`period, control_domain, business_unit, control_id, controls_evaluated,
controls_failed, exception_count, exception_rate, critical_count, high_count,
high_risk_count, repeat_exception_count, open_issue_count, overdue_remediation_count,
avg_evidence_completeness, prev_period_exception_count, trend_delta`

### gold.gold_examiner_summary
`summary_id, request_id, requested_by, review_scope (JSON), controls_evaluated,
key_findings, high_risk_exceptions, evidence_summary, applicable_policies,
remediation_status, evidence_gaps, recommended_follow_up, human_review_status
(PENDING_REVIEW / APPROVED / REJECTED), reviewer, reviewed_at, citations,
model_version, generated_at, full_response_text`

---

## 4. Features, ML, serving, monitoring

| Table | Purpose |
|---|---|
| features.exception_features | One row per exception: the nine risk factors |
| ml.exception_training_set | Historical exceptions + `review_outcome` label |
| ml.exception_risk_scores | exception_id, rule_score, ml_probability, risk_score, risk_band, top_risk_factors, recommended_priority, model_or_rule_version, scoring_timestamp, human_review_required |
| ml.exception_risk_model | UC registered model (alias `champion`) |
| serving.policy_chunks | chunk_id, doc_id, title, version, effective_date, owner, section, access_classification, chunk_text |
| serving.policy_chunks_index | Vector Search Delta Sync index on policy_chunks |
| monitoring.agent_audit_log | request_id, user, prompt, tool_name, tool_input, tool_output_hash, latency_ms, status, timestamp |
| monitoring.rag_eval_results | question, expected_answer, retrieved_sections, generated_answer, citation_accuracy, groundedness, run_id |
| monitoring.agent_eval_results | case_id, scenario, expected_behaviour, actual, pass_fail, run_id |
| monitoring.pipeline_runs | run_id, step, status, rows_in, rows_out, started_at, ended_at, error |
| monitoring.notifications | Simulated alerts for CRITICAL exceptions |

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
