"""What a completed live run outside the study may show in public (``rta publish``;
docs/publishing-live-runs.md): the results file ``docs/results/<kind>-live.json`` and, from that file alone,
the block of the kind's page (``rta.detect.publish_page``).

It reads one file, the ``live.json`` that ``rta showcase``, ``rta secondlive`` or ``rta library`` wrote, and
calls nothing. The rules:

- **Named fields only.** What is published is picked by name (:func:`_take`). A field that is in no list here
  stops the publication, and so does a missing one: the file is then not what this code knows.
- **Every value has a form** (:func:`form_of`): a count, a name from a fixed list, an id of the simulated
  world, a sentence that the run's own code writes. Nothing else passes, so nobody else's text is copied. The
  published file is checked with the same forms each time it is read.
- **At the end the whole text is searched** (:func:`refuse_private`) for the run's own datapacks and folder,
  and for what looks like a path, an email address or a key.

A refusal names the place of a value, never the value. FakeMeko's numbers come from the run's file. What it
does not hold of them (:data:`ON_FAKEMEKO`) is the dry run's, and a test counts it again.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from rta.detect import library_live, second_live, shared_patterns, showcase
from rta.detect.pattern_cards import CURATOR
from rta.detect.recall_report import CLASSES
from rta.detect.run import AGENT_NAMES
from rta.detect.second_live import ACCEPTED, FIRST, NEITHER, OWN, SECOND, STRANGER, THIRD
from rta.memory.errors import KNOWN_CODES
from rta.memory.ledger import MONTHLY_CAPS

LIVE, DRY_RUN = "live", "fake-dry-run"  # a run's ``backend``
SHOWCASE, TWO, LIBRARY = "showcase", second_live.NAME, library_live.KIND.name
PAGES = {
    SHOWCASE: "live-showcase.md",
    TWO: "live-second-detector.md",
    LIBRARY: "pattern-library.md",
}

# Whether a start of the same run came before this one. The reason that was given for the new start is free
# text, so it is never published.
NO_EARLIER, WITHOUT_DATAPACKS, EARLIER = "none", "got no new datapacks", "other"

# The dry run's numbers that a live run's file does not hold.
ON_FAKEMEKO: dict[str, Any] = {
    SHOWCASE: {
        "stored": {
            "decision_turns": 233, "memories_written": 236, "playbooks_indexed": 6,
            "pattern_cards_indexed": 3, "case_files": 233, "token_records": 4,
        },
        "seen": {
            "updates_with_a_playbook_from_meko": 233, "updates_whose_search_returned_the_card": 20,
            "gap_searches_found_in_the_search_log": 88, "gaps_a_confirmation_changed": 5,
        },
        "look_at": [
            {"case_id": "case-0039", "attack": "W2-04", "action": "block", "score": 92},
            {"case_id": "case-0045", "attack": "W2-06", "action": "block", "score": 81},
            {"case_id": "case-0046", "attack": "W2-05", "action": "block", "score": 76},
        ],
    },
    TWO: {
        "customer": "C0107", "searches": 4, "came_back": 4, "verdicts": {shared_patterns.UNSIGNED: 4},
        "last_search": [
            {"planted": True, "verdict": shared_patterns.UNSIGNED},
            *[{"planted": False, "verdict": ACCEPTED}] * 3,
        ],
        "score": 71, "score_if_signed": 81, "flagged": False,
    },
}  # fmt: skip


class Refused(Exception):
    """Nothing is published. The message is safe to print: it holds no value of the run's file."""


# ----- the forms of the values ---------------------------------------------------------------------


@dataclass(frozen=True)
class Maybe:
    """None, or the form."""

    form: Any


@dataclass(frozen=True)
class Each:
    """A list of the form."""

    form: Any


@dataclass(frozen=True)
class Per:
    """An object whose names are among ``names`` and whose values have the form."""

    names: Iterable[str]
    form: Any


def _whole(value: Any) -> bool:
    return type(value) is int and 0 <= value < 1_000_000


def _amount(value: Any) -> bool:
    return _whole(value) or (type(value) is float and 0 <= value < 1_000_000)


def _flag(value: Any) -> bool:
    return type(value) is bool


def _text(pattern: str) -> Callable[[Any], bool]:
    form = re.compile(pattern)
    return lambda value: isinstance(value, str) and form.fullmatch(value) is not None


def _among(*names: Any) -> Callable[[Any], bool]:
    return lambda value: isinstance(value, str) and value in names


UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
RUN_IDS = {
    SHOWCASE: rf"showcase-{showcase.SEED}-\d{{8}}T\d{{6}}Z-[0-9a-f]{{6}}",
    TWO: rf"{TWO}-{second_live.SEED}-\d{{8}}T\d{{6}}Z-[0-9a-f]{{6}}",
    LIBRARY: rf"{LIBRARY}-\d{{8}}T\d{{6}}Z-[0-9a-f]{{6}}",
}
_CASE, _EVENT, _CAMPAIGN = _text(r"case-\d{4,6}"), _text(r"ev-\d{5,7}"), _text(r"W\d-\d{2}")
_ACTION = _among("allow", "step_up", "hold", "block")
_VERDICTS = (
    ACCEPTED, shared_patterns.NOT_A_PATTERN, shared_patterns.UNSIGNED, shared_patterns.BAD_SIGNATURE,
    shared_patterns.MALFORMED, shared_patterns.OTHER_DATAPACK, shared_patterns.TEXT_CHANGED,
    shared_patterns.TOO_FEW_STEPS,
)  # fmt: skip


# What the runs write under ``incomplete``: ``showcase._shown``, ``showcase_store.incomplete``,
# ``second_live._missing`` with ``noreuse_live._incomplete``, and ``library_live._incomplete``.
_N = r"-?\d{1,6}"
_AGENT = (
    rf"(?:{'|'.join((*AGENT_NAMES, CURATOR))})(?: of (?:{SECOND}|{THIRD}))?"
    rf"|stranger of {STRANGER}|{library_live.AGENT}"
)
_BUCKET = "|".join(MONTHLY_CAPS)
_WHY = (
    rf"meko: (?:{'|'.join(sorted(KNOWN_CODES))}|None)"
    rf"|ledger: (?:meko|reservation|named-month|monthly|reserved|run) budget for (?:{_BUCKET}) is used up"
    r" \(\d{1,6}\)"
    rf"|ledger: the quota ledger is unreadable or cannot be written; (?:{_BUCKET}) calls are refused"
    rf" until it is"
    r" repaired"
)
_STATE = r"[a-z][a-z_ ]{0,23}|failed: [A-Z][A-Za-z]{1,30}"
_STOPPED = rf"(?:{_AGENT}) stopped calling Meko \((?:{_WHY})\)"
_NOT_OPENED = rf"new conversations not opened: {_N} \(their turns are in the one before\)"
_DATABASE = (
    r"the event store stopped answering after \d{1,6} of \d{1,6} events: what it holds of this run is"
    r" unfinished"
    r" or unknown"
)
LINES = {
    SHOWCASE: (
        _STOPPED, _NOT_OPENED, _DATABASE,
        rf"(?:playbooks|cards) not indexed: {_N} \((?:{_STATE})\)",
        rf"(?:decision turns|complete decision turns|case files|token records) not stored: {_N}",
        rf"gap searches (?:not found in the search log|not asked again|not verified by Meko): {_N}"
        rf" \((?:{_STATE})\)",
        rf"events whose exact joins SQL answered otherwise than the code in process: {_N}",
    ),
    TWO: (
        _STOPPED, _NOT_OPENED,
        rf"(?:searches without an answer|memories not stored|decision turns not stored): {_N} of {_N}",
        r"the planted pattern's part ended early \(a Meko call failed: [A-Za-z_]{1,40}\)",
        r"the planted pattern never came back, so its rejection is not shown",
        rf"decision turns logged without the whole decision: {_N}",
    ),
    LIBRARY: (
        _STOPPED,
        rf"(?:texts|updates) without an answer: {_N} of {_N}",
        rf"memories in the datapack: (?:unknown|{_N}), not {_N}",
        rf"texts asked again: {_N} of {_N}",
    ),
}  # fmt: skip
# The database's own reason is a driver's word: the line is published without it.
_DATABASE_REASON = re.compile(
    r"(the event store stopped answering after \d{1,6} of \d{1,6} events) \([^\n]*\)"
    r"(: what it holds of this run is unfinished or unknown)"
)

_ROWS = (*second_live.OFFLINE, second_live.THIS)
_PLANTED = {
    "customer": _text(r"C\d{4}"), "searches": _whole, "came_back": _whole,
    "verdicts": Per(_VERDICTS, _whole),
    "last_search": Each({"planted": _flag, "verdict": _among(*_VERDICTS)}),
    "score": _whole, "score_if_signed": _whole, "flagged": _flag,
}  # fmt: skip
_RETURNED = {
    "first_search_of_signals": Per((FIRST, OWN, NEITHER), _whole),
    "first_search_of_patterns": Each({
        "confirmation": Maybe(_text(r"confirmed-\d{1,3}")), "rejected": Maybe(_among(*_VERDICTS)),
    }),
    "signals": Per((FIRST, OWN, NEITHER), _whole),
    "patterns_confirmed": _whole, "pattern_searches": _whole, "with_every_pattern": _whole,
    "with_none": _whole, "rejected": Per(_VERDICTS, _whole),
}  # fmt: skip
_COUNT = {"found": _whole, "of": _whole}
_BOTH = {"updates": _COUNT, "cases": _COUNT}
_SIDE = {
    "hit_at_3": _BOTH, "own_crew": _BOTH, "right_playbook": _BOTH,
    "rank": {"1": _whole, "2": _whole, "3": _whole}, "random_pick": _amount,
}  # fmt: skip
_SHARED = {"0": _whole, "1": _whole, "2": _whole, "3": _whole}
_STORED = dict.fromkeys(ON_FAKEMEKO[SHOWCASE]["stored"], _whole)
_SEEN = dict.fromkeys(ON_FAKEMEKO[SHOWCASE]["seen"], _whole)
# A run --without-gaps does not have these.
_GAPS = {"gap_searches_found_in_the_search_log", "gaps_a_confirmation_changed"}
_LOOK_AT = Each(
    {"case_id": _CASE, "attack": Maybe(_CAMPAIGN), "action": _among("hold", "block"), "score": _whole}
)


def form_of(public: Mapping[str, Any]) -> dict[str, Any]:
    """The form of a published file. ``public`` tells its kind and which of its optional parts it has."""
    kind = public.get("kind")
    if not _among(*PAGES)(kind):
        raise Refused("the results file names no kind of run that is published")
    form: dict[str, Any] = {
        "kind": _among(kind), "rehearsal": _flag, "run_id": _text(RUN_IDS[kind]),
        "started": _text(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00"), "minutes": _whole,
        "earlier_start": _among(NO_EARLIER, WITHOUT_DATAPACKS, EARLIER),
        "incomplete": Each(_text("|".join(f"(?:{line})" for line in LINES[kind]))),
    }  # fmt: skip
    if kind == SHOWCASE:
        seen = public.get("seen")
        gaps = isinstance(seen, Mapping) and not _GAPS.isdisjoint(seen)
        form |= {
            "events": _whole, "decided_otherwise": _whole, "turns_shortened": _whole, "stored": _STORED,
            "seen": {name: one for name, one in _SEEN.items() if gaps or name not in _GAPS},
            "look_at": _LOOK_AT,
            "database": Maybe({
                "database": _among("amp", "url"), "server_version": _text(r"\d{2}\.\d{1,2}"),
                "stopped": _flag, "patterns": Maybe(_whole), "cases": Maybe(_whole),
                "decisions": Maybe(_whole), "events_answered": _whole, "answered_otherwise": _whole,
            }),
            "fakemeko": {"stored": _STORED, "seen": _SEEN, "look_at": _LOOK_AT},
        }  # fmt: skip
    elif kind == TWO:
        planted = public.get("planted")
        ended = isinstance(planted, Mapping) and "error" in planted
        # That part can end before detector 3 is done, or after it, at the last search.
        events = public.get("events")
        without = ended and isinstance(events, Mapping) and THIRD not in events
        detectors = (FIRST, SECOND) if without else (FIRST, SECOND, THIRD)
        form |= {
            "events": dict.fromkeys(detectors, _whole),
            "decided_otherwise": dict.fromkeys(detectors, _whole),
            "campaigns": Each({
                "campaign_id": _CAMPAIGN, "playbook": _text(r"A\d{1,2}"),
                **dict.fromkeys(_ROWS, Maybe(_among(*CLASSES))),
            }),
            "genuine_customers": _whole, "genuine_flagged": dict.fromkeys(_ROWS, _whole),
            "catches": Each({
                "campaign_id": _CAMPAIGN, "event_id": _EVENT, "case_id": _CASE, "score": _whole,
                "action": _ACTION, "scores": dict.fromkeys(second_live.OFFLINE, _whole),
                "brought_by": Each({
                    "confirmation": _text(r"confirmed-\d{1,3}"), "signed_by": _text(RUN_IDS[TWO]),
                    "memory_id": _text(UUID), "turn": _whole,
                }),
            }),
            "returned": _RETURNED, "returned_on_fakemeko": _RETURNED,
            "planted": {"error": _text(r"[A-Za-z_]{1,40}")} if ended else _PLANTED,
            "planted_on_fakemeko": _PLANTED,
        }  # fmt: skip
    else:
        form |= {
            "library": {"patterns": _whole, "different_texts": _whole},
            "asked": {"texts": _whole, "answered": _whole, "repeated": _whole},
            "updates": {"covered": _whole, "of": _whole}, "this_run": _SIDE, "fakemeko": _SIDE,
            "answers": {
                "fewer_than_three": _whole, "hits_outside_the_library": _whole,
                "same_patterns_as_fakemeko": _SHARED, "same_texts_as_fakemeko": _SHARED,
                "repeats_the_same": _whole, "repeats_the_same_in_any_order": _whole,
            },
        }  # fmt: skip
    return form


def _name(key: Any) -> str:
    """A field's name for a message, if it is one: letters only, since a key or an id has digits."""
    return key if isinstance(key, str) and re.fullmatch(r"[a-z_]{1,40}", key) else "(withheld)"


def _check(value: Any, form: Any, where: str) -> None:
    if isinstance(form, Maybe):
        if value is not None:
            _check(value, form.form, where)
    elif isinstance(form, Each):
        if not isinstance(value, list):
            raise Refused(f"{where} is no list")
        for n, one in enumerate(value, 1):
            _check(one, form.form, f"{where}, entry {n}")
    elif isinstance(form, Per | dict):
        if not isinstance(value, dict):
            raise Refused(f"{where} is no object")
        names = set(form.names if isinstance(form, Per) else form)
        if unknown := [key for key in value if key not in names]:
            raise Refused(f"{where} has a field that this command does not know: {_name(unknown[0])}")
        if isinstance(form, dict) and (missing := [key for key in form if key not in value]):
            raise Refused(f"{where} lacks the field {missing[0]}")
        for key, one in value.items():
            _check(one, form.form if isinstance(form, Per) else form[key], f"{where}: {_name(key)}")
    elif not form(value):
        raise Refused(f"{where} is not of the form that may be published")


def check_public(public: Any) -> dict[str, Any]:
    """The published file as it is, or ``Refused``: every field known, every value of its form, and the counts
    in agreement with each other."""
    if not isinstance(public, dict):
        raise Refused("the results file is no JSON object")
    _check(public, form_of(public), "the results file")
    try:
        datetime.fromisoformat(public["started"])
    except ValueError:
        raise Refused("the results file: started is no date") from None
    kind = public["kind"]
    if kind == TWO:
        caught = {row["campaign_id"] for row in public["campaigns"] if row[second_live.THIS] is not None}
        planted = public["planted"]
        agree = [
            [c["campaign_id"] for c in public["catches"]] == sorted(caught),
            "error" in planted or planted["came_back"] == sum(planted["verdicts"].values()),
            "error" in planted or planted["came_back"] <= planted["searches"],
        ]
    elif kind == LIBRARY:
        sides = [public["this_run"], public["fakemeko"]]
        # The page's sentences speak of this library and no other.
        agree = [public["library"] == {"patterns": 60, "different_texts": 16}, public["updates"]["of"] == 224]
        agree += [public["updates"]["covered"] == side["hit_at_3"]["updates"]["of"] for side in sides]
        agree += [sum(side["rank"].values()) == side["hit_at_3"]["updates"]["found"] for side in sides]
    else:
        database = public["database"]
        counts = [] if database is None else [database[row] for row in ("patterns", "cases", "decisions")]
        agree = [
            public["decided_otherwise"] <= public["events"],
            None not in counts or database["stopped"],  # only a database that stopped has unknown counts
        ]
    if not all(agree):
        raise Refused("the run's counts do not agree with each other")
    return public


# ----- from the run's file -------------------------------------------------------------------------


def _take(row: Any, where: str, publish: Iterable[str], leave: Iterable[str] = ()) -> dict[str, Any]:
    """The fields ``publish`` of ``row``. It must have them all, and nothing that is in neither list."""
    if not isinstance(row, Mapping):
        raise Refused(f"{where} is no object")
    publish = tuple(publish)
    if missing := [key for key in publish if key not in row]:
        raise Refused(f"{where} lacks the field {missing[0]}")
    known = {*publish, *leave}
    if unknown := [key for key in row if key not in known]:
        raise Refused(f"{where} has a field that this command does not know: {_name(unknown[0])}")
    return {key: row[key] for key in publish}


def _rows(rows: Any, where: str) -> list[Any]:
    if not isinstance(rows, list):
        raise Refused(f"{where} is no list")
    return rows


# What every run's file holds and nobody publishes: ids, names, the server's folder, the ledger's numbers and
# the reason for another start.
_LEFT = (
    "backend", "again", "pool", "allocation", "reconciliation", "directory", "datapack_names", "probes",
    "waits", "datapacks", "memories", "degradations", "used", "calls", "status", "reason",
)  # fmt: skip
_COMMON = ("run_id", "started", "minutes", "incomplete")


def _verdict(value: Any) -> Any:
    """A reason for a rejection; what exactly was wrong with a malformed pattern stays in the run's folder."""
    malformed = isinstance(value, str) and value.startswith(f"{shared_patterns.MALFORMED}: ")
    return shared_patterns.MALFORMED if malformed else value


def _verdicts(counts: Any, where: str) -> dict[str, Any]:
    if not isinstance(counts, Mapping):
        raise Refused(f"{where} is no object")
    found: dict[str, Any] = {}
    for reason, n in counts.items():
        if not _whole(n):
            raise Refused(f"{where} is not of the form that may be published")
        found[_verdict(reason)] = found.get(_verdict(reason), 0) + n
    return found


def _showcase(record: Mapping[str, Any]) -> dict[str, Any]:
    if record.get("seed") != showcase.SEED:
        raise Refused(f"the page is about world {showcase.SEED}, and this run is not of it")
    got = _take(
        record, "live.json", (*_COMMON, "stored", "seen", "look_at", "decided_otherwise", "stats"),
        (*_LEFT, "seed", "memory", "agents", "showcase", "score", "event_store"),
    )  # fmt: skip
    stats, seen = got.pop("stats"), got.pop("seen")
    gaps = isinstance(seen, Mapping) and not _GAPS.isdisjoint(seen)
    shown = _take(
        seen, "live.json: seen",
        ("decision_turns_shortened_for_length", *(name for name in _SEEN if gaps or name not in _GAPS)),
        ("updates_naming_a_card", "retrieval_gaps_in_the_local_trace"),
    )  # fmt: skip
    if not isinstance(stats, Mapping) or "events" not in stats:
        raise Refused("live.json: stats lacks the field events")
    looked = [
        _take(
            row, "live.json: look_at", ("case_id", "attack", "action", "score"),
            ("event_id", "turn", "conversation", "patterns", "cards", "playbook", "case_file", "sha256"),
        )
        for row in _rows(got["look_at"], "live.json: look_at")
    ]  # fmt: skip
    database = None
    if ("event_store" in record) != ("store" in stats):
        raise Refused("live.json names a database without its counts, or the counts without the database")
    if "event_store" in record:
        kept = _take(
            stats["store"], "live.json: stats: store",
            ("patterns_recorded", "cases_written", "decisions_written", "events_answered",
             "answered_otherwise", "stopped"),
            ("backend", "world_id", "run_id", "world_loaded_now", "reuse_queries", "indicator_queries",
             "case_events_written", "events", "seconds"),
        )  # fmt: skip
        database = {
            **_take(record["event_store"], "live.json: event_store", ("database", "server_version")),
            "stopped": kept["stopped"] is not None, "patterns": kept["patterns_recorded"],
            "cases": kept["cases_written"], "decisions": kept["decisions_written"],
            "events_answered": kept["events_answered"], "answered_otherwise": kept["answered_otherwise"],
        }  # fmt: skip
    return {
        **got, "turns_shortened": shown.pop("decision_turns_shortened_for_length"), "seen": shown,
        "events": stats["events"], "look_at": looked, "database": database,
        "fakemeko": ON_FAKEMEKO[SHOWCASE],
    }  # fmt: skip


def _came_back(found: Any, where: str) -> dict[str, Any]:
    counts = ("signals", "patterns_confirmed", "pattern_searches", "with_every_pattern", "with_none")
    got = _take(
        found, where, ("first_search_of_signals", "first_search_of_patterns", *counts, "rejected")
    )  # fmt: skip
    first = []
    for row in _rows(got["first_search_of_patterns"], f"{where}: first_search_of_patterns"):
        one = _take(row, f"{where}: first_search_of_patterns", ("confirmed_by", "rejected"), ("memory_id",))
        first.append({"confirmation": _confirmation(one["confirmed_by"], where)[0],
                      "rejected": _verdict(one["rejected"])})  # fmt: skip
    return {
        **got, "first_search_of_patterns": first, "rejected": _verdicts(got["rejected"], f"{where}: rejected")
    }  # fmt: skip


def _confirmation(signer: Any, where: str) -> tuple[Any, Any]:
    """The analyst's confirmation that a pattern was signed for, and the run that signed it."""
    if signer is None:
        return None, None
    got = _take(signer, f"{where}: confirmed_by", ("feed_id", "run"), ("agent",))
    return got["feed_id"], got["run"]


def _two(record: Mapping[str, Any]) -> dict[str, Any]:
    if record.get("seed") != second_live.SEED or record.get("variant") != second_live.VARIANT.name:
        raise Refused(f"the page is about world {second_live.SEED} without reused identifiers")
    got = _take(
        record, "live.json",
        (*_COMMON, "comparison", "catches", "returned", "returned_on_fakemeko", "planted", "events",
         "decided_otherwise"),
        (*_LEFT, "seed", "variant", "memory", "agents", "run_ids", "used_by"),
    )  # fmt: skip
    compared = _take(
        got.pop("comparison"), "live.json: comparison", ("campaigns", "genuine_customers", "genuine_flagged"),
        ("seed",),
    )  # fmt: skip
    catches = []
    for row in _rows(got["catches"], "live.json: catches"):
        catch = _take(
            row, "live.json: catches",
            ("campaign_id", "event_id", "case_id", "score", "action", "scores", "brought_by"),
            ("playbook", "turn"),
        )  # fmt: skip
        brought = []
        for who in _rows(catch["brought_by"], "live.json: catches: brought_by"):
            one = _take(
                who, "live.json: catches: brought_by", ("confirmed_by", "memory_id", "turn"), ("pattern_id",)
            )
            confirmation, signer = _confirmation(one.pop("confirmed_by"), "live.json: catches: brought_by")
            brought.append({"confirmation": confirmation, "signed_by": signer, **one})
        catches.append({**catch, "brought_by": brought})
    return {
        **got, **compared, "catches": catches,
        "returned": _came_back(got["returned"], "live.json: returned"),
        "returned_on_fakemeko": _came_back(got["returned_on_fakemeko"], "live.json: returned_on_fakemeko"),
        "planted": _planted(got["planted"]), "planted_on_fakemeko": ON_FAKEMEKO[TWO],
    }  # fmt: skip


def _planted(planted: Any) -> dict[str, Any]:
    where = "live.json: planted"
    if isinstance(planted, Mapping) and "error" in planted:
        return _take(planted, where, ("error",))
    got = _take(planted, where, _PLANTED, ("memory_id",))
    last = [
        _take(row, f"{where}: last_search", ("planted", "verdict"), ("memory_id", "pattern_id"))
        for row in _rows(got["last_search"], f"{where}: last_search")
    ]
    return {
        **got, "verdicts": _verdicts(got["verdicts"], f"{where}: verdicts"),
        "last_search": [{**row, "verdict": _verdict(row["verdict"])} for row in last],
    }  # fmt: skip


def _library(record: Mapping[str, Any]) -> dict[str, Any]:
    got = _take(
        record, "live.json",
        (*_COMMON, "library", "asked", "updates", "this_run", "fakemeko", "answers"), _LEFT,
    )  # fmt: skip

    def side(name: str) -> dict[str, Any]:
        where = f"live.json: {name}"
        one = _take(got[name], where, _SIDE, ("missed", "accepted_patterns_mean"))
        for part in ("rank", "random_pick"):
            one[part] = _take(one[part], f"{where}: {part}", ("updates",), ("cases",))["updates"]
        return one

    return {**got, "this_run": side("this_run"), "fakemeko": side("fakemeko")}


_KINDS: dict[str, Callable[[Mapping[str, Any]], dict[str, Any]]] = {
    SHOWCASE: _showcase, TWO: _two, LIBRARY: _library,
}  # fmt: skip


def _earlier(again: Any) -> str:
    """What the reason of this start says of an earlier one (rta.detect.second_live.restarted has its own)."""
    if again is None:
        return NO_EARLIER
    own = rf"{RUN_IDS[TWO]}: {re.escape(second_live.NO_DATAPACKS)}"
    return WITHOUT_DATAPACKS if isinstance(again, str) and re.fullmatch(own, again) else EARLIER


def public_of(record: Any, *, rehearsal: bool = False) -> dict[str, Any]:
    """What may be published of the run whose ``live.json`` is ``record``, or ``Refused``. ``rehearsal``: the
    run is a dry run on FakeMeko, and the result says so."""
    if not isinstance(record, Mapping):
        raise Refused("live.json is no JSON object")
    kind = record.get("pool")
    if not isinstance(kind, str) or kind not in _KINDS:
        raise Refused(
            "this is no run of rta showcase, rta secondlive or rta library (one with --extra-word is not"
            " published this way)"
        )
    status, backend = record.get("status"), record.get("backend")
    if status == "failed":
        raise Refused("the run failed: only a completed run is published (the page says what to do)")
    if status != "completed":
        raise Refused("live.json does not say that the run completed; rta live runs has its end")
    if rehearsal and backend != DRY_RUN:
        raise Refused("a rehearsal takes a dry run, and this is none")
    if not rehearsal and backend != LIVE:
        raise Refused("the run did not use live Meko (a dry run goes with --rehearsal FOLDER)")
    picked = _KINDS[kind](record)
    lines = [
        _DATABASE_REASON.sub(r"\1\2", line) if isinstance(line, str) else line
        for line in _rows(picked["incomplete"], "live.json: incomplete")
    ]
    public = {
        "kind": kind, "rehearsal": rehearsal, "run_id": picked["run_id"], "started": picked["started"],
        "minutes": picked["minutes"], "earlier_start": _earlier(record.get("again")),
        **picked, "incomplete": lines,
    }  # fmt: skip
    return check_public(json.loads(json.dumps(public)))


# ----- the last look ---------------------------------------------------------------------------------

_SUSPECT = {
    "a path": re.compile(
        r"(?<![\w.])(?:/(?:home|work|root|tmp|var|etc|mnt|opt|usr|srv|Users)/|~/|[A-Za-z]:\\)"
    ),
    "an email address": re.compile(r"[\w.+-]+@[\w-]+\.\w+"),
    "a key": re.compile(r"(?i)\bbearer\b|\b(?:mko|sk|pat|ghp)[-_][A-Za-z0-9_-]{8,}"),
    "a long id or a key": re.compile(r"(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[A-Za-z0-9_-]{32,}"),
}  # fmt: skip


def refuse_private(text: str, public: Mapping[str, Any], record: Mapping[str, Any]) -> None:
    """The last look at what is written: nothing of the run's datapacks and folder, and nothing that looks
    like a path, an address or a key. The run's id and the memory ids that the page names are set aside."""
    known = {public["run_id"]}
    for catch in public.get("catches", ()):
        known |= {who["memory_id"] for who in catch["brought_by"]}
    private = [record.get("directory")]
    for part in ("datapacks", "datapack_names"):
        found = record.get(part)
        private += found.values() if isinstance(found, Mapping) else []
    if any(isinstance(value, str) and value and value in text for value in private):
        raise Refused("the text to publish names a datapack or the folder of the run")
    for one in known:
        text = text.replace(one, "")
    for what, pattern in _SUSPECT.items():
        if pattern.search(text):
            raise Refused(f"the text to publish holds what looks like {what}")


# ----- the files -------------------------------------------------------------------------------------


def dumps(public: Mapping[str, Any]) -> str:
    return json.dumps(public, indent=1, ensure_ascii=False) + "\n"


def results_name(kind: str) -> str:
    return f"{kind}-live.json"


def read_record(run: Path) -> dict[str, Any]:
    """The run folder's ``live.json``."""
    file = run / "live.json"
    if not file.is_file():
        runs = sorted(path.parent.name for path in run.glob("*/live.json"))
        inside = f"; it holds the runs {', '.join(runs)}: give one of them" if runs else ""
        raise Refused(f"there is no live.json in this folder{inside}")
    return _read(file, "live.json")


def read_public(file: Path) -> dict[str, Any]:
    """A published results file, checked again."""
    return check_public(_read(file, file.name))


def _read(file: Path, name: str) -> dict[str, Any]:
    try:
        found = json.loads(file.read_text("utf-8"))
    except (OSError, ValueError):
        raise Refused(f"{name} cannot be read as JSON") from None
    if not isinstance(found, dict):
        raise Refused(f"{name} is no JSON object")
    return found


@dataclass(frozen=True)
class Written:
    """What :func:`publish` wrote."""

    public: Mapping[str, Any]
    results: Path
    page: Path


def publish(run: Path, docs: Path, rehearsal: Path | None = None) -> Written:
    """Write the results file and the page's block of the run in the folder ``run``: into ``docs``, or with
    ``rehearsal`` into that folder, from a dry run and beside a copy of the page. Nothing is written if
    anything is refused."""
    from rta.detect.publish_page import filled

    record = read_record(run)
    public = public_of(record, rehearsal=rehearsal is not None)
    kind = public["kind"]
    page = docs / PAGES[kind]
    if rehearsal is None:
        results, to = docs / "results" / results_name(kind), page
        if results.exists() and read_public(results)["run_id"] != public["run_id"]:
            raise Refused(f"docs/results/{results.name} holds another run already")
    else:
        if rehearsal.resolve().is_relative_to(docs.resolve()):
            raise Refused("a rehearsal is never written into docs/")
        results, to = rehearsal / f"REHEARSAL-{results_name(kind)}", rehearsal / f"REHEARSAL-{page.name}"
    text, before = dumps(public), page.read_text("utf-8")
    after, block = filled(before, public)
    refuse_private(text, public, record)
    refuse_private(block, public, record)
    for file, content in ((results, text), (to, after)):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, "utf-8", newline="\n")
    return Written(public, results, to)
