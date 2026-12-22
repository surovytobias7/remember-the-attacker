"""How well live Meko's pattern search did, next to retrieval hit@3 (``rta agreement``,
docs/agreement.md): descriptive measures that can fail, fixed before any live run of the replication.

The protocol's hit@3 asks whether FakeMeko's top 3 holds what live Meko's run accepted. In these
worlds the analyst confirms three patterns and the search asks for three, and FakeMeko's context search
has no score floor. It returns every stored pattern on every search, so hit@3 is 1 whatever live Meko
does. The measures here turn the question round. What FakeMeko returned is what was **stored**, and
the stored patterns that code accepted there are the ones a search **should** bring back. Live Meko is
then asked, on the same case updates:

- ``returned``: did the search return every stored pattern? (It has a slot for each.)
- ``accepted``: of the updates for which code accepts a stored pattern, on how many did live Meko
  bring back all of those patterns, and at least one? One is enough for the score: a case with two
  accepted patterns scores as one with one.
- ``rank``: where more than one pattern was stored, was the first pattern an accepted one, on live
  Meko and on FakeMeko, next to what a random order would give; and did live Meko put each accepted
  pattern at FakeMeko's rank?
- ``first_found``: for each pattern, how many searches after it was stored live Meko first returned it.

They are computed from the two runs' traces only, and like hit@3 they are no test. They need at most
``RECALL_LIMIT`` patterns in the run. When FakeMeko's searches return more different ones, what one of them
returned is no longer all that was stored, and the report says so instead (``defined`` is False). A stored
pattern that FakeMeko never returned would go unnoticed, but every world of the study confirms three.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from fractions import Fraction
from typing import Any

from rta.detect.memory import RECALL_LIMIT

PATTERNS_PACK = "patterns"
MISSING = "missing"


def _returned(trace: Mapping[str, Any]) -> list[str | None]:
    """The pattern ids an update's search returned, in Meko's order (None: a row that names none)."""
    found = [m for m in trace["memories_used"] if m.get("pack") == PATTERNS_PACK][:RECALL_LIMIT]
    return [m["pattern_id"] if isinstance(m.get("pattern_id"), str) else None for m in found]


def _accepted(trace: Mapping[str, Any]) -> list[str]:
    """Those of them that code accepted, best rank first."""
    rows = [m for m in trace["memories_used"] if m.get("pack") == PATTERNS_PACK][:RECALL_LIMIT]
    ids = [m.get("pattern_id") for m in rows if m.get("verified") is True]
    return [p for p in ids if isinstance(p, str)]


def live_retrieval(
    fake_traces: Sequence[Mapping[str, Any]], live_traces: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """The measures of the module docstring. ``fake_traces`` and ``live_traces`` are the case updates of
    the same arm's runs of one world, in replay order; an update that live Meko's run does not have
    counts as a search that returned nothing."""
    live = {t["event_id"]: _returned(t) for t in live_traces}
    searches = [
        (stored, _accepted(t), live.get(t["event_id"], []))
        for t in fake_traces
        if (stored := [p for p in _returned(t) if p is not None])
    ]
    known = list(dict.fromkeys(p for stored, _, _ in searches for p in stored))
    if len(known) > RECALL_LIMIT:
        return {"defined": False, "patterns": len(known)}
    wanted = [(accepted, got) for _, accepted, got in searches if accepted]
    # With one stored pattern there is no order to get wrong.
    ordered = [(stored, accepted, got) for stored, accepted, got in searches if accepted and len(stored) > 1]
    ranks = Counter(
        (stored.index(p) + 1, got.index(p) + 1 if p in got else MISSING)
        for stored, accepted, got in ordered
        for p in accepted
    )
    return {
        "defined": True,
        "patterns": len(known),
        "returned": {
            "searches": len(searches),
            "all_stored_patterns": sum(set(stored) <= set(got) for stored, _, got in searches),
            "stored": sum(len(stored) for stored, _, _ in searches),
            "stored_and_returned": sum(len(set(stored) & set(got)) for stored, _, got in searches),
        },
        "accepted": {
            "searches": len(wanted),
            "all_found": sum(set(accepted) <= set(got) for accepted, got in wanted),
            "one_found": sum(bool(set(accepted) & set(got)) for accepted, got in wanted),
        },
        "rank": {
            "searches": len(ordered),
            "live_first_is_accepted": sum(bool(got) and got[0] in accepted for _, accepted, got in ordered),
            "fake_first_is_accepted": sum(stored[0] in accepted for stored, accepted, _ in ordered),
            "random_order_would_give": round(
                float(sum(Fraction(len(accepted), len(stored)) for stored, accepted, _ in ordered)), 1
            ),
            "accepted_patterns": sum(ranks.values()),
            "at_the_same_rank": sum(n for (fake, other), n in ranks.items() if fake == other),
            # "FakeMeko's rank/live Meko's rank"
            "ranks": {f"{a}/{b}": n for (a, b), n in sorted(ranks.items(), key=lambda kv: str(kv[0]))},
        },
        "first_found": [_first_found(p, searches) for p in known],
    }


def _first_found(
    pattern: str, searches: Sequence[tuple[list[str], list[str], list[str | None]]]
) -> dict[str, Any]:
    """How many searches after the first one that could return ``pattern`` live Meko returned it: 0 is
    that search itself, None is never."""
    since = [got for stored, _, got in searches if pattern in stored]
    after = next((i for i, got in enumerate(since) if pattern in got), None)
    return {"pattern_id": pattern, "searches": len(since), "found_after": after}


def _of(n: int, total: int) -> str:
    return f"{n} of {total}" + (f" ({n / total:.3f})" if total else "")


def render_live_retrieval(r: Mapping[str, Any]) -> list[str]:
    """The report's lines."""
    head = "live Meko's pattern search (hit@3 cannot fail: FakeMeko returns every stored pattern)"
    if not r["defined"]:
        return [
            f"live Meko's pattern search: not measured, it asks for fewer than the {r['patterns']} patterns"
        ]
    if not r["patterns"]:
        return ["live Meko's pattern search: nothing to measure, no search with a stored pattern"]
    back, accepted, rank = r["returned"], r["accepted"], r["rank"]
    late = ", ".join(
        f"{p['pattern_id']} " + ("never" if p["found_after"] is None else f"after {p['found_after']}")
        for p in r["first_found"]
    )
    return [
        f"{head}:",
        f"  every stored pattern returned: {_of(back['all_stored_patterns'], back['searches'])} searches;"
        f" {_of(back['stored_and_returned'], back['stored'])} patterns",
        f"  the patterns code accepts: all returned in {_of(accepted['all_found'], accepted['searches'])}"
        f" searches, at least one in {_of(accepted['one_found'], accepted['searches'])}",
        f"  an accepted pattern first: live {_of(rank['live_first_is_accepted'], rank['searches'])},"
        f" FakeMeko {_of(rank['fake_first_is_accepted'], rank['searches'])},"
        f" a random order {rank['random_order_would_give']}",
        f"  accepted patterns at FakeMeko's rank: {_of(rank['at_the_same_rank'], rank['accepted_patterns'])}"
        f" (FakeMeko's rank/live's: {', '.join(f'{k} {n}' for k, n in rank['ranks'].items()) or 'none'})",
        f"  searches until a stored pattern first came back: {late}",
    ]
