"""Local PostgreSQL 16 for development, without Docker or an installer.

The binaries come from the `pgserver` wheel. It has wheels for Python 3.12 only, so this script
runs outside the project environment:

    uv run --no-project --python 3.12 --with pgserver python scripts/dev_postgres.py start
    uv run --no-project --python 3.12 --with pgserver python scripts/dev_postgres.py stop

`start` starts the server if needed (data in ~/.rta/pgdata, or the directory given with
--data) and prints the connection URL for RTA_DATABASE_URL or RTA_TEST_DATABASE_URL. The port
is picked anew on each start, so take the URL from the output.

On Windows the server listens on a loopback TCP port (127.0.0.1); on Linux and macOS pgserver
uses a Unix socket in the data directory. Either way, use the printed URL. The server trusts
every local connection (no password), like a default developer install. Use it on a
single-user machine for synthetic data only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

DEFAULT_DATA = Path.home() / ".rta" / "pgdata"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("action", choices=["start", "stop"])
    parser.add_argument(
        "--data", type=Path, default=DEFAULT_DATA, help=f"data directory (default {DEFAULT_DATA})"
    )
    args = parser.parse_args()
    try:
        import pgserver  # available only under the command in the docstring
    except ImportError:
        print("pgserver is missing; run this script with the uv command in its docstring.", file=sys.stderr)
        return 2
    data = args.data.expanduser()
    if args.action == "start":
        data.mkdir(parents=True, exist_ok=True)
        # cleanup_mode=None keeps the server running after this process exits.
        server = pgserver.get_server(data, cleanup_mode=None)
        print(server.get_uri())
        return 0
    if not (data / "postmaster.pid").exists():
        print(f"No server is running on {data}.")
        return 0
    pgserver.get_server(data, cleanup_mode="stop").cleanup()
    print(f"Stopped the server on {data}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
