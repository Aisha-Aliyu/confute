import ast
import warnings
from bisect import bisect_right
from collections.abc import Iterator, Set
from copy import copy
from dataclasses import dataclass
from sys import maxsize
from typing import Literal

LARGEST = 1_000_000  # bytes. Parsing a hostile file this big can take 1 GB of memory.

_Listed = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef


class NotPythonError(Exception):
    """The file is not valid Python, or it is too large to try."""


@dataclass(frozen=True, slots=True)
class Definition:
    """A class, a method or a function. The file itself counts too, without a name."""

    name: str  # with the classes around it, as in Blueprint.__init__
    first: int
    last: int
    parent: int  # position in the list of whatever is around it
    code: ast.AST  # its own part, without documentation or anything listed separately


@dataclass(frozen=True, slots=True)
class Mention:
    name: str
    line: int
    kind: Literal["import", "name", "attribute"]  # attribute is the run in app.run


class PythonFile:
    """One Python file, read as text. The code in it never runs."""

    def __init__(self, source: bytes) -> None:
        if len(source) > LARGEST:
            raise NotPythonError
        try:
            with warnings.catch_warnings(action="ignore"):
                # Given bytes, ast respects an encoding declared inside the file.
                self._tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
            raise NotPythonError from error
        self.definitions = _definitions(self._tree)
        self._starts = [definition.first for definition in self.definitions]

    def definition_at(self, line: int) -> Definition:
        """The innermost definition around a line."""
        # The last one to start by this line either contains it or has already ended.
        # If it has ended, only the ones around it can still contain the line.
        found = self.definitions[bisect_right(self._starts, line) - 1]
        while line > found.last:
            found = self.definitions[found.parent]
        return found

    def mentions(self, names: Set[str]) -> Iterator[Mention]:
        """Every place that uses or imports one of these names."""
        for node in ast.walk(self._tree):
            match node:
                case ast.Name(id=name, ctx=ast.Load()) if name in names:
                    yield Mention(name, node.lineno, "name")
                case ast.Attribute(attr=name) if name in names:
                    yield Mention(name, node.end_lineno or node.lineno, "attribute")
                case ast.ImportFrom(names=imported):
                    for alias in imported:
                        if alias.name in names:
                            yield Mention(alias.name, alias.lineno, "import")


def same_code(one: ast.AST, other: ast.AST) -> bool:
    """Compare what the code does. Comments and formatting make no difference."""
    try:
        return ast.compare(one, other)
    except RecursionError:
        return False  # nested too deeply to tell, so let someone look at it


def _definitions(tree: ast.Module) -> list[Definition]:
    """Walk the tree depth first, which gives the definitions in file order."""
    found = [Definition("", 1, maxsize, 0, _own_code(tree))]
    todo: list[tuple[ast.AST, int]] = [(child, 0) for child in reversed(tree.body)]
    while todo:
        node, parent = todo.pop()
        if isinstance(node, _Listed):
            around = found[parent].name
            decorators = [decorator.lineno for decorator in node.decorator_list]
            found.append(
                Definition(
                    name=f"{around}.{node.name}" if around else node.name,
                    first=min([node.lineno, *decorators]),
                    last=node.end_lineno or node.lineno,
                    parent=parent,
                    code=_own_code(node),
                )
            )
            if not isinstance(node, ast.ClassDef):
                continue  # whatever is inside a function is part of that function
            parent = len(found) - 1
        children = [(child, parent) for child in ast.iter_child_nodes(node)]
        todo.extend(reversed(children))
    return found


def _own_code(node: _Listed | ast.Module) -> ast.AST:
    body = node.body
    if ast.get_docstring(node, clean=False) is not None:
        body = body[1:]
    if isinstance(node, ast.Module | ast.ClassDef):
        body = [child for child in body if not isinstance(child, _Listed)]
    own = copy(node)
    own.body = body
    return own
