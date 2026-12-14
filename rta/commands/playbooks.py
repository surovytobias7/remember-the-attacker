"""``rta playbooks``: list, search and upload the fraud playbooks (docs/playbooks.md)."""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from rta.config import Settings
    from rta.memory import Recall

AGENT_ID = "rta-playbooks"


def register(commands: argparse._SubParsersAction) -> None:
    playbooks = commands.add_parser(
        "playbooks", help="list, search or upload the fraud-playbook knowledge base"
    )
    actions = playbooks.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="list the playbooks and their sections").set_defaults(handler=_list)
    search = actions.add_parser(
        "search",
        help="search the playbooks' knowledge base (FakeMeko by default; live Meko with --spend-quota)",
    )
    search.add_argument("query", help="what to look for, in plain words")
    search.add_argument("--limit", type=int, default=3, help="how many passages (default 3)")
    search.add_argument(
        "--spend-quota", action="store_true",
        help="with RTA_MEKO_MODE=live: search live Meko's knowledge base (one kb_search)",
    )  # fmt: skip
    search.set_defaults(handler=_search)
    upload = actions.add_parser(
        "upload", help="upload the playbooks to live Meko's patterns datapack (RTA_MEKO_MODE=live only)"
    )
    upload.add_argument(
        "--spend-quota", action="store_true", required=True,
        help="required: the upload spends live Meko quota (one kb_upload per playbook, status polls)",
    )  # fmt: skip
    upload.set_defaults(handler=_upload)


def _list(_: argparse.Namespace) -> int:
    from rta.playbooks import load_playbooks

    for book in load_playbooks():
        print(f"{book.playbook_id}  {book.title}  ({book.filename})")
        for section in book.sections:
            print(f"    {section.heading}")
    return 0


def _search(args: argparse.Namespace) -> int:
    import asyncio

    from rta.commands import settings_or_report
    from rta.config import MekoMode

    settings = settings_or_report()
    if settings is None:
        return 2
    if args.limit < 1:
        print("--limit must be at least 1.")
        return 2
    if settings.meko_mode is MekoMode.FAKE:
        return asyncio.run(_search_fake(args.query, args.limit))
    if settings.meko_mode is MekoMode.LIVE and args.spend_quota:
        return asyncio.run(_search_live(settings, args.query, args.limit))
    if settings.meko_mode is MekoMode.LIVE:
        print("A live search spends Meko quota (one kb_search); add --spend-quota to run it.")
    else:
        print("rta playbooks search runs on FakeMeko (the default) or, with --spend-quota, live Meko; "
              "it is never recorded or replayed.")  # fmt: skip
    return 2


async def _search_fake(query: str, limit: int) -> int:
    """Upload the playbooks to a fresh FakeMeko through the gateway, then search it there."""
    from rta.memory import FakeMeko, MemoryGateway
    from rta.memory.factory import FAKE_DATAPACKS
    from rta.playbooks import load_playbooks, upload_playbooks

    async with MemoryGateway(FakeMeko(), FAKE_DATAPACKS, agent_id=AGENT_ID) as gateway:
        await upload_playbooks(gateway, load_playbooks())
        recall = await gateway.search_knowledge(query, limit)
    print("FakeMeko knowledge base (the playbooks uploaded to it just now; nothing left this machine):")
    return _print_hits(recall)


async def _search_live(settings: Settings, query: str, limit: int) -> int:
    from rta.memory import MekoError, open_gateway

    try:
        async with open_gateway(settings, agent_id=AGENT_ID) as gateway:
            recall = await gateway.search_knowledge(query, limit)
    except MekoError as error:  # a fixed message with at most a known code (rta.memory.errors)
        print(f"The search failed: {error}")
        return 1
    print("Live Meko knowledge base of the patterns datapack:")
    return _print_hits(recall)


def _print_hits(recall: Recall) -> int:
    from rta.playbooks import PlaybookLibrary

    library = PlaybookLibrary()
    hits = recall.hits
    if recall.degraded:
        print("The gateway is degraded (a quota is used up); nothing was searched.")
        return 2
    if not hits:
        print("no passage matched")
    for hit in hits:
        found = library.identify(hit.text)
        where = f"{found[0].playbook_id} > {found[1].heading}" if found else "(not one of these playbooks)"
        score = "-" if hit.score is None else f"{hit.score:.3f}"
        print(f"{score:>7}  {where}")
    return 0


def _upload(args: argparse.Namespace) -> int:
    import asyncio

    from rta.commands import settings_or_report
    from rta.config import MekoMode

    settings = settings_or_report()
    if settings is None:
        return 2
    if settings.meko_mode is not MekoMode.LIVE:
        # FakeMeko forgets an upload when the process ends, and an upload is never recorded or
        # replayed (its presigned form is a credential), so only live mode can upload.
        print("rta playbooks upload needs RTA_MEKO_MODE=live; nothing was uploaded.")
        return 2
    missing = settings.missing_for_mode()
    if missing:
        print(f"Live mode needs: {', '.join(missing)}; nothing was uploaded.")
        return 2
    return asyncio.run(_upload_live(settings))


async def _upload_live(settings: Settings) -> int:
    """Upload the playbooks one by one, reporting each as it finishes; a Meko error stops the
    upload with what was done so far (an upload may be repeated: Meko keeps one copy per content)."""
    from rta.memory import MekoError, open_gateway
    from rta.playbooks import load_playbooks, upload_playbooks

    books = load_playbooks()
    done = 0
    try:
        async with open_gateway(settings, agent_id=AGENT_ID) as gateway:
            for book in books:
                (upload,) = await upload_playbooks(gateway, [book])
                note = " (Meko had it already)" if upload.already_uploaded else ""
                print(f"{upload.playbook_id:<16}{upload.state}{note}")
                done += upload.state == "completed"
    except MekoError as error:  # a fixed message with at most a known code (rta.memory.errors)
        print(f"The upload stopped: {error}")
    print(f"{done} of {len(books)} playbooks indexed.")
    return 0 if done == len(books) else 1
