"""``rta eval --frozen``: score the reported worlds from the frozen cutoffs and the existing runs.

After the tuning freeze every arm's τ is fixed in the freeze record (``rta.freeze``), and every arm
runs every reported world once ("One replay serves every cutoff"; "Runs and reruns"). Replaying
the tuning worlds to refit τ, or the reported worlds to score them, would break that rule and
spend the model and Meko calls twice. ``run_frozen_eval`` therefore replays nothing and fits
nothing: it reads each arm's τ from the record and each arm's run of each world from the run
outputs that ``rta.detect.run.run_world`` and ``rta.detect.model_runs.run_world_model`` wrote, and
scores them with the same code as ``run_eval`` (``rta.eval.harness.evaluate``). It constructs no
model client, runner, agent or Meko gateway.

**Where a run is found.** Under one runs directory, an arm's run of world ``s`` is the directory
named by its run id, ``run_id_for(s, memory, agents, poisoning)`` (for example
``seed-2-memory-patterns-model``), with ``summary.json`` and ``decisions.jsonl``. Its one allowed
repeat is the same run written under ``repeat/`` (``<runs>/repeat/<run id>``). Until repeats get
run ids of their own (item F8 of ``docs/tuning-freeze.md``), the report names a repeat by that
path, ``repeat/<run id>``.

**Which run is used** ("Runs and reruns": one run per arm, backend and world; at most one repeat,
only after an infrastructure failure, and the repeat replaces the failed run):

- the first run is **failed** when its outputs are incomplete (a crash: a missing or unreadable
  ``summary.json`` or ``decisions.jsonl``) or its model record shows a rules-only fallback. Then
  its repeat is used, and it must pass every check below; if it does not, or there is none, the
  evaluation is refused (a second repeat is never allowed);
- otherwise the first run is used, and a repeat next to it is refused, because a run is repeated
  only after a failure, and choosing between two good runs would choose by result.

**Checks** on the run that is used; any failure refuses the whole evaluation and names the run:
its run id, seed, agents, memory and poisoning are the arm's; its cutoff is the arm's frozen τ;
its generator version is the code's (which the record's equals); a model run ran under the pinned
model, CLI version, effort, configuration hashes and prompt and schema hashes, strict
(``no_fallback``), with no answer from the cache (a run starts with no cached model answers); a
rules run has no model record; its decisions are exactly one per world event, each with an integer
score; a poisoning arm's summary holds its citation counts. A record that is missing or not valid
refuses the evaluation before any run is read.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rta import freeze
from rta.detect.run import run_id_for
from rta.detect.score import shown_waves
from rta.eval import runs as records
from rta.eval.arms import Agents, Arm, arm_by_name
from rta.eval.harness import WorldRun, _plain, evaluate, shown_run
from rta.world import WorldData, generate
from rta.world.generator import GENERATOR_VERSION

REPEAT_DIR = "repeat"
FREEZE_TAG = "tuning-freeze"
RECORD_IN_REPO = "rta/tuning-freeze.json"  # where the freeze PR commits the record (rta.freeze.RECORD_PATH)
BACKEND = "fake"  # every confirmatory world list is FakeMeko (rta.freeze, step 5)
# The model pin's values a model run's record must show (``ModelClient.record``'s ``pin``).
PIN_KEYS = ("model", "cli_version", "effort", "config_sha256", "system_prompt_sha256", "schema_sha256")
REPO = Path(__file__).resolve().parents[2]


class FrozenEvalError(ValueError):
    """The frozen evaluation cannot run: no valid record, or a run that is missing or not usable."""


class _Incomplete(Exception):
    """A run's outputs are missing or cannot be read: the run did not finish."""


@dataclass
class _Loaded:
    name: str  # the run's directory under the runs directory: its run id, or repeat/<run id>
    summary: dict[str, Any]
    decisions: list[dict[str, Any]]


def reported_worlds(record: freeze.FreezeRecord) -> list[int]:
    """The worlds the frozen evaluation scores: the primary test's list, which every confirmatory
    list equals (FakeMeko over seeds 2-21, checked by ``rta.freeze``). Tests replace this
    function to stand development worlds in for the reported ones."""
    return list(record.confirmatory["primary"].seeds)


def freeze_commit(record: freeze.FreezeRecord) -> str:
    """The commit the ``tuning-freeze`` tag names, after checking that the record at that commit is
    the record in use. The record cannot name its own commit (docs/freeze-record.md)."""

    def git(*args: str) -> bytes:  # bytes: the record's blob exactly as committed
        try:
            done = subprocess.run(  # noqa: S603 - fixed argv, no shell
                ["git", *args],  # noqa: S607 - git from PATH, as every developer runs it
                cwd=REPO,
                capture_output=True,
                check=False,
            )
        except OSError as exc:
            raise FrozenEvalError(f"git cannot be run to find the {FREEZE_TAG} tag: {exc}") from None
        if done.returncode != 0:
            raise FrozenEvalError(
                f"the {FREEZE_TAG} tag cannot be read"
                f" ({done.stderr.decode('utf-8', 'replace').strip() or 'git failed'});"
                f" fetch it with git fetch origin tag {FREEZE_TAG}"
            )
        return done.stdout

    commit = git("rev-parse", "--verify", "--quiet", f"{FREEZE_TAG}^{{commit}}").decode("ascii").strip()
    tagged = git("show", f"{commit}:{RECORD_IN_REPO}")
    try:
        same = freeze.parse_record(tagged) == record
    except freeze.FreezeRecordError:
        same = False
    if not same:
        raise FrozenEvalError(
            f"the freeze record at the {FREEZE_TAG} tag ({commit}) is not the record in use"
        )
    return commit


def frozen_header(record: freeze.FreezeRecord, commit: str) -> dict[str, Any]:
    """The result header's frozen values (``rta.eval.runs.FROZEN_FIELDS``) from the record. The
    record holds the model pin's digest, which ``load_record`` checked against the pin file, so
    the model id and CLI version are read from the pin."""
    from rta.detect.model_pin import PIN_FILE
    from rta.eval.arms import ARMS

    pin = json.loads(PIN_FILE.read_text("utf-8"))
    return {
        "tuning_freeze_commit": commit,
        "model": pin["model"],
        "cli_version": pin["cli_version"],
        "n_live": record.n_live,
        "tau": {arm.name: record.tau(arm.name, BACKEND) for arm in ARMS},
    }


def _read(directory: Path, name: str) -> _Loaded:
    if not directory.is_dir():
        raise _Incomplete(f"{name}: no such run directory")
    try:
        summary = json.loads((directory / "summary.json").read_text("utf-8"))
        lines = (directory / "decisions.jsonl").read_text("utf-8").splitlines()
        decisions = [json.loads(line) for line in lines if line.strip()]
    except (OSError, ValueError) as exc:
        raise _Incomplete(f"{name}: its outputs are incomplete ({exc.__class__.__name__}: {exc})") from None
    if not isinstance(summary, dict) or not all(isinstance(d, dict) for d in decisions):
        raise _Incomplete(f"{name}: its outputs are incomplete (not a summary and decisions)")
    return _Loaded(name, summary, decisions)


def _model(run: _Loaded) -> dict[str, Any] | None:
    stats = run.summary.get("stats")
    return stats.get("model") if isinstance(stats, dict) else None


def _fallbacks(run: _Loaded) -> int:
    """The run's rules-only fallbacks by its model record. A count that is not a non-negative
    integer counts as one, so such a run is never used without a repeat."""
    model = _model(run)
    if not isinstance(model, dict):
        return 0
    value = model.get("fallbacks", 0)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 1


def _problems(
    run: _Loaded, arm: Arm, seed: int, tau: int, world: WorldData, pin: Mapping[str, Any]
) -> list[str]:
    """Why ``run`` cannot serve as ``arm``'s run of ``seed`` at ``tau``: every mismatch found."""
    s = run.summary
    expected = {
        "run_id": run_id_for(seed, arm.memory, arm.agents, arm.poisoning),
        "seed": seed,
        "agents": arm.agents,
        "memory": arm.memory,
        "poisoning": arm.poisoning,
        "generator_version": GENERATOR_VERSION,
        "cutoff": tau,
    }
    out = [
        f"{key} is {s.get(key)!r}, expected {value!r}"
        for key, value in expected.items()
        if s.get(key) != value
    ]
    if not isinstance(s.get("stats"), dict) or not isinstance(s.get("seconds"), (int, float)):
        out.append("its summary has no run statistics or seconds")
        return out
    model = _model(run)
    if arm.agents == "rules":
        if model is not None:
            out.append("a rules run has a model record")
    elif not isinstance(model, dict) or not isinstance(model.get("pin"), dict):
        out.append("a model run has no model record with its pin")
    else:
        out += [
            f"model pin {key} is {model['pin'].get(key)!r}, pinned {pin[key]!r}"
            for key in PIN_KEYS
            if model["pin"].get(key) != pin[key]
        ]
        if model.get("no_fallback") is not True:
            out.append("the model client was not strict (no_fallback is not true)")
        if (model.get("answers") or {}).get("from_cache", 0):
            out.append("some model answers came from the cache (a run starts with no cached answers)")
    ids = [e["event_id"] for e in world.events]
    got = [d.get("event_id") for d in run.decisions]
    if sorted(map(str, got)) != sorted(ids) or len(got) != len(ids):
        out.append(f"its decisions are not one per world event ({len(got)} decisions, {len(ids)} events)")
    elif not all(
        isinstance(d.get("score"), int) and not isinstance(d.get("score"), bool) for d in run.decisions
    ):
        out.append("a decision has no integer score")
    if arm.poisoning != "none":
        poisoned = s["stats"].get("poisoning")
        if not isinstance(poisoned, dict) or not {
            "decisions_citing_injected_claims",
            "citations_by_claim",
        } <= set(poisoned):
            out.append("a poisoning run has no citation counts")
    return out


def choose_run(
    runs_dir: Path, arm: Arm, seed: int, tau: int, world: WorldData, pin: Mapping[str, Any]
) -> tuple[_Loaded, dict[str, Any] | None]:
    """The run that serves ``arm`` on ``seed``, and the failed run it replaces (or ``None``), as the
    module docstring says. Raises ``FrozenEvalError`` naming the run when none can serve."""
    run_id = run_id_for(seed, arm.memory, arm.agents, arm.poisoning)
    repeat_name = f"{REPEAT_DIR}/{run_id}"
    first_dir, repeat_dir = runs_dir / run_id, runs_dir / REPEAT_DIR / run_id
    if not first_dir.is_dir():
        raise FrozenEvalError(f"arm {arm.name}, world {seed}: no run record {run_id} under {runs_dir}")
    try:
        first = _read(first_dir, run_id)
        failure = (
            f"rules-only fallback in {_fallbacks(first)} channel observations" if _fallbacks(first) else None
        )
    except _Incomplete as exc:
        first, failure = None, str(exc)
    if failure is None and first is not None:
        problems = _problems(first, arm, seed, tau, world, pin)
        if problems:
            raise FrozenEvalError(
                f"arm {arm.name}, world {seed}: run {run_id} does not match: {'; '.join(problems)}"
            )
        if repeat_dir.exists():
            raise FrozenEvalError(
                f"arm {arm.name}, world {seed}: run {run_id} did not fail, but {repeat_name} exists;"
                " a run is repeated only after an infrastructure failure"
            )
        return first, None
    if not repeat_dir.is_dir():
        raise FrozenEvalError(
            f"arm {arm.name}, world {seed}: run {run_id} failed ({failure}) and has no repeat"
        )
    try:
        repeat = _read(repeat_dir, repeat_name)
    except _Incomplete as exc:
        raise FrozenEvalError(f"arm {arm.name}, world {seed}: the repeat failed too: {exc}") from None
    if _fallbacks(repeat):
        raise FrozenEvalError(
            f"arm {arm.name}, world {seed}: the repeat {repeat_name} shows a rules-only fallback"
            " (at most one repeat per arm, backend and world)"
        )
    problems = _problems(repeat, arm, seed, tau, world, pin)
    if problems:
        raise FrozenEvalError(
            f"arm {arm.name}, world {seed}: run {repeat_name} does not match: {'; '.join(problems)}"
        )
    return repeat, {"run_id": run_id, "failure": failure, "loaded": first}


def _record(run: _Loaded, arm: Arm, world: WorldData) -> dict[str, Any]:
    s = run.summary
    return records.run_record(
        run_id=run.name, seed=s["seed"], role="evaluation", agents=arm.agents, memory=arm.memory,
        poisoning=arm.poisoning, events=len(world.events), stats=s["stats"], fallbacks=_fallbacks(run),
        seconds=float(s["seconds"]),
    )  # fmt: skip


def _failed_record(failed: Mapping[str, Any], arm: Arm, seed: int, world: WorldData) -> dict[str, Any]:
    """The record of a failed first run, listed next to the result but used in no analysis."""
    loaded = failed["loaded"]
    stats = loaded.summary.get("stats") if loaded is not None else None
    stats = stats if isinstance(stats, dict) else {}
    seconds = loaded.summary.get("seconds") if loaded is not None else None
    record = records.run_record(
        run_id=failed["run_id"], seed=seed, role="evaluation", agents=arm.agents, memory=arm.memory,
        poisoning=arm.poisoning, events=len(world.events), stats=stats,
        fallbacks=_fallbacks(loaded) if loaded is not None else 0,
        seconds=float(seconds) if isinstance(seconds, (int, float)) else 0.0,
    )  # fmt: skip
    return {**record, "status": "failed", "failure": failed["failure"]}


def run_frozen_eval(
    runs_dir: Path,
    *,
    arms: Iterable[str] = ("B0", "A", "B", "C", "D", "D-naive"),
    agents: Agents | None = None,
    keep: dict[str, list[WorldRun]] | None = None,
) -> dict[str, Any]:
    """Score ``arms`` on the reported worlds from the freeze record's τ and the runs under
    ``runs_dir``, replaying nothing (module docstring). ``agents="rules"`` reads the arms' rules
    shape runs, for tests and development only; ``rta eval --frozen`` reads each arm's own
    agents. ``keep``, for tests, receives the arms' runs cut down to the shown waves."""
    try:
        record = freeze.load_record()
    except freeze.FreezeRecordError as exc:
        raise FrozenEvalError(str(exc)) from None
    if record is None:
        raise FrozenEvalError(
            "no tuning freeze record (rta/tuning-freeze.json):"
            " the frozen evaluation runs only after the freeze"
        )
    wanted = [arm_by_name(name).with_agents(agents) for name in dict.fromkeys(arms)]
    if not wanted:
        raise FrozenEvalError("no arms")
    seeds = reported_worlds(record)
    header_values = frozen_header(record, freeze_commit(record))
    from rta.detect.model_pin import PIN_FILE

    pin = json.loads(PIN_FILE.read_text("utf-8"))
    budget = float(freeze.TUNING_FP_BUDGET)
    waves = shown_waves(seeds)
    taus = {arm.name: record.tau(arm.name, BACKEND) for arm in wanted}
    fits = {(f.arm, f.backend): f for f in record.taus}

    runs: dict[tuple[str, str, str, int], dict[str, Any]] = {}
    for arm in wanted:  # one entry per run key and τ: arms sharing a run share it
        key = (*arm.run_key, taus[arm.name])
        if key in runs:
            continue
        fit = fits[(arm.name, BACKEND if arm.name in freeze.MEMORY_ARMS else "none")]
        runs[key] = {"cutoff": taus[arm.name], "tuning_benign_fp_customers": fit.tuning_benign_fp_customers,
                     "tuning_benign_cohort": fit.tuning_benign_cohort, "model_fallbacks": 0, "worlds": [],
                     "records": [], "failed": [], "used": []}  # fmt: skip
    for seed in seeds:
        world = generate(seed)  # labels for scoring only, after the runs; no replay
        for arm in wanted:
            run = runs[(*arm.run_key, taus[arm.name])]
            if any(u["seed"] == seed for u in run["used"]):
                continue
            chosen, failed = choose_run(runs_dir, arm, seed, taus[arm.name], world, pin)
            record_ = _record(chosen, arm, world)
            if failed is not None:
                record_["repeat_of"] = failed["run_id"]
                run["failed"].append(_failed_record(failed, arm, seed, world))
            run["records"].append(record_)
            run["used"].append({"seed": seed, "run": chosen.name, "repeat_of": record_["repeat_of"]})
            if arm.available:
                run["worlds"].append(WorldRun(seed, world, chosen.decisions, waves))
            else:
                poisoned = chosen.summary["stats"]["poisoning"]
                run["worlds"].append({"seed": seed, "citing": poisoned["decisions_citing_injected_claims"],
                                      "by_claim": poisoned["citations_by_claim"]})  # fmt: skip

    def run_of(arm: Arm) -> dict[str, Any]:
        return runs[(*arm.run_key, taus[arm.name])]

    by_arm = {arm.name: run_of(arm) for arm in wanted if arm.available}
    poisoning = {arm.name: run_of(arm) for arm in wanted if not arm.available}
    if keep is not None:
        keep.update({name: [shown_run(w) for w in run["worlds"]] for name, run in by_arm.items()})
    report = evaluate(by_arm, wanted, seeds=seeds, budget=budget, waves=waves, poisoning=poisoning)
    return _plain(_finish(report, wanted, runs, run_of, header_values))


def _finish(
    report: dict[str, Any],
    wanted: Sequence[Arm],
    runs: Mapping[Any, Mapping[str, Any]],
    run_of: Any,
    header_values: Mapping[str, Any],
) -> dict[str, Any]:
    """The header, the runs used and the run records, as ``run_eval`` adds them."""
    names = [arm.name for arm in wanted]

    def arms_of(run: Mapping[str, Any]) -> list[str]:
        return [arm.name for arm in wanted if run_of(arm) is run]

    used, failed = [], []
    for run in runs.values():
        served = arms_of(run)
        used += [{**r, "arms": served} for r in run["records"]]
        failed += [{**r, "arms": served} for r in run["failed"]]
    report["mode"] = "frozen"
    report["header"] = records.header(
        header_values,
        arms=names,
        fitted_tau={arm.name: run_of(arm)["cutoff"] for arm in wanted},
        records=used,
    )
    report["descriptive"]["cost_and_latency"] = {n: records.cost_and_latency(used, n) for n in names}
    report["runs_used"] = [
        {"arms": arms_of(run), **u}
        for run in runs.values()
        for u in sorted(run["used"], key=lambda u: u["seed"])
    ]
    report["runs"] = {
        "records": [*used, *failed],
        "failed": records.failed_runs(failed),
        "repeats": records.repeats(used),
        "pauses": records.pauses([*used, *failed]),
    }
    return report
