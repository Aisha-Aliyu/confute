from typing import Any

import httpx
import pytest
from conftest import Origin
from fake_github import PULL, PULL_PATH, FakeGitHub, compare_path

from confute.checkout import CheckoutError
from confute.cli import main


def test_show_prints_what_changed(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["show", "amina/shop#7"], FakeGitHub()) == 0

    assert capsys.readouterr().out.splitlines() == [
        "amina/shop#7: Round totals to whole kobo",
        "round-totals into main, by amina",
        "Files changed: 2 (+14 -3)",
        "",
        "  modified  +4     -3     shop/totals.py",
        "  added     +10    -0     tests/test_totals.py",
    ]


def test_show_admits_when_files_are_missing(capsys: pytest.CaptureFixture[str]) -> None:
    huge = httpx.Response(200, json=PULL | {"changed_files": 3100})

    main(["show", "amina/shop#7"], FakeGitHub({PULL_PATH: huge}))

    assert "and 3098 more that GitHub does not list" in capsys.readouterr().out


def test_show_keeps_control_characters_out_of_the_terminal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    crafted = httpx.Response(200, json=PULL | {"title": "Fix\x1b[2Jtypo\rmerged"})

    main(["show", "amina/shop#7"], FakeGitHub({PULL_PATH: crafted}))

    printed = capsys.readouterr().out
    assert printed.startswith("amina/shop#7: Fix[2Jtypomerged\n")
    assert printed.replace("\n", "").isprintable()


def test_show_ignores_a_newline_pasted_after_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "secret\n")
    fake = FakeGitHub()

    main(["show", "amina/shop#7"], fake)

    assert fake.requests[0].headers["Authorization"] == "Bearer secret"


def pull_request(start: str, base: str, head: str) -> FakeGitHub:
    pull = PULL | {
        "base": PULL["base"] | {"sha": base},
        "head": PULL["head"] | {"sha": head},
    }
    comparison = {"merge_base_commit": {"sha": start}}
    return FakeGitHub(
        {
            PULL_PATH: httpx.Response(200, json=pull),
            compare_path(base, head): httpx.Response(200, json=comparison),
        }
    )


def test_map_prints_what_was_touched_and_where_it_is_used(
    origin: Origin, capsys: pytest.CaptureFixture[str]
) -> None:
    pages = "".join(f"\n\ndef page{number}():\n    total()\n" for number in range(7))
    totals = "def total(): ...\n\n\ndef tax(): ...\n"
    start = origin.commit({"shop/totals.py": totals, "web.py": pages})
    head = origin.commit(
        {
            "shop/totals.py": "import math\n\n\ndef total():\n    return math.pi\n",
            "shop/broken.py": "def (\n",
            "web.py": pages,
        }
    )
    # The base branch moved on in the meantime. That is no part of this change.
    base = origin.commit({"shop/totals.py": totals})

    assert main(["map", "amina/shop#7"], pull_request(start, base, head)) == 0

    assert capsys.readouterr().out.splitlines() == [
        "amina/shop#7: Round totals to whole kobo",
        "",
        "changed  code outside any function",
        "  shop/totals.py:1",
        "",
        "changed  total",
        "  shop/totals.py:4",
        "  Uses by name: 7",
        "    web.py:4 in page0",
        "    web.py:8 in page1",
        "    web.py:12 in page2",
        "    web.py:16 in page3",
        "    web.py:20 in page4",
        "    and 2 more",
        "",
        "removed  tax",
        "  was at shop/totals.py:4",
        "  Uses by name: 0",
        "",
        "skipped  shop/broken.py",
        "  It is not valid Python, or it is larger than 1 MB.",
    ]


@pytest.mark.parametrize(
    ("shop", "printed"),
    [
        ("# A small shop.\n", "No Python code changed."),
        ("def (\n", "skipped  shop.py"),
    ],
)
def test_map_says_when_there_is_nothing_to_show(
    shop: str, printed: str, origin: Origin, capsys: pytest.CaptureFixture[str]
) -> None:
    start = origin.commit({"shop.py": "", "README.md": "Shop\n"})
    head = origin.commit({"shop.py": shop, "README.md": "The shop\n"})

    main(["map", "amina/shop#7"], pull_request(start, start, head))

    title, *rest = capsys.readouterr().out.splitlines()
    assert title == "amina/shop#7: Round totals to whole kobo"
    assert "\n".join(rest).strip().startswith(printed)


@pytest.mark.parametrize(("private", "token"), [(True, "secret"), (False, "")])
def test_map_gives_git_the_token_only_for_a_private_repository(
    private: bool,
    token: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    given: list[str] = []

    def refuse(*arguments: Any) -> None:
        given.append(arguments[-1])
        raise CheckoutError("git fetch failed: \x1b[2Jno")

    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    monkeypatch.setattr("confute.cli.check_out", refuse)
    pull = PULL | {"base": PULL["base"] | {"repo": {"private": private}}}
    fake = FakeGitHub({PULL_PATH: httpx.Response(200, json=pull)})

    assert main(["map", "amina/shop#7"], fake) == 1

    assert given == [token]
    assert capsys.readouterr().err == "confute: git fetch failed: [2Jno\n"


def test_github_errors_go_to_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    missing = FakeGitHub({PULL_PATH: httpx.Response(404)})

    assert main(["show", "amina/shop#7"], missing) == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err.startswith("confute: GitHub has no such pull request")


def test_a_bad_reference_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["show", "not-a-pull-request"], FakeGitHub())

    assert stop.value.code == 2
    assert (
        "expected https://github.com/OWNER/REPO/pull/NUMBER" in capsys.readouterr().err
    )
