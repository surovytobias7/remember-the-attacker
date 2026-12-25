"""The demo's tab "Why Meko?", a second detector: a layout over ``rta.ui.two_detectors``' view models.

One screen in three steps, each with its one button in the same place: detector A has stopped; detector B met
an attack, without Meko and with it; somebody planted a forged pattern. The replays run when the viewer asks
for them (about a second each), so the page opens as fast as without this tab.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from rta.ui import data as D
from rta.ui import lesson as L
from rta.ui import two_detectors as T
from rta.ui import verdict as V

try:
    import streamlit as st
except ModuleNotFoundError:  # the ui extra is missing: the module imports, but cannot run
    st = None  # type: ignore[assignment]

Chart = Callable[[T.Meeting, T.Example], Any]  # draws the attack's two lines, as for the demo's main attack
Pill = Callable[[str, str], str]  # a name in its colour
Colors = tuple[str, str, str]  # of B without Meko, B with Meko and the control
RESULTS = {"allow": "Allowed", "step_up": "Step-up", "hold": "Held", "block": "Blocked"}
STEP = "second-step"  # (world, 1 to 3) in the session: another world starts at 1


def get_meeting(seed: int, _base: D.Demo, _show: D.Showcase | None) -> T.Meeting:
    return asyncio.run(T.meet(_base, _show))


def get_forged(seed: int, kind: str, _meeting: T.Meeting) -> T.Forged | None:
    whose = T.target(_meeting)
    return None if whose is None else asyncio.run(T.forge(_meeting, whose, kind))


def go(seed: int, step: int) -> None:
    st.session_state[STEP] = (seed, step)


def second_tab(
    base: D.Demo,
    show: D.Showcase | None,
    chart: Chart,
    pill: Pill,
    colors: Colors,
) -> None:
    """The tab for ``base``'s world, whose main attack is ``show``."""
    seed = base.seed
    at, step = st.session_state.get(STEP, (seed, 1))
    if at != seed:
        step = 1
        go(seed, step)  # forgets the other world's step, so coming back to it starts at 1 too
    cached = {"show_spinner": False, "max_entries": 40}
    meeting = forged = None
    if step > 1:
        with st.spinner("Detector B replays what comes after…"):
            meeting = st.cache_resource(**cached)(get_meeting)(seed, base, show)
    players(base, step)
    action = st.container()
    if step == 3 and meeting is not None:
        kind = st.session_state.get("second-forgery") or T.NOBODY
        with st.spinner("Both detectors run again, with the forged pattern in Meko…"):
            forged = st.cache_resource(**cached)(get_forged)(seed, kind, meeting)
    with action:
        act(seed, step, meeting, forged)
    if meeting is None:
        learned(base)
    elif step == 2:
        meet(meeting, chart, pill, colors)
    elif forged is not None:
        forgery(forged, pill, colors)
    if step != 2 or meeting is None or meeting.example is None:  # else under the chart, where there is room
        st.caption(T.BESIDE_A_LIST)
    folds(meeting)


def players(base: D.Demo, step: int) -> None:
    columns = st.columns(3)
    for n, (name, text) in enumerate(T.players(base, forged=step == 3)):
        with columns[n].container(border=True, key=f"second-player-{n}"):
            st.markdown(f"**{name}**  \n{text}")


def act(seed: int, step: int, meeting: T.Meeting | None, forged: T.Forged | None) -> None:
    """What the viewer sees now in one sentence, and the one button that goes on."""
    with st.container(key="second-action"):
        text, button = st.columns([4, 1.2], vertical_alignment="center")
    if meeting is None:
        text.info(T.opening())
        button.button(T.START, key="second-start", type="primary", on_click=go, args=(seed, 2))
    elif step == 2:
        text.success(T.met(meeting)) if meeting.example else text.info(T.met(meeting))
        if T.target(meeting) is not None:
            button.button(T.PLANT, key="second-plant", type="primary", on_click=go, args=(seed, 3))
    else:
        text.success(T.rejected(forged)) if forged else text.info(T.NEVER_BACK)
        button.button(T.AGAIN, key="second-again", on_click=go, args=(seed, 1))


def learned(base: D.Demo) -> None:
    """What A knows: the confirmed attacks."""
    attacks = [f"- {item.feed_id}: {L.earlier_attack(base.world, item)}." for item in base.world.feed]
    st.markdown("\n".join(["**What the analyst confirmed while detector A was running**\n", *attacks]))


def verdict(name: str, color: str, mark: str, result: str, more: str, pill: Pill) -> str:
    return (
        f'<div>{pill(name, color)}<span class="rta-mark">{mark}</span>'
        f'<div class="rta-verdict">{result}</div><div class="rta-step-ups">{more}</div></div>'
    )


def meet(
    meeting: T.Meeting,
    chart: Chart,
    pill: Pill,
    colors: Colors,
) -> None:
    example = meeting.example
    if example is None:
        return
    sides = ((T.WITHOUT, D.OFF, colors[0]), (T.WITH, D.ON, colors[1]))
    for col, (name, arm, color) in zip(st.columns(2), sides, strict=True):
        result = V.outcome_line(meeting.demo, arm, example.campaign)
        more = T.moment(meeting, arm, example)
        col.markdown(verdict(name, color, "evaluator's view", result, more, pill), unsafe_allow_html=True)
    left, right = st.columns([3, 2], gap="medium")
    left.plotly_chart(
        chart(meeting, example), width="stretch", config={"displaylogo": False}, key="second-chart"
    )
    left.caption(T.BESIDE_A_LIST)
    shown = sum(s.followed for s in example.steps)
    steps = "".join(
        f'<div class="{"" if seen else "rta-unseen"}">{"✓" if seen else "○"} {line}</div>'
        for seen, line in T.step_lines(example)
    )
    right.container(border=True, key="second-recalled").markdown(
        f"**What B got from Meko at step {example.flag.index}**  \n"
        f"✓ **{example.accepted.name}**, an attack that A learned  \n"
        "✓ **Signature checked:** signed by A  \n"
        f"✓ **Steps matched:** {shown} of its {len(example.steps)}, in order\n"
        f'<div class="rta-steps">{steps}<div class="rta-unseen">{T.others(example)}</div></div>',
        unsafe_allow_html=True,
    )


def forgery(forged: T.Forged, pill: Pill, colors: Colors) -> None:
    left, right = st.columns([2, 3], gap="medium")
    with left.container(border=True):
        st.segmented_control(
            "The forged pattern",
            list(T.FORGERIES),
            default=forged.kind,
            format_func=T.FORGERIES.get,
            key="second-forgery",
            required=True,
        )
        st.markdown(T.trick(forged))
    with right:
        sides = (
            (T.WITH, colors[1], forged.action, forged.score, T.same(forged)),
            ("If B had believed it", colors[2], forged.believed_action, forged.believed, T.CONTROL),
        )
        for col, (name, color, action, score, more) in zip(st.columns(2), sides, strict=True):
            result = f"{RESULTS[action]}, score {score}"
            col.markdown(verdict(name, color, "", result, more, pill), unsafe_allow_html=True)
        st.table(
            [
                {
                    "Came back from Meko": r.name,
                    "Signature": r.signature,
                    "What B did": f"{'✓ accepted' if r.accepted else '✗ rejected'}: {r.verdict}",
                    "In the trace": f"`{r.trace}`" if r.trace else "",
                }
                for r in forged.returned
            ],
            hide_header=False,
        )
    st.markdown(T.unchanged(forged))


def folds(meeting: T.Meeting | None) -> None:
    with st.expander("How this example was chosen, and what speaks against it"):
        st.markdown(T.chosen(meeting))
        st.markdown(T.COUNTS)
        st.markdown("\n".join(f"- {line}" for line in T.LIMITS))
        st.caption(
            "The count and its rule: docs/second-detector.md. How a pattern is signed: docs/shared-memory.md."
        )
    if meeting is not None and meeting.example is not None:
        with st.expander("What detector A signed, word for word"):
            st.code(meeting.example.signed, language="json", wrap_lines=True)
            st.caption(T.SIGNED)
