"""Draw the README's architecture picture, ``docs/images/architecture.svg``.

    uv run python scripts/draw_architecture.py

Standard library only, and the same bytes on every run; a test compares the committed file with what
this script draws. The picture has its own background and follows the reader's light or dark setting with
it, so text and background always change together, also where a page's theme and the system's differ.

It is a simplification of the diagram in ``docs/submission.md`` ("Architecture"), which also shows the
prefilter, the opt-in parts, the evaluator, and that the decider's one search serves the agents too: they
never search Meko themselves, and code hands them only the patterns it has verified.
"""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(__file__).resolve().parents[1] / "docs" / "images" / "architecture.svg"
WIDTH, HEIGHT = 770, 416
TITLE, SMALL = 15, 12.5  # font sizes
CHAR = 0.52  # a generous average width of a character, in font sizes, for the check that a text fits

DESCRIPTION = (
    "Bank events go to four channel agents, one each for login, device, transaction and support. The "
    "agents write risk signals to the shared memory on Meko, are told of the confirmed patterns that code "
    "verified, and give their risks to the decider. The decider searches Meko for signals and for patterns "
    "of confirmed attacks, code checks every hit, and "
    "each case update is logged there as a trace. Exact identifiers are matched apart from Meko, in "
    "PostgreSQL or in process, for the agents and the decider. When the analyst confirms an attack, its "
    "steps go to Meko as a pattern and its identifiers to the exact matches."
)

STYLE = """
  .page { fill: #ffffff; stroke: #d0d7de }
  .box { fill: #f6f8fa; stroke: #8c959f }
  .meko { fill: #fff4e0; stroke: #bf6a02 }
  .cell { fill: #ffffff; stroke: #e0a458 }
  .sql { fill: #e8f2fc; stroke: #2f7cc0 }
  .line { stroke: #59636e; stroke-width: 1.6; fill: none }
  .head { fill: #59636e }
  text { font-family: -apple-system, "Segoe UI", "Noto Sans", Helvetica, Arial, sans-serif; fill: #1f2328 }
  .title { font-size: 15px; font-weight: 600 }
  .small { font-size: 12.5px; fill: #4b545d }
  @media (prefers-color-scheme: dark) {
    .page { fill: #0d1117; stroke: #3d444d }
    .box { fill: #161b22; stroke: #6e7681 }
    .meko { fill: #2a1d08; stroke: #d29922 }
    .cell { fill: #161105; stroke: #8a6417 }
    .sql { fill: #0c2136; stroke: #4a90d9 }
    .line { stroke: #9198a1 }
    .head { fill: #9198a1 }
    text { fill: #f0f6fc }
    .small { fill: #b7bfc8 }
  }
"""


def _text(x: float, y: float, text: str, kind: str, room: float, anchor: str = "middle") -> str:
    size = TITLE if kind == "title" else SMALL
    if len(text) * size * CHAR > room:
        raise ValueError(f"{text!r} does not fit into {room}")
    return f'<text class="{kind}" x="{x:g}" y="{y:g}" text-anchor="{anchor}">{escape(text)}</text>'


def _rect(kind: str, x: float, y: float, w: float, h: float, radius: float = 8) -> str:
    return f'<rect class="{kind}" x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="{radius:g}"/>'


def _box(x: float, y: float, w: float, h: float, title: str, *lines: str, kind: str = "box") -> list[str]:
    """A box with a title and small lines under it, centred both ways."""
    middle = x + w / 2
    top = y + h / 2 - (len(lines) * 17) / 2 + 5
    out = [_rect(kind, x, y, w, h), _text(middle, top, title, "title", w - 8)]
    out += [_text(middle, top + 19 + 17 * i, line, "small", w - 6) for i, line in enumerate(lines)]
    return out


def _arrow(*points: tuple[float, float], both: bool = False) -> str:
    path = " L".join(f"{x:g} {y:g}" for x, y in points)
    start = ' marker-start="url(#head)"' if both else ""
    return f'<path class="line" d="M{path}" marker-end="url(#head)"{start}/>'


def draw() -> str:
    left, right = 190, 575  # the two stores are as wide as the agents and the decider together
    out = [_rect("page", 0.5, 0.5, WIDTH - 1, HEIGHT - 1, 12)]
    # The two stores: exact matches above, Meko below.
    out += _box(left, 20, right - left, 70, "PostgreSQL: exact matches",
                "the same device, payee, caller number or server",
                "(optional: the study matched them in process)", kind="sql")  # fmt: skip
    out += [_rect("meko", left, 272, right - left, 124)]
    out += [_text(left + 14, 294, "Meko: shared memory", "title", 200, "start")]
    out += [_text(right - 14, 294, "(FakeMeko in the study)", "small", 175, "end")]
    cell = (right - left - 2 * 12 - 2 * 10) / 3
    for i, (title, *lines) in enumerate(
        (
            ("Signals", "what each", "agent noticed"),
            ("Traces", "one turn per", "case update"),
            ("Patterns", "confirmed", "attacks' steps"),
        )
    ):
        out += _box(left + 12 + i * (cell + 10), 306, cell, 78, title, *lines, kind="cell")
    # The way of an event, from left to right.
    out += _box(20, 134, 130, 84, "Bank events", "login · device", "transaction", "support")
    out += _box(190, 134, 180, 84, "Four channel agents", "one per channel,", "rules or Claude Opus")
    out += _box(410, 134, 165, 84, "Decider", "scores each case", "from 0 to 100")
    out += _box(615, 134, 125, 84, "Decision", "allow · step-up", "hold · block")
    out += _box(615, 296, 125, 84, "Analyst", "confirms an attack", "(simulated)")
    out += [
        _arrow((150, 176), (184, 176)),
        _arrow((370, 176), (404, 176)),
        _arrow((575, 176), (609, 176)),
        # Identifiers: from the events and from a confirmed attack to the exact matches, and the result.
        _arrow((85, 134), (85, 55), (184, 55)),
        _arrow((740, 338), (755, 338), (755, 55), (581, 55)),
        _arrow((280, 90), (280, 128)),
        _arrow((492.5, 90), (492.5, 128)),
        # Meko: the agents write and are told of the patterns that code verified, the decider searches and
        # logs, a confirmed attack becomes a pattern.
        _arrow((280, 224), (280, 266), both=True),
        _arrow((440, 224), (440, 266), both=True),
        _arrow((615, 338), (581, 338)),
    ]
    out += [
        _text(137, 47, "identifiers", "small", 100),
        _text(668, 47, "identifiers", "small", 150),
        _text(594, 330, "steps", "small", 38),
        _text(290, 241, "write signals;", "small", 138, "start"),
        _text(290, 257, "get verified patterns", "small", 138, "start"),
        _text(450, 241, "search and log;", "small", 122, "start"),
        _text(450, 257, "code checks hits", "small", 122, "start"),
    ]
    body = "\n".join(out)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-labelledby="title desc">\n'
        f'<title id="title">How the detector works</title>\n<desc id="desc">{escape(DESCRIPTION)}</desc>\n'
        f"<style>{STYLE}</style>\n"
        '<defs><marker id="head" viewBox="0 0 8 8" refX="4" refY="4" markerWidth="8" markerHeight="8" '
        'markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path class="head" d="M0 0 L8 4 L0 8 Z"/>'
        f"</marker></defs>\n{body}\n</svg>\n"
    )


if __name__ == "__main__":
    OUT.write_text(draw(), encoding="utf-8", newline="\n")
    print(f"written: {OUT.relative_to(Path.cwd()) if OUT.is_relative_to(Path.cwd()) else OUT.name}")
