import os
import subprocess
from base64 import b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from confute.errors import ReadableError
from confute.pull_request import PullRequestRef

HOST = "https://github.com"

# What a download may need from the environment. Other variables of git can lead to
# another repository, for example when a hook starts Confute.
_NETWORK = (
    "GIT_ASKPASS",
    "GIT_CONFIG_",
    "GIT_HTTP_",
    "GIT_PROXY_",
    "GIT_SSH",
    "GIT_SSL_",
)
# Git gets the token in another way, and has no use for the key of a model.
_NOT_FOR_GIT = ("ANTHROPIC_", "CLAUDE_", "GIT_", "GITHUB_")


class CheckoutError(ReadableError): ...


@dataclass(frozen=True, slots=True)
class Checkout:
    """The code before and after a change, in two folders."""

    before: Path
    after: Path
    commits: tuple[str, str]

    def diff(self, *arguments: str) -> str:
        return _git(self.after, "diff", *self.commits, *arguments)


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
            environment=_for_the_network(token),
        )
        for name, commit in ("before", before), ("after", after):
            _git(repository, "worktree", "add", "--quiet", f"../{name}", commit)
        yield Checkout(root / "before", root / "after", (before, after))


def _for_the_network(token: str) -> dict[str, str]:
    """An environment with your own settings, which may name a proxy."""
    environment = {
        name: value
        for name, value in os.environ.items()
        if name.startswith(_NETWORK) or not name.startswith(_NOT_FOR_GIT)
    }
    environment["GIT_TERMINAL_PROMPT"] = "0"  # fail instead of asking for a password
    if token:
        # Not on the command line, where other users of the machine could read it.
        login = b64encode(f"x-access-token:{token}".encode()).decode()
        environment |= {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"http.{HOST}/.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {login}",
        }
    return environment


def _git(
    folder: Path, *arguments: str, environment: dict[str, str] | None = None
) -> str:
    # Links are written as plain files, so none can lead out of the folder. Without
    # the second setting, "café.py" is called "caf\303\251.py".
    settings = ("-c", "core.symlinks=false", "-c", "core.quotePath=false")
    command = ["git", *settings, *arguments]
    if environment is None:
        # No settings of your own. A hook or a filter in them would run on files
        # from the pull request, and could even be one of those files.
        environment = {
            "PATH": os.environ.get("PATH", os.defpath),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        }
    try:
        done = subprocess.run(  # noqa: S603  (a list, so no shell reads it)
            command,
            cwd=folder,
            env=environment,
            umask=0o022,  # the test container reads these files as another user
            capture_output=True,
            timeout=120,
        )
    except FileNotFoundError as error:
        raise CheckoutError("Confute needs git, and it is not installed.") from error
    except subprocess.TimeoutExpired as error:
        raise CheckoutError("git took longer than two minutes.") from error
    if done.returncode != 0:
        reason = done.stderr.decode(errors="replace").strip().splitlines()[-1:]
        raise CheckoutError(f"git {arguments[0]} failed: {' '.join(reason)}")
    return done.stdout.decode(errors="surrogateescape")
