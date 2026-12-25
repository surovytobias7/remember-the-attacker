"""The demo's tab with the investigator's five recorded sessions: what it shows, without Streamlit.

Everything comes from the session files (``rta.investigate.recorded``). Nothing here calls a model or Meko.
``rta.ui.investigator_app`` lays it out.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from html import escape
from typing import Any

from rta.detect.decision_record import REASONS, from_trace
from rta.investigate import cases
from rta.investigate.session import BACKED, FILES, NOT_BACKED, PARTLY, _plain
from rta.investigate.world import SECOND, Memory
from rta.ui import data as D

TAB = "Ask why"
SHORT = {
    1: "Why was this customer blocked?",
    2: "Is it a confirmed attack?",
    3: "Was this step-up right?",
    4: "Which bank taught us that?",
    5: "What did a wrong lesson touch?",
}
ORDER = (4, 5, 1, 2, 3)  # as the tab offers them: first the story of the two banks
LONG = 400  # a finding longer than this is shown as a list, not in the table
TOOLS = {
    "open_decision": "Open a decision",
    "open_case_file": "Open a case file",
    "search_patterns": "Search the patterns",
    "search_signals": "Search the signals",
    "search_knowledge": "Search the knowledge base",
    "list_decisions": "List the decisions that a pattern touched",
}
KINDS = {
    "decision": ("decision", "decisions"),
    "listed_decision": ("decision in the list", "decisions in the list"),
    "case_file": ("case file", "case files"),
    "pattern": ("pattern", "patterns"),
    "withdrawal": ("withdrawal", "withdrawals"),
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
    where = "live Meko" if session["memory"]["meko"] == "live" else "FakeMeko"
    memory, when = "the memory that two detectors share", ""
    if "datapacks" in session["memory"]:
        memory = "its bank's own memory and in the one that two banks share"
    elif two_banks(session):
        memory = "the memory that two banks' detectors, each with a key of its own, shared"
        when = ", before each bank kept a memory of its own,"
    return (
        f"**A recorded session, not a live one.** An agent ({model}) got this question and nothing else, and"
        f" chose itself what to look up in {memory}. Recorded"
        f" {day} UTC{when} on {where}, development world {session['memory']['world']}. No model runs here."
    )


def two_banks(session: Mapping[str, Any]) -> bool:
    """Whether the session is about the exchange of two banks (``rta.investigate.two_banks``)."""
    return "asked_at" in session["memory"]


def logged(session: Mapping[str, Any]) -> str:
    """The decision at the session's alert in the words of the turn that the investigator opened, or nothing
    if it opened none."""
    event = session["question"]["event_id"]
    return next(
        (
            item["found"]["text"]
            for lookup in session["lookups"]
            for item in lookup["items"]
            if item["kind"] == "decision" and item["id"] == event and "text" in item["found"]
        ),
        "",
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


@dataclass(frozen=True)
class Beside:
    """The cases of the answer beside the cases of code's own list (``rta.investigate.cases``)."""

    result: str
    same: bool
    rows: tuple[dict[str, str], ...]  # their cells are Markdown
    notes: tuple[str, ...]


def beside(session: Mapping[str, Any], since: str = "") -> Beside | None:
    """The comparison of a question about cases, or None for the other questions. ``since`` says where code's
    list differs today from the one that the session holds (``rta.investigate.recorded.SINCE``)."""
    if "cases" not in session["checks"]:
        return None
    found = session["checks"]["cases"]
    if found is None:
        named = (session["answer"] or {"cases": []})["cases"]
        alone = tuple(
            {"Case": plain_markdown(cases.shown(row["case"])), "The answer": cases.words(row["advice"])}
            for row in named
        )
        return Beside(cases.NO_LIST, False, alone, ())
    code = cases.facts(session)

    def codes(row: Mapping[str, Any]) -> str:
        why = code.get(row["case"]) or ("only a derived pattern counted" if row["indirect"] else "")
        return cases.words(row["code"]) + (f" ({plain_markdown(why)})" if why else "")

    def compared(row: Mapping[str, Any]) -> str:
        opened = f" The investigator opened {row['opened']} of {D.plural(row['decisions'], 'decision')}."
        return f"{cases.found_words(row)}.{opened if row['decisions'] else ''}"

    rows = tuple(
        {
            "Case": plain_markdown(cases.shown(row["case"])),
            "The answer": cases.words(row["answer"]),
            "Code's list": codes(row),
            "Compared": compared(row),
        }
        for row in found["cases"]
    )
    notes = [cases.NO_PROOF]
    if more := found["indirect_not_named"]:
        notes.insert(0, cases.more_for_a_look(more))
    if unread := session["code_list"]["unread"]:
        notes.insert(0, cases.could_not_read(unread))
    result = cases.RESULT[found["result"]] + (f" at that time. {since}" if since else ".")
    return Beside(result, found["result"] == cases.SAME, rows, tuple(notes))


def returned(session: Mapping[str, Any]) -> list[dict[str, str]]:
    """Every item that came back with a finding of a few words, for the table, whose cells are Markdown."""
    return [
        {
            "Step": str(lookup["n"]),
            "What": KINDS.get(item["kind"], (item["kind"],))[0],
            "Id": plain_markdown(short(item["id"])),
            "What code found": plain_markdown(item["code_check"]),
        }
        for lookup in session["lookups"]
        for item in lookup["items"]
        if len(item["code_check"]) <= LONG
    ]


@dataclass(frozen=True)
class Finding:
    """An item with a long finding: its sentences, and what a sentence lists."""

    n: int
    what: str
    id: str
    lines: tuple[tuple[str, tuple[str, ...]], ...]


def long_findings(session: Mapping[str, Any]) -> list[Finding]:
    return [
        Finding(lookup["n"], KINDS.get(item["kind"], (item["kind"],))[0], short(item["id"]),
                tuple(map(_listed, _sentences(item["code_check"]))))
        for lookup in session["lookups"]
        for item in lookup["items"]
        if len(item["code_check"]) > LONG
    ]  # fmt: skip


def _sentences(text: str) -> list[str]:
    """Code's words sentence by sentence, with the long ids as :func:`short` shows them."""
    text = re.sub(r"\b[0-9a-f]{8}-[0-9a-f-]{27}\b", lambda m: short(m[0]), _plain(text))
    return re.split(r"(?<=\.) (?=[A-Z])", text)


def _listed(sentence: str) -> tuple[str, tuple[str, ...]]:
    """A sentence, and apart from it what it lists after its first colon."""
    head, colon, rest = sentence.partition(": ")
    parts = tuple(rest.rstrip(".").split("; "))
    return (f"{head}{colon.rstrip()}", parts) if len(parts) > 1 else (sentence, ())


def as_decided(world: D.World, memory: Memory) -> D.Demo:
    """The run of detector 2 that the investigator read about, with the forged pattern in its memory. The
    second detector's tab replays the same world without the forgery, so there other memories come back."""
    run = memory.decided
    if run is None:
        raise ValueError("this memory does not hold the run that wrote it")
    shown = D.make_run(
        world, D.ON, run_id=SECOND, stats=run.stats, outcomes={}, decisions=run.decisions, traces=run.traces
    )
    return D.Demo(world, {D.ON: shown})


def why(demo: D.Demo, event: str) -> D.WhyView:
    """The decision at ``event``. For the recalled patterns the panel's own words are made for a detector that
    trusts only what it learned itself. Here they are the ones of the decision that the detector logged, and
    the writer is the detector that signed the pattern, or unknown."""
    view = D.why(demo, D.ON, event)
    logged = {m["memory_id"]: m for m in from_trace(demo.runs[D.ON].trace_by_event[event])["memories"]}

    def as_logged(use: D.MemoryUse) -> D.MemoryUse:
        if use.pack != "patterns":
            return use
        words = REASONS["patterns"].get(logged[use.memory_id]["why"], logged[use.memory_id]["why"])
        return replace(
            use,
            verdict=f"{'accepted' if use.verified else 'rejected'}: {words}",
            written_by=use.pattern_id.partition("/")[0] if use.pattern_id else "unknown, not signed",
        )

    return replace(view, memories_used=tuple(map(as_logged, view.memories_used)))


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


def finding_html(found: Finding) -> str:
    lines = "".join(
        f"<li>{escape(line)}{_ul(f'<li>{escape(part)}</li>' for part in parts) if parts else ''}</li>"
        for line, parts in found.lines
    )
    what = f"<b>Step {found.n}, {escape(found.what)}</b> <code>{escape(found.id)}</code>"
    return f'<div class="rta-ask-step">{what}. What code found:{_ul([lines])}</div>'


def _ul(rows: Iterable[str]) -> str:
    return f"<ul>{''.join(rows)}</ul>"


def plain_markdown(text: str) -> str:
    """Words of the model inside a line of Markdown, which reads none of them as Markdown."""
    return "".join(f"\\{c}" if c in "\\`*_{}[]()<>#+-.!|$~:&" else c for c in _plain(text))
