from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Origin

from confute.change import Change, Touched, Use, find_uses, read_change
from confute.checkout import check_out
from confute.pull_request import PullRequestRef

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

    assert compare({"shop.py": SHOP}, {"shop.py": new_shop}).touched == []


def test_a_class_that_is_new_or_gone_is_listed_once(compare: Compare) -> None:
    change = compare({"shop.py": SHOP}, {"shop.py": SHOP.replace("Cart", "Basket")})

    assert change.touched == [
        Touched("shop.py", 4, "Cart", "removed"),
        Touched("shop.py", 4, "Basket", "added"),
    ]


def test_a_renamed_file_lists_only_what_changed_inside(compare: Compare) -> None:
    after = {"shop/cart.py": SHOP.replace("return 0", "return 1")}

    assert compare({"shop.py": SHOP}, after).touched == [
        Touched("shop/cart.py", 12, "Cart.total", "changed")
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
    before = "def retry(call):\n    def again(): return call()\n    return again\n"

    change = compare({"shop.py": before}, {"shop.py": before.replace("call()", "1")})

    assert change.touched == [Touched("shop.py", 1, "retry", "changed")]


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


def test_an_import_counts_once_the_name_is_gone(tmp_path: Path) -> None:
    files = {"web.py": "from shop import pay\n"}

    assert uses_of(Touched("shop.py", 1, "pay", "changed"), tmp_path, files) == []
    assert uses_of(Touched("shop.py", 1, "pay", "removed"), tmp_path, files) == [
        Use("web.py", 1, "")
    ]


def test_steps_over_what_is_not_a_python_file(tmp_path: Path) -> None:
    (tmp_path / "folder.py").mkdir()
    files = {"broken.py": "pay(\n", "web/page.py": "pay()\n"}

    assert uses_of(Touched("shop.py", 1, "pay", "changed"), tmp_path, files) == [
        Use("web/page.py", 1, "")
    ]
