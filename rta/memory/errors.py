"""Errors raised by the memory gateway and its transports."""

from __future__ import annotations

import re
from collections.abc import Callable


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
    """The session to Meko could not be opened, or the session opened for the call closed (or
    began closing) before the call was sent, so the call was never sent: a write that failed this
    way may be sent again."""


class ReservationExpired(ConnectFailed):
    """The call's quota reservation no longer covered the month when the call was about to leave
    (the process was paused after it was reserved, across a month end), so it was not sent. Its
    reservation still counts; a new attempt takes a new one."""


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
    """The quota ledger has a record it cannot read, or its file cannot be read or written at all.
    Every metered call is refused until it is repaired: without a trustworthy count there is no
    guaranteed stop. The message is fixed: the file system's error names the path, which may hold
    anything (an email address, say)."""

    def __init__(self, bucket: str) -> None:
        RuntimeError.__init__(
            self,
            f"the quota ledger is unreadable or cannot be written; {bucket} calls are refused until "
            "it is repaired",
        )
        self.bucket = bucket
        self.scope = "corrupt"
        self.cap = 0


class WritesInDoubt(RuntimeError):
    """A run made Meko writes whose outcome is unknown (a memory write or a logged turn that was
    sent and never acknowledged): Meko may have stored them, so the run fails and its memory state
    is never used ("Memory writes in doubt" in the evaluation protocol). ``pending`` lists them
    (``rta.memory.gateway.InDoubt``); the message gives only their number, because a key holds
    the caller's ids."""

    def __init__(self, pending: tuple[object, ...]) -> None:
        super().__init__(
            f"{len(pending)} Meko write(s) in doubt; the run fails and its memory state is not used"
        )
        self.pending = pending


class StorageFailed(OSError):
    """A file the gateway keeps (a cassette, a run's manifest, the write index) could not be read
    or written. The message is fixed and the file system's error is neither the cause nor the
    context: it names the path, and with it the caller's run and agent ids, which may hold
    anything (an email address, say)."""


def guarded_io[T](action: Callable[[], T], message: str) -> T:
    """``action()``, with a file system error replaced by :class:`StorageFailed` (``message``),
    raised after the except block so that the original error is neither its cause nor its
    context."""
    try:
        return action()
    except OSError:
        pass
    raise StorageFailed(message)


class MissingDatapack(ValueError):
    """A call without a valid ``datapack_id``: Meko would silently use the default datapack."""


class CassetteMiss(LookupError):
    """Replay mode has no recorded answer for this call."""


QUOTA_CODES = frozenset({"free_tier_limit_reached"})
RATE_CODES = frozenset({"PAT_RATE_LIMITED", "RATE_LIMITED"})
# Answers that establish the tool refused the call before doing anything: a write refused this way
# may be sent again. Any other failure leaves a write's outcome unknown.
REJECTED_CODES = (
    QUOTA_CODES
    | RATE_CODES
    | {"agent_id_mismatch", "conversation_id_required", "conversation_not_found", "unsupported_tool"}
)
# Meko's refusals of a call because it no longer knows the conversation, or no longer as this
# agent's: both seen live on 15-16 Dec 2026 for conversations the agent had opened itself and logged
# 188 and 253 turns in. A new conversation is accepted. ``conversation_not_found`` is the gateway's
# own name for Meko's generic ``not_found`` about a conversation (see ``_conversation_missing``).
CONVERSATION_LOST = frozenset({"agent_id_mismatch", "conversation_not_found"})
_CONVERSATION_MISSING = re.compile(
    r"Conversation (?:[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}) not found"
)
# The public error codes an exception may carry (Meko's documented codes and the gateway's own).
# Anything else a server puts in an error field (an id, a key, a sentence) is not passed on.
KNOWN_CODES = REJECTED_CODES | {"ARTIFACT_NOT_FOUND", "memory_not_found"}


def error_code(payload: object) -> str | None:
    """The code in an error's explicit fields (``error``, ``error.code``, ``error.error``, ``code``),
    if it is a known one. Codes are never searched for in free text: an echoed request could
    contain one. The one exception is the whole sentence :func:`_conversation_missing` matches."""
    if isinstance(payload, str):
        candidates: list[object] = [payload]
    elif isinstance(payload, dict):
        if _conversation_missing(payload):
            return "conversation_not_found"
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


def _conversation_missing(payload: dict[object, object]) -> bool:
    """Whether ``payload`` is Meko's refusal of a call for a conversation it does not find. Its code,
    ``not_found``, is generic, so its ``detail`` must be exactly the sentence about a conversation:
    ``not_found`` about anything else, or in another wording, stays an unknown error."""
    detail = payload.get("detail")
    return (
        payload.get("error") == "not_found"
        and isinstance(detail, str)
        and _CONVERSATION_MISSING.fullmatch(detail) is not None
    )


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
