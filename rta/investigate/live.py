"""Question 4 asked of live Meko once, on two datapacks of a completed live run of the exchange, and its dry
run on FakeMeko (``rta ask --question 4 --memory live``; docs/investigator.md, "On live Meko").

It is a run outside the study in the frame of ``rta.detect.showcase``: its refusals, a traffic pool of its
own, its log lines. It makes no datapack and stores no memory: every lookup goes through the investigator's
read-only transport. What it reads from is in the run's own ``live.json``: the datapack of the bank whose
customer it is and the one that both banks share, the two public keys and the event.

**What it may spend** is fixed beforehand (:data:`MOST`): the model chooses the lookups, so no count of an
earlier session bounds them, but it has only eight. The dry run calls no model. It makes eight fixed lookups,
one of each kind at least, over the same path.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from rta.config import Settings
from rta.detect import live
from rta.detect.exchange_live import LIVE as EXCHANGE
from rta.detect.exchange_live import SHARED_PACK
from rta.detect.exchange_story import KIND, SEED
from rta.detect.exchange_world import A, B, bank
from rta.detect.live import LiveRunFailed
from rta.detect.live_log import LiveRunRefused
from rta.detect.publish_live import Refused, read_record
from rta.detect.second import read
from rta.detect.showcase import Body, Kind, Run, ShowcaseOptions, check_live, guarded
from rta.investigate import agent, two_banks
from rta.investigate.lookups import AGENT, MAX_LOOKUPS, Desk
from rta.investigate.session import save
from rta.investigate.signers import MOST_READ, NO_LIST, NO_SEARCH
from rta.investigate.world import ASKED, Memory, Question
from rta.memory import Datapacks
from rta.memory.ledger import allocation_for
from rta.world.generator import dumps_json

NAME = "ask"
MINUTES = 2  # about: the recorded sessions took under half a minute on FakeMeko
# A lookup is one search, or it opens a decision and searches for each pattern that counted in it. Most also
# list the withdrawals, which the ledger may count as a memory search. A quarter more is for calls sent again.
MOST = allocation_for(
    {"context_search": MAX_LOOKUPS * MOST_READ, "memory_search": MAX_LOOKUPS, "kb_search": MAX_LOOKUPS}
)


@dataclass(frozen=True)
class Source:
    """The run of the exchange that is asked about."""

    run_id: str
    datapacks: Datapacks
    trust: Mapping[str, str]
    event_id: str

    @property
    def kind(self) -> Kind:
        world = f"{NAME}/{self.run_id}/live"
        about = {"seed": SEED, "variant": KIND, "question": two_banks.NUMBER, "exchange_run": self.run_id}
        return Kind(NAME, f"ask-{two_banks.NUMBER}", world, (), about, series=(world,))

    def memory(self, meko: str, gateway: Any) -> Memory:
        about = {
            "meko": meko, "world": SEED, "variant": KIND, "detectors": [A, B],
            "asked_at": asked_at(self.event_id), "agents": "rules", "exchange_run": self.run_id,
            "datapacks": [asked_at(self.event_id), two_banks.SHARED],
        }  # fmt: skip
        question = Question(two_banks.NUMBER, ASKED[1], self.event_id)
        return Memory(None, self.datapacks, None, {question.number: question}, about, trust=self.trust,
                      gateway=gateway)  # fmt: skip


def asked_at(event_id: str) -> str:
    """The bank whose customer the event is about: the investigator reads as somebody of it."""
    return bank(next(e["account_id"] for e in read(KIND, SEED).events if e["event_id"] == event_id))


def source_of(run: Path) -> Source:
    """What the folder of a completed live run of the exchange says. ``LiveRunRefused`` for any other."""
    try:
        record = read_record(run)
    except Refused as exc:
        raise LiveRunRefused(str(exc)) from None
    if record.get("pool") != EXCHANGE.name or record.get("backend") != "live":
        raise LiveRunRefused("--run takes the folder of a run of rta exchange on live Meko")
    if record.get("status") != "completed":
        raise LiveRunRefused(
            "that run of the exchange is not complete, so there is nothing whole to ask about"
        )
    # The question says that the customer was blocked, and the answer rests on that decision's turn.
    if (record.get("block") or {}).get("action") != "block":
        raise LiveRunRefused(
            "in that run the customer of the story was not blocked, and the question says so"
        )
    if not (record.get("read_back") or {}).get("turn"):
        raise LiveRunRefused("in that run Meko did not give the decision back that the question is about")
    try:
        event_id = str(record["block"]["event_id"])
        # The bank's own datapack and the shared one: the other bank's own is not opened.
        packs = Datapacks(*(UUID(record["datapacks"][pack]) for pack in (asked_at(event_id), SHARED_PACK)))
        trust = {name: str(record["public_keys"][name]) for name in (A, B)}
        return Source(str(record["run_id"]), packs, trust, event_id)
    except (KeyError, StopIteration, TypeError, ValueError):
        raise LiveRunRefused(
            "the live.json of that run does not name its datapacks, keys and event"
        ) from None


async def run_ask(
    run: Path | None, out: Path, options: ShowcaseOptions, settings: Settings, *,
    client: Callable[[], Any] = agent.open_client, tell: Callable[[Mapping[str, Any]], None] = lambda _: None,
) -> dict[str, Any]:  # fmt: skip
    """The question: on live Meko and with the model if ``options.confirmed``, else the dry run, which always
    goes first. Raises ``LiveRunRefused`` before anything is spent, or ``LiveRunFailed`` (it is logged)."""
    check_live("question", settings, options)
    source = None if run is None else source_of(run)
    if options.confirmed and source is None:
        raise LiveRunRefused("the live question needs --run: the folder of the exchange's live run")
    if not options.confirmed or source is None:
        return await rehearse(out, options, settings)
    with tempfile.TemporaryDirectory(prefix="rta-ask-") as folder:
        await rehearse(Path(folder), options, settings)
    model = client()
    model.begin_run(f"{NAME}-check")  # the pin of the CLI and the model, before anything is logged; no call
    backend = live._Backend(settings, None)
    return await guarded(source.kind, body_of(source, model, tell), out, backend, MOST, options, refuse=True)


async def rehearse(out: Path, options: ShowcaseOptions, settings: Settings) -> dict[str, Any]:
    """The dry run, on the FakeMeko of question 4, with a ledger of its own."""
    built = await two_banks.build()
    built.transport.spends_quota = True  # metered into that ledger
    question = built.questions[two_banks.NUMBER]
    source = Source("dry-run", built.datapacks, built.trust or {}, question.event_id)
    with tempfile.TemporaryDirectory(prefix="rta-ask-") as folder:
        backend = live._Backend(settings, Path(folder), fake=built.transport)
        return await guarded(source.kind, body_of(source, None), out, backend, MOST, options, refuse=False)


def body_of(source: Source, client: Any, tell: Callable[[Mapping[str, Any]], None] = lambda _: None) -> Body:
    """``client``: the model's, or None in the dry run."""

    async def body(run: Run) -> dict[str, Any]:
        run.datapacks = source.datapacks
        gateway = run.gateways[AGENT] = run.backend.open(
            AGENT, run.run_id, source.datapacks, run_caps=run.allocation, pool=NAME
        )
        memory = source.memory("fake" if client is None else "live", gateway)
        session: dict[str, Any] | None = None
        if client is None:
            lookups = await _the_most(Desk(memory, run.run_id), source.event_id)
        else:
            session = await agent.investigate(
                memory.questions[two_banks.NUMBER], memory, client, session=run.run_id, tell=tell
            )
            lookups = session["lookups"]
            run.directory.mkdir(parents=True, exist_ok=True)
            save(session, run.directory / f"{run.run_id}.json")  # also one without an answer
        await run.counted()
        run.record["lookups"] = [{k: one[k] for k in ("tool", "status", "meko_calls")} for one in lookups]
        run.record["incomplete"] = _missing(session, source, lookups, run.record["degradations"])
        run.directory.mkdir(parents=True, exist_ok=True)
        run.backend.attempts.write_jsonl(run.directory / "meko-attempts.jsonl")
        if session is not None:
            run.record["session"] = f"{run.run_id}.json"
            run.record["statements"] = {"of": len(session["checks"]["claims"]),
                                        "backed": session["checks"]["backed"]}  # fmt: skip
            if session["outcome"] != "answered":
                raise LiveRunFailed(
                    f"the investigator gave no answer ({session['reason']})", repeatable=False
                )
            if not any(one["status"] == "ok" for one in lookups):  # the answer rests on nothing
                raise LiveRunFailed("no lookup brought anything", repeatable=False)
        (run.directory / "live.json").write_bytes(dumps_json(run.record))
        return {"answer": session}

    return body


async def _the_most(desk: Desk, event_id: str) -> list[dict[str, Any]]:
    """One lookup of each kind, and then the ones that search for what counted, until none is left."""
    first = await desk.look_up("open_decision", event_id)
    await desk.look_up("open_case_file", first["items"][0]["found"]["case_file_sha256"])
    for tool in ("search_patterns", "search_signals", "search_knowledge"):
        await desk.look_up(tool, "support contact, then a new second factor and a new payee")
    while desk.left:
        await desk.look_up("open_decision", event_id)
    return desk.lookups


def _missing(
    session: Mapping[str, Any] | None, source: Source, lookups: Sequence[Mapping[str, Any]],
    degradations: Sequence[Mapping[str, Any]],
) -> list[str]:  # fmt: skip
    """What Meko did not answer, and what keeps the session from being published as it is."""
    lines = [f"{d['agent']} stopped calling Meko ({d['reason']})" for d in degradations]
    failed = sum(one["status"] == "failed" for one in lookups)
    unread, unsought = (
        sum(any(said in item["code_check"] for item in one["items"]) for one in lookups)
        for said in (NO_LIST, NO_SEARCH)
    )
    for n, words in (
        (failed, "failed"), (unread, "could not read the withdrawals"),
        (unsought, "could not search for a memory that counted"),
    ):  # fmt: skip
        if n:
            lines.append(f"{n} of {len(lookups)} lookups {words}")
    text = "" if session is None else dumps_json(session).decode()
    if any(str(pack) in text for pack in (source.datapacks.signals, source.datapacks.patterns)):
        lines.append("the session names a datapack: do not publish it as it is")
    return lines
