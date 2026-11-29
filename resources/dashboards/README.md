# Dashboards (REQ-V06, REQ-V07, ADR-031)

Two AI/BI dashboards. Each widget reads **one view**: `SELECT * FROM <view>`. The views are created by
`08_gold_governance` from the SQL files in this folder, so the widget logic is in Git, in Unity Catalog
(lineage and grants) and covered by tests, not hidden in the dashboard JSON.

| File | Views |
|---|---|
| `controls_dashboard.sql` | `gold.v_dash_*` (8) |
| `platform_dashboard.sql` | `monitoring.v_platform_*` (9) |

`gold.gold_compliance_dashboard` has one row per period × control × business unit, plus one
`business_unit = 'ALL'` row per period × control with the control totals. The views pick the right rows.

## Build the dashboards in the UI (about 15 minutes)
1. Run `08_gold_governance` (or the job) so the views exist.
2. **Dashboards → Create dashboard**. On the **Data** tab add one dataset per view below:
   `SELECT * FROM examiner_compliance.<view>`.
3. On the canvas add each widget with the chart type and fields from the tables below. Add a
   `period` filter (default `2026-11`) to the Controls dashboard.
4. Publish with the **Serverless Starter Warehouse**.
5. **⋮ → Export** each dashboard as `compliance_controls.lvdash.json` and `examiner_platform.lvdash.json`
   into this folder. The `dashboards:` block in `resources/examiner_job.yml` deploys them with
   `databricks bundle deploy` (`warehouse_id` is looked up by name in `databricks.yml`).

Done on 2026-11-29: both dashboards are exported here (Controls: 13 widgets incl. the `period` filter with
default `2026-11`; Platform: 12 widgets) and deployed by the bundle as `[dev …] Examiner - Compliance
Controls` and `[dev …] Examiner - Platform`.

## Compliance Controls Dashboard

| # | Title | Chart type | View | Fields |
|---|---|---|---|---|
| 1 | Controls evaluated, passed, failed | Counters + bar | `gold.v_dash_control_status` | x `period`; `controls_evaluated`, `controls_passed`, `controls_failed`, `exceptions` |
| 2 | Exception rate vs threshold by control | Bar + threshold line (combo) | `gold.v_dash_exception_rate_vs_threshold` | x `control_id`; bar `exception_rate`; line `threshold`; color `test_status`; filter `period` |
| 3 | High-risk exceptions | Table | `gold.v_dash_high_risk_exceptions` | `exception_id`, `control_id`, `entity_id`, `business_unit`, `severity`, `risk_score`, `risk_band`, `recommended_priority`, `owner`, `status`, `linked_issue_id`; sort `risk_score` desc |
| 4 | Exceptions by business unit and domain | Stacked bar (or heatmap) | `gold.v_dash_exceptions_by_bu_domain` | x `business_unit`; y `exceptions`; color `control_domain`; filter `period` |
| 5 | Repeat exceptions | Bar | `gold.v_dash_repeat_exceptions` | x `control_id`; y `repeat_exception_count`; filter `period` |
| 6 | Overdue remediation | Table | `gold.v_dash_overdue_remediation` | `issue_id`, `control_id`, `issue_owner`, `business_unit`, `target_remediation_date`, `days_overdue`, `linked_exceptions`; sort `days_overdue` desc |
| 7 | Evidence completeness | Bar | `gold.v_dash_evidence_completeness` | x `control_id`; y `avg_evidence_completeness` (0–1); tooltip `gap_rows`; filter `period` |
| 8 | Exception trend 2026-10 → 2026-11 | Grouped bar / line | `gold.v_dash_exception_trend` | x `period`; y `exception_count`; color `control_id`; tooltip `trend_delta` |

## Examiner Platform Dashboard

| # | Title | Chart type | View | Fields |
|---|---|---|---|---|
| 1 | Control-test volume | Bar | `monitoring.v_platform_control_test_volume` | x `run_date`; y `control_tests`; color `period`; tooltip `records_tested`, `exceptions_found` |
| 2 | Scoring volume | Bar | `monitoring.v_platform_scoring_volume` | x `started_at`; y `exceptions_scored` |
| 3 | Risk-score distribution | Bar | `monitoring.v_platform_risk_score_distribution` | x `risk_band`; y `exceptions`; color `period` |
| 4 | Model metrics | Table (+ counter for the champion AUC) | `monitoring.v_platform_model_metrics` | `version`, `is_champion`, `test_auc`, `cv_auc_mean`, `precision_at_k`, `recall_at_k`, `train_rows`, `test_rows`, `registered_at` |
| 5 | Agent requests and latency | Line (dual axis) | `monitoring.v_platform_agent_requests` | x `hour`; y `requests` (bar) and `avg_latency_ms`, `p95_latency_ms` (lines); color `completed` / `refused` |
| 6 | RAG retrieval success and unsupported answers | Counters + table | `monitoring.v_platform_rag_quality` | `source`, `bucket`, `questions`, `retrieval_success_rate`, `not_found_answers`, `refused_requests`, `unsupported_answer_rate` |
| 7 | Evaluation pass rate | Bar | `monitoring.v_platform_eval_pass_rate` | x `evaluated_at`; y `pass_rate`; color `eval_set`; tooltip `passed`, `cases`, `avg_latency_ms` |
| 8 | Pipeline step status | Stacked bar | `monitoring.v_platform_pipeline_status` | x `run_date`; y `steps`; color `status`; filter `notebook` |
| 9 | Pipeline failures and fallbacks | Table | `monitoring.v_platform_pipeline_failures` | `run_id`, `step`, `status`, `started_at`, `error`; sort `started_at` desc |

Definitions used by the platform views:
- **Retrieval success**: RAG eval = an expected section was retrieved (positive cases); agent = a
  `search_policy` call returned at least one passage above `min_score`.
- **Unsupported answer**: RAG = "Not found in approved documents."; agent = a refused request
  (SQL, action, final determination) or a request where a requested item was not found.
- **Latency**: the `response` row of each request in `monitoring.agent_audit_log` (end-to-end).
