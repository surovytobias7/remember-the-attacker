"""docs/live-showcase.md: its commands are commands this ``rta`` takes, and its numbers are the dry run's."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

import rta
from rta.config import Settings
from rta.detect import showcase
from rta.freeze import load_record
from rta.memory.ledger import MONTHLY_CAPS
from tests.test_live_january_doc import parsed

TEXT = (Path(__file__).parents[1] / "docs" / "live-showcase.md").read_text("utf-8")


def test_every_command_of_the_page_is_one_rta_takes():
    given = parsed(TEXT)  # an option rta does not have ends the parser
    assert {args.command for args in given} == {"live", "run", "showcase", "store"}
    showcases = [args for args in given if args.command == "showcase"]
    assert [(args.check, args.live_confirm) for args in showcases] == [
        (False, False), (True, False), (False, True),
    ]  # fmt: skip
    assert "\nRTA_MEKO_MODE=live uv run rta showcase --check" in TEXT  # else its first line says NO
    assert {args.seed for args in showcases} == {showcase.SEED}
    assert {args.seed for args in given if args.command == "run"} == {0}  # all the event store takes


def test_its_numbers_are_the_dry_run_s(monkeypatch, tmp_path):
    record = load_record(Path(rta.__file__).with_name("tuning-freeze.json"))
    monkeypatch.setattr(showcase, "load_record", lambda: record)
    # As on the server: the memory counts are not metered (docs/live-day.md, step 3).
    monkeypatch.setenv("RTA_MEKO_METER_DATAPACK_DESCRIBE", "false")
    monkeypatch.setenv("RTA_MEKO_METER_MEMORY_GET_ALL", "false")

    def dry_run(gaps: bool) -> dict:
        options = showcase.ShowcaseOptions(gaps=gaps)
        return asyncio.run(showcase.rehearse(showcase.SEED, tmp_path / str(gaps), options, Settings()))

    run = dry_run(True)
    rows = re.findall(r"^\| `(\w+)` \| ([\d,]+) \| ([\d,]+) \| ([\d,]+) \|$", TEXT, re.MULTILINE)
    table = {name: tuple(int(n.replace(",", "")) for n in row) for name, *row in rows}
    assert table == {b: (run["used"][b], run["allocation"][b], cap) for b, cap in MONTHLY_CAPS.items()}
    fewer = run["used"]["context_search"] - dry_run(False)["used"]["context_search"]
    assert f"`--without-gaps` needs {fewer} fewer" in TEXT
    assert run["live_minutes"] == pytest.approx(80, abs=2)
    assert f"{run['stored']['case_files']} artifacts" in TEXT
    assert (round(run["waits"]["waits"], -1), run["waits"]["settle_seconds"]) == (230, 14)
    assert f"of its {run['stats']['events']:,} events" in TEXT
    (case,) = [c for c in run["look_at"] if c["case_id"] == "case-0046"]
    assert f"`{case['case_file']}`" in TEXT
    assert f"turn {case['turn']} of {run['stored']['decision_turns']}" in TEXT
    assert case["attack"].startswith("W2-05")
