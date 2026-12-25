"""The demo's tab with the investigator's three recorded sessions: what it shows, without Streamlit.

Everything comes from the session files (``rta.investigate.recorded``). Nothing here calls a model or Meko.
``rta.ui.investigator_app`` lays it out.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from html import escape
from typing import Any

from rta.investigate.session import BACKED, FILES, NOT_BACKED, PARTLY, _plain
from rta.ui import data as D

TAB = "Ask why"
SHORT = {1: "Why was this customer blocked?", 2: "Is it a confirmed attack?", 3: "Was this step-up right?"}
TOOLS = {
    "open_decision": "Open a decision",
    "open_case_file": "Open a case file",
    "search_patterns": "Search the patterns",
    "search_signals": "Search the signals",
    "search_knowledge": "Search the knowledge base",
}
KINDS = {
    "decision": ("decision", "decisions"),
    "case_file": ("case file", "case files"),
    "pattern": ("pattern", "patterns"),
    "signal": ("signal", "signals"),
    "playbook": ("playbook section", "playbook sections"),
    "card": ("pattern card", "pattern cards"),
}
# What code verified, by the first words of its finding (rta.investigate.lookups). Only this gets a tick.
VERIFIED = {
    "signature valid": "signature valid",
    "word for word": "our own text",
    "its sha256, computed again from its bytes, is the one": "sha256 fits",
}
REJECTED = "rejected by code"
CLAIM_MARKS = {BACKED: "✓", PARTLY: "!", NOT_BACKED: "✗"}
SAYS = "The check says where a statement comes from, not that it is true."


@dataclass(frozen=True)
class Step:
    """One lookup that the investigator chose."""

    n: int
    what: str
    argument: str
    why: str
    came: str  # what came back, counted, with what code rejected


@dataclass(frozen=True)
class Claim:
    """One statement of the answer with its ids and the mark of code's check."""

    mark: str
    text: str
    ids: tuple[str, ...]
    problems: tuple[str, ...]


def intro(session: Mapping[str, Any]) -> str:
    day = D.fmt_ts(datetime.fromisoformat(session["started"]))
    model = plain_markdown(session["model"]["model"])
    return (
        f"**A recorded session, not a live one.** An agent ({model}) got this question and nothing else, and"
        " chose itself what to look up in the memory that two detectors share. Recorded"
        f" {day} UTC on FakeMeko, development world {session['memory']['world']}. No model runs here."
    )


def cost(session: Mapping[str, Any]) -> str:
    return f"{D.plural(len(session['lookups']), 'lookup')} in {session['seconds']:.0f} seconds"


def short(name: str) -> str:
    """An id as the page shows it: the long hexadecimal ones by their first eight characters."""
    name = _plain(name)
    head = name.partition("-")[0] if len(name) == 36 else name
    return f"{head[:8]}…" if len(name) in (36, 64) and set(head) <= set("0123456789abcdef") else name


def steps(session: Mapping[str, Any]) -> list[Step]:
    return [
        Step(
            lookup["n"],
            TOOLS.get(lookup["tool"], lookup["tool"]),
            short(lookup["argument"]),
            _plain(lookup["note"]),
            came_back(lookup),
        )
        for lookup in session["lookups"]
    ]


def came_back(lookup: Mapping[str, Any]) -> str:
    """What came back, counted by kind and by what code found."""
    if lookup["status"] != "ok":
        return f"{lookup['status']}: {_plain(lookup['message'])}"
    counts = Counter((item["kind"], finding(item)) for item in lookup["items"])
    parts = []
    for (kind, found), count in counts.items():
        mark = "✗ " if found == REJECTED else "✓ " if found else ""
        name = D.plural(count, *KINDS.get(kind, (kind, kind)))
        parts.append(f"{mark}{name}, {found or 'not signed'}")
    return " · ".join(parts) or _plain(lookup["message"]) or "nothing"


def finding(item: Mapping[str, Any]) -> str:
    """What code verified about an item in two or three words, or nothing."""
    check = item["code_check"]
    if check.startswith("REJECTED"):
        return REJECTED
    return next((words for start, words in VERIFIED.items() if check.startswith(start)), "")


def claims(session: Mapping[str, Any]) -> list[Claim]:
    if session["answer"] is None:
        return []
    found = []
    for claim, check in zip(session["answer"]["claims"], session["checks"]["claims"], strict=True):
        problems = [f"{short(i)} came back from no lookup" for i in check["unknown_ids"]]
        problems += [f"it names {short(i)}, which came back from no lookup" for i in check["unknown_in_text"]]
        problems += [f"code rejected {short(i)}" for i in check["rejected_ids"]]
        ids = tuple(short(i) for i in claim["ids"])
        found.append(Claim(CLAIM_MARKS[check["status"]], _plain(claim["text"]), ids, tuple(problems)))
    return found


def verdict(session: Mapping[str, Any]) -> str:
    """Code's check in a line or two."""
    checks = session["checks"]
    if session["answer"] is None:
        return f"**No answer** ({session['outcome']}: {plain_markdown(session['reason'])})."
    files = [
        f"Case file {plain_markdown(short(f['sha256']))}: {FILES[f['status']]}." for f in checks["case_files"]
    ]
    return " ".join(
        [
            f"**Code's check:** {checks['backed']} of {len(checks['claims'])} statements give only ids"
            " that came back.",
            *(files or ["No case file was opened."]),
            SAYS,
        ]
    )


def all_good(session: Mapping[str, Any]) -> bool:
    checks = session["checks"]
    return (
        session["answer"] is not None
        and checks["backed"] == len(checks["claims"])
        and all(f["status"] == "matches" for f in checks["case_files"])
    )


def returned(session: Mapping[str, Any]) -> list[dict[str, str]]:
    """Every item that came back, for the table, whose cells are Markdown."""
    return [
        {
            "Step": str(lookup["n"]),
            "What": KINDS.get(item["kind"], (item["kind"],))[0],
            "Id": plain_markdown(short(item["id"])),
            "What code found": plain_markdown(item["code_check"]),
        }
        for lookup in session["lookups"]
        for item in lookup["items"]
    ]


# ----- html: one line each, so that no word of the model or of Meko is read as Markdown -------------------


def step_html(step: Step) -> str:
    return (
        f'<div class="rta-ask-step"><b>{step.n}. {escape(step.what)}</b> <code>{escape(step.argument)}</code>'
        f"<br><i>“{escape(step.why)}”</i><br>{escape(step.came)}</div>"
    )


def claim_html(claim: Claim) -> str:
    ids = " ".join(f"<code>{escape(i)}</code>" for i in claim.ids) or "no id given"
    problems = "".join(f"<br>{escape(p)}" for p in claim.problems)
    return (
        f'<div class="rta-ask-claim">{escape(claim.text)}<div class="rta-ask-ids">'
        f"{claim.mark} {ids}{problems}</div></div>"
    )


def plain_markdown(text: str) -> str:
    """Words of the model inside a line of Markdown, which reads none of them as Markdown."""
    return "".join(f"\\{c}" if c in "\\`*_{}[]()<>#+-.!|$~:" else c for c in _plain(text))
