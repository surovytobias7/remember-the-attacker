"""Safety helpers for the tests that create and drop schemas in a real PostgreSQL.

The tests run only against a server on this machine, and only with the database settings they
name: nothing from the developer's environment or secrets file may redirect them.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

import psycopg
from psycopg.conninfo import conninfo_to_dict
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

from rta.config import Settings

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
LOCAL_ADDRESSES = frozenset({"127.0.0.1", "::1"})


def is_local_url(url: str, env: Mapping[str, str] | None = None) -> bool:
    """Whether libpq would connect to this machine for ``url``, given the environment ``env``.

    libpq fills a parameter the URL leaves out from PGHOST, PGHOSTADDR or a service file, and a
    ``hostaddr`` replaces ``host`` as the network address. A service (named in the URL or in
    PGSERVICE) can name any server, so it is refused rather than read."""
    env = os.environ if env is None else env
    try:
        params = conninfo_to_dict(url)
    except psycopg.ProgrammingError:
        return False
    if params.get("service") or env.get("PGSERVICE"):
        return False
    addresses = str(params.get("hostaddr") or env.get("PGHOSTADDR") or "")
    if addresses and not all(a.strip() in LOCAL_ADDRESSES for a in addresses.split(",")):
        return False
    # No host at all means the default: a Unix socket, or localhost on Windows.
    hosts = str(params.get("host") or env.get("PGHOST") or "")
    return all(
        not h.strip() or h.strip() in LOCAL_HOSTS or h.strip().startswith("/") for h in hosts.split(",")
    )


class ExplicitSettings(Settings):
    """Settings built only from the values passed in: no environment, secrets file or ./.env."""

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (init_settings,)


def explicit_settings(values: Mapping[str, Any]) -> Settings:
    return ExplicitSettings(**values)
