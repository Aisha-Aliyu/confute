import os
import stat
import subprocess
from base64 import b64encode
from pathlib import Path
from typing import Any

import pytest
from conftest import SECRETS, Origin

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


def test_a_diff_shows_names_the_way_they_are_written(origin: Origin) -> None:
    before = origin.commit({})
    after = origin.commit({"café.py": "PRICE = 1\n"})

    with check_out(REF, before, after) as code:
        assert "diff --git a/café.py b/café.py" in code.diff()


def test_a_link_cannot_lead_out_of_the_folder(origin: Origin) -> None:
    (origin.folder / "notes.py").symlink_to("/etc/passwd")
    commit = origin.commit_all()

    with check_out(REF, commit, commit) as code:
        notes = code.after / "notes.py"
        assert not notes.is_symlink()
        assert notes.read_text() == "/etc/passwd"


def test_the_container_can_read_the_files(origin: Origin) -> None:
    commit = origin.commit({"shop.py": ""})
    mine = os.umask(0o077)
    try:
        with check_out(REF, commit, commit) as code:
            assert stat.filemode(code.after.stat().st_mode) == "drwxr-xr-x"
            assert (
                stat.filemode((code.after / "shop.py").stat().st_mode) == "-rw-r--r--"
            )
    finally:
        os.umask(mine)


@pytest.mark.parametrize(
    "setting",
    [
        "core.hooksPath=.",
        "diff.external=./post-checkout",
        "filter.tidy.smudge=./post-checkout",
    ],
)
def test_personal_settings_cannot_run_a_file_of_the_repository(
    setting: str, origin: Origin, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran = tmp_path / "ran"
    program = origin.folder / "post-checkout"  # git runs a hook of that name
    program.write_text(f"#!/bin/sh\ntouch {ran}\n")
    program.chmod(0o755)
    (origin.folder / ".gitattributes").write_text("*.py filter=tidy\n")
    before = origin.commit_all()
    (origin.folder / "shop.py").write_text("PRICE = 1\n")
    after = origin.commit_all()
    settings = tmp_path / "gitconfig"
    command = ["git", "config", "--file", str(settings), *setting.split("=")]
    subprocess.run(command, check=True)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(settings))

    with check_out(REF, before, after) as code:
        assert (code.after / "shop.py").read_text() == "PRICE = 1\n"
        assert "+PRICE = 1" in code.diff()

    assert not ran.exists()


# git sets these for its hooks.
@pytest.mark.parametrize("name", ["GIT_DIR", "GIT_OBJECT_DIRECTORY"])
def test_leaves_the_repository_of_a_git_hook_alone(
    name: str, origin: Origin, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit = origin.commit({"shop.py": "PRICE = 1\n"})
    theirs = tmp_path / "theirs"
    monkeypatch.setenv(name, str(theirs))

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


def test_only_the_download_gets_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[list[str], dict[str, str]]] = []

    def record(command: list[str], *, env: dict[str, str], **_: Any) -> Any:
        calls.append((command, env))
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", record)
    for name in SECRETS:
        monkeypatch.setenv(name, "secret")
    monkeypatch.setenv("GIT_SSL_CAINFO", "company.pem")
    with check_out(REF, "a" * 40, "b" * 40, "secret"):
        pass

    login = b64encode(b"x-access-token:secret").decode()
    for command, env in calls:
        assert "secret" not in f"{command} {env}"
        assert login not in str(command)
    ((command, env),) = [call for call in calls if login in str(call)]
    assert "fetch" in command
    assert env["GIT_SSL_CAINFO"] == "company.pem"
    assert env["GIT_TERMINAL_PROMPT"] == "0"


def test_says_when_git_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))

    with (
        pytest.raises(CheckoutError, match="needs git"),
        check_out(REF, "a" * 40, "b" * 40),
    ):
        pass
