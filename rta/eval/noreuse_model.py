"""The count of the model runs on worlds without reused identifiers (``rta noreusemodel score``), by the
rule in docs/no-reuse-model.md: the campaigns each arm caught, what memory evidence was in force at each
catch, the genuine customers each flagged, the uncertainty from resampling whole worlds, and the page's
result written from these numbers.

It reads saved runs only and calls nothing. It counts nothing until all 40 runs are complete, and it
refuses a run whose record does not hold: another world, cutoff, model configuration or file than the rule
names, a fallback, or answers shared with another run. The rules agents' side is not counted again; it is
read from docs/results/no-reuse.json, campaign by campaign.
"""

from __future__ import annotations

import json
import random
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from rta.detect import noreuse
from rta.detect import noreuse_model as runs
from rta.detect.model_pin import load as load_pin
from rta.detect.pilot import GUARD_MARGIN
from rta.detect.recall_report import CLASSES, classify, evidence_at
from rta.detect.score import PRE_FREEZE_WAVES
from rta.eval.harness import WorldRun
from rta.eval.v2_calibration import model_problems
from rta.freeze import TUNING_FP_BUDGET

SCHEMA = "rta-noreuse-model-v1"
DOCS = Path(__file__).resolve().parents[2] / "docs"
RULES = DOCS / "results" / "no-reuse.json"
RESULT = Path("results") / "no-reuse-model.json"  # under the docs folder
PAGE = Path("no-reuse-model.md")
SHAPES = {"off": "A", "memory": "C"}  # the report's names, and the runs' arms
SIDES = ("off", "memory", "rules_off", "rules_memory")
SWEEP = (72, 80, 85, 88, 89, 90, 95)  # the study's own list of cutoffs, without its two ends
RESAMPLES, RESAMPLING_SEED = 10_000, 20261223
START, END = "<!-- result: written by `rta noreusemodel score` -->", "<!-- end of the result -->"
NOT_RUN = "**It has not run yet.** No model has been called for this page, and it has no result."


class ScoreRefused(ValueError):
    """The runs are not complete, or one of them does not hold."""


# ----- reading the runs ---------------------------------------------------------------------------


def load(out: Path, world: noreuse.World, arm: str, pin: Mapping[str, Any]) -> tuple[Any, ...]:
    """A saved run's decisions, traces and summary, after its record was checked."""
    run_id = runs.run_id_for(world.seed, arm)
    directory = out / run_id
    if not (directory / runs.SUMMARY).is_file():
        raise ScoreRefused(f"{run_id}: not complete")
    summary = json.loads((directory / runs.SUMMARY).read_text("utf-8"))
    expected = {
        **runs.identity(world, arm),
        "decisions_sha256": runs.digest(directory / "decisions.jsonl"),
        "trace_sha256": runs.digest(directory / "trace.jsonl"),
    }
    wrong = sorted(key for key, value in expected.items() if summary.get(key) != value)
    if wrong:
        raise ScoreRefused(f"{run_id}: not the run of the rule ({', '.join(wrong)})")
    problems = model_problems(summary.get("model"), pin)
    if summary["model"].get("cache") != "run":
        problems.append("its answers were not kept for this run alone")
    if problems:
        raise ScoreRefused(f"{run_id}: {'; '.join(problems)}")
    decisions, traces = (_jsonl(directory / name) for name in ("decisions.jsonl", "trace.jsonl"))
    if [d["event_id"] for d in decisions] != [e["event_id"] for e in world.events]:
        raise ScoreRefused(f"{run_id}: its decisions are not one per event of the world, in order")
    return decisions, traces, summary


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]


# ----- counting -----------------------------------------------------------------------------------


def world_row(world: noreuse.World, saved: Mapping[str, tuple[Any, ...]], rules: Mapping[str, Any]) -> dict:
    """One world: every campaign of waves 1 and 2 with who caught it, and the genuine customers flagged.
    A catch without memory is true or false; one with memory names the evidence at its first flag."""
    found: dict[str, dict[str, str | None]] = {}
    scored: dict[str, WorldRun] = {}
    for side, arm in SHAPES.items():
        decisions, traces, _ = saved[side]
        run = scored[side] = WorldRun(world.seed, world.truth, decisions, PRE_FREEZE_WAVES)
        at = evidence_at(traces, decisions)
        found[side] = {}
        for campaign in world.truth.campaigns:
            position = run.first_flag(campaign, runs.CUTOFFS[arm])
            found[side][campaign["campaign_id"]] = (
                None if position is None else classify(at[campaign["event_ids"][position]])
            )
    theirs = {c["campaign_id"]: c for c in rules["campaigns"]}
    if rules["seed"] != world.seed or set(theirs) != set(found["off"]):
        raise ScoreRefused(f"world {world.seed}: not the campaigns of docs/results/no-reuse.json")
    campaigns = []
    for campaign in world.truth.campaigns:
        cid = campaign["campaign_id"]
        campaigns.append({
            "campaign_id": cid, "wave": campaign["wave"], "playbook": campaign["playbook"],
            "off": found["off"][cid] is not None, "memory": found["memory"][cid],
            "rules_off": theirs[cid][noreuse.OFF] is not None, "rules_memory": theirs[cid][noreuse.FAKE],
        })  # fmt: skip
    return {
        "seed": world.seed,
        "campaigns": campaigns,
        "genuine_customers": scored["off"].cohort,
        "genuine_flagged": {
            **{side: scored[side].fp_customers(runs.CUTOFFS[arm]) for side, arm in SHAPES.items()},
            "rules_off": rules["genuine_flagged"][noreuse.OFF],
            "rules_memory": rules["genuine_flagged"][noreuse.FAKE],
        },
        "at_cutoff": {
            str(cutoff): {
                side: {"caught": scored[side].caught(cutoff, 2), "flagged": scored[side].fp_customers(cutoff)}
                for side in SHAPES
            }
            for cutoff in SWEEP
        },
    }


def _caught(campaign: Mapping[str, Any], side: str) -> bool:
    return bool(campaign[side])  # an evidence class is never empty; "none" is a catch without evidence


def _lead(campaigns: Iterable[Mapping[str, Any]], off: str = "off", memory: str = "memory") -> dict[str, Any]:
    """The campaigns caught only with memory, by the evidence in force, and those caught only without."""
    campaigns = list(campaigns)
    extra = Counter(c[memory] for c in campaigns if _caught(c, memory) and not _caught(c, off))
    return {
        "only_with_memory": {name: extra[name] for name in CLASSES},
        "only_without_memory": sum(_caught(c, off) and not _caught(c, memory) for c in campaigns),
    }


def per_world(row: Mapping[str, Any]) -> dict[str, int]:
    """The numbers of one world that the resampling adds up: returning campaigns and genuine customers."""
    returning = [c for c in row["campaigns"] if c["wave"] == 2]
    split = _lead(returning)
    flagged = row["genuine_flagged"]
    off, memory = (sum(_caught(c, side) for c in returning) for side in SHAPES)
    return {
        "off": off,
        "memory": memory,
        "lead": memory - off,
        "lead_with_evidence": memory - off - split["only_with_memory"]["none"],
        "flagged_off": flagged["off"],
        "flagged_memory": flagged["memory"],
        "more_flagged": flagged["memory"] - flagged["off"],
    }


def intervals(rows: Sequence[Mapping[str, Any]]) -> dict[str, list[int]]:
    """For each number of :func:`per_world`, the 250th lowest and the 250th highest total of 10,000
    draws of as many whole worlds, with replacement. Both runs of a world are always drawn together."""
    worlds = [tuple(per_world(row).values()) for row in rows]
    draw = random.Random(RESAMPLING_SEED)  # noqa: S311 - a repeatable draw, not a secret
    totals = [
        tuple(map(sum, zip(*draw.choices(worlds, k=len(worlds)), strict=True))) for _ in range(RESAMPLES)
    ]
    edge = RESAMPLES * 25 // 1000
    found = {}
    for name, values in zip(per_world(rows[0]), zip(*totals, strict=True), strict=True):
        ordered = sorted(values)
        found[name] = [ordered[edge - 1], ordered[-edge]]
    return found


def total(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Every number of the report, from the worlds' rows."""
    every = [c for row in rows for c in row["campaigns"]]
    returning = [c for c in every if c["wave"] == 2]
    both = [c for c in returning if c["rules_memory"] and not c["rules_off"]]
    spread = intervals(rows)
    added = {name: sum(per_world(row)[name] for row in rows) for name in spread}
    customers = sum(row["genuine_customers"] for row in rows)
    flagged = {side: sum(row["genuine_flagged"][side] for row in rows) for side in SIDES}
    rules = _lead(returning, "rules_off", "rules_memory")
    return {
        "worlds": len(rows),
        "waves": {
            str(wave): {"campaigns": len(same)}
            | {side: sum(_caught(c, side) for c in same) for side in SIDES}
            for wave in sorted(PRE_FREEZE_WAVES)
            if (same := [c for c in every if c["wave"] == wave])
        },
        "genuine_customers": customers,
        "genuine_flagged": flagged,
        "interval_95": spread,
        "lead": added["lead"],
        "lead_with_evidence": added["lead_with_evidence"],
        "model_agents": _lead(returning),
        "rules_agents": rules,
        "rules_lead": sum(rules["only_with_memory"].values()) - rules["only_without_memory"],
        "of_the_rules_extra": {
            "campaigns": len(both),
            "caught_with_memory": sum(_caught(c, "memory") for c in both),
            "only_with_memory": sum(_caught(c, "memory") and not _caught(c, "off") for c in both),
        },
        "by_playbook": {
            playbook: {"campaigns": len(same)} | {side: sum(_caught(c, side) for c in same) for side in SIDES}
            for playbook in sorted({c["playbook"] for c in returning})
            if (same := [c for c in returning if c["playbook"] == playbook])
        },
        "by_cutoff": {
            str(cutoff): {
                side: {
                    key: sum(row["at_cutoff"][str(cutoff)][side][key] for row in rows)
                    for key in ("caught", "flagged")
                }
                for side in SHAPES
            }
            for cutoff in SWEEP
        },
        "answer": answer(spread),
        "against_memory": {
            "smaller_lead_than_with_rules_agents": added["lead"]
            < sum(rules["only_with_memory"].values()) - rules["only_without_memory"],
            "over_the_5_percent_limit": flagged["memory"] > TUNING_FP_BUDGET * customers,
            "over_1_point_more_false_alarms": added["more_flagged"] > GUARD_MARGIN * customers,
        },
    }


def answer(spread: Mapping[str, Sequence[int]]) -> str:
    """The rule's answer. Both the lead and the lead without the catches that had no memory evidence must
    be above zero over the whole interval."""
    if min(spread["lead"][0], spread["lead_with_evidence"][0]) > 0:
        return "holds"
    return "reversed" if spread["lead"][1] < 0 else "not shown"


def how_they_ran(summaries: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The calls behind the numbers, all starts of every run."""
    logs = [s["all_starts"] for s in summaries]
    known = [log for log in logs if log is not None]
    failed: Counter[str] = Counter()
    for log in known:
        failed.update(log["without_a_valid_answer"])
    return {
        "runs": len(summaries),
        "runs_with_a_call_log": len(known),
        **{key: sum(log[key] for log in known)
           for key in ("calls", "answered", "answered_more_than_once", "cut_off", "pauses")},
        "runs_started_again": sum(log["starts"] > 1 for log in known),
        "without_a_valid_answer": dict(sorted(failed.items())),
        "model": summaries[0]["model"]["pin"]["model"],
        "cli_version": summaries[0]["model"]["pin"]["cli_version"],
        "code": sorted({str(s["code"]) for s in summaries}),
        "first": min((log["first"] for log in known), default=None),
        "last": max((log["last"] for log in known), default=None),
    }  # fmt: skip


def score(out: Path, rules_file: Path = RULES) -> dict[str, Any]:
    """The report. Refused, before anything is counted, unless every one of the 40 runs is complete."""
    missing = [
        run_id for run_id in (runs.run_id_for(*pair) for pair in runs.pairs())
        if not (out / run_id / runs.SUMMARY).is_file()
    ]  # fmt: skip
    if missing:
        raise ScoreRefused(
            f"{len(missing)} of {len(runs.pairs())} runs are not complete, the first is {missing[0]}"
        )
    pin = load_pin()
    rules = json.loads(rules_file.read_text("utf-8"))
    if (rules["variant"], rules["cutoff"]) != (noreuse.VARIANT.record(), noreuse.CUTOFF):
        raise ScoreRefused("docs/results/no-reuse.json counts another variant or cutoff")
    theirs = {row["seed"]: row for row in rules["worlds"]}
    rows, summaries = [], []
    for seed in runs.SEEDS:
        world = noreuse.read_world(seed)
        saved = {side: load(out, world, arm, pin) for side, arm in SHAPES.items()}
        rows.append(world_row(world, saved, theirs[seed]))
        summaries += [saved[side][2] for side in SHAPES]
    return {
        "schema": SCHEMA,
        "variant": noreuse.VARIANT.record(),
        "waves": sorted(PRE_FREEZE_WAVES),
        "cutoffs": {side: runs.CUTOFFS[arm] for side, arm in SHAPES.items()} | {"rules": noreuse.CUTOFF},
        "resampling": {"resamples": RESAMPLES, "seed": RESAMPLING_SEED},
        "runs": how_they_ran(summaries),
        "total": total(rows),
        "worlds": rows,
    }


# ----- the page -----------------------------------------------------------------------------------

PLAYBOOKS = {
    "A1": "credential stuffing", "A2": "phishing proxy", "A4": "SIM swap", "A5": "help-desk reset",
}  # fmt: skip
EVIDENCE = {
    "behaviour": "a recalled pattern",
    "corroboration": "another customer's case",
    "indicator": "an exact identifier",
    "none": "no memory evidence",
}


def _table(head: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join("| " + " | ".join(map(str, line)) + " |" for line in lines)


def _between(interval: Sequence[int]) -> str:
    return f"{interval[0]} to {interval[1]}"


def _said(t: Mapping[str, Any], customers: str) -> list[str]:
    """The answer in words, each sentence chosen by the numbers as the rule says."""
    two, spread, flagged = t["waves"]["2"], t["interval_95"], t["genuine_flagged"]
    of = two["campaigns"]
    lead = f"{abs(t['lead'])} {'fewer' if t['lead'] < 0 else 'more'}"
    said = {
        "holds": "**The lead holds with model agents.**",
        "not shown": "**These runs do not show that the lead holds with model agents.**",
        "reversed": "**With model agents memory did worse.**",
    }[t["answer"]]
    extra, lost = t["model_agents"]["only_with_memory"], t["model_agents"]["only_without_memory"]
    if not sum(extra.values()):
        luck = "No campaign was caught only with memory."
    elif extra["none"]:
        luck = (
            f"Of the {sum(extra.values())} campaigns caught only with memory, {extra['none']} had no memory"
            f" evidence in force. Without them the lead is {t['lead_with_evidence']} (95% interval"
            f" {_between(spread['lead_with_evidence'])})."
        )
    else:
        luck = "Every campaign caught only with memory had memory evidence in force."
    against = t["against_memory"]
    lines = [
        f"{said} With memory they caught {two['memory']} of {of} returning campaigns before the harm,"
        f" without it {two['off']}: {lead} (95% interval {_between(spread['lead'])}). They flagged"
        f" {flagged['memory']} and {flagged['off']} of {customers} genuine customers.",
        luck,
        f"The rules agents' lead was {t['rules_lead']}, with {flagged['rules_memory']} and"
        f" {flagged['rules_off']} genuine customers flagged. The model agents' lead is"
        + (" smaller." if against["smaller_lead_than_with_rules_agents"] else " not smaller."),
    ]
    if spread["lead"][0] <= 0:
        lines.append("The interval of the lead reaches zero or below.")
    elif spread["lead_with_evidence"][0] <= 0:
        lines.append("Without the catches that had no memory evidence, the interval of the lead reaches zero"
                     " or below.")  # fmt: skip
    if lost:
        lines.append(f"Campaigns caught only without memory: {lost}.")
    if against["over_the_5_percent_limit"]:
        lines.append("With memory they flagged more than the study's limit of 5% of the genuine customers.")
    if against["over_1_point_more_false_alarms"]:
        lines.append("Memory raised the share of flagged genuine customers by more than one point, which the"
                     " study counts as a price too high for a gain.")  # fmt: skip
    return lines


def result(report: Mapping[str, Any]) -> str:
    """The page's result, every number from the report."""
    t, ran = report["total"], report["runs"]
    one, two, flagged, spread = t["waves"]["1"], t["waves"]["2"], t["genuine_flagged"], t["interval_95"]
    customers = f"{t['genuine_customers']:,}"
    cut = report["cutoffs"]
    alarms = [f"Genuine customers flagged, of {customers}", "", *(flagged[side] for side in SIDES)]
    main = _table(
        ["", "Model, memory off", "Model, memory on", "Difference (95%)", "Rules, memory off",
         "Rules, memory on"],
        [
            [f"**Wave 2 caught**, of {two['campaigns']}", two["off"], two["memory"],
             f"{t['lead']:+d} ({_between(spread['lead'])})", two["rules_off"], two["rules_memory"]],
            [f"Wave 1 caught, of {one['campaigns']}", one["off"], one["memory"],
             f"{one['memory'] - one['off']:+d}", one["rules_off"], one["rules_memory"]],
            [alarms[0], flagged["off"], flagged["memory"],
             f"{flagged['memory'] - flagged['off']:+d} ({_between(spread['more_flagged'])})",
             flagged["rules_off"], flagged["rules_memory"]],
        ],
    )  # fmt: skip
    model, rules = t["model_agents"], t["rules_agents"]
    evidence = _table(
        ["Returning campaigns caught only with memory, by", "Model agents", "Rules agents"],
        [
            *([words, model["only_with_memory"][name], rules["only_with_memory"][name]]
              for name, words in EVIDENCE.items()),
            ["Caught only without memory", model["only_without_memory"], rules["only_without_memory"]],
            [f"Genuine customers flagged, memory off and on, of {customers}",
             f"{flagged['off']} and {flagged['memory']}",
             f"{flagged['rules_off']} and {flagged['rules_memory']}"],
        ],
    )  # fmt: skip
    playbooks = _table(
        ["Wave 2 by playbook", "Campaigns", "Model, memory off", "Model, memory on", "Rules, memory off",
         "Rules, memory on"],
        [[f"{name}, {PLAYBOOKS[name]}", row["campaigns"], *(row[side] for side in SIDES)]
         for name, row in t["by_playbook"].items()] + [alarms],
    )  # fmt: skip
    cutoffs = _table(
        ["Cutoff", f"Wave 2 caught, of {two['campaigns']}: off", "on",
         f"Genuine customers flagged, of {customers}: off", "on"],
        [[cutoff, *(row[side][key] for key in ("caught", "flagged") for side in SHAPES)]
         for cutoff, row in t["by_cutoff"].items()],
    )  # fmt: skip
    worlds = _table(
        ["World", f"Wave 2 caught, of {two['campaigns'] // t['worlds']}: off", "on",
         f"Genuine customers flagged, of {t['genuine_customers'] // t['worlds']}: off", "on"],
        [[row["seed"], n["off"], n["memory"], n["flagged_off"], n["flagged_memory"]]
         for row in report["worlds"] for n in [per_world(row)]],
    )  # fmt: skip
    same = t["of_the_rules_extra"]
    failed = sum(ran["without_a_valid_answer"].values())
    said = "\n".join(f"- {line}" for line in _said(t, customers))
    return f"""{said}

Development worlds, FakeMeko, waves 1 and 2. Cutoffs: {cut["off"]} without memory, {cut["memory"]} with it,
and {cut["rules"]} for the rules agents.

{main}

{evidence}

Of the {same["campaigns"]} campaigns that the rules agents caught only with memory, the model agents with
memory caught {same["caught_with_memory"]}, and {same["only_with_memory"]} of these not without it.

{playbooks}

Both arms at the same cutoff, from the same runs:

{cutoffs}

World by world:

{worlds}

How the {ran["runs"]} runs went, {ran["first"]} to {ran["last"]}:

- {ran["calls"]:,} calls of {ran["model"]} (Claude Code {ran["cli_version"]})
- calls without a valid answer: {failed}; cut off when a process ended: {ran["cut_off"]}
- pauses at a limit: {ran["pauses"]}; runs started more than once: {ran["runs_started_again"]}
- inputs answered more than once: {ran["answered_more_than_once"]}
- code: {", ".join(ran["code"])}

Every campaign is in [`docs/results/no-reuse-model.json`](results/no-reuse-model.json)."""


def with_result(page: str, text: str) -> str:
    """The page with ``text`` between its two marks."""
    if page.count(START) != 1 or page.count(END) != 1 or page.index(START) > page.index(END):
        raise ScoreRefused("the page does not have its two result marks")
    before, rest = page.split(START)
    return f"{before}{START}\n{text}\n{END}{rest.split(END)[1]}"


def publish(report: Mapping[str, Any], docs: Path) -> list[Path]:
    """Write the report and the page's result under ``docs``."""
    page, data = docs / PAGE, docs / RESULT
    text = with_result(page.read_text("utf-8"), result(report))
    data.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    page.write_text(text, encoding="utf-8", newline="\n")
    return [data, page]
