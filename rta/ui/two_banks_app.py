"""The demo's tab "Two banks": a layout over ``rta.ui.two_banks``' view models.

One screen in four steps: nothing has run; the mistake stands; it is withdrawn, the screen lists whom it
touched, and the viewer decides one case; the attack is confirmed. The one button that goes on is always in
the same place, but where the viewer decides there are three. The replays run when the viewer starts them, so
the page opens as fast as without this tab.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from rta.detect.exchange_story import BANKS
from rta.detect.exchange_world import A, B
from rta.ui import two_banks as T

try:
    import plotly.graph_objects as go
    import streamlit as st
except ModuleNotFoundError:  # the ui extra is missing: the module imports, but cannot run
    go = st = None  # type: ignore[assignment]

Pill = Callable[[str, str], str]  # a name in its colour
Colors = tuple[str, str, str]  # without, with, and the control in which the mistake stands
STEP = "banks-step"  # 1 to 4 in the session
CHOICE = "banks-choice"  # what the viewer decided at step 3; None until then
WIDE, HIGH = 0.8, 0.74  # a box in the picture, in the picture's own units
LINES = {  # a box's line, its colour and its fill
    "valid": ("solid", "#00886d", "#effaf6"),
    "mistake": ("solid", "#dc3c3d", "#fdf1f1"),
    "withdrawn": ("dash", "#dc3c3d", "#fdf1f1"),
    "open": ("dot", "#666666", "#ffffff"),
}
MARKS = {"valid": "signed", "mistake": "signed", "withdrawn": "withdrawn", "open": "not confirmed yet"}


def step_to(step: int) -> None:
    st.session_state[STEP] = step
    if step < 3:
        st.session_state[CHOICE] = None


def choose(choice: str) -> None:
    st.session_state[CHOICE] = choice


def banks_tab(pill: Pill, colors: Colors, layout: Callable[..., Any]) -> None:
    step = st.session_state.get(STEP, 1)
    told = None
    if step > 1:
        with st.spinner("Both detectors replay the same events…"):
            told = T.tell()
    one = T.decided(st.session_state[CHOICE]) if step == 3 and st.session_state.get(CHOICE) else None
    act(step, told, one)
    if told is None:
        kept_apart()
        st.markdown("\n".join(f"- {line}" for line in T.HOW))
        return
    if step == 3:
        if one is not None:
            life(one)
        review(told, pill, colors, layout, folded=one is not None)
    else:
        if step == 4:
            results(T.attack_sides(told), pill, colors[:2])
        lineage(told, step, layout)
    if step == 4:
        with st.expander(T.CHAIN):
            st.table(T.trace_rows(told))
            st.caption(T.TRACE)
    with st.expander("How this example was chosen, and what speaks against it"):
        st.markdown("\n".join(f"- {line}" for line in T.LIMITS))
        st.caption("The rule, the count and what is not covered: docs/exchange.md. The same story in two"
                   " processes: `uv run rta exchange`.")  # fmt: skip


def act(step: int, told: T.Told | None, one: T.Finished | None) -> None:
    """What has happened, in a few sentences, and the one button that goes on, or the three that decide."""
    with st.container(key="banks-action"):
        if told is not None and step == 3 and one is None:
            st.warning(T.taken_back(told))
            for col, (choice, label) in zip(st.columns(3), T.choices(told).items(), strict=True):
                col.button(label, key=f"banks-{choice}", on_click=choose, args=(choice,), width="stretch")
            return
        text, button = st.columns([4, 1.2], vertical_alignment="center")
    if told is None:
        text.info(T.opening())
        label, to = T.START, 2
    elif step == 2:
        text.warning(T.ran(told))
        label, to = T.WITHDRAW, 3
    elif one is not None:
        text.success(T.finished(told, one))
        label, to = T.CONFIRM, 4
    else:
        text.success(T.stopped(told))
        label, to = T.AGAIN, 1
    kind = "secondary" if to == 1 else "primary"
    button.button(label, key=f"banks-go-{to}", type=kind, on_click=step_to, args=(to,))


def kept_apart() -> None:
    """What each bank keeps for itself in Meko, and between them what both share."""
    for col, (title, what) in zip(st.columns([1, 1.15, 1]), T.KEEPS, strict=True):
        with col.container(border=True, height="stretch"):
            st.markdown(f"**{title}**")
            st.markdown(what)
    st.caption(T.PARTS)


def life(one: T.Finished) -> None:
    """Who taught the detector, whom it blocked, who took the lesson back, and who decided what now."""
    st.markdown(f"**{T.LIFE}**")
    for n, (col, link) in enumerate(zip(st.columns(4), one.chain, strict=True), 1):
        with col.container(border=True, height="stretch"):
            st.markdown(f"**{n}. {link.who}** {link.did}")
            ids = " · ".join(f'<span style="white-space: nowrap">{i}</span>' for i in (link.when, *link.ids))
            st.caption(ids, unsafe_allow_html=True)
    st.caption(T.life_note(one))


def review(
    told: T.Told, pill: Pill, colors: Colors, layout: Callable[..., Any], *, folded: bool = False
) -> None:
    """Whom the mistake touched, and the rest of what the withdrawal changed in folds."""
    with st.expander(T.LISTED) if folded else st.container():
        if not folded:
            st.markdown(f"**{T.TOUCHED}**")
        st.table(T.review_rows(told), hide_header=False)
        st.caption(T.review_note(told))
    with st.expander(T.INDIRECT):
        st.markdown("\n".join(f"- {line}" for line in T.indirect(told)))
    with st.expander(T.REFUSALS):
        st.markdown("\n".join(f"- {line}" for line in T.refusals(told)))
        results(T.mistake_sides(told), pill, (colors[2], colors[1]))
        lineage(told, 3, layout)


def lineage(told: T.Told, step: int, layout: Callable[..., Any]) -> None:
    st.plotly_chart(
        picture(T.boxes(told, step), layout), width="stretch",
        config={"displayModeBar": False, "staticPlot": True}, key="banks-picture",
    )  # fmt: skip
    st.caption(T.picture_note(told, step))


def results(sides: tuple[T.Side, T.Side], pill: Pill, colors: tuple[str, str]) -> None:
    """The result of the viewer's last choice, beside the replay in which it was not made."""
    for col, side, color in zip(st.columns(2), sides, colors, strict=True):
        col.markdown(
            f'<div>{pill(side.name, color)}<span class="rta-mark">evaluator\'s view</span>'
            f'<div class="rta-verdict">{side.result}</div><div class="rta-step-ups">{side.more}</div></div>',
            unsafe_allow_html=True,
        )


def picture(boxes: list[T.Box], layout: Callable[..., Any]) -> Any:
    """The lineage: a box for each signed pattern, in the row of its bank and in the order of time."""
    fig = go.Figure()
    at = {}
    for n, box in enumerate(boxes):
        at[box.name] = (n, 1 if box.bank == A else 0)
    for box in boxes:
        x, y = at[box.name]
        for parent in box.parents:
            _arrow(fig, at[parent], (x, y))
    for box in boxes:
        x, y = at[box.name]
        dash, color, fill = LINES[box.state]
        fig.add_shape(
            type="rect", x0=x - WIDE / 2, x1=x + WIDE / 2, y0=y - HIGH / 2, y1=y + HIGH / 2,
            line={"color": color, "width": 2, "dash": dash}, fillcolor=fill,
        )  # fmt: skip
        title = f"<s>{box.name}</s>" if box.state == "withdrawn" else box.name
        fig.add_annotation(
            x=x, y=y, showarrow=False, align="center", font={"size": 13},
            text="<br>".join([f"<b>{title}</b>", *box.lines, f"<b>{MARKS[box.state]}</b>"]),
        )  # fmt: skip
    for name, y in ((A, 1), (B, 0)):
        fig.add_annotation(
            x=-0.47, y=y, text=f"<b>{BANKS[name]}</b>", showarrow=False, xanchor="right", font={"size": 14}
        )
    layout(fig, height=205)
    fig.update_xaxes(visible=False, range=[-0.8, 3.45])
    fig.update_yaxes(visible=False, range=[-0.45, 1.45])
    return fig.update_layout(margin={"l": 0, "r": 0, "t": 0, "b": 0})


def _arrow(fig: Any, start: tuple[int, int], end: tuple[int, int]) -> None:
    """From a box's edge to another's: along the row, or from the top or bottom to the other row."""
    (x0, y0), (x1, y1) = start, end
    if y0 == y1:
        tail, head = (x0 + WIDE / 2, y0), (x1 - WIDE / 2, y1)
    else:
        up = 1 if y1 > y0 else -1
        tail, head = (x0 + WIDE / 4, y0 + up * HIGH / 2), (x1 - WIDE / 4, y1 - up * HIGH / 2)
    fig.add_annotation(
        x=head[0], y=head[1], ax=tail[0], ay=tail[1], xref="x", yref="y", axref="x", ayref="y",
        text="", showarrow=True, arrowhead=2, arrowwidth=2, arrowcolor="#666666",
    )  # fmt: skip
