from collections.abc import Iterable, Iterator, Set
from dataclasses import dataclass
from pathlib import Path
from posixpath import commonpath
from typing import Literal

from confute.checkout import Checkout
from confute.python_file import (
    LARGEST,
    Definition,
    NotPythonError,
    PythonFile,
    same_code,
    words,
)


@dataclass(frozen=True, slots=True)
class Touched:
    """A class, method or function that the change added, changed or removed."""

    path: str
    line: int  # in the old version if it was removed, otherwise in the new one
    name: str  # empty for the code outside all of them
    status: Literal["added", "changed", "removed"]

    @property
    def known_as(self) -> str:
        """The name that other code writes to use this."""
        around, _, short = self.name.rpartition(".")
        if short in {"__init__", "__new__", "__post_init__"}:
            return around.rpartition(".")[2]  # these run when the class is called
        return short


@dataclass(frozen=True, slots=True)
class Use:
    path: str
    line: int
    inside: str  # empty for code outside any class or function


@dataclass(frozen=True, slots=True)
class Change:
    touched: list[Touched]
    skipped: list[str]  # changed files that could not be read as Python


def read_change(checkout: Checkout) -> Change:
    touched: list[Touched] = []
    skipped: list[str] = []
    for old_path, new_path in _changed_files(checkout):
        try:
            before = PythonFile(_source(checkout.before / old_path))
            after = PythonFile(_source(checkout.after / new_path))
        except NotPythonError:
            skipped.append(new_path)
        else:
            found = _compare(old_path, new_path, before, after)
            touched += sorted(found, key=lambda item: item.line)
    return Change(touched, skipped)


def find_uses(folder: Path, touched: Iterable[Touched]) -> dict[Touched, list[Use]]:
    """Find where the names of what was touched appear, nearest first.

    What a name refers to is only settled when the code runs, so this matches names.
    It can list a method of another class that happens to share the name.
    """
    uses: dict[Touched, set[Use]] = {item: set() for item in touched}
    wanted: dict[str, list[Touched]] = {}
    for item in uses:
        if item.known_as:
            wanted.setdefault(item.known_as, []).append(item)
    for path, file in _files_with(wanted.keys(), folder):
        for mention in file.mentions(wanted.keys()):
            use = Use(path, mention.line, file.definition_at(mention.line).name)
            for item in wanted[mention.name]:
                if _is_use(item, use, mention.kind):
                    uses[item].add(use)
    return {item: _nearest_first(item, found) for item, found in uses.items()}


def _files_with(names: Set[str], folder: Path) -> Iterator[tuple[str, PythonFile]]:
    """The files that contain at least one of the names.

    Splitting text into words is far cheaper than parsing it. It rules out most
    files, and takes as long for a thousand names as it does for one.
    """
    for file in folder.rglob("*.py"):
        source = _source(file)
        try:
            if names.isdisjoint(words(source)):
                continue
            python = PythonFile(source)
        except NotPythonError:
            continue
        yield file.relative_to(folder).as_posix(), python


def _is_use(item: Touched, use: Use, kind: str) -> bool:
    if (use.path, use.inside) == (item.path, item.name):
        return False  # a function that calls itself
    if kind == "import":
        return item.status == "removed"  # any other change leaves imports working
    is_method = item.name.endswith(f".{item.known_as}")
    return kind == "attribute" or not is_method


def _nearest_first(item: Touched, uses: Iterable[Use]) -> list[Use]:
    """Start with the folder it is in, since what breaks first tends to live there."""

    def order(use: Use) -> tuple[int, str, int]:
        return -len(commonpath([item.path, use.path])), use.path, use.line

    return sorted(uses, key=order)


def _changed_files(checkout: Checkout) -> Iterator[tuple[str, str]]:
    """The path of each Python file before and after. They differ if it was renamed."""
    listing = checkout.diff("--name-status", "--find-renames", "-z", "--", "*.py")
    fields = iter(listing.split("\0")[:-1])
    for status in fields:
        old_path = next(fields)
        yield old_path, next(fields) if status.startswith("R") else old_path


def _source(file: Path) -> bytes:
    """What is in a file. An added or removed one has nothing on the other side."""
    if not file.is_file():
        return b""
    with file.open("rb") as opened:
        return opened.read(LARGEST + 1)  # enough to see that it is too large


def _compare(
    old_path: str, new_path: str, before: PythonFile, after: PythonFile
) -> Iterator[Touched]:
    old, new = _by_name(before), _by_name(after)
    for name, found in (old | new).items():
        line = found[0].first
        around = name.rpartition(".")[0]
        if name in old and name in new:
            if not _same(old[name], new[name]):
                yield Touched(new_path, line, name, "changed")
        # A new class is listed once, and not once more for each of its methods.
        elif around in old and around in new:
            if name in new:
                yield Touched(new_path, line, name, "added")
            else:
                yield Touched(old_path, line, name, "removed")


def _same(old: list[Definition], new: list[Definition]) -> bool:
    return len(old) == len(new) and all(
        same_code(one, other) for one, other in zip(old, new, strict=True)
    )


def _by_name(file: PythonFile) -> dict[str, list[Definition]]:
    """Several can share a name, like a property and its setter."""
    names: dict[str, list[Definition]] = {}
    for definition in file.definitions:
        names.setdefault(definition.name, []).append(definition)
    return names
