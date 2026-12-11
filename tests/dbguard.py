"""Safety helpers for the tests that create and drop schemas in a real PostgreSQL.

The tests run only against a server on this machine, and only with the database settings they
name: nothing from the developer's environment or secrets file may redirect them.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from typing import Any

from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

from rta.config import Settings

# Numeric loopback addresses only: a name such as localhost goes through the resolver, which can
# be configured to return any address.
LOCAL_ADDRESSES = frozenset({"127.0.0.1", "::1"})


def is_local_url(url: str, env: Mapping[str, str] | None = None) -> bool:
    return local_conninfo(url, env) is not None


def local_conninfo(url: str, env: Mapping[str, str] | None = None) -> str | None:
    """Whether libpq would connect to this machine for ``url``, given the environment ``env``.

    libpq fills a parameter the URL leaves out from PGHOST, PGHOSTADDR or a service file. A
    ``hostaddr`` is the network address when given (``host`` then only names the server for
    authentication), so it must be a numeric loopback address. Otherwise every host must be one,
    or a socket directory; no host at all means a socket on POSIX but ``localhost`` on Windows,
    which is refused like any name. A service (named in the URL or in PGSERVICE) can name any
    server, so it is refused rather than read.

    A parameter the URL gives, even as an empty string, is not filled from the environment (as in
    libpq). The result pins the checked ``host`` and ``hostaddr`` explicitly, so the connection
    uses exactly what was checked whatever the environment says later; None if not local."""
    env = os.environ if env is None else env
    try:
        params = conninfo_to_dict(url)
    except Exception:
        return None
    if "service" in params or env.get("PGSERVICE"):
        return None
    addresses = str(params["hostaddr"]) if "hostaddr" in params else env.get("PGHOSTADDR", "")
    if addresses:
        if not all(a.strip() in LOCAL_ADDRESSES for a in addresses.split(",")):
            return None
        return make_conninfo(url, host=addresses, hostaddr=addresses)
    hosts = str(params["host"]) if "host" in params else env.get("PGHOST", "")
    if not all(_local_host(h.strip()) for h in hosts.split(",")):
        return None
    return make_conninfo(url, host=hosts, hostaddr="")


def _local_host(host: str) -> bool:
    if not host:
        return sys.platform != "win32"  # the default: a socket on POSIX, localhost on Windows
    return host in LOCAL_ADDRESSES or host.startswith("/")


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
