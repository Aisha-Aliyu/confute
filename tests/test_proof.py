from collections.abc import Callable

import pytest

from confute.proof import Verdict, check_prediction, prove
from confute.sandbox import Run

PREDICTION = "assert 90 == 100"

PASSES = Run(outcome="passed")
AS_PREDICTED = Run(outcome="failed", error="AssertionError: assert 90 == 100")
OTHERWISE = Run(outcome="failed", error="AssertionError: assert 80 == 100")
CANT_RUN = Run(outcome="unable", error="ImportError: cannot import name 'total'")
CRASHES = Run(outcome="crashed")
TOO_SLOW = Run(outcome="timed out")
SKIPS = Run(outcome="skipped")


def results(*runs: Run) -> Callable[[str], Run]:
    """Give one result for each run, and fail if there are more runs than that."""
    left = iter(runs)
    return lambda test: next(left)


@pytest.mark.parametrize(
    ("before", "after", "verdict"),
    [
        (PASSES, AS_PREDICTED, Verdict.PROVEN),
        (CANT_RUN, AS_PREDICTED, Verdict.PROVEN),
        (AS_PREDICTED, AS_PREDICTED, Verdict.ALREADY_BROKEN),
        (OTHERWISE, AS_PREDICTED, Verdict.INCONCLUSIVE),
        (CRASHES, AS_PREDICTED, Verdict.INCONCLUSIVE),
        (PASSES, PASSES, Verdict.REFUTED),
        (PASSES, OTHERWISE, Verdict.INCONCLUSIVE),
        (PASSES, CANT_RUN, Verdict.INCONCLUSIVE),
        (PASSES, CRASHES, Verdict.INCONCLUSIVE),
        (PASSES, TOO_SLOW, Verdict.INCONCLUSIVE),
        (PASSES, SKIPS, Verdict.INCONCLUSIVE),
    ],
)
def test_weighs_both_versions(before: Run, after: Run, verdict: Verdict) -> None:
    proof = prove("", PREDICTION, lambda _: before, lambda _: after)

    assert proof.verdict is verdict


def test_says_whether_the_bug_is_in_new_code() -> None:
    regression = prove("", PREDICTION, lambda _: PASSES, lambda _: AS_PREDICTED)
    new_code = prove("", PREDICTION, lambda _: CANT_RUN, lambda _: AS_PREDICTED)

    assert "old code passes" in regression.reason
    assert "in new code" in new_code.reason


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ([PASSES, PASSES, PASSES], [AS_PREDICTED, AS_PREDICTED, PASSES]),
        ([PASSES, PASSES, AS_PREDICTED], [AS_PREDICTED, AS_PREDICTED, AS_PREDICTED]),
        ([CANT_RUN, PASSES], [AS_PREDICTED, AS_PREDICTED]),
    ],
)
def test_a_test_that_changes_its_mind_proves_nothing(
    before: list[Run], after: list[Run]
) -> None:
    proof = prove("", PREDICTION, results(*before), results(*after))

    assert proof.verdict is Verdict.INCONCLUSIVE
    assert "changes its mind" in proof.reason


@pytest.mark.parametrize("run", [PASSES, OTHERWISE, CRASHES])
def test_a_claim_that_falls_at_once_costs_one_run(run: Run) -> None:
    proof = prove("", PREDICTION, results(), results(run))

    assert proof.verdict is not Verdict.PROVEN
    assert proof.before is None


@pytest.mark.parametrize("tests", [0, 2])
def test_a_proof_is_one_test(tests: int) -> None:
    run = Run(outcome="passed", tests=tests)

    proof = prove("", PREDICTION, results(), results(run))

    assert proof.verdict is Verdict.INCONCLUSIVE
    assert "The file has" in proof.reason


def test_a_prediction_can_be_that_an_import_breaks() -> None:
    gone = CANT_RUN.model_copy(update={"tests": 0})

    proof = prove("", "cannot import name", lambda _: PASSES, lambda _: gone)

    assert proof.verdict is Verdict.PROVEN


@pytest.mark.parametrize("text", ["", " ", "assert", "AssertionError", "Error: "])
def test_refuses_a_prediction_that_fits_any_failure(text: str) -> None:
    with pytest.raises(ValueError, match="Predict the wrong result"):
        check_prediction(text)
    with pytest.raises(ValueError, match="Predict the wrong result"):
        prove("", text, results(), results())


@pytest.mark.parametrize("text", ["assert 90 == 100", "KeyError", "DID NOT RAISE"])
def test_accepts_a_prediction_that_names_the_result(text: str) -> None:
    assert check_prediction(f" {text}\n") == text
