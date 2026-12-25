"""``rta exchange``: two detectors that teach each other over Meko, told on one world, or counted on all, both
on FakeMeko; and the story once on live Meko, with its dry run (docs/exchange.md)."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from rta.commands._outside import add_options, print_calls, print_check

KINDS = {
    "normal": "normal worlds: the returning attackers reuse a part of their identifiers",
    "no_reuse": "no reuse: they reuse none",
}
ROWS = {
    "alone": "each detector alone",
    "a_to_b": "one way, A to B",
    "b_to_a": "one way, B to A",
    "exchange": "exchange",
    "plain_list": "the exchange with a plain list for Meko",
    "one_detector": "one detector for both banks",
    "wrong_confirmation": "the exchange with a wrong confirmation",
    "withdrawn": "the same, withdrawn and planted again",
}


def register(commands: argparse._SubParsersAction) -> None:
    exchange = commands.add_parser(
        "exchange",
        help="two detectors that teach each other over Meko and take back what was wrong, on FakeMeko, or"
        " once on live Meko (docs/exchange.md)",
    )
    exchange.add_argument(
        "--memory", choices=("fake", "live"), default="fake",
        help="live: the story as a live run, which stays a dry run on FakeMeko without --live-confirm"
        " (default: fake, the story alone)",
    )  # fmt: skip
    exchange.add_argument(
        "--count", action="store_true", help="count it on all development worlds, instead of one as a story"
    )
    exchange.add_argument(
        "--complete-turns", action="store_true",
        help="with the story: each detector also keeps its whole decisions in Meko, with who taught it, and"
        " the one of point 3 is read back from there",
    )  # fmt: skip
    exchange.add_argument(
        "--review", action="store_true",
        help="whom the story's mistake touched, for each bank, and what to do now; with --count: how often"
        " such a mistake changes an action on all development worlds",
    )  # fmt: skip
    exchange.add_argument(
        "--decide", choices=("advice", "release", "keep"), default=None,
        help="with --review: a person decides one case of the list, as advised or otherwise; the bank signs"
        " it, keeps it in Meko and reads it back",
    )  # fmt: skip
    exchange.add_argument(
        "--world", type=int, choices=(101, 113, 114), default=None,
        help="with --decide: another development world, in which the list advises a release (default: the"
        " story's, 101)",
    )  # fmt: skip
    exchange.add_argument(
        "--processes", type=int, default=None, metavar="N",
        help="with --count: how many worlds to replay at once (default: one per processor core, at most 4)",
    )  # fmt: skip
    exchange.add_argument(
        "--publish", type=Path, default=None, metavar="RUN",
        help="write the public results file and the page's section of the completed live run in this folder;"
        " offline",
    )  # fmt: skip
    exchange.add_argument(
        "--rehearsal", type=Path, default=None, metavar="FOLDER",
        help="with --publish: take a dry run instead, and write into this folder, marked as a rehearsal",
    )  # fmt: skip
    add_options(exchange, "exchange", again="a failed one")
    exchange.set_defaults(handler=_exchange)


def _refusal(args: argparse.Namespace) -> str | None:
    """What does not go together."""
    if args.rehearsal is not None and args.publish is None:
        return "--rehearsal goes with --publish"
    if args.decide is not None and (not args.review or args.count):
        return "--decide goes with --review, without --count"
    if args.world is not None and args.decide is None:
        return "--world goes with --review --decide"
    if args.publish is not None and (
        args.count or args.complete_turns or args.review or args.memory == "live"
    ):
        return "--publish goes alone, or with --rehearsal"
    if args.review and args.complete_turns:
        return "--review reads the complete turns itself: give it without --complete-turns"
    if args.memory == "live":
        if args.count or args.complete_turns or args.review:
            return "--memory live runs the story, with complete turns: give it without --count and the like"
        if args.check and args.live_confirm:
            return "--check only looks; give it without --live-confirm"
        return None
    if args.check or args.live_confirm or args.portal or args.again or args.datapacks is not None:
        return "--check, --live-confirm, --datapacks, --portal and --again go with --memory live"
    return None


def _exchange(args: argparse.Namespace) -> int:
    if refusal := _refusal(args):
        print(refusal)
        return 2
    if args.publish is not None:
        return _publish(args)
    if args.memory == "live":
        return _live(args)
    if args.count:
        if args.complete_turns:
            print("--complete-turns goes with the story, not with --count")
            return 2
        return _count(args)
    if args.review:
        return _review() if args.decide is None else _decide(args)
    from rta.detect import exchange_story as story

    print(f"world {story.SEED}, no reuse; two banks, two detectors, a process for each", flush=True)
    more: list[str] = []
    if args.complete_turns:
        told, processes, kept = story.run_whole()
        more = ["", *story.kept_lines(kept)]
    else:
        told, processes = story.run()
    print(
        "the two processes: " + ", ".join(f"{story.BANKS[name]} {pid}" for name, pid in processes.items())
        + ". They share only Meko (here FakeMeko, over a local pipe).\n"
    )  # fmt: skip
    print("\n".join([*story.lines(told), *more]))
    print("\nOne chosen development world, with rules agents. What it brings on all: docs/exchange.md")
    return 0


def _live(args: argparse.Namespace) -> int:
    import asyncio

    from rta.commands import settings_or_report
    from rta.detect.live import LiveRunFailed
    from rta.detect.live_log import LiveRunRefused
    from rta.detect.showcase import ShowcaseOptions

    settings = settings_or_report()
    if settings is None:
        return 2
    options = ShowcaseOptions(
        confirmed=args.live_confirm, datapacks=args.datapacks, portal=dict(args.portal) or None,
        again=args.again,
    )  # fmt: skip
    try:
        return asyncio.run(_run(args, settings, options))
    except LiveRunRefused as exc:
        print(f"exchange run refused (nothing was spent): {exc}")
        return 2
    except LiveRunFailed as exc:
        where = exc.runs[0]["directory"] if exc.runs else "rta live runs"
        print(f"exchange run failed: {exc}. It is not repeated; what it did is in {where}")
        return 3


async def _run(args: argparse.Namespace, settings: Any, options: Any) -> int:
    import tempfile

    from rta.detect.exchange_live import LIVE, run_exchange
    from rta.detect.showcase import report

    if not (args.check or args.live_confirm):
        record = await run_exchange(args.out, options, settings, dry_out=args.out)
        _print_run(record, live=False)
        _print_january(record["january"])
        return 0
    with tempfile.TemporaryDirectory(prefix="rta-exchange-") as folder:  # the calls, counted offline
        record = await run_exchange(args.out, options, settings, dry_out=Path(folder))
    if args.live_confirm:
        _print_run(record, live=True)
        return 0
    lines = report(LIVE, settings, options, record["allocation"])
    return print_check(lines, "exchange run", record["live_minutes"])


def _print_run(record: Mapping[str, Any], *, live: bool) -> None:
    from rta.detect.exchange_publish import seconds
    from rta.detect.noreuse import CUTOFF

    print_calls(record, live=live)
    for line in record["incomplete"]:
        print(f"  INCOMPLETE: {line}")
    block = record["block"]
    print(f"\nworld {record['seed']}, no reuse, up to {record['until']}: {record['processes']} processes")
    print(
        f"{block['event_id']} of {block['case_id']}: {block['action']} at {block['score']} (cutoff"
        f" {CUTOFF}); {block['alone']} if each bank has a Meko of its own (offline)"
    )
    for one in block["brought_by"]:
        print(f"  it counts {one['pattern']}, signed by {one['signed_by']}: memory {one['memory_id']}")
    if taken := record["withdrawal"]:
        print(f"{taken['by']} took back a pattern: memory {taken['memory_id']}")
    for name, row in record["after"].items():
        print(f"  after that {name} got it or its copy back in {row['updates']} case updates,"
              f" and counted it in {row['counted']}")  # fmt: skip
    print("\nseconds from a write until it shows up" + ("" if live else " (FakeMeko: at once)"))
    print(f"{'':<22}{'in a listing':<34}in a search")
    for row in record["delays"]:
        print(f"{row['what']:<22}{seconds(row['listed']):<34}{seconds(row.get('found'))}")
    changed = (f"{who} {n} of {record['events'][who]}" for who, n in record["decided_otherwise"].items())
    print(f"\nevents decided otherwise than in the dry run: {', '.join(changed)}")
    if live:
        print(f"it took {record['minutes']} minutes")
    else:
        print(f"a live run would take about {record['live_minutes']} minutes")
    print(f"in the portal: datapacks {', '.join(record['datapack_names'].values())}")
    print("One chosen development world with rules agents: not a result of the study.")
    print(f"written to {record['directory']}")


def _print_january(rows: Any) -> None:
    print("\ndoes January hold it beside the live replication and its two repeats?")
    print(f"{'quota bucket':<16}{'at most':>9}{'monthly cap':>13}{'kept':>8}{'left':>8}")
    for row in rows:
        print(f"{row['bucket']:<16}{row['most']:>9}{row['cap']:>13}{row['january']:>8}{row['left']:>8}"
              f"  {'fits' if row['fits'] else 'DOES NOT FIT'}")  # fmt: skip
    print("By the caps alone. What this month's ledger still holds: --check")


def _publish(args: argparse.Namespace) -> int:
    from rta.detect.exchange_publish import publish
    from rta.detect.publish_live import Refused

    docs = Path(__file__).resolve().parents[2] / "docs"
    try:
        done = publish(args.publish, docs, args.rehearsal)
    except Refused as exc:
        print(f"not published, and nothing was written: {exc}")
        return 2
    for line in done.public["incomplete"]:
        print(f"INCOMPLETE: {line}")
    print(f"written: {done.results}\nwritten: {done.page}")
    if args.rehearsal is None:
        print("next: read both, and open a PR")
    else:
        print("a rehearsal on FakeMeko: never publish these files")
    return 0


def _review() -> int:
    from rta.detect import exchange_review_run as review
    from rta.detect import exchange_story as story

    print(f"world {story.SEED}, no reuse; each bank reads its own decision turns from Meko (here FakeMeko)\n")
    print("\n".join(review.lines(review.run())))
    print("\nOne chosen development world, with rules agents. How often it matters: docs/exchange.md")
    return 0


def _decide(args: argparse.Namespace) -> int:
    from rta.detect import exchange_decision_run as decision

    seed = args.world or decision.SEED
    print(f"world {seed}, no reuse; each bank reads its own decision turns from Meko (here FakeMeko)\n")
    print("\n".join(decision.lines(*decision.run(seed, args.decide))))
    print("\nOne chosen development world, with rules agents: docs/exchange.md")
    return 0


def _count(args: argparse.Namespace) -> int:
    import os

    from rta.detect import exchange_count, exchange_review_run
    from rta.detect.noreuse import SEEDS
    from rta.world.generator import dumps_json

    processes = args.processes if args.processes is not None else min(4, os.cpu_count() or 1)
    if processes < 1:
        print("--processes needs at least 1")
        return 2
    ways, module = ("two", exchange_review_run) if args.review else ("eight", exchange_count)
    print(f"replaying {len(SEEDS)} development worlds of two kinds in {ways} ways ...", flush=True)
    counted = module.study(processes=processes)
    path = args.out / ("exchange-review.json" if args.review else "exchange.json")
    args.out.mkdir(parents=True, exist_ok=True)
    path.write_bytes(dumps_json(counted))
    (_print_review if args.review else _print)(counted)
    print(f"written to {path}")
    return 0


def _print_review(counted: Mapping[str, Any]) -> None:
    for kind, words in KINDS.items():
        n = counted["kinds"][kind]["total"]
        same = n["decisions"] - n["decisions_other_than_without_the_mistake"]
        print(
            f"\n{words}\n{n['with_a_mistake']} of {n['worlds']} worlds have a mistake. It counted in"
            f" {n['cases']} cases of {n['with_a_case_touched']} worlds, and changed what {n['cases_changed']}"
            f" of them come to, in {n['with_an_action_changed']} worlds"
            f" ({n['genuine_cases_changed']} of genuine customers).\nThe bank's own analyst had confirmed"
            f" {n['cases_confirmed']} of the cases. The list advises to change {n['changes_advised']}, in"
            f" {n['with_a_change_advised']} worlds ({n['genuine_changes_advised']} of genuine customers)."
            f"\n{same} of {n['decisions']} scores"
            " without the pattern are those of the replay in which nobody made the mistake."
        )
    print("\nExploratory, on development worlds with rules agents and FakeMeko: not a result of the study.")


def _print(counted: Mapping[str, Any]) -> None:
    for kind, words in KINDS.items():
        total = counted["kinds"][kind]["total"]
        caught = f"caught of {total['campaigns']}"
        flagged = f"genuine flagged of {total['genuine_customers']}"
        print(f"\n{words}\n{'':<40}{caught:>15}{flagged:>28}")
        for row, name in ROWS.items():
            print(f"{name:<40}{total['caught'][row]:>15}{total['genuine_flagged'][row]:>28}")
        wrong = total["wrong_confirmation"]
        after = wrong["genuine_flagged_after"]
        print(
            f"a wrong confirmation in {wrong['worlds']} worlds; genuine customers flagged after the time of"
            f" its withdrawal: {after['exchange']} without it, {after['wrong_confirmation']} if it stands,"
            f" {after['withdrawn']} if it is withdrawn"
        )
    if found := counted["example"]:
        print(f"\nexample: world {found['seed']}, {found['kind']}, campaign {found['campaign_id']}")
    print("\nExploratory, on development worlds with rules agents and FakeMeko: not a result of the study.")
