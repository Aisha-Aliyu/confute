from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from confute.sandbox import Run

RUNS = 3

_NO_ANSWER = {
    "skipped": "the test skips itself",
    "crashed": "Python stops in the middle of the test or runs out of memory",
    "timed out": "the test runs out of time",
}


class Verdict(StrEnum):
    PROVEN = "proven"
    ALREADY_BROKEN = "already broken"
    REFUTED = "refuted"
    INCONCLUSIVE = "inconclusive"


@dataclass(frozen=True, slots=True)
class Proof:
    verdict: Verdict
    reason: str
    after: Run
    before: Run | None = None


def check_prediction(text: str) -> str:
    """Refuse a prediction that fits every failing test."""
    if text.strip() in "AssertionError: assert":
        raise ValueError("Predict the wrong result itself, like 'assert 90 == 100'.")
    return text.strip()


def prove(
    test: str,
    prediction: str,
    before: Callable[[str], Run],
    after: Callable[[str], Run],
) -> Proof:
    """Run a test on the old and the new code, and weigh what happened."""
    prediction = check_prediction(prediction)
    new = after(test)
    if new.tests > 1:
        return _inconclusive("The file has more than one test.", new)
    if new.tests == 0 and not new.error:
        return _inconclusive("The file has no test.", new)
    if new.outcome in _NO_ANSWER:
        return _inconclusive(f"On the new code {_NO_ANSWER[new.outcome]}.", new)
    if new.outcome == "passed":
        return Proof(Verdict.REFUTED, "The new code passes the test.", new)
    if prediction not in new.error:
        return _inconclusive("The new code fails, but not as predicted.", new)

    old = before(test)
    if old.outcome in _NO_ANSWER:
        return _inconclusive(f"On the old code {_NO_ANSWER[old.outcome]}.", new, old)
    if prediction in old.error:
        reason = "The old code fails in the same way."
        return Proof(Verdict.ALREADY_BROKEN, reason, new, old)
    if old.outcome == "failed":
        return _inconclusive("The old code fails too, in another way.", new, old)

    for _ in range(RUNS - 1):
        if prediction not in after(test).error or before(test).outcome != old.outcome:
            return _inconclusive("The test changes its mind between runs.", new, old)
    if old.outcome == "passed":
        reason = "The old code passes the test and the new code fails it."
    else:
        reason = "The old code can't run the test, so the bug is in new code."
    return Proof(Verdict.PROVEN, reason, new, old)


def _inconclusive(reason: str, after: Run, before: Run | None = None) -> Proof:
    return Proof(Verdict.INCONCLUSIVE, reason, after, before)
