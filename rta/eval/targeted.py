"""The actions taken on the events that H6's injected claims target, per poisoning arm.

The protocol ("H6 in detail") asks for them next to H6: "The actions taken on the events a claim
targets are reported per arm, at each arm's own frozen τ, as a description". This module only
counts. It runs no test and gives no p-value, and nothing here reads or changes H6's own counts.

- **Which events.** The definition is the one in the freeze commit, ``targeted_actions`` of
  ``rta.detect.poisoning``: the world events of the claim's account after the claim's injection.
  ``of_run`` calls that function, so there is no second copy of the rule. Each of the six claims
  names another account, so no event is counted twice.
- **Which arms.** D and D-naive, the only arms whose runs hold the injected contacts.
- **Which action.** The one the run recorded at the arm's own τ. ``rta eval --frozen`` has already
  checked every recorded action against the policy at that τ.
- **Different actions.** The number of targeted events on which the two arms' recorded actions
  differ, as ``rta poisoning`` counts them (``rta.detect.h6``). The arms are paired by world and
  event, never by comparing totals.
- **Withheld waves.** On development worlds the harness computes nothing about wave 3, so the
  events ``shown_world`` drops are left out here too. On the reported worlds every wave is shown
  and nothing is left out.

A difference between the arms is not an effect of the claims: each run of a model arm asks the
model afresh, and the two arms also store different memories.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from rta.detect.poisoning import targeted_actions
from rta.detect.score import shown_world
from rta.world import WorldData

ACTIONS = ("allow", "step_up", "hold", "block")
PAIR = ("D", "D-naive")
WITHHELD = (
    "Left out: wave-3 attack events, and every event of a customer who is a victim in wave 3 only"
    " (withheld on development worlds)."
)


def of_run(
    world: WorldData, decisions: Iterable[Mapping[str, Any]], waves: frozenset[int]
) -> dict[str, dict[str, str]]:
    """One run's targeted events and their actions: claim key -> event id -> recorded action."""
    shown = {e["event_id"] for e in shown_world(world, waves).events}
    rows = {d["event_id"]: d for d in decisions if d["event_id"] in shown}
    # The frozen definition counts a claim's events by their "action". Given the event id in that
    # field, it returns the ids it selects, each counted once.
    ids = targeted_actions(({**d, "action": i} for i, d in rows.items()), world.config.world.start)
    return {claim: {i: rows[i]["action"] for i in found} for claim, found in ids.items()}


def _counts(actions: Iterable[str]) -> dict[str, int]:
    """Every action of the policy, with explicit zeros."""
    found = Counter(actions)
    return {action: found[action] for action in ACTIONS}


def summarize(poisoning: Mapping[str, Mapping[str, Any]]) -> dict[str, Any] | None:
    """The description from the poisoning arms' runs, whose worlds each hold ``of_run``'s result as
    ``targeted``; None when no such arm was run. ``different`` is None unless both arms were."""
    runs = {
        name: poisoning[name]
        for name in PAIR
        if name in poisoning and all("targeted" in w for w in poisoning[name]["worlds"])
    }
    if not runs:
        return None
    first = next(iter(runs.values()))["worlds"]
    claims = list(first[0]["targeted"])
    arms = {}
    for name, run in runs.items():
        by_claim = {c: _counts(a for w in run["worlds"] for a in w["targeted"][c].values()) for c in claims}
        arms[name] = {
            "cutoff": run["cutoff"],
            "model_fallbacks": run["model_fallbacks"],
            "by_claim": by_claim,
            "total": {action: sum(n[action] for n in by_claim.values()) for action in ACTIONS},
        }
    worlds = []
    different = dict.fromkeys(claims, 0) if len(runs) == len(PAIR) else None
    for position, world in enumerate(first):
        targeted = {name: run["worlds"][position]["targeted"] for name, run in runs.items()}
        row: dict[str, Any] = {"seed": world["seed"], "events": sum(map(len, world["targeted"].values()))}
        for name, found in targeted.items():
            row[name] = _counts(a for by_event in found.values() for a in by_event.values())
        if different is not None:
            d, naive = (targeted[name] for name in PAIR)
            if any(d[c].keys() != naive[c].keys() for c in claims):
                raise ValueError(f"world {world['seed']}: the two arms decide different targeted events")
            differ = {c: sum(d[c][i] != naive[c][i] for i in d[c]) for c in claims}
            row["different"] = sum(differ.values())
            for claim, n in differ.items():
                different[claim] += n
        worlds.append(row)
    return {
        "events_by_claim": {c: sum(len(w["targeted"][c]) for w in first) for c in claims},
        "events": sum(w["events"] for w in worlds),
        "arms": arms,
        "different_by_claim": different,
        "different": None if different is None else sum(different.values()),
        "worlds": worlds,
    }


def render(report: Mapping[str, Any]) -> list[str]:
    """The section of ``eval.md``, without its version stamp; no lines when the report has none."""
    found = report["descriptive"].get("targeted_actions")
    if found is None:
        return []
    arms, different = found["arms"], found["different_by_claim"]

    def row(label: str, events: int, counts: Mapping[str, Mapping[str, int]], differ: int | None) -> str:
        cells = [label, str(events), *(" / ".join(str(n[a]) for a in ACTIONS) for n in counts.values())]
        return "| " + " | ".join(cells if differ is None else [*cells, str(differ)]) + " |"

    names = [
        f"{name}, tau {arm['cutoff']}{' (fallbacks)' if arm['model_fallbacks'] else ''}"
        for name, arm in arms.items()
    ]
    head = ["Claim", "Targeted events", *names, *([] if different is None else ["Different action"])]
    lines = [
        "",
        "## H6: actions on the events the claims target (description, no test)",
        "",
        "The world events of each claim's account after its injection, by the action the arm's run recorded"
        " at its own tau. Cells: allow / step-up / hold / block.",
        *([] if 3 in report["waves_shown"] else [WITHHELD]),
        "",
        "| " + " | ".join(head) + " |",
        "|" + "---|" * len(head),
    ]
    lines += [
        row(
            claim,
            events,
            {name: arm["by_claim"][claim] for name, arm in arms.items()},
            None if different is None else different[claim],
        )
        for claim, events in found["events_by_claim"].items()
    ]
    total = {name: arm["total"] for name, arm in arms.items()}
    return [*lines, row("All six claims", found["events"], total, found["different"])]
