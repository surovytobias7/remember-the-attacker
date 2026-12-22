"""The demo UI: ``uv run --extra ui rta demo``, or the app alone with
``uv run --extra ui streamlit run rta/ui/app.py --server.showEmailPrompt false``.

A thin layout over ``rta.ui.data``: every number and sentence shown comes from a view model there.
Arguments after ``--``: ``--runs <dir>`` (default data/generated/demo) and ``--seed <100-119>``
(default ``rta.ui.data.DEFAULT_SEED``). ``?world=<100-119>`` in the page's address opens that world.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from rta.detect.run import DEVELOPMENT_SEEDS
from rta.ui import data as D
from rta.ui import guide as G
from rta.ui import whatif as W
from rta.ui.meko_app import meko_tab
from rta.ui.runs import prepare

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
WHAT_IF = "#6a4ce2"  # memory on without a withheld confirmation, beside memory on's own colour
INK, INK_2, GRID, AXIS, HARM = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#dc3c3d"
SYMBOLS = {"allow": "circle-open", "step_up": "diamond", "hold": "square", "block": "x"}
ICONS = {"allow": "○", "step_up": "◆", "hold": "■", "block": "✕"}
FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'

CSS = """
<style>
/* Room for Streamlit's top bar (3.75rem), which covers the page when the sidebar is closed. */
.block-container {padding-top: 3.2rem; max-width: 1380px;}
.block-container h1 {padding: 0.5rem 0 0.2rem; font-size: 2.2rem;}
/* The long details in the table of Meko's features: two fifths of it, without the 400 px limit. */
.st-key-meko-usage th:last-child, .st-key-meko-usage td:last-child {width: 40%;}
.st-key-meko-usage td:last-child [data-testid="stMarkdownContainer"] {max-width: none;}
.rta-step-when {color: #666666; font-size: 0.82rem; margin-bottom: 0.1rem;}
.rta-step-title {font-weight: 650; font-size: 1.02rem; margin-bottom: 0.25rem;}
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
    fig.update_xaxes(title=x_title, gridcolor=GRID, linecolor=AXIS, tickfont={"color": INK_2})
    fig.update_yaxes(title=y_title, gridcolor=GRID, linecolor=AXIS, tickfont={"color": INK_2}, zeroline=False)
    return fig


# ----- charts --------------------------------------------------------------------------------------


def timeline_figure(
    rows: list[D.TimelineRow],
    campaign: D.Campaign,
    cutoff: int,
    show: D.Showcase | None,
    lines: Sequence[tuple[str, str, str, Sequence[D.Cell]]] = (),
) -> go.Figure:
    """One campaign's scores and actions: a line per arm, or the given ``lines`` (name, colour, dash,
    cells)."""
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
    fig.add_hline(
        y=cutoff,
        line={"color": INK_2, "width": 1, "dash": "dash"},
        annotation={"text": f"cutoff {cutoff}: hold or block", "font": {"color": INK_2}},
        annotation_position="top left",
    )
    fig.add_hline(
        y=50,
        line={"color": AXIS, "width": 1, "dash": "dot"},
        annotation={"text": "step-up at 50", "font": {"color": INK_2}},
        annotation_position="bottom left",
    )
    harm = next(r for r in rows if r.harm)
    _vline(fig, harm.ts, HARM, f"harm (evaluator): {campaign.completion_name}", y=1.0)
    if show is not None and show.campaign.campaign_id == campaign.campaign_id:
        _vline(fig, show.recall.ts, ARM_COLORS[D.ON], f"memory on matches {show.pattern_id}", y=0.12)
    fig.update_yaxes(range=[-3, 103])
    return base_layout(fig, height=420, y_title="risk score")


def _vline(fig: go.Figure, when: object, color: str, text: str, *, y: float) -> None:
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
        xanchor="left",
        xshift=4,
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


def header(demo: D.Demo, show: D.Showcase | None, wi: W.WhatIf | None = None) -> None:
    st.title("Remember the Attacker")
    st.markdown(G.OPENING)
    st.caption(G.status_line(demo))
    if wi is not None:
        text, button = st.columns([5, 1], vertical_alignment="center")
        text.warning(W.banner(wi), icon="🧪")
        button.button(
            "Put it back", key="confirmations-back", on_click=confirm, args=(demo.seed, wi.feed_ids)
        )
    figures = figures_of(demo, show) if wi is None else whatif_figures(wi, show)
    for col, figure in zip(st.columns(len(figures)), figures, strict=True):
        col.metric(**figure, border=True)
    st.caption(
        "The first three figures are the evaluator's view: they come from the labels, read after the run. "
        "The patterns are what memory on itself kept."
    )
    st.info(G.holdout_line(demo), icon="🔒")
    with st.expander(G.INTRO_TITLE, expanded=False):
        st.markdown("\n".join(f"- {line}" for line in G.intro(demo)))


def figures_of(demo: D.Demo, show: D.Showcase | None) -> list[dict[str, Any]]:
    """The header's four figures: memory on against memory off."""
    result = D.comparison(demo)
    off, on = result[D.OFF], result[D.ON]
    w_off, w_on = off.wave(2), on.wave(2)
    if show is None:
        case = {
            "label": "Showcase",
            "value": "none",
            "help": "Memory gained nothing on this world's wave 2.",
        }
    else:
        never = show.lead.off_never_flagged
        case = {
            "label": f"{show.campaign.campaign_id} flagged " + ("before harm" if never else "earlier"),
            "value": D.fmt_minutes(show.lead.minutes),
            "delta": "memory off never flags it" if never else D.lead_text(show.lead),
            "help": "The memory arm's first hold or block on the showcase, against the arm without memory, "
            "or against the harm when the arm without memory never flags it.",
            **QUIET,
        }
    return [
        {
            "label": "Wave 2 caught early",
            "value": f"{w_on.before} of {w_on.campaigns}",
            "help": WAVE_2_HELP,
            **versus(w_on.before - w_off.before, w_off.before, better="up"),
        },
        case,
        {
            "label": "Genuine customers flagged",
            "value": f"{on.genuine_flagged} of {on.genuine_cohort}",
            "help": GENUINE_HELP,
            **versus(on.genuine_flagged - off.genuine_flagged, off.genuine_flagged, better="down"),
        },
        {
            "label": "Patterns learned",
            "value": f"{len(demo.runs[D.ON].pattern_feed)}",
            "delta": "memory off keeps none",
            "help": PATTERNS_HELP,
            **QUIET,
        },
    ]


def whatif_figures(wi: W.WhatIf, show: D.Showcase | None) -> list[dict[str, Any]]:
    """The same four figures without the withheld confirmations, against all confirmations."""
    before, after = (D.comparison(d)[D.ON] for d in (wi.base, wi.demo))
    figures = figures_of(wi.demo, None)
    than = "all confirmations"
    figures[0] |= versus(
        after.wave(2).before - before.wave(2).before, before.wave(2).before, better="up", than=than
    )
    if show is not None:
        value, delta = W.lead_change(wi, show)
        figures[1] = figures_of(wi.base, show)[1] | {"value": value, "delta": delta}
    figures[2] |= versus(
        after.genuine_flagged - before.genuine_flagged, before.genuine_flagged, better="down", than=than
    )
    figures[3] |= {"delta": f"{len(wi.base.runs[D.ON].pattern_feed)} {W.EVERY}"}
    return figures


def versus(diff: int, base: int, *, better: str, than: str = "memory off") -> dict[str, Any]:
    """A metric's delta against ``than``; no change is grey, no arrow."""
    if diff == 0:
        return {"delta": f"same as {than} ({base})", **QUIET}
    color = "normal" if better == "up" else "inverse"
    return {"delta": f"{diff:+d} vs {than} ({base})", "delta_color": color, "delta_arrow": "auto"}


def journey_tab(demo: D.Demo, show: D.Showcase | None) -> None:
    if show is None:
        st.warning("On this world memory flagged no wave-2 campaign earlier; pick a campaign below.")
    else:
        st.subheader("One confirmed attack, a later campaign, two arms")
        st.caption(
            "Evaluator's view: campaigns, crews, rings, victims and outcomes come from the labels, read "
            "after the run. The arms saw only events and the analyst's confirmations: memory on knew "
            "only that the case matched a confirmed pattern."
        )
        st.info(f"{G.choice(demo, show)}\n\n{G.price(demo)}")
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
    campaign = pick_campaign(demo, show)
    rows = D.timeline(demo, campaign)
    st.plotly_chart(
        timeline_figure(rows, campaign, demo.cutoff, show), width="stretch", config={"displaylogo": False}
    )
    st.caption(
        "Each point is one event of the campaign; the line is each arm's risk score, the marker its action "
        "(○ allow, ◆ step-up, ■ hold, ✕ block). The arms saw these events unlabelled, mixed with every "
        "other customer's; the evaluator picked them out from the labels after the run."
    )
    table = [
        {
            "Step": r.index,
            "Time (UTC)": D.fmt_ts(r.ts),
            "Channel": r.channel,
            "What happened (seen by both arms)": r.summary,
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

    if show is not None and show.feed_id is not None:
        st.subheader("What if the analyst had not confirmed it?")
        st.markdown(W.invitation(show))
        st.button(
            f"Replay without {show.feed_id}",
            key="confirmations-withhold",
            on_click=withhold,
            args=(demo.seed, show.feed_id),
        )


def pick_campaign(demo: D.Demo, show: D.Showcase | None) -> D.Campaign:
    campaigns = list(demo.world.campaigns)
    return st.selectbox(
        "Campaign on the timeline (evaluator's choice, from the labels)",
        campaigns,
        index=campaigns.index(show.campaign) if show else 0,
        key="campaign",
        format_func=lambda c: (
            f"{c.title} · wave {c.wave}" + ("  ← showcase" if show and c == show.campaign else "")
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


def withhold(seed: int, feed_id: str) -> None:
    st.session_state[confirmation_key(seed, feed_id)] = False


def confirm(seed: int, feed_ids: Sequence[str]) -> None:
    for feed_id in feed_ids:
        st.session_state[confirmation_key(seed, feed_id)] = True


def confirmations(demo: D.Demo, show: D.Showcase | None) -> tuple[str, ...]:
    """The sidebar's switches, one per analyst confirmation, all on at first; returns the withheld ones."""
    st.header("Analyst confirmations")
    st.caption(W.switch_text(show))
    withheld = []
    for item in demo.world.feed:
        key = confirmation_key(demo.seed, item.feed_id)
        st.session_state.setdefault(key, True)
        if not st.toggle(W.switch_label(item), key=key):
            withheld.append(item.feed_id)
    return tuple(withheld)


def whatif_tab(wi: W.WhatIf, show: D.Showcase | None) -> None:
    """The first tab while a confirmation is withheld: one campaign before and after, every wave-2 campaign,
    the genuine customers and both replays' reasons."""
    st.subheader("What if the analyst had not confirmed it?")
    st.caption(
        "Evaluator's view: campaigns, outcomes and genuine customers come from the labels, read after the "
        "run. The replay got only the events and the shorter analyst feed."
    )
    st.markdown(W.summary(wi))
    sides = (
        ("Memory on, all confirmations", ARM_COLORS[D.ON], "solid", wi.base),
        (f"Memory on, {W.without(wi)}", WHAT_IF, "dash", wi.demo),
    )
    campaign = pick_campaign(wi.base, show)
    event_id = W.compared_at(wi, campaign)
    for col, (name, color, _, demo) in zip(st.columns(2, gap="large"), sides, strict=True):
        with col.container(border=True):
            st.markdown(pill(name, color), unsafe_allow_html=True)
            st.markdown(W.side(demo, campaign, event_id))
    st.markdown(
        "**Every wave-2 campaign, and any wave-1 campaign that changed: what is lost, what stays, and why**"
    )
    st.table(W.table(wi), hide_header=False)
    st.markdown(W.genuine_text(wi))
    rows = D.timeline(wi.base, campaign)
    cells = [[r.cells[D.ON] for r in D.timeline(demo, campaign)] for *_, demo in sides]
    lines = [(name, color, dash, c) for (name, color, dash, _), c in zip(sides, cells, strict=True)]
    st.plotly_chart(
        timeline_figure(rows, campaign, wi.demo.cutoff, None, lines),
        width="stretch",
        config={"displaylogo": False},
    )
    st.subheader("Why? The decision trace, before and after")
    row = pick_step(rows, campaign, campaign.event_ids.index(event_id) + 1)
    for col, (name, color, _, demo) in zip(st.columns(2, gap="large"), sides, strict=True):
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
            f"Both arms flag at the cutoff {demo.cutoff}, fitted on the tuning worlds so that at most 5% "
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
    items = [i for i in cases if i.flagged] if only_flagged else cases
    if only_recognised:
        items = [i for i in items if i.case_id in recognised]
    flagged = sum(i.flagged for i in cases)
    st.caption(
        f"{len(cases)} cases opened before wave 3, {flagged} of them with a hold or block (score ≥ "
        f"{run.cutoff}), {sum(i.case_id in recognised for i in cases)} where memory recognised a confirmed "
        "pattern. Cases are alerts for an analyst whatever the cutoff; a hold is temporary, and a "
        "block needs a confirmed pattern or at least two independent channels."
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


def activity_tab(demo: D.Demo) -> None:
    st.subheader("Activity feed")
    arm = (
        st.segmented_control("Arm", D.ARMS, default=D.ON, format_func=D.ARM_NAMES.get, key="feed-arm") or D.ON
    )
    kinds = st.pills(
        "Show",
        list(D.ACTIVITY_KINDS),
        default=list(D.ACTIVITY_KINDS),
        selection_mode="multi",
        format_func=D.ACTIVITY_KINDS.get,
    )
    newest = st.toggle("Newest first", value=True, key="feed-newest")
    items = [a for a in D.activity_feed(demo, arm) if a.kind in (kinds or [])]
    if newest:
        items.reverse()
    st.dataframe(
        [
            {
                "Time (UTC)": D.fmt_ts(a.ts),
                "Kind": D.ACTIVITY_KINDS[a.kind],
                "What": a.title,
                "Detail": a.detail,
            }
            for a in items
        ],
        hide_index=True,
        width="stretch",
        height=520,
    )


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


def main() -> None:
    if st is None:
        raise SystemExit("The demo UI needs the ui extra: uv run --extra ui rta demo")
    args = parse_args()
    load = st.cache_resource(show_spinner=False)(get_demo)
    st.set_page_config(page_title="Remember the Attacker · demo", page_icon="🛡️", layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)
    with st.sidebar:
        st.header("Replay")
        seed = st.selectbox(
            "Development world",
            DEVELOPMENT_SEEDS,
            index=DEVELOPMENT_SEEDS.index(world_in_address(args.seed)),
            key="world",
            help="Seeds 100-119; ?world=100 at the end of the page's address opens world 100. The "
            "reported worlds are not shown; their results are in docs/results.md.",
        )
        if str(seed) != st.query_params.get("world", str(args.seed)):
            st.query_params["world"] = str(seed)  # the address follows the picker, so it can be shared
        st.markdown(
            f"**{D.ARM_NAMES[D.OFF]}**: {D.ARM_SHAPES[D.OFF]}.  \n"
            f"**{D.ARM_NAMES[D.ON]}**: {D.ARM_SHAPES[D.ON]}."
        )
        st.markdown("**Actions**  \n○ allow · ◆ step-up · ■ hold · ✕ block  \nA flag is a hold or a block.")
        st.caption(
            "What the arms saw: events, the analyst feed, their own decisions and traces. The evaluator's "
            "view (campaigns, outcomes, verdicts) comes from the labels, read only after the run, and is "
            "always marked as such."
        )
    try:
        with st.spinner(f"Replaying world {seed} with memory off and on (rules agents, FakeMeko)…"):
            demo = load(str(args.runs), seed)
    except D.DemoDataError as exc:
        st.error(f"The replays cannot be shown: {exc}")
        st.stop()
    show = D.pick_showcase(demo)
    with st.sidebar:
        withheld = confirmations(demo, show)
    wi, every = None, demo
    if withheld:
        replay = st.cache_resource(show_spinner=False, max_entries=16)(get_whatif)
        with st.spinner(f"Replaying world {seed} without {', '.join(withheld)} (rules agents, FakeMeko)…"):
            wi = replay(seed, withheld, demo)
        demo = wi.demo  # every tab but the last shows the what-if replay
    header(demo, show, wi)
    tabs = st.tabs(
        [
            "From wave 1 to wave 2",
            "Memory on vs off",
            "Analyst queue",
            "Activity feed",
            "What memory learned",
            "Meko context",
        ]
    )
    with tabs[0]:
        if wi is None:
            journey_tab(demo, show)
        else:
            whatif_tab(wi, show)
    if wi is not None:
        for tab in tabs[1:5]:
            tab.caption(W.tab_note(wi))
        tabs[5].caption(W.MEKO_NOTE)
    with tabs[1]:
        comparison_tab(demo)
    with tabs[2]:
        queue_tab(demo)
    with tabs[3]:
        activity_tab(demo)
    with tabs[4]:
        learning_tab(demo)
    with tabs[5]:
        meko_tab(every, args.runs, show)


# Streamlit runs this file as the main script; importing it (as the tests do) runs nothing.
if __name__ == "__main__":
    main()
