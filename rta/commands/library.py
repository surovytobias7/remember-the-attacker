"""``rta library``: how often a pattern search over 60 patterns still finds one that code accepts, counted
on FakeMeko, and the same library once on live Meko (docs/pattern-library.md). ``rta.detect.library`` and
``rta.detect.library_live`` do the work."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from typing import Any

from rta.commands._outside import add_options, print_calls, print_check


def register(commands: argparse._SubParsersAction) -> None:
    library = commands.add_parser(
        "library",
        help="the pattern search over a library larger than its limit: counted on FakeMeko with a dry run"
        " of the live run, or once on live Meko (docs/pattern-library.md)",
    )
    add_options(library, "library")
    library.add_argument(
        "--extra-word", action="store_true",
        help="ask each question with one more word that no pattern holds, and none twice: a live run of its"
        " own, or its dry run (docs/library-ranking.md)",
    )  # fmt: skip
    library.set_defaults(handler=_library)


def _library(args: argparse.Namespace) -> int:
    import asyncio

    from rta.commands import settings_or_report
    from rta.detect.live import LiveRunFailed
    from rta.detect.live_log import LiveRunRefused
    from rta.detect.showcase import ShowcaseOptions, check_live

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
        check_live("library run", settings, options)  # before the worlds are read
        return asyncio.run(_run(args, settings, options))
    except LiveRunRefused as exc:
        print(f"library run refused (nothing was spent): {exc}")
        return 2
    except LiveRunFailed as exc:
        where = exc.runs[0]["directory"] if exc.runs else "rta live runs"
        print(f"library run failed: {exc}. It is not repeated; see {where}")
        return 3


async def _run(args: argparse.Namespace, settings: Any, options: Any) -> int:
    import tempfile
    from pathlib import Path

    from rta.detect import library, library_live
    from rta.detect.showcase import report
    from rta.world.generator import dumps_json

    print(f"reading the {len(library.SEEDS)} development worlds ...", flush=True)
    worlds = [await library.read_world(seed) for seed in library.SEEDS]
    plan = library_live.plan_of(worlds, extra_word=args.extra_word)
    if args.extra_word and not (args.check or args.live_confirm):
        _print_run(await library_live.rehearse(plan, args.out, options, settings), live=False)
        return 0
    if not (args.check or args.live_confirm):
        counted = await library.study(worlds, library.SIZES)
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "offline.json").write_bytes(dumps_json(counted))
        _print_study(counted, library.seconds_per_check(worlds))
        print(f"written to {args.out / 'offline.json'}\n\nthe live run's path, dry:")
        record = await library_live.rehearse(plan, args.out, options, settings)
        _print_run(record, live=False)
        return 0
    with tempfile.TemporaryDirectory(prefix="rta-library-") as folder:  # the calls, counted offline
        offline = await library_live.rehearse(plan, Path(folder), options, settings)
    if args.check:
        lines = report(plan.kind, settings, options, offline["allocation"])
        return print_check(lines, "library run", offline["live_minutes"])
    record = await library_live.run_library(plan, args.out, options, settings, offline["allocation"])
    _print_run(record, live=True)
    return 0


def _print_study(counted: Mapping[str, Any], seconds: float) -> None:
    print(
        f"{counted['updates_asked']} case updates that accepted a pattern in their own world,"
        f" {counted['different_queries_asked']} different queries;"
        f" {counted['patterns']} patterns with {counted['different_texts']} different texts\n"
    )
    print(f"{'patterns':<9}{'top 3 holds an accepted one':>28}{'first':>7}{'cases':>12}{'random 3':>10}"
          f"{'accepted':>10}{'own crew':>12}")  # fmt: skip
    for size, row in counted["sizes"].items():
        print(
            f"{size:<9}{_of(row['hit_at_3']['updates']):>28}{row['rank']['updates']['1']:>7}"
            f"{_of(row['hit_at_3']['cases']):>12}{row['random_pick']['updates']:>10}"
            f"{row['accepted_patterns_mean']:>10}{_of(row['own_crew']['updates']):>12}"
        )
    size, orders = counted["patterns"], counted["shuffled_orders"]
    span = {name: f"{least} to {most}" for name, (least, most) in
            ((name, orders[name]) for name in ("hit_at_3", "rank_1", "own_crew"))}  # fmt: skip
    print(
        f"\n{size} patterns written in {orders['orders']} random orders: top 3 {span['hit_at_3']}, first"
        f" {span['rank_1']}, own crew {span['own_crew']}"
    )
    print(
        f"\nno search at all: one check takes {1e6 * seconds:.0f} microseconds here, all {size} patterns"
        f" {1000 * seconds * size:.1f} ms"
    )


def _of(count: Mapping[str, int]) -> str:
    return f"{count['found']} of {count['of']}"


def _print_run(record: Mapping[str, Any], *, live: bool) -> None:
    print_calls(record, live=live)
    asked, updates, answers = record["asked"], record["updates"], record["answers"]
    here = "live Meko" if live else "this run"
    print(f"\n{record['library']['patterns']} patterns stored, {asked['answered']} of {asked['texts']}"
          f" queries answered, for {updates['covered']} of {updates['of']} updates")  # fmt: skip
    for line in record["incomplete"]:
        print(f"  INCOMPLETE: {line}")
    print(f"\n{'':<53}{here:>12}{'FakeMeko':>12}")
    ours, fake = record["this_run"], record["fakemeko"]
    for name, key in (
        ("top 3 holds an accepted pattern", "hit_at_3"),
        ("top 3 holds the own crew's accepted pattern", "own_crew"),
        ("first accepted one has the same playbook", "right_playbook"),
    ):
        for unit in ("updates", "cases"):
            print(f"{f'{name}, {unit}':<53}{_of(ours[key][unit]):>12}{_of(fake[key][unit]):>12}")
    for n in ("1", "2", "3"):
        print(f"{f'first accepted one at rank {n}, updates':<53}{ours['rank']['updates'][n]:>12}"
              f"{fake['rank']['updates'][n]:>12}")  # fmt: skip
    print(f"{'three at random would do, updates':<53}{ours['random_pick']['updates']:>12}"
          f"{fake['random_pick']['updates']:>12}")  # fmt: skip
    print(f"\nqueries with fewer than three patterns: {answers['fewer_than_three']}")
    print(f"hits that are no pattern of the library: {answers['hits_outside_the_library']}")
    for name, key in (("patterns", "same_patterns_as_fakemeko"), ("texts", "same_texts_as_fakemeko")):
        shared = ", ".join(f"{n} of 3: {count}" for n, count in answers[key].items())
        print(f"queries by {name} shared with FakeMeko: {shared}")
    print(f"asked again: {asked['repeated']}, the same answer {answers['repeats_the_same']}, the same"
          f" patterns in any order {answers['repeats_the_same_in_any_order']}")  # fmt: skip
    if "extra_word" in record:
        extra = record["extra_word"]
        print(f"each question had one more word, {extra['word']!r}; memories in the answers that hold it:"
              f" {extra['memories_with_it']}")  # fmt: skip
        if live:
            print(
                f"by the rule of docs/library-ranking.md, the extra word: {extra['reading'] or 'cannot tell'}"
            )
    if live:
        print(f"it took {record['minutes']} minutes")
    else:
        print(f"a live run would take about {record['live_minutes']} minutes")
    print(f"\nin the portal: datapack {record['datapack_names']['patterns']}")
    print("Exploratory, on development worlds: not a result of the study.")
    print(f"written to {record['directory']}")
