"""Draw the README's architecture picture, ``docs/images/architecture.svg``.

    uv run python scripts/draw_architecture.py

Standard library only, and the same bytes on every run; a test compares the committed file with what
this script draws. The picture has its own background and follows the reader's light or dark setting with
it, so text and background always change together, also where a page's theme and the system's differ.

It shows the opt-in mode in which two banks teach each other (``docs/exchange.md``). The diagram in
``docs/submission.md`` ("Architecture") shows the one detector of the study in detail: the prefilter, the
evaluator, and that the decider's one search serves the agents too: they never search Meko themselves, and
code hands them only the patterns it has verified.
"""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(__file__).resolve().parents[1] / "docs" / "images" / "architecture.svg"
WIDTH, HEIGHT = 770, 450
TITLE, SMALL = 15, 12.5  # font sizes
CHAR = 0.52  # a generous average width of a character, in font sizes, for the check that a text fits

DESCRIPTION = (
    "Two banks, A and B, side by side, with Meko between them. Meko holds three separate datapacks: "
    "one of bank A's own, one of bank B's own, and one that both share. In each bank, events go to four "
    "channel agents, one each for login, device, transaction and support, which write signals to the "
    "bank's own datapack and are told of the patterns that code verified. A decider searches the bank's "
    "own datapack and the shared one, code checks every hit, and each case update is logged in the "
    "bank's own as a turn. An analyst confirms an attack, which becomes a pattern signed with the bank's "
    "own key, or takes a mistake back with a signed withdrawal. Only these signed statements go to the "
    "shared datapack. Exact identifiers stay in the bank. Below Meko an investigator agent, which can "
    "only read, answers the question why."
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


def _bank(name: str, x: float, meko: float) -> list[str]:
    """One bank: a frame with its four boxes, and arrows to Meko's edge at ``meko``."""
    w, near = 220, x + 220 if meko > x else x
    out = [_rect("page", x, 16, w, 418, 12), _text(x + w / 2, 40, name, "title", w - 20)]
    out += _box(x + 14, 54, w - 28, 80, "Four channel agents", "login · device", "transaction · support")
    out += _box(x + 14, 158, w - 28, 80, "Decider", "score 0 to 100: allow,", "step-up, hold or block")
    out += _box(x + 14, 262, w - 28, 80, "Analyst", "confirms an attack, or", "takes a mistake back")
    out += _box(x + 14, 362, w - 28, 58, "Exact identifiers", "stay in the bank", kind="sql")
    middle = x + w / 2
    out += [_arrow((middle, 134), (middle, 152)), _arrow((middle, 238), (middle, 256))]
    inside, gap = (near - 14, meko - 6) if meko > x else (near + 14, meko + 6)
    out += [_arrow((inside, 302), (gap, 302))]
    # In the bank's own datapack the agents write signals, and the decider searches them and logs turns.
    start = inside + 6 if meko > x else inside - 6
    out += [_arrow((start, y), (gap, y), both=True) for y in (94, 178)]
    out += [_arrow((meko, 230), (start, 230))]  # of the shared patterns the decider only reads
    return out


def draw() -> str:
    left, right = 285, 485  # Meko's edges, between the two banks
    out = [_rect("page", 0.5, 0.5, WIDTH - 1, HEIGHT - 1, 12)]
    out += _bank("Bank A", 16, left) + _bank("Bank B", 534, right)
    out += [_rect("meko", left, 16, right - left, 326)]
    out += [_text((left + right) / 2, 40, "Meko: three datapacks", "title", right - left - 8)]
    half = (right - left - 27) / 2
    for i, name in enumerate(("A's own", "B's own")):
        x = left + 9 + i * (half + 9)
        out += _box(x, 54, half, 136, name, "signals,", "decisions", "and why,", "case files", kind="cell")
    out += [_text((left + right) / 2, 213, "Shared by both", "title", right - left - 8)]
    for i, (title, line) in enumerate(
        (("Signed patterns", "a confirmed attack's steps"), ("Signed withdrawals", "“that was a mistake”"))
    ):
        out += _box(left + 9, 222 + 57 * i, right - left - 18, 51, title, line, kind="cell")
    out += _box(left, 372, right - left, 62, "Investigator", "answers “why?”, only reads")
    out += [_arrow(((left + right) / 2, 342), ((left + right) / 2, 366))]
    body = "\n".join(out)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-labelledby="title desc">\n'
        f'<title id="title">How two banks share a memory</title>\n'
        f'<desc id="desc">{escape(DESCRIPTION)}</desc>\n'
        f"<style>{STYLE}</style>\n"
        '<defs><marker id="head" viewBox="0 0 8 8" refX="4" refY="4" markerWidth="8" markerHeight="8" '
        'markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path class="head" d="M0 0 L8 4 L0 8 Z"/>'
        f"</marker></defs>\n{body}\n</svg>\n"
    )


if __name__ == "__main__":
    OUT.write_text(draw(), encoding="utf-8", newline="\n")
    print(f"written: {OUT.relative_to(Path.cwd()) if OUT.is_relative_to(Path.cwd()) else OUT.name}")
