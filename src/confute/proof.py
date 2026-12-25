import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from confute.sandbox import Outcome, Run

RUNS = 3

_NOT_THERE = re.compile(r"ModuleNotFoundError: No module named '([\w.]+)'")

type Result = Outcome | Literal["as predicted", "not one test"]

_WORDS: dict[Result, str] = {
    "passed": "the test passes",
    "failed": "the test fails, but not as predicted",
    "missing": "the test asks for something that is not there",
    "skipped": "the test skips itself",
    "crashed": "Python stops in the middle of the test, or runs out of memory",
    "timed out": "the test runs out of time",
    "as predicted": "the test fails in the same way",
    "not one test": "the file does not have exactly one test",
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
    now = _sort(new, prediction)
    if now != "as predicted":
        verdict = Verdict.REFUTED if now == "passed" else Verdict.INCONCLUSIVE
        return Proof(verdict, f"On the new code {_WORDS[now]}.", new)

    old = before(test)
    was = _sort(old, prediction)
    if was not in ("passed", "missing"):
        broken = was == "as predicted"
        verdict = Verdict.ALREADY_BROKEN if broken else Verdict.INCONCLUSIVE
        return Proof(verdict, f"On the old code {_WORDS[was]}.", new, old)

    # A module may be missing because Confute did not install it. That is only a bug if
    # the same test can import it from the old code, because then the change lost it.
    module = _NOT_THERE.match(new.error)
    if module and before(f"{test}\nimport {module[1]}\n").outcome != "passed":
        reason = f"The new code needs {module[1]}, and Confute did not install that."
        return Proof(Verdict.INCONCLUSIVE, reason, new, old)

    for _ in range(RUNS - 1):
        again = _sort(after(test), prediction), _sort(before(test), prediction)
        if again != (now, was):
            reason = "The test changes its mind between runs."
            return Proof(Verdict.INCONCLUSIVE, reason, new, old)
    if was == "passed":
        reason = "The old code passes the test and the new code fails it."
    else:
        reason = "The new code fails, and the old code has no such thing yet."
    return Proof(Verdict.PROVEN, reason, new, old)


def still_fails(test: str, prediction: str, run: Callable[[str], Run]) -> bool | None:
    """Whether a bug that was proven before is still there. None if nobody can tell."""
    now = _sort(run(test), check_prediction(prediction))
    return now == "as predicted" if now in ("as predicted", "passed") else None


def _sort(run: Run, prediction: str) -> Result:
    if run.tests > 1 or (run.tests == 0 and not run.error):
        return "not one test"
    return "as predicted" if prediction in run.error else run.outcome
