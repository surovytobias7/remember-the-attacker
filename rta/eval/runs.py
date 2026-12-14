"""Run records of ``rta eval``, and what the report reads from them: the result header, failed
runs and repeats, usage-limit pauses, and cost and latency per 1,000 events.

**One record per replay**: an arm's run of one world, tuning or evaluation. Arms with the same
agents, memory and poisoning share one replay (``Arm.run_key``), so a record names every arm it
serves. The fields (documented in docs/evaluation-harness.md, "Run records"):

- ``run_id``, ``arms``, ``seed``, ``role`` (``tuning`` or ``evaluation``), ``backend`` (always
  ``FakeMeko`` until the live path exists), ``agents``, ``memory``, ``poisoning``;
- ``events``: the world's events (injected contacts of the poisoning arms not counted);
- ``memory_calls``: the Meko calls the replay made (signal and pattern writes, searches,
  conversation turns, and the poisoning arms' logged contacts), each one call;
- ``seconds``: wall-clock time of the replay, its parallel prefetch included;
- ``model``: the model record (``rta.detect.agents.model_stats``) for a model run, else ``None``;
- ``model_fallbacks``: channel observations whose model call fell back to the rules;
- ``pauses`` and ``pause_seconds``: usage-limit and login pauses of its model calls;
- ``status`` (``completed`` or ``failed``), ``failure`` (the reason, or ``None``) and
  ``repeat_of`` (the run id of the failed run a repeat replaces). The protocol counts any rules
  fallback as an infrastructure failure. The harness repeats no run yet, so ``repeat_of`` is
  always ``None``; a run that ends the command (``--no-fallback``) leaves no report.

Records hold counts and timings only: no decision, score, label or campaign.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from rta.world.generator import GENERATOR_VERSION

BACKEND = "FakeMeko"
NOT_FROZEN = "not frozen"
# Token counts per cost column, from the CLI's usage keys (``rta.detect.claude_cli._usage``): the
# CLI reports cache reads and cache writes apart from ``inputTokens``, and most input is cached.
TOKEN_COLUMNS = {
    "input": ("inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens"),
    "cached_input": ("cacheReadInputTokens", "cacheCreationInputTokens"),
    "output": ("outputTokens",),
}
# The values of the protocol's result header ("Runs and reruns") that the freeze record provides.
FROZEN_FIELDS = ("tuning_freeze_commit", "model", "cli_version", "n_live", "tau")


def run_record(
    *,
    run_id: str,
    seed: int,
    role: str,
    agents: str,
    memory: str,
    poisoning: str,
    events: int,
    stats: Mapping[str, Any],
    fallbacks: int,
    seconds: float,
) -> dict[str, Any]:
    """The record of one replay from its run statistics (``RunResult.stats``)."""
    model = stats.get("model")
    pauses = list(model.get("pauses", [])) if model else []
    poisoned = stats.get("poisoning") or {}
    memory_calls = (
        stats.get("memory_writes", 0)
        + stats.get("memory_recalls", 0)
        + stats.get("turns_logged", 0)
        + poisoned.get("contact_turns_logged", 0)
    )
    failure = None
    if fallbacks:
        reasons = (model or {}).get("fallback_reasons") or {}
        detail = ", ".join(f"{k} {v}" for k, v in sorted(reasons.items()))
        failure = f"rules-only fallback in {fallbacks} channel observations" + (
            f" ({detail})" if detail else ""
        )
    return {
        "run_id": run_id,
        "arms": [],
        "seed": seed,
        "role": role,
        "backend": BACKEND,
        "agents": agents,
        "memory": memory,
        "poisoning": poisoning,
        "events": events,
        "memory_calls": memory_calls,
        "seconds": round(seconds, 2),
        "model": model,
        "model_fallbacks": fallbacks,
        "pauses": pauses,
        "pause_seconds": sum(p.get("seconds", 0) for p in pauses),
        "status": "failed" if fallbacks else "completed",
        "failure": failure,
        "repeat_of": None,
    }


def header(
    frozen: Mapping[str, Any] | None,
    *,
    arms: Sequence[str],
    fitted_tau: Mapping[str, int],
    records: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """The protocol's result header: the generator version, the tuning freeze commit, the model
    id, the CLI version, N_live and every arm's τ. ``frozen`` holds the frozen values (from the
    freeze record, once it exists); a value it lacks is ``None``, printed as "not frozen". Next to
    them, ``this_run`` says what this run used: the τ it fitted and the model pin of its model
    calls (``None`` when no model was called)."""
    frozen = dict(frozen or {})
    check_frozen(frozen)
    pins = {(r["model"]["pin"]["model"], r["model"]["pin"]["cli_version"])
            for r in records if r["model"] and "pin" in r["model"]}  # fmt: skip
    model, cli = next(iter(pins)) if len(pins) == 1 else (None, None)
    tau = frozen.get("tau") or {}
    return {
        "generator_version": GENERATOR_VERSION,
        "tuning_freeze_commit": frozen.get("tuning_freeze_commit"),
        "model": frozen.get("model"),
        "cli_version": frozen.get("cli_version"),
        "n_live": frozen.get("n_live"),
        "tau": {name: tau.get(name) for name in arms},
        "this_run": {"tau": dict(fitted_tau), "model": model, "cli_version": cli, "pins": len(pins)},
    }


def check_frozen(frozen: Mapping[str, Any]) -> None:
    """Refuse frozen header values of the wrong shape: an unknown key, or a ``tau`` that is not a
    mapping from known arm names to integer cutoffs."""
    from rta.eval.arms import ARMS

    unknown = set(frozen) - set(FROZEN_FIELDS)
    if unknown:
        raise ValueError(f"unknown header fields: {', '.join(sorted(unknown))}")
    tau = frozen.get("tau")
    if tau is None:
        return
    if not isinstance(tau, Mapping):
        raise ValueError("the frozen tau must map arm names to cutoffs")
    names = {arm.name for arm in ARMS}
    bad = sorted(str(k) for k in tau if k not in names)
    if bad:
        raise ValueError(f"unknown arms in the frozen tau: {', '.join(bad)}")
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in tau.values()):
        raise ValueError("every frozen tau must be an integer cutoff")


def mismatches(header: Mapping[str, Any]) -> list[str]:
    """The frozen values that differ from what this run used: a τ, the model or the CLI version."""
    run = header["this_run"]
    out = [
        f"tau of {name}: frozen {value}, fitted {run['tau'][name]}"
        for name, value in header["tau"].items()
        if value is not None and name in run["tau"] and run["tau"][name] != value
    ]
    for field, label in (("model", "model"), ("cli_version", "CLI version")):
        if header[field] is not None and run[field] is not None and header[field] != run[field]:
            out.append(f"{label}: frozen {header[field]}, used {run[field]}")
    return out


def failed_runs(records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    keys = ("run_id", "arms", "seed", "role", "backend", "failure")
    return [{k: r[k] for k in keys} for r in records if r["status"] == "failed"]


def repeats(records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    keys = ("run_id", "arms", "seed", "role", "backend", "repeat_of")
    return [{k: r[k] for k in keys} for r in records if r["repeat_of"] is not None]


def pauses(records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Pauses per arm, backend and world: one row per replay (tuning and evaluation), zero rows
    included, with each pause's reason."""
    return [
        {
            "arms": r["arms"],
            "backend": r["backend"],
            "seed": r["seed"],
            "role": r["role"],
            "pauses": len(r["pauses"]),
            "seconds": r["pause_seconds"],
            "reasons": dict(Counter(p.get("reason", "") for p in r["pauses"])),
        }
        for r in records
    ]


def cost_and_latency(records: Iterable[Mapping[str, Any]], arm: str) -> dict[str, Any]:
    """Cost and latency per 1,000 events of ``arm``'s evaluation runs (docs/evaluation-harness.md):
    model CLI calls (retries included), input tokens (cache reads and writes included, and the
    cached part apart), output tokens, memory calls, and seconds of
    wall-clock replay time less pause time. Model calls answered from the disk cache (a resumed
    run) cost nothing here and are counted apart. ``None`` where the run had no model record
    with that count (a test runner)."""
    rows = [r for r in records if arm in r["arms"] and r["role"] == "evaluation"]
    events = sum(r["events"] for r in rows)
    model_rows = [r for r in rows if r["agents"] == "model"]

    def total(get: Any) -> float | None:
        values = [get(r["model"] or {}) for r in model_rows]
        if any(v is None for v in values):
            return None
        return float(sum(values))

    def per(value: float | None) -> float | None:
        return None if value is None or not events else round(1000 * value / events, 2)

    calls = total(lambda m: m.get("cli_calls"))
    tokens: dict[str, float | None] = {}
    for column, kinds in TOKEN_COLUMNS.items():
        tokens[column] = total(
            lambda m, kinds=kinds: (
                sum(c.get(k, 0) for c in m["tokens"].values() for k in kinds) if "tokens" in m else None
            )
        )
    seconds = sum(max(0.0, r["seconds"] - r["pause_seconds"]) for r in rows)
    return {
        "worlds": len(rows),
        "events": events,
        "model_calls": per(calls),
        "input_tokens": per(tokens["input"]),
        "cached_input_tokens": per(tokens["cached_input"]),
        "output_tokens": per(tokens["output"]),
        "answers_from_cache": total(lambda m: (m.get("answers") or {}).get("from_cache")),
        "memory_calls": per(sum(r["memory_calls"] for r in rows)),
        "seconds": per(seconds),
        "model_call_seconds": per(total(lambda m: m.get("call_seconds"))),
    }
