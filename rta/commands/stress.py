"""``rta stress``: the arms pilot on stress worlds (docs/stress-worlds.md)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    stress = commands.add_parser(
        "stress",
        help="does shared memory still help on harder worlds? (stress variants, development worlds)",
    )
    which = stress.add_mutually_exclusive_group()
    which.add_argument(
        "--sweep",
        action="store_true",
        help="run the whole sweep over reuse rate and hidden callers, not only stress-v1",
    )
    which.add_argument(
        "--ring-link",
        action="store_true",
        help="run the ring-link sweep, where the ring's wave-2 campaigns can lose their link to wave 1"
        " (report stress-ring-link.json)",
    )
    stress.add_argument(
        "--out",
        type=Path,
        default=Path("data/generated/stress"),
        help="output directory (default data/generated/stress, ignored by git)",
    )
    stress.set_defaults(handler=_stress)


def _stress(args: argparse.Namespace) -> int:
    import asyncio

    from rta.detect.stress import STRESS_V1, ring_link_variants, run_stress, sweep_variants

    # Rules agents and FakeMeko only, built without settings: nothing here spends quota.
    if args.ring_link:
        report = asyncio.run(run_stress(ring_link_variants(), ring_split=True))
    else:
        report = asyncio.run(run_stress(sweep_variants() if args.sweep else [STRESS_V1]))
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / ("stress-ring-link.json" if args.ring_link else "stress.json")
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", "utf-8")
    print(render(report))
    print(f"written to {path}")
    return 0


def render(report: dict) -> str:
    lines = [
        "stress variants on development worlds 100-119, rules agents, FakeMeko, waves 1-2 only;"
        " not a result (development worlds of a variant that is not the main world)",
        f"{'variant':<24} {'reuse':>5} {'hidden':>6} {'tau A/C':>7} {'wave 1 A->C':>12} {'wave 2 A->C':>12}"
        f" {'d>0/d<0':>7} {'p':>9} {'FP A/C':>11} {'oracle w2':>10}",
    ]
    for r in report["variants"]:
        v, a, c = r["variant"], r["baseline"], r["treatment"]
        hidden = v["attack_withheld_share"] + v["attack_victim_number_share"]
        positive = sum(row["d"] > 0 for row in r["worlds"])
        negative = sum(row["d"] < 0 for row in r["worlds"])
        w1 = r["wave1"]
        rate = r["benign_fp_rate"]
        lines.append(
            f"{v['name']:<24} {v['reuse_prob']:>5g} {hidden:>6.2f} {r['cutoffs'][a]:>3}/{r['cutoffs'][c]:<3}"
            f" {w1['caught'][a]:>4}->{w1['caught'][c]:<3}/{w1['campaigns']:<3}"
            f" {r['caught'][a]:>4}->{r['caught'][c]:<3}/{r['campaigns']:<3}"
            f" {positive:>3}/{negative:<3} {r['sign_flip_p']:>9.6f}"
            f" {rate[a] * 100:>4.1f}/{rate[c] * 100:<4.1f}%"
            f" {r['oracle']['rules_caught_before']:>4}->{r['oracle']['oracle_caught_before']:<4}"
        )
    lines.append(
        "arm C's extra wave-2 catches over arm A, by evidence at its first flag"
        " (indicator/behaviour/corroboration/none): ring | crew reusing | crew fresh"
    )
    for r in report["variants"]:
        split = r["wave2_extra_by_evidence"]
        cells = " | ".join(_evidence(split[g]) for g in ("ring", "crew_reusing", "crew_fresh"))
        lines.append(f"{r['variant']['name']:<24} {cells}")
    if any("wave2_ring_by_link" in r for r in report["variants"]):
        lines.append(
            "ring's wave-2 campaigns by whether their link to wave 1 held: A->C/campaigns"
            " (C's extra catches indicator/behaviour/corroboration/none)"
        )
        for r in report["variants"]:
            a, c = r["baseline"], r["treatment"]
            cells = " | ".join(
                f"{link} {row[a]}->{row[c]}/{row['campaigns']} ({_evidence(row['extra_by_evidence'])})"
                for link, row in r["wave2_ring_by_link"].items()
            )
            lines.append(f"{r['variant']['name']:<24} {cells}")
    for pair in report.get("ring_pairs", []):
        lines.append(
            f"ring's wave-2 campaigns paired by seed and campaign, {pair['kept']} -> {pair['broken']}"
            " (state with every link -> state at the lower probability: campaigns)"
        )
        for before, moves in pair["moves"].items():
            cells = ", ".join(f"{state} {n}" for state, n in moves.items())
            lines.append(f"  {before:<30} -> {cells}")
    return "\n".join(lines)


def _evidence(counts: dict[str, int]) -> str:
    return "/".join(str(counts[k]) for k in ("indicator", "behaviour", "corroboration", "none"))
