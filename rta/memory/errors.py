"""Errors raised by the memory gateway and its transports."""

from __future__ import annotations

import re


class MekoError(RuntimeError):
    """A Meko call failed. ``code`` is Meko's machine-readable error code, when there is one."""

    def __init__(self, tool: str, message: str, code: str | None = None) -> None:
        super().__init__(f"{tool} failed: {message}")
        self.tool = tool
        self.code = code


class TransportFailed(MekoError):
    """The call failed in transit (connection, timeout, cancellation): Meko may or may not have
    acted on it, so a write that failed this way must not simply be sent again."""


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
# Codes look like words in snake case (``conversation_id_required``, ``ARTIFACT_NOT_FOUND``).
# Anything else a server puts in the code field (an id, a sentence) is not passed on.
_CODE = re.compile(r"^(?:[a-z]+(?:_[a-z]+)+|[A-Z]+(?:_[A-Z]+)+)$")


def classify(tool: str, payload: object, text: str) -> MekoError:
    """The error for an in-band or protocol error, with a fixed message: the server's text may
    quote the request, account identifiers or a credential, so only a known-shaped code is kept.
    ``text`` is the payload as text, searched for the quota and rate-limit codes wherever Meko
    put them."""
    code = None
    if isinstance(payload, dict):
        value = payload.get("error")
        if isinstance(value, dict):
            value = value.get("code") or value.get("error")
        if isinstance(value, str) and _CODE.match(value):
            code = value
    if any(known in text for known in QUOTA_CODES):
        code = QUOTA_CODES[0]
        return QuotaExhausted(tool, _message(code), code)
    for known in RATE_CODES:
        if known in text:
            return RateLimited(tool, _message(known), known)
    return MekoError(tool, _message(code), code)


def _message(code: str | None) -> str:
    return f"Meko error {code}" if code else "Meko error (details withheld)"
