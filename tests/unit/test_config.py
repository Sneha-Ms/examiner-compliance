"""config/environment.yml loads and derives the demo dates (ADR-012)."""

from datetime import date

from examiner.config import load_config, period_bounds


def test_period_bounds():
    assert period_bounds("2026-11") == (date(2026, 11, 1), date(2026, 11, 30))
    assert period_bounds("2026-02") == (date(2026, 2, 1), date(2026, 2, 28))


def test_load_config_defaults():
    cfg = load_config()
    assert cfg["catalog"] == "examiner_compliance"
    assert cfg["as_of"] == date(2026, 12, 2)
    assert cfg["period_start"] == date(2026, 11, 1)
    assert cfg["landing_path"] == "/Volumes/examiner_compliance/reference/landing"
    assert len(cfg["schemas"]) == 9
    assert cfg["models"]["chat"] == "databricks-meta-llama-3-3-70b-instruct"


def test_overrides_and_blank_overrides():
    cfg = load_config(overrides={"catalog": "workspace", "period": ""})
    assert cfg["catalog"] == "workspace"
    assert cfg["landing_path"] == "/Volumes/workspace/reference/landing"
    assert cfg["period"] == "2026-11"  # blank value keeps the file value
