"""The demo UI: ``uv run --extra ui rta demo``, or the app alone with
``uv run --extra ui streamlit run rta/ui/app.py --server.showEmailPrompt false``.

A thin layout over ``rta.ui.data``: every number and sentence shown comes from a view model there.
Arguments after ``--``: ``--runs <dir>`` (default data/generated/demo) and ``--seed <100-119>``
(default ``rta.ui.data.DEFAULT_SEED``). ``?world=<100-119>`` in the page's address opens that world, and
``?tab=<name>`` that tab, also one of the tabs in "More".
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from rta.detect.pipeline import STEP_UP_AT
from rta.detect.run import DEVELOPMENT_SEEDS
from rta.ui import data as D
from rta.ui import guide as G
from rta.ui import lesson as L
from rta.ui import two_banks as B
from rta.ui import two_detectors as T
from rta.ui import verdict as V
from rta.ui import whatif as W
from rta.ui.investigator import TAB as ASK_TAB
from rta.ui.investigator_app import investigator_tab
from rta.ui.live_run_app import live_tab, recording, switch
from rta.ui.meko_app import meko_tab
from rta.ui.runs import prepare
from rta.ui.two_banks_app import banks_tab
from rta.ui.two_detectors_app import second_tab

try:
    import plotly.graph_objects as go
    import streamlit as st
except ModuleNotFoundError:  # the ui extra is missing: the module imports, but cannot run
    go = st = None  # type: ignore[assignment]

# Categorical slots 1 and 2 of the validated palette: memory off is blue, memory on is orange.
# Lines also differ by dash and every action by marker shape, so colour never carries meaning alone.
ARM_COLORS = {D.OFF: "#257de0", D.ON: "#f47230"}
ARM_DASH = {D.OFF: "dot", D.ON: "solid"}
# Slots 3, 7 and 4 (validated together): memory written, recalled and accepted by code. The last is light
# on white, so every bar carries its number.
WRITTEN, RECALLED, ACCEPTED = "#00b894", "#6a4ce2", "#f2a600"
JOURNEY, MORE = "One attack, step by step", "More"
TABS = (T.TAB, B.TAB, ASK_TAB, JOURNEY, MORE)
COMPARISON, QUEUE, LEARNED, MEKO = MORE_TABS = (
    "Memory on vs off", "Analyst queue", "What memory learned", "Meko context",
)  # fmt: skip
# What the one-attack tab has under its chart, in one closed fold.
# The story is always the chosen example's, whichever attack the chart shows.
REST = "More: how memory recognised the chosen example, every event of this attack, and the decision trace"
REST_NO_EXAMPLE = "More: every event of this attack, and the decision trace"
REST_WHAT_IF = "More: the wave-2 attacks before and after, and the decision trace"
WHAT_IF = "#6a4ce2"  # memory on without a withheld confirmation, beside memory on's own colour
INK, INK_2, GRID, AXIS, HARM = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#dc3c3d"
SYMBOLS = {"allow": "circle-open", "step_up": "diamond", "hold": "square", "block": "x"}
# Characters that the page's own font has, so that no machine shows an empty box for them.
ICONS = {"allow": "○", "step_up": "◆", "hold": "■", "block": "×"}
# Streamlit's own font first, so a chart's words look like the page's on every machine.
FONT = '"Source Sans", system-ui, -apple-system, "Segoe UI", sans-serif'

CSS = """
<style>
/* Room for Streamlit's top bar (3.75rem), which covers the page when the sidebar is closed. */
.block-container {padding-top: 2.7rem; max-width: 1380px;}
.block-container h1 {padding: 0.3rem 0 0; font-size: 2.2rem;}
/* The long details in the table of Meko's features: two fifths of it, without the 400 px limit. */
.st-key-meko-usage th:last-child, .st-key-meko-usage td:last-child {width: 40%;}
.st-key-meko-usage td:last-child [data-testid="stMarkdownContainer"] {max-width: none;}
.rta-step-when {color: #666666; font-size: 0.82rem; margin-bottom: 0.1rem;}
.rta-step-title {font-weight: 650; font-size: 1.02rem; margin-bottom: 0.25rem;}
/* The six parts of Meko: small enough that on world 105 they and the folds fill one screen
   (1440 x 900); longer texts take more. */
.rta-part {font-size: 0.95rem; line-height: 1.4; margin-bottom: 0.3rem;}
.rta-part-more {color: #666666; font-size: 0.82rem; margin-bottom: 0.8rem;}
[class*="st-key-meko-part-"] {padding: 0.45rem 1rem;}
.rta-choice {color: #666666; font-size: 0.82rem; line-height: 1.3; margin-bottom: 1rem;}
/* One attack's result on each side, the largest words after the title. */
.rta-verdict {font-weight: 650; font-size: 1.45rem; line-height: 1.3; margin: 0.15rem 0 0;}
/* Beside each result: whose view it is, in sight even where the caption under the chart is not. */
.rta-mark {color: #666666; font-size: 0.82rem; margin-left: 0.5rem;}
/* Under each result: the step-ups, which are no flags. */
.rta-step-ups {color: #666666; font-size: 0.9rem; margin-bottom: 0.2rem;}
/* The second detector: the three players, and the steps of the pattern that it took from Meko. */
[class*="st-key-second-player-"] {padding: 0.45rem 0.9rem;}
[class*="st-key-second-player-"] p {font-size: 0.92rem; line-height: 1.35;}
.st-key-second-action [data-testid="stAlertContainer"],
.st-key-live-action [data-testid="stAlertContainer"] {padding-top: 0.6rem; padding-bottom: 0.6rem;}
/* The five tabs are the page's one menu, so they are larger than the tabs inside "More". */
.stTabs.st-key-tab > div > [role="tablist"] p {font-size: 1.05rem; font-weight: 600;}
.st-key-banks-action [data-testid="stAlertContainer"] {padding-top: 0.6rem; padding-bottom: 0.6rem;}
.st-key-second-recalled {padding: 0.6rem 1rem;}
.rta-steps {font-size: 0.86rem; line-height: 1.4; margin: 0.4rem 0 0.8rem;}
.rta-unseen {color: #666666;}
/* A figure's label wraps instead of being cut off on a narrow screen. */
[data-testid="stMetricLabel"] p {white-space: normal; overflow: visible;}
.rta-chip {display: inline-block; padding: 0.05rem 0.55rem; border-radius: 999px; font-size: 0.8rem;
           font-weight: 600; color: #ffffff;}
</style>
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--runs", type=Path, default=Path("data/generated/demo"))
    parser.add_argument("--seed", type=int, default=D.DEFAULT_SEED)
    args, _ = parser.parse_known_args(sys.argv[1:])
    if args.seed not in DEVELOPMENT_SEEDS:
        args.seed = D.DEFAULT_SEED
    return args


def world_in_address(default: int) -> int:
    """The world that ``?world=<100-119>`` in the page's address names, so a link opens it whatever the
    default is; without one, or with any other value, ``default``."""
    raw = st.query_params.get("world", "")
    return next((s for s in DEVELOPMENT_SEEDS if str(s) == raw), default)


def open_tabs() -> tuple[str, str]:
    """The open tab and the one inside "More". The page's address names them on the first visit, and follows
    them afterwards, so that a link to a tab can be shared."""
    state, asked = st.session_state, st.query_params
    if "tab" not in state:
        tab, inner = asked.get("tab"), asked.get("more")
        if tab in MORE_TABS:
            tab, inner = MORE, tab
        state["tab"] = tab if tab in TABS else TABS[0]
        state["more"] = inner if inner in MORE_TABS else MORE_TABS[0]
    names = {
        "tab": None if state["tab"] == TABS[0] else state["tab"],
        "more": state["more"] if state["tab"] == MORE else None,
    }
    for name, value in names.items():
        if asked.get(name) == value:
            continue
        if value is None:
            del asked[name]
        else:
            asked[name] = value
    return state["tab"], state["more"]


def get_demo(runs: str, seed: int) -> D.Demo:
    """Replay the world if needed (two rules-agent runs on FakeMeko, a few seconds), then load it.
    ``main`` caches it per world with ``st.cache_resource``."""
    asyncio.run(prepare(Path(runs), seed))
    return D.load_demo(Path(runs), seed)


def get_whatif(seed: int, withheld: tuple[str, ...], _base: D.Demo) -> W.WhatIf:
    """Replay memory on without some confirmations (in memory, a few seconds). ``main`` caches it per
    world and withheld set, apart from the saved replays."""
    return asyncio.run(W.what_if(_base, withheld))


def action_label(action: str) -> str:
    return f"{ICONS[action]} {D.ACTION_NAMES[action]}"


def chip(arm: str) -> str:
    return pill(D.ARM_NAMES[arm], ARM_COLORS[arm])


def pill(text: str, color: str) -> str:
    return f'<span class="rta-chip" style="background:{color}">{text}</span>'


def base_layout(fig: go.Figure, *, height: int, y_title: str = "", x_title: str = "") -> go.Figure:
    fig.update_layout(
        template="plotly_white",
        height=height,
        margin={"l": 10, "r": 10, "t": 40, "b": 10},
        font={"family": FONT, "color": INK, "size": 13},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0, "font": {"color": INK_2}},
        hoverlabel={"font": {"family": FONT}},
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
    )
    fig.update_xaxes(title=x_title or None, gridcolor=GRID, linecolor=AXIS, tickfont={"color": INK_2})
    fig.update_yaxes(
        title=y_title or None, gridcolor=GRID, linecolor=AXIS, tickfont={"color": INK_2}, zeroline=False
    )
    return fig


TIMELINE_HEIGHT = 300  # with the page's head above it, the whole chart fits 1280 x 720 pixels of page


# ----- charts --------------------------------------------------------------------------------------


def timeline_figure(
    rows: list[D.TimelineRow],
    campaign: D.Campaign,
    cutoff: int,
    show: D.Showcase | None,
    lines: Sequence[tuple[str, str, str, Sequence[D.Cell]]] = (),
    label_at: int | None = None,
) -> go.Figure:
    """One campaign's scores and actions: a line per arm, or the given ``lines`` (name, colour, dash,
    cells). ``label_at`` is the row whose scores and actions are written beside their points."""
    fig = go.Figure()
    lines = lines or [
        (D.ARM_NAMES[arm], ARM_COLORS[arm], ARM_DASH[arm], [r.cells[arm] for r in rows]) for arm in D.ARMS
    ]
    for name, color, dash, cells in lines:
        fig.add_trace(
            go.Scatter(
                x=[r.ts for r in rows],
                y=[c.score for c in cells],
                name=name,
                mode="lines+markers",
                line={"color": color, "width": 2, "dash": dash},
                marker={
                    "size": 11,
                    "symbol": [SYMBOLS[c.action] for c in cells],
                    "color": color,
                    "line": {"width": 2, "color": color},
                },
                customdata=[
                    [r.index, r.summary, D.ACTION_NAMES[c.action]] for r, c in zip(rows, cells, strict=True)
                ],
                hovertemplate=(
                    f"<b>{name}</b><br>step %{{customdata[0]}} · %{{x|%a %d %b %H:%M}}<br>"
                    "%{customdata[1]}<br>score <b>%{y}</b> → %{customdata[2]}<extra></extra>"
                ),
            )
        )
    fig.add_hline(y=cutoff, line={"color": INK_2, "width": 1, "dash": "dash"})
    fig.add_hline(y=STEP_UP_AT, line={"color": AXIS, "width": 1, "dash": "dot"})
    if label_at is not None:
        _score_labels(fig, rows[label_at].ts, [cells[label_at] for *_, cells in lines])
    harm = next(r for r in rows if r.harm)
    _vline(fig, harm.ts, HARM, f"{campaign.completion_name} (evaluator's view)", y=1.0)
    if show is not None and show.campaign.campaign_id == campaign.campaign_id:
        _vline(
            fig,
            show.recall.ts,
            ARM_COLORS[D.ON],
            f"memory on matches {show.feed_id or show.pattern_id}",
            y=0.12,
            left=show.recall.ts - rows[0].ts > (rows[-1].ts - rows[0].ts) / 2,
        )
    fig.update_yaxes(
        range=[-3, 103],
        tickvals=[0, STEP_UP_AT, cutoff, 100],
        ticktext=["0", f"step-up from {STEP_UP_AT}", f"hold or block from {cutoff}", "100"],
    )
    return base_layout(fig, height=TIMELINE_HEIGHT, y_title="risk score")


def second_figure(meeting: T.Meeting, example: T.Example) -> go.Figure:
    """The attack that detector B stopped, without Meko and with it, and where it took A's pattern."""
    campaign, flag = example.campaign, example.flag
    rows = D.timeline(meeting.demo, campaign)
    names = {D.OFF: T.WITHOUT, D.ON: T.WITH}
    lines = [(names[arm], ARM_COLORS[arm], ARM_DASH[arm], [r.cells[arm] for r in rows]) for arm in D.ARMS]
    fig = timeline_figure(rows, campaign, meeting.demo.cutoff, None, lines, label_at=flag.index - 1)
    text = f"B takes {example.accepted.name} from Meko"
    late = flag.ts - rows[0].ts > (rows[-1].ts - rows[0].ts) / 2
    _vline(fig, flag.ts, ARM_COLORS[D.ON], text, y=0.12, left=late)
    return fig.update_layout(height=240)


def _score_labels(fig: go.Figure, when: object, cells: Sequence[D.Cell]) -> None:
    """The scores and actions of one event, the higher above its point and the lower below it; one label
    when they are the same."""
    ranked = sorted({(c.score, c.action) for c in cells})
    for (score, action), below in ((ranked[-1], False), *(((ranked[0], True),) if len(ranked) > 1 else ())):
        fig.add_annotation(
            x=when,
            y=score,
            text=f"<b>{score}</b> {D.ACTION_NAMES[action]}",
            showarrow=False,
            xanchor="right",
            xshift=-8,
            yshift=-19 if below else 15,
            font={"color": INK, "size": 13},
            bgcolor="rgba(255,255,255,0.85)",
        )


def _vline(fig: go.Figure, when: object, color: str, text: str, *, y: float, left: bool = False) -> None:
    """A vertical line with its text on the right, or on the ``left`` to keep clear of a later line."""
    fig.add_shape(
        type="line",
        x0=when,
        x1=when,
        y0=0,
        y1=1,
        yref="paper",
        line={"color": color, "width": 2, "dash": "dashdot"},
    )
    fig.add_annotation(
        x=when,
        y=y,
        yref="paper",
        text=text,
        showarrow=False,
        xanchor="right" if left else "left",
        xshift=-4 if left else 4,
        font={"color": INK, "size": 12},
        bgcolor="rgba(255,255,255,0.85)",
    )


def comparison_figure(result: dict[str, D.ArmComparison]) -> go.Figure:
    fig = go.Figure()
    names = {1: "Wave 1 · first attacks (learning)", 2: "Wave 2 · after learning"}
    for arm in D.ARMS:
        waves = result[arm].waves
        fig.add_trace(
            go.Bar(
                x=[names[w.wave] for w in waves],
                y=[w.before for w in waves],
                name=D.ARM_NAMES[arm],
                marker={"color": ARM_COLORS[arm], "cornerradius": 4},
                text=[f"{w.before} of {w.campaigns}" for w in waves],
                textposition="outside",
                textfont={"color": INK},
                hovertemplate=(
                    f"<b>{D.ARM_NAMES[arm]}</b><br>%{{x}}<br>%{{text}} caught before the harm<extra></extra>"
                ),
            )
        )
    top = max(w.campaigns for r in result.values() for w in r.waves)
    fig.update_layout(barmode="group", bargap=0.35, bargroupgap=0.08)
    fig.update_yaxes(range=[0, top + 1], dtick=1)
    return base_layout(fig, height=360, y_title="campaigns caught before the harm")


def learning_figure(learned: D.Learning) -> go.Figure:
    fig = go.Figure()
    points = learned.timeline
    fig.add_trace(
        go.Scatter(
            x=[p.ts for p in points],
            y=[p.patterns_counted for p in points],
            name="case updates that counted a pattern",
            mode="lines",
            line={"color": ARM_COLORS[D.ON], "width": 2, "shape": "hv"},
            hovertemplate="%{x|%a %d %b %H:%M}<br>%{y} case updates counted a pattern<extra></extra>",
        )
    )
    for n, p in enumerate(learned.patterns):
        _vline(fig, p.learned_at, INK_2, p.pattern_id, y=0.98 - 0.09 * n)
    return base_layout(fig, height=300, y_title="case updates (cumulative)")


def agents_figure(learned: D.Learning) -> go.Figure:
    fig = go.Figure()
    channels = list(D.CHANNELS)
    series = (
        ("signals written", learned.writes_by_channel, WRITTEN),
        ("recalled by other cases", learned.recalls_by_writer, RECALLED),
        ("accepted by code", learned.accepted_by_writer, ACCEPTED),
    )
    for name, counts, color in series:
        fig.add_trace(
            go.Bar(
                x=channels,
                y=[counts[c] for c in channels],
                name=name,
                marker={"color": color, "cornerradius": 4},
                text=[counts[c] for c in channels],
                textposition="outside",
                textfont={"color": INK},
                hovertemplate=f"%{{x}} agent<br>%{{y}} {name}<extra></extra>",
            )
        )
    top = max([*learned.writes_by_channel.values(), *learned.recalls_by_writer.values(), 1])
    fig.update_layout(barmode="group", bargap=0.3, bargroupgap=0.08)
    fig.update_yaxes(range=[0, top * 1.15])
    return base_layout(fig, height=340, y_title="memories", x_title="agent that wrote the signal")


# ----- sections ------------------------------------------------------------------------------------

QUIET = {"delta_color": "off", "delta_arrow": "off"}
WAVE_2_HELP = (
    "Wave-2 campaigns (the crews' later campaigns, which may reuse wave-1 infrastructure), flagged (hold or "
    "block) before their first irreversible harm."
)
GENUINE_HELP = (
    "Customers who are not victims of a wave-1 or wave-2 campaign, with a hold or block on their own "
    "activity before wave 3."
)
PATTERNS_HELP = "Each confirmed wave-1 campaign becomes one pattern in shared memory (memory on only)."


def header(
    demo: D.Demo,
    show: D.Showcase | None,
    wi: W.WhatIf | None = None,
    taught: W.WhatIf | None = None,
    own: str | None = None,
) -> None:
    """The title and, always in sight above the tabs, what the open tab is and is not. No other place says it
    again, but the recorded sessions add what is their own. It stays short, so that the result and the chart
    of the one-attack tab need no scrolling.
    The lesson's one button (``rta.ui.lesson``) is here in each of its three states, unless the open tab has
    a line of its ``own``: then the lesson changes nothing in it."""
    title, button = st.columns([3, 1], vertical_alignment="center")
    title.title("Remember the Attacker")
    st.markdown(G.OPENING)
    if own is not None:
        st.caption(own)
    elif wi is not None:
        text, button = st.columns([4, 1], vertical_alignment="center")
        text.warning(f"{L.before(wi)}  \n{W.banner(wi)}", icon="🧪")
        button.button(
            L.confirm_label(wi.withheld),
            key="lesson-confirm",
            type="primary",
            on_click=confirm,
            args=(demo.seed, wi.feed_ids),
        )
    elif taught is not None:
        campaign = st.session_state["campaign"]
        text, button = st.columns([4, 1], vertical_alignment="center")
        text.success(f"{L.after(taught, campaign)}  \n{L.caveat(demo)}", icon="🧠")
        button.button(L.AGAIN, key="lesson-again", on_click=withhold, args=(demo, taught.feed_ids))
    else:
        if show is not None and show.feed_id is not None:
            button.button(
                L.TEACH,
                key="lesson-start",
                type="primary",
                on_click=withhold,
                args=(demo, (show.feed_id,), show.campaign),
                help=L.invitation(show),
            )
        st.caption(G.status_line(demo))


def figures_of(demo: D.Demo) -> list[dict[str, Any]]:
    """The world's three figures, memory on against memory off."""
    result = D.comparison(demo)
    off, on = result[D.OFF], result[D.ON]
    w_off, w_on = off.wave(2), on.wave(2)
    return [
        {
            "label": "Later attacks (wave 2) caught before the harm",
            "value": f"{w_on.before} of {w_on.campaigns}",
            "help": WAVE_2_HELP,
            **versus(w_on.before - w_off.before, w_off.before, better="up"),
        },
        {
            "label": "Genuine customers flagged",
            "value": f"{on.genuine_flagged} of {on.genuine_cohort}",
            "help": GENUINE_HELP,
            **versus(on.genuine_flagged - off.genuine_flagged, off.genuine_flagged, better="down"),
        },
        {
            "label": "Confirmed attacks remembered",
            "value": f"{len(demo.runs[D.ON].pattern_feed)}",
            "delta": "memory off keeps none",
            "help": PATTERNS_HELP,
            **QUIET,
        },
    ]


def whatif_figures(wi: W.WhatIf) -> list[dict[str, Any]]:
    """The same three figures without the withheld confirmations, against all confirmations."""
    before, after = (D.comparison(d)[D.ON] for d in (wi.base, wi.demo))
    caught, genuine, learned = figures_of(wi.demo)
    than = "all confirmations"
    was = before.wave(2).before
    caught |= versus(after.wave(2).before - was, was, better="up", than=than)
    genuine |= versus(
        after.genuine_flagged - before.genuine_flagged, before.genuine_flagged, better="down", than=than
    )
    learned |= {"delta": f"{len(wi.base.runs[D.ON].pattern_feed)} {W.EVERY}"}
    return [caught, genuine, learned]


def show_figures(figures: Sequence[dict[str, Any]]) -> None:
    for col, figure in zip(st.columns(len(figures)), figures, strict=True):
        col.metric(**figure, border=True)
    st.caption(
        "This whole world, not only the attack above. The first two figures are the evaluator's view: they "
        "come from the labels, read after the run. The third is what memory on itself kept."
    )


def intro_fold(demo: D.Demo) -> None:
    with st.expander(G.INTRO_TITLE, expanded=False):
        st.markdown("\n".join(f"- {line}" for line in G.intro(demo)))


def versus(diff: int, base: int, *, better: str, than: str = "memory off") -> dict[str, Any]:
    """A metric's delta against ``than``; no change is grey, no arrow."""
    if diff == 0:
        return {"delta": f"same as {than} ({base})", **QUIET}
    color = "normal" if better == "up" else "inverse"
    return {"delta": f"{diff:+d} vs {than} ({base})", "delta_color": color, "delta_arrow": "auto"}


def attack_chart(sides: Sequence[tuple[str, str, str, str]], why: str, figure: go.Figure) -> None:
    """The first thing in its tab: one attack's result on both sides (name, colour, result, step-ups), one
    sentence on why, and the chart. The same in every state of the one-attack tab: the left side is always
    memory off, so a confirmation taken away or given changes only the right side, in place."""
    for col, (name, color, result, step_ups) in zip(st.columns(2), sides, strict=True):
        col.markdown(
            f'<div>{pill(name, color)}<span class="rta-mark">evaluator\'s view</span>'
            f'<div class="rta-verdict">{result}</div><div class="rta-step-ups">{step_ups}</div></div>',
            unsafe_allow_html=True,
        )
    st.markdown(why)
    st.plotly_chart(figure, width="stretch", config={"displaylogo": False}, key="attack-chart")
    st.caption(
        "Each point is one event of the attack with its risk score: ○ allow, ◆ step-up (ask for one more "
        "proof; nothing here counts whether that stops the attacker), ■ hold, × block. Evaluator's view: "
        "which events are the attack, and when its harm falls, come from the labels, read after the run. "
        "The detector saw these events unlabelled, among every other customer's."
    )


def side_of(
    demo: D.Demo, arm: str, campaign: D.Campaign, name: str | None = None, color: str | None = None
) -> tuple[str, str, str, str]:
    """One side of :func:`attack_chart`."""
    return (
        name or D.ARM_NAMES[arm],
        color or ARM_COLORS[arm],
        V.outcome_line(demo, arm, campaign),
        V.step_ups(demo, arm, campaign),
    )


def journey_tab(demo: D.Demo, show: D.Showcase | None) -> None:
    if show is None:
        st.warning(
            "On this world memory flagged no later attack (wave 2) earlier; pick any attack under the chart."
        )
    top = st.container()
    campaign = pick_campaign(demo, show)
    rows = D.timeline(demo, campaign)
    flag = D.arm_on_campaign(demo.runs[D.ON], campaign).first_flag
    label_at = campaign.event_ids.index(flag.event_id) if flag is not None else None
    with top:
        attack_chart(
            [side_of(demo, a, campaign) for a in D.ARMS],
            V.reason(demo, campaign),
            timeline_figure(rows, campaign, demo.cutoff, show, label_at=label_at),
        )
    with st.expander(REST if show is not None else REST_NO_EXAMPLE):
        journey_rest(demo, show, campaign, rows)


def journey_rest(
    demo: D.Demo, show: D.Showcase | None, campaign: D.Campaign, rows: list[D.TimelineRow]
) -> None:
    """All that the tab says beside the attack's results, its chart and the one sentence on why."""
    show_figures(figures_of(demo))
    if show is not None:
        with st.expander(G.choice_title(demo), expanded=False):
            st.markdown(f"{G.choice(demo, show)}\n\n{G.price(demo)}")
    intro_fold(demo)

    if show is not None:
        st.subheader(f"How memory recognised {show.campaign.campaign_id}")
        st.caption(
            "Evaluator's view: campaigns, crews, rings, victims and outcomes come from the labels, read "
            "after the run. The detector saw only events and the analyst's confirmations: with memory on it "
            "knew only that the case matched a confirmed attack."
        )
        beats = D.story(demo, show)
        for col, beat in zip(st.columns(len(beats)), beats, strict=True):
            with col.container(border=True):
                st.markdown(
                    f'<div class="rta-step-when">{D.fmt_ts(beat.when)}</div>'
                    f'<div class="rta-step-title">{beat.title}</div>',
                    unsafe_allow_html=True,
                )
                st.write(beat.text)
        st.success(G.showcase_highlight(demo, show))
        link = G.showcase_link(show)
        if link:
            st.caption(link)

    st.subheader(f"Every event of {campaign.campaign_id}")
    table = [
        {
            "Step": r.index,
            "Time (UTC)": D.fmt_ts(r.ts),
            "Channel": r.channel,
            "What happened": r.summary,
            "Memory off": f"{r.cells[D.OFF].score} · {action_label(r.cells[D.OFF].action)}",
            "Memory on": f"{r.cells[D.ON].score} · {action_label(r.cells[D.ON].action)}",
            "Confirmed pattern (memory on)": ", ".join(f"{p} by {h}" for p, h in r.cells[D.ON].patterns)
            or "",
            "Harm (evaluator)": f"⚠ {campaign.completion_name}" if r.harm else "",
        }
        for r in rows
    ]
    st.table(table, hide_header=False)

    st.subheader("Why? The decision trace")
    on = D.arm_on_campaign(demo.runs[D.ON], campaign)
    start = (on.first_flag or on.first_match or D.Step(1, rows[0].event_id, rows[0].ts, 0, "allow")).index
    row = pick_step(rows, campaign, start)
    left, right = st.columns(2, gap="large")
    for col, arm in ((left, D.OFF), (right, D.ON)):
        with col:
            render_why(demo, D.why(demo, arm, row.event_id))

    with st.expander("Evaluator's view of this campaign (labels, after the run)", expanded=show is not None):
        render_campaign_truth(demo, campaign, show)


def keep_campaign(demo: D.Demo, show: D.Showcase | None) -> None:
    """The attack in the chart, before its picker is drawn: the chosen example at first and on another
    world, else the one the viewer picked."""
    if st.session_state.get("campaign") not in demo.world.campaigns:
        st.session_state["campaign"] = show.campaign if show is not None else demo.world.campaigns[0]


def pick_campaign(demo: D.Demo, show: D.Showcase | None) -> D.Campaign:
    picker, _ = st.columns([3, 2])
    return picker.selectbox(
        "Attack in the chart (evaluator's view, from the labels)",
        list(demo.world.campaigns),
        key="campaign",
        format_func=lambda c: (
            f"{c.title} · wave {c.wave}" + ("  ← chosen example" if show and c == show.campaign else "")
        ),
    )


def pick_step(rows: list[D.TimelineRow], campaign: D.Campaign, start: int) -> D.TimelineRow:
    step = st.select_slider(
        "Event to explain",
        options=[r.index for r in rows],
        value=start,
        format_func=lambda i: f"step {i}",
        key=f"why-{campaign.campaign_id}",
    )
    row = rows[step - 1]
    st.markdown(f"**Step {row.index} · {D.fmt_ts(row.ts)} · {row.summary}**")
    return row


# ----- what if the analyst had not confirmed it? ---------------------------------------------------


def confirmation_key(seed: int, feed_id: str) -> str:
    return f"confirmation-{seed}-{feed_id}"


def withhold(demo: D.Demo, feed_ids: Sequence[str], campaign: D.Campaign | None = None) -> None:
    """Take these confirmations away, and only these; show ``campaign`` if one is given, in its tab."""
    for item in demo.world.feed:
        st.session_state[confirmation_key(demo.seed, item.feed_id)] = item.feed_id not in feed_ids
    if campaign is not None:
        st.session_state["campaign"] = campaign
        st.session_state["tab"] = JOURNEY


def confirm(seed: int, feed_ids: Sequence[str]) -> None:
    """Give the withheld confirmations back, and remember that the viewer did."""
    for feed_id in feed_ids:
        st.session_state[confirmation_key(seed, feed_id)] = True
    st.session_state["taught"] = (seed, tuple(feed_ids))


def confirmations(demo: D.Demo, show: D.Showcase | None, shown: bool) -> tuple[str, ...]:
    """The sidebar's switches, one per analyst confirmation, all on at first; returns the withheld ones.
    On a tab that they do not change they are not ``shown``, but they stay as the viewer left them."""
    if shown:
        st.header("Analyst confirmations")
        st.caption(W.switch_text(show))
    withheld = []
    for item in demo.world.feed:
        key = confirmation_key(demo.seed, item.feed_id)
        # Streamlit forgets the state of a switch that is not drawn, unless it is set again.
        st.session_state[key] = st.session_state.get(key, True)
        if shown:
            st.toggle(W.switch_label(item), key=key)
        if not st.session_state[key]:
            withheld.append(item.feed_id)
    return tuple(withheld)


def whatif_tab(wi: W.WhatIf, show: D.Showcase | None) -> None:
    """The one-attack tab while a confirmation is withheld: the same picture as with all of them, then what
    the analyst would confirm, one campaign before and after, every wave-2 campaign, the genuine customers and
    both replays' reasons."""
    sides = (
        ("Memory on, all confirmations", ARM_COLORS[D.ON], wi.base),
        (f"Memory on, {W.without(wi)}", WHAT_IF, wi.demo),
    )
    top = st.container()
    campaign = pick_campaign(wi.base, show)
    event_id = W.compared_at(wi, campaign)
    rows = D.timeline(wi.demo, campaign)
    now = sides[1][0]
    lines = [
        (D.ARM_NAMES[D.OFF], ARM_COLORS[D.OFF], ARM_DASH[D.OFF], [r.cells[D.OFF] for r in rows]),
        (now, WHAT_IF, "dash", [r.cells[D.ON] for r in rows]),
    ]
    with top:
        attack_chart(
            [side_of(wi.demo, D.OFF, campaign), side_of(wi.demo, D.ON, campaign, now, WHAT_IF)],
            W.reason(wi, campaign),
            timeline_figure(
                rows,
                campaign,
                wi.demo.cutoff,
                None,
                lines,
                label_at=campaign.event_ids.index(event_id),
            ),
        )
    for item in wi.withheld:
        with st.expander(L.evidence_title(item)):
            st.table(L.evidence(wi.base.world, item), hide_header=False)
    with st.expander(REST_WHAT_IF):
        whatif_rest(wi, campaign, rows, event_id, sides)


def whatif_rest(
    wi: W.WhatIf,
    campaign: D.Campaign,
    rows: list[D.TimelineRow],
    event_id: str,
    sides: Sequence[tuple[str, str, D.Demo]],
) -> None:
    """All that the tab says beside the attack's results and its chart while a confirmation is withheld."""
    show_figures(whatif_figures(wi))
    intro_fold(wi.demo)
    st.subheader("What if the analyst had not confirmed it?")
    st.caption(
        "Evaluator's view: campaigns, outcomes and genuine customers come from the labels, read after the "
        "run. The replay got only the events and the shorter analyst feed."
    )
    st.markdown(W.summary(wi))
    for col, (name, color, demo) in zip(st.columns(2, gap="large"), sides, strict=True):
        with col.container(border=True):
            st.markdown(pill(name, color), unsafe_allow_html=True)
            st.markdown(W.side(demo, campaign, event_id))
    st.markdown(
        "**Every wave-2 campaign, and any wave-1 campaign that changed: what is lost, what stays, and why**"
    )
    st.table(W.table(wi), hide_header=False)
    st.markdown(W.genuine_text(wi))
    st.subheader("Why? The decision trace, before and after")
    row = pick_step(rows, campaign, campaign.event_ids.index(event_id) + 1)
    for col, (name, color, demo) in zip(st.columns(2, gap="large"), sides, strict=True):
        with col:
            render_why(demo, D.why(demo, D.ON, row.event_id), pill(name, color))
    st.caption(W.NUMBERS)


def render_playbook(playbook: D.PlaybookView, arm: str) -> None:
    st.markdown(f"**Fraud playbook.** {playbook.title}, section {playbook.section}")
    with st.expander("What the playbook says"):
        st.markdown(playbook.text)
    st.caption(
        f"{G.playbook_origin(playbook.source, arm, playbook.score)} Explanation only: the playbook changes "
        "no score, action or guard verdict."
    )


def render_memories(uses: Sequence[D.MemoryUse]) -> None:
    st.table(
        [
            {
                "Datapack": u.pack,
                "Pattern": u.pattern_id or "",
                "Search score": f"{u.search_score:.3f}",
                "Verdict": f"{'✓' if u.verified else '✗'} {u.verdict}",
                "Written by": u.written_by or ("analyst feed" if u.pack == "patterns" else ""),
            }
            for u in uses
        ],
        hide_header=False,
    )


def render_why(demo: D.Demo, view: D.WhyView, label: str | None = None) -> None:
    title = label or chip(view.arm) + f" &nbsp; <small>{D.ARM_SHAPES[view.arm]}</small>"
    st.markdown(title, unsafe_allow_html=True)
    a, b = st.columns(2)
    a.metric("Risk score", view.score, help=f"0-100; the cutoff is {view.cutoff}")
    b.metric("Action", action_label(view.action))
    st.caption(view.note)
    if view.kind == "outside":
        return
    found = G.recognitions(view)
    if found:
        st.success(G.recognition_text(found))
    st.markdown(f"**Guard.** {D.guard_text(view)}")
    if view.pattern_matches:
        for m in view.pattern_matches:
            st.markdown(D.match_text(m))
    elif view.arm == D.ON:
        st.markdown("No confirmed pattern applies yet.")
    st.markdown("**Channel agents' observations**")
    st.table(  # half a page wide: a table that wraps its text instead of cutting it off
        [
            {
                "Agent": o.channel,
                "Risk": o.risk,
                "Signals": "; ".join(p for _, p in o.signals) or "none",
                "Evidence": ", ".join(o.evidence_ids),
            }
            for o in view.observations
        ],
        hide_header=False,
    )
    st.markdown("**Memories used**")
    if view.memories_used:
        accepted, rejected, listed = D.split_memories(view.memories_used)
        st.markdown(G.accepted_text(len(accepted), len(view.memories_used)))
        if accepted or rejected:
            render_memories((*accepted, *rejected))
        if listed:
            with st.expander(G.listed_text(len(listed), max(u.search_score for u in listed))):
                render_memories(listed)
        st.caption(
            "A recalled pattern counts only when code finds the pattern's ordered steps in the case (its "
            "opening step, then its steps in order and at its tempo, at least 4 steps over 3 channels); the "
            "search score plays no part. A recalled signal counts only as a corroboration: code checks "
            "that the event it names belongs to another account's recent case whose steps this case "
            "follows. The case keeps one corroboration, which adds weight 2 and never allows a block "
            "on its own; every other recalled signal changes nothing. Recalled signals are not passed "
            "to the channel agents."
        )
    else:
        st.caption("Memory off: nothing is recalled." if view.arm == D.OFF else "No memory recalled.")
    if view.playbook is not None:
        render_playbook(view.playbook, view.arm)
    written = len(view.memories_written)
    st.caption(
        f"Memories written at this update: {written}. "
        f"Evidence cited: {', '.join(view.evidence_ids) or 'none'}."
    )


def render_campaign_truth(demo: D.Demo, campaign: D.Campaign, show: D.Showcase | None) -> None:
    on = D.arm_on_campaign(demo.runs[D.ON], campaign)
    off = D.arm_on_campaign(demo.runs[D.OFF], campaign)
    ring = f", ring {campaign.ring_id}" if campaign.ring_id else ""
    lines = [
        f"**{campaign.campaign_id}**: {campaign.playbook_name} ({campaign.playbook}) by crew "
        f"*{campaign.crew}*{ring}, victim {campaign.victim}, wave {campaign.wave}.",
        f"Harm: {campaign.completion_name} at {campaign.completion_event_id}.",
        f"Outcome: memory off **{D.OUTCOME_NAMES[off.outcome]}**, "
        f"memory on **{D.OUTCOME_NAMES[on.outcome]}**.",
    ]
    if campaign.confirmed and campaign.confirmed_at:
        lines.append(f"The analyst confirmed it at {D.fmt_ts(campaign.confirmed_at)}.")
    if show is not None and show.campaign == campaign and show.source is not None:
        shared = D.shared_text(show.shared) or "no identifier (a behaviour match)"
        lines.append(
            f"The matched {show.pattern_id} was learned from **{show.source.campaign_id}** "
            f"({show.source.playbook_name} by crew *{show.source.crew}* on {show.source.victim}). "
            f"{D.crew_relation(campaign, show.source)}. Both campaigns used: {shared}."
        )
    with st.container(border=True):
        st.markdown("  \n".join(lines))


def comparison_tab(demo: D.Demo) -> None:
    result = D.comparison(demo)
    st.subheader("Memory on vs memory off, waves 1 and 2")
    st.caption("Evaluator's view: campaigns and outcomes come from the labels, read after the run.")
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.plotly_chart(comparison_figure(result), width="stretch", config={"displaylogo": False})
    with right:
        st.markdown("**False alarms on genuine customers** (before wave 3)")
        for arm in D.ARMS:
            r = result[arm]
            st.markdown(
                f"{chip(arm)} &nbsp; **{r.genuine_flagged} of {r.genuine_cohort}** flagged "
                f"({r.genuine_rate * 100:.1f}%), {r.genuine_stepped_up} asked to step up",
                unsafe_allow_html=True,
            )
        st.markdown(G.price(demo))
        first = D.first_confirmation(demo)
        learned = (
            f"The first confirmation arrived {D.fmt_ts(first[0])}, "
            f"{D.fmt_minutes(D.minutes_between(first[1].end, first[0]))} after {first[1].campaign_id} ended; "
            "memory on uses each confirmation from then on, so it can already help later in wave 1. "
            if first
            else ""
        )
        st.caption(
            f"Both runs flag at the cutoff {demo.cutoff}, fitted on the tuning worlds so that at most 5% "
            "of genuine customers are flagged over the whole month; this count covers the shown days "
            f"only. {learned}"
        )
        st.caption(
            f"One world is an example. {G.gain_text(demo)}, and {G.PILOT_SPLIT}; {G.PILOT_LINK} "
            "(docs/detection.md)."
        )
    st.markdown("**Every campaign of waves 1 and 2** (evaluator's view: outcomes from the labels)")
    table = []
    for row in D.campaign_rows(demo):
        c = row.campaign
        entry = {
            "Campaign": c.campaign_id,
            "Playbook": c.playbook_name,
            "Victim": c.victim,
            "Confirmed by analyst": "yes" if c.confirmed else "",
        }
        for arm in D.ARMS:
            entry[D.ARM_NAMES[arm]] = D.outcome_text(row, arm)
        entry["Memory on's lead"] = D.lead_summary(row.lead) if row.lead and row.lead.minutes > 0 else ""
        entry["What carried the lead"] = D.EVIDENCE_NAMES[row.evidence] if row.evidence else ""
        table.append(entry)
    st.table(table, hide_header=False)  # it wraps the last columns instead of cutting them off


def queue_tab(demo: D.Demo) -> None:
    st.subheader("Analyst queue")
    arm = (
        st.segmented_control("Arm", D.ARMS, default=D.ON, format_func=D.ARM_NAMES.get, key="queue-arm")
        or D.ON
    )
    only_flagged = st.toggle("Only cases with a hold or block", value=False, key="queue-flagged")
    only_recognised = st.toggle(
        f"Only cases where memory recognised a confirmed pattern ({G.RECOGNISED})",
        value=False,
        key="queue-recognised",
    )
    truth = st.toggle("Show the evaluator's verdict (labels, after the run)", value=False, key="queue-truth")
    run = demo.runs[arm]
    cases = D.analyst_queue(run)
    recognised = G.recognised_cases(run)
    items = D.most_severe_first(i for i in cases if i.flagged or not only_flagged)
    if only_recognised:
        items = [i for i in items if i.case_id in recognised]
    flagged = sum(i.flagged for i in cases)
    st.caption(
        f"{len(cases)} cases opened before wave 3, {flagged} of them with a hold or block (score ≥ "
        f"{run.cutoff}), {sum(i.case_id in recognised for i in cases)} where memory recognised a confirmed "
        "pattern. The most severe is first. Cases are alerts for an analyst whatever the cutoff; a hold is "
        "temporary, and a block needs a confirmed pattern or at least two independent channels."
    )
    rows = []
    for item in items:
        row = {
            "Case": item.case_id,
            "Account": item.account_id,
            "Opened": D.fmt_ts(item.opened),
            "Highest action": action_label(item.status),
            "Peak score": item.peak_score,
            "First flagged": D.fmt_ts(item.first_flag) if item.first_flag else "",
            "Memory recognised": G.recognised_label(recognised.get(item.case_id, ())),
        }
        if truth:  # beside the case, not past the table's edge
            row["Evaluator's verdict"] = D.queue_truth(demo, run, item.case_id)
            pairs = recognised.get(item.case_id, ())
            row["Pattern learned from (evaluator)"] = G.pattern_sources(demo, pairs)
        row["Signals"] = G.short_signals(item.signals)
        row["Updates"] = item.updates
        rows.append(row)
    with st.container(height=520):  # it scrolls; a table wraps a long text instead of cutting it off
        st.table(rows, hide_header=False)
    if items:
        chosen = st.selectbox(
            "Open a case",
            items,
            format_func=lambda i: f"{i.case_id} · {i.account_id} · {D.ACTION_NAMES[i.status]}",
            key="queue-case",
        )
        st.markdown(G.all_signals(chosen))
        render_why(demo, D.why(demo, arm, chosen.focus_event))


def learning_tab(demo: D.Demo) -> None:
    learned = D.learning(demo, D.ON)
    st.subheader("What shared memory learned (memory on)")
    st.markdown(
        "Two kinds of memory, both through the Meko gateway. **Confirmed patterns**: when the analyst "
        "confirms a wave-1 attack, code turns its events into a pattern; the behaviour (its ordered "
        "steps and signal names) goes to the patterns datapack, the identifiers stay in process for "
        "exact lookups. A recalled pattern is only a candidate until code verifies it against the "
        "case; search scores never count. **Shared signals**: each channel agent writes what it saw, "
        "and the decider recalls similar signals from other cases. A recalled signal counts only when "
        "code verifies it as a corroboration: the event it names belongs to another account's recent "
        "case whose steps this case follows. It then adds weight 2 and never allows a block on its "
        "own; every other recalled signal changes nothing."
    )
    cols = st.columns(max(len(learned.patterns), 1))
    for col, p in zip(cols, learned.patterns, strict=False):
        with col.container(border=True):
            st.markdown(f"**{p.pattern_id}** · from {p.feed_id}")
            st.caption(f"learned {D.fmt_ts(p.learned_at)} from {p.confirmed_events} confirmed events")
            st.markdown(
                f"Counted in **{D.plural(len(set(p.indicator_cases) | set(p.behaviour_cases)), 'case')}**: "
                f"{len(p.indicator_cases)} by indicator, {len(p.behaviour_cases)} by behaviour.  \n"
                f"Search candidates: {p.candidates_verified} verified, {p.candidates_rejected} rejected."
            )
    a, b = st.columns(2, gap="large")
    with a:
        st.markdown("**Confirmed patterns at work**")
        if learned.patterns:
            st.plotly_chart(learning_figure(learned), width="stretch", config={"displaylogo": False})
        else:
            st.caption("No attack was confirmed, so there is no pattern to count.")
    with b:
        st.markdown("**Agents building on each other's signals**")
        st.plotly_chart(agents_figure(learned), width="stretch", config={"displaylogo": False})
    st.caption(G.verification_text(learned))
    with st.expander("Evaluator's view: which campaign each pattern came from (labels, after the run)"):
        for p in learned.patterns:
            source = D.source_campaign(demo, p.pattern_id)
            if source:
                st.markdown(f"**{p.pattern_id}** ← {source.title} (wave 1)")


# The tabs that the sidebar's switches change, and those that its world does not, with what they say instead.
SWITCHED = (JOURNEY, COMPARISON, QUEUE, LEARNED)
OWN_WORLD = {
    B.TAB: B.WORLD,
    ASK_TAB: "This tab shows recorded sessions. Each names its own world.",
}


def pick_world(current: int, default: int) -> int:
    """The sidebar's picker. The address follows it, so it can be shared."""
    seed = st.selectbox(
        "Development world",
        DEVELOPMENT_SEEDS,
        index=DEVELOPMENT_SEEDS.index(current),
        key="world",
        help="Seeds 100-119; ?world=100 at the end of the page's address opens world 100. The "
        "reported worlds are not shown; their results are in docs/results.md.",
    )
    if str(seed) != st.query_params.get("world", str(default)):
        st.query_params["world"] = str(seed)
    return seed


def main() -> None:
    if st is None:
        raise SystemExit("The demo UI needs the ui extra: uv run --extra ui rta demo")
    args = parse_args()
    load = st.cache_resource(show_spinner=False)(get_demo)
    st.set_page_config(page_title="Remember the Attacker · demo", page_icon="🛡️", layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)
    tab, inner = open_tabs()
    place = inner if tab == MORE else tab
    live = recording()
    own_world = OWN_WORLD | ({T.TAB: live.world} if live else {})
    with st.sidebar:
        st.header("Replay")
        seed = world_in_address(args.seed)
        if place in own_world:
            st.markdown(own_world[place])
        else:
            seed = pick_world(seed, args.seed)
        if place in SWITCHED:
            st.markdown(
                f"**{D.ARM_NAMES[D.OFF]}**: {D.ARM_SHAPES[D.OFF]}.  \n"
                f"**{D.ARM_NAMES[D.ON]}**: {D.ARM_SHAPES[D.ON]}."
            )
    try:
        with st.spinner(f"Replaying world {seed} with memory off and on (rules agents, FakeMeko)…"):
            demo = load(str(args.runs), seed)
    except D.DemoDataError as exc:
        st.error(f"The replays cannot be shown: {exc}")
        st.stop()
    show = D.pick_showcase(demo)
    with st.sidebar:
        withheld = confirmations(demo, show, shown=place in SWITCHED)
        st.header("How to read the page")
        st.markdown("○ allow · ◆ step-up: one more proof  \n■ hold · × block: these two are flags")
        st.caption(
            "The detector saw events, the analyst's confirmations and its own memory. The evaluator's view "
            "(campaigns, outcomes, verdicts) comes from the labels, read only after the run, and is always "
            "marked as such."
        )
    keep_campaign(demo, show)
    # The confirmations the viewer has just given back, until another world or another switch.
    if withheld or st.session_state.get("taught", (seed,))[0] != seed:
        st.session_state.pop("taught", None)
    _, given = st.session_state.get("taught", (seed, ()))
    wi, taught, every = None, None, demo
    if withheld or given:
        without = withheld or given
        replay = st.cache_resource(show_spinner=False, max_entries=16)(get_whatif)
        with st.spinner(f"Replaying world {seed} without {', '.join(without)} (rules agents, FakeMeko)…"):
            result = replay(seed, without, demo)
        if withheld:
            wi, demo = result, result.demo  # the tabs in SWITCHED show the what-if replay
        else:
            taught = result  # what it was like without them, to say what they changed
    replayed = T.status_line(seed)
    lines = {T.TAB: live.status if live else replayed, B.TAB: B.STATUS, ASK_TAB: G.RECORDED, MEKO: replayed}
    header(demo, show, wi, taught, own=lines.get(place))
    # The page knows the open tab, so that the line above and the sidebar show only what counts in it. All of
    # them are drawn, so that another one opens at once.
    tabs = dict(zip(TABS, st.tabs(TABS, key="tab", on_change="rerun"), strict=True))
    with tabs[MORE]:
        tabs |= zip(MORE_TABS, st.tabs(MORE_TABS, key="more", on_change="rerun"), strict=True)
    if wi is not None:
        for name in (COMPARISON, QUEUE, LEARNED):
            tabs[name].caption(W.tab_note(wi))
        for name in (MEKO,) if live else (T.TAB, MEKO):
            tabs[name].caption(W.STAYS_NOTE)
    colors = (ARM_COLORS[D.OFF], ARM_COLORS[D.ON], WHAT_IF)
    with tabs[T.TAB]:
        switch()
        if live is None:
            st.fragment(second_tab)(every, show, second_figure, pill, colors)
        else:
            st.fragment(live_tab)(live, pill, ARM_COLORS[D.ON])
    with tabs[B.TAB]:
        st.fragment(banks_tab)(pill, colors, base_layout)
    with tabs[ASK_TAB]:
        investigator_tab(every, render_why)
    with tabs[JOURNEY]:
        if wi is None:
            journey_tab(demo, show)
        else:
            whatif_tab(wi, show)
    with tabs[COMPARISON]:
        comparison_tab(demo)
    with tabs[QUEUE]:
        queue_tab(demo)
    with tabs[LEARNED]:
        learning_tab(demo)
    with tabs[MEKO]:
        meko_tab(every, args.runs, show)


# Streamlit runs this file as the main script; importing it (as the tests do) runs nothing.
if __name__ == "__main__":
    main()
