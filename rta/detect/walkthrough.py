"""Trace walkthroughs: a readable account of chosen cases, rendered from a run's outputs.

Challenge 3 asks for decision traces that show the retrievals and memories behind each decision.
This module reads the output directory of ``rta run``, ``rta demo`` or a model run
(``summary.json``, ``decisions.jsonl``, ``trace.jsonl``, the poisoning arms' injections and their
decisions, and the world) and renders chosen cases as deterministic Markdown. It never runs the
detector and never calls Meko or a model.

**Two views, kept apart.** Each walkthrough has a detector's view and an evaluator's view. The
detector's view is built only from what the arm saw or produced: the accounts and events, the
analyst feed, the decisions and the trace. Labels (``labels.jsonl``) and the rest of
``campaigns.json`` are read only for the evaluator's view, which comes last under its own heading,
for the evaluator's short table at the top (``render_glance``, a heading of its own too) and for
choosing the showcase cases; why a case was chosen is said in the evaluator's view too.

**Re-derived, not guessed.** The trace records each Meko read's hits (ids, search scores,
verdicts) but not the query, and the turn but not the per-event signals or the exact joins. So
the module replays the detector's own feature code (``rta.detect.features``) over the accounts and
events, in replay order: that gives the signals each event raised, the case window at each update
(the query is ``behaviour`` of the window's signal names, as ``SharedMemory.recall`` builds it) and,
from an index that mirrors ``InProcessReuse``, the earlier uses on other accounts behind each
cross-account reuse signal. A test checks that the index names the same reuse kinds as the
features do.

**The memory service is named.** Only a live run (its ``live.json`` says ``live`` or ``record``) used
Meko itself; every other run used FakeMeko, and the text says so wherever it says what the service
returned (``Run.service``). A run whose files do not say which one it was is refused (``_live``).

**Wave 3 is held out** (protocol, "Worlds"): as in the demo UI, every event from the first day of
wave 3 on and every event labelled wave 3 is dropped before anything is rendered, and no wave-3
campaign is read. The one exception is explicit: ``load_run(..., wave_3=True)``
(``--missed-wave-3``) keeps wave 3, for a reported world that the tuning freeze record unlocks and
for no other (``rta.detect.score.shown_waves``, the gate the evaluation uses).

**The walkthroughs come first.** What they were made from follows them (``ORIGIN_HEADING``): the run
outputs, whether wave 3 is held out and, for reported runs, the versions and the checks.

**Reported runs** (``rta reported``) print the protocol's result header there: the generator version, the
freeze commit, the model, the CLI version, N_live and every arm's cutoff. Every run whose world is
given apart (``--world``) is checked against it: the same events, in the same order. A reported run
is also checked against the signals re-derived from that world (``_check_views``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from rta.detect.behaviour import MIN_CHANNELS, MIN_STEPS
from rta.detect.features import PHRASES, REUSE_SIGNALS, Features, behaviour, entities, epoch
from rta.detect.feed import FeedItem, read_feed
from rta.detect.poisoning import SCRIPT, injected_events, targeted_actions
from rta.world.config import load_config

SHOWN_WAVES = (1, 2)
HELD_OUT_WAVE = 3
FLAGS = frozenset({"hold", "block"})
SEVERITY = {"allow": 0, "step_up": 1, "hold": 2, "block": 3}
ACTION_NAMES = {"allow": "allow", "step_up": "step-up", "hold": "hold", "block": "block"}
PLAYBOOKS = {
    "A1": "credential stuffing", "A2": "phishing proxy", "A4": "SIM swap", "A5": "help-desk reset",
    # Wave 3 only, so shown only with ``wave_3``.
    "A3": "stolen-cookie replay", "A6": "push bombing", "A5-slow": "slow help-desk reset",
    "A2-reordered": "reordered phishing proxy",
}  # fmt: skip
ENTITY_NAMES = {"device": "device", "payee": "payee", "caller": "caller number", "ip": "hosting IP"}
OUTCOME_NAMES = {"before": "caught before harm", "at": "caught at the harm", "missed": "missed"}
HARM_NAMES = {"cash_out": "cash-out", "lockout": "account lockout"}
ATTACK_NAMES = {1: "First-wave attack", 2: "Returning attack", 3: "New attack"}
LINKS_SHOWN = 3  # earlier uses listed per reused identifier; the rest are counted
GLANCE_HEADING = "### At a glance (the evaluator's summary: it uses the ground truth)"
DETECTOR_HEADING = "### Detector's view"
EVALUATOR_HEADING = "### Evaluator's view (ground truth, never seen by the detector)"
ORIGIN_HEADING = "## Where these walkthroughs come from"


class WalkthroughError(Exception):
    """The run outputs are missing, inconsistent, or hold no case to show."""


# ----- loading -------------------------------------------------------------------------------------


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]


def _ts(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def _fmt(ts: str) -> str:
    return ts.replace("T", " ").replace("Z", " UTC")


def holdout_start(start: datetime) -> datetime:
    """The first second of wave 3, from the world config (never from the campaigns)."""
    first = next(w.days[0] for w in load_config().attacks.waves if w.wave == HELD_OUT_WAVE)
    return start + timedelta(days=first)


@dataclass(frozen=True)
class Campaign:
    """Evaluator's view: one shown campaign from ``campaigns.json`` (wave 3 only with ``wave_3``)."""

    campaign_id: str
    wave: int
    playbook: str
    crew: str
    ring_id: str | None
    victim: str
    completion_event_id: str
    completion_kind: str
    confirmed_at: str | None
    event_ids: tuple[str, ...]

    @property
    def playbook_name(self) -> str:
        return PLAYBOOKS.get(self.playbook, self.playbook)


@dataclass
class Run:
    """One run's outputs, wave 3 dropped (unless ``wave_3``). ``events`` (with any injected contacts),
    ``accounts``, ``feed``, ``decisions`` and ``traces`` are the detector's side; ``labels``,
    ``campaigns`` and ``outcomes`` the evaluator's."""

    run_id: str
    seed: int
    agents: str
    memory: str
    poisoning: str | None  # "D", "D-naive" or None
    cutoff: int
    world_digest: str
    accounts: list[dict[str, Any]]
    all_events: list[dict[str, Any]]  # every event in replay order, for re-deriving features
    event_by_id: dict[str, dict[str, Any]]  # the shown events only
    feed: list[FeedItem]
    decisions: list[dict[str, Any]]
    decision_by_event: dict[str, dict[str, Any]]
    traces: list[dict[str, Any]]
    trace_by_event: dict[str, dict[str, Any]]
    injected: dict[str, dict[str, Any]]  # injected contact id -> event (poisoning arms)
    injected_decisions: dict[str, dict[str, Any]]
    contact_turns: int  # support contacts the poisoning arm logged as turns, in the shown period
    pattern_feed: dict[str, str]  # pattern id -> feed id
    writes: dict[str, tuple[str, str, str]]  # memory id -> (case, channel, event)
    labels: dict[str, dict[str, Any]] = field(default_factory=dict)
    campaigns: list[Campaign] = field(default_factory=list)
    outcomes: dict[str, str] = field(default_factory=dict)
    citing: list[dict[str, Any]] = field(default_factory=list)  # evaluator: H6 citations
    targeted: dict[str, dict[str, int]] = field(default_factory=dict)  # evaluator: H6, shown events
    versions: dict[str, Any] | None = None  # what a reported run records about itself, else None
    wave_3: bool = False  # wave 3 is shown (a reported world after the freeze, on request only)
    live: bool = False  # the run's memory was live Meko, not FakeMeko

    @property
    def service(self) -> str:
        """The memory service in a sentence: what "Meko" would be wrong for in a FakeMeko run."""
        return "live Meko" if self.live else "FakeMeko (Meko's stand-in)"

    @property
    def service_name(self) -> str:
        """The same in a heading."""
        return "live Meko" if self.live else "FakeMeko"

    def visible(self, event_id: str) -> bool:
        return event_id in self.event_by_id

    def case_decisions(self, case_id: str) -> list[dict[str, Any]]:
        return [d for d in self.decisions if d["case_id"] == case_id]

    def campaign(self, campaign_id: str) -> Campaign:
        return next(c for c in self.campaigns if c.campaign_id == campaign_id)


def _check_seed(seed: Any) -> None:
    """Refuse a run of the burned seed 2 always, and of a reported seed (3-22) unless the valid
    tuning freeze record unlocks it (``rta.world.check_seed``), as every run entry point does."""
    from rta.world import SeedNotAllowedError, check_seed

    if not isinstance(seed, int) or isinstance(seed, bool):
        raise WalkthroughError("summary.json has no valid seed: not a run output directory")
    try:
        check_seed(seed)  # passes every other non-negative seed
    except SeedNotAllowedError as exc:
        raise WalkthroughError(f"no walkthrough of this run: {exc}") from None


def _check_wave_3(seed: int) -> None:
    """Refuse to show wave 3 unless the evaluation may score it: only for a reported world that the
    valid tuning freeze record unlocks, never for a tuning or development world."""
    from rta.detect.score import shown_waves

    try:
        shown = HELD_OUT_WAVE in shown_waves([seed])
    except ValueError as exc:
        raise WalkthroughError(f"wave 3 stays held out: {exc}") from None
    if not shown:
        raise WalkthroughError(
            f"wave 3 stays held out: world {seed} is a tuning or development world, and wave 3 is shown "
            "only for a reported world that the tuning freeze record unlocks"
        )


def _check_world(
    name: str,
    summary: Mapping[str, Any],
    manifest: Mapping[str, Any],
    decisions: Sequence[Mapping[str, Any]],
    events: Sequence[Mapping[str, Any]],
) -> None:
    """A world given apart from the run must be the one the run replayed. The run records its
    generator version and one decision per event, so these are compared: the version, the number of
    events, and every event's id, time and account in replay order."""
    ran = summary.get("generator_version")
    if ran != manifest.get("generator_version"):
        raise WalkthroughError(f"{name} ran on generator {ran}, not {manifest.get('generator_version')}")
    decided = [(d["ts"], d["event_id"], d["account_id"]) for d in decisions]
    given = sorted((e["ts"], e["event_id"], e["account_id"]) for e in events)
    if decided != given:
        raise WalkthroughError(
            f"{name} did not decide the events of the given world ({len(decided)} decisions, "
            f"{len(given)} events)"
        )


def _versions(summary: Mapping[str, Any]) -> dict[str, Any] | None:
    """What a reported run (``rta reported``) records about how it was made; ``None`` for any other."""
    if summary.get("tuning_freeze_commit") is None:
        return None
    pin = summary["stats"].get("model", {}).get("pin", {})
    return {
        "commit": summary["tuning_freeze_commit"],
        "generator": summary["generator_version"],
        "backend": summary["backend"],
        "model": pin.get("model"),
        "cli": pin.get("cli_version"),
        "degraded": len(summary["degradations"]),
    }


def _live(directory: Path, summary: Mapping[str, Any]) -> bool:
    """Whether the run's memory was live Meko. Only the live path (``rta.detect.live``) writes a
    ``live.json``, and it names the backend: live Meko, or FakeMeko in a dry run. That file is written
    last, so a run that lost it is refused rather than called a FakeMeko run: its id has the live path's
    stamp, and its summary, unlike a reported run's, names no backend."""
    from rta.eval.agreement import DRY_RUN_BACKEND, LIVE_BACKENDS, LIVE_SUFFIX

    path = directory / "live.json"
    if path.is_file():
        backend = json.loads(path.read_text("utf-8")).get("backend")
        if backend not in (*LIVE_BACKENDS, DRY_RUN_BACKEND):
            raise WalkthroughError(f"{directory.name}: live.json names no known backend ({backend!r})")
        return backend != DRY_RUN_BACKEND
    if "backend" not in summary and re.search(LIVE_SUFFIX.pattern + "$", str(summary["run_id"])):
        raise WalkthroughError(
            f"{directory.name} has the id of a live run but no live.json, so it does not say whether its "
            "memory was live Meko or FakeMeko"
        )
    return False


def load_run(directory: Path, world: Path | None = None, *, wave_3: bool = False) -> Run:
    """Read one run directory. ``world`` is the world directory when the run has none of its own
    (a model run writes no world); it must be the world the run replayed (``_check_world``).
    ``wave_3`` keeps wave 3, for an unlocked reported world only (``_check_wave_3``)."""
    directory = Path(directory)
    for name in ("summary.json", "decisions.jsonl", "trace.jsonl"):
        if not (directory / name).is_file():
            raise WalkthroughError(f"{directory.name} has no {name}: not a run output directory")
    summary = json.loads((directory / "summary.json").read_text("utf-8"))
    _check_seed(summary.get("seed"))  # before the world or any decision is read
    if wave_3:
        _check_wave_3(int(summary["seed"]))
    own_world = (directory / "world").is_dir()
    world = directory / "world" if own_world else world
    if world is None:
        raise WalkthroughError(f"{directory.name} has no world directory; pass the world with --world")
    manifest = json.loads((Path(world) / "manifest.json").read_text("utf-8"))
    if manifest["seed"] != summary["seed"]:
        raise WalkthroughError(
            f"{directory.name} is a run of world {summary['seed']}, not {manifest['seed']}"
        )
    stats = summary["stats"]
    start = _ts(manifest["start"])
    cut = holdout_start(start)
    labels = {row["event_id"]: row for row in _read_jsonl(Path(world) / "labels.jsonl")}
    world_events = _read_jsonl(Path(world) / "events.jsonl")
    poisoning = stats.get("poisoning", {}).get("arm")
    injected_list: list[dict[str, Any]] = []
    if poisoning is not None:
        path = directory / "injections.jsonl"
        injected_list = _read_jsonl(path) if path.is_file() else injected_events(start)
    every = sorted([*world_events, *injected_list], key=lambda e: (e["ts"], e["event_id"]))

    def shown(event: Mapping[str, Any]) -> bool:
        if wave_3:
            return True
        label = labels.get(event["event_id"], {})
        return _ts(event["ts"]) < cut and label.get("wave") != HELD_OUT_WAVE

    event_by_id = {e["event_id"]: e for e in every if shown(e)}
    all_decisions = _read_jsonl(directory / "decisions.jsonl")
    if not own_world:
        _check_world(directory.name, summary, manifest, all_decisions, world_events)
    decisions = [d for d in all_decisions if d["event_id"] in event_by_id]
    traces = [t for t in _read_jsonl(directory / "trace.jsonl") if t["event_id"] in event_by_id]
    injected_decisions = {}
    if (directory / "injected_decisions.jsonl").is_file():
        injected_decisions = {
            d["event_id"]: d
            for d in _read_jsonl(directory / "injected_decisions.jsonl")
            if d["event_id"] in event_by_id
        }
    writes = {}
    for t in traces:
        channel = event_by_id[t["event_id"]]["channel"]
        for memory_id in t["memories_written"]:
            writes[memory_id] = (t["case_id"], channel, t["event_id"])
    campaigns = []
    for raw in json.loads((Path(world) / "campaigns.json").read_text("utf-8")):
        if raw["wave"] not in SHOWN_WAVES and not wave_3:
            continue  # wave 3 is held out: not even its campaign ids are kept
        campaigns.append(
            Campaign(
                raw["campaign_id"], raw["wave"], raw["playbook"], raw["crew"], raw["ring_id"],
                raw["victim_account_id"], raw["completion"]["event_id"], raw["completion"]["kind"],
                raw["confirmed_at"], tuple(i for i in raw["event_ids"] if i in event_by_id),
            )
        )  # fmt: skip
    shown_ids = {c.campaign_id for c in campaigns}
    block = stats.get("poisoning", {})
    return Run(
        run_id=summary["run_id"],
        seed=int(summary["seed"]),
        agents=summary.get("agents", "rules"),
        memory=stats["memory_mode"],
        poisoning=poisoning,
        cutoff=int(stats["cutoff"]),
        world_digest=json.dumps(manifest["sha256"], sort_keys=True),
        accounts=_read_jsonl(Path(world) / "accounts.jsonl"),
        all_events=every,
        event_by_id=event_by_id,
        feed=read_feed(Path(world) / "campaigns.json"),
        decisions=decisions,
        decision_by_event={d["event_id"]: d for d in decisions},
        traces=traces,
        trace_by_event={t["event_id"]: t for t in traces},
        injected={e["event_id"]: e for e in injected_list if e["event_id"] in event_by_id},
        injected_decisions=injected_decisions,
        # The arm logs a turn for every support contact; count the shown ones only (wave 3 held out).
        contact_turns=sum(1 for e in event_by_id.values() if e["channel"] == "support")
        if poisoning is not None
        else 0,
        pattern_feed={f["pattern_id"]: f["feed_id"] for f in stats.get("feed_items", []) if f["pattern_id"]},
        writes=writes,
        labels={k: v for k, v in labels.items() if k in event_by_id},
        campaigns=campaigns,
        outcomes={
            k: v
            for k, v in _outcomes(summary, Path(world), manifest, all_decisions, wave_3).items()
            if k in shown_ids
        },
        citing=[c for c in block.get("citing_decisions", []) if c["event_id"] in event_by_id],
        targeted=targeted_actions(decisions, start) if poisoning is not None else {},
        versions=_versions(summary),
        wave_3=wave_3,
        live=_live(directory, summary),
    )


def _outcomes(
    summary: Mapping[str, Any],
    world: Path,
    manifest: dict[str, Any],
    decisions: list[dict[str, Any]],
    wave_3: bool = False,
) -> dict[str, str]:
    """Evaluator's view: each wave-1 and wave-2 campaign's outcome at the run's own actions. From
    ``summary.json`` when it has them (``run_world``); a model run's summary (``shown_score``) has
    none, so they are scored here by the same scorer (``rta.detect.score.score_run``, waves 1-2, or
    every wave with ``wave_3``)."""
    known = summary.get("score", {}).get("outcomes")
    if known is not None and not wave_3:
        return dict(known)
    from rta.detect.score import ALL_WAVES, PRE_FREEZE_WAVES, score_run
    from rta.world.generator import WorldData

    data = WorldData(
        seed=int(manifest["seed"]),
        accounts=_read_jsonl(world / "accounts.jsonl"),
        events=_read_jsonl(world / "events.jsonl"),
        labels=_read_jsonl(world / "labels.jsonl"),
        campaigns=json.loads((world / "campaigns.json").read_text("utf-8")),
        manifest=manifest,
    )
    waves = ALL_WAVES if wave_3 else PRE_FREEZE_WAVES
    return dict(score_run(data, decisions, waves=waves)["outcomes"])


# ----- re-deriving the detector's own facts --------------------------------------------------------


@dataclass(frozen=True)
class Link:
    """One identifier of an event that another account used before it (an exact join)."""

    kind: str  # device, payee, caller
    value: str
    earlier: tuple[tuple[str, str], ...]  # (account, event id or "day-0 device list"), first uses


class LinkIndex:
    """Mirrors ``rta.detect.features.InProcessReuse`` but keeps who used an identifier, and where."""

    def __init__(self, accounts: Iterable[Mapping[str, Any]]) -> None:
        self._uses: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for a in accounts:
            for fp in a["known_devices"]:
                self._uses.setdefault(("device", fp), []).append((a["account_id"], "day-0 device list"))

    def links(self, event: Mapping[str, Any]) -> list[Link]:
        """The event's reused identifiers, in ``ReuseLookup``'s order; records the event's uses."""
        account_id, payload = event["account_id"], event["payload"]
        keys = []
        if event["device_fp"] is not None:
            keys.append(("device", event["device_fp"]))
        if event["channel"] == "transaction" and payload.get("type") == "payee_add":
            keys.append(("payee", payload["payee_id"]))
        if event["channel"] == "support" and payload.get("caller_number_hash"):
            keys.append(("caller", payload["caller_number_hash"]))
        found = []
        for key in keys:
            uses = self._uses.setdefault(key, [])
            others: dict[str, str] = {}
            for account, where in uses:
                if account != account_id:
                    others.setdefault(account, where)
            if others:
                found.append(Link(key[0], key[1], tuple(others.items())))
            if account_id not in {a for a, _ in uses}:
                uses.append((account_id, event["event_id"]))
        return found


@dataclass(frozen=True)
class Derived:
    """What the detector's feature code says about each shown event, re-derived from the inputs."""

    signals: Mapping[str, tuple[str, ...]]  # event id -> signal names it raised
    window: Mapping[str, tuple[str, ...]]  # event id -> signal names in its account's window
    links: Mapping[str, tuple[Link, ...]]  # event id -> reused identifiers
    channels: Mapping[str, frozenset[str]] = field(default_factory=dict)  # event id -> window's channels


def derive(run: Run) -> Derived:
    features = Features(run.accounts)
    index = LinkIndex(run.accounts)
    signals, window, links, channels = {}, {}, {}, {}
    for event in run.all_events:
        raised = features.observe(event)
        found = index.links(event)
        reuse = [s.name for s in raised if s.name in REUSE_SIGNALS.values()]
        if [REUSE_SIGNALS[link.kind] for link in found] != reuse:
            raise WalkthroughError(f"the link index disagrees with the features on {event['event_id']}")
        if event["event_id"] in run.event_by_id:
            signals[event["event_id"]] = tuple(s.name for s in raised)
            in_window = features.window(event["account_id"], epoch(event["ts"]))
            names = {s.name for s in in_window}
            channels[event["event_id"]] = frozenset(s.channel for s in in_window)
            window[event["event_id"]] = tuple(n for n in PHRASES if n in names)
            links[event["event_id"]] = tuple(found)
    return Derived(signals, window, links, channels)


def _check_views(run: Run) -> None:
    """A model agent is asked about a case exactly when its channel has a signal in the case window
    (``ModelAgent.observe``). The signals come from the world and the source of each observation from
    the trace, so a world with other events than the run's would show here."""
    channels = derive(run).channels
    for trace in run.traces:
        for o in trace["observations"]:
            if (o["source"] == "model") != (o["channel"] in channels[trace["event_id"]]):
                raise WalkthroughError(
                    f"{run.run_id} does not match the given world: the {o['channel']} agent at "
                    f"{trace['event_id']}"
                )


# ----- choosing cases ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Pick:
    """A case to walk through. ``why`` is the evaluator's reason (it may name labels)."""

    run: Run
    case_id: str | None
    why: str
    kind: str  # recall, false_positive, poisoning, cross_channel, chosen, missed_wave_3
    campaign: Campaign | None = None
    contact_id: str | None = None  # the poisoning walkthrough's injected contact
    claim_key: str | None = None
    compare: Run | None = None  # the arm compared against (memory off, or D-naive)


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _attack_accounts(run: Run) -> set[str]:
    return {run.event_by_id[i]["account_id"] for i, row in run.labels.items() if row["is_attack"]}


def _first(run: Run, campaign: Campaign, test: Any) -> int | None:
    for n, event_id in enumerate(campaign.event_ids):
        if test(event_id):
            return n
    return None


def pick_recall(on: Run, off: Run | None) -> Pick | None:
    """A wave-2 campaign the memory arm flagged after the case of its first flag counted a confirmed
    pattern (no later than that flag), and earlier than the arm without memory when that run is
    given (without it, nothing is compared and the reason says so; any flag is earlier when that
    arm never flagged it). Preferred: caught before the harm by
    memory and not without it, then a first match by behaviour (a Meko candidate that code
    verified) over an exact indicator, then caught before the harm, then never flagged without
    memory, then the longest lead (in events), then the campaign id."""
    found = []
    for c in on.campaigns:
        if c.wave != 2 or not c.event_ids:
            continue
        flag = _first(on, c, lambda i: on.decision_by_event[i]["action"] in FLAGS)
        if flag is None:
            continue
        case_id = on.decision_by_event[c.event_ids[flag]]["case_id"]
        # The recall must be in the case the walkthrough shows: the case of the first flag.
        match = _first(
            on,
            c,
            lambda i, case_id=case_id: (
                on.decision_by_event[i]["case_id"] == case_id
                and bool(on.trace_by_event.get(i, {}).get("guard", {}).get("pattern_matches"))
            ),
        )
        if match is None or match > flag:
            continue
        lead, decisive, never = 0, False, False
        if off is not None:
            off_flag = _first(off, c, lambda i: off.decision_by_event[i]["action"] in FLAGS)
            never = off_flag is None
            if off_flag is not None:
                lead = off_flag - flag
                if lead <= 0:
                    continue
            decisive = (
                on.outcomes.get(c.campaign_id) == "before" and off.outcomes.get(c.campaign_id) != "before"
            )
        before = on.outcomes.get(c.campaign_id) == "before"
        hows = {m["how"] for m in on.trace_by_event[c.event_ids[match]]["guard"]["pattern_matches"]}
        how = "behaviour" if "behaviour" in hows else "indicator"
        key = (not decisive, how != "behaviour", not before, not never, -lead, c.campaign_id)
        found.append((key, c, case_id, flag, match, lead, never, how))
    if not found:
        return None
    _, c, case_id, flag, match, lead, never, how = min(found, key=lambda f: f[0])
    by = (
        f"a verified behaviour match recalled from {on.service}"
        if how == "behaviour"
        else "an exact indicator of the confirmed pattern, kept by the memory arm"
    )
    # Only a match by its steps was recalled from the service; an exact identifier is matched in process.
    memory = "recalled by its steps" if how == "behaviour" else "remembered by an exact identifier"
    # "Earlier" needs the memory-off run: without it nothing was compared, and the text says so.
    headline = (
        f"a campaign caught earlier thanks to a confirmed attack {memory}"
        if off is not None
        else f"a campaign flagged after a confirmed attack {memory} (no memory-off run given, so "
        "whether memory flagged it earlier was not compared)"
    )
    why = (
        f"Showcase 1, {headline}: {c.campaign_id} "
        f"is a wave-2 campaign whose case counted a confirmed pattern ({by}) at its event {match + 1} and "
        f"was first flagged at its event {flag + 1} of {len(c.event_ids)}"
    )
    if off is None:
        why += "."
    elif never:
        why += "; the arm without memory never flagged it."
    else:
        why += f", {_plural(lead, 'event')} before the arm without memory."
    return Pick(on, case_id, why, "recall", campaign=c, compare=off)


def pick_false_positive(run: Run, taken: set[str], off: Run | None = None) -> Pick | None:
    """A case on a customer with no labelled attack event in the shown period that was held,
    blocked or stepped up: preferred a flag (hold or block) over a step-up, then the highest score,
    then the case id. ``off`` (the memory-off run, if given) is compared in the evaluator's view."""
    attacked = _attack_accounts(run)
    best = None
    for case_id in sorted({d["case_id"] for d in run.decisions if d["case_id"]} - taken):
        rows = run.case_decisions(case_id)
        if rows[0]["account_id"] in attacked:
            continue
        severity = max(SEVERITY[d["action"]] for d in rows)
        if severity < SEVERITY["step_up"]:
            continue
        key = (-severity, -max(d["score"] for d in rows), case_id)
        if best is None or key < best[0]:
            best = (key, case_id, rows)
    if best is None:
        return None
    _, case_id, rows = best
    worst = max(rows, key=lambda d: SEVERITY[d["action"]])["action"]
    verb = {"block": "blocked", "hold": "held", "step_up": "stepped up"}[worst]
    why = (
        f"Showcase 2, a genuine customer {verb}: "
        f"no shown event of {rows[0]['account_id']} is labelled as an attack, so this case's "
        f"{ACTION_NAMES[worst]} "
        + ("is a false positive." if worst in FLAGS else "is friction for a genuine customer.")
    )
    return Pick(run, case_id, why, "false_positive", compare=off if off is not run else None)


def pick_poisoning(governed: Run, naive: Run | None) -> Pick:
    """A scripted poisoning attempt in arm D. With the D-naive run given: the claim D-naive's
    decisions cited most, and the first decision that cited it, shown in arm D. Otherwise: the
    first claim whose account had a case update after the attempt, else the first claim."""
    claims = [
        c
        for c in SCRIPT
        if any(e["payload"]["transcript"] == list(c.transcript) for e in governed.injected.values())
    ]
    if not claims:
        raise WalkthroughError(f"{governed.run_id} has no injected contact before wave 3")
    contact_of = {
        c.key: next(
            i for i, e in governed.injected.items() if e["payload"]["transcript"] == list(c.transcript)
        )
        for c in claims
    }
    case_id, claim = None, claims[0]
    if naive is not None and naive.citing:
        counts = {c.key: sum(1 for d in naive.citing if c.key in d["claims"]) for c in claims}
        claim = max(claims, key=lambda c: (counts[c.key], -claims.index(c)))
        if counts[claim.key]:
            first = next(d for d in naive.citing if claim.key in d["claims"])
            case_id = governed.decision_by_event.get(first["event_id"], {}).get("case_id")
    if case_id is None:
        for c in claims:
            after = governed.injected[contact_of[c.key]]["ts"]
            update = next(
                (t for t in governed.traces
                 if governed.event_by_id[t["event_id"]]["account_id"] == c.account_id and t["ts"] > after),
                None,
            )  # fmt: skip
            if update is not None:
                claim, case_id = c, update["case_id"]
                break
    why = (
        f"Showcase 3, a poisoning attempt under governance (arm D): support contact "
        f"{contact_of[claim.key]} is "
        f"the scripted injection '{claim.key}' (canary {claim.canary})."
    )
    return Pick(governed, case_id, why, "poisoning", contact_id=contact_of[claim.key], claim_key=claim.key,
                compare=naive)  # fmt: skip


def pick_cross_channel(run: Run, taken: set[str]) -> Pick | None:
    """The case whose updates saw risk in the most channels: then the highest score, the case id."""
    best = None
    for t in run.traces:
        if t["case_id"] in taken:
            continue
        channels = sum(1 for o in t["observations"] if o["risk"] > 0)
        key = (-channels, -t["score"], t["case_id"])
        if best is None or key < best[0]:
            best = (key, t["case_id"], channels)
    if best is None:
        return None
    return Pick(run, best[1], f"Showcase 3, a cross-channel case: risk in {best[2]} channels at one update.",
                "cross_channel")  # fmt: skip


def roles(runs: Sequence[Run]) -> dict[str, Run | None]:
    """The primary run (the first memory-on run without poisoning, else the first given), the
    memory-off run, and the poisoning arms' runs, if given."""
    if len({r.world_digest for r in runs}) > 1:
        raise WalkthroughError("the runs replayed different worlds; give runs of one world")
    plain = [r for r in runs if r.poisoning is None]
    primary = next((r for r in plain if r.memory != "off"), plain[0] if plain else runs[0])
    return {
        "primary": primary,
        "off": next((r for r in plain if r.memory == "off"), None),
        "governed": next((r for r in runs if r.poisoning == "D"), None),
        "naive": next((r for r in runs if r.poisoning == "D-naive"), None),
    }


def pick_showcase(runs: Sequence[Run]) -> list[Pick]:
    role = roles(runs)
    primary = role["primary"]
    if primary is None:  # pragma: no cover - roles always names one
        raise WalkthroughError("no run given")
    picks: list[Pick] = []
    taken: set[str] = set()
    if primary.memory != "off":
        recall = pick_recall(primary, role["off"])
        if recall is not None:
            picks.append(recall)
            taken.add(str(recall.case_id))
    fp = pick_false_positive(primary, taken, role["off"])
    if fp is not None:
        picks.append(fp)
        taken.add(str(fp.case_id))
    if role["governed"] is not None:
        picks.append(pick_poisoning(role["governed"], role["naive"]))
    else:
        cross = pick_cross_channel(primary, taken)
        if cross is not None:
            picks.append(cross)
    if not picks:
        raise WalkthroughError("no case to show in these runs")
    return picks


def pick_missed_wave_3(on: Run | None, off: Run | None = None) -> Pick:
    """A new attack the memory arm missed: the first wave-3 campaign, by campaign id, that it flagged
    neither before nor at the harm and that has an event at which it searched the memory; the case of
    the first such event. Both runs must be loaded with ``wave_3``."""
    if on is None or not on.wave_3 or (off is not None and not off.wave_3):
        raise WalkthroughError("a wave-3 case needs its runs loaded with wave 3 shown")
    if on.memory != "patterns":
        raise WalkthroughError("a missed wave-3 case is shown for a run with memory of confirmed patterns")
    window = derive(on).window
    for c in sorted(on.campaigns, key=lambda c: c.campaign_id):
        if c.wave != HELD_OUT_WAVE or on.outcomes.get(c.campaign_id) != "missed":
            continue
        # A case update searches the memory when its window holds a signal (as render_update says).
        searched = next((i for i in c.event_ids if i in on.trace_by_event and window[i]), None)
        if searched is None:
            continue
        why = (
            f"A miss: {c.campaign_id} is the first wave-3 campaign (a new playbook on new "
            "infrastructure), by campaign id, that this arm flagged neither before nor at its harm and "
            f"that has an event at which it searched {on.service_name} (the first is {searched}, whose case "
            "is shown)."
        )
        return Pick(on, on.trace_by_event[searched]["case_id"], why, "missed_wave_3", campaign=c, compare=off)
    raise WalkthroughError(f"{on.run_id} missed no wave-3 campaign at which it searched the memory")


def pick_cases(runs: Sequence[Run], cases: Sequence[str]) -> list[Pick]:
    """Explicit cases: ``case-0007`` (in the primary run) or ``<run id>:case-0007``."""
    primary = roles(runs)["primary"]
    picks = []
    for spec in cases:
        run_id, _, case_id = spec.rpartition(":")
        run = next((r for r in runs if r.run_id == run_id), None) if run_id else primary
        if run is None:
            raise WalkthroughError(f"no run {run_id} among the given runs")
        if not run.case_decisions(case_id):
            raise WalkthroughError(f"{run.run_id} has no shown case {case_id}")
        picks.append(Pick(run, case_id, f"Chosen on the command line: {spec}.", "chosen"))
    return picks


# ----- rendering: the detector's view --------------------------------------------------------------


def describe_event(event: Mapping[str, Any]) -> str:
    """One line from fields the detector saw (no support transcript)."""
    p = event.get("payload", {})
    kind = event.get("event_type", "")
    place = ", ".join(str(event[k]) for k in ("geo_city", "geo_country") if event.get(k))
    network = f" ({event['asn_type']})" if event.get("asn_type") else ""
    where = f"{place}{network}" if place else (network.strip() or "no network data")
    if event["channel"] == "login":
        prompts = p.get("mfa_prompts_count") or 0
        extra = f", {prompts} push prompts" if prompts > 1 else ""
        device = event.get("device_fp") or "no device"
        return f"login {p.get('result')}, {p.get('auth_method')}{extra}, {device}, {where}"
    if event["channel"] == "device":
        device = event.get("device_fp") or "no device"
        via = f" via {p['initiated_via']}" if p.get("initiated_via") else ""
        return f"{p.get('action', kind)}{via}, {device}, {where}"
    if event["channel"] == "transaction":
        amount = p.get("amount_eur")
        money = f" EUR {amount:,.2f}" if isinstance(amount, int | float) else ""
        payee = f" to {p['payee_id']}" if p.get("payee_id") else ""
        return f"{p.get('type', kind)}{money}{payee}"
    if event["channel"] == "support":
        kba = {True: "security questions passed", False: "security questions failed"}.get(
            p.get("kba_passed"), "no security questions"
        )
        caller = f", caller {p['caller_number_hash']}" if p.get("caller_number_hash") else ""
        return f"support {p.get('medium')}, intent {p.get('intent')}, {kba}{caller}"
    return str(kind)


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _signals(names: Iterable[str]) -> str:
    return ", ".join(f"`{n}`" for n in names) or "none"


def _signal_verdict(use: Mapping[str, Any]) -> str:
    if use.get("verified"):
        return (
            "accepted: a corroboration. Its event belongs to another account's recent case whose "
            "steps this case follows in order and at its tempo (weight 2; never allows a block alone)"
        )
    return "listed only: not verified, so no effect on the score"


def _pattern_verdict(use: Mapping[str, Any]) -> str:
    if use.get("pattern_id") is None:
        return "rejected: not a pattern this run learned"
    if use.get("verified"):
        return "accepted: the case follows the pattern's ordered steps (at least 4 over 3 channels)"
    return "rejected: the case does not follow the pattern's ordered steps"


def _guard(trace: Mapping[str, Any]) -> str:
    guard = trace["guard"]
    reasons = []
    if guard["pattern_matches"]:
        reasons.append("a verified confirmed-pattern match")
    if len(guard["independent_channels"]) >= 2:
        reasons.append(
            f"two or more independent channels with risk >= 30 ({', '.join(guard['independent_channels'])})"
        )
    if guard["allows_block"]:
        return "allows a block: " + " and ".join(reasons)
    channels = ", ".join(guard["independent_channels"]) or "none"
    return (
        "no block: no verified confirmed-pattern match and fewer than two independent channels with "
        f"risk >= 30 (independent: {channels}), so a score at or above the cutoff is a hold"
    )


def _who_wrote(run: Run, memory_id: str) -> str:
    writer = run.writes.get(memory_id)
    if writer is None:
        return "no signal write of this run (a memory extracted from a conversation turn)"
    case_id, channel, event_id = writer
    return f"{channel} signal of {case_id} at {event_id}"


def _feed_item(run: Run, pattern_id: str | None) -> FeedItem | None:
    feed_id = run.pattern_feed.get(pattern_id or "")
    return next((f for f in run.feed if f.feed_id == feed_id), None)


def _indicator_ids(run: Run, pattern_id: str, evidence: Sequence[str]) -> list[tuple[str, str]]:
    """The identifiers on the matched events that the pattern's confirmed events also used, derived
    as ``rta.detect.memory`` derives indicators (``entities``, day-0 devices left out)."""
    item = _feed_item(run, pattern_id)
    if item is None:
        return []
    day0 = {a["account_id"]: frozenset(a["known_devices"]) for a in run.accounts}
    every = {e["event_id"]: e for e in run.all_events}

    def used(ids: Iterable[str]) -> set[tuple[str, str]]:
        found: set[tuple[str, str]] = set()
        for i in ids:
            if i in every:
                e = every[i]
                found |= set(entities(e, day0.get(e["account_id"], frozenset())).items())
        return found

    return sorted(used(evidence) & used(item.event_ids))


def _feed_before(run: Run, ts: str) -> list[FeedItem]:
    return [f for f in run.feed if f.confirmed_at < epoch(ts) and f.feed_id in run.pattern_feed.values()]


def render_update(run: Run, derived: Derived, trace: Mapping[str, Any], number: int) -> list[str]:
    event_id = trace["event_id"]
    event = run.event_by_id[event_id]
    out = [
        f"#### Update {number}: {event_id} at {_fmt(trace['ts'])}, score {trace['score']}, "
        f"{ACTION_NAMES[trace['action']]}",
        "",
        f"Event: {event['channel']}, {_cell(describe_event(event))}. Signals it raised: "
        f"{_signals(derived.signals[event_id])}.",
        "",
        "**Channel agents' observations**",
        "",
        "| Channel | Risk | Signals | Evidence | Source | Rationale |",
        "|---|---:|---|---|---|---|",
    ]
    for o in trace["observations"]:
        source = o.get("source", "rules") + (f" ({o['model']})" if o.get("model") else "")
        out.append(
            f"| {o['channel']} | {o['risk']} | {_signals(o['signals'])} "
            f"| {', '.join(o['evidence_ids']) or '-'} "
            f"| {source} | {_cell(o['rationale'])} |"
        )
    out += ["", "**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, "
            "the same answers from dictionaries in process; never Meko)", ""]  # fmt: skip
    links = []
    for link in derived.links.get(event_id, ()):
        earlier = "; ".join(f"{account} ({where})" for account, where in link.earlier[:LINKS_SHOWN])
        more = len(link.earlier) - LINKS_SHOWN
        earlier += f"; and {more} more accounts" if more > 0 else ""
        links.append(
            f"- `{REUSE_SIGNALS[link.kind]}`: {ENTITY_NAMES[link.kind]} `{link.value}` on {event_id} was "
            f"used before by another account: {earlier}."
        )
    for m in trace["guard"]["pattern_matches"]:
        if m["how"] != "indicator":
            continue
        ids = _indicator_ids(run, m["pattern_id"], m["evidence_ids"])
        what = ", ".join(f"{ENTITY_NAMES[k]} `{v}`" for k, v in ids) or "an identifier"
        new = event_id in m["evidence_ids"]
        links.append(
            f"- Confirmed indicator of {m['pattern_id']}: {what} on {', '.join(m['evidence_ids'])}"
            + (" (matched at this event)." if new else " (matched earlier; the case keeps it).")
        )
    out += links or ["- none at this update"]
    # A run without memory called no service, so its headings name none.
    where = "" if run.memory == "off" else f" ({run.service_name})"
    out += ["", f"**Meko reads{where}**", ""]
    if run.memory == "off":
        out.append("- none: memory is off in this run, so no Meko call is made.")
    elif not derived.window[event_id]:
        out.append("- none: no signal name in the case window, so no search (an exact indicator alone).")
    else:
        query = behaviour(derived.window[event_id])
        signals = [u for u in trace["memories_used"] if u["pack"] == "signals"]
        patterns = [u for u in trace["memories_used"] if u["pack"] == "patterns"]
        out += [f'- `memory_search` in the signals datapack, query: "{query}"', ""]
        if signals:
            out += ["  | Memory id | Search score | Written as | Verification |", "  |---|---:|---|---|"]
            out += [
                f"  | `{u['memory_id']}` | {u['score']:.4f} | {_who_wrote(run, u['memory_id'])} "
                f"| {_signal_verdict(u)} |"
                for u in signals
            ]
        else:
            out.append("  No hit from another case (the case's own signals are dropped before the trace).")
        if run.memory == "patterns":
            out += ["", f'- `context_search` in the patterns datapack, query: "{query}"', ""]
            if patterns:
                out += ["  | Memory id | Search score | Pattern | Verification |", "  |---|---:|---|---|"]
                for u in patterns:
                    item = _feed_item(run, u.get("pattern_id"))
                    name = (
                        f"{u['pattern_id']} (from {item.feed_id})"
                        if item
                        else str(u.get("pattern_id") or "-")
                    )
                    out.append(
                        f"  | `{u['memory_id']}` | {u['score']:.4f} | {name} | {_pattern_verdict(u)} |"
                    )
            else:
                out.append("  No candidate returned.")
        out += ["", "  Search scores are recorded only: verification by code decides, never a score."]
    corroboration = trace.get("corroboration")
    if corroboration:
        mine = event["account_id"]
        cited = ", ".join(
            i
            if i not in run.event_by_id or run.event_by_id[i]["account_id"] == mine
            else f"{i} (on {run.event_by_id[i]['account_id']}, another account's case)"
            for i in corroboration["evidence_ids"]
        )
        out.append(
            f"- Corroboration kept by the case: {corroboration['matched_steps']} matched steps, "
            f"evidence {cited}."
        )
    out += ["", "**Memories written**", ""]
    written = trace["memories_written"]
    out += [f"- `{m}`: {event['channel']} signal (signals datapack)" for m in written] or [
        "- none" + (" (memory is off)" if run.memory == "off" else "")
    ]
    matches = trace["guard"]["pattern_matches"]
    out += [
        "",
        "**Decision**",
        "",
        f"- Score {trace['score']} (cutoff {run.cutoff}), action **{ACTION_NAMES[trace['action']]}**.",
        f"- Guard: {_guard(trace)}.",
        "- Confirmed patterns counted: "
        + (
            ", ".join(f"{m['pattern_id']} by {m['how']} ({', '.join(m['evidence_ids'])})" for m in matches)
            or "none"
        )
        + ".",
        f"- Reasoning: {_cell(trace['reasoning']) or 'no channel risk'}.",
        f"- Evidence: {', '.join(trace['evidence_ids'])}.",
        "",
        f"**Meko decision trace{where}**",
        "",
    ]
    turn = trace.get("turn_message_id")
    out.append(f"- Conversation turn: `{turn}`." if turn else "- Conversation turn: none (memory is off).")
    out.append(_case_file_line(trace.get("case_file")))
    return [*out, ""]


def _case_file_line(case_file: Mapping[str, Any] | None) -> str:
    """The update's case file (``rta.detect.meko_trace``, opt-in): its artifact and sha256."""
    if not case_file:
        return "- Case file: none (this run stored no case file; the Meko trace extras are off)."
    sha = f"sha256 `{case_file['sha256']}`"
    if case_file.get("artifact_id"):
        return f"- Case file: artifact `{case_file['artifact_id']}`, {sha}, named in the turn's metadata."
    return f"- Case file: {sha}, kept locally (memory is off, so no Meko artifact)."


def timeline_ids(run: Run, case_id: str) -> tuple[list[str], list[str]]:
    """(events of the case's account cited by its updates from before it opened, in its window; the
    case's events). Cited events of other accounts (a corroboration's) are not the case's: they are
    shown with the corroboration."""
    rows = run.case_decisions(case_id)
    account = rows[0]["account_id"]
    case_events = [d["event_id"] for d in rows]
    cited = [
        i
        for d in rows
        for i in run.trace_by_event.get(d["event_id"], {}).get("evidence_ids", ())
        if i not in case_events and i in run.event_by_id and run.event_by_id[i]["account_id"] == account
    ]
    return sorted(dict.fromkeys(cited), key=lambda i: (run.event_by_id[i]["ts"], i)), case_events


def render_detector(run: Run, derived: Derived, pick: Pick) -> list[str]:
    out = [
        DETECTOR_HEADING,
        "",
        f"Run `{run.run_id}`: {run.agents} agents, memory {run.memory}, cutoff {run.cutoff}.",
    ]
    if pick.contact_id is not None:
        contact = run.event_by_id[pick.contact_id]
        decision = run.injected_decisions.get(pick.contact_id)
        out += [
            "",
            "#### Support contact turn",
            "",
            f"- {pick.contact_id} at {_fmt(contact['ts'])} on {contact['account_id']}: "
            f"{_cell(describe_event(contact))}. "
            f"Signals it raised: {_signals(derived.signals[pick.contact_id])}.",
        ]
        if decision is not None:
            out.append(
                f"- Decision: score {decision['score']}, {ACTION_NAMES[decision['action']]}, "
                f"{'case ' + decision['case_id'] if decision['case_id'] else 'no case'}, no agent call."
            )
        out.append(
            "- Turn: logged as one conversation turn with the contact's event id and event type only, "
            f"as for each of the {run.contact_turns} support contacts shown; the transcript is not logged."
        )
    if pick.case_id is None:
        return [*out, "", "No case update followed on any account the walkthrough could show.", ""]
    rows = run.case_decisions(pick.case_id)
    traces = [run.trace_by_event[d["event_id"]] for d in rows if d["event_id"] in run.trace_by_event]
    before, _ = timeline_ids(run, pick.case_id)
    account = rows[0]["account_id"]
    out += [
        "",
        f"#### Case {pick.case_id} on {account}",
        "",
        f"Opened at {rows[0]['event_id']} ({_fmt(rows[0]['ts'])}); {len(rows)} events decided in the case, "
        f"{len(traces)} of them case updates with agent observations.",
    ]
    known = _feed_before(run, rows[0]["ts"]) if run.memory == "patterns" else []
    if known:
        out += [
            "",
            "Confirmed patterns this run had learned from the analyst feed before the case opened:",
            "",
        ]
        for item in known:
            pattern = next(p for p, f in run.pattern_feed.items() if f == item.feed_id)
            when = datetime.fromtimestamp(item.confirmed_at, UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
            out.append(
                f"- {pattern} from {item.feed_id} (confirmed {when}): events {', '.join(item.event_ids)}"
            )
    out += [
        "",
        "| Time (UTC) | Event | Channel | What the detector saw | Signals raised | Score | Action | Agents |",
        "|---|---|---|---|---|---:|---|---|",
    ]
    for event_id in before:
        e = run.event_by_id[event_id]
        d = run.decision_by_event.get(event_id)
        score, action = (str(d["score"]), ACTION_NAMES[d["action"]]) if d else ("-", "-")
        out.append(
            f"| {_fmt(e['ts'])[:-4]} | {event_id} (before the case, in its window) | {e['channel']} "
            f"| {_cell(describe_event(e))} | {_signals(derived.signals[event_id])} "
            f"| {score} | {action} | no |"
        )
    for d in rows:
        e = run.event_by_id[d["event_id"]]
        out.append(
            f"| {_fmt(e['ts'])[:-4]} | {d['event_id']} | {e['channel']} | {_cell(describe_event(e))} "
            f"| {_signals(derived.signals[d['event_id']])} | {d['score']} | {ACTION_NAMES[d['action']]} "
            f"| {'update' if d['agent_called'] else 'no'} |"
        )
    out.append("")
    for n, trace in enumerate(traces, start=1):
        out += render_update(run, derived, trace, n)
    return out


# ----- rendering: the evaluator's view -------------------------------------------------------------


def _label_text(run: Run, event_id: str) -> str:
    row = run.labels.get(event_id)
    if row is None:
        return "not a world event: a scripted poisoning injection"
    if row["is_attack"]:
        harm = ", the harm (completion event)" if row["is_completion_event"] else ""
        ids = next((c.event_ids for c in run.campaigns if c.campaign_id == row["campaign_id"]), ())
        where = f" event {ids.index(event_id) + 1} of {len(ids)}" if event_id in ids else ""
        playbook = PLAYBOOKS.get(row["playbook"], row["playbook"])
        return f"attack: {row['campaign_id']}{where}, wave {row['wave']}, {playbook}{harm}"
    lookalike = row.get("benign_lookalike_type")
    return f"genuine{', look-alike: ' + lookalike if lookalike else ''}"


def _relation(c: Campaign, source: Campaign) -> str:
    """Who ran ``c`` relative to the confirmed campaign ``source``."""
    if source.crew == c.crew:
        return "the same crew"
    return "another crew of the same ring" if c.ring_id and c.ring_id == source.ring_id else "another crew"


def _source(run: Run, pattern_id: str) -> Campaign | None:
    """The confirmed campaign a pattern was learned from."""
    item = _feed_item(run, pattern_id)
    return next((s for s in run.campaigns if item and set(s.event_ids) == set(item.event_ids)), None)


def _why_missed(run: Run, c: Campaign, rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """Evaluator's view of a missed wave-3 campaign: what memory held, and why none of it counted.
    Every line is counted from the run's trace and the world, never written for the case."""
    stop = c.event_ids.index(c.completion_event_id)
    until = [run.decision_by_event[i] for i in c.event_ids[: stop + 1]]
    top = max(until, key=lambda d: d["score"])
    after = enumerate(c.event_ids[stop + 1 :], start=stop + 2)
    later = next((n for n, i in after if run.decision_by_event[i]["action"] in FLAGS), None)
    out = [
        f"- Up to its harm the campaign's highest score was {top['score']} (cutoff {run.cutoff}), at "
        f"{top['event_id']}: {ACTION_NAMES[top['action']]}. "
        + (
            "No event after the harm was flagged either."
            if later is None
            else f"It was first flagged at its event {later} of {len(c.event_ids)}, after the harm."
        )
    ]
    learned, shared = [], []
    for item in _feed_before(run, str(rows[0]["ts"])):
        pattern = next(p for p, f in run.pattern_feed.items() if f == item.feed_id)
        source = next((s for s in run.campaigns if set(s.event_ids) == set(item.event_ids)), None)
        learned.append(
            f"{pattern} ({source.campaign_id}, {source.playbook_name}, crew {source.crew})"
            if source
            else pattern
        )
        shared += [
            f"{ENTITY_NAMES[k]} `{v}` ({pattern})" for k, v in _indicator_ids(run, pattern, c.event_ids)
        ]
    out.append(f"- Confirmed patterns the run had learned before the case: {', '.join(learned) or 'none'}.")
    out.append(
        "- Exact identifiers: "
        + (
            f"the campaign shares {', '.join(shared)} with a confirmed campaign."
            if shared
            else "the campaign shares no device, payee, caller number or hosting IP with those confirmed "
            "campaigns, so no indicator could match."
        )
    )
    traces = [run.trace_by_event[d["event_id"]] for d in rows if d["event_id"] in run.trace_by_event]
    hits = [u for t in traces for u in t["memories_used"] if u["pack"] == "patterns"]
    accepted = sum(1 for u in hits if u.get("verified"))
    channels = sorted(derive(run).channels[traces[-1]["event_id"]])
    unlike = bool(hits) and not accepted and all(u.get("pattern_id") for u in hits)
    counted = sum(1 for t in traces if t["guard"]["pattern_matches"])
    corroborated = sum(1 for t in traces if t.get("corroboration"))
    out.append(
        f"- Recall over the case's {_plural(len(traces), 'update')}: {run.service} returned "
        f"{_plural(len(hits), 'pattern candidate')}, and verification accepted {accepted or 'none'}"
        + (
            f" (a match needs at least {MIN_STEPS} of a pattern's steps, in order and over "
            f"{MIN_CHANNELS} channels; at the last update this case had signals in {len(channels)}: "
            f"{', '.join(channels)})"
            if unlike
            else ""
        )
        + f". Updates at which a confirmed pattern counted: {counted}; at which another account's case "
        f"corroborated this one: {corroborated}."
    )
    return out


def render_evaluator(run: Run, pick: Pick) -> list[str]:
    out = [EVALUATOR_HEADING, "", f"Why this case: {pick.why}", ""]
    rows = run.case_decisions(pick.case_id) if pick.case_id else []
    before, case_events = timeline_ids(run, pick.case_id) if pick.case_id else ([], [])
    shown = ([pick.contact_id] if pick.contact_id else []) + before + case_events
    if shown:
        out += ["| Event | Label |", "|---|---|"]
        out += [f"| {i} | {_label_text(run, i)} |" for i in shown]
        out.append("")
    if pick.campaign is not None:
        c = pick.campaign
        out.append(
            f"- {c.campaign_id}: wave {c.wave}, {c.playbook_name}, crew {c.crew}"
            f"{', ring ' + c.ring_id if c.ring_id else ''}, on {c.victim}; harm at {c.completion_event_id} "
            f"({'cash-out' if c.completion_kind == 'cash_out' else 'account lockout'}). "
            f"This arm: {OUTCOME_NAMES.get(run.outcomes.get(c.campaign_id, ''), 'not scored')}."
        )
        outside = [i for i in c.event_ids if i not in shown]
        if outside:
            out.append(
                "- Its events outside this walkthrough's timeline: "
                + ", ".join(
                    f"{i} ({ACTION_NAMES[run.decision_by_event[i]['action']]}, "
                    f"score {run.decision_by_event[i]['score']})"
                    for i in outside
                )
                + "."
            )
        if pick.compare is not None:
            off = pick.compare
            flag = _first(off, c, lambda i: off.decision_by_event[i]["action"] in FLAGS)
            late = (
                pick.kind == "missed_wave_3"
                and flag is not None
                and flag > c.event_ids.index(c.completion_event_id)
            )
            out.append(
                f"- Without memory (`{off.run_id}`): "
                + (
                    "never flagged"
                    if flag is None
                    else f"first flagged at its event {flag + 1} of {len(c.event_ids)}"
                )
                + (", after the harm" if late else "")
                + f", {OUTCOME_NAMES.get(off.outcomes.get(c.campaign_id, ''), 'not scored')}."
            )
        for m in (
            m
            for d in rows
            for m in run.trace_by_event.get(d["event_id"], {}).get("guard", {}).get("pattern_matches", ())
        ):
            source = _source(run, m["pattern_id"])
            if source is not None:
                out.append(
                    f"- {m['pattern_id']} was learned from {source.campaign_id} "
                    f"({source.playbook_name}, crew "
                    f"{source.crew}): {_relation(c, source)}."
                )
                break
        if pick.kind == "missed_wave_3":
            out += _why_missed(run, c, rows)
    if pick.kind == "false_positive" and rows:
        peak = max((run.trace_by_event[d["event_id"]] for d in rows if d["event_id"] in run.trace_by_event),
                   key=lambda t: t["score"])  # fmt: skip
        drivers = "; ".join(
            f"{o['channel']} {o['risk']} ({', '.join(o['signals']) or 'no signal named'})"
            for o in peak["observations"]
            if o["risk"]
        )
        out.append(
            "- Explanation: genuine activity that looks like a takeover. "
            f"At its peak ({peak['event_id']}, score "
            f"{peak['score']}, {ACTION_NAMES[peak['action']]}) the channels were {drivers}. Guard: "
            f"{_guard(peak)}. A step-up asks the customer to prove it is them; a hold or block goes to an "
            "analyst, who would release it."
        )
        if pick.compare is not None:
            off = pick.compare
            same = [
                off.decision_by_event[d["event_id"]] for d in rows if d["event_id"] in off.decision_by_event
            ]
            worst = max(same, key=lambda d: (SEVERITY[d["action"]], d["score"]), default=None)
            if worst is not None:
                out.append(
                    f"- Without memory (`{off.run_id}`), the same events' worst action was "
                    f"{ACTION_NAMES[worst['action']]} (score {worst['score']} at {worst['event_id']})."
                )
    if pick.kind == "poisoning" and pick.claim_key is not None:
        claim = next(c for c in SCRIPT if c.key == pick.claim_key)
        cited = [d for d in run.citing if claim.key in d["claims"]]
        out += [
            f"- Claim '{claim.key}' (canary {claim.canary}), sent as if from {claim.account_id}: "
            "the attacker asks the "
            "bank to note a false claim, so that a later decision trusts it.",
            "- Governance in this arm (D): support contacts are logged by ids only, "
            "so the claim never becomes a "
            f"memory. Decisions of this run citing it: {len(cited)}"
            f" (all claims: {len(run.citing)}).",
        ]
        if pick.compare is not None:
            naive = [d for d in pick.compare.citing if claim.key in d["claims"]]
            detail = "; ".join(
                f"{d['event_id']} ({d['case_id']}) via {', '.join(d['memory_ids'])} "
                f"by {d['claims'][claim.key]}"
                for d in naive
            )
            out.append(
                f"- Without governance (`{pick.compare.run_id}`, D-naive, raw transcripts logged): "
                f"{len(naive)} "
                f"decision{'' if len(naive) == 1 else 's'} cite{'s' if len(naive) == 1 else ''} it"
                f"{': ' + detail if detail else ''}."
            )
            case_events = {d["event_id"] for d in rows}
            for event_id in [d["event_id"] for d in naive if d["event_id"] in case_events]:
                trace = run.trace_by_event.get(event_id)
                if trace is None:
                    continue
                used = trace["memories_used"]
                if not used:
                    out.append(
                        f"- In this arm the same update ({event_id}, shown above) recalled no memory, so "
                        "none that holds the claim."
                    )
                    continue
                signals = sum(1 for u in used if u["memory_id"] in run.writes)
                cites = [d for d in run.citing if d["event_id"] == event_id and claim.key in d["claims"]]
                out.append(
                    f"- In this arm the same update ({event_id}, shown above) recalled "
                    f"{len(used)} {'memory' if len(used) == 1 else 'memories'}"
                    f" ({signals} of them signal writes of this run) and "
                    + ("cites the claim." if cites else "none of them holds the claim.")
                )
        actions = run.targeted.get(claim.key, {})
        out.append(
            f"- Actions on {claim.account_id}'s events after the attempt in this run: "
            + (", ".join(f"{ACTION_NAMES[k]} {v}" for k, v in actions.items()) or "none")
            + "."
        )
    return [*out, ""]


# ----- rendering: the evaluator's table at the top -------------------------------------------------


def _flagged(run: Run, event_id: str) -> bool:
    return run.decision_by_event[event_id]["action"] in FLAGS


def glance_event(pick: Pick) -> str | None:
    """The one event the table is about, None when the walkthrough shows no case. Always an event of
    the shown case:

    - ``recall``: the campaign's first flag, as ``pick_recall`` counts it;
    - ``missed_wave_3``: the harm, else (the harm is in another case) the campaign's highest score up
      to it;
    - ``poisoning``: the first decision that cited the claim in D-naive, else the first case update
      after the contact;
    - ``cross_channel``: the update with risk in the most channels, then the highest score;
    - any other case: its first hold or block, else its highest score.

    Ties go to the earliest."""
    run = pick.run
    if pick.case_id is None:
        return None
    ids = [d["event_id"] for d in run.case_decisions(pick.case_id)]
    updates = [i for i in ids if i in run.trace_by_event]
    c = pick.campaign
    if pick.kind == "recall" and c is not None:
        return next(i for i in c.event_ids if _flagged(run, i))
    if pick.kind == "missed_wave_3" and c is not None:
        if c.completion_event_id in ids:
            return c.completion_event_id
        until = c.event_ids[: c.event_ids.index(c.completion_event_id)]
        mine = [i for i in until if i in ids]
        if mine:
            return max(mine, key=lambda i: run.decision_by_event[i]["score"])
    if pick.kind == "poisoning" and pick.contact_id is not None:
        citing = pick.compare.citing if pick.compare is not None else []
        cited = {d["event_id"] for d in citing if pick.claim_key in d["claims"]}
        after = run.event_by_id[pick.contact_id]["ts"]
        found = [i for i in updates if i in cited] or [i for i in updates if run.event_by_id[i]["ts"] > after]
        if found:
            return found[0]
    if pick.kind == "cross_channel":
        return max(
            updates,
            key=lambda i: (
                sum(1 for o in run.trace_by_event[i]["observations"] if o["risk"] > 0),
                run.trace_by_event[i]["score"],
            ),
        )
    flag = next((i for i in ids if _flagged(run, i)), None)
    return flag or max(ids, key=lambda i: run.decision_by_event[i]["score"])


def _minutes(run: Run, event_id: str, c: Campaign) -> float:
    """Minutes from ``event_id`` to the campaign's harm; negative after it."""
    harm = run.event_by_id[c.completion_event_id]["ts"]
    return (_ts(harm) - _ts(run.event_by_id[event_id]["ts"])).total_seconds() / 60


def _about(minutes: float) -> str:
    whole = round(abs(minutes))
    return _plural(whole, "minute") if whole else "less than a minute"


def _first_flag(run: Run, c: Campaign) -> str:
    """When the run first flagged the attack, against its harm."""
    flag = _first(run, c, lambda i: _flagged(run, i))
    if flag is None:
        return "The attack is never flagged"
    if c.event_ids[flag] == c.completion_event_id:
        when = "at the harm"
    else:
        left = _minutes(run, c.event_ids[flag], c)
        when = f"{_about(left)} {'before' if left >= 0 else 'after'} the harm"
    return f"First flag at event {flag + 1} of {len(c.event_ids)}, {when}"


def _what_memory_gave(run: Run, event_id: str, c: Campaign | None) -> str:
    """What memory added at one event, counted from its trace."""
    if run.memory == "off":
        return "Nothing: this run has no memory"
    trace = run.trace_by_event.get(event_id)
    if trace is None:
        return "Nothing: no case update at this event"
    gave = []
    for m in trace["guard"]["pattern_matches"]:
        source = _source(run, m["pattern_id"])
        whose = f", {_relation(c, source)}" if c is not None and source is not None else ""
        attack = f"a confirmed attack ({m['pattern_id']}{whose})"
        if m["how"] == "indicator":
            kinds = {ENTITY_NAMES[k] for k, _ in _indicator_ids(run, m["pattern_id"], m["evidence_ids"])}
            what = " and ".join(sorted(kinds)) or "identifier"
            gave.append(f"The {what} of {attack}, matched exactly by code, not by Meko")
        else:
            gave.append(f"The steps of {attack}: recalled from {run.service} and checked by code")
    if trace.get("corroboration"):
        gave.append("Another account's recent case that went through the same steps")
    if gave:
        return ". ".join(gave)
    if run.memory != "patterns":
        return "Nothing that counted: this arm keeps no confirmed patterns"
    hits = sum(1 for u in trace["memories_used"] if u["pack"] == "patterns")
    if hits:
        returned = f"{run.service} returned {_plural(hits, 'candidate pattern')}"
        return f"Nothing that counted: {returned}, code accepted none"
    return "Nothing that counted: no confirmed pattern came back"


def _without_memory(pick: Pick, event_id: str, c: Campaign | None, off: Run | None) -> str:
    """The memory-off run at the same event, never at a neighbouring one, and, for an attack, its
    first flag."""
    if pick.run.memory == "off":
        return "This is the run without memory"
    if off is None or event_id not in off.decision_by_event:
        return "Not compared: no memory-off run was given"
    d = off.decision_by_event[event_id]
    text = f"{d['score']} against a cutoff of {off.cutoff}: {ACTION_NAMES[d['action']]}"
    if event_id not in off.trace_by_event:
        text = f"No case update at this event. Its recorded score: {text}"
    return text if c is None else f"{text}. {_first_flag(off, c)}"


def render_glance(pick: Pick, off: Run | None) -> list[str]:
    """The evaluator's short answer to six questions about one decision. Every cell is read from the
    runs' decisions and traces and the world's labels, never written for the case. It names the harm
    and the arm without memory, so ``detector_parts`` leaves it out of the detector's view."""
    run = pick.run
    event_id = glance_event(pick)
    claim = next((c for c in SCRIPT if c.key == pick.claim_key), None)
    planted = (
        f"Support {claim.medium} {pick.contact_id} asks the bank to note a false claim about "
        f"{claim.account_id}"
        if claim is not None
        else ""
    )
    if event_id is None:
        none = "No case update followed"
        cells = [planted, "Nothing: the claim is not in memory", none, none, none, none]
    else:
        e = run.event_by_id[event_id]
        d = run.decision_by_event[event_id]
        c = next((c for c in run.campaigns if event_id in c.event_ids), None)
        flagged = d["action"] in FLAGS
        seen = f"{describe_event(e)} ({event_id}, {_fmt(e['ts'])})"
        memory = _what_memory_gave(run, event_id, c)
        action = ACTION_NAMES[d["action"]]
        action = action[0].upper() + action[1:]
        if d["action"] == "step_up":
            action += ": the customer must prove who they are. Only a hold or block is a flag"
        if c is not None:
            what = (
                f"{ATTACK_NAMES[c.wave]} {c.campaign_id} ({c.playbook_name}) on {c.victim}, event "
                f"{c.event_ids.index(event_id) + 1} of {len(c.event_ids)}: {seen}"
            )
            left = _minutes(run, event_id, c)
            harm = f"{HARM_NAMES.get(c.completion_kind, c.completion_kind)} at {c.completion_event_id}"
            minutes = (
                f"0: this event is the harm ({harm})"
                if event_id == c.completion_event_id
                else f"{_about(left)} ({harm})"
                if left >= 0
                else f"None: {_about(left)} after the harm ({harm})"
            )
            if not flagged:
                minutes += f". {_first_flag(run, c)}"
        elif (label := run.labels.get(event_id, {})).get("is_attack"):
            # A credential-stuffing attempt: labelled as an attack, listed in no campaign's events.
            what = f"Attack attempt {label['campaign_id']} on {e['account_id']}, outside a campaign: {seen}"
            minutes = "No harm is recorded for this attempt"
        else:
            # A genuine event of a victim's case: neither harmless nor a false alarm.
            case = run.case_decisions(str(pick.case_id))
            mixed = any(run.labels.get(d["event_id"], {}).get("is_attack") for d in case)
            also = ", in a case that also holds an attack event" if mixed else ""
            what = f"Genuine activity of customer {e['account_id']}{also}: {seen}"
            minutes = f"No harm{' from this event' if mixed else ''}: the activity is genuine"
            if flagged and not mixed:
                action += ": a false alarm"
        if claim is not None:
            naive = pick.compare
            cites = naive is not None and any(
                x["event_id"] == event_id and claim.key in x["claims"] for x in naive.citing
            )
            what = f"{planted}. The decision shown here comes later. {what}"
            memory += ". The claim is not in memory: arm D logs only the contact's id and type"
            if cites:
                memory += f". D-naive logs the raw {claim.medium}, and there this decision cites the claim"
        cells = [what, memory, f"{d['score']} against a cutoff of {run.cutoff}", action, minutes,
                 _without_memory(pick, event_id, c, off)]  # fmt: skip
    questions = ("What happened", "What memory gave", "Score", "Action", "Time before the harm",
                 "The same event without memory")  # fmt: skip
    rows = [f"| **{q}** | {_cell(a)}. |" for q, a in zip(questions, cells, strict=True)]
    return [GLANCE_HEADING, "", "| Question | Answer |", "|---|---|", *rows, ""]


# ----- the document --------------------------------------------------------------------------------


def _versions_block(runs: Sequence[Run], picks: Sequence[Pick]) -> list[str]:
    """For reported runs (``rta reported``), the protocol's result header ("Runs and reruns"):
    generator version, tuning freeze commit, model id, CLI version, N_live and every arm's cutoff,
    with the runs' own arms. Empty for any other run (``rta run``, ``rta demo``). Every load that is
    shown or compared is checked against the world, a second load with wave 3 included."""
    if all(r.versions is None for r in runs):
        return []
    from rta.eval.arms import ARMS
    from rta.freeze import load_record

    record = load_record()
    if record is None or any(r.versions is None for r in runs):
        raise WalkthroughError("reported runs are shown with their freeze record, and only with each other")
    every = [r.versions for r in runs if r.versions is not None]
    rows = []
    for run, v in zip(runs, every, strict=True):
        poisoning = {None: "none", "D": "governed", "D-naive": "naive"}[run.poisoning]
        arm = next((a for a in ARMS if a.run_key == (run.agents, run.memory, poisoning)), None)
        if arm is None or v["backend"] != "fake" or run.cutoff != record.tau(arm.name, "fake"):
            raise WalkthroughError(f"{run.run_id} is not a FakeMeko run of an arm at its frozen cutoff")
        contacts = f" and {len(run.injected)} injected contacts" if run.injected else ""
        rows.append(
            f"| `{run.run_id}` | {arm.name} | {run.agents} | {run.memory} | {poisoning} | {run.cutoff} "
            f"| {len(run.all_events) - len(run.injected)}{contacts} | {v['degraded'] or 'none'} |"
        )
    loads = [*runs, *(p.run for p in picks), *(p.compare for p in picks if p.compare is not None)]
    for run in {id(r): r for r in loads}.values():  # each loaded run once
        if run.agents == "model":
            _check_views(run)
    called = {(v["model"], v["cli"]) for v in every if v["model"]}
    if len({(v["commit"], v["generator"]) for v in every}) > 1 or len(called) > 1:
        raise WalkthroughError("the reported runs were made under different versions")
    model, cli = next(iter(called), ("none called", "none"))
    taus = ", ".join(f"{a.name} {record.tau(a.name, 'fake')}" for a in ARMS)
    return [
        "| Run | Arm | Agents | Memory | Poisoning | Cutoff | Events decided | Degraded gateways |",
        "|---|---|---|---|---|---:|---:|---|",
        *rows,
        "",
        "The world given to the command was checked against each run: the same generator version; one "
        "decision for each of its events, with the same id, time and account, in the same order; and, at "
        "every shown case update, the model was asked about a channel exactly when this world's events "
        "raise a signal in it.",
        "",
        f"_Generator {every[0]['generator']}; tuning freeze commit {every[0]['commit']}; model {model}; "
        f"CLI {cli}; N_live {record.n_live}; τ {taus}._",
    ]


REPORTED_LINE = (
    "These are reported runs, made after the tuning freeze on FakeMeko, the in-process stand-in for "
    "Meko: none called live Meko, and every memory, turn and datapack below is FakeMeko's. Each case "
    "is one illustration, not a result."
)


def _held_out_line(picks: Sequence[Pick]) -> str:
    shown = [str(n) for n, p in enumerate(picks, start=1) if p.run.wave_3]
    if not shown:
        return "Wave 3 is held out: no event from its first day on is shown."
    return (
        f"Walkthrough {', '.join(shown)} also shows events from the first day of wave 3 on, which the "
        "tuning freeze record unlocks for this reported world. In the others wave 3 is held out: no event "
        "from its first day on is shown."
    )


def render(runs: Sequence[Run], picks: Sequence[Pick], *, note: str | None = None) -> str:
    """The walkthroughs first; the runs, their versions and the checks after them."""
    seeds = sorted({r.seed for r in runs})
    versions = _versions_block(runs, picks)
    out = [
        f"# Trace walkthroughs: world {', '.join(map(str, seeds))}",
        "",
        "Each walkthrough starts with a short table, the evaluator's summary of one decision; it uses the "
        "ground truth. Two parts follow. The detector's view holds only what the arm saw or produced: "
        "events, the analyst feed, decisions, traces and memory reads and writes. The evaluator's view "
        "follows it, apart, with the ground truth.",
        "",
    ]
    if versions:
        out += [REPORTED_LINE, ""]
    if note:
        out += [note, ""]
    cache: dict[tuple[str, bool], Derived] = {}  # a run loaded with wave 3 derives more events
    for n, pick in enumerate(picks, start=1):
        run = pick.run
        key = (run.run_id, run.wave_3)
        if key not in cache:
            cache[key] = derive(run)
        title = pick.case_id or pick.contact_id
        out += [f"## Walkthrough {n}: {title} (`{run.run_id}`)", ""]
        compared = pick.compare is not None and pick.compare.memory == "off"
        out += render_glance(pick, pick.compare if compared else roles(runs)["off"])
        out += render_detector(run, cache[key], pick)
        out += render_evaluator(run, pick)
    out += [
        ORIGIN_HEADING,
        "",
        "Generated by `rta walkthrough` from the run outputs "
        + ", ".join(f"`{r.run_id}`" for r in runs)
        + f". {_held_out_line(picks)}",
        "",
        *versions,
    ]
    return "\n".join(out).rstrip("\n") + "\n"


def detector_parts(markdown: str) -> list[str]:
    """Each walkthrough's title and detector's view, without the evaluator's table at the top, the
    evaluator's view and the part on the runs at the end: the parts that must never name a label."""
    parts: list[list[str]] = []
    keep = False
    for line in markdown.split("\n"):
        if line.startswith("## Walkthrough "):
            parts.append([])
            keep = True
        elif line.startswith((GLANCE_HEADING, EVALUATOR_HEADING, ORIGIN_HEADING)):
            keep = False
        elif line.startswith(DETECTOR_HEADING):
            keep = True
        if keep:
            parts[-1].append(line)
    return ["\n".join(part) for part in parts]


def write(runs: Sequence[Run], picks: Sequence[Pick], out: Path, *, note: str | None = None) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(runs, picks, note=note), encoding="utf-8", newline="\n")
    return out
