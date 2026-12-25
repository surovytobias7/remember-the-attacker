"""Opt-in: what a person decided about a case of the review list, signed, in Meko (docs/exchange.md, "A person
decides").

The review list (``rta.detect.exchange_review``) advises and releases nobody. Here a person decides, as
advised or otherwise, and the bank keeps it as a decision turn of its own (:func:`log`). The turn holds a
statement signed with the bank's key: the case, the detector's run, the decisions concerned, the withdrawn
pattern by its hash, the advice, the decision, why in a fixed word, and the time. It names no customer and no
identifier. **The bank's key signs, not the person's**: it says that the bank decided this, not who at the
bank.

**It changes no detector.** Nothing reads it back into a run: no score, no case and no later decision depends
on it. Meko makes memories from a turn's input, so the input is one fixed sentence that names nothing.
Carrying a decision out is the work of the bank's own case system, which is not built here.

**Reading back** (:func:`read`) takes no turn's word for anything. A statement counts for a bank only if the
bank's key signed exactly this content for this datapack, the pattern was withdrawn, and the case and its
decisions are in the bank's own case list. Of two on one case the later one counts. Every other turn that says
it is such a decision is named with the reason and does not count, except another bank's own on its own cases,
which is that bank's to read and is passed over.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from rta.detect import exchange_review as R
from rta.detect.decision_record import _mapping
from rta.detect.exchange import (
    _HEX,
    _ID,
    BAD_SIGNATURE,
    MALFORMED,
    OTHER_DATAPACK,
    UNKNOWN_SIGNER,
    UNSIGNED,
    Exchange,
    Ref,
    _bounded,
    _check,
    _exact,
    _form,
    _is_signature,
    _is_time,
    _iso,
    _Malformed,
    _ref,
    _sha256,
    _signed_by,
    canonical,
)
from rta.memory import MemoryGateway

RECORD = "rta-person-decision/1"  # the turn's metadata say what it is
DOMAIN = (
    b"remember-the-attacker/exchange-decision/v1\n"  # signed in front of the content, as the exchange does
)
INPUT = "A person at the bank decided about a case of the review list."

# What a person can decide (to ...), and what the list can advise.
RELEASE, PROOF, HOLD, KEEP, LOOK = "release", "release_with_proof", "hold", "keep", "look_again"
DECISIONS = {
    RELEASE: "release the customer",
    PROOF: "release, and ask for one more proof",
    HOLD: "lower it to a hold",
    KEEP: "keep it as it is",
}
ADVICE = {R.RELEASE: RELEASE, R.PROOF: PROOF, R.LOWER: HOLD, R.KEEP: KEEP, R.LOOK: LOOK}

# Why, in a fixed word, because free text could name a customer. The word follows from the other two.
ADVISED, HARMLESS, ENOUGH = "as_advised", "other_signs_harmless", "other_signs_enough"
REASONS = {
    ADVISED: "as the list advised",
    HARMLESS: "the person finds the other signs harmless",
    ENOUGH: "the person finds the other signs enough",
}

# Why a turn does not count, beside the exchange's own reasons.
NOT_ITS_BANK, NOT_WITHDRAWN, NOT_ITS_CASE = "not_its_bank", "not_withdrawn", "not_its_case"
COPY, REPLACED, TWO = "copy", "replaced", "two_decisions"
WHY_NOT = {
    UNSIGNED: "it carries no signature",
    BAD_SIGNATURE: "its signature is not one of this content: it was changed, or signed with another key",
    UNKNOWN_SIGNER: "it is signed with a key that this bank does not trust",
    OTHER_DATAPACK: "it was signed for another datapack",
    NOT_ITS_BANK: "another bank signed it, and only a bank's own key decides about its cases",
    NOT_WITHDRAWN: "the pattern that it names is not withdrawn",
    NOT_ITS_CASE: "its case and decisions are not in the bank's own case list",
    COPY: "it is a copy of a decision that already counts",
    REPLACED: "the bank decided again about this case later",
    TWO: "the bank signed two different decisions on this case for the same time",
}

_ISO = re.compile(r"20\d\d-(?:0[1-9]|1[0-2])-\d\dT\d\d:\d\d:\d\dZ", re.ASCII)
_FIELDS = {"advice", "at", "case_id", "datapack", "decision", "events", "pattern", "reason", "run", "signer"}


def reason_for(advice: str, decision: str) -> str:
    """Why a person decided so: as advised, or how they see the signs that the pattern has no part in."""
    if decision == advice:
        return ADVISED
    return ENOUGH if decision == KEEP else HARMLESS


@dataclass(frozen=True)
class Decided:
    """A decision that counts."""

    turn: str  # the message id in Meko
    case_id: str
    run: str
    events: tuple[str, ...]  # the detector's decisions that it is about
    pattern: Ref  # the withdrawn one
    advice: str
    decision: str
    reason: str
    at: str


@dataclass(frozen=True)
class Found:
    """What Meko holds of one bank's decisions."""

    counted: tuple[Decided, ...]
    refused: tuple[tuple[str, str], ...]  # the turn's message id, and why it does not count


# ----- writing ------------------------------------------------------------------------------------


def sign(exchange: Exchange, row: R.Row, pattern: Ref, decision: str, at: int) -> tuple[str, str]:
    """The statement on one case of the list, and the bank's signature. ``pattern`` is the withdrawn pattern
    for which the case is on the list, ``at`` the time in epoch seconds."""
    if row.advice not in ADVICE or decision not in DECISIONS:
        raise ValueError(f"a person decides one of {', '.join(DECISIONS)}, on a case with something to undo")
    if pattern not in exchange.withdrawn:
        raise ValueError("a person decides only about a pattern that is withdrawn")
    advice = ADVICE[row.advice]
    content = canonical(
        {
            "advice": advice,
            "at": at,
            "case_id": row.case_id,
            "datapack": exchange.datapack,
            "decision": decision,
            "events": sorted({look.event_id for look in row.looks}),
            "pattern": asdict(pattern),
            "reason": reason_for(advice, decision),
            "run": exchange.run,
            "signer": exchange.signer,
        }
    )
    try:
        _parse(content)
    except _Malformed as exc:  # never write what nobody would read
        raise ValueError(f"this decision cannot be signed: {exc}") from None
    return content, Ed25519PrivateKey.from_private_bytes(exchange.key).sign(DOMAIN + content.encode()).hex()


async def log(gateway: MemoryGateway, content: str, signature: str) -> str | None:
    """Keep a signed statement as a turn: its message id, or None if Meko took none. The same statement is
    stored once, however often it is logged."""
    metadata = {"record": RECORD, "signed": content, "signature": signature}
    text = render(_decided("", _exact(content)))
    return await gateway.log_turn(INPUT, text, seed=f"decision:{_sha256(content)}", metadata=metadata)


def render(one: Decided) -> str:
    """The turn's output, for a person who reads it in Meko."""
    return (
        f"A person decided to {DECISIONS[one.decision]}. Case {one.case_id} of run {one.run}, decisions"
        f" {', '.join(one.events)}. It is on the list for the withdrawn {one.pattern.pattern_id} of run"
        f" {one.pattern.run} (content {one.pattern.sha256[:12]}). The list advised:"
        f" {DECISIONS.get(one.advice, 'look again')}. Why: {REASONS[one.reason]}. {one.at}. Signed with the"
        " bank's key, not the person's. No detector reads this."
    )


# ----- reading ------------------------------------------------------------------------------------


def _parse(content: Any) -> dict[str, Any]:
    """The content, if it is exactly what :func:`sign` writes; else raises ``_Malformed``."""
    _bounded(content)
    said = _exact(content)
    _check("fields", said.keys() == _FIELDS)
    _check("signer", _form(_HEX, said["signer"]))
    for name in ("case_id", "datapack", "run"):
        _check(name, _form(_ID, said[name]))
    _check("at", _is_time(said["at"]))
    events = said["events"]
    _check("events", isinstance(events, list) and events and all(_form(_ID, e) for e in events))
    _check("events", events == sorted(set(events)))
    _ref(said["pattern"])
    advice, decision = said["advice"], said["decision"]
    _check("advice", isinstance(advice, str) and advice in ADVICE.values())
    _check("decision", isinstance(decision, str) and decision in DECISIONS)
    _check("reason", said["reason"] == reason_for(advice, decision))
    return said


def _decided(turn: str, said: Mapping[str, Any]) -> Decided:
    return Decided(
        turn, said["case_id"], said["run"], tuple(said["events"]), _ref(said["pattern"]), said["advice"],
        said["decision"], said["reason"], _iso(said["at"]),
    )  # fmt: skip


def _claims(message: Mapping[str, Any]) -> tuple[bool, dict[str, Any]]:
    """Whether a stored turn says that it is a person's decision, and its metadata. A stranger's turn may hold
    anything, and must not take another one with it."""
    try:
        metadata = _mapping(message.get("metadata") or {}, "metadata")
    except Exception:  # also a RecursionError
        metadata = {}
    record = metadata.get("record")
    return message.get("input") == INPUT or (isinstance(record, str) and record == RECORD), metadata


def _refusal(
    metadata: Mapping[str, Any], exchange: Exchange, withdrawn: Collection[Ref], own: Mapping[str, R.Own],
    runs: Collection[str],
) -> tuple[str | None, dict[str, Any] | None]:  # fmt: skip
    """Why a turn does not count, or None and what it says. (None, None): it is another bank's own."""
    content, signature = metadata.get("signed"), metadata.get("signature")
    if content is None or signature is None:
        return UNSIGNED, None
    try:
        _check("signature", _is_signature(signature))
        _bounded(content)
        signer = _exact(content).get("signer")
        _check("signer", _form(_HEX, signer))
        if signer not in exchange._trusted:
            return UNKNOWN_SIGNER, None
        if not _signed_by(str(signer), signature, DOMAIN, content):
            return BAD_SIGNATURE, None
        said = _parse(content)
    except _Malformed as exc:
        return f"{MALFORMED}: {exc}", None
    if said["datapack"] != exchange.datapack:
        return OTHER_DATAPACK, None
    if signer != exchange.signer:
        return (NOT_ITS_BANK, None) if said["run"] in runs else (None, None)
    if _ref(said["pattern"]) not in withdrawn:
        return NOT_WITHDRAWN, None
    cases = {own[e].case_id if e in own else None for e in said["events"]}
    if said["run"] not in runs or cases != {said["case_id"]}:
        return NOT_ITS_CASE, None
    return None, said


def read(
    turns: Iterable[Mapping[str, Any]], exchange: Exchange, withdrawn: Collection[Ref],
    own: Mapping[str, R.Own], runs: Collection[str],
) -> Found:  # fmt: skip
    """The decisions of ``exchange``'s bank among all turns of the datapack, and those that do not count.
    ``withdrawn`` are the withdrawals read from Meko, ``own`` and ``runs`` the bank's case list and its
    detector's run ids, as for the review."""
    refused: list[tuple[str, str]] = []
    cases: dict[tuple[str, str], dict[str, Decided]] = {}  # each case's statements by their content
    for message in turns:
        claims, metadata = _claims(message)
        if not claims:
            continue
        turn = str(message.get("message_id"))
        why, said = _refusal(metadata, exchange, withdrawn, own, runs)
        if why is not None:
            refused.append((turn, why))
        elif said is not None:
            mine = cases.setdefault((said["run"], said["case_id"]), {})
            if metadata["signed"] in mine:
                refused.append((turn, COPY))
            else:
                mine[metadata["signed"]] = _decided(turn, said)
    counted = []
    for mine in cases.values():
        last = max(one.at for one in mine.values())
        latest = [one for one in mine.values() if one.at == last]
        counted += latest if len(latest) == 1 else []
        refused += [(one.turn, TWO) for one in latest if len(latest) > 1]
        refused += [(one.turn, REPLACED) for one in mine.values() if one.at != last]
    return Found(tuple(sorted(counted, key=lambda one: one.at)), tuple(refused))


# ----- the whole life of a case -------------------------------------------------------------------


@dataclass(frozen=True)
class Taught:
    """Who taught the detector the withdrawn pattern, as the turn of the decision says it."""

    feed_id: str  # the analyst's confirmation
    at: str


def taught(turns: Sequence[Mapping[str, Any]], event_id: str, run: str, pattern: Ref) -> Taught | None:
    """Whose confirmation the pattern came from, read from the turn of the decision ``event_id``, or None if
    no turn says it."""
    for message in turns:
        turn = R._read(message)
        if turn is None or (turn.event_id, turn.run) != (event_id, run) or not turn.counted:
            continue
        part = R.read_part(message) or {"patterns": ()}
        for row in part["patterns"]:
            feed_id, at = row.get("feed_id"), row.get("at")
            if R._ref_of(row) == pattern and _form(_ID, feed_id) and _form(_ISO, at):
                return Taught(str(feed_id), str(at))
    return None
