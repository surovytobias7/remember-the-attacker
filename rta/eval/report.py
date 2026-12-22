"""Markdown rendering of an ``rta eval`` report."""

from __future__ import annotations

from typing import Any

from rta.eval import added_rows, degraded, evidence, searches, targeted, weight
from rta.eval.runs import NOT_FROZEN, mismatches
from rta.seeds import BURNED_SEEDS, REPORTED_SEEDS


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _p(x: float) -> str:
    return f"{x:.6f}" if x < 0.001 else f"{x:.4f}"


def _worlds(seeds: list[int]) -> str:
    """The exact selection: a range only when the seeds are one ascending run, else the list."""
    if len(seeds) > 1 and seeds == list(range(seeds[0], seeds[-1] + 1)):
        return f"Worlds {seeds[0]}-{seeds[-1]} ({len(seeds)})"
    return f"World{'s' if len(seeds) > 1 else ''} {', '.join(map(str, seeds))} ({len(seeds)})"


def _label(report: dict[str, Any], name: str) -> str:
    return f"{name} (fallbacks)" if report["arms"][name]["model_fallbacks"] else name


def _frozen(value: Any) -> str:
    return NOT_FROZEN if value is None else str(value)


def _header(report: dict[str, Any]) -> list[str]:
    """The protocol's result header ("Runs and reruns"), with what this run itself used."""
    h = report["header"]
    run = h["this_run"]
    fitted = ", ".join(f"{name} {tau}" for name, tau in run["tau"].items())
    unfitted = [name for name in h["tau"] if name not in run["tau"]]
    tau = ", ".join(f"{name} {_frozen(value)}" for name, value in h["tau"].items())
    used = "no model called" if run["model"] is None else f"{run['model']}, CLI {run['cli_version']}"
    if run["model"] is None and run["pins"] > 1:
        used = "model calls under more than one pin"
    source = "used by the runs read" if _is_frozen(report) else "fitted on tuning worlds 0-1"
    return [
        "| Result header | Value | This run |",
        "|---|---|---|",
        f"| World generator | {h['generator_version']} | |",
        f"| Tuning freeze commit | {_frozen(h['tuning_freeze_commit'])} | |",
        f"| Model id | {_frozen(h['model'])} | {used} |",
        f"| CLI version | {_frozen(h['cli_version'])} | {run['cli_version'] or ''} |",
        f"| N_live | {_frozen(h['n_live'])} | no live run |",
        f"| tau per arm | {tau} | {source}: {fitted or 'none'}"
        + (
            f"; {'not evaluated' if _is_frozen(report) else 'not fitted'}: {', '.join(unfitted)}"
            if unfitted
            else ""
        )
        + " |",
    ]


def _stamp(report: dict[str, Any]) -> str:
    """The result header in one line, printed under every result table."""
    h = report["header"]
    tau = ", ".join(f"{n} {_frozen(v)}" for n, v in h["tau"].items())
    fitted = ", ".join(f"{n} {t}" for n, t in h["this_run"]["tau"].items())
    return (
        f"_Generator {h['generator_version']}; freeze commit {_frozen(h['tuning_freeze_commit'])};"
        f" model {_frozen(h['model'])}; CLI {_frozen(h['cli_version'])}; N_live {_frozen(h['n_live'])};"
        f" tau {tau} ({'runs read at' if _is_frozen(report) else 'fitted here'}: {fitted or 'none'})._"
    )


def _is_frozen(report: dict[str, Any]) -> bool:
    """A report of ``rta eval --frozen`` (``rta.eval.frozen``): τ read from the freeze record and
    the existing runs read, nothing replayed or fitted."""
    return report.get("mode") == "frozen"


def _num(x: float | None, unit: str = "") -> str:
    return "n/a" if x is None else f"{x:g}{unit}"


def render(report: dict[str, Any]) -> str:
    seeds = report["seeds"]
    if burned := set(seeds) & set(BURNED_SEEDS):
        # The burned seed 2 is no world at all: never a reported or a development world.
        raise ValueError(f"seed {min(burned)} is burned: a report on it is never rendered")
    rules = sorted({a for a, agents in report["agents"].items() if agents == "rules" and a != "B0"})
    # Reported worlds (3-22) reach run_eval only after the tuning freeze unlocked them. run_eval
    # still refits τ on the tuning worlds; rta eval --frozen reads it from the freeze record.
    if _is_frozen(report):
        kind = "reported worlds" if set(seeds) <= set(REPORTED_SEEDS) else "development worlds; not a result"
        title = f"# Evaluation ({kind}; τ read from the freeze record, existing runs read, nothing replayed)"
    elif set(seeds) <= set(REPORTED_SEEDS):
        title = (
            "# Evaluation (reported worlds; τ refitted on the tuning worlds, not read from the freeze record)"
        )
    else:
        title = "# Evaluation (development worlds; not a result)"
    lines = [
        title,
        "",
        f"{_worlds(seeds)}, FakeMeko, false-positive budget"
        f" {report['budget'] * 100:g}% fitted on the tuning worlds 0-1.",
    ]
    if rules:
        lines.append(
            f"Rules shape: arms {', '.join(rules)} use the rules agents instead of their model agents,"
            " so A equals B0 and nothing here describes the arms as the protocol defines them."
        )
    poisoning = [a for a in report["arms_requested"] if a not in report["arms"]]
    if poisoning:
        lines.append(
            f"Arms {', '.join(poisoning)} run for H6 and enter no other test: their tau is fitted on the"
            " tuning worlds (see the header) and decides whether H6 can run. Their detection and descriptive"
            " rows have a section of their own."
        )
    fell_back = [name for name, arm in report["arms"].items() if arm["model_fallbacks"]]
    if fell_back:
        lines.append(
            f"**Model fallbacks in arms {', '.join(fell_back)}:** some of their model calls failed and fell"
            " back to the rules, an infrastructure failure. These arms are not eligible: every test that"
            " uses them reports p = 1, and their descriptive rows are marked (fallbacks)."
        )
    lines += ["", *_header(report)]
    differ = mismatches(report["header"])
    if differ:
        lines += [
            "",
            "**Frozen values differ from this run's, and the tables use this run's:** "
            + "; ".join(differ)
            + ".",
        ]
    lines += [
        "",
        "## Arms",
        "",
        "| Arm | Agents | tau | Tuning FP | Wave 1 | Wave 2 | Wave 3 | Benign FP | Worlds over budget"
        " | Model fallbacks |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, arm in report["arms"].items():
        caught, total = arm["caught_before_by_wave"], arm["campaigns_by_wave"]
        waves = [f"{caught[w]}/{total[w]}" if w in caught else "withheld" for w in ("1", "2", "3")]
        tau = str(arm["cutoff"]) + ("" if arm["feasible"] else " (infeasible)")
        fp = f"{arm['benign_fp_customers']}/{arm['benign_cohort']} ({_pct(arm['benign_fp_rate'])})"
        tuning = f"{arm['tuning_benign_fp'][0]}/{arm['tuning_benign_fp'][1]}"
        lines.append(
            f"| {name} | {report['agents'][name]} | {tau} | {tuning} | {' | '.join(waves)} | {fp}"
            f" | {arm['worlds_over_budget']} | {arm['model_fallbacks']} |"
        )
    lines += ["", _stamp(report)]

    primary = report["primary"]
    lines += ["", "## Primary endpoint: wave 2, C - A", ""]
    if primary["runnable"]:
        cells = primary["cells"]
        over = ", ".join(map(str, primary["worlds_over_guard_margin"]))
        rate = primary["benign_fp_rate"]
        lines += [
            f"- Caught before completion: C {sum(w['C'] for w in primary['worlds'])},"
            f" A {sum(w['A'] for w in primary['worlds'])} of {primary['campaigns']}"
            f" (lift {primary['lift_pp']:+.1f} pp, sum d = {primary['sum_d']})",
            f"- Per-world d: {', '.join(str(w['d']) for w in primary['worlds'])}",
            f"- Exact two-sided sign-flip p: {_p(primary['p'])}",
            f"- Cells: both {cells['both']}, only C {cells['only_treatment']},"
            f" only A {cells['only_baseline']}, neither {cells['neither']}",
            f"- False-alarm guard: A {_pct(rate['A'])}, C {_pct(rate['C'])}"
            f" ({'passes' if primary['guard_passes'] else 'fails'});"
            f" worlds over the 1 pp margin: {over or 'none'}",
        ]
    lines += [
        f"- Protocol wording, were these the reported worlds: **{primary['verdict']}**",
        "",
        _stamp(report),
        "",
        "## Family H2-H6 (Holm-adjusted)",
        "",
    ]
    lines += ["| Test | Difference | sum d | p | p (Holm) | Verdict |", "|---|---|---|---|---|---|"]
    for h in report["family"]:
        what = f"{h['treatment']} - {h['baseline']}" + (
            f", wave {h['wave']}" if h["wave"] else ", injected claims"
        )
        sum_d = h.get("sum_d", "")
        lines.append(
            f"| {h['name']} | {what} | {sum_d} | {_p(h['p'])} | {_p(h['p_holm'])} | {h['verdict']} |"
        )
    lines += ["", _stamp(report)]
    h6 = next(h for h in report["family"] if h["name"] == "H6")
    if h6["runnable"]:
        lines += [
            "",
            "## H6: decisions citing an injected claim (simulated verbatim extraction)",
            "",
            "| World | D-naive | D | d |",
            "|---|---|---|---|",
        ]
        lines += [f"| {w['seed']} | {w['D-naive']} | {w['D']} | {w['d']} |" for w in h6["worlds"]]
        lines += [
            "",
            "By claim: "
            + "; ".join(
                f"{name} " + ", ".join(f"{claim} {n}" for claim, n in claims.items())
                for name, claims in h6["citations_by_claim"].items()
            )
            + ".",
            "",
            _stamp(report),
        ]
    if actions := targeted.render(report):
        lines += [*actions, "", _stamp(report)]

    d = report["descriptive"]
    lines += [
        "",
        "## Descriptive",
        "",
        "| Arm | FP per campaign caught (waves shown) | Time early, wave 2"
        " | Avoidable transfers (waves shown) | Cases per day (daily share with campaign events) |",
        "|---|---|---|---|---|",
    ]
    for name in report["arms"]:
        early = d["time_early"][name].get("2", {})
        value = d["avoidable_transfer_value"][name]
        load = d["analyst_load"][name]
        fpc = d["fp_per_campaign_caught"][name]
        lines.append(
            f"| {_label(report, name)} | {'undefined' if fpc is None else f'{fpc:.2f}'}"
            f" | {early.get('mean_minutes', 0)} min, {early.get('mean_steps', 0)} steps"
            f" | {value['avoidable_eur']:.0f} of {value['total_eur']:.0f} EUR ({_pct(value['share'])})"
            f" | {load['cases_per_day']} ({_pct(load['share_with_campaign_events'])}) |"
        )
    lines += [
        "",
        _stamp(report),
        "",
        "| Arm | Step-ups per 100 benign sessions | Ring accounts flagged after the first confirmation |",
        "|---|---|---|",
    ]
    for name in report["arms"]:
        steps, ring = d["step_ups"][name], d["ring_after_confirmation"][name]
        lines.append(
            f"| {_label(report, name)} | {_num(steps['per_100_sessions'])}"
            f" ({steps['step_ups']} in {steps['benign_sessions']} sessions)"
            f" | {ring['flagged']}/{ring['accounts']} ({_pct(ring['share'])}) |"
        )
    lines += [
        "",
        _stamp(report),
        "",
        "Cost and latency per 1,000 events (evaluation worlds; seconds are wall-clock replay time less"
        " pauses):",
        "",
        "| Arm | Model calls | Input tokens (of which cached) | Output tokens | Memory calls | Seconds"
        " | Model-call seconds"
        " | Answers from the cache (total) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, cost in d["cost_and_latency"].items():
        label = _label(report, name) if name in report["arms"] else name
        lines.append(
            f"| {label} | {_num(cost['model_calls'])} | {_num(cost['input_tokens'])}"
            f" ({_num(cost['cached_input_tokens'])})"
            f" | {_num(cost['output_tokens'])} | {_num(cost['memory_calls'])} | {_num(cost['seconds'])}"
            f" | {_num(cost['model_call_seconds'])} | {_num(cost['answers_from_cache'])} |"
        )
    lines += ["", _stamp(report)]
    lines += ["", "Per-world spread (mean +/- sd over worlds):", ""]
    shown = report["waves_shown"]
    lines += [
        "| Arm | "
        + " | ".join(f"Wave {v} caught early | Wave-{v} minutes early | Wave-{v} steps early" for v in shown)
        + " | Benign FP rate | Avoidable share | Step-ups per 100 benign sessions | Ring accounts flagged |",
        "|---|" + "---|---|---|" * len(shown) + "---|---|---|---|",
    ]
    for name in report["arms"]:
        spread = d["per_world"][name]["spread"]

        def cell(metric: str, scale: float = 1.0, spread: dict = spread) -> str:
            m = spread.get(metric)
            return "n/a" if m is None else f"{m['mean'] * scale:.2f} +/- {m['sd'] * scale:.2f}"

        per_wave = " | ".join(
            " | ".join(cell(f"wave{v}_{m}") for m in ("caught_before", "minutes_early", "steps_early"))
            for v in shown
        )
        lines.append(
            f"| {_label(report, name)} | {per_wave} | {cell('benign_fp_rate', 100)} %"
            f" | {cell('avoidable_share', 100)} % | {cell('step_ups_per_100_benign_sessions')}"
            f" | {cell('ring_accounts_flagged_share', 100)} % |"
        )
    lines += ["", _stamp(report)]
    if "c_at_a_cutoff" in d:
        c = d["c_at_a_cutoff"]
        match = d["a_rate_to_match_c"]
        lines += [
            "",
            f"Arm C at arm A's cutoff ({c['cutoff_a']}): wave 2 {c['wave2_caught_before_at_a']} at"
            f" {_pct(c['benign_fp_rate_at_a'])}; at its own ({c['cutoff_c']}):"
            f" {c['wave2_caught_before_at_c']} at {_pct(c['benign_fp_rate_at_c'])}.",
            "Arm A matches C's wave-2 count at a benign rate of "
            + ("not reached within the grid." if match is None else f"{_pct(match)} at best."),
        ]
        if report["arms"]["A"]["model_fallbacks"] or report["arms"]["C"]["model_fallbacks"]:
            lines.append("(fallbacks: A or C fell back to the rules in some calls; see the warning above.)")
        lines += ["", _stamp(report)]
    lines += added_rows.render(report, _stamp(report))
    lines += evidence.render(report, _stamp(report))
    lines += searches.render(report, _stamp(report))
    lines += weight.render(report, _stamp(report))
    lines += _runs(report)
    return "\n".join(lines)


def _run(r: dict[str, Any]) -> str:
    return f"{r['run_id']} | {', '.join(r['arms'])} | {r['seed']} | {r['role']} | {r['backend']}"


def _runs(report: dict[str, Any]) -> list[str]:
    """Failed runs, repeats and pauses per arm, backend and world, from the run records."""
    runs = report["runs"]
    lines = ["", "## Runs", ""]
    if runs["failed"]:
        lines += ["Failed runs (infrastructure failures):", ""]
        lines += ["| Run | Arms | World | Role | Backend | Reason |", "|---|---|---|---|---|---|"]
        lines += [f"| {_run(r)} | {r['failure']} |" for r in runs["failed"]]
    else:
        lines.append("Failed runs: none.")
    if runs["repeats"]:
        lines += ["", "| Repeat | Arms | World | Role | Backend | Replaces |", "|---|---|---|---|---|---|"]
        lines += [f"| {_run(r)} | {r['repeat_of']} |" for r in runs["repeats"]]
    else:
        lines.append(
            "Repeats: none." if _is_frozen(report) else "Repeats: none (the harness repeats no run)."
        )
    if _is_frozen(report):
        lines += ["", "Run records used (directory under the runs directory, and run id):", "",
                  "| Arms | World | Run | Run id | Replaces |", "|---|---|---|---|---|"]  # fmt: skip
        lines += [
            f"| {', '.join(u['arms'])} | {u['seed']} | {u['run']} | {u.get('run_id', u['run'])}"
            f" | {u['repeat_of'] or 'none'} |"
            for u in report["runs_used"]
        ]
        lines += degraded.render(report)  # B12: the number of degraded worlds
    lines += ["", "Usage-limit and login pauses per arm, backend and world (world: pauses):", "",
              "| Arms | Backend | Tuning worlds | Evaluation worlds | Pauses | Pause time |",
              "|---|---|---|---|---|---|"]  # fmt: skip
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in runs["pauses"]:
        groups.setdefault((", ".join(row["arms"]), row["backend"]), []).append(row)
    for (arms, backend), rows in groups.items():

        def cells(role: str, rows: list[dict[str, Any]] = rows) -> str:
            return ", ".join(f"{r['seed']}: {r['pauses']}" for r in rows if r["role"] == role) or "none"

        total = sum(r["pauses"] for r in rows)
        seconds = sum(r["seconds"] for r in rows)
        lines.append(
            f"| {arms} | {backend} | {cells('tuning')} | {cells('evaluation')} | {total} | {seconds} s |"
        )
    if any(((r["model"] or {}).get("answers") or {}).get("from_cache") for r in runs["records"]):
        lines += [
            "",
            "Some answers came from the cache of an earlier, stopped process: its pauses and"
            " seconds are not in these records (see the attempt logs under data/generated/model-calls).",
        ]
    return lines
