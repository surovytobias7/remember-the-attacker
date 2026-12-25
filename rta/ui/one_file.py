"""The demo's recorded steps as one HTML file, docs/demo/index.html, for a judge who installs nothing.

    uv run python -m rta.ui.one_file            # make the file again
    uv run python -m rta.ui.one_file --check    # only say whether it is what this code makes

**The same replays and the same words as the tabs.** Every number and sentence comes from the view models
that the Streamlit tabs lay out: ``rta.ui.two_banks``, ``rta.ui.two_detectors`` and ``rta.ui.live_run``. This
module adds the page around them (``one_file.html``), the two charts as SVG and :data:`ABOUT`. Rules agents,
FakeMeko and development worlds 101 and 105, up to wave 3; the part recorded on live Meko is read from the two
committed files of that run. Nothing here calls Meko or a model.

**One file, and nothing else.** Style, script and data are inside it. Its content security policy forbids
every request, so it opens from a disk and from any static host, and it sets no cookie. Without its script all
screens stand one below the other.

**The same bytes each time.** ``tests/test_ui_one_file.py`` makes the file again and compares. Each replay
makes new signing keys, so what follows from a key (a pattern's hash, the id of the turn with a person's
decision) is left out, and the page says so. All words that come from data are escaped (:func:`md`).
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import re
import sys
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from html import escape
from pathlib import Path
from string import Template

from rta.detect.exchange_story import BANKS
from rta.detect.exchange_world import A
from rta.ui import data as D
from rta.ui import guide as G
from rta.ui import live_run as R
from rta.ui import two_banks as B
from rta.ui import two_detectors as T
from rta.ui import verdict as V
from rta.ui.runs import prepare

ROOT = Path(__file__).parents[2]
PAGE = ROOT / "docs" / "demo" / "index.html"
TEMPLATE = Path(__file__).with_name("one_file.html")
COMMAND = "uv run python -m rta.ui.one_file"
REPOSITORY = "https://github.com/surovytobias7/remember-the-attacker"
DOCS = f"{REPOSITORY}/blob/main/docs/"

ABOUT = (  # the first lines of a page that may be all that a judge opens
    "**Recorded steps of the demo: nothing runs here.** Every bank, customer and attack is simulated.",
    f"“{B.TAB}” and “{T.TAB}” ran on FakeMeko, a stand-in for Meko. “{R.LIVE}” shows three decisions of a "
    "run on the real Meko, on 24 December 2026.",
)
REAL = "Run the real demo, which has more to try"
NEEDS = "It needs Git and uv, and no API key:"
INSTALL = f"""git clone {REPOSITORY}.git
cd remember-the-attacker
uv run --extra ui rta demo"""
NO_KEYS = (
    "The demo also shows the pattern's hash and the id of the decision's turn. They are left out here, "
    "because each start makes new signing keys and with them new ones."
)
ONLY_THERE = "The tab One attack, step by step, with the demo's main attack, is only in the real demo."
PORTAL = "What Meko's own portal shows for this decision is on the page"
THREE = "Three decisions on live Meko"

Rows = Sequence[Mapping[str, str]]


# ----- words ---------------------------------------------------------------------------------------


def md(text: str) -> str:
    """A line of the tabs' Markdown as HTML: bold, code and a line's end. Everything else is text. A page of
    the documentation that it names becomes a link to it."""
    text = escape(text, quote=True)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"\bdocs/([\w-]+\.md)\b", rf'<a href="{DOCS}\1">\g<0></a>', text)
    return re.sub(r" {2}\n", "<br>", text)


def p(text: str, css: str = "") -> str:
    return f'<p class="{css}">{md(text)}</p>' if css else f"<p>{md(text)}</p>"


def ul(lines: Iterable[str]) -> str:
    return f"<ul>{''.join(f'<li>{md(line)}</li>' for line in lines)}</ul>"


def fold(title: str, *inside: str) -> str:
    return f"<details><summary>{md(title)}</summary>{''.join(inside)}</details>"


def box(*inside: str) -> str:
    return f'<div class="box">{"".join(inside)}</div>'


def grid(css: str, *inside: str) -> str:
    return f'<div class="grid {css}">{"".join(inside)}</div>'


def table(rows: Rows) -> str:
    """On a narrow screen each row becomes a box, with the column's name before each cell."""
    head = "".join(f'<th scope="col" role="columnheader">{md(name)}</th>' for name in rows[0])
    body = "".join(f'<tr role="row">{"".join(cell(k, v) for k, v in row.items())}</tr>' for row in rows)
    return (  # the roles stay when a narrow screen lays the rows out as boxes
        f'<table role="table"><thead role="rowgroup"><tr role="row">{head}</tr></thead>'
        f'<tbody role="rowgroup">{body}</tbody></table>'
    )


def cell(name: str, value: str) -> str:
    return f'<td role="cell" data-name="{escape(name, quote=True)}">{md(value)}</td>'


def result(css: str, name: str, mark: str, what: str, more: str) -> str:
    """One of the results that stand beside each other. ``css`` is its colour."""
    note = f'<span class="mark">{md(mark)}</span>' if mark else ""
    return (
        f'<div><div class="name {css}"><i></i>{md(name)}{note}</div>'
        f'<div class="result">{md(what)}</div><div class="soft">{md(more)}</div></div>'
    )


# ----- screens -------------------------------------------------------------------------------------


def screen(
    id_: str, count: str, kind: str, says: str, buttons: Sequence[tuple[str, str]], *inside: str
) -> str:
    """One screen of a part: what has happened (``kind``: info, good or warn), the button that goes on, or the
    three that decide, and the rest. ``id_`` is its name in the page's address, after the part's name."""
    main = "" if len(buttons) > 1 or buttons[0][1].endswith("-1") else " main"
    links = "".join(f'<a class="go{main}" href="#{to}">{md(label)}</a>' for label, to in buttons)
    return (
        f'<section class="state" id="{id_}" data-part="{id_.partition("-")[0]}">'
        f'<div class="act{" three" if len(buttons) > 1 else ""}">'
        f'<div class="says {kind}" tabindex="-1"><p><span class="count">{count}</span>{md(says)}</p></div>'
        f"{links}</div>{''.join(inside)}</section>"
    )


def banks() -> list[str]:
    """The tab "Two banks": five screens, the fourth once for each decision that a person can take."""
    told = B.tell()
    chosen = fold(B.CHOSEN, ul(B.LIMITS), p(B.CHOSEN_NOTE, "soft"))
    status = p(B.STATUS, "status")

    def picture(step: int) -> str:
        return lineage(B.boxes(told, step)) + p(B.picture_note(told, step), "soft")

    def two(sides: tuple[B.Side, B.Side], *colors: str) -> str:
        shown = (result(c, s.name, V.MARK, s.result, s.more) for c, s in zip(colors, sides, strict=True))
        return grid("two results", *shown)

    listed = table(B.review_rows(told)) + p(B.review_note(), "soft")
    more = (
        fold(B.INDIRECT, ul(B.indirect(told))),
        fold(B.REFUSALS, ul(B.refusals(told)), two(B.mistake_sides(told), "control", "on"), picture(3)),
        chosen,
    )
    keeps = (box(p(f"**{title}**"), p(what)) for title, what in B.KEEPS)
    screens = [
        screen("banks-1", "1 of 5", "info", B.opening(), [(B.START, "banks-2")], status,
               grid("three-boxes", *keeps), p(B.PARTS, "soft"), ul(B.HOW)),
        screen("banks-2", "2 of 5", "warn", B.ran(told), [(B.WITHDRAW, "banks-3")], status,
               picture(2), chosen),
        screen("banks-3", "3 of 5", "warn", B.taken_back(told),
               [(label, f"banks-4-{choice}") for choice, label in B.choices(told).items()], status,
               f"<h2>{md(B.TOUCHED)}</h2>", listed, *more),
    ]  # fmt: skip
    for choice in B.choices(told):
        one = B.decided(choice)
        life = (
            box(p(f"**{n}. {link.who}** {link.did}"), p(" · ".join((link.when, *_lasting(link.ids))), "soft"))
            for n, link in enumerate(one.chain, 1)
        )
        screens.append(
            screen(f"banks-4-{choice}", "4 of 5", "good", B.finished(told, one), [(B.CONFIRM, "banks-5")],
                   status, f"<h2>{md(B.LIFE)}</h2>", grid("four", *life), p(B.life_note(one), "soft"),
                   p(NO_KEYS, "soft"), fold(B.LISTED, listed), *more)
        )  # fmt: skip
    chain = fold(B.CHAIN, table(B.trace_rows(told)), p(B.TRACE, "soft"))
    screens.append(
        screen("banks-5", "5 of 5", "good", B.stopped(told), [(B.AGAIN, "banks-1")], status,
               two(B.attack_sides(told), "off", "on"), picture(4), chain, chosen)
    )  # fmt: skip
    return screens


def _lasting(ids: Iterable[str]) -> list[str]:
    """Without the ids that follow from a signing key, which is a new one in each replay (:data:`NO_KEYS`)."""
    return [one for one in ids if not one.startswith(("hash ", "turn "))]


def why(base: D.Demo) -> list[str]:
    """The tab "Why Meko?": three screens, the last one once for each kind of forged pattern."""
    meeting = asyncio.run(T.meet(base, D.pick_showcase(base)))
    example, target = meeting.example, T.target(meeting)
    if example is None or target is None:
        raise RuntimeError(f"world {base.seed} has no attack or no forgery to show")
    status, meko = p(T.status_line(base.seed), "status"), p(T.BESIDE_A_LIST, "soft")

    def chosen(of: T.Meeting | None) -> str:
        """Before B has run, only the rule: ``of`` is None."""
        about = (p(T.chosen(of)), p(T.COUNTS), ul(T.LIMITS), p(T.CHOSEN_NOTE, "soft"), p(ONLY_THERE, "soft"))
        return fold(T.CHOSEN, *about)

    def players(forged: bool = False) -> str:
        return grid("three-boxes", *(box(p(f"**{n}**"), p(t)) for n, t in T.players(base, forged)))

    sides = (
        result(css, name, V.MARK, V.outcome_line(meeting.demo, arm, example.campaign),
               T.moment(meeting, arm, example))
        for css, name, arm in (("off", T.WITHOUT, D.OFF), ("on", T.WITH, D.ON))
    )  # fmt: skip
    steps = "".join(
        f'<div class="{"yes" if seen else "no"}">{"✓" if seen else "○"} {md(line)}</div>'
        for seen, line in T.step_lines(example)
    )
    got = box(
        *map(p, T.got(example)),
        f'<div class="steps">{steps}<div class="no">{md(T.others(example))}</div></div>',
    )
    screens = [
        screen("why-1", "1 of 3", "info", T.opening(), [(T.START, "why-2")], status, players(),
               f"<h2>{md(T.LEARNED)}</h2>", ul(T.learned(base)), meko, chosen(None)),
        screen("why-2", "2 of 3", "good", T.met(meeting), [(T.PLANT, "why-3")], status, players(),
               grid("two results", *sides),
               grid("wide-left", f"<div>{timeline(meeting, example)}{p(G.SIGNS, 'soft')}{meko}</div>", got),
               chosen(meeting)),
    ]  # fmt: skip
    ids = {T.NOBODY: "why-3", T.CHANGED: "why-3-copied"}
    for kind, id_ in ids.items():
        forged = asyncio.run(T.forge(meeting, target, kind))
        if forged is None:
            raise RuntimeError(f"no search of world {base.seed} brings the forged pattern back")
        which = "".join(
            f'<a href="#{to}"{' aria-current="true"' if to == id_ else ""}>{md(T.FORGERIES[k])}</a>'
            for k, to in ids.items()
        )
        shown = (
            result(css, name, "", what, more)
            for css, (name, what, more) in zip(("on", "control"), T.forged_sides(forged), strict=True)
        )
        screens.append(
            screen(id_, "3 of 3", "good", T.rejected(forged), [(T.AGAIN, "why-1")], status, players(True),
                   grid("wide-right",
                        box(p(T.PLANTED), f'<div class="which">{which}</div>', p(T.trick(forged))),
                        f"<div>{grid('two results', *shown)}{table(T.returned_rows(forged))}</div>"),
                   p(T.unchanged(forged)), meko, chosen(meeting))
        )  # fmt: skip
    return screens


def live(run: R.Recording) -> list[str]:
    """What the switch "Recorded on live Meko" shows: three decisions, without the portal's pictures."""
    page = f'<a href="{DOCS}three-decisions.md">{md(THREE)}</a>'
    screens = []
    for n, (step, shown) in enumerate(run.decisions.items(), 1):
        story = "".join(f"<div>{f'<b>{md(m.line)}</b>' if m.main else md(m.line)}</div>" for m in shown.story)
        portal = f'<p class="soft">{md(PORTAL)} {page}.</p>' if step in R.PICTURES else ""
        screens.append(
            screen(f"live-{n}", f"{n} of {len(run.decisions)}", "warn" if step == R.MISS else "good",
                   shown.says, [(R.NEXT[step], f"live-{R.STEPS.index(R.after(step)) + 1}")],
                   p(run.status, "status"), p(run.world, "status"), p(run.who),
                   grid("wide-right",
                        f"<div>{result('on', shown.detector, R.ON_LIVE, shown.result, shown.view)}"
                        f'<div class="steps">{story}</div>{p(shown.evidence, "soft")}</div>',
                        f"<div>{table(R.returned_rows(shown))}{p(shown.signals, 'soft')}{portal}</div>"),
                   fold(R.RECORD, f"<pre>{escape(shown.record)}</pre>", p(R.RECORD_NOTE, "soft")),
                   fold(R.WHOLE_RUN, ul(run.limits), p(R.WHOLE_RUN_NOTE, "soft")))
        )  # fmt: skip
    return screens


# ----- the two charts ------------------------------------------------------------------------------


def svg(name: str, css: str, width: float, height: float, *inside: str) -> str:
    return (
        f'<svg class="{css}" viewBox="0 0 {width:g} {height:g}" role="img" '
        f'aria-label="{escape(name, quote=True)}">'
        f"{''.join(inside)}</svg>"
    )


def text(x: float, y: float, words: str, css: str = "", anchor: str = "start") -> str:
    return f'<text class="{css}" x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}">{escape(words)}</text>'


def line(css: str, *points: tuple[float, float]) -> str:
    return f'<path class="{css}" d="M{" L".join(f"{x:.1f} {y:.1f}" for x, y in points)}"/>'


def mark(action: str, css: str, x: float, y: float) -> str:
    """An action's shape, as in the tabs' charts: ○ allow, ◆ step-up, ■ hold, × block."""
    if action == "allow":
        return f'<circle class="{css} s hollow" cx="{x:.1f}" cy="{y:.1f}" r="5"/>'
    if action == "block":
        return line(f"{css} s cross", (x - 6, y - 6), (x + 6, y + 6)) + line(
            f"{css} s cross", (x - 6, y + 6), (x + 6, y - 6)
        )
    r = 7 if action == "step_up" else 5
    corners = (
        ((x, y - r), (x + r, y), (x, y + r), (x - r, y))
        if action == "step_up"
        else ((x - r, y - r), (x + r, y - r), (x + r, y + r), (x - r, y + r))
    )
    return line(f"{css} full", *corners)


def timeline(meeting: T.Meeting, example: T.Example) -> str:
    """The attack that B stopped, without Meko and with it: once for a wide screen and once for a phone."""
    rows = D.timeline(meeting.demo, example.campaign)
    harm = next(r for r in rows if r.harm)
    arms = (("off", T.WITHOUT, D.OFF), ("on", T.WITH, D.ON))
    said = ". ".join(
        f"{name}: " + ", ".join(f"{r.cells[arm].score} {D.ACTION_NAMES[r.cells[arm].action]}" for r in rows)
        for _, name, arm in arms
    )
    name = f"Risk score at each of the attack's {len(rows)} events. {said}."
    name += f" {V.harm(example.campaign)} at the last."

    def draw(css: str, width: float, left: float, levels: Mapping[int, Sequence[str]]) -> str:
        top, bottom, right = 46.0, 232.0, width - 20
        first, span = rows[0].ts, (rows[-1].ts - rows[0].ts).total_seconds()

        def at(when: object) -> float:
            return left + 14 + (right - left - 14) * (when - first).total_seconds() / span  # type: ignore[operator]

        def up(score: float) -> float:
            return bottom - (bottom - top) * score / 100

        out = []
        for score, words in levels.items():
            kind = "cutoff" if score == meeting.demo.cutoff else "grid-line"
            out.append(line(kind, (left, up(score)), (right, up(score))))
            for n, word in enumerate(words):
                y = up(score) + 4 + 13 * (n - (len(words) - 1) / 2)
                out.append(text(left - 6, y, word, "soft", "end"))
        flag, end = at(example.flag.ts), at(harm.ts)
        out += [line("taken", (flag, top - 8), (flag, bottom)), line("harm", (end, top - 8), (end, bottom))]
        out.append(text(flag - 6, bottom - 12, T.taken(example), "soft", "end"))
        out.append(text(right, top - 14, V.harm(example.campaign), "soft", "end"))
        for color, _, arm in arms:
            points = [(at(r.ts), up(r.cells[arm].score)) for r in rows]
            out.append(line(f"{color} s path", *points))
            out += [mark(r.cells[arm].action, color, x, y) for r, (x, y) in zip(rows, points, strict=True)]
        cells = rows[example.flag.index - 1].cells
        for arm, lower in ((D.OFF, 22 if css == "wide" else 42), (D.ON, -10)):
            cell = cells[arm]
            words = f"{cell.score} {D.ACTION_NAMES[cell.action]}"
            out.append(text(flag - 10, up(cell.score) + lower, words, "b", "end"))
        for when in (rows[0].ts, example.flag.ts, harm.ts):
            out.append(text(at(when), bottom + 18, f"{when:%H:%M}", "soft", "middle"))
        x = left
        for color, label, _ in arms:  # the legend, above the chart
            out += [line(f"{color} s path", (x, 12), (x + 26, 12)), text(x + 32, 16, label)]
            x += 145
        return svg(name, css, width, 256, *out)

    named = V.levels(meeting.demo.cutoff)
    return draw("wide", 640, 150, {k: (v,) for k, v in named.items()}) + draw(
        "narrow", 360, 84, {k: v.replace(" from", "\nfrom").split("\n") for k, v in named.items()}
    )


def lineage(boxes: Sequence[B.Box]) -> str:
    """The signed patterns of both banks and what was derived from what. Time goes to the right, on a phone
    downwards."""
    name = ". ".join(
        f"{b.name}, {' '.join(b.lines)}, {B.MARKS[b.state]}"
        + (f", derived from {' and '.join(b.parents)}" if b.parents else "")
        for b in boxes
    )
    order = {b.name: n for n, b in enumerate(boxes)}
    slots = 4  # as many boxes as the last screen has, so that a box keeps its place from screen to screen

    def draw(css: str, down: bool) -> str:
        w, h = 158.0, 88.0
        along, across = (108.0, 178.0) if down else (186.0, 116.0)
        off_x, off_y = (90.0, 76.0) if down else (164.0, 54.0)

        def middle(b: B.Box) -> tuple[float, float]:
            n, second = order[b.name], 0 if b.bank == A else 1
            return (off_x + across * second, off_y + along * n) if down else (
                off_x + along * n, off_y + across * second
            )  # fmt: skip

        by_name = {b.name: b for b in boxes}
        out = []
        for child in boxes:
            for parent in (by_name[p] for p in child.parents):
                (x0, y0), (x1, y1) = middle(parent), middle(child)
                if down and parent.bank == child.bank:
                    out.append(arrow((x0, y0 + h / 2), (x1, y1 - h / 2)))
                elif down:
                    side = 1 if x1 > x0 else -1
                    # To the next row from below. Further down from the side, past the boxes between them.
                    near = order[child.name] == order[parent.name] + 1
                    start = (x0 + side * w / 4, y0 + h / 2) if near else (x0 + side * w / 2, y0)
                    out.append(arrow(start, (x1 - side * w / 4, y1 - h / 2)))
                elif parent.bank == child.bank:
                    out.append(arrow((x0 + w / 2, y0), (x1 - w / 2, y1)))
                else:
                    side = 1 if y1 > y0 else -1
                    out.append(arrow((x0 + w / 4, y0 + side * h / 2), (x1 - w / 4, y1 - side * h / 2)))
        for b in boxes:
            x, y = middle(b)
            out.append(
                f'<rect class="{b.state}" x="{x - w / 2:.1f}" y="{y - h / 2:.1f}" width="{w:g}" '
                f'height="{h:g}" rx="6"/>'
            )
            words = [(b.name, "b gone" if b.state == "withdrawn" else "b"), *((one, "") for one in b.lines),
                     (B.MARKS[b.state], "b")]  # fmt: skip
            for n, (word, kind) in enumerate(words):
                out.append(text(x, y + 5 + 18 * (n - (len(words) - 1) / 2), word, kind, "middle"))
        for second, bank in enumerate(BANKS.values()):
            out.append(
                text(off_x + across * second, 20, bank, "b", "middle") if down
                else text(8, off_y + across * second + 5, bank, "b")
            )  # fmt: skip
        size = (360.0, off_y + along * (len(boxes) - 1) + h / 2 + 8) if down else (
            off_x + along * (slots - 1) + w / 2 + 8, 224.0
        )  # fmt: skip
        return svg(name, css, *size, *out)

    return draw("wide", down=False) + draw("narrow", down=True)


def arrow(start: tuple[float, float], end: tuple[float, float]) -> str:
    """A line with a head at its end."""
    (x0, y0), (x1, y1) = start, end
    length = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
    ux, uy = (x1 - x0) / length, (y1 - y0) / length
    bx, by = x1 - 10 * ux, y1 - 10 * uy
    head = line("head", (x1, y1), (bx - 5 * uy, by + 5 * ux), (bx + 5 * uy, by - 5 * ux))
    return line("arrow", start, (bx, by)) + head


# ----- the file ------------------------------------------------------------------------------------


async def _base(seed: int) -> D.Demo:
    with tempfile.TemporaryDirectory(prefix="rta-one-file-") as runs:
        await prepare(Path(runs), seed)
        return D.load_demo(Path(runs), seed)


def policy(template: str) -> str:
    """No request at all, no form, and only the scripts that are in the template."""
    scripts = " ".join(
        f"'sha256-{base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()}'"
        for s in re.findall(r"<script>(.*?)</script>", template, re.DOTALL)
    )
    return (
        f"default-src 'none'; script-src {scripts}; style-src 'unsafe-inline'; img-src data:; "
        "base-uri 'none'; form-action 'none'"
    )


def make() -> str:
    """The whole page. The replays take a few seconds."""
    parts = (
        (B.TAB, "banks-1", banks()),
        (T.TAB, "why-1", why(asyncio.run(_base(D.DEFAULT_SEED)))),
        (R.LIVE, "live-1", live(R.load())),
    )
    links = "".join(
        f'<a href="#{first}" data-part="{first.partition("-")[0]}">{md(name)}</a>' for name, first, _ in parts
    )
    body = [
        "<header><h1>Remember the Attacker</h1>",
        p(G.OPENING),
        f'<div class="about">{"".join(map(p, ABOUT))}',
        f"{fold(REAL, p(NEEDS), f'<pre>{escape(INSTALL)}</pre>')}</div></header>",
        f'<nav aria-label="Parts">{links}</nav><main>',
        *(f'<h2 class="without">{md(name)}</h2>' + "\n".join(screens) for name, _, screens in parts),
        f"</main><footer><h2>{md(G.HOW_TO_READ)}</h2>{p(G.SIGNS)}{p(G.VIEWS, 'soft')}",
        f'<p class="soft"><a href="{REPOSITORY}">{REPOSITORY.removeprefix("https://")}</a></p></footer>',
    ]
    template = TEMPLATE.read_text("utf-8")
    return Template(template).substitute(
        policy=policy(template), title="Remember the Attacker: the recorded demo", command=COMMAND,
        body="\n".join(body),
    )  # fmt: skip


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m rta.ui.one_file", description=__doc__.partition("\n")[0])
    parser.add_argument("--check", action="store_true", help="write nothing; fail if the file is not current")
    args = parser.parse_args(argv)
    page = make().encode()
    if args.check:
        current = PAGE.is_file() and PAGE.read_bytes() == page
        print(f"{PAGE.relative_to(ROOT)} is {'current' if current else 'not what this code makes'}")
        return 0 if current else 1
    PAGE.parent.mkdir(parents=True, exist_ok=True)
    PAGE.write_bytes(page)
    print(f"{PAGE.relative_to(ROOT)}: {len(page) / 1000:.0f} kB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
