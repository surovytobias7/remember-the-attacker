"""``rta walkthrough``: render trace walkthroughs of chosen cases from existing run outputs."""

from __future__ import annotations

import argparse
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    walk = commands.add_parser(
        "walkthrough",
        help="render Markdown trace walkthroughs of chosen cases from run output directories",
    )
    walk.add_argument(
        "runs", type=Path, nargs="+",
        help="run output directories of one world (rta run, rta demo or a model run); the first "
        "memory-on run without poisoning is the primary run, a memory-off run is compared with it, "
        "and arm D (and D-naive) runs give the poisoning walkthrough",
    )  # fmt: skip
    walk.add_argument(
        "--pick", choices=("showcase",), default=None,
        help="showcase (the default without --case): a case caught earlier thanks to a confirmed "
        "attack, recalled by its steps or remembered by an exact identifier (earlier is checked only "
        "when a memory-off run is given), a genuine customer blocked, held or stepped up, and a "
        "poisoning attempt under arm D's governance if its run is given, else a cross-channel case",
    )  # fmt: skip
    walk.add_argument(
        "--case", action="append", default=[], metavar="[RUN_ID:]CASE_ID",
        help="a case to walk through (repeatable); without a run id, in the primary run",
    )  # fmt: skip
    walk.add_argument(
        "--missed-wave-3", action="store_true",
        help="add a new attack that memory missed: the first wave-3 campaign, by id, that the primary "
        "run flagged neither before nor at the harm and searched Meko on; only for a reported world "
        "that the tuning freeze record unlocks (wave 3 is held out everywhere else)",
    )  # fmt: skip
    walk.add_argument(
        "--world", type=Path, default=None,
        help="the world directory, for a run that has none of its own (a model run); it must hold the "
        "events the run decided",
    )  # fmt: skip
    walk.add_argument(
        "--out", type=Path, default=None,
        help="output file (default data/generated/walkthroughs/<primary run id>.md, ignored by git)",
    )  # fmt: skip
    walk.set_defaults(handler=_walkthrough)


def _walkthrough(args: argparse.Namespace) -> int:
    from rta.detect.walkthrough import (
        WalkthroughError,
        load_run,
        pick_cases,
        pick_missed_wave_3,
        pick_showcase,
        roles,
        write,
    )

    try:
        runs = [load_run(directory, args.world) for directory in args.runs]
        picks = []
        if args.pick == "showcase" or not args.case:
            picks += pick_showcase(runs)
        picks += pick_cases(runs, args.case)
        role = roles(runs)
        primary = role["primary"]
        if args.missed_wave_3:
            # Loaded a second time, with wave 3: the other walkthroughs keep it held out.
            directory = {r.run_id: d for r, d in zip(runs, args.runs, strict=True)}
            on, off = (
                load_run(directory[r.run_id], args.world, wave_3=True) if r is not None else None
                for r in (primary, role["off"])
            )
            picks.append(pick_missed_wave_3(on, off))
        name = primary.run_id if primary is not None else "walkthroughs"
        out = args.out or Path("data/generated/walkthroughs") / f"{name}.md"
        write(runs, picks, out)
    except (WalkthroughError, OSError, ValueError, KeyError) as exc:
        print(f"rta walkthrough: {exc}")
        return 2
    if len(picks) < 3:
        # Challenge 3 asks for at least three walkthroughs.
        print(
            f"rta walkthrough: warning: only {len(picks)} walkthrough(s); Challenge 3 asks for at least "
            "three (give a memory-on run, a memory-off run and an arm D run, or add --case)"
        )
    print(f"{len(picks)} walkthroughs written to {out}")
    return 0
