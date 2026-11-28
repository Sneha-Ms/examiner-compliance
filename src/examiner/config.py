"""Load config/environment.yml and add derived values (period dates, paths).

Every notebook calls load_config(). Job parameters (widgets) can override
catalog, as_of_date and period. Empty overrides are ignored.
"""

from __future__ import annotations

import calendar
import os
from datetime import date

# The repo root is two folders above this file: <repo>/src/examiner/config.py
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_CONFIG_PATH = os.path.join(REPO_ROOT, "config", "environment.yml")


def period_bounds(period: str) -> tuple[date, date]:
    """'2026-11' -> (date(2026, 11, 1), date(2026, 11, 30))."""
    year, month = (int(p) for p in period.split("-"))
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def load_config(path: str | None = None, overrides: dict | None = None) -> dict:
    """Read the YAML file, apply overrides, then compute derived values."""
    try:
        import yaml  # PyYAML is in the Databricks serverless environment
    except ImportError as exc:  # pragma: no cover
        raise ImportError("PyYAML is missing. Run: %pip install pyyaml") from exc

    with open(path or DEFAULT_CONFIG_PATH, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    # Apply job parameters / widget values. Blank values keep the file value.
    for key, value in (overrides or {}).items():
        if value not in (None, ""):
            cfg[key] = value

    # Paths contain {catalog}; fill it in.
    for key in ("landing_path", "checkpoint_path", "policies_path"):
        cfg[key] = cfg[key].format(catalog=cfg["catalog"])

    # Derived dates (as Python date objects, easy to pass to Spark or SQL).
    cfg["as_of"] = date.fromisoformat(cfg["as_of_date"])
    cfg["period_start"], cfg["period_end"] = period_bounds(cfg["period"])
    cfg["data_start"] = date.fromisoformat(cfg["data_start_date"])
    cfg["data_end"] = date.fromisoformat(cfg["data_end_date"])
    return cfg


def table(cfg: dict, schema: str, name: str) -> str:
    """Full table name, e.g. table(cfg, 'bronze', 'bronze_transaction')."""
    return f"{cfg['catalog']}.{schema}.{name}"
