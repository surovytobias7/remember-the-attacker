"""rta v2cal: model runs of A and C on the v2 calibration worlds, their fit and the budget check.
A scripted runner stands in for the model; no call, no network."""

import asyncio
import json
from pathlib import Path

import pytest

from rta.eval import v2_calibration as v2


class Scripted:
    """A strict stand-in client: answers each case view from its own signals, like a cautious model."""

    strict = True

    def __call__(self, system, prompt, schema):
        view = json.loads(prompt)
        signals = view["signals"]
        names = sorted({s["name"] for s in signals})
        answer = {
            "risk": min(95, 25 * len(names)),
            "signals": names,
            "evidence_ids": sorted({s["event_id"] for s in signals}),
            "rationale": "scripted",
        }
        from rta.detect import model_pin

        return {"answer": answer, "model": model_pin.load()["model"]}

    async def prefetch(self, replay):
        return 0


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    out = tmp_path_factory.mktemp("v2cal")
    client = Scripted()

    async def all_runs():
        for scenario in v2.CALIBRATION:
            for arm in v2.ARMS:
                await v2.run(scenario, arm, client, out)

    asyncio.run(all_runs())
    # A bare runner leaves no client record; give each run the record a strict client writes.
    for summary_path in out.glob("*/summary.json"):
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        summary["model"].update(strict=True, cache="run", pin=_pin())
        summary_path.write_text(json.dumps(summary), encoding="utf-8")
    return out


def _pin():
    from rta.detect import model_pin

    return {key: model_pin.load()[key] for key in v2.PIN_KEYS}


def _edit_model(directory, **changes):
    path = directory / "v2-cal-05-arm-A-model" / "summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary["model"].update(changes)
    path.write_text(json.dumps(summary), encoding="utf-8")


def test_only_calibration_worlds_and_arms_a_and_c():
    for bad in ("v2/test/01", "v2/cal/09", "v2/cal/1", "0"):
        with pytest.raises(ValueError, match="only v2/cal/01-08"):
            v2.run_id_for(bad, "A")
    with pytest.raises(ValueError, match="arms A and C only"):
        v2.run_id_for("v2/cal/01", "B")


def test_a_client_that_is_not_strict_is_refused_before_any_replay(tmp_path):
    class Loose(Scripted):
        strict = False

    with pytest.raises(ValueError, match="strict"):
        asyncio.run(v2.run("v2/cal/01", "A", Loose(), tmp_path))
    assert not any(tmp_path.iterdir())


def test_a_shared_answer_cache_is_refused_before_any_replay(tmp_path):
    class Shared(Scripted):
        cache_mode = "shared"

    with pytest.raises(ValueError, match="shared"):
        asyncio.run(v2.run("v2/cal/01", "A", Shared(), tmp_path))
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"pin": {**_pin(), "model": "claude-haiku-5-5"}}, "model pin model"),
        ({"pin": {**_pin(), "system_prompt_sha256": "0" * 64}}, "system_prompt_sha256"),
        ({"cache": "shared"}, "answer cache was 'shared'"),
        ({"strict": False}, "not strict"),
        ({"fallbacks": 2}, "fallback"),
    ],
)
def test_fit_refuses_another_pin_a_shared_cache_or_a_loose_client(runs, tmp_path, changes, message):
    import shutil

    copy = tmp_path / "runs"
    shutil.copytree(runs, copy)
    _edit_model(copy, **changes)
    with pytest.raises(ValueError, match=message):
        v2.fit(copy)


def test_runs_are_written_with_their_identity_and_no_score(runs):
    rows = v2.status(runs)
    assert len(rows) == 16
    assert all(r["done"] for r in rows)
    summary = json.loads((runs / "v2-cal-03-arm-C-model" / "summary.json").read_text(encoding="utf-8"))
    assert summary["scenario"] == "v2/cal/03"
    assert summary["memory"] == "patterns"
    assert summary["generator_version"] == "world-v2"
    assert not {"score", "caught_before_by_wave", "benign_fp_customers"} & set(summary)


def test_a_strict_model_client_writes_the_record_the_fit_accepts(tmp_path):
    # The fixture's bare runner leaves no client record. Here the production client, strict, with
    # the run's own answer cache, calls a scripted CLI, and the summary it writes passes the fit's
    # checks as written.
    from rta.detect.answer_cache import AnswerCache
    from rta.detect.model_client import ModelClient
    from rta.world.v2.generator import generate
    from tests.test_model_mode import FakeCli

    cli = FakeCli(by_input=True)
    client = ModelClient(cli, cache=AnswerCache(tmp_path / "cache"), cache_mode="run", strict=True,
                         notify=lambda message: None)  # fmt: skip
    asyncio.run(v2.run("v2/cal/01", "C", client, tmp_path / "runs"))
    summary = json.loads(
        (tmp_path / "runs" / "v2-cal-01-arm-C-model" / "summary.json").read_text(encoding="utf-8")
    )
    model = summary["model"]
    assert model["strict"] is True
    assert model["cache"] == "run"
    assert model["fallbacks"] == 0
    assert model["views_asked"] > 0
    assert model["cli_calls"] == len(cli.calls) > 0
    assert v2.model_problems(model, _pin()) == []
    loaded = v2.load(tmp_path / "runs", "v2/cal/01", "C", generate("v2/cal/01"))
    assert loaded.summary["model"] == model


def test_actions_at_the_run_cutoff_are_the_recorded_actions(runs):
    from rta.world.v2.generator import generate

    for arm in v2.ARMS:
        loaded = v2.load(runs, "v2/cal/02", arm, generate("v2/cal/02"))
        recorded = [d["action"] for d in loaded.decisions]
        assert v2.actions_at(loaded.decisions, loaded.traces, v2.RUN_CUTOFF) == recorded


def test_fit_reads_all_sixteen_runs_and_checks_the_budget(runs):
    report = v2.fit(runs)
    assert set(report["cutoffs"]) == {"A", "C"}
    for arm, fit in report["fits"].items():
        assert fit["benign_fp_customers"] <= 0.05 * fit["benign_cohort"], arm
    assert report["results"]["A"]["within_pooled_5_percent"]
    assert report["results"]["A"]["downgrades_versus_A"] == 0
    assert report["results"]["hybrid"]["downgrades_versus_A"] == 0
    assert report["results"]["profiled"]["downgrades_versus_A"] == 0
    assert report["passed"] == report["results"]["profiled"]["within_pooled_5_percent"]
    assert set(report["campaigns_by_wave"]) == {"1", "2", "3"}
    assert report["infeasible"] == [arm for arm in ("A", "C") if report["cutoffs"][arm] == 101]


def test_c_downgrades_are_counted_against_a(runs):
    from rta.world.v2.generator import generate

    report = v2.fit(runs)
    rank = {"allow": 0, "step_up": 1, "hold": 2, "block": 3}
    expected = 0
    for scenario in v2.CALIBRATION:
        world = generate(scenario)
        a, c = (v2.load(runs, scenario, arm, world) for arm in ("A", "C"))
        base = v2.actions_at(a.decisions, a.traces, report["cutoffs"]["A"])
        memory = v2.actions_at(c.decisions, c.traces, report["cutoffs"]["C"])
        expected += sum(rank[m] < rank[b] for m, b in zip(memory, base, strict=True))
    assert report["results"]["C"]["downgrades_versus_A"] == expected


@pytest.mark.parametrize("cache_mode", ["run", "off"])
def test_a_failed_run_tells_how_a_restart_behaves_in_its_cache_mode(cache_mode):
    from rta.commands.v2cal import failure_message
    from rta.detect.claude_cli import ModelRunFailed
    from rta.detect.model_client import ModelClient

    class Failing:
        login = "x"

        def call(self, system, prompt, schema):
            from rta.detect.claude_cli import CliReply

            return CliReply("error", detail="scripted")

    client = ModelClient(Failing(), cache_mode="off", strict=True)
    exc = None
    try:
        client._give_up(
            type("R", (), {"scope": "s", "key": "k", "channel": "login", "prompt": "p"})(), "x", False
        )
    except ModelRunFailed as caught:
        exc = caught
    assert exc is not None
    text = failure_message("v2-cal-01-arm-A-model", exc, cache_mode)
    if cache_mode == "off":
        assert "cached answers" not in text
        assert "repeats every call" in text
    else:
        assert "resume" in text
        assert "repeats every call" not in text


def test_fit_refuses_a_missing_or_changed_run(runs, tmp_path):
    import shutil

    copy = tmp_path / "runs"
    shutil.copytree(runs, copy)
    shutil.rmtree(copy / "v2-cal-08-arm-A-model")
    with pytest.raises(ValueError, match="v2-cal-08-arm-A-model: missing"):
        v2.fit(copy)
    path = copy / "v2-cal-01-arm-C-model" / "decisions.jsonl"
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="decisions_sha256"):
        v2.fit(copy)


def test_the_published_result_and_its_page():
    """docs/v2-calibration.md repeats the committed output of ``rta v2cal fit``."""
    docs = Path(__file__).parents[1] / "docs"
    fit = json.loads((docs / "results" / "v2-calibration.json").read_text("utf-8"))
    text = " ".join((docs / "v2-calibration.md").read_text("utf-8").split())
    assert fit["worlds"] == list(v2.CALIBRATION)
    assert set(fit["model_calls"]) == {v2.run_id_for(s, arm) for s in v2.CALIBRATION for arm in v2.ARMS}
    assert f"{sum(fit['model_calls'].values()):,} model calls" in text
    assert f"{fit['cutoffs']['A']} for A and {fit['cutoffs']['C']} for C" in text
    waves = fit["campaigns_by_wave"]
    assert f"first attacks / {waves['1']} | Wave 2, returning attackers / {waves['2']} |" in text
    assert f"unseen behaviour / {waves['3']} | Genuine customers flagged / {fit['benign_cohort']:,} |" in text
    names = {
        "A": "A, no memory", "C": "C, patterns memory", "hybrid": "hybrid of A and C",
        "profiled": "profiled, the plan's candidate",
    }  # fmt: skip
    for policy, name in names.items():
        row = fit["results"][policy]
        flagged = row["false_positive_customers"]
        assert flagged == sum(world[policy] for world in fit["per_world_false_positives"])
        within = flagged <= fit["budget_customers"]
        assert row["within_pooled_5_percent"] is within
        caught = " | ".join(str(row["caught_before_by_wave"][wave]) for wave in "123")
        assert f"| {name} | {caught} | {flagged} | {'yes' if within else '**no**'} |" in text
    assert fit["passed"] is False
    combined = fit["results"]["profiled"]
    allowed = f"{fit['budget_customers']:.1f}"
    sentence = f"flags {combined['false_positive_customers']} of {fit['benign_cohort']:,} genuine customers"
    assert f"{sentence}; 5% is {allowed}" in text
    assert f"which C does on {fit['results']['C']['downgrades_versus_A']} events" in text
    a, c, h = (fit["results"][policy] for policy in ("A", "C", "hybrid"))
    in_a, in_c, in_h = (row["caught_before_by_wave"] for row in (a, c, h))
    assert f"with it {in_c['2']} of {waves['2']} are caught before the harm, without it {in_a['2']}." in text
    third = f"the same {in_c['3']} of {waves['3']} in wave 3"
    assert f"two more first attacks ({in_c['1']} against {in_a['1']}) and {third}" in text
    assert in_c["1"] - in_a["1"] == 2
    assert in_c["3"] == in_a["3"]
    assert c["false_positive_customers"] - a["false_positive_customers"] == 4  # "four more"
    assert sum(in_h.values()) - sum(in_c.values()) == 1  # "one catch"
    assert h["false_positive_customers"] - c["false_positive_customers"] == 1  # "one false alarm"
    # The comparison with the study: docs/results/eval.json.
    arms = json.loads((docs / "results" / "eval.json").read_text("utf-8"))["arms"]
    study_a, study_c = arms["A"], arms["C"]
    assert (fit["cutoffs"]["A"], fit["cutoffs"]["C"]) == (study_a["cutoff"], study_c["cutoff"])
    assert "come out as in the study" in text
    early_a, early_c = (arm["caught_before_by_wave"] for arm in (study_a, study_c))
    assert in_c["2"] > in_a["2"]
    assert early_c["2"] > early_a["2"]
    assert "On returning attackers memory helps here as in the study" in text
    fewer = f"({early_c['3']} against {early_a['3']} of {study_a['campaigns_by_wave']['3']})"
    assert early_c["3"] < early_a["3"]
    assert f"in the study memory caught fewer than no memory {fewer}" in text
    assert study_a["benign_fp_customers"] - study_c["benign_fp_customers"] == 1  # "one fewer"
    assert "in the study it flagged one fewer" in text
    assert f"| Within {allowed} |" in text
    flagged = combined["false_positive_customers"]
    protocol = " ".join((docs / "v2-protocol.md").read_text("utf-8").split())
    assert f"({flagged} flagged, {allowed} allowed)" in protocol
    change = docs / "protocol-changes" / "2026-12-24-t3-v2-calibration-result.md"
    sentence = f"flags {flagged} of {fit['benign_cohort']:,} genuine customers, and the plan allows {allowed}"
    assert sentence in " ".join(change.read_text("utf-8").split())
