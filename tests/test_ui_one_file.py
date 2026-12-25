"""The demo's recorded steps as one file (``rta.ui.one_file``): the committed file is what the code makes now,
it is closed in itself, and it holds the tabs' words and nothing private. No ui extra is needed.
"""

from __future__ import annotations

import base64
import hashlib
import re
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

import pytest

from rta.memory.factory import FAKE_DATAPACKS
from rta.ui import live_run as R
from rta.ui import one_file as O
from rta.ui import two_banks as B
from rta.ui import two_detectors as T

UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
VOID = {"meta", "link", "br"}
SCREENS = [
    "banks-1", "banks-2", "banks-3", "banks-4-release", "banks-4-advice", "banks-4-keep", "banks-5",
    "why-1", "why-2", "why-3", "why-3-copied", "live-1", "live-2", "live-3",
]  # fmt: skip


class Page(HTMLParser):
    """The page's elements, its words per screen, and whether every element is closed."""

    def __init__(self, source: str) -> None:
        super().__init__()
        self.elements: list[tuple[str, dict[str, str | None]]] = []
        self.words: dict[str, str] = {}
        self._open: list[str] = []
        self._screen = ""
        self.feed(source)
        self.close()
        assert not self._open

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.elements.append((tag, dict(attrs)))
        if tag == "section":
            self._screen = str(dict(attrs)["id"])
        if tag not in VOID:
            self._open.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.elements.append((tag, dict(attrs)))

    def handle_endtag(self, tag: str) -> None:
        assert self._open.pop() == tag
        if tag == "section":
            self._screen = ""

    def handle_data(self, data: str) -> None:
        if self._open and self._open[-1] not in ("script", "style"):
            self.words[self._screen] = self.words.get(self._screen, "") + data


@pytest.fixture(scope="module")
def source() -> str:
    return O.PAGE.read_bytes().decode("utf-8")


@pytest.fixture(scope="module")
def page(source: str) -> Page:
    return Page(source)


def _plain(text: str) -> str:
    """A tab's line without its Markdown signs."""
    return text.replace("**", "").replace("`", "").replace("  \n", "")


def test_the_committed_file_is_what_the_code_makes(source: str) -> None:
    made = O.make()
    assert "\r" not in source
    assert made == source, f"make it again: {O.COMMAND}"


def test_check_says_when_the_file_is_old(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(O, "make", lambda: "new\n")
    monkeypatch.setattr(O, "ROOT", tmp_path)
    monkeypatch.setattr(O, "PAGE", tmp_path / "demo" / "index.html")
    assert O.main(["--check"]) == 1
    assert not O.PAGE.exists()  # it only says so
    assert O.main([]) == 0
    assert O.PAGE.read_bytes() == b"new\n"
    assert O.main(["--check"]) == 0
    assert "is current" in capsys.readouterr().out


def test_the_file_asks_no_other_host_for_anything(source: str, page: Page) -> None:
    assert len(source.encode()) < 300_000
    loads = {"src", "srcset", "poster", "action", "formaction", "data", "xlink:href", "style", "background"}
    for tag, attrs in page.elements:
        assert not loads & set(attrs), (tag, attrs)
        assert not [name for name in attrs if name.startswith("on")], (tag, attrs)
        if tag != "a":
            assert attrs.get("href", "data:,") == "data:,", (tag, attrs)
    assert not {tag for tag, _ in page.elements} & {
        "img",
        "iframe",
        "form",
        "object",
        "embed",
        "base",
        "video",
    }
    style = "".join(re.findall(r"<style>(.*?)</style>", source, re.DOTALL))
    assert not re.search(r"url\(|@import|@font-face", style)
    scripts = re.findall(r"<script>(.*?)</script>", source, re.DOTALL)
    assert source.count("<script") == len(scripts) == 2
    for word in ("fetch", "XMLHttpRequest", "sendBeacon", "WebSocket", "cookie", "Storage", "import", "http"):
        assert word not in "".join(scripts)


def test_its_policy_allows_its_own_scripts_and_no_request(source: str, page: Page) -> None:
    (policy,) = [
        str(a["content"])
        for tag, a in page.elements
        if tag == "meta" and a.get("http-equiv") == "Content-Security-Policy"
    ]
    rules = dict(rule.strip().split(" ", 1) for rule in policy.split(";"))
    assert rules["default-src"] == rules["form-action"] == rules["base-uri"] == "'none'"
    assert "connect-src" not in rules
    assert "http" not in policy
    hashes = {
        f"'sha256-{base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()}'"
        for script in re.findall(r"<script>(.*?)</script>", source, re.DOTALL)
    }
    assert set(rules["script-src"].split()) == hashes


def test_every_link_leads_somewhere(page: Page) -> None:
    ids = [a["id"] for _, a in page.elements if a.get("id")]
    assert ids == SCREENS
    links = [str(a["href"]) for tag, a in page.elements if tag == "a"]
    inside = {link.removeprefix("#") for link in links if link.startswith("#")}
    assert inside == set(SCREENS)  # each screen can be reached
    for link in (link for link in links if not link.startswith("#")):
        assert link.startswith(O.REPOSITORY)
        if link != O.REPOSITORY:
            assert (O.ROOT / "docs" / link.removeprefix(O.DOCS)).is_file(), link


def test_it_says_what_the_tabs_say(page: Page) -> None:
    told, run = B.tell(), R.load()
    words = page.words
    for screen, said in {
        "banks-1": (B.opening(), B.STATUS, B.START, *B.HOW),
        "banks-2": (B.ran(told), B.WITHDRAW, B.picture_note(told, 2), *B.LIMITS),
        "banks-3": (B.taken_back(told), B.review_note(), *B.choices(told).values(), *B.refusals(told)),
        "banks-5": (B.stopped(told), B.AGAIN, *B.LIMITS),
        "why-1": (T.opening(), T.status_line(105), T.BESIDE_A_LIST, T.COUNTS, *T.LIMITS),
        "why-2": (T.PLANT, T.BESIDE_A_LIST, T.COUNTS, "76 block", "64 step-up"),
        "why-3": (T.PLANTED, T.TOO_LITTLE, "nobody signed it"),
        "why-3-copied": ("the signature is A's, but not for these steps", "bad_signature"),
    }.items():
        for line in said:
            assert _plain(line) in words[screen], (screen, line)
    for choice in B.choices(told):
        one = B.decided(choice)
        for line in (B.finished(told, one), B.life_note(one), *(link.did for link in one.chain)):
            assert _plain(line) in words[f"banks-4-{choice}"], (choice, line)
    for n, shown in enumerate(run.decisions.values(), 1):
        for line in (run.status, run.world, run.who, shown.says, shown.record, shown.evidence, *run.limits):
            assert _plain(line) in _plain(words[f"live-{n}"]), (n, line)


def test_the_top_says_what_the_file_is(page: Page) -> None:
    top = page.words[""]
    assert "Recorded steps of the demo: nothing runs here." in top
    assert "Every bank, customer and attack is simulated." in top
    assert f"“{B.TAB}” and “{T.TAB}” ran on FakeMeko, a stand-in for Meko." in top
    assert f"“{R.LIVE}” shows three decisions of a run on the real Meko, on 24 December 2026." in top
    run = R.load()
    assert len(run.decisions) == 3
    assert "Recorded on live Meko, 24 December 2026." in run.status
    assert "uv run --extra ui rta demo" in top
    for screen, words in page.words.items():  # and each part says it again
        if screen:
            assert ("Recorded on live Meko, 24 December 2026" in words) == screen.startswith("live-")
            assert ("FakeMeko, a stand-in for Meko" in words) != screen.startswith("live-")


def test_no_markdown_is_left(page: Page) -> None:
    for screen, words in page.words.items():
        assert "**" not in words, screen
        assert "`" not in words, screen


def test_nothing_private_is_in_the_file(source: str) -> None:
    assert not re.search(r"[\w.+-]+@[\w-]+\.\w", source)
    assert not re.search(r"/home/|/Users/|/work/|/tmp/|[A-Z]:\\|~/", source)
    assert not re.search(r"api[_ -]?key(?!:)|bearer|secret|token|password\s*[=:]|account name", source, re.I)
    assert not re.search(r"conversation|\bturn-|portal\.|mekodb", source, re.IGNORECASE)
    # The only ids are those of memories, which the committed trace of the run has too: no datapack's.
    trace = (O.ROOT / "docs" / "results" / "three-decisions.json").read_text("utf-8")
    memories = set(re.findall(rf'"memory_id": "({UUID})"', trace))
    found = set(re.findall(UUID, source))
    assert found
    assert found <= memories
    assert not found & {str(FAKE_DATAPACKS.signals), str(FAKE_DATAPACKS.patterns)}
    assert not re.search(r"\b[0-9a-f]{12,}\b", re.sub(UUID, "", source))  # no hash and no signature


def test_what_comes_from_data_is_escaped() -> None:
    bad = "<img src=x onerror=\"alert(1)\"> & 'x'"
    assert "<img" not in O.md(bad)
    assert unescape(O.md(bad)) == bad
    row = O.table([{bad: bad}])
    assert "<img" not in row
    assert Page(row).words[""] == bad * 2
    assert "<img" not in O.svg(bad, "wide", 1, 1, O.text(0, 0, bad))
    assert "<img" not in O.result("on", bad, bad, bad, bad)
    assert O.md("**`a`** b  \nc") == "<b><code>a</code></b> b<br>c"
    assert O.md("see docs/ui.md.") == f'see <a href="{O.DOCS}ui.md">docs/ui.md</a>.'
