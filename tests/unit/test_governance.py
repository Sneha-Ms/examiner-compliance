"""Governance SQL (notebooks/sql/governance.sql) and its runner (examiner.governance)."""

import re

import pytest

from examiner import checks
from examiner import governance as gov
from examiner.config import load_config

PARAMS = {"catalog": "examiner_compliance", "owner": "owner@example.com",
          "pipeline_identity": "pipeline@example.com", "pii_reader_group": "pii_readers",
          "mask_text": "***MASKED***", "retention_days": "2555"}


@pytest.fixture(scope="module")
def statements():
    return gov.load_sql_file(gov.GOVERNANCE_SQL_PATH, PARAMS)


def by_section(statements, section):
    return [s for sec, s in statements if sec == section]


# --- renderer and splitter ------------------------------------------------------
def test_render_fills_placeholders():
    assert gov.render_sql("SELECT * FROM ${catalog}.gold.t", PARAMS) == "SELECT * FROM examiner_compliance.gold.t"


@pytest.mark.parametrize("bad", ["x'; DROP TABLE t; --", "a b", "a`b", "a;b", ""])
def test_render_rejects_unsafe_values(bad):
    with pytest.raises(ValueError):
        gov.render_sql("x = '${owner}'", {**PARAMS, "owner": bad})


def test_render_rejects_unknown_placeholder():
    with pytest.raises(ValueError, match="Unknown"):
        gov.render_sql("${nope}", PARAMS)


def test_split_sections_and_multiline_statements():
    text = """-- header
-- @section one
SELECT 1;
-- a comment
CREATE VIEW v
AS SELECT 2;
-- @section two
SELECT 3;
"""
    assert gov.split_statements(text) == [("one", "SELECT 1"), ("one", "CREATE VIEW v\nAS SELECT 2"),
                                          ("two", "SELECT 3")]


def test_sql_params_default_to_current_user():
    cfg = load_config()
    params = gov.sql_params(cfg, gov.load_governance_config(), "me@example.com")
    assert params["owner"] == params["pipeline_identity"] == "me@example.com"
    assert params["catalog"] == cfg["catalog"]


class FakeSpark:
    def __init__(self, fail_on=()):
        self.fail_on, self.ran = fail_on, []

    def sql(self, sql):
        if any(f in sql for f in self.fail_on):
            raise RuntimeError("PRINCIPAL_DOES_NOT_EXIST: group not found")
        self.ran.append(sql)


def test_run_statements_designed_section_continues():
    stmts = [("grants", "GRANT SELECT ON x TO `g`"), ("tags", "ALTER TABLE x SET TAGS ('a' = 'b')")]
    res = gov.run_statements(FakeSpark(fail_on=("GRANT",)), stmts, designed_sections=("grants",))
    assert [r["status"] for r in res] == ["DESIGNED", "OK"]
    assert "PRINCIPAL_DOES_NOT_EXIST" in res[0]["error"]


def test_run_statements_other_errors_stop():
    with pytest.raises(RuntimeError, match=r"\[tags\]"):
        gov.run_statements(FakeSpark(fail_on=("TAGS",)), [("tags", "ALTER TABLE x SET TAGS ('a' = 'b')")],
                           designed_sections=("grants",))


def test_run_statements_skip_section():
    spark = FakeSpark()
    res = gov.run_statements(spark, [("grants", "GRANT SELECT ON x TO `g`")], skip_sections=("grants",))
    assert res[0]["status"] == "DESIGNED" and spark.ran == []


def test_ensure_groups_with_fake_client():
    class G:
        def __init__(self, n): self.display_name = n

    class Groups:
        def __init__(self): self.created = []
        def list(self, attributes=None): return [G("data_engineer")]
        def create(self, display_name):
            if display_name == "pii_readers":
                raise PermissionError("not allowed")
            self.created.append(display_name)

    class Client:
        groups = Groups()

    out = gov.ensure_groups(["data_engineer", "compliance_analyst", "pii_readers"], client=Client())
    assert out["data_engineer"] == "EXISTS" and out["compliance_analyst"] == "CREATED"
    assert out["pii_readers"].startswith("FAILED")


def test_mask_preview_sql_rejects_unsafe_reader():
    with pytest.raises(ValueError):
        gov.mask_preview_sql("c", "silver.silver_customer_account", "customer_name", "x' OR 1=1", False)
    sql = gov.mask_preview_sql("c", "silver.silver_customer_account", "customer_name", "a@b.com", False)
    assert "c.reference.pii_mask_preview(customer_name, 'a@b.com', FALSE)" in sql


# --- governance.sql content --------------------------------------------------------
def test_sections_in_order(statements):
    order = list(dict.fromkeys(sec for sec, _ in statements))
    assert order == ["comments", "owners", "tags", "retention", "agent_views", "masks", "grants"]


def test_every_gold_and_silver_table_has_comment_owner_and_tags(statements):
    tables = [f"silver.silver_{d}" for d in ("customer_account", "transaction", "employee_access",
                                              "regulatory_reporting", "control_catalogue", "compliance_issues")]
    tables += [f"gold.{t}" for t in ("gold_control_test_results", "gold_compliance_exceptions",
                                      "gold_compliance_evidence", "gold_compliance_dashboard", "gold_examiner_summary")]
    for t in tables:
        full = f"examiner_compliance.{t}"
        assert any(s.startswith(f"COMMENT ON TABLE {full} IS") for s in by_section(statements, "comments")), t
        assert any(s.startswith(f"ALTER TABLE {full} ALTER COLUMN") for s in by_section(statements, "comments")), t
        assert f"ALTER TABLE {full} SET OWNER TO `owner@example.com`" in by_section(statements, "owners"), t
        assert any(s.startswith(f"ALTER TABLE {full} SET TAGS") and "'sensitivity'" in s and "'domain'" in s
                   for s in by_section(statements, "tags")), t


def test_pii_columns_tagged_and_masked(statements):
    tags = " ".join(by_section(statements, "tags"))
    masks = by_section(statements, "masks")
    for table_name, column in checks.EXPECTED_MASKS:
        assert f"silver.{table_name} ALTER COLUMN {column} SET TAGS ('pii' = 'true'" in tags
        assert any(f"silver.{table_name} ALTER COLUMN {column} SET MASK" in s for s in masks)
    assert "serving.policy_chunks SET TAGS ('classification' = 'RESTRICTED'" in tags


def test_mask_function_and_preview_use_the_same_rule(statements):
    masks = by_section(statements, "masks")
    body = lambda name: next(s for s in masks if f"reference.{name}(" in s).rsplit("RETURN CASE", 1)[1]  # noqa: E731
    real = " ".join(body("mask_pii_string").split())
    preview = " ".join(body("pii_mask_preview").split())
    assert "current_user() = 'pipeline@example.com'" in real and "'***MASKED***'" in real
    assert real.replace("is_account_group_member('pii_readers')", "reader_in_pii_group") \
               .replace("current_user()", "reader") == preview
    # MERGE needs a mask without nested functions: only built-ins in the body.
    assert "reference." not in real


def test_retention_on_evidence_exceptions_and_audit(statements):
    ret = " ".join(by_section(statements, "retention"))
    for t in ("gold.gold_compliance_evidence", "gold.gold_compliance_exceptions", "monitoring.agent_audit_log"):
        assert f"{t} SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval 2555 days', " \
               f"'delta.deletedFileRetentionDuration' = 'interval 2555 days')" in ret


def _grants(statements, group):
    return [s for s in by_section(statements, "grants") if s.endswith(f"`{group}`")]


def test_least_privilege_matrix(statements):
    all_grants = by_section(statements, "grants")
    assert all(re.match(r"^(GRANT|REVOKE) ", s) for s in all_grants)
    for group in ("compliance_analyst", "compliance_manager", "examiner_agent_sp"):
        for s in _grants(statements, group):
            if ".bronze" in s:  # nobody but the data engineer reads Bronze
                assert s.startswith("REVOKE"), s
    agent = [s for s in _grants(statements, "examiner_agent_sp") if s.startswith("GRANT")]
    for s in agent:
        privileges = s[len("GRANT "):s.index(" ON ")]
        assert set(p.strip() for p in privileges.split(",")) <= {"USE CATALOG", "USE SCHEMA", "SELECT"}, s
        assert ".silver" not in s and ".bronze" not in s and ".monitoring" not in s, s
    serving = [s for s in agent if ".serving." in s]
    assert serving and all(".serving.v_agent_" in s or ".serving.policy_chunks" in s for s in serving)
    assert not any("MODIFY" in s for s in _grants(statements, "compliance_analyst"))


def test_non_human_closer_pattern():
    assert not checks.NON_HUMAN_CLOSER.search("mgr_compliance_01")
    assert checks.NON_HUMAN_CLOSER.search("examiner_agent")


def test_quiet_spark_errors_restores_logger_levels():
    import logging
    lg = logging.getLogger(gov.SPARK_CONNECT_LOGGERS[0])
    lg.setLevel(logging.WARNING)
    with pytest.raises(ValueError):
        with gov.quiet_spark_errors():
            assert lg.level == logging.CRITICAL
            raise ValueError("expected failure")      # the error still reaches the caller
    assert lg.level == logging.WARNING
