"""docs/live-showcase.md and its runbook: the commands are commands this ``rta`` takes, and the numbers are
the dry run's."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

import rta
from rta.config import Settings
from rta.detect import showcase
from rta.detect.decision_record import MAX_CHARS
from rta.detect.store_backend import world_id_for
from rta.freeze import load_record
from rta.memory.ledger import MONTHLY_CAPS
from rta.world import generate
from tests.test_live_january_doc import parsed

DOCS = Path(__file__).parents[1] / "docs"
PAGE, TEXT = ((DOCS / f"live-showcase{part}.md").read_text("utf-8") for part in ("", "-runbook"))


def test_every_command_of_the_page_is_one_rta_takes():
    given = parsed(TEXT)  # an option rta does not have ends the parser
    assert {args.command for args in given} == {"decision", "live", "showcase", "store"}
    showcases = [args for args in given if args.command == "showcase"]
    dry, check, live = (False, False), (True, False), (False, True)
    assert [(args.store, (args.check, args.live_confirm)) for args in showcases] == [
        *[("postgres", step) for step in (dry, check, live)],  # the first choice
        *[("memory", step) for step in (dry, check, live)],  # the fallback: live Meko alone,
        ("postgres", dry),  # and the database alone
    ]
    assert TEXT.count("\nRTA_MEKO_MODE=live uv run rta showcase --check") == 2  # else its first line says NO
    assert {args.seed for args in showcases} == {showcase.SEED}


def test_the_world_the_page_drops_is_the_showcase_s():
    dropped = {args.world_id for args in parsed(TEXT) if getattr(args, "store_command", None) == "drop"}
    assert dropped == {world_id_for(generate(showcase.SEED))}


def test_the_service_gets_the_database_the_shell_has():
    """The live run of the first choice reads the same settings file as the commands before it."""
    first, fallback = TEXT.split("### 3. The commands", 1)[1].split("## Fallback: two runs")
    assert '. "$AMP"' in first
    assert '--property=EnvironmentFile="$AMP"' in first
    alone, database = fallback.split("**The database without live Meko**", 1)
    assert "amp-showcase.env" not in alone
    assert '. "$HOME/.secrets/amp-showcase.env"' in database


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
    assert parsed(PAGE) == []  # the result page has no commands
    (case,) = [c for c in run["look_at"] if c["case_id"] == "case-0046"]
    assert f"`{case['case_file']}`" in TEXT
    assert f"turn {case['turn']} of {run['stored']['decision_turns']}" in TEXT
    assert case["attack"].startswith("W2-05")
    assert case["conversation"].endswith(", turns 121-160")
    assert "`rta-decider showcase-105-..., turns 121-160`" in TEXT
    # The decision turns, as "The decision turn" gives them. The run id is a few characters longer here.
    records = run["stats"]["decision_records"]
    assert f"all {records['turns']} turns" in PAGE
    assert f"all {records['turns']} turns" in TEXT
    assert (records["turns_shortened"], records["turns_not_complete"]) == (0, 0)
    (longest,) = re.findall(r"longest turn of world 105 has about ([\d,]+)\.", PAGE)
    assert records["longest_turn_chars"] == pytest.approx(int(longest.replace(",", "")), abs=100)
    assert f"limit is {MAX_CHARS:,} characters" in PAGE
