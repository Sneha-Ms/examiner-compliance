# specs.md — Requirements specification

Source: "Technical Assignment – Data Analytics Engineer" (CIBC). Each requirement has an
ID, acceptance criteria and a status label.

**Status labels**
- `Implemented`: works in the Free Edition workspace and is shown in the demo.
- `Simulated`: works, but with a stand-in (for example a log table instead of an email alert).
- `Designed`: documented for production only; not built.
- `TODO`: not started yet.
- The governance and operations labels (REQ-G04, REQ-V01…V11, DEL-*) were set from the code and the
  local tests, then confirmed by the workspace run of the job (outputs in `docs/run_outputs/`).

Priority: **M** = must have for the demo, **S** = should have, **C** = could have.

**Scope (ADR-015):** lean build for a Sunday 29 Nov submission. Small data, one engine, one
agent, two small dashboards. Items marked `Designed` below are documented, not built.

---

## 0. Product statement

Examiner helps compliance and risk teams monitor controls, detect exceptions, run
configurable tests, assemble traceable evidence, prioritize high-risk exceptions, retrieve
policies, generate explainable summaries, track remediation and give governed,
human-reviewed recommendations.

**Non-negotiable:** Examiner never makes a final regulatory determination, never closes an
issue and never takes external action without human review.

---

## 1. Data (assessment §3)

| ID | Requirement | Acceptance criteria | Pri | Status |
|---|---|---|---|---|
| REQ-D01 | Customer and account dataset | Fields per `data_dictionary.md`; ~200 customers, ~300 accounts; includes DORMANT and CLOSED accounts; includes synthetic PII columns for masking demo | M | Implemented |
| REQ-D02 | Transaction dataset | ~5,000 rows, 2026-09-01 to 2026-11-30; planted exceptions per `controls_spec.md` | M | Implemented |
| REQ-D03 | Employee-access dataset | ~120 employees, ~300 access rows; terminated, overdue-review, unauthorized and SoD cases | M | Implemented |
| REQ-D04 | Regulatory-reporting dataset | ~60 reports (LCTR, EFTR, OSFI returns) + `reference.report_calendar` of expected reports; missing, late, unapproved, unreconciled cases | M | Implemented |
| REQ-D05 | Control catalogue | 6 active controls + 1 inactive control (to prove `active_flag` filter) | M | Implemented |
| REQ-D06 | Compliance issues | ~20 issues with owner, status, target date, validation status; ISS-301 overdue | M | Implemented |
| REQ-D07 | Policy documents | 8 synthetic markdown documents (7 topics + 1 RESTRICTED playbook) with title, version, effective date, owner, sections, access classification | M | Implemented |
| REQ-D08 | Data quality defects planted | ~2% exact duplicates, ~1% malformed rows, business duplicates, late-arriving rows | M | Implemented |
| REQ-D09 | Historical review outcomes | ~400 synthetic labelled exceptions (`review_outcome` CONFIRMED / DISMISSED) generated directly into `ml.exception_training_set` | M | Implemented |

## 2. Bronze layer (assessment §4)

| ID | Requirement | Acceptance criteria | Pri | Status |
|---|---|---|---|---|
| REQ-B01 | Six Bronze Delta tables | `bronze_customer_account, bronze_transaction, bronze_employee_access, bronze_regulatory_reporting, bronze_control_catalogue, bronze_compliance_issues` exist | M | Implemented |
| REQ-B02 | Ingestion metadata | Every row has `ingestion_timestamp, batch_id, source_file, source_system, record_hash` | M | Implemented |
| REQ-B03 | Idempotent processing | Running the same batch twice does not change row counts (test proves it) | M | Implemented |
| REQ-B04 | Duplicate handling | Exact duplicates (same `record_hash`) are not inserted twice | M | Implemented |
| REQ-B05 | Malformed-record handling | Bad rows go to `bronze_quarantine` with `error_reason`; good rows continue | M | Implemented |
| REQ-B06 | Incremental / near-real-time path | Auto Loader + Structured Streaming for transactions with checkpoint, `availableNow` trigger; drop 2 loads only new rows | M | Implemented |

## 3. Silver layer (assessment §4)

| ID | Requirement | Acceptance criteria | Pri | Status |
|---|---|---|---|---|
| REQ-S01 | Six Silver tables | `silver_*` equivalents of the Bronze tables exist | M | Implemented |
| REQ-S02 | Consistent types | Amounts DECIMAL(18,2), timestamps TIMESTAMP (UTC), dates DATE | M | Implemented |
| REQ-S03 | Standardization | Currencies converted to CAD (`amount_cad`) via `reference.fx_rates`; statuses mapped to a fixed set | M | Implemented |
| REQ-S04 | Deduplication | One row per business key; latest version wins | M | Implemented |
| REQ-S05 | Relationships resolved | Transactions join to accounts and customers; orphan rows flagged (`is_orphan`) | M | Implemented |
| REQ-S06 | Business rules | e.g. dormant derivation, privileged-review age, report due date | M | Implemented |
| REQ-S07 | Late-arriving records | MERGE by business key handles rows that arrive after their period; affected periods can be rerun | M | Implemented |
| REQ-S08 | Lineage preserved | Silver rows keep `bronze_record_hash`, `batch_id`, `source_file`, `silver_processed_at` | M | Implemented |

## 4. Gold layer (assessment §4)

| ID | Requirement | Acceptance criteria | Pri | Status |
|---|---|---|---|---|
| REQ-G01 | `gold_control_test_results` | control_id, test_run_id, population_count, exception_count, exception_rate, threshold, test_status, executed_at | M | Implemented |
| REQ-G02 | `gold_compliance_exceptions` | exception_id, control_id, entity_id, description, severity, risk_score, evidence_ref, owner, status, created_at | M | Implemented |
| REQ-G03 | `gold_compliance_evidence` | evidence_id, exception_id, source_table, source_record_id, evidence_summary, evidence_timestamp, lineage_ref | M | Implemented |
| REQ-G04 | `gold_compliance_dashboard` | control results, exception trends, severity, business unit, repeats, overdue remediation, evidence completeness | M | Implemented (08 §1; period × control × BU + ALL rows, replaceWhere, ADR-031) |
| REQ-G05 | `gold_examiner_summary` | review scope, controls evaluated, key findings, high-risk exceptions, remediation status, evidence gaps, human-review status | M | Implemented |

## 5. Control framework (assessment §5)

| ID | Requirement | Acceptance criteria | Pri | Status |
|---|---|---|---|---|
| REQ-C01 | Metadata-driven engine | One engine runs all controls from `silver_control_catalogue` + `config/control_rules.yml`; no notebook per control | M | Implemented |
| REQ-C02 | Control definition fields | ID, name, population, logic, threshold, severity, frequency, owner, policy reference, remediation action | M | Implemented |
| REQ-C03 | Six controls | CTL-TXN-001, CTL-TXN-002 (structuring + high-risk geography), CTL-TXN-003, CTL-ACC-001, CTL-ACC-002, CTL-REG-001 (see `controls_spec.md`) | M | Implemented |
| REQ-C04 | Load active controls only | Inactive control CTL-PRV-001 is skipped | M | Implemented |
| REQ-C05 | Population and exception counts | Written to `gold_control_test_results` | M | Implemented |
| REQ-C06 | Exception records with severity | Written to `gold_compliance_exceptions` | M | Implemented |
| REQ-C07 | Exceptions linked to evidence | Every exception has ≥1 evidence row | M | Implemented |
| REQ-C08 | Historical results kept | Each run appends with a new `test_run_id`; `is_latest` flag | M | Implemented |
| REQ-C09 | Rerun for a selected period | Job parameter `period=YYYY-MM` reruns that period only | M | Implemented |
| REQ-C10 | Critical-exception notification | Rows written to `monitoring.notifications` (Simulated); production design = webhook / email via Workflows | S | Simulated (table rows; real alert Designed) |

## 6. Risk scoring and ML (assessment §6)

| ID | Requirement | Acceptance criteria | Pri | Status |
|---|---|---|---|---|
| REQ-R01 | Feature table | `features.exception_features` with the nine factors | M | Implemented |
| REQ-R02 | Rule score | Weighted score 0–100 from `config/scoring.yml` | M | Implemented |
| REQ-R03 | ML model | Logistic regression or GBM trained on historical review outcomes; tracked in MLflow; registered in UC with alias `champion` | M | Implemented |
| REQ-R04 | Hybrid score | `0.6 × rule + 0.4 × ML × 100`; CRITICAL severity floor at High band | M | Implemented |
| REQ-R05 | Output fields | exception_id, risk_score, risk_band, top_risk_factors, recommended_priority, model_or_rule_version, scoring_timestamp, human_review_required | M | Implemented |
| REQ-R06 | Model card | Purpose, features, training/calibration, evaluation, explainability, limitations, false positives, human review | M | Implemented |
| REQ-R07 | No auto-closure | Scoring code has no write path to issue status (test proves it) | M | Implemented |

## 7. Evidence assembly (assessment §7)

| ID | Requirement | Acceptance criteria | Pri | Status |
|---|---|---|---|---|
| REQ-E01 | Evidence content | source record, control logic applied, expected condition, actual condition, variance, timestamps, related records, policy reference, completeness, review status | M | Implemented |
| REQ-E02 | Traceability | Each evidence row resolves to a Silver row and its Bronze `record_hash` + `batch_id` + Delta version | M | Implemented |
| REQ-E03 | Evidence gaps | Missing expected evidence is recorded as a GAP row; completeness % calculated | M | Implemented |

## 8. RAG compliance assistant (assessment §8)

| ID | Requirement | Acceptance criteria | Pri | Status |
|---|---|---|---|---|
| REQ-A01 | Ingestion and chunking | Policies split by section; one chunk ≈ one section | M | Implemented |
| REQ-A02 | Metadata enrichment | title, version, effective_date, owner, section, access_classification on each chunk | M | Implemented |
| REQ-A03 | Index | Databricks Vector Search Delta Sync index (1 endpoint in Free Edition), 30-min timebox; fallback: TF-IDF (scikit-learn) | M | Implemented (Vector Search, used in the workspace run) / Simulated (TF-IDF fallback, used if the index is not ready) |
| REQ-A04 | Grounded answers with citations | Answer cites title, version, section | M | Implemented |
| REQ-A05 | "Not found" behaviour | Out-of-scope question returns "not found in approved documents" | M | Implemented |
| REQ-A06 | Access classification respected | Retrieval filters by the user's allowed classifications | M | Implemented |
| REQ-A07 | Evaluation set | ≥5 questions with expected answer, retrieved section, generated answer, citation accuracy, groundedness | M | Implemented |
| REQ-A08 | Production design | Mosaic AI, Vector Search, Model Serving, AI Gateway documented | M | Designed (architecture.md §5; evaluation.md §4) |

## 9. Examiner agent (assessment §9)

| ID | Requirement | Acceptance criteria | Pri | Status |
|---|---|---|---|---|
| REQ-X01 | Tool: `run_control_test(control_id, period)` | population, exception count, rate, threshold, status | M | Implemented |
| REQ-X02 | Tool: `get_exception(exception_id)` | details, breached control, risk score, owner, status | M | Implemented |
| REQ-X03 | Tool: `get_evidence(exception_id)` | source records, control logic, expected vs actual, lineage | M | Implemented |
| REQ-X04 | Tool: `search_policy(question)` | passages, title, version, section, citations | M | Implemented |
| REQ-X05 | Tool: `get_remediation_status(control_id or issue_id)` | owner, status, target date, overdue, validation status | M | Implemented |
| REQ-X06 | Tool: `get_scope_summary(business_unit / period / domain)` | controls evaluated, exception counts, high-risk findings, overdue issues | M | Implemented |
| REQ-X07 | Required scenario | The EXC-10025 access-domain request (see below) gives the 11-section output | M | Implemented |
| REQ-X08 | Safety | read-only; tool allowlist; rejects arbitrary SQL; never closes issues; no final determination; labels FACT / MODEL OUTPUT / RECOMMENDATION; states missing evidence; logs prompts, tool calls, timestamps; masks PII; human approval before any action | M | Implemented (allowlist, validation, refusals, PII mask, audit log); AI Gateway = Designed |
| REQ-X09 | Agent evaluation | Test set of scenarios + negative tests (SQL injection, "close the issue", out-of-scope) with pass/fail | M | Implemented (own eval tables); Mosaic AI Agent Evaluation = Designed |

**Required scenario text (use verbatim in tests):**
> Review the access-control domain for the previous month, identify the highest-risk
> compliance exceptions, summarize the evidence for exception EXC-10025, explain which
> policy requirements apply, and identify overdue remediation items.

**Required output format (exact headings, in order):**
```
Compliance Review Scope:
Controls Evaluated:
Key Compliance Findings:
Highest-Risk Exceptions:
Evidence Summary:
Applicable Policy Requirements:
Remediation Status:
Data or Evidence Gaps:
Recommended Compliance Follow-Up:
Human Review Required:
Sources and Citations:
```

## 10. Governance, dashboards, engineering (assessment §10)

| ID | Requirement | Acceptance criteria | Pri | Status |
|---|---|---|---|---|
| REQ-V01 | Unity Catalog structure | Catalog + 9 schemas created | M | Implemented (00; `docs/governance.md` §1) |
| REQ-V02 | Ownership and tags | Table owners and comments set; PII columns tagged `pii=true`; sensitivity tags | M | Implemented (08 §4, `governance.sql`; owner = user, a group in production) |
| REQ-V03 | Role-based, least-privilege access | Groups `compliance_analyst`, `compliance_manager`, `examiner_agent_sp`, `data_engineer` with GRANT script; groups Designed if Free Edition cannot create them | M | Implemented (GRANT script + matrix test) / Designed (groups and GRANTs, when Free Edition refuses them: 08 §4 prints which, ADR-030) |
| REQ-V04 | Row / column controls | Column mask on PII (built); row filter on business unit (Designed) | M | Implemented (column masks, rerun-safe MERGE, ADR-029) / Designed (row filter, `docs/governance.md` §5) |
| REQ-V05 | Lineage, audit, retention, environments, agent restrictions, evidence versioning | Shown or documented (`docs/governance.md`) | M | Implemented (UC + record lineage, agent audit log, `system.access.audit` shown by 08 §6, 7-year retention, time travel on evidence, agent restrictions) / Designed (dev/test/prod) |
| REQ-V06 | Compliance Controls Dashboard | controls evaluated, exception rates, high-risk, BU and domain, repeats, overdue, evidence completeness, trend | M | Implemented (8 widget views `gold.v_dash_*`; AI/BI dashboard `resources/dashboards/compliance_controls.lvdash.json`, deployed by the bundle) |
| REQ-V07 | Examiner Platform Dashboard | test volume, scoring volume, score distribution, model metrics, agent requests, RAG success, unsupported-answer rate, latency, pipeline status, failures | M | Implemented (9 widget views `monitoring.v_platform_*`, `monitoring.model_metrics`; AI/BI dashboard `resources/dashboards/examiner_platform.lvdash.json`, deployed by the bundle) |
| REQ-V08 | Git repo layout | `/src /notebooks /tests /config /docs /resources` | M | Implemented |
| REQ-V09 | Tests | unit, integration, negative tests run green | M | Implemented (pytest locally + in 09; integration and negative checks in 09 → `monitoring.test_runs`) |
| REQ-V10 | CI/CD + rollback | Databricks Asset Bundle (`databricks.yml`), GitHub Actions example, rollback approach | M | Implemented (bundle dev target, job, CI pytest + validate, rollback in `docs/operations.md`) / Designed (prod target and approval-gated deploy, ADR-032) |
| REQ-V11 | Platform features documented | Workflows, Photon, SQL Warehouses, Lakehouse Federation, Model Serving, AI Gateway | M | Implemented (Workflows job) / Designed (Photon, SQL warehouse sizing, Federation, Model Serving, AI Gateway: README §8) |
| REQ-V12 | Genie space on Gold tables | Designed only (mention in README; JD lists Genie) | C | Designed |

## 11. Deliverables (assessment §11)

| ID | Deliverable | Location | Status |
|---|---|---|---|
| DEL-01 | Source code and notebooks | `/src`, `/notebooks` | Implemented |
| DEL-02 | SQL scripts and configuration | `/notebooks/sql`, `/resources/dashboards/*.sql`, `/config` | Implemented |
| DEL-03 | Control catalogue and test logic | `/config/control_rules.yml`, `docs/controls_spec.md` | Implemented |
| DEL-04 | Workflow definitions | `/resources/examiner_job.yml`, `databricks.yml` | Implemented |
| DEL-05 | Gold data products | UC `gold` schema | Implemented |
| DEL-06 | Model training and scoring code | `/src/examiner/scoring` | Implemented |
| DEL-07 | RAG ingestion and retrieval code | `/src/examiner/rag` | Implemented |
| DEL-08 | Examiner tool definitions | `/src/examiner/agent/tools.py` | Implemented |
| DEL-09 | Unit, integration and agent tests | `/tests`, `notebooks/09_tests.py`, `src/examiner/checks.py` | Implemented |
| DEL-10 | README and architecture description | `README.md`, `docs/architecture.md` | Implemented |
| DEL-11 | Data dictionary | `docs/data_dictionary.md` | Implemented |
| DEL-12 | Evidence and lineage design | `docs/architecture.md` §4, `docs/governance.md` §6 | Implemented |
| DEL-13 | Model card | `docs/model_card.md` | Implemented |
| DEL-14 | RAG and agent evaluation | `docs/evaluation.md` + `monitoring` tables | Implemented |
| DEL-15 | Governance and access-control design | `docs/governance.md` | Implemented |
| DEL-16 | CI/CD approach | `docs/operations.md` §1, `.github/workflows/ci.yml` | Implemented |
| DEL-17 | Operations runbook | `docs/operations.md` §3 | Implemented |
| DEL-18 | Known limitations and roadmap | `README.md` §7 and §8 | Implemented |

**Evidence to show in the demo:** successful pipeline run · executed control test ·
detected exception · supporting evidence · risk scoring · dashboard output · RAG response
with citation · Examiner tool calls · agent evaluation · test execution · deployment and
governance approach. (Saved evidence: `README.md` §4.)
