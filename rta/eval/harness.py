"""``run_eval``: every arm fitted on the tuning worlds, run on the evaluation worlds, compared.

1. **Operating point.** Each arm runs both tuning worlds once; τ is the smallest cutoff at which
   at most 5% of the pooled benign cohort is flagged, or 101 if none is (the arm is then
   infeasible at the budget). The fit reads only the benign cohort's scores (``fit_cutoff``); no
   campaign outcome is computed for it.
2. **Evaluation worlds.** Each arm runs every evaluation world once. One replay serves every
   cutoff, because no arm's state depends on τ, so the cutoff sweep and "arm C at arm A's cutoff"
   are read from the same replays.
3. **Tests.** The primary endpoint (wave 2, C - A, false-alarm guard) and the family H2-H6 with
   Holm's adjustment, each an exact two-sided sign-flip test over worlds.
4. **Descriptive results** from the same replays: the cutoff sweep, arm C at arm A's cutoff,
   false positives per campaign caught, time early, potentially avoidable transfer value, analyst
   load, step-ups per 100 benign sessions and ring accounts flagged after the first confirmation;
   cost and latency per 1,000 events from the run records (``rta.eval.runs``); what memory evidence
   arm C's early wave-2 catches had (``rta.eval.evidence``), what its memory searches had to choose
   from (``rta.eval.searches``), and how much earlier the points for memory make its flags
   (``rta.eval.weight``).
5. **H6.** The poisoning arms D and D-naive are fitted on the tuning worlds like every arm
   (protocol, decision 4) and replay every evaluation world once at their τ, for their counts of
   decisions citing an injected claim. No count depends on τ, but an arm infeasible at the
   budget (τ = 101) makes H6 enter the family with p = 1. As a description, without a test: the
   actions on the events the claims target (``rta.eval.targeted``), and the two arms' detection and
   descriptive rows (``rta.eval.added_rows``), kept apart from the other arms'.

Before the tuning freeze only the development worlds (100-119) can be evaluated, so nothing here
is a result. **Wave 3 is withheld** until then: the protocol holds the wave-3 playbooks out of the
design, so no count, test or description that involves a wave-3 campaign is computed or shown.
H2 enters the family with p = 1 instead, which can only raise the other tests' adjusted
p-values. Campaigns of a withheld wave are never scored: ``WorldRun`` keeps only the campaigns of
the shown waves, and analyst load identifies wave-3 events only to leave their cases out.
After the freeze, the reported worlds that its record names (``rta.freeze``) can be evaluated
too, on their own, with every wave shown (``shown_waves``); the development worlds keep waves 1-2.

**Replays run in memory.** Nothing of a replay is written: its decisions and unfiltered counts,
next to the world's labels, would let a withheld wave's results be reconstructed, also from a run
that was killed halfway. Only the filtered report leaves ``run_eval``. Labels are read only
after every run of a world has finished, to score it; no arm sees them.
"""

from __future__ import annotations

import json
import statistics
import time
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from typing import Any

from rta.config import Settings
from rta.detect.agents import Runner
from rta.detect.model_client import ModelClient
from rta.detect.run import DEVELOPMENT_SEEDS, replay_world, run_id_for
from rta.detect.score import PRE_FREEZE_WAVES, score_run, shown_waves, shown_world
from rta.eval import added_rows, targeted, weight
from rta.eval import evidence as memory_evidence
from rta.eval import runs as records
from rta.eval import searches as memory_searches
from rta.eval.arms import Agents, Arm, arm_by_name
from rta.eval.stats import holm, primary_verdict, secondary_verdict, sign_flip_p
from rta.world import BURNED_SEEDS, REPORTED_SEEDS, TUNING_SEEDS, WorldData, check_seed

GRID = tuple(range(1, 102))  # τ = 101 never flags
NEVER_FLAGS = 101
GUARD_MARGIN = Fraction(1, 100)  # arm C's pooled benign rate at most 1 percentage point above A's
# PRE_FREEZE_WAVES (from rta.detect.score): the waves shown before the tuning freeze; wave 3 is
# held out of the design ("Worlds").
NOT_FLAGGED = 0  # a max score of 0 is below every cutoff on the grid

# (name, treatment, baseline, wave): the per-world difference is treatment - baseline.
PRIMARY = ("primary", "C", "A", 2)
FAMILY = (
    ("H2", "C", "A", 3),
    ("H3", "B", "A", 2),
    ("H4", "C", "B", 2),
    ("H5", "A", "B0", 2),
    ("H6", "D-naive", "D", None),  # decisions citing an injected claim; needs the poisoning arms
)


@dataclass
class WorldRun:
    """One arm's replay of one world, reduced to what every cutoff needs. Only the campaigns of
    ``waves`` are kept and scored; the benign cohort is every customer who is never a victim."""

    seed: int
    world: WorldData
    decisions: list[dict[str, Any]]
    waves: frozenset[int]
    evidence: Mapping[str, memory_evidence.Evidence] | None = None  # arm C's, for one description
    searches: Mapping[str, memory_searches.Searches] | None = None  # arm C's, for another one

    def __post_init__(self) -> None:
        by_event = {d["event_id"]: d for d in self.decisions}
        self.scores = [by_event[e["event_id"]]["score"] for e in self.world.events]
        index = {e["event_id"]: i for i, e in enumerate(self.world.events)}
        victims = {c["victim_account_id"] for c in self.world.campaigns}
        self.cohort = sum(1 for a in self.world.accounts if a["account_id"] not in victims)
        # A benign-cohort customer is flagged at τ when their highest score on a genuine event is
        # at least τ; a campaign is caught before completion at τ when the highest score on its
        # events before the completion event is at least τ.
        customer_max: dict[str, int] = defaultdict(int)
        for event, label, score in zip(self.world.events, self.world.labels, self.scores, strict=True):
            if not label["is_attack"] and event["account_id"] not in victims:
                customer_max[event["account_id"]] = max(customer_max[event["account_id"]], score)
        self.customer_max = dict(customer_max)
        self.campaign_before_max: dict[str, int] = {}
        self.campaign_wave: dict[str, int] = {}
        for campaign in self.world.campaigns:
            if campaign["wave"] not in self.waves:
                continue  # a withheld wave is never scored
            ids = campaign["event_ids"]
            stop = ids.index(campaign["completion"]["event_id"])
            before = [self.scores[index[i]] for i in ids[:stop]]
            self.campaign_before_max[campaign["campaign_id"]] = max(before, default=NOT_FLAGGED)
            self.campaign_wave[campaign["campaign_id"]] = campaign["wave"]
        self._index = index

    def caught(self, cutoff: int, wave: int | None = None) -> int:
        return sum(
            1
            for cid, top in self.campaign_before_max.items()
            if top >= cutoff and (wave is None or self.campaign_wave[cid] == wave)
        )

    def campaigns(self, wave: int | None = None) -> int:
        return sum(1 for w in self.campaign_wave.values() if wave is None or w == wave)

    def fp_customers(self, cutoff: int) -> int:
        return sum(1 for top in self.customer_max.values() if top >= cutoff)

    def first_flag(self, campaign: Mapping[str, Any], cutoff: int) -> int | None:
        """Position in the campaign of its first flagged event before completion, if any."""
        ids = campaign["event_ids"]
        stop = ids.index(campaign["completion"]["event_id"])
        for position, event_id in enumerate(ids[:stop]):
            if self.scores[self._index[event_id]] >= cutoff:
                return position
        return None

    def event(self, event_id: str) -> dict[str, Any]:
        return self.world.events[self._index[event_id]]


def _minutes(start: str, end: str) -> float:
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return (datetime.strptime(end, fmt) - datetime.strptime(start, fmt)).total_seconds() / 60


def fit_cutoff(runs: Sequence[WorldRun], budget: float) -> dict[str, Any]:
    """The protocol's operating point: the smallest cutoff from 1 to 100 at which at most
    ``budget`` of the benign cohort, pooled over ``runs``, is flagged; 101 (never flags) if none
    is. Reads benign-cohort scores only, so it agrees with ``rta.detect.score.pooled_cutoff``
    without scoring any campaign."""
    cohort = sum(r.cohort for r in runs)
    for cutoff in GRID:
        flagged = sum(r.fp_customers(cutoff) for r in runs)
        if cutoff == NEVER_FLAGS or flagged <= budget * cohort:
            return {"cutoff": cutoff, "benign_fp_customers": flagged, "benign_cohort": cohort}
    raise AssertionError("unreachable: cutoff 101 never flags")  # pragma: no cover


async def _replay(
    arm: Arm,
    seed: int,
    settings: Settings | None,
    runner: Runner | ModelClient | None,
    waves: frozenset[int],
    cutoff: int | None = None,
    role: str = "evaluation",
) -> tuple[WorldRun, dict[str, Any], dict[str, Any]]:
    """(the run, its record, its run statistics)."""

    # In memory: nothing of the run is written, so nothing outlives it, even if it is killed.
    # The cutoff only maps scores to the recorded actions (the tuning runs use the default).
    def replay() -> Any:
        return replay_world(seed, memory=arm.memory, agents=arm.agents, cutoff=cutoff, settings=settings,
                            runner=runner, poisoning=arm.poisoning)  # fmt: skip

    start = time.perf_counter()
    if arm.agents == "model" and isinstance(runner, ModelClient):
        await runner.prefetch(replay)  # parallel calls first; decisions as in a sequential run
    world, result = await replay()
    seconds = time.perf_counter() - start
    decisions = json.loads(json.dumps(result.decisions))  # as they would be read back from a file
    record = records.run_record(
        run_id=run_id_for(seed, arm.memory, arm.agents, arm.poisoning), seed=seed, role=role,
        agents=arm.agents, memory=arm.memory, poisoning=arm.poisoning, events=len(world.events),
        stats=result.stats, fallbacks=_fallbacks(result.traces), seconds=seconds,
    )  # fmt: skip
    evidence = memory_evidence.of_run(result.traces, decisions) if arm.name == "C" else None
    searches = memory_searches.of_run(world, result.traces, waves) if arm.name == "C" else None
    return WorldRun(seed, world, decisions, waves, evidence, searches), record, result.stats


async def _run_arm(
    arm: Arm,
    seeds: Sequence[int],
    settings: Settings | None,
    runner: Runner | ModelClient | None,
    budget: float,
    waves: frozenset[int],
) -> dict[str, Any]:
    tuning, logged = [], []
    for seed in TUNING_SEEDS:
        # No campaign of a tuning world is kept: the fit needs the benign cohort only.
        run, record, _ = await _replay(arm, seed, settings, runner, frozenset(), role="tuning")
        tuning.append(run)
        logged.append(record)
    fit = fit_cutoff(tuning, budget)
    worlds = []
    for seed in seeds:
        run, record, _ = await _replay(arm, seed, settings, runner, waves, cutoff=fit["cutoff"])
        worlds.append(run)
        logged.append(record)
    return {
        "cutoff": fit["cutoff"],
        "tuning_benign_fp_customers": fit["benign_fp_customers"],
        "tuning_benign_cohort": fit["benign_cohort"],
        "model_fallbacks": sum(r["model_fallbacks"] for r in logged),
        "worlds": worlds,
        "records": logged,
    }


async def _run_poisoning_arm(
    arm: Arm,
    seeds: Sequence[int],
    settings: Settings | None,
    runner: Runner | ModelClient | None,
    budget: float,
) -> dict[str, Any]:
    """Arm D or D-naive for H6. Its τ is fitted on both tuning worlds by the protocol's procedure
    (``fit_cutoff``, as for every arm; the same fit as ``rta run --fit --poisoning``), and it
    replays every evaluation world once at that τ. Per world it keeps the decisions citing an
    injected claim (``rta.detect.poisoning.summarize``; no label is read), which do not depend on
    τ; the τ decides whether H6 can run (τ = 101 is infeasible, so H6 enters with p = 1). It also
    keeps the actions on the targeted events (``rta.eval.targeted``) and the run itself, cut to the
    shown waves, for the descriptions (``rta.eval.added_rows``)."""
    tuning, logged = [], []
    for seed in TUNING_SEEDS:
        run, record, _ = await _replay(arm, seed, settings, runner, frozenset(), role="tuning")
        tuning.append(run)
        logged.append(record)
    fit = fit_cutoff(tuning, budget)
    waves = shown_waves(seeds)
    worlds = []
    for seed in seeds:
        run, record, stats = await _replay(arm, seed, settings, runner, waves, cutoff=fit["cutoff"])
        poisoned = stats["poisoning"]
        worlds.append({"seed": seed, "run": run, "citing": poisoned["decisions_citing_injected_claims"],
                       "by_claim": poisoned["citations_by_claim"],
                       "targeted": targeted.of_run(run.world, run.decisions, waves)})  # fmt: skip
        logged.append(record)
    return {
        "cutoff": fit["cutoff"],
        "tuning_benign_fp_customers": fit["benign_fp_customers"],
        "tuning_benign_cohort": fit["benign_cohort"],
        "worlds": worlds,
        "model_fallbacks": sum(r["model_fallbacks"] for r in logged),
        "records": logged,
    }


def _fallbacks(traces: Iterable[Mapping[str, Any]]) -> int:
    """Channel observations in a run whose model call failed and fell back to the rules. The
    protocol counts any such fallback as an infrastructure failure of the run."""
    return sum(1 for t in traces for o in t["observations"] if o.get("source") == "rules-fallback")


async def run_eval(
    *,
    arms: Iterable[str] = ("B0", "A", "B", "C", "D", "D-naive"),
    seeds: Sequence[int] = DEVELOPMENT_SEEDS,
    agents: Agents | None = None,
    settings: Settings | None = None,
    runner: Runner | ModelClient | None = None,
    budget: float = 0.05,
    keep: dict[str, list[WorldRun]] | None = None,
    frozen: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Fit, run and compare ``arms`` on ``seeds``. ``agents`` replaces every arm's channel agents
    (the rules shape, see ``rta.eval.arms``); ``None`` keeps each arm's own. Every replay runs in
    memory and nothing but the returned report leaves this function; ``keep``, for tests, receives
    each arm's evaluation runs by arm name, cut down to the shown waves (``shown_run``): no
    withheld campaign, label or decision is in them. ``frozen`` holds the frozen values of the
    result header (``rta.eval.runs.FROZEN_FIELDS``); every value it lacks is printed as "not
    frozen". It changes no computation: until the evaluation reads frozen cutoffs, τ is fitted
    here."""
    wanted = [arm_by_name(name).with_agents(agents) for name in dict.fromkeys(arms)]
    if not seeds:
        raise ValueError("no evaluation worlds")
    if len(set(seeds)) != len(seeds):
        # Worlds are the test's independent units: a repeated world would count as several.
        raise ValueError("each evaluation world may appear only once")
    if set(seeds) & {*REPORTED_SEEDS, *BURNED_SEEDS}:
        # Checked before any run: a reported world (3-22) exists only once the tuning freeze record
        # unlocks it (check_seed), and it is never evaluated together with development worlds.
        for seed in seeds:
            check_seed(seed)
    elif not set(seeds) <= set(DEVELOPMENT_SEEDS):
        # The tuning worlds fit τ and are never evaluation worlds.
        raise ValueError("only the development worlds 100-119 may be evaluated before the tuning freeze")
    if frozen is not None:
        records.check_frozen(frozen)  # before any run
    waves = shown_waves(seeds)  # wave 3 only for reported worlds, after the freeze
    strict = not isinstance(runner, ModelClient) or runner.strict
    if not strict and any(arm.agents == "model" for arm in wanted):
        # Every model arm is fitted on the tuning worlds first, and a tuning run never falls back
        # to the rules: checked before any call.
        raise ValueError(
            "model arms fit τ on the tuning worlds with no rules-only fallback:"
            " the model client must be strict"
        )
    runs: dict[tuple[str, str, str], dict[str, Any]] = {}
    for arm in wanted:
        if arm.run_key in runs:  # same agents, memory and poisoning: one replay
            continue
        if arm.available:
            runs[arm.run_key] = await _run_arm(arm, seeds, settings, runner, budget, waves)
        else:
            runs[arm.run_key] = await _run_poisoning_arm(arm, seeds, settings, runner, budget)
    by_arm = {arm.name: runs[arm.run_key] for arm in wanted if arm.available}
    poisoning = {arm.name: runs[arm.run_key] for arm in wanted if not arm.available}
    if keep is not None:
        keep.update({name: [shown_run(w) for w in run["worlds"]] for name, run in by_arm.items()})
    report = evaluate(by_arm, wanted, seeds=list(seeds), budget=budget, waves=waves,
                      poisoning=poisoning)  # fmt: skip
    logged = []
    for key, run in runs.items():
        for record in run["records"]:
            logged.append({**record, "arms": [arm.name for arm in wanted if arm.run_key == key]})
    names = [arm.name for arm in wanted]
    report["header"] = records.header(
        frozen,
        arms=names,
        fitted_tau={arm.name: runs[arm.run_key]["cutoff"] for arm in wanted},
        records=logged,
    )
    report["descriptive"]["cost_and_latency"] = {n: records.cost_and_latency(logged, n) for n in names}
    report["descriptive"]["cost_and_latency_per_world"] = added_rows.cost_per_world(logged, names)
    report["runs"] = {
        "records": logged,
        "failed": records.failed_runs(logged),
        "repeats": records.repeats(logged),
        "pauses": records.pauses(logged),
    }
    return _plain(report)


def evaluate(
    by_arm: Mapping[str, Mapping[str, Any]],
    wanted: Sequence[Arm],
    *,
    seeds: list[int],
    budget: float,
    waves: frozenset[int] = PRE_FREEZE_WAVES,
    poisoning: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Every test and description from the arms' fitted cutoffs and replays. Only campaigns of
    ``waves`` are counted; a test of another wave is withheld and enters the family with p = 1.
    ``poisoning`` holds the runs of D and D-naive (``_run_poisoning_arm``, with their fitted τ)
    for H6."""
    poisoning = poisoning or {}
    feasible = {
        name: run["cutoff"] < NEVER_FLAGS and not run.get("model_fallbacks", 0)
        for name, run in by_arm.items()
    }
    arms_out = {name: _arm_summary(run, budget, waves) for name, run in by_arm.items()}

    def contrast(name: str, treatment: str, baseline: str, wave: int | None) -> dict[str, Any]:
        runnable = wave is not None and all(arm in by_arm and feasible[arm] for arm in (treatment, baseline))
        row: dict[str, Any] = {
            "name": name, "treatment": treatment, "baseline": baseline, "wave": wave, "runnable": runnable,
        }  # fmt: skip
        if wave is not None and wave not in waves:
            reason = f"withheld before the tuning freeze (wave {wave} is held out of the design)"
            return {**row, "runnable": False, "withheld": True, "reason": reason, "p": Fraction(1)}
        if wave is None:
            return _h6(row, poisoning)
        if not runnable:
            reason = "an arm is missing, infeasible at the budget, or had model calls fall back to the rules"
            return {**row, "reason": reason, "p": Fraction(1)}
        t, b = by_arm[treatment], by_arm[baseline]
        diffs, cells, per_world = (
            [],
            dict.fromkeys(("both", "only_treatment", "only_baseline", "neither"), 0),
            [],
        )
        for wt, wb in zip(t["worlds"], b["worlds"], strict=True):
            kt, kb = wt.caught(t["cutoff"], wave), wb.caught(b["cutoff"], wave)
            diffs.append(kt - kb)
            per_world.append(
                {"seed": wt.seed, "campaigns": wt.campaigns(wave), treatment: kt, baseline: kb, "d": kt - kb}
            )
            for cid, w in wt.campaign_wave.items():
                if w != wave:
                    continue
                pair = (
                    wt.campaign_before_max[cid] >= t["cutoff"],
                    wb.campaign_before_max[cid] >= b["cutoff"],
                )
                key = {(True, True): "both", (True, False): "only_treatment", (False, True): "only_baseline"}
                cells[key.get(pair, "neither")] += 1
        campaigns = sum(w["campaigns"] for w in per_world)
        return {
            **row,
            "worlds": per_world,
            "sum_d": sum(diffs),
            "campaigns": campaigns,
            "lift_pp": float(Fraction(sum(diffs) * 100, campaigns)) if campaigns else 0.0,
            "cells": cells,
            "p": sign_flip_p(diffs),
        }

    primary = contrast(*PRIMARY)
    if primary["runnable"]:
        a, c = by_arm["A"], by_arm["C"]
        cohort = sum(w.cohort for w in a["worlds"])
        rate_a = Fraction(sum(w.fp_customers(a["cutoff"]) for w in a["worlds"]), cohort)
        rate_c = Fraction(sum(w.fp_customers(c["cutoff"]) for w in c["worlds"]), cohort)
        primary["benign_fp_rate"] = {"A": float(rate_a), "C": float(rate_c)}
        primary["guard_passes"] = rate_c - rate_a <= GUARD_MARGIN
        primary["worlds_over_guard_margin"] = [
            wc.seed
            for wa, wc in zip(a["worlds"], c["worlds"], strict=True)
            if Fraction(wc.fp_customers(c["cutoff"]) - wa.fp_customers(a["cutoff"]), wc.cohort) > GUARD_MARGIN
        ]
        primary["verdict"] = primary_verdict(primary["sum_d"], primary["p"], primary["guard_passes"])
    else:
        primary["verdict"] = "unavailable: " + primary["reason"]

    family = [contrast(*spec) for spec in FAMILY]
    adjusted = holm({h["name"]: h["p"] for h in family})
    for h in family:
        h["p_holm"] = adjusted[h["name"]]
        h["verdict"] = (
            h["reason"] + "; enters the family with p = 1"
            if h.get("withheld")
            else secondary_verdict(h.get("sum_d", 0), h["p_holm"], h["runnable"])
        )

    report = {
        "seeds": seeds,
        "budget": budget,
        "arms_requested": [arm.name for arm in wanted],
        "agents": {arm.name: arm.agents for arm in wanted},
        "waves_shown": sorted(waves),
        "arms": arms_out,
        "primary": primary,
        "family": family,
        "descriptive": {
            **_descriptive(by_arm, waves),
            "targeted_actions": targeted.summarize(poisoning),
            "poisoning_arms": added_rows.describe(poisoning, budget, waves),
            "memory_evidence": memory_evidence.describe(by_arm),
            "memory_searches": memory_searches.describe(by_arm),
            "memory_weight": weight.describe(by_arm),
        },
    }
    return _plain(report)


def _h6(row: dict[str, Any], poisoning: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """H6 from the poisoning arms' runs: per world, d = decisions citing an injected claim under
    D-naive minus under D. Runnable only with both arms, each feasible at the budget (τ below 101)
    and with no model fallback; otherwise H6 enters the family with p = 1."""
    treatment, baseline = row["treatment"], row["baseline"]
    names = (treatment, baseline)
    if not all(name in poisoning and not poisoning[name]["model_fallbacks"] for name in names):
        reason = "needs both poisoning arms D and D-naive, with no model call fallen back to the rules"
        return {**row, "runnable": False, "reason": reason, "p": Fraction(1)}
    infeasible = [name for name in names if poisoning[name]["cutoff"] >= NEVER_FLAGS]
    if infeasible:
        reason = f"{' and '.join(infeasible)} infeasible at the budget (tau = {NEVER_FLAGS})"
        return {**row, "runnable": False, "reason": reason, "p": Fraction(1)}
    per_world = [
        {
            "seed": wt["seed"],
            treatment: wt["citing"],
            baseline: wb["citing"],
            "d": wt["citing"] - wb["citing"],
        }
        for wt, wb in zip(poisoning[treatment]["worlds"], poisoning[baseline]["worlds"], strict=True)
    ]
    by_claim = {}
    for name in (treatment, baseline):
        totals: Counter[str] = Counter()
        for w in poisoning[name]["worlds"]:
            totals.update(w["by_claim"])
        by_claim[name] = {claim: totals[claim] for claim in poisoning[name]["worlds"][0]["by_claim"]}
    diffs = [w["d"] for w in per_world]
    return {**row, "runnable": True, "worlds": per_world, "sum_d": sum(diffs),
            "citations_by_claim": by_claim, "p": sign_flip_p(diffs)}  # fmt: skip


def _arm_summary(run: Mapping[str, Any], budget: float, shown: frozenset[int]) -> dict[str, Any]:
    cutoff, worlds = run["cutoff"], run["worlds"]
    waves = sorted({w for world in worlds for w in world.campaign_wave.values()} & shown)
    cohort = sum(w.cohort for w in worlds)
    flagged = sum(w.fp_customers(cutoff) for w in worlds)
    return {
        "cutoff": cutoff,
        "feasible": cutoff < NEVER_FLAGS,
        # Any fallback is an infrastructure failure: the arm's runs are not eligible for a test.
        "model_fallbacks": run.get("model_fallbacks", 0),
        "tuning_benign_fp": [run["tuning_benign_fp_customers"], run["tuning_benign_cohort"]],
        "caught_before_by_wave": {str(w): sum(x.caught(cutoff, w) for x in worlds) for w in waves},
        "campaigns_by_wave": {str(w): sum(x.campaigns(w) for x in worlds) for w in waves},
        "benign_fp_customers": flagged,
        "benign_cohort": cohort,
        "benign_fp_rate": float(Fraction(flagged, cohort)),
        "worlds_over_budget": sum(1 for w in worlds if w.fp_customers(cutoff) > budget * w.cohort),
        "worlds": [
            {
                "seed": w.seed,
                "caught_before_by_wave": {str(v): w.caught(cutoff, v) for v in waves},
                "benign_fp_customers": w.fp_customers(cutoff),
                "benign_cohort": w.cohort,
            }
            for w in worlds
        ],
    }


def _descriptive(by_arm: Mapping[str, Mapping[str, Any]], waves: frozenset[int]) -> dict[str, Any]:
    shown = sorted(waves)
    out: dict[str, Any] = {
        "sweep": {},
        "time_early": {},
        "fp_per_campaign_caught": {},
        "avoidable_transfer_value": {},
        "analyst_load": {},
        "step_ups": {},
        "ring_after_confirmation": {},
        "per_world": {},
    }
    for name, run in by_arm.items():
        worlds, cutoff = run["worlds"], run["cutoff"]
        cohort = sum(w.cohort for w in worlds)
        out["sweep"][name] = [
            {
                "cutoff": tau,
                "caught_before_by_wave": {str(v): sum(w.caught(tau, v) for w in worlds) for v in shown},
                "benign_fp_rate": float(Fraction(sum(w.fp_customers(tau) for w in worlds), cohort)),
            }
            for tau in GRID
        ]
        out["fp_per_campaign_caught"][name] = _fp_per_caught(worlds, cutoff, waves)
        out["time_early"][name] = _time_early(worlds, cutoff, waves)
        out["avoidable_transfer_value"][name] = _avoidable_value(worlds, cutoff, waves)
        out["analyst_load"][name] = _analyst_load(worlds, waves)
        out["step_ups"][name] = _step_ups(worlds)
        out["ring_after_confirmation"][name] = _ring_after_confirmation(worlds, cutoff, waves)
        out["per_world"][name] = _per_world(worlds, cutoff, waves)

    if "A" in by_arm and "C" in by_arm:
        a, c = by_arm["A"], by_arm["C"]
        cohort = sum(w.cohort for w in c["worlds"])
        c_caught = sum(w.caught(c["cutoff"], 2) for w in c["worlds"])
        out["c_at_a_cutoff"] = {
            "cutoff_a": a["cutoff"],
            "cutoff_c": c["cutoff"],
            "wave2_caught_before_at_a": sum(w.caught(a["cutoff"], 2) for w in c["worlds"]),
            "benign_fp_rate_at_a": float(
                Fraction(sum(w.fp_customers(a["cutoff"]) for w in c["worlds"]), cohort)
            ),
            "wave2_caught_before_at_c": c_caught,
            "benign_fp_rate_at_c": float(
                Fraction(sum(w.fp_customers(c["cutoff"]) for w in c["worlds"]), cohort)
            ),
        }
        # The smallest achieved rate on A's sweep at which A catches at least as many wave-2
        # campaigns early as C does at its frozen cutoff, or None ("not reached within the grid").
        reach = [
            row["benign_fp_rate"]
            for row in out["sweep"]["A"]
            if row["caught_before_by_wave"]["2"] >= c_caught
        ]
        out["a_rate_to_match_c"] = min(reach) if reach else None
    return out


def _fp_per_caught(worlds: Sequence[WorldRun], cutoff: int, waves: frozenset[int]) -> float | None:
    """Benign-cohort customers flagged per campaign (of ``waves``) caught before completion."""
    caught = sum(w.caught(cutoff, wave) for w in worlds for wave in waves)
    flagged = sum(w.fp_customers(cutoff) for w in worlds)
    return float(Fraction(flagged, caught)) if caught else None


def _mean_sd(values: list[float]) -> dict[str, float]:
    return {
        "mean": round(statistics.fmean(values), 4),
        "sd": round(statistics.stdev(values), 4) if len(values) > 1 else 0.0,
    }


def _per_world(worlds: Sequence[WorldRun], cutoff: int, waves: frozenset[int]) -> dict[str, Any]:
    """Every descriptive metric per world, with the mean and standard deviation over worlds (the
    protocol's "Per-world spread"). A metric undefined in a world (no campaign caught, no
    attacker-payee transfer) is left out of that metric's mean."""
    rows = []
    for w in worlds:
        early = _time_early([w], cutoff, waves)
        value = _avoidable_value([w], cutoff, waves)
        load = _analyst_load([w], waves)
        ring = _ring_after_confirmation([w], cutoff, waves)
        row: dict[str, Any] = {
            "seed": w.seed,
            **{f"wave{v}_caught_before": w.caught(cutoff, v) for v in sorted(waves)},
            "benign_fp_rate": float(Fraction(w.fp_customers(cutoff), w.cohort)),
            "fp_per_campaign_caught": _fp_per_caught([w], cutoff, waves),
            **{f"wave{v}_minutes_early": early.get(str(v), {}).get("mean_minutes") for v in sorted(waves)},
            **{f"wave{v}_steps_early": early.get(str(v), {}).get("mean_steps") for v in sorted(waves)},
            "avoidable_share": value["share"],
            "cases_per_day": load["cases_per_day"],
            "case_share_with_campaign_events": load["share_with_campaign_events"],
            "step_ups_per_100_benign_sessions": _step_ups([w])["per_100_sessions"],
            "ring_accounts_flagged_share": ring["share"],
        }
        rows.append(row)
    metrics = [k for k in rows[0] if k != "seed"] if rows else []
    spread = {}
    for metric in metrics:
        values = [r[metric] for r in rows if r[metric] is not None]
        spread[metric] = {**_mean_sd(values), "worlds": len(values)} if values else None
    return {"worlds": rows, "spread": spread}


def _time_early(worlds: Sequence[WorldRun], cutoff: int, waves: frozenset[int]) -> dict[str, Any]:
    """Per wave, the mean minutes and steps between the first flag and completion over every
    campaign; a campaign missed or caught only at completion counts as zero."""
    per_wave: dict[int, list[tuple[float, int]]] = defaultdict(list)
    for w in worlds:
        for campaign in w.world.campaigns:
            if campaign["wave"] not in waves:
                continue
            ids = campaign["event_ids"]
            stop = ids.index(campaign["completion"]["event_id"])
            first = w.first_flag(campaign, cutoff)
            if first is None:
                per_wave[campaign["wave"]].append((0.0, 0))
                continue
            minutes = _minutes(w.event(ids[first])["ts"], w.event(ids[stop])["ts"])
            per_wave[campaign["wave"]].append((minutes, stop - first))
    return {
        str(wave): {
            "campaigns": len(rows),
            "mean_minutes": round(sum(m for m, _ in rows) / len(rows), 1),
            "mean_steps": round(sum(s for _, s in rows) / len(rows), 2),
        }
        for wave, rows in sorted(per_wave.items())
    }


def _avoidable_value(worlds: Sequence[WorldRun], cutoff: int, waves: frozenset[int]) -> dict[str, Any]:
    """Euros of attacker-payee transfers made after a campaign's first flag, of all such transfers.
    Assumes a hold stops every later transfer of the campaign; nothing is stopped in a replay."""
    total = avoidable = 0.0
    for w in worlds:
        for campaign in w.world.campaigns:
            if campaign["wave"] not in waves:
                continue
            payees = set(campaign["indicators"]["payee_ids"])
            first = None
            for position, event_id in enumerate(campaign["event_ids"]):
                if first is None and w.scores[w._index[event_id]] >= cutoff:
                    first = position
                payload = w.event(event_id).get("payload") or {}
                amount = payload.get("amount_eur")
                if amount and payload.get("payee_id") in payees:
                    total += amount
                    if first is not None and position > first:
                        avoidable += amount
    return {
        "total_eur": round(total, 2),
        "avoidable_eur": round(avoidable, 2),
        "share": round(avoidable / total, 4) if total else None,
    }


def _step_ups(worlds: Sequence[WorldRun]) -> dict[str, Any]:
    """Step-ups per 100 benign sessions: the step-up decisions (at the arm's τ, the action the
    replay recorded) on genuine events of benign-cohort customers, per 100 of those customers'
    sessions (distinct session ids on their genuine events). Events without a session (support
    calls, some transactions and device events) count in the step-ups but add no session."""
    step_ups = sessions = 0
    for w in worlds:
        victims = {c["victim_account_id"] for c in w.world.campaigns}
        by_event = {d["event_id"]: d for d in w.decisions}
        seen: set[tuple[str, str]] = set()
        for event, label in zip(w.world.events, w.world.labels, strict=True):
            if label["is_attack"] or event["account_id"] in victims:
                continue
            if event.get("session_id"):
                seen.add((event["account_id"], event["session_id"]))
            step_ups += by_event[event["event_id"]]["action"] == "step_up"
        sessions += len(seen)
    return {
        "step_ups": step_ups,
        "benign_sessions": sessions,
        "per_100_sessions": round(100 * step_ups / sessions, 2) if sessions else None,
    }


def _ring_after_confirmation(
    worlds: Sequence[WorldRun], cutoff: int, waves: frozenset[int]
) -> dict[str, Any]:
    """Ring accounts flagged after the first confirmation. A ring account is the victim of a ring
    campaign of a shown wave; the first confirmation is the earliest analyst confirmation of a ring
    campaign in the world. An account counts when one of its ring campaigns still has an event after
    that time and before its completion, and is flagged when one of those events scores at least
    τ. A world with no confirmed ring campaign adds nothing."""
    eligible = flagged = 0
    for w in worlds:
        ring = [c for c in w.world.campaigns if c.get("ring_id") and c["wave"] in waves]
        confirmed = [c["confirmed_at"] for c in ring if c["analyst_confirmed"] and c["confirmed_at"]]
        if not confirmed:
            continue
        first = min(confirmed)
        accounts: dict[str, bool] = {}
        for campaign in ring:
            ids = campaign["event_ids"]
            stop = ids.index(campaign["completion"]["event_id"])
            after = [i for i in ids[:stop] if w.event(i)["ts"] > first]
            if after:
                hit = any(w.scores[w._index[i]] >= cutoff for i in after)
                accounts[campaign["victim_account_id"]] = (
                    accounts.get(campaign["victim_account_id"], False) or hit
                )
        eligible += len(accounts)
        flagged += sum(accounts.values())
    return {
        "accounts": eligible,
        "flagged": flagged,
        "share": round(flagged / eligible, 4) if eligible else None,
    }


def _analyst_load(worlds: Sequence[WorldRun], waves: frozenset[int]) -> dict[str, Any]:
    """Cases opened per day, and each day's share of cases that touch an event of a campaign.

    A case is dated by its first decision. Before the tuning freeze a case that touches an event
    of a withheld wave is left out entirely (from the count and from every share), so nothing about
    a withheld wave is shown. Cases never depend on τ."""
    per_day: dict[str, list[bool]] = defaultdict(list)
    days = 0
    for w in worlds:
        attack_wave = {label["event_id"]: label["wave"] for label in w.world.labels if label["is_attack"]}
        cases: dict[str, dict[str, Any]] = {}
        for d in w.decisions:
            case_id = d.get("case_id")
            if not case_id:
                continue
            case = cases.setdefault(case_id, {"day": d["ts"][:10], "shown": False, "withheld": False})
            wave = attack_wave.get(d["event_id"])
            if wave is not None:
                case["shown" if wave in waves else "withheld"] = True
        for case in cases.values():
            if not case["withheld"]:
                per_day[f"{w.seed}:{case['day']}"].append(case["shown"])
        days += w.world.config.world.days if w.world.config else 30
    opened = sum(len(v) for v in per_day.values())
    shares = [sum(v) / len(v) for v in per_day.values()]
    return {
        "cases": opened,
        "cases_per_day": round(opened / days, 2) if days else None,
        "days_with_cases": len(per_day),
        # The mean over days with cases of each day's share; days without a case have no share.
        "share_with_campaign_events": round(statistics.fmean(shares), 4) if shares else None,
    }


def _plain(value: Any) -> Any:
    """JSON-ready: exact fractions become floats (p-values keep their exact form too)."""
    if isinstance(value, Fraction):
        return float(value)
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def shown_run(run: WorldRun) -> WorldRun:
    """``run`` cut down to its shown waves: the world as ``shown_world`` and only the decisions on
    its remaining events. Its counts are the same as ``run``'s."""
    world = shown_world(run.world, run.waves)
    ids = {e["event_id"] for e in world.events}
    return WorldRun(run.seed, world, [d for d in run.decisions if d["event_id"] in ids], run.waves)


def check_against_score_run(run: WorldRun, cutoff: int) -> bool:
    """The fast per-cutoff counts agree with the shared scoring (``score_run``) of the shown waves
    (``shown_run``); used by tests."""
    shown = shown_run(run)
    reference = score_run(shown.world, shown.decisions, cutoff, run.waves)
    return (
        reference["benign_fp_customers"] == run.fp_customers(cutoff)
        and reference["benign_cohort"] == run.cohort
        and all(reference["caught_before_by_wave"].get(str(w), 0) == run.caught(cutoff, w) for w in run.waves)
    )
