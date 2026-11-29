# Examiner — AI-Enabled Compliance Monitoring and Regulatory Controls Platform

Prototype on **Databricks Free Edition** for the CIBC *Data Analytics Engineer (Databricks & AI/ML)*
technical assessment. All data is synthetic.

Examiner takes raw compliance data (customers and accounts, transactions, employee access,
regulatory reports, a control catalogue and compliance issues) through a Bronze → Silver → Gold
medallion pipeline. A metadata-driven engine runs six controls, writes exceptions with traceable
evidence, and a hybrid rule + ML score ranks them. A policy RAG assistant answers with citations,
and the **Examiner** agent combines read-only tools into a structured, cited review. Dashboards,
Unity Catalog governance, a Workflows job, tests and CI/CD complete the platform.

> **Decision-support rule.** Examiner never makes a final regulatory determination, never closes a
> compliance issue and never takes external action without human review. Every model or agent output
> carries `human_review_required = TRUE` / "Human Review Required: YES". Only a named person records
> a review decision (`record_human_review`, not an agent tool).

## 1. Architecture

```mermaid
flowchart LR
    SRC["Synthetic sources<br/>CSV / JSON / Markdown<br/>(UC Volume landing)"] --> BRZ
    subgraph Lakehouse["Unity Catalog: examiner_compliance"]
      BRZ["BRONZE<br/>Auto Loader availableNow<br/>MERGE on record_hash<br/>+ quarantine"] --> SLV["SILVER<br/>types, CAD, status maps<br/>dedup latest wins, joins<br/>lineage, PII masks"]
      SLV --> CTL["CONTROLS<br/>catalogue ⨝ control_rules.yml<br/>one engine, 6 controls"]
      CTL --> GLD["GOLD<br/>test results · exceptions<br/>evidence · dashboard · summaries"]
      GLD --> SCR["SCORING<br/>features → rules + LogReg<br/>MLflow, UC model @champion"]
      SCR --> GLD
      POL["Policies (8 docs)"] --> RAG["RAG<br/>section chunks → Vector Search<br/>(TF-IDF fallback) → cited answer"]
      GLD --> AGT["EXAMINER AGENT<br/>6 read-only tools · guardrails<br/>template response · audit log"]
      RAG --> AGT
      AGT --> SUM["gold_examiner_summary<br/>PENDING_REVIEW"]
    end
    GLD --> DSH["AI/BI dashboards<br/>(one view per widget)"]
    SUM --> HR["Human reviewer<br/>APPROVED / REJECTED"]
    JOB["Workflows job 02→09<br/>Asset Bundle · CI"] -.-> Lakehouse
```

Details: [`docs/architecture.md`](docs/architecture.md) (flow, UC layout, job DAG, evidence and
lineage design, agent design, Free Edition mapping).

## 2. Medallion tables

| Layer | Tables |
|---|---|
| Bronze | `bronze_customer_account`, `bronze_transaction`, `bronze_employee_access`, `bronze_regulatory_reporting`, `bronze_control_catalogue`, `bronze_compliance_issues`, `bronze_quarantine` |
| Silver | `silver_customer_account`, `silver_transaction`, `silver_employee_access`, `silver_regulatory_reporting`, `silver_control_catalogue`, `silver_compliance_issues` |
| Gold | `gold_control_test_results`, `gold_compliance_exceptions`, `gold_compliance_evidence`, `gold_compliance_dashboard`, `gold_examiner_summary` (+ widget views `v_dash_*`) |
| features / ml | `features.exception_features`; `ml.exception_training_set`, `ml.exception_risk_scores`, model `ml.exception_risk_model@champion` |
| serving | `policy_chunks` (CDF on), Vector Search index `policy_chunks_index`, agent views `v_agent_*` |
| monitoring | `agent_audit_log`, `rag_eval_results`, `agent_eval_results`, `pipeline_runs`, `notifications`, `model_metrics`, `test_runs` (+ widget views `v_platform_*`) |
| reference | `fx_rates`, `high_risk_countries`, `role_entitlement_matrix`, `sod_conflict_matrix`, `report_calendar`, `pinned_exception_ids`, `manager_attestations`; Volume `landing`; mask functions |

Every column: [`docs/data_dictionary.md`](docs/data_dictionary.md). Controls: [`docs/controls_spec.md`](docs/controls_spec.md).

## 3. How to run

**Setup (once).** Workspace → Create → Git folder (this repo). Then run, in order:
1. `notebooks/00_setup_uc` — catalog `examiner_compliance`, 9 schemas, Volume `reference.landing`.
2. `notebooks/01_generate_data` with `drop = 1` → `02_bronze` → `03_silver`.
3. `notebooks/01_generate_data` with `drop = 2` (incremental file: late rows, the TXN-50090 correction).

**The job.** `databricks bundle deploy -t dev && databricks bundle run -t dev examiner_job`, or create
it in the UI from `resources/examiner_job.yml`. Tasks: `02 → 03 → 04 → 05 → 06 → 07 → 08 → 09`
(serverless, linear, parameters `catalog`, `as_of_date = 2026-12-02`, `period = 2026-11`).

**Tests locally.** `pip install -r requirements-dev.txt && pytest` (no Spark needed).

**Demo reset.** `01_generate_data` with `reset = true`, `drop = 1` → 02 → 03 → `01` with `drop = 2` → job.
Exception IDs stay stable (MERGE on `exception_key`, pinned `EXC-10025`, `EXC-10031`).
Full runbook: [`docs/operations.md`](docs/operations.md).

## 4. Demo walkthrough (mapped to the assessment's "evidence to show")

| # | Evidence | Where to show it | Saved evidence |
|---|---|---|---|
| 1 | Successful pipeline run | Workflows → the job run, 8 green tasks; `monitoring.v_platform_pipeline_status` | [job_run.png](docs/screenshots/job_run.png) |
| 2 | Executed control test | 04 §2: CTL-ACC-001 FAIL for 2026-11 — population 239, exceptions 18, rate 0.0753 vs 0.0100; CTL-PRV-001 skipped (inactive) | [block_b_controls_scoring_checks.png](docs/screenshots/block_b_controls_scoring_checks.png) |
| 3 | Detected exception | 04 §3 / `gold.v_dash_high_risk_exceptions`: **EXC-10025** — EMP-1033 terminated but still has PAYMENTS-HUB access, CRITICAL, OPEN, repeat of EXC-10003, linked to ISS-301 | [07 response](docs/run_outputs/07_examiner_agent.md) · [dashboard_controls.png](docs/screenshots/dashboard_controls.png) |
| 4 | Supporting evidence | 04 §4: EVD-10025-01 source record (ACR-88267) with `lineage_ref`, -02 HR record, -03 **GAP** (no manager attestation) → completeness 0.67; 08 §5 resolves the lineage hash to the Bronze row | [07 response](docs/run_outputs/07_examiner_agent.md) (Evidence Summary) · [08 §5](docs/run_outputs/08_gold_governance.md#5-column-masks-on-pii-adr-029) |
| 5 | Risk scoring | 05: EXC-10025 risk 67.6, High, P2 (rule 63.67, p_confirm 0.735); model in MLflow + UC `@champion`; `monitoring.model_metrics` | [block_b_controls_scoring_checks.png](docs/screenshots/block_b_controls_scoring_checks.png) · [dashboard_platform.png](docs/screenshots/dashboard_platform.png) |
| 6 | Dashboard output | Compliance Controls and Examiner Platform AI/BI dashboards (`resources/dashboards/README.md`) | [dashboard_controls.png](docs/screenshots/dashboard_controls.png) · [dashboard_platform.png](docs/screenshots/dashboard_platform.png) |
| 7 | RAG response with citation | 06 §3: "privileged access … at least every 90 days" `[POL-ACC-002 v2.1 §3.2]`; analyst never sees the RESTRICTED playbook | [06_rag_answer.png](docs/screenshots/06_rag_answer.png) · [06_rag_eval_table.png](docs/screenshots/06_rag_eval_table.png) |
| 8 | Examiner tool calls | 07 §1: the required scenario → 11 sections; audit log (17 rows: scope, exception, evidence, 2 × control test, 3 × remediation, 7 × policy search); summary PENDING_REVIEW; §2 human review | [07 response](docs/run_outputs/07_examiner_agent.md) · [07_audit_log.png](docs/screenshots/07_audit_log.png) · [07_human_review.png](docs/screenshots/07_human_review.png) |
| 9 | Agent evaluation | 07 §4: 7/7 (scenario + close / DROP TABLE / SELECT / unknown ID / determination / RESTRICTED) | [07_agent_eval_table.png](docs/screenshots/07_agent_eval_table.png) · [07_agent_eval_check.png](docs/screenshots/07_agent_eval_check.png) |
| 10 | Test execution | 09: pytest suite + integration + negative tests → `monitoring.test_runs`; GitHub Actions CI | [09 output](docs/run_outputs/09_tests.md) (29/29 PASS) |
| 11 | Deployment and governance | `databricks.yml`, `resources/examiner_job.yml`, `.github/workflows/ci.yml`; 08 §4–6: tags, masks, grants, audit; `docs/governance.md`, `docs/operations.md` | [08 output](docs/run_outputs/08_gold_governance.md) · [job_run.png](docs/screenshots/job_run.png) |

## 5. What is built — Implemented / Simulated / Designed

Labels from [`docs/specs.md`](docs/specs.md): **Implemented** = runs in the Free Edition workspace;
**Simulated** = runs with a stand-in; **Designed** = documented for production.

| Capability | Label | How |
|---|---|---|
| Synthetic datasets (6 sources, 8 policies, 400 labelled outcomes, planted defects) | Implemented | `src/examiner/datagen/`, seed 42 |
| Bronze: metadata, `record_hash`, MERGE dedup, quarantine, idempotent | Implemented | `ingest/bronze.py`, 02 |
| Incremental ingestion (Auto Loader, `availableNow`, checkpoint) | Implemented | transactions, 2 drops |
| Silver: types, CAD, status maps, dedup, joins, orphans, late arrivals, lineage | Implemented | `transform/silver.py`, 03 |
| Metadata-driven control engine (6 controls, inactive skipped, history, rerun a period) | Implemented | `controls/`, `config/control_rules.yml`, 04 |
| Evidence with record-level lineage and GAP rows | Implemented | `gold_compliance_evidence` |
| Critical-exception alert | Simulated | `monitoring.notifications` rows; real alert Designed |
| Hybrid risk score, MLflow, UC model `@champion`, model card | Implemented | `scoring/`, 05, `docs/model_card.md` |
| Model Serving for the risk model | Designed | batch scoring in the job instead |
| RAG: section chunks, metadata, classification filter, citations, "not found" | Implemented | `rag/`, 06 |
| Vector Search Delta Sync index (managed embeddings) | Implemented | TF-IDF fallback = Simulated when the index is not ready |
| LLM (Foundation Model API, temperature 0) | Implemented | RAG answers; agent uses the validated template by default (ADR-028) |
| Examiner agent: 6 read-only tools, guardrails, audit log, 11-section output, human review | Implemented | `agent/`, 07 |
| Agent and RAG evaluation | Implemented | own eval tables; Mosaic AI Agent Evaluation = Designed |
| `gold_compliance_dashboard` + two AI/BI dashboards (one view per widget) | Implemented | 08, `resources/dashboards/` |
| UC structure, comments, owners, tags, `pii=true` | Implemented | 00, 08, `notebooks/sql/governance.sql` |
| Column masks on PII (rerun-safe) | Implemented | 08 §5, ADR-029 |
| Groups + least-privilege GRANTs | Implemented if Free Edition allows the groups, else Designed | 08 §4 prints which |
| Row filter by business unit | Designed | SQL in `docs/governance.md` §5 |
| Lineage (UC) + record lineage (`lineage_ref`) | Implemented | |
| Audit: agent audit log, pipeline runs, `system.access.audit` | Implemented | 08 §6 shows the last 20 Unity Catalog events on the catalog (getTable, updateTables, …) |
| Retention + evidence versioning (time travel) | Implemented | 7-year Delta retention on evidence, exceptions, summaries, audit log |
| Workflows job (8 tasks, parameters) | Implemented | `resources/examiner_job.yml` |
| Asset Bundle (dev) / prod target | Implemented / Designed | `databricks.yml` |
| CI (pytest + bundle validate) / prod deploy with approval | Implemented / Designed | `.github/workflows/ci.yml` |
| Tests: unit, agent, integration, negative | Implemented | `tests/`, 09 |
| Environments dev / test / prod | Designed | one workspace in Free Edition |
| Lakeflow Declarative Pipelines, Genie, AI Gateway, Lakehouse Monitoring, Federation, Photon tuning | Designed | §8 |

## 6. Key metrics (workspace runs, 2026-11-28/29)

| Area | Result |
|---|---|
| Pipeline | Bronze 5,017 transactions, 54 quarantined; Silver 5,016 (26 late, 3 orphans); rerun inserts 0 / updates 0 |
| Controls (2026-11) | 6 of 6 FAIL; 43 exceptions (59 with 2026-10); 159 evidence rows, 3 GAP |
| Risk model | test AUC 0.634 · CV AUC 0.713 ± 0.045 · precision@20 0.60 · recall@20 0.24 (300 / 100 rows); EXC-10025 top in ACCESS (67.6, High) |
| RAG eval | **7/7** · retrieval hit rate 1.0 · citation accuracy 0.90 · groundedness 0.925 · 3.2 s avg (Vector Search + LLM) |
| Agent eval | **7/7** · 2.2 s average latency (template response) |
| Tests | 348 pytest tests (unit + agent, about 5 s, no Spark); 09 runs them in the workspace + 24 integration checks + 4 negative agent tests → `monitoring.test_runs` |
| Workspace tests (09) | **29/29 PASS**: pytest suite, 24 integration checks (counts, rerun 0 / 0, EXC-10025, evidence, no system closure, evals, masks), 4 negative agent tests |
| Job (bundle) | `bundle validate` / `deploy` / `run` from the CLI: 8/8 tasks SUCCESS in 19 min 41 s; 2 AI/BI dashboards deployed by the bundle |
| Governance (08) | 281 statements applied (233 comments, 11 owners, 24 tags, 4 retention, 2 agent views, 7 masks); 33 GRANTs Designed (no account-level groups in Free Edition); `system.access.audit` readable |

Details: [`docs/evaluation.md`](docs/evaluation.md), [`docs/model_card.md`](docs/model_card.md).

## 7. Known limitations

- **Synthetic, small data.** Volumes fit the Free Edition quota (~5,000 transactions). Labels for the
  ML model are synthetic, so the AUC proves the pipeline, not real reviewer behaviour.
- **Small eval sets** (7 RAG + 7 agent cases + 4 negative tests), written by the same author as the policies.
- **Identity is simulated.** The requester role is a widget; Free Edition has no SSO/SCIM, so the GRANTs
  may be Designed only. One user cannot show the column mask from another user's view (08 uses a preview function).
- **Masks block time travel** on the two masked Silver tables; their record lineage goes through Bronze (ADR-029).
- **Fixed agent plan.** It covers the required scenario, ID lookups and policy questions, not open-ended analysis.
- **Hosted LLM variance** at temperature 0: one RAG run over-cited (fixed with a prompt rule; still a risk).
- **Training inside the job.** 05 trains and moves `@champion` in the same run; production separates them.
- **Notifications and alerts are table rows**, not real messages.
- **The AI/BI dashboards were built in the UI** and exported to `resources/dashboards/*.lvdash.json`; the bundle deploys them. The dataset queries name the `examiner_compliance` catalog, so a prod catalog needs them edited (or the views exposed under the same name).

## 8. Productionization roadmap (Designed)

| Area | Production design |
|---|---|
| Pipelines | Bronze/Silver as **Lakeflow Declarative Pipelines (DLT)**: streaming tables with expectations instead of the quarantine code, `APPLY CHANGES` for latest-wins, pipeline event log for DQ metrics |
| Risk model | **Model Serving** endpoint for the champion (real-time score on new exceptions); separate training job; a validator (not the trainer) moves `@champion`; monitoring of score drift |
| AI Gateway | On the chat and agent endpoints: rate limits per user / app, PII and safety guardrails, inference tables for payload logging, usage tracking and cost budgets |
| Agent | Package the orchestrator as an MLflow **ResponsesAgent** with the **Mosaic AI Agent Framework**, serve it on Model Serving as `examiner_agent_sp`; **Agent Evaluation** (LLM judges + our eval sets) as the CI regression gate; review app for SME feedback |
| Monitoring | **Lakehouse Monitoring** on `exception_risk_scores` and `exception_features` (drift, data quality) and on the inference tables; SQL alerts on the platform views |
| Analytics | **Genie** space on the Gold tables and `v_dash_*` views for natural-language questions, with certified SQL |
| Security | **Row filters** by business unit (SQL in `docs/governance.md`), ABAC policies on the `pii` tag, real **groups via SSO/SCIM**, **service principals** for jobs and the agent, catalog-workspace binding |
| Environments | **dev / test / prod workspaces**, one catalog each, bundle targets per environment, prod deploy only from CI after approval |
| Compute | **Photon** for the SQL-heavy control engine and dashboards; **SQL warehouse** sizing (serverless, auto-stop, scaling by concurrency) for dashboards and Genie; job compute policies |
| Sources | **Lakehouse Federation** to the core banking, IAM, HR and GRC databases (query in place, or as the ingest source) instead of file drops |
| Alerting | Workflows failure notifications + webhooks (PagerDuty / Slack); CRITICAL exceptions to the case-management system, still with human review |
| Evidence | WORM export of evidence packs for the regulatory retention period |

## Repository layout

```
src/examiner/     reusable modules: datagen, ingest, transform, controls, scoring, rag, agent,
                  dashboard, governance, checks
notebooks/        thin notebooks in run order (00_setup_uc … 09_tests); notebooks/sql/governance.sql
tests/            unit/, agent/ (pytest); integration + negative checks run in 09 (src/examiner/checks.py)
config/           environment, control rules, scoring, RAG, agent, governance
resources/        examiner_job.yml (Workflows job), dashboards/ (widget views + README)
docs/             specs, architecture, data dictionary, controls, ADRs, model card,
                  evaluation, governance, operations, run outputs, screenshots
data/policies/    the 8 synthetic policy documents
databricks.yml    Asset Bundle root; .github/workflows/ci.yml = CI
```

Suggested reading order: this file, then `docs/architecture.md` and `docs/specs.md`.
