"""The lookups that the investigator may ask for, and the transport that lets nothing but reads through.

The model never calls Meko. It names one of :data:`TOOLS` (or, for a question
about cases, of :data:`CASE_TOOLS`) and gives one string. :class:`Desk` checks both,
asks Meko through a ``MemoryGateway`` as any other part of the project does (so a live call would be metered
in the ledger), and hands back plain items.

**Read only, twice.** The desk has no lookup that writes. And its gateway talks to Meko through
:class:`ReadOnly`, which refuses every tool outside :data:`READS` whoever asks for it (for the exchange of two
banks also :data:`LISTING`, which is a read, too). What a lookup still
leaves behind is Meko's own: a conversation that the search belongs to, and its log of searches.

**What comes back is untrusted.** Any agent of a Meko account can write there. So an item keeps three things
apart: ``found`` is Meko's text; ``code_check`` is what our code verified about it, in fixed words; ``cite``
lists the only ids that an answer may give for it, each in the form of an id of ours or Meko's. ``rejected``
names the ids that code refuses, and why: a "confirmed pattern" without our detectors' signature is one.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Mapping
from typing import Any

from rta.detect.decision_record import NotADecision, look_at, read_turn, render
from rta.detect.exchange_record import read_part, whole_text
from rta.detect.shared_patterns import (
    BAD_SIGNATURE,
    NOT_A_PATTERN,
    OTHER_DATAPACK,
    TEXT_CHANGED,
    TOO_FEW_STEPS,
    UNSIGNED,
    SharedPatterns,
)
from rta.investigate.signers import Found, Signers, counted
from rta.investigate.world import Memory
from rta.memory import BudgetExceeded, MekoError, MemoryGateway, MemoryHit
from rta.memory.gateway import case_file_content
from rta.memory.reads import case_file_bytes, list_conversations, read_turns
from rta.memory.transport import send
from rta.playbooks import PlaybookLibrary, parse_passage, passage
from rta.world.generator import dumps_json

AGENT = "rta-investigator"
MAX_LOOKUPS = 8
RESULTS = 5  # of each kind that a search returns
MAX_QUERY = 300
MAX_TEXT = 2_000  # characters of one memory or passage that an item keeps
MAX_CITE = 100  # ids of one item
MAX_ITEM = 20_000  # characters of one item in the session file. A decision turn of ours takes up to 9,000.
MAX_ITEMS = 40_000  # and of all items of one lookup
DECIDER = "rta-decider"  # whose conversations hold the decision turns

# What each lookup is, in the words that the model gets.
TOOLS: Mapping[str, str] = {
    "open_decision": "The decision that a detector logged at an event: score, action, what gave the score,"
    " every recalled memory and what code decided about it. Argument: the event id, such as ev-00123.",
    "open_case_file": "The case file that a decision names. Argument: its sha256, from a decision that you"
    " have opened.",
    "search_patterns": "Patterns that are stored as confirmed attacks, and knowledge-base passages, by"
    " meaning. Argument: a description in words.",
    "search_signals": "What the detectors noted about single events, by meaning. Argument: a description in"
    " words.",
    "search_knowledge": "The knowledge base: the bank's playbooks and the cards of confirmed patterns, by"
    " meaning. Argument: a description in words.",
}

# One more, only for a question about cases (rta.investigate.touched). It says what there is to open, and
# nothing about why.
LIST_DECISIONS = "list_decisions"
CASE_TOOLS: Mapping[str, str] = {
    **TOOLS,
    "search_patterns": "Patterns that are stored as confirmed attacks, withdrawals of such patterns, and"
    " knowledge-base passages, by meaning. Argument: a description in words.",
    LIST_DECISIONS: "The decision turns that name our own detector's run, in the cases in which one pattern"
    " counted: the event, the case, the action, and whether the pattern counted there. To see why, open the"
    " decision. Argument: the pattern's full name, such as bank-x/x-1/pattern-99, from the `cite` list of an"
    " item that came back.",
}

READS = frozenset(
    {
        "artifact_get",
        "context_search",
        "conversation_create",  # Meko wants a conversation before a search
        "conversation_get",
        "conversation_list",
        "knowledgebase_search",
        "memory_search",
    }
)

LISTING = frozenset({"memory_get_all"})  # for the withdrawals of rta.detect.exchange alone

EVENT = re.compile(r"ev-\d{1,9}")
CASE = re.compile(r"case-\d{1,9}")
RUN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
SHA256 = re.compile(r"[0-9a-f]{64}")
_IDS = re.compile(
    rf"{EVENT.pattern}|{SHA256.pattern}|(?:[A-Za-z0-9._-]{{1,64}}/){{0,2}}pattern-\d{{1,6}}(?:#[0-9a-f]{{8}})?"
    rf"|{CASE.pattern}"
    r"|confirmed-\d{1,6}|PB-[A-Z0-9-]{1,40}(?:/[A-Za-z -]{1,40})?|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
)

REJECTED = {
    UNSIGNED: "it says that it is a confirmed pattern, but carries no signature of our detectors",
    BAD_SIGNATURE: "its signature is wrong: it was changed, or signed with another key",
    OTHER_DATAPACK: "it was signed for another datapack",
    TEXT_CHANGED: "its text is not the one that was signed",
    NOT_A_PATTERN: "it is no pattern of our detectors",
}


class ReadOnly:
    """A transport that passes on the tools of :data:`READS` and refuses every other one unsent."""

    def __init__(self, inner: Any, sent: list[str] | None = None, reads: frozenset[str] = READS) -> None:
        self._inner, self._reads = inner, reads
        self.sent: list[str] = [] if sent is None else sent  # every tool passed on, in order

    def __getattr__(self, name: str) -> Any:
        if name == "upload_file":  # the second step of an upload goes past ``call``
            raise AttributeError(name)
        return getattr(self._inner, name)

    async def connect(self) -> ReadOnly:
        connect = getattr(self._inner, "connect", None)
        return self if connect is None else ReadOnly(await connect(), self.sent, self._reads)

    async def call(self, tool: str, args: Mapping[str, Any], *, reservation: Any = None) -> Any:
        if tool not in self._reads:
            raise MekoError(tool, "refused: the investigator only reads", "read_only")
        self.sent.append(tool)
        return await send(self._inner, tool, args, reservation)


class Refused(ValueError):
    """The lookup is not one that the investigator may make. The text is ours and goes to the model."""


class Desk:
    """One session's lookups: runs them, numbers them and keeps what an answer may cite."""

    def __init__(self, memory: Memory, session: str, *, clock: Callable[[], float] = time.monotonic) -> None:
        # Where detectors sign with keys of their own, their withdrawals are read from a listing.
        reads = READS | LISTING if memory.trust else READS
        inner = memory.transport if memory.gateway is None else memory.gateway.transport
        self.transport = ReadOnly(inner, reads=reads)
        if memory.gateway is None:
            self.gateway = MemoryGateway(self.transport, memory.datapacks, agent_id=AGENT, run_id=session)
        else:
            self.gateway = memory.gateway
            self.gateway.transport = self.transport  # from now on it only reads
        self._signatures = memory.key and SharedPatterns(
            str(memory.datapacks.patterns), session, AGENT, memory.key
        )
        self._signers = memory.trust and Signers(str(memory.datapacks.patterns), session, AGENT, memory.trust)
        self._runs = memory.runs
        self._playbooks = PlaybookLibrary()
        self._clock = clock
        self._turns: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] | None = None
        self._unread = 0  # the decider's conversations and turns that were left out
        self._not_whole = 0  # its turns that hold no complete decision
        self._no_case = 0  # our own detector's turns with a case id that is none
        self._files: dict[str, list[dict[str, Any]]] = {}  # sha256 -> the opened decisions that name it
        self.lookups: list[dict[str, Any]] = []

    @property
    def left(self) -> int:
        return MAX_LOOKUPS - len(self.lookups)

    async def look_up(self, tool: str, argument: str, note: str = "") -> dict[str, Any]:
        """Run one lookup and record it. A refused or failed one counts, too, and says why."""
        if self.left <= 0:
            raise RuntimeError("no lookup is left")
        started, before = self._clock(), len(self.transport.sent)
        items: list[dict[str, Any]] = []
        status, message = "ok", ""
        try:
            found = await self._run(tool, argument)
            if found is None:
                status, message = "failed", "Meko is not answering this session any more"
            elif found:
                items = _within(found)
                if left_out := len(found) - len(items):
                    message = f"{left_out} more items are left out for their length"
            else:
                status, message = "nothing", f"nothing was found{self._missing(tool)}"
        except Refused as exc:
            status, message = "refused", str(exc)
        except (MekoError, BudgetExceeded) as exc:  # a known code or a type, never a server's text
            status = "failed"
            message = f"Meko refused or failed the call ({getattr(exc, 'code', None) or type(exc).__name__})"
        except Exception as exc:  # whatever is stored there, the session goes on and says so
            status, message = "failed", f"what came back cannot be read ({type(exc).__name__})"
        lookup = {
            "n": len(self.lookups) + 1, "note": note, "tool": tool, "argument": argument, "status": status,
            "message": message, "items": items,
            "meko_calls": len(self.transport.sent) - before,
            "seconds": round(self._clock() - started, 2),
        }  # fmt: skip
        self.lookups.append(lookup)
        return lookup

    def _missing(self, tool: str) -> str:
        """What an empty answer may have missed."""
        if tool == LIST_DECISIONS:
            return self._left_out()
        if tool != "open_decision" or not self._unread:
            return ""
        return f"; {self._unread} conversations or turns of the decider could not be read"

    def _left_out(self) -> str:
        """What a list of the decisions may miss."""
        parts = []
        if self._unread:
            parts.append(f"; {self._unread} conversations or turns of the decider could not be read")
        if self._not_whole:
            parts.append(f"; {self._not_whole} of its turns hold no complete decision and are not listed")
        if self._no_case:
            parts.append(f"; {self._no_case} of its turns name no case in the usual form and are not listed")
        return "".join(parts)

    async def _run(self, tool: str, argument: str) -> list[dict[str, Any]] | None:
        lookups: dict[str, Callable[[str], Awaitable[list[dict[str, Any]] | None]]] = {
            "open_decision": self._decision,
            "open_case_file": self._case_file,
            "search_patterns": self._patterns,
            "search_signals": self._signals,
            "search_knowledge": self._knowledge,
        }
        if self._runs and self._signers:
            lookups[LIST_DECISIONS] = self._decisions_with
        if tool not in lookups:
            raise Refused("there is no such lookup")
        if tool.startswith("search_") and not (argument.strip() and len(argument) <= MAX_QUERY):
            raise Refused(f"a search needs a description of 1 to {MAX_QUERY} characters")
        return await lookups[tool](argument)

    # ----- searches ------------------------------------------------------------------------------

    async def _signals(self, query: str) -> list[dict[str, Any]] | None:
        recall = await self.gateway.recall_behavior(query, RESULTS)
        return None if recall.degraded else [self._signal(hit) for hit in recall.hits]

    async def _patterns(self, query: str) -> list[dict[str, Any]] | None:
        recall = await self.gateway.recall_pattern_candidates(query, RESULTS)
        if recall.degraded:
            return None
        if self._signers:
            await self._signers.refresh(self.gateway)
            memories = [h for h in recall.hits if h.source == "memory"]
            return [
                *map(self._signed, memories, self._signers.memories(memories)),
                *(self._passage(h) for h in recall.hits if h.source != "memory"),
            ]
        return [self._pattern(h) if h.source == "memory" else self._passage(h) for h in recall.hits]

    async def _knowledge(self, query: str) -> list[dict[str, Any]] | None:
        recall = await self.gateway.search_knowledge(query, RESULTS)
        return None if recall.degraded else [self._passage(hit) for hit in recall.hits]

    def _signal(self, hit: MemoryHit) -> dict[str, Any]:
        return _item(
            hit.id, "signal", {"text": hit.text[:MAX_TEXT], "search_score": hit.score},
            "a memory of the signals datapack. Its text was not checked and it is not signed, so nothing says"
            " who wrote it, and it confirms no attack.",
            [hit.id, _in_form(EVENT, hit.metadata.get("event_id")),
             _in_form(CASE, hit.metadata.get("case_id"))],
        )  # fmt: skip

    def _signed(self, hit: MemoryHit, said: Found) -> dict[str, Any]:
        """The item of a memory among the patterns of two banks. The text of a withdrawal names the datapack,
        whose id a session, which is published, does not show."""
        text = hit.text.replace(str(self.gateway.datapacks.patterns), "(this datapack)")
        found = {"text": text[:MAX_TEXT], "search_score": hit.score}
        item = _item(hit.id, said.kind, found, said.check, said.ids)
        if said.rejected:
            # Also under the name that the bank signed, if a genuine signature gives one: it is withdrawn.
            item["rejected"] = dict.fromkeys(said.ids[:2], said.rejected)
        return item

    def _pattern(self, hit: MemoryHit) -> dict[str, Any]:
        found = {"text": hit.text[:MAX_TEXT], "search_score": hit.score}
        if not self._signatures:
            check = "NOT CHECKED: this session has no key of the detectors, so nothing says who wrote it"
            return _item(hit.id, "pattern", found, check, [hit.id])
        pattern, note = self._signatures.rebuild(hit, {})
        reason = note.get("rejected")
        if pattern is None:
            words = REJECTED.get(str(reason), "its signed content cannot be read")
            # The name that it gives itself may be the name of a genuine one, so only its memory id counts.
            item = _item(hit.id, "pattern", found, f"REJECTED: {words}. It is no confirmed attack.", [hit.id])
            item["rejected"] = {hit.id: words}
            return item
        by = note["confirmed_by"]
        check = (
            f"signature valid: a holder of our detectors' key signed that {pattern.pattern_id} was confirmed"
            f" by an analyst as {by['feed_id']}, and that {by['run']} stored it"
        )
        if reason == TOO_FEW_STEPS:
            check += ". It has too few steps or channels for any case to match it by behaviour"
        return _item(hit.id, "pattern", found, check, [hit.id, pattern.pattern_id, by["feed_id"]])

    def _passage(self, hit: MemoryHit) -> dict[str, Any]:
        found = {"text": hit.text[:MAX_TEXT], "search_score": hit.score}
        if (known := self._playbooks.identify(hit.text)) is not None:
            book, section = known
            name = f"{book.playbook_id}/{section.heading}"
            if hit.text.split() == passage(book, section).split():
                check = "word for word a section of one of our playbooks"
                return _item(name, "playbook", found, check, [name, book.playbook_id])
            item = _item(hit.id, "document", found, f"REJECTED: it is not what {name} says", [hit.id])
            item["rejected"] = {hit.id: "it has the title of one of our playbooks, but another text"}
            return item
        title = (parse_passage(hit.text) or ("", None))[0]
        card = re.fullmatch(r"Pattern card (pattern-\d{1,6})", title)
        check = (
            "its title is that of a pattern card. Its text was not checked and it is not signed, so nothing"
            " says who wrote it: only the pattern itself proves a confirmation."
            if card else "not one of our playbooks or cards: nothing says who wrote it"
        )  # fmt: skip
        return _item(hit.id, "card" if card else "document", found, check, [hit.id, card and card[1]])

    # ----- decisions and case files --------------------------------------------------------------

    async def _decision(self, event_id: str) -> list[dict[str, Any]] | None:
        if not EVENT.fullmatch(event_id):
            raise Refused("open_decision needs an event id, such as ev-00123, and nothing else")
        if self._turns is None and not await self._read_turns():
            return None
        found = (self._turns or {}).get(event_id, [])
        items = []
        if self._signers and found:
            await self._signers.refresh(self.gateway)
        for decision, item in found[:RESULTS]:
            check = item["code_check"]
            if len(found) > 1:
                check += f" {len(found)} turns claim this event, so at least one is not what it says."
            if len(found) > RESULTS:
                check += f" Only {RESULTS} are shown."
            check += self._missing("open_decision").replace("; ", " ", 1) + ("." if self._unread else "")
            if sha256 := item["found"]["case_file_sha256"]:
                self._files.setdefault(sha256, []).append(decision)
            cite = item["cite"]
            if self._signers and decision["exchange"]:
                words, names = await self._signers.turn(self.gateway, decision)
                check, cite = check + words, _citable([*cite, *names])
            items.append({**item, "code_check": check, "cite": cite})
        return items

    async def _decisions_with(self, name: str) -> list[dict[str, Any]] | None:
        """The asking bank's decisions in every case in which one pattern counted, in the order in which Meko
        holds their turns. A turn does not say when it was logged. The pattern is told by its signer's key
        and the hash of its content, which code takes from a signature, never by the name in a turn."""
        if not any(name in item["cite"] for lookup in self.lookups for item in lookup["items"]):
            raise Refused(f"{LIST_DECISIONS} needs the full name of a pattern that a lookup brought back")
        if self._turns is None and not await self._read_turns():
            return None
        await self._signers.refresh(self.gateway)
        refs = self._signers.named(name)
        if len(refs) != 1:
            raise Refused("code found no valid signature for one pattern of this name")
        ours = [
            decision
            for turns in (self._turns or {}).values()
            for decision, _ in turns
            if decision["run_id"] in self._runs
        ]
        named = [decision for decision in ours if _in_form(CASE, decision["case_id"])]
        self._no_case = len(ours) - len(named)
        own = [(decision, _counted_in(refs[0], counted(decision))) for decision in named]
        touched = {decision["case_id"] for decision, said in own if said != "no"}
        times = Counter(decision["event_id"] for decision, _ in own)
        missing = self._left_out()
        twice = " More than one turn claims this event."
        return [
            _item(
                decision["event_id"], "listed_decision",
                {"case": decision["case_id"], "action": decision["action"], "the_pattern_counted": said},
                "from a turn that names our detector's run. A turn is not signed. Whether the pattern counted"
                " is told by the hash of its signed content" + missing + "."
                + (twice if times[decision["event_id"]] > 1 else ""),
                [decision["event_id"], decision["case_id"]],
            )
            for decision, said in own if decision["case_id"] in touched
        ]  # fmt: skip

    async def _read_turns(self) -> bool:
        """Every decision turn of the datapack by its event, read once per session. Meko has no search for
        a turn. A turn without a complete decision is left out. Whatever else cannot be read, or is too long
        to be shown, is left out and counted: one odd turn must not hide the others."""
        conversations = await list_conversations(self.gateway)
        if conversations is None:
            return False
        turns: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
        unread = not_whole = 0
        for conversation in conversations:
            if conversation.agent_id != DECIDER:
                continue
            try:
                messages = await read_turns(self.gateway, conversation)
            except Exception:  # Meko's error, or an answer that is no list of turns
                unread += 1
                continue
            if messages is None:
                return False
            for message in messages:
                if message.get("unreadable"):
                    unread += 1
                    continue
                try:
                    decision = {**read_turn(message), "exchange": read_part(message)}
                    item = _turn(decision, message)
                except NotADecision:
                    not_whole += 1
                    continue
                except Exception:  # its fields may hold anything
                    unread += 1
                    continue
                if _size(item) > MAX_ITEM:
                    unread += 1
                    continue
                turns.setdefault(item["id"], []).append((decision, item))
        self._turns, self._unread, self._not_whole = turns, unread, not_whole
        return True

    async def _case_file(self, sha256: str) -> list[dict[str, Any]] | None:
        if not SHA256.fullmatch(sha256):
            raise Refused("open_case_file needs a sha256 of 64 characters, and nothing else")
        decisions = self._files.get(sha256)
        if not decisions:
            raise Refused("no decision that you have opened names this case file")
        data = await case_file_bytes(self.gateway, sha256)
        if data is None:
            return None
        case = _case(data)
        if hashlib.sha256(data).hexdigest() != sha256:
            words = "its bytes do not have the sha256 that the decision turn names"
        elif case is None:
            words = (
                "its bytes have the sha256 that the decision turn names, but not the form of our case files"
            )
        else:
            words = ""
        if words:
            item = _item(sha256, "case_file", {}, f"REJECTED: {words}. Not shown.", [sha256])
            item["rejected"] = {sha256: words}
            return [item]
        same = any(
            all(
                case.get(key) == decision[key] for key in ("run_id", "case_id", "event_id", "score", "action")
            )
            for decision in decisions
        )
        check = (
            "its sha256, computed again from its bytes, is the one in the decision turn. Its event, score"
            f" and action {'agree' if same else 'DO NOT AGREE'} with that turn."
        )
        ids = [sha256, case.get("event_id"), case.get("case_id"), *_strings(case.get("evidence_ids"))]
        item = _item(sha256, "case_file", {"case_file": case}, check, ids)
        if _size(item) > MAX_ITEM:
            raise Refused("the case file is longer than any of ours, so it is not shown")
        return [item]


def _turn(decision: Mapping[str, Any], message: Mapping[str, Any]) -> dict[str, Any]:
    """The item of one decision turn. Raises :class:`NotADecision` for one whose ids are in no form of ours,
    and anything else for fields that cannot be read."""
    event_id, run = _in_form(EVENT, decision["event_id"]), _in_form(RUN, decision["run_id"])
    if event_id is None or run is None:
        raise NotADecision("its event or its run is no id of ours")
    text = whole_text(render(decision), decision["exchange"])
    check = (
        "read from a turn in a conversation that names the decider as its agent. A turn is not signed, so"
        " nothing proves who logged it. Its text"
        f" {'agrees' if message.get('output') == text else 'DOES NOT AGREE'} with its data."
    )
    sha256, book = _in_form(SHA256, (decision["case_file"] or {}).get("sha256")), decision["playbook"] or {}
    ids = [
        event_id, decision["case_id"], *decision["evidence_ids"], sha256,
        *(p["pattern_id"] for p in decision["patterns"]),
        *(m.get(key) for m in decision["memories"] for key in ("pattern_id", "confirmed_by", "memory_id")),
        *([book["playbook_id"], f"{book['playbook_id']}/{book['section']}"] if book else []),
        message["message_id"],
    ]  # fmt: skip
    data = {"run": run, "text": text, "for_the_analyst": look_at(decision), "case_file_sha256": sha256}
    return _item(event_id, "decision", data, check, ids)


def _counted_in(ref: Any, counted: set[Any] | None) -> str:
    return "not known" if counted is None else "yes" if ref in counted else "no"


def _size(value: Any) -> int:
    """How long it is in the session file. Deep nesting makes it long there, or cannot be written at all."""
    try:
        return len(dumps_json(value))
    except RecursionError:
        return MAX_ITEM + 1


def _within(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The first items that fit in one lookup."""
    total, kept = 0, []
    for item in items:
        total += _size(item)
        if total > MAX_ITEMS:
            break
        kept.append(item)
    return kept


def _case(data: bytes) -> dict[str, Any] | None:
    """The case file's content, if it is JSON in our canonical form, so its hash can be computed again from
    the content alone."""
    try:
        case = json.loads(data)
        return case if isinstance(case, dict) and case_file_content(case) == data else None
    except (ValueError, RecursionError):
        return None


def _in_form(form: re.Pattern[str], value: Any) -> str | None:
    return value if isinstance(value, str) and form.fullmatch(value) else None


def _strings(value: Any) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _item(
    item_id: str, kind: str, found: Mapping[str, Any], check: str, ids: Iterable[Any]
) -> dict[str, Any]:
    """One item (see the module docstring). Of ``ids`` only those in the form of an id are kept, each once:
    a memory's metadata may hold anything. At most :data:`MAX_CITE`."""
    return {
        "id": item_id, "kind": kind, "found": dict(found), "code_check": check, "cite": _citable(ids),
        "rejected": {},
    }  # fmt: skip


def _citable(ids: Iterable[Any]) -> list[str]:
    return list(dict.fromkeys(i for i in ids if isinstance(i, str) and _IDS.fullmatch(i)))[:MAX_CITE]
