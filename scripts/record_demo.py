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

Everything is offline: development world 100, rules agents, FakeMeko. The browser can reach nothing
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
SEED = 100  # the only world the video shows
FPS = 30
ON, OFF = "#f47230", "#257de0"  # the demo's own colours of memory on and memory off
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
    lower_third: str | None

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
        punctuation."""
        weights = [1.0 + (0.9 if w[-1] in ".?!" else 0.4 if w[-1] in ",:;" else 0.0) for w in self.words]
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
    end_card: Card


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


def _same(a: Sequence[str], b: Sequence[str]) -> bool:
    return [w.strip(".,:;?!").lower() for w in a] == [w.strip(".,:;?!").lower() for w in b]


def _seconds(clock: str) -> float:
    minutes, seconds = clock.split(":")
    return int(minutes) * 60 + int(seconds)


def parse_script(text: str) -> Script:
    """The shots, captions and cards of ``docs/video-script.md``; an error when it is not consistent."""
    flat = re.sub(r"\s+", " ", text)
    captions = re.findall(r'\*\*"([^"]+)"\*\*', flat)
    development = next((c for c in captions if c.startswith("Development world")), None)
    study = next((c for c in captions if c.startswith("Frozen v1 study")), None)
    if development is None or study is None:
        raise SystemExit("the script does not name its two lower-third captions")
    cards = {}
    for name in ("Start card", "End card"):
        found = re.search(rf'\*\*{name}\*\* \((\d+:\d\d)-(\d+:\d\d)[^)]*\): "([^"]+)"', flat)
        if found is None:
            raise SystemExit(f"the script does not describe the {name.lower()}")
        cards[name] = Card(_seconds(found[1]), _seconds(found[2]), found[3])
    shots = []
    for part in re.split(r"^### (?=\d+\. )", text, flags=re.M)[1:]:
        part = re.split(r"^#{2,3} ", part, flags=re.M)[0]
        head = re.match(r"(\d+)\. (.+) \((\d+:\d\d)-(\d+:\d\d)\)", part)
        said = re.search(r'\*\*Narration:\*\* "(.+?)"\s+\((\d+) words\)', part, flags=re.S)
        if head is None or said is None:
            raise SystemExit(f"shot without times or narration: {part.splitlines()[0]}")
        number = int(head[1])
        lower = None if number == 1 else study if number == 8 else development
        narration = re.sub(r"\s+", " ", said[1])
        shots.append(
            Shot(number, head[2], _seconds(head[3]), _seconds(head[4]), narration, int(said[2]), lower)
        )
    if [s.number for s in shots] != list(range(1, 9)):
        raise SystemExit("the script must have shots 1 to 8 in order")
    edges = [0.0, *(s.end for s in shots)]
    if [s.start for s in shots] != edges[:-1] or cards["End card"].start != edges[-1]:
        raise SystemExit("the shots and the end card must follow each other without gaps")
    return Script(tuple(shots), cards["Start card"], cards["End card"])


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
# of shots 3 and 4.
# (shot, spoken words, view, texts on that view)
FIGURES: tuple[tuple[int, str, str, tuple[str, ...]], ...] = (
    (2, "four channel agents", "intro", ("Four channel agents (login, device, transaction, support)",)),
    (2, "development world 100", "intro", ("development world 100",)),
    (2, "run twice", "intro", ("The same detector runs twice on the same events",)),
    (2, "third attack wave", "intro", ("Wave 3 is held out of the demo",)),
    (3, "In wave 1", "journey", ("Wave 1 · help-desk reset",)),
    (4, "Twelve days later", "journey", ("Thu 5 Nov 13:52", "Tue 17 Nov 14:57")),
    (4, "uses the same phone", "journey", ("and both used device",)),
    (4, "confirmed pattern-1", "journey", ("belongs to confirmed pattern-1",)),
    (4, "blocks at step 3", "journey", ("Memory on flags step 3", "gave a block")),
    (4, "first flags the cash-out itself", "journey", ("Memory off: caught at the harm", "cash-out")),
    (4, "fifty-nine minutes later", "journey", ("Flagged 59 min earlier",)),
    (4, "another crew of the same ring", "journey", ("Wave 2 · another crew of the same ring",)),
    (6, "the analyst confirms an attack", "meko", ("1 · An analyst confirmed it", "as a confirmed attack")),
    (6, "code writes a pattern card", "meko", ("wrote the card pattern-1.md to Meko's knowledge base",)),
    (
        6,
        "a later case that matches names it",
        "meko",
        ("matched pattern-1", "Its decision trace names the card"),
    ),
    (6, "it changes no score and no action", "meko", ("a card changes no score, action or guard verdict",)),
    (7, "One shows a false alarm", "walkthroughs", ("a genuine customer blocked", "is a false positive")),
    (7, "memory on flags five", "journey", ("5 of 139",)),
    (7, "memory off four", "journey", ("+1 vs memory off (4)",)),
    (8, "twenty fresh FakeMeko worlds", "results", ("twenty reported worlds", "FakeMeko")),
    (8, "108 of 120", "results", ("108 of 120",)),
    (8, "75 without it", "results", ("75 of 120",)),
    (8, "2 of 100", "results", ("2 of 100",)),
    (8, "against 10", "results", ("10 of 100",)),
)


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
# the next one after a text. The rows of a table drawn on a canvas come from its accessibility tree, a
# chart's points from its data.
LOCATE = r"""
({kind, text, after = [], row = null, trace = null, actions = null}) => {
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
  if (row !== null && next.tagName === 'TABLE') {
    const found = [...next.rows].find(r => r.textContent.includes(row));
    if (!found) return null;
    const box = own(found);  // a little lower than the row, so that its outline hides no other row's text
    return [{x: box.x, y: box.y + 6, w: box.w, h: box.h - 12}];
  }
  if (row !== null) {
    const found = [...next.querySelectorAll('[role=row]')].find(r => r.textContent.includes(row));
    if (!found) return null;
    const count = Number(next.querySelector('[role=grid]').getAttribute('aria-rowcount'));
    const box = own(next), h = box.h / count, above = Number(found.getAttribute('aria-rowindex')) - 1;
    return [{x: box.x, y: box.y + h * above, w: box.w, h}];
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
() => document.body.innerText + '\\n' + [...document.querySelectorAll('canvas [role=row]')]
  .map(r => r.textContent).join('\\n')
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
.doc .fold {{border: 1px solid #ddd; border-radius: 8px; padding: 7px 14px; margin: 8px 0; font-size: 15px}}
.doc .contents {{border: 1px solid #ddd; border-radius: 8px; padding: 6px 22px; margin: 22px 0}}
.card {{height: 930px; background: {DARK}; color: #fff; display: flex; flex-direction: column;
        justify-content: center; align-items: center; text-align: center}}
.card h1 {{font-size: 104px; line-height: 1.1; margin: 0}}
.card hr {{width: 180px; border: 0; border-top: 8px solid {ON}; margin: 44px 0}}
.card p {{font-size: 44px; line-height: 1.35; margin: 0; max-width: 1300px; color: #d7dce3;
          text-wrap: balance}}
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
    # The toolbar's "Deploy" button is Streamlit's, not the demo's.
    env = {**os.environ, "STREAMLIT_CLIENT_TOOLBAR_MODE": "minimal"}
    url, log = f"http://127.0.0.1:{port}", work / "streamlit.log"
    with log.open("wb") as out:
        app = subprocess.Popen(command, cwd=ROOT, env=env, stdout=out, stderr=out)  # noqa: S603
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
CHART = "Campaign on the timeline"
WHY = "Memory recognised a confirmed attack pattern"  # only memory on's column has this sentence
TITLE = {
    "title": place("Remember the Attacker"),
    "opening": place("Four channel agents (login"),
    "agents": place("Four channel agents (login, device, transaction, support)", "text"),
    "confirms": place("When an analyst confirms an attack, the memory arm keeps it as a pattern", "text"),
}
JOURNEY = {
    "earlier": place("flagged earlier", "card"),
    "genuine": place("Genuine customers flagged", "card"),
    "tab": place("From wave 1 to wave 2", "text"),
    "story": place("One confirmed attack, a later campaign, two arms"),
    "evaluator": place("Evaluator's view: campaigns, crews, rings"),
    "wave 1": place("Wave 1 ·", "card", "two arms"),
    "confirmed": place("Analyst confirms the attack", "card"),
    "wave 2": place("Wave 2 ·", "card", "Analyst confirms the attack"),
    "flagged": place("Flagged", "card", "Analyst confirms the attack"),
    "ring": place("Evaluator's view (labels, after the run): pattern-1 came from"),
    "picker": place(CHART),
    "timeline": place(CHART, "plot"),
    "matches": place("memory on matches pattern-1", "text"),
    "on blocks": place(CHART, "plot", trace="Memory on", actions=FLAG),
    "off steps up": place(CHART, "plot", trace="Memory off", actions=["step-up"]),
    "off flags": place(CHART, "plot", trace="Memory off", actions=FLAG),
    "why": place("Why? The decision trace"),
    "step": place("step 3", "text", "Event to explain"),
    "off action": place("The event raised signals", "block", "Event to explain"),
    "on action": place("The event raised signals", "block", "Event to explain", "The event raised signals"),
    "recognised": place(WHY, "card"),
    "guard": place("Guard.", "block", WHY),
    "match": place("exact indicator match: an identifier", "block", WHY, "Guard."),
    "observed": place("Channel agents' observations", "block", WHY),
    "observations": place("Channel agents' observations", "table", WHY),
    "used": place("Memories used", "block", WHY),
    "memories": place("Memories used", "table", WHY),
    "no scores": place("the search score plays no part", "text", WHY),
}
INTRO = {
    "title": place("Remember the Attacker"),
    "replay": place("Replay"),
    "world": place("Development world"),
    "choice": place("Development world", "choice"),
    "arms": place("Memory off: arm A's shape"),
    "actions": place("Actions"),
    "what": place("What am I looking at?", "card"),
    "not a result": place("A development world, not a result", "text"),
    "rules agents": place("with rules agents on FakeMeko: no API keys, no Meko quota", "text"),
    "held out": place("Wave 3 is held out of the demo", "card"),
}
CARD = "pattern-1.md"  # the card of the pattern in shots 3 and 4
MEKO = {
    "learned": place("What the system learned, and who confirmed it"),
    "confirmed": place("1 · An analyst confirmed it", "card"),
    "written down": place("2 · The system wrote it down", "card"),
    "matched": place("3 · A later case matched it", "card"),
    "not known": place("4 · What it still does not know", "card"),
    "cards": place("Pattern cards in the knowledge base (memory on)", "table"),
    "note": place("Explanation only: a card changes no score"),
    "only explains": place("a card changes no score, action or guard verdict", "text"),
    "card": place(f"Read the card {CARD}"),
    "steps": place("Ordered steps", "block", f"Read the card {CARD}"),
    "tempo": place("Tempo", "block", f"Read the card {CARD}"),
    "used": place("How Meko is used"),
    "features": place("How Meko is used", "table"),
    "signals": place("How Meko is used", "table", row="Shared memory"),
    "patterns": place("How Meko is used", "table", row="Confirmed-pattern memory"),
    "turns": place("How Meko is used", "table", row="Conversations as decision traces"),
    "playbooks": place("How Meko is used", "table", row="Knowledge base"),
    "case files": place("How Meko is used", "table", row="Artifacts"),
}
WALKTHROUGHS = {
    "title": place("Trace walkthroughs: world 100"),
    "generated": place("Generated by rta walkthrough from the run outputs", "text"),
    "contents": place("The three walkthroughs", "card"),
    "truth": place("Evaluator's view (ground truth", "block", "Update", "Walkthrough 2:", "Update"),
    "why": place("Why this case: Showcase 2"),
    "false alarm": place("a genuine customer blocked", "text", "Why this case: Showcase 2"),
    "labels": place("Why this case: Showcase 2", "table"),
}
STUDY = {
    "title": place("Results of the frozen v1 study"),
    "pre-registered": place("pre-registered study", "text"),
    "frozen": place("frozen in the tuning freeze", "text"),
    "in short": place("In short"),
    "returning": place("Memory caught returning attackers earlier."),
    "108": place("108 of 120", "text", "In short"),
    "75": place("75 of 120", "text", "In short"),
    "same rate": place("about the same share of genuine customers flagged", "text", "In short"),
    "new attacks": place("Memory did not help against new attacks."),
    "chart": place("Early catches per wave and genuine customers flagged", "image"),
}


def fold_updates(markdown: str) -> str:
    """The walkthroughs with every case update folded to its heading and a list of the three on top.

    The full file is a thousand lines. Nothing is reworded: the list repeats each walkthrough's own
    "Why this case" words, which are part of its evaluator's view. A line on the page says what was
    added and folded."""
    out, folded = [], False
    for line in markdown.splitlines():
        if line.startswith("#"):
            folded = line.startswith("#### Update ")
        if not folded or line.startswith("#"):
            out.append(line)
    names = re.findall(r"^## (Walkthrough \d+: case-\d+)", markdown, flags=re.M)
    reasons = re.findall(r"^Why this case: Showcase \d+, ([^:\n]+):", markdown, flags=re.M)
    if len(names) != 3 or len(reasons) != 3:
        raise SystemExit("the walkthroughs do not have three showcases")
    listed = "\n".join(f"- **{n}**: {r}" for n, r in zip(names, reasons, strict=True))
    top = next(i for i, line in enumerate(out) if line.startswith("## "))
    contents = (
        f"The three walkthroughs (evaluator's words for why each case was picked):\n\n{listed}\n\n"
        "*Changed for this video only: this list was added, and each case update is folded to its heading.*\n"
    )
    return "\n".join([*out[:top], "<!--contents-->", "", contents, "<!--/contents-->", "", *out[top:]])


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
    body = re.sub(r"<h4>(Update .+?)</h4>", r'<div class="fold">▸ &nbsp;\1</div>', body)
    body = body.replace("<p>&lt;!--contents--&gt;</p>", '<div class="contents">')
    body = body.replace("<p>&lt;!--/contents--&gt;</p>", "</div>")
    policy = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:"
    return f'<meta http-equiv="Content-Security-Policy" content="{policy}"><div class="doc">{body}</div>'


def _document(browser: Browser, name: str, body: str, places: dict[str, dict[str, Any]]) -> View:
    page = browser.page(1600, 900, 2)
    page.set_content(f"<style>{browser.look}</style>{body}")
    view = _photograph(page, name, 2, places)
    page.close()
    return view


TITLE_WIDTH = 560  # a narrow window: the title and its paragraph fill the picture, in large letters


def photograph_all(browser: Browser, url: str, runs: Path, work: Path) -> dict[str, View]:
    """Every view of the video."""
    page = _open_demo(browser, url, TITLE_WIDTH, 3)
    title = _title(_photograph(page, "title", 3, TITLE), Frame())
    page.close()
    page = _open_demo(browser, url, 1600)
    _lay_out(page, 1600)
    views = {"title": title, "intro": _photograph(page, "intro", 2, INTRO)}
    _hide_sidebar(page)
    _lay_out(page, 1600)
    views["journey"] = _photograph(page, "journey", 2, JOURNEY)
    page.get_by_role("tab", name="Meko context").click()
    page.get_by_role("heading", name="A case's Meko context").wait_for()
    page.get_by_text(f"Read the card {CARD}").click()
    page.get_by_text(f"Pattern card {CARD.removesuffix('.md')}", exact=True).wait_for()
    _lay_out(page, 1600)
    views["meko"] = _photograph(page, "meko", 2, MEKO)
    page.close()

    written = work / "walkthroughs.md"
    names = [f"demo-seed-{SEED}-memory-patterns-rules", f"demo-seed-{SEED}-memory-off-rules"]
    _rta("walkthrough", *(str(runs / n) for n in names), "--out", str(written))
    folded = fold_updates(written.read_text(encoding="utf-8"))
    views["walkthroughs"] = _document(browser, "walkthroughs", render_markdown(folded, work), WALKTHROUGHS)
    study = render_markdown(
        RESULTS.read_text(encoding="utf-8").split("\n## Primary endpoint")[0], RESULTS.parent
    )
    views["results"] = _document(browser, "results", study, STUDY)
    return views


def check_figures(script: Script, views: dict[str, View]) -> None:
    """Stop unless every spoken figure is on the page that the video shows with it."""
    wrong = []
    for number, spoken, view, texts in FIGURES:
        script.shots[number - 1].when(spoken)  # an error when it is no longer in the narration
        page = re.sub(r"\s+", " ", views[view].text)
        wrong += [f"shot {number} says {spoken!r}, but {view} has no {t!r}" for t in texts if t not in page]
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
        """Show ``rects`` from ``at`` on, in the middle, or with nothing above them if ``top``."""
        camera = self._fit(view, rects, zoom)
        if top:
            camera = Rect(camera.x, around(*rects).y, camera.w, camera.h)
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
        x = min(max(target.x + target.w / 2 - w / 2, 0), page_w - w)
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
    s1, s2, s3, s4, s5, s6, s7, s8 = script.shots
    intro, journey, meko = views["intro"], views["journey"], views["meko"]
    walk, study = views["walkthroughs"], views["results"]

    c.cut(0, cards["start"], *cards["start"].at["all"], zoom=1)
    title = views["title"]
    c.move(script.start_card.end, title, title["all"], over=0.6, zoom=4)
    c.highlight(s1.when("Each channel sees"), s1.when("and most detectors"), title.at["agents"])
    c.highlight(s1.when("and most detectors"), s1.end, title.at["confirms"])

    c.cut(s2.start, intro, intro["replay"], intro["title"], intro["what"], intro["held out"])
    c.move(
        s2.when("This is a replay"), intro, intro["replay"], intro["world"], intro["arms"], intro["actions"]
    )
    c.mark(s2.when("development world 100"), s2.when("run twice"), [around(intro["world"], intro["choice"])])
    c.mark(s2.when("run twice"), s2.when("Rules agents"), intro.at["arms"])
    c.move(s2.when("agents on FakeMeko"), intro, intro["what"], intro["held out"])
    c.highlight(s2.when("agents on FakeMeko"), s2.when("The demo hides"), intro.at["rules agents"])
    c.mark(s2.when("The demo hides"), s2.when("A development world, not"), intro.at["held out"])
    c.highlight(s2.when("A development world, not"), s2.end, intro.at["not a result"])

    cards_row = [
        journey[n] for n in ("tab", "story", "evaluator", "wave 1", "confirmed", "wave 2", "flagged")
    ]
    c.cut(s3.start, journey, *cards_row)
    c.mark(s3.when("a help-desk takeover"), s3.when("and the analyst"), journey.at["wave 1"])
    c.mark(s3.when("and the analyst"), s3.end, journey.at["confirmed"])

    c.mark(s4.start, s4.when("Memory on recognises"), journey.at["wave 2"])
    chart = [journey[n] for n in ("ring", "picker", "timeline")]
    c.move(s4.when("recognises confirmed"), journey, *chart, over=1.4)
    c.highlight(s4.when("recognises confirmed"), s4.when("Memory off asks"), journey.at["matches"])
    c.mark(s4.when("and blocks at"), s4.when("Memory off asks"), journey.at["on blocks"][:1])
    c.mark(s4.when("asks for step-ups"), s4.when("but first flags"), journey.at["off steps up"], OFF)
    c.mark(s4.when("but first flags"), s4.when("The evaluator's view"), journey.at["off flags"][:1], OFF)
    c.insets.append(
        Inset(
            s4.when("fifty-nine minutes"),
            s4.when("this is another crew"),
            insets["earlier"],
            _part(journey["timeline"], 0.2, 0.1, 0.4, 0.5),
        )
    )
    c.mark(s4.when("The evaluator's view"), s4.end, journey.at["ring"])

    # Nothing above "Why?" may show: the end of the step table is there, without its "(evaluator)" header.
    both = [journey[n] for n in ("why", "step", "off action", "on action")]
    c.cut(s5.start, journey, *both, top=True)
    c.highlight(s5.start + 0.6, s5.when("why the guard"), journey.at["step"])
    column = [journey[n] for n in ("off action", "on action", "recognised", "guard", "match")]
    c.move(s5.when("the guard allows"), journey, *column, over=1.2)
    c.mark(
        s5.when("the guard allows"),
        s5.when("what each channel"),
        [journey["guard"], *journey.at["recognised"]],
    )
    lower = [_wide(journey, journey[n]) for n in ("observed", "observations", "used", "memories")]
    c.move(s5.when("channel agent saw"), journey, *lower, over=1.2)
    c.mark(s5.when("channel agent saw"), s5.when("which memories"), journey.at["observations"])
    c.mark(s5.when("which memories"), s5.when("Search scores"), journey.at["memories"])
    last = [_wide(journey, journey[n]) for n in ("used", "memories", "no scores")]
    c.move(s5.when("scores never"), journey, *last, over=1)
    c.highlight(s5.when("scores never"), s5.end, journey.at["no scores"])

    boxes = [meko[n] for n in ("learned", "confirmed", "written down", "matched", "not known")]
    c.cut(s6.start, meko, *boxes, meko["cards"], meko["note"])
    c.mark(s6.when("when the analyst"), s6.when("code writes"), meko.at["confirmed"])
    c.mark(s6.when("code writes"), s6.when("and a later case"), meko.at["written down"])
    c.mark(s6.when("and a later case"), s6.when("The card only"), meko.at["matched"])
    c.move(s6.when("only explains"), meko, meko["note"], meko["card"], meko["steps"], meko["tempo"], over=1.2)
    c.highlight(s6.when("only explains"), s6.when("Here is how"), meko.at["only explains"])
    c.move(s6.when("shared signals"), meko, meko["used"], meko["features"], over=1.4)
    rows = [("signals", "shared signals"), ("patterns", "confirmed-pattern search"),
            ("turns", "one conversation turn"), ("playbooks", "a playbook knowledge"),
            ("case files", "and case files")]  # fmt: skip
    ends = [*(s6.when(said) for _, said in rows[1:]), s6.end]
    for (row, said), end in zip(rows, ends, strict=True):
        c.mark(s6.when(said), end, meko.at[row])

    c.cut(s7.start, walk, walk["title"], walk["contents"])
    c.highlight(s7.when("generated from"), s7.when("One shows"), walk.at["generated"])
    # A fade: scrolling would show the first walkthrough's outcomes after their label has left the picture.
    c.move(s7.when("a false alarm"), walk, walk["truth"], walk["why"], walk["labels"], over=0.8, fade=True)
    c.highlight(s7.when("a false alarm"), s7.when("here memory on"), walk.at["false alarm"])
    beside = _part(walk["labels"], 0.5, 0, 1, 1)
    c.insets.append(Inset(s7.when("here memory on"), s7.end, insets["genuine"], beside))

    c.cut(s8.start, study, study["title"], study["pre-registered"], study["frozen"])
    c.highlight(
        s8.when("preregistered"), s8.when("On twenty"), [*study.at["pre-registered"], *study.at["frozen"]]
    )
    c.move(s8.when("fresh FakeMeko"), study, study["in short"], study["returning"], study["new attacks"])
    c.highlight(s8.when("caught 108"), s8.when("at about the same"), study.at["108"])
    c.highlight(s8.when("against 75"), s8.when("at about the same"), study.at["75"])
    c.highlight(s8.when("at about the same"), s8.when("Against new attacks"), study.at["same rate"])
    c.mark(s8.when("Against new attacks"), s8.when("2 of 100"), study.at["new attacks"])
    c.move(s8.when("2 of 100"), study, study["chart"], over=1.4)
    c.cut(s8.end, cards["end"], *cards["end"].at["all"], zoom=1)
    return c


def _wide(view: View, r: Rect) -> Rect:
    """``r`` as wide as the page's content, so that no neighbour of it is cut in half."""
    return Rect(view["story"].x, r.y, view["story"].w, r.h)


def _part(r: Rect, left: float, top: float, right: float, bottom: float) -> Rect:
    """A part of ``r``, in shares of its width and height."""
    return Rect(r.x + left * r.w, r.y + top * r.h, (right - left) * r.w, (bottom - top) * r.h)


def _title(view: View, frame: Frame) -> View:
    """The demo's title and opening paragraph alone on a white page: shot 1 shows no figures."""
    from PIL import Image

    s, margin = view.scale, 8
    r = around(view["title"], view["opening"])
    crop = [round(v * s) for v in (r.x - margin, r.y - margin, r.x + r.w + margin, r.y + r.h + margin)]
    w = r.w + 2 * margin + 60
    h = w * frame.demo / frame.width
    page = Image.new("RGB", (round(w * s), round(h * s)), "#ffffff")
    x, y = r.x - margin - 30, r.y - margin - (h - r.h - 2 * margin) / 2
    page.paste(view.image.crop(crop), (crop[0] - round(x * s), crop[1] - round(y * s)))
    places = {n: tuple(Rect(q.x - x, q.y - y, q.w, q.h) for q in view.at[n]) for n in ("agents", "confirms")}
    return View("title", page, s, "", {**places, "all": (Rect(0, 0, w - 44, h - 44),)})


# ----- writing the files ---------------------------------------------------------------------------


class Bands:
    """The dark band below the demo, as raw picture rows, one per pair of captions."""

    def __init__(self, browser: Browser, frame: Frame) -> None:
        self.browser, self.frame = browser, frame
        self.made: dict[tuple[str | None, str | None], bytes] = {}

    def __call__(self, lower: str | None, said: str | None) -> bytes:
        from PIL import Image

        if (lower, said) not in self.made:
            f, unit = self.frame, self.frame.band / 150

            def size(height: int, font: int, line: int) -> str:
                return f"height:{height * unit}px;font-size:{font * unit}px;line-height:{line * unit}px"

            tag = f"<span>{html.escape(lower)}</span>" if lower else ""
            body = (
                f'<div class="band" style="height:{f.band}px;padding:{12 * unit}px {40 * unit}px">'
                f'<div class="lower" style="{size(34, 25, 34)}">{tag}</div>'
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


def captions_at(script: Script, t: float) -> tuple[str | None, str | None]:
    """(lower third, subtitle) at second ``t``."""
    shot = next((s for s in script.shots if s.start <= t < s.end), None)
    if shot is None:
        return None, None
    return shot.lower_third, next((c.text for c in cues(shot) if c.start <= t < c.end), None)


def write_videos(
    script: Script,
    camera: Camera,
    bands: dict[tuple[str | None, str | None], bytes],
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
    """The start, middle and end of every shot, and the end card."""
    out = []
    for s in script.shots:
        out += [(f"shot {s.number} start", s.start + 0.5), (f"shot {s.number} middle", (s.start + s.end) / 2),
                (f"shot {s.number} end", s.end - 0.7)]  # fmt: skip
    return [*out, ("end card", (script.end_card.start + script.end_card.end) / 2)]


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
    script: Script, camera: Camera, bands: dict[tuple[str | None, str | None], bytes]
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
    (3.4, "Wave 1: the analyst confirms an attack. Memory on keeps it as pattern-1."),
    (3.2, "Wave 2: another crew of the same ring uses the same phone."),
    (3.2, "Memory on recognises pattern-1 and blocks at step 3."),
    (3.7, "Memory off first flags the cash-out, 59 minutes later."),
)


def write_gif(view: View, bands: Bands, lower: str, path: Path, work: Path) -> None:
    from PIL import Image

    c, (one, two, three, four) = Camera(GIF_FRAME), (s for s, _ in GIF_STORY)
    story = [view[n] for n in ("story", "evaluator", "wave 1", "confirmed", "wave 2", "flagged")]
    chart = [view[n] for n in ("ring", "picker", "timeline")]
    c.cut(0, view, *story)
    c.mark(0, one, [*view.at["wave 1"], *view.at["confirmed"]])
    c.mark(one, one + two - 0.2, view.at["wave 2"])
    c.move(one + two + 0.8, view, *chart, over=0.8)
    c.mark(one + two + 0.8, one + two + three, view.at["on blocks"][:1])
    c.highlight(one + two + 0.8, one + two + three, view.at["matches"])
    c.mark(one + two + three, one + two + three + four, view.at["off flags"][:1], OFF)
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
    print(f"{path}: {total:.1f} s, {path.stat().st_size / 1e6:.2f} MB")


def _panel(browser: Browser, view: View, rect: Rect, scale: float) -> Image.Image:
    """A figure of the demo's header in a frame, to lay over another view."""
    from PIL import Image

    s = view.scale
    piece = view.image.crop([round(v * s) for v in (rect.x, rect.y, rect.x + rect.w, rect.y + rect.h)])
    data = io.BytesIO()
    piece.save(data, "PNG")
    body = (
        f'<div class="inset"><p>In the demo\'s header (evaluator\'s view)</p><img width="{rect.w:.0f}" '
        f'src="data:image/png;base64,{base64.b64encode(data.getvalue()).decode()}"></div>'
    )
    return Image.open(io.BytesIO(browser.html(body, 900, scale=scale, select=".inset"))).convert("RGB")


def prepare(
    script: Script, work: Path, fonts: Path | None, gif: Path | None
) -> tuple[Camera, dict[tuple[str | None, str | None], bytes]]:
    """Everything the video needs from the demo and the browser: the film and its caption bands. Both
    programs are closed again before the video is written, so that they do not hold memory with it."""
    from PIL import Image
    from playwright.sync_api import sync_playwright

    runs = work / "runs"
    _rta("demo", "--prepare-only", "--seed", str(SEED), "--runs", str(runs))
    with running_demo(runs, work) as url, sync_playwright() as playwright:
        browser = Browser(playwright, fonts, work)
        browser.check_fonts()
        views = photograph_all(browser, url, runs, work)
        check_figures(script, views)
        if gif is not None:
            page = _open_demo(browser, url, 1100)
            _hide_sidebar(page)
            _lay_out(page, 1100)
            narrow = _photograph(page, "journey, narrow", 2, JOURNEY)
            page.close()
            write_gif(narrow, Bands(browser, GIF_FRAME), script.shots[1].lower_third or "", gif, work)
        cards = {}
        for name, card in (("start", script.start_card), ("end", script.end_card)):
            line = html.escape(card.text)
            body = f'<div class="card"><h1>Remember the Attacker</h1><hr><p>{line}</p></div>'
            picture = Image.open(io.BytesIO(browser.html(body, 1920, select=".card"))).convert("RGB")
            cards[name] = View(name, picture, 1, card.text, {"all": (Rect(22, 22, 1876, 886),)})
        journey, sizes = views["journey"], {"earlier": 1.3, "genuine": 1.7}
        insets = {n: _panel(browser, journey, journey[n], size) for n, size in sizes.items()}
        camera = film(script, views, cards, insets)
        bands = Bands(browser, camera.frame)
        bands(None, None)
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
    with tempfile.TemporaryDirectory(prefix="rta-video-", ignore_cleanup_errors=True) as private:
        camera, bands = prepare(script, Path(private), args.fonts, args.gif)
    # The files of the last recording are replaced only when all the new ones are complete.
    with tempfile.TemporaryDirectory(prefix="unfinished-", dir=args.out) as unfinished:
        new = Path(unfinished)
        if args.preview:
            pictures = previews(script, camera, bands)
        else:
            write_videos(script, camera, bands, new / "demo-captioned.mp4", new / "demo-clean.mp4")
            (new / "demo.srt").write_text(srt(script), encoding="utf-8")
            pictures = frames_of(new / "demo-captioned.mp4", script)
        contact_sheet(pictures, new / "contact-sheet.jpg")
        for file in sorted(new.iterdir()):
            file.replace(args.out / file.name)
    print(f"written to {args.out}")


if __name__ == "__main__":
    main()
