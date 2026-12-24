"""The count of the second detector's model runs (``rta secondmodel score``), by the rule in
docs/second-detector-model.md: the returning campaigns each row caught after the handover, what memory
evidence was in force at each catch, the genuine customers each flagged, the uncertainty from resampling
whole worlds, and the page's result written from these numbers.

It reads saved runs only and calls nothing. It counts nothing until all 20 runs are complete, and it refuses a
run whose record does not hold. The rules agents' side is not counted again; it is read from
docs/results/second-detector.json, campaign by campaign.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from rta.detect import second
from rta.detect import second_model as runs
from rta.detect.features import epoch
from rta.detect.model_pin import load as load_pin
from rta.detect.pilot import GUARD_MARGIN
from rta.detect.recall_report import CLASSES, classify, evidence_at
from rta.detect.second import (
    IDENTIFIERS,
    KINDS,
    NO_REUSE,
    NORMAL,
    ONE,
    PLAIN_LIST,
    REBUILD,
    ROWS,
    TODAY,
    WITHOUT,
)
from rta.eval.harness import WorldRun
from rta.eval.model_page import (
    PLAYBOOKS,
    ScoreRefused,
    between,
    between_marks,
    how_they_ran,
    jsonl,
    resample,
    table,
)
from rta.eval.v2_calibration import model_problems
from rta.freeze import TUNING_FP_BUDGET
from rta.world import WorldData

SCHEMA = "rta-second-model-v1"
DOCS = Path(__file__).resolve().parents[2] / "docs"
RULES = DOCS / "results" / "second-detector.json"
RESULT = Path("results") / "second-detector-model.json"  # under the docs folder
PAGE = Path("second-detector-model.md")
SWEEP = (72, 80, 85, 88, 89, 90, 95)
RESAMPLES, RESAMPLING_SEED = 10_000, 20261224
START, END = "<!-- result: written by `rta secondmodel score` -->", "<!-- end of the result -->"
NOT_RUN = "**It has not run yet.** No model has been called for this page, and it has no result."
OTHERS = (TODAY, WITHOUT)  # what the rebuild is compared with


# ----- reading the runs ---------------------------------------------------------------------------


def load(
    out: Path, seed: int, worlds: Mapping[str, second.World], pin: Mapping[str, Any]
) -> tuple[dict[tuple[str, str], tuple[Any, Any]], dict[str, Any]]:
    """A saved run's decisions and traces by kind and row, and its summary, after its record was checked."""
    run_id = runs.run_id_for(seed)
    directory = out / run_id
    summary = json.loads((directory / runs.SUMMARY).read_text("utf-8"))
    expected = {**runs.identity(worlds, seed), "sha256": runs.digests(directory)}
    wrong = sorted(key for key, value in expected.items() if summary.get(key) != value)
    if wrong:
        raise ScoreRefused(f"{run_id}: not the run of the rule ({', '.join(wrong)})")
    problems = model_problems(summary.get("model"), pin)
    if summary["model"].get("cache") != "run":
        problems.append("its answers were not kept for this run alone")
    if problems:
        raise ScoreRefused(f"{run_id}: {'; '.join(problems)}")
    saved = {}
    for kind, world in worlds.items():
        later = [e["event_id"] for e in second.after(world, world.events)]
        for row in ROWS:
            decisions, traces = map(jsonl, runs.files(directory, kind, row).values())
            events = [e["event_id"] for e in world.events] if row == ONE else later
            if [d["event_id"] for d in decisions] != events:
                raise ScoreRefused(f"{run_id}: {kind} {row}: not one decision per event of the row, in order")
            saved[kind, row] = decisions, traces
    return saved, summary


# ----- counting -----------------------------------------------------------------------------------


def world_row(
    world: second.World, saved: Mapping[str, tuple[Any, Any]], rules: Mapping[str, Any]
) -> dict[str, Any]:
    """One world of one kind, on the events after the handover: for every returning campaign the evidence at
    each row's first flag, or None where it was not caught, and the genuine customers each row flagged."""
    truth, start = world.truth, second.handover(world)
    kept = [(e, label) for e, label in zip(truth.events, truth.labels, strict=True) if epoch(e["ts"]) > start]
    later = WorldData(
        truth.seed, truth.accounts, [e for e, _ in kept], [label for _, label in kept], truth.campaigns,
        truth.manifest, truth.config,
    )  # fmt: skip
    # The victims of wave 1 are in the campaigns, so they are not counted as genuine customers.
    scored = {row: WorldRun(world.seed, later, saved[row][0], second.RETURNING) for row in ROWS}
    evidence = {row: evidence_at(saved[row][1], saved[row][0]) for row in ROWS}
    theirs = {c["campaign_id"]: c for c in rules["campaigns"]}
    returning = [c for c in truth.campaigns if c["wave"] in second.RETURNING]
    if rules["seed"] != world.seed or list(theirs) != [c["campaign_id"] for c in returning]:
        raise ScoreRefused(f"world {world.seed}: not the campaigns of docs/results/second-detector.json")
    campaigns = []
    for campaign in returning:
        found: dict[str, str | None] = {}
        for row in ROWS:
            at = scored[row].first_flag(campaign, runs.CUTOFFS[row])
            found[row] = None if at is None else classify(evidence[row][campaign["event_ids"][at]])
        cid = campaign["campaign_id"]
        campaigns.append({
            "campaign_id": cid, "playbook": campaign["playbook"], "model": found,
            "rules": {row: theirs[cid][row] for row in ROWS},
        })  # fmt: skip
    return {
        "seed": world.seed,
        "campaigns": campaigns,
        "genuine_customers": scored[ONE].cohort,
        "genuine_flagged": {
            "model": {row: scored[row].fp_customers(runs.CUTOFFS[row]) for row in ROWS},
            "rules": {row: rules["genuine_flagged"][row] for row in ROWS},
        },
        "at_cutoff": {
            str(cutoff): {
                row: {"caught": scored[row].caught(cutoff), "flagged": scored[row].fp_customers(cutoff)}
                for row in ROWS
            }
            for cutoff in SWEEP
        },
    }


def _caught(campaigns: Sequence[Mapping[str, Any]], row: str, agents: str = "model") -> int:
    return sum(c[agents][row] is not None for c in campaigns)


def per_world(row: Mapping[str, Any]) -> dict[str, int]:
    """The numbers of one world that the resampling adds up: the rebuild against each of the others."""
    flagged = row["genuine_flagged"]["model"]
    return {
        f"{what}_than_{other}": n
        for other in OTHERS
        for what, n in (
            ("more_caught", _caught(row["campaigns"], REBUILD) - _caught(row["campaigns"], other)),
            ("more_flagged", flagged[REBUILD] - flagged[other]),
        )
    }


def against(campaigns: Sequence[Mapping[str, Any]], other: str, agents: str) -> dict[str, Any]:
    """The campaigns that only the rebuild catches, by playbook, and those that only ``other`` does."""
    ours = [c["playbook"] for c in campaigns if c[agents][REBUILD] and not c[agents][other]]
    return {
        "only_with_it": len(ours),
        "only_with_it_by_playbook": dict(sorted(Counter(ours).items())),
        "only_without_it": sum(1 for c in campaigns if c[agents][other] and not c[agents][REBUILD]),
    }


def total(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Every number of the report for one kind of world, from its worlds' rows."""
    campaigns = [c for row in rows for c in row["campaigns"]]
    numbers = [per_world(row) for row in rows]
    spread = resample(numbers, RESAMPLES, RESAMPLING_SEED)
    found: dict[str, Any] = {
        "worlds": len(rows),
        "campaigns": len(campaigns),
        "genuine_customers": sum(row["genuine_customers"] for row in rows),
        "caught": {side: {row: _caught(campaigns, row, side) for row in ROWS} for side in ("model", "rules")},
        "evidence": {
            row: {kind: sum(c["model"][row] == kind for c in campaigns) for kind in CLASSES} for row in ROWS
        },
        "genuine_flagged": {
            side: {row: sum(world["genuine_flagged"][side][row] for world in rows) for row in ROWS}
            for side in ("model", "rules")
        },
        "rebuild_against": {
            other: {side: against(campaigns, other, side) for side in ("model", "rules")} for other in OTHERS
        },
        "difference": {name: sum(world[name] for world in numbers) for name in spread},
        "interval_95": spread,
        "by_playbook": {
            playbook: {"campaigns": len(same)} | {row: _caught(same, row) for row in ROWS}
            for playbook in sorted({c["playbook"] for c in campaigns})
            if (same := [c for c in campaigns if c["playbook"] == playbook])
        },
        "by_cutoff": {
            str(cutoff): {
                row: {
                    key: sum(world["at_cutoff"][str(cutoff)][row][key] for world in rows)
                    for key in ("caught", "flagged")
                }
                for row in ROWS
            }
            for cutoff in SWEEP
        },
        "answer": answer(spread),
    }
    return found | {"against_the_idea": points(found)}


def answer(spread: Mapping[str, Sequence[int]]) -> str:
    """The rule's answer for one kind of world: the rebuild against the same Meko without it, and against
    no Meko, over the whole interval."""
    both = [spread[f"more_caught_than_{other}"] for other in OTHERS]
    if min(low for low, _ in both) > 0:
        return "helps"
    return "worse" if min(high for _, high in both) < 0 else "not shown"


def points(t: Mapping[str, Any]) -> dict[str, bool]:
    """What the rule counts against the idea, in its order: whether each point holds."""
    caught, flagged, customers = t["caught"]["model"], t["genuine_flagged"]["model"], t["genuine_customers"]
    gain = t["rebuild_against"][TODAY]["model"]
    rules = t["caught"]["rules"]
    more = {other: caught[REBUILD] - caught[other] for other in OTHERS}
    return {
        "no_more_caught": min(more.values()) <= 0,
        "interval_reaches_zero": any(
            low <= 0 <= high
            for low, high in (t["interval_95"][f"more_caught_than_{other}"] for other in OTHERS)
        ),
        "less_than_half_of_the_way": 2 * more[TODAY] < caught[ONE] - caught[TODAY] > 0,
        "more_genuine_flagged": any(flagged[REBUILD] > flagged[other] for other in OTHERS),
        "over_1_point_more_false_alarms": flagged[REBUILD] - flagged[WITHOUT] > GUARD_MARGIN * customers,
        "over_the_5_percent_limit": flagged[REBUILD] > TUNING_FP_BUDGET * customers,
        "one_playbook": 4 * max(gain["only_with_it_by_playbook"].values(), default=0)
        > 3 * gain["only_with_it"],
        "a_plain_list_does_as_well": caught[PLAIN_LIST] >= caught[REBUILD],
        "smaller_gain_than_with_rules_agents": more[TODAY] < rules[REBUILD] - rules[TODAY],
        "caught_only_without_it": any(t["rebuild_against"][o]["model"]["only_without_it"] for o in OTHERS),
    }


def score(out: Path, rules_file: Path = RULES) -> dict[str, Any]:
    """The report. Refused, before anything is counted, unless every one of the 20 runs is complete."""
    missing = [
        run_id for run_id in map(runs.run_id_for, runs.SEEDS) if not (out / run_id / runs.SUMMARY).is_file()
    ]
    if missing:
        raise ScoreRefused(
            f"{len(missing)} of {len(runs.SEEDS)} runs are not complete, the first is {missing[0]}"
        )
    pin = load_pin()
    rules = json.loads(rules_file.read_text("utf-8"))
    if rules["cutoff"] != second.CUTOFF or any(
        rules["kinds"][kind]["variant"] != variant.record() for kind, variant in KINDS.items()
    ):
        raise ScoreRefused("docs/results/second-detector.json counts other worlds or another cutoff")
    rows: dict[str, list[dict[str, Any]]] = {kind: [] for kind in KINDS}
    summaries = []
    for seed in runs.SEEDS:
        worlds = runs.read(seed)
        saved, summary = load(out, seed, worlds, pin)
        summaries.append(summary)
        for kind, world in worlds.items():
            (theirs,) = [w for w in rules["kinds"][kind]["worlds"] if w["seed"] == seed]
            rows[kind].append(world_row(world, {row: saved[kind, row] for row in ROWS}, theirs))
    finished = [s["finished_run"] for s in summaries]
    return {
        "schema": SCHEMA,
        "cutoffs": {"model": runs.CUTOFFS, "rules": second.CUTOFF},
        "resampling": {"resamples": RESAMPLES, "seed": RESAMPLING_SEED},
        "runs": how_they_ran(summaries),
        "finished_runs": {
            "answers_used": sum(f["answers_used"] for f in finished),
            "first": min((f["first"] for f in finished if f["first"]), default=None),
            "last": max((f["last"] for f in finished if f["last"]), default=None),
            "runs": finished,
        },
        "kinds": {
            kind: {"variant": variant.record(), "total": total(rows[kind]), "worlds": rows[kind]}
            for kind, variant in KINDS.items()
        },
    }


# ----- the page -----------------------------------------------------------------------------------

HEADS = {NORMAL: "Normal worlds", NO_REUSE: "No reuse"}
NAMES = {
    ONE: "one detector",
    WITHOUT: "(a) without Meko",
    TODAY: "(c) Meko, no rebuild",
    REBUILD: "(b) Meko and rebuild",
    IDENTIFIERS: "(d) and the identifiers",
    PLAIN_LIST: "(e) a plain list",
}
SHORT = {ONE: "one", WITHOUT: "(a)", TODAY: "(c)", REBUILD: "(b)", IDENTIFIERS: "(d)", PLAIN_LIST: "(e)"}


def _said(t: Mapping[str, Any]) -> list[str]:
    """The answer in words, then every point against the idea that holds, as the rule numbers them."""
    caught, flagged = t["caught"]["model"], t["genuine_flagged"]["model"]
    spread, holds = t["interval_95"], t["against_the_idea"]
    split = {other: t["rebuild_against"][other]["model"] for other in OTHERS}
    more = {other: t["difference"][f"more_caught_than_{other}"] for other in OTHERS}
    rules = t["caught"]["rules"]
    gain = split[TODAY]
    lines = [
        {
            "helps": "**The signed patterns help.**",
            "not shown": "**These runs do not show that the signed patterns help.**",
            "worse": "**With the signed patterns it did worse.**",
        }[t["answer"]]
        + f" With them (b) the second detector caught {caught[REBUILD]} of {t['campaigns']} returning"
        f" campaigns before the harm, on the same Meko without them (c) {caught[TODAY]}, without Meko (a)"
        f" {caught[WITHOUT]}. The one detector caught {caught[ONE]}.",
        f"(b) minus (c) is {more[TODAY]:+d} (95% interval {between(spread[f'more_caught_than_{TODAY}'])}),"
        f" (b) minus (a) is {more[WITHOUT]:+d} ({between(spread[f'more_caught_than_{WITHOUT}'])}).",
        f"Genuine customers flagged, of {t['genuine_customers']:,}: {flagged[REBUILD]} by (b),"
        f" {flagged[TODAY]} by (c), {flagged[WITHOUT]} by (a) and {flagged[ONE]} by the one detector.",
    ]
    if holds["no_more_caught"]:
        least = " and no more than ".join(SHORT[o] for o in OTHERS if more[o] <= 0)
        lines.append(f"Against the idea: (b) catches no more than {least}.")
    if holds["interval_reaches_zero"]:
        lines.append("Against the idea: an interval of a difference reaches zero.")
    if holds["less_than_half_of_the_way"]:
        lines.append(f"Against the idea: (b) gets {more[TODAY]} of the {caught[ONE] - caught[TODAY]} catches"
                     " that separate (c) from the one detector, less than half.")  # fmt: skip
    if holds["more_genuine_flagged"]:
        beside = " and ".join(SHORT[o] for o in OTHERS if flagged[REBUILD] > flagged[o])
        lines.append(f"Against the idea: (b) flags more genuine customers than {beside}.")
    if holds["over_1_point_more_false_alarms"]:
        lines.append("Against the idea: (b) flags over one percentage point more genuine customers than (a),"
                     " which the study counts as a price too high for a gain.")  # fmt: skip
    if holds["over_the_5_percent_limit"]:
        lines.append(
            "Against the idea: (b) flags more than the study's limit of 5% of the genuine customers."
        )
    if holds["one_playbook"]:
        name, n = max(gain["only_with_it_by_playbook"].items(), key=lambda item: item[1])
        lines.append(f"Against the idea: {n} of the {gain['only_with_it']} campaigns that (b) catches and (c)"
                     f" does not are one attack, {name}, {PLAYBOOKS[name]}.")  # fmt: skip
    if holds["a_plain_list_does_as_well"]:
        helps = " What helps is a shared store, and it need not be Meko." if t["answer"] == "helps" else ""
        lines.append(f"Against the idea: a plain list in place of Meko (e) catches {caught[PLAIN_LIST]}, with"
                     f" {flagged[PLAIN_LIST]} genuine customers flagged.{helps}")  # fmt: skip
    if holds["smaller_gain_than_with_rules_agents"]:
        lines.append("Against the idea: the gain over (c) is smaller than with rules agents, which had"
                     f" {rules[REBUILD] - rules[TODAY]:+d}.")  # fmt: skip
    if holds["caught_only_without_it"]:
        lost = " and ".join(
            f"{n} {'campaign' if n == 1 else 'campaigns'} that {SHORT[o]} catches"
            for o in OTHERS
            if (n := split[o]["only_without_it"])
        )
        lines.append(f"Against the idea: (b) misses {lost}.")
    return lines


def _kind(kind: str, t: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], cut: Mapping[str, int]) -> str:
    """One kind of world on the page. Every table has the genuine customers flagged beside the catches."""
    of, customers = t["campaigns"], f"{t['genuine_customers']:,}"
    caught, flagged = t["caught"], t["genuine_flagged"]

    def differs(name: str) -> str:
        return f"{t['difference'][name]:+d} ({between(t['interval_95'][name])})"

    main = table(
        ["", "Cutoff", f"Caught, of {of}", "Identifier", "Confirmed pattern", "Another customer's case",
         "None", f"Genuine flagged, of {customers}", "Rules agents: caught", "Rules agents: genuine flagged"],
        [[NAMES[row], cut[row], caught["model"][row],
          *(t["evidence"][row][k] for k in ("indicator", "behaviour", "corroboration", "none")),
          flagged["model"][row], caught["rules"][row], flagged["rules"][row]] for row in ROWS],
    )  # fmt: skip
    difference = table(
        ["", "Caught (95%)", "Only (b)", "Only the other", "Genuine flagged (95%)", "Rules agents: caught",
         "Rules agents: genuine flagged"],
        [[f"(b) minus {SHORT[o]}", differs(f"more_caught_than_{o}"), split["only_with_it"],
          split["only_without_it"], differs(f"more_flagged_than_{o}"),
          f"{caught['rules'][REBUILD] - caught['rules'][o]:+d}",
          f"{flagged['rules'][REBUILD] - flagged['rules'][o]:+d}"]
         for o in OTHERS for split in [t["rebuild_against"][o]["model"]]],
    )  # fmt: skip
    head = [NAMES[row] for row in ROWS]
    playbooks = table(
        ["Caught, by playbook", "Campaigns", *head],
        [[f"{name}, {PLAYBOOKS[name]}", found["campaigns"], *(found[row] for row in ROWS)]
         for name, found in t["by_playbook"].items()]
        + [[f"Genuine flagged, of {customers}", "", *(flagged["model"][row] for row in ROWS)]],
    )  # fmt: skip
    cutoffs = table(
        ["Cutoff", *head],
        [[cutoff, *(f"{found[row]['caught']} / {found[row]['flagged']}" for row in ROWS)]
         for cutoff, found in t["by_cutoff"].items()],
    )  # fmt: skip
    worlds = table(
        ["World", *head],
        [[w["seed"], *(f"{_caught(w['campaigns'], row)} / {w['genuine_flagged']['model'][row]}"
                       for row in ROWS)] for w in rows],
    )  # fmt: skip
    said = "\n".join(f"- {line}" for line in _said(t))
    return f"""### {HEADS[kind]}

{said}

Caught, with the evidence from memory in force at the first flag:

{main}

{difference}

{playbooks}

Every row at the same cutoff, from the same runs, as caught of {of} / genuine customers flagged of \
{customers}:

{cutoffs}

World by world at the rule's cutoffs, as caught of {of // t["worlds"]} / genuine customers flagged of \
{t["genuine_customers"] // t["worlds"]}:

{worlds}"""


def result(report: Mapping[str, Any]) -> str:
    """The page's result, every number from the report."""
    ran, finished = report["runs"], report["finished_runs"]
    kinds = "\n\n".join(
        _kind(kind, found["total"], found["worlds"], report["cutoffs"]["model"])
        for kind in KINDS
        for found in [report["kinds"][kind]]
    )
    failed = sum(ran["without_a_valid_answer"].values())
    return f"""Development worlds, FakeMeko, events after the handover only. The rules agents' numbers are
those of the [first count](second-detector.md), at cutoff {report["cutoffs"]["rules"]}.

{kinds}

### How the {ran["runs"]} runs went

{ran["first"]} to {ran["last"]}:

- {ran["calls"]:,} calls of {ran["model"]} (Claude Code {ran["cli_version"]})
- questions answered in the finished runs of the one detector ({finished["first"]} to {finished["last"]}): \
{finished["answers_used"]:,}
- calls without a valid answer: {failed}; cut off when a process ended: {ran["cut_off"]}
- pauses at a limit: {ran["pauses"]}; runs started more than once: {ran["runs_started_again"]}
- inputs answered more than once: {ran["answered_more_than_once"]}
- code: {", ".join(ran["code"])}

Every campaign is in [`docs/results/second-detector-model.json`](results/second-detector-model.json)."""


def with_result(page: str, text: str) -> str:
    """The page with ``text`` between its two marks."""
    return between_marks(page, START, END, text)


def publish(report: Mapping[str, Any], docs: Path) -> list[Path]:
    """Write the report and the page's result under ``docs``."""
    page, data = docs / PAGE, docs / RESULT
    text = with_result(page.read_text("utf-8"), result(report))
    data.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    page.write_text(text, encoding="utf-8", newline="\n")
    return [data, page]
