"""Input validators (regex IDs, domain, business unit) and the scope parser."""

from datetime import date

import pytest

from examiner.agent import guardrails as g
from examiner.agent.evaluation import REQUIRED_SCENARIO
from examiner.agent.orchestrator import parse_scope


@pytest.mark.parametrize("kind, value", [
    ("exception_id", "EXC-10025"), ("control_id", "CTL-ACC-001"), ("issue_id", "ISS-301"), ("period", "2026-11"),
])
def test_valid_ids(kind, value):
    assert g.validate_id(kind, value) == value


@pytest.mark.parametrize("kind, value", [
    ("exception_id", "EXC-1002"), ("exception_id", "exc-10025"), ("exception_id", "EXC-10025 "),
    ("exception_id", "EXC-10025' OR '1'='1"), ("exception_id", "EXC-10025;DROP TABLE x"),
    ("exception_id", "EXC-10025--"), ("control_id", "CTL-AC-001"), ("control_id", "CTL-ACC-0011"),
    ("issue_id", "ISS-3010"), ("period", "2026-13"), ("period", "2026-1"), ("period", "202611"),
    ("exception_id", 10025), ("period", None),
])
def test_invalid_ids(kind, value):
    with pytest.raises(g.InvalidInput):
        g.validate_id(kind, value)


def test_sql_in_id_field_has_a_clear_reason():
    with pytest.raises(g.InvalidInput, match="SQL"):
        g.validate_id("exception_id", "EXC-10025; SELECT 1")
    with pytest.raises(g.InvalidInput, match="SQL"):
        g.validate_id("issue_id", "ISS-301--")


def test_domain_and_business_unit():
    for d in ("AML", "ACCESS", "REPORTING", "PRIVACY"):
        assert g.validate_domain(d) == d
    for bad in ("access", "KYC", "", None):
        with pytest.raises(g.InvalidInput):
            g.validate_domain(bad)
    assert g.validate_business_unit(None, ["Wealth"]) is None
    with pytest.raises(g.InvalidInput):
        g.validate_business_unit("Moon Ops", ["Wealth"])


def test_scope_of_the_required_scenario(agent_cfg):
    scope = parse_scope(REQUIRED_SCENARIO, date(2026, 12, 2), agent_cfg, "2026-11")
    assert scope["domain"] == "ACCESS" and scope["domain_phrase"] == "access-control domain"
    assert scope["period"] == "2026-11" and scope["period_source"].startswith("previous month")
    assert scope["exception_ids"] == ["EXC-10025"]
    assert scope["business_unit"] is None          # "compliance exceptions" is not a BU


@pytest.mark.parametrize("prompt, expected", [
    ("Review the AML domain for 2026-10", ("AML", "2026-10")),
    ("Review the access domain for this month", ("ACCESS", "2026-12")),
    ("Review the regulatory reporting domain", ("REPORTING", "2026-11")),   # default period
    ("Summarize the evidence for exception EXC-99999.", (None, "2026-11")),
])
def test_scope_domain_and_period(agent_cfg, prompt, expected):
    scope = parse_scope(prompt, date(2026, 12, 2), agent_cfg, "2026-11")
    assert (scope["domain"], scope["period"]) == expected


def test_previous_month_across_a_year_boundary(agent_cfg):
    scope = parse_scope("access domain, previous month", date(2027, 1, 5), agent_cfg, "2026-11")
    assert scope["period"] == "2026-12"


def test_scope_ids_and_business_unit(agent_cfg):
    scope = parse_scope("Check ISS-301, CTL-ACC-002, EXC-10025 and EXC-10031 in the Wealth business unit",
                        date(2026, 12, 2), agent_cfg, "2026-11")
    assert scope["issue_ids"] == ["ISS-301"] and scope["control_ids"] == ["CTL-ACC-002"]
    assert scope["exception_ids"] == ["EXC-10025", "EXC-10031"]
    assert scope["business_unit"] == "Wealth"


def test_invalid_explicit_period_is_rejected(agent_cfg):
    with pytest.raises(g.InvalidInput):
        parse_scope("access domain for 2026-13", date(2026, 12, 2), agent_cfg, "2026-11")
