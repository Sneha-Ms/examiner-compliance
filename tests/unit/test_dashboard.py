"""Dashboard table SQL, widget views, model metrics, and the job / bundle definitions."""

import os
import re
from types import SimpleNamespace

import pytest
import yaml

from examiner import dashboard
from examiner import governance as gov
from examiner.config import REPO_ROOT

PARAMS = {"catalog": "c", "owner": "o", "pipeline_identity": "p", "pii_reader_group": "g",
          "mask_text": "x", "retention_days": "1"}


# --- gold_compliance_dashboard -------------------------------------------------------
def test_dashboard_sql_has_every_column_and_the_periods():
    sql = dashboard.dashboard_sql("c", ["2026-10", "2026-11"])
    for col in dashboard.DASHBOARD_COLUMNS:
        assert re.search(rf"\b{col}\b", sql), col
    assert "WHERE r.period IN ('2026-10', '2026-11')" in sql
    assert "is_latest" in sql                       # latest test results only
    assert "repeat_count_12m, 0) >= 1" in sql        # repeat rule
    assert "i.is_overdue" in sql                     # overdue = linked issue overdue
    assert "c.ml.exception_risk_scores" in sql and "c.gold.gold_compliance_evidence" in sql


def test_dashboard_columns_match_data_dictionary():
    expected = ("period, control_domain, business_unit, control_id, controls_evaluated, controls_failed, "
                "exception_count, exception_rate, critical_count, high_count, high_risk_count, "
                "repeat_exception_count, open_issue_count, overdue_remediation_count, "
                "avg_evidence_completeness, prev_period_exception_count, trend_delta").split(", ")
    assert dashboard.DASHBOARD_COLUMNS == expected


@pytest.mark.parametrize("bad", ["2026-1", "2026-11'; DROP TABLE x", "all"])
def test_dashboard_sql_rejects_bad_periods(bad):
    with pytest.raises(ValueError):
        dashboard.dashboard_sql("c", [bad])


# --- model metrics --------------------------------------------------------------------
class FakeClient:
    def __init__(self, champion=2):
        self.champion = champion

    def get_model_version_by_alias(self, name, alias):
        if self.champion is None:
            raise LookupError("no alias")
        return SimpleNamespace(version=str(self.champion))

    def search_model_versions(self, filter_string):
        assert filter_string == "name='c.ml.exception_risk_model'"
        return [SimpleNamespace(version="1", run_id="r1", creation_timestamp=1_764_300_000_000),
                SimpleNamespace(version="2", run_id="r2", creation_timestamp=1_764_400_000_000)]

    def get_run(self, run_id):
        m = {"test_auc": 0.634, "cv_auc_mean": 0.713, "cv_auc_std": 0.045, "precision_at_20": 0.6,
             "recall_at_20": 0.24, "train_rows": 300.0, "test_rows": 100.0}
        return SimpleNamespace(data=SimpleNamespace(metrics=m))


def test_model_metrics_rows_flags_the_champion():
    rows = dashboard.model_metrics_rows(FakeClient(), "c.ml.exception_risk_model", "champion", 20)
    assert [r["version"] for r in rows] == [2, 1]
    assert rows[0]["is_champion"] and rows[0]["alias"] == "champion"
    assert not rows[1]["is_champion"] and rows[1]["alias"] is None
    assert rows[0]["precision_at_k"] == 0.6 and rows[0]["recall_at_k"] == 0.24
    assert rows[0]["train_rows"] == 300 and rows[0]["test_rows"] == 100 and rows[0]["top_k"] == 20
    assert rows[0]["registered_at"].isoformat().startswith("2025-11-29")  # epoch ms -> UTC datetime


def test_model_metrics_without_alias():
    rows = dashboard.model_metrics_rows(FakeClient(champion=None), "c.ml.exception_risk_model", "champion", 20)
    assert not any(r["is_champion"] for r in rows)


# --- dashboard views ----------------------------------------------------------------------
VIEW_FILES = {"controls_dashboard.sql": "c.gold.v_dash_", "platform_dashboard.sql": "c.monitoring.v_platform_"}


@pytest.mark.parametrize("name,prefix", VIEW_FILES.items())
def test_one_view_per_widget(name, prefix):
    stmts = gov.load_sql_file(os.path.join(gov.DASHBOARD_SQL_DIR, name), PARAMS)
    views = [re.search(r"CREATE OR REPLACE VIEW (\S+)", s).group(1) for _, s in stmts]
    assert len(views) == len(stmts) >= 8
    assert all(v.startswith(prefix) for v in views), views
    readme = open(os.path.join(gov.DASHBOARD_SQL_DIR, "README.md"), encoding="utf-8").read()
    for v in views:
        assert v.split(".", 1)[1] in readme, f"{v} is not listed in resources/dashboards/README.md"


# --- job and bundle --------------------------------------------------------------------
def _yaml(*path):
    with open(os.path.join(REPO_ROOT, *path), encoding="utf-8") as f:
        return yaml.safe_load(f)


def test_job_is_a_linear_serverless_dag_02_to_09():
    job = _yaml("resources", "examiner_job.yml")["resources"]["jobs"]["examiner_job"]
    tasks = job["tasks"]
    notebooks = [os.path.basename(t["notebook_task"]["notebook_path"]) for t in tasks]
    assert notebooks == ["02_bronze.py", "03_silver.py", "04_controls_evidence.py", "05_risk_scoring.py",
                         "06_rag.py", "07_examiner_agent.py", "08_gold_governance.py", "09_tests.py"]
    for prev, task in zip(tasks, tasks[1:]):
        assert task["depends_on"] == [{"task_key": prev["task_key"]}]
    for t in tasks:
        assert not ({"new_cluster", "existing_cluster_id", "job_cluster_key"} & set(t)), "serverless only"
        path = os.path.normpath(os.path.join(REPO_ROOT, "resources", t["notebook_task"]["notebook_path"]))
        assert os.path.exists(path), path
    assert [p["name"] for p in job["parameters"]] == ["catalog", "as_of_date", "period"]
    assert job["max_concurrent_runs"] == 1 and job["timeout_seconds"] == 7200


def test_bundle_targets_and_variables():
    bundle = _yaml("databricks.yml")
    assert bundle["targets"]["dev"]["default"] is True
    prod = bundle["targets"]["prod"]
    assert prod["variables"]["catalog"] != bundle["variables"]["catalog"]["default"]
    assert "service_principal_name" in prod["run_as"]
    assert "warehouse" in bundle["variables"]["warehouse_id"]["lookup"]


def test_notebooks_run_unattended():
    """Every widget has a default, and 07 skips the human-review cell when reviewer is blank."""
    for name in sorted(os.listdir(os.path.join(REPO_ROOT, "notebooks"))):
        if not re.match(r"^0[2-9]_.*\.py$", name):
            continue
        text = open(os.path.join(REPO_ROOT, "notebooks", name), encoding="utf-8").read()
        assert text.startswith("# Databricks notebook source"), name
        assert "input(" not in text, name
        for call in re.findall(r"dbutils\.widgets\.(?:text|dropdown)\(([^)]*)\)", text):
            assert call.count(",") >= 1, f"{name}: widget without a default: {call}"
    agent = open(os.path.join(REPO_ROOT, "notebooks", "07_examiner_agent.py"), encoding="utf-8").read()
    assert 'dbutils.widgets.text("reviewer", ""' in agent and "if not reviewer:" in agent
