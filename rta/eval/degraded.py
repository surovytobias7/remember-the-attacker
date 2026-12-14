"""Degraded gateways in the frozen report (item B12 of ``docs/tuning-freeze.md``).

The protocol ("How many worlds run live", step 7) keeps a run whose gateway degraded as it ran, and
reports the number of degraded worlds and, for each gateway, the bucket and time at which it
degraded. Each reported run's summary lists its degradations (``rta.detect.reported``), and
``rta eval --frozen`` keeps them with the run used per arm and world (``runs_used``). ``summarize``
counts the degraded worlds per arm and over all arms; ``render`` writes them into the report's
"Runs" section. A report without them (``rta eval``'s, which runs its own replays) gets no lines.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any


def summarize(runs_used: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """The degraded worlds per arm (a world is degraded for an arm when the run it used lists a
    degradation), the worlds degraded in any arm, and every degradation with its arms and world."""
    per_arm: dict[str, dict[str, Any]] = {}
    gateways: list[dict[str, Any]] = []
    worlds: set[int] = set()
    for used in runs_used:
        found = list(used.get("degradations") or [])
        for name in used["arms"]:
            arm = per_arm.setdefault(name, {"degraded": [], "worlds": 0})
            arm["worlds"] += 1
            if found:
                arm["degraded"].append(used["seed"])
        if found:
            worlds.add(used["seed"])
            gateways += [{"arms": list(used["arms"]), "seed": used["seed"], **d} for d in found]
    for arm in per_arm.values():
        arm["degraded"] = sorted(arm["degraded"])
    return {"worlds": sorted(worlds), "count": len(worlds), "per_arm": per_arm, "gateways": gateways}


def render(report: Mapping[str, Any]) -> list[str]:
    """The report's lines on degraded worlds, or none when the report does not count them."""
    degraded = report.get("degraded_worlds")
    if degraded is None:
        return []
    per_arm = ", ".join(
        f"{name} {len(arm['degraded'])} of {arm['worlds']}" for name, arm in degraded["per_arm"].items()
    )
    lines = ["", f"Degraded worlds: {degraded['count']} (per arm: {per_arm or 'none'})."]
    if degraded["gateways"]:
        lines += ["", "| Arms | World | Gateway | Bucket | Time | Reason |", "|---|---|---|---|---|---|"]
        lines += [
            f"| {', '.join(g['arms'])} | {g['seed']} | {g.get('agent')} | {g.get('bucket') or 'none'}"
            f" | {g.get('at')} | {g.get('reason')} |"
            for g in degraded["gateways"]
        ]
    return lines
