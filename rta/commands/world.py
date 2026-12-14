"""``rta world``: generate the synthetic bank and check it with the oracle."""

from __future__ import annotations

import argparse
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    world = commands.add_parser("world", help="generate the synthetic bank and check it").add_subparsers(
        dest="world_command", required=True
    )
    generate = world.add_parser("generate", help="write accounts, events and ground truth for seeds")
    generate.add_argument("--seeds", type=_seeds, default=[0, 1], help="seed list, e.g. 0,1 (default)")
    generate.add_argument("--out", type=Path, default=Path("data/generated"), help="output directory")
    generate.set_defaults(handler=_world_generate)
    oracle = world.add_parser("oracle", help="does remembering confirmed attackers catch wave 2 earlier?")
    oracle.add_argument("--seeds", type=_seeds, default=[0, 1], help="seed list, e.g. 0,1 (default)")
    oracle.add_argument(
        "--fp-budget",
        type=_budget,
        default=0.05,
        help="share of customers allowed a false flag (default 0.05)",
    )
    oracle.add_argument("--json", type=Path, help="also write the full report as JSON")
    oracle.set_defaults(handler=_world_oracle)


def _seeds(text: str) -> list[int]:
    """``0,1`` or ``100-119`` or a mix; the reported seeds are refused later, with a reason."""
    seeds: list[int] = []
    try:
        for part in text.split(","):
            low, dash, high = part.strip().partition("-")
            if dash and int(high) < int(low):
                raise ValueError(part)  # a reversed range would otherwise add no seeds, silently
            seeds.extend(range(int(low), int(high) + 1) if dash else [int(low)])
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a seed list: {text!r} (examples: 0,1 or 100-119)") from None
    if not seeds:
        raise argparse.ArgumentTypeError("no seeds given")
    return list(dict.fromkeys(seeds))


def _budget(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = -1.0
    if not 0 <= value <= 1:
        raise argparse.ArgumentTypeError(f"budget must be a share between 0 and 1, got {text!r}")
    return value


def _refused(seeds: list[int]) -> bool:
    """Check every seed before any work, so a refused seed leaves no partial output."""
    from rta.world import SeedNotAllowedError, check_seed

    try:
        for seed in seeds:
            check_seed(seed)
    except SeedNotAllowedError as exc:
        print(exc)
        return True
    return False


def _world_generate(args: argparse.Namespace) -> int:
    from rta.world import generate, write_world

    if _refused(args.seeds):
        return 2
    for seed in args.seeds:
        world = generate(seed)
        directory = args.out / f"seed-{seed}"
        write_world(world, directory)
        manifest = world.manifest
        print(
            f"seed {seed}: {manifest['events']} events ({manifest['attack_events']} attack), "
            f"{manifest['campaigns']} campaigns -> {directory}"
        )
    return 0


def _pct(share: float) -> str:
    return f"{share * 100:.4g}%"


def _share(part: int, whole: int) -> str:
    return f"{part / whole * 100:.1f}%" if whole else "n/a"


def _world_oracle(args: argparse.Namespace) -> int:
    from rta.detect.score import shown_waves
    from rta.world import generate
    from rta.world.generator import dumps_json
    from rta.world.oracle import check_seed, gate, prepare, rules_budget_to_match, sweep

    if _refused(args.seeds):
        return 2
    prepared = [prepare(generate(seed)) for seed in args.seeds]
    reports = [check_seed(p, args.fp_budget) for p in prepared]
    result = gate(reports, args.fp_budget)
    rows = sweep(prepared)
    match = rules_budget_to_match(rows, result["oracle_caught_before"])

    print(f"Oracle check, false-positive budget {_pct(args.fp_budget)} of the benign cohort")
    print(
        "seed  threshold  cohort FP rules/oracle  victims flagged  caught before completion, rules -> oracle"
    )
    # Wave 3 is withheld before the tuning freeze and on every tuning and development world after
    # it (shown_waves); the gate and the sweep score wave 2 only.
    shown = {report.seed: shown_waves([report.seed]) for report in reports}
    for report in reports:
        data = report.as_dict(shown[report.seed])
        waves = "  ".join(
            f"W{w}: {data['rules']['caught_before_by_wave'][w]}->{data['oracle']['caught_before_by_wave'][w]}"
            f"/{n}"
            for w, n in data["campaigns_by_wave"].items()
        )
        cohort = report.rules.cohort
        fp = f"{report.rules.fp_customers}/{report.oracle.fp_customers} of {cohort}"
        flagged = data["oracle"]["victims_flagged_on_ordinary_activity"]
        print(f"{report.seed:<5} {report.threshold:<10} {fp:<23} {flagged:<16} {waves}")
    verdict = "PASSED" if result["passed"] else "FAILED"
    budget = (
        "within budget"
        if result["rules_within_budget"] and result["oracle_within_budget"]
        else (
            "OVER BUDGET: "
            + ", ".join(arm for arm in ("rules", "oracle") if not result[f"{arm}_within_budget"])
        )
    )
    print(
        f"Gate (wave 2, {result['campaigns']} campaigns): rules {result['rules_caught_before']}, "
        f"oracle {result['oracle_caught_before']}, needs {result['required_oracle']}, {budget} -> {verdict}"
    )
    print(
        "Budget sweep (calibration budget: wave 2 caught before completion rules->oracle, "
        "false positives actually reached rules/oracle):"
    )
    for row in rows[:10]:
        rules_fp = _share(row["rules_fp_customers"], row["cohort"])
        oracle_fp = _share(row["oracle_fp_customers"], row["cohort"])
        print(
            f"  {_pct(row['fp_budget']):<4} {row['rules_caught_before']}->{row['oracle_caught_before']}  "
            f"{rules_fp}/{oracle_fp}"
        )
    target = result["oracle_caught_before"]
    if match is None:
        print(f"On the sweep (up to 20%), rules never catch {target} wave-2 campaigns early.")
    else:
        row = next(r for r in rows if r["fp_budget"] == match)
        print(
            f"On the sweep, rules first reach the oracle's {target} wave-2 campaigns caught early (at "
            f"{_pct(args.fp_budget)}) at a {_pct(match)} calibration budget, where they catch "
            f"{row['rules_caught_before']} and actually flag "
            f"{_share(row['rules_fp_customers'], row['cohort'])} of the benign cohort."
        )
    if args.json:
        payload = {
            "fp_budget": args.fp_budget,
            "seeds": [r.as_dict(shown[r.seed]) for r in reports],
            "gate": result,
            "sweep": rows,
            "rules_budget_to_match": match,
        }
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_bytes(dumps_json(payload))
    return 0 if result["passed"] else 1
