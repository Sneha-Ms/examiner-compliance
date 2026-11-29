"""Exception risk scoring (ADR-007).

- rules.py   transparent rule score, bands, CRITICAL floor, top risk factors (pure Python)
- model.py   scikit-learn model: training data, pipeline, metrics (no Spark)

The score ranks work for human reviewers. It never closes or decides anything:
nothing in this package writes a status.
"""

FEATURE_COLUMNS = [
    "severity_num", "impact_amount_cad", "control_criticality_num", "repeat_count_12m",
    "age_days", "bu_open_exceptions", "evidence_completeness", "days_overdue",
    "detection_confidence",
]
