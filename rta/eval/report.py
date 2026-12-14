"""Markdown rendering of an ``rta eval`` report."""

from __future__ import annotations

from typing import Any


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


def render(report: dict[str, Any]) -> str:
    seeds = report["seeds"]
    rules = sorted({a for a, agents in report["agents"].items() if agents == "rules" and a != "B0"})
    # Reported worlds (2-21) reach run_eval only after the tuning freeze unlocked them. Until
    # item R6, τ is still refitted on the tuning worlds rather than read from the freeze record.
    if set(seeds) <= set(range(2, 22)):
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
    if report["unavailable_arms"]:
        lines.append(f"Not run by the harness yet: {', '.join(report['unavailable_arms'])}.")
    fell_back = [name for name, arm in report["arms"].items() if arm["model_fallbacks"]]
    if fell_back:
        lines.append(
            f"**Model fallbacks in arms {', '.join(fell_back)}:** some of their model calls failed and fell"
            " back to the rules, an infrastructure failure. These arms are not eligible: every test that"
            " uses them reports p = 1, and their descriptive rows are marked (fallbacks)."
        )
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
    lines += ["", "Per-world spread (mean +/- sd over worlds):", ""]
    shown = report["waves_shown"]
    lines += [
        "| Arm | "
        + " | ".join(f"Wave {v} caught early | Wave-{v} minutes early | Wave-{v} steps early" for v in shown)
        + " | Benign FP rate | Avoidable share |",
        "|---|" + "---|---|---|" * len(shown) + "---|---|",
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
            f" | {cell('avoidable_share', 100)} % |"
        )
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
    return "\n".join(lines)
