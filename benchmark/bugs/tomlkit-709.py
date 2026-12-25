from enum import Enum

import tomlkit


class Color(str, Enum):
    RED = "red"


def test_an_enum_of_strings_keeps_its_value():
    assert tomlkit.dumps({"color": Color.RED}) == 'color = "red"\n'
