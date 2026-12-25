"""Reads what a project depends on.

The network is on while these packages are installed, so nothing of the pull request may
run at that moment. uv has a switch for that, but "--no-binary" in a list makes an
exception from it. So a list never goes to uv as it is. Packages and the addresses of
indexes go through, and every other option stays behind.
"""

import re
import tomllib
from collections.abc import Iterator
from pathlib import Path

from confute.errors import ReadableError

LARGEST = 1_000_000  # characters

_OTHER_LIST = re.compile(r"(-r|--requirement|-c|--constraint)[ =]*(.+)")
_INDEX = re.compile(r"(-i|--(extra-)?index-url|-f|--find-links)[ =]*https://\S+")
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
            if other := _OTHER_LIST.fullmatch(line):
                file = (folder / other[2]).resolve()
                if not file.is_relative_to(code) or not file.is_file():
                    raise DependencyError(
                        f"The dependencies are also listed in {other[2]:.100}, and that"
                        " is not a file in the repository."
                    )
                into = found if other[1] in ("-r", "--requirement") else limits
                visit = (file, into is limits)
                if visit not in seen:  # two lists can name each other
                    seen.add(visit)
                    todo.append((_read(file), file.parent, into))
            elif _INDEX.fullmatch(line):
                wanted.append(line)
            elif _PACKAGE.fullmatch(line):
                name = re.split(r"\s-", line)[0].rstrip()
                found.append(name + "".join(_HASH.findall(line)))
            elif not line.startswith("-") or line.startswith(("-e", "--editable")):
                raise DependencyError(
                    "Confute only installs finished packages, so it has to stop at"
                    f" this line in the list of dependencies: {line:.100}"
                )
    return wanted, limits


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
            return opened.read(LARGEST)
    except UnicodeDecodeError as error:
        raise DependencyError(f"{file.name} is not saved as UTF-8.") from error


def _in_pyproject(pyproject: Path) -> str | None:
    try:
        names = tomllib.loads(_read(pyproject))["project"]["dependencies"]
        return "\n".join(map(str, names))
    except ValueError, KeyError, TypeError, RecursionError:
        return None
