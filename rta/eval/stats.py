"""The protocol's tests: the exact sign-flip test over worlds, Holm's adjustment of the family of
five secondary tests, and the fixed wording of "What may be called a result"."""

from __future__ import annotations

from fractions import Fraction

from rta.detect.pilot import sign_flip_p

__all__ = ["ALPHA", "holm", "primary_verdict", "secondary_verdict", "sign_flip_p"]

ALPHA = Fraction(5, 100)


def holm(p_values: dict[str, Fraction]) -> dict[str, Fraction]:
    """Holm's step-down adjustment (Holm 1979): sort the m p-values ascending; the i-th smallest
    (1-based) is multiplied by m - i + 1, capped at 1, and made non-decreasing in that order."""
    m = len(p_values)
    adjusted: dict[str, Fraction] = {}
    running = Fraction(0)
    for i, (name, p) in enumerate(sorted(p_values.items(), key=lambda item: (item[1], item[0]))):
        running = max(running, min(Fraction(1), (m - i) * p))
        adjusted[name] = running
    return adjusted


def primary_verdict(lift: int, p: Fraction, guard_passes: bool) -> str:
    """The protocol's table for the primary endpoint ("What may be called a result")."""
    significant = p < ALPHA
    if lift > 0:
        if not guard_passes:
            return "more caught early, at the price of more false alarms"
        if significant:
            return (
                "memory (arm C at its own frozen cutoff) caught more wave-2 campaigns early in the"
                " reported worlds; no-difference rejected"
            )
        return "more caught early, not statistically confirmed"
    if lift == 0:
        return "no observed difference"
    return "fewer caught early; no-difference rejected" if significant else "fewer caught early"


def secondary_verdict(total: int, adjusted_p: Fraction, runnable: bool) -> str:
    """A family member is a finding only if its summed difference is positive in the stated
    direction and its Holm-adjusted p-value is below 0.05; a significant difference in the other
    direction is reported as such, never as support."""
    if not runnable:
        return "could not be run (enters the family with p = 1)"
    significant = adjusted_p < ALPHA
    if total > 0:
        return "finding: difference in the stated direction" if significant else "positive, not confirmed"
    if total == 0:
        return "no observed difference"
    return "significant difference in the opposite direction" if significant else "negative, not confirmed"
