"""The code of arm C still replays the two tuning worlds as it did at the tuning freeze.

The live replication of January 2027 runs arm C weeks after the freeze, from a ``main`` that has
changed since. On tuning worlds 0 and 1, with the arm as ``rta.eval.arms`` defines it and the τ of
the freeze record, this test compares four things with their digests at the tag ``tuning-freeze``
(bebcd29), where they were computed:

- ``decisions``: every decision of a replay with the rules agents;
- ``traces``: every trace line of that replay (cases, scores, memories read, the guard);
- ``meko``: every call that replay sends to Meko (tool and arguments, in order), without the
  conversation ids;
- ``model``: every case input the model client would send, with its system prompt, when it plans the
  replay. The plan answers each case with the rules, so these are not the exact inputs of a run in
  which the model answered and its own answers went into the memory.

The model's settings are guarded by its pin. A changed system prompt or answer schema fails here (the
client checks both against rta/detect/model_pin.json when it plans), and so does a rewritten pin (the
freeze record holds its digest). A changed model id, effort or flag with the pin left as it was fails
tests/test_model_mode.py instead. What this test does not see at all is code that only a model's
answer or a live run reaches: the live path, the settle waits, the transport. They have tests of
their own.

A digest that differs means that the arm changed, or something the replay needs did (FakeMeko's
ranking, the form of a trace line). For the arm: undo the change, or put it behind an option that is
off in every arm. For anything else, new digests need a PR that shows, field by field, that no
decision, no call to live Meko and no model input changed.

Offline: FakeMeko, no model call, no seed 2-22.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

import rta.detect.run
from rta.config import Settings
from rta.detect.model_client import ModelClient
from rta.eval.arms import arm_by_name
from rta.freeze import load_record
from rta.memory import FakeMeko

RECORD = Path(rta.__file__).with_name("tuning-freeze.json")
# (how many, SHA-256) at the tag.
AT_THE_FREEZE = {
    0: {
        "decisions": (2159, "a0851d600a6103cd5514513dce475bd08713a684710d292693492e6b33f728a9"),
        "traces": (226, "2e6cd7b00caae86f1c30882f775e632ff6664494c4e753cce5132675594b0dd5"),
        "meko": (913, "af0b793a155028eb2d8c4545fd16243bfa67ce308f9c60abb4a524c250c5d75f"),
        "model": (297, "7149e6171e48297b70deb6619338c13979a752011fb4b30533880c1859adda09"),
    },
    1: {
        "decisions": (2128, "105b433746b5b8a9a308c76ff91ccb95cb72099077b97db3902469965bdc05c1"),
        "traces": (272, "47f4c9813ad4a5dce6ac1825ac61a3aaaa0bb23ae8deb4ef8bfdf19405560015"),
        "meko": (1097, "e35f88fe0be7c5f8395c52fd5dc7af69f61ae00f158a12b294ca9637cc27eb67"),
        "model": (343, "ba41b86becc2ad00990c4bdc4b19b6484faa7feb6ff60059aa81b7e036339666"),
    },
}


def digest(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode()).hexdigest()


def replay(seed: int, agents: str, runner: Any = None) -> Any:
    arm, record = arm_by_name("C"), load_record(RECORD)
    assert record is not None
    return rta.detect.run.replay_world(
        seed, memory=arm.memory, poisoning=arm.poisoning, agents=agents, cutoff=record.tau("C", "live"),
        runner=runner, settings=Settings(),
    )  # fmt: skip


async def fingerprint(seed: int, backends: list[FakeMeko]) -> dict[str, Any]:
    _, result = await replay(seed, "rules")
    (backend,) = backends  # one FakeMeko for the whole run
    calls = [
        [tool, {name: value for name, value in args.items() if name != "conversation_id"}]
        for tool, args in backend.calls
    ]
    planner = ModelClient(None, cache_mode="off")  # no CLI: it collects the case inputs, asks nothing
    await planner.prefetch(lambda: replay(seed, "model", planner))
    asked = [[request.channel, request.system, request.prompt] for request in planner.take_collected()]
    return {
        "decisions": (len(result.decisions), digest(result.decisions)),
        "traces": (len(result.traces), digest(result.traces)),
        "meko": (len(calls), digest(calls)),
        "model": (len(asked), digest(asked)),
    }


@pytest.mark.parametrize("seed", sorted(AT_THE_FREEZE))
def test_arm_c_replays_as_at_the_freeze(seed: int, monkeypatch: pytest.MonkeyPatch) -> None:
    assert arm_by_name("C").agents == "model"
    backends: list[FakeMeko] = []

    def kept(*args: Any, **kwargs: Any) -> FakeMeko:
        backends.append(FakeMeko(*args, **kwargs))
        return backends[-1]

    monkeypatch.setattr(rta.detect.run, "FakeMeko", kept)
    assert asyncio.run(fingerprint(seed, backends)) == AT_THE_FREEZE[seed]
