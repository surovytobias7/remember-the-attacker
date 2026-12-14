"""A quick ``os.fsync`` for the tests.

``fsync`` makes the quota ledger and the run logs survive a crash of the machine, which no test can
cause: a test sees the same file contents with or without it. It is still the slowest single call
in the suite (about a sixth of the time on Linux, and far more on Windows runners, where every
call flushes the disk cache), so the tests replace it with a check that the descriptor is open. A
closed or invalid descriptor still raises ``OSError`` as the real call would, and tests that wrap
``os.fsync`` to make it fail or stall wrap this one. Set ``RTA_TEST_REAL_FSYNC=1`` to run the suite
with the real call.
"""

from __future__ import annotations

import os

import pytest


def quick_fsync(descriptor: int) -> None:
    """Raise as ``os.fsync`` does for a descriptor that is not open; skip the flush itself."""
    os.fstat(descriptor)


def use_quick_fsync(monkeypatch: pytest.MonkeyPatch) -> None:
    if os.environ.get("RTA_TEST_REAL_FSYNC") != "1":
        monkeypatch.setattr(os, "fsync", quick_fsync)
