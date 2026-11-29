-- Examiner Platform Dashboard (REQ-V07): one view per widget (ADR-031).
-- 08_gold_governance runs this file after it writes monitoring.model_metrics.
-- Sources: control test history, pipeline_runs, risk scores, model_metrics, the agent audit
-- log and the RAG / agent evaluation tables. All of them exist once 02-07 have run.

-- @section platform_dashboard

-- Widget 1 · Bar over time: control-test volume (each run appends one row per control)
CREATE OR REPLACE VIEW ${catalog}.monitoring.v_platform_control_test_volume
COMMENT 'Widget: control tests per run date and period (records tested, exceptions found)'
AS SELECT to_date(executed_at) AS run_date, period,
          count(DISTINCT test_run_id) AS test_runs,
          count(*) AS control_tests,
          sum(population_count) AS records_tested,
          sum(exception_count) AS exceptions_found,
          sum(CASE WHEN test_status = 'FAIL' THEN 1 ELSE 0 END) AS failed_tests
   FROM ${catalog}.gold.gold_control_test_results
   GROUP BY to_date(executed_at), period;

-- Widget 2 · Bar over time: scoring volume (one row per run of 05_risk_scoring)
CREATE OR REPLACE VIEW ${catalog}.monitoring.v_platform_scoring_volume
COMMENT 'Widget: exceptions scored per run of 05_risk_scoring'
AS SELECT run_id, to_date(started_at) AS run_date, started_at,
          rows_in AS exceptions_in, rows_out AS exceptions_scored, status
   FROM ${catalog}.monitoring.pipeline_runs
   WHERE step = 'risk_scoring';

-- Widget 3 · Bar / histogram: risk-score distribution by band
CREATE OR REPLACE VIEW ${catalog}.monitoring.v_platform_risk_score_distribution
COMMENT 'Widget: current risk scores by period and band (advisory ranking, not a decision)'
AS SELECT period, risk_band, model_or_rule_version,
          count(*) AS exceptions,
          round(avg(risk_score), 1) AS avg_risk_score,
          round(min(risk_score), 1) AS min_risk_score,
          round(max(risk_score), 1) AS max_risk_score
   FROM ${catalog}.ml.exception_risk_scores
   GROUP BY period, risk_band, model_or_rule_version;

-- Widget 4 · Table: model metrics per registered version (champion flagged)
CREATE OR REPLACE VIEW ${catalog}.monitoring.v_platform_model_metrics
COMMENT 'Widget: metrics of each registered version of ml.exception_risk_model'
AS SELECT version, is_champion, alias, round(test_auc, 3) AS test_auc,
          round(cv_auc_mean, 3) AS cv_auc_mean, round(cv_auc_std, 3) AS cv_auc_std,
          top_k, round(precision_at_k, 2) AS precision_at_k, round(recall_at_k, 2) AS recall_at_k,
          train_rows, test_rows, registered_at, run_id
   FROM ${catalog}.monitoring.model_metrics;

-- Widget 5 · Line over time: agent requests and latency (the 'response' audit row of each request)
CREATE OR REPLACE VIEW ${catalog}.monitoring.v_platform_agent_requests
COMMENT 'Widget: Examiner agent requests per hour, completed vs refused, average and p95 latency'
AS SELECT date_trunc('HOUR', event_timestamp) AS hour,
          count(*) AS requests,
          sum(CASE WHEN status = 'COMPLETED' THEN 1 ELSE 0 END) AS completed,
          sum(CASE WHEN status = 'REFUSED' THEN 1 ELSE 0 END) AS refused,
          round(avg(latency_ms)) AS avg_latency_ms,
          percentile_approx(latency_ms, 0.95) AS p95_latency_ms,
          max(latency_ms) AS max_latency_ms
   FROM ${catalog}.monitoring.agent_audit_log
   WHERE tool_name = 'response'
   GROUP BY date_trunc('HOUR', event_timestamp);

-- Widget 6 · Counters + table: RAG retrieval success and unsupported-answer rate.
-- rag:   per eval run. Retrieval success = expected section retrieved (positive cases).
--        Unsupported = answers "Not found in approved documents."
-- agent: per day. Retrieval success = search_policy calls that returned passages.
--        Unsupported = refused requests + requests where a requested item was not found.
CREATE OR REPLACE VIEW ${catalog}.monitoring.v_platform_rag_quality
COMMENT 'Widget: retrieval success rate and unsupported-answer rate (Not found + refusals)'
AS WITH req AS (
       SELECT request_id, min(event_timestamp) AS ts,
              max(CASE WHEN tool_name = 'response' AND status = 'REFUSED' THEN 1 ELSE 0 END) AS refused,
              max(CASE WHEN status = 'NOT_FOUND' THEN 1 ELSE 0 END) AS not_found,
              sum(CASE WHEN tool_name = 'search_policy' THEN 1 ELSE 0 END) AS searches,
              sum(CASE WHEN tool_name = 'search_policy' AND status = 'OK' THEN 1 ELSE 0 END) AS searches_ok
       FROM ${catalog}.monitoring.agent_audit_log
       WHERE tool_name <> 'record_human_review'
       GROUP BY request_id
   )
   SELECT 'rag' AS source, run_id AS bucket, min(evaluated_at) AS bucket_start,
          count(*) AS questions,
          round(avg(CASE WHEN case_type = 'positive' THEN CAST(retrieval_hit AS INT) END), 4) AS retrieval_success_rate,
          sum(CASE WHEN generated_answer = 'Not found in approved documents.' THEN 1 ELSE 0 END) AS not_found_answers,
          0 AS refused_requests,
          round(sum(CASE WHEN generated_answer = 'Not found in approved documents.' THEN 1 ELSE 0 END)
                / count(*), 4) AS unsupported_answer_rate
   FROM ${catalog}.monitoring.rag_eval_results
   GROUP BY run_id
   UNION ALL
   SELECT 'agent', CAST(to_date(ts) AS STRING), CAST(to_date(ts) AS TIMESTAMP),
          count(*),
          round(sum(searches_ok) / nullif(sum(searches), 0), 4),
          sum(not_found), sum(refused),
          round(sum(CASE WHEN refused = 1 OR not_found = 1 THEN 1 ELSE 0 END) / count(*), 4)
   FROM req
   GROUP BY to_date(ts);

-- Widget 7 · Bar per run: evaluation pass rate (agent eval, and the RAG eval for comparison)
CREATE OR REPLACE VIEW ${catalog}.monitoring.v_platform_eval_pass_rate
COMMENT 'Widget: agent and RAG evaluation pass rate and average latency per run'
AS SELECT 'agent' AS eval_set, run_id, min(evaluated_at) AS evaluated_at, count(*) AS cases,
          sum(CASE WHEN pass_fail = 'PASS' THEN 1 ELSE 0 END) AS passed,
          round(sum(CASE WHEN pass_fail = 'PASS' THEN 1 ELSE 0 END) / count(*), 4) AS pass_rate,
          round(avg(latency_ms)) AS avg_latency_ms
   FROM ${catalog}.monitoring.agent_eval_results GROUP BY run_id
   UNION ALL
   SELECT 'rag', run_id, min(evaluated_at), count(*),
          sum(CASE WHEN pass_fail = 'PASS' THEN 1 ELSE 0 END),
          round(sum(CASE WHEN pass_fail = 'PASS' THEN 1 ELSE 0 END) / count(*), 4),
          round(avg(latency_ms))
   FROM ${catalog}.monitoring.rag_eval_results GROUP BY run_id;

-- Widget 8 · Stacked bar: pipeline step status per day and notebook
CREATE OR REPLACE VIEW ${catalog}.monitoring.v_platform_pipeline_status
COMMENT 'Widget: pipeline steps per day, notebook and status (SUCCESS / FAILED / FALLBACK / SKIPPED)'
AS SELECT to_date(started_at) AS run_date,
          regexp_extract(run_id, '^([0-9]{2}_[a-z_]+)', 1) AS notebook,
          status,
          count(*) AS steps,
          round(avg(unix_timestamp(ended_at) - unix_timestamp(started_at)), 1) AS avg_duration_s,
          max(ended_at) AS last_ended_at
   FROM ${catalog}.monitoring.pipeline_runs
   GROUP BY to_date(started_at), regexp_extract(run_id, '^([0-9]{2}_[a-z_]+)', 1), status;

-- Widget 9 · Table: pipeline failures and fallbacks (newest first in the widget)
CREATE OR REPLACE VIEW ${catalog}.monitoring.v_platform_pipeline_failures
COMMENT 'Widget: failed, fallback and skipped pipeline steps with the error text'
AS SELECT run_id, step, status, started_at, ended_at, error
   FROM ${catalog}.monitoring.pipeline_runs
   WHERE status IN ('FAILED', 'FALLBACK', 'SKIPPED');
