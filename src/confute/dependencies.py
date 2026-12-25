"""Reads what a project depends on.

The network is on while these packages are installed, so nothing of the pull request may
run at that moment. uv has a switch for that, but "--no-binary" in a list makes an
exception from it. So a list never goes to uv as it is. Packages and the addresses of
indexes go through, and other options stay behind or stop the review.
"""

import re
import tomllib
from collections.abc import Iterator
from pathlib import Path

from confute.errors import ReadableError

LARGEST = 1_000_000  # characters

# Options about how to install something, which is not for the project to decide. They
# are left out. Any other option says what to install or where it comes from, so
# leaving that out could bring in the wrong package.
_LEFT_OUT = {
    "--no-binary",
    "--only-binary",
    "--pre",
    "--prefer-binary",
    "--require-hashes",
    "--trusted-host",
    "--use-feature",
}
_OPTION = re.compile(r"(--?[a-z-]+)(?:[\s=]\s*(.*))?")
_ADDRESS = re.compile(r"https://\S+")
_PACKAGE = re.compile(r"\w.*", re.ASCII)
_HASH = re.compile(r"\s--hash[ =]\S+")


class DependencyError(ReadableError): ...


def read_dependencies(code: Path) -> tuple[list[str], list[str]]:
    """What to install, and what limits the versions of it."""
    code = code.resolve()
    wanted: list[str] = []
    limits: list[str] = []
    text = _in_pyproject(code / "pyproject.toml")
    if text is None:
        text = _read(code / "requirements.txt")
    todo = [(text, code, wanted)]
    seen = set()
    while todo:
        text, folder, found = todo.pop()
        for line in _lines(text):
            option = _OPTION.fullmatch(line)
            name, value = option.groups("") if option else ("", "")
            value = value.strip("\"'")
            match name:
                case "-r" | "--requirement" | "-c" | "--constraint":
                    file = _other_list(value, folder, code)
                    into = found if name in ("-r", "--requirement") else limits
                    visit = (file, into is limits)
                    if visit not in seen:  # two lists can name each other
                        seen.add(visit)
                        todo.append((_read(file), file.parent, into))
                case (
                    "-i" | "--index-url" | "--extra-index-url" | "-f" | "--find-links"
                ) if _ADDRESS.fullmatch(value):
                    wanted.append(f"{name} {value}")
                case "" if _PACKAGE.fullmatch(line):
                    package = re.split(r"\s-", line)[0].rstrip()
                    found.append(package + "".join(_HASH.findall(line)))
                case _ if name not in _LEFT_OUT:
                    raise DependencyError(
                        "Confute only installs finished packages from an index, so it"
                        f" stops at this line in the list of dependencies: {line:.100}"
                    )
    return wanted, limits


def _other_list(name: str, folder: Path, code: Path) -> Path:
    file = (folder / name).resolve()
    if not file.is_relative_to(code) or not file.is_file():
        raise DependencyError(
            f"The dependencies are also listed in {name:.100}, and that is not a file"
            " in the repository."
        )
    return file


def _lines(text: str) -> Iterator[str]:
    text = text.replace("\0", "")  # no name of a file can have one
    text = re.sub(r"(^|[ \t])#.*", "", text, flags=re.MULTILINE)
    # A backslash at the end of a line means that it goes on in the next one.
    for line in text.replace("\\\n", " ").splitlines():
        if line.strip():
            yield line.strip()


def _read(file: Path) -> str:
    if not file.is_file():
        return ""
    try:
        with file.open(encoding="utf-8-sig") as opened:
            text = opened.read(LARGEST + 1)
    except UnicodeDecodeError as error:
        raise DependencyError(f"{file.name} is not saved as UTF-8.") from error
    if len(text) > LARGEST:
        raise DependencyError(f"{file.name} is too long for a list of dependencies.")
    return text


def _in_pyproject(pyproject: Path) -> str | None:
    try:
        names = tomllib.loads(_read(pyproject))["project"]["dependencies"]
        return "\n".join(map(str, names))
    except ValueError, KeyError, TypeError, RecursionError:
        return None
