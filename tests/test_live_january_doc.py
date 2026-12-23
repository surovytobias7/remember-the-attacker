"""The commands of the January runbook, docs/live-january.md, are commands this ``rta`` takes, with
the freeze record's costs: a mistyped or outdated option would be found on the day of a run."""

from __future__ import annotations

import argparse
import re
import shlex
from pathlib import Path

from rta.commands import register_all
from rta.detect.live import RUN_BUCKETS
from rta.freeze import REPEAT_ALLOCATIONS, load_record

ROOT = Path(__file__).parents[1]
TEXT = (ROOT / "docs" / "live-january.md").read_text("utf-8")
RECORD = ROOT / "rta" / "tuning-freeze.json"
OPTIONS = [f"--cost={bucket}=1" for bucket in RUN_BUCKETS] + [
    f"--portal={bucket}=0" for bucket in RUN_BUCKETS
]


def commands(text: str) -> list[list[str]]:
    """Every ``rta`` command of a page, in its blocks and its tables, without ``rta``. A shell variable of
    one capital word has the value that the page gives it, and ``$(tail -n 1 …)`` the options that
    ``rta budget reconcile`` prints."""
    blocks = "\n".join(re.findall(r"^ *```sh\n(.*?)^ *```", text, re.DOTALL | re.MULTILINE))
    lines = [re.sub(r"\s#.*", "", line) for line in re.sub(r"\\\n\s*", " ", blocks).splitlines()]
    lines += re.findall(r"`((?:RTA_\w+=\w+ )*uv run rta [^`]*)`", text)
    found = [match[1] for line in lines if (match := re.search(r'(?:uv run rta|/rta") (.*)', line))]
    given = dict(re.findall(r"\b([A-Z]+)=(\d+)\b", "\n".join(lines)))
    found = [re.sub(r"\$([A-Z]+)\b", lambda name: given.get(name[1], name[0]), line) for line in found]
    found = [re.sub(r"\$\(tail -n 1 [^)]*\)", "<options>", line).split(" | ")[0] for line in found]
    filled = [command.replace("<options>", " ".join(OPTIONS)) for command in found]
    return [shlex.split(re.sub(r"<[^>]*>", "1", command)) for command in filled]


def parsed(text: str = TEXT) -> list[argparse.Namespace]:
    parser = argparse.ArgumentParser(prog="rta")
    register_all(parser.add_subparsers(dest="command", required=True))
    return [parser.parse_args(argv) for argv in commands(text)]


def test_every_command_of_the_runbook_is_one_rta_takes():
    given = parsed()  # an option rta does not have ends the parser
    assert {args.command for args in given} >= {"agreement", "budget", "live", "model", "run", "usage"}
    (run,) = [args for args in given if args.command == "run"]
    assert (run.seed, run.memory, run.agents, run.live_confirm) == (3, "patterns", "model", True)
    assert run.live_rerun is None
    assert run.cutoff is None  # read from the freeze record


def test_the_reservation_is_the_freeze_record_s():
    record = load_record(RECORD)
    assert record is not None
    assert record.live_replication is not None
    (reserve,) = [args for args in parsed() if args.command == "live" and hasattr(args, "repeats")]
    assert reserve.month == record.named_month
    assert reserve.worlds == len(record.live_replication.seeds)
    assert reserve.repeats == REPEAT_ALLOCATIONS
    assert dict(item.split("=") for item in reserve.cost) == {
        bucket: str(record.costs[bucket].cost) for bucket in RUN_BUCKETS
    }


def test_the_steps_of_the_day_fit_together():
    """A world is never started without the check that makes new datapacks, and the run takes its options from
    the file that the reconciliation just before it wrote."""
    day = TEXT.split("\n## On the day\n", 1)[1].split("\n## ", 1)[0]
    given = parsed(day)
    assert [args.command for args in given] == ["live", "live", "budget", "run", "live"]
    check, reconcile, run = given[1:4]
    assert (check.seed, check.connect, check.try_datapacks) == (3, True, True)
    assert (reconcile.worlds_done, reconcile.repeats_used) == (0, 0)
    assert (reconcile.out.as_posix(), run.out.as_posix()) == ("$RUNS/reconcile-3-1.json", "$RUNS")
    assert f'RUNS="$PWD/{check.out.as_posix()}"' in day  # the folder that the check tried
    written, read = re.search(r"\| tee (\S+)", day), re.search(r"\$\(tail -n 1 (\S+)\)", day)
    assert written is not None
    assert read is not None
    assert written[1] == read[1]


def test_the_page_names_every_place_that_calls_the_replication_planned():
    """ "What to publish" lists them, so none is left behind after the runs."""
    listed = TEXT.split("still call the replication planned:", 1)[1].split("\n4. ", 1)[0]
    apart = {"protocol-changes", "research"}
    files = [path for kind in ("docs/**/*.md", "rta/**/*.py") for path in ROOT.glob(kind)
             if path.parent.name not in apart]  # fmt: skip
    says = re.compile(r"lanned for January|Planned, not run yet: a \[live replication\]")
    planned = {path.relative_to(ROOT).as_posix() for path in [*files, ROOT / "README.md"]
               if says.search(" ".join(path.read_text("utf-8").split()))}  # fmt: skip
    planned.discard("docs/live-january.md")
    assert planned
    assert not {name for name in planned if name.removeprefix("docs/") not in listed}
