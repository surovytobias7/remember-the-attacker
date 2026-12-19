"""Post-hoc comparison on saved A and C decisions. No fitting, replay or external calls."""

import json
from collections import Counter
from pathlib import Path
from typing import Any

from rta.detect.hybrid import hybrid_action
from rta.detect.profiles import Profiles
from rta.detect.score import score_run
from rta.eval.frozen import run_frozen_eval
from rta.eval.harness import WorldRun
from rta.freeze import TUNING_FP_BUDGET


def _pattern(match: Any, evidence: list[str]) -> bool:
    return (
        isinstance(match, dict)
        and match.get("how") in ("indicator", "behaviour")
        and isinstance(match.get("pattern_id"), str)
        and bool(match["pattern_id"].strip())
        and isinstance(match.get("evidence_ids"), list)
        and bool(match["evidence_ids"])
        and all(isinstance(i, str) and i and i in evidence for i in match["evidence_ids"])
    )


def matched_updates(path: Path, run_id: str, decisions: list[dict[str, Any]]) -> dict[str, set[str]]:
    """Cross-check C's trace against the selected run. Standing decisions have no new trace."""
    expected = {}
    for d in decisions:
        if type(d.get("agent_called")) is not bool:
            raise ValueError(f"{run_id}: missing update marker")
        if d["agent_called"]:
            expected[d["event_id"]] = d
    matched = {}
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            row = json.loads(line)
            event = row["event_id"]
            d = expected.pop(event, None)
            if (
                d is None
                or row["run_id"] != run_id
                or any(row[k] != d[k] for k in ("case_id", "ts", "score", "action"))
            ):
                raise ValueError(f"{run_id}: mismatched or duplicate trace update {event}")
            patterns = row["guard"]["pattern_matches"]
            if not isinstance(patterns, list) or not all(_pattern(p, d["evidence_ids"]) for p in patterns):
                raise ValueError(f"{run_id}: malformed pattern matches at {event}")
            if patterns:
                matched[event] = {p["how"] for p in patterns}
    if expected:
        raise ValueError(f"{run_id}: missing trace updates")
    return matched


def _variants(a: WorldRun, c: WorldRun, matched: dict[str, set[str]], profiles: bool) -> dict[str, list]:
    baseline = {d["event_id"]: d["action"] for d in a.decisions}
    memory = {d["event_id"]: d["action"] for d in c.decisions}
    variants = {"A": a.decisions, "C": c.decisions, "hybrid": []}
    gate = Profiles(a.world.accounts) if profiles else None
    if profiles:
        variants.update(profiled=[], indicator_only=[], profiled_indicator=[])
    for event in a.world.events:
        eid = event["event_id"]
        action = hybrid_action(baseline[eid], memory[eid], matched_pattern=eid in matched)
        decision = {"event_id": eid, "account_id": event["account_id"], "action": action}
        variants["hybrid"].append(decision)
        if gate is not None:
            original = {**decision, "action": baseline[eid]}
            profiled = decision if gate.observe(event) else original
            variants["profiled"].append(profiled)
            exact = "indicator" in matched.get(eid, set())
            variants["indicator_only"].append(decision if exact else original)
            variants["profiled_indicator"].append(profiled if exact else original)
    return variants


def compare(runs: Path, *, profiles: bool = False) -> dict[str, Any]:
    kept: dict[str, list[WorldRun]] = {}
    frozen = run_frozen_eval(runs, arms=("A", "C"), keep=kept)
    sources = {u["seed"]: u for u in frozen["runs_used"] if "C" in u["arms"]}
    totals: dict[str, Counter] = {}
    campaigns = Counter()
    cohort = 0
    for a, c in zip(kept["A"], kept["C"], strict=True):
        if a.seed != c.seed:
            raise ValueError("unpaired A and C worlds")
        source = sources[c.seed]
        matched = matched_updates(runs / source["run"] / "trace.jsonl", source["run_id"], c.decisions)
        variants = _variants(a, c, matched, profiles)
        for name, decisions in variants.items():
            result = score_run(a.world, decisions, waves=a.waves)
            totals.setdefault(name, Counter()).update(result["caught_before_by_wave"])
            totals[name]["false_positives"] += result["benign_fp_customers"]
            if name == "A":
                campaigns.update(result["campaigns_by_wave"])
                cohort += result["benign_cohort"]
    return {
        "study": "Exploratory v2 on previously inspected FakeMeko runs",
        "header": frozen["header"],
        "degraded_worlds": frozen["degraded_worlds"],
        "worlds": len(kept["A"]),
        "campaigns_by_wave": campaigns,
        "benign_customers": cohort,
        "results": {
            name: {
                "caught_before_by_wave": {wave: counts[wave] for wave in campaigns},
                "false_positive_customers": counts["false_positives"],
                "within_pooled_5_percent": counts["false_positives"] <= cohort * TUNING_FP_BUDGET,
            }
            for name, counts in totals.items()
        },
    }
