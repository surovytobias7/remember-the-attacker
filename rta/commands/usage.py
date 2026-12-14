"""``rta usage``: this month's Meko quota use, from the gateway's ledger."""

from __future__ import annotations

import argparse

from rta.commands import settings_or_report
from rta.memory.errors import LedgerCorrupt
from rta.memory.ledger import MONTHLY_CAPS, QuotaLedger


def register(commands: argparse._SubParsersAction) -> None:
    commands.add_parser("usage", help="show this month's Meko quota use from the ledger").set_defaults(
        handler=_usage
    )


def _usage(_: argparse.Namespace) -> int:
    """Meko quota used this month according to the ledger, against the budgeted caps."""
    settings = settings_or_report()
    if settings is None:
        return 2
    ledger = QuotaLedger(settings.ledger_file)
    print(f"Ledger: {settings.ledger_file}{'' if settings.ledger_file.exists() else ' (no calls yet)'}")
    try:
        used = {bucket: ledger.used(bucket) for bucket in MONTHLY_CAPS}
        held = {bucket: ledger.held(bucket) for bucket in MONTHLY_CAPS}
    except LedgerCorrupt:
        print("The ledger has a record it cannot read; every metered call is refused until it is repaired.")
        return 2
    print(f"{'Bucket':<16}{'Used':>8}{'Held':>8}{'Cap':>8}")
    for bucket, cap in MONTHLY_CAPS.items():
        print(f"{bucket:<16}{used[bucket]:>8}{held[bucket]:>8}{cap:>8}")
    print("Held: the unspent part of this month's pool reservations, which other traffic cannot spend.")
    print("Counts calls made through the gateway, plus what a portal reconciliation added before a")
    print("live world; the Meko portal shows the account total.")
    return 0
