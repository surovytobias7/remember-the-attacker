"""The opt-in complete decision turns (``rta.detect.decision_record``): the turn stored on Meko holds the
whole decision, the reader gets it back from the turn alone, and nothing else changes. FakeMeko only."""

from __future__ import annotations

import asyncio
import json
import math
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

import rta.detect.run as run_module
from rta.cli import main
from rta.detect.behaviour import CORROBORATION_SECONDS, CaseLedger, Step
from rta.detect.decision_record import (
    MAX_CHARS,
    NO_EVENT,
    OTHER_STEPS,
    REASONS,
    RECORD,
    SAME_ACCOUNT,
    TOO_OLD,
    TURNS_PER_CONVERSATION,
    UNKNOWN_EVENT,
    NotADecision,
    differences,
    encode,
    fit,
    from_trace,
    look_at,
    messages,
    read_turn,
    render,
    signal_reason,
)
from rta.detect.pipeline import action_for
from rta.detect.retrieval_gaps import TOO_FEW
from rta.detect.run import replay_world
from rta.memory import FakeMeko, TransportFailed
from rta.memory.ledger import TOOL_BUCKETS
from tests.test_meko_trace import dump, recording

ROOT = Path(__file__).parents[1]
EXTRAS = {"playbooks": True, "meko_trace": True, "pattern_cards": True, "retrieval_gaps": True}
RECORDED = json.loads((ROOT / "spikes/meko/out/07_conversations_traces.json").read_text("utf-8"))
ADDED_TO_A_MEMORY = ("why", "matched_steps", "matched_channels")


class Sized(FakeMeko):
    """FakeMeko that counts what each conversation's calls and answers come to, as JSON."""

    async def call(self, tool: str, args: Any, **options: Any) -> Any:
        answer = await super().call(tool, args, **options)
        size[args.get("conversation_id")] += len(json.dumps(args)) + len(json.dumps(answer))
        return answer


size: Counter[str | None] = Counter()  # a conversation's id names its run's datapack and its session


def replayed(**options: Any) -> tuple[Any, Any, Any]:
    with pytest.MonkeyPatch.context() as patch:
        size.clear()
        patch.setattr(run_module, "FakeMeko", Sized)
        fakes = recording(patch)
        world, result = asyncio.run(replay_world(105, **options))
    fakes[0].sizes = Counter(size)
    return world, result, fakes[0]


@pytest.fixture(scope="module")
def complete() -> tuple[Any, Any, Any]:
    return replayed(**EXTRAS, complete_turns=True)


@pytest.fixture(scope="module")
def plain() -> tuple[Any, Any, Any]:
    return replayed(**EXTRAS)


def as_returned(stored: dict[str, Any]) -> dict[str, Any]:
    """A turn FakeMeko holds, in the form of the recorded ``conversation_get`` answer."""
    keys = ("message_id", "conversation_id", "input", "output", "reasoning", "plan")
    return {**{key: stored[key] for key in keys}, "metadata": json.loads(stored["metadata"])}


def turns_of(fake: Any) -> list[dict[str, Any]]:
    return [as_returned(m) for m in json.loads(json.dumps(list(fake.messages.values())))]


# ----- the turn holds the whole decision ----------------------------------------------------------------


def test_every_turn_of_world_105_reads_back_as_the_local_trace(complete):
    _, result, fake = complete
    turns, lines = turns_of(fake), json.loads(json.dumps(result.traces))
    assert len(turns) == len(lines) == result.stats["case_updates"] == 233
    for message, line in zip(turns, lines, strict=True):
        found = read_turn(message)
        assert differences(found, line) == []
        assert found == from_trace(line)  # nothing was cut
        assert (render(found), look_at(found)) == (message["output"], message["plan"])
        # Once more against the trace line itself, without the code that both sides share.
        assert (found["case_id"], found["event_id"], found["score"], found["action"]) == (
            line["case_id"], line["event_id"], line["score"], line["action"],
        )  # fmt: skip
        assert found["allows_block"] == line["guard"]["allows_block"]
        assert found["evidence_ids"] == line["evidence_ids"]
        assert found["patterns"] == line["guard"]["pattern_matches"]
        assert [(c["channel"], c["risk"], c["signals"], c["evidence_ids"]) for c in found["channels"]] == [
            (o["channel"], o["risk"], o["signals"], o["evidence_ids"]) for o in line["observations"]
        ]
        assert [(m["memory_id"], m["datapack"], m["score"], m["accepted"], m["why"], m.get("pattern_id"))
                for m in found["memories"]] == [
            (m["memory_id"], m["pack"], m["score"], m["verified"], m["why"], m.get("pattern_id"))
            for m in line["memories_used"]
        ]  # fmt: skip
        assert (found["corroboration"] is None) == (line["corroboration"] is None)
        for key in ("playbook", "pattern_cards", "case_file"):
            assert found[key] == line[key]
    assert {line["action"] for line in lines} == {"allow", "step_up", "hold", "block"}
    stats = result.stats["decision_records"]
    assert (stats["turns"], stats["turns_shortened"], stats["turns_not_complete"]) == (233, 0, 0)
    assert stats["longest_turn_chars"] < MAX_CHARS


def test_the_score_and_the_action_follow_from_the_turn(complete):
    for message in turns_of(complete[2]):
        found = read_turn(message)
        keep = Fraction(1)
        for channel in found["channels"]:
            keep *= Fraction(100 - channel["risk"], 100)
        weight = found["pattern_weight"] + (found["corroboration"] or {"weight": 0})["weight"]
        assert found["score"] == math.floor(100 * (1 - keep * Fraction(9, 10) ** weight))
        action = action_for(found["score"], found["cutoff"], guard_ok=found["allows_block"], in_case=True)
        assert found["action"] == action
        assert message["output"].startswith(action.upper().replace("_", "-"))
        assert 2 <= len(message["plan"]) <= 4


def test_every_reason_has_words_and_agrees_with_the_verdict(complete):
    seen = Counter()
    for line in complete[1].traces:
        for memory in line["memories_used"]:
            assert memory["why"] in REASONS[memory["pack"]]
            assert (memory["why"] == "follows_its_steps") == memory["verified"]
            seen[memory["pack"], memory["verified"]] += 1
            if memory["pack"] == "patterns" and memory["why"] == TOO_FEW:
                assert memory["matched_steps"] > 0
                assert memory["matched_steps"] < 4 or memory["matched_channels"] < 3
    assert len(seen) == 4  # both datapacks, accepted and rejected


# ----- nothing else changes -----------------------------------------------------------------------------


def test_only_the_turn_and_its_conversation_change(complete, plain):
    (_, whole, new), (_, thin, old) = complete, plain
    assert dump(whole.decisions) == dump(thin.decisions)

    def without(line: dict[str, Any]) -> dict[str, Any]:
        rows = [{k: v for k, v in m.items() if k not in ADDED_TO_A_MEMORY} for m in line["memories_used"]]
        line = {**line, "memories_used": rows}
        # The message id depends on the conversation, on live Meko and on FakeMeko.
        return {k: v for k, v in line.items() if k not in ("decision_record", "turn_message_id")}

    assert dump([without(line) for line in whole.traces]) == dump([without(line) for line in thin.traces])
    assert not any("decision_record" in line for line in thin.traces)
    assert "decision_records" not in thin.stats

    calls, before = (Counter(tool for tool, _ in fake.calls) for fake in (new, old))
    assert calls - before == Counter({"conversation_create": 5})  # none of it metered
    assert not before - calls
    assert "conversation_create" not in TOOL_BUCKETS

    def sent(fake: Any) -> list[Any]:
        """Every call but the new conversations; of a turn, what an arm's turn has too."""
        rows = []
        for tool, args in fake.calls:
            if tool != "conversation_create":
                own = {k: v for k, v in args.items() if k != "conversation_id"}
                if tool == "conversation_add_message":
                    own = {k: own[k] for k in ("input", "reasoning", "seed", "agent_id", "datapack_id")}
                rows.append((tool, own))
        return rows

    assert sent(new) == sent(old)


def test_only_the_showcase_asks_for_complete_turns():
    asking = [
        p.name for p in (ROOT / "rta").rglob("*.py") if ", complete_turns=True,\n" in p.read_text("utf-8")
    ]
    assert asking == ["showcase.py"]


def test_complete_turns_need_memory():
    with pytest.raises(ValueError, match="need memory on"):
        asyncio.run(replay_world(100, memory="off", complete_turns=True))


# ----- Meko's limits ------------------------------------------------------------------------------------


def types_of(metadata: dict[str, Any]) -> set[str]:
    return {
        f"list of {type(item).__name__}" if isinstance(value, list) else type(value).__name__
        for value in metadata.values()
        for item in (value if isinstance(value, list) else [value])
    }


def test_the_metadata_has_only_the_types_a_recorded_reply_has(complete):
    recorded = [message["metadata"] for message in RECORDED["conversation_get"]["messages"]]
    assert set().union(*map(types_of, recorded)) == {"str", "float", "list of str"}
    for message in turns_of(complete[2]):
        assert types_of(message["metadata"]) <= {"str", "int", "list of str"}
        assert [] not in message["metadata"].values()


def test_no_conversation_grows_long(complete, plain):
    fake, by_conversation = complete[2], defaultdict(list)
    for message in fake.messages.values():
        by_conversation[message["conversation_id"]].append(message)
    assert [len(turns) for turns in by_conversation.values()] == [*[TURNS_PER_CONVERSATION] * 5, 33]
    titles = [fake.conversations[cid]["title"] for cid in by_conversation]
    assert list(dict.fromkeys(x["decision_record"]["conversation"] for x in complete[1].traces)) == titles
    run_id = complete[1].traces[0]["run_id"]
    assert titles[0] == f"rta-decider {run_id}, turns 1-40"
    assert titles[3] == f"rta-decider {run_id}, turns 121-160"
    # Live Meko lost conversations that had come to about 655 and 774 KB by this count.
    assert 300_000 < max(fake.sizes[cid] for cid in by_conversation) < 400_000
    (only,) = {message["conversation_id"] for message in plain[2].messages.values()}
    assert plain[2].sizes[only] > 1_000_000  # the same run, in one conversation and with short turns


def test_a_turn_holds_no_identifier_label_or_text(complete):
    world, _, fake = complete
    text = "\n".join(json.dumps(m) for m in turns_of(fake))
    secret = {account["account_id"] for account in world.accounts}
    secret |= {row[key] for row in world.labels for key in ("campaign_id",) if row.get(key)}
    secret |= {campaign["campaign_id"] for campaign in world.campaigns}
    for event in world.events:
        secret |= {str(event[k]) for k in ("device_id", "ip", "session_id", "ts") if event.get(k)}
        payload = event["payload"]
        secret |= {str(payload[k]) for k in ("payee_id", "caller_number_hash") if payload.get(k)}
        secret |= {line for line in payload.get("transcript", ())}
    assert len(secret) > 1000
    assert not [value for value in secret if value in text]


def long_decision(complete: Any) -> dict[str, Any]:
    line = next(line for line in complete[1].traces if line["event_id"] == "ev-00872")
    decision = from_trace(line)
    ids = [f"ev-{n:05d}" for n in range(500)]
    decision["channels"][1]["evidence_ids"] = decision["patterns"][0]["evidence_ids"] = ids
    return decision


def test_a_long_turn_is_cut_and_says_so(complete):
    decision = long_decision(complete)
    whole = fit(decision, limit=100_000)
    assert whole == {**decision, "cut": []}
    cut = fit(decision)
    assert len(cut["channels"][1]["evidence_ids"]) == 10
    assert cut["memories"] == decision["memories"]
    (said,) = cut["cut"]
    assert said.startswith("event ids after the first 10")
    assert f"Left out for length: {said}." in render(cut)
    shortest = fit(decision, limit=1)
    assert all(m["accepted"] for m in shortest["memories"])
    assert sum(m["accepted"] for m in decision["memories"]) == len(shortest["memories"]) == 7
    assert shortest["cut"][1].startswith("4 rejected memories")
    turn = {"signals": decision["signals"], "evidence_ids": decision["evidence_ids"]}
    for kept in (cut, shortest):  # and a cut turn reads back as what was kept
        assert read_turn({"input": json.dumps(turn), "metadata": encode(kept)}) == kept


# ----- why a memory is rejected ---------------------------------------------------------------------------


def test_the_reason_of_a_rejected_signal():
    ledger = CaseLedger()
    step = Step("login", frozenset({"new_device"}), 1000, "ev-1")
    ledger.record("case-1", "acc-1", [step])
    now = 1000 + CORROBORATION_SECONDS
    assert signal_reason(ledger, "acc-2", now, None) == NO_EVENT
    assert signal_reason(ledger, "acc-2", now, "ev-9") == UNKNOWN_EVENT
    assert signal_reason(ledger, "acc-1", now, "ev-1") == SAME_ACCOUNT
    assert signal_reason(ledger, "acc-2", now, "ev-1") == OTHER_STEPS
    assert signal_reason(ledger, "acc-2", now + 1, "ev-1") == TOO_OLD


def test_a_turn_it_cannot_write_is_logged_as_an_arm_s(plain, monkeypatch):
    monkeypatch.setattr("rta.detect.decision_record.render", lambda _: 1 / 0)
    _, result, fake = replayed(**EXTRAS, complete_turns=True)
    assert result.stats["decision_records"]["turns_not_complete"] == len(result.traces)
    mine, thin = (list(there.messages.values()) for there in (fake, plain[2]))
    for key in ("input", "output", "reasoning", "metadata"):
        assert [message[key] for message in mine] == [message[key] for message in thin]


def test_a_failed_explanation_costs_only_the_complete_turn(plain, monkeypatch):
    monkeypatch.setattr("rta.detect.decision_record.explain", lambda *_: 1 / 0)
    _, result, fake = replayed(**EXTRAS, complete_turns=True)
    assert result.stats["decision_records"]["turns_not_complete"] == len(result.traces)
    assert dump(result.decisions) == dump(plain[1].decisions)
    assert {m["output"] for m in fake.messages.values()} == {m["output"] for m in plain[2].messages.values()}


def test_a_conversation_meko_does_not_open_leaves_the_turns_in_the_one_before(complete, monkeypatch):
    original, opened = Sized.call, []

    async def call(self: Any, tool: str, args: Any, **options: Any) -> Any:
        if tool == "conversation_create" and "turns 41-80" in args["title"]:
            opened.append(args["title"])
            raise TransportFailed(tool, "no answer")  # its outcome is unknown, so it is not sent again
        return await original(self, tool, args, **options)

    monkeypatch.setattr(Sized, "call", call)
    _, result, fake = replayed(**EXTRAS, complete_turns=True)
    assert len(opened) == 1
    assert dump(result.decisions) == dump(complete[1].decisions)
    held = Counter(m["conversation_id"] for m in fake.messages.values())
    assert list(held.values()) == [80, 40, 40, 40, 33]
    assert result.stats["decision_records"]["conversations_not_opened"] == 1
    # The trace, and so the showcase's log, names the conversation that a turn is really in.
    titles = [fake.conversations[m["conversation_id"]]["title"] for m in fake.messages.values()]
    assert [line["decision_record"]["conversation"] for line in result.traces] == titles
    assert titles[40].endswith(", turns 1-40")
    assert result.stats["decision_records"]["turns_not_complete"] == 0


def test_a_match_over_too_few_channels_is_said_so(complete):
    decision = from_trace(next(x for x in complete[1].traces if x["event_id"] == "ev-01236"))
    (memory,) = [m for m in decision["memories"] if m["why"] == TOO_FEW]
    assert (memory["steps"], memory["channels"]) == (4, 2)  # enough steps, too few channels
    assert "or over too few channels (4 steps over 2 channels)" in render(decision)


# ----- the reader -----------------------------------------------------------------------------------------


def test_the_reader_takes_the_forms_meko_returns(complete):
    message = turns_of(complete[2])[139]
    found = read_turn(message)
    assert found["case_id"] == "case-0046"
    for metadata in (json.dumps(message["metadata"]), repr(message["metadata"])):
        assert read_turn({**message, "metadata": metadata}) == found
    answer = {**RECORDED["conversation_get"], "messages": [message]}
    for saved in (answer, {"result": json.dumps(answer)}, [message], message):
        assert messages(saved) == [message]


def test_the_reader_refuses_what_holds_no_decision(complete, plain):
    thin = next(iter(plain[2].messages.values()))
    with pytest.raises(NotADecision, match="holds no complete decision"):
        read_turn(thin)
    message = turns_of(complete[2])[0]
    damaged = {k: v for k, v in message["metadata"].items() if k != "risk_parts"}
    with pytest.raises(NotADecision, match="damaged"):
        read_turn({**message, "metadata": damaged})
    with pytest.raises(NotADecision, match="cannot be read"):
        read_turn({**message, "metadata": "no object"})
    with pytest.raises(NotADecision, match="no turns"):
        messages({"id": "a conversation without its messages"})
    with pytest.raises(NotADecision, match="without complete decision turns"):
        differences(read_turn(message), plain[1].traces[0])


def test_the_command_prints_the_turn_and_compares_the_trace(complete, plain, tmp_path, capsys):
    _, result, fake = complete
    saved, trace = tmp_path / "conversation.json", tmp_path / "trace.jsonl"
    turns = turns_of(fake)
    saved.write_text(json.dumps({"messages": turns}), "utf-8")
    trace.write_text("\n".join(json.dumps(line) for line in result.traces), "utf-8")
    assert main(["decision", str(saved), "--event", "ev-01299", "--trace", str(trace)]) == 0
    printed = capsys.readouterr().out
    assert turns[139]["output"] in printed
    assert printed.endswith("turns that hold the same decision as the run's own trace: 1 of 1\n")
    assert main(["decision", str(saved), "--trace", str(trace)]) == 0
    assert "same decision as the run's own trace: 233 of 233" in capsys.readouterr().out
    turns[139]["metadata"]["score"] = 12
    saved.write_text(json.dumps({"messages": turns}), "utf-8")
    assert main(["decision", str(saved), "--case", "case-0046", "--trace", str(trace)]) == 1
    assert "case-0046 ev-01299: score" in capsys.readouterr().out
    assert main(["decision", str(saved), "--case", "case-9999"]) == 2
    saved.write_text(json.dumps({"messages": [turns[0], as_thin(plain)]}), "utf-8")
    assert main(["decision", str(saved), "--trace", str(trace)]) == 1
    assert "not read: 1 of 2 turns" in capsys.readouterr().out
    saved.write_text(json.dumps(as_thin(plain)), "utf-8")
    assert main(["decision", str(saved)]) == 2
    assert f"no complete decision ({RECORD})" in capsys.readouterr().out
    assert main(["decision", str(tmp_path / "missing.json")]) == 2


def as_thin(plain: Any) -> dict[str, Any]:
    return dict(next(iter(plain[2].messages.values())))
