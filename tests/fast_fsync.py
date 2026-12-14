"""A quick ``os.fsync`` for the tests.

``fsync`` makes the quota ledger, the write index and the run logs survive a crash of the machine,
which no test can cause: a test sees the same file contents with or without it. It is still the
slowest single call in the suite (about a sixth of the time on Linux, and far more on Windows
runners, where every call flushes the disk cache), so the tests replace it, for the whole session
and so also in module-scoped fixtures, with a check that the descriptor is open. Tests that wrap
``os.fsync`` to make it fail or stall wrap this one. Subprocesses that a test starts use the real
call. Set ``RTA_TEST_REAL_FSYNC=1`` to run the suite with the real call.

The check matches the real call only for a descriptor that is closed or invalid: both raise
``OSError``. It is more lenient otherwise. It accepts a read-only descriptor, which ``fsync``
rejects on Windows, and a pipe, which ``fsync`` rejects on Linux; and it raises ``TypeError`` for an
object with a ``fileno()`` method, which ``os.fsync`` accepts. Every ``fsync`` in ``rta/`` passes the
descriptor of a file opened for writing, where the two agree.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest


def quick_fsync(descriptor: int) -> None:
    """Raise as ``os.fsync`` does for a descriptor that is not open; skip the flush itself."""
    os.fstat(descriptor)


def quick_fsync_for_the_session() -> Iterator[None]:
    """Install ``quick_fsync`` until the session ends, unless ``RTA_TEST_REAL_FSYNC=1``."""
    with pytest.MonkeyPatch.context() as patch:
        if os.environ.get("RTA_TEST_REAL_FSYNC") != "1":
            patch.setattr(os, "fsync", quick_fsync)
        yield
