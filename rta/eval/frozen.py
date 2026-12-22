"""``rta eval --frozen``: score the reported worlds from the frozen cutoffs and the existing runs.

After the tuning freeze every arm's τ is fixed in the freeze record (``rta.freeze``), and every arm
runs every reported world once ("One replay serves every cutoff"; "Runs and reruns"). Replaying
the tuning worlds to refit τ, or the reported worlds to score them, would break that rule and
spend the model and Meko calls twice. ``run_frozen_eval`` therefore replays nothing and fits
nothing: it reads each arm's τ from the record and each arm's run of each world from the run
outputs that ``rta reported`` (``rta.detect.reported``) wrote, and scores them with the same code
as ``run_eval`` (``rta.eval.harness.evaluate``). It constructs no model client, runner, agent or
Meko gateway.

**Where a run is found.** The runs are those ``rta reported`` (``rta.detect.reported``) writes.
Under one runs directory, an arm's run of world ``s`` is the directory named by the arm's fixed id,
``run_id_for(s, memory, agents, poisoning)`` (for example ``seed-3-memory-patterns-model``), with
``summary.json`` and ``decisions.jsonl``. Its one allowed repeat is the same arm's run written
under ``repeat/`` (``<runs>/repeat/<arm id>``). Every run and repeat has a run id of its own (W5,
F8): the arm's fixed id, its UTC start and a random suffix (``rta.detect.reported.new_run_id``). A
failed run's ``failure.json`` (or its ``run.json``) names its run id and reason. The report lists,
per arm and world, the run id used, its directory and the run id of the failed run it replaces.

**Which run is used** ("Runs and reruns": one run per arm, backend and world; at most one repeat,
only after an infrastructure failure, and the repeat replaces the failed run):

- a first run whose summary can be read must be this arm's run of this world (a run id of this
  arm and world, seed, agents, memory, poisoning, generator version, cutoff), or the evaluation is
  refused;
- the first run is **failed** when its outputs are incomplete (a crash: a missing or unreadable
  ``summary.json`` or ``decisions.jsonl``), ``rta reported`` recorded a failure for it
  (``failure.json``, whose reason the report gives), its summary lists memory writes in doubt
  (``in_doubt``), its model record shows a rules-only fallback, or it ran under another model pin
  (another model, CLI version or configuration hash: an infrastructure failure, not a wrong file).
  Then its repeat is used, and it must pass every check below; if it does not, or there is none,
  the evaluation is refused (a second repeat is never allowed);
- otherwise the first run is used, and a repeat next to it is refused, because a run is repeated
  only after a failure, and choosing between two good runs would choose by result.

**Checks** on the run that is used; any failure refuses the whole evaluation and names the run: its
run id is a new one of this arm and world (and a repeat's is not the failed run's, and names it as
``repeat_of``), its seed, agents, memory and poisoning are the arm's; its summary lists its
degradations (B12) and no write in doubt (an empty ``in_doubt``), and it has no ``failure.json``;
its cutoff is the arm's frozen τ; its generator version is the code's (which the record's equals);
its ``decisions.jsonl`` has the SHA-256 its summary records, so the decisions are the run's own; a
model run ran under the pinned model, CLI version, effort, configuration hashes and prompt and
schema hashes, strict (``no_fallback``), with a
per-run answer cache (``run`` or ``off``), and its record counts its fallbacks (0), its answers from
the cache (0: a run starts with no cached model answers), its CLI calls, call seconds, tokens and
pauses; a rules run has no model record; its statistics count its memory writes, recalls and logged
turns; its decisions are exactly one per world event, each with its event's time and account, a case
id or none, an integer score from 0 to 100 and the policy's action at τ
(``rta.detect.pipeline.action_for``); a poisoning arm's summary is its own arm's, of the current
script, with a count of logged contact turns and counts of citing decisions and of citations per
scripted claim that are exactly those of its recorded list of citing decisions. A record that is
missing or not valid refuses the evaluation before any run is read.

Arm C's ``trace.jsonl`` is read for three descriptions only, the memory evidence of its catches
(``rta.eval.evidence``), its flags without the points for memory (``rta.eval.weight``) and what its memory
searches had to choose from (``rta.eval.searches``): traces that do not belong to the run's decisions
refuse the evaluation, and a run without traces leaves all three out.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rta import freeze
from rta.detect.reported import FAILURE, STARTED, is_run_id_of, summary_failure
from rta.detect.run import run_id_for
from rta.detect.score import shown_waves
from rta.eval import added_rows, searches, targeted
from rta.eval import evidence as memory_evidence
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
ACTIONS = frozenset({"allow", "step_up", "hold", "block"})  # rta.detect.pipeline.action_for
FLAGGED = frozenset({"hold", "block"})  # the actions at or above τ
# The run statistics the report reads (``rta.eval.runs.run_record``'s memory calls).
STATS_COUNTS = ("memory_writes", "memory_recalls", "turns_logged")
MAX_SCORE = 100


class FrozenEvalError(ValueError):
    """The frozen evaluation cannot run: no valid record, or a run that is missing or not usable."""


class _Incomplete(Exception):
    """A run's outputs are missing or cannot be read: the run did not finish. ``partial`` holds its
    summary (with no decisions) when only that could be read, so its identity is still checked."""

    def __init__(self, message: str, partial: _Loaded | None = None) -> None:
        super().__init__(message)
        self.partial = partial


@dataclass
class _Loaded:
    name: str  # the run's directory under the runs directory: <arm id>, or repeat/<arm id>
    summary: dict[str, Any]
    decisions: list[dict[str, Any]]
    decisions_sha256: str


def reported_worlds(record: freeze.FreezeRecord) -> list[int]:
    """The worlds the frozen evaluation scores: the primary test's list, which every confirmatory
    list equals (FakeMeko over seeds 3-22, checked by ``rta.freeze``). Tests replace this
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

    commit = (
        git("rev-parse", "--verify", "--quiet", f"refs/tags/{FREEZE_TAG}^{{commit}}").decode("ascii").strip()
    )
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
    except (OSError, ValueError) as exc:
        raise _Incomplete(f"{name}: its outputs are incomplete ({exc.__class__.__name__}: {exc})") from None
    if not isinstance(summary, dict):
        raise _Incomplete(f"{name}: its outputs are incomplete (its summary is not an object)")
    partial = _Loaded(name, summary, [], "")
    try:
        raw = (directory / "decisions.jsonl").read_bytes()
        decisions = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    except (OSError, ValueError) as exc:
        message = f"{name}: its outputs are incomplete ({exc.__class__.__name__}: {exc})"
        raise _Incomplete(message, partial) from None
    if not all(isinstance(d, dict) for d in decisions):
        raise _Incomplete(f"{name}: its outputs are incomplete (a decision is not an object)", partial)
    return _Loaded(name, summary, decisions, hashlib.sha256(raw).hexdigest())


def _model(run: _Loaded) -> dict[str, Any] | None:
    stats = run.summary.get("stats")
    return stats.get("model") if isinstance(stats, dict) else None


def _count(value: Any) -> bool:
    """A non-negative integer (never a boolean)."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _fallbacks(run: _Loaded) -> int:
    """The run's rules-only fallbacks by its model record; 0 when it has no valid count, which
    ``_problems`` refuses."""
    model = _model(run)
    value = model.get("fallbacks") if isinstance(model, dict) else None
    return value if _count(value) else 0


def _identity_problems(run: _Loaded, arm: Arm, seed: int, tau: int) -> list[str]:
    """Whether ``run`` is ``arm``'s run of ``seed`` at ``tau`` at all: checked before a failure of
    it is accepted as the reason for its repeat, so a wrong file is never taken for a failed run."""
    s = run.summary
    slot = run_id_for(seed, arm.memory, arm.agents, arm.poisoning)
    problems = (
        []
        if is_run_id_of(s.get("run_id"), slot)
        else [f"run_id is {s.get('run_id')!r}, not a new run id of {slot} (rta reported makes them)"]
    )
    expected = {
        "seed": seed,
        "agents": arm.agents,
        "memory": arm.memory,
        "poisoning": arm.poisoning,
        "generator_version": GENERATOR_VERSION,
        "cutoff": tau,
    }
    return problems + [
        f"{key} is {s.get(key)!r}, expected {value!r}"
        for key, value in expected.items()
        if s.get(key) != value
    ]


def _problems(run: _Loaded, arm: Arm, seed: int, tau: int, world: WorldData) -> list[str]:
    """Why ``run`` cannot serve as ``arm``'s run of ``seed`` at ``tau``: every mismatch found."""
    s = run.summary
    out = _identity_problems(run, arm, seed, tau)
    if not isinstance(s.get("stats"), dict) or not isinstance(s.get("seconds"), (int, float)):
        out.append("its summary has no run statistics or seconds")
        return out
    missing = [key for key in STATS_COUNTS if not _count(s["stats"].get(key))]
    if missing:
        out.append(f"its run statistics have no count of {', '.join(missing)}")
    if not isinstance(s.get("degradations"), list):
        out.append("its summary has no list of degradations")
    if s.get("in_doubt") != []:
        out.append("its summary has no empty list of writes in doubt (in_doubt)")
    if s.get("decisions_sha256") != run.decisions_sha256:
        out.append("its decisions.jsonl is not the one its summary records (decisions_sha256)")
    out += _model_problems(_model(run), arm)
    out += _decision_problems(run.decisions, world, tau)
    if arm.poisoning != "none":
        out += _poisoning_problems(s["stats"].get("poisoning"), arm)
    return out


def _pin_problems(run: _Loaded, pin: Mapping[str, Any]) -> list[str]:
    """A model run's pin values that are not the pinned ones: an infrastructure failure."""
    model = _model(run)
    if not isinstance(model, dict) or not isinstance(model.get("pin"), dict):
        return []
    return [
        f"model pin {key} is {model['pin'].get(key)!r}, pinned {pin[key]!r}"
        for key in PIN_KEYS
        if model["pin"].get(key) != pin[key]
    ]


def _model_problems(model: Any, arm: Arm) -> list[str]:
    if arm.agents == "rules":
        return ["a rules run has a model record"] if model is not None else []
    if not isinstance(model, dict) or not isinstance(model.get("pin"), dict):
        return ["a model run has no model record with its pin"]
    out = []
    if model.get("cache") not in ("run", "off"):
        # "shared" lets a run reuse another run's answers (rta.detect.model_client): no fresh sample.
        out.append(f"the model client's answer cache was {model.get('cache')!r}, not per run")
    if model.get("no_fallback") is not True:
        out.append("the model client was not strict (no_fallback is not true)")
    if not _count(model.get("fallbacks")):
        out.append("the model record has no count of fallbacks")
    answers = model.get("answers")
    from_cache = answers.get("from_cache") if isinstance(answers, dict) else None
    if not _count(from_cache):
        out.append("the model record has no count of answers from the cache")
    elif from_cache:
        out.append("some model answers came from the cache (a run starts with no cached answers)")
    # What the report reads from the record (rta.eval.runs: pauses, cost and latency).
    if not _count(model.get("cli_calls")):
        out.append("the model record has no count of CLI calls")
    if not _seconds(model.get("call_seconds")):
        out.append("the model record has no call seconds")
    tokens = model.get("tokens")
    if not isinstance(tokens, dict) or not all(
        isinstance(counts, dict) and all(map(_count, counts.values())) for counts in tokens.values()
    ):
        out.append("the model record has no token counts")
    pauses = model.get("pauses")
    if not isinstance(pauses, list) or not all(
        isinstance(p, dict) and _seconds(p.get("seconds")) for p in pauses
    ):
        out.append("the model record has no list of pauses with their seconds")
    return out


def _seconds(value: Any) -> bool:
    """A non-negative number of seconds (never a boolean)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def _decision_problems(decisions: Sequence[Mapping[str, Any]], world: WorldData, tau: int) -> list[str]:
    ids = [e["event_id"] for e in world.events]
    got = [d.get("event_id") for d in decisions]
    if (
        not all(isinstance(g, str) for g in got)
        or len(got) != len(ids)
        or len(set(got)) != len(got)
        or (set(got) != set(ids))
    ):
        return [f"its decisions are not one per world event ({len(got)} decisions, {len(ids)} events)"]
    from rta.detect.pipeline import STEP_UP_AT

    events = {e["event_id"]: e for e in world.events}
    for d in decisions:
        event = events[d["event_id"]]
        score, action, case_id = d.get("score"), d.get("action"), d.get("case_id", "")
        name = f"decision {d['event_id']}"
        if d.get("ts") != event["ts"] or d.get("account_id") != event["account_id"]:
            return [f"{name} does not have its event's time and account"]
        if not (case_id is None or (isinstance(case_id, str) and case_id)):
            return [f"{name} has no case id (a string, or null outside a case)"]
        if not _count(score) or score > MAX_SCORE:
            return [f"{name} has no integer score from 0 to {MAX_SCORE}"]
        if action not in ACTIONS:
            return [f"{name} has no action of the policy ({action!r})"]
        # rta.detect.pipeline.action_for: hold or block at τ; below it, a step-up exactly in an open
        # case at STEP_UP_AT or more; otherwise allow.
        step_up = score < tau and case_id is not None and score >= STEP_UP_AT
        expected = FLAGGED if score >= tau else {"step_up"} if step_up else {"allow"}
        if action not in expected:
            return [f"{name}: action {action} at score {score} is not the policy's at τ = {tau}"]
    return []


def _poisoning_problems(poisoned: Any, arm: Arm) -> list[str]:
    from rta.detect.poisoning import SCRIPT, SCRIPT_VERSION

    if not isinstance(poisoned, dict):
        return ["a poisoning run has no citation counts"]
    out = []
    if poisoned.get("arm") != arm.name:
        out.append(f"its poisoning counts are arm {poisoned.get('arm')!r}'s, not {arm.name}'s")
    if poisoned.get("script") != SCRIPT_VERSION:
        out.append(f"its poisoning script is {poisoned.get('script')!r}, not {SCRIPT_VERSION!r}")
    citing, by_claim = poisoned.get("decisions_citing_injected_claims"), poisoned.get("citations_by_claim")
    claims = {claim.key for claim in SCRIPT}
    if not _count(citing):
        out.append("a poisoning run has no count of decisions citing an injected claim")
    if not isinstance(by_claim, dict) or set(by_claim) != claims or not all(map(_count, by_claim.values())):
        out.append("a poisoning run has no count per scripted claim")
    elif _count(citing):
        # The counts are those of the recorded citing decisions (rta.detect.poisoning.summarize):
        # one entry per decision, each citing one or more scripted claims, each at most once.
        entries = poisoned.get("citing_decisions")
        valid = isinstance(entries, list) and all(
            isinstance(e, dict)
            and isinstance(e.get("claims"), dict)
            and e["claims"]
            and set(e["claims"]) <= claims
            for e in entries
        )
        if not valid:
            out.append("a poisoning run has no list of its citing decisions and their claims")
        else:
            counted = Counter(key for e in entries for key in e["claims"])
            if len(entries) != citing or len({str(e.get("event_id")) for e in entries}) != len(entries):
                out.append("its count of citing decisions is not its list of citing decisions")
            if any(by_claim[key] != counted.get(key, 0) for key in claims):
                out.append("its citations by claim are not those of its citing decisions")
    if not _count(poisoned.get("contact_turns_logged")):
        out.append("a poisoning run has no count of logged contact turns")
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

    def check_identity(run: _Loaded) -> None:
        identity = _identity_problems(run, arm, seed, tau)
        if identity:
            raise FrozenEvalError(
                f"arm {arm.name}, world {seed}: run {run_id} is not this arm's run of this world:"
                f" {'; '.join(identity)}"
            )

    try:
        first = _read(first_dir, run_id)
        check_identity(first)
        pinned = _pin_problems(first, pin)
        if _fallbacks(first):
            failure = f"rules-only fallback in {_fallbacks(first)} channel observations"
        elif pinned:
            failure = f"another model pin ({'; '.join(pinned)})"
        else:
            failure = _recorded_failure(first_dir, first)
    except _Incomplete as exc:
        first, failure = exc.partial, str(exc)
        if first is not None:  # its summary was read: it must be this arm's run of this world
            check_identity(first)
        failure = _recorded_failure(first_dir, first) or failure  # rta reported's own reason
    if failure is None and first is not None:
        problems = _problems(first, arm, seed, tau, world)  # its pin was checked above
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
    if (repeat_failure := _recorded_failure(repeat_dir, repeat)) is not None:
        raise FrozenEvalError(
            f"arm {arm.name}, world {seed}: the repeat {repeat_name} failed too ({repeat_failure});"
            " at most one repeat per arm, backend and world"
        )
    failed_id = _failed_run_id(first_dir, first)
    problems = _pin_problems(repeat, pin) + _problems(repeat, arm, seed, tau, world)
    if failed_id is not None and repeat.summary.get("run_id") == failed_id:
        problems.append("its run id is the failed run's (a repeat gets a new run id)")
    if failed_id is not None and repeat.summary.get("repeat_of") != failed_id:
        named = repeat.summary.get("repeat_of")
        problems.append(f"its repeat_of is {named!r}, not the failed run {failed_id}")
    if problems:
        raise FrozenEvalError(
            f"arm {arm.name}, world {seed}: run {repeat_name} does not match: {'; '.join(problems)}"
        )
    return repeat, {"run_id": failed_id or run_id, "failure": failure, "loaded": first}


def _recorded_failure(directory: Path, loaded: _Loaded | None) -> str | None:
    """A failure that ``rta reported`` recorded (``failure.json``) or that the run's summary shows
    (a rules-only fallback or memory writes in doubt, ``in_doubt``), or None."""
    try:
        value = json.loads((directory / FAILURE).read_text("utf-8"))
    except FileNotFoundError:
        value = None
    except (OSError, ValueError):
        return "its failure.json cannot be read"
    if value is not None:
        reason = value.get("failure") if isinstance(value, dict) else None
        return str(reason) if reason else "its failure.json gives no reason"
    return summary_failure(loaded.summary) if loaded is not None else None


def _failed_run_id(directory: Path, loaded: _Loaded | None) -> str | None:
    """A failed run's own run id: from its ``failure.json``, its ``run.json`` or its summary."""
    for name in (FAILURE, STARTED):
        try:
            value = json.loads((directory / name).read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(value, dict) and isinstance(value.get("run_id"), str):
            return value["run_id"]
    run_id = loaded.summary.get("run_id") if loaded is not None else None
    return run_id if isinstance(run_id, str) else None


def _from_traces(
    directory: Path, run: _Loaded, world: WorldData, waves: frozenset[int]
) -> tuple[dict[str, memory_evidence.Evidence], dict[str, searches.Searches]] | None:
    """The memory evidence and the memory searches of arm C's run, from its traces; None without them."""
    try:
        return memory_evidence.read(
            directory, run.decisions, run.summary["run_id"],
            lambda traces: (
                memory_evidence.of_run(traces, run.decisions), searches.of_run(world, traces, waves)
            ),
        )  # fmt: skip
    except memory_evidence.TraceError as exc:
        raise FrozenEvalError(f"arm C, world {world.seed}: run {run.name}: {exc}") from None


def _record(run: _Loaded, arm: Arm, world: WorldData) -> dict[str, Any]:
    s = run.summary
    return records.run_record(
        run_id=s["run_id"], seed=s["seed"], role="evaluation", agents=arm.agents, memory=arm.memory,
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
            run["used"].append({"seed": seed, "run": chosen.name, "run_id": chosen.summary["run_id"],
                                "repeat_of": record_["repeat_of"],
                                "degradations": chosen.summary["degradations"]})  # fmt: skip
            if arm.available:
                found = (
                    _from_traces(runs_dir / chosen.name, chosen, world, waves) if arm.name == "C" else None
                )
                run["worlds"].append(WorldRun(seed, world, chosen.decisions, waves, *(found or ())))
            else:
                poisoned = chosen.summary["stats"]["poisoning"]
                actions = targeted.of_run(world, chosen.decisions, waves)
                scored = WorldRun(seed, world, chosen.decisions, waves)
                run["worlds"].append({"seed": seed, "run": scored,
                                      "citing": poisoned["decisions_citing_injected_claims"],
                                      "by_claim": poisoned["citations_by_claim"],
                                      "targeted": actions})  # fmt: skip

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
    from rta.eval.arms import ARMS

    report["header"] = records.header(
        header_values,
        arms=[arm.name for arm in ARMS],  # every arm's frozen τ is printed, evaluated or not
        fitted_tau={arm.name: run_of(arm)["cutoff"] for arm in wanted},
        records=used,
    )
    report["descriptive"]["cost_and_latency"] = {n: records.cost_and_latency(used, n) for n in names}
    report["descriptive"]["cost_and_latency_per_world"] = added_rows.cost_per_world(used, names)
    report["runs_used"] = [
        {"arms": arms_of(run), **u}
        for run in runs.values()
        for u in sorted(run["used"], key=lambda u: u["seed"])
    ]
    from rta.eval import degraded

    report["degraded_worlds"] = degraded.summarize(report["runs_used"])  # B12
    report["runs"] = {
        "records": [*used, *failed],
        "failed": records.failed_runs(failed),
        "repeats": records.repeats(used),
        "pauses": records.pauses([*used, *failed]),
    }
    return report
