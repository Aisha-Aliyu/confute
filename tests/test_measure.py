import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import Origin
from fake_github import FakeGitHub
from measure import CASES, Case, main, read_cases
from test_cli import pull_request
from test_report import FINDING

from confute.agent import Investigation
from confute.proof import Verdict
from confute.pull_request import PullRequestRef
from confute.review import Review
from confute.sandbox import Run

NOTHING = Review([], [], Investigation(0.2, 9, 41_000))
PROVEN = Review([FINDING], [Verdict.PROVEN], Investigation(0.2, 9, 41_000))
NO_ANSWER = Review([], [], Investigation(stopped="No answer.", broke=True))


@pytest.fixture
def shop(origin: Origin, monkeypatch: pytest.MonkeyPatch) -> tuple[FakeGitHub, str]:
    """GitHub with one pull request, and the commit that repaired it later."""
    good = origin.commit({"shop.py": "good"})
    broken = origin.commit({"shop.py": "broken"})
    repaired = origin.commit({"shop.py": "repaired"})
    return pull_request(good, good, broken), repaired


def answer(monkeypatch: pytest.MonkeyPatch, *reviews: Review) -> list[Review]:
    left = list(reviews)
    monkeypatch.setattr("measure.review", lambda *arguments: left.pop(0))
    return left


def give_cases(monkeypatch: pytest.MonkeyPatch, *cases: Case) -> None:
    monkeypatch.setattr("measure.read_cases", lambda: list(cases))


@pytest.mark.parametrize(
    ("on_repaired_code", "found", "others"),
    [
        (Run(outcome="passed"), "yes", 0),
        (Run(outcome="failed", error=FINDING.claim.prediction), "no", 1),
        (Run(outcome="failed", error="ImportError"), "no", 1),
    ],
)
def test_a_claim_counts_when_the_repair_makes_its_test_pass(
    on_repaired_code: Run,
    found: str,
    others: int,
    shop: tuple[FakeGitHub, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    github, repaired_in = shop
    case = Case(pull="amina/shop#7", broke="The total.", repaired_in=repaired_in)
    give_cases(monkeypatch, case)
    answer(monkeypatch, PROVEN)

    def sandbox(code: Path) -> SimpleNamespace:
        assert (code / "shop.py").read_text() == "repaired"
        return SimpleNamespace(run=lambda test: on_repaired_code)

    monkeypatch.setattr("measure.Sandbox", sandbox)

    main([str(tmp_path / "results.json"), "--model=m"], github)

    row = capsys.readouterr().out.splitlines()[2]
    assert row.startswith(f"| `amina/shop#7` | The total. | {found} | {others} |")


def test_a_claim_about_a_clean_pull_request_is_no_success(
    shop: tuple[FakeGitHub, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    give_cases(monkeypatch, Case(pull="amina/shop#7"))
    answer(monkeypatch, PROVEN)

    main([str(tmp_path / "results.json"), "--model=m"], shop[0])

    last = capsys.readouterr().out.splitlines()[-1]
    assert last == (
        "Found 0 of 0 known bugs in 1 pull requests, and proved 1 other claims."
    )


def test_a_review_that_ran_out_of_time_counts_as_it_is(
    shop: tuple[FakeGitHub, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    case = Case(pull="amina/shop#7", broke="The total.", repaired_in=shop[1])
    give_cases(monkeypatch, case)
    answer(monkeypatch, Review([], [], Investigation(stopped="Too slow.")))

    main([str(tmp_path / "results.json"), "--model=m"], shop[0])

    assert "| no (partial: Too slow.) | 0 |" in capsys.readouterr().out


def test_goes_on_where_it_stopped(
    shop: tuple[FakeGitHub, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = str(tmp_path / "results.json")
    give_cases(monkeypatch, Case(pull="amina/shop#7"))
    left = answer(monkeypatch, NO_ANSWER, NOTHING, PROVEN)

    for _ in range(3):
        main([results, "--model=m"], shop[0])

    assert left == [
        PROVEN
    ]  # the first try gave no result, and the third had nothing to do


def test_gives_up_when_the_model_stays_silent(
    shop: tuple[FakeGitHub, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    give_cases(monkeypatch, *[Case(pull="amina/shop#7")] * 4)
    left = answer(monkeypatch, *[NO_ANSWER] * 4)

    main([str(tmp_path / "results.json"), "--model=m"], shop[0])

    assert len(left) == 2


def test_the_cases_are_complete() -> None:
    cases = {PullRequestRef.parse(case.pull): case for case in read_cases()}

    assert len(cases) == len(read_cases())
    bugs = {f"{ref.repo}-{ref.number}" for ref, case in cases.items() if case.broke}
    assert bugs == {file.stem for file in (CASES.parent / "bugs").glob("*.py")}
    for case in cases.values():
        assert bool(case.broke) == bool(re.fullmatch("[0-9a-f]{40}", case.repaired_in))
