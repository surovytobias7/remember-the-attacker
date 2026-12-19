"""Experimental v2 policy. The baseline owns the action, memory can request a hold."""

from typing import Literal

Action = Literal["allow", "step_up", "hold", "block"]


def hybrid_action(baseline: Action, memory: Action, *, matched_pattern: bool) -> Action:
    """Only escalate an independent challenge on a pattern-backed block at this update."""
    if baseline == "step_up" and memory == "block" and matched_pattern:
        return "hold"
    return baseline
