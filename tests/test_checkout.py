import subprocess
from base64 import b64encode
from pathlib import Path
from typing import Any

import pytest
from conftest import Origin

from confute.checkout import CheckoutError, check_out
from confute.pull_request import PullRequestRef

REF = PullRequestRef("amina", "shop", 7)


def test_puts_both_versions_side_by_side(origin: Origin) -> None:
    before = origin.commit({"shop.py": "PRICE = 1\n"})
    after = origin.commit({"shop.py": "PRICE = 2\n"})

    with check_out(REF, before, after) as code:
        assert (code.before / "shop.py").read_text() == "PRICE = 1\n"
        assert (code.after / "shop.py").read_text() == "PRICE = 2\n"

    assert not code.after.exists()


def test_a_link_cannot_lead_out_of_the_folder(origin: Origin) -> None:
    (origin.folder / "notes.py").symlink_to("/etc/passwd")
    commit = origin.commit_all()

    with check_out(REF, commit, commit) as code:
        notes = code.after / "notes.py"
        assert not notes.is_symlink()
        assert notes.read_text() == "/etc/passwd"


def test_leaves_the_repository_of_a_git_hook_alone(
    origin: Origin, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit = origin.commit({"shop.py": "PRICE = 1\n"})
    theirs = tmp_path / "theirs"
    monkeypatch.setenv("GIT_DIR", str(theirs))  # git sets this for its hooks

    with check_out(REF, commit, commit) as code:
        assert (code.after / "shop.py").exists()

    assert not theirs.exists()


def test_says_when_a_commit_is_not_there(origin: Origin) -> None:
    commit = origin.commit({"shop.py": ""})

    with (
        pytest.raises(CheckoutError, match="git fetch failed"),
        check_out(REF, commit, "0" * 40),
    ):
        pass


def test_the_token_stays_off_the_command_line(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[list[str], dict[str, str]]] = []

    def record(command: list[str], *, env: dict[str, str], **_: Any) -> Any:
        calls.append((command, env))
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", record)
    with check_out(REF, "a" * 40, "b" * 40, "secret"):
        pass

    login = b64encode(b"x-access-token:secret").decode()
    for command, _ in calls:
        assert "secret" not in " ".join(command)
        assert login not in " ".join(command)
    given_the_token = [command for command, env in calls if login in str(env)]
    assert len(given_the_token) == 1
    assert "fetch" in given_the_token[0]


def test_says_when_git_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))

    with (
        pytest.raises(CheckoutError, match="needs git"),
        check_out(REF, "a" * 40, "b" * 40),
    ):
        pass
