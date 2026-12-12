"""The pinned model configuration (``model_pin.json``) and the check every model run makes at its start.

The evaluation protocol's tuning freeze commit pins the full model id, the CLI version, the
system prompts, the tool settings, the isolated configuration and the retry schedule, with one
expected hash per agent of the effective system prompt and settings ("Isolated CLI configuration").
``model_pin.json``, committed next to this module, holds all of them. A run computes the same
values from the code, adds the installed CLI's version, and refuses to start when anything
differs: a prompt, schema, flag or setting changed in code without a new pin, or the CLI updated
itself. ``rta model pin`` rewrites the file after a deliberate change, so every change to what
the model sees shows up as a diff of this file in the commit that makes it.

Left out of every hash, because they change per call or per run: the case input (the stdin
prompt), the working directory's and the configuration directory's paths, the session id, the
login and the date. The system prompts hold no date, and ``--system-prompt`` replaces the CLI's
default prompt with its per-machine sections.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from rta.detect.agents import MODEL, SCHEMA, system_prompt
from rta.detect.claude_cli import (
    CLI_TIMEOUT_SECONDS,
    EFFORT,
    EXPECTED_INIT,
    FLAGS,
    LOGIN_MARGIN_SECONDS,
    PINNED_ENV,
    SETTINGS,
    canonical,
)
from rta.detect.features import CHANNELS

PIN_FILE = Path(__file__).with_name("model_pin.json")

# The retry schedule ("Failed calls and usage limits"): a failed or invalid answer is retried with
# the same input up to three times, after these waits.
RETRY_WAITS_SECONDS = (10, 60, 300)
# A usage-limit stop waits until the window resets plus this margin, or, when the CLI gives no
# reset time, this long; then the same call runs again. It is not a retry. The
# MAX_USAGE_LIMIT_STOPS-th stop of the same call (after that many minus one pauses) ends its
# retries: the call counts as one whose retries ran out.
USAGE_LIMIT_MARGIN_SECONDS = 60
USAGE_LIMIT_UNKNOWN_RESET_SECONDS = 15 * 60
MAX_USAGE_LIMIT_STOPS = 50


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def from_code() -> dict[str, Any]:
    """Everything the pin holds that the code determines (all but the CLI version)."""
    return {
        "model": MODEL,
        "effort": EFFORT,
        "flags": list(FLAGS),
        "settings": SETTINGS,
        "env": PINNED_ENV,
        "init": EXPECTED_INIT,
        "schema_sha256": sha256(canonical(SCHEMA)),
        "system_prompt_sha256": {c: sha256(system_prompt(c)) for c in CHANNELS},
        "retry": {
            "waits_seconds": list(RETRY_WAITS_SECONDS),
            "retried": "transport errors, timeouts, CLI and server errors, invalid answers",
            "not_retried": "a refusal, an answer from another model, a configuration mismatch",
            "timeout_seconds": CLI_TIMEOUT_SECONDS,
            "usage_limit_margin_seconds": USAGE_LIMIT_MARGIN_SECONDS,
            "usage_limit_unknown_reset_seconds": USAGE_LIMIT_UNKNOWN_RESET_SECONDS,
            "max_usage_limit_stops_per_call": MAX_USAGE_LIMIT_STOPS,
            "usage_limit_stops": (
                f"a call's stop number {MAX_USAGE_LIMIT_STOPS} ends its retries, with no pause"
            ),
            "login_margin_seconds": LOGIN_MARGIN_SECONDS,
        },
    }


def config_hashes(pin: dict[str, Any]) -> dict[str, str]:
    """One hash per agent of its effective system prompt and settings: model, CLI version, effort,
    flags, settings file, pinned environment, expected init, schema and its own system prompt."""
    shared = {k: pin[k] for k in ("model", "cli_version", "effort", "flags", "settings", "env", "init")}
    return {
        channel: sha256(
            canonical({**shared, "schema_sha256": pin["schema_sha256"], "system_prompt_sha256": digest})
        )
        for channel, digest in pin["system_prompt_sha256"].items()
    }


def build(cli_version: str) -> dict[str, Any]:
    pin = {"cli_version": cli_version, **from_code()}
    pin["config_sha256"] = config_hashes(pin)
    return pin


def load(path: Path = PIN_FILE) -> dict[str, Any]:
    return json.loads(path.read_text("utf-8"))


def write(cli_version: str, path: Path = PIN_FILE) -> dict[str, Any]:
    pin = build(cli_version)
    path.write_text(json.dumps(pin, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return pin


def mismatches(pin: dict[str, Any], cli_version: str) -> list[str]:
    """What differs between the committed pin and this code with this CLI (names only)."""
    expected = build(cli_version)
    return [key for key in sorted(set(expected) | set(pin)) if pin.get(key) != expected.get(key)]
