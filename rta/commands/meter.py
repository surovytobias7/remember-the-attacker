"""``rta meter``: the calls of the owner's isolated metering test (item L8 of
docs/tuning-freeze.md; the evaluation protocol, "How many worlds run live", step 1; the steps are
in docs/live-day.md).

Whether the Meko portal meters ``datapack_describe`` and ``memory_get_all`` is not known. With no
other Meko traffic on the account, the owner reads the portal, runs this command for one tool, and
reads the portal again. The command makes exactly the calls it prints, on the configured signals
datapack (``RTA_DATAPACK_SIGNALS``; it only reads), through a gateway of its own whose run id
names the tool and the time. The quota ledger meters both tools during the test, whatever
``RTA_MEKO_METER_*`` says, so the ledger never undercounts. With ``RTA_MEKO_MODE=fake`` it runs on
FakeMeko (nothing is metered: a try of the command only).
"""

from __future__ import annotations

import argparse
import os
from datetime import UTC, datetime
from typing import Any

TOOLS = ("datapack_describe", "memory_get_all")
MAX_CALLS = 50


def register(commands: argparse._SubParsersAction) -> None:
    test = commands.add_parser(
        "meter",
        help="make N calls of one time-to-searchable poll tool, for the owner's isolated metering test (L8)",
    )
    test.add_argument("--tool", choices=TOOLS, required=True, help="the poll tool to call")
    test.add_argument(
        "--calls", type=int, default=10,
        help=f"how many times to call it, 1 to {MAX_CALLS} (default 10); one memory_get_all call lists"
        " every page, and each page is one Meko call",
    )  # fmt: skip
    test.add_argument(
        "--live-confirm", action="store_true",
        help="needed with RTA_MEKO_MODE=live: the calls go to live Meko and may spend quota",
    )  # fmt: skip
    test.set_defaults(handler=_meter_test)


def _meter_test(args: argparse.Namespace) -> int:
    import asyncio

    from rta.commands import settings_or_report
    from rta.config import MekoMode

    settings = settings_or_report()
    if settings is None:
        return 2
    if not 1 <= args.calls <= MAX_CALLS:
        print(f"--calls is 1 to {MAX_CALLS}")
        return 2
    mode = settings.meko_mode
    if mode not in (MekoMode.FAKE, MekoMode.LIVE):
        print("the metering test runs with RTA_MEKO_MODE=live (or fake, to try the command offline)")
        return 2
    live = mode is MekoMode.LIVE
    if live:
        if not args.live_confirm:
            print("the calls go to live Meko and may spend quota: confirm with --live-confirm")
            return 2
        if os.environ.get("PYTEST_CURRENT_TEST"):
            print("live Meko is never called from the tests")
            return 2
        missing = settings.missing_for_mode()
        if missing:
            print(f"the metering test needs: {', '.join(missing)}")
            return 2
    elif args.live_confirm:
        print("--live-confirm is for RTA_MEKO_MODE=live; FakeMeko spends nothing")
        return 2
    return asyncio.run(_run(settings, args.tool, args.calls, live))


def _ledger_counts(settings: Any) -> dict[str, int]:
    from rta.memory.ledger import MONTHLY_CAPS, QuotaLedger

    ledger = QuotaLedger(settings.ledger_file)
    return {bucket: ledger.used(bucket) for bucket in MONTHLY_CAPS}


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


async def _run(settings: Any, tool: str, calls: int, live: bool) -> int:
    from rta.memory.errors import LedgerCorrupt, MekoError
    from rta.memory.factory import open_gateway
    from rta.memory.metering import MeteringSettings

    run_id = f"meter-test-{tool.replace('_', '-')}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    metered = MeteringSettings.model_construct(meter_datapack_describe=True, meter_memory_get_all=True)
    try:
        before = _ledger_counts(settings) if live else {}
    except LedgerCorrupt:
        print("the quota ledger cannot be read; repair it first (nothing was called)")
        return 2
    started = _now()
    pages: list[int] = []  # one entry per answered call: the pages it took (1 for datapack_describe)
    stopped = ""  # why the calls stopped early, if they did
    async with open_gateway(settings, agent_id="meter-test", run_id=run_id, metering=metered) as gateway:
        for _ in range(calls):
            try:
                if tool == "datapack_describe":
                    answered = 1 if await gateway.count_memories("signals") is not None else None
                else:
                    listing = await gateway.list_memories("signals")
                    answered = listing.pages if listing is not None else None
            except MekoError as exc:  # retries ran out, or Meko refused the call outright
                stopped = f"a call failed ({type(exc).__name__}, {exc.code or 'no code'})"
                break
            if answered is None:  # the gateway degraded: Meko or the ledger refused a call
                stopped = "the gateway degraded (Meko or the ledger refused a call)"
                break
            pages.append(answered)
    ended = _now()
    backend = "live Meko" if live else "FakeMeko"
    print(f"run id {run_id}, on the signals datapack (RTA_DATAPACK_SIGNALS), {backend}")
    print(f"started {started}, ended {ended} (UTC)")
    listed = ""
    if tool == "memory_get_all" and pages:
        listed = f", {sum(pages)} page(s) in all ({', '.join(map(str, pages))})"
    opened = "; the gateway opened one conversation first (conversation_create)" if pages else ""
    print(f"{tool}: {len(pages)} of {calls} call(s) answered{listed}{opened}")
    if live:
        try:
            after = _ledger_counts(settings)
        except LedgerCorrupt:
            print("the quota ledger cannot be read now; repair it before any live run")
            return 2
        changed = [f"{b} {before[b]} -> {after[b]}" for b in after if after[b] != before[b]]
        summary = ", ".join(changed) or "no change"
        print(f"ledger this month (every metered attempt, retries included): {summary}")
    else:
        print("FakeMeko: nothing went to Meko and the ledger counted nothing")
    if stopped:
        print(f"stopped early: {stopped}. The test is incomplete: send this output as it is")
        return 3
    return 0
