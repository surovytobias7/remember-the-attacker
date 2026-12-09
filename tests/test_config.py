from __future__ import annotations

from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError

from rta.config import MekoMode, load_settings

SIGNALS = "37849a1a-0000-4000-8000-000000000001"
PATTERNS = "6ee5ba35-0000-4000-8000-000000000002"
FAKE_KEY = "mko_tkn_test-not-a-real-key"


def write_env(path: Path, text: str, bom: bool = False) -> Path:
    path.write_text(("﻿" if bom else "") + text, encoding="utf-8")
    return path


def test_defaults_need_no_secrets() -> None:
    settings = load_settings()
    assert settings.meko_mode is MekoMode.FAKE
    assert settings.meko_api_key is None
    assert settings.missing_for_mode() == []


def test_secrets_file_with_bom_and_unknown_keys(tmp_path: Path) -> None:
    env = write_env(
        tmp_path / "secrets.env",
        f"MEKO_API_KEY={FAKE_KEY}\nAMP_PASSWORD=unrelated\nRTA_DATAPACK_SIGNALS={SIGNALS}\n",
        bom=True,
    )
    settings = load_settings(env)
    assert settings.meko_api_key is not None
    assert settings.meko_api_key.get_secret_value() == FAKE_KEY
    assert settings.datapack_signals == UUID(SIGNALS)


def test_rta_env_file_selects_the_secrets_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = write_env(tmp_path / "custom.env", f"MEKO_API_KEY={FAKE_KEY}\n")
    monkeypatch.setenv("RTA_ENV_FILE", str(env))
    assert load_settings().meko_api_key is not None


def test_precedence_environment_then_secrets_file_then_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_env(tmp_path / ".env", "RTA_MEKO_MODE=replay\nRTA_MEKO_MCP_URL=https://dotenv.example/mcp\n")
    secrets = write_env(tmp_path / "secrets.env", "RTA_MEKO_MODE=record\n")
    settings = load_settings(secrets)
    assert settings.meko_mode is MekoMode.RECORD  # secrets file beats ./.env
    assert settings.meko_mcp_url == "https://dotenv.example/mcp"  # ./.env still fills gaps
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    assert load_settings(secrets).meko_mode is MekoMode.LIVE  # environment beats both


def test_dashless_datapack_id_is_normalized(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTA_DATAPACK_PATTERNS", PATTERNS.replace("-", "").upper())
    assert load_settings().datapack_patterns == UUID(PATTERNS)


@pytest.mark.parametrize("mode", ["live", "record"])
def test_modes_that_call_meko_report_what_is_missing(mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTA_MEKO_MODE", mode)
    assert load_settings().missing_for_mode() == [
        "MEKO_API_KEY",
        "RTA_DATAPACK_SIGNALS",
        "RTA_DATAPACK_PATTERNS",
    ]
    monkeypatch.setenv("MEKO_API_KEY", FAKE_KEY)
    monkeypatch.setenv("RTA_DATAPACK_SIGNALS", SIGNALS)
    monkeypatch.setenv("RTA_DATAPACK_PATTERNS", PATTERNS)
    assert load_settings().missing_for_mode() == []


def test_empty_key_counts_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    monkeypatch.setenv("MEKO_API_KEY", "")
    assert "MEKO_API_KEY" in load_settings().missing_for_mode()


@pytest.mark.parametrize("mode", ["fake", "replay"])
def test_offline_modes_need_nothing(mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTA_MEKO_MODE", mode)
    assert load_settings().missing_for_mode() == []


def test_api_key_is_masked_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEKO_API_KEY", FAKE_KEY)
    settings = load_settings()
    assert FAKE_KEY not in repr(settings)
    assert FAKE_KEY not in str(settings.model_dump())


def test_validation_errors_never_echo_the_input(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTA_DATAPACK_SIGNALS", FAKE_KEY)
    with pytest.raises(ValidationError) as exc_info:
        load_settings()
    assert FAKE_KEY not in str(exc_info.value)


def test_env_file_values_are_not_interpolated(tmp_path: Path) -> None:
    env = write_env(tmp_path / "secrets.env", 'MEKO_API_KEY="abc${HOME}def"\n')
    key = load_settings(env).meko_api_key
    assert key is not None
    assert key.get_secret_value() == "abc${HOME}def"


def test_blank_datapack_ids_count_as_unset(tmp_path: Path) -> None:
    env = write_env(tmp_path / "secrets.env", "RTA_DATAPACK_SIGNALS=\nRTA_DATAPACK_PATTERNS=   \n")
    settings = load_settings(env)
    assert settings.datapack_signals is None
    assert settings.datapack_patterns is None


def test_mode_is_case_insensitive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTA_MEKO_MODE", " LIVE ")
    assert load_settings().meko_mode is MekoMode.LIVE


def test_whitespace_key_counts_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    monkeypatch.setenv("MEKO_API_KEY", "   ")
    assert "MEKO_API_KEY" in load_settings().missing_for_mode()
