"""``rta searchprobe``: why live Meko leaves out the memory that holds every word of a question, asked with
22 searches, or its dry run on FakeMeko (docs/search-probe.md). ``rta.detect.searchprobe`` holds the texts
and the rule, ``rta.detect.searchprobe_live`` asks."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from typing import Any

from rta.commands._outside import add_options, print_calls, print_check


def register(commands: argparse._SubParsersAction) -> None:
    probe = commands.add_parser(
        "searchprobe",
        help="why live Meko leaves out the memory that holds every word of a question: a dry run on FakeMeko,"
        " or once on live Meko (docs/search-probe.md)",
    )
    add_options(probe, "searchprobe", new_datapacks=False)
    probe.set_defaults(handler=_searchprobe)


def _searchprobe(args: argparse.Namespace) -> int:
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
    options = ShowcaseOptions(confirmed=args.live_confirm, portal=dict(args.portal) or None, again=args.again)
    try:
        return asyncio.run(_run(args, settings, options))
    except LiveRunRefused as exc:
        print(f"search probe refused (nothing was spent): {exc}")
        return 2
    except LiveRunFailed as exc:
        where = exc.runs[0]["directory"] if exc.runs else "rta live runs"
        print(f"search probe failed: {exc}. It is not repeated; see {where}")
        return 3


async def _run(args: argparse.Namespace, settings: Any, options: Any) -> int:
    import tempfile
    from pathlib import Path

    from rta.detect import searchprobe_live
    from rta.detect.showcase import check_live, report

    check_live("search probe", settings, options)
    if not (args.check or args.live_confirm):
        _print(await searchprobe_live.rehearse(args.out, options, settings), live=False)
        return 0
    with tempfile.TemporaryDirectory(prefix="rta-searchprobe-") as folder:  # the calls, counted offline
        offline = await searchprobe_live.rehearse(Path(folder), options, settings)
    if args.check:
        lines = report(searchprobe_live.KIND, settings, options, offline["allocation"])
        return print_check(lines, "search probe", offline["live_minutes"])
    record = await searchprobe_live.run_probe(args.out, options, settings, offline["allocation"])
    _print(record, live=True)
    return 0


def _print(record: Mapping[str, Any], *, live: bool) -> None:
    from rta.detect.searchprobe import CAUSES, SHORT

    print_calls(record, live=live)
    for line in record["incomplete"]:
        print(f"  INCOMPLETE: {line}")
    loss = record["loss"]
    print(f"\nthe memory with every word was missing from the first {SHORT}: {loss['topics']} of"
          f" {loss['of']} questions")  # fmt: skip
    print(
        "\nscore (and Meko's cosine similarity) for the question, and with a word more that no memory holds"
    )
    print(f"{'':<14}{'every word':>18}{'one more word':>18}{'best other':>18}{'one more word':>18}")
    for topic in record["topics"]:
        asks = topic["answers"]
        cells = [
            _cell(asks.get(name), kind) for kind in ("full", "best_near") for name in ("question", "extra")
        ]
        print(f"{topic['topic']:<14}" + "".join(f"{cell:>18}" for cell in cells))
    print(f"\n{'possible cause':<45}{'the answers say':<18}{'topics':>8}")
    for cause in CAUSES:
        verdict = record["causes"][cause.name]
        print(f"{cause.says:<45}{verdict['state']:<18}{verdict['topics']:>3} of {verdict['of']}")
    if live and not loss["of"]:
        print("\nNo search for the first 3 had an answer: whether the loss showed is not known.")
    elif live and not loss["topics"]:
        print("\nThe loss did not show here, so these answers do not explain it.")
    if not live:
        print("\nThis is FakeMeko: it shows that the probe runs, and says nothing about Meko.")
        print(f"a live run would take about {record['live_minutes']} minutes")
    print(f"written to {record['directory']}")


def _cell(answer: Mapping[str, Any] | None, kind: str) -> str:
    if answer is None:
        return "no answer"
    row = answer[kind]
    if row is None:
        return "not returned"
    similarity = "" if row["similarity"] is None else f" ({row['similarity']:.3f})"
    return ("?" if row["score"] is None else f"{row['score']:.3f}") + similarity
