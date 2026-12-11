"""Errors raised by the memory gateway and its transports."""

from __future__ import annotations


class MekoError(RuntimeError):
    """A Meko call failed. ``code`` is Meko's machine-readable error code, when there is one."""

    def __init__(self, tool: str, message: str, code: str | None = None) -> None:
        super().__init__(f"{tool} failed: {message}")
        self.tool = tool
        self.code = code


class TransportFailed(MekoError):
    """The call failed in transit (connection, timeout, cancellation): Meko may or may not have
    acted on it, so a write that failed this way must not simply be sent again."""


class ConnectFailed(MekoError):
    """The session to Meko could not be opened, or the session opened for the call closed before
    the call was sent, so the call was never sent: a write that failed this way may be sent
    again."""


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


class LedgerCorrupt(BudgetExceeded):
    """The quota ledger has a record it cannot read. Every metered call is refused until the file
    is repaired: without a trustworthy count there is no guaranteed stop."""

    def __init__(self, bucket: str) -> None:
        RuntimeError.__init__(
            self, f"the quota ledger is unreadable; {bucket} calls are refused until it is repaired"
        )
        self.bucket = bucket
        self.scope = "corrupt"
        self.cap = 0


class MissingDatapack(ValueError):
    """A call without a valid ``datapack_id``: Meko would silently use the default datapack."""


class CassetteMiss(LookupError):
    """Replay mode has no recorded answer for this call."""


QUOTA_CODES = frozenset({"free_tier_limit_reached"})
RATE_CODES = frozenset({"PAT_RATE_LIMITED", "RATE_LIMITED"})
# Answers that establish the tool refused the call before doing anything: a write refused this way
# may be sent again. Any other failure leaves a write's outcome unknown.
REJECTED_CODES = QUOTA_CODES | RATE_CODES | {"conversation_id_required", "unsupported_tool"}
# The public error codes an exception may carry (Meko's documented codes and the gateway's own).
# Anything else a server puts in an error field (an id, a key, a sentence) is not passed on.
KNOWN_CODES = REJECTED_CODES | {"ARTIFACT_NOT_FOUND", "memory_not_found"}


def error_code(payload: object) -> str | None:
    """The code in an error's explicit fields (``error``, ``error.code``, ``error.error``, ``code``),
    if it is a known one. Codes are never searched for in free text: an echoed request could
    contain one."""
    if isinstance(payload, str):
        candidates: list[object] = [payload]
    elif isinstance(payload, dict):
        value = payload.get("error")
        candidates = [value, payload.get("code")]
        if isinstance(value, dict):
            candidates += [value.get("code"), value.get("error")]
    else:
        return None
    for candidate in candidates:
        if isinstance(candidate, str) and candidate in KNOWN_CODES:
            return candidate
    return None


def classify(tool: str, payload: object) -> MekoError:
    """The error for an in-band or protocol error, with a fixed message: the server's text may
    quote the request, account identifiers or a credential, so only a known code is kept."""
    code = error_code(payload)
    if code in QUOTA_CODES:
        return QuotaExhausted(tool, _message(code), code)
    if code in RATE_CODES:
        return RateLimited(tool, _message(code), code)
    return MekoError(tool, _message(code), code)


def rejected(error: BaseException) -> bool:
    """Whether ``error`` establishes that Meko did not act on the call: it was never sent
    (:class:`ConnectFailed`) or Meko refused it (see REJECTED_CODES)."""
    return isinstance(error, ConnectFailed) or (
        isinstance(error, MekoError)
        and not isinstance(error, TransportFailed)
        and error.code in REJECTED_CODES
    )


def _message(code: str | None) -> str:
    return f"Meko error {code}" if code else "Meko error (details withheld)"
