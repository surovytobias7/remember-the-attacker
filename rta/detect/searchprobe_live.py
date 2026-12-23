"""The search probe on live Meko, and the same path as a dry run on FakeMeko (``rta searchprobe``;
docs/search-probe.md holds the rule, fixed before any live run).

It is a run outside the study, in the frame of ``rta.detect.showcase``: its lock, its refusals, its own
traffic pool, its dry run that counts the calls, its log lines. One thing differs: it makes **no new
datapack**. Its twelve memories go into the development signals datapack, which serves no run, and stay there.
Nothing else in that datapack is changed, and of the memories there that are not the probe's own no text and
no id is kept, only their place, score and similarity in an answer. No model is called.

``memory_search`` reads the signals datapack and ``context_search`` the patterns datapack of a gateway, so a
second gateway with the two swapped asks ``context_search`` where the memories are.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from rta.config import Settings
from rta.detect import live, replication, tuning
from rta.detect.live import LiveRunFailed
from rta.detect.searchprobe import BEFORE, KINDS, TOPICS, Answer, Ask, Row, Seen, order, read
from rta.detect.showcase import Kind, Run, ShowcaseOptions, check_live, guarded, rehearse_kind
from rta.memory import Datapacks, MekoError
from rta.world.generator import dumps_json

NAME = "searchprobe"
KIND = Kind(NAME, NAME, f"{NAME}/live", (), {})
TEXTS = {text: (topic.name, kind) for topic in TOPICS for kind, text in topic.memories.items()}
READER, WRITER, CONTEXT = "reader", "writer", "context"  # the gateways; the third is the reader's too


async def rehearse(out: Path, options: ShowcaseOptions, settings: Settings) -> dict[str, Any]:
    """The dry run on FakeMeko: what the live run costs, and that its path works."""
    return await rehearse_kind(KIND, lambda _: _body, out, options, settings)


async def run_probe(
    out: Path, options: ShowcaseOptions, settings: Settings, allocation: Mapping[str, int]
) -> dict[str, Any]:
    """The run on live Meko. ``allocation``: the dry run's. Raises ``LiveRunRefused`` before anything is
    stored or spent, or ``LiveRunFailed`` for a run that failed (it is logged, and not repeated)."""
    check_live("search probe", settings, options)
    return await guarded(KIND, _body, out, live._Backend(settings, None), allocation, options, refuse=True)


async def _body(run: Run) -> dict[str, Any]:
    began = time.perf_counter()
    _open(run)
    hold = replication.SettleWaits(run.window, run.record["waits"])  # type: ignore[arg-type]
    gateways = tuning.held(run.gateways, hold)  # type: ignore[arg-type]
    asked = _Asked(run, gateways)
    for topic in TOPICS:
        if topic.asked_before:
            await asked.ask(topic, BEFORE)
    for topic in TOPICS:
        for kind, text in topic.memories.items():
            memory_id = await gateways[WRITER].write_signal(f"{topic.name}:{kind}", text, {"probe": NAME})
            if memory_id is None:
                raise LiveRunFailed("a memory of the probe was not stored", repeatable=False)
            asked.own[memory_id] = (topic.name, kind)
    for number, topic in enumerate(TOPICS):
        for ask in order(number):
            await asked.ask(topic, ask)
    # Last: if the listing has more pages than the allocation holds, every question is already answered.
    listing = await _listing(gateways[READER])
    await run.counted()
    seen = [_seen(topic, asked, listing) for topic in TOPICS]
    run.record.update(read(seen))
    run.record["incomplete"] = _incomplete(run.record, asked, listing)
    run.record["minutes"] = round((time.perf_counter() - began) / 60)
    run.backend.attempts.write_jsonl(run.directory / "meko-attempts.jsonl")
    (run.directory / "live.json").write_bytes(dumps_json(run.record))
    return {}


def _open(run: Run) -> None:
    """Two agents on the development datapacks, and the reader once more with the two swapped."""
    packs = run.backend.setup_datapacks()
    run.datapacks = packs
    for name, agent, there in (
        (READER, READER, packs),
        (WRITER, WRITER, packs),
        (CONTEXT, READER, Datapacks(signals=packs.patterns, patterns=packs.signals)),
    ):
        run.gateways[name] = run.backend.open(
            f"rta-probe-{agent}", run.run_id, there, run_caps=run.allocation, pool=run.kind.name
        )


class _Asked:
    """The answers so far, each written down as soon as it is there: it is paid for, however the run ends."""

    def __init__(self, run: Run, gateways: Mapping[str, Any]) -> None:
        self.run, self.gateways = run, gateways
        self.own: dict[str, tuple[str, str]] = {}  # memory id -> (topic, kind)
        self.others: dict[str, str] = {}  # another memory's id -> its label; never written down
        self.answers: dict[str, dict[str, Answer]] = {topic.name: {} for topic in TOPICS}
        self.lost: list[str] = []

    async def ask(self, topic: Any, ask: Ask) -> None:
        text = getattr(topic, ask.text)
        try:
            if ask.tool == "context_search":
                found = await self.gateways[CONTEXT].recall_pattern_candidates(text, ask.limit)
            else:
                found = await self.gateways[ask.by].recall_behavior(text, ask.limit)
        except MekoError:  # its retries ran out: this question has no answer, the others may
            found = None
        if found is None or found.degraded:
            self.lost.append(f"{topic.name}, {ask.name}")
            return
        rows = tuple(self._row(hit) for hit in found.hits if hit.source == "memory")
        self.answers[topic.name][ask.name] = rows
        self.run.directory.mkdir(parents=True, exist_ok=True)
        line = {
            "topic": topic.name, "ask": ask.name, "tool": ask.tool, "limit": ask.limit, "by": ask.by,
            "text": text, "answer": [[row.label, row.score, row.raw] for row in rows],
        }  # fmt: skip
        with (self.run.directory / "answers.jsonl").open("a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps(line) + "\n")

    def _row(self, hit: Any) -> Row:
        if hit.id in self.own:
            topic, kind = self.own[hit.id]
            return Row(f"{topic}/{kind}", topic, kind, hit.score, hit.raw)
        label = self.others.setdefault(hit.id, f"other-{len(self.others) + 1}")
        if hit.text in TEXTS:  # an earlier run of the probe left it
            topic, kind = TEXTS[hit.text]
            return Row(f"{label} = {topic}/{kind}", topic, kind, hit.score, hit.raw, earlier=True)
        return Row(label, "", "", hit.score, hit.raw)


async def _listing(gateway: Any) -> dict[str, str] | None:
    """Every memory of the datapack, id to text, or None without an answer. It stays in this process."""
    try:
        listing = await gateway.list_memories("signals")
    except MekoError:
        return None
    return None if listing is None else {memory.id: memory.text for memory in listing.memories}


def _seen(topic: Any, asked: _Asked, listing: Mapping[str, str] | None) -> Seen:
    ids = {kind: memory_id for memory_id, (name, kind) in asked.own.items() if name == topic.name}
    answers = asked.answers[topic.name]
    if listing is None:
        return Seen(topic, answers, None)
    return Seen(
        topic, answers,
        stored={kind: listing.get(ids.get(kind, "")) == topic.memories[kind] for kind in KINDS},
        listed={kind: ids.get(kind) in listing for kind in KINDS},
    )  # fmt: skip


def _incomplete(record: Mapping[str, Any], asked: _Asked, listing: Mapping[str, str] | None) -> list[str]:
    lines = [f"{d['agent']} stopped calling Meko ({d['reason']})" for d in record["degradations"]]
    lines += [f"no answer: {name}" for name in asked.lost]
    if listing is None:
        lines.append("the datapack's memories were not listed")
    return lines
