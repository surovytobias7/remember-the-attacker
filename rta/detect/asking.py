"""What it costs and saves to ask instead of blocking when an exact match is all the detector has
(``rta askfirst``; docs/ask-on-exact-match.md holds the rule, committed before the variant and this count).

The development worlds of docs/shared-identifier-stress.md, with 0%, 1% and 5% of the genuine customers
meeting a remembered identifier (``rta.world.collisions``), are replayed with rules agents and FakeMeko at
the cutoff 72. Six detectors: memory as today, the opt-in variant and its two secondary forms
(``rta.detect.ask_first``), the rules without memory, and the rules beside a plain blocklist. Only waves 1
and 2 are scored.

It is exploratory, and the worlds are those that suggested the variant: no arm, cutoff or rule depends on it.
"""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from rta.detect.ask_first import NO_WATCH, VARIANT, WEIGHT_4, AskFirst
from rta.detect.collisions import BLOCKLIST, CUTOFF, MEMORY, OFF, _with_blocklist
from rta.detect.features import epoch
from rta.detect.recall_report import evidence_at
from rta.detect.score import FLAGS, PRE_FREEZE_WAVES, shown_world
from rta.detect.stress import BASELINE, TREATMENT, replay
from rta.eval.harness import GRID, WorldRun
from rta.world import WorldData
from rta.world.collisions import KINDS, Collision, collide
from rta.world.stress import DEVELOPMENT_SEEDS, MAIN, generate_stress

ASK, ASK_NO_WATCH, ASK_WEIGHT_4 = "variant", "variant_without_point_4", "variant_own_weight_4"
RULES = {ASK: VARIANT, ASK_NO_WATCH: NO_WATCH, ASK_WEIGHT_4: WEIGHT_4}
DETECTORS = (MEMORY, *RULES, OFF, BLOCKLIST)
SHARES = {"0%": 0.0, "1%": 0.01, "5%": 0.05}
WHEN = ("before", "at", "after", "never")  # an attack's first flag, relative to its harm
# Lines of the page's rule, written before the count (at 5%).
FEWEST_CATCHES, MOST_EXTRA_FLAGGED = 102, 26


@dataclass
class Replayed:
    """One world at one share, replayed by the six detectors."""

    seed: int
    collisions: list[Collision]
    world: WorldData  # cut down to waves 1 and 2
    decisions: dict[str, list[dict[str, Any]]]
    behind: dict[str, dict[str, Any]]  # for each form of the variant: event id -> the trace in force

    def __post_init__(self) -> None:
        self.actions = {
            name: {d["event_id"]: d["action"] for d in decisions}
            for name, decisions in self.decisions.items()
        }
        self.event = {e["event_id"]: e for e in self.world.events}
        self.second_factor = {a["account_id"]: a["mfa_method"] for a in self.world.accounts}
        victims = {c["victim_account_id"] for c in self.world.campaigns}
        self.genuine: dict[str, list[str]] = {
            a["account_id"]: [] for a in self.world.accounts if a["account_id"] not in victims
        }
        for event, label in zip(self.world.events, self.world.labels, strict=True):
            if not label["is_attack"] and event["account_id"] in self.genuine:
                self.genuine[event["account_id"]].append(event["event_id"])


async def replay_world(seed: int, share: float) -> Replayed:
    if type(seed) is not int or seed not in DEVELOPMENT_SEEDS:
        raise ValueError("a development world only: a seed from 100 to 119")
    world, collisions = collide(generate_stress(seed, MAIN), share)
    decisions, behind = {}, {}
    for name, memory in ((OFF, BASELINE), (MEMORY, TREATMENT)):
        decisions[name] = (await replay(world, memory, f"asking-{seed}-{name}")).decisions
    decisions[BLOCKLIST] = _with_blocklist(world, decisions[OFF])
    for name, rule in RULES.items():
        result = await replay(world, TREATMENT, f"asking-{seed}-{name}", AskFirst(rule))
        decisions[name] = result.decisions
        behind[name] = evidence_at(result.traces, result.decisions)
    return Replayed(seed, collisions, shown_world(world, PRE_FREEZE_WAVES), decisions, behind)


# ----- attacks ------------------------------------------------------------------------------------


def first(actions: Mapping[str, str], ids: Sequence[str], wanted: Sequence[str]) -> int | None:
    """The position of the first event with one of these actions."""
    return next((i for i, event_id in enumerate(ids) if actions[event_id] in wanted), None)


def when(world: Replayed, name: str, campaign: Mapping[str, Any]) -> str:
    ids = campaign["event_ids"]
    harm = ids.index(campaign["completion"]["event_id"])
    flag = first(world.actions[name], ids, FLAGS)
    if flag is None:
        return "never"
    return "before" if flag < harm else "at" if flag == harm else "after"


def answer(world: Replayed, campaign: Mapping[str, Any]) -> str:
    """Whether this attacker could answer a request for more proof, in the page's best case."""
    if campaign["attacker_factors"]:
        return "yes"
    if world.second_factor[campaign["victim_account_id"]] == "none":
        return "nothing to ask for"
    return "no"


def stopped_at_best(world: Replayed, name: str, campaign: Mapping[str, Any]) -> bool:
    """The best case: caught, or asked before the harm where the attacker cannot answer."""
    if when(world, name, campaign) == "before":
        return True
    ids = campaign["event_ids"]
    before = ids[: ids.index(campaign["completion"]["event_id"])]
    asked = first(world.actions[name], before, ("step_up",)) is not None
    return asked and answer(world, campaign) == "no"


def _attacks(name: str, worlds: Sequence[Replayed]) -> dict[str, Any]:
    rows = [(w, c) for w in worlds for c in w.world.campaigns]
    times = Counter(when(w, name, c) for w, c in rows)
    return {
        "returning_caught": sum(c["wave"] == 2 and when(w, name, c) == "before" for w, c in rows),
        "all_caught": times["before"],
        "first_flag": {key: times[key] for key in WHEN},
        "median_minutes_before_the_harm": statistics.median(
            _minutes_before(w, name, c) for w, c in rows if when(w, name, c) == "before"
        ),
        "best_case": {
            "returning": sum(c["wave"] == 2 and stopped_at_best(w, name, c) for w, c in rows),
            "all": sum(stopped_at_best(w, name, c) for w, c in rows),
        },
    }


def _first_flag(world: Replayed, name: str, campaign: Mapping[str, Any]) -> int:
    position = first(world.actions[name], campaign["event_ids"], FLAGS)
    if position is None:  # pragma: no cover - asked only for attacks that this detector catches
        raise ValueError(f"{campaign['campaign_id']} is never flagged by {name}")
    return position


def _minutes_before(world: Replayed, name: str, campaign: Mapping[str, Any]) -> float:
    """Minutes from the first flag to the harm."""
    return _minutes_to_harm(world, campaign, _first_flag(world, name, campaign))


def _minutes_to_harm(world: Replayed, campaign: Mapping[str, Any], position: int) -> float:
    ids = campaign["event_ids"]
    harm = epoch(world.event[campaign["completion"]["event_id"]]["ts"])
    return round((harm - epoch(world.event[ids[position]]["ts"])) / 60, 1)


def later(name: str, worlds: Sequence[Replayed]) -> dict[str, Any]:
    """Of the attacks that memory as today and ``name`` both catch: how many ``name`` catches later, and how
    long before the harm each of the two flags them."""
    both = [
        (_minutes_before(w, MEMORY, c), _minutes_before(w, name, c))
        for w in worlds
        for c in w.world.campaigns
        if when(w, MEMORY, c) == when(w, name, c) == "before"
    ]
    return {
        "both": len(both),
        "later": sum(b < a for a, b in both),
        "median_minutes_before_the_harm": {
            MEMORY: statistics.median(a for a, _ in both),
            name: statistics.median(b for _, b in both),
        },
    }


def lost(name: str, worlds: Sequence[Replayed]) -> list[dict[str, Any]]:
    """Each attack that memory as today catches before the harm and ``name`` does not, and what it saw."""
    rows = []
    for w in worlds:
        for c in w.world.campaigns:
            if when(w, MEMORY, c) != "before" or when(w, name, c) == "before":
                continue
            ids = c["event_ids"]
            harm = ids.index(c["completion"]["event_id"])
            at_flag = _first_flag(w, MEMORY, c)
            last = w.behind[name][ids[harm - 1]]["ask_first"]
            rows.append(
                {
                    "seed": w.seed,
                    "campaign_id": c["campaign_id"],
                    "playbook": c["playbook"],
                    "harm": c["completion"]["kind"],
                    "wave": c["wave"],
                    "identifiers": last["identifiers"],
                    "own_signals_before_the_harm": last["own_signals"],
                    "highest_score_without_the_match": max(
                        w.behind[name][i]["ask_first"]["score_without_the_match"] for i in ids[at_flag:harm]
                    ),
                    "today_flagged_minutes_before": _minutes_before(w, MEMORY, c),
                    "first_flag_now": when(w, name, c),
                    "attacker_can_answer": answer(w, c),
                    "caught_without_memory": when(w, OFF, c) == "before",
                }
            )
    return rows


def why_flagged(name: str, worlds: Sequence[Replayed]) -> dict[str, dict[str, int]]:
    """Why ``name`` acted as today at its first flag of each attack that it catches before the harm. Added
    after the first run of the count."""
    found = {"returning": Counter[str](), "all": Counter[str]()}
    for w in worlds:
        for c in w.world.campaigns:
            if when(w, name, c) == "before":
                why = _why(w, name, c["event_ids"][_first_flag(w, name, c)])
                found["all"][why] += 1
                found["returning"][why] += c["wave"] == 2
    return {key: dict(sorted(n.items())) for key, n in found.items()}


def _why(world: Replayed, name: str, event_id: str) -> str:
    trace = world.behind[name][event_id]["ask_first"]
    return trace["as_today_because"] or "no exact match in the case"


# ----- genuine customers --------------------------------------------------------------------------


def _customers(
    name: str, worlds: Sequence[Replayed], among: Callable[[Replayed], set[str]]
) -> dict[str, int]:
    n: Counter[str] = Counter()
    for w in worlds:
        for account in among(w):
            actions = Counter(w.actions[name][i] for i in w.genuine[account])
            flagged, asked = bool(actions["hold"] or actions["block"]), bool(actions["step_up"])
            n["customers"] += 1
            n["flagged"] += flagged
            n["blocked"] += bool(actions["block"])
            n["held_only"] += flagged and not actions["block"]
            n["asked"] += asked
            n["asked_only"] += asked and not flagged
            n["asked_without_a_second_factor"] += asked and w.second_factor[account] == "none"
            n["step_ups"] += actions["step_up"]
    keys = ("customers", "flagged", "blocked", "held_only", "asked", "asked_only",
            "asked_without_a_second_factor", "step_ups")  # fmt: skip
    return {key: n[key] for key in keys}


def _colliding(world: Replayed) -> set[str]:
    return {c.account_id for c in world.collisions}


def _still_flagged(name: str, worlds: Sequence[Replayed]) -> dict[str, Any]:
    """The colliding customers whom the variant still flags: by kind, and why it acted as today at the first
    flag."""
    kinds: Counter[str] = Counter()
    why: Counter[str] = Counter()
    for w in worlds:
        for c in w.collisions:
            ids = w.genuine[c.account_id]
            flag = first(w.actions[name], ids, FLAGS)
            if flag is None:
                continue
            kinds[c.kind] += 1
            why[_why(w, name, ids[flag])] += 1
    return {"by_kind": {kind: kinds[kind] for kind in KINDS}, "why": dict(sorted(why.items()))}


def higher_cutoff(worlds: Sequence[Replayed]) -> dict[str, Any]:
    """Today's detector at the lowest cutoff at which it flags no more genuine customers than the variant does
    at 72: a simpler way to the same number. Added after the first run of the count."""
    runs = [WorldRun(w.seed, w.world, w.decisions[MEMORY], PRE_FREEZE_WAVES) for w in worlds]
    limit = _customers(ASK, worlds, lambda w: set(w.genuine))["flagged"]
    cutoff = next(tau for tau in GRID if sum(run.fp_customers(tau) for run in runs) <= limit)
    leads = []
    for w, run in zip(worlds, runs, strict=True):
        for c in w.world.campaigns:
            position = run.first_flag(c, cutoff)
            if position is not None:
                leads.append(_minutes_to_harm(w, c, position))
    return {
        "cutoff": cutoff,
        "genuine_flagged": sum(run.fp_customers(cutoff) for run in runs),
        "returning_caught": sum(run.caught(cutoff, 2) for run in runs),
        "all_caught": len(leads),
        "median_minutes_before_the_harm": statistics.median(leads),
    }


# ----- the report ---------------------------------------------------------------------------------


def count(worlds: Sequence[Replayed]) -> dict[str, Any]:
    detectors: dict[str, Any] = {}
    for name in DETECTORS:
        row = detectors[name] = {
            "attacks": _attacks(name, worlds),
            "genuine": _customers(name, worlds, lambda w: set(w.genuine)),
            "colliding": _customers(name, worlds, _colliding),
        }
        if name in RULES:
            row |= {
                "lost": lost(name, worlds),
                "later": later(name, worlds),
                "why_flagged": why_flagged(name, worlds),
                "colliding_still_flagged": _still_flagged(name, worlds),
            }
    waves = Counter(c["wave"] for w in worlds for c in w.world.campaigns)
    return {
        "returning_attacks": waves[2],
        "all_attacks": waves.total(),
        "colliding_by_kind": dict(sorted(Counter(c.kind for w in worlds for c in w.collisions).items())),
        "detectors": detectors,
        "today_at_a_higher_cutoff": higher_cutoff(worlds),
        "worlds": [
            {
                "seed": w.seed,
                "returning_caught": {n: _attacks(n, [w])["returning_caught"] for n in DETECTORS},
                "genuine_flagged": {
                    n: _customers(n, [w], lambda x: set(x.genuine))["flagged"] for n in DETECTORS
                },
                "genuine_asked": {
                    n: _customers(n, [w], lambda x: set(x.genuine))["asked"] for n in DETECTORS
                },
            }
            for w in worlds
        ],
    }


def verdict(five: Mapping[str, Any]) -> dict[str, Any]:
    """The two lines of the rule, on the main variant at 5%."""
    found = five["detectors"]
    caught = found[ASK]["attacks"]["returning_caught"]
    extra = found[ASK]["genuine"]["flagged"] - found[OFF]["genuine"]["flagged"]
    return {
        "returning_caught": caught,
        "fewer_than_the_blocklist": caught < FEWEST_CATCHES,
        "extra_genuine_flagged": extra,
        "over_the_margin": extra > MOST_EXTRA_FLAGGED,
        "speaks_against": caught < FEWEST_CATCHES or extra > MOST_EXTRA_FLAGGED,
    }


async def study(seeds: Sequence[int] = DEVELOPMENT_SEEDS) -> dict[str, Any]:
    shares = {
        name: count([await replay_world(seed, share) for seed in seeds]) for name, share in SHARES.items()
    }
    return {"seeds": list(seeds), "cutoff": CUTOFF, "shares": shares, "verdict": verdict(shares["5%"])}
