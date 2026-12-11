from __future__ import annotations

import importlib
import logging
import pkgutil
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings

import rta
from rta.config import (
    DEFAULT_LEDGER_FILE,
    ENV_PREFIXES,
    MekoMode,
    RtaSettings,
    Settings,
    load,
    load_settings,
    secrets_file,
)
from tests.conftest import is_settings_env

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


def test_env_file_reader_matches_the_library(tmp_path: Path) -> None:
    # Pins what _LiteralDotEnvSource relies on: lower-case keys and `export` lines are read
    # like the library reads them.
    env = write_env(tmp_path / "secrets.env", f"export meko_api_key={FAKE_KEY}\nrta_meko_mode=Replay\n")
    settings = load_settings(env)
    assert settings.meko_mode is MekoMode.REPLAY
    assert settings.meko_api_key is not None
    assert settings.meko_api_key.get_secret_value() == FAKE_KEY


def test_empty_value_in_secrets_file_does_not_hide_dotenv(tmp_path: Path) -> None:
    write_env(tmp_path / ".env", f"RTA_DATAPACK_SIGNALS={SIGNALS}\nMEKO_API_KEY={FAKE_KEY}\n")
    secrets = write_env(tmp_path / "secrets.env", "RTA_DATAPACK_SIGNALS=\nMEKO_API_KEY=\nRTA_MEKO_MODE=\n")
    settings = load_settings(secrets)
    assert settings.datapack_signals == UUID(SIGNALS)
    assert settings.meko_api_key is not None
    assert settings.meko_mode is MekoMode.FAKE  # empty mode falls back to the default


def test_empty_environment_variable_does_not_hide_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secrets = write_env(tmp_path / "secrets.env", f"RTA_DATAPACK_PATTERNS={PATTERNS}\n")
    monkeypatch.setenv("RTA_DATAPACK_PATTERNS", "")
    assert load_settings(secrets).datapack_patterns == UUID(PATTERNS)


@pytest.mark.parametrize(
    "url",
    ["mcp.mekodata.ai/mcp", "ftp://mcp.mekodata.ai/mcp", "https:///mcp", "https://[x/mcp?token=zzz"],
)
def test_mcp_url_needs_http_scheme_and_host(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTA_MEKO_MCP_URL", url)
    with pytest.raises(ValidationError) as exc_info:
        load_settings()
    assert "zzz" not in str(exc_info.value)


def test_whitespace_values_do_not_hide_lower_sources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_env(tmp_path / ".env", f"RTA_DATAPACK_SIGNALS={SIGNALS}\n")
    secrets = write_env(tmp_path / "secrets.env", f'MEKO_API_KEY={FAKE_KEY}\nRTA_DATAPACK_SIGNALS="   "\n')
    monkeypatch.setenv("MEKO_API_KEY", "   ")
    monkeypatch.setenv("RTA_MEKO_MODE", "  ")
    settings = load_settings(secrets)
    assert settings.meko_api_key is not None
    assert settings.meko_api_key.get_secret_value() == FAKE_KEY
    assert settings.datapack_signals == UUID(SIGNALS)
    assert settings.meko_mode is MekoMode.FAKE


def test_surrounding_whitespace_is_stripped(tmp_path: Path) -> None:
    env = write_env(
        tmp_path / "secrets.env",
        f"MEKO_API_KEY=' {FAKE_KEY} '\nRTA_MEKO_MCP_URL=' https://mcp.mekodata.ai/mcp'\n",
    )
    settings = load_settings(env)
    assert settings.meko_api_key is not None
    assert settings.meko_api_key.get_secret_value() == FAKE_KEY
    assert settings.meko_mcp_url == "https://mcp.mekodata.ai/mcp"


def test_blank_mode_passed_directly_means_fake() -> None:
    assert Settings.model_validate({"RTA_MEKO_MODE": "  "}).meko_mode is MekoMode.FAKE


def test_blank_lower_cased_settings_passed_directly_mean_their_defaults() -> None:
    settings = Settings.model_validate({"RTA_DATABASE": " ", "RTA_DATABASE_SCHEMA": "", "AMP_SSLMODE": "\t"})
    defaults = Settings()
    assert settings.database is defaults.database
    assert settings.database_schema == defaults.database_schema
    assert settings.amp_sslmode == defaults.amp_sslmode


def test_ledger_and_cassette_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTA_LEDGER_FILE", "~/quota/ledger.jsonl")
    monkeypatch.setenv("RTA_CASSETTE_DIR", str(tmp_path / "tapes"))
    settings = load_settings()
    assert settings.ledger_file == Path.home() / "quota" / "ledger.jsonl"
    assert settings.cassette_dir == tmp_path / "tapes"


def test_default_ledger_lives_outside_the_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RTA_LEDGER_FILE")
    assert load_settings().ledger_file == DEFAULT_LEDGER_FILE
    assert DEFAULT_LEDGER_FILE.is_relative_to(Path.home())


def test_unknown_user_in_a_path_does_not_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    # POSIX raises RuntimeError for an unknown user; Windows guesses a sibling profile. Force the
    # POSIX behaviour so the test means the same everywhere.
    def no_such_user(self: Path) -> Path:
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "expanduser", no_such_user)
    monkeypatch.setenv("RTA_ENV_FILE", "~no-such-user-rta/x.env")
    assert secrets_file() == Path("~no-such-user-rta/x.env")
    assert load_settings().meko_mode is MekoMode.FAKE


def test_settings_debug_logging_never_shows_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    env = write_env(tmp_path / "secrets.env", f"MEKO_API_KEY={FAKE_KEY}\n")
    monkeypatch.setenv("PYDANTIC_SETTINGS_DEBUG", "1")
    logger = logging.getLogger("pydantic_settings")
    monkeypatch.setattr(logger, "level", logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        logger.setLevel(logging.DEBUG)
        load_settings(env)
    assert FAKE_KEY not in caplog.text
    assert logger.getEffectiveLevel() >= logging.INFO


class _ComponentSettings(RtaSettings):
    """A component's own settings class, as a new component would add in its own module."""

    component_value: str = Field(default="default", validation_alias="RTA_COMPONENT_VALUE")


def test_a_component_settings_class_reads_the_shared_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_env(tmp_path / ".env", "RTA_COMPONENT_VALUE=dotenv\n")
    assert load(_ComponentSettings).component_value == "dotenv"
    secrets = write_env(tmp_path / "secrets.env", "RTA_COMPONENT_VALUE=secrets\nUNRELATED=x\n", bom=True)
    assert load(_ComponentSettings, secrets).component_value == "secrets"  # beats ./.env
    monkeypatch.setenv("RTA_COMPONENT_VALUE", "   ")
    assert load(_ComponentSettings, secrets).component_value == "secrets"  # a blank never hides a file
    monkeypatch.setenv("RTA_COMPONENT_VALUE", "environment")
    assert load(_ComponentSettings, secrets).component_value == "environment"  # beats both


class _ListSettings(RtaSettings):
    hosts: list[str] = Field(default_factory=list, validation_alias="RTA_COMPONENT_HOSTS")


def test_a_blank_list_value_in_the_environment_does_not_hide_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secrets = write_env(tmp_path / "secrets.env", 'RTA_COMPONENT_HOSTS=["a", "b"]\n')
    monkeypatch.setenv("RTA_COMPONENT_HOSTS", "  ")
    assert load(_ListSettings, secrets).hosts == ["a", "b"]


def _settings_classes() -> set[type[RtaSettings]]:
    # Import every module first, so a settings class anywhere in the package is found.
    for info in pkgutil.walk_packages(rta.__path__, "rta."):
        if not info.name.endswith(".__main__"):  # running it would start the command line
            importlib.import_module(info.name)
    found: set[type[RtaSettings]] = set()
    pending = [RtaSettings]
    while pending:
        for sub in pending.pop().__subclasses__():
            found.add(sub)
            pending.append(sub)
    return found


def test_every_settings_class_uses_the_shared_base() -> None:
    """A class on BaseSettings directly would skip the shared sources and the prefix check."""
    _settings_classes()  # imports every module
    pending = [BaseSettings]
    while pending:
        for sub in pending.pop().__subclasses__():
            pending.append(sub)
            if sub.__module__.split(".")[0] in ("rta", "tests"):
                assert issubclass(sub, RtaSettings), (
                    f"{sub.__module__}.{sub.__name__} must subclass RtaSettings"
                )


def test_every_setting_has_a_prefixed_environment_name() -> None:
    """The tests clear settings by prefix (tests/conftest.py), so each one needs a prefixed name."""
    classes = _settings_classes()
    assert Settings in classes
    for cls in classes:
        for name, field in cls.model_fields.items():
            alias = field.validation_alias
            assert isinstance(alias, str), f"{cls.__name__}.{name} needs validation_alias=<env name>"
            assert alias.upper().startswith(ENV_PREFIXES), f"{alias} must start with one of {ENV_PREFIXES}"
            assert is_settings_env(alias), f"{alias}: RTA_TEST_* is reserved for the tests' own variables"
