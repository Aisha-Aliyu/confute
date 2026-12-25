import os
import subprocess
from pathlib import Path

import pytest


def _docker_runs() -> bool:
    command = ["docker", "info"]
    try:
        return subprocess.run(command, capture_output=True, timeout=20).returncode == 0
    except FileNotFoundError, subprocess.TimeoutExpired:
        return False


# GitHub never skips these, so a broken Docker there turns the check red.
needs_docker = pytest.mark.skipif(
    not os.environ.get("CI") and not _docker_runs(), reason="Docker is not running"
)

# What only Confute itself and its agent need.
SECRETS = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "GITHUB_TOKEN",
)


class Origin:
    """A repository on disk that plays the part of github.com/amina/shop."""

    def __init__(self, host: Path) -> None:
        self.folder = host / "amina" / "shop.git"
        self.folder.mkdir(parents=True)
        self._git("init", "--quiet", "--initial-branch=main")
        # GitHub hands out any commit by its id. Plain git has to be told to.
        self._git("config", "uploadpack.allowAnySHA1InWant", "true")

    def commit(self, files: dict[str, str]) -> str:
        """Make these the only files in the repository."""
        self._git("rm", "-r", "--quiet", "--ignore-unmatch", ".")
        for path, text in files.items():
            file = self.folder / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text)
        return self.commit_all()

    def commit_all(self) -> str:
        self._git("add", "--all")
        author = ("-c", "user.name=Amina", "-c", "user.email=amina@example.com")
        self._git(*author, "commit", "--quiet", "--allow-empty", "--message=change")
        return self._git("rev-parse", "HEAD")

    def _git(self, *arguments: str) -> str:
        command = ["git", *arguments]
        done = subprocess.run(
            command, cwd=self.folder, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()


@pytest.fixture
def origin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Origin:
    monkeypatch.setattr("confute.checkout.HOST", tmp_path.as_uri())
    # Leave out personal git settings. Signing commits, for one, would fail here.
    # When a hook runs the tests, git also points at the repository of that hook.
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    return Origin(tmp_path)


@pytest.fixture
def signed_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A machine where nobody is signed in to Claude, so that no test costs money."""
    for name in [
        name for name in os.environ if name.startswith(("ANTHROPIC", "CLAUDE"))
    ]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "not a real key")
