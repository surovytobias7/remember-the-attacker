from __future__ import annotations

import pytest

from rta import __version__
from rta.cli import main

FAKE_KEY = "mko_tkn_test-not-a-real-key"


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_config_in_fake_mode_succeeds_without_secrets(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["config"]) == 0
    out = capsys.readouterr().out
    assert "fake" in out
    assert "MEKO_API_KEY           missing" in out


def test_config_never_prints_the_key(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEKO_API_KEY", FAKE_KEY)
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    assert main(["config"]) == 2  # datapacks are still missing
    out = capsys.readouterr().out
    assert FAKE_KEY not in out
    assert "MEKO_API_KEY           set" in out
    assert "needs: RTA_DATAPACK_SIGNALS, RTA_DATAPACK_PATTERNS" in out


def test_invalid_value_is_reported_by_name_only(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    secret_looking = "not-a-uuid-but-maybe-secret"
    monkeypatch.setenv("RTA_DATAPACK_SIGNALS", secret_looking)
    assert main(["config"]) == 2
    out = capsys.readouterr().out
    assert "RTA_DATAPACK_SIGNALS" in out
    assert secret_looking not in out


def test_unknown_mode_is_rejected(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RTA_MEKO_MODE", "turbo")
    assert main(["config"]) == 2
    assert "RTA_MEKO_MODE" in capsys.readouterr().out
