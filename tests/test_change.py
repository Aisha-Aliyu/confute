import os
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Origin

from confute.change import Change, Touched, Use, find_uses, read_change
from confute.checkout import check_out
from confute.pull_request import PullRequestRef
from confute.python_file import LARGEST

REF = PullRequestRef("amina", "shop", 7)

SHOP = '''\
"""A small shop."""


class Cart:
    """What someone is about to buy."""

    size = 0

    def add(self, price):
        self.size += 1

    def total(self):
        return 0


def pay(cart):
    return cart.total()
'''

type Compare = Callable[[dict[str, str], dict[str, str]], Change]


@pytest.fixture
def compare(origin: Origin) -> Compare:
    def commit_and_compare(before: dict[str, str], after: dict[str, str]) -> Change:
        with check_out(REF, origin.commit(before), origin.commit(after)) as code:
            return read_change(code)

    return commit_and_compare


def test_tells_added_changed_and_removed_apart(compare: Compare) -> None:
    new_shop = SHOP.replace("return 0", "return self.size").replace(
        "def add(self, price):", "def put(self, price):"
    )

    change = compare({"shop.py": SHOP}, {"shop.py": new_shop + "\n\nTAX = 5\n"})

    assert change.touched == [
        Touched("shop.py", 1, "", "changed"),
        Touched("shop.py", 9, "Cart.add", "removed"),
        Touched("shop.py", 9, "Cart.put", "added"),
        Touched("shop.py", 12, "Cart.total", "changed"),
    ]


def test_comments_documentation_and_formatting_do_not_count(compare: Compare) -> None:
    new_shop = (
        SHOP.replace("A small shop.", "A shop.")
        .replace("What someone is about to buy.", "A basket.")
        .replace(
            "self.size += 1", "self.size += (\n            1  # one more\n        )"
        )
    )

    assert compare({"shop.py": SHOP}, {"shop.py": new_shop}) == Change([], [])


def test_a_class_that_is_new_or_gone_is_listed_once(compare: Compare) -> None:
    change = compare({"shop.py": SHOP}, {"shop.py": SHOP.replace("Cart", "Basket")})

    assert change.touched == [
        Touched("shop.py", 4, "Cart", "removed"),
        Touched("shop.py", 4, "Basket", "added"),
    ]


def test_a_renamed_file_lists_only_what_changed_inside(compare: Compare) -> None:
    pay = "\n\ndef pay(cart):\n    return cart.total()\n"
    give = "\n\ndef give(cart):\n    return 0\n"
    after = {"shop/cart.py": SHOP.replace("return 0", "return 1").replace(pay, give)}

    assert compare({"shop.py": SHOP}, after).touched == [
        Touched("shop/cart.py", 12, "Cart.total", "changed"),
        Touched("shop.py", 16, "pay", "removed"),
        Touched("shop/cart.py", 16, "give", "added"),
    ]


def test_a_file_that_stops_being_python_is_gone(compare: Compare) -> None:
    code = "def pay(): ...\n"

    assert compare({"shop.py": code}, {"shop.txt": code}).touched == [
        Touched("shop.py", 1, "pay", "removed")
    ]


def test_reads_files_that_are_new_or_gone(compare: Compare) -> None:
    before = {"old.py": "def pay(): ...\n", "README.md": "Shop\n"}
    after = {"new.py": "import os\n\n\ndef refund(): ...\n", "empty.py": ""}

    assert compare(before, after).touched == [
        Touched("new.py", 1, "", "changed"),
        Touched("new.py", 4, "refund", "added"),
        Touched("old.py", 1, "pay", "removed"),
    ]


def test_a_function_changes_with_the_functions_inside_it(compare: Compare) -> None:
    before = (
        "def retry(call):\n"
        "    if call:\n"
        "        def again():\n"
        "            'Call it.'\n"
        "            return call()\n"
        "    return again\n"
    )
    new_code = compare({"shop.py": before}, {"shop.py": before.replace("call()", "1")})
    new_words = compare({"shop.py": before}, {"shop.py": before.replace("it.", "It.")})

    assert new_code.touched == [Touched("shop.py", 1, "retry", "changed")]
    assert new_words.touched == []


@pytest.mark.parametrize(
    "start",
    [
        "if RETRY:\n",
        "if RETRY: ...\nelse:\n",
        "try: ...\nexcept RETRY:\n",
        "try: RETRY\nfinally:\n",
        "match RETRY:\n  case 0:\n",
    ],
)
def test_a_condition_and_the_function_under_it_change_apart(
    start: str, compare: Compare
) -> None:
    before = f"{start}    def pay(): return 1\n"
    new_code = compare({"shop.py": before}, {"shop.py": before.replace("1", "2")})
    new_rule = compare({"shop.py": before}, {"shop.py": before.replace("RE", "")})

    assert [item.name for item in new_code.touched] == ["pay"]
    assert [item.name for item in new_rule.touched] == [""]


def test_a_property_and_its_setter_share_one_entry(compare: Compare) -> None:
    getter = "class Cart:\n    @property\n    def size(self): ...\n"
    setter = "\n    @size.setter\n    def size(self, value): ...\n"

    assert compare({"shop.py": getter}, {"shop.py": getter + setter}).touched == [
        Touched("shop.py", 2, "Cart.size", "changed")
    ]


def test_reports_the_files_it_could_not_read(compare: Compare) -> None:
    after = {"shop.py": "def pay(:\n", "ok.py": "def pay(): ...\n"}

    change = compare({"shop.py": SHOP}, after)

    assert change.skipped == ["shop.py"]
    assert [item.path for item in change.touched] == ["ok.py"]


def uses_of(item: Touched, folder: Path, files: dict[str, str]) -> list[Use]:
    for path, text in files.items():
        file = folder / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
    return find_uses(folder, [item])[item]


def test_lists_uses_with_the_nearest_folder_first(tmp_path: Path) -> None:
    pay = Touched("shop/till.py", 1, "pay", "changed")

    assert uses_of(
        pay,
        tmp_path,
        {
            "admin/report.py": "import shop.till\nshop.till.pay()\n",
            "shop/till.py": "def pay():\n    pay()\n\n\ndef open():\n    pay()\n",
            "shop/web.py": "from shop.till import pay\n\nif pay() or pay(): ...\n",
        },
    ) == [
        Use("shop/till.py", 6, "open"),  # but not line 2, where pay calls itself
        Use("shop/web.py", 3, ""),
        Use("admin/report.py", 2, ""),
    ]


@pytest.mark.parametrize(
    ("name", "lines"),
    [
        ("Cart", [3, 4]),
        ("Cart.__init__", [3, 4]),  # runs whenever the class is called
        ("Cart.total", [5]),  # a method, so the total on line 6 is something else
        ("total", [5, 6]),
        ("Cart.__len__", [7]),  # len(cart) calls it as well, without naming it
        ("café", [8]),
        ("", []),
    ],
)
def test_knows_what_each_kind_goes_by(
    name: str, lines: list[int], tmp_path: Path
) -> None:
    text = (
        "from shop import Cart, total\n"
        "\n"
        "cart = Cart()\n"
        "other: Cart = cart\n"
        "cart.total()\n"
        "total(len(cart))\n"
        "cart.__len__()\n"
        "café()\n"
    )

    uses = uses_of(Touched("shop.py", 1, name, "changed"), tmp_path, {"web.py": text})

    assert [use.line for use in uses] == lines


@pytest.mark.parametrize(
    ("name", "source"),
    [
        ("café", "# coding: latin-1\ncafé()\n".encode("latin-1")),
        ("find", "\ufb01nd()\n".encode()),  # one letter that Python reads as f and i
    ],
)
def test_finds_a_name_however_it_is_written(
    name: str, source: bytes, tmp_path: Path
) -> None:
    (tmp_path / "web.py").write_bytes(source)
    item = Touched("shop.py", 1, name, "changed")

    assert [use.path for use in find_uses(tmp_path, [item])[item]] == ["web.py"]


def test_an_import_counts_once_the_name_is_gone(tmp_path: Path) -> None:
    files = {"web.py": "from shop import pay\n"}

    assert uses_of(Touched("shop.py", 1, "pay", "changed"), tmp_path, files) == []
    assert uses_of(Touched("shop.py", 1, "pay", "removed"), tmp_path, files) == [
        Use("web.py", 1, "")
    ]


def test_steps_over_what_is_not_a_python_file(tmp_path: Path) -> None:
    (tmp_path / "folder.py").mkdir()
    (tmp_path / "huge.py").touch()
    os.truncate(tmp_path / "huge.py", 2**40)  # 1 TB on paper, nothing on disk
    files = {
        "broken.py": "pay(\n",
        "large.py": "pay()\n" + "#" * LARGEST,
        "web/page.py": "pay()\n",
    }

    assert uses_of(Touched("shop.py", 1, "pay", "changed"), tmp_path, files) == [
        Use("web/page.py", 1, "")
    ]
