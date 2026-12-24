from confute.agent import Investigation
from confute.proof import Proof, Verdict
from confute.report import report
from confute.review import Review
from confute.sandbox import Run
from confute.tools import Claim, Finding

FINDING = Finding(
    Claim(
        claim="The last price\nis left out.",
        path="shop.py",
        line=3,
        rule_path="docs/shop.md",
        rule_line=12,
        test="def test_it():\n    assert total([90, 10]) == 100\n",
        prediction="assert 90 == 100",
    ),
    "The total is the sum of all prices.",
    Proof(
        Verdict.PROVEN,
        "The old code passes the test and the new code fails it.",
        Run(outcome="failed", error="AssertionError: assert 90 == 100\n  + where"),
    ),
)


def test_shows_everything_needed_to_check_a_finding() -> None:
    verdicts = [Verdict.REFUTED, Verdict.PROVEN, Verdict.REFUTED]

    lines = list(report(Review([FINDING], verdicts, Investigation(0.214, 9))))

    assert lines == [
        "1. shop.py:3",
        "   The last price is left out.",
        "",
        "   docs/shop.md:12 says: The total is the sum of all prices.",
        "   The old code passes the test and the new code fails it.",
        "   AssertionError: assert 90 == 100",
        "     + where",
        "",
        "   | def test_it():",
        "   |     assert total([90, 10]) == 100",
        "",
        "Claims tested: 2 refuted, 1 proven. Cost: $0.21 in 9 steps.",
    ]


def test_says_when_there_is_nothing_to_report() -> None:
    lines = list(report(Review([], [], Investigation(0.05, 4))))

    assert lines == [
        "No bug proven.",
        "",
        "Claims tested: none. Cost: $0.05 in 4 steps.",
    ]


def test_gives_the_tokens_when_nobody_knows_the_cost() -> None:
    lines = list(report(Review([], [], Investigation(None, 14, 213_500))))

    assert (
        lines[-1] == "Claims tested: none. Cost: unknown, 213,500 tokens in 14 steps."
    )


def test_admits_that_a_review_ended_early() -> None:
    work = Investigation(stopped="The agent stopped: it died.")

    lines = list(report(Review([], [Verdict.REFUTED], work)))

    assert lines[-2:] == [
        "Claims tested: 1 refuted. Cost: unknown.",
        "This review is partial. The agent stopped: it died.",
    ]
