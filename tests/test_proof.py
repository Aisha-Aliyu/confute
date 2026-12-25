from collections.abc import Callable

import pytest

from confute.proof import Verdict, check_prediction, prove
from confute.sandbox import Run

PREDICTION = "assert 90 == 100"

PASSES = Run(outcome="passed")
AS_PREDICTED = Run(outcome="failed", error="AssertionError: assert 90 == 100")
OTHERWISE = Run(outcome="failed", error="AssertionError: assert 80 == 100")
MISSING = Run(outcome="missing", error="ImportError: cannot import name 'total'")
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
        (MISSING, AS_PREDICTED, Verdict.PROVEN),
        (AS_PREDICTED, AS_PREDICTED, Verdict.ALREADY_BROKEN),
        (OTHERWISE, AS_PREDICTED, Verdict.INCONCLUSIVE),
        (CRASHES, AS_PREDICTED, Verdict.INCONCLUSIVE),
        (PASSES, PASSES, Verdict.REFUTED),
        (PASSES, OTHERWISE, Verdict.INCONCLUSIVE),
        (PASSES, MISSING, Verdict.INCONCLUSIVE),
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
    new_code = prove("", PREDICTION, lambda _: MISSING, lambda _: AS_PREDICTED)

    assert "old code passes" in regression.reason
    assert "no such thing yet" in new_code.reason


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ([PASSES, PASSES, PASSES], [AS_PREDICTED, AS_PREDICTED, PASSES]),
        ([PASSES, PASSES, AS_PREDICTED], [AS_PREDICTED, AS_PREDICTED, AS_PREDICTED]),
        ([MISSING, PASSES], [AS_PREDICTED, AS_PREDICTED]),
        ([MISSING, OTHERWISE], [AS_PREDICTED, AS_PREDICTED]),
        ([PASSES, PASSES], [AS_PREDICTED, OTHERWISE]),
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
    assert "exactly one test" in proof.reason


def test_the_old_code_gets_one_test_as_well() -> None:
    twice = Run(outcome="passed", tests=2)

    proof = prove("", PREDICTION, results(twice), results(AS_PREDICTED))

    assert proof.verdict is Verdict.INCONCLUSIVE


def test_looks_at_the_old_error_every_time() -> None:
    other = Run(outcome="missing", error="ImportError: No module named 'shop'")
    new = [MISSING, MISSING, MISSING]

    proof = prove("", "name 'total'", results(other, other, MISSING), results(*new))

    assert proof.verdict is Verdict.INCONCLUSIVE


def test_a_prediction_can_be_that_an_import_breaks() -> None:
    gone = MISSING.model_copy(update={"tests": 0})

    proof = prove("", "cannot import name", lambda _: PASSES, lambda _: gone)

    assert proof.verdict is Verdict.PROVEN


@pytest.mark.parametrize(
    ("with_import", "verdict"),
    [(PASSES, Verdict.PROVEN), (MISSING, Verdict.INCONCLUSIVE)],
)
def test_a_module_that_was_never_there_is_no_bug(
    with_import: Run, verdict: Verdict
) -> None:
    lost = Run(
        outcome="failed", error="ModuleNotFoundError: No module named 'shop.tax'"
    )
    before = {"TEST": PASSES, "TEST\nimport shop.tax\n": with_import}.__getitem__

    assert prove("TEST", "No module named", before, lambda _: lost).verdict is verdict


def test_a_message_about_a_module_is_like_any_other() -> None:
    says = Run(outcome="failed", error="AssertionError: No module named 'shop.tax'")
    before = {"TEST": PASSES}.__getitem__

    proof = prove("TEST", "No module named", before, lambda _: says)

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
