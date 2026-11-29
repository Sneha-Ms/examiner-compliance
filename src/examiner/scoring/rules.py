"""Transparent rule score (controls_spec.md §4). Pure Python, unit-tested locally.

    rule_score  = 100 × Σ(weight × normalized factor)
    final_score = 0.6 × rule_score + 0.4 × 100 × p_confirm
    band        from the final score; CRITICAL severity -> at least High
    top_risk_factors = the 3 largest weighted contributions (points out of 100)
"""

from __future__ import annotations

import math
import os

from ..config import REPO_ROOT

DEFAULT_SCORING_PATH = os.path.join(REPO_ROOT, "config", "scoring.yml")
TRANSFORMS = ("ratio", "log10_ratio", "one_minus", "identity")


def load_scoring_config(path: str | None = None) -> dict:
    import yaml

    with open(path or DEFAULT_SCORING_PATH, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    validate_scoring_config(cfg)
    return cfg


def validate_scoring_config(cfg: dict) -> None:
    total = sum(f["weight"] for f in cfg["factors"])
    if abs(total - 1.0) > 1e-9:
        raise ValueError(f"Factor weights must add up to 1.0 (got {total})")
    for f in cfg["factors"]:
        if f["transform"] not in TRANSFORMS:
            raise ValueError(f"{f['name']}: unknown transform {f['transform']}")
    if abs(cfg["hybrid"]["rule_weight"] + cfg["hybrid"]["model_weight"] - 1.0) > 1e-9:
        raise ValueError("hybrid weights must add up to 1.0")


def normalize(value, factor: dict) -> float:
    """One feature value -> 0..1, with the factor's transform and cap."""
    x = float(value or 0)
    t = factor["transform"]
    if t == "ratio":
        x = x / factor["divisor"]
    elif t == "log10_ratio":
        x = math.log10(max(x, 0) + 1) / factor["divisor"]
    elif t == "one_minus":
        x = 1 - x
    # identity: unchanged
    return min(max(x, 0.0), factor.get("cap", 1.0))


def contributions(features: dict, cfg: dict) -> dict[str, float]:
    """Points per factor (weight × normalized value × 100). They add up to the rule score."""
    return {f["name"]: 100 * f["weight"] * normalize(features[f["feature"]], f) for f in cfg["factors"]}


def rule_score(features: dict, cfg: dict) -> float:
    return sum(contributions(features, cfg).values())


def final_score(rule: float, p_confirm: float, cfg: dict) -> float:
    h = cfg["hybrid"]
    return h["rule_weight"] * rule + h["model_weight"] * 100 * float(p_confirm)


def band_for(score: float, severity: str, cfg: dict) -> tuple[str, str]:
    """(band, priority). Bands from the score, then the severity floor (CRITICAL -> >= High)."""
    bands = cfg["bands"]  # highest first
    index = next(i for i, b in enumerate(bands) if score >= b["min"])
    floor_band = cfg.get("severity_floor", {}).get(severity)
    if floor_band:
        floor_index = next(i for i, b in enumerate(bands) if b["band"] == floor_band)
        index = min(index, floor_index)  # a lower index = a higher band
    return bands[index]["band"], bands[index]["priority"]


def top_risk_factors(contrib: dict[str, float], n: int = 3) -> list[str]:
    """The n largest contributions, e.g. ['severity: 20.0', ...]. Ties keep config order."""
    order = list(contrib)
    ranked = sorted(contrib.items(), key=lambda kv: (-round(kv[1], 6), order.index(kv[0])))
    return [f"{name}: {points:.1f}" for name, points in ranked[:n] if points > 0]


def score_exception(features: dict, p_confirm: float, severity: str, cfg: dict) -> dict:
    """All score fields for one exception. Advisory only: human_review_required is always TRUE."""
    contrib = contributions(features, cfg)
    rule = sum(contrib.values())
    final = round(final_score(rule, p_confirm, cfg), 2)  # the band uses the stored value
    band, priority = band_for(final, severity, cfg)
    return {
        "rule_score": round(rule, 2),
        "ml_probability": round(float(p_confirm), 4),
        "risk_score": final,
        "risk_band": band,
        "recommended_priority": priority,
        "top_risk_factors": top_risk_factors(contrib, cfg.get("top_risk_factors", 3)),
        "human_review_required": True,
    }
