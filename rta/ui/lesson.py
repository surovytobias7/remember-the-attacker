"""The lesson: the viewer is the analyst, confirms an earlier attack, and sees what the detector does with it.

Pure Python, like ``rta.ui.data``: no Streamlit or Plotly import. One button leads through three states of
the page, beside the title at first and then beside the line under it:

1. **As it opens**: every confirmation is there. ``TEACH`` takes away the one that the chosen example
   matched and shows that example.
2. **Not confirmed**: the what-if replay of ``rta.ui.whatif``. A line says which earlier attack nobody told
   the detector of, and ``confirm_label`` is the button. The sidebar's switches lead to the same state, for
   any confirmation or several.
3. **Confirmed**: the replay with every confirmation again, the one the page opens with, and what the
   confirmation changed. ``AGAIN`` goes back to state 2.

**Nothing is computed for effect.** Both sides are whole replays of the same events. What the analyst
confirms is a feed item: its events and its time. The outcomes are the evaluator's view, and marked so.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from rta.detect.feed import FeedItem
from rta.ui import data as D
from rta.ui import verdict as V
from rta.ui import whatif as W

TEACH = "Teach the detector yourself"
AGAIN = "Start again"
TRANSFERS = ("instant_transfer", "sepa_transfer")


def invitation(show: D.Showcase) -> str:
    """The help of the first button: what it does."""
    return (
        f"Memory on matched the chosen example to an earlier attack that an analyst had confirmed "
        f"({show.feed_id}). Start without that confirmation: the world is replayed in a few seconds. Then "
        "confirm the attack yourself and see what changes. The switches in the sidebar do the same for any "
        "confirmation."
    )


def confirm_label(items: Sequence[FeedItem]) -> str:
    return "Confirm this attack" if len(items) == 1 else f"Confirm these {len(items)} attacks"


def _events(world: D.World, item: FeedItem) -> list[Mapping[str, Any]]:
    return [world.event_by_id[e] for e in item.event_ids]


def _day(when: datetime) -> str:
    return f"{when:%a} {when.day} {when:%b}"


def earlier_attack(world: D.World, item: FeedItem) -> str:
    """The attack behind a feed item, from its own events: whose account, the day of its first event (a
    transfer can fall on the next one), its steps and the money transferred."""
    events = _events(world, item)
    whose = " and ".join(dict.fromkeys(e["account_id"] for e in events))
    day, steps = _day(D.parse_ts(events[0]["ts"])), D.plural(len(events), "step")
    moved = sum(e["payload"]["amount_eur"] for e in events if e["event_type"] in TRANSFERS)
    money = f"€{moved:,.0f} transferred" if moved else "no transfer"
    return f"An attack on customer {whose} began on {day} ({steps}, {money})"


def before(wi: W.WhatIf) -> str:
    """What the analyst knows and the detector does not."""
    world = wi.base.world
    you = "**You are the analyst.**"
    if len(wi.withheld) == 1:
        return (
            f"{you} {earlier_attack(world, wi.withheld[0])}, and nobody told the detector. Confirm it "
            "and watch the result."
        )
    named = W.and_words([f"{f.feed_id} (customer {_events(world, f)[0]['account_id']})" for f in wi.withheld])
    return (
        f"{you} Nobody told the detector of {len(wi.withheld)} earlier attacks: {named}. Confirm them "
        "and watch the result."
    )


def _then(line: str) -> str:
    return line[:1].lower() + line[1:]


def after(wi: W.WhatIf, campaign: D.Campaign) -> str:
    """What the confirmation changed for the attack in the chart (evaluator's view)."""
    one = len(wi.withheld) == 1
    yours, it = ("your confirmation", "it") if one else ("your confirmations", "them")
    was, now = (_then(V.outcome_line(d, D.ON, campaign)) for d in (wi.demo, wi.base))
    if was == now:
        result = f"The attack in the chart: {now}, with {yours} and without {it}"
    else:
        result = f"Without {yours}, the attack in the chart: {was}. With {it}: {now}"
    return f"**You taught the detector.** {result} (evaluator's view)."


def caveat(demo: D.Demo) -> str:
    """What the page is, while the line under the title has given its place to :func:`after`."""
    return (
        f"**One chosen example, not a result** (synthetic world {demo.seed}): rules agents on FakeMeko; "
        "wave 3 not shown."
    )


def evidence_title(item: FeedItem) -> str:
    return f"The earlier attack, event by event ({item.feed_id})"


def evidence(world: D.World, item: FeedItem) -> list[dict[str, str]]:
    """The events that the analyst confirms, as the detector saw them."""
    return [
        {
            "Time (UTC)": D.fmt_ts(D.parse_ts(e["ts"])),
            "Channel": e["channel"],
            "What happened": D.describe_event(e),
        }
        for e in _events(world, item)
    ]
