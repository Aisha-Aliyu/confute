import argparse
from pathlib import Path

import pytest

from confute.python_file import (
    LARGEST,
    Definition,
    Mention,
    NotPythonError,
    PythonFile,
    same_code,
)

SHOP = b"""\
import functools

LIMIT = 10


class Cart:
    size = 0

    @functools.cache
    @functools.wraps(len)
    def total(self):
        def add(a, b):
            return a + b

        return add(1, 2)

    class Line:
        async def price(self): ...


if LIMIT:
    def checkout(): ...
"""


def test_lists_classes_methods_and_functions_in_file_order() -> None:
    found = PythonFile(SHOP).definitions[1:]  # the first is the file itself
    assert [(item.name, item.first, item.last) for item in found] == [
        ("Cart", 6, 18),
        ("Cart.total", 9, 15),  # starts at its first decorator
        ("Cart.Line", 17, 18),
        ("Cart.Line.price", 18, 18),
        ("checkout", 22, 22),
    ]


@pytest.mark.parametrize(
    ("line", "name"),
    [
        (3, ""),
        (7, "Cart"),
        (9, "Cart.total"),
        (13, "Cart.total"),  # inside add, which is part of total
        (16, "Cart"),
        (18, "Cart.Line.price"),
        (20, ""),
    ],
)
def test_finds_the_innermost_definition(line: int, name: str) -> None:
    assert PythonFile(SHOP).definition_at(line).name == name


def test_the_fast_search_agrees_with_the_obvious_one() -> None:
    source = Path(argparse.__file__).read_bytes()
    file = PythonFile(source)

    def look_at_all_of_them(line: int) -> Definition:
        around = [item for item in file.definitions if item.first <= line <= item.last]
        return min(around, key=lambda item: item.last - item.first)

    for line in range(1, source.count(b"\n") + 1):
        assert file.definition_at(line) == look_at_all_of_them(line)


def test_finds_where_a_name_is_used_or_imported() -> None:
    file = PythonFile(
        b"from shop import total\n"
        b"total = total(1)\n"
        b"cart = (\n"
        b"    make_cart()\n"
        b"    .total\n"
        b")\n"
        b"subtotal = 'total'\n"
        b"cart.total = 3\n"  # goes through the setter if total is a property
    )

    assert sorted(file.mentions({"total"}), key=lambda found: found.line) == [
        Mention("total", 1, "import"),
        Mention("total", 2, "name"),
        Mention("total", 5, "attribute"),
        Mention("total", 8, "attribute"),
    ]


@pytest.mark.parametrize(
    "source",
    [
        b"def broken(:\n",
        b"x = 1\x00\n",
        b"# coding: no-such-encoding\n",
        b"x = " + b"-" * 100_000 + b"1\n",
        b"x = " + b"1+" * 400_000 + b"1\n",
        b"#" * (LARGEST + 1),
    ],
    ids=["syntax", "null byte", "encoding", "deep", "deeper", "large"],
)
def test_refuses_what_it_cannot_read(source: bytes) -> None:
    with pytest.raises(NotPythonError):
        PythonFile(source)


def test_keeps_quiet_about_code_that_python_would_warn_about() -> None:
    assert len(PythonFile(b"def pattern(): return '\\d'\n").definitions) == 2


def test_respects_the_encoding_a_file_declares() -> None:
    file = PythonFile("# coding: latin-1\ndef café(): ...\n".encode("latin-1"))
    assert file.definitions[1].name == "café"


def test_code_too_deep_to_compare_counts_as_different() -> None:
    deep = PythonFile(b"x = " + b"1 + " * 900 + b"1").definitions[0]
    assert not same_code(deep, deep)
