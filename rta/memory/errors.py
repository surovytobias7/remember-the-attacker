"""Errors raised by the memory gateway and its transports."""

from __future__ import annotations

import re

from rta.memory.scrub import scrub


class MekoError(RuntimeError):
    """A Meko call failed. ``code`` is Meko's machine-readable error code, when there is one."""

    def __init__(self, tool: str, message: str, code: str | None = None) -> None:
        super().__init__(f"{tool} failed: {message}")
        self.tool = tool
        self.code = code


class QuotaExhausted(MekoError):
    """Meko reported a quota limit (``free_tier_limit_reached``). Never retried."""


class RateLimited(MekoError):
    """Meko rejected the call for its rate limit (``PAT_RATE_LIMITED`` or ``RATE_LIMITED``)."""


class BudgetExceeded(RuntimeError):
    """The gateway's own quota ledger refused the call: the budgeted cap is used up."""

    def __init__(self, bucket: str, scope: str, cap: int) -> None:
        super().__init__(f"{scope} budget for {bucket} is used up ({cap})")
        self.bucket = bucket
        self.scope = scope
        self.cap = cap


class MissingDatapack(ValueError):
    """A call without a valid ``datapack_id``: Meko would silently use the default datapack."""


class CassetteMiss(LookupError):
    """Replay mode has no recorded answer for this call."""


QUOTA_CODES = ("free_tier_limit_reached",)
RATE_CODES = ("PAT_RATE_LIMITED", "RATE_LIMITED")
_CODE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")


def classify(tool: str, payload: object, text: str) -> MekoError:
    """The error for an in-band or protocol error. ``text`` is the payload as text, used to find a
    known code wherever Meko put it (the ``error`` field, a nested object or a message)."""
    code = None
    if isinstance(payload, dict):
        value = payload.get("error")
        if isinstance(value, dict):
            value = value.get("code") or value.get("error")
        if isinstance(value, str) and _CODE.match(value):
            code = value
    if any(known in text for known in QUOTA_CODES):
        return QuotaExhausted(tool, _short(text), code or QUOTA_CODES[0])
    for known in RATE_CODES:
        if known in text:
            return RateLimited(tool, _short(text), code or known)
    return MekoError(tool, _short(text), code)


def _short(text: str) -> str:
    text = scrub(text)  # error text can quote the account's email
    return text if len(text) <= 300 else text[:300] + "..."
