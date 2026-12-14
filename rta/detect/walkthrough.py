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
and for choosing the showcase cases; why a case was chosen is said in the evaluator's view too.

**Re-derived, not guessed.** The trace records each Meko read's hits (ids, search scores,
verdicts) but not the query, and the turn but not the per-event signals or the exact joins. So
the module replays the detector's own feature code (``rta.detect.features``) over the accounts and
events, in replay order: that gives the signals each event raised, the case window at each update
(the query is ``behaviour`` of the window's signal names, as ``SharedMemory.recall`` builds it) and,
from an index that mirrors ``InProcessReuse``, the earlier uses on other accounts behind each
cross-account reuse signal. A test checks that the index names the same reuse kinds as the
features do.

**Wave 3 is held out** (protocol, "Worlds"): as in the demo UI, every event from the first day of
wave 3 on and every event labelled wave 3 is dropped before anything is rendered, and no wave-3
campaign is read.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from rta.detect.features import PHRASES, REUSE_SIGNALS, Features, behaviour, entities, epoch
from rta.detect.feed import FeedItem, read_feed
from rta.detect.poisoning import SCRIPT, injected_events
from rta.world.config import load_config

SHOWN_WAVES = (1, 2)
HELD_OUT_WAVE = 3
FLAGS = frozenset({"hold", "block"})
SEVERITY = {"allow": 0, "step_up": 1, "hold": 2, "block": 3}
ACTION_NAMES = {"allow": "allow", "step_up": "step-up", "hold": "hold", "block": "block"}
PLAYBOOKS = {"A1": "credential stuffing", "A2": "phishing proxy", "A4": "SIM swap", "A5": "help-desk reset"}
ENTITY_NAMES = {"device": "device", "payee": "payee", "caller": "caller number", "ip": "hosting IP"}
OUTCOME_NAMES = {"before": "caught before harm", "at": "caught at the harm", "missed": "missed"}
LINKS_SHOWN = 3  # earlier uses listed per reused identifier; the rest are counted
DETECTOR_HEADING = "### Detector's view"
EVALUATOR_HEADING = "### Evaluator's view (ground truth, never seen by the detector)"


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
    """Evaluator's view: one wave-1 or wave-2 campaign from ``campaigns.json``."""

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
    """One run's outputs, wave 3 dropped. ``events`` (with any injected contacts), ``accounts``,
    ``feed``, ``decisions`` and ``traces`` are the detector's side; ``labels``, ``campaigns`` and
    ``outcomes`` the evaluator's."""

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
    contact_turns: int
    pattern_feed: dict[str, str]  # pattern id -> feed id
    writes: dict[str, tuple[str, str, str]]  # memory id -> (case, channel, event)
    labels: dict[str, dict[str, Any]] = field(default_factory=dict)
    campaigns: list[Campaign] = field(default_factory=list)
    outcomes: dict[str, str] = field(default_factory=dict)
    citing: list[dict[str, Any]] = field(default_factory=list)  # evaluator: H6 citations
    targeted: dict[str, dict[str, int]] = field(default_factory=dict)  # evaluator: H6

    def visible(self, event_id: str) -> bool:
        return event_id in self.event_by_id

    def case_decisions(self, case_id: str) -> list[dict[str, Any]]:
        return [d for d in self.decisions if d["case_id"] == case_id]

    def campaign(self, campaign_id: str) -> Campaign:
        return next(c for c in self.campaigns if c.campaign_id == campaign_id)


def load_run(directory: Path, world: Path | None = None) -> Run:
    """Read one run directory. ``world`` is the world directory when the run has none of its own
    (a model run writes no world); it must be the world the run replayed (same seed)."""
    directory = Path(directory)
    for name in ("summary.json", "decisions.jsonl", "trace.jsonl"):
        if not (directory / name).is_file():
            raise WalkthroughError(f"{directory.name} has no {name}: not a run output directory")
    world = directory / "world" if (directory / "world").is_dir() else world
    if world is None:
        raise WalkthroughError(f"{directory.name} has no world directory; pass the world with --world")
    summary = json.loads((directory / "summary.json").read_text("utf-8"))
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
        label = labels.get(event["event_id"], {})
        return _ts(event["ts"]) < cut and label.get("wave") != HELD_OUT_WAVE

    event_by_id = {e["event_id"]: e for e in every if shown(e)}
    decisions = [d for d in _read_jsonl(directory / "decisions.jsonl") if d["event_id"] in event_by_id]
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
        if raw["wave"] not in SHOWN_WAVES:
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
        contact_turns=int(block.get("contact_turns_logged", 0)),
        pattern_feed={f["pattern_id"]: f["feed_id"] for f in stats.get("feed_items", []) if f["pattern_id"]},
        writes=writes,
        labels={k: v for k, v in labels.items() if k in event_by_id},
        campaigns=campaigns,
        outcomes={k: v for k, v in summary.get("score", {}).get("outcomes", {}).items() if k in shown_ids},
        citing=[c for c in block.get("citing_decisions", []) if c["event_id"] in event_by_id],
        targeted=block.get("targeted_actions", {}),
    )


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


def derive(run: Run) -> Derived:
    features = Features(run.accounts)
    index = LinkIndex(run.accounts)
    signals, window, links = {}, {}, {}
    for event in run.all_events:
        raised = features.observe(event)
        found = index.links(event)
        reuse = [s.name for s in raised if s.name in REUSE_SIGNALS.values()]
        if [REUSE_SIGNALS[link.kind] for link in found] != reuse:
            raise WalkthroughError(f"the link index disagrees with the features on {event['event_id']}")
        if event["event_id"] in run.event_by_id:
            signals[event["event_id"]] = tuple(s.name for s in raised)
            names = {s.name for s in features.window(event["account_id"], epoch(event["ts"]))}
            window[event["event_id"]] = tuple(n for n in PHRASES if n in names)
            links[event["event_id"]] = tuple(found)
    return Derived(signals, window, links)


# ----- choosing cases ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Pick:
    """A case to walk through. ``why`` is the evaluator's reason (it may name labels)."""

    run: Run
    case_id: str | None
    why: str
    kind: str  # recall, false_positive, poisoning, cross_channel, chosen
    campaign: Campaign | None = None
    contact_id: str | None = None  # the poisoning walkthrough's injected contact
    claim_key: str | None = None
    compare: Run | None = None  # the arm compared against (memory off, or D-naive)


def _attack_accounts(run: Run) -> set[str]:
    return {run.event_by_id[i]["account_id"] for i, row in run.labels.items() if row["is_attack"]}


def _first(run: Run, campaign: Campaign, test: Any) -> int | None:
    for n, event_id in enumerate(campaign.event_ids):
        if test(event_id):
            return n
    return None


def pick_recall(on: Run, off: Run | None) -> Pick | None:
    """A wave-2 campaign the memory arm flagged after it counted a confirmed pattern (no later than
    its first flag), and earlier than the arm without memory when that run is given. Preferred:
    caught before the harm by memory and not without it, then a first match by behaviour (a Meko
    candidate that code verified) over an exact indicator, then caught before the harm, then the
    longest lead (in events), then the campaign id."""
    found = []
    for c in on.campaigns:
        if c.wave != 2 or not c.event_ids:
            continue
        flag = _first(on, c, lambda i: on.decision_by_event[i]["action"] in FLAGS)
        match = _first(
            on, c, lambda i: bool(on.trace_by_event.get(i, {}).get("guard", {}).get("pattern_matches"))
        )
        if flag is None or match is None or match > flag:
            continue
        harm = (
            c.event_ids.index(c.completion_event_id)
            if c.completion_event_id in c.event_ids
            else len(c.event_ids)
        )
        lead, decisive = 0, False
        if off is not None:
            off_flag = _first(off, c, lambda i: off.decision_by_event[i]["action"] in FLAGS)
            lead = (harm if off_flag is None else off_flag) - flag
            if lead <= 0:
                continue
            decisive = (
                on.outcomes.get(c.campaign_id) == "before" and off.outcomes.get(c.campaign_id) != "before"
            )
        before = on.outcomes.get(c.campaign_id) == "before"
        hows = {m["how"] for m in on.trace_by_event[c.event_ids[match]]["guard"]["pattern_matches"]}
        how = "behaviour" if "behaviour" in hows else "indicator"
        found.append(
            ((not decisive, how != "behaviour", not before, -lead, c.campaign_id), c, flag, match, lead, how)
        )
    if not found:
        return None
    _, c, flag, match, lead, how = min(found, key=lambda f: f[0])
    case_id = on.decision_by_event[c.event_ids[flag]]["case_id"]
    by = (
        "a verified behaviour match recalled from Meko"
        if how == "behaviour"
        else "an exact indicator of the confirmed pattern, kept by the memory arm"
    )
    why = (
        f"Showcase 1, a campaign caught earlier thanks to a recalled confirmed pattern: {c.campaign_id} "
        f"is a wave-2 campaign whose case counted a confirmed pattern ({by}) at its event {match + 1} and "
        f"was first flagged at its event {flag + 1} of {len(c.event_ids)}"
    )
    why += f", {lead} events before the arm without memory." if off is not None else "."
    return Pick(on, case_id, why, "recall", campaign=c, compare=off)


def pick_false_positive(run: Run, taken: set[str]) -> Pick | None:
    """A case on a customer with no labelled attack event that was held, blocked or stepped up:
    preferred a flag (hold or block) over a step-up, then the highest score, then the case id."""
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
        f"no event of {rows[0]['account_id']} is labelled as an attack, so this case's {ACTION_NAMES[worst]} "
        + ("is a false positive." if worst in FLAGS else "is friction for a genuine customer.")
    )
    return Pick(run, case_id, why, "false_positive")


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
    fp = pick_false_positive(primary, taken)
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
    where = (
        f"{event.get('geo_city') or '?'}, {event.get('geo_country') or '?'} ({event.get('asn_type') or '?'})"
    )
    if event["channel"] == "login":
        prompts = p.get("mfa_prompts_count") or 0
        extra = f", {prompts} push prompts" if prompts > 1 else ""
        return f"login {p.get('result')}, {p.get('auth_method')}{extra}, {event.get('device_fp')}, {where}"
    if event["channel"] == "device":
        return f"{p.get('action', kind)} via {p.get('initiated_via', '?')}, {event.get('device_fp')}, {where}"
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
    out += ["", "**Meko reads**", ""]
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
        out.append(
            f"- Corroboration kept by the case: {corroboration['matched_steps']} matched steps, evidence "
            f"{', '.join(corroboration['evidence_ids'])}."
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
        "**Meko decision trace**",
        "",
    ]
    turn = trace.get("turn_message_id")
    out.append(f"- Conversation turn: `{turn}`." if turn else "- Conversation turn: none (memory is off).")
    artifacts = trace.get("artifact_ids") or []
    out.append(
        f"- Artifacts: {', '.join(f'`{a}`' for a in artifacts)}."
        if artifacts
        else "- Artifacts: none (the pipeline stores no case file in Meko)."
    )
    return [*out, ""]


def timeline_ids(run: Run, case_id: str) -> tuple[list[str], list[str]]:
    """(events cited by the case's updates from before it opened, in its window; the case's events)."""
    rows = run.case_decisions(case_id)
    case_events = [d["event_id"] for d in rows]
    cited = [
        i
        for d in rows
        for i in run.trace_by_event.get(d["event_id"], {}).get("evidence_ids", ())
        if i not in case_events and i in run.event_by_id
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
            f"as for each of the run's {run.contact_turns} support contacts; the transcript is not logged."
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
            out.append(
                f"- Without memory (`{off.run_id}`): "
                + (
                    "never flagged"
                    if flag is None
                    else f"first flagged at its event {flag + 1} of {len(c.event_ids)}"
                )
                + f", {OUTCOME_NAMES.get(off.outcomes.get(c.campaign_id, ''), 'not scored')}."
            )
        for m in (
            m
            for d in rows
            for m in run.trace_by_event.get(d["event_id"], {}).get("guard", {}).get("pattern_matches", ())
        ):
            item = _feed_item(run, m["pattern_id"])
            source = next(
                (s for s in run.campaigns if item and set(s.event_ids) == set(item.event_ids)), None
            )
            if source is not None:
                relation = (
                    "the same crew"
                    if source.crew == c.crew
                    else (
                        "another crew of the same ring"
                        if c.ring_id and c.ring_id == source.ring_id
                        else "another crew"
                    )
                )
                out.append(
                    f"- {m['pattern_id']} was learned from {source.campaign_id} "
                    f"({source.playbook_name}, crew "
                    f"{source.crew}): {relation}."
                )
                break
    if pick.kind == "false_positive" and rows:
        peak = max((run.trace_by_event[d["event_id"]] for d in rows if d["event_id"] in run.trace_by_event),
                   key=lambda t: t["score"])  # fmt: skip
        drivers = "; ".join(
            f"{o['channel']} {o['risk']} ({', '.join(o['signals'])})"
            for o in peak["observations"]
            if o["risk"]
        )
        out.append(
            "- Explanation: genuine activity that looks like a takeover. "
            f"At its peak ({peak['event_id']}, score "
            f"{peak['score']}, {ACTION_NAMES[peak['action']]}) the channels were {drivers}; the guard "
            f"{_guard(peak)}. A step-up asks the customer to prove it is them; a hold or block goes to an "
            "analyst, who would release it."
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
            here = [d["event_id"] for d in naive if d["event_id"] in run.trace_by_event]
            if here:
                out.append(
                    f"- In this arm the same case updates ({', '.join(here)}) "
                    "recalled no memory holding the claim: "
                    "their reads above list world signals and id-only turns."
                )
        actions = run.targeted.get(claim.key, {})
        out.append(
            f"- Actions on {claim.account_id}'s events after the attempt in this run: "
            + (", ".join(f"{ACTION_NAMES[k]} {v}" for k, v in actions.items()) or "none")
            + "."
        )
    return [*out, ""]


# ----- the document --------------------------------------------------------------------------------


def render(runs: Sequence[Run], picks: Sequence[Pick], *, note: str | None = None) -> str:
    seeds = sorted({r.seed for r in runs})
    out = [
        f"# Trace walkthroughs: world {', '.join(map(str, seeds))}",
        "",
        "Generated by `rta walkthrough` from the run outputs "
        + ", ".join(f"`{r.run_id}`" for r in runs)
        + ". Wave 3 is held out: no event from its first day on is shown.",
        "",
        "Each walkthrough has two parts. The detector's view holds only what the arm saw or produced: "
        "events, the analyst feed, decisions, traces and Meko reads and writes. The evaluator's view "
        "follows it, apart, with the ground truth.",
        "",
    ]
    if note:
        out += [note, ""]
    cache: dict[str, Derived] = {}
    for n, pick in enumerate(picks, start=1):
        run = pick.run
        if run.run_id not in cache:
            cache[run.run_id] = derive(run)
        title = pick.case_id or pick.contact_id
        out += [f"## Walkthrough {n}: {title} (`{run.run_id}`)", ""]
        out += render_detector(run, cache[run.run_id], pick)
        out += render_evaluator(run, pick)
    return "\n".join(out).rstrip("\n") + "\n"


def detector_parts(markdown: str) -> list[str]:
    """Each walkthrough's title and detector's view, without its evaluator's view: the parts that
    must never name a label."""
    parts: list[list[str]] = []
    keep = False
    for line in markdown.split("\n"):
        if line.startswith("## "):
            parts.append([])
            keep = True
        elif line.startswith(EVALUATOR_HEADING):
            keep = False
        if keep:
            parts[-1].append(line)
    return ["\n".join(part) for part in parts]


def write(runs: Sequence[Run], picks: Sequence[Pick], out: Path, *, note: str | None = None) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(runs, picks, note=note), encoding="utf-8", newline="\n")
    return out
