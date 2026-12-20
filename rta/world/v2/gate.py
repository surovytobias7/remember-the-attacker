"""The gate in front of the v2 test worlds.

``docs/v2-protocol.md`` (step 2 of "Evaluation and release gates") opens the test worlds only after
code, model, prompts, manifest, cutoffs and policy are frozen in a separate v2 record, and only if
calibration stayed within the benign budget. That record does not exist yet, and neither does the
code that would verify it. Until both exist, every v2 test world is refused:

- no record at ``V2_FREEZE_PATH``: refused;
- a record there: still refused, because nothing can verify it yet (a file alone proves nothing;
  the future verifier must check every binding the protocol names before anything opens).

The v1 tuning freeze record (``rta/tuning-freeze.json``) has no say over v2. No environment
variable, flag or argument can point the gate at another record or skip it. Calibration worlds
pass the gate. The refusal happens before any part of a world is built.
"""

from __future__ import annotations

from pathlib import Path

from rta.world.v2.scenarios import Scenario, is_held_out

# Where the future v2 freeze record will live. It does not exist in this version.
V2_FREEZE_PATH = Path(__file__).resolve().parents[2] / "v2-freeze.json"


class ScenarioNotAllowedError(ValueError):
    """A v2 test world was requested, and no verified v2 freeze record opens it."""


def check_generation_allowed(scenario: Scenario | str) -> None:
    """Refuse every v2 test world (see the module docstring); let calibration worlds through."""
    sid = scenario if isinstance(scenario, str) else scenario.id
    if not is_held_out(sid):
        return
    if not V2_FREEZE_PATH.exists():
        reason = f"no v2 freeze record exists ({V2_FREEZE_PATH.name})"
    else:
        reason = "the v2 freeze record cannot be verified yet: its verifier is future work"
    raise ScenarioNotAllowedError(
        f"{sid} is reserved for the paired v2 evaluation and stays refused: {reason}. "
        "Test worlds open only after a verified v2 freeze (docs/v2-protocol.md). No world was generated."
    )
