from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from rta.config import ENV_PREFIXES
from tests.fast_fsync import quick_fsync_for_the_session
from tests.reported_guard import guard_builder


def is_settings_env(name: str) -> bool:
    """Whether a variable could feed a setting: settings use the ``ENV_PREFIXES`` (checked in
    tests/test_config.py), so new settings are covered without a list to keep in step.
    ``RTA_TEST_*`` configure the tests themselves and are kept. Case-insensitive, as the settings are:
    on Linux ``rta_meko_mode`` counts too."""
    # Lower-cased, as pydantic-settings matches names. An upper-case check would miss some: the
    # Kelvin sign (U+212A) stays itself under upper() but becomes "k" under lower(), so
    # "ME\u212aO_API_KEY" does not start with "MEKO_" upper-cased, yet pydantic reads it.
    lower = name.lower()
    prefixes = tuple(prefix.lower() for prefix in ENV_PREFIXES)
    return lower.startswith(prefixes) and not lower.startswith("rta_test_")


# The developer's own values, for live tests only (they restore them on purpose).
REAL_SETTINGS_ENV = {name: value for name, value in os.environ.items() if is_settings_env(name)}


@pytest.fixture(scope="session", autouse=True)
def quick_fsync() -> Iterator[None]:
    # The tests cannot crash the machine, so they skip the disk flush (tests/fast_fsync.py).
    yield from quick_fsync_for_the_session()


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    # Tests start from a clean slate: the developer's shell or secrets file never leaks in.
    for name in list(os.environ):
        if is_settings_env(name):
            monkeypatch.delenv(name, raising=False)
    # No ./.env and no real secrets file: point both at an empty temporary directory.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RTA_ENV_FILE", str(tmp_path / "no-secrets.env"))
    # Never touch the developer's real quota ledger.
    monkeypatch.setenv("RTA_LEDGER_FILE", str(tmp_path / "ledger" / "meko-ledger.jsonl"))
    # No tuning freeze record: the reported seeds stay refused unless a test writes its own record
    # (tests/test_freeze.py checks the committed one, once it exists).
    monkeypatch.setattr("rta.freeze.RECORD_PATH", tmp_path / "no-freeze-record.json")
    # No test ever builds seeds 2-22, even past the gate (tests/reported_guard.py).
    guard_builder(monkeypatch)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--live",
        action="store_true",
        default=False,
        help="run the tests marked live: they call Meko and spend quota",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Live tests spend Meko quota: they run only with the explicit ``--live`` option. A marker
    expression alone never selects them, whatever it says (``-m live``, ``-m "not (live and
    slow)"``), so no selector can spend quota by accident."""
    if config.getoption("live"):
        return
    skip = pytest.mark.skip(reason="spends Meko quota; run with --live -m live")
    for item in items:
        if item.get_closest_marker("live") is not None:
            item.add_marker(skip)
