"""``rta secondlive``: a second detector that learns only through Meko, on live Meko once, and its dry run on
FakeMeko (docs/live-second-detector.md). ``rta.detect.second_live`` does the work."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from typing import Any

from rta.commands._outside import add_options, print_calls, print_check

NO_DATAPACKS = 4  # the exit code of a start that got no new datapacks


def register(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "secondlive",
        help="two detectors that share only Meko: a dry run on FakeMeko, or one run on live Meko"
        " (docs/live-second-detector.md)",
    )
    add_options(parser, "second", again="a run that failed after its first metered call")
    parser.set_defaults(handler=_secondlive)


def _secondlive(args: argparse.Namespace) -> int:
    import asyncio

    from rta.commands import settings_or_report
    from rta.detect.live import LiveRunFailed
    from rta.detect.live_log import LiveRunRefused
    from rta.detect.second_live import without_datapacks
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
        print(f"second run refused (nothing was spent): {exc}")
        return 2
    except LiveRunFailed as exc:
        if exc.runs and without_datapacks(exc.runs[0]):
            made = sum(pack is not None for pack in exc.runs[0]["datapacks"].values())
            print(f"second run ended before its first metered call: {exc}. Nothing was spent.")
            print("Start it again with the same command, without --again; count the datapacks first"
                  f" (this start made {made}).")  # fmt: skip
            return NO_DATAPACKS
        where = exc.runs[0]["directory"] if exc.runs else "rta live runs"
        print(f"second run failed: {exc}. It is not repeated; see {where}")
        return 3


async def _run(args: argparse.Namespace, settings: Any, options: Any) -> int:
    import tempfile
    from pathlib import Path

    from rta.detect import live, second_live
    from rta.detect.showcase import report

    if not (args.check or args.live_confirm):
        record = await second_live.run_second(args.out, options, settings, dry_out=args.out)
        _print_run(record, live=False)
        _print_december(record["december"])
        return 0
    with tempfile.TemporaryDirectory(prefix="rta-second-") as folder:  # the calls, counted offline
        record = await second_live.run_second(args.out, options, settings, dry_out=Path(folder))
    if args.live_confirm:
        _print_run(record, live=True)
        return 0
    options = second_live.restarted(options, live._Backend(settings, None).log())
    lines = report(second_live.KIND, settings, options, record["allocation"])
    return print_check(lines, "second run", record["live_minutes"])


def _print_run(record: Mapping[str, Any], *, live: bool) -> None:
    print_calls(record, live=live)
    for line in record["incomplete"]:
        print(f"  INCOMPLETE: {line}")
    here = "live Meko" if live else "this run"
    names = {
        "one_detector": "one detector that ran all the time",
        "without_meko": "(a) detector 2 without Meko",
        "no_rebuild": "(c) with Meko, no rebuild",
        "rebuild": "(b) with Meko and the rebuild",
        "this_run": f"(b) on {here}",
    }
    found = record["comparison"]
    campaigns = found["campaigns"]
    print(f"\nworld {record['seed']}, no reuse, after the handover. All rows but the last: offline, FakeMeko")
    print(
        f"{'':<38}{f'caught of {len(campaigns)}':>12}{f'genuine flagged of {found["genuine_customers"]}':>28}"
    )
    for row, name in names.items():
        caught = sum(c[row] is not None for c in campaigns)
        print(f"{name:<38}{caught:>12}{found['genuine_flagged'][row]:>28}")
    for catch in record["catches"]:
        scores = catch["scores"]
        print(f"\n{catch['campaign_id']} ({catch['playbook']}), {catch['event_id']} of {catch['case_id']}:"
              f" {catch['action']} at {catch['score']}; {scores['no_rebuild']} without the rebuild,"
              f" {scores['without_meko']} without Meko")  # fmt: skip
        for who in catch["brought_by"]:
            print(f"  {who['confirmed_by']['feed_id']}, signed by {who['confirmed_by']['run']}:"
                  f" memory {who['memory_id']}, turn {who['turn']}")  # fmt: skip
        if turn := catch["turn"]:
            print(f"  open the turn of {turn['event_id']} in the conversation {turn['conversation']}")
    _print_returned(record, live=live)
    _print_planted(record["planted"])
    events = record["events"]
    changed = (f"{who} {n} of {events[who]}" for who, n in record["decided_otherwise"].items())
    print(f"\nevents decided otherwise than in the dry run: {', '.join(changed)}")
    if live:
        print(f"it took {record['minutes']} minutes")
    else:
        print(f"a live run would take about {record['live_minutes']} minutes")
    print(f"\nin the portal: datapacks {' and '.join(record['datapack_names'].values())}")
    print("Exploratory, on a development world: not a result of the study.")
    print(f"written to {record['directory']}")


def _print_returned(record: Mapping[str, Any], *, live: bool) -> None:
    from rta.detect.second_live import FIRST, NEITHER, OWN

    print("\nwhat came back to detector 2, which never stored a pattern:")
    for where, back in (("live Meko", "returned"), ("FakeMeko", "returned_on_fakemeko")):
        if where == "live Meko" and not live:
            continue
        back = record[back]
        first, signals = back["first_search_of_signals"], back["signals"]
        accepted = [m for m in back["first_search_of_patterns"] if m["confirmed_by"]]
        lines = (
            f"its first two searches, before it stored anything: {first.get(FIRST, 0)} signals and"
            f" {len(accepted)} signed patterns of detector 1",
            f"all {back['pattern_searches']} pattern searches: every one of the {back['patterns_confirmed']}"
            f" patterns {back['with_every_pattern']} times, none {back['with_none']} times;"
            f" rejected: {_counts(back['rejected'])}",
            f"signals: {signals.get(FIRST, 0)} of detector 1, {signals.get(OWN, 0)} its own,"
            f" {signals.get(NEITHER, 0)} {NEITHER}",
        )
        for line in lines:
            print(f"  {where}, {line}")


def _print_planted(planted: Mapping[str, Any]) -> None:
    if "error" in planted:
        return  # among the INCOMPLETE lines
    print(f"\nthe planted, unsigned pattern (memory {planted['memory_id']}), aimed at genuine customer"
          f" {planted['customer']}:")  # fmt: skip
    print(f"  it came back in {planted['came_back']} of detector 3's {planted['searches']} searches:"
          f" {_counts(planted['verdicts'])}")  # fmt: skip
    print("  one more search, with a place for every pattern: "
          + ", ".join(f"{'the planted one' if row['planted'] else row['pattern_id']} {row['verdict']}"
                      for row in planted["last_search"]))  # fmt: skip
    print(f"  the customer scores {planted['score']}, {'flagged' if planted['flagged'] else 'not flagged'};"
          f" had one of our detectors signed it, {planted['score_if_signed']} (offline)")  # fmt: skip


def _counts(counts: Mapping[str, int]) -> str:
    return ", ".join(f"{what} {n}" for what, n in counts.items()) or "none"


def _print_december(plan: Mapping[str, Any]) -> None:
    print("\ndoes December hold it? Memory / context searches, by what was left on 23 December 2026")
    print(f"{'run':<18}{'left before':>14}{'needed to start':>18}{'counted':>12}")
    for row in plan["runs"]:
        left, needed, count = (" / ".join(map(str, row[key].values())) for key in ("left", "needed", "count"))
        print(
            f"{row['run']:<18}{left:>14}{needed:>18}{count:>12}  {'fits' if row['fits'] else 'DOES NOT FIT'}"
        )
    this = plan["this_needs"]
    print(f"Under {plan['both_need']['context_search']} context searches left before this run, the library"
          f" gives way. Under {this['memory_search']} memory or {this['context_search']} context searches"
          " this run is refused, and the library can still run.")  # fmt: skip
