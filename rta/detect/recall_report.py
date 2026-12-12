"""Where memory's catches come from: arms A, B and C side by side, with C's and B's extra catches
split by the memory evidence that carried them.

For each arm (memory ``off``, ``signals``, ``patterns``; rules agents, FakeMeko), τ is fitted on the
tuning worlds 0-1 as the protocol fits it (pooled benign cohort, 5%). Every world is then scored at
the arm's own τ: campaigns caught before completion per shown wave and benign false positives. A
campaign an arm catches early and arm A does not is an **extra catch**, put in one class by the
memory evidence in force at the arm's first flag on it, strongest first:

- ``indicator``: an exact indicator of a confirmed campaign (a device, payee, caller number or
  hosting IP), the blocklist part of memory;
- ``behaviour``: a confirmed pattern verified by its ordered steps, with no exact indicator;
- ``corroboration``: another account's recent case with the same steps, and neither of the above;
- ``none``: no memory evidence at that flag (the arm's τ differs from arm A's).

Wave 2 is also split by how a campaign links to wave 1: the ring's campaigns (linked by
construction), the crews' campaigns that reuse an exact indicator (mule, device, hosting server or
caller number) and the crews' campaigns that reuse none. This needs ``campaigns.json`` and is
evaluation only; the arms never read it.

**Wave 3 is withheld**: every world is scored through ``rta.eval.harness.WorldRun`` with waves 1
and 2 only, so no wave-3 campaign is scored, counted or printed.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from rta.config import Settings
from rta.detect.run import replay_world
from rta.eval.harness import WorldRun, fit_cutoff
from rta.world import TUNING_SEEDS

SHOWN = frozenset({1, 2})
ARMS = ("off", "signals", "patterns")
CLASSES = ("indicator", "behaviour", "corroboration", "none")
LINKS = ("ring", "crew_reusing", "crew_fresh")
EXACT_KINDS = ("payee_ids", "device_fps", "ips", "caller_numbers")


def link(campaign: Mapping[str, Any]) -> str:
    """How a campaign links to wave 1: the ring's, a crew's that reuses an exact indicator, or not."""
    if campaign.get("ring_id"):
        return "ring"
    reused = campaign["reused_indicators"]
    return "crew_reusing" if any(reused.get(kind) for kind in EXACT_KINDS) else "crew_fresh"


def evidence_at(
    traces: Sequence[Mapping[str, Any]], decisions: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """For every event, the trace whose score its decision carries: its own case update, or the
    case's last update before it (an event with no new signal keeps the case's standing score)."""
    by_event = {t["event_id"]: t for t in traces}
    last: dict[str, Mapping[str, Any]] = {}
    found: dict[str, Any] = {}
    for d in decisions:
        trace = by_event.get(d["event_id"])
        if trace is not None:
            last[trace["case_id"]] = trace
        elif d["case_id"] is not None:
            trace = last.get(d["case_id"])
        found[d["event_id"]] = trace
    return found


def classify(trace: Mapping[str, Any] | None) -> str:
    if trace is None:
        return "none"
    hows = {p["how"] for p in trace["guard"]["pattern_matches"]}
    if "indicator" in hows:
        return "indicator"
    if "behaviour" in hows:
        return "behaviour"
    if trace.get("corroboration"):
        return "corroboration"
    return "none"


async def _replay(seed: int, memory: str, settings: Settings | None) -> tuple[WorldRun, dict[str, Any]]:
    world, result = await replay_world(seed, memory=memory, settings=settings)
    decisions = json.loads(json.dumps(result.decisions))
    run = WorldRun(seed, world, decisions, SHOWN)
    return run, evidence_at(result.traces, decisions)


async def measure(
    seeds: Sequence[int],
    *,
    arms: Sequence[str] = ARMS,
    settings: Settings | None = None,
    budget: float = 0.05,
) -> dict[str, Any]:
    """Fit each arm on the tuning worlds, score it on ``seeds`` and split the extra catches."""
    if "off" not in arms:
        raise ValueError("arm A (memory off) is the baseline of every split")
    runs: dict[str, dict[int, tuple[WorldRun, dict[str, Any]]]] = {arm: {} for arm in arms}
    cutoffs: dict[str, dict[str, Any]] = {}
    for arm in arms:
        for seed in dict.fromkeys((*TUNING_SEEDS, *seeds)):
            runs[arm][seed] = await _replay(seed, arm, settings)
        cutoffs[arm] = fit_cutoff([runs[arm][s][0] for s in TUNING_SEEDS], budget)
    report: dict[str, Any] = {"seeds": list(seeds), "budget": budget, "cutoffs": cutoffs, "arms": {}}
    for arm in arms:
        tau = cutoffs[arm]["cutoff"]
        tau_a = cutoffs["off"]["cutoff"]
        caught = Counter[str]()
        by_link = Counter[str]()
        extra = {str(w): Counter[str]() for w in sorted(SHOWN)}
        lost = Counter[str]()
        fp = cohort = 0
        extra_list = []
        for seed in seeds:
            run, at = runs[arm][seed]
            base, _ = runs["off"][seed]
            fp += run.fp_customers(tau)
            cohort += run.cohort
            for campaign in run.world.campaigns:
                if campaign["wave"] not in SHOWN:
                    continue  # pragma: no cover - WorldRun keeps only the shown waves' outcomes
                cid = campaign["campaign_id"]
                wave = str(campaign["wave"])
                hit = run.campaign_before_max[cid] >= tau
                hit_a = base.campaign_before_max[cid] >= tau_a
                caught[wave] += hit
                if campaign["wave"] == 2:
                    by_link[link(campaign)] += hit
                    by_link[f"{link(campaign)}_campaigns"] += 1
                if hit and not hit_a:
                    position = run.first_flag(campaign, tau) or 0  # caught, so it has a first flag
                    kind = classify(at[campaign["event_ids"][position]])
                    extra[wave][kind] += 1
                    extra_list.append(
                        {"seed": seed, "campaign_id": cid, "playbook": campaign["playbook"],
                         "link": link(campaign), "evidence": kind}
                    )  # fmt: skip
                elif hit_a and not hit:
                    lost[wave] += 1
        report["arms"][arm] = {
            "cutoff": tau,
            "caught_by_wave": {w: caught[w] for w in ("1", "2")},
            "campaigns_by_wave": {
                str(w): sum(runs[arm][s][0].campaigns(w) for s in seeds) for w in sorted(SHOWN)
            },
            "benign_fp_customers": fp,
            "benign_cohort": cohort,
            "wave2_by_link": {k: by_link[k] for k in LINKS}
            | {f"{k}_campaigns": by_link[f"{k}_campaigns"] for k in LINKS},
            "extra_over_off": {w: {k: extra[w][k] for k in CLASSES} for w in extra},
            "lost_against_off": {w: lost[w] for w in ("1", "2")},
            "extra_catches": extra_list,
        }
    return report


def render(report: Mapping[str, Any]) -> str:
    seeds = report["seeds"]
    names = {"off": "A (off)", "signals": "B (signals)", "patterns": "C (patterns)"}
    lines = [
        f"seeds {seeds[0]}-{seeds[-1]} ({len(seeds)} worlds), rules agents, FakeMeko; waves 1 and 2 only"
        " (the held-out wave is not scored); not a result",
        "arm           tau  wave 1   wave 2   benign FP          extra over A (w2): ind/beh/cor/none  lost",
    ]
    for arm, r in report["arms"].items():
        w1 = f"{r['caught_by_wave']['1']}/{r['campaigns_by_wave']['1']}"
        w2 = f"{r['caught_by_wave']['2']}/{r['campaigns_by_wave']['2']}"
        rate = 100 * r["benign_fp_customers"] / r["benign_cohort"]
        fp = f"{r['benign_fp_customers']}/{r['benign_cohort']} ({rate:.1f}%)"
        e = r["extra_over_off"]["2"]
        split = "/".join(str(e[k]) for k in CLASSES)
        lost = r["lost_against_off"]["2"]
        lines.append(
            f"{names.get(arm, arm):12s}  {r['cutoff']:>3}  {w1:>7}  {w2:>7}  {fp:>17}  {split:>34}  {lost:>4}"
        )
    lines.append("wave 2 by link to wave 1: ring / crew reusing an exact indicator / crew fresh")
    for arm, r in report["arms"].items():
        k = r["wave2_by_link"]
        cells = ", ".join(f"{k[x]}/{k[x + '_campaigns']}" for x in LINKS)
        lines.append(f"{names.get(arm, arm):12s}  {cells}")
    return "\n".join(lines)
