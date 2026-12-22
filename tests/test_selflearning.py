"""Meko's self-learning tools as the gateway reads them, and FakeMeko's model of them: checked against
the replies recorded in the hands-on tests (``spikes/meko/out``), never live."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from rta.memory import FakeMeko, MekoError, QuotaLedger, TransportFailed
from rta.memory.fake_selflearning import band_of
from rta.memory.transport import AGENTLESS_TOOLS, check_reply
from tests.test_playbooks import PACKS, Metered, gateway

OUT = Path(__file__).parents[1] / "spikes" / "meko" / "out"
LOG = json.loads((OUT / "08_artifacts_selflearning.json").read_text("utf-8"))[
    "selflearning_query_log_6ee5ba35"
]
VERIFY = json.loads((OUT / "09_promoted_and_verify.json").read_text("utf-8"))["verify"]
PACK = str(PACKS.patterns)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_the_recorded_replies_are_read_and_cut_down() -> None:
    log = check_reply("selflearning_query_log", LOG)
    assert [set(row) for row in log["rows"]] == [{"id", "query", "band", "best_score", "reason"}] * 5
    assert {row["reason"] for row in log["rows"]} == {"weak_match", "nothing_matched"}
    # The reply behind "Meko's verdict is no proof": a gain of 0.0001 is called improved.
    assert check_reply("selflearning_verify", VERIFY) == {
        "outcome": "improved",
        "before": {"band": "low", "best_score": 0.3999},
        "after": {"band": "low", "best_score": 0.4},
    }
    for tool, reply in (("selflearning_query_log", log), ("selflearning_verify", VERIFY)):
        kept = check_reply(tool, reply)
        assert check_reply(tool, kept) == kept


@pytest.mark.parametrize(
    ("tool", "reply"),
    [
        ("selflearning_query_log", {}),
        ("selflearning_query_log", {"rows": [{**LOG["rows"][0], "id": ""}]}),
        ("selflearning_query_log", {"rows": [{**LOG["rows"][0], "best_score": "0.4"}]}),
        ("selflearning_query_log", {"rows": [{**LOG["rows"][0], "band": None}]}),
        ("selflearning_verify", {**VERIFY, "outcome": None}),
        ("selflearning_verify", {**VERIFY, "after": None}),
        ("selflearning_verify", {**VERIFY, "before": {"band": "low", "best_score": float("nan")}}),
    ],
)
def test_an_unexpected_reply_is_refused(tool: str, reply: dict[str, Any]) -> None:
    with pytest.raises(TransportFailed, match="details withheld"):
        check_reply(tool, reply)


def test_fake_mekos_replies_use_the_recorded_fields_only() -> None:
    fake = FakeMeko()

    async def scenario() -> tuple[Any, Any]:
        gw = gateway(fake)
        await gw.recall_pattern_candidates("new payee added")
        conversation = next(iter(fake.conversations))
        args = {"datapack_id": PACK, "conversation_id": conversation}
        log = await fake.call("selflearning_query_log", args)
        verified = await fake.call("selflearning_verify", {**args, "log_id": log["rows"][0]["id"]})
        return log, verified

    log, verified = run(scenario())
    assert set(log) <= set(LOG)
    assert set(log["rows"][0]) <= set(LOG["rows"][0])
    assert set(verified) <= set(VERIFY)
    assert set(verified["before"]) == set(VERIFY["before"])
    assert set(verified["after"]) == set(VERIFY["after"])
    assert log["rows"][0]["reason"] == "nothing_matched"  # the datapack is empty
    assert log["rows"][0]["best_score"] is None


def test_bands_follow_the_documented_limits() -> None:
    assert [band_of(s) for s in (None, 0.0, 0.4999, 0.5, 0.7499, 0.75, 1.0)] == [
        "low", "low", "low", "mid", "mid", "high", "high",
    ]  # fmt: skip


def test_only_context_searches_are_logged_newest_first_ten_a_page() -> None:
    fake = FakeMeko()

    async def scenario() -> None:
        gw = gateway(fake)
        for n in range(12):
            await gw.recall_pattern_candidates(f"query {n}")
        await gw.recall_behavior("a memory search")
        await gw.search_knowledge("a knowledge-base search")
        rows = fake.searches.rows[PACK]
        assert [r["query"] for r in rows] == [f"query {n}" for n in range(12)]
        assert len({r["id"] for r in rows}) == 12
        found = await gw.logged_search("query 11")
        assert found is not None
        assert found.log_id == rows[11]["id"]
        assert await gw.logged_search("query 1") is None  # on the second page, which is not read
        again = await gw.recall_pattern_candidates("query 11")
        assert not again.hits
        newest = await gw.logged_search("query 11")
        assert newest is not None
        assert newest.log_id == rows[12]["id"] != found.log_id

    run(scenario())
    log = fake.searches
    page = log.query_log({"datapack_id": PACK, "page": 2})  # low ones only, by default: all of them
    assert (page["total"], len(page["rows"]), page["has_more"]) == (13, 3, False)
    assert log.query_log({"datapack_id": PACK, "band": "mid,high"})["rows"] == []
    assert log.query_log({"datapack_id": str(PACKS.signals), "band": "all"})["rows"] == []
    with pytest.raises(MekoError, match="unknown band"):
        log.query_log({"datapack_id": PACK, "band": "best"})


def test_a_replay_compares_scores_and_is_not_logged() -> None:
    fake = FakeMeko()

    async def scenario() -> None:
        gw = gateway(fake)
        await gw.recall_pattern_candidates("new payee added")
        logged = await gw.logged_search("new payee added")
        assert logged is not None
        assert (logged.band, logged.best_score, logged.reason) == ("low", None, "nothing_matched")
        same = await gw.verify_search(logged.log_id)
        assert same is not None
        assert (same.outcome, same.after_score) == ("no_change", None)
        await gw.write_pattern("p", "a new payee added to a genuine savings account")  # a wrong lesson
        better = await gw.verify_search(logged.log_id)
        assert better is not None
        assert (better.outcome, better.before_score) == ("improved", None)  # it cannot tell it is wrong
        assert better.after_score is not None
        assert len(fake.searches.rows[PACK]) == 1
        with pytest.raises(MekoError):
            await gw.verify_search("no-such-id")

    run(scenario())


def test_logging_a_search_moves_no_memory_id() -> None:
    async def ids(searches: int) -> list[str | None]:
        gw = gateway(FakeMeko())
        for n in range(searches):
            await gw.recall_pattern_candidates(f"query {n}")
        return [await gw.write_pattern(k, f"pattern {k}") for k in ("a", "b")]

    assert run(ids(0)) == run(ids(5))


def test_the_tools_get_no_agent_id_and_count_as_context_searches(tmp_path: Path) -> None:
    assert {"selflearning_query_log", "selflearning_verify"} <= AGENTLESS_TOOLS  # their schemas refuse it
    schemas = {t["name"]: t for t in json.loads((OUT / "tools_schema.json").read_text("utf-8"))}
    fake, ledger = Metered(), QuotaLedger(tmp_path / "ledger.jsonl")

    async def scenario() -> None:
        gw = gateway(fake, ledger=ledger, throttle=None)
        await gw.recall_pattern_candidates("new payee added")
        logged = await gw.logged_search("new payee added")
        assert logged is not None
        await gw.verify_search(logged.log_id)

    run(scenario())
    sent = [(tool, args) for tool, args in fake.calls if tool.startswith("selflearning")]
    assert [tool for tool, _ in sent] == ["selflearning_query_log", "selflearning_verify"]
    for tool, args in sent:
        assert set(args) <= set(schemas[tool]["input_schema"]["properties"])
    assert ledger.used("context_search") == 3  # the search, the look into the log and the replay


def test_a_refused_quota_gives_nothing_back() -> None:
    gw = gateway(FakeMeko(quota={"context_search": 1}))

    async def scenario() -> None:
        await gw.recall_pattern_candidates("new payee added")
        assert await gw.logged_search("new payee added") is None
        assert gw.degraded is not None
        assert await gw.verify_search("any") is None

    run(scenario())
