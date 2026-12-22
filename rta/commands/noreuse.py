"""``rta noreuse``: worlds whose returning attackers reuse no exact identifier, without memory, with
FakeMeko's answers and once each with live Meko's (docs/no-reuse.md). ``rta.detect.noreuse`` and
``rta.detect.noreuse_live`` do the work."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from typing import Any

from rta.commands._outside import add_options, print_calls, print_check

NAMES = {
    "off": "memory off",
    "fakemeko": "FakeMeko",
    "no_answers": "no answers",
    "no_search": "no search",
}
EVIDENCE = {
    "indicator": "an exact identifier",
    "behaviour": "a recalled pattern",
    "corroboration": "another customer's case",
    "none": "no memory evidence",
}

WIDE = 55


def register(commands: argparse._SubParsersAction) -> None:
    noreuse = commands.add_parser(
        "noreuse",
        help="returning attackers who reuse no exact identifier: counted on FakeMeko with a dry run of the"
        " live run, or one world on live Meko (docs/no-reuse.md)",
    )
    noreuse.add_argument(
        "--seed", type=int, default=100, metavar="SEED",
        help="the world to run: 100, then 101, and so on in this order (default %(default)s)",
    )  # fmt: skip
    add_options(noreuse, "noreuse", again="a failed run of the same world")
    noreuse.set_defaults(handler=_noreuse)


def _noreuse(args: argparse.Namespace) -> int:
    import asyncio

    from rta.commands import settings_or_report
    from rta.detect.live import LiveRunFailed
    from rta.detect.live_log import LiveRunRefused
    from rta.detect.showcase import ShowcaseOptions

    settings = settings_or_report()
    if settings is None:
        return 2
    if args.check and args.live_confirm:
        print("--check only looks; give it without --live-confirm")
        return 2
    options = ShowcaseOptions(
        confirmed=args.live_confirm, datapacks=args.datapacks, portal=dict(args.portal) or None,
        again=args.again,
    )  # fmt: skip
    try:
        return asyncio.run(_run(args, settings, options))
    except LiveRunRefused as exc:
        print(f"noreuse run refused (nothing was spent): {exc}")
        return 2
    except LiveRunFailed as exc:
        where = exc.runs[0]["directory"] if exc.runs else "rta live runs"
        print(f"noreuse run failed: {exc}. It is not repeated; see {where}")
        return 3


async def _run(args: argparse.Namespace, settings: Any, options: Any) -> int:
    import tempfile
    from pathlib import Path

    from rta.detect import noreuse, noreuse_live
    from rta.detect.showcase import report
    from rta.world.generator import dumps_json

    if args.check or args.live_confirm:
        with tempfile.TemporaryDirectory(prefix="rta-noreuse-") as folder:  # the calls, counted offline
            record = await noreuse_live.run_world(
                args.seed, args.out, options, settings, dry_out=Path(folder)
            )
        if args.live_confirm:
            _print_run(record, live=True)
            return 0
        lines = report(noreuse_live.kind_of(args.seed), settings, options, record["allocation"])
        return print_check(lines, "noreuse run", record["live_minutes"])
    if args.seed not in noreuse_live.PLANNED:  # refused before the worlds are counted
        await noreuse_live.run_world(args.seed, args.out, options, settings, dry_out=args.out)
    print(f"replaying the {len(noreuse.SEEDS)} development worlds four times ...", flush=True)
    counted = await noreuse.study()
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "offline.json").write_bytes(dumps_json(counted))
    _print_study(counted, noreuse_live.PLANNED)
    print(f"written to {args.out / 'offline.json'}\n\nthe live run's path, dry:")
    record = await noreuse_live.run_world(args.seed, args.out, options, settings, dry_out=args.out)
    _print_run(record, live=False)
    return 0


def _print_study(counted: Mapping[str, Any], planned: tuple[int, ...]) -> None:
    total = counted["total"]
    print(f"\n{'caught before completion, 20 worlds':<{WIDE}}" + "".join(f"{n:>12}" for n in NAMES.values()))
    for wave, row in total["waves"].items():
        caught = "".join(f"{row[name]['caught']:>12}" for name in NAMES)
        print(f"{'wave ' + wave + ', of ' + str(row['campaigns']):<{WIDE}}{caught}")
    for playbook, row in total["wave_2_by_playbook"].items():
        caught = "".join(f"{row[name]:>12}" for name in NAMES)
        print(f"{'  wave 2, playbook ' + playbook + ', of ' + str(row['campaigns']):<{WIDE}}{caught}")
    for evidence, words in EVIDENCE.items():
        extra = "".join(f"{total['waves']['2'][name]['only_here'][evidence]:>12}" for name in NAMES)
        print(f"{'  wave 2, not without memory: ' + words:<{WIDE}}{extra}")
    flagged = "".join(f"{total['genuine_flagged'][name]:>12}" for name in NAMES)
    print(f"{'genuine customers flagged, of ' + str(total['genuine_customers']):<{WIDE}}{flagged}")
    print(f"\n{'wave 2, of 6':<{WIDE}}" + "".join(f"{n:>12}" for n in NAMES.values()))
    for row in counted["worlds"]:
        if row["seed"] in planned:
            returning = [c for c in row["campaigns"] if c["wave"] == 2]
            caught = "".join(f"{sum(c[name] is not None for c in returning):>12}" for name in NAMES)
            print(f"{'world ' + str(row['seed']):<{WIDE}}{caught}")


def _print_run(record: Mapping[str, Any], *, live: bool) -> None:
    print_calls(record, live=live)
    for line in record["incomplete"]:
        print(f"  INCOMPLETE: {line}")
    found = record["comparison"]
    here = "live Meko" if live else "this run"
    names = {"off": "memory off", "fakemeko": "FakeMeko", "this_run": here}
    print(f"\nworld {record['seed']} of {record['variant']}: caught before completion, with the evidence from"
          " memory at the first flag")  # fmt: skip
    print(f"{'campaign':<11}{'playbook':<10}" + "".join(f"{n:<25}" for n in names.values()).rstrip())
    for row in found["campaigns"]:
        cells = (
            ("-" if row[n] is None else "yes" if n == "off" else EVIDENCE[row[n]["evidence"]]) for n in names
        )
        print(
            f"{row['campaign_id']:<11}{row['playbook']:<10}"
            + "".join(f"{cell:<25}" for cell in cells).rstrip()
        )
    for wave in (1, 2):
        rows = [row for row in found["campaigns"] if row["wave"] == wave]
        counts = (f"{words} {sum(r[n] is not None for r in rows)}" for n, words in (NAMES | names).items())
        print(f"wave {wave}, of {len(rows)}: {', '.join(counts)}")
    for wave, shapes in found["updates_of_attack_cases"].items():
        exact = shapes["this_run"]
        print(f"updates of wave-{wave} cases with an exact identifier of a confirmed attack:"
              f" {exact['with_an_exact_identifier']} of {exact['updates']}")  # fmt: skip
    flagged = ", ".join(f"{words} {found['genuine_flagged'][n]}" for n, words in (NAMES | names).items())
    print(f"genuine customers flagged, of {found['genuine_customers']}: {flagged}")
    searches = record["pattern_searches"]
    print(f"pattern searches that returned every pattern confirmed so far: {searches['returned_all']} of"
          f" {searches['with_a_pattern']}")  # fmt: skip
    print(f"events decided otherwise than on FakeMeko: {record['decided_otherwise']} of {record['events']}")
    print("\nthe memories behind the wave-2 catches, to look up in the portal:")
    for row in found["campaigns"]:
        for memory in (row["this_run"] or {}).get("brought_by", []) if row["wave"] == 2 else []:
            what = memory["pattern_id"] or "a signal"
            print(f"  {row['campaign_id']}: {what}, memory {memory['memory_id']}, turn {memory['turn']}")
    if live:
        print(f"it took {record['minutes']} minutes")
    else:
        print(f"a live run would take about {record['live_minutes']} minutes")
    print(f"\nin the portal: datapacks {' and '.join(record['datapack_names'].values())}")
    print("Exploratory, on a development world: not a result of the study.")
    print(f"written to {record['directory']}")
