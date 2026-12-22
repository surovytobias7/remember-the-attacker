"""The public copy of the frozen evaluator report, ``docs/results/eval.json``.

``rta eval --frozen`` scores the saved reported runs, which are not in the repository, so a fresh
clone cannot make its ``eval.json``. This module turns that report into the copy the repository
holds, from which ``rta charts`` and the results page work without the runs:

    uv run python -m rta.eval.published <eval.json of rta eval --frozen> docs/results/eval.json

``public_report`` changes no number. It leaves out ``REMOVED``, three fields of each run's model
record that describe the computer the run was made on: the name of a local log file, the login kind
and what the CLI said when it started. ``problems`` then checks every key of the report against
``KEYS`` and every text against ``WORDS`` and ``SHAPES``, the only ones a report of the frozen study
needs. Any other key or text (a path, an address, a transcript, a customer or an event) is a problem,
and nothing is written; nor is a report that ``rta.eval.charts`` does not accept as the complete
frozen report.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from rta.eval.charts import parse_results

REMOVED = ("attempt_log", "login", "init_seen")
WORDS = frozenset((
    # arms, tests and how a run is made
    "B0", "A", "B", "C", "D", "D-naive", "primary", "H2", "H3", "H4", "H5", "H6", "frozen", "evaluation",
    "model", "rules", "off", "signals", "patterns", "none", "governed", "naive", "run", "medium", "FakeMeko",
    "completed", "failed", "usage limit", "the run did not finish (its process stopped)",
    # versions
    "world-v1.1", "claude-opus-5-5", "2.1.346", "rta/detect/model_pin.json",
    # the protocol's wording of the outcomes (rta.eval.stats)
    "memory (arm C at its own frozen cutoff) caught more wave-2 campaigns early in the reported worlds;"
    " no-difference rejected",
    "finding: difference in the stated direction", "positive, not confirmed", "negative, not confirmed",
))  # fmt: skip
SHAPES = re.compile(
    r"(?:repeat/)?seed-\d+-memory-(?:off|signals|patterns)-(?:rules|model)(?:-poisoning-(?:governed|naive))?"
    r"(?:-\d{8}T\d{6}Z-[0-9a-f]{6})?"  # a run's directory or its run id (rta.detect.reported)
    r"|\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"  # a pause's start or end
    r"|[0-9a-f]{40}|[0-9a-f]{64}"  # a commit or a SHA-256
)
_KEYS = """
    1 2 3 A B B0 C D D-naive a_rate_to_match_c abroad_activity accepted accounts agents all_caught allow
    analyst_load answers answers_from_cache arm arms arms_requested asked asked_only_by_treatment
    avoidable_eur avoidable_share avoidable_transfer_value backend baseline behaviour benign_cohort
    benign_fp_customers benign_fp_rate benign_fp_rate_at_a benign_fp_rate_at_c benign_sessions block both
    budget by_claim by_evidence by_steps c_at_a_cutoff cache cacheCreationInputTokens cacheReadInputTokens
    cached_input_tokens call_seconds calling_seconds calls_per_minute campaigns campaigns_by_wave
    case_share_with_campaign_events cases cases_per_day caught_before_by_wave cells citations_by_claim
    claude-opus-5-5 cli_calls cli_version complete config_sha256 contact_changes corroboration
    cost_and_latency cost_and_latency_per_world count cutoff cutoff_a cutoff_c d days_with_cases degradations
    degraded degraded_worlds delay descriptive device different different_by_claim effort ended events
    events_by_claim failed failure fallback_reasons fallbacks family feasible file first_flag flagged
    fp_per_campaign_caught fresh from_cache from_run gateways generator_version
    genuine_customers_with_exact_match guard_passes header hold indicator indicator_and_pattern
    indicator_and_recall inputTokens input_tokens invalid_answer landlord_payee later later_by_evidence
    later_identifier_enough lift_pp login mean mean_minutes mean_steps median_minutes median_steps
    median_stored memory memory_calls memory_evidence memory_searches memory_weight missed_without_memory
    misses mode model model_call_seconds model_calls model_fallbacks most_held most_returned n_live name
    neither new_devices no_fallback none only_baseline only_treatment outputTokens output_tokens p p_holm
    parallel password_resets patterns pause_seconds pauses per_100_sessions per_arm per_world pin pins
    planned_until poisoning poisoning_arms prefetch primary reason reasons recorded records repeat_of repeats
    restores retries retry_reasons returned ring_accounts_flagged_share ring_after_confirmation role run
    run_id runnable runs runs_used same schema_sha256 sd seconds seed seeds share share_with_campaign_events
    shared_devices signals spread started status step_up step_ups step_ups_per_100_benign_sessions steps
    strict sum_d support sweep sweep_without_points system_prompt_sha256 targeted_actions tau this_run
    time_early tokens total total_eur transaction treatment tuning_benign_fp tuning_freeze_commit unused
    updates verdict views views_asked wave wave1_caught_before wave1_minutes_early wave1_steps_early
    wave2_caught_before wave2_caught_before_at_a wave2_caught_before_at_c wave2_minutes_early
    wave2_steps_early wave3_caught_before wave3_minutes_early wave3_steps_early waves_shown without_points
    worlds worlds_over_budget worlds_over_guard_margin
"""
# Every key of the report. "usage limit" is a pause's reason, counted by reason.
KEYS = frozenset({"usage limit", *_KEYS.split()})


def public_report(report: Mapping[str, Any]) -> dict[str, Any]:
    """A copy of ``report`` without the ``REMOVED`` fields of its model records."""
    public = json.loads(json.dumps(report))
    for record in public["runs"]["records"]:
        for field in REMOVED:
            (record.get("model") or {}).pop(field, None)
    return public


def problems(value: Any, where: str = "report") -> Iterator[str]:
    """Every key or text of ``value`` that is not one a public report needs."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key not in KEYS:
                yield f"{where} has the key {key!r}"
            yield from problems(item, f"{where}.{key}")
    elif isinstance(value, list):
        for position, item in enumerate(value):
            yield from problems(item, f"{where}[{position}]")
    elif isinstance(value, str) and value not in WORDS and not SHAPES.fullmatch(value):
        yield f"{where} is {value!r}"


def write_public(source: Path, target: Path) -> list[str]:
    """Write the public copy of ``source`` to ``target``, unless it has problems, which are returned."""
    try:
        report = json.loads(source.read_text("utf-8"))
        parse_results(report)
    except ValueError as error:  # no JSON, or a ResultsError
        return [f"not a complete frozen report: {error}"]
    public = public_report(report)
    found = list(problems(public))
    if not found:
        target.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(public, indent=2, sort_keys=True) + "\n"
        target.write_text(text, "utf-8", newline="\n")
    return found


def main(argv: Sequence[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m rta.eval.published <eval.json of rta eval --frozen> <public copy>")
        return 2
    source, target = map(Path, argv)
    found = write_public(source, target)
    if found:
        print(f"not written, {len(found)} problems:")
        print("\n".join(found[:20]))
        return 2
    print(f"written {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
