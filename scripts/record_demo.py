"""Shared browser and encoding helpers. For the current cut see demo_cut.py.

Record the archived draft of the demo video from ``docs/video-script-archive.md``.

Playwright, the browser and ffmpeg are not dependencies of the project, so ``uv`` adds them for the run::

    uv run --with playwright playwright install chromium-headless-shell    # once
    uv run --extra ui --with playwright --with imageio-ffmpeg python scripts/record_demo.py --archive

It writes to ``--out`` (default ``data/generated/demo-video``, ignored by git):

- ``demo-captioned.mp4``: the narration burned in as subtitles;
- ``demo-clean.mp4``: the same pictures without subtitles, to narrate over;
- ``demo.srt``: the subtitles as a file;
- ``contact-sheet.jpg``: the start, middle and end of every shot, taken from the captioned MP4.

``--gif PATH`` also writes the README's short loop, ``--preview`` only the contact sheet, and
``--portal FOLDER`` puts pictures of Meko's own portal into the shot that is kept for them.

The shots' times, the narration, the lower-third captions and the cards are read from the script, so
a change there changes the video. What the camera shows with which words is in ``film`` below, and the
text of the demo loop in ``GIF_STORY``. The recorder starts the demo on 127.0.0.1 and drives a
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
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "docs" / "video-script-archive.md"
# The pages that the figures of the study, the test without identifiers and the Meko card come from.
SOURCES = {
    "results": ROOT / "docs" / "results.md",
    "stress worlds": ROOT / "docs" / "stress-worlds.md",
    "meko usage": ROOT / "docs" / "meko-usage.md",
}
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
class MekoRow:
    part: str
    what: str
    live: str  # "in the detector" or "by hand: ..."


@dataclass(frozen=True)
class Script:
    shots: tuple[Shot, ...]
    cards: dict[str, str]  # the texts of the cards, by the name that the script gives them
    meko: tuple[MekoRow, ...]


@dataclass(frozen=True)
class Bar:
    figure: str  # as it is written: "108" or "3.48"
    unit: str  # "of 120" or "steps"
    share: float  # how much of the track it fills
    arm: str


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


def spoken(word: str) -> int:
    """How many words are spoken for ``word``: "108" is "one hundred and eight", "3.48" is "three point
    four eight"."""
    digits = re.findall(r"\d+", word)
    if not digits:
        return 1
    if decimal := re.search(r"(?<!\d)\d\.(\d+)", word):
        return 2 + len(decimal[1])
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


# The shot that each card fills. Four show two figures as bars; the end card repeats the result card's.
CARDS = {
    "Result card": 2,
    "No-identifier card": 8,
    "Early card": 9,
    "Meko card": 10,
    "New-attacks card": 12,
    "End card": 13,
}
BARS = ("Result card", "No-identifier card", "Early card", "New-attacks card")
SLOT = 11  # the shot that pictures of Meko's portal can take


def parse_script(text: str, portal: bool = False) -> Script:
    """The shots, captions and cards of ``docs/video-script-archive.md``; an error when it is not consistent.
    With ``portal``, the slot has the narration and the caption for pictures of Meko's portal."""
    flat = re.sub(r"\s+", " ", text)
    captions = {}
    for numbers, caption in re.findall(r'- shots? ([\d, and-]+): \*\*"([^"]+)"\*\*', flat):
        for part in re.split(r", | and ", numbers):
            first, _, last = part.partition("-")
            captions.update(dict.fromkeys(range(int(first), int(last or first) + 1), caption))
    cards = {}
    for name, number in CARDS.items():
        found = re.search(rf'\*\*{name}\*\* \(shot {number}\): "([^"]+)"', flat)
        if found is None:
            raise SystemExit(f"the script does not describe the {name} of shot {number}")
        cards[name] = found[1]
    note = re.search(r'\*\*Meko card\'s note:\*\* "([^"]+)"', flat)
    rows = _table(text.partition("**Meko card**")[2])
    if note is None or not rows:
        raise SystemExit("the script does not give the Meko card's rows and its note")
    cards["Meko card's note"] = note[1]
    shots = []
    for part in re.split(r"^### (?=\d+\. )", text, flags=re.M)[1:]:
        part = re.split(r"^#{2,3} ", part, flags=re.M)[0]
        head = re.match(r"(\d+)\. (.+) \((\d+:\d\d)-(\d+:\d\d)\)\n", part)
        said = _said("Narration", part)
        if head is None or said is None:
            raise SystemExit(f"shot without times or narration: {part.splitlines()[0]}")
        number = int(head[1])
        if number not in captions:
            raise SystemExit(f"the script names no lower-third caption for shot {number}")
        times = _seconds(head[3]), _seconds(head[4])
        shots.append(Shot(number, head[2], *times, *said, captions[number]))
    if [s.number for s in shots] != list(range(1, 14)):
        raise SystemExit("the script must have shots 1 to 13 in order")
    if [s.start for s in shots] != [0.0, *(s.end for s in shots[:-1])]:
        raise SystemExit("the shots must follow each other without gaps")
    if portal:
        said = _said("Narration with portal pictures", text)
        caption = re.search(r'\*\*Caption with portal pictures:\*\* "([^"]+)"', flat)
        if said is None or caption is None:
            raise SystemExit("the script gives no narration and caption for the portal's pictures")
        shots[SLOT - 1] = replace(
            shots[SLOT - 1], narration=said[0], words_noted=said[1], lower_third=caption[1]
        )
    return Script(tuple(shots), cards, tuple(MekoRow(*row) for row in rows))


def _said(name: str, text: str) -> tuple[str, int] | None:
    """The words after ``name`` and the number of words noted behind them."""
    found = re.search(rf'\*\*{name}:\*\* "(.+?)"\s+\((\d+) words\)', text, flags=re.S)
    return None if found is None else (re.sub(r"\s+", " ", found[1]), int(found[2]))


def _table(text: str) -> list[list[str]]:
    """The rows of the first table in some Markdown, without its header, each as its cells."""
    lines = re.search(r"^\|.+\|\n\|[-|]+\|\n((?:\|.+\|\n)+)", text, flags=re.M)
    if lines is None:
        return []
    return [[cell.strip(" *") for cell in line.strip("|").split("|")] for line in lines[1].splitlines()]


def bars_of(text: str) -> tuple[str, list[Bar], str]:
    """A card's heading, its two bars and its note."""
    one = r"(\d+(?:\.\d+)?) (of \d+|steps)"
    found = re.fullmatch(rf"(.+?): {one} (with .+?), {one} (without .+?)\. (.+)", text)
    if found is None:
        raise SystemExit(f"not '...: N of M with ..., N of M without .... ...' (or N steps): {text}")
    if found[3] != found[6]:
        raise SystemExit(f"a card compares {found[3]!r} with {found[6]!r}")
    # Steps have no whole to be a part of: the track is as long as the next whole number of them.
    figures = float(found[2]), float(found[5])
    whole = int(found[3][3:]) if found[3].startswith("of ") else -(-max(figures) // 1)
    bars = [Bar(found[n], found[n + 1], float(found[n]) / whole, found[n + 2]) for n in (2, 5)]
    return found[1], bars, found[8]


def page_text(path: Path) -> str:
    """The text of one of our own Markdown pages, with one space between words and between cells."""
    flat = re.sub(r"\s+", " ", path.read_text(encoding="utf-8").replace("*", ""))
    return re.sub(r" \|(?= )", "", flat)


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
# the page it is shown on, or on the page of ``SOURCES`` it comes from. The recorder stops when one is
# missing. The demo loop repeats the claims of shots 1 and 4. The demo's text has no space between the
# name of a run and the label "evaluator's view" beside it.
# (shot, spoken words, view or source, texts on it)
FIGURES: tuple[tuple[int, str, str, tuple[str, ...]], ...] = (
    (1, "The same crew", "first screen", ("the same crew again", "by crew static, the crew of W1-02")),
    (1, "never flags it", "first screen", ("Memory offevaluator's view Never flagged",)),
    (
        1,
        "blocks the attack 13 minutes before the cash-out",
        "first screen",
        ("Memory onevaluator's view Blocked 13 min before the cash-out",),
    ),
    (2, "twenty synthetic worlds", "results", ("All data is synthetic", "twenty reported worlds")),
    (2, "memory caught 108 of 120", "results", ("arm C (shared memory", "caught 108 of 120 campaigns")),
    (2, "Without memory, 75", "results", ("75 of 120 for arm A, the same model agents without memory",)),
    (
        2,
        "False alarms stayed about the same",
        "results",
        ("about the same share of genuine customers flagged (A 126, C 125 of 2,680: 4.7% for both",),
    ),
    (2, "FakeMeko stood in", "results", ("All runs used FakeMeko, the in-process stand-in for Meko",)),
    (3, "Four agents", "wide", ("Four fraud agents share a memory built for Meko",)),
    (3, "When an analyst confirms an attack", "wide", ("an attack confirmed once can be recognised again",)),
    (3, "one chosen example", "wide", ("One chosen example, not a result",)),
    (3, "replayed twice", "wide", ("The same detector runs twice on the same events",)),
    (4, "reuses nothing", "first screen", ("No exact identifier of a confirmed attack matched by then",)),
    (4, "its steps follow", "first screen", ("follows the ordered steps of confirmed pattern-2",)),
    (
        4,
        "recognises them at step 5",
        "first screen",
        (
            "What memory on knows: step 5 of 6 follows",
            "At step 5 of 6 the score is 76 with memory and 64 without",
        ),
    ),
    (
        4,
        "peaks at 71, one point under the cutoff",
        "first screen",
        ("its score peaks at 71, 1 point under the cutoff of 72",),
    ),
    (5, "three patterns came back", "trace", ("The patterns datapack returned 3 patterns",)),
    (5, "accepted one and rejected two", "trace", ("Code accepted pattern-2 and rejected the other 2",)),
    (5, "The search score plays no part", "trace", ("the search score plays no part",)),
    (
        6,
        "What if nobody confirmed the earlier attack?",
        "what-if",
        ("nobody told the detector", "memory on was replayed without confirmed-2"),
    ),
    (6, "no block", "what-if", ("Memory on, without confirmed-2evaluator's view Never flagged",)),
    (
        6,
        "64, not 76",
        "what-if",
        ("At step 5 of 6 the score is 64 without confirmed-2 and 76 with all confirmations",),
    ),
    (
        6,
        "the block is back",
        "taught",
        ("You taught the detector.", "Memory onevaluator's view Blocked 13 min before the cash-out"),
    ),
    (
        7,
        "Eleven days after a confirmed attack, the same device",
        "easy case",
        ("11 days earlier an analyst had confirmed an attack that used the same device (confirmed-1)",),
    ),
    (
        7,
        "blocks 34 minutes before the cash-out",
        "easy case",
        ("Memory onevaluator's view Blocked 34 min before the cash-out", "Blocked only at the cash-out"),
    ),
    (7, "an exact identifier", "easy case", ("exact indicator match", "looked up in process, not by search")),
    (
        7,
        "Most of memory's extra catches in the study had one",
        "results",
        ("Of the 35 campaigns that only C caught early, 30 had an exact identifier of a confirmed attack",),
    ),
    (8, "reuse no identifier at all", "stress worlds", ("No wave-2 campaign reuses any exact indicator",)),
    (8, "on development worlds", "stress worlds", ("Rules agents on FakeMeko, development worlds 100-119",)),
    (8, "58 of 120", "stress worlds", ("reuse-0-shown-ring-0 0 49 → 53 2 → 58 +46.7",)),
    (8, "Without memory, 2", "stress worlds", ("arm A catches 2 of 120. Arm C catches 58",)),
    (
        8,
        "Their steps gave them away",
        "stress worlds",
        ("comes from behaviour matches and corroboration, not from reused infrastructure",),
    ),
    (
        9,
        "3.48 steps before the harm, on average",
        "results",
        ("On average over the 120 campaigns, C's first flag came 3.48 steps",),
    ),
    (9, "Without memory, 1.68", "results", ("before the harm, A's 1.68 steps",)),
    (9, "Half of that lead", "results", ("0.90 of the 1.80 steps",)),
    (9, "no Meko needed", "results", ("The points behind the earlier flags need no Meko.",)),
    (10, "Meko has six jobs", "meko usage", ("What we do with it",)),
    (
        10,
        "Five ran on live Meko inside the detector",
        "meko usage",
        (
            "By the detector: arm C with the model agents, on the two tuning worlds, 15-16 December 2026.",
            "one development world with rules agents, 24 December 2026.",
        ),
    ),
    (10, "One ran live only by hand", "meko usage", ("By hand: a script in", "8-11 December 2026.")),
    (11, "becomes a card", "meko", ("1 · An analyst confirmed it", "and wrote the card pattern-2.md to")),
    (
        11,
        "The later case that matched it",
        "meko",
        ("matched pattern-2", "Its decision trace names the card"),
    ),
    (12, "memory did not help", "results", ("Memory did not help against new attacks.",)),
    (12, "2 of 100. Without it, 10", "results", ("caught 2 of 100 against A's 10 of 100",)),
)
# And every figure that stands on a card.
ON_CARDS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("Result card", "108 of 120", "results", ("caught 108 of 120 campaigns before the harm",)),
    ("Result card", "75 of 120", "results", ("against 75 of 120 for arm A",)),
    ("Result card", "4.7% in both", "results", ("4.7% for both after rounding",)),
    ("No-identifier card", "58 of 120", "stress worlds", ("reuse-0-shown-ring-0 0 49 → 53 2 → 58 +46.7",)),
    ("No-identifier card", "2 of 120", "stress worlds", ("arm A catches 2 of 120.",)),
    (
        "No-identifier card",
        "54 of the 56 extra catches are one attack type, the help-desk reset",
        "stress worlds",
        ("54 of the 56 extra catches are one playbook, the help-desk reset",),
    ),
    (
        "No-identifier card",
        "102 of 2,680 with memory, 93 without",
        "stress worlds",
        ("at the same benign false-positive cost as everywhere", "(102 against 93 of 2,680)"),
    ),
    ("Early card", "120 returning campaigns: 3.48 steps", "results", ("C's first flag came 3.48 steps",)),
    ("Early card", "1.68 steps", "results", ("before the harm, A's 1.68 steps",)),
    ("Early card", "A miss counts as 0", "results", ("mean over all 120 campaigns (a miss counts as 0)",)),
    (
        "Early card",
        "Half of the lead comes from the points for an exact identifier",
        "results",
        ("0.90 of the 1.80 steps", "its points alone put the flag where C had it"),
    ),
    (
        "Early card",
        "a description, not a test",
        "results",
        ("How much earlier the points for memory make the flags (description, no test)",),
    ),
    ("New-attacks card", "2 of 100", "results", ("caught 2 of 100 against",)),
    ("New-attacks card", "10 of 100", "results", ("against A's 10 of 100",)),
    (
        "New-attacks card",
        "The study's own test does not confirm a difference",
        "results",
        ("the study does not establish a difference in either direction",),
    ),
)
# The rows of the Meko card: what each says in its last column, the rows of the scorecard in
# docs/meko-usage.md that it stands for, and what the scorecard says there under "Ran on live Meko?". When the
# scorecard changes, look at the card, its note and shot 10 again.
SCORECARD: dict[str, tuple[str, dict[str, str]]] = {
    "Shared memory": (
        "in the detector",
        {"Memory": "Yes, by the detector", "Sharing context to improve it": "Yes, by the detector"},
    ),
    "Conversations": (
        "in the detector",
        {"Conversations": "Yes, by the detector", "Decision traces": "Yes, by the detector"},
    ),
    "Learning": (
        "in the detector",
        {
            "Learning": "Patterns: yes, by the detector. "
            "Self-learning tools: yes, by the detector in the live showcase, in part"
        },
    ),
    "Knowledge": ("in the detector", {"Knowledge": "Yes, by the detector in the live showcase"}),
    "Artifacts": ("in the detector", {"Artifacts": "Yes, by the detector in the live showcase"}),
    "Postgres": (
        "by hand: a load test",
        {
            "Postgres inside the context": "Yes, by hand: a load test on Meko AMP. "
            "The detector: no, only on local PostgreSQL"
        },
    ),
}
COUNTS = ("One", "Two", "Three", "Four", "Five", "Six")


def check_meko(script: Script, usage: str) -> None:
    """Stop unless the Meko card says of every part what the scorecard of ``docs/meko-usage.md`` says, and its
    shot counts them so. The card's note and the parts that the voice names are for a person to check."""
    rows = script.meko
    found = {row[0]: row[2] for row in _table(usage)}
    expected = {part: live for _, parts in SCORECARD.values() for part, live in parts.items()}
    wrong = [
        f"the scorecard says {found.get(part)!r} of {part!r}, not {expected.get(part)!r}"
        for part in {**found, **expected}
        if found.get(part) != expected.get(part)
    ]
    if [row.part for row in rows] != list(SCORECARD):
        wrong.append(f"the Meko card's rows are not {', '.join(SCORECARD)}")
    counted = {"ran on live Meko inside the detector": 0, "ran live only by hand": 0}
    for row in rows:
        live, parts = SCORECARD.get(row.part, ("", {}))
        in_detector = all("yes, by the detector" in answer.lower() for answer in parts.values())
        counted[list(counted)[0 if in_detector else 1]] += 1
        if row.live != live or not live.startswith("in the detector" if in_detector else "by hand: "):
            wrong.append(f"the Meko card says {row.live!r} of {row.part!r}")
    said = script.shots[CARDS["Meko card"] - 1].narration
    for how, n in counted.items():
        counts = [COUNTS[n - 1]] if n else []  # a part that is not there may not be counted either
        if re.findall(rf"(\w+) {how}", said) != counts:
            wrong.append(f"shot 10 must say '{counts[0]} {how}'" if n else f"shot 10 still says '{how}'")
    if wrong:
        raise SystemExit("look at the Meko card and shot 10 again: " + "; ".join(wrong))


def check_world(runs: Path) -> None:
    """Stop unless the evaluator's labels say what shots 1, 4 and 7 say about the crew, the device that
    comes back and its customers."""
    from rta.ui.data import load_demo

    campaigns = {c.campaign_id: c for c in load_demo(runs, SEED).world.campaigns}
    easy, hard = campaigns["W2-02"], campaigns["W2-05"]
    source, recalled = campaigns["W1-01"], campaigns["W1-02"]

    def used(campaign: Any) -> set[tuple[str, str]]:
        return {(kind, one) for kind, every in campaign.indicators.items() for one in every}

    others = set().union(*(used(c) for c in campaigns.values() if c is not hard))
    claims = {
        "the device of W1-01 is back in W2-02": {k for k, _ in used(source) & used(easy)} == {"device_fps"},
        "W2-02 is at another customer": source.victim != easy.victim,
        "eleven days lie between": source.confirmed and (easy.end - source.confirmed_at).days == 11,
        "W2-05 is by the crew of W1-02": hard.crew == recalled.crew,
        "W2-05 follows a confirmed attack": recalled.confirmed and recalled.playbook == hard.playbook,
        "W2-05 reuses no identifier": not used(hard) & others,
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
# narrows the search to what follows other texts. Tables and charts are found as the next one after a text,
# a chart's points from its data. A row is found in an HTML table only, not in one that is drawn on a canvas:
# the one whose first cell is ``row``, else the first that has it.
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
  const what = {table: '[data-testid="stDataFrame"] canvas, table', plot: '.js-plotly-plot'};
  const next = [...document.querySelectorAll(what[kind])].find(e => !e.parentElement.closest('canvas')
    && e.checkVisibility() && node.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING);
  if (!next) return null;
  if (row !== null) {
    const rows = [...(next.rows || [])];
    const found = rows.find(r => r.cells[0].textContent.trim() === row)
      || rows.find(r => r.textContent.includes(row));
    if (!found) return null;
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
  return [...'🧠🔒×✓✗◆■○'].filter(c => draw(c) === draw('\\u{10FFFE}'));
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

    def html(self, body: str, width: int, select: str) -> bytes:
        """A PNG of the element ``select`` of our own HTML, laid out ``width`` CSS pixels wide."""
        page = self.page(width, 400, 1)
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
.card .note {{font-size: 40px; margin-top: 28px; max-width: 1640px}}
.card .early div {{margin-left: auto}}
.card .axis {{height: 40px; margin: -20px 0 0; font-size: 32px; color: #d7dce3}}
.card .axis .track {{height: 40px; background: none; border-radius: 0; overflow: visible; position: relative}}
.card .axis span {{position: absolute; transform: translateX(-50%); white-space: nowrap}}
.card .closing {{font-size: 68px; margin: 0 0 40px; max-width: 1800px}}
.card .what {{margin: 0 0 32px}}
.card .row + hr {{margin: 16px 0 32px}}
.card table {{border-collapse: collapse; width: 1800px; color: #fff; text-align: left;
              font-size: 40px; line-height: 1.2}}
.card td, .card th {{padding: 0 28px; height: 100px; border-top: 2px solid #38414e}}
.card th {{height: 60px; border: 0; font-weight: 400; color: #c3cad4}}
.card td:first-child {{font-weight: 700; font-size: 46px; white-space: nowrap}}
.card td:nth-child(2) {{color: #d7dce3}}
.card td:last-child {{white-space: nowrap; color: #d7dce3}}
.card td.live {{font-weight: 700; color: {ON}}}
.card .meko-title {{font-size: 52px; margin: 0 0 14px}}
.card .meko-note {{font-size: 40px; line-height: 1.25; margin: 18px 0 0; max-width: 1800px}}
.band {{background: {DARK}; color: #fff; overflow: hidden}}
.band .lower {{white-space: nowrap; font-weight: 600; color: #ffb48c}}
.band .lower span {{border-left: 0.3em solid {ON}; padding-left: 0.5em}}
.band .said {{display: flex; align-items: center; justify-content: center; text-align: center;
              text-wrap: balance}}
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
    height = min(height, max((r.y + r.h for rects in at.values() for r in rects), default=height) + 640)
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
    page.get_by_role("tab", name=ATTACK_TAB).click()  # the page opens on the second detector's tab
    page.get_by_text("Analyst confirmations").wait_for()  # the sidebar follows the open tab
    page.get_by_text(REST_FOLD).click()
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
CONFIRMATION = "confirmed-2"  # what the analyst confirmed, and pattern-2 came from
WHY = "Memory recognised a confirmed attack pattern"  # only memory on's column has this sentence
# What the recorder presses. ``tests/test_ui_recorder.py`` presses the same in the app.
TEACH = "Teach the detector yourself"  # takes the confirmation away
CONFIRM = "Confirm this attack"  # gives it back
PICKER, EASY_CASE = "Attack in the chart", "W2-02"
ATTACK_TAB = "One attack, step by step"  # the tabs are above the results
MORE_TAB, MEKO_TAB = "More", "Meko context"  # the second is inside the first
REST_FOLD = (
    "More: how memory recognised the chosen example, every event of this attack, and the decision trace"
)
LEARNED_FOLD = "What the system learned, and what it could not find"


def first_screen(
    off: tuple[str, str],
    on: tuple[str, str],
    reason: str,
    off_run: str = "Memory off",
    on_run: str = "Memory on",
) -> dict[str, dict[str, Any]]:
    """The results of two runs of an attack (each with the line on its step-ups), under the name of the run
    and "evaluator's view", the reason below them and the chart, which follows the reason."""
    off_name, on_name = f"{off_run}evaluator's view", f"{on_run}evaluator's view"
    return {
        "off": place(off[0], "text", ATTACK_TAB, off_name),
        "on": place(on[0], "text", ATTACK_TAB, on_name),  # the two results can have the same words
        "off run": place(off_name, "text", ATTACK_TAB),
        "on run": place(on_name, "text", ATTACK_TAB),
        "off step-ups": place(off[1], "text", ATTACK_TAB, off_name, off[0]),
        "on step-ups": place(on[1], "text", ATTACK_TAB, on_name, on[0]),
        "reason": place(reason),
        "timeline": place(reason, "plot"),
    }


RESULT = ("off run", "on run", "off", "on", "reason", "timeline")  # what a picture of it must have
REASON = "11 days earlier an analyst had confirmed an attack"
MISSED = ("Never flagged", "5 of its 6 events got a step-up (one more proof asked)")  # W2-05's two results
CAUGHT = ("Blocked 13 min before the cash-out", "3 step-ups before that")
FIRST = {
    **first_screen(MISSED, CAUGHT, REASON),
    "title": place("Remember the Attacker"),
    "teach": place(TEACH, "card"),
    "opening": place("Four fraud agents share a memory built for Meko"),
    "example": place("One chosen example, not a result"),
    "agents": place("Four fraud agents share a memory built for Meko", "text"),
    "matches": place(f"memory on matches {CONFIRMATION}", "text"),
    "on blocks": place(REASON, "plot", trace="Memory on", actions=FLAG),
    "off points": place(REASON, "plot", trace="Memory off", actions=EVERY),
    "story": place("How memory recognised W2-05"),
    "evaluator": place("Evaluator's view: campaigns, crews, rings"),
    "wave 1": place("First attack (wave 1) ·", "card"),
    "confirmed": place("Analyst confirms the attack", "card"),
    "wave 2": place("Later attack (wave 2) ·", "card"),
    "flagged": place("Flagged", "card", "Analyst confirms the attack"),
    "remembered": place("Attack pattern remembered.", "card"),
    "its steps": place("the case follows its ordered steps", "text", "Attack pattern remembered."),
    "no identifier": place("No exact identifier of a confirmed attack matched by then", "text"),
    "ring": place("Evaluator's view (labels, after the run): pattern-2 came from"),
}
WIDE = {
    "title": place("Remember the Attacker"),
    "replay": place("Replay"),
    "arms": place("Memory off: no memory."),
    "confirmations": place("Analyst confirmations"),
    "switches": place("confirmed-1 ·"),
    "last switch": place("confirmed-3 ·"),
    "example": place("One chosen example, not a result", "text"),
    "twice": place("The same detector runs twice on the same events", "text"),
}
TRACE = {
    "why": place("Why? The decision trace"),
    "run": place("Memory off", "text", "Event to explain"),
    "off action": place("The event raised signals", "block", "Event to explain"),
    "on action": place("The event raised signals", "block", "Event to explain", "The event raised signals"),
    "recognised": place(WHY, "card"),
    "guard": place("Guard.", "block", WHY),
}
WHY_BLOCKED = {
    **TRACE,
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
    **first_screen(
        ("Blocked only at the cash-out", "3 step-ups before that"),
        ("Blocked 34 min before the cash-out", "No step-up before that"),
        REASON,
    ),
    **TRACE,
    "same device": place("used the same device", "text"),
    "no search": place("looked up in process, not by search", "text", WHY, "Guard."),
}
WHAT_IF = {
    **first_screen(
        MISSED,
        MISSED,
        "At step 5 of 6 the score is 64",
        on_run=f"Memory on, without {CONFIRMATION}",
    ),
    "line": place("What-if, not a result", "card"),
    "confirm": place(CONFIRM, "card"),
    "64": place(f"64 without {CONFIRMATION}", "text"),
    "76": place("76 with all confirmations", "text"),
}
TAUGHT = {
    **first_screen(MISSED, CAUGHT, REASON),
    "line": place("You taught the detector.", "card"),
}
MEKO = {
    "learned": place("What the system learned, and who confirmed it"),
    "confirmed": place("1 · An analyst confirmed it", "card"),
    "written down": place("2 · The system wrote it down", "card"),
    "matched": place("3 · A later case matched it", "card"),
    "names the card": place("Its decision trace names the card", "text"),
    "not known": place("4 · What it still does not know", "card"),
}


# The demo's first screen and its story without the sidebar fill the picture in large letters. The sidebar
# and the decision trace need a wider window.
NARROW, WIDTH = 1100, 1600


def photograph_all(browser: Browser, url: str) -> dict[str, View]:
    """Every view of the demo."""
    page = _open_demo(browser, url, WIDTH)
    _lay_out(page, WIDTH)
    views = {"wide": _photograph(page, "wide", 2, WIDE)}
    _hide_sidebar(page)
    _lay_out(page, WIDTH)
    views["trace"] = _photograph(page, "trace", 2, WHY_BLOCKED)
    _lay_out(page, NARROW)
    views["first screen"] = _photograph(page, "first screen", 2, FIRST)
    views["result"] = _alone(views["first screen"], *RESULT)
    page.get_by_role("combobox", name=PICKER).click()
    page.get_by_role("option", name=EASY_CASE).click()
    page.get_by_text("Blocked 34 min before the cash-out").wait_for()
    page.evaluate("() => document.activeElement.blur()")
    page.mouse.move(0, 0)  # the chart shows its tools under the mouse
    _lay_out(page, NARROW)
    views["easy case"] = _photograph(page, "easy case", 2, EASY)
    views["easy result"] = _alone(views["easy case"], *RESULT)
    page.get_by_role("tab", name=MORE_TAB, exact=True).click()
    page.get_by_role("tab", name=MEKO_TAB).click()
    page.get_by_text(LEARNED_FOLD).click()
    page.get_by_role("heading", name=MEKO["learned"]["text"]).wait_for()
    _lay_out(page, NARROW)
    boxes = ("learned", "confirmed", "written down", "matched", "not known")
    views["meko"] = _alone(_photograph(page, "meko", 2, MEKO), *boxes)
    page.close()

    # Another visit, as the viewer who is the analyst: the confirmation goes, and comes back.
    views["teach"] = _alone(views["first screen"], "title", "teach", *RESULT)
    page = _open_demo(browser, url, NARROW)
    _hide_sidebar(page)
    for button, name, places, below in (
        (TEACH, "what-if", WHAT_IF, ("line", "confirm")),
        (CONFIRM, "taught", TAUGHT, ("line",)),
    ):
        page.get_by_role("button", name=button).click()
        page.get_by_text(places["line"]["text"]).wait_for()
        page.get_by_text(places["reason"]["text"]).first.wait_for()  # it comes after the results
        page.evaluate("() => document.activeElement.blur()")
        page.mouse.move(0, 0)
        _lay_out(page, NARROW)
        views[name] = _alone(_photograph(page, name, 2, places), *below, *RESULT)
    page.close()
    return views


def check_figures(script: Script, views: dict[str, View], portal: bool = False) -> None:
    """Stop unless every figure, spoken or on a card, is on the page it is shown on or comes from."""
    pages = {name: page_text(path) for name, path in SOURCES.items()}
    pages |= {name: re.sub(r"\s+", " ", f" {view.text} ") for name, view in views.items()}
    wrong = []
    for number, words, page, texts in FIGURES:
        if portal and number == SLOT:
            continue  # what is on pictures of the portal, nobody can check here
        script.shots[number - 1].when(words)  # an error when it is no longer in the narration
        wrong += [
            f"shot {number} says {words!r}, but {page} has no {t!r}" for t in texts if t not in pages[page]
        ]
    for card, words, page, texts in ON_CARDS:
        if words not in script.cards[card]:
            wrong.append(f"the {card} no longer says {words!r}")
        wrong += [
            f"the {card} says {words!r}, but {page} has no {t!r}" for t in texts if t not in pages[page]
        ]
    if wrong:
        raise SystemExit("\n".join(wrong))
    check_meko(script, SOURCES["meko usage"].read_text(encoding="utf-8"))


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


FADE = 0.3


class Camera:
    """What the picture shows at each second: moves over a view, and outlines."""

    def __init__(self, frame: Frame) -> None:
        self.frame = frame
        self.looks: list[Look] = []
        self.marks: list[Mark] = []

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
        """(view, camera, what it fades from, marks with their strength) at ``t``."""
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
        return look.view, camera, fade, marks

    def picture(self, state: tuple[Any, ...]) -> Image.Image:
        from PIL import Image

        view, camera, fade, marks = state
        picture = self._shoot(view, camera)
        if fade is not None:
            picture = Image.blend(self._shoot(fade[0], fade[1]), picture, fade[2])
        zoom = self.frame.width / camera.w
        for mark, strength in marks:
            for r in mark.rects:
                draw = self._highlight if mark.words else self._outline
                draw(picture, r, camera, zoom, mark.color, strength)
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


def film(script: Script, views: dict[str, View], cards: dict[str, View], portal: Sequence[View]) -> Camera:
    """The shots of the script, each move and outline on the words it belongs to."""
    c = Camera(Frame())
    s1, s2, s3, s4, s5, s6, s7, s8, s9, s10, s11, s12, s13 = script.shots
    first, result, wide, trace = views["first screen"], views["result"], views["wide"], views["trace"]
    easy, meko = views["easy case"], views["meko"]
    teach, what_if, taught = views["teach"], views["what-if"], views["taught"]

    def card(shot: Shot, name: str, one: str, two: str) -> None:
        """The card fills the shot, and each of its bars comes with its words."""
        c.cut(shot.start, cards[f"{name}, 0"], cards[f"{name}, 0"]["all"], zoom=1)
        for shown, words in ((1, one), (2, two)):
            view = cards[f"{name}, {shown}"]
            c.move(shot.when(words) + 0.3, view, view["all"], over=0.6, zoom=1)

    c.cut(s1.start, result, result["all"], zoom=4)
    c.mark(s1.when("Without memory"), s1.when("With memory"), [_outcome(result, "off")], OFF)
    c.mark(s1.when("With memory"), s1.end, [_outcome(result, "on")])

    card(s2, "Result card", "108 of 120", "Without memory, 75")

    c.cut(s3.start, first, *(first[n] for n in ("title", "opening", "example")), zoom=2.2)
    c.highlight(s3.when("They share"), s3.when("When an analyst") - 0.4, first.at["agents"])
    c.move(
        s3.when("When an analyst") + 0.4, wide, wide["title"], wide["replay"], wide["last switch"], over=0.8
    )
    switches = around(wide["switches"], wide["last switch"])
    c.mark(s3.when("When an analyst") + 0.4, s3.when("Here is one"), [switches])
    c.highlight(s3.when("Here is one"), s3.when("replayed twice"), wide.at["example"])
    c.highlight(s3.when("replayed twice"), s3.end, wide.at["twice"])
    c.mark(s3.when("memory off and"), s3.end, wide.at["arms"])

    beats = [first[n] for n in ("wave 1", "confirmed", "wave 2", "flagged")]
    c.cut(s4.start, first, first["story"], first["evaluator"], *beats)
    c.mark(s4.start + 0.5, s4.when("no device"), first.at["wave 2"])
    ring = first["ring"]  # the last line before the table of every event, which stays out of the picture
    lower = Rect(ring.x, ring.y + ring.h - 480, ring.w, 480)
    c.move(s4.when("no device") + 0.5, first, lower, over=1.0)
    c.highlight(s4.when("no device") + 0.5, s4.when("But its steps"), first.at["no identifier"])
    c.highlight(s4.when("But its steps"), s4.when("Memory recognises") - 0.4, first.at["its steps"])
    c.move(s4.when("Memory recognises") + 0.4, result, result["all"], over=0.8, zoom=4)
    c.highlight(s4.when("Memory recognises") + 0.4, s4.when("Without memory"), result.at["matches"])
    c.mark(s4.when("Memory recognises") + 0.4, s4.when("Without memory"), result.at["on blocks"][:1])
    c.mark(s4.when("the score peaks"), s4.end, result.at["off points"][-1:], OFF)

    # Nothing above "Why?" may show: the end of the step table is there, without its "(evaluator)" header.
    column = [trace[n] for n in ("why", "off action", "on action", "recognised", "guard")]
    c.cut(s5.start, trace, *column, top=True)
    c.mark(s5.start + 0.6, s5.when("The detector searched"), trace.at["recognised"])
    memories = [_right(trace, trace[n]) for n in ("used", "one of 11", "memories", "only listed")]
    c.move(s5.when("searched it") + 0.6, trace, *memories, over=1.4, zoom=2.4)
    c.mark(s5.when("three patterns"), s5.when("It accepted"), trace.at["memories"])
    c.mark(s5.when("It accepted"), s5.when("and rejected"), trace.at["accepted"])
    rejected = [trace["rejected 1"], trace["rejected 3"]]
    c.mark(s5.when("and rejected"), s5.when("The search score"), rejected, OFF)
    lower = [_right(trace, trace[n]) for n in ("memories", "only listed", "no scores")]
    c.move(s5.when("The search score") + 0.4, trace, *lower, over=0.8, zoom=2.4)
    c.highlight(s5.when("The search score") + 0.2, s5.end, trace.at["no scores"])

    # The viewer presses two buttons: an outline on each, then the page that it leads to.
    gone, press, back = (s6.when(words) for words in ("The score is", "Confirm it", "and the block"))
    c.cut(s6.start, teach, teach["all"], zoom=4)
    c.mark(s6.start + 0.5, gone - 0.4, teach.at["teach"])
    c.move(gone + 0.4, what_if, what_if["all"], over=0.8, zoom=4)
    c.highlight(gone + 0.4, press - 0.5, what_if.at["64"])
    c.highlight(s6.when("not 76"), press - 0.5, what_if.at["76"])
    c.mark(s6.when("no block"), press - 0.1, [_outcome(what_if, "on")], WITHOUT)
    c.mark(press - 0.5, back - 0.1, what_if.at["confirm"])
    c.move(back + 0.7, taught, taught["all"], over=0.8, zoom=4)
    c.mark(back + 0.7, s6.end, [_outcome(taught, "on")])

    simple, turn = views["easy result"], s7.when("The device is")
    c.cut(s7.start, simple, simple["all"], zoom=4)
    c.highlight(s7.when("the same device"), s7.when("Memory blocks"), simple.at["same device"])
    c.mark(s7.when("Memory blocks"), turn - 0.4, [_outcome(simple, "on")])
    c.mark(s7.when("before the cash-out"), turn - 0.4, [_outcome(simple, "off")], OFF)
    # Between the two is the step table, whose outcomes may not show without their label: so it is a fade.
    column = [easy[n] for n in ("run", "on action", "recognised", "guard", "no search")]
    c.move(turn + 0.4, easy, *column, over=0.8, fade=True)
    c.highlight(turn + 0.4, s7.end, easy.at["no search"])

    card(s8, "No-identifier card", "58 of 120", "Without memory, 2")
    card(s9, "Early card", "3.48 steps", "Without memory, 1.68")

    table = cards["Meko card"]
    c.cut(s10.start, table, table["all"], zoom=1)
    named = [("shared memory", ON), ("decision traces", ON), ("learning from", ON),
             ("fraud playbooks", ON), ("and case files", ON), ("a load test", "#ffffff")]  # fmt: skip
    ends = [*(s10.when(words) for words, _ in named[1:5]), s10.when("One ran live only"), s10.end]
    for row, (words, color), end in zip(script.meko, named, ends, strict=True):
        c.mark(s10.when(words), end, table.at[row.part], color)

    if portal:
        each = (s11.end - s11.start) / len(portal)
        c.cut(s11.start, portal[0], portal[0]["all"], zoom=1)
        for n, view in enumerate(portal[1:], start=1):
            c.move(s11.start + n * each + 0.3, view, view["all"], over=0.6, zoom=1)
    else:
        c.cut(s11.start, meko, meko["all"], zoom=4)
        c.mark(s11.start + 0.5, s11.when("becomes a card"), meko.at["confirmed"])
        c.mark(s11.when("becomes a card"), s11.when("The later case"), meko.at["written down"])
        c.mark(s11.when("The later case"), s11.end, meko.at["matched"])
        c.highlight(s11.when("names the card"), s11.end, meko.at["names the card"])

    card(s12, "New-attacks card", "2 of 100", "Without it, 10")
    c.cut(s13.start, cards["End card"], cards["End card"]["all"], zoom=1)
    return c


def _outcome(view: View, run: str) -> Rect:
    """The result of a run with the line above it, whose coloured name has a margin of its own, and the line
    on its step-ups below it."""
    r = around(view[f"{run} run"], view[run], view[f"{run} step-ups"])
    return Rect(r.x - 6, r.y - 3, r.w + 12, r.h + 3)


def _right(view: View, r: Rect) -> Rect:
    """``r`` as wide as memory on's column and the margin right of it: memory off's column, which is
    shorter, does not show beside it."""
    left = view["recognised"].x - 40
    return Rect(left, r.y, view.size[0] - left - 22, r.h)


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
                f'<div class="lower" style="{size(34, 29, 34)}"><span>{html.escape(lower)}</span></div>'
                f'<div class="said" style="{size(92, 38, 45)}"><div>{html.escape(said or "")}</div></div>'
                "</div>"
            )
            png = self.browser.html(body, f.width, ".band")
            self.made[lower, said] = Image.open(io.BytesIO(png)).convert("RGB").tobytes()
        return self.made[lower, said]


def _ffmpeg() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def _encoder(captioned: Path, clean: Path, frame: Frame, fps: int = FPS) -> subprocess.Popen[bytes]:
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
         "-s", f"{w}x{frame.height + frame.band}", "-r", str(fps), "-i", "-", "-filter_complex", graph,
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
        for n in range(round(script.shots[-1].end * FPS)):
            t = n / FPS
            state = camera.state(t)
            if state != last:
                last, rows = state, camera.picture(state).tobytes()
            lower, said = captions_at(script, t)
            for piece in (rows, bands[lower, None], bands[lower, said]):
                writer.stdin.write(piece)  # type: ignore[union-attr]
            if n % (FPS * 10) == 0:
                print(f"  {t:3.0f} s of {script.shots[-1].end:.0f} s", flush=True)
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


# The demo loop: the seconds each picture stays and what the band says under it.
GIF_FRAME, GIF_FPS = Frame(width=960, demo=600, band=80), 10
GIF_STORY = (
    (4.0, "One attack, twice. No memory: never flagged. Memory: blocked 13 min before the cash-out."),
    (4.0, "Why? An analyst had confirmed an attack, and memory on kept it as pattern-2."),
    (4.0, "The same crew came back and reused no identifier, only the steps."),
    (4.0, "Code checked the steps: at step 5 of 6, 76 with memory and 64 without."),
)


def write_gif(first: View, bands: Bands, lower: str, path: Path, work: Path) -> None:
    from PIL import Image

    c, (one, two, three, four) = Camera(GIF_FRAME), (s for s, _ in GIF_STORY)
    beats = [first[n] for n in ("wave 1", "confirmed", "wave 2", "flagged", "remembered", "ring")]
    result = [first[n] for n in RESULT]
    c.cut(0, first, *result)
    c.mark(0, one - 0.4, [_outcome(first, "off")], OFF)
    c.mark(0, one - 0.4, [_outcome(first, "on")])
    c.move(one + 0.4, first, *beats, over=0.8)
    c.mark(one + 0.4, one + two, [*first.at["wave 1"], *first.at["confirmed"]])
    c.mark(one + two, one + two + three - 0.4, first.at["wave 2"])
    c.highlight(one + two, one + two + three - 0.4, first.at["no identifier"])
    c.move(one + two + three + 0.4, first, *result, over=0.8)
    c.mark(one + two + three + 0.4, one + two + three + four, first.at["on blocks"][:1])
    c.highlight(one + two + three + 0.4, one + two + three + four, first.at["matches"])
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


def _cards(browser: Browser, script: Script) -> dict[str, View]:
    """The cards: those with bars with none, one and both of them ("..., 0" to "..., 2"), the Meko card
    with its rows as places, and the end card, which has the result card's bars under its sentence."""

    def rows(bars: Sequence[Bar], shown: int = 2) -> str:
        out = ""
        steps = bars[0].unit == "steps"
        for n, bar in enumerate(bars):
            seen, colour = "visible" if n < shown else "hidden", ("on", "off")[n]
            out += (
                f'<div class="row"><div class="arm">{html.escape(bar.arm)}</div>'
                f'<div class="track{" early" if steps else ""}">'
                f'<div class="{colour}" style="width:{100 * bar.share:.2f}%;visibility:{seen}">'
                f'</div></div><div class="count" style="visibility:{seen}"><b>{bar.figure}</b> {bar.unit}'
                "</div></div>"
            )
        if steps:  # the bars end at the harm and reach back in time
            whole = round(float(bars[0].figure) / bars[0].share)
            marks = [f"{n} steps before" if n == whole else str(n) for n in range(whole, 0, -1)]
            marks = "".join(
                f'<span style="left:{100 * n / whole:.1f}%">{mark}</span>'
                for n, mark in enumerate([*marks, "<b>the harm</b>"])
            )
            out += (
                f'<div class="row axis"><div class="arm"></div><div class="track">{marks}</div>'
                '<div class="count"></div></div>'
            )
        return out

    bodies = {}
    for name in BARS:
        heading, bars, note = bars_of(script.cards[name])
        for shown in range(3):
            bodies[f"{name}, {shown}"] = (
                f'<h2>{html.escape(heading)}</h2>{rows(bars, shown)}<p class="note">{html.escape(note)}</p>'
            )
    heading, bars, _ = bars_of(script.cards["Result card"])
    closing, _, address = script.cards["End card"].rpartition(" ")
    bodies["End card"] = (
        f'<h2 class="closing">{html.escape(closing)}</h2><p class="what">{html.escape(heading)}</p>'
        f"{rows(bars)}<hr><p>{html.escape(address)}</p>"
    )
    title = script.cards["Meko card"]
    lines = "".join(
        f"<tr><td>{html.escape(row.part)}</td><td>{html.escape(row.what)}</td>"
        f"<td{' class=live' if row.live == 'in the detector' else ''}>{html.escape(row.live)}</td></tr>"
        for row in script.meko
    )
    bodies["Meko card"] = (
        f'<h2 class="meko-title">{html.escape(title)}</h2><table><tr><th>Part of Meko</th>'
        f"<th>What it does here</th><th>Ran on live Meko</th></tr>{lines}</table>"
        f'<p class="meko-note">{html.escape(script.cards["Meko card's note"])}</p>'
    )
    out = {}
    for name, body in bodies.items():
        page = browser.page(1920, 930, 1)
        page.set_content(f'<style>{browser.look}</style><div class="card">{body}</div>')
        parts = [row.part for row in script.meko] if name == "Meko card" else []
        out[name] = _whole(
            _photograph(page, name, 1, {part: place(title, "table", row=part) for part in parts})
        )
        page.close()
    return out


def _whole(view: View) -> View:
    """A view of exactly one picture's size, with the place "all" for the camera."""
    frame = Frame()
    if view.image.size != (frame.width, frame.demo):
        raise SystemExit(f"{view.name}: does not fit in one picture, it is {view.image.size}")
    return replace(view, at={**view.at, "all": (Rect(22, 22, frame.width - 44, frame.demo - 44),)})


def portal_files(folder: Path) -> list[Path]:
    """The one to three pictures of Meko's portal in ``folder``, in the order of their names."""
    kinds = (".png", ".jpg", ".jpeg")
    files = sorted(f for f in folder.iterdir() if f.suffix.lower() in kinds) if folder.is_dir() else []
    if not 1 <= len(files) <= 3:
        raise SystemExit(f"{folder} must have one to three PNG or JPEG pictures, it has {len(files)}")
    return files


def fitted(width: int, height: int) -> tuple[int, int, int, int]:
    """Where a picture of this size goes in a picture of the video: x, y, width and height. It is as large
    as the margin allows, keeps its shape and is in the middle."""
    frame, margin = Frame(), 30
    zoom = min((frame.width - 2 * margin) / width, (frame.demo - 2 * margin) / height)
    w, h = max(round(width * zoom), 1), max(round(height * zoom), 1)
    return (frame.width - w) // 2, (frame.demo - h) // 2, w, h


def portal_pictures(files: Sequence[Path]) -> list[View]:
    """The pictures, each fitted into a picture of the video. Only what they show is taken, not what else
    the files say."""
    from PIL import Image, UnidentifiedImageError

    views, frame = [], Frame()
    for file in files:
        try:
            with Image.open(file) as opened:
                shown = opened.convert("RGB")
        except (UnidentifiedImageError, OSError):
            raise SystemExit(f"{file.name} is not a picture that can be read") from None
        x, y, *size = fitted(*shown.size)
        picture = Image.new("RGB", (frame.width, frame.demo), DARK)
        picture.paste(shown.resize(tuple(size), Image.Resampling.LANCZOS), (x, y))
        views.append(_whole(View(file.name, picture, 1, "")))
    return views


def prepare(
    script: Script, work: Path, fonts: Path | None, gif: Path | None, portal: Sequence[View] = ()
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
        check_figures(script, views, portal=bool(portal))
        if gif is not None:
            lower = script.shots[0].lower_third
            write_gif(views["first screen"], Bands(browser, GIF_FRAME), lower, gif, work)
        camera = film(script, views, _cards(browser, script), portal)
        bands = Bands(browser, camera.frame)
        for shot in script.shots:
            for said in (None, *(cue.text for cue in cues(shot))):
                bands(shot.lower_third, said)
        browser.chromium.close()
        return camera, bands.made


def main() -> None:
    parser = argparse.ArgumentParser(description="Record the silent draft of the demo video.")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "generated" / "demo-video")
    parser.add_argument("--gif", type=Path, default=None, help="also write the demo loop to this file")
    parser.add_argument("--fonts", type=Path, default=None, help="folder with extra fonts (Linux servers)")
    parser.add_argument(
        "--portal", type=Path, default=None, help="folder with pictures of Meko's portal, for their shot"
    )
    parser.add_argument("--preview", action="store_true", help="only the contact sheet, no video")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # stop the demo and the browser too

    script = parse_script(SCRIPT.read_text(encoding="utf-8"), portal=args.portal is not None)
    portal = [] if args.portal is None else portal_pictures(portal_files(args.portal))
    args.out.mkdir(parents=True, exist_ok=True)
    # The files of the last recording, and the demo loop, are replaced only when all the new ones are
    # complete.
    with tempfile.TemporaryDirectory(prefix="unfinished-", dir=args.out) as unfinished:
        new = Path(unfinished)
        loop = None if args.gif is None else new / "loop.gif"
        with tempfile.TemporaryDirectory(prefix="rta-video-", ignore_cleanup_errors=True) as private:
            camera, bands = prepare(script, Path(private), args.fonts, loop, portal)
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
    if "--archive" in sys.argv:
        sys.argv.remove("--archive")
        main()
    else:
        import demo_cut

        demo_cut.main()
