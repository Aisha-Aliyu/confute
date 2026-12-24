import os
import subprocess
from base64 import b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from confute.pull_request import PullRequestRef

HOST = "https://github.com"

# Git sets these for its hooks, and they point at the repository of the hook.
_NOT_OURS = {"GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"}


class CheckoutError(Exception):
    """Something the person running the command can read and act on."""


@dataclass(frozen=True, slots=True)
class Checkout:
    """The code before and after a change, in two folders."""

    before: Path
    after: Path
    commits: tuple[str, str]

    def diff(self, *arguments: str) -> str:
        return _git(self.after, "diff", "--no-ext-diff", *self.commits, *arguments)


@contextmanager
def check_out(
    ref: PullRequestRef, before: str, after: str, token: str = ""
) -> Iterator[Checkout]:
    with TemporaryDirectory(prefix="confute-") as folder:
        root = Path(folder)
        repository = root / "repository"
        _git(root, "init", "--quiet", "--bare", str(repository))
        url = f"{HOST}/{ref.owner}/{ref.repo}.git"
        _git(
            repository,
            *("fetch", "--quiet", "--depth=1", "--no-tags", url, before, after),
            token=token,
        )
        for name, commit in ("before", before), ("after", after):
            _git(repository, "worktree", "add", "--quiet", f"../{name}", commit)
        yield Checkout(root / "before", root / "after", (before, after))


def _git(folder: Path, *arguments: str, token: str = "") -> str:
    environment = {
        name: value for name, value in os.environ.items() if name not in _NOT_OURS
    } | {
        "GIT_TERMINAL_PROMPT": "0",  # fail instead of asking for a password
        "GIT_LFS_SKIP_SMUDGE": "1",  # large files stay where they are
    }
    if token:
        # Not on the command line, where other users of the machine could read it.
        login = b64encode(f"x-access-token:{token}".encode()).decode()
        environment |= {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"http.{HOST}/.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {login}",
        }
    command = [
        "git",
        # Some people have a hook that installs whatever was just checked out.
        *("-c", "core.hooksPath=/dev/null"),
        # Links are written as plain files, so none can lead out of the folder.
        *("-c", "core.symlinks=false"),
        *arguments,
    ]
    try:
        done = subprocess.run(  # noqa: S603  (a list, so no shell reads it)
            command, cwd=folder, env=environment, capture_output=True, timeout=120
        )
    except FileNotFoundError as error:
        raise CheckoutError("Confute needs git, and it is not installed.") from error
    except subprocess.TimeoutExpired as error:
        raise CheckoutError("git took longer than two minutes.") from error
    if done.returncode != 0:
        reason = done.stderr.decode(errors="replace").strip().splitlines()[-1:]
        raise CheckoutError(f"git {arguments[0]} failed: {' '.join(reason)}")
    return done.stdout.decode(errors="surrogateescape")
