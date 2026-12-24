"""Exact identifiers that detectors share through a signed table (``rta.detect.shared_identifiers``), with
the table in memory. ``tests/test_shared_identifiers_db.py`` does it on PostgreSQL. FakeMeko and rules
agents only."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from rta.cli import main
from rta.detect import second, second_identifiers
from rta.detect.features import Features, entities, epoch
from rta.detect.feed import FeedItem, feed_from_campaigns
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.pattern_cards import attach_cards
from rta.detect.retrieval_gaps import attach_gaps
from rta.detect.run import AGENT_NAMES
from rta.detect.second import IDENTIFIERS, NO_REUSE, NORMAL, ONE, REBUILD, WITHOUT, new_detector
from rta.detect.second_identifiers import BOTH, POSTGRES_ONLY, NoMeko, replay_shared, stored
from rta.detect.shared_identifiers import (
    BAD_SIGNATURE,
    NOT_YET_CONFIRMED,
    OTHER_WORLD,
    UNSIGNED,
    MemoryShelf,
    SharedIdentifiers,
    attach_identifiers,
)
from rta.detect.store_backend import world_id_for
from rta.memory import FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.store import StoreError
from rta.store.identifiers import IdentifierRow
from tests.dbguard import explicit_settings

KEY = b"a key only our detectors hold, 1"
OTHER_KEY = b"a key of somebody else entirely!"
T = 1_793_600_000  # the confirmation's second in the small cases
# SHA-256 of the decisions, trace lines and statistics of world 100, computed on main (2a81d71) before this
# mode existed. ``tests/test_arm_c_drift.py`` guards the study's arm in the same way.
BEFORE = {
    (NORMAL, ONE): "01f5911b79b5a81f454650f88dac84c58784d5d3d403916e7f9259d04b723914",
    (NORMAL, WITHOUT): "9078d84934e91ff0b073bd7bd983c38ec7e4c91ae1da086973c6e79934b6a91b",
    (NORMAL, second.TODAY): "06f6cecee2c9e79fd497f8a2ec6630806cdd64a6dd1f64118b3f52018571ef04",
    (NORMAL, REBUILD): "19501b2878d4fa6c05e7a9bbc8afbd30446843e6287dfe919178e9a05287dcbc",
    (NORMAL, IDENTIFIERS): "ed222fd49913eb791cf7cb17c1ebcc8b8e233c93a3e01b4d93be7627e92918f5",
    (NORMAL, second.PLAIN_LIST): "17a3133692fdebef50e142a8b638fe1582f693fb4c39c8c7d9300fbb488942e0",
    (NO_REUSE, ONE): "2378b838d6093133885023676ce855e2aafb06c0da8d52538848f45d31910707",
    (NO_REUSE, REBUILD): "7863a80c3d8b5ea1c1b832de8002869a889bac2ebffe4e4bc924e4897799a016",
}


@pytest.fixture(scope="module")
def world() -> second.World:
    return second.read(NORMAL, 100)


@pytest.fixture(scope="module")
def shelf(world: second.World) -> MemoryShelf:
    """What detector 1 shares in world 100."""
    found = MemoryShelf()
    memory = alone(found, scope_of(world), "detector-1")
    asyncio.run(second.replay_first(world, memory, "detector-1"))
    return found


def scope_of(world: second.World) -> str:
    return world_id_for(stored(world))


def alone(shelf: Any, scope: str, run_id: str, key: bytes = KEY) -> SharedMemory:
    """A detector without Meko that shares its identifiers on ``shelf``."""
    memory = new_detector({"decider": NoMeko(run_id)})
    attach_identifiers(memory, shelf, scope, key)
    return memory


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def copied(shelf: MemoryShelf, rows: Sequence[IdentifierRow] | None = None) -> MemoryShelf:
    other = MemoryShelf()
    other.rows = list(shelf.rows if rows is None else rows)
    return other


def second_run(world: second.World, shelf: Any, key: bytes = KEY) -> Any:
    return asyncio.run(
        second.replay_second(world, alone(shelf, scope_of(world), "detector-2", key), "detector-2")
    )


def exact(result: Any) -> list[dict[str, Any]]:
    return [m for line in result.traces for m in line["identifiers"]["matched"]]


# ----- off ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("kind", "row"), list(BEFORE))
def test_without_the_mode_nothing_changes(kind: str, row: str) -> None:
    result = asyncio.run(second.replay_offline(second.read(kind, 100), row))
    assert digest([result.decisions, result.traces, result.stats]) == BEFORE[kind, row]
    assert not [line for line in result.traces if "identifiers" in line]


def test_a_new_memory_shares_nothing() -> None:
    assert SharedMemory(MemoryMode.OFF).identifiers is None


# ----- on -------------------------------------------------------------------------------------------


def test_one_detector_decides_the_same_with_the_mode_on(world: second.World) -> None:
    """Its own identifiers come first, so its own rows never matter."""
    feed = feed_from_campaigns(world.truth.campaigns)
    runs = []
    for on in (False, True):
        shelf = MemoryShelf()
        memory = alone(shelf, scope_of(world), "one") if on else new_detector({"decider": NoMeko("one")})
        runs.append(asyncio.run(second.replay(world, memory, "one", world.events, list(feed))))
    off, on_ = runs
    assert shelf.rows
    assert on_.stats.pop("shared_identifiers") == {"matched_in_the_shared_store": 0, "rejected": []}
    assert exact(on_)
    assert {m["source"] for m in exact(on_)} == {"this_process"}
    assert not [m for m in exact(on_) if "confirmed_by" in m]
    for line in on_.traces:
        del line["identifiers"]
    assert (off.decisions, off.traces, off.stats) == (on_.decisions, on_.traces, on_.stats)


def test_the_table_hands_over_what_the_simulation_did(world: second.World) -> None:
    """Row (d) of the second detector's study put the first one's identifiers into the second one's memory."""
    simulated = asyncio.run(second.replay_offline(world, IDENTIFIERS))
    real = asyncio.run(replay_shared(world, BOTH, MemoryShelf(), KEY))
    assert real.decisions == simulated.decisions
    for line in real.traces:
        del line["identifiers"]
    assert real.traces == simulated.traces


def test_the_trace_names_the_confirmation_behind_a_match(world: second.World, shelf: MemoryShelf) -> None:
    result = second_run(world, shelf)
    confirmed = {i.feed_id: i.confirmed_at for i in feed_from_campaigns(world.truth.campaigns)}
    at = {e["event_id"]: e for e in world.events}
    day0 = Features(world.accounts).day0_devices
    assert exact(result)
    for match in exact(result):
        assert match.keys() == {"pattern_id", "event_id", "kinds", "source", "confirmed_by"}
        assert match["source"] == "shared_store"
        who, event = match["confirmed_by"], at[match["event_id"]]
        assert (who["agent"], who["run"]) == ("rta-decider", "detector-1")
        assert epoch(who["confirmed_at"]) == confirmed[who["feed_id"]] < epoch(event["ts"])
        assert match["pattern_id"].startswith("detector-1/pattern-")
        assert set(match["kinds"]) <= entities(event, day0.get(event["account_id"], frozenset())).keys()
    counted = {
        (line["event_id"], p["pattern_id"])
        for line in result.traces for p in line["guard"]["pattern_matches"] if p["how"] == "indicator"
    }  # fmt: skip
    assert counted == {
        (line["event_id"], m["pattern_id"]) for line in result.traces for m in line["identifiers"]["matched"]
    }


def test_neither_the_identifiers_nor_the_key_are_written_down(
    world: second.World, shelf: MemoryShelf
) -> None:
    memory = alone(MemoryShelf(), scope_of(world), "detector-1")
    asyncio.run(second.replay_first(world, memory, "detector-1"))
    values = {value for p in memory.patterns.values() for _, value in p.indicators}
    # One row per identifier and confirmation: an identifier that two attacks used has two.
    assert len(shelf.rows) == sum(len(p.indicators) for p in memory.patterns.values()) > len(values)
    result = second_run(world, shelf)
    said = json.dumps([[asdict(r) for r in shelf.rows], result.traces, result.stats], default=str)
    said += repr(memory.identifiers)
    assert not [secret for secret in (*values, KEY.decode(), KEY.hex()) if secret in said]
    # Nor are the hashes in what the detector says.
    said = json.dumps([result.decisions, result.traces, result.stats])
    assert not [r for r in shelf.rows if r.lookup in said or r.signature in said]


def test_the_order_of_the_rows_does_not_tell_the_kinds(world: second.World, shelf: MemoryShelf) -> None:
    """A table gives its rows back in the order they were written, so a sorted list of kinds would show."""
    for name in {row.pattern_id for row in shelf.rows}:
        lookups = [row.lookup for row in shelf.rows if row.pattern_id == name]
        assert len(lookups) > 1
        assert lookups == sorted(lookups)


# ----- the simulated time -----------------------------------------------------------------------------


def small(shelf: Any, scope: str = "world-1", run: str = "detector-2", key: bytes = KEY) -> SharedIdentifiers:
    return SharedIdentifiers(shelf, scope, run, "rta-decider", key)


def publish(side: SharedIdentifiers, value: str = "fp-1", at: int = T, name: str = "pattern-1") -> None:
    pattern = SimpleNamespace(pattern_id=name, indicators=frozenset({("device", value)}))
    side.publish(FeedItem(f"confirmed-{name[-1]}", at, ()), pattern)  # type: ignore[arg-type]


def login(t: int, fp: str = "fp-1") -> dict[str, Any]:
    ts = datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"event_id": f"ev-{t}", "ts": ts, "channel": "login", "device_fp": fp, "asn_type": "home",
            "ip": "198.51.100.1", "payload": {}}  # fmt: skip


def patterns(side: SharedIdentifiers, t: int, fp: str = "fp-1") -> list[str]:
    return [m.pattern_id for m in side.matches(login(t, fp), frozenset(), {})]


def test_a_row_counts_only_after_its_confirmation() -> None:
    shelf = MemoryShelf()
    publish(small(shelf, run="detector-1"))
    reader = small(shelf)
    assert patterns(reader, T - 1) == patterns(reader, T) == []
    assert patterns(reader, T + 1) == ["detector-1/pattern-1"]
    assert reader.rejected == []


def test_the_code_checks_the_time_too() -> None:
    class Careless(MemoryShelf):
        def find(self, lookups: Sequence[str], before: datetime) -> list[IdentifierRow]:
            return [row for row in self.rows if row.lookup in lookups]

    shelf = Careless()
    publish(small(shelf, run="detector-1"))
    reader = small(shelf)
    assert patterns(reader, T) == []
    assert [r["rejected"] for r in reader.rejected] == [NOT_YET_CONFIRMED]
    assert patterns(reader, T + 1) == ["detector-1/pattern-1"]


def test_a_detector_on_a_full_table_sees_no_confirmation_early(
    world: second.World, shelf: MemoryShelf
) -> None:
    """It replays the whole world with every row there from the start, as beside a faster detector."""
    memory = alone(copied(shelf), scope_of(world), "detector-2")
    result = asyncio.run(second.replay(world, memory, "detector-2", world.events, []))
    at = {e["event_id"]: epoch(e["ts"]) for e in world.events}
    assert exact(result)
    assert all(epoch(m["confirmed_by"]["confirmed_at"]) < at[m["event_id"]] for m in exact(result))
    assert result.stats["shared_identifiers"]["rejected"] == []
    # Some of these identifiers did come up before: the attacks themselves.
    first = min(row.confirmed_at.timestamp() for row in shelf.rows)
    lookups = {row.lookup for row in shelf.rows}
    side = memory.identifiers
    assert side is not None
    assert [
        e for e in world.events
        if epoch(e["ts"]) <= first
        and {side.lookup(*pair) for pair in entities(e, frozenset()).items()} & lookups
    ]  # fmt: skip


# ----- what is rejected -------------------------------------------------------------------------------


CHANGES = {
    "lookup": "0" * 64,
    "confirmed_at": datetime.fromtimestamp(T, UTC) - timedelta(days=1),
    "agent": "somebody",
    "run": "detector-9",
    "feed_id": "confirmed-9",
    "pattern_id": "pattern-9",
    "scope": "world-2",
}


def test_every_column_is_signed() -> None:
    shelf = MemoryShelf()
    side = small(shelf)
    publish(side)
    (row,) = shelf.rows
    assert CHANGES.keys() | {"signature"} == asdict(row).keys()
    assert side.reject(row, T + 1) is None
    for name, value in CHANGES.items():
        assert side.reject(replace(row, **{name: value}), T + 1) == BAD_SIGNATURE, name
    half_a_second = replace(row, confirmed_at=row.confirmed_at + timedelta(milliseconds=500))
    assert side.reject(half_a_second, T + 1) == BAD_SIGNATURE


@pytest.mark.parametrize(
    ("signature", "reason"),
    [("", UNSIGNED), ("f" * 64, BAD_SIGNATURE), ("é" * 64, BAD_SIGNATURE), ("x", BAD_SIGNATURE)],
)
def test_a_row_without_our_signature_is_rejected(signature: str, reason: str) -> None:
    shelf = MemoryShelf()
    publish(small(shelf))
    shelf.rows = [replace(row, signature=signature) for row in shelf.rows]
    reader = small(shelf)
    assert patterns(reader, T + 1) == []
    assert reader.rejected == [{"event_id": f"ev-{T + 1}", "kind": "device", "rejected": reason, "rows": 1}]


def test_a_row_of_another_world_is_rejected() -> None:
    elsewhere, here = MemoryShelf(), MemoryShelf()
    publish(small(elsewhere, scope="world-2"))
    here.add(elsewhere.rows)
    reader = small(here)
    assert patterns(reader, T + 1) == []
    assert [r["rejected"] for r in reader.rejected] == [OTHER_WORLD]


def test_rows_of_another_key_are_never_found() -> None:
    """Without the key nobody can tell which hash an identifier has, so a stranger's rows match nothing."""
    shelf = MemoryShelf()
    publish(small(shelf, key=OTHER_KEY))
    reader = small(shelf)
    assert patterns(reader, T + 1) == []
    assert reader.rejected == []


def test_a_hash_is_not_a_signature_and_names_its_kind() -> None:
    side = small(MemoryShelf())
    assert side.lookup("device", "x") != side.lookup("payee", "x")
    assert side.lookup("device", "x") != small(MemoryShelf(), key=OTHER_KEY).lookup("device", "x")
    lookup, at = side.lookup("device", "x"), datetime.fromtimestamp(T, UTC)
    row = IdentifierRow(lookup, "world-1", at, "a", "r", "f", "p", signature=lookup)
    assert side.reject(row, T + 1) == BAD_SIGNATURE


def test_the_earliest_accepted_confirmation_counts() -> None:
    shelf = MemoryShelf()
    writer = small(shelf, run="detector-1")
    publish(writer, at=T + 10, name="pattern-2")
    publish(writer, at=T, name="pattern-1")
    forged = replace(shelf.rows[0], confirmed_at=datetime.fromtimestamp(T - 99, UTC), pattern_id="pattern-0")
    shelf.rows.insert(0, forged)
    reader = small(shelf)
    assert patterns(reader, T + 20) == ["detector-1/pattern-1"]
    assert reader.explain(f"ev-{T + 20}", [])["rejected"] == [
        {"kind": "device", "rejected": BAD_SIGNATURE, "rows": 1}
    ]


def test_a_planted_row_changes_no_decision(world: second.World, shelf: MemoryShelf) -> None:
    """Somebody who can write to the table points a genuine row at identifiers of genuine customers."""
    victims = {c["victim_account_id"] for c in world.truth.campaigns}
    start = second.handover(world)
    side = small(MemoryShelf(), scope_of(world))
    payees = {
        e["payload"]["payee_id"] for e in world.events
        if e["account_id"] not in victims and epoch(e["ts"]) > start and e["payload"].get("payee_id")
    }  # fmt: skip
    genuine = shelf.rows[0]
    planted = [replace(genuine, lookup=side.lookup("payee", value)) for value in sorted(payees)]
    clean, attacked = second_run(world, shelf), second_run(world, copied(shelf, [*shelf.rows, *planted]))
    assert attacked.decisions == clean.decisions
    rejected = attacked.stats["shared_identifiers"]["rejected"]
    assert {(r["kind"], r["rejected"]) for r in rejected} == {("payee", BAD_SIGNATURE)}
    assert [line for line in attacked.traces if line["identifiers"]["rejected"]]  # and the trace says so
    # Signed with our key the same rows do harm, so the signature is what stops them.
    signed = [replace(row, signature=side.signature(row)) for row in planted]
    assert second_run(world, copied(shelf, [*shelf.rows, *signed])).decisions != clean.decisions


# ----- turning it on ------------------------------------------------------------------------------------


def on_fake_meko(run_id: str = "one") -> SharedMemory:
    fake = FakeMeko()
    names = (*AGENT_NAMES, "curator")
    return SharedMemory(
        MemoryMode.PATTERNS,
        {n: MemoryGateway(fake, FAKE_DATAPACKS, agent_id=f"rta-{n}", run_id=run_id) for n in names},
    )


def test_it_is_refused_where_it_would_not_work() -> None:
    def attach(memory: SharedMemory, scope: str = "w", key: bytes | None = KEY) -> None:
        attach_identifiers(memory, MemoryShelf(), scope, key)

    with pytest.raises(ValueError, match="memory 'patterns'"):
        attach(SharedMemory(MemoryMode.OFF))
    with pytest.raises(ValueError, match="RTA_PATTERN_KEY"):
        attach(on_fake_meko(), key=None)
    with pytest.raises(ValueError, match="at least 32"):
        attach(on_fake_meko(), key=b"short")
    with pytest.raises(ValueError, match="the scope needs"):
        attach(on_fake_meko(), scope="")
    with pytest.raises(ValueError, match="needs one"):
        attach(on_fake_meko(run_id=""))
    late = on_fake_meko()
    late.patterns["pattern-1"] = SimpleNamespace()  # type: ignore[assignment]
    with pytest.raises(ValueError, match="before the detector learns"):
        attach(late)
    for extra, words in ((attach_gaps, "retrieval gaps"), (attach_cards, "pattern cards")):
        before, after = on_fake_meko(), on_fake_meko()
        extra(before, before.gateways)
        with pytest.raises(ValueError, match="do not go together"):
            attach(before)
        attach(after)
        with pytest.raises(ValueError, match=f"{words} do not go together with shared identifiers"):
            extra(after, after.gateways)


def test_the_key_comes_from_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTA_PATTERN_KEY", KEY.decode())
    memory = on_fake_meko()
    side = attach_identifiers(memory, MemoryShelf(), "world-1")
    assert side.lookup("device", "x") == small(MemoryShelf()).lookup("device", "x")


# ----- the count ----------------------------------------------------------------------------------------


def test_postgres_only_is_the_second_detector_without_meko_and_the_table(world: second.World) -> None:
    """With nothing in the table, row (f) is row (a)."""
    alone_ = asyncio.run(second.replay_offline(world, WITHOUT))
    empty = second_run(world, MemoryShelf())
    assert [d["score"] for d in empty.decisions] == [d["score"] for d in alone_.decisions]
    filled = asyncio.run(replay_shared(world, POSTGRES_ONLY, MemoryShelf(), KEY))
    assert not [m for line in filled.traces for m in line["memories_used"]]
    assert exact(filled)
    with pytest.raises(ValueError, match="one of"):
        asyncio.run(replay_shared(world, REBUILD, MemoryShelf(), KEY))


def test_the_store_gets_nothing_of_wave_3_and_no_truth(world: second.World) -> None:
    there = stored(world)
    assert there.events == world.events
    assert (there.labels, there.campaigns) == ([], [])
    assert world_id_for(there).startswith("seed-100-")
    assert world_id_for(there) != world_id_for(world.truth)
    assert second_identifiers.ROWS[-2:] == (POSTGRES_ONLY, BOTH)


# ----- the committed count and the page -------------------------------------------------------------------

DOCS = Path(__file__).parents[1] / "docs"
PAGE = (DOCS / "shared-identifiers.md").read_text("utf-8")
TEXT = " ".join(PAGE.replace("\n> ", "\n").split())
COUNTED = json.loads((DOCS / "results" / "shared-identifiers.json").read_text("utf-8"))
STUDY = json.loads((DOCS / "results" / "second-detector.json").read_text("utf-8"))
TOTAL = {kind: COUNTED["kinds"][kind]["total"] for kind in (NORMAL, NO_REUSE)}
CAMPAIGNS = {
    kind: [c for row in COUNTED["kinds"][kind]["worlds"] for c in row["campaigns"]] for kind in TOTAL
}


def test_the_six_old_rows_are_the_published_ones() -> None:
    for kind, there in STUDY["kinds"].items():
        here = COUNTED["kinds"][kind]
        assert here["variant"] == there["variant"]
        for world, published in zip(here["worlds"], there["worlds"], strict=True):
            assert (world["seed"], world["genuine_customers"]) == (
                published["seed"], published["genuine_customers"],
            )  # fmt: skip
            assert world["genuine_flagged"].items() >= published["genuine_flagged"].items()
            for campaign, old in zip(world["campaigns"], published["campaigns"], strict=True):
                assert campaign.items() >= old.items()
        assert second_identifiers.total(here["worlds"]) == here["total"]


def test_the_committed_counts_come_out_again() -> None:
    again = second_identifiers.study((100,), 1)
    for kind, found in again["kinds"].items():
        (committed,) = [w for w in COUNTED["kinds"][kind]["worlds"] if w["seed"] == 100]
        assert found["worlds"] == [committed | {"postgres_against_memory": None}]
    assert again["example"] == COUNTED["example"]
    assert (again["cutoff"], again["postgres_version"]) == (COUNTED["cutoff"], None)


def test_the_command_counts_without_a_database(monkeypatch, capsys, tmp_path) -> None:
    monkeypatch.setattr(second_identifiers, "study", partial(second_identifiers.study, (100,)))
    assert main(["identifiers", "--processes", "1", "--out", str(tmp_path)]) == 0
    said = capsys.readouterr().out
    written = json.loads((tmp_path / "shared-identifiers.json").read_text("utf-8"))
    printed = [line.split()[-2:] for line in said.splitlines() if line.startswith("(g) as (b)")]
    assert printed == [
        [str(written["kinds"][kind]["total"][what][BOTH]) for what in ("caught", "genuine_flagged")]
        for kind in TOTAL
    ]
    assert "not a result of the study" in said
    assert main(["identifiers", "--processes", "0", "--out", str(tmp_path / "none")]) == 2
    # A database that is not named is an error with a name, and Meko's own Postgres is refused.
    assert main(["identifiers", "--store", "postgres", "--out", str(tmp_path / "none")]) == 1
    assert "RTA_DATABASE_URL" in capsys.readouterr().out
    amp = {"RTA_DATABASE": "amp", "AMP_ADDRESS": "127.0.0.1:1", "AMP_PASSWORD": "x"}
    with pytest.raises(StoreError, match="not on Meko AMP"):
        second_identifiers.study(settings=explicit_settings(amp))
    assert not (tmp_path / "none").exists()


def tables() -> list[list[list[str]]]:
    found = re.findall(r"(?:^\|.*\|\n)+", PAGE, re.MULTILINE)
    return [
        [[c.strip().replace("*", "") for c in line.strip("|\n").split("|")] for line in t.splitlines()[2:]]
        for t in found
    ]


def test_the_page_s_tables_are_the_committed_counts() -> None:
    short, columns, reasons, _, result, playbooks = tables()
    assert [line[1:] for line in short] == [
        [str(TOTAL[kind][what][row]) for kind in TOTAL for what in ("caught", "genuine_flagged")]
        for row in (ONE, WITHOUT, REBUILD, POSTGRES_ONLY, BOTH)
    ]
    assert {name.strip("`") for line in columns for name in line[0].split(", ")} == {
        "world_id", *IdentifierRow.__dataclass_fields__,
    }  # fmt: skip
    assert [line[0].strip("`") for line in reasons] == [
        UNSIGNED, BAD_SIGNATURE, OTHER_WORLD, NOT_YET_CONFIRMED,
    ]  # fmt: skip
    assert [line[1:] for line in result] == [
        [str(n) for n in (total["caught"][row], *total["evidence"][row].values(),
                          total["genuine_flagged"][row])]
        for total in TOTAL.values() for row in (POSTGRES_ONLY, BOTH)
    ]  # fmt: skip
    assert {line[0][:2]: line[1:] for line in playbooks} == {
        name: [str(row[which]) for which in ("campaigns", WITHOUT, REBUILD, POSTGRES_ONLY, BOTH)]
        for name, row in TOTAL[NORMAL]["by_playbook"].items()
    }


def only(kind: str, there: str, not_there: str) -> list[dict[str, Any]]:
    return [c for c in CAMPAIGNS[kind] if c[there] and not c[not_there]]


def test_the_page_s_sentences_are_the_committed_counts() -> None:
    caught = {kind: total["caught"] for kind, total in TOTAL.items()}
    flagged = {kind: total["genuine_flagged"] for kind, total in TOTAL.items()}
    compared = [row for total in TOTAL.values() for row in total["postgres_against_memory"].values()]
    decisions, lines = (sum(row[what] for row in compared) for what in ("decisions", "traces"))
    added = only(NORMAL, BOTH, POSTGRES_ONLY)
    books = [c["playbook"] for c in added]
    for said in (
        f"catches {caught[NORMAL][REBUILD]} of 120 returning attackers with",
        f"besides it caught {caught[NORMAL][IDENTIFIERS]}",
        f"gives what the simulated one gave**, {caught[NORMAL][BOTH]} and {flagged[NORMAL][BOTH]}",
        f"On PostgreSQL {COUNTED['postgres_version']} and on a list in memory every one of the"
        f" {decisions:,} decisions and {lines:,} trace lines of the new rows is the same",
        f"Alone it catches {caught[NORMAL][POSTGRES_ONLY]} of the {caught[NORMAL][BOTH]}",
        f"Meko adds {len(added)} catches and"
        f" {flagged[NORMAL][BOTH] - flagged[NORMAL][POSTGRES_ONLY]} genuine customers flagged",
        f"and all {caught[NO_REUSE][BOTH]} come with Meko",
        f"The {len(added)} that Meko adds to the table** in the normal worlds are {books.count('A5')}"
        f" help-desk resets and {books.count('A2')} phishing proxy",
        f"The one detector still catches {len(only(NORMAL, ONE, BOTH))} more",
    ):
        assert said in TEXT, said
    assert books.count("A5") + books.count("A2") == len(books)
    assert flagged[NORMAL][POSTGRES_ONLY] == flagged[NORMAL][WITHOUT]
    for kind in TOTAL:
        assert not only(kind, REBUILD, BOTH)
        assert not only(kind, POSTGRES_ONLY, BOTH)
        assert TOTAL[kind]["rows_rejected"] == {POSTGRES_ONLY: 0, BOTH: 0}


def test_none_of_the_points_against_it_holds() -> None:
    normal = TOTAL[NORMAL]["caught"]
    differ = [
        row[f"{what}_that_differ"]
        for total in TOTAL.values() for row in total["postgres_against_memory"].values()
        for what in ("decisions", "traces")
    ]  # fmt: skip
    holds = [
        any(t["caught"][BOTH] < t["caught"][IDENTIFIERS]
            or t["genuine_flagged"][BOTH] > t["genuine_flagged"][IDENTIFIERS] for t in TOTAL.values()),
        any(t["caught"][POSTGRES_ONLY] >= t["caught"][BOTH] for t in TOTAL.values()),
        any(t["genuine_flagged"][BOTH] > t["genuine_flagged"][REBUILD] for t in TOTAL.values()),
        (normal[BOTH] - normal[REBUILD]) / (normal[ONE] - normal[REBUILD]) < 1 / 2,
        any(differ),
    ]  # fmt: skip
    assert holds == [False] * 5
    assert "None of the five points that the [rule](#the-rule) counts against the idea holds" in TEXT


def test_the_page_s_example_is_the_committed_one() -> None:
    found = COUNTED["example"]
    (match,) = found["identifiers"]["matched"]
    shown = re.search(r"```json\n(.*?)```", PAGE, re.DOTALL)
    assert shown is not None
    assert json.loads(shown[1]) == match
    assert found["identifiers"]["rejected"] == []
    assert (found["playbook"], found["action"], match["kinds"]) == ("A1", "block", ["device"])
    scores = found["scores"]
    for said in (
        f"World {found['seed']}, normal, campaign {found['campaign_id']}, credential stuffing",
        f"At event `{found['event_id']}`",
        f"The score is {scores[BOTH]}, so the login is blocked, {found['minutes_before_the_harm']} minutes",
        f"With the signed patterns alone it is {scores[REBUILD]}, below the {COUNTED['cutoff']} that flag",
    ):
        assert said in TEXT, said


def test_the_other_pages_say_the_same() -> None:
    said = " ".join((DOCS / "second-detector.md").read_text("utf-8").split())
    caught = TOTAL[NORMAL]["caught"]
    assert f"a second detector catches the same {caught[BOTH]}, counted on a local PostgreSQL" in said
    assert f"([here](shared-identifiers.md)); with the table alone {caught[POSTGRES_ONLY]}." in said
    for page in ("event-store.md", "meko-usage.md"):
        assert "(shared-identifiers.md)" in (DOCS / page).read_text("utf-8")
