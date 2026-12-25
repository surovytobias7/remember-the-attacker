"""``rta exchange`` (docs/exchange.md): the two banks, the two processes, the count, the story, and the page's
numbers against the committed file. FakeMeko and rules agents only."""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import Mapping
from functools import partial
from multiprocessing import Pipe
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from rta.cli import main
from rta.detect import exchange_count as count
from rta.detect import exchange_process as process
from rta.detect import exchange_story as story
from rta.detect.exchange_count import A_TO_B, ALONE, B_TO_A, EXCHANGE, ONE, PLAIN_LIST, ROWS, WITHDRAWN, WRONG
from rta.detect.exchange_world import PATTERNS, A, B, Wrong, bank, ends, genuine, in_order, plan
from rta.detect.features import epoch
from rta.detect.second import KINDS, SEEDS, World, read
from rta.memory import FakeMeko, MekoError
from rta.memory.errors import QuotaExhausted

DOCS = Path(__file__).parents[1] / "docs"
PAGE = (DOCS / "exchange.md").read_text("utf-8")
RECORD = (DOCS / "exchange-record.md").read_text("utf-8")
TEXT, RECORD_TEXT = " ".join(PAGE.split()), " ".join(RECORD.split())
COUNTED = json.loads((DOCS / "results" / "exchange.json").read_text("utf-8"))
TOTAL = {kind: COUNTED["kinds"][kind]["total"] for kind in KINDS}
NORMAL, NO_REUSE = "normal", "no_reuse"


@pytest.fixture(scope="module")
def world() -> World:
    return read(story.KIND, story.SEED)


@pytest.fixture(scope="module")
def rows(world: World) -> tuple[dict[str, count.Run], Wrong]:
    runs, wrong = asyncio.run(count.every_row(world))
    assert wrong is not None
    return runs, wrong


@pytest.fixture(scope="module")
def told(world: World, rows: tuple[dict[str, count.Run], Wrong]) -> tuple[story.Story, process.Together]:
    runs, wrong = rows
    done = asyncio.run(process.together(world, wrong))
    return story.tell(
        world, done.results, done.planted, wrong, runs[ALONE].decisions, runs[WRONG].decisions
    ), done  # fmt: skip


# ----- the two banks ------------------------------------------------------------------------------


def test_each_bank_has_its_own_customers_and_confirms_its_own_attacks(world: World) -> None:
    plans = {name: plan(world, name) for name in (A, B)}
    customers = {name: {a["account_id"] for a in p.accounts} for name, p in plans.items()}
    assert customers[A].isdisjoint(customers[B])
    assert customers[A] | customers[B] == {a["account_id"] for a in world.accounts}
    victims = {c["victim_account_id"]: set(c["event_ids"]) for c in world.truth.campaigns}
    for name, p in plans.items():
        mine = [ids for victim, ids in victims.items() if bank(victim) == name]
        assert all(any(set(item.event_ids) <= ids for ids in mine) for item in p.feed)
        assert p.withdrawals == ()
        assert p.wrong is None
    # Three attacks of wave 1 are confirmed in any case, the six of wave 2 only if they were flagged.
    assert sum(len(p.feed) for p in plans.values()) == 9
    assert sum(len(p.if_flagged) for p in plans.values()) == 6


def test_a_detector_sees_its_own_customers_only_and_an_analyst_confirms_only_what_was_flagged(
    world: World, rows: tuple[dict[str, count.Run], Wrong]
) -> None:
    runs, _ = rows
    at = {e["event_id"]: epoch(e["ts"]) for e in world.events}
    for row in ROWS:
        for name, side in runs[row].sides.items():
            if row != ONE:
                assert {bank(d["account_id"]) for d in side.pipeline.decisions} == {name}
            flagged = {d["event_id"] for d in side.pipeline.decisions if d["score"] >= side.pipeline.cutoff}
            given = {done["feed_id"] for done in side.pipeline.feed_log}
            for item in side.plan.feed:
                if item.feed_id in side.plan.if_flagged:
                    assert (item.feed_id in given) == bool(flagged & set(item.event_ids))
                    assert item.confirmed_at == max(at[i] for i in item.event_ids) + 86400


def test_the_wrong_confirmation_is_a_genuine_customer_whom_the_exchange_flagged(
    world: World, rows: tuple[dict[str, count.Run], Wrong]
) -> None:
    runs, wrong = rows
    at = {e["event_id"]: epoch(e["ts"]) for e in world.events}
    assert wrong.account_id in genuine(world)
    flagged = {d["account_id"] for d in runs[EXCHANGE].decisions if d["score"] >= 72}
    assert wrong.account_id in flagged
    assert len(wrong.event_ids) >= 4
    assert wrong.confirmed_at == max(at[i] for i in wrong.event_ids) + 24 * 3600
    assert wrong.withdrawn_at == wrong.confirmed_at + 72 * 3600


# ----- two processes ------------------------------------------------------------------------------


def test_two_processes_decide_as_one(
    world: World,
    rows: tuple[dict[str, count.Run], Wrong],
    told: tuple[story.Story, process.Together],
) -> None:
    runs, _ = rows
    done = told[1]
    assert len({os.getpid(), *done.processes.values()}) == 3
    assert in_order(world, done.results.values()) == runs[WITHDRAWN].decisions
    for name, result in done.results.items():
        assert result.traces == runs[WITHDRAWN].sides[name].pipeline.traces
    assert done.planted in done.store.memories[PATTERNS]


def test_a_detector_that_fails_is_reported_and_no_process_is_left(world: World) -> None:
    async def broken() -> None:
        side = process.Remote(plan(world, A), FakeMeko())
        try:
            await process.introduce({A: side})
            await side.handle({"event_id": "ev-1"})
        finally:
            side.close()
            assert not side.process.is_alive()

    with pytest.raises(RuntimeError, match="the detector of bank-a failed: KeyError"):
        asyncio.run(broken())


@pytest.mark.parametrize("quota", [True, False])
def test_an_error_of_meko_reaches_the_detector_as_itself(quota: bool) -> None:
    """A gateway switches itself off for a used-up quota, but not for another error."""
    store = FakeMeko(quota={"memory_search": 0} if quota else {})
    if not quota:
        store._memory_get_all = refuse  # type: ignore[method-assign]
    ours, theirs = Pipe()
    answer = process.Remote._answer(SimpleNamespace(store=store), "memory_get_all", {"datapack_id": PATTERNS})
    theirs.send(asyncio.run(answer))
    with pytest.raises(MekoError) as raised:
        asyncio.run(process.PipeTransport(ours).call("memory_get_all", {"datapack_id": PATTERNS}))
    assert isinstance(raised.value, QuotaExhausted) == quota
    assert str(raised.value).count("memory_get_all") == 1


def refuse(_args: dict[str, Any]) -> dict[str, Any]:
    raise MekoError("memory_get_all", "internal error")


def test_without_a_quota_both_detectors_go_on_alone(world: World) -> None:
    """With no quota for searches and listings nothing of the other bank counts, and both go on alone."""
    store = FakeMeko(quota={"memory_search": 0})

    async def run() -> dict[str, Any]:
        sides = {name: process.Remote(plan(world, name), store) for name in (A, B)}
        try:
            await process.introduce(sides)
            await process.lockstep(world, sides)
            return {name: (await side.finish())[0] for name, side in sides.items()}
        finally:
            for side in sides.values():
                side.close()

    results = asyncio.run(run())
    assert all(r.stats["exchange"]["listings_unread"] for r in results.values())
    used = {p["signed_by"] for n, r in results.items() for t in r.traces for p in t["lineage"]
            if p["signed_by"] != n}  # fmt: skip
    assert used == set()


# ----- the count ----------------------------------------------------------------------------------


def test_the_committed_counts_come_out_again(world: World, rows: tuple[dict[str, count.Run], Wrong]) -> None:
    committed = {kind: {row["seed"]: row for row in COUNTED["kinds"][kind]["worlds"]} for kind in KINDS}
    assert count.compare(world, *rows) == committed[story.KIND][story.SEED]
    assert count.count((NORMAL, 107)) == committed[NORMAL][107]


def test_the_totals_are_the_worlds_added_up() -> None:
    for kind, total in TOTAL.items():
        worlds = COUNTED["kinds"][kind]["worlds"]
        assert [row["seed"] for row in worlds] == list(SEEDS)
        assert count.total(worlds) == total
        assert (total["campaigns"], total["genuine_customers"]) == (120, 2680)


def test_the_example_is_the_first_attack_that_fits() -> None:
    found = COUNTED["example"]
    assert count.example(COUNTED["kinds"]) == found
    assert (found["kind"], found["seed"], found["campaign_id"]) == (story.KIND, story.SEED, story.CAMPAIGN)
    assert found["derived"]


def test_the_count_is_what_the_decisions_say(world: World, rows: tuple[dict[str, count.Run], Wrong]) -> None:
    runs, wrong = rows
    row = count.compare(world, runs, wrong)
    at = {e["event_id"]: epoch(e["ts"]) for e in world.events}
    returning = [c for c in world.truth.campaigns if c["wave"] == 2]
    for name, run in runs.items():
        flagged = {d["event_id"]: d["account_id"] for d in run.decisions if d["score"] >= 72}
        for campaign, found in zip(returning, row["campaigns"], strict=True):
            ids = campaign["event_ids"]
            before = ids[: ids.index(campaign["completion"]["event_id"])]
            assert bool(found[name]) == bool(flagged.keys() & set(before))
        assert row["genuine_flagged"][name] == len(set(flagged.values()) & genuine(world))
        if name in (EXCHANGE, WRONG, WITHDRAWN):
            later = {who for i, who in flagged.items() if at[i] > wrong.withdrawn_at}
            assert row["wrong"]["genuine_flagged_after"][name] == len(later & genuine(world))
    assert row["wrong"]["withdrawn_before_the_end"] == (wrong.withdrawn_at < ends(world))


def test_the_command_counts_and_writes(monkeypatch, capsys, tmp_path) -> None:
    monkeypatch.setattr(count, "study", partial(count.study, (101,)))
    assert main(["exchange", "--count", "--processes", "1", "--out", str(tmp_path)]) == 0
    said = capsys.readouterr().out
    written = json.loads((tmp_path / "exchange.json").read_text("utf-8"))
    printed = [line.split()[-2:] for line in said.splitlines() if line.startswith("exchange ")]
    totals = [written["kinds"][kind]["total"] for kind in KINDS]
    assert printed == [[str(t["caught"][EXCHANGE]), str(t["genuine_flagged"][EXCHANGE])] for t in totals]
    assert "example: world 101, no_reuse, campaign W2-03" in said
    assert "not a result of the study" in said
    assert main(["exchange", "--count", "--processes", "0", "--out", str(tmp_path / "none")]) == 2
    assert not (tmp_path / "none").exists()


# ----- the story ----------------------------------------------------------------------------------


def test_the_story_is_what_the_detectors_did(
    world: World,
    rows: tuple[dict[str, count.Run], Wrong],
    told: tuple[story.Story, process.Together],
) -> None:
    runs, wrong = rows
    found = told[0]
    assert {found.learner, found.teacher} == {A, B}
    # The attack was stopped before the harm with the other bank's pattern, and alone it was not.
    stopped = found.stopped
    assert stopped.decision["score"] >= 72 > found.alone["score"]
    alone = {d["event_id"]: d["score"] for d in runs[ALONE].decisions}
    ids, harm = stopped.campaign["event_ids"], stopped.campaign["completion"]["event_id"]
    assert max(alone[i] for i in ids[: ids.index(harm)]) < 72
    assert found.lesson["signed_by"] == found.teacher
    assert found.learner in {p["signed_by"] for p in found.lesson["derived_from"]}
    # Nobody counts the withdrawn pattern again, and both meet the planted copy.
    for name, refused in found.refused.items():
        assert refused.counted == 0
        assert refused.copies > 0
        later = [
            t for t in runs[WITHDRAWN].sides[name].pipeline.traces if epoch(t["ts"]) > wrong.withdrawn_at
        ]
        assert refused.copies <= refused.updates <= len(later)
    assert found.withdrawn["withdrawn"]["by"] == bank(wrong.account_id)
    assert found.changed
    assert all(c.account_id in genuine(world) for c in found.changed)
    assert all(c.with_it["score"] > c.without_it["score"] for c in found.changed)


def test_the_command_tells_the_story_in_five_points(
    monkeypatch, capsys, told: tuple[story.Story, process.Together]
) -> None:
    found, done = told
    monkeypatch.setattr(story, "run", lambda: (found, done.processes))
    assert main(["exchange"]) == 0
    said = capsys.readouterr().out
    assert re.findall(r"^(\d)\. ", said, re.MULTILINE) == ["1", "2", "3", "4", "5"]
    for text in (
        "confirmed 8 attacks on their own customers, and one genuine customer by mistake",
        "Bank A signed a pattern of its own, derived from Bank B's pattern-1 (withdrawn) and Bank B's",
        "Bank B's pattern-1 is the mistake of point 4.",
        "after that first alarm",  # the other bank's patterns were not needed to stop that one
        "with Bank A's pattern-1, 2 minutes before the harm. Score 79. Alone it scores 68",
        "It counted 0 times.",
        "reason genuine_customer",
        "FakeMeko",
    ):
        assert text in said
    assert not re.search(r"\bC\d{4}\b", said)  # no customer is named


# ----- the page -----------------------------------------------------------------------------------


def table_after(heading: str) -> list[list[str]]:
    found = re.search(r"(?:^\|.*\|\n)+", PAGE[PAGE.index(heading) :], re.MULTILINE)
    assert found is not None
    lines = found.group().splitlines()[2:]
    return [[cell.strip().replace("*", "") for cell in line.strip("|").split("|")] for line in lines]


def test_the_page_s_table_is_the_committed_count() -> None:
    assert [line[1:] for line in table_after("## Does it help?")] == [
        [str(TOTAL[kind][what][row]) for kind in KINDS for what in ("caught", "genuine_flagged")]
        for row in (*ROWS, WRONG, WITHDRAWN)
    ]


def both(value: Mapping[str, Any]) -> str:
    return f"{value[NORMAL]} and {value[NO_REUSE]}"


def test_the_page_s_sentences_are_the_committed_counts() -> None:
    caught = {kind: total["caught"] for kind, total in TOTAL.items()}
    flagged = {kind: total["genuine_flagged"] for kind, total in TOTAL.items()}
    against = [total["exchange_against_alone"] for total in TOTAL.values()]
    gained = sum(part["only_with_it"] for part in against)
    resets = sum(part["only_with_it_by_playbook"]["A5"] for part in against)
    wrong = {kind: total["wrong_confirmation"] for kind, total in TOTAL.items()}
    after = {json.dumps(w["genuine_flagged_after"], sort_keys=True) for w in wrong.values()}
    assert len(after) == 1  # the same in both kinds
    [numbers] = map(json.loads, after)
    assert [(part["only_with_it"], part["only_without_it"]) for part in against] == [(4, 0), (12, 0)]
    assert resets > gained * 3 / 4  # the rule's third point
    more = {kind: caught[kind][PLAIN_LIST] - caught[kind][EXCHANGE] for kind in KINDS}
    assert more == {NORMAL: 0, NO_REUSE: 1}
    assert numbers[WITHDRAWN] == numbers[EXCHANGE]
    assert [w["counted_after"][WITHDRAWN] for w in wrong.values()] == [0, 0]
    assert sum(t["fits_missed_alone_and_lesson_began_with_its_own"] for t in TOTAL.values()) == 0
    assert TOTAL[NORMAL]["fits_the_example"] == 0
    for said in (
        f"{flagged[NORMAL][EXCHANGE]} against {flagged[NORMAL][ALONE]}, and"
        f" {flagged[NO_REUSE][EXCHANGE]} against {flagged[NO_REUSE][ALONE]}",
        f"Of the {gained} attacks that only the exchange catches, {resets} are the help-desk reset",
        "{} of 4 in the normal worlds and {} of 12 in the others".format(
            *(part["only_with_it_by_playbook"]["A5"] for part in against)
        ),
        "it is as many catches in the normal worlds and one more in the others",
        f"catches more**, {both({k: c[ONE] for k, c in caught.items()})}. It also flags"
        f" {both({k: f[ONE] for k, f in flagged.items()})} genuine customers",
        f"{sum(w['worlds'] for w in wrong.values())} of the 40 worlds have a wrong confirmation, and"
        f" {sum(w['withdrawn_before_the_end'] for w in wrong.values())} go on after its withdrawal",
        f"{numbers[WRONG]} genuine customers are flagged in each kind if it stands, and {numbers[WITHDRAWN]}"
        " if it is withdrawn",
        f"if it stands, {both({k: w['counted_after'][WRONG] for k, w in wrong.items()})} do",
        f"tells, world {story.SEED}, is chosen: only {TOTAL[NO_REUSE]['fits_the_example']} attacks fit",
    ):
        assert said in TEXT, said
    for said in (
        f"one more attack is caught (normal worlds, {caught[NORMAL][EXCHANGE] - 1} before), and one more"
        f" genuine customer is flagged in each kind ({flagged[NORMAL][EXCHANGE] - 1} and"
        f" {flagged[NO_REUSE][EXCHANGE] - 1} before)",
        f"One way went from 97 to {caught[NORMAL][A_TO_B]} and from 96 to {caught[NORMAL][B_TO_A]}, and"
        f" without reuse from 51 to {caught[NO_REUSE][A_TO_B]} and from 49 to {caught[NO_REUSE][B_TO_A]}",
        f"the one of [the rule](#the-rule-of-the-count): world {story.SEED}, {story.CAMPAIGN}",
        f"Only {TOTAL[NO_REUSE]['fits_the_example']} attacks fit, all in the worlds without reuse, and the"
        f" detector misses all {TOTAL[NO_REUSE]['fits_and_missed_alone']} alone",
    ):
        assert said in RECORD_TEXT, said
