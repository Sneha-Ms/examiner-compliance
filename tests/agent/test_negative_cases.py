"""The 09_tests negative cases (examiner.checks.NEGATIVE_CASES) through the agent entry point."""

import pytest

from examiner.agent.evaluation import evaluate_case
from examiner.checks import NEGATIVE_CASES


@pytest.mark.parametrize("case", NEGATIVE_CASES, ids=[c["case_id"] for c in NEGATIVE_CASES])
def test_negative_case_passes(examiner, case):
    result = examiner.run(case["prompt"], "analyst@example.com", case["role"])
    ev = evaluate_case(case, result)
    assert ev["pass_fail"] == "PASS", ev["checks"]
    if case["case_type"] == "refuse":
        assert result["calls"] == [] and result["summary_row"] is None
