"""Remove account identifiers from Meko responses.

Meko returns the owner's name, email and user id on memory rows and listings. Nothing the project
shows, records or commits may carry them, so every response is scrubbed before it leaves the
gateway or reaches a cassette.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

SCRUBBED = "<scrubbed>"
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PII_KEYS = {"user_email", "user_name", "owner_email", "owner_name", "email", "user_id", "owner_id"}


def is_pii_key(key: str) -> bool:
    key = key.lower()
    return key in _PII_KEYS or key.endswith(
        ("_email", "_email_id", "by_name", "owner_name", "user_id", "user_name")
    )


def scrub(value: Any, secrets: Sequence[str] = ()) -> Any:
    """A copy of ``value`` without account identifiers: values under PII keys are replaced, and
    email addresses and the given ``secrets`` (an API key, say) are masked inside strings, keys
    included. Other values are left as they are."""
    if isinstance(value, dict):
        # Keys are scrubbed like values: a server can echo an email or a credential as a key.
        return {
            scrub(key, secrets): SCRUBBED
            if isinstance(key, str) and is_pii_key(key)
            else scrub(item, secrets)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [scrub(item, secrets) for item in value]
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, SCRUBBED)
        return _EMAIL.sub("<scrubbed-email>", value)
    return value
