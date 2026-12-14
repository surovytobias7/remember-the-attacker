"""τ(C, live) from the guided live tuning runs' records (item A8 of docs/tuning-freeze.md; the
evaluation protocol's "Operating point": "τ(C, live) is fitted on live replays").

The guided live tuning runs (``rta run --seed <0,1> --memory patterns --agents model
--live-confirm``, docs/live-tuning.md) replay each tuning world once on live Meko and write its
decisions, summary and ``live.json``. The live path refuses ``--fit``: a live run takes one world.
``fit_live_tau`` fits arm C's live cutoff afterwards from those records, by the procedure every
other τ uses (``rta.eval.harness.fit_cutoff``, the same as ``rta run --fit`` and
``rta.detect.model_runs.fit_model`` for τ(C, FakeMeko)): the smallest cutoff from 1 to 100 at which
at most 5% of the benign cohort, pooled over tuning worlds 0 and 1, is flagged, or 101.

It reads files only: no Meko call, no model call, no replay. It generates tuning worlds 0 and 1
(the benign cohort and the shown waves' campaigns come from the world, never from a label in a
run), and nothing else.

**Which runs.** Exactly one run directory per tuning world, each checked in this order, and the
whole fit is refused (``LiveTauRefused``, naming the run) at the first problem:

1. **The seed, first.** ``summary.json`` and ``live.json`` must both name the same seed, and it
   must be tuning seed 0 or 1 (``rta.seeds.TUNING_SEEDS``). Any other seed is refused before any
   world is generated or any decision is read: a reported seed (3-22), the burned seed 2 and the
   development seeds 100-119 alike.
2. **A completed live run of arm C's shape**: ``live.json`` says status ``completed`` and backend
   ``live`` or ``record`` (a live-path dry run on FakeMeko, ``fake-dry-run``, only with
   ``dry_run_records``, for rehearsals: the result then says so and has no freeze entry); the run id
   is arm C's (``seed-<n>-memory-patterns-model``) plus the live path's stamp and suffix; memory
   ``patterns``, agents ``model``, no poisoning, the code's generator version, and a
   ``decisions.jsonl`` with the SHA-256 its summary records.
3. **The run that counts.** The live-run log next to the quota ledger (``meko-live-runs.jsonl``)
   holds the run as completed, and as the last run of its world: a later run of that world (a
   declared rerun after a change, even one that failed) replaces it, so the fit never chooses
   between two runs by their result.
4. **The model record** as every reported model run's (``rta.eval.frozen``): strict (no rules-only
   fallback), a per-run answer cache with no answer from it, counts of calls, seconds, tokens and
   pauses, and the pinned model, CLI version, effort and hashes of ``rta/detect/model_pin.json``.
5. **The decisions**: one per world event, each with its event's time and account, a score from 0
   to 100 and the policy's action at the run's own cutoff.

**What it writes.** ``fit-memory-patterns-model-live.json`` under ``out``: the fit, the tuning
worlds' waves 1 and 2 counted at τ (no withheld campaign is scored), each run's model record and
its live run's allocation, its use of it (``used_in_run``), the ledger's and the portal's counts as
reconciled before the world (``live.json``'s ``reconciliation``) and the refusals that degraded a
gateway (``degradations``), and ``freeze_entry``: τ(C, live) in the shape of one ``taus`` entry of the freeze
record (``rta.freeze.TauFit``), checked by that model, for the record-only freeze PR to copy. A
rehearsal on dry-run records writes ``fit-memory-patterns-model-live-dry-run.json`` instead, so it
never replaces a real fit.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from rta.seeds import TUNING_SEEDS

ARM = "C"
MEMORY = "patterns"
AGENTS = "model"
BACKEND = "live"  # the freeze record's backend of this τ
LIVE_BACKENDS = frozenset({"live", "record"})  # live.json's backend of a run on live Meko
DRY_RUN_BACKEND = "fake-dry-run"  # live.json's backend of the live path's dry run on FakeMeko
BUDGET = 0.05  # "Operating point": at most 5% of the pooled benign cohort
FILE_NAME = f"fit-memory-{MEMORY}-{AGENTS}-live.json"
# A rehearsal on dry-run records writes its own file, so it never replaces a real fit.
DRY_RUN_FILE_NAME = f"fit-memory-{MEMORY}-{AGENTS}-live-dry-run.json"


class LiveTauRefused(ValueError):
    """The records cannot give τ(C, live); the message names the run and the problem."""


def check_seed(directory: Path, summary: Any, live: Any) -> int:
    """The run's seed, read from its summary and ``live.json``: a tuning seed, or refused."""
    seed = summary.get("seed") if isinstance(summary, dict) else None
    other = live.get("seed") if isinstance(live, dict) else None
    # Compared by type and value, never hashed: a corrupt record (a list, a float) is refused too.
    if type(seed) is not type(other) or seed != other:
        raise LiveTauRefused(f"run {directory}: its summary and live.json name different seeds")
    if not isinstance(seed, int) or isinstance(seed, bool) or seed not in TUNING_SEEDS:
        raise LiveTauRefused(
            f"run {directory}: seed {seed!r} is not a tuning seed; τ(C, live) is fitted on the live"
            f" tuning runs of seeds {TUNING_SEEDS[0]}-{TUNING_SEEDS[-1]} only"
        )
    return seed


def _read_json(directory: Path, name: str) -> Any:
    try:
        return json.loads((directory / name).read_text("utf-8"))
    except (OSError, ValueError, RecursionError) as exc:  # RecursionError: JSON nested too deep
        raise LiveTauRefused(f"run {directory}: its {name} cannot be read ({type(exc).__name__})") from None


def _identity_problems(summary: dict[str, Any], live: dict[str, Any], seed: int, raw: bytes,
                       dry_run_records: bool) -> list[str]:  # fmt: skip
    from rta.detect.run import run_id_for
    from rta.eval.agreement import LIVE_SUFFIX
    from rta.world.generator import GENERATOR_VERSION

    out = []
    backend = live.get("backend")
    allowed = LIVE_BACKENDS | ({DRY_RUN_BACKEND} if dry_run_records else set())
    if not isinstance(backend, str) or backend not in allowed:
        rehearsal = backend == DRY_RUN_BACKEND
        hint = " (a dry run counts only for a rehearsal: --dry-run-records)" if rehearsal else ""
        out.append(f"live.json's backend is {backend!r}, not live Meko{hint}")
    if live.get("status") != "completed":
        out.append(f"live.json's status is {live.get('status')!r}, not 'completed'")
    base = run_id_for(seed, MEMORY, AGENTS)
    run_id = summary.get("run_id")
    stamped = isinstance(run_id, str) and run_id.startswith(base)
    if not (stamped and LIVE_SUFFIX.fullmatch(run_id[len(base) :])):
        out.append(f"run_id is {run_id!r}, expected {base!r} plus the live path's stamp and suffix")
    elif live.get("run_id") != run_id:
        out.append(f"live.json's run_id is {live.get('run_id')!r}, its summary's {run_id!r}")
    expected = {"agents": AGENTS, "memory": MEMORY, "poisoning": "none",
                "generator_version": GENERATOR_VERSION}  # fmt: skip
    out += [f"{k} is {summary.get(k)!r}, expected {v!r}" for k, v in expected.items() if summary.get(k) != v]
    if (live.get("memory"), live.get("agents")) != (MEMORY, AGENTS):
        out.append("live.json is not arm C's run (memory patterns, agents model)")
    if summary.get("decisions_sha256") != hashlib.sha256(raw).hexdigest():
        out.append("its decisions.jsonl is not the one its summary records (decisions_sha256)")
    cutoff = summary.get("cutoff")
    if isinstance(cutoff, bool) or not isinstance(cutoff, int) or not 1 <= cutoff <= 101:
        out.append(f"its cutoff is {cutoff!r}, not a cutoff from 1 to 101")
    return out


def _log_problems(log_runs: Sequence[Any], seed: int, run_id: str) -> list[str]:
    from rta.detect.live import world_key

    world = world_key(seed, MEMORY, AGENTS)
    mine = [run for run in log_runs if run.world == world]
    entry = next((run for run in mine if run.run_id == run_id), None)
    if entry is None:
        return [f"the live-run log holds no run {run_id} of world {world}"]
    if entry.status != "completed":
        return [f"the live-run log holds run {run_id} as {entry.status or 'unfinished'}, not completed"]
    if mine[-1].run_id != run_id:
        return [f"run {mine[-1].run_id} of world {world} started after it and replaces it (live-run log)"]
    return []


def _pin_problems(model: Any, pin: dict[str, Any]) -> list[str]:
    from rta.eval.frozen import PIN_KEYS

    if not isinstance(model, dict) or not isinstance(model.get("pin"), dict):
        return []  # _model_problems names it
    return [
        f"model pin {key} is {model['pin'].get(key)!r}, pinned {pin[key]!r}"
        for key in PIN_KEYS
        if model["pin"].get(key) != pin[key]
    ]


def _load(
    directory: Path, log_runs: Sequence[Any], pin: dict[str, Any], dry_run_records: bool
) -> dict[str, Any]:
    """One run, checked (see the module's list): its seed, world, decisions, summary and live.json."""
    if not directory.is_dir():
        raise LiveTauRefused(f"run {directory}: no such run directory")
    summary, live = _read_json(directory, "summary.json"), _read_json(directory, "live.json")
    seed = check_seed(directory, summary, live)  # before any world is generated or decision read
    if not isinstance(summary, dict) or not isinstance(live, dict):
        raise LiveTauRefused(f"run {directory}: its summary or live.json is not an object")
    try:
        raw = (directory / "decisions.jsonl").read_bytes()
        decisions = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    except (OSError, ValueError, RecursionError) as exc:
        raise LiveTauRefused(
            f"run {directory}: its decisions.jsonl cannot be read ({type(exc).__name__})"
        ) from None
    problems = _identity_problems(summary, live, seed, raw, dry_run_records)
    if not problems:
        problems = _log_problems(log_runs, seed, summary["run_id"])
    if not problems:
        from rta.eval.arms import arm_by_name
        from rta.eval.frozen import _model_problems

        stats = summary.get("stats")
        model = stats.get("model") if isinstance(stats, dict) else None
        problems = _model_problems(model, arm_by_name(ARM)) + _pin_problems(model, pin)
    if not problems and not all(isinstance(d, dict) for d in decisions):
        problems = ["a decision line is not an object"]
    world = None
    if not problems:
        from rta.eval.frozen import _decision_problems
        from rta.world import generate

        world = generate(seed)  # a tuning world only: the seed was checked above
        problems = _decision_problems(decisions, world, summary["cutoff"])
    if problems:
        raise LiveTauRefused(f"run {directory}: {'; '.join(problems)}")
    return {"seed": seed, "world": world, "decisions": decisions, "summary": summary, "live": live,
            "directory": directory}  # fmt: skip


def fit_live_tau(
    run_dirs: Sequence[Path],
    out: Path,
    *,
    log_runs: Sequence[Any],
    dry_run_records: bool = False,
    pin: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """τ(C, live) from one live tuning run per tuning world (``run_dirs``), as the module says.
    ``log_runs`` is the live-run log's runs (``LiveLog.runs()``). Writes ``FILE_NAME`` under
    ``out`` and returns its content with ``"file"``; ``LiveTauRefused`` before writing anything."""
    from rta.detect import model_pin
    from rta.detect.model_runs import shown_score
    from rta.eval.harness import PRE_FREEZE_WAVES, WorldRun, fit_cutoff
    from rta.freeze import TauFit
    from rta.world.generator import dumps_json

    if len(run_dirs) != len(TUNING_SEEDS):
        raise LiveTauRefused(
            f"give one live tuning run per tuning world ({len(TUNING_SEEDS)} run directories), got"
            f" {len(run_dirs)}"
        )
    pin = model_pin.load() if pin is None else pin
    # Every seed is checked before any run's world is generated, so a reported or burned seed in
    # the second directory is refused before the first one's world is built.
    for directory in run_dirs:
        if directory.is_dir():
            check_seed(directory, _read_json(directory, "summary.json"), _read_json(directory, "live.json"))
    loaded = [_load(Path(d), log_runs, pin, dry_run_records) for d in run_dirs]
    seeds = sorted(run["seed"] for run in loaded)
    if seeds != sorted(TUNING_SEEDS):
        raise LiveTauRefused(
            f"give one live tuning run of each tuning world {list(TUNING_SEEDS)}, got seeds {seeds}"
        )
    loaded.sort(key=lambda run: run["seed"])
    runs = [WorldRun(r["seed"], r["world"], r["decisions"], frozenset()) for r in loaded]
    fit = fit_cutoff(runs, BUDGET)
    kept = ("campaigns_by_wave", "caught_before_by_wave", "benign_fp_customers", "benign_cohort")
    worlds, records = [], {}
    for run, item in zip(runs, loaded, strict=True):
        shown = shown_score(run.seed, run.world, run.decisions, fit["cutoff"])
        live = item["live"]
        worlds.append({"seed": run.seed, "run_id": item["summary"]["run_id"], **{k: shown[k] for k in kept}})
        records[item["summary"]["run_id"]] = {
            "directory": str(item["directory"]),
            "backend": live.get("backend"),
            "model": item["summary"]["stats"].get("model"),
            "allocation": live.get("allocation"),
            "used_in_run": live.get("used_in_run"),
            # The ledger's and the portal's counts per bucket, as reconciled before the world.
            "reconciliation_before_world": live.get("reconciliation"),
            "degradations": live.get("degradations"),  # refusals that degraded a gateway, if any
        }
    dry = any(item["live"].get("backend") == DRY_RUN_BACKEND for item in loaded)
    entry = TauFit(arm=ARM, backend=BACKEND, tau=fit["cutoff"],
                   tuning_benign_fp_customers=fit["benign_fp_customers"],
                   tuning_benign_cohort=fit["benign_cohort"])  # fmt: skip
    report = {
        **fit,
        "arm": ARM,
        "backend": BACKEND,
        "memory": MEMORY,
        "agents": AGENTS,
        "budget": BUDGET,
        "dry_run_records": dry,
        "waves_shown": sorted(PRE_FREEZE_WAVES),
        "worlds": worlds,
        "runs": records,
        # A rehearsal on dry runs is no live replay: it gives no τ for the freeze record.
        "freeze_entry": None if dry else entry.model_dump(),
    }
    out.mkdir(parents=True, exist_ok=True)
    path = out / (DRY_RUN_FILE_NAME if dry else FILE_NAME)
    path.write_bytes(dumps_json(report))
    return {**report, "file": str(path)}
