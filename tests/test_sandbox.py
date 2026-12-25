import subprocess
from pathlib import Path
from secrets import token_hex
from time import monotonic, sleep
from typing import Any

import pytest
from conftest import SECRETS, needs_docker

from confute import sandbox as sandbox_module
from confute.sandbox import Sandbox, SandboxError

SHOP = """
import os

NAME = "Corner shop"
PRICES = {"rice": 900}


class Shelf: ...


def price(name):
    return PRICES[name]


def give_up():
    os._exit(0)
"""
IMPORTS = "import os, pytest, shop, subprocess, sys, threading, time\n"
CHECKOUT_COUNTER = """
import pytest


@pytest.fixture
def counter():
    yield
    raise ValueError("still open")
"""


@pytest.fixture(scope="module")
def code(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("shop") / "code"
    folder.mkdir()
    (folder / "shop.py").write_text(SHOP)
    # Only the sandbox itself should stop a test from changing these.
    folder.chmod(0o777)
    (folder / "shop.py").chmod(0o666)
    return folder


@pytest.fixture(scope="module")
def sandbox(code: Path) -> Sandbox:
    return Sandbox(code)


@needs_docker
@pytest.mark.parametrize(
    ("line", "outcome", "error"),
    [
        ("assert shop.price('rice') == 900", "passed", ""),
        ("assert shop.price('rice') == 800", "failed", "assert 900 == 800"),
        ("pytest.raises(ValueError, shop.price, 'rice')", "failed", "DID NOT RAISE"),
        ("shop.price('yam')", "failed", "KeyError: 'yam'"),
        ("shop.total()", "missing", "no attribute 'total'"),
        ("shop.Shelf().total()", "missing", "no attribute 'total'"),
        ("shop.Shelf.total()", "missing", "no attribute 'total'"),
        ("shop.price('rice', tax=1)", "missing", "unexpected keyword argument"),
        ("shop.price('rice', 1)", "missing", "takes 1 positional argument"),
        # Here the code is there, and what it gave back is not what the test needs.
        ("shop.price('rice').amount", "failed", "no attribute 'amount'"),
        ("shop.price('rice')['amount']", "failed", "not subscriptable"),
        ("int(shop.NAME)", "failed", "invalid literal"),
        ("shop.os.amount", "failed", "no attribute 'amount'"),
        ("pytest.skip('not today')", "skipped", ""),
        ("shop.give_up()", "crashed", ""),
        ("assert 'x' * 500_000 == ''", "failed", "assert 'xxx"),
    ],
)
def test_says_what_happened(
    sandbox: Sandbox, line: str, outcome: str, error: str
) -> None:
    run = sandbox.run(f"{IMPORTS}\n\ndef test_it():\n    {line}\n")

    assert run.outcome == outcome
    assert error in run.error
    assert run.tests == 1


@needs_docker
def test_a_name_that_cannot_be_imported_is_missing(sandbox: Sandbox) -> None:
    run = sandbox.run("from shop import total\n\n\ndef test_it():\n    total()\n")

    assert run.outcome == "missing"
    assert "cannot import name 'total'" in run.error


@needs_docker
@pytest.mark.parametrize(
    ("line", "error"),
    [("assert 1 == 2", "assert 1 == 2"), ("assert True", "still open")],
)
def test_the_first_error_counts(sandbox: Sandbox, line: str, error: str) -> None:
    run = sandbox.run(f"{CHECKOUT_COUNTER}\n\ndef test_it(counter):\n    {line}\n")

    assert run.outcome != "passed"
    assert error in run.error


@needs_docker
def test_counts_the_tests(sandbox: Sandbox) -> None:
    assert sandbox.run("def test_a(): ...\n\n\ndef test_b(): ...\n").tests == 2
    assert sandbox.run("").tests == 0


@needs_docker
@pytest.mark.parametrize(
    "check",
    [
        # The table of routes has a heading and nothing below it.
        "assert len(open('/proc/net/route').readlines()) == 1",
        "assert os.getuid() != 0",
        "assert 'CapBnd:\\t0000000000000000\\n' in open('/proc/self/status').read()",
        "assert 'NoNewPrivs:\\t1\\n' in open('/proc/self/status').read()",
        "assert 'secret' not in str(os.environ)",
        "pytest.raises(OSError, open, '/code/shop.py', 'a').match('Read-only')",
        "pytest.raises(OSError, open, '/code/new.py', 'w').match('Read-only')",
        "pytest.raises(OSError, open, '/var/tmp/new', 'w').match('Read-only')",
    ],
)
def test_is_locked_down(
    sandbox: Sandbox, monkeypatch: pytest.MonkeyPatch, check: str
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "secret")

    run = sandbox.run(f"{IMPORTS}\n\ndef test_it():\n    {check}\n")

    assert (run.outcome, run.error) == ("passed", "")


@needs_docker
@pytest.mark.parametrize(
    "line",
    [
        "open(os.path.expanduser('~/notes'), 'w').close()",
        "subprocess.run([sys.executable, '-c', 'import shop'], cwd='/', check=True)",
        "os.fork() or time.sleep(60)",
        "threading.Thread(target=time.sleep, args=[60]).start()",
    ],
)
def test_ordinary_code_can_do_ordinary_things(sandbox: Sandbox, line: str) -> None:
    started = monotonic()

    run = sandbox.run(f"{IMPORTS}\n\ndef test_it():\n    {line}\n")

    assert (run.outcome, run.error) == ("passed", "")
    assert monotonic() - started < 30  # whatever is still running is cut short


@needs_docker
@pytest.mark.parametrize(
    ("greed", "outcome"),
    [
        ("while True: pass", "timed out"),
        ("b'x' * 2_000_000_000", "crashed"),
        ("while True: os.write(3, b'x' * 65_536)", "crashed"),
        ("while os.fork(): pass\n    time.sleep(60)", "failed"),
        ("open('/tmp/big', 'wb').write(b'x' * 100_000_000)", "failed"),
    ],
)
def test_stops_code_that_takes_too_much(code: Path, greed: str, outcome: str) -> None:
    sandbox = Sandbox(code, seconds=5)

    run = sandbox.run(f"{IMPORTS}\n\ndef test_it():\n    {greed}\n")

    assert run.outcome == outcome


@needs_docker
@pytest.mark.parametrize("test", ["\0", "#" * 200_000])
def test_refuses_a_test_that_docker_would_choke_on(sandbox: Sandbox, test: str) -> None:
    with pytest.raises(SandboxError, match="plain text"):
        sandbox.run(test)


def is_gone(name: str) -> bool:
    command = ["docker", "ps", "--all", "--quiet", f"--filter=name={name}"]
    for _ in range(20):
        if subprocess.check_output(command) == b"":
            return True
        sleep(0.5)
    return False


@needs_docker
def test_leaves_no_container_behind(
    sandbox: Sandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = token_hex(8)
    monkeypatch.setattr("confute.sandbox.token_hex", lambda _: name)

    sandbox.run("def test_it(): ...\n")

    assert is_gone(name)


@needs_docker
def test_a_forgotten_container_ends_by_itself(
    code: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = token_hex(8)
    monkeypatch.setattr("confute.sandbox.token_hex", lambda _: name)
    sandbox = Sandbox(code, seconds=2)
    docker = sandbox_module._docker

    def forget(*arguments: str) -> None:
        if arguments[0] != "rm":
            docker(*arguments)

    monkeypatch.setattr("confute.sandbox._docker", forget)

    assert sandbox.run("def test_it():\n    while True: pass\n").outcome == "timed out"

    assert is_gone(name)


@needs_docker
def test_cleans_up_when_a_container_cannot_be_watched(
    sandbox: Sandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = token_hex(8)
    monkeypatch.setattr("confute.sandbox.token_hex", lambda _: name)
    start = subprocess.Popen

    def refuse(command: list[str], **options: Any) -> Any:
        if command[1] == "start":
            raise OSError("Too many open files")
        return start(command, **options)

    monkeypatch.setattr(subprocess, "Popen", refuse)

    with pytest.raises(SandboxError, match="Too many open files"):
        sandbox.run("def test_it(): ...\n")

    monkeypatch.undo()
    assert is_gone(name)


@needs_docker
def test_files_of_the_project_do_not_get_in_the_way(tmp_path: Path) -> None:
    code = tmp_path / "code"
    code.mkdir()
    for name in ("json.py", "conftest.py"):
        (code / name).write_text("raise RuntimeError\n")
    (code / "pytest.ini").write_text("[pytest]\naddopts = --nonsense\n")
    # Next to a pyproject.toml, requirements.txt is usually for the developers.
    (code / "pyproject.toml").write_text("[project]\ndependencies = []\n")
    (code / "requirements.txt").write_text("no-such-package-for-confute\n")

    assert Sandbox(code).run("def test_it(): ...\n").outcome == "passed"


PYPROJECT = """
[project]
name = "corner-shop"
dynamic = ["version"]
dependencies = ["pytest-timeout"]
"""
TEST_WITH_PYPROJECT = """
from importlib.metadata import version

import pytest_timeout, shop


def test_it(pytestconfig):
    assert version("corner-shop") == "0"
    # Plugins of the project stay out of the run.
    assert not pytestconfig.pluginmanager.hasplugin("timeout")
"""


@needs_docker
def test_installs_what_pyproject_lists(tmp_path: Path) -> None:
    code = tmp_path / "code"
    (code / "src").mkdir(parents=True)
    (code / "src" / "shop.py").touch()
    (code / "pyproject.toml").write_text(PYPROJECT)

    run = Sandbox(code).run(TEST_WITH_PYPROJECT)

    assert (run.outcome, run.error) == ("passed", "")


@needs_docker
def test_installs_what_the_requirements_files_list(tmp_path: Path) -> None:
    code = tmp_path / "code"
    (code / "requirements").mkdir(parents=True)
    (code / "requirements" / "base.txt").write_text("idna\n")
    (code / "constraints.txt").write_text("idna<4\n")
    (code / "pyproject.toml").write_text("[tool.ruff]\n")
    (code / "requirements.txt").write_text(
        "-r requirements/base.txt\n-c constraints.txt"
    )

    run = Sandbox(code).run("import idna\n\n\ndef test_it(): ...\n")

    assert (run.outcome, run.error) == ("passed", "")


@needs_docker
@pytest.mark.parametrize("exception", ["", "--no-binary docopt"])
def test_refuses_a_package_that_runs_code_to_install_itself(
    tmp_path: Path, exception: str
) -> None:
    (tmp_path / "requirements.txt").write_text(f"{exception}\ndocopt==0.6.2\n")

    with pytest.raises(SandboxError, match=r"docopt.*no usable wheels"):
        Sandbox(tmp_path)


@needs_docker
def test_says_why_a_container_does_not_start(
    sandbox: Sandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("confute.sandbox._LOCKED", ("--entrypoint=/nowhere",))

    with pytest.raises(SandboxError, match="/nowhere"):
        sandbox.run("def test_it(): ...\n")


FAKE_DOCKER = """\
#!/bin/sh
env >> "$LOG"
if [ "$1" = start ]; then exec sleep "$SLEEP"; fi
for word; do
  case "$word" in --iidfile=*) echo image > "${word#*=}" ;; esac
done
"""


@pytest.fixture
def fake_docker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "docker").write_text(FAKE_DOCKER)
    (tmp_path / "docker").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setenv("LOG", str(tmp_path / "log"))
    monkeypatch.setenv("SLEEP", "0")
    return tmp_path


def test_does_not_wait_for_a_docker_that_hangs(
    fake_docker: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("confute.sandbox.PATIENCE", 1)
    monkeypatch.setenv("SLEEP", "60")
    started = monotonic()

    run = Sandbox(fake_docker, seconds=1).run("def test_it(): ...\n")

    assert run.outcome == "timed out"
    assert monotonic() - started < 30


def test_docker_never_sees_a_token_or_a_key(
    fake_docker: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in SECRETS:
        monkeypatch.setenv(name, "secret")

    Sandbox(fake_docker).run("def test_it(): ...\n")

    calls = (fake_docker / "log").read_text()
    assert calls.count("LOG=") == 4  # build, create, start and rm
    assert "secret" not in calls


def test_says_when_docker_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))

    with pytest.raises(SandboxError, match="not installed"):
        Sandbox(tmp_path)
