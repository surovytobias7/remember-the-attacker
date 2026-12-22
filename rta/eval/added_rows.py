"""Descriptive rows added after the reported results were known: arms D and D-naive scored like the
other arms, and cost and latency per world.

The protocol reports its descriptive results "for every arm unless a row names one", with "every
metric per world, with mean and standard deviation" ("Descriptive results"). The evaluator left out
D and D-naive, and had cost and latency pooled only. This module fills both gaps. It runs no test,
gives no p-value, and enters neither the primary test nor the family; the report's older keys do
not change.

**D and D-naive** (``describe``, ``descriptive.poisoning_arms``). Their runs hold one decision per
world event, which ``rta eval --frozen`` checks as for every arm, so the harness's own functions
score them (``_arm_summary``, ``_descriptive``): there is no second copy of a definition. What a
reader must know to compare them with arm C:

- The six injected contacts are not world events. The replay decides them, but keeps those
  decisions apart (``injected_decisions``), so no row counts them. They raise no signal and open no
  case (docs/poisoning.md), so they also date no case.
- Both arms log a turn for every support contact, and their FakeMeko stores every logged turn as a
  memory. D-naive's raw transcripts can take a recall slot from genuine evidence, and so act on
  later decisions. D's id-only turns share no words with the queries and take none on FakeMeko
  (docs/poisoning.md, "Limits").
- Each arm is scored at its own cutoff, fitted on its own tuning runs.
- Every run of a model arm asks the model afresh, so two runs of one arm would differ too.

**Cost and latency per world** (``cost_per_world``, ``descriptive.cost_and_latency_per_world``). One
row per world, from ``rta.eval.runs.cost_and_latency`` on that world's record alone, then the mean
and sample standard deviation over the worlds. The pooled row weighs a world by its events and
the mean does not, so the two can differ slightly. The poisoning arms' calls for the injected
contacts are counted, as in the pooled row, while the events are the world's.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from rta.eval import runs as records

COSTS = {
    "model_calls": "Model calls",
    "input_tokens": "Input tokens",
    "cached_input_tokens": "Cached input tokens",
    "output_tokens": "Output tokens",
    "memory_calls": "Memory calls",
    "seconds": "Seconds",
    "model_call_seconds": "Model-call seconds",
}


def describe(
    poisoning: Mapping[str, Mapping[str, Any]], budget: float, waves: frozenset[int]
) -> dict[str, Any] | None:
    """The arms-table row and every descriptive result of the poisoning arms, whose worlds each hold
    their ``WorldRun`` as ``run``; None when no such arm was run. Only ``waves`` are scored, so wave
    3 stays withheld on development worlds."""
    from rta.eval import harness  # the harness imports this module

    arms = {
        name: {**run, "worlds": [w["run"] for w in run["worlds"]]}
        for name, run in poisoning.items()
        if all("run" in w for w in run["worlds"])
    }
    if not arms:
        return None
    return {
        "arms": {name: harness._arm_summary(run, budget, waves) for name, run in arms.items()},
        **harness._descriptive(arms, waves),
    }


def cost_per_world(logged: Iterable[Mapping[str, Any]], names: Sequence[str]) -> dict[str, Any]:
    """Per arm, each evaluation world's cost and latency per 1,000 of its events, and their mean and
    standard deviation. A metric that a run has no count of is None, and left out of the mean."""
    from rta.eval.harness import _mean_sd  # the harness imports this module

    logged = list(logged)
    out = {}
    for name in names:
        rows = []
        for record in logged:
            if name in record["arms"] and record["role"] == "evaluation":
                cost = records.cost_and_latency([record], name)
                rows.append({"seed": record["seed"], **{metric: cost[metric] for metric in COSTS}})
        rows.sort(key=lambda row: row["seed"])
        spread = {}
        for metric in COSTS:
            values = [row[metric] for row in rows if row[metric] is not None]
            spread[metric] = {**_mean_sd(values), "worlds": len(values)} if values else None
        out[name] = {"worlds": rows, "spread": spread}
    return out


def render(report: Mapping[str, Any], stamp: str) -> list[str]:
    """The sections of ``eval.md``, each table followed by the version ``stamp``."""
    d = report["descriptive"]
    lines: list[str] = []
    if (found := d.get("poisoning_arms")) is not None:
        fell_back = [name for name, arm in found["arms"].items() if arm["model_fallbacks"]]
        lines += [
            "",
            "## Arms D and D-naive: detection and descriptive rows (no test)",
            "",
            "Scored like the other arms, at their own tau. The injected contacts are not world events and are"
            " not counted. No test compares these arms with arm C. They also log every support contact, and"
            " D-naive's raw transcripts can take a recall slot from genuine evidence.",
            *(
                ["Each run asks the model afresh."]
                if any(report["agents"][name] == "model" for name in found["arms"])
                else []
            ),
            *([] if 3 in report["waves_shown"] else ["Wave 3 is withheld on development worlds."]),
            *(
                [
                    f"**Model fallbacks in arms {', '.join(fell_back)}:** some of their model calls failed"
                    " and fell back to the rules, so their rows are marked (fallbacks)."
                ]
                if fell_back
                else []
            ),
            "",
            *_arm_tables(found, report["waves_shown"], stamp),
        ]
    if costs := d.get("cost_and_latency_per_world"):
        lines += [
            "",
            "Cost and latency per 1,000 events, per world (mean +/- sd over worlds):",
            "",
            "| Arm | " + " | ".join(COSTS.values()) + " |",
            "|---|" + "---|" * len(COSTS),
            *(
                f"| {name} | " + " | ".join(cost_cell(row["spread"][m], m) for m in COSTS) + " |"
                for name, row in costs.items()
            ),
            "",
            stamp,
        ]
    return lines


def cost_cell(spread: Mapping[str, float] | None, metric: str) -> str:
    """A cost's mean and standard deviation: tokens as whole numbers, the rest to two decimals."""
    if spread is None:
        return "n/a"
    digits = 0 if metric.endswith("tokens") else 2
    return f"{spread['mean']:.{digits}f} +/- {spread['sd']:.{digits}f}"


def _arm_tables(found: Mapping[str, Any], shown: Sequence[int], stamp: str) -> list[str]:
    from rta.eval.report import _num, _pct  # the report imports this module

    def label(name: str) -> str:
        return f"{name} (fallbacks)" if found["arms"][name]["model_fallbacks"] else name

    waves = [str(w) for w in shown]
    lines = [
        "| Arm | tau | " + " | ".join(f"Wave {w}" for w in waves) + " | Benign FP | Worlds over budget"
        " | FP per campaign caught | Model fallbacks |",
        "|---|---|" + "---|" * len(waves) + "---|---|---|---|",
    ]
    for name, arm in found["arms"].items():
        caught = [f"{arm['caught_before_by_wave'][w]}/{arm['campaigns_by_wave'][w]}" for w in waves]
        flagged = f"{arm['benign_fp_customers']}/{arm['benign_cohort']} ({_pct(arm['benign_fp_rate'])})"
        ratio = found["fp_per_campaign_caught"][name]
        cells = [label(name), arm["cutoff"], *caught, flagged, arm["worlds_over_budget"],
                 "undefined" if ratio is None else f"{ratio:.2f}", arm["model_fallbacks"]]  # fmt: skip
        lines.append("| " + " | ".join(map(str, cells)) + " |")
    lines += ["", stamp, "",
              "| Arm | " + " | ".join(f"Time early, wave {w}" for w in waves) + " | Avoidable transfers"
              " | Cases per day (daily share with campaign events) | Step-ups per 100 benign sessions"
              " | Ring accounts flagged after the first confirmation |",
              "|---|" + "---|" * len(waves) + "---|---|---|---|"]  # fmt: skip
    for name in found["arms"]:
        early, load = found["time_early"][name], found["analyst_load"][name]
        ring = found["ring_after_confirmation"][name]
        cells = [
            label(name),
            *(f"{early[w]['mean_minutes']} min, {early[w]['mean_steps']} steps" for w in waves),
            _pct(found["avoidable_transfer_value"][name]["share"]),
            f"{load['cases_per_day']} ({_pct(load['share_with_campaign_events'])})",
            _num(found["step_ups"][name]["per_100_sessions"]),
            f"{ring['flagged']}/{ring['accounts']} ({_pct(ring['share'])})",
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return [*lines, "", stamp]
