import tracemalloc
from pathlib import Path

import pytest
from pydantic import ValidationError

from confute.checkout import Checkout
from confute.proof import Proof, Verdict
from confute.sandbox import Run
from confute.tools import Claim, Read, Search, ToolError, Tools

SHOP = '''\
def total(prices):
    """Add up all prices."""
    return prices[0]
'''


@pytest.fixture
def code(tmp_path: Path) -> Checkout:
    (tmp_path / "secret").write_text("my diary\n")
    for version, shop in ("before", "PRICE = 1\n"), ("after", SHOP):
        (tmp_path / version / "docs").mkdir(parents=True)
        (tmp_path / version / ".git").write_text("gitdir: elsewhere, total\n")
        (tmp_path / version / "shop.py").write_text(shop)
        (tmp_path / version / "docs" / "notes.md").write_text("The total.\n" * 60)
    return Checkout(tmp_path / "before", tmp_path / "after", ("a", "b"))


def tools(code: Checkout, verdict: Verdict = Verdict.PROVEN) -> Tools:
    after = Run(outcome="failed", error="AssertionError: assert 90 == 100")
    proof = Proof(verdict, "Because.", after, Run(outcome="passed"))
    return Tools(code, lambda test, prediction: proof, lambda text: None)


def claim(**changes: object) -> Claim:
    return Claim.model_validate(
        {
            "claim": "The last price is left out.",
            "path": "shop.py",
            "line": 3,
            "rule_path": "shop.py",
            "rule_line": 2,
            "test": "def test_it(): ...",
            "prediction": "assert 90 == 100",
        }
        | changes
    )


def test_shows_part_of_a_file_with_line_numbers(code: Checkout) -> None:
    shown = tools(code).read_code(Read(path="shop.py", first_line=2, last_line=2))

    assert shown.splitlines() == [
        '    2      """Add up all prices."""',
        "(shop.py has 3 lines)",
    ]


def test_shows_the_old_version_as_well(code: Checkout) -> None:
    shown = tools(code).read_code(Read(path="shop.py", version="old"))

    assert "PRICE = 1" in shown


def test_shows_a_long_file_in_pieces(code: Checkout) -> None:
    (code.after / "long.py").write_text("x" * 5_000 + "\n" + "y\n" * 999)

    lines = tools(code).read_code(Read(path="long.py", last_line=1_000)).splitlines()

    assert len(lines) == 401
    assert len(lines[0]) < 400
    assert lines[-1] == "(long.py has 1000 lines)"


def test_shows_the_rest_of_a_file_from_any_line(code: Checkout) -> None:
    (code.after / "long.py").write_text("x\n" * 402)

    shown = tools(code).read_code(Read(path="long.py", first_line=401))

    assert shown.splitlines()[:-1] == ["  401  x", "  402  x"]


def test_knows_the_path_that_a_test_would_use(code: Checkout) -> None:
    desk = tools(code)

    desk.prove(claim(path="/code/shop.py"))

    assert "return prices[0]" in desk.read_code(Read(path="/code/shop.py"))
    assert desk.findings[0].claim.path == "shop.py"


@pytest.mark.parametrize("path", ["../secret", "/etc/passwd", "docs", "nowhere.py"])
def test_only_reads_files_of_the_repository(code: Checkout, path: str) -> None:
    with pytest.raises(ToolError, match="There is no file"):
        tools(code).read_code(Read(path=path))


def test_finds_text_as_it_is_written(code: Checkout) -> None:
    desk = tools(code)

    assert desk.search_code(Search(text="prices[0]")) == "shop.py:3: return prices[0]"
    assert desk.search_code(Search(text="PRICE", version="old")).startswith("shop.py:1")
    assert desk.search_code(Search(text="Total")) == "Nothing contains 'Total'."
    assert desk.search_code(Search(text="gitdir")) == "Nothing contains 'gitdir'."


def test_a_search_stops_after_fifty_lines(code: Checkout) -> None:
    lines = tools(code).search_code(Search(text="The total")).splitlines()

    assert len(lines) == 51
    assert lines[-1] == "(10 more, so search for something longer)"


def test_a_search_only_keeps_the_lines_it_shows(code: Checkout) -> None:
    for number in range(8):
        (code.after / f"{number}.txt").write_text("aa\n" * 20_000)

    tracemalloc.start()
    answer = tools(code).search_code(Search(text="aa"))
    _, most = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert "(159950 more" in answer
    assert most < 5_000_000


def test_a_search_does_not_follow_links(code: Checkout) -> None:
    (code.after / "link").symlink_to("../secret")

    assert tools(code).search_code(Search(text="diary")) == "Nothing contains 'diary'."


def test_a_proven_claim_is_kept_with_the_words_of_the_rule(code: Checkout) -> None:
    desk = tools(code)

    answer = desk.prove(claim())

    assert answer.splitlines() == [
        "Proven. Because.",
        "Old code: passed",
        "New code: failed",
        "AssertionError: assert 90 == 100",
    ]
    assert [finding.rule for finding in desk.findings] == ['"""Add up all prices."""']
    assert desk.verdicts == [Verdict.PROVEN]


@pytest.mark.parametrize("change", [{"claim": " \n"}, {"test": "assert '\0'"}])
def test_refuses_a_claim_that_nobody_could_read_or_run(change: dict[str, str]) -> None:
    with pytest.raises(ValidationError, match="string_pattern_mismatch"):
        claim(**change)


def test_a_finding_is_ready_to_be_shown(code: Checkout) -> None:
    (code.after / "long.py").write_text("x" * 5_000)
    desk = tools(code)

    desk.prove(claim(path="./docs/../shop.py", rule_path="./long.py", rule_line=1))

    (finding,) = desk.findings
    assert (finding.claim.path, finding.claim.rule_path) == ("shop.py", "long.py")
    assert len(finding.rule) == 300
    assert finding.rule.endswith("x...")


@pytest.mark.parametrize("verdict", [v for v in Verdict if v is not Verdict.PROVEN])
def test_anything_less_than_proven_is_dropped(code: Checkout, verdict: Verdict) -> None:
    desk = tools(code, verdict)

    desk.prove(claim())

    assert desk.findings == []
    assert desk.verdicts == [verdict]


@pytest.mark.parametrize(
    "place",
    [
        {"line": 4},
        {"path": "gone.py"},
        {"rule_line": 99},
        {"rule_path": "docs/gone.md"},
    ],
)
def test_a_claim_has_to_point_at_lines_that_exist(
    code: Checkout, place: dict[str, object]
) -> None:
    desk = tools(code)

    with pytest.raises(ToolError, match="There is no"):
        desk.prove(claim(**place))

    assert desk.verdicts == []


def test_a_vague_prediction_goes_back_to_the_model(code: Checkout) -> None:
    def refuse(test: str, prediction: str) -> Proof:
        raise ValueError("Predict the wrong result itself.")

    with pytest.raises(ToolError, match="Predict the wrong result"):
        Tools(code, refuse, lambda text: None).prove(claim())
