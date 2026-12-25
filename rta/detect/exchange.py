"""Opt-in: detectors that teach each other, with signed lineage and withdrawals (docs/exchange.md).

A second mode beside ``rta.detect.shared_patterns``, off in every arm. This module signs, reads and explains;
``rta.detect.exchange_detector`` puts it into a detector. What differs from the shared patterns:

- **One Ed25519 key pair per detector.** The private key stays with its detector. The public keys that a
  detector trusts are its own configuration (:data:`TRUST_SETTING`), never read from Meko. So a signature
  says which detector signed, and one detector can be cut off alone (:meth:`Exchange.distrust`). The name in
  a trace is the one that the reader's configuration gives the key, never one that a memory claims.
- **Lineage.** The signed content names its parents: the patterns that counted in the confirmed case, each
  by its signer, run, number and the hash of its signed content. It is a statement of the signer. A pattern
  stands on its own confirmation, so it stays valid whatever becomes of a parent; the trace says what did.
- **Withdrawal.** The signer of a pattern can take it back with a signed statement. It is the *text* of a
  memory in the patterns datapack, because a listing of a datapack (``memory_get_all``) returns ids and texts
  only. It names the hash of the signed content, so every copy of the pattern is withdrawn, whenever it is
  planted, and a statement may be read before the pattern is.

The strict form of a pattern, the canonical JSON and most reasons for rejection are those of the shared
patterns. The match against a case, the weights and the cutoffs are the frozen ones.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import Field, SecretStr

from rta.config import RtaSettings, load
from rta.detect.behaviour import Step, verified
from rta.detect.memory import Pattern
from rta.detect.shared_patterns import (
    _FORMS,
    _HEX,
    _ID,
    BAD_SIGNATURE,
    MALFORMED,
    NOT_A_PATTERN,
    OTHER_DATAPACK,
    TEXT_CHANGED,
    TOO_FEW_STEPS,
    UNSIGNED,
    _bounded,
    _check,
    _Malformed,
    _parse,
    _sha256,
    canonical,
)
from rta.memory import MemoryHit

KEY_SETTING, TRUST_SETTING = "RTA_EXCHANGE_KEY", "RTA_EXCHANGE_TRUST"
# Signed in front of the content, so a signature on one kind of statement is never one on the other.
PATTERN_DOMAIN = b"remember-the-attacker/exchange-pattern/v1\n"
WITHDRAWAL_DOMAIN = b"remember-the-attacker/exchange-withdrawal/v1\n"
WITHDRAWAL = "rta-withdrawn-pattern/v1"  # the first word of a withdrawal's text

# Why a pattern does not count, beside the reasons of the shared patterns.
UNKNOWN_SIGNER = "unknown_signer"  # signed with a key that this detector does not trust, or no longer
WITHDRAWN = "withdrawn"  # its signer took it back
UNREAD = "withdrawals_unread"  # the withdrawals could not be read, so nothing recalled counts
# Why a withdrawal has no effect.
NOT_ITS_SIGNER = "not_its_signer"  # a pattern can be withdrawn by its own signer only

# What became of a parent.
VALID, NOT_SEEN = "valid", "not_seen"

# Why an analyst withdraws a confirmation: a fixed word, because free text could name a customer.
REASONS = {
    "genuine_customer": "the customer was genuine",
    "wrong_events": "the wrong events were confirmed",
}
MAX_PARENTS = 32
MAX_TIME = 4_102_444_800  # the year 2100, in epoch seconds

_SIGNATURE_CHARS = 128
_REF_FORMS = {"pattern_id": _FORMS["pattern_id"], "run": _ID, "sha256": _HEX, "signer": _HEX}
_MORE_FIELDS = ("at", "derived_from", "signer")  # what a pattern has beside the shared patterns' fields


class ExchangeSettings(RtaSettings):
    """One detector's identity in the exchange. The private key is a local secret: never sent to Meko."""

    exchange_key: SecretStr | None = Field(default=None, validation_alias=KEY_SETTING)
    exchange_trust: str | None = Field(default=None, validation_alias=TRUST_SETTING)


def identity() -> tuple[bytes, dict[str, str]]:
    """The configured private key, and the public keys that this detector trusts, by name."""
    settings = load(ExchangeSettings)
    if settings.exchange_key is None or settings.exchange_trust is None:
        raise ValueError(f"the exchange needs {KEY_SETTING} and {TRUST_SETTING}")
    key = settings.exchange_key.get_secret_value().strip()
    if not _HEX.fullmatch(key):
        raise ValueError(f"{KEY_SETTING} must be 64 hexadecimal digits in lower case")
    trust: dict[str, str] = {}
    for entry in settings.exchange_trust.split(","):
        name, _, public = entry.strip().partition("=")
        if name in trust:
            raise ValueError(f"{TRUST_SETTING} names one detector twice")
        trust[name] = public
    return bytes.fromhex(key), trust


def new_key() -> tuple[bytes, str]:
    """A new key pair: the private key, and the public key as the trust setting takes it."""
    key = Ed25519PrivateKey.generate()
    return key.private_bytes_raw(), key.public_key().public_bytes_raw().hex()


@dataclass(frozen=True)
class Ref:
    """One signed pattern, wherever its copies are: its signer's public key, its run and number, and the
    SHA-256 of its signed content."""

    signer: str
    run: str
    pattern_id: str
    sha256: str


@dataclass(frozen=True)
class Known:
    """A genuine pattern that this detector signed or read."""

    ref: Ref
    name: str  # as the trace names it
    agent: str
    feed_id: str
    at: int  # when the analyst confirmed it, as its signer says
    parents: tuple[Ref, ...]


@dataclass
class Exchange:
    """One detector's side: signs its patterns and withdrawals, and reads those of the detectors it trusts.
    It stands where ``SharedPatterns`` stands in ``SharedMemory.shared``."""

    datapack: str  # the patterns datapack it reads and writes
    run: str  # this detector's run id
    agent: str  # the agent that writes its patterns
    key: bytes = field(repr=False)
    trust: Mapping[str, str]  # a name of ours -> the public key, in hexadecimal; this detector's own too
    recalled: dict[str, Pattern] = field(default_factory=dict, repr=False)
    # Set by the detector for the confirmation it is about to sign: its time, and the parents.
    confirming: tuple[int, tuple[Ref, ...]] | None = field(default=None, repr=False)
    known: dict[Ref, Known] = field(default_factory=dict, repr=False)
    withdrawn: dict[Ref, dict[str, Any]] = field(default_factory=dict, repr=False)
    unread: bool = False  # whether the last attempt to read the withdrawals failed
    refused: Counter[str] = field(default_factory=Counter)  # withdrawals without effect, by reason
    _names: dict[str, Ref] = field(default_factory=dict, repr=False)
    _seen: set[str] = field(default_factory=set, repr=False)

    def __post_init__(self) -> None:
        for name in ("run", "agent", "datapack"):
            if not _ID.fullmatch(getattr(self, name)):
                raise ValueError(f"exchange: the {name} id needs 1 to 128 of A-Z a-z 0-9 . _ : -")
        self._private = Ed25519PrivateKey.from_private_bytes(self.key)
        self.signer = self._private.public_key().public_bytes_raw().hex()
        self._trusted: dict[str, str] = {}  # public key -> name
        for name, public in self.trust.items():
            if not _ID.fullmatch(name) or not _HEX.fullmatch(public):
                raise ValueError("exchange: a trusted detector is a name and a public key of 64 digits")
            if public in self._trusted:
                raise ValueError("exchange: one public key has two names")
            self._trusted[public] = name
        if self.signer not in self._trusted:
            raise ValueError("exchange: the trusted public keys must hold this detector's own")

    @property
    def name(self) -> str:
        return self._trusted[self.signer]

    def distrust(self, name: str) -> None:
        """Cut one detector off, alone and at once. Its own public key cannot be cut off."""
        public = next((key for key, known in self._trusted.items() if known == name), None)
        if public is None or public == self.signer:
            raise ValueError("exchange: only another trusted detector can be cut off")
        del self._trusted[public]

    # ----- writing -------------------------------------------------------------------------------

    def sign(self, feed_id: str, text: str, metadata: Mapping[str, Any]) -> dict[str, Any]:
        """The metadata of a pattern's memory. The detector sets :attr:`confirming` first."""
        if self.confirming is None:
            raise ValueError("exchange: a pattern is signed for a confirmation only")
        at, parents = self.confirming
        content = canonical(
            {
                **metadata,
                "agent": self.agent,
                "at": at,
                "datapack": self.datapack,
                "derived_from": [asdict(parent) for parent in parents],
                "feed_id": feed_id,
                "run": self.run,
                "signer": self.signer,
                "text_sha256": _sha256(text),
            }
        )
        try:
            _bounded(content)
            signed = _parse_pattern(content)
        except _Malformed as exc:  # never write what no detector would read
            raise ValueError(f"this pattern cannot be signed: {exc}") from None
        self._know(signed, content, signed["pattern_id"])
        signature = self._private.sign(PATTERN_DOMAIN + content.encode()).hex()
        return {
            "pattern_id": metadata["pattern_id"],
            "signed": content,
            "signature": signature,
            "signer": self.signer,
        }

    def signed_for(self, feed_id: str, run: str | None = None) -> Ref | None:
        """The pattern that this detector signed for a confirmation, if it knows it. It knows one of an
        earlier ``run`` only once a search has returned it."""
        signed = (self.signer, run or self.run, feed_id)
        return next(
            (k.ref for k in self.known.values() if (k.ref.signer, k.ref.run, k.feed_id) == signed), None
        )

    def withdraw(self, feed_id: str, at: int, reason: str, run: str | None = None) -> tuple[Ref, str]:
        """Take back what this detector signed for a confirmation: (the pattern, the statement's text). From
        here on the pattern does not count for this detector, whether the statement reaches Meko or not.
        ``run`` names an earlier run with the same key, whose pattern this one must have read."""
        if reason not in REASONS:
            raise ValueError(f"exchange: a withdrawal's reason is one of {', '.join(REASONS)}")
        ref = self.signed_for(feed_id, run)
        if ref is None:
            raise ValueError("exchange: this detector knows no pattern that it signed for that confirmation")
        content = canonical(
            {
                "agent": self.agent,
                "at": at,
                "datapack": self.datapack,
                "pattern": asdict(ref),
                "reason": reason,
                "run": self.run,
                "signer": self.signer,
            }
        )
        text = f"{WITHDRAWAL} {self._private.sign(WITHDRAWAL_DOMAIN + content.encode()).hex()} {content}"
        if (why := self.check_withdrawal(text)[0]) is not None:
            raise ValueError(f"this withdrawal cannot be signed: {why}")
        self._seen.add(_sha256(text))
        return ref, text

    # ----- reading -------------------------------------------------------------------------------

    def read(self, texts: Iterable[str] | None) -> None:
        """Take in the withdrawals among all texts of the patterns datapack; None if they could not be read. A
        withdrawal once read is never forgotten, also when its memory is deleted."""
        self.unread = texts is None
        for text in texts or ():
            if not text.startswith(WITHDRAWAL) or (digest := _sha256(text)) in self._seen:
                continue
            self._seen.add(digest)
            if (why := self.check_withdrawal(text)[0]) is not None:
                self.refused[why] += 1

    def check_withdrawal(self, text: str) -> tuple[str | None, Ref | None]:
        """Take in one withdrawal: (None, the pattern it takes back), or (why it has no effect, None)."""
        try:
            parts = text.split(" ", 2)
            _check("content", len(parts) == 3 and parts[0] == WITHDRAWAL)
            _, signature, content = parts
            _bounded(content)
            _check("signature", _is_signature(signature))
            said = _exact(content)
            _check("fields", said.keys() == {"agent", "at", "datapack", "pattern", "reason", "run", "signer"})
            _check("signer", _form(_HEX, said["signer"]))
            if said["signer"] not in self._trusted:
                return UNKNOWN_SIGNER, None
            if not _signed_by(said["signer"], signature, WITHDRAWAL_DOMAIN, content):
                return BAD_SIGNATURE, None
            for name in ("agent", "datapack", "run"):
                _check(name, _form(_ID, said[name]))
            _check("at", _is_time(said["at"]))
            _check("reason", isinstance(said["reason"], str) and said["reason"] in REASONS)
            ref = _ref(said["pattern"])
        except _Malformed as exc:
            return f"{MALFORMED}: {exc}", None
        if said["datapack"] != self.datapack:
            return OTHER_DATAPACK, None
        if ref.signer != said["signer"]:
            return NOT_ITS_SIGNER, None
        self.withdrawn.setdefault(
            ref,
            {"at": _iso(said["at"]), "by": self._trusted[said["signer"]], "agent": said["agent"],
             "run": said["run"], "reason": said["reason"]},
        )  # fmt: skip
        return None, ref

    def rebuild(self, hit: MemoryHit, _own: Mapping[str, Pattern]) -> tuple[Pattern | None, dict[str, Any]]:
        """The pattern a recalled memory holds, or None, and what the trace says about it (see
        ``SharedPatterns.rebuild``). A genuine pattern that does not count is still named in the trace."""
        content, signature, signer = (hit.metadata.get(k) for k in ("signed", "signature", "signer"))
        if hit.source != "memory" or (content is None and hit.metadata.get("pattern_id") is None):
            return None, {"rejected": NOT_A_PATTERN}
        if content is None or signature is None or signer is None:
            return None, {"rejected": UNSIGNED}
        try:
            _bounded(content)
            _check("signature", _is_signature(signature))
            _check("signer", _form(_HEX, signer))
            if signer not in self._trusted:
                return None, {"rejected": UNKNOWN_SIGNER}
            if not _signed_by(signer, signature, PATTERN_DOMAIN, content):
                return None, {"rejected": BAD_SIGNATURE}
            signed = _parse_pattern(content)
            _check("signer", signed["signer"] == signer)
            _check("pattern_id", signed["pattern_id"] == hit.metadata.get("pattern_id"))
        except _Malformed as exc:
            return None, {"rejected": f"{MALFORMED}: {exc}"}
        if signed["datapack"] != self.datapack:
            return None, {"rejected": OTHER_DATAPACK}
        known = self._know(signed, content)
        note = self.explain(known.name)
        why = self.standing(known.name)
        if why is None and signed["text_sha256"] != _sha256(hit.text):
            why = TEXT_CHANGED
        if why is not None:
            return None, {**note, "rejected": why}
        steps = tuple(Step(channel, frozenset(names), t, "") for channel, names, t in signed["steps"])
        if not verified(steps):
            note["rejected"] = TOO_FEW_STEPS
        pattern = Pattern(known.name, frozenset(signed["signals"]), frozenset(), (), steps)
        self.recalled[known.name] = pattern
        return pattern, note

    # ----- what is known of a pattern ------------------------------------------------------------

    def ref(self, name: str) -> Ref:
        return self._names[name]

    def standing(self, name: str, how: str = "behaviour") -> str | None:
        """Why a known pattern must not count now, or None. An exact match (``how`` is ``indicator``) rests on
        a confirmation of this process and not on Meko, so it does not wait for the withdrawals."""
        ref = self._names[name]
        if ref in self.withdrawn:
            return WITHDRAWN
        if ref.signer not in self._trusted:
            return UNKNOWN_SIGNER
        return UNREAD if self.unread and how == "behaviour" else None

    def explain(self, name: str) -> dict[str, Any]:
        """The chain that the trace shows: which pattern, whose signature, derived from what, and withdrawn
        when and by whom."""
        known = self.known[self._names[name]]
        found: dict[str, Any] = {
            "pattern_id": known.name,
            "signed_by": self._trusted.get(known.ref.signer),
            "confirmed_by": {"agent": known.agent, "run": known.ref.run, "feed_id": known.feed_id},
            "confirmed_at": _iso(known.at),
            "derived_from": [self._parent(ref) for ref in known.parents],
        }
        if known.ref in self.withdrawn:
            found["withdrawn"] = self.withdrawn[known.ref]
        return found

    def _parent(self, ref: Ref) -> dict[str, Any]:
        status = (
            WITHDRAWN if ref in self.withdrawn
            else UNKNOWN_SIGNER if ref.signer not in self._trusted
            else VALID if ref in self.known
            else NOT_SEEN
        )  # fmt: skip
        found = {
            "pattern_id": self.name_of(ref), "signed_by": self._trusted.get(ref.signer), "status": status,
        }  # fmt: skip
        return found | ({"withdrawn": self.withdrawn[ref]} if status == WITHDRAWN else {})

    def name_of(self, ref: Ref) -> str:
        """A pattern of this process has its bare id. Any other is named with its signer and run, because
        every detector counts its own patterns from ``pattern-1``."""
        if ref in self.known:
            return self.known[ref].name
        return f"{self._trusted.get(ref.signer, 'unknown')}/{ref.run}/{ref.pattern_id}"

    def _know(self, signed: Mapping[str, Any], content: str, name: str | None = None) -> Known:
        ref = Ref(signed["signer"], signed["run"], signed["pattern_id"], _sha256(content))
        if ref not in self.known:
            name = name or self.name_of(ref)
            if name in self._names:  # one signer, run and number for two patterns: never one name for both
                name = f"{name}#{ref.sha256[:8]}"
            self.known[ref] = Known(
                ref, name, signed["agent"], signed["feed_id"], signed["at"],
                tuple(_ref(parent) for parent in signed["derived_from"]),
            )  # fmt: skip
            self._names[name] = ref
        return self.known[ref]

    def summary(self) -> dict[str, Any]:
        return {
            "detector": self.name,
            "trusted": sorted(self._trusted.values()),
            "patterns_known": len(self.known),
            "withdrawn": [
                {"pattern_id": self.name_of(ref), **why} for ref, why in self.withdrawn.items()
            ],
            "withdrawals_refused": dict(sorted(self.refused.items())),
        }  # fmt: skip


# ----- the strict check of a signed content -------------------------------------------------------


def _exact(content: str) -> dict[str, Any]:
    """The JSON object, if ``content`` is exactly its canonical form (no name twice, no NaN)."""
    try:
        said = json.loads(content)
        exact = isinstance(said, dict) and canonical(said) == content
    except (ValueError, RecursionError):
        exact = False
    if not exact:
        raise _Malformed("content")
    return said


def _parse_pattern(content: str) -> dict[str, Any]:
    """What :meth:`Exchange.sign` writes, or ``_Malformed``: the shared patterns' content and three fields."""
    said = _exact(content)
    _check("fields", all(name in said for name in _MORE_FIELDS))
    more = {name: said.pop(name) for name in _MORE_FIELDS}
    _check("signer", _form(_HEX, more["signer"]))
    _check("at", _is_time(more["at"]))
    parents = more["derived_from"]
    _check("derived_from", isinstance(parents, list) and len(parents) <= MAX_PARENTS)
    _check("derived_from", len({_ref(parent, "derived_from") for parent in parents}) == len(parents))
    return _parse(canonical(said)) | more


def _ref(said: Any, what: str = "pattern") -> Ref:
    _check(what, isinstance(said, dict) and said.keys() == _REF_FORMS.keys())
    _check(what, all(_form(form, said[name]) for name, form in _REF_FORMS.items()))
    return Ref(**said)


def _form(form: Any, value: Any) -> bool:
    return isinstance(value, str) and form.fullmatch(value) is not None


def _is_time(value: Any) -> bool:
    return type(value) is int and 0 <= value <= MAX_TIME


def _is_signature(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == _SIGNATURE_CHARS
        and all(c in "0123456789abcdef" for c in value)
    )


def _signed_by(signer: str, signature: str, domain: bytes, content: str) -> bool:
    try:
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(signer))
        key.verify(bytes.fromhex(signature), domain + content.encode())
    except InvalidSignature:
        return False
    return True


def _iso(t: int) -> str:
    return datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
