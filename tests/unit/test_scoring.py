"""Risk scoring: rule score, bands, CRITICAL floor, top factors (rules.py) and the model (model.py)."""

import copy

import pytest

from examiner.scoring import FEATURE_COLUMNS
from examiner.scoring.rules import (
    band_for, contributions, final_score, load_scoring_config, normalize, rule_score,
    score_exception, top_risk_factors, validate_scoring_config,
)

# EXC-10025 as built by the engine: CRITICAL, repeat 1, 2 of 3 evidence items, ISS-301 32 days overdue.
EXC_10025 = {"severity_num": 4, "impact_amount_cad": 0, "control_criticality_num": 4,
             "repeat_count_12m": 1, "age_days": 3, "bu_open_exceptions": 7,
             "evidence_completeness": 0.6667, "days_overdue": 32, "detection_confidence": 1.0}
ZERO = {"severity_num": 0, "impact_amount_cad": 0, "control_criticality_num": 0, "repeat_count_12m": 0,
        "age_days": 0, "bu_open_exceptions": 0, "evidence_completeness": 1.0, "days_overdue": 0,
        "detection_confidence": 0.0}
MAX = {"severity_num": 4, "impact_amount_cad": 5_000_000, "control_criticality_num": 4,
       "repeat_count_12m": 9, "age_days": 400, "bu_open_exceptions": 50,
       "evidence_completeness": 0.0, "days_overdue": 90, "detection_confidence": 1.0}


@pytest.fixture(scope="module")
def cfg():
    return load_scoring_config()


def test_config_matches_controls_spec(cfg):
    weights = {f["feature"]: f["weight"] for f in cfg["factors"]}
    assert weights == {"severity_num": 0.20, "impact_amount_cad": 0.15, "control_criticality_num": 0.10,
                       "repeat_count_12m": 0.10, "age_days": 0.05, "bu_open_exceptions": 0.05,
                       "evidence_completeness": 0.10, "days_overdue": 0.15, "detection_confidence": 0.10}
    assert sorted(weights) == sorted(FEATURE_COLUMNS)  # same names as ml.exception_training_set
    assert (cfg["hybrid"]["rule_weight"], cfg["hybrid"]["model_weight"]) == (0.6, 0.4)


def test_weights_must_add_up_to_one(cfg):
    broken = copy.deepcopy(cfg)
    broken["factors"][0]["weight"] = 0.5
    with pytest.raises(ValueError):
        validate_scoring_config(broken)


# ---------------------------------------------------------------------------
# Rule score
# ---------------------------------------------------------------------------
def test_rule_score_range(cfg):
    assert rule_score(ZERO, cfg) == pytest.approx(0)
    assert rule_score(MAX, cfg) == pytest.approx(100)


def test_rule_score_for_exc_10025(cfg):
    c = contributions(EXC_10025, cfg)
    assert c["severity"] == pytest.approx(20)               # 0.20 × 4/4
    assert c["financial_impact"] == pytest.approx(0)        # log10(0 + 1) = 0
    assert c["repeat_occurrence"] == pytest.approx(10 / 3)  # 0.10 × 1/3
    assert c["evidence_gap"] == pytest.approx(3.333)        # 0.10 × (1 - 0.6667)
    assert c["overdue_remediation"] == pytest.approx(15)    # 32/30 capped at 1
    assert rule_score(EXC_10025, cfg) == pytest.approx(63.666, abs=0.01)


@pytest.mark.parametrize("feature, value, expected", [
    ("impact_amount_cad", 999_999, 1.0),     # log10(1e6)/6 = 1
    ("impact_amount_cad", 99, 1 / 3),        # log10(100)/6
    ("impact_amount_cad", 10_000_000, 1.0),  # capped
    ("repeat_count_12m", 6, 1.0),            # capped
    ("age_days", 30, 0.5),
    ("evidence_completeness", 0.25, 0.75),   # one_minus
    ("detection_confidence", 0.8, 0.8),      # identity
])
def test_normalization(cfg, feature, value, expected):
    factor = next(f for f in cfg["factors"] if f["feature"] == feature)
    assert normalize(value, factor) == pytest.approx(expected, abs=1e-4)


def test_hybrid_score(cfg):
    assert final_score(50, 0.5, cfg) == pytest.approx(0.6 * 50 + 0.4 * 50)
    assert final_score(100, 1.0, cfg) == pytest.approx(100)


# ---------------------------------------------------------------------------
# Bands and the CRITICAL floor
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("score, band, priority", [
    (100, "Critical", "P1"), (80, "Critical", "P1"), (79.99, "High", "P2"), (60, "High", "P2"),
    (59.99, "Medium", "P3"), (40, "Medium", "P3"), (39.99, "Low", "P4"), (0, "Low", "P4"),
])
def test_bands(cfg, score, band, priority):
    assert band_for(score, "HIGH", cfg) == (band, priority)


@pytest.mark.parametrize("score, expected", [(10, "High"), (45, "High"), (65, "High"), (85, "Critical")])
def test_critical_severity_is_never_below_high(cfg, score, expected):
    assert band_for(score, "CRITICAL", cfg)[0] == expected


def test_floor_applies_only_to_critical(cfg):
    assert band_for(10, "HIGH", cfg)[0] == "Low"
    assert band_for(10, "MEDIUM", cfg)[0] == "Low"


# ---------------------------------------------------------------------------
# Top risk factors and the output record
# ---------------------------------------------------------------------------
def test_top_risk_factors_are_the_three_largest(cfg):
    top = top_risk_factors(contributions(EXC_10025, cfg), 3)
    assert top == ["severity: 20.0", "overdue_remediation: 15.0", "control_criticality: 10.0"]


def test_top_risk_factor_ties_keep_config_order():
    assert top_risk_factors({"a": 5.0, "b": 7.0, "c": 5.0, "d": 1.0}, 3) == ["b: 7.0", "a: 5.0", "c: 5.0"]
    assert top_risk_factors({"a": 2.0, "b": 0.0}, 3) == ["a: 2.0"]  # zero contributions are not factors


def test_score_exception_output(cfg):
    s = score_exception(EXC_10025, 0.7351, "CRITICAL", cfg)
    assert s["rule_score"] == 63.67
    assert s["risk_score"] == pytest.approx(0.6 * 63.666 + 40 * 0.7351, abs=0.01)
    assert (s["risk_band"], s["recommended_priority"]) == ("High", "P2")
    assert s["human_review_required"] is True
    assert len(s["top_risk_factors"]) == 3


# ---------------------------------------------------------------------------
# The ML model (needs scikit-learn and pandas)
# ---------------------------------------------------------------------------
def test_model_trains_on_the_synthetic_training_set(data, cfg):
    pd = pytest.importorskip("pandas")
    pytest.importorskip("sklearn")
    from examiner.scoring import model

    df = pd.DataFrame(data["exception_training_set"])
    trained = model.train(df, cfg["model"], seed=42)
    m = trained["metrics"]
    assert m["test_rows"] == 100 and m["train_rows"] == 300
    assert m["test_auc"] > 0.6 and m["cv_auc_mean"] > 0.6   # better than random
    assert 0 <= m["precision_at_20"] <= 1 and 0 <= m["recall_at_20"] <= 1
    assert {c["feature"] for c in trained["coefficients"]} == set(FEATURE_COLUMNS)
    p = model.predict_confirm_probability(trained["pipeline"], pd.DataFrame([EXC_10025]))
    assert 0 <= p[0] <= 1


def test_precision_recall_at_k():
    from examiner.scoring.model import precision_recall_at_k

    y = [1, 0, 1, 1, 0, 0]
    scores = [0.9, 0.8, 0.7, 0.1, 0.2, 0.3]
    assert precision_recall_at_k(y, scores, 2) == (0.5, pytest.approx(1 / 3))
    assert precision_recall_at_k(y, scores, 3) == (pytest.approx(2 / 3), pytest.approx(2 / 3))
