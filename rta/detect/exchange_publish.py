"""What the exchange's live run may show in public (``rta exchange --publish RUN``; docs/exchange.md, "The
live run"): the results file ``docs/results/exchange-live.json`` and, from that file alone, the section "The
live result" of ``docs/exchange.md``.

The rules, the forms of the values and the last look are those of ``rta.detect.publish_live``: fields picked
by name, a form for every value, and nothing of the run's datapacks, folder, account or keys. The text must be
true whatever the run showed, so a worse number is said the same way as a better one.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from rta.detect import publish_live as rules
from rta.detect.exchange import REASONS
from rta.detect.exchange_live import LIVE, SOMEBODY, WATCHER
from rta.detect.exchange_story import BANKS, KIND, SEED
from rta.detect.noreuse import CUTOFF
from rta.detect.publish_live import DRY_RUN, EARLIER, NO_EARLIER, Each, Maybe, Refused, Written
from rta.detect.publish_page import _RESULT, _STATUS, HEADING, _incomplete, _listed, _n, _table, day, here
from rta.detect.run import AGENT_NAMES

RUN = LIVE.name  # the kind of run, and the name of its files
RESULTS, PAGE = f"{RUN}-live.json", "exchange.md"

_BANK = "|".join(BANKS)
_PATTERN = rules._text(rf"(?:{_BANK}) pattern-\d{{1,3}}")
_MEMORY = Maybe(rules._text(rules.UUID))
_TIME = rules._text(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_PER_BANK = dict.fromkeys(BANKS, rules._whole)
_N = r"\d{1,6}"
_WHO = rf"(?:{'|'.join(AGENT_NAMES)}) of (?:{_BANK})|{WATCHER}|{SOMEBODY}|reader"
LINES = (
    rf"(?:{_WHO}) stopped calling Meko \((?:{rules._WHY})\)",
    rf"(?:searches without an answer|memories not stored|decision turns not stored): -?{_N} of {_N}",
    rf"{_N} of {_N} listings of the withdrawals not read",
    rf"{_N} (?:withdrawals that did not reach Meko|decision turns logged without the whole decision"
    r"|decision turns that name no signer|new conversations not opened|case files not stored"
    r"|memories never seen in a listing|memories never found by a search)",
    r"no copy of the withdrawn pattern was planted",
    r"the decision of the story was not read back from Meko",
    r"the case file of the story's decision: (?:missing|differs)",
)
_AFTER = {
    "updates": rules._whole, "counted": rules._whole,
    "lost": Each({"event_id": rules._EVENT, "score_before": rules._whole, "score": rules._whole}),
}  # fmt: skip
_SEEN = {"by": Maybe(rules._amount), "not_by": Maybe(rules._amount)}


def form_of(public: Mapping[str, Any]) -> dict[str, Any]:
    """The form of the published file. ``public`` tells which memories were searched for."""
    return {
        "kind": rules._among(RUN), "rehearsal": rules._flag,
        "run_id": rules._text(rf"{LIVE.label}-\d{{8}}T\d{{6}}Z-[0-9a-f]{{6}}"),
        "started": rules._text(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00"), "minutes": rules._whole,
        "earlier_start": rules._among(NO_EARLIER, EARLIER), "processes": rules._whole,
        "incomplete": Each(rules._text("|".join(f"(?:{line})" for line in LINES))),
        "events": _PER_BANK, "decided_otherwise": _PER_BANK,
        "block": {
            "event_id": rules._EVENT, "case_id": rules._CASE, "score": rules._whole, "action": rules._ACTION,
            "alone": rules._whole, "on_fakemeko": rules._whole, "caught": rules._flag,
            "brought_by": Each({"pattern": _PATTERN, "signed_by": rules._among(*BANKS),
                                "memory_id": _MEMORY}),
        },
        "patterns": Each({
            "pattern": _PATTERN, "signed_by": rules._among(*BANKS),
            "confirmation": rules._text(r"confirmed-\d{1,3}"), "confirmed_at": _TIME,
            "derived_from": Each(_PATTERN), "withdrawn": rules._flag, "memory_id": _MEMORY,
        }),
        "withdrawal": Maybe({
            "by": rules._among(*BANKS), "at": _TIME, "reason": rules._among(*REASONS),
            "memory_id": _MEMORY,
        }),
        "after": dict.fromkeys(BANKS, _AFTER),
        "planted": _MEMORY,
        "delays": Each({
            "what": rules._text(rf"(?:{_BANK}) (?:pattern-\d{{1,3}}|withdrawal)"),
            "memory_id": rules._text(rules.UUID), "listed": _SEEN, "found": Maybe(_SEEN),
            "ended": rules._flag,
        }),
        "read_back": {
            "turn": rules._flag, "names_the_signers": rules._flag,
            "case_file": rules._among("matches", "differs", "missing"),
        },
    }  # fmt: skip


def check_public(public: Any) -> dict[str, Any]:
    """The published file as it is, or ``Refused``: every field known, every value of its form, and the counts
    in agreement with each other."""
    if not isinstance(public, dict):
        raise Refused("the results file is no JSON object")
    rules._check(public, form_of(public), "the results file")
    try:
        datetime.fromisoformat(public["started"])
    except ValueError:
        raise Refused("the results file: started is no date") from None
    block, names = public["block"], [row["pattern"] for row in public["patterns"]]
    agree = [
        block["caught"] == (block["score"] >= CUTOFF),
        all(public["decided_otherwise"][name] <= public["events"][name] for name in BANKS),
        len(set(names)) == len(names),
        {one["pattern"] for one in block["brought_by"]} <= set(names),
        (public["withdrawal"] is not None) == any(row["withdrawn"] for row in public["patterns"]),
    ]
    if not all(agree):
        raise Refused("the run's counts do not agree with each other")
    return public


def public_of(record: Any, *, rehearsal: bool = False) -> dict[str, Any]:
    """What may be published of the run whose ``live.json`` is ``record``, or ``Refused``. ``rehearsal``: the
    run is a dry run on FakeMeko, and the result says so."""
    if not isinstance(record, Mapping) or record.get("pool") != RUN:
        raise Refused("this is no run of rta exchange --memory live")
    if record.get("status") == "failed":
        raise Refused("the run failed: only a completed run is published")
    if record.get("status") != "completed":
        raise Refused("live.json does not say that the run completed; rta live runs has its end")
    if rehearsal and record.get("backend") != DRY_RUN:
        raise Refused("a rehearsal takes a dry run, and this is none")
    if not rehearsal and record.get("backend") != rules.LIVE:
        raise Refused("the run did not use live Meko (a dry run goes with --rehearsal FOLDER)")
    if record.get("seed") != SEED or record.get("variant") != KIND:
        raise Refused(f"the page is about world {SEED} without reused identifiers")
    got = rules._take(
        record, "live.json",
        (*rules._COMMON, "processes", "events", "decided_otherwise", "block", "patterns", "withdrawal",
         "after", "planted", "delays", "read_back"),
        (*rules._LEFT, "seed", "variant", "memory", "agents", "run_ids", "used_by", "public_keys", "until"),
    )  # fmt: skip

    delays = [
        {"found": None, "ended": False, **row} if isinstance(row, Mapping) else row
        for row in rules._rows(got.pop("delays"), "live.json: delays")
    ]
    public = {
        "kind": RUN, "rehearsal": rehearsal, "run_id": got["run_id"], "started": got["started"],
        "minutes": got["minutes"], "earlier_start": NO_EARLIER if record.get("again") is None else EARLIER,
        **got, "delays": delays,
    }  # fmt: skip
    return check_public(json.loads(json.dumps(public)))


def _memories(public: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Meko's ids of the memories that the page names."""
    rows = [*public["patterns"], *public["block"]["brought_by"], *public["delays"]]
    ids = {row["memory_id"] for row in rows} | {public["planted"]}
    if public["withdrawal"]:
        ids.add(public["withdrawal"]["memory_id"])
    return [{"memory_id": one} for one in ids if one is not None]


def refuse_private(text: str, public: Mapping[str, Any], record: Mapping[str, Any]) -> None:
    """The last look at what is written, also for the run's public keys."""
    keys = record.get("public_keys")
    if isinstance(keys, Mapping) and any(isinstance(key, str) and key in text for key in keys.values()):
        raise Refused("the text to publish holds a key")
    named = {"run_id": public["run_id"], "catches": [{"brought_by": _memories(public)}]}
    rules.refuse_private(text, named, record)


# ----- the section of the page ----------------------------------------------------------------------


def _name(bank: str) -> str:
    return BANKS[bank]


def _pattern(name: str) -> str:
    bank, _, number = name.partition(" ")
    return f"{number} of {_name(bank)}"


def seconds(seen: Mapping[str, Any] | None) -> str:
    """When a memory was seen for the first time, no more exactly than the looks at it were."""
    if seen is None:
        return "not asked"
    if seen["by"] is None:
        return "never" if seen["not_by"] is None else f"not after {seen['not_by']:.1f} s"
    if seen["not_by"] is None:
        return f"at the first look, {seen['by']:.1f} s"
    return f"{seen['by']:.1f} s, not yet after {seen['not_by']:.1f} s"


def _memory(memory_id: str | None) -> str:
    return "no id known" if memory_id is None else f"`{memory_id}`"


def block_of(public: Mapping[str, Any]) -> str:
    parts = [HEADING]
    if public["rehearsal"]:
        parts.append(
            "**REHEARSAL. This is a dry run on FakeMeko, not a run on live Meko.** It only shows how the"
            " block of a live run would look."
        )
    parts += [*_story(public), *_withdrawn(public), *_delays(public), _read_back(public["read_back"])]
    parts.append(_incomplete(public["incomplete"]))
    earlier = " It was not the first start of this run." if public["earlier_start"] == EARLIER else ""
    source = f"`{RESULTS}`" if public["rehearsal"] else f"[`results/{RESULTS}`](results/{RESULTS})"
    parts.append(
        f"It took {_n(public['minutes'], 'minute')}.{earlier} Every number of this section is from {source}."
    )
    return "\n\n".join(parts)


def _story(public: Mapping[str, Any]) -> Iterable[str]:
    block, events = public["block"], public["events"]
    other = sum(public["decided_otherwise"].values())
    against = (
        f"{_n(other, 'event')} of {sum(events.values()):,} {'was' if other == 1 else 'were'} decided"
        " otherwise than in the same run on FakeMeko."
    )
    yield (
        f"> On {day(public)} the story of world {SEED} ran on {here(public)}, up to the attack that it is"
        f" about: two banks, {_n(public['processes'], 'process', 'processes')}, a signing key for each."
        f" {against} One chosen development world with rules agents: not a result of the study."
    )
    counted = [_pattern(one["pattern"]) for one in block["brought_by"]]
    brought = f"It counts {_listed(counted)}." if counted else "**No recalled pattern counts in it.**"
    yield (
        f"**The attack.** `{block['event_id']}` of `{block['case_id']}` scores {block['score']}:"
        f" `{block['action']}`. That {'reaches' if block['caught'] else '**does not reach**'} the cutoff of"
        f" {CUTOFF}. On FakeMeko it scores {block['on_fakemeko']}, and offline {block['alone']} if each bank"
        f" has a Meko of its own. {brought}"
    )
    rows = [
        (
            _pattern(row["pattern"]) + (" (withdrawn)" if row["withdrawn"] else ""),
            f"`{row['confirmation']}`",
            _listed([_pattern(one) for one in row["derived_from"]]) if row["derived_from"] else "none",
            _memory(row["memory_id"]),
        )
        for row in public["patterns"]
    ]
    yield (
        _table(["Pattern", "The analyst's confirmation", "Its parents", "Its memory on Meko"], rows)
        if rows
        else "**No pattern was signed.**"
    )


def _withdrawn(public: Mapping[str, Any]) -> Iterable[str]:
    taken = public["withdrawal"]
    if taken is None:
        yield "**The withdrawal.** No pattern was withdrawn, so the run shows nothing of it."
        return
    after = public["after"]
    came = ", ".join(f"{row['updates']} of {_name(bank)}" for bank, row in after.items())
    counted = sum(row["counted"] for row in after.values())
    lost = sum(len(row["lost"]) for row in after.values())
    copy = (
        "No copy of it was planted."
        if public["planted"] is None
        else f"A copy was then planted without a new signature (memory `{public['planted']}`)."
    )
    reason = taken["reason"].replace("_", " ")
    yield (
        f"**The withdrawal.** {_name(taken['by'])} took back its pattern ({reason},"
        f" memory {_memory(taken['memory_id'])}). {copy} Case updates that got the pattern or a copy back"
        f" from a search after that: {came}. "
        + (
            "It counted in none of them."
            if counted == 0
            else f"**It counted in {counted} of them all the same**, as it does until a listing holds the"
            " withdrawal."
        )
        + f" {_n(lost, 'open case')} lost it."
    )


def _delays(public: Mapping[str, Any]) -> Iterable[str]:
    if not public["delays"]:
        return
    yield (
        "**When it shows up.** Seconds from Meko's answer to the write until the first answer that holds the"
        " memory. The looks were some seconds apart: where there are two numbers, it showed up between them."
    )
    rows = [
        (_what(row["what"]) + (" (ended early)" if row["ended"] else ""), seconds(row["listed"]),
         seconds(row["found"]))
        for row in public["delays"]
    ]  # fmt: skip
    yield _table(["Memory", "In a listing", "In a search"], rows)


def _what(name: str) -> str:
    bank, _, what = name.partition(" ")
    return f"the withdrawal of {_name(bank)}" if what == "withdrawal" else _pattern(name)


def _read_back(found: Mapping[str, Any]) -> str:
    if not found["turn"]:
        return "**Read back.** The decision on that event did not come back whole from Meko."
    signers = "names" if found["names_the_signers"] else "**does not name**"
    file = {
        "matches": "its case file has the bytes that the turn names",
        "differs": "**its case file has other bytes than the turn names**",
        "missing": "**its case file did not come back**",
    }[found["case_file"]]
    return (
        f"**Read back.** The decision on that event came back whole from Meko. It {signers} who taught the"
        f" detector, and {file}."
    )


def filled(page: str, public: Mapping[str, Any]) -> tuple[str, str]:
    """The page with the run's date and its section, and the section alone."""
    block = f"\n{block_of(public)}\n"
    for name, places in (("live-status", _STATUS.findall(page)), ("live-result", _RESULT.findall(page))):
        if len(places) != 1:
            raise Refused(f"the page needs one place marked {name}, and has {len(places)}")
    status = f"ran on {here(public)} on {day(public)} ([the live result](#the-live-result))"
    page = _STATUS.sub(lambda m: m[1] + status + m[3], page)
    return _RESULT.sub(lambda m: m[1] + block + m[3], page), block


def publish(run: Path, docs: Path, rehearsal: Path | None = None) -> Written:
    """Write the results file and the page's section of the run in the folder ``run``: into ``docs``, or with
    ``rehearsal`` into that folder, from a dry run and beside a copy of the page. Nothing is written if
    anything is refused."""
    record = rules.read_record(run)
    public = public_of(record, rehearsal=rehearsal is not None)
    page = docs / PAGE
    if rehearsal is None:
        results, to = docs / "results" / RESULTS, page
        if results.exists() and check_public(rules._read(results, RESULTS))["run_id"] != public["run_id"]:
            raise Refused(f"docs/results/{RESULTS} holds another run already")
    else:
        if rehearsal.resolve().is_relative_to(docs.resolve()):
            raise Refused("a rehearsal is never written into docs/")
        results, to = rehearsal / f"REHEARSAL-{RESULTS}", rehearsal / f"REHEARSAL-{PAGE}"
    text = rules.dumps(public)
    after, block = filled(page.read_text("utf-8"), public)
    refuse_private(text, public, record)
    refuse_private(block, public, record)
    for file, content in ((results, text), (to, after)):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, "utf-8", newline="\n")
    return Written(public, results, to)
