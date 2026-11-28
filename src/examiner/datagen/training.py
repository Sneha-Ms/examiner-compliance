"""ml.exception_training_set: ~400 historical exceptions with a reviewer outcome.

ADR-015: generated directly (we do not replay the controls over history).
Each row has the nine risk factors of controls_spec.md §4 and a label
review_outcome = CONFIRMED (a real issue) or DISMISSED (false positive).

The label comes from a hidden formula + noise. Repeats, evidence gaps and overdue
remediation push towards CONFIRMED, so the model has a real pattern to learn.
The weights differ from the rule score on purpose: the model adds information.
"""

from __future__ import annotations

import math
from datetime import date

from .common import make_rng, money, random_date

TRAINING_DDL = (
    "training_record_id STRING, control_id STRING, control_domain STRING, severity STRING, "
    "severity_num INT, impact_amount_cad DECIMAL(18,2), control_criticality_num INT, "
    "repeat_count_12m INT, age_days INT, bu_open_exceptions INT, "
    "evidence_completeness DOUBLE, days_overdue INT, detection_confidence DOUBLE, "
    "review_outcome STRING, reviewed_by STRING, review_date DATE"
)
SEVERITY_NUM = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}

# control_id: (domain, catalogue severity, typical impact range in CAD, weight in the sample)
CONTROLS = {
    "CTL-TXN-001": ("AML", "HIGH", (10000, 250000), 22),
    "CTL-TXN-002": ("AML", "HIGH", (9000, 150000), 18),
    "CTL-TXN-003": ("AML", "MEDIUM", (5000, 80000), 12),
    "CTL-ACC-001": ("ACCESS", "CRITICAL", (0, 50000), 20),
    "CTL-ACC-002": ("ACCESS", "HIGH", (0, 50000), 12),
    "CTL-REG-001": ("REPORTING", "CRITICAL", (10000, 1500000), 16),
}
REVIEWERS = ["mgr_compliance_01", "mgr_compliance_02", "mgr_iam_01", "analyst_aml_03"]


def generate_training_set(seed: int, n_rows: int = 400) -> list[dict]:
    rng = make_rng(seed, "training")
    ids, weights = list(CONTROLS), [c[3] for c in CONTROLS.values()]
    rows = []
    for i in range(1, n_rows + 1):
        control_id = rng.choices(ids, weights=weights)[0]
        domain, ctl_sev, (lo, hi), _ = CONTROLS[control_id]
        # Exception severity is usually the control severity, sometimes one level lower.
        sev_num = max(1, SEVERITY_NUM[ctl_sev] - (1 if rng.random() < 0.25 else 0))
        severity = [k for k, v in SEVERITY_NUM.items() if v == sev_num][0]
        impact = 0.0 if (domain == "ACCESS" and rng.random() < 0.5) else rng.uniform(lo, hi)
        repeat = rng.choices([0, 1, 2, 3, 4], weights=[50, 25, 12, 8, 5])[0]
        age = rng.randint(0, 90)
        bu_open = rng.randint(0, 25)
        completeness = rng.choice([0.33, 0.5, 0.67, 1.0, 1.0])
        overdue = 0 if rng.random() < 0.7 else rng.randint(1, 60)
        confidence = round(rng.uniform(0.7, 0.9), 2) if control_id == "CTL-TXN-002" else 1.0

        # Hidden "true" pattern used only to create the label.
        logit = (-4.8
                 + 2.0 * sev_num / 4
                 + 1.0 * min(math.log10(impact + 1) / 6, 1)
                 + 1.8 * min(repeat / 3, 1)
                 + 1.6 * (1 - completeness)
                 + 1.3 * min(overdue / 30, 1)
                 + 1.5 * confidence
                 + rng.gauss(0, 0.7))
        confirmed = rng.random() < 1 / (1 + math.exp(-logit))

        rows.append({
            "training_record_id": f"HEX-{i:05d}",
            "control_id": control_id,
            "control_domain": domain,
            "severity": severity,
            "severity_num": sev_num,
            "impact_amount_cad": money(impact),
            "control_criticality_num": SEVERITY_NUM[ctl_sev],
            "repeat_count_12m": repeat,
            "age_days": age,
            "bu_open_exceptions": bu_open,
            "evidence_completeness": completeness,
            "days_overdue": overdue,
            "detection_confidence": confidence,
            "review_outcome": "CONFIRMED" if confirmed else "DISMISSED",
            "reviewed_by": rng.choice(REVIEWERS),
            "review_date": random_date(rng, date(2025, 12, 1), date(2026, 8, 31)),
        })
    return rows
