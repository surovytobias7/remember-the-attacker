"""Opt-in: a decision turn that holds the whole decision, and the reader that gets it back.

Off in every arm, the study, the replays and the demo; only the live showcase turns it on
(``replay_world(..., complete_turns=True)``; docs/live-showcase.md, "The decision turn"), and so does the
live run with two detectors (docs/live-second-detector.md). An arm's turn holds ids, signal names, the score,
the guard's verdict and a short reasoning. A complete turn adds the action, the cutoff, what each part gave to
the score, every recalled memory with what code decided about it and why, the playbook and the cards, the case
file's reference, and what an analyst should look at. It is written after the score, the action and the guard
are set, and nothing reads it back into a run.

The exchange, if it is asked to, logs such a turn too, and adds who taught the detector
(``rta.detect.exchange_record``).

**Where it is.** ``input`` and ``reasoning`` stay exactly as in an arm's turn: Meko extracts memories from a
turn's input, so what it can extract stays the same. ``output`` is the decision as text for a person,
``plan`` what the analyst should look at, and ``metadata`` the same decision for a program.

**The metadata's form.** Meko's one recorded turn with metadata came back with strings, numbers and lists of
strings (spikes/meko/out/07_conversations_traces.json). Nothing else is sent: a row with several fields is
one string of ``key=value`` words (:func:`_row`). A field that is not there had nothing to say.

**What it never holds.** No label, no account id, no other identifier than event, case, pattern, memory and
artifact ids, no event time, and no text of a memory, an agent or a customer. All words are fixed here or
come from the signal vocabulary and our own playbooks.

**Length.** Meko documents no limit for a turn. Ours is ``MAX_CHARS`` for what this module writes. A longer
turn is cut in fixed steps (:func:`fit`), an accepted memory never, and ``cut`` says what is missing.

**One conversation per ``TURNS_PER_CONVERSATION`` turns.** Meko loses a conversation whose trace grows too
large (docs/meko-gateway.md, "A lost conversation"), and then its turns may not open any more. So the
decider starts a new conversation before that. Opening one is not metered. If Meko does not open one, the
turns go on in the one before.
"""

from __future__ import annotations

import ast
import contextlib
import json
import shlex
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from rta.detect.behaviour import (
    CORROBORATION_SECONDS,
    MIN_CHANNELS,
    MIN_STEPS,
    CaseLedger,
    Step,
    match,
)
from rta.detect.features import CHANNELS, behaviour
from rta.detect.pattern_cards import CHECKS
from rta.detect.pipeline import (
    BEHAVIOUR_WEIGHT,
    CORROBORATION_WEIGHT,
    INDEPENDENT_RISK,
    INDICATOR_WEIGHT,
    STEP_UP_AT,
)
from rta.detect.retrieval_gaps import NOT_OPENED, TOO_FEW, UNKNOWN
from rta.detect.shared_patterns import (
    BAD_SIGNATURE,
    NOT_A_PATTERN,
    OTHER_DATAPACK,
    TEXT_CHANGED,
    TOO_FEW_STEPS,
    UNSIGNED,
)

if TYPE_CHECKING:
    from rta.detect.agents import Observation, PatternMatch
    from rta.detect.behaviour import Corroboration
    from rta.detect.memory import SharedMemory
    from rta.memory import MemoryGateway

RECORD = "rta-decision/1"
MAX_CHARS = 12_000  # of output, plan and metadata together
# Live Meko lost the decider's conversation after 188 turns in world 100 and after 253 in world 1. Counted on
# FakeMeko, its calls and answers were by then about 655 and 774 KB. The showcase's 40 turns stay below 400.
TURNS_PER_CONVERSATION = 40
# What fit() keeps, step by step: event ids per part, and rejected memories. None is all of them.
CUTS: tuple[tuple[int | None, int | None], ...] = ((None, None), (10, None), (10, 3), (3, 3), (3, 0))

# Why code accepted or rejected a recalled memory. The three of a pattern are the retrieval gaps' own.
FOLLOWS = "follows_its_steps"
NO_EVENT = "names_no_event"
UNKNOWN_EVENT = "unknown_event"
SAME_ACCOUNT = "same_account"
TOO_OLD = "too_old"
OTHER_STEPS = "other_steps"
_DAYS = CORROBORATION_SECONDS // 86400
REASONS: Mapping[str, Mapping[str, str]] = {
    "signals": {
        FOLLOWS: "another account's recent case went through the same steps",
        NO_EVENT: "it names no event, so no agent of ours wrote it as a signal",
        UNKNOWN_EVENT: "its event is no step of a case of this run (a shared identifier alone is none)",
        SAME_ACCOUNT: "it is about the same account, so it says nothing new",
        TOO_OLD: f"the case it belongs to is more than {_DAYS} days old",
        OTHER_STEPS: "this case does not follow the steps of the case it belongs to",
    },
    "patterns": {
        FOLLOWS: "the case follows its steps",
        UNKNOWN: "it names no pattern that this run learned from an analyst",
        NOT_OPENED: "the case does not show its first step",
        TOO_FEW: "the case follows too few of its steps, or over too few channels",
        # With the opt-in signed patterns, before any step is compared.
        NOT_A_PATTERN: "it does not say that it is a pattern",
        UNSIGNED: "it says that it is a confirmed pattern, but carries no signature of our detectors",
        BAD_SIGNATURE: "its signature is not one that our detectors made for this content",
        OTHER_DATAPACK: "it was signed for another datapack",
        TEXT_CHANGED: "its text was changed after it was signed",
        TOO_FEW_STEPS: "it has too few steps or channels for any case to follow it",
        # With the opt-in exchange (rta.detect.exchange). Its "withdrawn" has no words here: it says enough
        # itself, and the turn of a recorded session (rta/investigate/sessions) has it so.
        "unknown_signer": "it is signed with a key that this detector does not trust",
        "withdrawals_unread": "the withdrawals could not be read, so no recalled pattern counts now",
    },
}


# ----- why a recalled memory counts or not ----------------------------------------------------------


def signal_reason(ledger: CaseLedger, account_id: str, t: int, event_id: Any) -> str:
    """Why ``CaseLedger.corroborate`` rejects a recalled signal that names ``event_id``."""
    if not isinstance(event_id, str):
        return NO_EVENT
    other = ledger.case_of(event_id)
    if other is None:
        return UNKNOWN_EVENT
    if ledger.account_of(other) == account_id:
        return SAME_ACCOUNT
    steps = ledger.steps_of(other)
    if not steps or t - steps[-1].t > CORROBORATION_SECONDS:
        return TOO_OLD
    return OTHER_STEPS


def explain(
    memory: SharedMemory, case_id: str, account_id: str, case_steps: tuple[Step, ...], t: int,
    rows: Iterable[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], int]:  # fmt: skip
    """The recalled memories of the last ``SharedMemory.recall`` with ``why`` code decided so (and, for a
    pattern, how far the case follows it), and how many signals of the case itself the search returned."""
    others = [hit for hit in memory.returned if hit.metadata.get("case_id") != case_id]
    pointers = iter([hit.metadata.get("event_id") for hit in others])
    explained = []
    for row in rows:
        found = dict(row)
        if row["pack"] == "signals":
            reason = signal_reason(memory.ledger, account_id, t, next(pointers, None))
            found["why"] = FOLLOWS if row["verified"] else reason
        else:
            name = str(row["pattern_id"])
            pattern = memory.patterns.get(name) or (memory.shared and memory.shared.recalled.get(name))
            matched = match(pattern.steps, case_steps) if pattern is not None else ()
            reason = UNKNOWN if pattern is None else TOO_FEW if matched else NOT_OPENED
            found["why"] = FOLLOWS if row["verified"] else row.get("rejected", reason)
            found["matched_steps"] = len(matched)
            found["matched_channels"] = len({s.channel for s in matched})
        explained.append(found)
    return explained, len(memory.returned) - len(others)


# ----- the decision, from the run's own trace line ----------------------------------------------------


def from_trace(line: Mapping[str, Any]) -> dict[str, Any]:
    """The whole decision as a trace line of a run with complete turns holds it, uncut."""
    more, guard = line["decision_record"], line["guard"]
    patterns, seen = guard["pattern_matches"], line["corroboration"]
    indicator = any(p["how"] == "indicator" for p in patterns)
    return {
        "run_id": line["run_id"],
        "case_id": line["case_id"],
        "event_id": line["event_id"],
        "action": line["action"],
        "score": line["score"],
        "cutoff": more["cutoff"],
        "step_up_at": more["step_up_at"],
        "allows_block": guard["allows_block"],
        "independent_channels": list(guard["independent_channels"]),
        "signals": list(more["signals"]),
        "evidence_ids": list(line["evidence_ids"]),
        "channels": [
            {"channel": o["channel"], "risk": o["risk"], "by": o["source"], "signals": list(o["signals"]),
             "evidence_ids": list(o["evidence_ids"])}
            for o in line["observations"]
        ],
        "patterns": [
            {"pattern_id": p["pattern_id"], "how": p["how"], "evidence_ids": list(p["evidence_ids"])}
            for p in patterns
        ],
        # All confirmed patterns together count once, by the strongest way one of them matched.
        "pattern_weight": INDICATOR_WEIGHT if indicator else BEHAVIOUR_WEIGHT if patterns else 0,
        "corroboration": (
            {"steps": seen["matched_steps"], "weight": CORROBORATION_WEIGHT,
             "evidence_ids": list(seen["evidence_ids"])}
            if seen else None
        ),
        "memories": [
            {"datapack": m["pack"], "memory_id": m["memory_id"], "score": m["score"],
             "accepted": m["verified"], "why": m["why"],
             **({"pattern_id": m["pattern_id"], "steps": m["matched_steps"],
                 "channels": m["matched_channels"]} if m["pack"] == "patterns" else {}),
             **({"confirmed_by": m["confirmed_by"]["feed_id"]} if m.get("confirmed_by") else {})}
            for m in line["memories_used"]
        ],
        "own_case_memories": more["own_case_memories"],
        "playbook": dict(line["playbook"]) if line.get("playbook") else None,
        "pattern_cards": [dict(card) for card in line.get("pattern_cards") or ()],
        "case_file": dict(line["case_file"]) if line.get("case_file") else None,
        "cut": [],
    }  # fmt: skip


# ----- length ---------------------------------------------------------------------------------------


def _cut(decision: Mapping[str, Any], ids: int | None, rejected: int | None) -> dict[str, Any]:
    """``decision`` with at most ``ids`` event ids per part and ``rejected`` rejected memories."""
    short, cut = dict(decision), []
    if ids is not None:
        parts = [*decision["channels"], *decision["patterns"], decision["corroboration"] or {}]
        if any(len(part.get("evidence_ids", ())) > ids for part in parts):
            cut.append(f"event ids after the first {ids} of a channel, a pattern or another account's case"
                       " (the turn's input lists every event)")  # fmt: skip

        def first(part: Mapping[str, Any]) -> dict[str, Any]:
            return {**part, "evidence_ids": part["evidence_ids"][:ids]}

        short["channels"] = [first(part) for part in decision["channels"]]
        short["patterns"] = [first(part) for part in decision["patterns"]]
        short["corroboration"] = first(decision["corroboration"]) if decision["corroboration"] else None
    if rejected is not None:
        kept, seen = [], 0
        for memory in decision["memories"]:
            seen += not memory["accepted"]
            if memory["accepted"] or seen <= rejected:
                kept.append(memory)
        short["memories"] = kept
        if missing := len(decision["memories"]) - len(kept):
            cut.append(f"{missing} rejected memories (the run's own trace has them)")
    short["cut"] = cut
    return short


def _length(decision: Mapping[str, Any]) -> int:
    return len(render(decision)) + len(json.dumps(look_at(decision))) + len(json.dumps(encode(decision)))


def fit(decision: Mapping[str, Any], limit: int = MAX_CHARS) -> dict[str, Any]:
    """The decision as a turn holds it: whole if it fits ``limit``, else after the first of ``CUTS`` that
    makes it fit, or after the last one."""
    for ids, rejected in CUTS:
        short = _cut(decision, ids, rejected)
        if _length(short) <= limit:
            break
    return short


# ----- for a program: the metadata --------------------------------------------------------------------


def _row(**fields: Any) -> str:
    """``key=value`` words, quoted as in a shell where a value holds a space. None and empty are left out."""
    words = []
    for key, value in fields.items():
        if isinstance(value, list | tuple):
            value = ",".join(value) or None
        elif isinstance(value, bool):
            value = "yes" if value else "no"
        if value is not None:
            words.append(shlex.quote(f"{key}={value}"))
    return " ".join(words)


def _fields(row: str) -> dict[str, str]:
    return {key: value for key, _, value in (word.partition("=") for word in shlex.split(row))}


def _ids(text: str | None) -> list[str]:
    return text.split(",") if text else []


def _number(text: str | None) -> float | None:
    return None if text is None else float(text)


def encode(decision: Mapping[str, Any]) -> dict[str, Any]:
    """The turn's metadata: strings, numbers and lists of strings only (see the module docstring)."""
    seen, book, file = decision["corroboration"], decision["playbook"], decision["case_file"]
    parts = [
        _row(part=c["channel"], risk=c["risk"], by=c["by"], signals=c["signals"], events=c["evidence_ids"])
        for c in decision["channels"]
    ]
    if decision["pattern_weight"]:
        parts.append(_row(part="confirmed_pattern", weight=decision["pattern_weight"]))
    if seen:
        parts.append(_row(part="another_account", weight=seen["weight"], steps=seen["steps"],
                          events=seen["evidence_ids"]))  # fmt: skip
    metadata: dict[str, Any] = {
        "record": RECORD,
        "run_id": decision["run_id"],
        "case_id": decision["case_id"],
        "event_id": decision["event_id"],
        "action": decision["action"],
        "score": decision["score"],
        "cutoff": decision["cutoff"],
        "step_up_at": decision["step_up_at"],
        "guard": "allows_block" if decision["allows_block"] else "hold_only",
        "independent_channels": decision["independent_channels"],
        "risk_parts": parts,
        "confirmed_patterns": [
            _row(pattern=p["pattern_id"], how=p["how"], events=p["evidence_ids"])
            for p in decision["patterns"]
        ],
        "memories": [
            _row(datapack=m["datapack"], id=m["memory_id"], score=m["score"],
                 verdict="accepted" if m["accepted"] else "rejected", why=m["why"],
                 pattern=m.get("pattern_id"), steps=m.get("steps"), channels=m.get("channels"),
                 confirmed_by=m.get("confirmed_by"))
            for m in decision["memories"]
        ],
        "own_case_memories": decision["own_case_memories"],
        "playbook": book and _row(id=book["playbook_id"], section=book["section"], score=book["score"],
                                  source=book["source"]),
        "pattern_cards": [
            _row(pattern=c["pattern_id"], file=c["filename"], sha256=c["sha256"], returned=c["returned"])
            for c in decision["pattern_cards"]
        ],
        "case_file": file and _row(file=file["filename"], sha256=file["sha256"],
                                   artifact=file["artifact_id"]),
        "cut": decision["cut"],
    }  # fmt: skip
    return {key: value for key, value in metadata.items() if value is not None and value != []}


class NotADecision(ValueError):
    """The turn holds no complete decision record, or not in a form this reader knows."""


def _mapping(value: Any, what: str) -> dict[str, Any]:
    """An object as Meko returned it: as such, as JSON text, or as Python's text of a dict (which is how
    Meko returned a conversation's metadata, spikes/meko/out/07_conversations_traces.json)."""
    if isinstance(value, str):
        for read in (json.loads, ast.literal_eval):
            try:
                value = read(value)
                break
            except (ValueError, SyntaxError):
                continue
    if not isinstance(value, dict):
        raise NotADecision(f"the turn's {what} cannot be read")
    return value


def read_turn(message: Mapping[str, Any]) -> dict[str, Any]:
    """The decision that one stored turn holds, from the turn alone: ``message`` is one of the messages of
    Meko's ``conversation_get``. Raises :class:`NotADecision`."""
    turn, data = _mapping(message.get("input"), "input"), _mapping(message.get("metadata") or {}, "metadata")
    if data.get("record") != RECORD:
        raise NotADecision(f"the turn holds no complete decision ({RECORD}): it was logged without it")
    try:
        return _decode(turn, data)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise NotADecision(f"the turn's decision record is damaged ({type(exc).__name__})") from None


def _decode(turn: Mapping[str, Any], data: Mapping[str, Any]) -> dict[str, Any]:
    parts = {row["part"]: row for row in map(_fields, data["risk_parts"])}
    pattern, seen = parts.pop("confirmed_pattern", None), parts.pop("another_account", None)
    book = _fields(data["playbook"]) if "playbook" in data else None
    file = _fields(data["case_file"]) if "case_file" in data else None
    memories = []
    for row in map(_fields, data.get("memories", ())):
        memory: dict[str, Any] = {
            "datapack": row["datapack"], "memory_id": row["id"], "score": _number(row.get("score")),
            "accepted": row["verdict"] == "accepted", "why": row["why"],
        }  # fmt: skip
        if row["datapack"] == "patterns":
            memory |= {"pattern_id": row.get("pattern"), "steps": int(row["steps"]),
                       "channels": int(row["channels"])}  # fmt: skip
        if "confirmed_by" in row:
            memory["confirmed_by"] = row["confirmed_by"]
        memories.append(memory)
    return {
        **{key: data[key] for key in ("run_id", "case_id", "event_id", "action")},
        **{key: int(data[key]) for key in ("score", "cutoff", "step_up_at")},
        "allows_block": data["guard"] == "allows_block",
        "independent_channels": list(data.get("independent_channels", ())),
        "signals": list(turn["signals"]),
        "evidence_ids": list(turn["evidence_ids"]),
        "channels": [
            {"channel": name, "risk": int(row["risk"]), "by": row["by"], "signals": _ids(row.get("signals")),
             "evidence_ids": _ids(row.get("events"))}
            for name, row in parts.items()
        ],
        "patterns": [
            {"pattern_id": row["pattern"], "how": row["how"], "evidence_ids": _ids(row.get("events"))}
            for row in map(_fields, data.get("confirmed_patterns", ()))
        ],
        "pattern_weight": int(pattern["weight"]) if pattern else 0,
        "corroboration": seen and {"steps": int(seen["steps"]), "weight": int(seen["weight"]),
                                   "evidence_ids": _ids(seen.get("events"))},
        "memories": memories,
        "own_case_memories": int(data["own_case_memories"]),
        "playbook": book and {"playbook_id": book["id"], "section": book["section"],
                              "score": _number(book.get("score")), "source": book["source"]},
        "pattern_cards": [
            {"pattern_id": row["pattern"], "filename": row["file"], "sha256": row["sha256"],
             "returned": row["returned"] == "yes"}
            for row in map(_fields, data.get("pattern_cards", ()))
        ],
        "case_file": file and {"filename": file["file"], "sha256": file["sha256"],
                               "artifact_id": file.get("artifact")},
        "cut": list(data.get("cut", ())),
    }  # fmt: skip


# ----- for a person: the output and the plan ------------------------------------------------------------


def _events(ids: Sequence[str]) -> str:
    return f" ({', '.join(ids)})" if ids else ""


def _why_action(decision: Mapping[str, Any]) -> str:
    score, cutoff, step_up = decision["score"], decision["cutoff"], decision["step_up_at"]
    independent = decision["independent_channels"]
    if score >= cutoff:
        if not decision["allows_block"]:
            return (f"the score reaches the cutoff of {cutoff}. No confirmed pattern matches and fewer than"
                    f" two channels have a risk of {INDEPENDENT_RISK} or more, so it is held for an analyst"
                    " and not blocked.")  # fmt: skip
        reasons = ["a confirmed pattern matches"] if decision["patterns"] else []
        if len(independent) >= 2:
            reasons.append(f"{len(independent)} channels have a risk of {INDEPENDENT_RISK} or more"
                           f" ({', '.join(independent)})")  # fmt: skip
        because = " and ".join(reasons)
        return f"the score reaches the cutoff of {cutoff}, and a block is allowed because {because}."
    if score >= step_up:
        return f"the score is below the cutoff of {cutoff} but reaches {step_up}, so more proof is asked for."
    return f"the score is below {step_up}, so nothing is asked of the customer. The case stays open."


def _parts(decision: Mapping[str, Any]) -> list[str]:
    lines = []
    for c in decision["channels"]:
        said = f": {behaviour(c['signals'])}{_events(c['evidence_ids'])}" if c["signals"] else ""
        lines.append(f"- {c['channel']}, risk {c['risk']}{said}")
    now = {m.get("pattern_id") for m in decision["memories"] if m["accepted"]}
    for p in decision["patterns"]:
        if p["how"] == "indicator":
            how = "by an exact identifier, which is kept outside Meko"
        else:
            how = "by behaviour" + ("" if p["pattern_id"] in now else ", at an earlier update of this case")
        lines.append(f"- confirmed {p['pattern_id']}: matched {how}{_events(p['evidence_ids'])}")
    if decision["pattern_weight"]:
        weight = decision["pattern_weight"]
        lines.append(f"  All confirmed patterns together count once, with weight {weight}.")
    if seen := decision["corroboration"]:
        lines.append(f"- another account's case, no proof on its own: {seen['steps']} of the same steps,"
                     f" with weight {seen['weight']}{_events(seen['evidence_ids'])}")  # fmt: skip
    factors = [f"{(100 - c['risk']) / 100:.2f}" for c in decision["channels"] if c["risk"]]
    weights = [decision["pattern_weight"], seen["weight"] if seen else 0]
    factors += [f"0.9^{weight}" for weight in weights if weight]
    lines.append(f"Score: 100 x (1 - {' x '.join(factors) or '1'}), rounded down, is {decision['score']}.")
    return lines


def _memory(m: Mapping[str, Any]) -> str:
    score = "no score" if m["score"] is None else f"search score {m['score']:.3f}"
    name = f"{m['pattern_id']}, " if m.get("pattern_id") else ""
    if m.get("confirmed_by"):  # a signed pattern: the analyst's confirmation that its signer names
        name += f"signed for {m['confirmed_by']}, "
    far = f" ({m['steps']} steps over {m['channels']} channels)" if m.get("steps") else ""
    verdict, why = "ACCEPTED" if m["accepted"] else "rejected", REASONS[m["datapack"]].get(m["why"], m["why"])
    return f"- {verdict}: {name}memory {m['memory_id']} in the {m['datapack']} datapack, {score}: {why}{far}"


def _memories(decision: Mapping[str, Any]) -> list[str]:
    if not decision["signals"]:
        return ["Recalled memories: no search, because the case has no signal in the last 48 hours."]
    memories, own = decision["memories"], decision["own_case_memories"]
    accepted = sum(m["accepted"] for m in memories)
    lines = [f"Recalled memories: {accepted} accepted, {len(memories) - accepted} rejected."
             " Code decides, never the search score. To follow another case or a pattern, a case must show"
             f" its first step and at least {MIN_STEPS} steps over {MIN_CHANNELS} channels, in order and in"
             " time."]  # fmt: skip
    lines += [_memory(m) for m in sorted(memories, key=lambda m: not m["accepted"])]
    if own:
        lines.append(f"- not counted: {own} that this case wrote itself")
    return lines


def _sources(decision: Mapping[str, Any]) -> list[str]:
    lines = []
    if book := decision["playbook"]:
        found = "found by the pattern search" if book["source"] == "meko" else "ranked by code"
        lines.append(f"- playbook {book['playbook_id']}, section {book['section']} ({found})")
    lines += [f"- pattern card {c['filename']}, sha256 {c['sha256']}" for c in decision["pattern_cards"]]
    if file := decision["case_file"]:
        stored = f"artifact {file['artifact_id']}" if file["artifact_id"] else "not stored on Meko"
        lines.append(f"- case file {file['filename']}, sha256 {file['sha256']}, {stored}")
    return ["Sources (they explain, and do not change the score):", *lines] if lines else []


def render(decision: Mapping[str, Any]) -> str:
    """The turn's output: the decision for a person who sees nothing but the turn."""
    head = decision["action"].upper().replace("_", "-")
    blocks = [
        [f"{head} {decision['case_id']} at event {decision['event_id']}, score {decision['score']} of 100."],
        [f"Why: {_why_action(decision)}"],
        ["What gave the score:", *_parts(decision)],
        _memories(decision),
        _sources(decision),
        [f"Left out for length: {'; '.join(decision['cut'])}."] if decision["cut"] else [],
    ]
    return "\n\n".join("\n".join(block) for block in blocks if block)


def look_at(decision: Mapping[str, Any]) -> list[str]:
    """The turn's plan: at most four things for the analyst, most useful first. Meko asks for 2 to 4, and
    with a case file there are always two."""
    steps = []
    if decision["action"] == "allow":
        steps.append(f"Analyst: nothing to do now. Look again if the case reaches {decision['step_up_at']}.")
    else:
        top = max(decision["channels"], key=lambda c: (c["risk"], -CHANNELS.index(c["channel"])))
        if top["risk"]:
            steps.append(f"Analyst: {CHECKS[top['channel']].partition(': ')[2]}")
    cards = {c["pattern_id"]: c["filename"] for c in decision["pattern_cards"]}
    matched = sorted(decision["patterns"], key=lambda p: p["how"] != "indicator")
    if matched:
        p = matched[0]
        if p["how"] == "indicator":
            what = "find in the event store which identifier is shared with"
        else:
            what = "compare with the steps of"
        card = f" (card {cards[p['pattern_id']]})" if p["pattern_id"] in cards else ""
        steps.append(f"Analyst: open {', '.join(p['evidence_ids'][:4])} and {what} {p['pattern_id']}{card}.")
    elif decision["corroboration"]:
        steps.append("Analyst: compare with the other account's case. This match alone confirms nothing.")
    if book := decision["playbook"]:
        steps.append(f"Analyst: read playbook {book['playbook_id']}, section {book['section']}.")
    if file := decision["case_file"]:
        steps.append(f"Analyst: open case file {file['filename']}, and check its sha256 against this turn.")
    return steps


# ----- one run ------------------------------------------------------------------------------------------


def conversation_title(run_id: str, turn: int) -> str:
    """The title of the conversation opened for a run's ``turn``-th decision turn."""
    first = (turn - 1) // TURNS_PER_CONVERSATION * TURNS_PER_CONVERSATION + 1
    return f"rta-decider {run_id}, turns {first}-{first + TURNS_PER_CONVERSATION - 1}"


@dataclass
class DecisionRecords:
    """One run's complete turns. The pipeline asks :meth:`turn` for each case update's own ``log_turn``."""

    run_id: str
    decider: MemoryGateway
    conversation: str  # the title of the conversation that the next turn goes to
    lines: dict[str, dict[str, Any]] = field(default_factory=dict)  # event id -> what its trace line gets
    turns: int = 0
    longest: int = 0  # characters of the longest turn's output, plan and metadata
    shortened: int = 0  # turns with something cut
    failed: int = 0  # turns logged as an arm's, because this module could not write them
    not_opened: int = 0  # new conversations that Meko did not open

    async def open(self) -> None:
        """Go on in the conversation of the next turn."""
        title = conversation_title(self.run_id, self.turns + 1)
        if await self.decider.start_conversation(title):
            self.conversation = title
        else:
            self.not_opened += 1

    def turn(
        self, memory: SharedMemory, case: Any, case_steps: tuple[Step, ...], t: int, cutoff: int,
        decision: Mapping[str, Any], memories: list[dict[str, Any]], observations: Sequence[Observation],
        patterns: Sequence[PatternMatch], independent: Sequence[str],
    ) -> tuple[list[dict[str, Any]], Callable[..., Awaitable[str | None]]]:  # fmt: skip
        """The update's recalled memories with their reasons, and what logs its turn in place of
        ``SharedMemory.log_turn``, with the same arguments."""
        own: int | None = None
        # A paid live run never fails on its explanation: without one an arm's turn is logged.
        with contextlib.suppress(Exception):
            memories, own = explain(memory, case.case_id, case.account_id, case_steps, t, memories)

        async def log_turn(
            seed: str, turn_input: Mapping[str, Any], output: Mapping[str, Any], reasoning: str,
            metadata: Mapping[str, Any] | None = None,
        ) -> str | None:  # fmt: skip
            more = self.lines[decision["event_id"]] = {
                "cutoff": cutoff, "step_up_at": STEP_UP_AT, "signals": list(turn_input["signals"]),
                "own_case_memories": own, "cut": [], "conversation": self.conversation,
            }  # fmt: skip
            seen: Corroboration | None = case.corroboration
            complete: dict[str, Any]
            try:
                if own is None:
                    raise ValueError("the recalled memories have no reasons")
                whole = from_trace({
                    **{key: decision[key] for key in ("case_id", "event_id", "score", "action")},
                    **(metadata or {}), "run_id": self.run_id, "decision_record": more,
                    "guard": {
                        "allows_block": output["guard_allows_block"], "independent_channels": independent,
                        "pattern_matches": [
                            {"pattern_id": p.pattern_id, "how": p.how, "evidence_ids": p.evidence_ids}
                            for p in patterns
                        ],
                    },
                    "observations": [o.model_dump(mode="json") for o in observations],
                    "corroboration": seen and {"evidence_ids": seen.evidence_ids,
                                               "matched_steps": seen.other_steps},
                    "evidence_ids": turn_input["evidence_ids"], "memories_used": memories,
                })  # fmt: skip
                kept = fit(whole)
                more["cut"] = kept["cut"]
                complete = {"plan": look_at(kept), "metadata": encode(kept)}
                text = render(kept)
                self.longest = max(self.longest, _length(kept))
                self.shortened += bool(kept["cut"])
            except Exception:  # as above
                self.failed += 1
                complete, text = {"metadata": metadata}, json.dumps(output, sort_keys=True)
            memory.turns += 1
            message_id = await self.decider.log_turn(
                json.dumps(turn_input, sort_keys=True), text, seed=seed, reasoning=reasoning, **complete
            )
            self.turns += 1
            if self.turns % TURNS_PER_CONVERSATION == 0:
                await self.open()
            return message_id

        return memories, log_turn

    def summary(self) -> dict[str, Any]:
        return {
            "turns": self.turns,
            "conversations_not_opened": self.not_opened,
            "longest_turn_chars": self.longest,
            "turns_shortened": self.shortened,
            "turns_not_complete": self.failed,
        }


async def open_records(
    run_id: str, memory: SharedMemory, gateways: Mapping[str, MemoryGateway], *, enabled: bool
) -> DecisionRecords | None:
    """The run's complete turns, or None when they are off."""
    if not enabled:
        return None
    if not memory.on:
        raise ValueError("complete decision turns need memory on")
    decider = gateways["decider"]
    # The title of the conversation that the gateway may have opened already, for a live run's probes.
    records = DecisionRecords(run_id, decider, f"{decider.agent_id} {decider.run_id or 'session'}")
    await records.open()
    return records


# ----- turns saved from Meko ------------------------------------------------------------------------------


def messages(saved: Any) -> list[dict[str, Any]]:
    """The turns in what a client saved: Meko's ``conversation_get`` answer (as it is, or still wrapped as
    ``{"result": "<json>"}``), a list of its messages, or one message."""
    if isinstance(saved, dict) and isinstance(saved.get("result"), str):
        saved = _mapping(saved["result"], "answer")
    if isinstance(saved, dict):
        saved = saved.get("messages", [saved] if "input" in saved else None)
    if not isinstance(saved, list) or not all(isinstance(m, dict) for m in saved):
        raise NotADecision("no turns: save the answer of conversation_get with include_messages=true")
    return saved


def differences(decision: Mapping[str, Any], line: Mapping[str, Any]) -> list[str]:
    """The fields in which a turn's decision is not the one of the run's own trace line."""
    if "decision_record" not in line:
        raise NotADecision("the trace is of a run without complete decision turns")
    own = fit(from_trace(line))
    return sorted(key for key in own.keys() | decision.keys() if own.get(key) != decision.get(key))
