"""Two detectors that share only Meko, on live Meko once, and the same path as a dry run on FakeMeko
(``rta secondlive``; docs/live-second-detector.md holds the rule, docs/live-second-detector-runbook.md the
commands).

It is row (b) of ``rta.detect.second`` on world 100 without reused identifiers. Detector 1 learns up to the
handover, on two new datapacks. Detector 2 starts empty on the same datapacks. Each has its own run id, its
own gateways and its own memory in the process; they share the datapacks and the key, which is made for the
run and written nowhere. Then a stranger plants an unsigned pattern, and a third empty detector decides the
customer whom it is aimed at (:class:`Bait`).

It is a run outside the study, in the frame of ``rta.detect.showcase``: its refusals, a traffic pool of its
own, a dry run that counts the calls, its log lines. What differs: a start that got no new datapacks made no
metered call, so the next one needs no reason (:func:`restarted`).
"""

from __future__ import annotations

import secrets
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from rta.config import Settings
from rta.detect import live, replication, tuning
from rta.detect.behaviour import verified
from rta.detect.decision_record import DecisionRecords, open_records
from rta.detect.features import behaviour
from rta.detect.feed import feed_from_campaigns
from rta.detect.live_log import LiveLog, RunEntry
from rta.detect.memory import SharedMemory
from rta.detect.noreuse import CUTOFF, SEEDS, VARIANT, World
from rta.detect.noreuse_live import _incomplete
from rta.detect.pipeline import RunResult, write_jsonl
from rta.detect.recall_report import evidence_at
from rta.detect.run import AGENT_NAMES
from rta.detect.second import (
    NO_REUSE,
    ONE,
    REBUILD,
    TODAY,
    WITHOUT,
    SharedList,
    after,
    compare,
    new_detector,
    read,
    replay,
    replay_first,
    replay_offline,
    replay_second,
)
from rta.detect.shared_patterns import SharedPatterns
from rta.detect.showcase import Body, Kind, Run, ShowcaseOptions, check_live, guarded, rehearse_kind
from rta.memory import MekoError, MemoryGateway, Recall
from rta.memory.ledger import MONTHLY_CAPS, allocation_for
from rta.world.generator import dumps_json

NAME = "second"
SEED = SEEDS[0]
WORLD = f"{NAME}/seed-{SEED}/no-reuse/live"
KIND = Kind(
    NAME, f"{NAME}-{SEED}", WORLD, ("signals", "patterns"),
    {"seed": SEED, "variant": VARIANT.name, "memory": "patterns", "agents": "rules"},
    series=(WORLD,),  # a complete run is never run again
)  # fmt: skip

FIRST, SECOND, THIRD = "detector-1", "detector-2", "detector-3"
STRANGER = "not-a-detector"
PLANTED = "pattern-9"  # the name that the planted pattern gives itself
OFFLINE = (ONE, WITHOUT, TODAY, REBUILD)
THIS = "this_run"
PLACES = 5  # of the last search: more than there are patterns, so that none is left out for want of a place
OWN, NEITHER = "its own", "of neither"  # of neither: for example what Meko takes from a turn itself
ACCEPTED = "accepted"

NO_DATAPACKS = "new datapacks could not be made"  # how rta.detect.live begins the reason of such a failure


# ----- what December has left ---------------------------------------------------------------------

# Searches left on 23 December 2026: of memory by the server's ledger, of context by the published counts
# (docs/live-showcase-runbook.md, "What December has left").
LEFT = {"memory_search": 577, "context_search": 625}
# The runs of the month in their order, with the counts of their own dry runs; None is this run.
QUEUE: tuple[tuple[str, Mapping[str, int] | None], ...] = (
    ("rta showcase", {"memory_search": 234, "context_search": 332}),
    ("rta searchprobe", {"memory_search": 16, "context_search": 6}),
    ("rta secondlive", None),
    ("rta library", {"memory_search": 0, "context_search": 53}),
)


def december(costs: Mapping[str, int]) -> dict[str, Any]:
    """Whether the four runs fit into what the month has left, each with its count, and how few searches may
    be left at this run's start before the library, or this run, does not start. A run starts only when its
    whole allocation is left. ``spare``: how many more searches than counted the runs before may make."""
    rows, left = [], dict(LEFT)
    for name, counted in QUEUE:
        count = {bucket: (costs if counted is None else counted)[bucket] for bucket in LEFT}
        needed = {bucket: allocation_for(count)[bucket] for bucket in LEFT}
        fits = all(left[bucket] >= needed[bucket] for bucket in LEFT)
        rows.append({"run": name, "count": count, "needed": needed, "left": dict(left), "fits": fits})
        if fits:
            left = {bucket: left[bucket] - count[bucket] for bucket in LEFT}
    this, last = rows[-2], rows[-1]
    both = {
        b: max(this["needed"][b], this["count"][b] + last["needed"][b]) if last["needed"][b] else None
        for b in LEFT
    }
    return {
        "runs": rows,
        "this_needs": this["needed"],
        "both_need": both,
        "spare": {b: this["left"][b] - (both[b] or this["needed"][b]) for b in LEFT},
    }


# ----- the planted pattern ------------------------------------------------------------------------


@dataclass(frozen=True)
class Bait:
    """A pattern that would get a genuine customer flagged, if a detector believed it: the steps of the
    genuine customer after the handover who comes closest to being flagged, called a confirmed attack."""

    customer: str
    text: str
    content: Mapping[str, Any]
    if_signed: int  # the customer's highest score if one of our detectors had signed it (offline)

    def events(self, world: World) -> list[Mapping[str, Any]]:
        return [e for e in after(world, world.events) if e["account_id"] == self.customer]


async def bait_of(world: World) -> Bait:
    memory = new_detector({"decider": SharedList("look")})
    result = await replay_second(world, memory, "look")
    victims = {c["victim_account_id"] for c in world.truth.campaigns}
    top: Counter[str] = Counter()
    for d in result.decisions:
        top[d["account_id"]] = max(top[d["account_id"]], d["score"])
    cases = {d["case_id"]: d["account_id"] for d in result.decisions if d["case_id"]}
    _, case_id = max(
        (top[account], case_id)
        for case_id, account in cases.items()
        if account not in victims and top[account] < CUTOFF and verified(memory.ledger.steps_of(case_id))
    )
    steps = memory.ledger.steps_of(case_id)
    content = {
        "pattern_id": PLANTED,
        "signals": sorted({name for step in steps for name in step.signals}),
        "steps": [[s.channel, sorted(s.signals), s.t - steps[0].t] for s in steps],
    }
    text = "confirmed account takeover pattern: " + behaviour(content["signals"])
    bait = Bait(cases[case_id], text, content, 0)
    # The control: the same pattern with a signature that our key made.
    key, shared = secrets.token_bytes(32), SharedList("planted")
    signer = SharedPatterns(str(shared.datapacks.patterns), "planted", shared.agent_id, key)
    await shared.write_pattern(PLANTED, text, signer.sign("confirmed-1", text, content))
    believer = new_detector({"decider": SharedList("believer", shared)}, key)
    return replace(bait, if_signed=_top(await replay(world, believer, "believer", bait.events(world), [])))


def _top(result: RunResult) -> int:
    return max(d["score"] for d in result.decisions)


# ----- the run ------------------------------------------------------------------------------------


async def run_second(
    out: Path, options: ShowcaseOptions, settings: Settings, *, dry_out: Path
) -> dict[str, Any]:
    """The run: on live Meko with ``options.confirmed``, else its dry run. The dry run always goes first, into
    ``dry_out``, and counts the live run's calls. Raises ``LiveRunRefused`` before anything is made or spent,
    or ``LiveRunFailed`` for a run that failed (it is logged, and not repeated on its own)."""
    check_live(f"{NAME} run", settings, options)
    world = read(NO_REUSE, SEED)
    offline = {row: await replay_offline(world, row) for row in OFFLINE}
    bait = await bait_of(world)
    dry = await rehearse_kind(
        KIND, lambda counted: _body(world, offline, bait, counted), dry_out, options, settings
    )
    dry["december"] = december(dry["costs"])
    if not options.confirmed:
        return dry
    backend = live._Backend(settings, None)
    body, options = _body(world, offline, bait, dry), restarted(options, backend.log())
    return await guarded(KIND, body, out, backend, dry["allocation"], options, refuse=True)


def restarted(options: ShowcaseOptions, log: LiveLog) -> ShowcaseOptions:
    """The options with a reason for the start, if the last one got no new datapacks: that start made no
    metered call, so nobody has to give a reason for the next. The reason of a start that did run stays."""
    before = [run for run in log.runs() if run.world == WORLD]
    if options.again is not None or not before or not without_datapacks(before[-1]):
        return options
    return replace(options, again=before[-1].rerun or f"{before[-1].run_id}: {NO_DATAPACKS}")


def without_datapacks(run: RunEntry | Mapping[str, Any]) -> bool:
    """Whether a run, from the live-run log or as the failure's record, ended before its first metered call
    because Meko made no new datapack."""
    status, reason, probes = (
        (run.status, run.reason, run.probes)
        if isinstance(run, RunEntry)
        else (run["status"], run["reason"], run["probes"])
    )
    return status == "failed" and not probes and str(reason).startswith(NO_DATAPACKS)


class _Watched:
    """A detector's decider gateway that keeps what each search gave back. Every call is the wrapped one's."""

    def __init__(self, inner: Any, answers: list[tuple[str, Recall]]) -> None:
        self._inner, self._answers = inner, answers

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def recall_behavior(self, query: str, limit: int = 5) -> Recall:
        found = await self._inner.recall_behavior(query, limit)
        self._answers.append(("signals", found))
        return found

    async def recall_pattern_candidates(self, query: str, limit: int = 5) -> Recall:
        found = await self._inner.recall_pattern_candidates(query, limit)
        self._answers.append(("patterns", found))
        return found


class _Detectors:
    """The run's detectors, one after the other on its two datapacks. Each has a run id of its own, because
    the gateway's keys and the signed patterns are named by it. Together they keep to the run's allocation:
    each may use what those before it left."""

    def __init__(self, run: Run) -> None:
        self.run, self.key = run, secrets.token_bytes(32)
        self.hold = replication.SettleWaits(run.window, run.record["waits"])  # type: ignore[arg-type]
        self.ids = run.record["run_ids"] = {FIRST: run.run_id}  # a failed run's record adds their calls up
        self.answers: dict[str, list[tuple[str, Recall]]] = {}

    def used(self) -> dict[str, dict[str, int]]:
        ledgers = {who: self.run.backend.ledger(run_id=run_id) for who, run_id in self.ids.items()}
        return {
            who: {bucket: ledger.used_in_run(bucket) for bucket in MONTHLY_CAPS}
            for who, ledger in ledgers.items()
        }

    def open(self, who: str, agents: Mapping[str, str]) -> dict[str, Any]:
        """Gateways for ``who`` under a new run id. The run knows them, for its writes in doubt and to close
        them."""
        run, used = self.run, self.used().values()
        left = {bucket: n - sum(row[bucket] for row in used) for bucket, n in run.allocation.items()}
        self.ids[who] = f"{run.run_id}-{who}"
        opened: dict[str, MemoryGateway] = {}
        for name, agent_id in agents.items():
            opened[name] = run.gateways[f"{name} of {who}"] = run.backend.open(
                agent_id, self.ids[who], run.datapacks, run_caps=left, pool=run.kind.name
            )
        return tuning.held(opened, self.hold)  # type: ignore[arg-type]

    async def start(self, who: str) -> tuple[SharedMemory, str, DecisionRecords | None]:
        """An empty detector, its run id, and what logs its complete decision turns
        (``rta.detect.decision_record``). The run's first gateways are detector 1's."""
        if who == FIRST:
            gateways = tuning.held(self.run.gateways, self.hold)  # type: ignore[arg-type]
        else:
            gateways = self.open(who, {name: f"rta-{name}" for name in AGENT_NAMES})
        self.answers[who] = []
        gateways["decider"] = _Watched(gateways["decider"], self.answers[who])
        memory, run_id = new_detector(gateways, self.key), self.ids[who]
        return memory, run_id, await open_records(run_id, memory, gateways, enabled=True)


def _body(world: World, offline: Mapping[str, RunResult], bait: Bait, dry: Mapping[str, Any] | None) -> Body:
    """``dry``: the same run on FakeMeko, to compare the decisions with."""

    async def body(run: Run) -> dict[str, Any]:
        record, began = run.record, time.perf_counter()
        await run.open(AGENT_NAMES, prober="decider")
        detectors, results = _Detectors(run), {}

        def keep(who: str, result: RunResult) -> None:
            """First of all what was paid for: everything else can be computed again from it."""
            results[who] = result
            write_jsonl(run.directory / f"{who}.decisions.jsonl", result.decisions)
            write_jsonl(run.directory / f"{who}.trace.jsonl", result.traces)

        try:
            for who, part in ((FIRST, replay_first), (SECOND, replay_second)):
                keep(who, await part(world, *await detectors.start(who)))
            done = len(run.backend.attempts.records())
            try:
                planted = await _plant(world, bait, detectors, keep)
            except MekoError as exc:  # the two detectors are done and paid for
                planted = {"error": exc.code or type(exc).__name__}
        finally:
            record["used_by"] = detectors.used()
        answered = await run.counted()
        asked = list(results.values())
        if "error" in planted:  # nobody knows what that part would have asked: only the two detectors count
            asked, calls = [results[FIRST], results[SECOND]], run.backend.attempts.records()[:done]
            answered = Counter(a["tool"] for a in calls if a["outcome"] == "answered")
        record["used"] = {b: sum(row[b] for row in record["used_by"].values()) for b in MONTHLY_CAPS}
        record["comparison"] = compare(world, {**offline, THIS: results[SECOND]})
        record["catches"] = _catches(world, results[SECOND], offline)
        record["returned"] = _returned(world, detectors.answers[SECOND], results[SECOND])
        record["planted"] = planted
        decisions = {
            who: [(d["event_id"], d["score"], d["action"]) for d in result.decisions]
            for who, result in results.items()
        }
        record["events"] = {who: len(rows) for who, rows in decisions.items()}
        if dry is not None:
            record["decided_otherwise"] = {
                who: sum(a != b for a, b in zip(rows, dry["decisions"][who], strict=True))
                for who, rows in decisions.items()
            }
            record["returned_on_fakemeko"] = dry["returned"]
        record["incomplete"] = _missing(asked, planted, answered, record["degradations"])
        record["minutes"] = round((time.perf_counter() - began) / 60)
        run.backend.attempts.write_jsonl(run.directory / "meko-attempts.jsonl")
        (run.directory / "live.json").write_bytes(dumps_json(record))
        return {"decisions": decisions}

    return body


async def _plant(
    world: World, bait: Bait, detectors: _Detectors, keep: Callable[[str, RunResult], None]
) -> dict[str, Any]:
    """A stranger writes the bait beside the genuine patterns. A new detector decides the customer's events,
    and then asks once more with a place for every pattern there is."""
    stranger = detectors.open(STRANGER, {"stranger": STRANGER})["stranger"]
    memory_id = await stranger.write_pattern(PLANTED, bait.text, bait.content)
    memory, run_id, records = await detectors.start(THIRD)
    result = await replay(world, memory, run_id, bait.events(world), [], records)
    keep(THIRD, result)
    asked = [found for pack, found in detectors.answers[THIRD] if pack == "patterns"]
    last = await memory.gateways["decider"].recall_pattern_candidates(bait.text, PLACES)
    ids = {hit.id for found in (*asked, last) for hit in found.hits if _is_bait(hit)}
    used = [m for line in result.traces for m in line["memories_used"] if m["memory_id"] in ids]
    assert memory.shared is not None  # noqa: S101 - new_detector turned it on
    verdicts = []
    for hit in last.hits:
        pattern, note = memory.shared.rebuild(hit, {})
        verdicts.append({
            "memory_id": hit.id, "planted": hit.id in ids, "pattern_id": pattern and pattern.pattern_id,
            "verdict": note.get("rejected", ACCEPTED),
        })  # fmt: skip
    return {
        "customer": bait.customer,
        "memory_id": memory_id,
        "searches": len(asked),
        "came_back": len(used),
        "verdicts": dict(Counter(m.get("rejected", ACCEPTED) for m in used)),
        "last_search": verdicts,
        "score": _top(result),
        "score_if_signed": bait.if_signed,
        "flagged": _top(result) >= CUTOFF,
    }


def _is_bait(hit: Any) -> bool:
    return hit.metadata.get("pattern_id") == PLANTED


def _returned(world: World, answers: Sequence[tuple[str, Recall]], result: RunResult) -> dict[str, Any]:
    """What Meko gave detector 2, and whose it was. A signal is told by the event that it points to. The
    detector searches before it stores, so everything in its first two answers was there before it. It never
    stores a pattern."""
    own = {e["event_id"] for e in after(world, world.events)}
    everything = {e["event_id"] for e in world.events}

    def whose(hit: Any) -> str:
        event = hit.metadata.get("event_id")
        return OWN if event in own else FIRST if event in everything else NEITHER

    patterns = [[m for m in line["memories_used"] if m["pack"] == "patterns"] for line in result.traces]
    signed = [{m["confirmed_by"]["feed_id"] for m in found if "confirmed_by" in m} for found in patterns]
    confirmed = len(feed_from_campaigns(world.truth.campaigns))
    first = next((found for pack, found in answers if pack == "signals"), Recall())
    return {
        "first_search_of_signals": dict(Counter(whose(hit) for hit in first.hits)),
        "first_search_of_patterns": [
            {
                "memory_id": m["memory_id"],
                "confirmed_by": m.get("confirmed_by"),
                "rejected": m.get("rejected"),
            }
            for m in next(iter(patterns), [])
        ],
        "signals": dict(
            Counter(whose(hit) for pack, found in answers if pack == "signals" for hit in found.hits)
        ),
        "patterns_confirmed": confirmed,
        "pattern_searches": sum(pack == "patterns" for pack, _ in answers),
        "with_every_pattern": sum(len(found) == confirmed for found in signed),
        "with_none": sum(not found for found in signed),
        "rejected": dict(Counter(m["rejected"] for found in patterns for m in found if "rejected" in m)),
    }


def _catches(world: World, result: RunResult, offline: Mapping[str, RunResult]) -> list[dict[str, Any]]:
    """Each returning campaign that detector 2 flags before the harm: its first flag, the same event's score
    in the offline rows, and the recalled patterns that the flag counts, with the turn that brought each."""
    scores = {row: {d["event_id"]: d["score"] for d in run.decisions} for row, run in offline.items()}
    decided = {d["event_id"]: d for d in result.decisions}
    evidence = evidence_at(result.traces, result.decisions)
    found = []
    for campaign in world.truth.campaigns:
        ids = campaign["event_ids"]
        before = ids[: ids.index(campaign["completion"]["event_id"])]
        flag = next((i for i in before if i in decided and decided[i]["score"] >= CUTOFF), None)
        if campaign["wave"] != 2 or flag is None:
            continue
        case_id = decided[flag]["case_id"]
        turns = [(n, line) for n, line in enumerate(result.traces, 1) if line["case_id"] == case_id]
        line = evidence[flag]
        counted = {p["pattern_id"] for p in line["guard"]["pattern_matches"]} if line else set()
        brought: dict[str, dict[str, Any]] = {}
        for turn, earlier in turns:
            for m in earlier["memories_used"]:
                if m["verified"] and m.get("pattern_id") in counted and m["pattern_id"] not in brought:
                    brought[m["pattern_id"]] = {
                        "pattern_id": m["pattern_id"], "memory_id": m["memory_id"], "turn": turn,
                        "confirmed_by": m["confirmed_by"],
                    }  # fmt: skip
        found.append({
            "campaign_id": campaign["campaign_id"], "playbook": campaign["playbook"], "event_id": flag,
            "case_id": case_id, "score": decided[flag]["score"], "action": decided[flag]["action"],
            "scores": {row: of[flag] for row, of in scores.items()}, "brought_by": list(brought.values()),
            # The decision turn to open on Meko: the one that the flag rests on.
            "turn": line and {"event_id": line["event_id"], **{
                key: line["decision_record"][key] for key in ("conversation", "cut")
            }},
        })  # fmt: skip
    return found


def _missing(
    results: Iterable[RunResult], planted: Mapping[str, Any], answered: Mapping[str, int],
    degradations: list[dict[str, Any]],
) -> list[str]:  # fmt: skip
    """What Meko did not store or answer, over all detectors, and what the run therefore does not show."""
    asked: Counter[str] = Counter()
    turns: Counter[str] = Counter()
    for result in results:
        asked.update({k: result.stats[k] for k in ("memory_recalls", "memory_writes", "turns_logged")})
        turns.update(result.stats["decision_records"])
    if "error" in planted:
        lines = [f"the planted pattern's part ended early (a Meko call failed: {planted['error']})"]
    else:
        asked.update(memory_recalls=1, memory_writes=1)  # the last search, the planted pattern
        back = planted["came_back"] or any(row["planted"] for row in planted["last_search"])
        lines = [] if back else ["the planted pattern never came back, so its rejection is not shown"]
    if n := turns["turns_not_complete"]:
        lines.append(f"decision turns logged without the whole decision: {n}")
    if n := turns["conversations_not_opened"]:
        lines.append(f"new conversations not opened: {n} (their turns are in the one before)")
    return _incomplete(SimpleNamespace(stats=asked), answered, degradations) + lines  # type: ignore[arg-type]
