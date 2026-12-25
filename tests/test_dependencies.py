from pathlib import Path

import pytest

from confute.dependencies import LARGEST, DependencyError, read_dependencies


def read(folder: Path, files: dict[str, str]) -> tuple[list[str], list[str]]:
    code = folder / "code"
    for name, text in files.items():
        file = code / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(text.encode())
    return read_dependencies(code)


@pytest.mark.parametrize(
    "line",
    [
        "idna",
        "idna == 3.11",
        "httpx[http2]>=0.28,<1; python_version >= '3.10'",
        "idna==3.11 --hash=sha256:aa --hash=sha256:bb",
        "idna @ https://files.example.com/idna-3.11-py3-none-any.whl#sha256=aa",
        "--index-url https://packages.example.com/simple",
        "-f https://packages.example.com/wheels",
    ],
)
def test_keeps_packages_and_where_they_come_from(tmp_path: Path, line: str) -> None:
    assert read(tmp_path, {"requirements.txt": line}) == ([line], [])


@pytest.mark.parametrize("quote", ['"', "'"])
def test_an_address_can_have_quotes(tmp_path: Path, quote: str) -> None:
    line = f"--index-url\t{quote}https://packages.example.com{quote}"

    wanted, _ = read(tmp_path, {"requirements.txt": line})

    assert wanted == ["--index-url https://packages.example.com"]


@pytest.mark.parametrize(
    "text",
    [
        "--no-binary docopt\ndocopt",
        "docopt --no-binary docopt",
        "docopt\t--no-binary=docopt",
        "docopt \\\n--no-binary docopt",
        "docopt\r--no-binary docopt",
        "docopt\u2028--no-binary docopt",
        "docopt\u00a0--no-binary docopt",
        "docopt\n--no\0-binary docopt",
        "--pre\n--require-hashes\n--trusted-host example.com\ndocopt",
        "docopt  # a comment\n# --no-binary docopt \\\n",
    ],
)
def test_leaves_every_other_option_behind(tmp_path: Path, text: str) -> None:
    assert read(tmp_path, {"requirements.txt": text}) == (["docopt"], [])


def test_an_option_in_pyproject_stays_behind_as_well(tmp_path: Path) -> None:
    pyproject = '[project]\ndependencies = ["docopt\\n--no-binary docopt", "idna"]'

    assert read(tmp_path, {"pyproject.toml": pyproject}) == (["docopt", "idna"], [])


@pytest.mark.parametrize(
    ("pyproject", "wanted"),
    [
        ('[project]\ndependencies = ["idna"]', ["idna"]),
        ("[project]\ndependencies = []", []),
        ('[project]\ndynamic = ["dependencies"]', ["docopt"]),
        ("[tool.ruff]", ["docopt"]),
        ("this is not TOML", ["docopt"]),
    ],
)
def test_prefers_the_list_in_pyproject(
    tmp_path: Path, pyproject: str, wanted: list[str]
) -> None:
    files = {"pyproject.toml": pyproject, "requirements.txt": "docopt"}

    assert read(tmp_path, files) == (wanted, [])


def test_a_project_can_depend_on_nothing(tmp_path: Path) -> None:
    assert read(tmp_path, {"shop.py": ""}) == ([], [])


def test_follows_the_lists_that_a_list_names(tmp_path: Path) -> None:
    files = {
        "requirements.txt": "-r 'requirements/web.txt'\n--constraint\tlimits.txt\n",
        "requirements/web.txt": "--requirement=base.txt\nhttpx",
        "requirements/base.txt": "-r web.txt\nidna",  # and back again
        "limits.txt": "idna<4",
    }

    wanted, limits = read(tmp_path, files)

    assert (sorted(wanted), limits) == (["httpx", "idna"], ["idna<4"])


@pytest.mark.parametrize(
    "other",
    [
        "../secrets.txt",
        "/etc/hostname",
        "https://example.com/list",
        "gone.txt",
        "go\0ne.txt",
        "requirements",
        "a" * 10_000,
    ],
)
def test_only_reads_lists_that_are_in_the_repository(
    tmp_path: Path, other: str
) -> None:
    (tmp_path / "secrets.txt").touch()

    with pytest.raises(DependencyError, match="not a file in the repository"):
        read(tmp_path, {"requirements.txt": f"-r {other}", "requirements/a.txt": ""})


@pytest.mark.parametrize(
    "line",
    [
        "-e .",
        "--editable=./shelf",
        ".",
        "./shelf",
        "--no-index",
        "--find-links ./wheels",
        "--index-url http://packages.example.com",
        "--index-url https://packages.example.com --no-binary docopt",
        "--unheard-of",
    ],
)
def test_stops_instead_of_installing_something_else(tmp_path: Path, line: str) -> None:
    with pytest.raises(DependencyError, match="only installs finished packages"):
        read(tmp_path, {"requirements.txt": f"idna\n{line}"})


@pytest.mark.parametrize(
    ("text", "encoding", "reason"),
    [
        ("idna", "utf-16", "not saved as UTF-8"),
        ("#" * LARGEST + "\nidna", None, "long"),
    ],
)
def test_reads_a_list_completely_or_not_at_all(
    tmp_path: Path, text: str, encoding: str | None, reason: str
) -> None:
    (tmp_path / "requirements.txt").write_text(text, encoding)

    with pytest.raises(DependencyError, match=rf"requirements\.txt is .*{reason}"):
        read_dependencies(tmp_path)
