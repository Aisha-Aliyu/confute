"""The website repeats parts of the repository. These tests notice when they differ."""

import json
import os
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest
from measure import Proven, Result, read_cases
from test_report import FINDING

ROOT = Path(__file__).parents[1]
SITE = ROOT / "site"
ADDRESS = "https://confute.vercel.app"
README = (ROOT / "README.md").read_text()


class Page(HTMLParser):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.source = (SITE / f"{name}.html").read_text()
        self.tags: list[tuple[str, dict[str, str]]] = []
        self.text = ""
        self.feed(self.source)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, {name: value or "" for name, value in attrs}))

    def handle_data(self, data: str) -> None:
        self.text += data

    def values(self, attribute: str) -> list[str]:
        return [each[attribute] for _, each in self.tags if attribute in each]

    def meta(self, name: str) -> str:
        for tag, each in self.tags:
            if tag == "meta" and name in (each.get("name"), each.get("property")):
                return each["content"]
        return ""


PAGES = {path.stem: Page(path.stem) for path in sorted(SITE.glob("*.html"))}


@pytest.mark.parametrize("name", PAGES)
def test_every_link_inside_the_website_leads_somewhere(name: str) -> None:
    page = PAGES[name]
    for link in page.values("href") + page.values("src"):
        if link.startswith(("https://", "/_vercel/")):
            continue
        path, _, anchor = link.partition("#")
        target = {"": name, "/": "index"}.get(path, path[1:])
        assert target in PAGES or (SITE / target).is_file(), link
        assert not anchor or anchor in PAGES[target].values("id"), link


def test_all_pages_have_the_same_top_and_bottom() -> None:
    tops, bottoms = set(), set()
    for page in PAGES.values():
        source = page.source.replace(' aria-current="page"', "")
        [top] = re.findall("<header.*?</header>", source, re.S)
        [bottom] = re.findall("<footer.*?</footer>", source, re.S)
        tops.add(top)
        bottoms.add(bottom)
    assert len(tops) == len(bottoms) == 1


def test_search_engines_get_what_they_need() -> None:
    listed = re.findall("<loc>(.*?)</loc>", (SITE / "sitemap.xml").read_text())
    pages = {name: page for name, page in PAGES.items() if name != "404"}
    addresses = {
        name: ADDRESS + ("/" if name == "index" else f"/{name}") for name in pages
    }
    assert sorted(listed) == sorted(addresses.values())
    assert (SITE / "robots.txt").read_text() == (
        f"User-agent: *\nAllow: /\n\nSitemap: {ADDRESS}/sitemap.xml\n"
    )
    for name, page in pages.items():
        assert ("link", {"rel": "canonical", "href": addresses[name]}) in page.tags
        assert page.meta("og:url") == addresses[name]
        assert not page.meta("robots")
        assert 40 < len(page.meta("description")) < 160
    assert len({page.meta("description") for page in pages.values()}) == len(pages)
    assert len({page.meta("og:title") for page in pages.values()}) == len(pages)
    assert PAGES["404"].meta("robots") == "noindex"


@pytest.mark.parametrize("name", PAGES)
def test_nothing_in_a_page_breaks_its_own_security_policy(name: str) -> None:
    rules = json.loads((ROOT / "vercel.json").read_text())["headers"][0]["headers"]
    policy = next(rule["value"] for rule in rules if "Security-Policy" in rule["key"])
    assert "unsafe" not in policy
    for tag, attributes in PAGES[name].tags:
        assert tag != "style"
        assert "style" not in attributes
        assert not [each for each in attributes if each.startswith("on")]
        if tag == "script" and attributes.get("type") != "application/ld+json":
            assert attributes["src"].startswith("/")
        if tag == "link" and attributes["rel"] != "canonical":
            assert attributes["href"].startswith("/")
        assert tag not in ("base", "embed", "form", "iframe", "img", "object", "video")


def test_the_example_is_what_the_readme_shows() -> None:
    output = README.split("```text\nmarshmallow-code/marshmallow#2894")[1].split("```")[
        0
    ]
    claim, _, rest = output.split("fields.py:2068\n")[1].partition("\n\n")
    test = "\n".join(re.findall(r"^   \| ?(.*)$", rest, re.M))
    page = PAGES["example"].text
    assert test in page
    assert " ".join(claim.replace("``", "").split()) in " ".join(page.split())
    error = "ValueError: 'load_default' must not be set for required fields."
    assert error in rest
    assert error in page
    assert "82,685 tokens in 9 steps" in rest
    assert "9, with 82,685 tokens" in page


def test_the_workflow_is_the_one_in_the_readme() -> None:
    assert README.split("```yaml\n")[1].split("\n```")[0] in PAGES["index"].text


def test_the_results_page_lists_the_cases_of_the_benchmark() -> None:
    page = PAGES["results"]
    rows = [attributes for tag, attributes in page.tags if "data-pull" in attributes]
    links = re.findall(
        r'<a href="https://github\.com/([^"]+)/pull/(\d+)">([^<]+)</a>', page.source
    )
    cases = read_cases()
    assert [f"{project}#{number}" for project, number, _ in links] == [
        case.pull for case in cases
    ]
    assert [name for _, _, name in links] == [
        case.pull.partition("/")[2] for case in cases
    ]
    assert [row["data-pull"] for row in rows] == [case.pull for case in cases]
    assert ["data-bug" in row for row in rows] == [bool(case.broke) for case in cases]
    assert [row.get("data-besides") for row in rows] == [
        "new bug" if case.new_bug else "false alarm" if case.false_alarm else None
        for case in cases
    ]
    broke = [case.broke or "Nothing that anybody knows of" for case in cases]
    assert re.findall("|".join(map(re.escape, set(broke))), page.text) == broke


YES = Proven(claim=FINDING.claim, repaired=True)
OTHER = Proven(claim=FINDING.claim, repaired=False)
UNCLEAR = Proven(claim=FINDING.claim, repaired=None)


@pytest.mark.parametrize(
    ("proven", "answers", "count", "text"),
    [
        ([], [], "0 of 3", "reviewed so far. A free"),
        ([[YES]], ["Yes"], "1 of 3", "It found the one bug in them."),
        ([[OTHER]], ["Needs a look"], "1 of 3", "It hasn't proven the one bug in them"),
        ([[], []], ["No", "No"], "2 of 3", "It found 0 of the 2 bugs in them."),
        (
            [[OTHER, YES], [], []],
            ["Yes", "No", "Stayed silent"],
            "1 of 2",
            "It also reported one thing I still have to read.",
        ),
        ([[YES], [YES], []], ["Yes", "Yes", "Stayed silent"], "2 of 2", "nothing else"),
        (
            [[UNCLEAR], [], [OTHER]],
            ["Needs a look", "No", "Needs a look"],
            "0 of 2",
            "It also reported 2 things I still have to read.",
        ),
    ],
)
def test_the_results_page_sums_up_the_benchmark(
    proven: list[list[Proven]], answers: list[str], count: str, text: str
) -> None:
    """The first two of the three pull requests broke something."""
    results = [
        Result(
            pull=f"amina/shop#{number}",
            model="any",
            proven=claims,
            tried=[],
            minutes=1.5,
            steps=9,
            tokens=41_000,
            cost=None,
            stopped="It took more than 40 steps." if number == 1 else "",
            log=[],
        ).model_dump(mode="json")
        for number, claims in enumerate(proven)
    ]
    cases = [{"pull": f"amina/shop#{n}", "bug": n < 2} for n in range(3)]
    shown, headline, below = summarize(cases, results)
    assert [each["answer"] for each in shown] == answers
    times = ["1.5 minutes", "1.5 minutes, stopped early", "1.5 minutes"]
    assert [each["time"] for each in shown] == times[: len(answers)]
    assert headline == count
    assert text in below


def test_the_results_page_says_what_became_of_the_other_reports() -> None:
    other = {"minutes": 2, "stopped": "", "proven": [{"repaired": False}]}
    besides = ["new bug", "false alarm", None, "new bug"]
    cases = [
        {"pull": str(n), "bug": n == 0, "besides": b} for n, b in enumerate(besides)
    ]
    results = [{"pull": case["pull"], **other} for case in cases]

    shown, _, one_missing = summarize(cases, results[:3])
    _, _, complete = summarize(cases, results)

    assert [each["answer"] for each in shown] == [
        "A new bug",
        "False alarm",
        "Needs a look",
    ]
    results[0]["proven"] = [{"repaired": False}] * 2
    shown, _, _ = summarize(cases, results)
    assert shown[0]["answer"] == "Needs a look"  # I only read one of the two
    one_each = "one false alarm, and one thing I still have to read"
    assert f"It also reported a bug that nobody had noticed, {one_each}." in one_missing
    assert f"It also reported 2 bugs that nobody had noticed, {one_each}." in complete


def summarize(cases: object, results: object) -> tuple[list[dict[str, str]], str, str]:
    """Run the function in results.js that decides what the page shows."""
    node = shutil.which("node")
    if not node:
        assert "CI" not in os.environ, "GitHub should have Node.js"
        pytest.skip("Node.js is not installed")
    script = """
        const { summarize } = await import(process.argv[1]);
        const shown = summarize(...JSON.parse(process.argv[2]));
        console.log(JSON.stringify({ ...shown, answers: [...shown.answers.values()] }));
    """
    command = [node, "--input-type=module", "--eval", script]
    command += [(SITE / "results.js").as_uri(), json.dumps([cases, results])]
    done = subprocess.run(command, capture_output=True, text=True, check=True)
    shown = json.loads(done.stdout)
    return shown["answers"], shown["count"], shown["text"]
