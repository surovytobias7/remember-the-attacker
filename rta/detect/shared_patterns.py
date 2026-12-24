"""Opt-in: a detector takes a confirmed pattern from the memory it recalls, if one of our detectors signed it.

Off everywhere unless :func:`attach_shared` is called: in no arm, no run of ``rta run``, no saved replay of
the demo (docs/shared-memory.md). Without it a recalled pattern counts only if the same process learned it
(``SharedMemory.recall``), so a restarted detector, or a second one, rejects every pattern that Meko returns.

**What changes.** The detector that turns an analyst's confirmation into a pattern signs it
(:meth:`SharedPatterns.sign`), and a detector rebuilds a recalled pattern from the memory itself
(:meth:`SharedPatterns.rebuild`). The case is then checked against the rebuilt steps by the same code as ever
(``rta.detect.behaviour``: the first step, the order, the tempo, at least four steps over three channels). No
score, rule or weight is new.

**Why a signature.** Any agent of a Meko account can write a memory and can overwrite the text of any other,
and Meko records no editor. So what a memory says about itself proves nothing. The signature is an HMAC with a
key that only our detectors hold (``RTA_PATTERN_KEY``); the key is never written to Meko, a trace or a log. It
covers the pattern, the memory's text, the confirmation it came from and the datapack it was written to. A
changed pattern, one that somebody planted, and a genuine one copied into another datapack are all rejected,
and the trace says why.

**What it does not prove.** The key is shared. A valid signature says that a holder of the key signed this,
not which one, and the names in the content are the signer's own. Whoever has the key can sign anything. It
does not stop somebody from deleting memories, or from filling the few places of a search with others. A
signed pattern stays valid until its memory is gone or the key is changed: nothing here withdraws one
confirmation.

**One string.** The signed content is one JSON string in the memory's metadata, and the signature covers its
exact characters. It is checked before anything is parsed. Of what else the memory holds, only its text and
its outer pattern id are compared with the signed ones, and only to reject it.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

from pydantic import Field, SecretStr, field_validator

from rta.config import RtaSettings, load
from rta.detect.behaviour import JOINS, Step, verified
from rta.detect.features import CHANNELS, WEIGHTS
from rta.detect.memory import MemoryMode, Pattern, SharedMemory
from rta.memory import MemoryHit

KEY_SETTING = "RTA_PATTERN_KEY"
MIN_KEY_CHARS = 32
# Signed in front of the content, so the key's signature on anything else is never one on a pattern.
DOMAIN = b"remember-the-attacker/confirmed-pattern/v1\n"

# Why a recalled memory is not used as a pattern, as the trace names it.
NOT_A_PATTERN = "not_a_pattern"  # an extracted turn, a claim, a knowledge-base passage
UNSIGNED = "unsigned"  # it says it is a pattern, without a signature
BAD_SIGNATURE = "bad_signature"  # changed after it was signed, or signed with another key
MALFORMED = "malformed"  # followed by what is wrong
OTHER_DATAPACK = "other_datapack"  # a genuine one, signed for another datapack
TEXT_CHANGED = "text_changed"  # the memory's text is not the one that was signed
TOO_FEW_STEPS = "too_few_steps"  # genuine, but no case can ever match it: too few steps or channels

# The limits of what a detector reads. The confirmed patterns of the development worlds have at most six
# steps and last at most six hours.
MAX_CHARS = 16_384
MAX_STEPS = 64
MAX_OFFSET = 90 * 86400  # the longest world, in seconds

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_HEX = re.compile(r"[0-9a-f]{64}")
_FORMS = {
    "agent": _ID, "datapack": _ID, "feed_id": _ID, "run": _ID,
    "pattern_id": re.compile(r"pattern-[1-9][0-9]{0,5}"), "text_sha256": _HEX,
}  # fmt: skip


class PatternKeySettings(RtaSettings):
    """The key our detectors sign confirmed patterns with. A local secret: never sent to Meko."""

    pattern_key: SecretStr | None = Field(default=None, validation_alias=KEY_SETTING)

    @field_validator("pattern_key", mode="before")
    @classmethod
    def _long_enough(cls, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        value = value.strip()
        if value and len(value) < MIN_KEY_CHARS:
            raise ValueError(f"must have at least {MIN_KEY_CHARS} characters")
        return value or None


def pattern_key() -> bytes:
    """The configured key. Raises ``ValueError`` without one."""
    key = load(PatternKeySettings).pattern_key
    if key is None:
        raise ValueError(
            f"shared patterns and identifiers need {KEY_SETTING}, the same for every detector that"
            " shares them"
        )
    return key.get_secret_value().encode()


class _Malformed(Exception):
    """What is wrong with a signed content, in one or two fixed words."""


@dataclass
class SharedPatterns:
    """One detector's side of the shared patterns: signs its own, rebuilds the recalled ones."""

    datapack: str  # the patterns datapack it reads and writes
    run: str  # this detector's run id
    agent: str  # the agent that writes its patterns
    key: bytes = field(repr=False)
    # The patterns rebuilt so far, by the name in the trace. Only the complete decision turns read them.
    recalled: dict[str, Pattern] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        if len(self.key) < MIN_KEY_CHARS:
            raise ValueError(f"the pattern key must have at least {MIN_KEY_CHARS} characters")
        for name in ("run", "agent", "datapack"):  # now, and not at the first confirmation
            if not _ID.fullmatch(getattr(self, name)):
                raise ValueError(
                    f"shared patterns: the {name} id needs 1 to 128 of A-Z a-z 0-9 . _ : -,"
                    " and a letter or a digit first"
                )

    # ----- writing -------------------------------------------------------------------------------

    def sign(self, feed_id: str, text: str, metadata: Mapping[str, Any]) -> dict[str, Any]:
        """The metadata of a pattern's memory: its id, the content as one string and the signature."""
        content = canonical(
            {
                **metadata,
                "agent": self.agent,
                "datapack": self.datapack,
                "feed_id": feed_id,
                "run": self.run,
                "text_sha256": _sha256(text),
            }
        )
        try:
            _bounded(content)
            _parse(content)
        except _Malformed as exc:  # never write what no detector would read
            raise ValueError(f"this pattern cannot be signed: {exc}") from None
        return {"pattern_id": metadata["pattern_id"], "signed": content, "signature": self._mac(content)}

    def _mac(self, content: str) -> str:
        return hmac.new(self.key, DOMAIN + content.encode(), hashlib.sha256).hexdigest()

    # ----- reading -------------------------------------------------------------------------------

    def rebuild(self, hit: MemoryHit, own: Mapping[str, Pattern]) -> tuple[Pattern | None, dict[str, Any]]:
        """The pattern a recalled memory holds, or None, and what the trace says about it: the confirmation
        that its signer names, or why it is rejected. A genuine pattern that no case can match (it has fewer
        steps or channels than a match needs) is returned with its reason, so the trace can name it.

        ``own`` are the patterns this process learned. A rebuilt pattern keeps its bare id only if it is one
        of them; any other is named with the run that confirmed it, because every detector counts its own
        patterns from ``pattern-1``. Two runs with the same run id would still share names, so a restarted
        detector takes a new one."""
        content, signature = hit.metadata.get("signed"), hit.metadata.get("signature")
        if hit.source != "memory" or (content is None and hit.metadata.get("pattern_id") is None):
            return None, {"rejected": NOT_A_PATTERN}
        if content is None or signature is None:
            return None, {"rejected": UNSIGNED}
        try:
            _bounded(content)
            _check("signature", isinstance(signature, str) and _HEX.fullmatch(signature))
            if not hmac.compare_digest(signature, self._mac(content)):
                return None, {"rejected": BAD_SIGNATURE}
            signed = _parse(content)
            _check("pattern_id", signed["pattern_id"] == hit.metadata.get("pattern_id"))
        except _Malformed as exc:
            return None, {"rejected": f"{MALFORMED}: {exc}"}
        if signed["datapack"] != self.datapack:
            return None, {"rejected": OTHER_DATAPACK}
        if signed["text_sha256"] != _sha256(hit.text):
            return None, {"rejected": TEXT_CHANGED}
        steps = tuple(
            Step(channel, frozenset(names), offset, "") for channel, names, offset in signed["steps"]
        )
        name = signed["pattern_id"]
        if signed["run"] != self.run or _shape(own.get(name)) != _shape_of(steps):
            name = f"{signed['run']}/{name}"
        note: dict[str, Any] = {"confirmed_by": {k: signed[k] for k in ("agent", "run", "feed_id")}}
        if not verified(steps):
            note["rejected"] = TOO_FEW_STEPS
        pattern = self.recalled[name] = Pattern(name, frozenset(signed["signals"]), frozenset(), (), steps)
        return pattern, note


def attach_shared(memory: SharedMemory, key: bytes | None = None) -> SharedPatterns:
    """Turn the mode on for one detector, before its first event. ``key`` replaces ``RTA_PATTERN_KEY``."""
    if memory.mode is not MemoryMode.PATTERNS or type(memory) is not SharedMemory:
        raise ValueError("shared patterns need memory 'patterns' with the in-process store")
    if memory.gaps is not None:  # their explanation knows the patterns of its own process only
        raise ValueError("shared patterns do not go together with the retrieval gaps")
    if memory.cards is not None:  # a pattern of another detector would have no card, without a word
        raise ValueError("shared patterns do not go together with the pattern cards")
    if memory.patterns:
        raise ValueError("shared patterns are turned on before the detector learns its first pattern")
    decider = memory.gateways["decider"]
    if not decider.run_id:
        raise ValueError("shared patterns name the run that confirmed them, so the detector needs a run id")
    memory.shared = SharedPatterns(
        str(decider.datapacks.patterns), decider.run_id, decider.agent_id,
        pattern_key() if key is None else key,
    )  # fmt: skip
    return memory.shared


def canonical(content: Mapping[str, Any]) -> str:
    return json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _shape_of(steps: tuple[Step, ...]) -> tuple[Any, ...]:
    return tuple((s.channel, s.signals, s.t - steps[0].t) for s in steps)


def _shape(pattern: Pattern | None) -> tuple[Any, ...] | None:
    return None if pattern is None else _shape_of(pattern.steps)


# ----- the strict check of a signed content -------------------------------------------------------


def _bounded(content: object) -> None:
    _check("content", isinstance(content, str) and content.isascii() and len(content) <= MAX_CHARS)


def _parse(content: str) -> dict[str, Any]:
    """The content, if it is exactly what :meth:`SharedPatterns.sign` writes; else raises ``_Malformed``.
    Whether a signal can happen on its step's channel is not asked: no case would show such a step."""
    try:
        signed = json.loads(content)
        exact = isinstance(signed, dict) and canonical(signed) == content  # no repeated name, no NaN
    except (ValueError, RecursionError):
        exact = False
    if not exact:
        raise _Malformed("content")
    if signed.keys() != {*_FORMS, "signals", "steps"}:
        raise _Malformed("fields")
    for name, form in _FORMS.items():
        _check(name, isinstance(signed[name], str) and form.fullmatch(signed[name]))
    _check("signals", _names(signed["signals"], WEIGHTS.keys(), may_be_empty=True))
    steps = signed["steps"]
    _check("steps", isinstance(steps, list) and len(steps) <= MAX_STEPS and all(map(_is_step, steps)))
    offsets = [offset for _, _, offset in steps]
    _check("steps", offsets[:1] in ([], [0]) and all(a <= b for a, b in pairwise(offsets)))
    # The steps leave the joins with other accounts out, and nothing else (``behaviour.steps``).
    behaviour = {name for _, names, _ in steps for name in names}
    _check("signals", set(signed["signals"]) - JOINS == behaviour)
    return signed


def _check(name: str, ok: object) -> None:
    if not ok:
        raise _Malformed(name)


def _is_step(step: Any) -> bool:
    if not isinstance(step, list) or len(step) != 3:
        return False
    channel, names, offset = step
    return (
        isinstance(channel, str) and channel in CHANNELS
        and _names(names, WEIGHTS.keys() - JOINS)
        and type(offset) is int and 0 <= offset <= MAX_OFFSET
    )  # fmt: skip


def _names(names: Any, known: Any, may_be_empty: bool = False) -> bool:
    """Known signal names, each once, in alphabetical order."""
    return (
        isinstance(names, list)
        and all(isinstance(name, str) and name in known for name in names)
        and names == sorted(set(names))
        and (may_be_empty or bool(names))
    )
