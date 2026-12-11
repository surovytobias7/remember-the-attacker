"""Runtime settings.

Values come from, in order of precedence:

1. process environment variables,
2. the secrets file named by ``RTA_ENV_FILE`` (default ``~/.secrets/remember-the-attacker.env``,
   the same file the research spikes use),
3. ``.env`` in the current directory,
4. the defaults below.

An empty or whitespace-only value counts as not set, so it never hides a value from a
lower-precedence source.

The default Meko mode is ``fake``: nothing touches the network or spends quota unless a mode
that needs Meko is chosen on purpose.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import re
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from dotenv import dotenv_values
from pydantic import Field, SecretStr, ValidationInfo, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

# Not re-exported at the top level; tests/test_config.py pins the behaviour relied on here.
from pydantic_settings.sources.utils import parse_env_vars

DEFAULT_SECRETS_FILE = Path.home() / ".secrets" / "remember-the-attacker.env"
DEFAULT_MCP_URL = "https://mcp.mekodata.ai/mcp"
# Outside the repository: the ledger counts real quota use across checkouts and must not be committed.
DEFAULT_LEDGER_FILE = Path.home() / ".rta" / "meko-ledger.jsonl"
DEFAULT_CASSETTE_DIR = Path("cassettes")


class MekoMode(StrEnum):
    """How the memory gateway reaches Meko."""

    FAKE = "fake"  # local stand-in; no network, no quota
    REPLAY = "replay"  # answers from recorded cassettes; no network, no quota
    RECORD = "record"  # live calls that are also written to cassettes; spends quota
    LIVE = "live"  # live calls; spends quota

    @property
    def calls_meko(self) -> bool:
        return self in (MekoMode.RECORD, MekoMode.LIVE)


class DatabaseTarget(StrEnum):
    """Which PostgreSQL database the event store uses."""

    URL = "url"  # RTA_DATABASE_URL: a local Postgres or the CI service container
    AMP = "amp"  # Meko AMP, from the AMP_* entries the AMP spike saved in the secrets file


AMP_SSL_MODES = ("require", "verify-ca", "verify-full")
# A lower-case SQL identifier, so the schema name can be quoted safely and matches what psql shows.
SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def _without_blanks(values: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in values.items() if not (isinstance(value, str) and not value.strip())}


class _BlankIsUnset(PydanticBaseSettingsSource):
    """Wraps a source and drops its whitespace-only values (``env_ignore_empty`` drops only ``""``),
    so they never hide a value from a lower-precedence source."""

    def __init__(self, source: PydanticBaseSettingsSource) -> None:
        super().__init__(source.settings_cls)
        # The environment source decodes list and dict values from its raw variables before
        # __call__ returns, so a blank one would fail to decode instead of being dropped.
        if isinstance(source, EnvSettingsSource):
            source.env_vars = _without_blanks(source.env_vars)
        self._source = source

    def get_field_value(self, field: Any, field_name: str) -> tuple[Any, str, bool]:
        return None, field_name, False  # unused: __call__ is overridden

    def __call__(self) -> dict[str, Any]:
        return _without_blanks(self._source())


class _LiteralDotEnvSource(DotEnvSettingsSource):
    """Reads env files without ``${VAR}`` expansion, so a key or password that contains ``${``
    is taken literally instead of being silently rewritten. Everything else matches the library's
    reader: keys, empty values and the none-string are handled by the same ``parse_env_vars``."""

    def _read_env_file(self, file_path: Path) -> Mapping[str, str | None]:
        values = dotenv_values(file_path, encoding=self.env_file_encoding or "utf-8", interpolate=False)
        # Per file, so a blank line in the secrets file does not hide a value in ./.env.
        return parse_env_vars(
            _without_blanks(values), self.case_sensitive, self.env_ignore_empty, self.env_parse_none_str
        )


# Every setting's environment name starts with one of these; the tests clear them all, so a
# developer's shell or secrets file never leaks into a test (tests/test_config.py checks this).
ENV_PREFIXES = ("RTA_", "MEKO_", "AMP_")


class RtaSettings(BaseSettings):
    """Shared sources and rules for every settings class: environment, then the secrets file,
    then ./.env, with blanks treated as unset and inputs kept out of errors.

    A component with settings of its own subclasses this in its own module and loads it with
    ``load(ItsSettings)``, so parallel branches never edit the same settings class.
    """

    model_config = SettingsConfigDict(
        # BOM-tolerant: the secrets file was written on Windows.
        env_file_encoding="utf-8-sig",
        # The secrets file also holds entries for the spikes (AMP and others).
        extra="ignore",
        case_sensitive=False,
        # `.env.example` ships keys empty; an empty value in a higher-precedence source must not
        # hide a real value in a lower one (environment, secrets file, ./.env).
        env_ignore_empty=True,
        # Validation errors must never echo an input value: it could be a secret.
        hide_input_in_errors=True,
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Only the file list is passed on; every other option comes from model_config.
        literal_dotenv = _LiteralDotEnvSource(
            settings_cls, env_file=getattr(dotenv_settings, "env_file", None)
        )
        return init_settings, _BlankIsUnset(env_settings), literal_dotenv, file_secret_settings


class Settings(RtaSettings):
    """The Meko gateway's and the event store's settings."""

    meko_mode: MekoMode = Field(default=MekoMode.FAKE, validation_alias="RTA_MEKO_MODE")
    meko_api_key: SecretStr | None = Field(default=None, validation_alias="MEKO_API_KEY")
    meko_mcp_url: str = Field(default=DEFAULT_MCP_URL, validation_alias="RTA_MEKO_MCP_URL")
    datapack_signals: UUID | None = Field(default=None, validation_alias="RTA_DATAPACK_SIGNALS")
    datapack_patterns: UUID | None = Field(default=None, validation_alias="RTA_DATAPACK_PATTERNS")
    ledger_file: Path = Field(default=DEFAULT_LEDGER_FILE, validation_alias="RTA_LEDGER_FILE")
    cassette_dir: Path = Field(default=DEFAULT_CASSETTE_DIR, validation_alias="RTA_CASSETTE_DIR")

    # Event store. A URL can carry a password, so it is a secret like the AMP password.
    database: DatabaseTarget = Field(default=DatabaseTarget.URL, validation_alias="RTA_DATABASE")
    database_url: SecretStr | None = Field(default=None, validation_alias="RTA_DATABASE_URL")
    database_schema: str = Field(default="rta", validation_alias="RTA_DATABASE_SCHEMA")
    amp_address: str | None = Field(default=None, validation_alias="AMP_ADDRESS")
    amp_user: str = Field(default="admin", validation_alias="AMP_USER")
    amp_password: SecretStr | None = Field(default=None, validation_alias="AMP_PASSWORD")
    amp_sslmode: str = Field(default="require", validation_alias="AMP_SSLMODE")
    amp_sslrootcert: Path | None = Field(default=None, validation_alias="AMP_SSLROOTCERT")

    @field_validator(
        "meko_api_key",
        "datapack_signals",
        "datapack_patterns",
        "database_url",
        "amp_address",
        "amp_password",
        "amp_sslrootcert",
        mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, value: Any) -> Any:
        # The sources already drop blank values; this covers values passed directly to Settings().
        # Surrounding whitespace is a copy-paste slip: a key " abc " would fail authentication later.
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("meko_mcp_url", mode="before")
    @classmethod
    def _strip_url(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value

    @field_validator("ledger_file", "cassette_dir", mode="before")
    @classmethod
    def _expand_path(cls, value: Any) -> Any:
        return _expand(value.strip()) if isinstance(value, str) else value

    @field_validator("meko_mcp_url")
    @classmethod
    def _url_has_scheme_and_host(cls, value: str) -> str:
        # Checked here so a bad URL is reported by name only, like any other invalid setting.
        try:
            parts = urlsplit(value)
            host = parts.hostname
        except ValueError:
            raise ValueError("not a valid URL") from None
        if parts.scheme not in ("https", "http") or not host:
            raise ValueError("must be an http(s) URL with a host")
        return value

    @field_validator("meko_mode", "database", "amp_sslmode", "database_schema", mode="before")
    @classmethod
    def _lower_case(cls, value: Any, info: ValidationInfo) -> Any:
        # Blank means unset, as it does in the env and files (where the sources drop it).
        if isinstance(value, str):
            return value.strip().lower() or cls.model_fields[info.field_name].default
        return value

    @field_validator("database_schema")
    @classmethod
    def _schema_is_an_identifier(cls, value: str) -> str:
        if not SCHEMA_NAME.fullmatch(value):
            raise ValueError("must be a lower-case SQL identifier (letters, digits, underscore)")
        return value

    @model_validator(mode="after")
    def _amp_settings_when_used(self) -> Settings:
        # Checked only when AMP is the target: the secrets file may hold older AMP entries (the
        # AMP spike accepts any sslmode) that must not stop commands that never touch AMP.
        if self.database is not DatabaseTarget.AMP:
            return self
        bad = []
        # AMP is reached over the internet: never allow a mode that can fall back to plain text.
        if self.amp_sslmode not in AMP_SSL_MODES:
            bad.append("AMP_SSLMODE")
        if self.amp_address is not None and amp_host_port(self.amp_address) is None:
            bad.append("AMP_ADDRESS")
        if bad:
            raise ValueError(f"invalid for RTA_DATABASE=amp: {', '.join(bad)}")
        return self

    def missing_for_mode(self) -> list[str]:
        """Names of the settings the chosen Meko mode needs but does not have."""
        if not self.meko_mode.calls_meko:
            return []
        required = {
            "MEKO_API_KEY": self.meko_api_key is not None,
            "RTA_DATAPACK_SIGNALS": self.datapack_signals is not None,
            "RTA_DATAPACK_PATTERNS": self.datapack_patterns is not None,
        }
        return [name for name, present in required.items() if not present]

    def missing_for_database(self) -> list[str]:
        """Names of the settings the chosen database target needs but does not have."""
        if self.database is DatabaseTarget.URL:
            return [] if self.database_url is not None else ["RTA_DATABASE_URL"]
        required = {
            "AMP_ADDRESS": self.amp_address is not None,
            "AMP_PASSWORD": self.amp_password is not None,
        }
        return [name for name, present in required.items() if not present]


# One DNS name: dot-separated labels of letters, digits and inner hyphens.
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_DNS_NAME = re.compile(rf"(?=.{{1,253}}\.?$){_LABEL}(?:\.{_LABEL})*\.?")


def amp_host_port(address: str) -> tuple[str, int] | None:
    """``host:port`` split, or None if it is not one. The host must be one DNS name or one IP
    address (IPv6 in brackets): libpq would read a comma as a list of hosts and a slash or an
    empty host as a local socket, where ``sslmode`` enforces no TLS."""
    host, sep, port = address.strip().rpartition(":")
    # ASCII digits only: isdigit() also accepts "²", which int() refuses, and int() reads full-width digits.
    if not sep or not (port.isascii() and port.isdecimal()) or not 0 < int(port) < 65536:
        return None
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
        try:
            ipaddress.IPv6Address(host)
        except ValueError:
            return None
        return host, int(port)
    try:
        ipaddress.IPv4Address(host)
    except ValueError:
        if not _DNS_NAME.fullmatch(host) or host.replace(".", "").isdigit():
            return None
    return host, int(port)


def _expand(path: str) -> Path:
    """``~`` expanded where possible; ``~unknown-user/...`` is kept as written instead of raising."""
    try:
        return Path(path).expanduser()
    except RuntimeError:
        return Path(path)


def secrets_file() -> Path:
    """The secrets file to read: ``RTA_ENV_FILE`` if set, otherwise the default location."""
    configured = os.environ.get("RTA_ENV_FILE")
    return _expand(configured) if configured else DEFAULT_SECRETS_FILE


def load[S: RtaSettings](settings_cls: type[S], env_file: Path | None = None) -> S:
    """Load one settings class. ``env_file`` overrides the secrets-file lookup (used by tests)."""
    # With PYDANTIC_SETTINGS_DEBUG set, pydantic-settings logs the raw source values at DEBUG,
    # including MEKO_API_KEY from the secrets file. Keep that logger at INFO or above.
    settings_logger = logging.getLogger("pydantic_settings")
    if settings_logger.getEffectiveLevel() < logging.INFO:
        settings_logger.setLevel(logging.INFO)
    path = env_file if env_file is not None else secrets_file()
    # Later files win, so the secrets file overrides ./.env; environment variables win over both.
    return settings_cls(_env_file=[f for f in env_files(path) if f.is_file()])  # type: ignore[call-arg]


def load_settings(env_file: Path | None = None) -> Settings:
    """Load the Meko gateway's and the event store's settings."""
    return load(Settings, env_file)


def env_files(secrets: Path | None = None) -> list[Path]:
    """The env files read, lowest precedence first."""
    return [Path(".env"), secrets if secrets is not None else secrets_file()]
