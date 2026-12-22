"""Record the silent draft of the demo video from ``docs/video-script.md``.

Playwright, the browser and ffmpeg are not dependencies of the project, so ``uv`` adds them for the run::

    uv run --with playwright playwright install chromium-headless-shell    # once
    uv run --extra ui --with playwright --with imageio-ffmpeg --with markdown-it-py \\
        python scripts/record_demo.py

It writes to ``--out`` (default ``data/generated/demo-video``, ignored by git):

- ``demo-captioned.mp4``: the narration burned in as subtitles;
- ``demo-clean.mp4``: the same pictures without subtitles, to narrate over;
- ``demo.srt``: the subtitles as a file;
- ``contact-sheet.jpg``: the start, middle and end of every shot, taken from the captioned MP4.

``--gif PATH`` also writes the README's short loop, ``--preview`` only the contact sheet.

The shots' times, the narration, the lower-third captions and the cards are read from the script, so
a change there changes the video. What the camera shows with which words is in ``film`` below, and the
text of the README's loop in ``GIF_STORY``. The recorder starts the demo on 127.0.0.1 and drives a
headless Chromium through it, finding places by their text or role. Each view is photographed once, at full
length and only when it has stopped changing, and a camera then moves over that picture on the
script's clock. So a busy machine cannot make the scrolling stutter or a shot run late.

Everything is offline: development world 105, rules agents, FakeMeko. The browser can reach nothing
but this machine. Nothing in ``rta`` imports this file.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import html
import io
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "docs" / "video-script.md"
RESULTS = ROOT / "docs" / "results.md"
TUNING = ROOT / "docs" / "tuning-results.md"
SEED = 105  # the only world the video shows
FPS = 30
ON, OFF = "#f47230", "#257de0"  # the demo's own colours of memory on and memory off
WITHOUT = "#6a4ce2"  # and of memory on without a withheld confirmation
DARK, MARKER = "#14181f", "#ffd2ae"


# ----- the script ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Shot:
    number: int
    title: str
    start: float  # seconds
    end: float
    narration: str
    words_noted: int  # the "(37 words)" after the narration
    lower_third: str

    @property
    def words(self) -> list[str]:
        return self.narration.split()

    def when(self, phrase: str) -> float:
        """The second of the video at which the narration reaches ``phrase``."""
        words, wanted = self.words, phrase.split()
        hits = [i for i in range(len(words)) if _same(words[i : i + len(wanted)], wanted)]
        if len(hits) != 1:
            raise SystemExit(
                f"shot {self.number}: {phrase!r} is in the narration {len(hits)} times, not once"
            )
        return self._times()[hits[0]]

    def _times(self) -> list[float]:
        """When each word starts, and the end of the last: an even pace with a short breath after
        punctuation, and more time for a number of several words."""
        breath = {".": 0.9, "?": 0.9, "!": 0.9, ",": 0.4, ":": 0.4, ";": 0.4}
        weights = [spoken(w) + breath.get(w[-1], 0.0) for w in self.words]
        lead, tail = 0.3, 0.6
        pace = (self.end - self.start - lead - tail) / sum(weights)
        times = [self.start + lead]
        for weight in weights:
            times.append(times[-1] + weight * pace)
        return times


@dataclass(frozen=True)
class Card:
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Script:
    shots: tuple[Shot, ...]
    start_card: Card
    result_card: Card
    end_card: Card
    new_attacks: str  # the text of the card that shot 9 ends on


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


def spoken(word: str) -> int:
    """How many words are spoken for ``word``: "108" is "one hundred and eight"."""
    digits = re.findall(r"\d+", word)
    if not digits:
        return 1
    hundreds, rest = divmod(int(digits[0]), 100)
    if hundreds > 9 or len(digits) > 1:
        raise SystemExit(f"write {word!r} in words: the recorder does not know how it is spoken")
    below = 0 if rest == 0 and hundreds else 1 if rest <= 20 or rest % 10 == 0 else 2
    return below + (2 + bool(rest) if hundreds else 0)


def _same(a: Sequence[str], b: Sequence[str]) -> bool:
    return [w.strip(".,:;?!").lower() for w in a] == [w.strip(".,:;?!").lower() for w in b]


def _seconds(clock: str) -> float:
    minutes, seconds = clock.split(":")
    return int(minutes) * 60 + int(seconds)


def parse_script(text: str) -> Script:
    """The shots, captions and cards of ``docs/video-script.md``; an error when it is not consistent."""
    flat = re.sub(r"\s+", " ", text)
    captions = {}
    for numbers, caption in re.findall(r'- shots? ([\d, and-]+): \*\*"([^"]+)"\*\*', flat):
        for part in re.split(r", | and ", numbers):
            first, _, last = part.partition("-")
            captions.update(dict.fromkeys(range(int(first), int(last or first) + 1), caption))
    cards = {}
    for name in ("Start card", "Result card", "End card"):
        found = re.search(rf'\*\*{name}\*\* \((\d+:\d\d)-(\d+:\d\d)[^)]*\): "([^"]+)"', flat)
        if found is None:
            raise SystemExit(f"the script does not describe the {name.lower()}")
        cards[name] = Card(_seconds(found[1]), _seconds(found[2]), found[3])
    loss = re.search(r'\*\*New-attacks card\*\* \(inside shot 9[^)]*\): "([^"]+)"', flat)
    if loss is None:
        raise SystemExit("the script does not describe the new-attacks card")
    shots = []
    for part in re.split(r"^### (?=\d+\. )", text, flags=re.M)[1:]:
        part = re.split(r"^#{2,3} ", part, flags=re.M)[0]
        head = re.match(r"(\d+)\. (.+) \((\d+:\d\d)-(\d+:\d\d)\)\n", part)
        said = re.search(r'\*\*Narration:\*\* "(.+?)"\s+\((\d+) words\)', part, flags=re.S)
        if head is None or said is None:
            raise SystemExit(f"shot without times or narration: {part.splitlines()[0]}")
        number = int(head[1])
        if number not in captions:
            raise SystemExit(f"the script names no lower-third caption for shot {number}")
        narration = re.sub(r"\s+", " ", said[1])
        shots.append(
            Shot(
                number,
                head[2],
                _seconds(head[3]),
                _seconds(head[4]),
                narration,
                int(said[2]),
                captions[number],
            )
        )
    if [s.number for s in shots] != list(range(1, 12)):
        raise SystemExit("the script must have shots 1 to 11 in order")
    if [s.start for s in shots] != [0.0, *(s.end for s in shots[:-1])]:
        raise SystemExit("the shots must follow each other without gaps")
    if (cards["End card"].start, cards["End card"].end) != (shots[-1].start, shots[-1].end):
        raise SystemExit("the end card must fill the last shot")
    if (cards["Result card"].start, cards["Result card"].end) != (cards["Start card"].end, shots[0].end):
        raise SystemExit("the result card must fill shot 1 after the start card")
    return Script(tuple(shots), cards["Start card"], cards["Result card"], cards["End card"], loss[1])


def result_bars(text: str) -> tuple[str, list[tuple[int, int, str]], str]:
    """A card's heading, its two bars as (caught, of all, arm) and its note."""
    found = re.fullmatch(r"(.+?): (\d+) of (\d+) (with .+?), (\d+) of (\d+) (without .+?)\. (.+)", text)
    if found is None:
        raise SystemExit(f"not '...: N of M with ..., N of M without .... ...': {text}")
    bars = [(int(found[2]), int(found[3]), found[4]), (int(found[5]), int(found[6]), found[7])]
    return found[1], bars, found[8]


CUE_CHARS = 92  # two subtitle lines of 46


def _split(text: str) -> list[str]:
    """``text`` in pieces of at most ``CUE_CHARS``, cut at the punctuation or space nearest the middle."""
    if len(text) <= CUE_CHARS:
        return [text]
    middle = len(text) / 2
    stops = [m.end() for m in re.finditer(r"[,:;] ", text)]
    stops = [s for s in stops if 0.15 < s / len(text) < 0.85] or [m.end() for m in re.finditer(" ", text)]
    cut = min(stops, key=lambda s: abs(s - middle))
    return _split(text[:cut].strip()) + _split(text[cut:].strip())


def cues(shot: Shot) -> list[Cue]:
    """The shot's subtitles: whole sentences or clauses, together the exact narration."""
    pieces: list[str] = []
    for sentence in re.split(r"(?<=[.?!]) ", shot.narration):
        for piece in _split(sentence):
            joined = f"{pieces[-1]} {piece}" if pieces else piece
            if pieces and len(joined) <= CUE_CHARS and min(len(pieces[-1].split()), len(piece.split())) < 6:
                pieces[-1] = joined  # too short to read on its own
            else:
                pieces.append(piece)
    times, out, word = shot._times(), [], 0
    for piece in pieces:
        first, word = word, word + len(piece.split())
        out.append(Cue(times[first], times[word], piece))
    return out


def srt(script: Script) -> str:
    def clock(t: float) -> str:
        ms = round(t * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"

    def lines(text: str) -> str:
        if len(text) <= CUE_CHARS // 2:
            return text
        cut = min((m.start() for m in re.finditer(" ", text)), key=lambda i: abs(i - len(text) / 2))
        return f"{text[:cut]}\n{text[cut + 1 :]}"

    every = [cue for shot in script.shots for cue in cues(shot)]
    return "\n".join(
        f"{n}\n{clock(c.start)} --> {clock(c.end)}\n{lines(c.text)}\n" for n, c in enumerate(every, start=1)
    )


# Every figure the narration speaks, what it says happened in this world, and the words that must be on
# the page it is shown on. The recorder stops when one is missing. The README's loop repeats the claims
# of shot 4.
# (shot, spoken words, view, texts on that view)
FIGURES: tuple[tuple[int, str, str, tuple[str, ...]], ...] = (
    (1, "On synthetic worlds", "results", ("All data is synthetic", "twenty reported worlds")),
    (1, "with shared memory", "results", ("arm C (shared memory",)),
    (1, "108 of 120", "results", ("108 of 120",)),
    (1, "Without memory, 75", "results", ("75 of 120 for arm A, the same model agents without memory",)),
    (1, "FakeMeko stood in", "results", ("All runs used FakeMeko, the in-process stand-in for Meko",)),
    (2, "Four agents", "intro", ("Four channel agents (login, device, transaction, support)",)),
    (2, "one development world", "intro", ("Replay of development world 105",)),
    (2, "replayed twice", "intro", ("The same detector runs twice on the same events",)),
    (2, "not a result", "intro", ("A development world, not a result",)),
    (3, "First", "easy case", ("W2-02 · credential stuffing on C0042 · wave 2",)),
    (3, "Eleven days after a confirmed attack", "meko", ("confirmed-1 Sun 8 Nov 06:30",)),
    (3, "blocks at step 2", "easy case", ("Step 2 · Thu 19 Nov 14:41", "✕ block")),
    (3, "34 minutes later", "arms", ("34 min, 4 steps before memory off",)),
    (3, "at the cash-out", "arms", ("● at the harm (step 6)",)),
    (3, "No search needed", "easy case", ("exact indicator match", "looked up in process, not by search")),
    (3, "exact identifier", "arms", ("exact identifier",)),
    (4, "the same crew returns", "hard case", ("the same crew again", "by crew static, the crew of W1-02")),
    (4, "reuses nothing", "hard case", ("No exact identifier of a confirmed attack matched by then",)),
    (4, "its steps follow", "hard case", ("follows the ordered steps of confirmed pattern-2",)),
    (4, "blocks 13 minutes before the harm", "hard case", ("Flagged 13 min before the harm", "gave a block")),
    (4, "never flags this case", "hard case", ("memory off never flags it",)),
    (
        4,
        "peaks at 71, one point under the cutoff",
        "hard case",
        ("its score peaks at 71, 1 point under the cutoff of 72",),
    ),
    (5, "three patterns came back", "hard case", ("The patterns datapack returned 3 patterns",)),
    (5, "accepted one and rejected two", "hard case", ("Code accepted pattern-2 and rejected the other 2",)),
    (5, "The search score plays no part", "hard case", ("the search score plays no part",)),
    (6, "What if the analyst had not confirmed", "what-if", ("What if the analyst had not confirmed it?",)),
    (6, "In that replay", "what-if", ("memory on was replayed without confirmed-2",)),
    (6, "the block is gone", "what-if", ("Never flagged: the score peaks at 71", "code accepted none")),
    (6, "64, not 76", "what-if", ("Step 5: score 76, block.", "Step 5: score 64, step-up.")),
    (
        7,
        "chose this case to show recall",
        "hard case",
        ("chosen because a recalled pattern carried the catch",),
    ),
    (7, "the rarer kind", "hard case", ("That is the rarer kind",)),
    (
        7,
        "most extra catches have an exact identifier",
        "hard case",
        ("22 of memory's 30 extra wave-2 catches came from exact identifiers",),
    ),
    (7, "one more genuine customer flagged", "hard case", ("1 more genuine customer flagged", "4 of 139")),
    (8, "The analyst confirms an attack", "meko", ("1 · An analyst confirmed it", "as a confirmed attack")),
    (8, "Code writes a pattern", "meko", ("Code turned them into pattern-2",)),
    (8, "a card that explains it", "meko", ("wrote the card pattern-2.md to Meko's knowledge base",)),
    (8, "A later case that matches", "meko", ("matched pattern-2", "Its decision trace names the card")),
    (8, "The card changes no score", "meko", ("a card changes no score, action or guard verdict",)),
    (9, "35 campaigns", "results", ("Only C caught early (35)",)),
    (9, "30 had an exact identifier", "results", ("Exact identifier of a confirmed attack 30 ",)),
    (9, "3 a recalled pattern instead", "results", ("Recalled pattern, verified by its steps 3 ",)),
    (9, "2 neither", "results", (" None 2 ",)),
    (
        9,
        "a plain list of confirmed attacks matches most of them",
        "results",
        ("30 of the 35 extra catches had an exact identifier, which a list kept next to the detector gives",),
    ),
    (
        9,
        "In a few, only recall found something",
        "results",
        ("in 3 only Meko's recall (here its stand-in's) had found something",),
    ),
    (9, "stayed about the same", "results", ("about the same share of genuine customers flagged (A 126",)),
    (9, "2 of 100", "results", ("2 of 100",)),
    (9, "against 10 without it", "results", ("10 of 100",)),
    (10, "two tuning worlds", "live", ("the tuning worlds (seeds 0 and 1)",)),
    (
        10,
        "with the same counts as on FakeMeko",
        "live",
        tuple(
            f"C, signals and patterns {backend} 89 6 of 10 12 of 12 12"
            for backend in ("FakeMeko", "live Meko")
        ),
    ),
    (10, "a check, not a result", "live", ("it fits the cutoffs and is not a result of the study",)),
)


def check_world(runs: Path) -> None:
    """Stop unless the evaluator's labels say what shots 3 and 4 say about the crew, its phone and the
    days. No page of the demo names the phone that comes back."""
    from rta.ui.data import load_demo

    campaigns = {c.campaign_id: c for c in load_demo(runs, SEED).world.campaigns}
    first, second = campaigns["W2-02"], campaigns["W2-05"]
    source, recalled = campaigns["W1-01"], campaigns["W1-02"]

    def used(campaign: Any) -> set[tuple[str, str]]:
        return {(kind, one) for kind, every in campaign.indicators.items() for one in every}

    others = set().union(*(used(c) for c in campaigns.values() if c is not second))
    claims = {
        "the phone of W1-01 is back in W2-02": {k for k, _ in used(source) & used(first)} == {"device_fps"},
        "W2-02 is at another customer": source.victim != first.victim,
        "eleven days lie between": source.confirmed and (first.end - source.confirmed_at).days == 11,
        "W2-05 is the next day": (second.start.date() - first.start.date()).days == 1,
        "one crew ran all four": len({c.crew for c in (source, recalled, first, second)}) == 1,
        "W2-05 follows a confirmed attack": recalled.confirmed and recalled.playbook == second.playbook,
        "W2-05 reuses no identifier": not used(second) & others,
    }
    if wrong := [claim for claim, holds in claims.items() if not holds]:
        raise SystemExit(f"world {SEED}'s labels do not say: {'; '.join(wrong)}")


# ----- pictures of the pages -----------------------------------------------------------------------


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float


def around(*rects: Rect) -> Rect:
    x, y = min(r.x for r in rects), min(r.y for r in rects)
    return Rect(x, y, max(r.x + r.w for r in rects) - x, max(r.y + r.h for r in rects) - y)


@dataclass
class View:
    """One page, photographed at full length, with the places the camera needs."""

    name: str
    image: Image.Image
    scale: float  # picture pixels per CSS pixel
    text: str
    at: dict[str, tuple[Rect, ...]] = field(default_factory=dict)

    @property
    def size(self) -> tuple[float, float]:
        return self.image.width / self.scale, self.image.height / self.scale

    def __getitem__(self, name: str) -> Rect:
        return around(*self.at[name])


# Finds a place by its text among the visible text of the page and returns page rectangles. ``after``
# narrows the search to what follows other texts. Tables, charts, images and select boxes are found as
# the next one after a text, a chart's points from its data. A row is found in an HTML table only, not
# in one that is drawn on a canvas: the one whose first cell is ``row``, else the first that has it.
# ``cells`` narrows it to the cells from the first to the second of two numbers.
LOCATE = r"""
({kind, text, after = [], row = null, cells = null, trace = null, actions = null}) => {
  const chars = [], from = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let space = true;
  while (walker.nextNode()) {
    const node = walker.currentNode, el = node.parentElement;
    if (!el || el.closest('canvas, script, style') || !el.checkVisibility()) continue;
    for (let i = 0; i < node.data.length; i++) {
      const blank = /\s/.test(node.data[i]);
      if (blank && space) continue;
      space = blank;
      chars.push(blank ? ' ' : node.data[i]);
      from.push([node, i]);
    }
  }
  const all = chars.join('');
  let start = 0;
  for (const t of after) {
    start = all.indexOf(t, start);
    if (start < 0) return null;
    start += t.length;
  }
  const hit = all.indexOf(text, start);
  if (hit < 0) return null;
  const [node, offset] = from[hit], [last, lastOffset] = from[hit + text.length - 1];
  const rect = r => ({x: r.x + scrollX, y: r.y + scrollY, w: r.width, h: r.height});
  const own = e => rect(e.getBoundingClientRect());
  if (kind === 'text') {
    const range = document.createRange();
    range.setStart(node, offset);
    range.setEnd(last, lastOffset + 1);
    const lines = [];
    for (const r of [...range.getClientRects()].filter(r => r.width > 1).map(rect)) {
      const line = lines.find(l => Math.abs(l.y + l.h / 2 - r.y - r.h / 2) < Math.min(l.h, r.h) / 2);
      if (!line) { lines.push(r); continue; }
      const right = Math.max(line.x + line.w, r.x + r.w), bottom = Math.max(line.y + line.h, r.y + r.h);
      line.x = Math.min(line.x, r.x); line.y = Math.min(line.y, r.y);
      line.w = right - line.x; line.h = bottom - line.y;
    }
    return lines;
  }
  const blocks = 'p, li, h1, h2, h3, h4, h5, h6, summary, label';
  const block = node.parentElement.closest(blocks) || node.parentElement;
  if (kind === 'block') return [own(block)];
  if (kind === 'card') {  // the nearest box around it with a border or a fill of its own
    for (let e = block; e && e !== document.body; e = e.parentElement) {
      const s = getComputedStyle(e);
      const filled = !['rgba(0, 0, 0, 0)', 'rgb(255, 255, 255)'].includes(s.backgroundColor);
      if (parseFloat(s.borderTopWidth) > 0 || filled) return [own(e)];
    }
    return null;
  }
  const what = {table: '[data-testid="stDataFrame"] canvas, table', plot: '.js-plotly-plot', image: 'img',
    choice: '[role=group]:has([role=combobox])'};
  const next = [...document.querySelectorAll(what[kind])].find(e => !e.parentElement.closest('canvas')
    && e.checkVisibility() && node.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING);
  if (!next) return null;
  if (row !== null) {
    const rows = [...(next.rows || [])];
    const found = rows.find(r => r.cells[0].textContent.trim() === row)
      || rows.find(r => r.textContent.includes(row));
    if (!found) return null;
    if (cells !== null) return found.cells[cells[1]] ? cells.map(n => own(found.cells[n])) : null;
    const box = own(found);  // a little lower than the row, so that its outline hides no other row's text
    return [{x: box.x, y: box.y + 6, w: box.w, h: box.h - 12}];
  }
  if (trace !== null) {
    const n = next.data.findIndex(t => t.name === trace);
    const points = next.querySelectorAll('.scatterlayer .trace')[n].querySelectorAll('path.point');
    return next.data[n].customdata.flatMap((c, i) => actions.includes(c[2]) ? [own(points[i])] : []);
  }
  return [own(next)];
}
"""

VISIBLE_TEXT = """
() => {
  const every = (what, text) => [...document.querySelectorAll(what)].map(text);
  return [document.body.innerText, ...every('canvas [role=row]', r => r.textContent),
    ...every('input', i => i.value)].join('\\n');
}
"""

# Draws the demo's symbols and compares each with a character that no font has.
MISSING_GLYPHS = """
() => {
  const draw = c => {
    const canvas = Object.assign(document.createElement('canvas'), {width: 40, height: 40});
    const g = canvas.getContext('2d');
    g.font = '24px sans-serif';
    g.fillText(c, 4, 30);
    return canvas.toDataURL();
  };
  return [...'🧠🔒✕✓✗◆■○'].filter(c => draw(c) === draw('\\u{10FFFE}'));
}
"""

# The charts use the system's own font, which on a server without a desktop is a fixed-width one.
FIXED_WIDTH_SYSTEM_FONT = """
() => {
  const g = document.createElement('canvas').getContext('2d');
  g.font = '40px system-ui';
  return g.measureText('iiii').width === g.measureText('mmmm').width;
}
"""


class Browser:
    """A headless Chromium that can reach only this machine, and what it photographs."""

    def __init__(self, playwright: Any, fonts: Path | None, work: Path) -> None:
        env = dict(os.environ)
        if fonts is not None:
            env["FONTCONFIG_FILE"] = str(_font_config(fonts, work))
        self.chromium = playwright.chromium.launch(
            env=env,
            # No other host; and letters where the font wants them, not moved to whole pixels.
            args=["--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1", "--font-render-hinting=none"],
        )
        self.look = _look()

    def page(self, width: int, height: int, scale: float) -> Any:
        page = self.chromium.new_page(
            viewport={"width": width, "height": height}, device_scale_factor=scale, color_scheme="light"
        )
        page.set_default_timeout(300_000)  # a busy machine is slow, not broken
        local = re.compile(r"^(http|ws)://127\.0\.0\.1:\d+/")
        page.route(lambda url: not local.match(url), lambda route: route.abort())
        page.route_web_socket(lambda url: not local.match(url), lambda ws: ws.close())
        return page

    def html(self, body: str, width: int, *, scale: float = 1.0, select: str = "body") -> bytes:
        """A PNG of our own HTML, laid out ``width`` CSS pixels wide."""
        page = self.page(width, 400, scale)
        try:
            page.set_content(f"<style>{self.look}</style>{body}")
            page.evaluate("() => document.fonts.ready.then(() => null)")
            return page.locator(select).first.screenshot()
        finally:
            page.close()

    def check_fonts(self) -> None:
        page = self.page(100, 100, 1)
        missing = page.evaluate(MISSING_GLYPHS)
        page.close()
        if missing:
            raise SystemExit(
                f"no installed font has {' '.join(missing)}: the demo would show empty boxes. Put a font "
                "with them (Noto Color Emoji, Noto Sans Symbols 2) in a folder and pass it with --fonts"
            )


def _font_config(fonts: Path, work: Path) -> Path:
    """A fontconfig file with the system's fonts and those in ``fonts``."""
    config = work / "fonts.conf"
    config.write_text(
        '<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig>'
        '<include ignore_missing="yes">/etc/fonts/fonts.conf</include>'
        f"<dir>{html.escape(str(fonts.resolve()))}</dir>"
        f"<cachedir>{html.escape(str(work / 'fonts'))}</cachedir>"
        "</fontconfig>",
        encoding="utf-8",
    )
    return config


def _look() -> str:
    """The style of our own pages, in the demo's font (Streamlit ships it)."""
    import streamlit

    media = Path(streamlit.__file__).parent / "static" / "static" / "media"
    faces = ""
    for pattern, style in (
        ("SourceSansVF-Upright*.woff2", "normal"),
        ("SourceSansVF-Italic*.woff2", "italic"),
    ):
        for file in media.glob(pattern):
            data = base64.b64encode(file.read_bytes()).decode()
            faces += (
                f"@font-face {{font-family: Demo; font-style: {style}; font-weight: 200 900;"
                f" src: url(data:font/woff2;base64,{data})}}\n"
            )
    return (
        faces
        + f"""
* {{box-sizing: border-box}}
body {{margin: 0; font: 16px/1.6 Demo, sans-serif; color: #191919; background: #fff}}
.doc {{width: 1040px; margin: 0 auto; padding: 48px 0 600px}}
.doc h1 {{font-size: 40px; line-height: 1.2; margin: 0 0 16px}}
.doc h2 {{font-size: 28px; line-height: 1.2; margin: 36px 0 12px}}
.doc h3 {{font-size: 22px; margin: 28px 0 8px}}
.doc h4 {{font-size: 17px; margin: 18px 0 8px}}
.doc a {{color: #1a5fb4; text-decoration: none}}
.doc li {{margin: 6px 0}}
.doc code {{font: 13.5px "Liberation Mono", Consolas, monospace; background: #f4f5f4; border-radius: 4px;
            padding: 1px 5px}}
.doc pre code {{display: block; padding: 12px}}
.doc blockquote {{margin: 0; padding-left: 16px; border-left: 3px solid #ddd}}
.doc table {{border-collapse: collapse; width: 100%; font-size: 14.5px; margin: 14px 0}}
.doc th, .doc td {{border: 1px solid #e7e7e7; padding: 6px 9px; text-align: left; vertical-align: top}}
.doc th {{background: #f7f8f7; font-weight: 400; color: #666}}
.doc img {{width: 100%; border: 1px solid #e7e7e7; border-radius: 8px}}
.card {{height: 930px; background: {DARK}; color: #fff; display: flex; flex-direction: column;
        justify-content: center; align-items: center; text-align: center}}
.card h1 {{font-size: 104px; line-height: 1.1; margin: 0}}
.card hr {{width: 180px; border: 0; border-top: 8px solid {ON}; margin: 44px 0}}
.card p {{font-size: 44px; line-height: 1.35; margin: 0; max-width: 1300px; color: #d7dce3;
          text-wrap: balance}}
.card h2 {{font-size: 60px; line-height: 1.2; margin: 0 0 56px; text-wrap: balance; max-width: 1500px}}
.card .row {{display: flex; align-items: center; gap: 36px; width: 1560px; margin: 0 0 36px; font-size: 40px}}
.card .arm {{width: 430px; text-align: right; color: #d7dce3}}
.card .track {{flex: 1; height: 96px; background: #2a313c; border-radius: 10px; overflow: hidden}}
.card .track div {{height: 100%; border-radius: 10px}}
.card .track .on {{background: {ON}}}
.card .track .off {{background: #8b95a3}}
.card .count {{width: 250px; text-align: left; color: #d7dce3}}
.card .count b {{font-size: 76px; line-height: 1; color: #fff}}
.card .note {{font-size: 36px; margin-top: 28px}}
.card .closing {{font-size: 68px; margin: 0 0 40px; max-width: 1800px}}
.card .what {{margin: 0 0 32px}}
.card .note + hr {{margin: 32px 0}}
.band {{background: {DARK}; color: #fff; overflow: hidden}}
.band .lower {{white-space: nowrap; font-weight: 600; color: #ffb48c}}
.band .lower span {{border-left: 0.3em solid {ON}; padding-left: 0.5em}}
.band .said {{display: flex; align-items: center; justify-content: center; text-align: center;
              text-wrap: balance}}
.inset {{display: inline-block; border: 3px solid {ON}; border-radius: 14px; padding: 10px 16px 14px;
         background: #fff}}
.inset p {{margin: 0 0 8px; font-weight: 600; font-size: 17px}}
.inset img {{display: block}}
"""
    )


def _settle(page: Any) -> None:
    """Wait until two pictures in a row are the same: nothing is loading or moving any more."""
    page.evaluate("() => document.fonts.ready.then(() => null)")
    before = b""
    for _ in range(60):
        now = page.screenshot(full_page=True, scale="css")
        if now == before:
            return
        before = now
        page.wait_for_timeout(400)
    raise SystemExit("a page of the demo keeps changing; cannot record it")


def _photograph(page: Any, name: str, scale: float, places: dict[str, dict[str, Any]]) -> View:
    """Find ``places`` on the page (name -> the arguments of ``LOCATE``) and photograph it, down to one
    picture's height below the last of them."""
    from PIL import Image

    _settle(page)
    at = {}
    for wanted, query in places.items():
        found = page.evaluate(LOCATE, query)
        if not found:
            raise SystemExit(f"{name}: cannot find {wanted} ({query})")
        at[wanted] = tuple(Rect(**r) for r in found)
    size = "() => [innerWidth, Math.max(innerHeight, document.documentElement.scrollHeight)]"
    width, height = page.evaluate(size)
    height = min(height, max(r.y + r.h for rects in at.values() for r in rects) + 640)
    area = {"x": 0, "y": 0, "width": width, "height": height}
    image = Image.open(io.BytesIO(page.screenshot(full_page=True, clip=area))).convert("RGB")
    return View(name, image, scale, page.evaluate(VISIBLE_TEXT), at)


# ----- the demo ------------------------------------------------------------------------------------


def _rta(*args: str) -> None:
    subprocess.run([sys.executable, "-m", "rta", *args], cwd=ROOT, check=True)  # noqa: S603 - our own CLI


@contextlib.contextmanager
def running_demo(runs: Path, work: Path) -> Iterator[str]:
    """The demo on 127.0.0.1 at a free port, with the command that ``rta demo`` itself uses."""
    from rta.commands.demo import NO_SECRETS, streamlit_command

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    command = streamlit_command(runs, SEED, port=port, headless=True, secrets=work / NO_SECRETS)
    url, log = f"http://127.0.0.1:{port}", work / "streamlit.log"
    with log.open("wb") as out:
        app = subprocess.Popen(command, cwd=ROOT, stdout=out, stderr=out)  # noqa: S603
        try:
            for _ in range(240):
                if app.poll() is not None:
                    raise SystemExit(f"the demo did not start:\n{log.read_text(errors='replace')}")
                with contextlib.suppress(OSError):
                    urllib.request.urlopen(f"{url}/_stcore/health", timeout=2).close()  # noqa: S310
                    break
                time.sleep(0.5)
            else:
                raise SystemExit("the demo did not answer within two minutes")
            yield url
        finally:
            app.terminate()
            try:
                app.wait(timeout=20)
            except subprocess.TimeoutExpired:
                app.kill()
                app.wait()


def _open_demo(browser: Browser, url: str, width: int, scale: float = 2) -> Any:
    page = browser.page(width, 900, scale)
    page.goto(url)
    if page.evaluate(FIXED_WIDTH_SYSTEM_FONT):
        page.add_style_tag(content="svg text {font-family: sans-serif !important}")
    page.get_by_role("heading", name="Why? The decision trace").wait_for()
    return page


def _lay_out(page: Any, width: int) -> None:
    """Make the window as tall as the demo's page, so that all of it is laid out and drawn."""
    page.set_viewport_size({"width": width, "height": 900})
    height = 0
    for _ in range(30):
        page.wait_for_timeout(500)
        tallest = page.evaluate(
            "() => Math.max(...[...document.querySelectorAll('*')].filter(e => "
            "/auto|scroll/.test(getComputedStyle(e).overflowY)).map(e => e.scrollHeight))"
        )
        if tallest <= height:
            return
        height = tallest
        page.set_viewport_size({"width": width, "height": height})
    raise SystemExit("the demo's page keeps growing; cannot record it")


def _hide_sidebar(page: Any) -> None:
    sidebar = page.get_by_test_id("stSidebar")
    sidebar.hover()
    page.get_by_test_id("stSidebarCollapseButton").get_by_role("button").click()
    page.get_by_test_id("stExpandSidebarButton").wait_for()


def place(text: str, kind: str = "block", *after: str, **more: Any) -> dict[str, Any]:
    """A place on a page, for ``LOCATE``: the ``text`` that comes after the texts ``after``."""
    return {"text": text, "kind": kind, "after": list(after), **more}


FLAG = ["hold", "block"]
EVERY = ["allow", "step-up", "hold", "block"]
CHART = "Campaign on the timeline"
WHY = "Memory recognised a confirmed attack pattern"  # only memory on's column has this sentence
TITLE = {
    "title": place("Remember the Attacker"),
    "opening": place("Four channel agents (login"),
    "status": place("Replay of development world"),
    "agents": place("Four channel agents (login, device, transaction, support)", "text"),
    "share": place("share what they see through Meko shared memory", "text"),
    "confirms": place("When an analyst confirms an attack, the memory arm keeps it as a pattern", "text"),
}
FIGURE_ROW = {
    "early": place("Wave 2 caught early", "card"),
    "lead": place("W2-05 flagged before harm", "card"),
    "genuine": place("Genuine customers flagged", "card"),
    "learned": place("Patterns learned", "card"),
    "labels": place("The first three figures are the evaluator's view"),
}
INTRO = {
    "title": place("Remember the Attacker"),
    "replay": place("Replay"),
    "arms": place("Memory off: arm A's shape"),
    "status": place("Replay of development world"),
    "this world": place("Replay of development world 105", "text"),
    "twice": place("The same detector runs twice on the same events", "text"),
    "not a result": place("A development world, not a result", "text"),
    **FIGURE_ROW,
}
TIMELINE = {
    "ring": place("Evaluator's view (labels, after the run): pattern-2 came from"),
    "picker": place(CHART),
    "timeline": place(CHART, "plot"),
    "on blocks": place(CHART, "plot", trace="Memory on", actions=FLAG),
}
TRACE = {
    "why": place("Why? The decision trace"),
    "off action": place("The event raised signals", "block", "Event to explain"),
    "on action": place("The event raised signals", "block", "Event to explain", "The event raised signals"),
    "recognised": place(WHY, "card"),
    "guard": place("Guard.", "block", WHY),
}
HARD = {
    **FIGURE_ROW,
    **TIMELINE,
    **TRACE,
    "tab": place("From wave 1 to wave 2", "text"),
    "story": place("One confirmed attack, a later campaign, two arms"),
    "evaluator": place("Evaluator's view: campaigns, crews, rings"),
    "note": place("Why this case?", "card"),
    "chosen": place("were chosen because a recalled pattern carried the catch", "text"),
    "rarer": place("That is the rarer kind", "text"),
    "split": place("22 of memory's 30 extra wave-2 catches came from exact identifiers", "text"),
    "cost": place("1 more genuine customer flagged", "text", "What memory cost here"),
    "wave 1": place("Wave 1 ·", "card", "two arms"),
    "confirmed": place("Analyst confirms the attack", "card"),
    "wave 2": place("Wave 2 ·", "card", "Analyst confirms the attack"),
    "flagged": place("Flagged", "card", "Analyst confirms the attack"),
    "remembered": place("Attack pattern remembered.", "card"),
    "its steps": place("the case follows its ordered steps", "text", "Attack pattern remembered."),
    "no identifier": place("No exact identifier of a confirmed attack matched by then", "text"),
    "matches": place("memory on matches pattern-2", "text"),
    "off points": place(CHART, "plot", trace="Memory off", actions=EVERY),
    "used": place("Memories used", "block", WHY),
    "one of 11": place("Code accepted 1 of 11 recalled memories", "text", WHY),
    "memories": place("Memories used", "table", WHY),
    "accepted": place("Memories used", "table", WHY, row="pattern-2"),
    "rejected 1": place("Memories used", "table", WHY, row="pattern-1"),
    "rejected 3": place("Memories used", "table", WHY, row="pattern-3"),
    "only listed": place("8 recalled signals listed only", "text", WHY),
    "no scores": place("the search score plays no part", "text", WHY),
}
EASY = {
    **TIMELINE,
    **TRACE,
    "off flags": place(CHART, "plot", trace="Memory off", actions=FLAG),
    "no search": place("looked up in process, not by search", "text", WHY, "Guard."),
    "match": place("exact indicator match: an identifier", "block", WHY, "Guard."),
    "chosen": place(CHART, "choice"),
    "phone": place("Channel agents' observations", "table", WHY, row="login", cells=[2, 2]),
}
NOTE = {n: HARD[n] for n in ("story", "evaluator", "note", "chosen", "rarer", "split", "cost")}
ARMS = {
    "lead": place("Every campaign of waves 1 and 2", "table", row="W2-02", cells=[6, 7]),
}
CONFIRMATION = "confirmed-2"  # what the analyst confirmed, and pattern-2 came from
WHAT_IF = {
    "title": place("What if the analyst had not confirmed it?", "block", "Meko context"),
    "with": place("Step 5: score 76, block", "card"),
    "without": place("Step 5: score 64, step-up", "card"),
    "76": place("score 76, block", "text"),
    "64": place("score 64, step-up", "text"),
}
CARD = "pattern-2.md"  # the card of the pattern in shots 4 and 5
MEKO = {
    "learned": place("What the system learned, and who confirmed it"),
    "confirmed": place("1 · An analyst confirmed it", "card"),
    "written down": place("2 · The system wrote it down", "card"),
    "matched": place("3 · A later case matched it", "card"),
    "not known": place("4 · What it still does not know", "card"),
    "cards": place("Pattern cards in the knowledge base (memory on)", "table"),
    "card": place("Pattern cards in the knowledge base (memory on)", "table", row=CARD),
    "note": place("Explanation only: a card changes no score"),
    "only explains": place("a card changes no score, action or guard verdict", "text"),
    "used": place("How Meko is used"),
    "features": place("How Meko is used", "table"),
    "signals": place("How Meko is used", "table", row="Shared memory"),
    "turns": place("How Meko is used", "table", row="Conversations as decision traces"),
    "playbooks": place("How Meko is used", "table", row="Knowledge base (fraud playbooks)"),
    "case files": place("How Meko is used", "table", row="Artifacts"),
}
EVIDENCE = "What memory evidence the catches had (description, no test)"
STUDY = {
    "in short": place("In short"),
    "returning": place("Memory caught returning attackers earlier."),
    "same share": place("with about the same share of genuine customers flagged", "text", "In short"),
    "rates": place("4.7% for both after rounding", "text", "In short"),
    "evidence": place(EVIDENCE),
    "what it is": place("Arm C's memory has two parts."),
    "splits": place(EVIDENCE, "table"),
    "35": place("Only C caught early (35)", "text"),
    "exact": place(EVIDENCE, "table", row="Exact identifier"),
    "recalled": place(EVIDENCE, "table", row="Recalled pattern"),
    "none": place(EVIDENCE, "table", row="None"),
    "meaning": place("What this means for the use of Meko"),
    "a list": place("which a list kept next to the detector gives without Meko", "text"),
    "only recall": place("in 3 only Meko's recall (here its stand-in's) had found something", "text"),
}
LIVE = {
    "title": place("Results of the tuning runs"),
    "worlds": place("the tuning worlds (seeds 0 and 1)", "text"),
    "check": place("not a result of the study", "text"),
    "table": place("Cutoffs", "table"),
    "live": place("Cutoffs", "table", row="live Meko"),
    # From the cutoff to the customers flagged: the first row of arm C is the one on FakeMeko.
    "FakeMeko's counts": place("Cutoffs", "table", row="C, signals and patterns", cells=[2, 5]),
    "live counts": place("Cutoffs", "table", row="live Meko", cells=[2, 5]),
}


def render_markdown(markdown: str, base: Path) -> str:
    """Our own Markdown as a page in the demo's look; its images are embedded, its HTML is not run."""
    from markdown_it import MarkdownIt

    body = MarkdownIt("commonmark", {"html": False}).enable("table").render(markdown)

    def embed(found: re.Match[str]) -> str:
        image = (base / html.unescape(found[1])).resolve()
        if not image.is_relative_to(ROOT / "docs"):
            raise SystemExit(f"not an image of the documentation: {found[1]}")
        return f'<img src="data:image/png;base64,{base64.b64encode(image.read_bytes()).decode()}"'

    body = re.sub(r'<img src="([^"]+)"', embed, body)
    policy = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:"
    return f'<meta http-equiv="Content-Security-Policy" content="{policy}"><div class="doc">{body}</div>'


def _document(
    browser: Browser, name: str, body: str, places: dict[str, dict[str, Any]], width: int = 1040
) -> View:
    """A page of the documentation, with its text ``width`` CSS pixels wide."""
    page = browser.page(1600, 900, 2)
    page.set_content(f"<style>{browser.look}.doc {{width: {width}px}}</style>{body}")
    view = _photograph(page, name, 2, places)
    page.close()
    return view


# Narrow windows, in which a few paragraphs fill the picture in large letters: the title, and the note
# on why this case was chosen. The replay without a confirmation is a little wider: two boxes side by side.
TITLE_WIDTH, NOTE_WIDTH, WHAT_IF_WIDTH = 560, 760, 1100


def photograph_all(browser: Browser, url: str) -> dict[str, View]:
    """Every view of the video."""
    page = _open_demo(browser, url, TITLE_WIDTH, 3)
    title = _alone(_photograph(page, "title", 3, TITLE), "title", "opening", "status")
    _lay_out(page, NOTE_WIDTH)
    note = _alone(_photograph(page, "note", 3, NOTE), "story", "evaluator", "note")
    page.close()
    page = _open_demo(browser, url, 1600)
    _lay_out(page, 1600)
    views = {"title": title, "note": note, "intro": _photograph(page, "intro", 2, INTRO)}
    _hide_sidebar(page)
    _lay_out(page, 1600)
    views["hard case"] = _photograph(page, "hard case", 2, HARD)
    page.get_by_role("tab", name="Memory on vs off").click()
    page.get_by_role("heading", name="Memory on vs memory off").wait_for()
    _lay_out(page, 1600)
    views["arms"] = _photograph(page, "arms", 2, ARMS)
    page.get_by_role("tab", name="Meko context").click()
    page.get_by_role("heading", name="A case's Meko context").wait_for()
    _lay_out(page, 1600)
    views["meko"] = _photograph(page, "meko", 2, MEKO)
    page.get_by_role("tab", name="From wave 1 to wave 2").click()
    page.get_by_role("combobox", name=CHART).click()
    page.get_by_role("option", name="W2-02").click()
    page.get_by_text("Step 2 · Thu 19 Nov 14:41").wait_for()
    page.evaluate("() => document.activeElement.blur()")
    page.mouse.move(0, 0)  # the chart shows its tools under the mouse
    _lay_out(page, 1600)
    views["easy case"] = _photograph(page, "easy case", 2, EASY)
    page.close()

    # Another visit, so that the other views keep every confirmation.
    page = _open_demo(browser, url, WHAT_IF_WIDTH)
    page.get_by_role("button", name=f"Replay without {CONFIRMATION}").click()
    page.get_by_text(f"memory on was replayed without {CONFIRMATION}").wait_for()
    _hide_sidebar(page)
    _lay_out(page, WHAT_IF_WIDTH)
    views["what-if"] = _alone(_photograph(page, "what-if", 2, WHAT_IF), "title", "with", "without")
    page.close()

    study = RESULTS.read_text(encoding="utf-8").split("\n## Secondary tests")[0]
    views["results"] = _document(browser, "results", render_markdown(study, RESULTS.parent), STUDY)
    tuning = TUNING.read_text(encoding="utf-8").split("\n## The live runs")[0]
    page = _document(browser, "live", render_markdown(tuning, TUNING.parent), LIVE, width=960)
    views["live"] = _alone(page, "title", "table")
    return views


def check_figures(script: Script, views: dict[str, View]) -> None:
    """Stop unless every spoken figure is on the page that the video shows with it."""
    wrong = []
    for number, words, view, texts in FIGURES:
        script.shots[number - 1].when(words)  # an error when it is no longer in the narration
        page = re.sub(r"\s+", " ", f" {views[view].text} ")
        wrong += [f"shot {number} says {words!r}, but {view} has no {t!r}" for t in texts if t not in page]
    study = re.sub(r"\s+", " ", views["results"].text)
    for text in (script.result_card.text, script.new_attacks):
        said = [f"{caught} of {every}" for caught, every, _ in result_bars(text)[1]]
        wrong += [f"a card says {f!r}, but results has not" for f in said if f not in study]
    if wrong:
        raise SystemExit("\n".join(wrong))


# ----- the camera ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Frame:
    """The size of the picture: the demo above, a dark band with the captions below."""

    width: int = 1920
    demo: int = 930
    band: int = 150

    @property
    def height(self) -> int:
        return self.demo + self.band


@dataclass(frozen=True)
class Look:
    start: float
    arrive: float
    view: View
    camera: Rect
    fade: bool = False  # fade there instead of travelling over what lies between


@dataclass(frozen=True)
class Mark:
    start: float
    end: float
    rects: tuple[Rect, ...]
    color: str
    words: bool  # a marker pen over words, which hides no letter next to them; else an outline


@dataclass(frozen=True)
class Inset:
    start: float
    end: float
    image: Image.Image
    corner: Rect  # centred on this place of the page


FADE = 0.3


class Camera:
    """What the picture shows at each second: moves over a view, outlines and insets."""

    def __init__(self, frame: Frame) -> None:
        self.frame = frame
        self.looks: list[Look] = []
        self.marks: list[Mark] = []
        self.insets: list[Inset] = []

    def cut(self, at: float, view: View, *rects: Rect, zoom: float = 1.75, top: bool = False) -> None:
        """Show ``rects`` from ``at`` on, in the middle, or with only a margin above them if ``top``."""
        camera = self._fit(view, rects, zoom)
        if top:
            camera = Rect(camera.x, around(*rects).y - 12, camera.w, camera.h)
        self._add(Look(at, at, view, camera))

    def move(
        self,
        arrive: float,
        view: View,
        *rects: Rect,
        over: float = 1.6,
        zoom: float = 1.75,
        fade: bool = False,
    ) -> None:
        """Travel to ``rects`` and be there at ``arrive`` (always a fade if the view is another one)."""
        self._add(Look(arrive - over, arrive, view, self._fit(view, rects, zoom), fade))

    def mark(self, start: float, end: float, rects: Sequence[Rect], color: str = ON) -> None:
        self.marks.append(Mark(start, end, tuple(rects), color, words=False))

    def highlight(self, start: float, end: float, rects: Sequence[Rect]) -> None:
        self.marks.append(Mark(start, end, tuple(rects), MARKER, words=True))

    def _add(self, look: Look) -> None:
        if self.looks and look.start < self.looks[-1].arrive - 1e-6:
            raise SystemExit(
                f"the camera has two places to be at {look.start:.1f} s: give the shot more time"
            )
        self.looks.append(look)

    def _fit(self, view: View, rects: Sequence[Rect], zoom: float) -> Rect:
        """The camera that shows all ``rects`` with a margin, at most ``zoom`` pixels per CSS pixel."""
        target, margin = around(*rects), 22
        aspect = self.frame.width / self.frame.demo
        page_w, page_h = view.size
        w = max(target.w + 2 * margin, (target.h + 2 * margin) * aspect, self.frame.width / zoom)
        if w > page_w + 1:
            raise SystemExit(f"{view.name}: a place of {target.h:.0f} CSS pixels does not fit in one picture")
        h = w / aspect
        x = min(max(target.x + target.w / 2 - w / 2, 0), max(page_w - w, 0))
        y = min(max(target.y + target.h / 2 - h / 2, 0), max(page_h - h, 0))
        return Rect(x, y, w, h)

    def state(self, t: float) -> tuple[Any, ...]:
        """(view, camera, next view, blend, marks with strength, insets with strength) at ``t``."""
        n = max(i for i, look in enumerate(self.looks) if look.start <= t + 1e-6)
        look = self.looks[n]
        share = 1.0 if look.arrive <= look.start else min((t - look.start) / (look.arrive - look.start), 1.0)
        share = share * share * share * (share * (6 * share - 15) + 10)  # start and stop gently
        fade: tuple[View, Rect, float] | None = None
        camera = look.camera
        if share < 1:
            last = self.looks[n - 1]
            if last.view is look.view and not look.fade:
                a, b = last.camera, look.camera
                camera = Rect(*(p + (q - p) * share for p, q in zip(_tuple(a), _tuple(b), strict=True)))
            else:
                fade = (last.view, last.camera, share)
        marks = tuple((m, s) for m in self.marks if (s := _strength(t, m.start, m.end)) > 0)
        insets = tuple((i, s) for i in self.insets if (s := _strength(t, i.start, i.end)) > 0)
        return look.view, camera, fade, marks, insets

    def picture(self, state: tuple[Any, ...]) -> Image.Image:
        from PIL import Image

        view, camera, fade, marks, insets = state
        picture = self._shoot(view, camera)
        if fade is not None:
            picture = Image.blend(self._shoot(fade[0], fade[1]), picture, fade[2])
        zoom = self.frame.width / camera.w
        for mark, strength in marks:
            for r in mark.rects:
                draw = self._highlight if mark.words else self._outline
                draw(picture, r, camera, zoom, mark.color, strength)
        for inset, strength in insets:
            x = (inset.corner.x + inset.corner.w / 2 - camera.x) * zoom - inset.image.width / 2
            y = (inset.corner.y + inset.corner.h / 2 - camera.y) * zoom - inset.image.height / 2
            picture.paste(
                inset.image, (round(x), round(y)), Image.new("L", inset.image.size, round(255 * strength))
            )
        return picture

    def _shoot(self, view: View, camera: Rect) -> Image.Image:
        from PIL import Image

        s = view.scale
        box = (camera.x * s, camera.y * s, (camera.x + camera.w) * s, (camera.y + camera.h) * s)
        box = (box[0], box[1], min(box[2], view.image.width), min(box[3], view.image.height))
        return view.image.resize((self.frame.width, self.frame.demo), Image.Resampling.LANCZOS, box=box)

    def _highlight(
        self, picture: Any, r: Rect, camera: Rect, zoom: float, color: str, strength: float
    ) -> None:
        from PIL import Image, ImageChops

        x, y = round((r.x - camera.x) * zoom) - 3, round((r.y - camera.y) * zoom) - 2
        box = (max(x, 0), max(y, 0), x + round(r.w * zoom) + 6, y + round(r.h * zoom) + 4)
        box = (box[0], box[1], min(box[2], picture.width), min(box[3], picture.height))
        if box[0] < box[2] and box[1] < box[3]:
            words = picture.crop(box)
            marked = ImageChops.multiply(words, Image.new("RGB", words.size, color))
            picture.paste(Image.blend(words, marked, strength), box[:2])

    def _outline(self, picture: Any, r: Rect, camera: Rect, zoom: float, color: str, strength: float) -> None:
        """A rounded outline around ``r``, drawn at three times the size for smooth edges."""
        from PIL import Image, ImageDraw

        line, gap, fine = (4, 7, 3) if self.frame.width > 1000 else (3, 3, 3)
        x, y = round((r.x - camera.x) * zoom) - gap - line, round((r.y - camera.y) * zoom) - gap - line
        size = round(r.w * zoom) + 2 * (gap + line), round(r.h * zoom) + 2 * (gap + line)
        if x + size[0] < 0 or y + size[1] < 0 or x > self.frame.width or y > self.frame.demo:
            return
        mask = Image.new("L", (size[0] * fine, size[1] * fine))
        ImageDraw.Draw(mask).rounded_rectangle(
            (0, 0, mask.width - 1, mask.height - 1),
            radius=12 * fine,
            outline=round(255 * strength),
            width=line * fine,
        )
        picture.paste(Image.new("RGB", size, color), (x, y), mask.resize(size, Image.Resampling.BOX))


def _tuple(r: Rect) -> tuple[float, float, float, float]:
    return r.x, r.y, r.w, r.h


def _strength(t: float, start: float, end: float) -> float:
    return max(0.0, min(1.0, (t - start) / FADE, (end - t) / FADE))


def film(
    script: Script, views: dict[str, View], cards: dict[str, View], insets: dict[str, Image.Image]
) -> Camera:
    """The shots of the script, each move and outline on the words it belongs to."""
    c = Camera(Frame())
    s1, s2, s3, s4, s5, s6, s7, s8, s9, s10, s11 = script.shots
    intro, easy, hard, meko = views["intro"], views["easy case"], views["hard case"], views["meko"]
    title, note, study, live = views["title"], views["note"], views["results"], views["live"]

    c.cut(0, cards["start"], cards["start"]["all"], zoom=1)
    for card, at in (
        ("result, no bar", script.result_card.start),
        ("result, one bar", s1.when("caught 108")),
        ("result", s1.when("Without memory")),
    ):
        c.move(at + 0.3, cards[card], cards[card]["all"], over=0.6, zoom=1)

    c.cut(s2.start, title, title["all"], zoom=4)
    c.highlight(s2.start + 0.3, s2.when("They share"), title.at["agents"])
    c.highlight(s2.when("They share"), s2.when("When an analyst"), title.at["share"])
    c.highlight(s2.when("When an analyst"), s2.when("Here is one"), title.at["confirms"])
    figures = [intro[n] for n in FIGURE_ROW]
    c.move(s2.when("Here is one"), intro, intro["replay"], intro["title"], *figures, over=0.8)
    c.highlight(s2.when("one development world"), s2.when("replayed twice"), intro.at["this world"])
    c.highlight(s2.when("replayed twice"), s2.when("An example"), intro.at["twice"])
    c.mark(s2.when("memory off and"), s2.when("An example"), intro.at["arms"])
    c.highlight(s2.when("An example"), s2.end, intro.at["not a result"])

    chart = ("ring", "picker", "timeline")
    c.cut(s3.start, easy, easy["picker"], easy["timeline"], top=True)
    c.mark(s3.start + 0.5, s3.when("its phone"), easy.at["chosen"])
    corner = _part(easy["timeline"], 0.56, 0.58, 0.98, 0.84)
    c.insets.append(Inset(s3.when("its phone"), s3.when("Memory blocks"), insets["phone"], corner))
    c.mark(s3.when("Memory blocks"), s3.when("No search"), easy.at["on blocks"][:1])
    c.mark(s3.when("the block comes"), s3.when("No search"), easy.at["off flags"][:1], OFF)
    c.insets.append(Inset(s3.when("34 minutes"), s3.when("No search"), insets["34 minutes"], corner))
    # A fade: scrolling would run through the step table's outcomes after their label has left the picture.
    trace = [easy[n] for n in ("why", "off action", "on action", "recognised", "guard", "match")]
    c.move(s3.when("No search") + 0.4, easy, *trace, over=0.8, fade=True)
    c.highlight(s3.when("No search") + 0.4, s3.end, easy.at["no search"])

    story = [hard[n] for n in ("wave 1", "confirmed", "wave 2", "flagged")]
    c.cut(s4.start, hard, *(hard[n] for n in ("tab", "story", "evaluator", "note")), *story)
    c.mark(s4.when("the same crew"), s4.when("no device"), hard.at["wave 2"])
    recalled = [*story, hard["remembered"], hard["ring"]]
    c.move(s4.when("no device"), hard, *recalled, over=1.0)
    c.highlight(s4.when("no device"), s4.when("But its steps"), hard.at["no identifier"])
    c.highlight(s4.when("But its steps"), s4.when("Memory recognises"), hard.at["its steps"])
    c.move(s4.when("Memory recognises") + 0.6, hard, *(hard[n] for n in chart), over=1.4)
    c.highlight(s4.when("Memory recognises") + 0.6, s4.when("Memory off never"), hard.at["matches"])
    c.mark(s4.when("and blocks 13"), s4.when("Memory off never"), hard.at["on blocks"][:1])
    corner = _part(hard["timeline"], 0.16, 0.42, 0.42, 0.8)
    c.insets.append(Inset(s4.when("13 minutes"), s4.end, insets["13 minutes"], corner))
    c.mark(s4.when("Its score peaks"), s4.end, hard.at["off points"][-1:], OFF)

    # Nothing above "Why?" may show: the end of the step table is there, without its "(evaluator)" header.
    column = [hard[n] for n in ("why", "off action", "on action", "recognised", "guard")]
    c.cut(s5.start, hard, *column, top=True)
    c.mark(s5.start + 0.6, s5.when("The detector searched"), hard.at["recognised"])
    memories = [_right(hard, hard[n]) for n in ("used", "one of 11", "memories", "only listed")]
    c.move(s5.when("searched it") + 0.6, hard, *memories, over=1.4, zoom=2.4)
    c.mark(s5.when("three patterns"), s5.when("It accepted"), hard.at["memories"])
    c.mark(s5.when("It accepted"), s5.when("and rejected"), hard.at["accepted"])
    rejected = [hard["rejected 1"], hard["rejected 3"]]
    c.mark(s5.when("and rejected"), s5.when("The search score"), rejected, OFF)
    lower = [_right(hard, hard[n]) for n in ("memories", "only listed", "no scores")]
    c.move(s5.when("The search score") + 0.4, hard, *lower, over=0.8, zoom=2.4)
    c.highlight(s5.when("The search score") + 0.2, s5.end, hard.at["no scores"])

    what_if = views["what-if"]
    c.cut(s6.start, what_if, what_if["all"], zoom=4)
    c.mark(s6.start + 0.5, s6.when("In that replay"), what_if.at["with"])
    c.mark(s6.when("In that replay"), s6.end, what_if.at["without"], WITHOUT)
    c.highlight(s6.when("the score is"), s6.end, what_if.at["64"])
    c.highlight(s6.when("not 76"), s6.end, what_if.at["76"])

    c.cut(s7.start, note, note["all"], zoom=4)
    c.highlight(s7.start + 0.5, s7.when("It is the rarer"), note.at["chosen"])
    c.highlight(s7.when("It is the rarer"), s7.when("most extra"), note.at["rarer"])
    c.highlight(s7.when("most extra"), s7.when("And memory"), note.at["split"])
    c.highlight(s7.when("And memory"), s7.end, note.at["cost"])

    boxes = [meko[n] for n in ("learned", "confirmed", "written down", "matched", "not known")]
    c.cut(s8.start, meko, *boxes, meko["cards"], meko["note"])
    c.mark(s8.when("The analyst confirms"), s8.when("Code writes"), meko.at["confirmed"])
    c.mark(s8.when("Code writes"), s8.when("A later case"), meko.at["written down"])
    c.mark(s8.when("and a card"), s8.when("A later case"), meko.at["card"])
    c.mark(s8.when("A later case"), s8.when("The card changes"), meko.at["matched"])
    c.highlight(s8.when("The card changes"), s8.when("Meko also keeps"), meko.at["only explains"])
    # A fade: scrolling would run through "What our agents could not find", which the shot leaves out.
    c.move(s8.when("signals, playbooks"), meko, meko["used"], meko["features"], over=0.8, fade=True)
    rows = [("signals", "signals, playbooks"), ("playbooks", "playbooks, conversation"),
            ("turns", "conversation turns"), ("case files", "and case files")]  # fmt: skip
    ends = [*(s8.when(said) for _, said in rows[1:]), s8.end]
    for (row, said), end in zip(rows, ends, strict=True):
        c.mark(s8.when(said), end, meko.at[row])

    c.cut(s9.start, study, study["evidence"], study["what it is"], study["splits"], top=True)
    c.highlight(s9.when("35 campaigns"), s9.when("For a bank"), study.at["35"])
    c.mark(s9.when("30 had an"), s9.when("3 a recalled"), study.at["exact"])
    c.mark(s9.when("3 a recalled"), s9.when("2 neither"), study.at["recalled"])
    c.mark(s9.when("2 neither"), s9.when("For a bank"), study.at["none"])
    c.move(s9.when("For a bank") + 0.8, study, study["splits"], study["meaning"], over=1.2)
    c.highlight(s9.when("a plain list"), s9.when("In a few"), study.at["a list"])
    c.highlight(s9.when("In a few"), s9.when("False alarms"), study.at["only recall"])
    c.move(s9.when("False alarms") + 0.5, study, study["in short"], study["returning"],
           over=0.8, fade=True)  # fmt: skip
    c.highlight(
        s9.when("alarms stayed"), s9.when("Against new"), [*study.at["same share"], *study.at["rates"]]
    )
    loss = cards["new attacks"]
    c.move(s9.when("Against new") + 0.6, loss, loss["all"], over=0.8, zoom=1)

    c.cut(s10.start, live, live["all"], zoom=4)
    c.mark(s10.start + 0.5, s10.when("on two tuning"), live.at["live"])
    c.highlight(s10.when("on two tuning"), s10.when("with the same"), live.at["worlds"])
    counts = around(live["FakeMeko's counts"], live["live counts"])
    c.mark(s10.when("with the same"), s10.when("That is a check"), [counts])
    c.highlight(s10.when("That is a check"), s10.end, live.at["check"])
    c.cut(s11.start, cards["end"], cards["end"]["all"], zoom=1)
    return c


def _right(view: View, r: Rect) -> Rect:
    """``r`` as wide as memory on's column and the margin right of it: memory off's column, which is
    shorter, does not show beside it."""
    left = view["recognised"].x - 40
    return Rect(left, r.y, view.size[0] - left - 22, r.h)


def _part(r: Rect, left: float, top: float, right: float, bottom: float) -> Rect:
    """A part of ``r``, in shares of its width and height."""
    return Rect(r.x + left * r.w, r.y + top * r.h, (right - left) * r.w, (bottom - top) * r.h)


def _alone(view: View, *names: str) -> View:
    """The places ``names`` of a view alone in the middle of a white page of a picture's shape."""
    from PIL import Image

    if "all" in view.at:
        raise SystemExit(f"{view.name}: 'all' is the name of the whole picture, not of a place")
    s, margin = view.scale, 8
    r, frame = around(*(view[n] for n in names)), Frame()
    crop = [round(v * s) for v in (r.x - margin, r.y - margin, r.x + r.w + margin, r.y + r.h + margin)]
    h = r.h + 2 * margin + 30
    w = max(r.w + 2 * margin + 60, h * frame.width / frame.demo)
    h = w * frame.demo / frame.width
    page = Image.new("RGB", (round(w * s), round(h * s)), "#ffffff")
    x, y = r.x - margin - (w - r.w - 2 * margin) / 2, r.y - margin - (h - r.h - 2 * margin) / 2
    page.paste(view.image.crop(crop), (crop[0] - round(x * s), crop[1] - round(y * s)))
    places = {n: tuple(Rect(q.x - x, q.y - y, q.w, q.h) for q in rects) for n, rects in view.at.items()}
    return View(view.name, page, s, view.text, {**places, "all": (Rect(0, 0, w - 44, h - 44),)})


# ----- writing the files ---------------------------------------------------------------------------


class Bands:
    """The dark band below the demo, as raw picture rows, one per pair of captions."""

    def __init__(self, browser: Browser, frame: Frame) -> None:
        self.browser, self.frame = browser, frame
        self.made: dict[tuple[str, str | None], bytes] = {}

    def __call__(self, lower: str, said: str | None) -> bytes:
        from PIL import Image

        if (lower, said) not in self.made:
            f, unit = self.frame, self.frame.band / 150

            def size(height: int, font: int, line: int) -> str:
                return f"height:{height * unit}px;font-size:{font * unit}px;line-height:{line * unit}px"

            body = (
                f'<div class="band" style="height:{f.band}px;padding:{12 * unit}px {40 * unit}px">'
                f'<div class="lower" style="{size(34, 25, 34)}"><span>{html.escape(lower)}</span></div>'
                f'<div class="said" style="{size(92, 38, 45)}"><div>{html.escape(said or "")}</div></div>'
                "</div>"
            )
            png = self.browser.html(body, f.width, select=".band")
            self.made[lower, said] = Image.open(io.BytesIO(png)).convert("RGB").tobytes()
        return self.made[lower, said]


def _ffmpeg() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def _encoder(captioned: Path, clean: Path, frame: Frame) -> subprocess.Popen[bytes]:
    """One ffmpeg for both videos. Each picture it gets has two bands below the demo: first the one
    without the subtitle, then the one with it."""
    w, tags = frame.width, "color_primaries=bt709:color_trc=bt709:colorspace=bt709"
    colour = f"scale=out_color_matrix=bt709:out_range=tv,setparams={tags}"
    graph = (
        f"[0:v]split=3[a][b][c];[a]crop={w}:{frame.height}:0:0,{colour}[clean];"
        f"[b]crop={w}:{frame.demo}:0:0[demo];[c]crop={w}:{frame.band}:0:{frame.height}[band];"
        f"[demo][band]vstack,{colour}[captioned]"
    )
    h264 = ["-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p",
            "-threads", "2", "-x264-params", "rc-lookahead=10:sync-lookahead=0",
            "-movflags", "+faststart"]  # fmt: skip
    return subprocess.Popen(  # noqa: S603 - the ffmpeg of imageio-ffmpeg
        [_ffmpeg(), "-nostdin", "-y", "-loglevel", "error", "-filter_complex_threads", "1",
         "-thread_queue_size", "2", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{w}x{frame.height + frame.band}", "-r", str(FPS), "-i", "-", "-filter_complex", graph,
         "-map", "[captioned]", *h264, str(captioned), "-map", "[clean]", *h264, str(clean)],
        stdin=subprocess.PIPE,
    )  # fmt: skip


def captions_at(script: Script, t: float) -> tuple[str, str | None]:
    """(lower third, subtitle) at second ``t``."""
    shot = next(s for s in script.shots if s.start <= t < s.end)
    return shot.lower_third, next((c.text for c in cues(shot) if c.start <= t < c.end), None)


def write_videos(
    script: Script,
    camera: Camera,
    bands: dict[tuple[str, str | None], bytes],
    captioned: Path,
    clean: Path,
) -> None:
    writer = _encoder(captioned, clean, camera.frame)
    last, rows = None, b""
    try:
        for n in range(round(script.end_card.end * FPS)):
            t = n / FPS
            state = camera.state(t)
            if state != last:
                last, rows = state, camera.picture(state).tobytes()
            lower, said = captions_at(script, t)
            for piece in (rows, bands[lower, None], bands[lower, said]):
                writer.stdin.write(piece)  # type: ignore[union-attr]
            if n % (FPS * 10) == 0:
                print(f"  {t:3.0f} s of {script.end_card.end:.0f} s", flush=True)
        writer.stdin.close()  # type: ignore[union-attr]
        if writer.wait() != 0:
            raise SystemExit("ffmpeg failed")
    except BrokenPipeError:
        raise SystemExit("ffmpeg failed") from None
    finally:
        if writer.poll() is None:
            writer.kill()
            writer.wait()


def checked_times(script: Script) -> list[tuple[str, float]]:
    """The start, middle and end of every shot."""
    out = []
    for s in script.shots:
        out += [(f"shot {s.number} start", s.start + 0.5), (f"shot {s.number} middle", (s.start + s.end) / 2),
                (f"shot {s.number} end", s.end - 0.7)]  # fmt: skip
    return out


def contact_sheet(pictures: Sequence[tuple[str, float, Image.Image]], path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    w, h, label = 640, 360, 30
    font = ImageFont.load_default(18)
    sheet = Image.new("RGB", (3 * w, -(-len(pictures) // 3) * (h + label)), "#ffffff")
    draw = ImageDraw.Draw(sheet)
    for n, (name, t, picture) in enumerate(pictures):
        x, y = n % 3 * w, n // 3 * (h + label)
        draw.text((x + 8, y + 4), f"{name}, {int(t) // 60}:{t % 60:04.1f}", fill="#191919", font=font)
        sheet.paste(picture.resize((w, h), Image.Resampling.LANCZOS), (x, y + label))
    sheet.save(path, quality=88)


def previews(
    script: Script, camera: Camera, bands: dict[tuple[str, str | None], bytes]
) -> list[tuple[str, float, Image.Image]]:
    """The checked frames, without making the video."""
    from PIL import Image

    size, out = (camera.frame.width, camera.frame.height), []
    for name, t in checked_times(script):
        rows = camera.picture(camera.state(t)).tobytes() + bands[captions_at(script, t)]
        out.append((name, t, Image.frombytes("RGB", size, rows)))
    return out


def frames_of(video: Path, script: Script) -> list[tuple[str, float, Image.Image]]:
    """The checked frames, read back from the finished video."""
    from PIL import Image

    out = []
    for name, t in checked_times(script):
        png = subprocess.run(  # noqa: S603 - the ffmpeg of imageio-ffmpeg
            [_ffmpeg(), "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
             "-f", "image2pipe", "-c:v", "png", "-"], check=True, capture_output=True,
        ).stdout  # fmt: skip
        out.append((name, t, Image.open(io.BytesIO(png)).convert("RGB")))
    return out


# The README's loop: the seconds each picture stays and what the band says under it.
GIF_FRAME, GIF_FPS = Frame(width=960, demo=600, band=80), 10
GIF_STORY = (
    (4.0, "Wave 1: the analyst confirms an attack. Memory on keeps it as pattern-2."),
    (4.0, "Wave 2: the same crew returns and reuses no identifier, only the steps."),
    (4.0, "Memory on recalls pattern-2, code checks the steps: blocked 13 min before the harm."),
    (4.0, "Memory off never flags it: its score peaks at 71, one point under the cutoff."),
)


def write_gif(view: View, bands: Bands, lower: str, path: Path, work: Path) -> None:
    from PIL import Image

    c, (one, two, three, four) = Camera(GIF_FRAME), (s for s, _ in GIF_STORY)
    story = [view[n] for n in ("wave 1", "confirmed", "wave 2", "flagged", "remembered", "ring")]
    chart = [view[n] for n in ("ring", "picker", "timeline")]
    c.cut(0, view, *story)
    c.mark(0, one, [*view.at["wave 1"], *view.at["confirmed"]])
    c.mark(one, one + two - 0.2, view.at["wave 2"])
    c.highlight(one, one + two - 0.2, view.at["no identifier"])
    c.move(one + two + 0.8, view, *chart, over=0.8)
    c.mark(one + two + 0.8, one + two + three, view.at["on blocks"][:1])
    c.highlight(one + two + 0.8, one + two + three, view.at["matches"])
    c.mark(one + two + three, one + two + three + four, view.at["off points"][-1:], OFF)
    total, said = one + two + three + four, []
    for seconds, text in GIF_STORY:
        said += [text] * round(seconds * GIF_FPS)
    folder, made = work / "gif", work / "loop.gif"
    folder.mkdir()
    for n in range(round(total * GIF_FPS)):
        # The first picture is complete, for places that show a GIF as a still.
        t = max(n / GIF_FPS, FADE)
        picture = Image.new("RGB", (GIF_FRAME.width, GIF_FRAME.height))
        picture.paste(c.picture(c.state(t)), (0, 0))
        band = Image.frombytes("RGB", (GIF_FRAME.width, GIF_FRAME.band), bands(lower, said[n]))
        picture.paste(band, (0, GIF_FRAME.demo))
        picture.save(folder / f"{n:04}.png")
    subprocess.run(  # noqa: S603 - the ffmpeg of imageio-ffmpeg
        [_ffmpeg(), "-y", "-loglevel", "error", "-framerate", str(GIF_FPS), "-i", str(folder / "%04d.png"),
         "-filter_complex", "split[a][b];[a]palettegen=max_colors=96:stats_mode=full[p];"
         "[b][p]paletteuse=dither=none:diff_mode=rectangle", "-loop", "0", str(made)], check=True,
    )  # fmt: skip
    shutil.copyfile(made, path)
    print(f"the loop: {total:.1f} s, {path.stat().st_size / 1e6:.2f} MB")


def _panel(browser: Browser, view: View, rect: Rect, title: str, scale: float) -> Image.Image:
    """A piece of a view in a frame with a title, to lay over another view."""
    from PIL import Image

    s = view.scale
    piece = view.image.crop([round(v * s) for v in (rect.x, rect.y, rect.x + rect.w, rect.y + rect.h)])
    data = io.BytesIO()
    piece.save(data, "PNG")
    body = (
        f'<div class="inset"><p>{html.escape(title)}</p><img width="{rect.w:.0f}" '
        f'src="data:image/png;base64,{base64.b64encode(data.getvalue()).decode()}"></div>'
    )
    return Image.open(io.BytesIO(browser.html(body, 900, scale=scale, select=".inset"))).convert("RGB")


def _cards(browser: Browser, script: Script) -> dict[str, View]:
    """The start card, the result card with none, one and both of its bars, the card of the new attacks,
    and the end card, which has the result card's bars under its closing sentence."""
    from PIL import Image

    def rows(bars: Sequence[tuple[int, int, str]], shown: int = 2) -> str:
        out = ""
        for n, (caught, every, arm) in enumerate(bars):
            seen, colour = "visible" if n < shown else "hidden", ("on", "off")[n]
            out += (
                f'<div class="row"><div class="arm">{html.escape(arm)}</div><div class="track">'
                f'<div class="{colour}" style="width:{100 * caught / every:.2f}%;visibility:{seen}">'
                f'</div></div><div class="count" style="visibility:{seen}"><b>{caught}</b> of {every}'
                "</div></div>"
            )
        return out

    start = html.escape(script.start_card.text)
    bodies = {"start": f"<h1>Remember the Attacker</h1><hr><p>{start}</p>"}
    for name, text, shown in (
        ("result, no bar", script.result_card.text, 0),
        ("result, one bar", script.result_card.text, 1),
        ("result", script.result_card.text, 2),
        ("new attacks", script.new_attacks, 2),
    ):
        heading, bars, note = result_bars(text)
        bodies[name] = (
            f'<h2>{html.escape(heading)}</h2>{rows(bars, shown)}<p class="note">{html.escape(note)}</p>'
        )
    heading, bars, note = result_bars(script.result_card.text)
    closing, _, address = script.end_card.text.rpartition(" ")
    bodies["end"] = (
        f'<h2 class="closing">{html.escape(closing)}</h2><p class="what">{html.escape(heading)}</p>'
        f'{rows(bars)}<p class="note">{html.escape(note)}</p><hr><p>{html.escape(address)}</p>'
    )
    out = {}
    for name, body in bodies.items():
        png = browser.html(f'<div class="card">{body}</div>', 1920, select=".card")
        picture = Image.open(io.BytesIO(png)).convert("RGB")
        out[name] = View(name, picture, 1, "", {"all": (Rect(22, 22, 1876, 886),)})
    return out


def prepare(
    script: Script, work: Path, fonts: Path | None, gif: Path | None
) -> tuple[Camera, dict[tuple[str, str | None], bytes]]:
    """Everything the video needs from the demo and the browser: the film and its caption bands. Both
    programs are closed again before the video is written, so that they do not hold memory with it."""
    from playwright.sync_api import sync_playwright

    runs = work / "runs"
    _rta("demo", "--prepare-only", "--seed", str(SEED), "--runs", str(runs))
    check_world(runs)
    with running_demo(runs, work) as url, sync_playwright() as playwright:
        browser = Browser(playwright, fonts, work)
        browser.check_fonts()
        views = photograph_all(browser, url)
        check_figures(script, views)
        if gif is not None:
            page = _open_demo(browser, url, 1100)
            _hide_sidebar(page)
            _lay_out(page, 1100)
            narrow = _photograph(page, "hard case, narrow", 2, HARD)
            page.close()
            write_gif(narrow, Bands(browser, GIF_FRAME), script.shots[3].lower_third, gif, work)
        cards, hard, arms = _cards(browser, script), views["hard case"], views["arms"]
        easy, seen = views["easy case"], "What the login agent saw at step 2 (memory on)"
        insets = {
            "phone": _panel(browser, easy, easy["phone"], seen, 1.6),
            "13 minutes": _panel(browser, hard, hard["lead"], "In the demo's header (evaluator's view)", 1.1),
            "34 minutes": _panel(
                browser, arms, arms["lead"], "In the table of all campaigns (evaluator's view)", 1.6
            ),
        }
        camera = film(script, views, cards, insets)
        bands = Bands(browser, camera.frame)
        for shot in script.shots:
            for said in (None, *(cue.text for cue in cues(shot))):
                bands(shot.lower_third, said)
        browser.chromium.close()
        return camera, bands.made


def main() -> None:
    parser = argparse.ArgumentParser(description="Record the silent draft of the demo video.")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "generated" / "demo-video")
    parser.add_argument("--gif", type=Path, default=None, help="also write the README's loop to this file")
    parser.add_argument("--fonts", type=Path, default=None, help="folder with extra fonts (Linux servers)")
    parser.add_argument("--preview", action="store_true", help="only the contact sheet, no video")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # stop the demo and the browser too

    script = parse_script(SCRIPT.read_text(encoding="utf-8"))
    args.out.mkdir(parents=True, exist_ok=True)
    # The files of the last recording, and the README's loop, are replaced only when all the new ones are
    # complete.
    with tempfile.TemporaryDirectory(prefix="unfinished-", dir=args.out) as unfinished:
        new = Path(unfinished)
        loop = None if args.gif is None else new / "loop.gif"
        with tempfile.TemporaryDirectory(prefix="rta-video-", ignore_cleanup_errors=True) as private:
            camera, bands = prepare(script, Path(private), args.fonts, loop)
        if args.preview:
            pictures = previews(script, camera, bands)
        else:
            write_videos(script, camera, bands, new / "demo-captioned.mp4", new / "demo-clean.mp4")
            (new / "demo.srt").write_text(srt(script), encoding="utf-8")
            pictures = frames_of(new / "demo-captioned.mp4", script)
        contact_sheet(pictures, new / "contact-sheet.jpg")
        if loop is not None:
            shutil.copyfile(loop, args.gif)
            loop.unlink()
        for file in sorted(new.iterdir()):
            file.replace(args.out / file.name)
    print(f"written to {args.out}")


if __name__ == "__main__":
    main()
