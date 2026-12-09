"""Runtime settings.

Values come from, in order of precedence:

1. process environment variables,
2. the secrets file named by ``RTA_ENV_FILE`` (default ``~/.secrets/remember-the-attacker.env``,
   the same file the research spikes use),
3. ``.env`` in the current directory,
4. the defaults below.

The default Meko mode is ``fake``: nothing touches the network or spends quota unless a mode
that needs Meko is chosen on purpose.
"""

from __future__ import annotations

import os
from enum import StrEnum
from pathlib import Path
from uuid import UUID

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_SECRETS_FILE = Path.home() / ".secrets" / "remember-the-attacker.env"


class MekoMode(StrEnum):
    """How the memory gateway reaches Meko."""

    FAKE = "fake"  # local stand-in; no network, no quota
    REPLAY = "replay"  # answers from recorded cassettes; no network, no quota
    RECORD = "record"  # live calls that are also written to cassettes; spends quota
    LIVE = "live"  # live calls; spends quota

    @property
    def calls_meko(self) -> bool:
        return self in (MekoMode.RECORD, MekoMode.LIVE)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # BOM-tolerant: the secrets file was written on Windows.
        env_file_encoding="utf-8-sig",
        # The secrets file also holds entries for the spikes (AMP and others).
        extra="ignore",
        case_sensitive=False,
    )

    meko_mode: MekoMode = Field(default=MekoMode.FAKE, validation_alias="RTA_MEKO_MODE")
    meko_api_key: SecretStr | None = Field(default=None, validation_alias="MEKO_API_KEY")
    meko_mcp_url: str = Field(default="https://mcp.mekodata.ai/mcp", validation_alias="RTA_MEKO_MCP_URL")
    datapack_signals: UUID | None = Field(default=None, validation_alias="RTA_DATAPACK_SIGNALS")
    datapack_patterns: UUID | None = Field(default=None, validation_alias="RTA_DATAPACK_PATTERNS")

    def missing_for_mode(self) -> list[str]:
        """Names of the settings the chosen Meko mode needs but does not have."""
        if not self.meko_mode.calls_meko:
            return []
        required = {
            "MEKO_API_KEY": self.meko_api_key is not None and bool(self.meko_api_key.get_secret_value()),
            "RTA_DATAPACK_SIGNALS": self.datapack_signals is not None,
            "RTA_DATAPACK_PATTERNS": self.datapack_patterns is not None,
        }
        return [name for name, present in required.items() if not present]


def secrets_file() -> Path:
    """The secrets file to read: ``RTA_ENV_FILE`` if set, otherwise the default location."""
    configured = os.environ.get("RTA_ENV_FILE")
    return Path(configured).expanduser() if configured else DEFAULT_SECRETS_FILE


def load_settings(env_file: Path | None = None) -> Settings:
    """Load settings. ``env_file`` overrides the secrets-file lookup (used by tests)."""
    path = env_file if env_file is not None else secrets_file()
    # Later files win, so the secrets file overrides ./.env; environment variables win over both.
    files = [Path(".env"), path]
    return Settings(_env_file=[f for f in files if f.is_file()])  # type: ignore[call-arg]
