import httpx
import pytest
from fake_github import PULL, PULL_PATH, FakeGitHub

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
