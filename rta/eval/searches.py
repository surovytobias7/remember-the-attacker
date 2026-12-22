"""What arm C's memory searches had to choose from: did they return everything there was?

Every case update of arm C with a signal in its window searches its memory twice (``SharedMemory.recall``):
the patterns datapack for confirmed patterns, and the signals datapack for the signals of other cases. A
search returns a fixed number of memories at most, best first; the one for signals also drops those below
a lowest score. When it returns everything that is stored, its ranking decides nothing about what the code
gets to verify. This module counts how often that was so, from a run's traces:

- **patterns**: the updates whose search returned at least one confirmed pattern. A search is
  ``complete`` when it returned every pattern confirmed by then: the analyst feed's campaigns that were
  delivered before the update (``Pipeline._deliver_feed``). FakeMeko's pattern search has no lowest score,
  so with a pattern stored it always returns one; a search that returned none is not counted.
- **signals**: the updates whose search returned at least one signal of another case. A search is
  ``complete`` when it returned every signal that other cases had stored by then (the
  ``memories_written`` of the earlier updates). A case's own signals are left out on both sides: the
  detector drops them from what a search returned, and the trace does not show them. An update whose
  search returned only those, or nothing, is not counted, so the count understates how often signals were
  left out. The trace does not say why one was: a better-ranked hit (also one of the case's own), the
  search's limit or its lowest score.

Next to it, how many of the returned memories the code accepted (``verified``), how many there were to
choose from, and how many a world held at its end. It is a description: no test, no p-value, and nothing
about how good a ranking is.

An update on an event of a withheld wave is left out, and so are the signals stored on one
(``rta.detect.score.shown_world``). A trace that names a memory which its run did not have by then is
refused (``TraceError``).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import median_low
from typing import Any

from rta.detect.features import epoch
from rta.detect.feed import feed_from_campaigns
from rta.detect.score import shown_world
from rta.eval.evidence import TraceError
from rta.world import WorldData

ARM = "C"
PACKS = ("patterns", "signals")
LABELS = {"patterns": "Confirmed patterns", "signals": "Signals of other cases"}


@dataclass(frozen=True)
class Search:
    """One search that returned something."""

    stored: int  # the memories it could have returned
    returned: int
    accepted: int  # of the returned ones, those that the code verified


@dataclass(frozen=True)
class Searches:
    """One run's searches in one datapack."""

    made: tuple[Search, ...]
    held: int  # the memories the world held at its end


def of_run(
    world: WorldData, traces: Sequence[Mapping[str, Any]], waves: frozenset[int]
) -> dict[str, Searches]:
    """The searches of one arm C run of ``world``, by datapack."""
    shown = {e["event_id"] for e in shown_world(world, waves).events}
    feed = feed_from_campaigns(world.campaigns)
    made: dict[str, list[Search]] = {pack: [] for pack in PACKS}
    case_of: dict[str, str] = {}  # signal memory id -> the case that stored it
    hidden: set[str] = set()  # the signals stored on an event of a withheld wave
    per_case: Counter[str] = Counter()  # the shown signals each case has stored so far
    for trace in traces:
        case, event = trace["case_id"], trace["event_id"]
        hits: dict[str, dict[str, bool]] = {pack: {} for pack in PACKS}
        for memory in trace["memories_used"]:
            key = memory["pattern_id"] if memory["pack"] == "patterns" else memory["memory_id"]
            hits[memory["pack"]][key] = memory["verified"]
        confirmed = {
            f"pattern-{i}" for i, item in enumerate(feed, start=1) if item.confirmed_at < epoch(trace["ts"])
        }
        if not hits["patterns"].keys() <= confirmed or any(
            case_of.get(i, case) == case for i in hits["signals"]
        ):
            raise TraceError(f"the trace of {event} names a memory that its run did not have by then")
        signals = {i: ok for i, ok in hits["signals"].items() if i not in hidden}
        others = sum(per_case.values()) - per_case[case]
        if event in shown:
            for pack, found, stored in (
                ("patterns", hits["patterns"], len(confirmed)),
                ("signals", signals, others),
            ):
                if found:
                    made[pack].append(Search(stored, len(found), sum(found.values())))
        for memory_id in trace["memories_written"]:
            case_of[memory_id] = case
            if event in shown:
                per_case[case] += 1
            else:
                hidden.add(memory_id)
    return {
        "patterns": Searches(tuple(made["patterns"]), len(feed)),
        "signals": Searches(tuple(made["signals"]), sum(per_case.values())),
    }


def describe(by_arm: Mapping[str, Mapping[str, Any]]) -> dict[str, Any] | None:
    """Arm C's searches over all worlds; None without the arm or without its traces."""
    worlds = by_arm[ARM]["worlds"] if ARM in by_arm else []
    if not worlds or any(run.searches is None for run in worlds):
        return None

    def total(runs: Sequence[Searches]) -> dict[str, Any]:
        made = [search for run in runs for search in run.made]
        return {
            "updates": len(made),
            "complete": sum(s.returned == s.stored for s in made),
            "returned": sum(s.returned for s in made),
            "accepted": sum(s.accepted for s in made),
            "median_stored": median_low(s.stored for s in made) if made else 0,
            "most_returned": max((s.returned for s in made), default=0),
            "most_held": max(run.held for run in runs),
        }

    return {"arm": ARM, **{pack: total([run.searches[pack] for run in worlds]) for pack in PACKS}}


def render(report: Mapping[str, Any], stamp: str) -> list[str]:
    """The section of ``eval.md``, with the version ``stamp`` under its table."""
    d = report["descriptive"].get("memory_searches")
    if d is None:
        return []
    withheld = "" if 3 in report["waves_shown"] else " The events of wave 3, which is withheld, are left out."
    return [
        "",
        f"## What arm {ARM}'s memory searches had to choose from (no test)",
        "",
        "Case updates whose search returned at least one memory, and on how many of them it returned every"
        " memory that was stored by then. On the others it left something out." + withheld,
        "",
        "| Memories | Updates | Returned all | Returned | Accepted by code | Stored by then (median)"
        " | Most returned at once | Most in one world |",
        "|---|---|---|---|---|---|---|---|",
        *(
            f"| {LABELS[pack]} | "
            + " | ".join(
                str(d[pack][key])
                for key in (
                    "updates", "complete", "returned", "accepted", "median_stored", "most_returned",
                    "most_held",
                )
            )
            + " |"
            for pack in PACKS
        ),
        "",
        stamp,
    ]  # fmt: skip
