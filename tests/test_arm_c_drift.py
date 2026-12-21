"""Arm C still is what the tuning freeze froze, on the two tuning worlds.

The live replication of January 2027 runs arm C weeks after the freeze, from a ``main`` that has
changed since. This test catches a change to the arm before it reaches a live run: on tuning worlds 0
and 1, at arm C's frozen cutoff, it compares four things with their digests at the tag
``tuning-freeze`` (bebcd29), where they were computed:

- ``decisions``: every decision of a replay with the rules agents;
- ``traces``: every trace line of that replay (cases, scores, memories read, the guard);
- ``meko``: every call that replay sends to Meko (tool and arguments, in order), without the
  conversation ids;
- ``model``: every case input the model agents would be asked, with its system prompt.

A digest that differs means the arm decides, remembers or asks something else than the frozen one.
Undo the change, or put it behind an option that is off in every arm. New digests would not be a fix:
they would hide that the live runs and the frozen runs no longer compare.

Offline: FakeMeko, no model call (the model client only plans), no seed 2-22.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any

import pytest

import rta.detect.run
from rta.config import Settings
from rta.detect.model_client import ModelClient
from rta.memory import FakeMeko

TAU_C = 89  # rta/tuning-freeze.json: τ of arm C, on FakeMeko and on live Meko
# (how many, SHA-256) at the tag. The model inputs are as many as the live tuning runs' model calls
# (docs/tuning-results.md, "Model usage").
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
    return rta.detect.run.replay_world(
        seed, memory="patterns", agents=agents, cutoff=TAU_C, runner=runner, settings=Settings()
    )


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
def test_arm_c_is_the_frozen_arm(seed: int, monkeypatch: pytest.MonkeyPatch) -> None:
    backends: list[FakeMeko] = []

    def kept(*args: Any, **kwargs: Any) -> FakeMeko:
        backends.append(FakeMeko(*args, **kwargs))
        return backends[-1]

    monkeypatch.setattr(rta.detect.run, "FakeMeko", kept)
    assert asyncio.run(fingerprint(seed, backends)) == AT_THE_FREEZE[seed]
