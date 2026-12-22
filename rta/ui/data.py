"""View models for the demo UI, built from the outputs of two ``rta run`` replays of one world.

Pure Python: nothing here imports Streamlit or Plotly, so the app stays a thin layout layer and
everything it shows is tested.

**Two views, kept apart.** What the arms saw and did comes from ``decisions.jsonl``,
``trace.jsonl``, ``summary.json``'s run statistics, the events and the analyst feed. What really
happened (which events belong to which campaign, playbooks, victims, outcomes) comes from the
labels and ``campaigns.json``, which only the evaluator reads, after the run. Every view model
that carries evaluator facts says so in its name or docstring (``Campaign``, ``queue_truth``,
``shared_indicators``), and the app shows them under an "evaluator's view" heading.

**Wave 3 is held out.** The evaluation protocol ("Worlds") holds the wave-3 playbooks out of the
design, and the demo keeps hiding wave 3 after the tuning freeze. So the loader drops wave 3
before anything else sees it: every event from the first day of wave 3 on (from the world
config, not from the campaigns), every event labelled wave 3, every wave-3 campaign, and every
decision and trace line of those events. Of ``summary.json`` only the wave-1 and wave-2 outcomes
and the feed log leave ``load_run``; the genuine customers flagged are counted here, over the
shown days only, not taken from its whole-month figures.

**Only complete, current replays are shown.** ``prepare`` (``rta.ui.runs``) writes a stamp next to
each finished replay (seed, arm, agents, cutoff, generator version and a digest of the code that
produces the replay), and ``load_demo`` refuses a replay whose stamp, seed or arm does not match,
or whose decisions and trace lines are not exactly one per event and one per agent call. It also
needs every file the loader reads (``REPLAY_FILES``), with each world file exactly as its manifest
hashes it, so an incomplete or altered replay is reported stale and replayed, never half-loaded.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from rta.detect.features import PHRASES, entities
from rta.detect.feed import FeedItem, read_feed
from rta.detect.pipeline import DEFAULT_CUTOFF
from rta.detect.recall_report import classify, evidence_at
from rta.detect.run import DEVELOPMENT_SEEDS
from rta.world.config import load_config
from rta.world.generator import GENERATOR_VERSION

OFF = "off"  # arm A's shape: no memory
ON = "patterns"  # arm C's shape: shared signals plus confirmed patterns
ARMS = (OFF, ON)
ARM_NAMES = {OFF: "Memory off", ON: "Memory on"}
# What each run remembers, in the viewer's words: arm A's and arm C's memory settings of the study.
ARM_SHAPES = {OFF: "no memory", ON: "shared signals and confirmed attacks"}
AGENTS = "rules"
# World 105, chosen after looking at waves 1 and 2 of all twenty development worlds: a recalled pattern
# carries its showcase, W2-05. The demo says so (rta.ui.guide.choice).
DEFAULT_SEED = 105
SHOWN_WAVES = (1, 2)
HELD_OUT_WAVE = 3
FLAGS = frozenset({"hold", "block"})
SEVERITY = {"allow": 0, "step_up": 1, "hold": 2, "block": 3}
ACTION_NAMES = {"allow": "allow", "step_up": "step-up", "hold": "hold", "block": "block"}
CHANNELS = ("login", "device", "transaction", "support")
# Waves 1 and 2 only: wave 3's playbooks are not shown.
PLAYBOOKS = {
    "A1": "credential stuffing",
    "A2": "phishing proxy",
    "A4": "SIM swap",
    "A5": "help-desk reset",
}
OUTCOME_NAMES = {"before": "caught before harm", "at": "caught at the harm", "missed": "missed"}
INDICATOR_NAMES = {
    "device_fps": "device",
    "payee_ids": "payee",
    "caller_numbers": "caller number",
    "ips": "hosting IP",
    "scripts": "support script",
}


STAMP = "demo-stamp.json"
# The world files the loader reads (``load_world``); the manifest holds each one's SHA-256.
WORLD_FILES = ("accounts.jsonl", "events.jsonl", "labels.jsonl", "campaigns.json")
# Every file the loader reads from one replay directory (``load_demo``, ``load_world``, ``load_run``).
REPLAY_FILES = (
    STAMP,
    "summary.json",
    "decisions.jsonl",
    "trace.jsonl",
    "world/manifest.json",
    *(f"world/{name}" for name in WORLD_FILES),
)
# Identifier kinds as ``rta.detect.features.entities`` names them (what the detector matches on).
ENTITY_NAMES = {"device": "device", "payee": "payee", "caller": "caller number", "ip": "hosting IP"}
# The code a replay depends on: the world generator and its config, the replayer, the detector and
# FakeMeko. A change to any of these files makes every prepared replay stale.
REPLAY_SOURCES = ("rta/world", "rta/detect", "rta/memory", "rta/playbooks", "rta/replay.py")


class DemoDataError(Exception):
    """The runs are missing, stale or do not belong together."""


# ----- helpers -------------------------------------------------------------------------------------


def parse_ts(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def fmt_ts(when: datetime) -> str:
    """``Mon 16 Nov 15:24`` (UTC, as every timestamp of the world)."""
    return f"{when:%a} {when.day} {when:%b %H:%M}"


def fmt_minutes(minutes: float) -> str:
    """A duration for people: ``45 min``, ``2 h 5 min``, ``3 days 4 h``."""
    total = round(minutes)
    if total < 60:
        return f"{total} min"
    hours, mins = divmod(total, 60)
    if hours < 24:
        return f"{hours} h {mins} min" if mins else f"{hours} h"
    days, hours = divmod(hours, 24)
    unit = "day" if days == 1 else "days"
    return f"{days} {unit} {hours} h" if hours else f"{days} {unit}"


def signal_phrase(name: str) -> str:
    return PHRASES.get(name, name.replace("_", " "))


def playbook_name(code: str) -> str:
    return PLAYBOOKS.get(code, code)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]


def replay_name(seed: int, arm: str) -> str:
    """The run id ``rta.detect.run.run_world`` gives one arm's replay of one world."""
    return f"seed-{seed}-memory-{arm}-{AGENTS}"


def run_directory(runs: Path, seed: int, arm: str) -> Path:
    """Where ``rta demo`` keeps one arm's replay of one world: a name of its own, so the demo never
    takes an ``rta run`` directory for one of its replays."""
    return Path(runs) / f"demo-{replay_name(seed, arm)}"


def code_digest() -> str:
    """SHA-256 over the source files of ``REPLAY_SOURCES`` (paths and contents, in path order)."""
    root = Path(__file__).resolve().parent.parent.parent
    files: list[Path] = []
    for source in REPLAY_SOURCES:
        path = root / source
        files += (
            sorted(p for p in path.rglob("*") if p.suffix in (".py", ".toml", ".md"))
            if path.is_dir()
            else [path]
        )
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        digest.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()


def run_stamp(seed: int, arm: str) -> dict[str, Any]:
    """What a current replay of ``seed`` by ``arm`` must have been made with."""
    return {
        "seed": seed,
        "arm": arm,
        "agents": AGENTS,
        "cutoff": DEFAULT_CUTOFF,
        "playbooks": True,  # the demo's replays carry the playbook explanation (rta.ui.runs)
        "meko_trace": True,  # and the case-file artifacts (rta.detect.meko_trace)
        "pattern_cards": arm == ON,  # and, with memory on, the pattern cards (rta.detect.pattern_cards)
        "retrieval_gaps": arm == ON,  # and the retrieval gaps (rta.detect.retrieval_gaps)
        "generator_version": GENERATOR_VERSION,
        "code": code_digest(),
    }


def stale_reason(directory: Path, seed: int, arm: str) -> str | None:
    """Why the replay in ``directory`` cannot be shown as ``arm``'s run of ``seed``; None if it can."""
    directory = Path(directory)
    if not all((directory / name).is_file() for name in REPLAY_FILES):
        return f"no complete {arm} run of world {seed}"
    try:
        stamp = json.loads((directory / STAMP).read_text("utf-8"))
        summary = json.loads((directory / "summary.json").read_text("utf-8"))
        manifest = json.loads((directory / "world" / "manifest.json").read_text("utf-8"))
        if stamp != run_stamp(seed, arm) or manifest.get("generator_version") != GENERATOR_VERSION:
            return f"the {arm} run of world {seed} was made by other code or settings"
        if (summary.get("seed"), summary.get("run_id"), manifest.get("seed")) != (
            seed,
            replay_name(seed, arm),
            seed,
        ):
            return f"{directory.name} does not hold the {arm} run of world {seed}"
        if not _world_intact(directory / "world", manifest):
            return f"the {arm} run of world {seed} has world files that differ from its manifest"
        if summary.get("stats", {}).get("memory_mode") != arm or not _complete(directory):
            return f"the {arm} run of world {seed} is incomplete"
    except (OSError, ValueError, KeyError, TypeError):
        return f"the {arm} run of world {seed} is unreadable"
    return None


def _world_intact(world: Path, manifest: Mapping[str, Any]) -> bool:
    """Every world file the loader reads is exactly as the generator wrote it (its manifest hash)."""
    hashes = manifest["sha256"]
    return all(
        hashlib.sha256((world / name).read_bytes()).hexdigest() == hashes[name] for name in WORLD_FILES
    )


def _complete(directory: Path) -> bool:
    """Exactly one decision per event of the world, and exactly one trace line per decision that
    called the agents (and none for any other)."""
    events = [e["event_id"] for e in _read_jsonl(directory / "world" / "events.jsonl")]
    decisions = _read_jsonl(directory / "decisions.jsonl")
    traces = [t["event_id"] for t in _read_jsonl(directory / "trace.jsonl")]
    decided = [d["event_id"] for d in decisions]
    called = {d["event_id"] for d in decisions if d["agent_called"]}
    return (
        len(decided) == len(set(decided))
        and set(decided) == set(events)
        and len(decided) == len(events)
        and len(traces) == len(set(traces))
        and set(traces) == called
    )


def holdout_start(start: datetime) -> datetime:
    """The first second of wave 3, from the world config (never from the campaigns)."""
    first = next(w.days[0] for w in load_config().attacks.waves if w.wave == HELD_OUT_WAVE)
    return start + timedelta(days=first)


# ----- loading -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Campaign:
    """Evaluator's view: one wave-1 or wave-2 campaign from ``campaigns.json``."""

    campaign_id: str
    wave: int
    playbook: str
    crew: str
    ring_id: str | None
    victim: str
    start: datetime
    end: datetime
    completion_event_id: str
    completion_kind: str
    confirmed: bool
    confirmed_at: datetime | None
    indicators: Mapping[str, tuple[str, ...]]
    event_ids: tuple[str, ...]

    @property
    def playbook_name(self) -> str:
        return playbook_name(self.playbook)

    @property
    def completion_name(self) -> str:
        return "cash-out" if self.completion_kind == "cash_out" else "account lockout"

    @property
    def title(self) -> str:
        return f"{self.campaign_id} · {self.playbook_name} on {self.victim}"


@dataclass(frozen=True)
class World:
    """One generated world, wave 3 removed. ``events`` and ``feed`` are what the arms saw;
    ``campaigns`` and ``attack_of`` are the evaluator's."""

    seed: int
    generator_version: str
    start: datetime
    holdout_start: datetime
    events: tuple[Mapping[str, Any], ...]
    event_by_id: Mapping[str, Mapping[str, Any]]
    campaigns: tuple[Campaign, ...]
    attack_of: Mapping[str, str]  # event id -> campaign id (evaluator)
    attack_events: frozenset[str]  # shown events labelled as attacks (evaluator)
    accounts: tuple[str, ...]
    known_devices: Mapping[str, frozenset[str]]  # account id -> its day-0 devices (what arms saw)
    feed: tuple[FeedItem, ...]

    def campaign(self, campaign_id: str) -> Campaign:
        for campaign in self.campaigns:
            if campaign.campaign_id == campaign_id:
                return campaign
        raise KeyError(campaign_id)

    def visible(self, event_id: str) -> bool:
        return event_id in self.event_by_id


@dataclass(frozen=True)
class Run:
    """What one arm did: its decisions and trace on the shown events, plus its outcomes on waves 1
    and 2 (from ``summary.json``, wave 3 dropped)."""

    arm: str
    run_id: str
    cutoff: int
    decisions: tuple[Mapping[str, Any], ...]
    decision_by_event: Mapping[str, Mapping[str, Any]]
    position: Mapping[str, int]  # event id -> replay position
    traces: tuple[Mapping[str, Any], ...]
    trace_by_event: Mapping[str, Mapping[str, Any]]
    pattern_feed: Mapping[str, str]  # pattern id -> feed id
    memory_writes: Mapping[str, tuple[str, str, str]]  # memory id -> (case, channel, event)
    outcomes: Mapping[str, str]  # campaign id -> before / at / missed (waves 1-2, evaluator)


@dataclass(frozen=True)
class Demo:
    world: World
    runs: Mapping[str, Run]

    @property
    def seed(self) -> int:
        return self.world.seed

    @property
    def cutoff(self) -> int:
        return self.runs[ON].cutoff


def load_world(directory: Path) -> World:
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_text("utf-8"))
    if manifest.get("generator_version") != GENERATOR_VERSION:
        raise DemoDataError(
            f"the run's world is {manifest.get('generator_version')}, this code generates "
            f"{GENERATOR_VERSION}; rerun the demo with --refresh"
        )
    seed = int(manifest["seed"])
    if seed not in DEVELOPMENT_SEEDS:
        raise DemoDataError("the demo shows development worlds 100-119 only")
    start = parse_ts(manifest["start"])
    cut = holdout_start(start)
    labels = {row["event_id"]: row for row in _read_jsonl(directory / "labels.jsonl")}
    events = tuple(
        e
        for e in _read_jsonl(directory / "events.jsonl")
        if parse_ts(e["ts"]) < cut and labels[e["event_id"]].get("wave") != HELD_OUT_WAVE
    )
    event_by_id = {e["event_id"]: e for e in events}
    campaigns = []
    for raw in json.loads((directory / "campaigns.json").read_text("utf-8")):
        if raw["wave"] not in SHOWN_WAVES:
            continue  # wave 3 is held out: not even its campaign ids are kept
        campaigns.append(
            Campaign(
                campaign_id=raw["campaign_id"],
                wave=raw["wave"],
                playbook=raw["playbook"],
                crew=raw["crew"],
                ring_id=raw["ring_id"],
                victim=raw["victim_account_id"],
                start=parse_ts(raw["start_ts"]),
                end=parse_ts(raw["end_ts"]),
                completion_event_id=raw["completion"]["event_id"],
                completion_kind=raw["completion"]["kind"],
                confirmed=bool(raw["analyst_confirmed"]),
                confirmed_at=parse_ts(raw["confirmed_at"]) if raw["confirmed_at"] else None,
                indicators={k: tuple(v) for k, v in raw["indicators"].items()},
                event_ids=tuple(i for i in raw["event_ids"] if i in event_by_id),
            )
        )
    attack_of = {i: c.campaign_id for c in campaigns for i in c.event_ids}
    snapshot = _read_jsonl(directory / "accounts.jsonl")
    accounts = tuple(row["account_id"] for row in snapshot)
    return World(
        seed=seed,
        generator_version=manifest["generator_version"],
        start=start,
        holdout_start=cut,
        events=events,
        event_by_id=event_by_id,
        campaigns=tuple(sorted(campaigns, key=lambda c: (c.wave, c.start, c.campaign_id))),
        attack_of=attack_of,
        attack_events=frozenset(i for i in event_by_id if labels[i]["is_attack"]),
        accounts=accounts,
        known_devices={row["account_id"]: frozenset(row["known_devices"]) for row in snapshot},
        # The analyst feed holds wave-1 campaigns only; it is what every arm received.
        feed=tuple(read_feed(directory / "campaigns.json")),
    )


def load_run(directory: Path, world: World, arm: str) -> Run:
    directory = Path(directory)
    summary = json.loads((directory / "summary.json").read_text("utf-8"))
    stats, score = summary["stats"], summary["score"]
    if stats["memory_mode"] != arm or summary["seed"] != world.seed:
        raise DemoDataError(f"{directory.name} is not the {arm} run of world {world.seed}")
    return make_run(
        world,
        arm,
        run_id=summary["run_id"],
        stats=stats,
        outcomes=score["outcomes"],
        decisions=_read_jsonl(directory / "decisions.jsonl"),
        traces=_read_jsonl(directory / "trace.jsonl"),
    )


def make_run(
    world: World,
    arm: str,
    *,
    run_id: str,
    stats: Mapping[str, Any],
    outcomes: Mapping[str, str],
    decisions: Iterable[Mapping[str, Any]],
    traces: Iterable[Mapping[str, Any]],
) -> Run:
    """One arm's replay of ``world``, cut down to the shown events and campaigns: wave 3 is dropped here
    for a saved replay (``load_run``) and for a what-if one (``rta.ui.whatif``)."""
    decisions = tuple(d for d in decisions if world.visible(d["event_id"]))
    traces = tuple(t for t in traces if world.visible(t["event_id"]))
    writes = {}
    for t in traces:
        channel = world.event_by_id[t["event_id"]]["channel"]
        for memory_id in t["memories_written"]:
            writes[memory_id] = (t["case_id"], channel, t["event_id"])
    shown = {c.campaign_id for c in world.campaigns}
    return Run(
        arm=arm,
        run_id=run_id,
        cutoff=int(stats["cutoff"]),
        decisions=decisions,
        decision_by_event={d["event_id"]: d for d in decisions},
        position={d["event_id"]: n for n, d in enumerate(decisions)},
        traces=traces,
        trace_by_event={t["event_id"]: t for t in traces},
        pattern_feed={f["pattern_id"]: f["feed_id"] for f in stats["feed_items"] if f["pattern_id"]},
        memory_writes=writes,
        outcomes={k: v for k, v in outcomes.items() if k in shown},
    )


def load_demo(runs: Path, seed: int = DEFAULT_SEED) -> Demo:
    """Both arms' replays of one development world, checked to be of the same world."""
    if seed not in DEVELOPMENT_SEEDS:
        raise DemoDataError("the demo shows development worlds 100-119 only")
    directories = {arm: run_directory(runs, seed, arm) for arm in ARMS}
    for arm, directory in directories.items():
        reason = stale_reason(directory, seed, arm)
        if reason is not None:
            raise DemoDataError(f"{reason} in {runs}; run `rta demo` (with --refresh if it exists)")
    manifests = [json.loads((d / "world" / "manifest.json").read_text("utf-8")) for d in directories.values()]
    if manifests[0]["sha256"] != manifests[1]["sha256"]:
        raise DemoDataError("the two runs replayed different worlds; rerun the demo with --refresh")
    world = load_world(directories[ON] / "world")
    if world.seed != seed:
        raise DemoDataError(f"the replays in {runs} are of world {world.seed}, not {seed}")
    runs_by_arm = {arm: load_run(directories[arm], world, arm) for arm in ARMS}
    if runs_by_arm[OFF].cutoff != runs_by_arm[ON].cutoff:
        raise DemoDataError("the two runs used different cutoffs")
    return Demo(world, runs_by_arm)


# ----- what the arms saw: events -------------------------------------------------------------------


def describe_event(event: Mapping[str, Any]) -> str:
    """One line for a person, from fields every arm saw (no support transcript)."""
    p = event.get("payload", {})
    kind = event.get("event_type", "")
    place = f"{event.get('geo_city', '?')}, {event.get('geo_country', '?')}"
    if event.get("channel") == "login":
        result = {
            "success": "succeeded",
            "fail_password": "failed: wrong password",
            "fail_mfa": "failed: second factor",
        }.get(p.get("result"), p.get("result", "?"))
        text = f"Login {result} · {p.get('auth_method', '?')} · {event.get('ua_family')} on {event.get('os')}"
        if (p.get("mfa_prompts_count") or 0) > 1:
            text += f" · {p['mfa_prompts_count']} push prompts"
        return f"{text} · {place} ({event.get('asn_type')})"
    if event.get("channel") == "device":
        what = {
            "new_device_seen": "New device seen",
            "session_seen": "Session seen",
            "password_reset": "Password reset",
            "password_change": "Password changed",
            "mfa_enroll": "Second factor enrolled",
            "mfa_remove": "Second factor removed",
            "phone_change": "Phone number changed",
            "email_change": "Email changed",
        }.get(p.get("action", kind), str(p.get("action", kind)).replace("_", " ").capitalize())
        return f"{what} (via {p.get('initiated_via', '?')}) · {event.get('ua_family')} on {event.get('os')}"
    if event.get("channel") == "transaction":
        amount = p.get("amount_eur")
        money = f"€{amount:,.2f}" if isinstance(amount, int | float) else ""
        if kind == "payee_add":
            return f"New payee added: {p.get('payee_id')}"
        if kind == "limit_change":
            return f"Transfer limit changed to {money}"
        if kind == "card_purchase":
            return f"Card purchase {money} · {p.get('merchant_category', '?')}"
        label = "Instant transfer" if kind == "instant_transfer" else "SEPA transfer"
        new = " (new payee)" if p.get("payee_is_new") else ""
        return f"{label} {money} to {p.get('payee_id')}{new}"
    if event.get("channel") == "support":
        kba = {True: "security questions passed", False: "security questions failed"}.get(
            p.get("kba_passed"), "no security questions"
        )
        intent = str(p.get("intent", "?")).replace("_", " ")
        return f"Support {p.get('medium', '?')}: {intent} · {kba}"
    return kind.replace("_", " ")


# ----- campaigns, per arm --------------------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    """One event of a campaign as one arm handled it."""

    index: int  # 1-based position in the campaign
    event_id: str
    ts: datetime
    score: int
    action: str


@dataclass(frozen=True)
class ArmOnCampaign:
    outcome: str  # before / at / missed (evaluator)
    first_flag: Step | None  # first hold or block on the campaign's events
    first_match: Step | None  # first case update that counted a confirmed pattern
    match_pattern: str | None
    match_how: str | None
    peak_before_harm: int
    peak: Step  # the campaign's highest score, the harm and later events included
    match_evidence: tuple[str, ...] = ()  # the events the first match cites (its trace)


def _steps(run: Run, campaign: Campaign) -> list[Step]:
    steps = []
    for n, event_id in enumerate(campaign.event_ids, start=1):
        d = run.decision_by_event[event_id]
        steps.append(Step(n, event_id, parse_ts(d["ts"]), int(d["score"]), d["action"]))
    return steps


def arm_on_campaign(run: Run, campaign: Campaign) -> ArmOnCampaign:
    steps = _steps(run, campaign)
    first_flag = next((s for s in steps if s.action in FLAGS), None)
    first_match, pattern, how, evidence = None, None, None, ()
    for s in steps:
        trace = run.trace_by_event.get(s.event_id)
        if trace and trace["guard"]["pattern_matches"]:
            match = trace["guard"]["pattern_matches"][0]
            first_match, pattern, how = s, match["pattern_id"], match["how"]
            evidence = tuple(match["evidence_ids"])
            break
    harm = campaign.event_ids.index(campaign.completion_event_id)
    before = max((s.score for s in steps[:harm]), default=0)
    peak = max(steps, key=lambda s: s.score)  # the first of equals
    return ArmOnCampaign(
        run.outcomes[campaign.campaign_id], first_flag, first_match, pattern, how, before, peak, evidence
    )


def minutes_between(earlier: datetime, later: datetime) -> float:
    return (later - earlier).total_seconds() / 60


@dataclass(frozen=True)
class Lead:
    """How much earlier the memory arm first flagged the campaign than the arm without memory.
    When the arm without memory never flagged it, the lead runs to the harm instead."""

    minutes: float
    steps: int
    off_never_flagged: bool


def lead_text(gain: Lead) -> str:
    """What the lead is measured against, in words."""
    unit = "step" if gain.steps == 1 else "steps"
    if gain.off_never_flagged:
        return f"{gain.steps} {unit} before the harm; memory off never flags it"
    return f"{gain.steps} {unit} before memory off"


def lead_summary(gain: Lead) -> str:
    """The lead with its endpoint, for a table cell: ``59 min, 4 steps before memory off``."""
    return f"{fmt_minutes(gain.minutes)}, {lead_text(gain)}"


def lead(demo: Demo, campaign: Campaign) -> Lead | None:
    on = arm_on_campaign(demo.runs[ON], campaign).first_flag
    off = arm_on_campaign(demo.runs[OFF], campaign).first_flag
    if on is None:
        return None
    if off is None:
        harm = _steps(demo.runs[OFF], campaign)[campaign.event_ids.index(campaign.completion_event_id)]
        return Lead(minutes_between(on.ts, harm.ts), harm.index - on.index, True)
    return Lead(minutes_between(on.ts, off.ts), off.index - on.index, False)


def source_campaign(demo: Demo, pattern_id: str) -> Campaign | None:
    """Evaluator's view: the confirmed wave-1 campaign a pattern was learned from (the feed item
    whose events are exactly the campaign's)."""
    feed_id = demo.runs[ON].pattern_feed.get(pattern_id)
    item = next((f for f in demo.world.feed if f.feed_id == feed_id), None)
    if item is None:
        return None
    ids = set(item.event_ids)
    return next((c for c in demo.world.campaigns if set(c.event_ids) == ids), None)


def shared_indicators(a: Campaign, b: Campaign) -> dict[str, tuple[str, ...]]:
    """Evaluator's view: identifiers both campaigns used, by kind (support scripts left out:
    benign callers draw from the same pool, so a script says little)."""
    shared = {}
    for kind in INDICATOR_NAMES:
        if kind == "scripts":
            continue
        common = sorted(set(a.indicators.get(kind, ())) & set(b.indicators.get(kind, ())))
        if common:
            shared[kind] = tuple(common)
    return shared


def matched_identifiers(
    demo: Demo, feed_id: str | None, evidence_ids: tuple[str, ...]
) -> tuple[tuple[str, str], ...]:
    """What the memory arm itself knew of an exact indicator match: the identifiers on the matched
    events that the events of the confirmed feed item also used, derived as ``rta.detect.memory``
    derives them (``entities``, with each account's day-0 devices left out). No evaluator fact."""
    item = next((f for f in demo.world.feed if f.feed_id == feed_id), None)
    if item is None:
        return ()
    world = demo.world

    def used(event_ids: tuple[str, ...]) -> set[tuple[str, str]]:
        found: set[tuple[str, str]] = set()
        for event_id in event_ids:
            event = world.event_by_id.get(event_id)
            if event is not None:
                day0 = world.known_devices.get(event["account_id"], frozenset())
                found |= set(entities(event, day0).items())
        return found

    return tuple(sorted(used(evidence_ids) & used(item.event_ids)))


def crew_relation(campaign: Campaign, source: Campaign) -> str:
    """Evaluator's view: who ran ``campaign`` relative to the confirmed ``source`` campaign. The
    generator gives a ring's crews shared infrastructure, so a reused identifier does not mean
    the same crew."""
    if campaign.crew == source.crew:
        return f"{campaign.campaign_id} is by crew {campaign.crew}, the crew of {source.campaign_id}"
    if campaign.ring_id is not None and campaign.ring_id == source.ring_id:
        return (
            f"{campaign.campaign_id} is by crew {campaign.crew}, another crew of ring {campaign.ring_id} "
            f"than {source.campaign_id}'s crew {source.crew}"
        )
    return f"{campaign.campaign_id} is by crew {campaign.crew}, not {source.campaign_id}'s crew {source.crew}"


def shared_text(shared: Mapping[str, tuple[str, ...]]) -> str:
    """Evaluator's view: the identifiers two campaigns both used, in words."""
    return "; ".join(f"{INDICATOR_NAMES[k]} {', '.join(v)}" for k, v in shared.items())


# ----- the showcase --------------------------------------------------------------------------------

# What carried a flag, in the words the demo uses for the classes of ``rta recall``
# (``rta.detect.recall_report.classify``): the strongest memory evidence in force at that flag.
EVIDENCE_NAMES = {
    "indicator": "exact identifier",
    "behaviour": "recalled pattern",
    "corroboration": "shared signal",
    "none": "no memory evidence",
}


@dataclass(frozen=True)
class Recalled:
    """How a confirmed pattern came back from the patterns datapack at the case update that first
    counted it. The rank and the score are recorded only: code verification decides."""

    event_id: str
    rank: int  # 1 is the best-scored candidate
    score: float
    returned: int  # pattern candidates that search returned
    accepted: int  # of them, accepted by code


def recalled_pattern(run: Run, event_id: str, pattern_id: str) -> Recalled | None:
    """The search hit behind a behaviour match in force at ``event_id``, or None (an exact indicator is
    looked up in process and has none)."""
    trace = evidence_at(run.traces, run.decisions).get(event_id)
    if trace is None or not any(
        m["pattern_id"] == pattern_id and m["how"] == "behaviour" for m in trace["guard"]["pattern_matches"]
    ):
        return None
    counted = run.trace_by_event[_first_counted(run, trace, pattern_id, "behaviour")]
    hits = [u for u in counted["memories_used"] if u["pack"] == "patterns"]
    hit = next((u for u in hits if u.get("pattern_id") == pattern_id and u.get("verified")), None)
    if hit is None:
        return None
    return Recalled(
        event_id=counted["event_id"],
        rank=1 + sum(u["score"] > hit["score"] for u in hits),
        score=float(hit["score"]),
        returned=len(hits),
        accepted=sum(bool(u.get("verified")) for u in hits),
    )


@dataclass(frozen=True)
class Showcase:
    """The demo's story: a wave-2 campaign the memory arm flagged earlier after it counted a
    pattern confirmed in wave 1. Built from both views; the app labels which is which."""

    campaign: Campaign
    on: ArmOnCampaign
    off: ArmOnCampaign
    flag: Step  # the memory arm's first hold or block
    recall: Step  # the memory arm's first update that counted a confirmed pattern
    pattern_id: str
    how: str  # indicator or behaviour
    lead: Lead
    decisive: bool  # memory caught it before the harm and the arm without memory did not
    feed_id: str | None
    learned_at: datetime | None
    source: Campaign | None  # evaluator: the confirmed campaign the pattern came from
    shared: Mapping[str, tuple[str, ...]]  # evaluator: identifiers both campaigns used
    matched: tuple[tuple[str, str], ...] = ()  # the arm's view: identifiers its indicator match used
    evidence: str = "indicator"  # the strongest memory evidence in force at the flag (EVIDENCE_NAMES)
    recalled: Recalled | None = None  # the search hit behind a behaviour match
    corroborated: bool = False  # a verified shared signal also added to the score at the flag

    @property
    def carried(self) -> bool:
        """A decisive catch that a recalled pattern carried: at the flag the case counts a pattern that a
        search returned and code verified, and no exact identifier of a confirmed attack."""
        return self.decisive and self.evidence == "behaviour" and self.recalled is not None


def showcase_candidates(demo: Demo) -> list[Showcase]:
    """Every wave-2 campaign where the memory arm counted a confirmed pattern and flagged earlier
    than the arm without memory, best first (see ``pick_showcase``)."""
    found = []
    in_force = evidence_at(demo.runs[ON].traces, demo.runs[ON].decisions)
    for campaign in demo.world.campaigns:
        if campaign.wave != 2:
            continue
        on = arm_on_campaign(demo.runs[ON], campaign)
        off = arm_on_campaign(demo.runs[OFF], campaign)
        gain = lead(demo, campaign)
        if (
            on.first_flag is None
            or on.first_match is None
            or on.match_pattern is None
            or on.match_how is None
        ):
            continue
        if gain is None or gain.minutes <= 0 or on.first_match.index > on.first_flag.index:
            continue  # the story credits the pattern, so it must count by the first flag
        source = source_campaign(demo, on.match_pattern)
        feed_id = demo.runs[ON].pattern_feed.get(on.match_pattern)
        item = next((f for f in demo.world.feed if f.feed_id == feed_id), None)
        found.append(
            Showcase(
                campaign=campaign,
                on=on,
                off=off,
                flag=on.first_flag,
                recall=on.first_match,
                pattern_id=on.match_pattern,
                how=on.match_how,
                lead=gain,
                decisive=on.outcome == "before" and off.outcome != "before",
                feed_id=feed_id,
                learned_at=datetime.fromtimestamp(item.confirmed_at, UTC) if item else None,
                source=source,
                shared=shared_indicators(campaign, source) if source else {},
                matched=(
                    matched_identifiers(demo, feed_id, on.match_evidence)
                    if on.match_how == "indicator"
                    else ()
                ),
                evidence=classify(in_force[on.first_flag.event_id]),
                recalled=recalled_pattern(demo.runs[ON], on.first_flag.event_id, on.match_pattern),
                corroborated=bool(in_force[on.first_flag.event_id].get("corroboration")),
            )
        )
    return sorted(
        found, key=lambda s: (not s.carried, not s.decisive, -s.lead.minutes, s.campaign.campaign_id)
    )


def pick_showcase(demo: Demo) -> Showcase | None:
    """Deterministic choice among wave-2 campaigns where memory on counted a confirmed pattern no
    later than its first flag and flagged earlier than memory off: prefer one that memory on caught
    before the harm while memory off did not and that a recalled pattern carried
    (``Showcase.carried``); then any that memory on caught before the harm and memory off did not;
    then the longest lead; then the campaign id. None when memory gained nothing on this world. The
    app says why the case is shown (``rta.ui.guide.choice``). ``rta walkthrough --pick showcase`` has a
    rule of its own."""
    candidates = showcase_candidates(demo)
    return candidates[0] if candidates else None


def near_miss(demo: Demo, show: Showcase) -> str:
    """How close memory off came to a flag it never raised: its highest score on the campaign."""
    peak, cutoff = show.off.peak, demo.runs[OFF].cutoff
    harm = ", the harm itself" if peak.event_id == show.campaign.completion_event_id else ""
    gap = f", {plural(cutoff - peak.score, 'point')} under the cutoff of {cutoff}"
    return (
        f"its score peaks at {peak.score}{gap if peak.score < cutoff else ''}, with a "
        f"{ACTION_NAMES[peak.action]} at step {peak.index}{harm}"
    )


@dataclass(frozen=True)
class StoryStep:
    when: datetime
    title: str
    text: str


def story(demo: Demo, show: Showcase) -> list[StoryStep]:
    """From a confirmed wave-1 campaign to the wave-2 campaign memory on recognised, in three or four
    beats, for the top of the demo. Who ran the campaigns (crew, ring) is the evaluator's view and
    is said to be; the arm only knew that the case matched a confirmed pattern."""
    steps = []
    c = show.campaign
    if show.source is not None:
        src = show.source
        outcome = {arm: OUTCOME_NAMES[arm_on_campaign(run, src).outcome] for arm, run in demo.runs.items()}
        result = (
            f"with and without memory: {outcome[OFF]}"
            if outcome[OFF] == outcome[ON]
            else f"memory off: {outcome[OFF]}; memory on: {outcome[ON]}"
        )
        steps.append(
            StoryStep(
                src.start,
                f"First attack (wave 1) · {src.playbook_name}",
                f"{src.campaign_id} by crew {src.crew} hits {src.victim}. Nobody has confirmed it yet, "
                f"so memory has no pattern of it ({result}).",
            )
        )
    if show.learned_at is not None:
        steps.append(
            StoryStep(
                show.learned_at,
                "Analyst confirms the attack",
                f"Both runs receive the confirmed event ids ({show.feed_id}). Memory on keeps them as "
                f"{show.pattern_id}; memory off has nowhere to keep them.",
            )
        )
    at = f"step {show.recall.index} of {len(c.event_ids)}"
    if show.how != "indicator":
        seen = f"{at} follows the ordered steps of confirmed {show.pattern_id} (a verified behaviour match)"
    elif show.matched:
        ids = " and ".join(f"{ENTITY_NAMES[kind]} {value}" for kind, value in show.matched)
        verb = "belongs" if len(show.matched) == 1 else "belong"
        seen = f"the {ids} at {at} {verb} to confirmed {show.pattern_id} (an exact indicator match)"
    else:
        seen = f"an identifier at {at} belongs to confirmed {show.pattern_id} (an exact indicator match)"
    text = f"{c.campaign_id} hits {c.victim}. What memory on knows: {seen}."
    if show.source is None:
        title = "Later attack (wave 2) · one that memory on recognises"
    else:
        src = show.source
        if c.crew == src.crew:
            title = "Later attack (wave 2) · the same crew again"
        elif c.ring_id is not None and c.ring_id == src.ring_id:
            title = "Later attack (wave 2) · another crew of the same ring"
        else:
            title = "Later attack (wave 2) · another crew"
        reuse = f", and both used {shared_text(show.shared)}" if show.shared else ""
        text += f" Evaluator's view: {crew_relation(c, src)}{reuse}."
    steps.append(StoryStep(show.recall.ts, f"{title} ({c.playbook_name})", text))
    off_text = (
        f"memory off never flags it ({near_miss(demo, show)})"
        if show.off.first_flag is None
        else f"memory off only at step {show.off.first_flag.index}"
    )
    title = (
        f"Flagged {fmt_minutes(show.lead.minutes)} before the harm"
        if show.lead.off_never_flagged
        else f"Flagged {fmt_minutes(show.lead.minutes)} earlier"
    )
    steps.append(
        StoryStep(
            show.flag.ts,
            title,
            f"Memory on flags step {show.flag.index}; {off_text}. Memory on: "
            f"{OUTCOME_NAMES[show.on.outcome]}. Memory off: {OUTCOME_NAMES[show.off.outcome]}.",
        )
    )
    return steps


# ----- the side-by-side timeline -------------------------------------------------------------------


@dataclass(frozen=True)
class Cell:
    score: int
    action: str
    case_id: str | None
    updated: bool  # a case update with agent observations (it has a trace line)
    patterns: tuple[tuple[str, str], ...]  # (pattern id, how) counted at this update


@dataclass(frozen=True)
class TimelineRow:
    index: int
    event_id: str
    ts: datetime
    channel: str
    summary: str
    harm: bool  # the campaign's completion event (evaluator)
    cells: Mapping[str, Cell]


def timeline(demo: Demo, campaign: Campaign) -> list[TimelineRow]:
    rows = []
    for n, event_id in enumerate(campaign.event_ids, start=1):
        event = demo.world.event_by_id[event_id]
        cells = {}
        for arm, run in demo.runs.items():
            d = run.decision_by_event[event_id]
            trace = run.trace_by_event.get(event_id)
            patterns = tuple(
                (m["pattern_id"], m["how"]) for m in (trace["guard"]["pattern_matches"] if trace else ())
            )
            cells[arm] = Cell(int(d["score"]), d["action"], d["case_id"], trace is not None, patterns)
        rows.append(
            TimelineRow(
                n,
                event_id,
                parse_ts(event["ts"]),
                event["channel"],
                describe_event(event),
                event_id == campaign.completion_event_id,
                cells,
            )
        )
    return rows


# ----- the "Why?" panel ----------------------------------------------------------------------------


@dataclass(frozen=True)
class ObservationView:
    channel: str
    risk: int
    signals: tuple[tuple[str, str], ...]  # (name, phrase)
    rationale: str
    evidence_ids: tuple[str, ...]
    source: str


@dataclass(frozen=True)
class MemoryUse:
    memory_id: str
    pack: str
    search_score: float
    pattern_id: str | None
    verified: bool | None
    verdict: str
    written_by: str | None


@dataclass(frozen=True)
class PatternMatchView:
    pattern_id: str
    how: str
    evidence_ids: tuple[str, ...]
    feed_id: str | None
    counted_at: str  # the case update where the case first counted this pattern
    carried: bool  # counted at an earlier update; the case keeps a verified match
    scored: bool  # of the kind that sets the pattern weight: indicator, else behaviour
    alongside: int  # other matches of its kind on this update (they share the one weight)


@dataclass(frozen=True)
class PlaybookView:
    """The fraud-playbook section a case update's trace names (explanation only)."""

    playbook_id: str
    title: str
    section: str
    text: str
    score: float | None
    source: str  # "meko" (the update's own context_search) or "local" (ranked in process)


@dataclass(frozen=True)
class WhyView:
    arm: str
    event_id: str
    ts: datetime
    score: int
    action: str
    cutoff: int
    kind: str  # "update" (agents called), "standing" (case score carried) or "outside" (no case)
    note: str
    trace_event_id: str | None
    case_id: str | None
    guard_allows_block: bool
    independent_channels: tuple[str, ...]
    pattern_matches: tuple[PatternMatchView, ...]
    observations: tuple[ObservationView, ...]
    memories_used: tuple[MemoryUse, ...]
    memories_written: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    reasoning: str
    playbook: PlaybookView | None = None


def playbook_view(raw: Mapping[str, Any] | None) -> PlaybookView | None:
    """A trace's playbook explanation with the section's text, or None (no explanation, or a
    playbook these files no longer hold)."""
    if not raw:
        return None
    from rta.playbooks import load_playbooks

    book = next((b for b in load_playbooks() if b.playbook_id == raw.get("playbook_id")), None)
    section = book.section(str(raw.get("section"))) if book is not None else None
    if book is None or section is None:
        return None
    score = raw.get("score")
    return PlaybookView(
        book.playbook_id, book.title, section.heading, section.text,
        float(score) if isinstance(score, int | float) else None, str(raw.get("source", "")),
    )  # fmt: skip


def _verdict(use: Mapping[str, Any]) -> str:
    if use["pack"] == "signals":
        if use.get("verified"):
            return (
                "verified corroboration: it points to another account's recent case whose steps this "
                "case follows in order and at its tempo (the case's one corroboration adds weight 2 and "
                "never allows a block alone)"
            )
        return "listed only (unverified: no effect on the score)"
    if use.get("pattern_id") is None:
        return "rejected: not a pattern this run learned"
    if use.get("verified"):
        return "verified: the case follows the pattern's ordered steps (at least 4 over 3 channels)"
    return "rejected: the case does not follow the pattern's ordered steps"


def split_memories(
    uses: Iterable[MemoryUse],
) -> tuple[tuple[MemoryUse, ...], tuple[MemoryUse, ...], tuple[MemoryUse, ...]]:
    """What code accepted, what it rejected and what is listed only (recalled signals it did not verify),
    each in the order of the trace: the order the app shows them in."""
    uses = tuple(uses)
    return (
        tuple(u for u in uses if u.verified),
        tuple(u for u in uses if not u.verified and u.pack != "signals"),
        tuple(u for u in uses if not u.verified and u.pack == "signals"),
    )


def why(demo: Demo, arm: str, event_id: str) -> WhyView:
    """The explanation of one arm's decision on one event, from its trace."""
    run = demo.runs[arm]
    d = run.decision_by_event[event_id]
    trace = run.trace_by_event.get(event_id)
    kind, note = "update", "The event raised signals in an open case: the four channel agents observed it."
    if trace is None and d["case_id"] is not None:
        kind = "standing"
        here = run.position[event_id]
        trace = next(
            (
                t
                for t in reversed(run.traces)
                if t["case_id"] == d["case_id"] and run.position[t["event_id"]] < here
            ),
            None,
        )
        source = f" set at {trace['event_id']}" if trace else ""
        note = f"No new signal on this event: the case's standing score{source} applies; no agent was called."
    elif trace is None:
        kind = "outside"
        note = (
            "No open case: the score comes from the account's recent signals and stays at or below "
            "29 outside a case; no agent was called."
        )
    if trace is None:
        return WhyView(
            arm,
            event_id,
            parse_ts(d["ts"]),
            int(d["score"]),
            d["action"],
            run.cutoff,
            kind,
            note,
            None,
            d["case_id"],
            False,
            (),
            (),
            (),
            (),
            (),
            tuple(d["evidence_ids"]),
            "",
        )
    uses = []
    for use in trace["memories_used"]:
        writer = run.memory_writes.get(use["memory_id"])
        uses.append(
            MemoryUse(
                memory_id=use["memory_id"],
                pack=use["pack"],
                search_score=float(use["score"]),
                pattern_id=use.get("pattern_id"),
                verified=use.get("verified"),
                verdict=_verdict(use),
                written_by=f"{writer[1]} agent, {writer[0]}, {writer[2]}" if writer else None,
            )
        )
    observations = tuple(
        ObservationView(
            o["channel"],
            int(o["risk"]),
            tuple((s, signal_phrase(s)) for s in o["signals"]),
            o["rationale"],
            tuple(o["evidence_ids"]),
            o.get("source", "rules"),
        )
        for o in trace["observations"]
    )
    raw = trace["guard"]["pattern_matches"]
    # The score adds one pattern weight per update: the indicator weight if any match is an
    # indicator match, else the behaviour weight (rta.detect.pipeline.score_case).
    strongest = "indicator" if any(m["how"] == "indicator" for m in raw) else "behaviour"
    kinds = Counter(m["how"] for m in raw)
    matches = tuple(
        PatternMatchView(
            m["pattern_id"],
            m["how"],
            tuple(m["evidence_ids"]),
            run.pattern_feed.get(m["pattern_id"]),
            counted := _first_counted(run, trace, m["pattern_id"], m["how"]),
            counted != trace["event_id"],
            m["how"] == strongest,
            kinds[m["how"]] - 1,
        )
        for m in raw
    )
    return WhyView(
        arm=arm,
        event_id=event_id,
        ts=parse_ts(d["ts"]),
        score=int(d["score"]),
        action=d["action"],
        cutoff=run.cutoff,
        kind=kind,
        note=note,
        trace_event_id=trace["event_id"],
        case_id=d["case_id"],
        guard_allows_block=bool(trace["guard"]["allows_block"]),
        independent_channels=tuple(trace["guard"]["independent_channels"]),
        pattern_matches=matches,
        observations=observations,
        memories_used=tuple(uses),
        memories_written=tuple(trace["memories_written"]),
        evidence_ids=tuple(d["evidence_ids"]),
        reasoning=trace["reasoning"],
        playbook=playbook_view(trace.get("playbook")),
    )


def _first_counted(run: Run, trace: Mapping[str, Any], pattern_id: str, how: str) -> str:
    """The first update of ``trace``'s case that counted ``pattern_id`` as a match of kind ``how``
    (a case keeps its matches; a behaviour match is replaced when an indicator match of the same
    pattern appears later, so the indicator match is counted from that later update)."""
    for t in run.traces:
        if t["case_id"] == trace["case_id"] and any(
            m["pattern_id"] == pattern_id and m["how"] == how for m in t["guard"]["pattern_matches"]
        ):
            return str(t["event_id"])
    return str(trace["event_id"])  # pragma: no cover - the trace itself counts it


def match_text(match: PatternMatchView) -> str:
    """One sentence on a confirmed-pattern match, true to how the pipeline found and keeps it."""
    learned = f" (learned from the analyst's {match.feed_id})" if match.feed_id else ""
    if match.how == "indicator":
        how = (
            f"exact indicator match: an identifier on {', '.join(match.evidence_ids)} belongs to a "
            "confirmed attack, looked up in process, not by search"
        )
    else:
        how = (
            "behaviour match: a search candidate that code verified, because the case follows the "
            "pattern's ordered steps (its opening step, then its steps in order and at its tempo, at "
            "least 4 steps over 3 channels)"
        )
    when = (
        f" Counted at {match.counted_at} and kept by the case since."
        if match.carried
        else " Counted at this update."
    )
    if not match.scored:
        weight = " An indicator match on this update already sets the pattern weight, so it adds nothing."
    elif match.alongside:
        others = plural(match.alongside, f"other {match.how} match", f"other {match.how} matches")
        weight = (
            f" It and {others} here add one {match.how} "
            "weight to the score: the weight counts once per update, however many patterns match."
        )
    else:
        weight = f" It adds the {match.how} weight to the score, once per update."
    return f"{match.pattern_id}{learned}: {how}.{when}{weight}"


def guard_text(view: WhyView) -> str:
    """The guard's verdict in words."""
    if view.kind == "outside":
        return "No case, so no block is possible."
    reasons = []
    if len(view.pattern_matches) == 1:
        reasons.append("a verified confirmed-pattern match")
    elif view.pattern_matches:
        reasons.append(f"{len(view.pattern_matches)} verified confirmed-pattern matches")
    if len(view.independent_channels) >= 2:
        count = len(view.independent_channels)
        reasons.append(
            f"{count} independent channels with risk ≥ 30 ({', '.join(view.independent_channels)})"
        )
    if view.guard_allows_block:
        return "Block allowed: " + " and ".join(reasons) + "."
    return (
        "Block not allowed: no confirmed-pattern match and fewer than two independent channels "
        "(risk ≥ 30), so a score at the cutoff is held, never blocked."
    )


# ----- memory on/off comparison --------------------------------------------------------------------


@dataclass(frozen=True)
class WaveResult:
    wave: int
    campaigns: int
    before: int
    at: int
    missed: int


@dataclass(frozen=True)
class ArmComparison:
    """Evaluator's view of one arm: wave-1 and wave-2 outcomes, and the genuine customers it flagged
    or stepped up on their own activity before wave 3."""

    arm: str
    cutoff: int
    waves: tuple[WaveResult, ...]
    genuine_flagged: int
    genuine_cohort: int
    genuine_stepped_up: int

    @property
    def genuine_rate(self) -> float:
        return self.genuine_flagged / self.genuine_cohort if self.genuine_cohort else 0.0

    def wave(self, number: int) -> WaveResult:
        return next(w for w in self.waves if w.wave == number)


def genuine_customers(demo: Demo, run: Run) -> tuple[int, int, int]:
    """(flagged, cohort, stepped up) over the shown days: the cohort is every customer who is not
    the victim of a wave-1 or wave-2 campaign, and a customer counts when an event of theirs not
    labelled as an attack got a hold or block (flagged) or a step-up. Unlike the protocol's
    whole-month count, nothing after wave 3 begins enters, and wave-3 victims count as genuine
    customers, which they are until wave 3."""
    world = demo.world
    victims = {c.victim for c in world.campaigns}
    cohort = [a for a in world.accounts if a not in victims]
    own = [
        d
        for d in run.decisions
        if d["account_id"] not in victims and d["event_id"] not in world.attack_events
    ]
    flagged = {d["account_id"] for d in own if d["action"] in FLAGS}
    stepped = {d["account_id"] for d in own if d["action"] == "step_up"}
    return len(flagged), len(cohort), len(stepped)


@dataclass(frozen=True)
class FalseAlarm:
    """Evaluator's view: a genuine customer that memory on flagged and memory off did not."""

    account_id: str
    flag: Step  # memory on's first hold or block on the customer's own activity (index: replay position)
    off_score: int  # memory off on the same event
    off_action: str
    evidence: str  # the strongest memory evidence at that flag (EVIDENCE_NAMES)
    corroborated: bool = False  # a verified shared signal added to the score at that flag


def genuine_flags(demo: Demo, run: Run) -> dict[str, Mapping[str, Any]]:
    """Evaluator's view: each genuine customer (``genuine_customers``) that ``run`` flagged, with the
    decision of the first hold or block on their own activity."""
    victims = {c.victim for c in demo.world.campaigns}
    found: dict[str, Mapping[str, Any]] = {}
    for d in run.decisions:
        if (
            d["action"] in FLAGS
            and d["account_id"] not in victims
            and d["event_id"] not in demo.world.attack_events
        ):
            found.setdefault(d["account_id"], d)
    return found


def extra_false_alarms(demo: Demo) -> list[FalseAlarm]:
    """The price of memory: the genuine customers (``genuine_customers``) flagged with memory on only,
    each with memory off's decision on the same event and the memory evidence in force."""
    on, off = demo.runs[ON], demo.runs[OFF]
    without = genuine_flags(demo, off)
    in_force = evidence_at(on.traces, on.decisions)
    alarms = []
    for account_id, d in genuine_flags(demo, on).items():
        if account_id in without:
            continue
        event_id, base = d["event_id"], off.decision_by_event[d["event_id"]]
        flag = Step(on.position[event_id], event_id, parse_ts(d["ts"]), int(d["score"]), d["action"])
        trace = in_force[event_id]
        shared = bool(trace and trace.get("corroboration"))
        alarms.append(
            FalseAlarm(account_id, flag, int(base["score"]), base["action"], classify(trace), shared)
        )
    return alarms


def comparison(demo: Demo) -> dict[str, ArmComparison]:
    """Campaigns caught per wave (1 and 2 only) and genuine customers flagged before wave 3, per arm."""
    result = {}
    for arm, run in demo.runs.items():
        waves = []
        for wave in SHOWN_WAVES:
            outcomes = Counter(run.outcomes[c.campaign_id] for c in demo.world.campaigns if c.wave == wave)
            waves.append(
                WaveResult(
                    wave, sum(outcomes.values()), outcomes["before"], outcomes["at"], outcomes["missed"]
                )
            )
        flagged, cohort, stepped = genuine_customers(demo, run)
        result[arm] = ArmComparison(arm, run.cutoff, tuple(waves), flagged, cohort, stepped)
    return result


@dataclass(frozen=True)
class CampaignRow:
    campaign: Campaign
    arms: Mapping[str, ArmOnCampaign]
    lead: Lead | None
    harm_ts: datetime
    evidence: str | None  # the memory evidence at memory on's first flag, where that flag came earlier


def outcome_words(result: ArmOnCampaign, harm_ts: datetime) -> str:
    """Evaluator's view: one run's outcome on one campaign, for a table cell."""
    flag = result.first_flag
    if result.outcome == "before" and flag is not None:
        return f"✓ before harm: step {flag.index}, {fmt_minutes(minutes_between(flag.ts, harm_ts))} ahead"
    if result.outcome == "at" and flag is not None:
        return f"● at the harm (step {flag.index})"
    if flag is not None:
        return f"✗ missed (first flag after the harm, step {flag.index})"
    return "✗ missed (never flagged)"


def outcome_text(row: CampaignRow, arm: str) -> str:
    """One arm's result on a campaign, for a table cell (evaluator's view)."""
    return outcome_words(row.arms[arm], row.harm_ts)


def first_confirmation(demo: Demo) -> tuple[datetime, Campaign] | None:
    """Evaluator's view: when the first analyst confirmation arrived and the campaign it confirmed."""
    if not demo.world.feed:
        return None
    item = min(demo.world.feed, key=lambda f: f.confirmed_at)
    ids = set(item.event_ids)
    campaign = next((c for c in demo.world.campaigns if set(c.event_ids) == ids), None)
    return (datetime.fromtimestamp(item.confirmed_at, UTC), campaign) if campaign else None


def plural(count: int, word: str, many: str | None = None) -> str:
    """``1 case``, ``2 cases``; ``many`` is the plural when it is not ``word`` + s."""
    return f"{count} {word}" if count == 1 else f"{count} {many or f'{word}s'}"


def campaign_rows(demo: Demo) -> list[CampaignRow]:
    rows = []
    in_force = evidence_at(demo.runs[ON].traces, demo.runs[ON].decisions)
    for c in demo.world.campaigns:
        arms = {arm: arm_on_campaign(run, c) for arm, run in demo.runs.items()}
        harm = parse_ts(demo.world.event_by_id[c.completion_event_id]["ts"])
        gain, flag = lead(demo, c), arms[ON].first_flag
        earlier = gain is not None and gain.minutes > 0 and flag is not None
        evidence = classify(in_force[flag.event_id]) if earlier and flag is not None else None
        rows.append(CampaignRow(c, arms, gain, harm, evidence))
    return rows


def extra_catches(rows: Iterable[CampaignRow]) -> list[CampaignRow]:
    """The wave-2 campaigns that memory on caught before the harm and memory off did not."""
    return [
        r
        for r in rows
        if r.campaign.wave == 2 and r.arms[ON].outcome == "before" and r.arms[OFF].outcome != "before"
    ]


# ----- analyst queue and activity feed -------------------------------------------------------------


@dataclass(frozen=True)
class QueueItem:
    case_id: str
    account_id: str
    opened: datetime
    first_flag: datetime | None  # first hold or block, if any
    status: str  # the most severe action in the case
    peak_score: int
    updates: int
    last_activity: datetime
    patterns: tuple[str, ...]
    signals: tuple[str, ...]
    focus_event: str  # the event the Why panel opens on: the first flag, else the peak update

    @property
    def flagged(self) -> bool:
        return self.status in FLAGS


def analyst_queue(run: Run) -> list[QueueItem]:
    """Every case the arm opened before wave 3, in the order it opened. The protocol's analyst
    cases are alerts for review whatever the cutoff; a flag (hold or block) is one action within."""
    by_case: dict[str, list[Mapping[str, Any]]] = {}
    for d in run.decisions:
        if d["case_id"]:
            by_case.setdefault(d["case_id"], []).append(d)
    traces: dict[str, list[Mapping[str, Any]]] = {}
    for t in run.traces:
        traces.setdefault(t["case_id"], []).append(t)
    items = []
    for case_id, decisions in by_case.items():
        flagged = [d for d in decisions if d["action"] in FLAGS]
        updates = traces.get(case_id, [])
        patterns = dict.fromkeys(m["pattern_id"] for t in updates for m in t["guard"]["pattern_matches"])
        signals = dict.fromkeys(s for t in updates for o in t["observations"] for s in o["signals"])
        peak = max(updates or decisions, key=lambda r: int(r["score"]))
        items.append(
            QueueItem(
                case_id=case_id,
                account_id=decisions[0]["account_id"],
                opened=parse_ts(decisions[0]["ts"]),
                first_flag=parse_ts(flagged[0]["ts"]) if flagged else None,
                status=max((d["action"] for d in decisions), key=SEVERITY.__getitem__),
                peak_score=max(int(d["score"]) for d in decisions),
                updates=len(updates),
                last_activity=parse_ts(decisions[-1]["ts"]),
                patterns=tuple(patterns),
                signals=tuple(signals),
                focus_event=flagged[0]["event_id"] if flagged else peak["event_id"],
            )
        )
    return sorted(items, key=lambda i: (i.opened, i.case_id))


def queue_truth(demo: Demo, run: Run, case_id: str) -> str:
    """Evaluator's view of a case, after the run: the campaigns among its events, if any. A case
    without them may still be on a victim's account (ordinary activity before or after an attack),
    so it is not called a genuine customer."""
    found = dict.fromkeys(
        demo.world.attack_of[d["event_id"]]
        for d in run.decisions
        if d["case_id"] == case_id and d["event_id"] in demo.world.attack_of
    )
    if not found:
        return NO_ATTACK_EVENTS
    return "attack: " + ", ".join(f"{c} ({demo.world.campaign(c).playbook_name})" for c in found)


NO_ATTACK_EVENTS = "no labelled attack events in this case"


@dataclass(frozen=True)
class Activity:
    ts: datetime
    kind: str  # analyst / case / escalation / memory
    title: str
    detail: str
    case_id: str | None = None
    account_id: str | None = None


ACTIVITY_KINDS = {
    "analyst": "Analyst feed",
    "case": "Case opened",
    "escalation": "Action raised",
    "memory": "Pattern match",
}


def activity_feed(demo: Demo, arm: str) -> list[Activity]:
    """What one arm did, in time order: analyst confirmations, cases opened, actions raised (the
    first step-up, hold or block of a case) and confirmed patterns counted for the first time in a
    case."""
    run = demo.runs[arm]
    items: list[Activity] = []
    learned = {feed: pattern for pattern, feed in run.pattern_feed.items()}
    for item in demo.world.feed:
        when = datetime.fromtimestamp(item.confirmed_at, UTC)
        if when >= demo.world.holdout_start:
            continue
        kept = (
            f"kept as {learned[item.feed_id]} (behaviour to the patterns datapack, indicators in process)"
            if item.feed_id in learned
            else "memory off: nowhere to keep it"
        )
        items.append(
            Activity(
                when,
                "analyst",
                f"Analyst confirmed an attack ({item.feed_id})",
                f"{len(item.event_ids)} event ids; {kept}",
            )
        )
    severity: dict[str, int] = {}
    seen_patterns: set[tuple[str, str]] = set()
    for d in run.decisions:
        case_id = d["case_id"]
        if case_id is None:
            continue
        when = parse_ts(d["ts"])
        if case_id not in severity:
            severity[case_id] = 0
            items.append(
                Activity(
                    when,
                    "case",
                    f"{case_id} opened on {d['account_id']}",
                    f"score {d['score']} at {d['event_id']}",
                    case_id,
                    d["account_id"],
                )
            )
        level = SEVERITY[d["action"]]
        if level > severity[case_id]:
            severity[case_id] = level
            items.append(
                Activity(
                    when,
                    "escalation",
                    f"{case_id}: {ACTION_NAMES[d['action']]}",
                    f"score {d['score']} at {d['event_id']} (cutoff {run.cutoff})",
                    case_id,
                    d["account_id"],
                )
            )
        trace = run.trace_by_event.get(d["event_id"])
        for m in trace["guard"]["pattern_matches"] if trace else ():
            key = (case_id, m["pattern_id"])
            if key not in seen_patterns:
                seen_patterns.add(key)
                how = "exact indicator" if m["how"] == "indicator" else "verified behaviour"
                items.append(
                    Activity(
                        when,
                        "memory",
                        f"{case_id} matches {m['pattern_id']}",
                        f"{how} match at {d['event_id']}",
                        case_id,
                        d["account_id"],
                    )
                )
    order = {kind: n for n, kind in enumerate(ACTIVITY_KINDS)}
    return sorted(items, key=lambda a: (a.ts, order[a.kind]))


# ----- what memory learned -------------------------------------------------------------------------


@dataclass(frozen=True)
class PatternLearning:
    pattern_id: str
    feed_id: str
    learned_at: datetime
    confirmed_events: int
    indicator_cases: tuple[str, ...]
    behaviour_cases: tuple[str, ...]
    candidates_verified: int
    candidates_rejected: int
    first_match: datetime | None


@dataclass(frozen=True)
class MemoryPoint:
    ts: datetime
    signals_written: int
    patterns_learned: int
    patterns_counted: int  # case updates that counted a confirmed pattern


@dataclass(frozen=True)
class Learning:
    patterns: tuple[PatternLearning, ...]
    timeline: tuple[MemoryPoint, ...]
    writes_by_channel: Mapping[str, int]
    recalls_by_writer: Mapping[str, int]  # writer channel -> recalls by other cases
    accepted_by_writer: Mapping[str, int]  # of them, those code accepted as a corroboration
    candidates_verified: int
    candidates_rejected: int


def learning(demo: Demo, arm: str = ON) -> Learning:
    """What the memory arm learned and how it used it (empty with memory off)."""
    run = demo.runs[arm]
    feed = {f.feed_id: f for f in demo.world.feed}
    traces = run.traces
    patterns = []
    for pattern_id, feed_id in sorted(run.pattern_feed.items(), key=lambda kv: kv[1]):
        item = feed[feed_id]
        by_how: dict[str, dict[str, None]] = {"indicator": {}, "behaviour": {}}
        first = None
        for t in traces:
            for m in t["guard"]["pattern_matches"]:
                if m["pattern_id"] == pattern_id:
                    by_how[m["how"]][t["case_id"]] = None
                    first = first or parse_ts(t["ts"])
        uses = [u for t in traces for u in t["memories_used"] if u.get("pattern_id") == pattern_id]
        patterns.append(
            PatternLearning(
                pattern_id=pattern_id,
                feed_id=feed_id,
                learned_at=datetime.fromtimestamp(item.confirmed_at, UTC),
                confirmed_events=len(item.event_ids),
                indicator_cases=tuple(by_how["indicator"]),
                behaviour_cases=tuple(by_how["behaviour"]),
                candidates_verified=sum(1 for u in uses if u.get("verified")),
                candidates_rejected=sum(1 for u in uses if u.get("verified") is False),
                first_match=first,
            )
        )
    points: list[MemoryPoint] = []
    learned_times = sorted(p.learned_at for p in patterns)
    written = counted = 0
    events: list[tuple[datetime, int, Mapping[str, Any] | None]] = [(t, 0, None) for t in learned_times]
    events += [(parse_ts(t["ts"]), 1, t) for t in traces]
    learned = 0
    for when, _kind, t in sorted(events, key=lambda e: (e[0], e[1])):
        if t is None:
            learned += 1
        else:
            written += len(t["memories_written"])
            counted += bool(t["guard"]["pattern_matches"])
        points.append(MemoryPoint(when, written, learned, counted))
    writes = Counter(channel for _, channel, _ in run.memory_writes.values())
    recalls: Counter[str] = Counter()
    accepted: Counter[str] = Counter()
    for t in traces:
        for u in t["memories_used"]:
            writer = run.memory_writes.get(u["memory_id"])
            if writer and writer[0] != t["case_id"]:
                recalls[writer[1]] += 1
                accepted[writer[1]] += bool(u.get("verified"))
    all_uses = [u for t in traces for u in t["memories_used"] if u["pack"] == "patterns"]
    return Learning(
        patterns=tuple(patterns),
        timeline=tuple(points),
        writes_by_channel={c: writes.get(c, 0) for c in CHANNELS},
        recalls_by_writer={c: recalls.get(c, 0) for c in CHANNELS},
        accepted_by_writer={c: accepted.get(c, 0) for c in CHANNELS},
        candidates_verified=sum(1 for u in all_uses if u.get("verified")),
        candidates_rejected=sum(1 for u in all_uses if not u.get("verified")),
    )
