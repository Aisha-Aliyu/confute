import os
from pathlib import Path
from threading import Thread
from typing import Any

import httpx
import pytest
from conftest import Origin, needs_docker
from fake_github import (
    COMMENT_PATH,
    COMMENTS_PATH,
    FILES,
    FILES_PATH,
    PULL,
    PULL_PATH,
    REVIEWS_PATH,
    FakeGitHub,
    comment,
    compare_path,
)
from fake_model import Block, FakeModel, say, use
from test_report import FINDING

from confute.agent import Investigation
from confute.checkout import CheckoutError
from confute.cli import main
from confute.proof import Verdict
from confute.review import Review
from confute.sandbox import SandboxError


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
    crafted = httpx.Response(200, json=PULL | {"title": "Fix\x1b[2Jtypo\rmerged\tnow"})

    main(["show", "amina/shop#7"], FakeGitHub({PULL_PATH: crafted}))

    printed = capsys.readouterr().out
    assert printed.startswith("amina/shop#7: Fix[2Jtypomerged  now\n")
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


@needs_docker
def test_prove_shows_that_a_change_broke_something(
    origin: Origin, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    start = origin.commit({"shop.py": "def total(prices):\n    return sum(prices)\n"})
    head = origin.commit({"shop.py": "def total(prices):\n    return prices[0]\n"})
    test = tmp_path / "test_total.py"
    test.write_text(
        "import shop\n\n\ndef test_it():\n    assert shop.total([90, 10]) == 100\n"
    )

    command = ["prove", "amina/shop#7", str(test), "--expect", "assert 90 == 100"]
    assert main(command, pull_request(start, start, head)) == 0

    assert capsys.readouterr().out.splitlines() == [
        "amina/shop#7: Round totals to whole kobo",
        "",
        "old code  passed",
        "new code  failed  AssertionError: assert 90 == 100",
        "",
        "Proven. The old code passes the test and the new code fails it.",
    ]


def test_prove_says_when_the_sandbox_does_not_work(
    origin: Origin, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(code: Path) -> None:
        raise SandboxError("docker build failed: \x1b[2Jno")

    monkeypatch.setattr("confute.cli.Sandbox", refuse)
    commit = origin.commit({"shop.py": ""})

    command = ["prove", "amina/shop#7", os.devnull, "--expect", "assert 90 == 100"]
    assert main(command, pull_request(commit, commit, commit)) == 1

    assert capsys.readouterr().err == "confute: docker build failed: [2Jno\n"


@pytest.mark.parametrize(
    ("test", "prediction", "complaint"),
    [
        ("missing.py", "assert 90 == 100", "can't read missing.py"),
        (os.devnull, "AssertionError", "Predict the wrong result itself"),
    ],
)
def test_prove_checks_its_arguments_first(
    test: str, prediction: str, complaint: str, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeGitHub()

    with pytest.raises(SystemExit) as stop:
        main(["prove", "amina/shop#7", test, "--expect", prediction], fake)

    assert stop.value.code == 2
    assert fake.requests == []
    assert complaint in capsys.readouterr().err


@needs_docker
def test_review_reports_a_bug_once_and_says_when_it_is_fixed(
    origin: Origin,
    signed_out: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    good = "def total(prices):\n    return sum(prices)\n"
    bad = 'def total(prices):\n    """Add up."""\n    return prices[0]\n'
    start = origin.commit({"shop.py": good})
    broken = origin.commit({"shop.py": bad})
    repaired = origin.commit({"shop.py": f"{good}\n"})
    claim = {
        "claim": "Only the first price is counted.",
        "path": "shop.py",
        "line": 3,
        "rule_path": "shop.py",
        "rule_line": 2,
        "test": "import shop\n\n\ndef test_it():\n"
        "    assert shop.total([90, 10]) == 100\n",
        "prediction": "assert 90 == 100",
    }

    def review(head: str, *script: Block, before: str = "") -> tuple[str, FakeGitHub]:
        github = pull_request(start, start, head)
        shown = {"filename": "shop.py", "patch": "@@ -1,2 +1,3 @@"}
        github.answers[FILES_PATH] = httpx.Response(200, json=[FILES[0] | shown])
        if before:
            comments = [comment("github-actions[bot]", before)]
            github.answers[COMMENTS_PATH] = httpx.Response(200, json=comments)
        with FakeModel(script) as model:
            Thread(target=model.serve_forever, daemon=True).start()
            monkeypatch.setenv("ANTHROPIC_BASE_URL", model.url)
            assert main(["review", "amina/shop#7", "--comment"], github) == 0
            model.shutdown()
        return capsys.readouterr().out, github

    printed, github = review(broken, use("prove", **claim), say("Done."))
    assert printed.splitlines()[:5] == [
        "amina/shop#7: Round totals to whole kobo",
        "",
        "1. shop.py:3",
        "   Only the first price is counted.",
        "",
    ]
    assert "Claims tested: 1 proven." in printed
    ((report,),) = (sent["comments"] for sent in github.sent("POST", REVIEWS_PATH))
    assert (report["path"], report["line"]) == ("shop.py", 3)

    printed, github = review(broken, say("Done."), before=report["body"])
    assert "Still there: shop.py:3 Only the first price is counted." in printed
    assert github.sent("POST", REVIEWS_PATH) == []

    printed, github = review(repaired, say("Done."), before=report["body"])
    assert "Fixed: shop.py:3 Only the first price is counted." in printed
    ((text,),) = (sent.values() for sent in github.sent("PATCH", COMMENT_PATH))
    assert text.startswith(f"Fixed in {repaired}")


def test_review_posts_nothing_unless_it_is_asked_to(
    origin: Origin, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit = origin.commit({"shop.py": ""})
    github = pull_request(commit, commit, commit)
    result = Review([FINDING], [Verdict.PROVEN], Investigation())
    monkeypatch.setattr("confute.review.review", lambda *arguments: result)

    assert main(["review", "amina/shop#7"], github) == 0
    assert {request.method for request in github.requests} == {"GET"}

    assert main(["review", "amina/shop#7", "--comment"], github) == 0
    assert len(github.sent("POST", REVIEWS_PATH)) == 1


@pytest.mark.parametrize("broke", [True, False])
def test_a_review_without_a_single_test_has_failed(
    broke: bool,
    origin: Origin,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    commit = origin.commit({"shop.py": ""})
    result = Review([], [], Investigation(stopped="Too slow.", broke=broke))
    monkeypatch.setattr("confute.review.review", lambda *arguments: result)

    assert main(["review", "amina/shop#7"], pull_request(commit, commit, commit)) == 1
    assert capsys.readouterr().err == "confute: Too slow.\n"


@pytest.mark.parametrize("budget", ["0", "-1", "1000", "nan", "much"])
def test_review_refuses_a_strange_budget(
    budget: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["review", "amina/shop#7", f"--budget={budget}"], FakeGitHub())

    assert stop.value.code == 2
    assert "--budget" in capsys.readouterr().err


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
