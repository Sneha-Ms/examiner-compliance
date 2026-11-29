-- governance.sql — Unity Catalog governance for Examiner (REQ-V01…V05, docs/governance.md).
-- Run by notebooks/08_gold_governance.py through examiner.governance:
--   ${...} values come from config/governance.yml (checked against a safe pattern),
--   the file is split into statements on ';' at the end of a line,
--   "-- @section <name>" lines group the statements. An error stops 08, except in the
--   sections listed in governance.yml -> designed_on_error_sections (grants): those print "Designed".
-- Every statement is safe to rerun (COMMENT, SET OWNER, SET TAGS, SET TBLPROPERTIES,
-- CREATE OR REPLACE, SET MASK, GRANT are all idempotent).

-- =====================================================================================
-- @section comments
-- Table comments (column comments below). The comment says what the table is for.
-- =====================================================================================
COMMENT ON TABLE ${catalog}.silver.silver_customer_account IS 'Customers and accounts, one row per account (latest version). Synthetic. PII columns are masked.';
COMMENT ON TABLE ${catalog}.silver.silver_transaction IS 'Transactions in CAD, one row per transaction_id (latest version), with orphan and late-arrival flags.';
COMMENT ON TABLE ${catalog}.silver.silver_employee_access IS 'Application access rows from IAM + HR, one row per access_record_id. employee_name is masked.';
COMMENT ON TABLE ${catalog}.silver.silver_regulatory_reporting IS 'Regulatory reports (LCTR, EFTR, STR, OSFI) with due date from the report calendar and days late.';
COMMENT ON TABLE ${catalog}.silver.silver_control_catalogue IS 'Control catalogue: business metadata of each control (owner, threshold, severity, policy, active flag).';
COMMENT ON TABLE ${catalog}.silver.silver_compliance_issues IS 'Compliance issues from GRC with overdue status as of as_of_date. Only a human closes an issue.';
COMMENT ON TABLE ${catalog}.gold.gold_control_test_results IS 'Control test results: one row per control per run (history). is_latest marks the current result.';
COMMENT ON TABLE ${catalog}.gold.gold_compliance_exceptions IS 'One row per exception (control, entity, period). The system writes only OPEN / UNDER_REVIEW / ESCALATED.';
COMMENT ON TABLE ${catalog}.gold.gold_compliance_evidence IS 'Evidence per exception: source record, related records and GAP rows, with record-level lineage_ref.';
COMMENT ON TABLE ${catalog}.gold.gold_compliance_dashboard IS 'Dashboard data product: one row per period, control and business unit, plus an ALL row per control.';
COMMENT ON TABLE ${catalog}.gold.gold_examiner_summary IS 'Examiner agent review summaries. Written as PENDING_REVIEW; only a named human reviewer approves or rejects.';

-- Column comments: every column of the Silver and Gold tables (data_dictionary.md).
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN customer_id COMMENT 'Customer ID (CUST-nnnn)';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN account_id COMMENT 'Account ID (ACC-nnnn), business key';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN customer_name COMMENT 'PII: customer name (synthetic). Masked for non pii_readers';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN date_of_birth COMMENT 'PII: date of birth (synthetic). NULL for non pii_readers';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN email COMMENT 'PII: e-mail (synthetic, lower case). Masked for non pii_readers';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN risk_rating COMMENT 'Customer risk rating LOW / MEDIUM / HIGH';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN country_code COMMENT 'Customer country, ISO-2';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN account_status COMMENT 'ACTIVE / DORMANT / CLOSED (DORMANT also derived from 365 days without activity)';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN account_status_source COMMENT 'Raw status code as sent by the source';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN account_open_date COMMENT 'Account open date';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN account_close_date COMMENT 'Account close date, NULL if open';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN product_type COMMENT 'CHEQUING / SAVINGS / BUSINESS / INVESTMENT';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN last_customer_activity_date COMMENT 'Last client-initiated activity';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN days_since_customer_activity COMMENT 'as_of_date minus last activity date';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN is_dormant_derived COMMENT 'ACTIVE in the source but inactive for 365+ days, so set to DORMANT';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN bronze_record_hash COMMENT 'Lineage: record_hash of the Bronze row this Silver row came from';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN bronze_batch_id COMMENT 'Lineage: batch that delivered the row (<source>-<yyyymmdd>-<seq>)';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN source_file COMMENT 'Lineage: landing file path of the row';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN silver_processed_at COMMENT 'When Silver last processed the row (UTC)';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN is_late_arriving COMMENT 'Row arrived in a later batch than the first batch of its period';
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN dq_flags COMMENT 'Data-quality warnings that did not block the row';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN transaction_id COMMENT 'Transaction ID (TXN-nnnnn), business key';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN customer_id COMMENT 'Customer ID (FK)';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN account_id COMMENT 'Account ID (FK)';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN transaction_timestamp COMMENT 'Transaction time (UTC)';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN transaction_date COMMENT 'Date of transaction_timestamp';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN transaction_period COMMENT 'YYYY-MM of transaction_date';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN transaction_type COMMENT 'CASH_DEPOSIT, WIRE_OUT, EFT_IN, CARD, ...';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN amount COMMENT 'Amount in the original currency';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN currency_code COMMENT 'CAD / USD / EUR / GBP';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN fx_rate_to_cad COMMENT 'FX rate used for amount_cad (reference.fx_rates)';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN amount_cad COMMENT 'Amount in CAD';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN country_code COMMENT 'Counterparty country, ISO-2';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN channel COMMENT 'BRANCH / ONLINE / ATM / WIRE / MOBILE';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN status COMMENT 'PENDING / COMPLETED / REVERSED / FAILED';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN source_system COMMENT 'CORE_BANKING / SWIFT / CARDS';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN approval_id COMMENT 'Approval reference, NULL = no approval';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN approver_employee_id COMMENT 'Employee who approved';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN evidence_id COMMENT 'Supporting document reference';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN is_cash COMMENT 'Cash deposit or withdrawal';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN is_international COMMENT 'Counterparty country is not CA';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN is_orphan COMMENT 'Account not found in silver_customer_account';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN bronze_record_hash COMMENT 'Lineage: record_hash of the Bronze row this Silver row came from';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN bronze_batch_id COMMENT 'Lineage: batch that delivered the row (<source>-<yyyymmdd>-<seq>)';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN source_file COMMENT 'Lineage: landing file path of the row';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN silver_processed_at COMMENT 'When Silver last processed the row (UTC)';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN is_late_arriving COMMENT 'Row arrived in a later batch than the first batch of its period';
ALTER TABLE ${catalog}.silver.silver_transaction ALTER COLUMN dq_flags COMMENT 'Data-quality warnings that did not block the row';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN access_record_id COMMENT 'Access row ID (ACR-nnnnn), business key';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN employee_id COMMENT 'Employee ID (pseudonymized)';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN employee_name COMMENT 'PII: employee name (synthetic). Masked for non pii_readers';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN employee_role COMMENT 'Job role';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN business_unit COMMENT 'Business unit of the employee';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN access_role COMMENT 'VIEWER / PAYMENT_INITIATE / PAYMENT_APPROVE / ADMIN / DBA';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN application_name COMMENT 'Application of the access';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN access_status COMMENT 'ACTIVE / REVOKED';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN access_granted_date COMMENT 'Access granted on';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN access_review_date COMMENT 'Last recertification date';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN termination_date COMMENT 'Termination date from HR, NULL if employed';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN privileged_access_flag COMMENT 'Y / N';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN manager_id COMMENT 'Manager who recertifies the access';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN is_terminated COMMENT 'termination_date is set';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN review_age_days COMMENT 'as_of_date minus access_review_date';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN bronze_record_hash COMMENT 'Lineage: record_hash of the Bronze row this Silver row came from';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN bronze_batch_id COMMENT 'Lineage: batch that delivered the row (<source>-<yyyymmdd>-<seq>)';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN source_file COMMENT 'Lineage: landing file path of the row';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN silver_processed_at COMMENT 'When Silver last processed the row (UTC)';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN is_late_arriving COMMENT 'Row arrived in a later batch than the first batch of its period';
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN dq_flags COMMENT 'Data-quality warnings that did not block the row';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN report_id COMMENT 'Report ID, business key';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN report_type COMMENT 'LCTR / EFTR / STR / OSFI_CAPITAL / OSFI_LIQUIDITY';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN reporting_period COMMENT 'YYYY-MM';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN related_transaction_id COMMENT 'Transaction reported (LCTR / EFTR)';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN reported_amount COMMENT 'Amount reported';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN submission_status COMMENT 'SUBMITTED / PENDING / NOT_SUBMITTED / REJECTED';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN submission_timestamp COMMENT 'Submission time (UTC)';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN approval_status COMMENT 'APPROVED / PENDING / REJECTED';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN expected_report_key COMMENT 'Match key to reference.report_calendar, NULL = no calendar entry';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN due_date COMMENT 'Due date from the report calendar';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN days_late COMMENT 'Days after the due date (0 if on time)';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN bronze_record_hash COMMENT 'Lineage: record_hash of the Bronze row this Silver row came from';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN bronze_batch_id COMMENT 'Lineage: batch that delivered the row (<source>-<yyyymmdd>-<seq>)';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN source_file COMMENT 'Lineage: landing file path of the row';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN silver_processed_at COMMENT 'When Silver last processed the row (UTC)';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN is_late_arriving COMMENT 'Row arrived in a later batch than the first batch of its period';
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting ALTER COLUMN dq_flags COMMENT 'Data-quality warnings that did not block the row';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN control_id COMMENT 'Control ID (CTL-XXX-nnn), business key';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN control_name COMMENT 'Control name';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN control_domain COMMENT 'AML / ACCESS / REPORTING / PRIVACY';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN severity COMMENT 'Control severity';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN test_type COMMENT 'Kind of test';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN threshold COMMENT 'Allowed exception rate';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN frequency COMMENT 'Test frequency';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN control_owner COMMENT 'Accountable owner';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN policy_reference COMMENT 'Policy section the control implements';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN remediation_action COMMENT 'Expected remediation';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN active_flag COMMENT 'Y / N as sent by GRC';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN is_active COMMENT 'active_flag = Y; inactive controls are skipped by the engine';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN bronze_record_hash COMMENT 'Lineage: record_hash of the Bronze row this Silver row came from';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN bronze_batch_id COMMENT 'Lineage: batch that delivered the row (<source>-<yyyymmdd>-<seq>)';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN source_file COMMENT 'Lineage: landing file path of the row';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN silver_processed_at COMMENT 'When Silver last processed the row (UTC)';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN is_late_arriving COMMENT 'Row arrived in a later batch than the first batch of its period';
ALTER TABLE ${catalog}.silver.silver_control_catalogue ALTER COLUMN dq_flags COMMENT 'Data-quality warnings that did not block the row';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN issue_id COMMENT 'Issue ID (ISS-nnn), business key';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN control_id COMMENT 'Control the issue belongs to';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN exception_id COMMENT 'Optional linked exception';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN issue_title COMMENT 'Issue title';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN issue_owner COMMENT 'Remediation owner';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN business_unit COMMENT 'Business unit';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN severity COMMENT 'Issue severity';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN issue_status COMMENT 'OPEN / IN_PROGRESS / REMEDIATED / VALIDATED / CLOSED (set by humans only)';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN opened_date COMMENT 'Opened on';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN target_remediation_date COMMENT 'Target date';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN actual_remediation_date COMMENT 'Remediated on';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN validation_status COMMENT 'NOT_STARTED / IN_PROGRESS / PASSED / FAILED';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN closed_by COMMENT 'Human user who closed it; never the agent';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN is_overdue COMMENT 'as_of_date after target and status not VALIDATED / CLOSED';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN days_overdue COMMENT 'Days past the target date';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN bronze_record_hash COMMENT 'Lineage: record_hash of the Bronze row this Silver row came from';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN bronze_batch_id COMMENT 'Lineage: batch that delivered the row (<source>-<yyyymmdd>-<seq>)';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN source_file COMMENT 'Lineage: landing file path of the row';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN silver_processed_at COMMENT 'When Silver last processed the row (UTC)';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN is_late_arriving COMMENT 'Row arrived in a later batch than the first batch of its period';
ALTER TABLE ${catalog}.silver.silver_compliance_issues ALTER COLUMN dq_flags COMMENT 'Data-quality warnings that did not block the row';
ALTER TABLE ${catalog}.gold.gold_control_test_results ALTER COLUMN test_run_id COMMENT 'TR-<period>-<UTC time>: one engine run of the period';
ALTER TABLE ${catalog}.gold.gold_control_test_results ALTER COLUMN control_id COMMENT 'Control tested';
ALTER TABLE ${catalog}.gold.gold_control_test_results ALTER COLUMN control_name COMMENT 'Control name';
ALTER TABLE ${catalog}.gold.gold_control_test_results ALTER COLUMN control_domain COMMENT 'Control domain';
ALTER TABLE ${catalog}.gold.gold_control_test_results ALTER COLUMN period COMMENT 'Tested period YYYY-MM';
ALTER TABLE ${catalog}.gold.gold_control_test_results ALTER COLUMN population_count COMMENT 'Distinct entities in the population';
ALTER TABLE ${catalog}.gold.gold_control_test_results ALTER COLUMN exception_count COMMENT 'Distinct entities that failed';
ALTER TABLE ${catalog}.gold.gold_control_test_results ALTER COLUMN exception_rate COMMENT 'exception_count / population_count (NULL if no population)';
ALTER TABLE ${catalog}.gold.gold_control_test_results ALTER COLUMN threshold COMMENT 'Allowed rate from the catalogue';
ALTER TABLE ${catalog}.gold.gold_control_test_results ALTER COLUMN test_status COMMENT 'PASS / FAIL / NO_POPULATION';
ALTER TABLE ${catalog}.gold.gold_control_test_results ALTER COLUMN executed_at COMMENT 'When the test ran (UTC)';
ALTER TABLE ${catalog}.gold.gold_control_test_results ALTER COLUMN is_latest COMMENT 'TRUE for the newest run of the control and period';
ALTER TABLE ${catalog}.gold.gold_control_test_results ALTER COLUMN engine_version COMMENT 'Control engine version';
ALTER TABLE ${catalog}.gold.gold_control_test_results ALTER COLUMN rule_version COMMENT 'Version of control_rules.yml';
ALTER TABLE ${catalog}.gold.gold_control_test_results ALTER COLUMN run_parameters COMMENT 'Parameters of the run (JSON)';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN exception_id COMMENT 'EXC-nnnnn, set once, never changed (EXC-10025, EXC-10031 pinned)';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN exception_key COMMENT 'sha2(control_id || entity_id || period): MERGE key';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN test_run_id COMMENT 'Run that first found it';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN control_id COMMENT 'Breached control';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN control_domain COMMENT 'Control domain';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN exception_subtype COMMENT 'Failed sub-rules, primary first';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN entity_id COMMENT 'Failing entity (transaction, employee|application, report, ...)';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN entity_type COMMENT 'Kind of entity';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN business_unit COMMENT 'Business unit of the entity';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN period COMMENT 'Period YYYY-MM';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN exception_description COMMENT 'What failed, in words';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN severity COMMENT 'Highest severity of the failed sub-rules';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN risk_score COMMENT 'Advisory hybrid score 0-100 (05_risk_scoring)';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN risk_band COMMENT 'Low / Medium / High / Critical';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN evidence_ref COMMENT 'Evidence IDs of the exception';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN owner COMMENT 'Control owner';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN status COMMENT 'OPEN / UNDER_REVIEW / ESCALATED; never CLOSED by the system';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN linked_issue_id COMMENT 'Linked compliance issue';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN impact_amount_cad COMMENT 'Financial impact in CAD';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN detection_confidence COMMENT 'Confidence of the detection rule (0-1)';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN evidence_completeness COMMENT 'Expected evidence found / expected (0-1)';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN created_at COMMENT 'First detected (UTC)';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN last_seen_run_id COMMENT 'Latest run that found it';
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions ALTER COLUMN repeat_count_12m COMMENT 'Earlier periods in 12 months with the same control and entity';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN evidence_id COMMENT 'EVD-<exception number>-NN';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN exception_id COMMENT 'Exception the evidence supports';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN control_id COMMENT 'Control';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN period COMMENT 'Period YYYY-MM';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN evidence_type COMMENT 'SOURCE_RECORD / RELATED_RECORD / GAP';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN evidence_item COMMENT 'Expected item name';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN source_table COMMENT 'schema.table of the record (NULL record on GAP rows)';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN source_record_id COMMENT 'ID of the record';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN control_logic_applied COMMENT 'Rendered SQL the control used';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN expected_condition COMMENT 'What the control expects';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN actual_condition COMMENT 'What was found';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN variance COMMENT 'Difference between expected and actual';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN relevant_timestamps COMMENT 'Key dates of the record';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN related_records COMMENT 'Other records of the evidence pack (table:id)';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN policy_reference COMMENT 'Policy section';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN evidence_summary COMMENT 'Evidence in words';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN evidence_timestamp COMMENT 'When the evidence was assembled';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN lineage_ref COMMENT 'table@version|batch=<batch_id>|hash=<record_hash>: record-level lineage';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN evidence_completeness COMMENT 'Completeness of the exception (0-1)';
ALTER TABLE ${catalog}.gold.gold_compliance_evidence ALTER COLUMN review_status COMMENT 'PENDING_REVIEW (set by the system)';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN period COMMENT 'Period YYYY-MM';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN control_domain COMMENT 'Control domain';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN business_unit COMMENT 'Business unit, or ALL = control total';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN control_id COMMENT 'Control';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN controls_evaluated COMMENT '1 on ALL rows, 0 on unit rows';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN controls_failed COMMENT '1 if the latest test FAILED (ALL rows)';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN exception_count COMMENT 'Exceptions';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN exception_rate COMMENT 'Latest test rate (ALL rows; NULL on unit rows)';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN critical_count COMMENT 'Exceptions with severity CRITICAL';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN high_count COMMENT 'Exceptions with severity HIGH';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN high_risk_count COMMENT 'Exceptions in risk band High or Critical';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN repeat_exception_count COMMENT 'Exceptions with repeat_count_12m >= 1';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN open_issue_count COMMENT 'Distinct linked issues not VALIDATED / CLOSED';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN overdue_remediation_count COMMENT 'Exceptions whose linked issue is overdue';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN avg_evidence_completeness COMMENT 'Mean evidence completeness (0-1)';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN prev_period_exception_count COMMENT 'Same row, month before (NULL if not tested)';
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard ALTER COLUMN trend_delta COMMENT 'exception_count minus the month before';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN summary_id COMMENT 'SUM-<UTC time>-<hex>';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN request_id COMMENT 'Agent request ID';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN requested_by COMMENT 'User who asked';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN review_scope COMMENT 'Scope JSON: domain, period, unit, IDs, role';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN controls_evaluated COMMENT 'Response section text';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN key_findings COMMENT 'Response section text';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN high_risk_exceptions COMMENT 'Response section text';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN evidence_summary COMMENT 'Response section text';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN applicable_policies COMMENT 'Response section text';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN remediation_status COMMENT 'Response section text';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN evidence_gaps COMMENT 'Response section text';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN recommended_follow_up COMMENT 'Response section text (recommendations only)';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN human_review_status COMMENT 'PENDING_REVIEW / APPROVED / REJECTED';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN reviewer COMMENT 'Named human reviewer';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN reviewed_at COMMENT 'Review time (UTC)';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN review_comment COMMENT 'Reason of the reviewer';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN citations COMMENT 'Policy citations doc vX §Y';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN model_version COMMENT 'Orchestrator + template or chat model';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN generation COMMENT 'template or llm';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN generated_at COMMENT 'When the agent wrote it';
ALTER TABLE ${catalog}.gold.gold_examiner_summary ALTER COLUMN full_response_text COMMENT 'The full 11-section response';

-- =====================================================================================
-- @section owners
-- Owner = the user who runs 08 in Free Edition (governance.yml table_owner).
-- Design note: in production the owner is a group (data_engineer), never one person.
-- =====================================================================================
ALTER TABLE ${catalog}.silver.silver_customer_account SET OWNER TO `${owner}`;
ALTER TABLE ${catalog}.silver.silver_transaction SET OWNER TO `${owner}`;
ALTER TABLE ${catalog}.silver.silver_employee_access SET OWNER TO `${owner}`;
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting SET OWNER TO `${owner}`;
ALTER TABLE ${catalog}.silver.silver_control_catalogue SET OWNER TO `${owner}`;
ALTER TABLE ${catalog}.silver.silver_compliance_issues SET OWNER TO `${owner}`;
ALTER TABLE ${catalog}.gold.gold_control_test_results SET OWNER TO `${owner}`;
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions SET OWNER TO `${owner}`;
ALTER TABLE ${catalog}.gold.gold_compliance_evidence SET OWNER TO `${owner}`;
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard SET OWNER TO `${owner}`;
ALTER TABLE ${catalog}.gold.gold_examiner_summary SET OWNER TO `${owner}`;

-- =====================================================================================
-- @section tags
-- Table tags: sensitivity (internal / confidential / restricted) and domain.
-- Column tags: pii = true on every column that holds personal data (Bronze and Silver).
-- =====================================================================================
ALTER TABLE ${catalog}.silver.silver_customer_account SET TAGS ('sensitivity' = 'confidential', 'domain' = 'customer', 'contains_pii' = 'true');
ALTER TABLE ${catalog}.silver.silver_transaction SET TAGS ('sensitivity' = 'confidential', 'domain' = 'aml');
ALTER TABLE ${catalog}.silver.silver_employee_access SET TAGS ('sensitivity' = 'confidential', 'domain' = 'access', 'contains_pii' = 'true');
ALTER TABLE ${catalog}.silver.silver_regulatory_reporting SET TAGS ('sensitivity' = 'confidential', 'domain' = 'reporting');
ALTER TABLE ${catalog}.silver.silver_control_catalogue SET TAGS ('sensitivity' = 'internal', 'domain' = 'grc');
ALTER TABLE ${catalog}.silver.silver_compliance_issues SET TAGS ('sensitivity' = 'internal', 'domain' = 'grc');
ALTER TABLE ${catalog}.gold.gold_control_test_results SET TAGS ('sensitivity' = 'internal', 'domain' = 'compliance');
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions SET TAGS ('sensitivity' = 'confidential', 'domain' = 'compliance');
ALTER TABLE ${catalog}.gold.gold_compliance_evidence SET TAGS ('sensitivity' = 'confidential', 'domain' = 'compliance', 'record_type' = 'regulatory_evidence');
ALTER TABLE ${catalog}.gold.gold_compliance_dashboard SET TAGS ('sensitivity' = 'internal', 'domain' = 'compliance');
ALTER TABLE ${catalog}.gold.gold_examiner_summary SET TAGS ('sensitivity' = 'confidential', 'domain' = 'compliance', 'human_review_required' = 'true');
-- The policy chunks table holds sections of every classification. It is tagged with the highest
-- one (RESTRICTED); the retriever filters rows by the role's allowed classifications (ADR-023).
ALTER TABLE ${catalog}.serving.policy_chunks SET TAGS ('classification' = 'RESTRICTED', 'sensitivity' = 'restricted', 'domain' = 'policy');
-- Bronze keeps the raw values: no analyst has access to Bronze at all (grants below).
ALTER TABLE ${catalog}.bronze.bronze_customer_account SET TAGS ('sensitivity' = 'restricted', 'domain' = 'customer', 'contains_pii' = 'true');
ALTER TABLE ${catalog}.bronze.bronze_employee_access SET TAGS ('sensitivity' = 'restricted', 'domain' = 'access', 'contains_pii' = 'true');
ALTER TABLE ${catalog}.bronze.bronze_quarantine SET TAGS ('sensitivity' = 'restricted', 'domain' = 'data_quality', 'contains_pii' = 'true');
-- PII columns
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN customer_name SET TAGS ('pii' = 'true', 'pii_type' = 'name');
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN email SET TAGS ('pii' = 'true', 'pii_type' = 'email');
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN date_of_birth SET TAGS ('pii' = 'true', 'pii_type' = 'date_of_birth');
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN employee_name SET TAGS ('pii' = 'true', 'pii_type' = 'name');
ALTER TABLE ${catalog}.bronze.bronze_customer_account ALTER COLUMN customer_name SET TAGS ('pii' = 'true', 'pii_type' = 'name');
ALTER TABLE ${catalog}.bronze.bronze_customer_account ALTER COLUMN email SET TAGS ('pii' = 'true', 'pii_type' = 'email');
ALTER TABLE ${catalog}.bronze.bronze_customer_account ALTER COLUMN date_of_birth SET TAGS ('pii' = 'true', 'pii_type' = 'date_of_birth');
ALTER TABLE ${catalog}.bronze.bronze_employee_access ALTER COLUMN employee_name SET TAGS ('pii' = 'true', 'pii_type' = 'name');
ALTER TABLE ${catalog}.bronze.bronze_quarantine ALTER COLUMN raw_payload SET TAGS ('pii' = 'true', 'pii_type' = 'raw_record');

-- =====================================================================================
-- @section retention
-- Keep old Delta versions of the evidence, exception and audit tables for time travel:
-- a reviewer can see exactly what the system saw on a given day. VACUUM (also the automatic
-- one of predictive optimization) never removes files younger than deletedFileRetentionDuration.
-- =====================================================================================
ALTER TABLE ${catalog}.gold.gold_compliance_evidence SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval ${retention_days} days', 'delta.deletedFileRetentionDuration' = 'interval ${retention_days} days');
ALTER TABLE ${catalog}.gold.gold_compliance_exceptions SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval ${retention_days} days', 'delta.deletedFileRetentionDuration' = 'interval ${retention_days} days');
ALTER TABLE ${catalog}.gold.gold_examiner_summary SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval ${retention_days} days', 'delta.deletedFileRetentionDuration' = 'interval ${retention_days} days');
ALTER TABLE ${catalog}.monitoring.agent_audit_log SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval ${retention_days} days', 'delta.deletedFileRetentionDuration' = 'interval ${retention_days} days');

-- =====================================================================================
-- @section agent_views
-- The agent reads Silver control metadata and issues. In production it reads them through
-- these PII-free views in serving, so the agent identity needs no Silver access at all.
-- =====================================================================================
CREATE OR REPLACE VIEW ${catalog}.serving.v_agent_control_catalogue
COMMENT 'Agent view: control catalogue without lineage columns (read-only, no PII)'
AS SELECT control_id, control_name, control_domain, severity, test_type, threshold, frequency,
          control_owner, policy_reference, remediation_action, active_flag, is_active
   FROM ${catalog}.silver.silver_control_catalogue;
CREATE OR REPLACE VIEW ${catalog}.serving.v_agent_compliance_issues
COMMENT 'Agent view: compliance issues and their overdue status (read-only, no PII)'
AS SELECT issue_id, control_id, exception_id, issue_title, issue_owner, business_unit, severity,
          issue_status, opened_date, target_remediation_date, actual_remediation_date,
          validation_status, closed_by, is_overdue, days_overdue
   FROM ${catalog}.silver.silver_compliance_issues;

-- =====================================================================================
-- @section masks
-- Column masks on PII (ADR-029). Clear values for the pii_readers group and for the pipeline
-- identity (it runs the Silver MERGE, which compares target values: a masked value would look
-- changed and every rerun would update every row). Everyone else: ***MASKED*** (dates: NULL,
-- because a DATE column cannot hold text). The functions use built-ins only (no nested UDF),
-- which MERGE requires.
-- =====================================================================================
CREATE OR REPLACE FUNCTION ${catalog}.reference.mask_pii_string(value STRING)
RETURNS STRING
COMMENT 'Column mask: clear text for group ${pii_reader_group} and the pipeline identity, ${mask_text} for everyone else'
RETURN CASE WHEN is_account_group_member('${pii_reader_group}') OR current_user() = '${pipeline_identity}'
            THEN value ELSE '${mask_text}' END;
CREATE OR REPLACE FUNCTION ${catalog}.reference.mask_pii_date(value DATE)
RETURNS DATE
COMMENT 'Column mask: clear date for group ${pii_reader_group} and the pipeline identity, NULL for everyone else'
RETURN CASE WHEN is_account_group_member('${pii_reader_group}') OR current_user() = '${pipeline_identity}'
            THEN value ELSE CAST(NULL AS DATE) END;
-- Demo only: the same rule with the reader as a parameter (one user cannot query as another).
CREATE OR REPLACE FUNCTION ${catalog}.reference.pii_mask_preview(value STRING, reader STRING, reader_in_pii_group BOOLEAN)
RETURNS STRING
COMMENT 'Demo: what mask_pii_string returns for the given reader and group membership'
RETURN CASE WHEN reader_in_pii_group OR reader = '${pipeline_identity}'
            THEN value ELSE '${mask_text}' END;
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN customer_name SET MASK ${catalog}.reference.mask_pii_string;
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN email SET MASK ${catalog}.reference.mask_pii_string;
ALTER TABLE ${catalog}.silver.silver_customer_account ALTER COLUMN date_of_birth SET MASK ${catalog}.reference.mask_pii_date;
ALTER TABLE ${catalog}.silver.silver_employee_access ALTER COLUMN employee_name SET MASK ${catalog}.reference.mask_pii_string;

-- =====================================================================================
-- @section grants
-- Least-privilege matrix (docs/governance.md §4). Errors here are expected on Free Edition
-- (groups cannot be created or granted to) and are printed as Designed.
-- Rules: no analyst reads Bronze; the agent reads Gold, ML and serving views only, SELECT only;
-- only data_engineer writes; managers write only the human-review columns of the summary table.
-- =====================================================================================
-- data_engineer: builds and runs the pipeline. Read + write in every layer. Not a PII reader.
GRANT USE CATALOG ON CATALOG ${catalog} TO `data_engineer`;
GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE ON SCHEMA ${catalog}.bronze TO `data_engineer`;
GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE ON SCHEMA ${catalog}.silver TO `data_engineer`;
GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE ON SCHEMA ${catalog}.gold TO `data_engineer`;
GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE ON SCHEMA ${catalog}.controls TO `data_engineer`;
GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE ON SCHEMA ${catalog}.features TO `data_engineer`;
GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE, CREATE MODEL ON SCHEMA ${catalog}.ml TO `data_engineer`;
GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE ON SCHEMA ${catalog}.serving TO `data_engineer`;
GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE ON SCHEMA ${catalog}.monitoring TO `data_engineer`;
GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE, CREATE FUNCTION ON SCHEMA ${catalog}.reference TO `data_engineer`;
GRANT READ VOLUME, WRITE VOLUME ON VOLUME ${catalog}.reference.landing TO `data_engineer`;
-- compliance_analyst: reads Silver (PII masked), Gold and the policy chunks. No Bronze, no writes.
GRANT USE CATALOG ON CATALOG ${catalog} TO `compliance_analyst`;
GRANT USE SCHEMA, SELECT ON SCHEMA ${catalog}.silver TO `compliance_analyst`;
GRANT USE SCHEMA, SELECT ON SCHEMA ${catalog}.gold TO `compliance_analyst`;
GRANT USE SCHEMA, SELECT ON SCHEMA ${catalog}.serving TO `compliance_analyst`;
REVOKE ALL PRIVILEGES ON SCHEMA ${catalog}.bronze FROM `compliance_analyst`;
-- compliance_manager: analyst access + risk scores + monitoring (platform dashboard) + records
-- the human review on the summary table. Managers who need clear PII join pii_readers.
GRANT USE CATALOG ON CATALOG ${catalog} TO `compliance_manager`;
GRANT USE SCHEMA, SELECT ON SCHEMA ${catalog}.silver TO `compliance_manager`;
GRANT USE SCHEMA, SELECT ON SCHEMA ${catalog}.gold TO `compliance_manager`;
GRANT USE SCHEMA, SELECT ON SCHEMA ${catalog}.serving TO `compliance_manager`;
GRANT USE SCHEMA, SELECT ON SCHEMA ${catalog}.ml TO `compliance_manager`;
GRANT USE SCHEMA, SELECT ON SCHEMA ${catalog}.monitoring TO `compliance_manager`;
GRANT MODIFY ON TABLE ${catalog}.gold.gold_examiner_summary TO `compliance_manager`;
REVOKE ALL PRIVILEGES ON SCHEMA ${catalog}.bronze FROM `compliance_manager`;
-- examiner_agent_sp: the agent's service principal. SELECT only, on Gold, ML and the serving
-- views + policy chunks. No Bronze, no Silver, no MODIFY anywhere.
GRANT USE CATALOG ON CATALOG ${catalog} TO `examiner_agent_sp`;
GRANT USE SCHEMA, SELECT ON SCHEMA ${catalog}.gold TO `examiner_agent_sp`;
GRANT USE SCHEMA, SELECT ON SCHEMA ${catalog}.ml TO `examiner_agent_sp`;
GRANT USE SCHEMA ON SCHEMA ${catalog}.serving TO `examiner_agent_sp`;
GRANT SELECT ON TABLE ${catalog}.serving.v_agent_control_catalogue TO `examiner_agent_sp`;
GRANT SELECT ON TABLE ${catalog}.serving.v_agent_compliance_issues TO `examiner_agent_sp`;
GRANT SELECT ON TABLE ${catalog}.serving.policy_chunks TO `examiner_agent_sp`;
REVOKE ALL PRIVILEGES ON SCHEMA ${catalog}.bronze FROM `examiner_agent_sp`;
REVOKE ALL PRIVILEGES ON SCHEMA ${catalog}.silver FROM `examiner_agent_sp`;
-- pii_readers: no object grants. Membership only changes what the column masks return.
