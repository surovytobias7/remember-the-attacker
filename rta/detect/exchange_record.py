"""Opt-in: the complete decision turn of a detector in the exchange (docs/exchange.md, "The whole decision").

Off in every arm, in the count and in the demo; ``rta exchange --complete-turns`` turns it on
(``rta.detect.exchange_world.Plan.whole``). The turn is the one of ``rta.detect.decision_record``. This module
adds who taught the detector: for each pattern that counted, and for each that code refused because it was
withdrawn, the signer, the signed content's hash and the parents; every withdrawal of one of them; and what
the open case lost to a withdrawal. It is made after the score, the action and the guard are set, and nothing
reads it back into a run.

The names are the detector's own for the keys that it trusts, so ``pattern-1`` is one of its own. The key and
the hash say the same to everybody. All of it is a note of what code saw, and a turn is not signed: whoever
wants proof checks the pattern itself.

**The form** is the complete turn's: strings and lists of strings in the metadata, one row of ``key=value``
words for each pattern, parent, withdrawal and loss, and the same as text at the end of the output. No row
holds a customer, a device or a payee. What this module writes has a limit of its own (:data:`MAX_CHARS`),
beside the one of the complete turn.
"""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from rta.detect import decision_record
from rta.detect.decision_record import RECORD, DecisionRecords, NotADecision, _fields, _mapping, _row
from rta.detect.exchange import NOT_SEEN, REASONS, UNKNOWN_SIGNER, VALID, WITHDRAWN, Exchange, Ref
from rta.detect.meko_trace import MekoTrace, open_trace
from rta.memory.errors import MekoError
from rta.memory.reads import case_file_bytes, list_conversations, read_turns

if TYPE_CHECKING:
    from rta.detect.exchange_detector import ExchangeMemory
    from rta.memory import MemoryGateway

EXCHANGE = "rta-exchange/1"
MAX_CHARS = 5_000  # of this module's text and metadata together, beside the complete turn's own limit
# What fit() keeps, step by step: refused patterns, and parents for each pattern. None is all of them.
CUTS: tuple[tuple[int | None, int | None], ...] = ((None, None), (3, None), (3, 4), (0, 4), (0, 1))
# The metadata's lists, and what each of them is in :func:`part`'s answer.
_LISTS = {"signed_patterns": "patterns", "parents": "parents", "withdrawals": "withdrawals",
          "lost_patterns": "lost"}  # fmt: skip


# ----- what code saw ------------------------------------------------------------------------------


def _said(ref: Ref) -> dict[str, str]:
    return {"key": ref.signer, "run": ref.run, "number": ref.pattern_id, "sha256": ref.sha256}


def part(
    exchange: Exchange, counted: Sequence[str], recalled: Sequence[Mapping[str, Any]],
    lost: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:  # fmt: skip
    """Who taught the detector what its decision rests on. ``counted`` are the names of the patterns that
    count in the case, ``recalled`` the update's memories as the trace has them, ``lost`` the case's
    revisions."""
    refused = dict.fromkeys(
        str(m["pattern_id"]) for m in recalled if m["pack"] == "patterns" and m.get("rejected") == WITHDRAWN
    )
    found: dict[str, Any] = {
        "detector": {"name": exchange.name, "key": exchange.signer},
        "withdrawals_read": not exchange.unread,
        "patterns": [], "parents": [], "withdrawals": [], "lost": [], "cut": [],
    }  # fmt: skip
    withdrawals: dict[str, Mapping[str, Any]] = {}
    for name in dict.fromkeys((*counted, *refused)):
        ref, chain = exchange.ref(name), exchange.explain(name)
        found["patterns"].append(
            _known(pattern_id=name, counted=name in counted, signed_by=chain["signed_by"], **_said(ref),
                   feed_id=chain["confirmed_by"]["feed_id"], at=chain["confirmed_at"])
        )  # fmt: skip
        if "withdrawn" in chain:
            withdrawals[name] = chain["withdrawn"]
        for above, parent in zip(exchange.known[ref].parents, chain["derived_from"], strict=True):
            found["parents"].append(
                _known(of=name, pattern_id=parent["pattern_id"], signed_by=parent["signed_by"],
                       **_said(above), status=parent["status"])
            )  # fmt: skip
            if "withdrawn" in parent:
                withdrawals[parent["pattern_id"]] = parent["withdrawn"]
    for revision in lost:
        for pattern in revision["patterns"]:
            found["lost"].append(
                {"pattern_id": pattern["pattern_id"], "event_id": revision["event_id"],
                 "why": pattern["rejected"], "score_before": revision["score_before"],
                 "score": revision["score"]}
            )  # fmt: skip
            if "withdrawn" in pattern:
                withdrawals[pattern["pattern_id"]] = pattern["withdrawn"]
    found["withdrawals"] = [
        {"pattern_id": name, **{key: why[key] for key in ("by", "at", "reason")}}
        for name, why in withdrawals.items()
    ]
    return found


def _known(**fields: Any) -> dict[str, Any]:
    return {key: value for key, value in fields.items() if value is not None}


def _cut(said: Mapping[str, Any], refused: int | None, parents: int | None) -> dict[str, Any]:
    """``said`` with at most ``refused`` refused patterns, and ``parents`` parents for each pattern."""
    short, cut = dict(said), []
    if refused is not None:
        counted = [p for p in said["patterns"] if p["counted"]]
        others = [p for p in said["patterns"] if not p["counted"]]
        short["patterns"] = counted + others[:refused]
        if missing := len(others[refused:]):
            cut.append(f"{missing} withdrawn patterns that did not count")
    names = {p["pattern_id"] for p in short["patterns"]}
    above = [p for p in said["parents"] if p["of"] in names]
    if parents is not None:
        kept = [p for name in names for p in [q for q in above if q["of"] == name][:parents]]
        if missing := len(above) - len(kept):
            cut.append(f"{missing} parents")
        above = [p for p in above if p in kept]
    short["parents"] = above
    named = names | {p["pattern_id"] for p in (*above, *said["lost"])}
    short["withdrawals"] = [w for w in said["withdrawals"] if w["pattern_id"] in named]
    short["cut"] = cut
    return short


def fit(said: Mapping[str, Any], limit: int = MAX_CHARS) -> dict[str, Any]:
    """What a turn holds of it: all if it fits ``limit``, else after the first of ``CUTS`` that makes it fit,
    or after the last one. A pattern that counted is never left out."""
    for refused, parents in CUTS:
        short = _cut(said, refused, parents)
        if len(render(short)) + len(str(encode(short))) <= limit:
            break
    return short


# ----- for a program: the metadata ----------------------------------------------------------------


def encode(said: Mapping[str, Any]) -> dict[str, Any]:
    """Strings and lists of strings only (see ``rta.detect.decision_record``)."""
    metadata: dict[str, Any] = {
        "exchange": EXCHANGE,
        "detector": _row(**said["detector"]),
        "withdrawals_read": "yes" if said["withdrawals_read"] else "no",
        **{key: [_row(**row) for row in said[name]] for key, name in _LISTS.items()},
        "exchange_cut": list(said["cut"]),
    }
    return {key: value for key, value in metadata.items() if value != []}


def read_part(message: Mapping[str, Any]) -> dict[str, Any] | None:
    """What :func:`encode` wrote into a stored turn, or None for a turn of a detector outside the exchange.
    Raises ``NotADecision`` if it is damaged."""
    data = _mapping(message.get("metadata") or {}, "metadata")
    if data.get("exchange") != EXCHANGE:
        return None
    try:
        said: dict[str, Any] = {
            "detector": {key: _fields(data["detector"])[key] for key in ("name", "key")},
            "withdrawals_read": data["withdrawals_read"] == "yes",
            **{name: [_fields(row) for row in data.get(key, ())] for key, name in _LISTS.items()},
            "cut": list(data.get("exchange_cut", ())),
        }
        for pattern in said["patterns"]:
            pattern["counted"] = pattern["counted"] == "yes"
        for loss in said["lost"]:
            loss |= {key: int(loss[key]) for key in ("score_before", "score")}
        render(said)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise NotADecision(f"the turn's exchange record is damaged ({type(exc).__name__})") from None
    return said


# ----- for a person: the end of the output --------------------------------------------------------


def _withdrawal(why: Mapping[str, str]) -> str:
    reason = REASONS.get(why["reason"], why["reason"])
    return f"withdrawn by {why['by']} at {why['at']}, because {reason}"


def render(said: Mapping[str, Any]) -> str:
    """The text for a person, or nothing if no pattern of the exchange had a part in the decision."""
    taken = {w["pattern_id"]: _withdrawal(w) for w in said["withdrawals"]}
    status = {
        VALID: "still valid",
        NOT_SEEN: "never read here",
        UNKNOWN_SIGNER: "its signer is unknown",
    }
    lines = []
    for p in said["patterns"]:
        above = [
            f"{q['pattern_id']} of {q.get('signed_by', 'an unknown signer')}"
            f" ({taken.get(q['pattern_id']) or status.get(q['status'], q['status'])})"
            for q in said["parents"] if q["of"] == p["pattern_id"]
        ]  # fmt: skip
        lines.append(
            f"- {'COUNTED' if p['counted'] else 'not counted'}: {p['pattern_id']}, signed by"
            f" {p.get('signed_by', 'an unknown signer')} for its analyst's {p['feed_id']} of {p['at']},"
            f" content {p['sha256'][:12]}. Derived from {' and '.join(above) or 'no earlier pattern'}."
            + (f" It was {taken[p['pattern_id']]}." if p["pattern_id"] in taken else "")
        )
    for loss in said["lost"]:
        why = taken.get(loss["pattern_id"], loss["why"])
        lines.append(
            f"- this case lost {loss['pattern_id']} at {loss['event_id']}: {why}. Score"
            f" {loss['score_before']}, then {loss['score']}."
        )
    if not said["withdrawals_read"]:
        lines.append(
            "- The list of withdrawals could not be read, so no pattern recalled from Meko counts now."
        )
    if said["cut"]:
        lines.append(f"- Left out for length: {' and '.join(said['cut'])}.")
    if not lines:
        return ""
    return "\n".join([f"Who taught {said['detector']['name']}, by signatures that code checked:", *lines])


# ----- one run ------------------------------------------------------------------------------------


@dataclass
class _Decider:
    """The decider's gateway, whose turns also say who taught the detector."""

    gateway: MemoryGateway
    said: dict[str, Any] | None = None  # of the update whose turn comes next
    named: bool = False  # whether the last turn says it: a turn that is not complete does not

    def __getattr__(self, name: str) -> Any:
        return getattr(self.gateway, name)

    async def log_turn(self, turn_input: str, output: str, **more: Any) -> str | None:
        said, metadata = self.said, more.get("metadata") or {}
        self.named = said is not None and metadata.get("record") == RECORD
        if self.named and said is not None:
            more["metadata"] = {**metadata, **encode(said)}
            output = whole_text(output, said)
        return await self.gateway.log_turn(turn_input, output, **more)


def whole_text(text: str, said: Mapping[str, Any] | None) -> str:
    """The output of a turn in the exchange: the decision's text, then who taught the detector."""
    return "\n\n".join(filter(None, (text, said and render(said))))


@dataclass
class ExchangeRecords(DecisionRecords):
    """One detector's complete turns in the exchange. ``ExchangePipeline`` sets :attr:`revisions`."""

    revisions: Sequence[Mapping[str, Any]] = ()  # the open cases that lost a pattern, as the run finds them
    unsaid: int = 0  # turns without this module's part, because it could not be made
    more_cut: int = 0  # turns in which it was cut
    _naming: _Decider = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._naming = self.decider = _Decider(self.decider)  # type: ignore[assignment]

    def turn(
        self, memory: Any, case: Any, *more: Any
    ) -> tuple[list[dict[str, Any]], Callable[..., Awaitable[str | None]]]:
        memories, log_turn = super().turn(memory, case, *more)
        self._naming.said = None
        try:  # an explanation never fails a run
            own = [r for r in self.revisions if r["case_id"] == case.case_id]
            said = fit(part(memory.exchange, list(case.patterns), memories, own))
        except Exception:
            self.unsaid += 1
            return memories, log_turn
        self._naming.said = said
        self.more_cut += bool(said["cut"])

        async def log(*args: Any, **keywords: Any) -> str | None:
            try:
                return await log_turn(*args, **keywords)
            finally:
                if self._naming.named:  # the trace says what the turn says
                    self.lines[args[1]["event_id"]]["exchange"] = said
                else:
                    self.unsaid += 1

        return memories, log

    def summary(self) -> dict[str, Any]:
        more = {"turns_without_the_signers": self.unsaid, "signers_shortened": self.more_cut}
        return {**super().summary(), **more}


async def open_whole(memory: ExchangeMemory) -> tuple[ExchangeRecords, MekoTrace | None]:
    """What a detector needs to keep its whole decisions, as the live showcase does: the complete turns, in a
    conversation of their own, and a case file for each. ``ExchangePipeline`` takes both."""
    decider = memory.gateways["decider"]
    run_id = str(decider.run_id)
    records = ExchangeRecords(run_id, decider, f"{decider.agent_id} {run_id}")
    await records.open()
    return records, open_trace(run_id, memory.gateways, None, enabled=True)


# ----- read back from Meko ------------------------------------------------------------------------


@dataclass(frozen=True)
class Stored:
    """One decision as Meko holds it, read back from its turn and its case file."""

    text: str
    decision: Mapping[str, Any]
    exchange: Mapping[str, Any] | None
    case_file: bytes | None  # None if it was not stored or could not be read


async def stored(gateway: MemoryGateway, run_id: str, event_id: str) -> Stored | None:
    """The complete turn that a run logged at an event, and the case file that it names. None if there is
    none."""
    for conversation in await list_conversations(gateway) or ():
        for message in await read_turns(gateway, conversation) or ():
            try:
                decision = decision_record.read_turn(message)
            except NotADecision:
                continue
            if (decision["run_id"], decision["event_id"]) == (run_id, event_id):
                file, data = decision["case_file"], None
                with contextlib.suppress(MekoError):
                    data = await case_file_bytes(gateway, file["sha256"]) if file else None
                return Stored(str(message["output"]), decision, read_part(message), data)
    return None
