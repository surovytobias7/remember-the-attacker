"""Which datapack of Meko each bank of the exchange opens (docs/exchange.md, "What each bank can read"): every
call of a detector, a review and a person's decision, and what lies in the shared one. FakeMeko and rules
agents only. The live run's datapacks are in ``tests/test_exchange_live.py``."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from rta.detect import exchange_count, exchange_decision_run, exchange_process, exchange_review_run
from rta.detect import exchange_story as story
from rta.detect.decision_record import read_turn
from rta.detect.exchange_count import EXCHANGE, WITHDRAWN, Run, replay
from rta.detect.exchange_world import ONE_PAIR, PACKS, PATTERNS, RUNS, A, B, gateways, wrong_confirmation
from rta.detect.second import World, read
from rta.memory import FakeMeko
from rta.memory.factory import FAKE_DATAPACKS
from rta.ui import two_banks

OWN = {name: str(PACKS[name].signals) for name in (A, B)}
PAGE = " ".join((Path(__file__).parents[1] / "docs/exchange.md").read_text("utf-8").split())


class Heard:
    """One bank's connection to the store, which writes down the datapack of every call."""

    spends_quota = False

    def __init__(self, store: FakeMeko, calls: list[tuple[str, str]]) -> None:
        self.store, self.calls = store, calls

    async def call(self, tool: str, args: Mapping[str, Any], *, reservation: Any = None) -> Any:
        self.calls.append((tool, args["datapack_id"]))
        return await self.store.call(tool, args, reservation=reservation)

    async def aclose(self) -> None:
        return None


@pytest.fixture(scope="module")
def world() -> World:
    return read(story.KIND, story.SEED)


@pytest.fixture(scope="module")
def ran(world: World) -> tuple[Run, dict[str, list[tuple[str, str]]]]:
    """The story with everything in it: complete turns, the mistake, its withdrawal and the planted copy. And
    what each bank's detector called."""
    wrong = wrong_confirmation(world, asyncio.run(replay(world, EXCHANGE)).sides)
    calls: dict[str, list[tuple[str, str]]] = {A: [], B: []}
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(
            exchange_count, "gateways",
            lambda store, name, packs: gateways(Heard(store, calls[name]), name, packs),  # type: ignore[arg-type]
        )  # fmt: skip
        return asyncio.run(replay(world, WITHDRAWN, wrong, whole=True)), calls


def other(name: str) -> str:
    return B if name == A else A


def opened(store: FakeMeko, since: int = 0) -> set[str]:
    return {args["datapack_id"] for _, args in store.calls[since:]}


def test_a_detector_opens_its_own_datapack_and_the_shared_one(
    ran: tuple[Run, dict[str, list[tuple[str, str]]]],
) -> None:
    _, calls = ran
    assert len({*OWN.values(), PATTERNS}) == 3
    for name, made in calls.items():
        assert {pack for _, pack in made} == {OWN[name], PATTERNS}
        # Signals, turns and case files go to its own; the shared one gets statements only.
        shared = {tool for tool, pack in made if pack == PATTERNS}
        assert shared == {"conversation_create", "memory_add", "memory_get_all", "context_search"}
        own = {tool for tool, pack in made if pack == OWN[name]}
        assert own >= {"memory_add", "memory_search", "conversation_add_message", "artifact_put"}


def test_the_two_processes_open_no_other(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, set[str]] = {A: set(), B: set()}
    answer = exchange_process.Remote._answer

    async def heard(self: Any, tool: str, args: Mapping[str, Any]) -> tuple[str, Any]:
        calls[self.plan.name].add(args["datapack_id"])
        return await answer(self, tool, args)

    monkeypatch.setattr(exchange_process.Remote, "_answer", heard)
    asyncio.run(exchange_process.together(world))
    assert calls == {name: {OWN[name], PATTERNS} for name in (A, B)}


def test_a_bank_s_review_opens_its_own_datapack_and_the_shared_one(
    world: World, ran: tuple[Run, Any]
) -> None:
    done, _ = ran
    for name, side in done.sides.items():
        since = len(done.store.calls)
        decisions = {name: side.pipeline.decisions}
        found = asyncio.run(exchange_review_run.of(world, done.store, done.public, decisions))
        assert found.banks[name].rows
        assert opened(done.store, since) == {OWN[name], PATTERNS}


def test_a_person_s_decision_stays_in_the_bank_s_own_datapack(
    world: World, ran: tuple[Run, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    done, _ = ran
    decisions = {name: side.pipeline.decisions for name, side in done.sides.items()}
    found = asyncio.run(exchange_review_run.of(world, done.store, done.public, decisions))
    name, row = exchange_decision_run.chosen(found)
    copied: list[FakeMeko] = []
    deepcopy = exchange_decision_run.copy.deepcopy
    monkeypatch.setattr(
        exchange_decision_run.copy, "deepcopy", lambda store: copied.append(deepcopy(store)) or copied[-1]
    )
    asyncio.run(exchange_decision_run.finish(done, name, row, exchange_decision_run.RELEASE))
    (store,) = copied
    assert opened(store, len(done.store.calls)) == {OWN[name], PATTERNS}
    [new] = store.messages.keys() - done.store.messages.keys()
    assert _pack_of(store, store.messages[new]) == OWN[name]


def _pack_of(store: FakeMeko, message: Mapping[str, Any]) -> str:
    return str(store.conversations[message["conversation_id"]]["datapack_id"])


def test_the_shared_datapack_holds_signed_statements_and_what_somebody_plants(ran: tuple[Run, Any]) -> None:
    done, _ = ran
    kept = done.store.memories[PATTERNS]
    signed = {ref.sha256 for side in done.sides.values() for ref in side.memory.exchange.known}
    patterns = [m for m in kept.values() if not m.text.startswith("rta-withdrawn-pattern/v1")]
    assert len(kept) == len(patterns) + 1  # one withdrawal
    assert {_digest(m.metadata["signed"]) for m in patterns} == signed
    assert done.planted in kept
    assert len(patterns) == len(signed) + 1  # the planted copy
    # No turn, no case file and no document.
    assert {_pack_of(done.store, m) for m in done.store.messages.values()} == set(OWN.values())
    assert {pack for pack, _ in done.store.artifacts} == set(OWN.values())
    assert not done.store.documents
    # Somebody's own second datapack is used by nobody.
    assert set(done.store.memories) == {*OWN.values(), PATTERNS}
    assert str(FAKE_DATAPACKS.signals) not in opened(done.store)


def _digest(content: str) -> str:
    from hashlib import sha256

    return sha256(content.encode()).hexdigest()


def test_each_bank_s_turns_are_in_its_own_datapack(ran: tuple[Run, Any]) -> None:
    done, _ = ran
    for message in done.store.messages.values():
        name = next(name for name, run in RUNS.items() if run == read_turn(message)["run_id"])
        assert _pack_of(done.store, message) == OWN[name]
        assert OWN[other(name)] not in json.dumps(message)


def test_the_old_layout_can_still_be_replayed_and_gives_the_story_the_same_actions(world: World) -> None:
    """The recorded session of question 4 was asked in it."""
    assert set(ONE_PAIR.values()) == {FAKE_DATAPACKS}
    before = asyncio.run(replay(world, EXCHANGE, packs=ONE_PAIR)).decisions
    now = asyncio.run(replay(world, EXCHANGE)).decisions
    assert [d["action"] for d in before] == [d["action"] for d in now]
    assert all(a["score"] <= b["score"] for a, b in zip(before, now, strict=True))


def test_the_demo_and_the_page_say_what_is_where() -> None:
    """Only the words, so that nobody changes them alone. That it is so is in the tests above."""
    (own_a, kept_a), (both, shared), (own_b, kept_b) = two_banks.KEEPS
    assert (own_a, both, own_b) == ("Bank A keeps for itself", "Both share", "Bank B keeps for itself")
    assert kept_a == kept_b == "its signals, decisions and case files, and what its analyst decided"
    assert shared == "only signed patterns of confirmed attacks, and signed withdrawals"
    assert "| shared | the signed patterns and withdrawals, and whatever somebody plants there | both" in PAGE
