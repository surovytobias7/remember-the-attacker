"""``rta decision``: print a decision from the turn that Meko stored, and from nothing else
(``rta.detect.decision_record``, docs/live-showcase.md). It reads saved files and calls nothing."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    decision = commands.add_parser(
        "decision",
        help="print a decision from its stored Meko turn alone (a saved conversation_get answer)",
    )
    decision.add_argument(
        "files", type=Path, nargs="+", metavar="FILE",
        help="JSON saved from Meko: conversation_get with include_messages=true, or one of its messages",
    )  # fmt: skip
    decision.add_argument("--event", help="only the turn of this event, for example ev-01299")
    decision.add_argument("--case", help="only the turns of this case, for example case-0046")
    decision.add_argument(
        "--trace", type=Path,
        help="the run's own trace.jsonl: also say whether every turn holds the same decision",
    )  # fmt: skip
    decision.set_defaults(handler=_decision)


def _decision(args: argparse.Namespace) -> int:
    from rta.detect.decision_record import NotADecision, differences, look_at, messages, read_turn, render

    try:
        turns = [m for path in args.files for m in messages(json.loads(path.read_text("utf-8")))]
        found, thin = [], None
        for message in turns:
            try:
                found.append(read_turn(message))
            except NotADecision as exc:
                thin = exc
        if thin is not None and not found:
            raise thin
        without = len(turns) - len(found)
        lines = [] if args.trace is None else args.trace.read_text("utf-8").splitlines()
        trace = {(line["case_id"], line["event_id"]): line for line in map(json.loads, lines)}
    except NotADecision as exc:
        print(f"cannot be read: {exc}")
        return 2
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"cannot be read: {type(exc).__name__}")
        return 2
    found = [d for d in found if args.event in (None, d["event_id"]) and args.case in (None, d["case_id"])]
    if not found:
        print("no such turn in what was read")
        return 2
    if len(found) > 1:
        for d in found:
            print(f"{d['case_id']} {d['event_id']}: {d['action']} at score {d['score']}")
        print(f"{len(found)} turns; --event shows one of them")
    else:
        print(render(found[0]))
        print("\nFor the analyst:")
        for step in look_at(found[0]):
            print(f"- {step.removeprefix('Analyst: ')}")
    if without:
        print(f"\nnot read: {without} of {len(turns)} turns, for example: {thin}")
    if args.trace is None:
        return 0
    other = 0
    print()
    for d in found:
        line = trace.get((d["case_id"], d["event_id"]))
        try:
            fields = ["not in the trace"] if line is None else differences(d, line)
        except NotADecision as exc:
            print(f"cannot be compared: {exc}")
            return 2
        if fields:
            other += 1
            print(f"differs from the trace: {d['case_id']} {d['event_id']}: {', '.join(fields)}")
    print(f"turns that hold the same decision as the run's own trace: {len(found) - other} of {len(found)}")
    whole = args.event is None and args.case is None
    return 1 if other or (whole and without) else 0
