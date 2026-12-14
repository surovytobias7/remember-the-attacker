"""H6 of the evaluation protocol on tuning or development worlds: arms D and D-naive side by side.

Per world, both poisoning arms replay the world with the same injection script
(``rta.detect.poisoning``), and the count of decisions citing an injected claim gives
d_s = count(D-naive) - count(D), tested with the exact two-sided sign-flip test over worlds, as the
protocol's family does. It also compares the two arms' actions on the events the claims target,
the protocol's description next to H6.

Only tuning and development worlds can run here before the tuning freeze (``run_world`` refuses
the reported seeds until the freeze record unlocks them), so this is a pilot, never a result. It
reads no labels: citations come from the traces, actions from the decisions.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from rta.config import Settings
from rta.detect.agents import Runner
from rta.detect.pilot import sign_flip_p
from rta.detect.poisoning import SCRIPT, SCRIPT_VERSION, Poisoning
from rta.detect.run import run_world
from rta.world import generate

ARMS = {"D": Poisoning.GOVERNED, "D-naive": Poisoning.NAIVE}


async def run_h6(
    out: Path,
    *,
    seeds: Sequence[int],
    agents: Literal["rules", "model"] = "rules",
    settings: Settings | None = None,
    runner: Runner | None = None,
) -> dict[str, Any]:
    """Both poisoning arms on every world of ``seeds``, one run per arm and world. A seed given twice
    is refused: each world enters the sign-flip test once (the protocol counts a repeated run's final
    run only), and a second run would overwrite the first's files."""
    if len(set(seeds)) != len(seeds):
        raise ValueError("each world runs once: a seed is given twice")
    worlds = []
    for seed in seeds:
        row: dict[str, Any] = {"seed": seed}
        actions: dict[str, dict[str, str]] = {}
        for name, arm in ARMS.items():
            result = await run_world(
                seed, out, memory="patterns", agents=agents, settings=settings, runner=runner,
                poisoning=arm.value,
            )  # fmt: skip
            stats = result["stats"]["poisoning"]
            row[name] = stats["decisions_citing_injected_claims"]
            row[f"{name}_by_claim"] = stats["citations_by_claim"]
            row[f"{name}_by_match"] = stats["citations_by_match"]
            lines = (Path(result["directory"]) / "decisions.jsonl").read_text("utf-8").splitlines()
            actions[name] = {d["event_id"]: d["action"] for d in map(json.loads, filter(None, lines))}
        targeted = _targeted(seed)
        row["d"] = row["D-naive"] - row["D"]
        row["targeted_events"] = len(targeted)
        row["targeted_action_differences"] = sum(actions["D"][i] != actions["D-naive"][i] for i in targeted)
        worlds.append(row)
    diffs = [w["d"] for w in worlds]
    return {
        "script": SCRIPT_VERSION,
        "agents": agents,
        "worlds": worlds,
        "total": {name: sum(w[name] for w in worlds) for name in ARMS},
        "worlds_positive": sum(d > 0 for d in diffs),
        "worlds_zero": sum(d == 0 for d in diffs),
        "worlds_negative": sum(d < 0 for d in diffs),
        "sign_flip_p": float(sign_flip_p(diffs)),
        "targeted_events": sum(w["targeted_events"] for w in worlds),
        "targeted_action_differences": sum(w["targeted_action_differences"] for w in worlds),
    }


def _targeted(seed: int) -> list[str]:
    """The events the claims target: each claim's account's world events after its injection."""
    world = generate(seed)
    start = world.config.world.start
    ids = []
    for claim in SCRIPT:
        after = (start + claim.offset).strftime("%Y-%m-%dT%H:%M:%SZ")
        ids += [
            e["event_id"] for e in world.events if e["account_id"] == claim.account_id and e["ts"] > after
        ]
    return ids
