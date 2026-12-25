"""What the investigator's code verifies about the patterns of two banks (``rta.detect.exchange``).

Every detector signs with a key of its own. The investigator holds the banks' public keys, as each bank does,
and no private key of theirs. So it can check who signed a pattern or a withdrawal, and can make neither. Its
own key pair lives for one session and signs nothing: ``Exchange`` wants one.

**Before a pattern is shown,** the whole datapack is listed and every valid withdrawal in it is read, as a
detector does. If that fails, no pattern is said to stand. What a decision turn says of its signers is a note
that nobody signed, so it is compared with the keys and with the withdrawals that code finds in Meko now.

All words here are fixed. Of what Meko holds they repeat only names, ids and times whose form was checked.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from rta.detect.exchange import (
    NOT_ITS_SIGNER,
    NOT_SEEN,
    REASONS,
    UNKNOWN_SIGNER,
    UNREAD,
    VALID,
    WITHDRAWAL,
    WITHDRAWN,
    Exchange,
    Ref,
    _ref,
    new_key,
)
from rta.detect.exchange_detector import texts_of
from rta.detect.extra_word import WORD
from rta.detect.shared_patterns import (
    BAD_SIGNATURE,
    NOT_A_PATTERN,
    OTHER_DATAPACK,
    TEXT_CHANGED,
    TOO_FEW_STEPS,
    UNSIGNED,
)
from rta.memory import MekoError, MemoryGateway, MemoryHit

READER = "investigator"  # the name of its own key, which signs nothing
MOST = 12  # patterns of one turn that code says something about
MOST_READ = 3  # counted patterns of one turn whose memory code searches for, to check its signature
RESULTS = 5  # memories of such a search

REJECTED = {
    UNSIGNED: "it says that it is a confirmed pattern, but carries no signature of a bank's detector",
    UNKNOWN_SIGNER: "it is signed with a key that is none of the banks' keys",
    BAD_SIGNATURE: "its signature is wrong: it was changed, or signed by somebody else than it says",
    OTHER_DATAPACK: "it was signed for another datapack",
    TEXT_CHANGED: "its text is not the one that was signed",
    NOT_A_PATTERN: "it is no pattern of the banks' detectors",
    NOT_ITS_SIGNER: "it is signed by another bank than the pattern that it names, and only the pattern's own"
    " signer can withdraw it",
}
_MEMORY = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
UNREADABLE = "its signed content cannot be read"
NO_LIST = "the list of withdrawals could not be read"  # so nobody can say what still stands
NO_SEARCH = "could not be searched for"


@dataclass(frozen=True)
class Found:
    """What code says about one memory: its finding, the ids that an answer may give for it, and why it is
    rejected, if it is."""

    kind: str
    check: str
    ids: tuple[str, ...]  # the memory's own first
    rejected: str = ""


class Signers:
    """One session's reader of the exchange."""

    def __init__(self, datapack: str, session: str, agent: str, trust: Mapping[str, str]) -> None:
        key, public = new_key()
        self.exchange = Exchange(datapack, session, agent, key, {**trust, READER: public})
        self._texts: Mapping[str, str] = {}

    async def refresh(self, gateway: MemoryGateway) -> None:
        """Read the withdrawals that Meko holds now."""
        texts = await texts_of(gateway)
        self._texts = texts or {}
        self.exchange.read(None if texts is None else texts.values())

    def memories(self, hits: Iterable[MemoryHit]) -> list[Found]:
        """What code finds about the memories of one search, in their order."""
        hits = list(hits)
        notes = [self.exchange.rebuild(hit, {})[1] for hit in hits]  # all first: one may be another's parent
        times = Counter(note["pattern_id"] for note in notes if "pattern_id" in note)
        return [
            self._withdrawal(hit)
            if hit.text.startswith(WITHDRAWAL)
            else self._pattern(hit, note, times[note.get("pattern_id")])
            for hit, note in zip(hits, notes, strict=True)
        ]

    def _pattern(self, hit: MemoryHit, note: Mapping[str, Any], times: int) -> Found:
        why = note.get("rejected")
        if "pattern_id" not in note:  # nobody vouches for any name that it gives itself
            words = REJECTED.get(str(why), UNREADABLE)
            return Found("pattern", f"REJECTED: {words}. It is no confirmed attack.", (hit.id,), words)
        # A genuine signature: the names are those of the signed content.
        name = note["pattern_id"]
        by, said = note["signed_by"], note["confirmed_by"]
        ids = (hit.id, name, said["feed_id"], *(p["pattern_id"] for p in note["derived_from"]))
        copies = (
            f" {times} memories of this search hold this same signed pattern: all but one are copies."
            if times > 1 else ""
        )  # fmt: skip
        if why == WITHDRAWN:
            words = (
                f"its signature is valid ({by} signed it as {name}), but it was"
                f" {_withdrawn(note['withdrawn'])}"
            )
            return Found(
                "pattern",
                f"REJECTED: {words}. It is no confirmed attack any more. {self._derived(note)}{copies}",
                ids,
                words,
            )
        if why == UNREAD:
            check = (
                f"NOT CHECKED to the end: the signature of {by} on {name} is valid, but {NO_LIST},"
                " so nobody can say whether the pattern still stands."
                f" {self._derived(note)}"
            )
            return Found("pattern", check, ids)
        if why not in (None, TOO_FEW_STEPS):
            words = REJECTED.get(str(why), UNREADABLE)
            return Found("pattern", f"REJECTED: {words}. It is no confirmed attack.", (hit.id,), words)
        check = (
            f"signature valid: {by} signed, with a key that only {by} holds, that its analyst confirmed this"
            f" attack as {said['feed_id']} at {note['confirmed_at']}. It is {name}. {self._derived(note)}"
            f" Nobody has withdrawn it.{copies}"
        )
        if why == TOO_FEW_STEPS:
            check += " It has too few steps or channels for any case to match it by behaviour."
        return Found("pattern", check, ids)

    def _derived(self, note: Mapping[str, Any]) -> str:
        """Whether a parent is withdrawn is known from the list alone, also of one that no search returned."""
        unread = self.exchange.unread
        stands = "nobody can say whether it still stands" if unread else "nobody has withdrawn it"
        words = {
            VALID: stands,
            NOT_SEEN: f"no search of this session returned it, and {stands}",
            UNKNOWN_SIGNER: "its signer is none of the banks",
        }
        parents = [
            f"{p['pattern_id']} of {p['signed_by'] or 'an unknown signer'}"
            f" ({_withdrawn(p['withdrawn']) if 'withdrawn' in p else words[p['status']]})"
            for p in note["derived_from"]
        ]
        if not parents:
            return "It says that it was derived from no earlier pattern."
        return f"It says that it was derived from {' and '.join(parents)}."

    def _withdrawal(self, hit: MemoryHit) -> Found:
        why, ref = self.exchange.check_withdrawal(hit.text)
        if ref is None:
            words = REJECTED.get(str(why), UNREADABLE)
            return Found("withdrawal", f"REJECTED: {words}. It takes nothing back.", (hit.id,), words)
        said, name = self.exchange.withdrawn[ref], self.exchange.name_of(ref)
        check = (
            f"signature valid: {said['by']} took back its own {name} at {said['at']}, because"
            f" {REASONS[said['reason']]}. No copy of that pattern counts any more"
        )
        return Found("withdrawal", check, (hit.id, name))

    def named(self, name: str) -> list[Ref]:
        """The patterns of this name whose own signature, or the signature of whose withdrawal, is valid."""
        known = {*self.exchange.known, *self.exchange.withdrawn}
        return [ref for ref in known if self.exchange.name_of(ref) == name]

    # ----- what a decision turn says ---------------------------------------------------------------

    async def turn(self, gateway: MemoryGateway, decision: Mapping[str, Any]) -> tuple[str, list[str]]:
        """What code finds in Meko now about the patterns that a turn's exchange record names, and the ids
        that an answer may give for it: the names that every reader understands. Any agent of the account can
        log a turn, so one that is not in our form gets fixed words and takes no other turn with it."""
        try:
            words, ids = self._named(decision["exchange"])
            accepted = {m.get("pattern_id"): m["memory_id"] for m in decision["memories"] if m["accepted"]}
            counted = [p["pattern_id"] for p in decision["exchange"]["patterns"] if p["counted"]]
            named = [accepted[name] for name in counted if name in accepted][:MOST_READ]
            memories = [name if _MEMORY.fullmatch(name) else None for name in named]
        except Exception:  # its fields may hold anything
            return " What it says of its signers is not in our form, so code compared none of it.", []
        for memory_id in memories:
            if memory_id is None:  # a stranger's turn may hold any words
                words += " A memory that counted has no id of Meko's form."
                continue
            found = await self._memory(gateway, memory_id)
            if isinstance(found, str):
                words += f" Memory {memory_id}, which counted, {found}: no signature was checked."
                continue
            words += f" Memory {memory_id}, which counted, read again now: {found.check}"
            ids += found.ids
        return words, ids

    async def _memory(self, gateway: MemoryGateway, memory_id: str) -> Found | str:
        """What code finds about one memory, or why it found nothing. A listing gives a memory's text without
        its signature, and only a search gives both, so the text is searched for. The added word is that of
        ``rta.detect.extra_word``: live Meko leaves out a memory that holds every word of the question."""
        if self.exchange.unread:
            return "was not searched for, because the list of the memories could not be read"
        text = self._texts.get(memory_id)
        if text is None:
            return "is not among the memories that Meko lists now"
        try:
            recall = await gateway.recall_pattern_candidates(f"{text}; {WORD}", RESULTS)
        except MekoError:
            return NO_SEARCH
        if recall.degraded:  # the search was not sent
            return NO_SEARCH
        hits = [hit for hit in recall.hits if hit.id == memory_id and hit.source == "memory"]
        return self.memories(hits)[0] if hits else "did not come back from a search for it"

    def _named(self, said: Mapping[str, Any]) -> tuple[str, list[str]]:
        rows = [*said["patterns"], *said["parents"]]
        named = {_ref_of(r): r for r in reversed(rows)}
        if not named:
            return "", []
        claimed = {w["pattern_id"] for w in said["withdrawals"]}
        lines, ids = [], []
        for ref, row in list(reversed(named.items()))[:MOST]:
            name = self.exchange.name_of(ref)
            by = name.partition("/")[0]
            if by != "unknown":
                ids.append(name)
            if by == "unknown":
                state = "the turn names a signer whose key is none of the banks' keys"
            elif by != row.get("signed_by"):
                other = "no" if row.get("signed_by") is None else "another"
                state = f"the turn names {other} signer, but the key is that of {by}"
            elif ref in self.exchange.withdrawn:
                state = _withdrawn(self.exchange.withdrawn[ref])
            elif self.exchange.unread:
                state = f"{NO_LIST}, so nobody can say whether it still stands"
            elif row["pattern_id"] in claimed:
                state = "the turn says that it was withdrawn, but Meko holds no valid withdrawal of it"
            else:
                state = "nobody has withdrawn it"
            own = row["pattern_id"] == ref.pattern_id
            called = f", which this detector calls {ref.pattern_id}" if own else ""
            lines.append(f"{name}{called}: {state}")
        more = f"; and {len(named) - MOST} more" if len(named) > MOST else ""
        return (
            " The patterns that it names, by the banks' public keys and the signed withdrawals in Meko now:"
            f" {'; '.join(lines)}{more}."
        ), ids


def counted(decision: Mapping[str, Any]) -> set[Ref] | None:
    """The patterns that a turn says counted, each by its signer's key and the hash of its signed content, or
    None if the turn does not say it. Its fields may hold anything."""
    if decision["exchange"] is None:
        return None if decision["patterns"] else set()
    try:
        return {_ref_of(row) for row in decision["exchange"]["patterns"] if row["counted"]}
    except Exception:
        return None


def _ref_of(row: Mapping[str, Any]) -> Ref:
    return _ref({"pattern_id": row["number"], "run": row["run"], "sha256": row["sha256"],
                 "signer": row["key"]})  # fmt: skip


def _withdrawn(why: Mapping[str, str]) -> str:
    return f"withdrawn by {why['by']} at {why['at']}, because {REASONS[why['reason']]}"
