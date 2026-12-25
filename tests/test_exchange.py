"""Detectors that teach each other: signatures, lineage and withdrawals, one memory at a time
(``rta.detect.exchange``). ``tests/test_exchange_detector.py`` replays whole detectors."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from rta.config import load
from rta.detect import exchange as X
from rta.detect.behaviour import verified
from rta.detect.exchange import Exchange, ExchangeSettings, identity, new_key
from rta.detect.shared_patterns import SharedPatterns, canonical
from rta.memory import MemoryHit
from rta.memory.factory import FAKE_DATAPACKS

PACK = str(FAKE_DATAPACKS.patterns)
OTHER_PACK = str(FAKE_DATAPACKS.signals)
KEYS = {name: bytes([n]) * 32 for n, name in enumerate(("bank-a", "bank-b", "bank-c", "stranger"), 1)}
PUBLIC = {
    name: Ed25519PrivateKey.from_private_bytes(key).public_key().public_bytes_raw().hex()
    for name, key in KEYS.items()
}
TRUST = {name: PUBLIC[name] for name in ("bank-a", "bank-b", "bank-c")}
AT = 1_760_000_000
TEXT = "confirmed account takeover pattern"
STEPS = [
    ["support", ["sensitive_support"], 0],
    ["device", ["contact_change", "credential_change"], 60],
    ["login", ["new_device"], 60],
    ["transaction", ["new_payee"], 4000],
]
CONTENT: dict[str, Any] = {
    "pattern_id": "pattern-1",
    "signals": ["contact_change", "credential_change", "new_device", "new_payee", "sensitive_support"],
    "steps": STEPS,
}


def side(name: str, run: str | None = None, pack: str = PACK, trust: Mapping[str, str] = TRUST) -> Exchange:
    return Exchange(pack, run or f"{name}-run", "rta-decider", KEYS[name], {**trust, name: PUBLIC[name]})


def confirm(writer: Exchange, *parents: X.Ref, number: int = 1, at: int = AT) -> dict[str, Any]:
    writer.confirming = (at, parents)
    return writer.sign(f"confirmed-{number}", TEXT, {**CONTENT, "pattern_id": f"pattern-{number}"})


def hit(metadata: Mapping[str, Any], text: str = TEXT, source: str = "memory") -> MemoryHit:
    return MemoryHit("m", text, 1.0, metadata, source)


def why(reader: Exchange, metadata: Mapping[str, Any], **more: Any) -> Any:
    pattern, note = reader.rebuild(hit(metadata, **more), {})
    if note.get("rejected") != "too_few_steps":
        assert (pattern is None) == ("rejected" in note)
    return note.get("rejected")


def signed_by(name: str, content: str, domain: bytes = X.PATTERN_DOMAIN) -> str:
    return Ed25519PrivateKey.from_private_bytes(KEYS[name]).sign(domain + content.encode()).hex()


def resigned(metadata: Mapping[str, Any], name: str = "bank-a", **changes: Any) -> dict[str, Any]:
    """A content that no detector writes, with a valid signature all the same. None takes a field out."""
    content = {**json.loads(metadata["signed"]), **changes}
    text = canonical({k: v for k, v in content.items() if v is not None})
    return {**metadata, "signed": text, "signature": signed_by(name, text)}


# ----- a genuine pattern ---------------------------------------------------------------------------


def test_a_genuine_pattern_is_accepted_and_the_trace_says_who_signed_it() -> None:
    metadata = {**confirm(side("bank-a")), "rta_key": "confirmed-1:pattern-1", "meko_datapack_id": PACK}
    pattern, note = side("bank-b").rebuild(hit(metadata), {})
    assert pattern is not None
    assert pattern.pattern_id == "bank-a/bank-a-run/pattern-1"
    assert verified(pattern.steps)
    assert [[s.channel, sorted(s.signals), s.t] for s in pattern.steps] == STEPS
    assert note == {
        "pattern_id": "bank-a/bank-a-run/pattern-1",
        "signed_by": "bank-a",
        "confirmed_by": {"agent": "rta-decider", "run": "bank-a-run", "feed_id": "confirmed-1"},
        "confirmed_at": "2025-10-09T08:53:20Z",
        "derived_from": [],
    }


def test_the_name_in_the_trace_is_the_readers_and_not_what_the_memory_claims() -> None:
    writer = side("bank-c", run="bank-a", trust={})
    reader = side("bank-b", trust={"the-new-one": PUBLIC["bank-c"], "bank-a": PUBLIC["bank-a"]})
    pattern, note = reader.rebuild(hit(confirm(writer)), {})
    assert pattern is not None
    assert (pattern.pattern_id, note["signed_by"]) == ("the-new-one/bank-a/pattern-1", "the-new-one")


def test_a_detector_keeps_its_own_name_for_its_own_patterns() -> None:
    writer = side("bank-a")
    metadata = confirm(writer)
    assert writer.rebuild(hit(metadata), {})[0].pattern_id == "pattern-1"  # type: ignore[union-attr]
    restarted = side("bank-a", run="second-run")
    assert restarted.rebuild(hit(metadata), {})[0].pattern_id == "bank-a/bank-a-run/pattern-1"  # type: ignore[union-attr]


def test_two_patterns_never_share_a_name() -> None:
    """A detector that restarts under its old run id counts from pattern-1 again."""
    before, after, reader = confirm(side("bank-a")), confirm(side("bank-a"), at=AT + 5), side("bank-b")
    names = [reader.rebuild(hit(m), {})[0].pattern_id for m in (before, after, before)]  # type: ignore[union-attr]
    assert names[0] == names[2] != names[1]
    assert names[1].startswith(names[0] + "#")


# ----- what is rejected ----------------------------------------------------------------------------

GENUINE = confirm(side("bank-a"))
HMAC = SharedPatterns(PACK, "one", "rta-decider", b"k" * 32).sign("confirmed-1", TEXT, CONTENT)


@pytest.mark.parametrize(
    ("metadata", "reason"),
    [
        ({}, "not_a_pattern"),
        ({"case_id": "case-0001"}, "not_a_pattern"),
        (CONTENT, "unsigned"),
        ({k: v for k, v in GENUINE.items() if k != "signature"}, "unsigned"),
        ({k: v for k, v in GENUINE.items() if k != "signer"}, "unsigned"),
        (HMAC, "unsigned"),  # the other mode's signature names no signer
        (confirm(side("stranger")), "unknown_signer"),
        ({**GENUINE, "signer": PUBLIC["stranger"]}, "unknown_signer"),
        ({**GENUINE, "signer": PUBLIC["bank-b"]}, "bad_signature"),
        ({**GENUINE, "signature": "0" * 128}, "bad_signature"),
        ({**GENUINE, "signed": GENUINE["signed"].replace("4000", "9000")}, "bad_signature"),
        ({**GENUINE, "signature": signed_by("bank-b", GENUINE["signed"])}, "bad_signature"),
        ({**GENUINE, "signature": signed_by("bank-a", GENUINE["signed"], b"")}, "bad_signature"),
        ({**GENUINE, "signature": GENUINE["signature"].upper()}, "malformed: signature"),
        ({**GENUINE, "signature": 7}, "malformed: signature"),
        ({**GENUINE, "signer": "bank-a"}, "malformed: signer"),
        ({**GENUINE, "signed": json.loads(GENUINE["signed"])}, "malformed: content"),
        ({**GENUINE, "signed": "[" * 20_000}, "malformed: content"),
        ({**GENUINE, "pattern_id": "pattern-2"}, "malformed: pattern_id"),
        (confirm(side("bank-a", pack=OTHER_PACK)), "other_datapack"),
        (resigned(GENUINE, steps=STEPS[:3]), "malformed: signals"),
        (resigned(GENUINE, steps=[], signals=[]), "too_few_steps"),
    ],
)
def test_what_nobody_vouches_for_is_rejected_by_name(metadata: Mapping[str, Any], reason: str) -> None:
    assert why(side("bank-b"), GENUINE) is None  # the control
    assert why(side("bank-b"), metadata) == reason


def test_a_changed_text_and_a_knowledge_base_passage_are_rejected() -> None:
    assert why(side("bank-b"), GENUINE, text=TEXT + ".") == "text_changed"
    assert why(side("bank-b"), GENUINE, source="knowledge_base") == "not_a_pattern"


REF = {"pattern_id": "pattern-3", "run": "r", "sha256": "a" * 64, "signer": PUBLIC["bank-b"]}


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"extra": 1}, "malformed: fields"),
        ({"at": None}, "malformed: fields"),
        ({"at": -1}, "malformed: at"),
        ({"at": True}, "malformed: at"),
        ({"at": 1e9}, "malformed: at"),
        ({"at": X.MAX_TIME + 1}, "malformed: at"),
        ({"signer": "bank-a"}, "malformed: signer"),
        ({"signer": PUBLIC["bank-b"]}, "malformed: signer"),  # the content and the envelope disagree
        ({"derived_from": {}}, "malformed: derived_from"),
        ({"derived_from": ["pattern-3"]}, "malformed: derived_from"),
        ({"derived_from": [{**REF, "note": "x"}]}, "malformed: derived_from"),
        ({"derived_from": [{**REF, "sha256": "A" * 64}]}, "malformed: derived_from"),
        ({"derived_from": [{**REF, "run": "a customer's words"}]}, "malformed: derived_from"),
        ({"derived_from": [REF, REF]}, "malformed: derived_from"),
        (
            {"derived_from": [{**REF, "pattern_id": f"pattern-{n}"} for n in range(1, X.MAX_PARENTS + 2)]},
            "malformed: derived_from",
        ),
        ({"feed_id": 1}, "malformed: feed_id"),
        ({"steps": [*STEPS, ["login", ["new_device"], 3999]]}, "malformed: steps"),
    ],
)
def test_a_signed_content_is_checked_strictly(changes: dict[str, Any], reason: str) -> None:
    assert why(side("bank-b"), resigned(GENUINE)) is None
    assert why(side("bank-b"), resigned(GENUINE, derived_from=[REF])) is None
    assert why(side("bank-b"), resigned(GENUINE, **changes)) == reason


def test_a_detector_that_is_no_longer_trusted_is_cut_off_alone() -> None:
    reader, from_c = side("bank-b"), confirm(side("bank-c"))
    assert why(reader, from_c) is None
    reader.distrust("bank-c")
    assert why(reader, from_c) == "unknown_signer"
    assert reader.standing("bank-c/bank-c-run/pattern-1") == "unknown_signer"
    assert why(reader, GENUINE) is None
    for name in ("bank-b", "bank-c", "nobody"):
        with pytest.raises(ValueError, match="only another trusted detector"):
            reader.distrust(name)


# ----- lineage ------------------------------------------------------------------------------------


def lineage(reader: Exchange, metadata: Mapping[str, Any]) -> list[dict[str, Any]]:
    pattern, note = reader.rebuild(hit(metadata), {})
    assert pattern is not None  # a derived pattern stands on its own confirmation
    return note["derived_from"]


def test_a_derived_pattern_names_its_parent_and_stays_valid_without_it() -> None:
    a, b, c = side("bank-a"), side("bank-b"), side("bank-c")
    parent = confirm(a)
    b.rebuild(hit(parent), {})
    child = confirm(b, b.ref("bank-a/bank-a-run/pattern-1"))

    seen_by_a = [{"pattern_id": "pattern-1", "signed_by": "bank-a", "status": "valid"}]
    assert lineage(a, child) == seen_by_a
    named = {"pattern_id": "bank-a/bank-a-run/pattern-1", "signed_by": "bank-a"}
    assert lineage(c, child) == [{**named, "status": "not_seen"}]
    c.rebuild(hit(parent), {})
    assert lineage(c, child) == [{**named, "status": "valid"}]

    _, statement = a.withdraw("confirmed-1", AT + 60, "genuine_customer")
    c.read([statement])
    [after] = lineage(c, child)
    assert after["status"] == "withdrawn"
    assert after["withdrawn"] == {
        "at": "2025-10-09T08:54:20Z", "by": "bank-a", "agent": "rta-decider", "run": "bank-a-run",
        "reason": "genuine_customer",
    }  # fmt: skip
    assert why(c, parent) == "withdrawn"


def test_a_parent_that_does_not_exist_is_said_and_takes_nothing_from_the_pattern() -> None:
    invented = X.Ref(PUBLIC["bank-a"], "bank-a-run", "pattern-7", "b" * 64)
    stranger = X.Ref(PUBLIC["stranger"], "r", "pattern-1", "c" * 64)
    found = lineage(side("bank-c"), confirm(side("bank-b"), invented, stranger))
    assert [(p["pattern_id"], p["signed_by"], p["status"]) for p in found] == [
        ("bank-a/bank-a-run/pattern-7", "bank-a", "not_seen"),
        ("unknown/r/pattern-1", None, "unknown_signer"),
    ]


# ----- withdrawals --------------------------------------------------------------------------------


def taken_back(writer: Exchange | None = None) -> tuple[Exchange, dict[str, Any], str]:
    writer = writer or side("bank-a")
    metadata = confirm(writer)
    return writer, metadata, writer.withdraw("confirmed-1", AT + 60, "genuine_customer")[1]


def test_a_withdrawn_pattern_is_rejected_also_when_a_copy_is_planted_again() -> None:
    writer, metadata, statement = taken_back()
    reader = side("bank-b")
    assert why(reader, metadata) is None
    reader.read(["another memory", statement])
    for detector in (reader, writer):
        pattern, note = detector.rebuild(hit(dict(metadata)), {})
        assert pattern is None
        assert note["rejected"] == "withdrawn"
        assert (note["withdrawn"]["by"], note["withdrawn"]["reason"]) == ("bank-a", "genuine_customer")
    assert not reader.refused


def test_a_withdrawal_may_arrive_before_the_pattern() -> None:
    _, metadata, statement = taken_back()
    reader = side("bank-b")
    reader.read([statement])
    assert why(reader, metadata) == "withdrawn"


def test_a_withdrawal_once_read_is_remembered_and_a_new_detector_does_not_know_it() -> None:
    """What is not covered: somebody deletes the withdrawal before a detector has read it."""
    _, metadata, statement = taken_back()
    reader = side("bank-b")
    reader.read([statement])
    reader.read([])
    assert why(reader, metadata) == "withdrawn"
    new = side("bank-b", run="later")
    new.read([])
    assert why(new, metadata) is None


def test_only_the_withdrawn_pattern_is_withdrawn() -> None:
    writer = side("bank-a")
    first, second = confirm(writer, number=1), confirm(writer, number=2)
    ref, statement = writer.withdraw("confirmed-2", AT + 60, "wrong_events")
    assert ref == writer.ref("pattern-2")
    reader = side("bank-b")
    reader.read([statement])
    assert [why(reader, m) for m in (first, second)] == [None, "withdrawn"]


def withdrawal_by(name: str, **changes: Any) -> str:
    """``bank-a``'s withdrawal with other fields, validly signed by ``name``."""
    content = {**json.loads(taken_back()[2].split(" ", 2)[2]), "signer": PUBLIC[name], **changes}
    text = canonical({k: v for k, v in content.items() if v is not None})
    return f"{X.WITHDRAWAL} {signed_by(name, text, X.WITHDRAWAL_DOMAIN)} {text}"


STATEMENT = taken_back()[2]
A_REF = json.loads(STATEMENT.split(" ", 2)[2])["pattern"]


@pytest.mark.parametrize(
    ("statement", "reason"),
    [
        (withdrawal_by("bank-b"), "not_its_signer"),
        (withdrawal_by("stranger"), "unknown_signer"),
        (withdrawal_by("stranger", signer=PUBLIC["bank-a"]), "bad_signature"),
        (STATEMENT.replace("genuine_customer", "wrong_events"), "bad_signature"),
        (withdrawal_by("bank-a", datapack=OTHER_PACK), "other_datapack"),
        (withdrawal_by("bank-a", reason="Mrs Smith called"), "malformed: reason"),
        (withdrawal_by("bank-a", reason=["genuine_customer"]), "malformed: reason"),
        (withdrawal_by("bank-a", at="now"), "malformed: at"),
        (withdrawal_by("bank-a", run="a b"), "malformed: run"),
        (withdrawal_by("bank-a", more=1), "malformed: fields"),
        (withdrawal_by("bank-a", pattern={**A_REF, "sha256": "x"}), "malformed: pattern"),
        (withdrawal_by("bank-a", pattern=None), "malformed: fields"),
        (X.WITHDRAWAL, "malformed: content"),
        (X.WITHDRAWAL + " " + "0" * 128 + " {}", "malformed: fields"),
        (X.WITHDRAWAL + " " + "0" * 128 + " " + "[" * 20_000, "malformed: content"),
        (X.WITHDRAWAL + " " + "0" * 128 + " " + "[" * 5_000, "malformed: content"),
        (X.WITHDRAWAL + "x" + STATEMENT.removeprefix(X.WITHDRAWAL), "malformed: content"),
        (X.WITHDRAWAL + " \ud800 \ud800", "malformed: content"),
    ],
)
def test_a_withdrawal_that_its_signer_did_not_make_has_no_effect(statement: str, reason: str) -> None:
    reader = side("bank-b")
    reader.read([statement, statement])
    assert dict(reader.refused) == {reason: 1}  # counted once, however often it is listed
    assert why(reader, GENUINE) is None
    reader.read([withdrawal_by("bank-a")])  # the control
    assert why(reader, GENUINE) == "withdrawn"


def test_a_signature_on_a_pattern_is_not_one_on_a_withdrawal() -> None:
    content = STATEMENT.split(" ", 2)[2]
    reader = side("bank-b")
    reader.read([f"{X.WITHDRAWAL} {signed_by('bank-a', content)} {content}"])
    assert dict(reader.refused) == {"bad_signature": 1}


def test_while_the_withdrawals_cannot_be_read_nothing_recalled_counts() -> None:
    reader = side("bank-b")
    reader.read(None)
    assert why(reader, GENUINE) == "withdrawals_unread"
    reader.read([])
    assert why(reader, GENUINE) is None
    own = side("bank-a")
    confirm(own)
    own.read(None)
    assert own.standing("pattern-1") == "withdrawals_unread"
    assert own.standing("pattern-1", "indicator") is None  # an exact match rests on this process


def test_a_restarted_detector_can_withdraw_what_its_earlier_run_signed_and_it_has_read() -> None:
    restarted = side("bank-a", run="later")
    args = ("confirmed-1", AT + 60, "genuine_customer", "bank-a-run")
    with pytest.raises(ValueError, match="knows no pattern that it signed"):
        restarted.withdraw(*args)
    assert why(restarted, GENUINE) is None
    _, statement = restarted.withdraw(*args)
    reader = side("bank-b")
    reader.read([statement])
    assert why(reader, GENUINE) == "withdrawn"
    assert not restarted.refused


def test_a_detector_withdraws_its_own_confirmations_only_and_with_a_fixed_reason() -> None:
    reader = side("bank-b")
    assert why(reader, GENUINE) is None
    with pytest.raises(ValueError, match="knows no pattern that it signed"):
        reader.withdraw("confirmed-1", AT, "genuine_customer")
    with pytest.raises(ValueError, match="knows no pattern that it signed"):
        reader.withdraw("confirmed-1", AT, "genuine_customer", "bank-a-run")
    writer = side("bank-a")
    confirm(writer)
    with pytest.raises(ValueError, match="reason is one of genuine_customer, wrong_events"):
        writer.withdraw("confirmed-1", AT, "Mrs Smith called")
    with pytest.raises(ValueError, match="cannot be signed: malformed: at"):
        writer.withdraw("confirmed-1", -1, "genuine_customer")
    assert not writer.withdrawn


# ----- keys and settings --------------------------------------------------------------------------


def test_a_pattern_is_signed_for_a_confirmation_only_and_never_if_nobody_would_read_it() -> None:
    writer = side("bank-a")
    with pytest.raises(ValueError, match="for a confirmation only"):
        writer.sign("confirmed-1", TEXT, CONTENT)
    writer.confirming = (AT, ())
    with pytest.raises(ValueError, match="cannot be signed: feed_id"):
        writer.sign("a feed id with spaces", TEXT, CONTENT)
    assert not writer.known


def test_the_identity_comes_from_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="RTA_EXCHANGE_KEY and RTA_EXCHANGE_TRUST"):
        identity()
    key, public = new_key()
    monkeypatch.setenv("RTA_EXCHANGE_KEY", key.hex())
    monkeypatch.setenv("RTA_EXCHANGE_TRUST", f"bank-a={public}, bank-b={PUBLIC['bank-b']}")
    assert identity() == (key, {"bank-a": public, "bank-b": PUBLIC["bank-b"]})
    assert Exchange(PACK, "r", "rta-decider", *identity()).name == "bank-a"
    assert key.hex() not in repr(load(ExchangeSettings)) + repr(Exchange(PACK, "r", "a", *identity()))
    monkeypatch.setenv("RTA_EXCHANGE_TRUST", f"bank-a={public},bank-a={PUBLIC['bank-b']}")
    with pytest.raises(ValueError, match="one detector twice"):
        identity()
    monkeypatch.setenv("RTA_EXCHANGE_KEY", "tooshort")
    with pytest.raises(ValueError, match="64 hexadecimal digits") as refused:
        identity()
    assert "tooshort" not in str(refused.value)


@pytest.mark.parametrize(
    ("trust", "message"),
    [
        ({}, "must hold this detector's own"),
        ({"bank-b": PUBLIC["bank-b"]}, "must hold this detector's own"),
        ({"bank-a": PUBLIC["bank-a"], "again": PUBLIC["bank-a"]}, "one public key has two names"),
        ({"bank a": PUBLIC["bank-a"]}, "a name and a public key"),
        ({"bank-a": PUBLIC["bank-a"].upper()}, "a name and a public key"),
    ],
)
def test_the_trusted_keys_are_checked_at_once(trust: Mapping[str, str], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Exchange(PACK, "r", "rta-decider", KEYS["bank-a"], trust)


def test_a_run_id_that_no_pattern_could_name_is_refused_at_once() -> None:
    with pytest.raises(ValueError, match="the run id needs"):
        side("bank-a", run="my run")


def test_a_ref_is_what_the_content_holds() -> None:
    writer = side("bank-a")
    metadata = confirm(writer, X.Ref(**REF))
    assert json.loads(metadata["signed"])["derived_from"] == [REF]
    assert asdict(X.Ref(**REF)) == REF
