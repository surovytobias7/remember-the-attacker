"""The pattern library on live Meko, and the same path as a dry run on FakeMeko (``rta library``;
docs/pattern-library.md holds the rule, fixed before any count).

One new datapack gets the 60 patterns of :mod:`rta.detect.library` as they are, and answers the queries of
the updates that accepted a pattern in their own world's replay. It is a run outside the study, in the
frame of ``rta.detect.showcase`` (its refusals, its own traffic pool, its dry run that counts the calls,
its log lines), with a gateway of its own and no replay: nothing is decided, and no model is called.

Meko sees a query's text only, so each different text is asked once and counts for every update that has
it. The ten most used texts are asked once more at the end. A text Meko did not answer is listed under
``incomplete``, and its updates are left out on both sides. A library that is not stored whole fails the
run before the first search.

With ``extra_word`` (``rta library --extra-word``, off by default) every question goes out with one more word
that no memory holds (``rta.detect.extra_word``), as a run of its own kind without the repeats: the test that
docs/library-ranking.md prepares. Its FakeMeko side is asked in the same way.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rta.config import Settings
from rta.detect import live, replication, tuning
from rta.detect.extra_word import WORD, ExtraWord
from rta.detect.library import (
    SEEDS,
    Asked,
    FakeSearch,
    LibraryPattern,
    WorldLibrary,
    accepts,
    measure,
    write_library,
)
from rta.detect.live import LiveRunFailed
from rta.detect.memory import RECALL_LIMIT
from rta.detect.showcase import Body, Kind, Run, ShowcaseOptions, check_live, guarded, rehearse_kind
from rta.memory import MekoError
from rta.world.generator import dumps_json

KIND = Kind("library", "library", f"library/dev-{SEEDS[0]}-{SEEDS[-1]}/live", ("patterns",), {})
# With the extra word: a run of its own in the log and the ledger, which leaves at most 34 datapacks behind.
EXTRA_KIND = Kind(
    "library-extra", "library-extra", f"library-extra/dev-{SEEDS[0]}-{SEEDS[-1]}/live", ("patterns",), {},
    most_datapacks=34,
)  # fmt: skip
TEXTS = 109  # with the probe and the repeats, at most 120 context searches
REPEATS = 10
AGENT = "library"  # its gateway's agent id is rta-library
# How docs/library-ranking.md reads the run with the extra word, of 224 updates: what three patterns at random
# would serve, and the least that FakeMeko served in 30 orders of writing.
RANDOM_SERVES, BRINGS_BACK = 171, 211


@dataclass(frozen=True)
class Plan:
    """What the run stores and asks, all of it known before it starts."""

    patterns: tuple[LibraryPattern, ...]  # in the order of the seeds
    queries: tuple[str, ...]  # different texts, the most used first
    worlds: tuple[WorldLibrary, ...]
    extra_word: bool = False

    @property
    def kind(self) -> Kind:
        return EXTRA_KIND if self.extra_word else KIND

    @property
    def repeats(self) -> int:
        """How many questions are asked again: none with the extra word, to spend less."""
        return 0 if self.extra_word else REPEATS


def plan_of(worlds: Sequence[WorldLibrary], *, extra_word: bool = False) -> Plan:
    used = Counter(u.query for w in worlds for u in w.updates if u.accepted_in_replay)
    queries = sorted(used, key=lambda text: (-used[text], text))[:TEXTS]
    return Plan(tuple(p for w in worlds for p in w.patterns), tuple(queries), tuple(worlds), extra_word)


async def rehearse(plan: Plan, out: Path, options: ShowcaseOptions, settings: Settings) -> dict[str, Any]:
    """The dry run on FakeMeko: what the live run costs, and that its path works."""
    return await rehearse_kind(plan.kind, lambda _: _body(plan), out, options, settings)


async def run_library(
    plan: Plan, out: Path, options: ShowcaseOptions, settings: Settings, allocation: Mapping[str, int]
) -> dict[str, Any]:
    """The run on live Meko. ``allocation``: the dry run's. Raises ``LiveRunRefused`` before anything is
    made or spent, or ``LiveRunFailed`` for a run that failed (it is logged, and not repeated)."""
    check_live("library run", settings, options)
    backend = live._Backend(settings, None)
    return await guarded(plan.kind, _body(plan), out, backend, allocation, options, refuse=True)


def _body(plan: Plan) -> Body:
    async def body(run: Run) -> dict[str, Any]:
        began = time.perf_counter()
        await run.open((AGENT,), prober=AGENT)
        hold = replication.SettleWaits(run.window, run.record["waits"])  # type: ignore[arg-type]
        (gateway,) = tuning.held(run.gateways, hold).values()  # type: ignore[arg-type]
        stored = await write_library(gateway, plan.patterns)
        if stored != len(plan.patterns):
            raise LiveRunFailed(
                f"only {stored} of the {len(plan.patterns)} patterns were stored", repeatable=False
            )
        word = ExtraWord() if plan.extra_word else None
        asked = (*plan.queries, *plan.queries[: plan.repeats])
        answers = [await _kept(run, gateway, query, word) for query in asked]
        first, again = answers[: len(plan.queries)], answers[len(plan.queries) :]
        await run.counted()
        fake = await FakeSearch.of(plan.patterns)
        offline = [
            await fake.ask(f"{query}; {WORD}" if word else query, len(plan.patterns))
            for query in plan.queries
        ]
        run.record.update(compare(plan, first, again, offline))
        if word:
            run.record["extra_word"] = {**word.summary(), "reading": reading(run.record)}
        run.record["incomplete"] = _incomplete(plan, run.record, plan.repeats)
        run.record["minutes"] = round((time.perf_counter() - began) / 60)
        run.backend.attempts.write_jsonl(run.directory / "meko-attempts.jsonl")
        (run.directory / "live.json").write_bytes(dumps_json(run.record))
        return {}

    return body


Answer = tuple[str, ...] | None  # pattern ids in Meko's order, or None without an answer


async def _ask(gateway: Any, query: str, word: ExtraWord | None = None) -> Answer:
    """The pipeline's own pattern search. A hit that names no pattern of ours keeps its place as ""."""
    search = gateway.recall_pattern_candidates
    try:
        if word is None:
            recall = await search(query, RECALL_LIMIT)
        else:
            recall = await word.ask(search, query, RECALL_LIMIT)
            word.explain()  # adds what this answer held to its count
    except MekoError:  # its retries ran out: this text has no answer, the others may
        return None
    if recall.degraded:
        return None
    return tuple(str(hit.metadata.get("pattern_id") or "") for hit in recall.hits)[:RECALL_LIMIT]


async def _kept(run: Run, gateway: Any, query: str, word: ExtraWord | None = None) -> Answer:
    """One answer, written down as soon as it is there: it is paid for, however the run ends."""
    answer = await _ask(gateway, query, word)
    run.directory.mkdir(parents=True, exist_ok=True)
    with (run.directory / "answers.jsonl").open("a", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps({"query": query, "answer": answer}) + "\n")
    return answer


def compare(
    plan: Plan, first: Sequence[Answer], again: Sequence[Answer], offline: Sequence[tuple[str, ...]]
) -> dict[str, Any]:
    """The page's counts for the updates whose text was answered, on this run and on FakeMeko side by
    side, and how the two agree text by text. ``offline``: FakeMeko's order of the whole library."""
    library = {p.pattern_id: p for p in plan.patterns}
    here = {q: a for q, a in zip(plan.queries, first, strict=True) if a is not None}
    whole = dict(zip(plan.queries, offline, strict=True))
    fake = {q: ranking[:RECALL_LIMIT] for q, ranking in whole.items()}
    updates = [u for w in plan.worlds for u in w.updates if u.accepted_in_replay]
    covered = [
        (u, frozenset(p.pattern_id for p in plan.patterns if accepts(p, u.steps)))
        for u in updates
        if u.query in here
    ]
    if not covered:
        raise LiveRunFailed("no search was answered", repeatable=False)

    def side(answers: Mapping[str, tuple[str, ...]], rankings: Mapping[str, tuple[str, ...]]) -> Any:
        rows = [Asked(u, answers[u.query], ok, rankings.get(u.query, ())) for u, ok in covered]
        return measure(rows, library, len(library))

    def texts(ids: Sequence[str]) -> Counter[str]:
        return Counter(library[i].text for i in ids if i in library)

    repeated = [(a, b) for a, b in zip(first, again, strict=False) if a is not None and b is not None]
    unknown = sum(i not in library for answer in here.values() for i in answer)
    return {
        "library": {"patterns": len(library), "different_texts": len({p.text for p in plan.patterns})},
        "asked": {"texts": len(plan.queries), "answered": len(here), "repeated": len(repeated)},
        "updates": {"covered": len(covered), "of": len(updates)},
        "this_run": side(here, {}),
        "fakemeko": side(fake, whole),
        "answers": {
            "fewer_than_three": sum(len(a) < RECALL_LIMIT for a in here.values()),
            "hits_outside_the_library": unknown,
            "same_patterns_as_fakemeko": _overlaps(len({*a} & {*fake[q]}) for q, a in here.items()),
            "same_texts_as_fakemeko": _overlaps((texts(a) & texts(fake[q])).total() for q, a in here.items()),
            "repeats_the_same": sum(a == b for a, b in repeated),
            "repeats_the_same_in_any_order": sum({*a} == {*b} for a, b in repeated),
        },
    }


def reading(record: Mapping[str, Any]) -> str | None:
    """What the rule says of a run with the extra word; None unless every update was answered."""
    updates, found = record["updates"], record["this_run"]["hit_at_3"]["updates"]["found"]
    if updates["covered"] < updates["of"]:
        return None
    if found >= BRINGS_BACK:
        return "brings them back"
    return "helps" if found > RANDOM_SERVES else "does not help"


def _overlaps(shared: Iterable[int]) -> dict[str, int]:
    """How many texts share 0, 1, 2 or 3 of their three answers."""
    count = Counter(shared)
    return {str(n): count[n] for n in range(RECALL_LIMIT + 1)}


def _incomplete(plan: Plan, record: Mapping[str, Any], repeats: int = REPEATS) -> list[str]:
    lines = [f"{d['agent']} stopped calling Meko ({d['reason']})" for d in record["degradations"]]
    asked, updates, there = record["asked"], record["updates"], record["memories"]["patterns"]
    if asked["answered"] < asked["texts"]:
        lines.append(f"texts without an answer: {asked['texts'] - asked['answered']} of {asked['texts']}")
    if updates["covered"] < updates["of"]:
        lines.append(f"updates without an answer: {updates['of'] - updates['covered']} of {updates['of']}")
    if there != len(plan.patterns):
        lines.append(
            f"memories in the datapack: {'unknown' if there is None else there}, not {len(plan.patterns)}"
        )
    if asked["repeated"] < min(repeats, asked["texts"]):
        lines.append(f"texts asked again: {asked['repeated']} of {min(repeats, asked['texts'])}")
    return lines
