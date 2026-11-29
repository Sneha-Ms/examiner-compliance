"""config/control_rules.yml and SQL template rendering (src/examiner/controls/rules.py)."""

import copy

import pytest

from examiner.controls import rules
from examiner.controls.rules import ALLOWED_PARAMS, load_rules, render, sql_params

PARAMS = sql_params("examiner_compliance", "2026-11", "2026-12-02")


@pytest.fixture(scope="module")
def control_rules():
    return load_rules()


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def test_sql_params_for_november():
    assert PARAMS == {"catalog": "examiner_compliance", "period_start": "2026-11-01",
                      "period_end": "2026-11-30", "as_of_date": "2026-12-02"}


def test_render_replaces_the_four_parameters():
    sql = "SELECT * FROM {catalog}.silver.t WHERE d BETWEEN '{period_start}' AND '{period_end}' AND x < '{as_of_date}'"
    assert render(sql, PARAMS) == ("SELECT * FROM examiner_compliance.silver.t WHERE d BETWEEN "
                                   "'2026-11-01' AND '2026-11-30' AND x < '2026-12-02'")


@pytest.mark.parametrize("template", [
    "SELECT * FROM t WHERE amount > {threshold_amount}",   # not in the whitelist
    "SELECT * FROM {catalog}.t WHERE user = '{user_input}'",
    "SELECT * FROM {__class__}",
])
def test_render_rejects_unknown_parameters(template):
    with pytest.raises(ValueError, match="Unknown template parameter"):
        render(template, PARAMS)


@pytest.mark.parametrize("template", ["SELECT {0}", "SELECT { catalog }", "SELECT {catalog!r}", "SELECT map('a', {"])
def test_render_rejects_braces_that_are_not_valid_placeholders(template):
    with pytest.raises(ValueError):
        render(template, PARAMS)


@pytest.mark.parametrize("bad", [
    {"catalog": "examiner; DROP TABLE x"},
    {"catalog": "a.b"},
    {"period_start": "2026-11-01' OR '1'='1"},
    {"as_of_date": "2026-13-45"},
])
def test_render_rejects_unsafe_values(bad):
    with pytest.raises(ValueError):
        render("SELECT 1 FROM {catalog}.t", {**PARAMS, **bad})


def test_only_four_parameters_are_allowed():
    assert ALLOWED_PARAMS == ("catalog", "period_start", "period_end", "as_of_date")


# ---------------------------------------------------------------------------
# The rule file
# ---------------------------------------------------------------------------
def test_rule_file_has_the_seven_catalogue_controls(control_rules):
    assert set(control_rules["controls"]) == {
        "CTL-TXN-001", "CTL-TXN-002", "CTL-TXN-003", "CTL-ACC-001", "CTL-ACC-002",
        "CTL-REG-001", "CTL-PRV-001"}


def test_sub_rules_match_controls_spec(control_rules):
    subtypes = {cid: [s["subtype"] for s in sorted(c["sub_rules"], key=lambda s: s["priority"])]
                for cid, c in control_rules["controls"].items()}
    assert subtypes["CTL-TXN-002"] == ["STRUCTURING", "HIGH_RISK_GEOGRAPHY"]
    assert subtypes["CTL-ACC-001"] == ["TERMINATED_WITH_ACCESS", "PRIVILEGED_REVIEW_OVERDUE",
                                       "STANDARD_REVIEW_OVERDUE", "UNAUTHORIZED_ROLE"]
    assert subtypes["CTL-REG-001"] == ["MISSING_REPORT", "LATE_SUBMISSION",
                                       "UNAPPROVED_SUBMISSION", "UNRECONCILED_AMOUNT"]
    conf = {s["subtype"]: s["detection_confidence"] for s in control_rules["controls"]["CTL-TXN-002"]["sub_rules"]}
    assert conf == {"STRUCTURING": 0.8, "HIGH_RISK_GEOGRAPHY": 0.9}


def test_every_template_renders_with_the_whitelist(control_rules):
    for ctl in control_rules["controls"].values():
        render(rules.population_query(ctl), PARAMS)
        render(rules.hits_query(ctl), PARAMS)
        for sub in ctl["sub_rules"]:
            render(rules.exception_query(ctl, sub), PARAMS)
        for item in ctl["evidence_items"]:
            if item["type"] == "RELATED_RECORD":
                render(item["sql"], PARAMS)


def test_hits_query_is_one_union_all_of_the_sub_rules(control_rules):
    ctl = control_rules["controls"]["CTL-ACC-001"]
    sql = render(rules.hits_query(ctl), PARAMS)
    assert sql.count("UNION ALL") == len(ctl["sub_rules"]) - 1
    assert sql.startswith("WITH population AS (")
    for n, sub in enumerate(ctl["sub_rules"], start=1):
        assert f"SELECT '{sub['subtype']}' AS subtype" in sql and f"FROM hits_{n}" in sql


def test_sub_rule_can_override_the_source_table(control_rules):
    ctl = control_rules["controls"]["CTL-REG-001"]
    missing = next(s for s in ctl["sub_rules"] if s["subtype"] == "MISSING_REPORT")
    assert rules.sub_rule_setting(ctl, missing, "source_table") == "reference.report_calendar"
    late = next(s for s in ctl["sub_rules"] if s["subtype"] == "LATE_SUBMISSION")
    assert rules.sub_rule_setting(ctl, late, "source_table") == "silver.silver_regulatory_reporting"


def test_iss_301_links_only_to_terminated_with_access(control_rules):
    links = [(cid, link["subtype"]) for cid, c in control_rules["controls"].items()
             for link in c["issue_links"] if link["issue_id"] == "ISS-301"]
    assert links == [("CTL-ACC-001", "TERMINATED_WITH_ACCESS")]


def test_acc_001_expects_access_hr_and_attestation(control_rules):
    items = [(i["name"], i["type"]) for i in control_rules["controls"]["CTL-ACC-001"]["evidence_items"]]
    assert items == [("ACCESS_RECORD", "SOURCE_RECORD"), ("HR_RECORD", "RELATED_RECORD"),
                     ("MANAGER_ATTESTATION", "RELATED_RECORD")]


@pytest.mark.parametrize("breakage", [
    lambda c: c["controls"]["CTL-TXN-001"].pop("population_sql"),
    lambda c: c["controls"]["CTL-ACC-001"]["sub_rules"][1].update(priority=1),          # duplicate priority
    lambda c: c["controls"]["CTL-ACC-001"]["sub_rules"][0].update(subtype="x'; DROP"),  # unsafe literal
    lambda c: c["controls"]["CTL-TXN-002"]["sub_rules"][0].update(detection_confidence=1.5),
    lambda c: c["controls"]["CTL-ACC-001"]["issue_links"].append({"subtype": "NOPE", "issue_id": "ISS-1"}),
])
def test_validate_rules_rejects_broken_files(control_rules, breakage):
    broken = copy.deepcopy(control_rules)
    breakage(broken)
    with pytest.raises(ValueError):
        rules.validate_rules(broken)
