"""A page of simple blocks, as Markdown and as HTML.

Both renderers escape every text they get, so a customer id or a column name from a file cannot become markup,
a link or a script. Only :class:`Bold` and the blocks themselves have a form.
"""

from __future__ import annotations

import html
import re
from collections.abc import Sequence
from dataclasses import dataclass


class Bold(str):
    __slots__ = ()


Text = str | Sequence[str]  # a sentence, or its parts, some of them Bold


@dataclass(frozen=True)
class Heading:
    level: int
    text: Text


@dataclass(frozen=True)
class Para:
    text: Text
    note: bool = False  # a warning, set apart


@dataclass(frozen=True)
class Bullets:
    items: Sequence[Text]
    numbered: bool = False


@dataclass(frozen=True)
class Grid:
    """A table: the first column is text, the others are numbers unless ``words``."""

    head: Sequence[str]
    rows: Sequence[Sequence[Text]]
    words: bool = False


Block = Heading | Para | Bullets | Grid


def shown(text: str) -> str:
    """Without line breaks and characters that a reader cannot see or that turn the text around."""
    return "".join(c if c.isprintable() else "?" for c in text)


def _parts(text: Text) -> Sequence[str]:
    return (text,) if isinstance(text, str) else text


# ----- Markdown -----------------------------------------------------------------------------------


def _md(text: Text) -> str:
    out = []
    for part in _parts(text):
        safe = re.sub(r"[\\`*_\[\]<>|~&@#$]|:(?=/)|(?<=www)\.", r"\\\g<0>", shown(part), flags=re.IGNORECASE)
        out.append(f"**{safe}**" if isinstance(part, Bold) else safe)
    return "".join(out)


def markdown(blocks: Sequence[Block]) -> str:
    out = []
    for block in blocks:
        match block:
            case Heading(level, text):
                out.append(f"{'#' * level} {_md(text)}")
            case Para(text, note):
                out.append(f"> {_md(text)}" if note else _md(text))
            case Bullets(items, numbered):
                out.append(
                    "\n".join(f"{f'{i}.' if numbered else '-'} {_md(t)}" for i, t in enumerate(items, 1))
                )
            case Grid(head, rows, words):
                rule = ["---", *(["---"] if words else ["--:"]) * (len(head) - 1)]
                lines = [[_md(cell) for cell in head], rule, *([_md(cell) for cell in row] for row in rows)]
                out.append("\n".join(f"| {' | '.join(line)} |" for line in lines))
    return "\n\n".join(out) + "\n"


# ----- HTML ---------------------------------------------------------------------------------------

STYLE = """
:root { color-scheme: light dark; --line: #8886; --soft: #8882; --warn: #b45309; }
body { font: 16px/1.5 system-ui, sans-serif; max-width: 54rem; margin: 2rem auto; padding: 0 1rem; }
h1 { font-size: 1.6rem; line-height: 1.25; } h2 { font-size: 1.2rem; margin-top: 2rem; }
h3 { font-size: 1rem; margin: 1.4rem 0 .3rem; }
.table { overflow-x: auto; } table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; padding: .4rem .6rem; border-bottom: 1px solid var(--line); vertical-align: top; }
th { background: var(--soft); }
.numbers th:not(:first-child), .numbers td:not(:first-child) {
  text-align: right; font-variant-numeric: tabular-nums; }
.note { border-left: 4px solid var(--warn); background: var(--soft); padding: .6rem .9rem; }
ul, ol { padding-left: 1.4rem; margin: .3rem 0; }
""".strip()


def _html(text: Text) -> str:
    out = []
    for part in _parts(text):
        safe = html.escape(shown(part))
        out.append(f"<strong>{safe}</strong>" if isinstance(part, Bold) else safe)
    return "".join(out)


def page(blocks: Sequence[Block], title: str) -> str:
    out = []
    for block in blocks:
        match block:
            case Heading(level, text):
                out.append(f"<h{level}>{_html(text)}</h{level}>")
            case Para(text, note):
                out.append(f'<p class="note">{_html(text)}</p>' if note else f"<p>{_html(text)}</p>")
            case Bullets(items, numbered):
                tag = "ol" if numbered else "ul"
                out.append(f"<{tag}>" + "".join(f"<li>{_html(t)}</li>" for t in items) + f"</{tag}>")
            case Grid(head, rows, words):
                top = "".join(f'<th scope="col">{_html(cell)}</th>' for cell in head)
                body = "\n".join(
                    "<tr>" + "".join(f"<td>{_html(c)}</td>" for c in row) + "</tr>" for row in rows
                )
                kind = "words" if words else "numbers"
                out.append(f'<div class="table"><table class="{kind}"><thead><tr>{top}</tr></thead>\n'
                           f"<tbody>\n{body}\n</tbody></table></div>")  # fmt: skip
    policy = "default-src 'none'; style-src 'unsafe-inline'"
    return (
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{policy}">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_html(title)}</title>\n<style>\n{STYLE}\n</style>\n</head>\n<body>\n"
        + "\n".join(out)
        + "\n</body>\n</html>\n"
    )
