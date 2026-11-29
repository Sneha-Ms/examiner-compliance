-- Compliance Controls Dashboard (REQ-V06): one view per widget (ADR-031).
-- 08_gold_governance runs this file (examiner.governance: ${catalog} filled in, split on ';').
-- In the AI/BI dashboard each widget is "SELECT * FROM <view>", so the logic is in Git, in
-- Unity Catalog (lineage, grants) and testable, not hidden in the dashboard JSON.
-- Main source: gold.gold_compliance_dashboard (business_unit = 'ALL' rows = control totals).

-- @section controls_dashboard

-- Widget 1 · Counters + bar: controls evaluated, passed and failed per period
CREATE OR REPLACE VIEW ${catalog}.gold.v_dash_control_status
COMMENT 'Widget: controls evaluated / passed / failed and exceptions per period'
AS SELECT period,
          sum(controls_evaluated) AS controls_evaluated,
          sum(controls_evaluated) - sum(controls_failed) AS controls_passed,
          sum(controls_failed) AS controls_failed,
          sum(exception_count) AS exceptions
   FROM ${catalog}.gold.gold_compliance_dashboard
   WHERE business_unit = 'ALL'
   GROUP BY period;

-- Widget 2 · Bar (rate) with a threshold line: exception rate vs threshold by control
CREATE OR REPLACE VIEW ${catalog}.gold.v_dash_exception_rate_vs_threshold
COMMENT 'Widget: exception rate vs threshold by control (latest test result)'
AS SELECT r.period, r.control_id, r.control_name, r.control_domain,
          r.population_count, r.exception_count,
          round(r.exception_rate, 4) AS exception_rate,
          CAST(r.threshold AS DOUBLE) AS threshold,
          r.test_status,
          round(r.exception_rate - CAST(r.threshold AS DOUBLE), 4) AS rate_above_threshold
   FROM ${catalog}.gold.gold_control_test_results r
   WHERE r.is_latest;

-- Widget 3 · Table: high-risk exceptions (High / Critical band, or CRITICAL severity)
CREATE OR REPLACE VIEW ${catalog}.gold.v_dash_high_risk_exceptions
COMMENT 'Widget: high-risk exceptions with severity, risk score, band and owner. Advisory: human review required'
AS SELECT e.exception_id, e.period, e.control_id, e.control_domain, e.entity_id, e.business_unit,
          e.severity, s.risk_score, s.risk_band, s.recommended_priority, e.owner, e.status,
          e.linked_issue_id, e.evidence_completeness, s.human_review_required
   FROM ${catalog}.gold.gold_compliance_exceptions e
   JOIN ${catalog}.ml.exception_risk_scores s ON s.exception_id = e.exception_id
   WHERE s.risk_band IN ('Critical', 'High') OR e.severity = 'CRITICAL';

-- Widget 4 · Stacked bar / heatmap: exceptions by business unit and domain
CREATE OR REPLACE VIEW ${catalog}.gold.v_dash_exceptions_by_bu_domain
COMMENT 'Widget: exceptions by business unit and control domain'
AS SELECT period, control_domain, business_unit,
          sum(exception_count) AS exceptions,
          sum(critical_count) AS critical,
          sum(high_count) AS high,
          sum(high_risk_count) AS high_risk
   FROM ${catalog}.gold.gold_compliance_dashboard
   WHERE business_unit <> 'ALL'
   GROUP BY period, control_domain, business_unit;

-- Widget 5 · Bar: repeat exceptions (repeat_count_12m >= 1) by control
CREATE OR REPLACE VIEW ${catalog}.gold.v_dash_repeat_exceptions
COMMENT 'Widget: repeat exceptions (same control and entity flagged in an earlier month)'
AS SELECT period, control_id, control_domain, repeat_exception_count, exception_count
   FROM ${catalog}.gold.gold_compliance_dashboard
   WHERE business_unit = 'ALL' AND repeat_exception_count > 0;

-- Widget 6 · Table: overdue remediation (overdue issues and the exceptions linked to them)
CREATE OR REPLACE VIEW ${catalog}.gold.v_dash_overdue_remediation
COMMENT 'Widget: overdue remediation items (issue is_overdue) with linked exceptions'
AS SELECT i.issue_id, i.control_id, i.issue_title, i.issue_owner, i.business_unit, i.severity,
          i.issue_status, i.validation_status, i.target_remediation_date, i.days_overdue,
          concat_ws(', ', sort_array(collect_set(e.exception_id))) AS linked_exceptions
   FROM ${catalog}.silver.silver_compliance_issues i
   LEFT JOIN ${catalog}.gold.gold_compliance_exceptions e ON e.linked_issue_id = i.issue_id
   WHERE i.is_overdue
   GROUP BY i.issue_id, i.control_id, i.issue_title, i.issue_owner, i.business_unit, i.severity,
            i.issue_status, i.validation_status, i.target_remediation_date, i.days_overdue;

-- Widget 7 · Bar: average evidence completeness and GAP rows by control
CREATE OR REPLACE VIEW ${catalog}.gold.v_dash_evidence_completeness
COMMENT 'Widget: average evidence completeness and evidence GAP rows by control'
AS SELECT d.period, d.control_id, d.exception_count, d.avg_evidence_completeness,
          coalesce(g.gap_rows, 0) AS gap_rows
   FROM ${catalog}.gold.gold_compliance_dashboard d
   LEFT JOIN (SELECT period, control_id, count(*) AS gap_rows
              FROM ${catalog}.gold.gold_compliance_evidence
              WHERE evidence_type = 'GAP' GROUP BY period, control_id) g
          ON g.period = d.period AND g.control_id = d.control_id
   WHERE d.business_unit = 'ALL' AND d.exception_count > 0;

-- Widget 8 · Line / grouped bar: exception trend 2026-10 -> 2026-11 by control
CREATE OR REPLACE VIEW ${catalog}.gold.v_dash_exception_trend
COMMENT 'Widget: exception count per control and month, with the change from the month before'
AS SELECT period, control_id, control_domain, exception_count,
          prev_period_exception_count, trend_delta
   FROM ${catalog}.gold.gold_compliance_dashboard
   WHERE business_unit = 'ALL';
