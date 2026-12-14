"""The tuning freeze record (rta.freeze) and the gate it opens for the reported seeds and wave 3.

**No reported world is ever built here.** The protocol forbids generating, examining or using
seeds 3-22 before the tuning freeze, and these tests run long before it; seed 2 is burned and
never built at all. A guard that tests/conftest.py installs for every test
(``tests/reported_guard.py``) replaces the generator's builder so that any attempt to build a world
for seeds 2-22 raises ``ReportedWorldBuilt`` before anything of that world exists. A test that
wants to show the gate let a reported seed through expects that exception. Scores are never
computed for a reported seed.
"""

from __future__ import annotations

import asyncio
import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest

import rta.freeze
import rta.world.generator
from rta.cli import main
from rta.detect.run import check_runnable, run_world
from rta.detect.score import ALL_WAVES, PRE_FREEZE_WAVES, shown_waves
from rta.eval.harness import run_eval
from rta.eval.report import render
from rta.freeze import FreezeRecordError, load_record, model_pin_digest, unlocked_seeds, world_digest
from rta.world import BURNED_SEEDS, REPORTED_SEEDS, SeedNotAllowedError, check_seed, generate
from rta.world.generator import GENERATOR_VERSION
from tests.reported_guard import ReportedWorldBuilt

COMMITTED = Path(rta.freeze.__file__).with_name("tuning-freeze.json")
PIN = json.loads((Path(rta.freeze.__file__).parent / "detect" / "model_pin.json").read_text("utf-8"))
COSTS = {
    "context_search": (226, 272),
    "kb_search": (0, 0),
    "memory_add": (30, 35),
    "memory_search": (226, 272),
    "turns": (40, 50),
}


def budget(costs: dict[str, tuple[int, int]], used: int = 100) -> tuple[dict[str, Any], dict[str, Any]]:
    allocation = {b: math.ceil(1.25 * max(c)) for b, c in costs.items()}
    return allocation, {
        b: {"cap": 2500, "used_at_freeze": used, "reserve": 500, "available": 2500 - used - 500 - 2 * a}
        for b, a in allocation.items()
    }


def fake_record() -> dict[str, Any]:
    """A valid record under the owner's decisions of 13 Dec 2026: every confirmatory list is FakeMeko
    over seeds 3-22, no N_live fits, and arm C runs live on seeds 3-5 as a descriptive replication.
    The pooled benign cohort of tuning worlds 0 and 1 is 268 customers, so 5% is 13.4."""
    allocation, money = budget(COSTS)
    reported = list(REPORTED_SEEDS)
    return {
        "schema": "rta-tuning-freeze-v1",
        "generator": {
            "version": GENERATOR_VERSION,
            "golden_digests": {"0": world_digest(0), "1": world_digest(1)},
        },
        "model_pin_sha256": model_pin_digest(),
        "taus": [
            {
                "arm": arm,
                "backend": backend,
                "tau": tau,
                "tuning_benign_fp_customers": 12,
                "tuning_benign_cohort": 268,
            }
            for arm, backend, tau in (
                ("B0", "none", 72),
                ("A", "none", 70),
                ("B", "fake", 71),
                ("C", "fake", 72),
                ("C", "live", 74),
                ("D", "fake", 72),
                ("D-naive", "fake", 72),
            )
        ],
        "settle": {
            "seconds": 600,
            "assumption_held": True,
            "longest_time_to_searchable_seconds": 240.0,
            "last_tuning_wait_seconds": 600,
        },
        "poll": {
            "S": 20,
            "M": 10,
            "worst_case_per_bucket": {"memory_search": 400},
            "writes_measured": 20,
            "turns_measured": 20,
            "portal_meters": {"datapack_describe": False, "memory_get_all": True},
        },
        "probes": [{"datapack": "patterns", "tool": "memory_search", "query": "rta probe", "top_k": 3}],
        "costs": {b: {"world_0": c[0], "world_1": c[1]} for b, c in COSTS.items()},
        "allocation": allocation,
        "budget": money,
        "n_live": 0,
        "named_month": "2027-01",
        "end_date": "2027-01-10T23:59:00Z",
        "confirmatory": {name: {"backend": "fake", "seeds": reported} for name in rta.freeze.CONTRASTS},
        "live_replication": {"backend": "live", "seeds": [3, 4, 5]},
        "model_usage": [
            {
                "arm": arm,
                "seed": seed,
                "calls": 1200,
                "input_tokens": 9_000_000,
                "output_tokens": 300_000,
                "usage_limit_pauses": 0,
            }
            for arm in ("A", "B", "C", "D", "D-naive")
            for seed in (0, 1)
        ],
        "live_world_hours": 30.5,
        "retry": {
            "model": PIN["retry"],
            "meko": {
                "waits_seconds": [10, 60, 300],
                "rate_limit_wait_seconds": 60,
                "retried": "transport errors, timeouts, HTTP 5xx",
                "not_retried": "a write in doubt",
            },
        },
        "hash_exclusions": {
            "left_out": [
                "case input",
                "working directory path",
                "configuration directory path",
                "session id",
                "login",
                "date",
            ],
            "no_backend_value_in_prompts": True,
        },
    }


def n_live_record() -> dict[str, Any]:
    """A valid record in which N_live = 8 fits: N_live is only reported, and every confirmatory
    list stays on FakeMeko over seeds 3-22 (step 5 as the owner's decision amends it)."""
    record = fake_record()
    costs = {b: (c[0] // 3, c[1] // 3) for b, c in COSTS.items()}
    allocation, money = budget(costs)
    record.update(
        costs={b: {"world_0": c[0], "world_1": c[1]} for b, c in costs.items()},
        allocation=allocation,
        budget=money,
        n_live=8,
    )
    return record


@pytest.fixture
def record_path(tmp_path, monkeypatch):
    """Where the code looks for the record in this test (conftest points it at a missing file)."""
    path = tmp_path / "tuning-freeze.json"
    monkeypatch.setattr(rta.freeze, "RECORD_PATH", path)
    return path


def write(path: Path, record: dict[str, Any] | str) -> None:
    path.write_text(record if isinstance(record, str) else json.dumps(record), "utf-8")


# ----- no record ---------------------------------------------------------------------------------


def test_the_reported_seeds_are_3_to_22_and_seed_2_is_burned():
    assert tuple(range(3, 23)) == REPORTED_SEEDS
    assert BURNED_SEEDS == (2,)
    assert rta.freeze.REPORTED == REPORTED_SEEDS
    assert not set(BURNED_SEEDS) & {*REPORTED_SEEDS, 0, 1, *range(100, 120)}


def test_no_record_refuses_every_reported_seed(record_path):
    assert load_record() is None
    assert unlocked_seeds() == frozenset()
    for seed in range(2, 23):
        with pytest.raises(SeedNotAllowedError, match="tuning freeze"):
            check_seed(seed)
        with pytest.raises(SeedNotAllowedError, match="tuning freeze"):
            check_runnable(seed)
    with pytest.raises(ValueError, match="tuning freeze"):
        shown_waves([3])
    with pytest.raises(ValueError, match="burned"):
        shown_waves([2])


@pytest.mark.parametrize("seed", [2, 3, 22])
def test_no_record_refusals_in_every_entry_point(record_path, tmp_path, capsys, seed):
    with pytest.raises(SeedNotAllowedError):
        generate(seed)
    with pytest.raises(ValueError, match="development seeds 100-119"):
        asyncio.run(run_world(seed, tmp_path, memory="off"))
    with pytest.raises(ValueError, match="tuning freeze"):
        asyncio.run(run_eval(arms=("B0",), seeds=(seed,), agents="rules"))
    assert main(["model", "plan", "--seeds", str(seed)]) == 2
    assert "tuning freeze" in capsys.readouterr().out
    assert main(["world", "oracle", "--seeds", str(seed)]) != 0
    assert "tuning freeze" in capsys.readouterr().out


# ----- a valid record ----------------------------------------------------------------------------


def test_valid_record_loads_and_gives_tau(record_path):
    write(record_path, fake_record())
    record = load_record()
    assert record is not None
    assert record.tau("C", "fake") == 72
    assert record.tau("C", "live") == 74
    assert record.tau("A", "live") == record.tau("A", "fake") == 70  # no memory: one τ on both backends
    with pytest.raises(KeyError):
        record.tau("B", "live")
    assert record.n_live == 0
    assert record.reported_seeds == frozenset(REPORTED_SEEDS)


def test_the_last_tuning_wait_keeps_its_fraction(tmp_path):
    """``rta searchable`` shows the last wait as the tuning log holds it, twice a measured time: the
    record takes it as it is (tests/test_live_day_rehearsal.py copies it in)."""
    record = fake_record()
    record["settle"].update(longest_time_to_searchable_seconds=5.005492, last_tuning_wait_seconds=10.010984)
    write(tmp_path / "record.json", record)
    loaded = load_record(tmp_path / "record.json")
    assert loaded is not None
    assert loaded.settle.last_tuning_wait_seconds == 10.010984


def test_a_record_with_no_poll_is_valid_when_the_assumption_failed(tmp_path):
    """S = 0 (the poll budget left no room, docs/time-to-searchable.md): nothing was measured, the
    settle-time assumption failed, and the freeze record can still be written."""
    record = fake_record()
    record["poll"].update(S=0, worst_case_per_bucket={}, writes_measured=0, turns_measured=0)
    record["settle"] = {"seconds": 600, "assumption_held": False, "longest_time_to_searchable_seconds": None,
                        "last_tuning_wait_seconds": 600.0}  # fmt: skip
    write(tmp_path / "record.json", record)
    loaded = load_record(tmp_path / "record.json")
    assert loaded is not None
    assert loaded.poll.S == 0


def test_no_world_fits_with_a_negative_balance(record_path):
    """N_live = 0 and no replication are valid even when a bucket's balance is negative."""
    record = fake_record()
    turns = record["budget"]["turns"]
    turns.update(used_at_freeze=2500, available=turns["available"] - 2400)
    assert turns["available"] < 0
    record.update(n_live=0, live_replication=None)
    write(record_path, record)
    loaded = load_record()
    assert loaded is not None
    assert loaded.n_live == 0


def test_valid_record_unlocks_the_reported_seeds(record_path):
    write(record_path, n_live_record())
    record = load_record()
    assert record is not None
    assert record.n_live == 8
    assert unlocked_seeds() == frozenset(REPORTED_SEEDS)
    for seed in REPORTED_SEEDS:
        check_seed(seed)
        check_runnable(seed)
    with pytest.raises(ReportedWorldBuilt):
        generate(22)  # past the gate; the fixture stops the build
    with pytest.raises(ValueError, match="development seeds 100-119"):
        check_runnable(23)  # neither reported nor development: never runnable


def test_burned_seed_stays_refused_after_the_freeze(record_path, monkeypatch, tmp_path, capsys):
    """Seed 2 is refused with a valid record, and even when the gate is made to name it: every
    refusal comes before a world is built, so ``ReportedWorldBuilt`` is never raised."""
    write(record_path, n_live_record())
    assert 2 not in unlocked_seeds()
    for gate in (unlocked_seeds, lambda: frozenset({2, *REPORTED_SEEDS})):
        monkeypatch.setattr(rta.freeze, "unlocked_seeds", gate)
        with pytest.raises(SeedNotAllowedError, match="burned"):
            check_seed(2)
        with pytest.raises(SeedNotAllowedError, match="burned"):
            check_runnable(2)
        with pytest.raises(SeedNotAllowedError, match="burned"):
            generate(2)
        with pytest.raises(SeedNotAllowedError, match="burned"):
            asyncio.run(run_world(2, tmp_path / "runs", memory="off"))
        with pytest.raises(SeedNotAllowedError, match="burned"):
            asyncio.run(run_eval(arms=("B0",), seeds=(2,), agents="rules"))
        with pytest.raises(ValueError, match="burned"):
            shown_waves([2])
        assert main(["model", "plan", "--seeds", "2"]) == 2
        assert "burned" in capsys.readouterr().out
        assert main(["world", "oracle", "--seeds", "2"]) != 0
        assert "burned" in capsys.readouterr().out
    assert not (tmp_path / "runs").exists()


def test_only_the_unlocked_seeds_pass_the_gate(record_path, monkeypatch, tmp_path):
    """The gate lets through only what ``unlocked_seeds`` returns, in every entry point. A valid
    record names all twenty worlds today, so a narrower gate is simulated here."""
    write(record_path, fake_record())
    monkeypatch.setattr(rta.freeze, "unlocked_seeds", lambda: frozenset({3, 4}))
    check_seed(3)
    check_runnable(4)
    assert shown_waves([3, 4]) == ALL_WAVES
    with pytest.raises(SeedNotAllowedError, match="freeze record names it"):
        check_seed(5)
    with pytest.raises(SeedNotAllowedError, match="freeze record names it"):
        asyncio.run(run_world(5, tmp_path, memory="off"))
    with pytest.raises(ValueError, match="freeze record names it"):
        asyncio.run(run_eval(arms=("B0",), seeds=(5,), agents="rules"))
    with pytest.raises(ValueError, match="unlocks"):
        shown_waves([5])


def test_wave_three_is_shown_for_unlocked_reported_worlds_only(record_path):
    assert shown_waves([0, 1]) == PRE_FREEZE_WAVES
    assert shown_waves([100, 119]) == PRE_FREEZE_WAVES
    write(record_path, fake_record())
    assert shown_waves([3, 22]) == ALL_WAVES
    assert shown_waves([100]) == PRE_FREEZE_WAVES  # development worlds keep waves 1-2 after the freeze
    with pytest.raises(ValueError, match="never scored together"):
        shown_waves([3, 100])


class Stop(Exception):
    pass


def test_run_eval_passes_every_wave_for_unlocked_reported_worlds(record_path, monkeypatch):
    """run_eval lets unlocked reported worlds through and hands every wave to the arms. The arms'
    runs are replaced, so no world is replayed or scored."""
    write(record_path, fake_record())
    seen: list[tuple[list[int], frozenset[int]]] = []

    async def spy(arm, seeds, settings, runner, budget, waves):
        seen.append((list(seeds), waves))
        raise Stop

    monkeypatch.setattr("rta.eval.harness._run_arm", spy)
    with pytest.raises(Stop):
        asyncio.run(run_eval(arms=("B0",), seeds=(3, 22), agents="rules"))
    assert seen == [([3, 22], ALL_WAVES)]
    seen.clear()
    with pytest.raises(Stop):
        asyncio.run(run_eval(arms=("B0",), seeds=(100,), agents="rules"))
    assert seen == [([100], PRE_FREEZE_WAVES)]
    with pytest.raises(ValueError, match="never scored together"):
        asyncio.run(run_eval(arms=("B0",), seeds=(3, 100), agents="rules"))


def test_report_title_names_reported_worlds(record_path):
    """The rendered title follows the seeds; a development report is relabelled, nothing is run
    for a reported world, and a report naming the burned seed 2 is refused."""
    report = asyncio.run(run_eval(arms=("B0",), seeds=(100,), agents="rules"))
    assert render(report).startswith("# Evaluation (development worlds")
    assert render({**report, "seeds": [3]}).startswith("# Evaluation (reported worlds")
    for seeds in ([2], [2, 3], [2, 100]):
        with pytest.raises(ValueError, match="burned"):
            render({**report, "seeds": seeds})


def test_run_world_lets_an_unlocked_reported_world_through(record_path, tmp_path):
    write(record_path, fake_record())
    out = tmp_path / "runs"
    with pytest.raises(ReportedWorldBuilt):
        asyncio.run(run_world(22, out, memory="off"))
    assert not out.exists()  # nothing written


# ----- tampered or invalid records ---------------------------------------------------------------


def mutate(change):
    def build() -> dict[str, Any]:
        record = copy.deepcopy(fake_record())
        change(record)
        return record

    return build


def drop(key):
    return lambda r: r.pop(key)


INVALID = {
    "extra field": mutate(lambda r: r.update(note="hand edit")),
    "missing field": mutate(drop("end_date")),
    "nested extra field": mutate(lambda r: r["settle"].update(extra=1)),
    "string tau": mutate(lambda r: r["taus"][0].update(tau="72")),
    "float count": mutate(lambda r: r["poll"].update(S=20.0)),
    "boolean as count": mutate(lambda r: r["poll"].update(S=True)),
    "tau off the grid": mutate(lambda r: r["taus"][0].update(tau=102)),
    "wrong schema": mutate(lambda r: r.update(schema="rta-tuning-freeze-v0")),
    "generator version": mutate(lambda r: r["generator"].update(version="world-v1.0")),
    "golden digest": mutate(lambda r: r["generator"]["golden_digests"].update({"0": "0" * 64})),
    "missing golden digest": mutate(lambda r: r["generator"]["golden_digests"].pop("1")),
    "model pin digest": mutate(lambda r: r.update(model_pin_sha256="f" * 64)),
    "model retry schedule": mutate(lambda r: r["retry"]["model"].update(timeout_seconds=301)),
    "meko retries": mutate(lambda r: r["retry"]["meko"].update(waits_seconds=[10, 60])),
    "allocation": mutate(lambda r: r["allocation"].update(memory_search=339)),
    "available budget": mutate(lambda r: r["budget"]["turns"].update(available=1)),
    "reserve": mutate(lambda r: r["budget"]["turns"].update(reserve=400)),
    "unknown bucket": mutate(lambda r: r["costs"].update(datapack_describe={"world_0": 1, "world_1": 1})),
    "missing bucket": mutate(lambda r: r["allocation"].pop("kb_search")),
    "n_live does not fit": mutate(lambda r: r.update(n_live=8)),
    "n_live not a choice": mutate(lambda r: r.update(n_live=9)),
    "replication does not fit": mutate(lambda r: r["live_replication"].update(seeds=[3, 4, 5, 6])),
    "replication not from seed 3": mutate(lambda r: r["live_replication"].update(seeds=[4, 5])),
    "replication from the burned seed 2": mutate(lambda r: r["live_replication"].update(seeds=[2, 3])),
    "primary not all twenty": mutate(lambda r: r["confirmatory"]["primary"].update(seeds=[3, 4])),
    "primary with the burned seed 2": mutate(
        lambda r: r["confirmatory"]["primary"].update(seeds=list(range(2, 22)))
    ),
    "H2 with the burned seed 2 added": mutate(
        lambda r: r["confirmatory"]["H2"].update(seeds=list(range(2, 23)))
    ),
    "H6 on the old worlds 2-21": mutate(lambda r: r["confirmatory"]["H6"].update(seeds=list(range(2, 22)))),
    "live primary": mutate(lambda r: r["confirmatory"]["primary"].update(backend="live")),
    "H2 on other worlds": mutate(lambda r: r["confirmatory"]["H2"].update(seeds=[5])),
    "H3 on few worlds": mutate(lambda r: r["confirmatory"]["H3"].update(seeds=[3])),
    "H4 live": mutate(lambda r: r["confirmatory"]["H4"].update(backend="live")),
    "H5 on few worlds": mutate(lambda r: r["confirmatory"]["H5"].update(seeds=list(range(3, 10)))),
    "H6 live": mutate(lambda r: r["confirmatory"]["H6"].update(backend="live")),
    "replication on FakeMeko": mutate(lambda r: r["live_replication"].update(backend="fake")),
    "n_live false": mutate(lambda r: r.update(n_live=False)),
    "n_live float": mutate(lambda r: r.update(n_live=0.0)),
    "reserve float": mutate(lambda r: r["budget"]["turns"].update(reserve=500.0)),
    "usage seed true": mutate(lambda r: r["model_usage"][1].update(seed=True)),
    "backend value flag as 1": mutate(lambda r: r["hash_exclusions"].update(no_backend_value_in_prompts=1)),
    "false positives above the cohort": mutate(lambda r: r["taus"][0].update(tuning_benign_fp_customers=300)),
    "false positives above 5%": mutate(lambda r: r["taus"][0].update(tuning_benign_fp_customers=14)),
    "tau 101 with false positives": mutate(lambda r: r["taus"][0].update(tau=101)),
    "cohorts differ": mutate(lambda r: r["taus"][1].update(tuning_benign_cohort=269)),
    "no model usage": mutate(lambda r: r.update(model_usage=[])),
    "model usage of one arm missing": mutate(
        lambda r: r.update(model_usage=[u for u in r["model_usage"] if u["arm"] != "B"])
    ),
    "model usage repeated": mutate(lambda r: r["model_usage"].append(dict(r["model_usage"][0]))),
    "model usage of B0": mutate(lambda r: r["model_usage"][0].update(arm="B0")),
    "no last tuning wait": mutate(lambda r: r["settle"].update(last_tuning_wait_seconds=None)),
    "named month December": mutate(
        lambda r: r.update(named_month="2026-12", end_date="2026-12-01T00:00:00Z")
    ),
    "cost too large for a float": mutate(lambda r: r["costs"]["turns"].update(world_0=10**400)),
    "named month too early": mutate(
        lambda r: r.update(named_month="2020-01", end_date="2020-01-10T23:59:00Z")
    ),
    "non-reported seed": mutate(lambda r: r["confirmatory"]["H2"].update(seeds=[3, 23])),
    "repeated seed": mutate(lambda r: r["confirmatory"]["H2"].update(seeds=[3, 3])),
    "missing contrast": mutate(lambda r: r["confirmatory"].pop("H6")),
    "settle below twice the longest": mutate(lambda r: r["settle"].update(seconds=479)),
    "settle below the last wait": mutate(lambda r: r["settle"].update(last_tuning_wait_seconds=601)),
    "settle below a fractional last wait": mutate(
        lambda r: r["settle"].update(last_tuning_wait_seconds=600.5)
    ),
    "last wait negative": mutate(lambda r: r["settle"].update(last_tuning_wait_seconds=-1.0)),
    "last wait infinite": mutate(lambda r: r["settle"].update(last_tuning_wait_seconds=math.inf)),
    "last wait as text": mutate(lambda r: r["settle"].update(last_tuning_wait_seconds="600")),
    "M below 10": mutate(lambda r: r["poll"].update(M=9)),
    "S negative": mutate(lambda r: r["poll"].update(S=-1)),
    "S 0 with measured writes": mutate(
        lambda r: (r["poll"].update(S=0, turns_measured=0), r["settle"].update(assumption_held=False))
    ),
    "S 0 with a time measured": mutate(
        lambda r: (
            r["poll"].update(S=0, writes_measured=0, turns_measured=0),
            r["settle"].update(assumption_held=False),
        )
    ),
    "settle below the last wait, assumption failed": mutate(
        lambda r: r["settle"].update(assumption_held=False, seconds=599)
    ),
    "settle below twice the longest, assumption failed": mutate(
        lambda r: r["settle"].update(assumption_held=False, longest_time_to_searchable_seconds=400.0)
    ),
    "S 0 with the assumption held": mutate(
        lambda r: r["poll"].update(S=0, writes_measured=0, turns_measured=0)
    ),
    "named month too late": mutate(
        lambda r: r.update(named_month="2027-02", end_date="2027-02-10T23:59:00Z")
    ),
    "end date outside the month": mutate(lambda r: r.update(end_date="2027-02-01T00:00:00Z")),
    "end date not UTC": mutate(lambda r: r.update(end_date="2027-01-10T23:59:00+01:00")),
    "end date without a zone": mutate(lambda r: r.update(end_date="2027-01-10T23:59:00")),
    "missing tau": mutate(lambda r: r.update(taus=[t for t in r["taus"] if t["arm"] != "D-naive"])),
    "no live tau for a replication": mutate(
        lambda r: r.update(taus=[t for t in r["taus"] if t["backend"] != "live"])
    ),
    "memory-off arm on a backend": mutate(lambda r: r["taus"][0].update(backend="fake")),
    "repeated tau": mutate(lambda r: r["taus"].append(dict(r["taus"][0]))),
    "no probes": mutate(lambda r: r.update(probes=[])),
    "no hash exclusions": mutate(lambda r: r["hash_exclusions"].update(left_out=[])),
    "backend value in prompts": mutate(
        lambda r: r["hash_exclusions"].update(no_backend_value_in_prompts=False)
    ),
}


@pytest.mark.parametrize(
    ("where", "seeds"),
    [("primary", list(range(2, 22))), ("H5", [2, *REPORTED_SEEDS]), ("live_replication", [2, 3, 4])],
)
def test_validator_rejects_a_record_listing_the_burned_seed(record_path, where, seeds):
    record = fake_record()
    target = record["live_replication"] if where == "live_replication" else record["confirmatory"][where]
    target["seeds"] = seeds
    write(record_path, record)
    with pytest.raises(FreezeRecordError, match="seed 2 is burned"):
        load_record()
    with pytest.raises(SeedNotAllowedError, match="burned"):
        check_seed(2)
    with pytest.raises(SeedNotAllowedError, match="not valid"):
        check_seed(3)


@pytest.mark.parametrize("name", sorted(INVALID))
def test_tampered_record_refuses_every_reported_seed(record_path, name):
    write(record_path, INVALID[name]())
    with pytest.raises(FreezeRecordError):
        load_record()
    with pytest.raises(FreezeRecordError):
        unlocked_seeds()
    with pytest.raises(SeedNotAllowedError, match="stays refused: the tuning freeze record is not valid"):
        check_seed(3)
    with pytest.raises(ValueError, match="not valid"):
        shown_waves([3])


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not json",
        "[]",
        '{"schema": "rta-tuning-freeze-v1", "schema": "rta-tuning-freeze-v1"}',
        '{"n_live": ' + "9" * 5000 + "}",
        "[" * 100_000 + "]" * 100_000,
    ],
)
def test_unreadable_record_refuses(record_path, raw):
    write(record_path, raw)
    with pytest.raises(FreezeRecordError):
        load_record()
    with pytest.raises(SeedNotAllowedError, match="stays refused: the tuning freeze record is not valid"):
        check_seed(22)


def test_repeated_key_is_refused(record_path):
    text = json.dumps(fake_record())
    write(record_path, text[:-1] + ', "n_live": 0}')
    with pytest.raises(FreezeRecordError, match="appears twice"):
        load_record()


def test_record_that_is_not_utf8_is_refused(record_path):
    record_path.write_bytes(b"\xff\xfe{}")
    with pytest.raises(FreezeRecordError, match="UTF-8"):
        load_record()


# ----- the tuning seeds are unaffected -----------------------------------------------------------


@pytest.mark.parametrize("state", ["absent", "valid", "tampered"])
def test_tuning_seeds_are_unaffected(record_path, state, tmp_path):
    if state == "valid":
        write(record_path, fake_record())
    elif state == "tampered":
        write(record_path, INVALID["golden digest"]())
    for seed in (0, 1):
        check_seed(seed)
        check_runnable(seed)
        assert shown_waves([seed]) == PRE_FREEZE_WAVES
    result = asyncio.run(run_world(0, tmp_path, memory="off"))
    assert set(result["score"]["caught_before_by_wave"]) == {"1", "2"}


def test_committed_record_if_present_is_valid():
    """Once the freeze PR commits the record, it must be valid, or every reported seed stays locked."""
    if not COMMITTED.exists():
        pytest.skip("no tuning freeze record committed yet")
    record = load_record(COMMITTED)
    assert record is not None
    assert record.reported_seeds


@pytest.mark.parametrize("state", ["absent", "valid"])
def test_world_oracle_withholds_wave_three_on_tuning_worlds(record_path, state, tmp_path, capsys):
    if state == "valid":
        write(record_path, fake_record())
    out_file = tmp_path / "oracle.json"
    assert main(["world", "oracle", "--seeds", "0", "--json", str(out_file)]) in (0, 1)
    out = capsys.readouterr().out
    assert "W1:" in out
    assert "W3" not in out
    seed = json.loads(out_file.read_text("utf-8"))["seeds"][0]
    assert set(seed["campaigns_by_wave"]) == {"1", "2"}
    for arm in ("rules", "oracle"):
        assert set(seed[arm]["caught_before_by_wave"]) == {"1", "2"}
        assert not any(cid.startswith("W3-") for cid in seed[arm]["outcomes"])


def test_world_oracle_lets_an_unlocked_reported_world_through(record_path):
    write(record_path, fake_record())
    with pytest.raises(ReportedWorldBuilt):
        main(["world", "oracle", "--seeds", "3"])


def test_cost_buckets_are_the_five_of_step_one_and_ledger_buckets():
    from rta.memory.ledger import TOOL_BUCKETS

    assert set(rta.freeze.BUCKETS) == {"context_search", "kb_search", "memory_add", "memory_search", "turns"}
    assert set(rta.freeze.BUCKETS) <= set(TOOL_BUCKETS.values())
