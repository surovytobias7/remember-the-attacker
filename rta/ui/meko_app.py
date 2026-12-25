"""The demo's "Meko context" tab: a layout over ``rta.ui.meko``'s and ``rta.ui.parts``' view models. The six
parts of Meko for one case are in sight; every detail is in a fold.

``rta.ui.app`` calls :func:`meko_tab` from its tab list; everything shown comes from ``rta.ui.meko``
(the counts and the case context) and ``rta.ui.data`` (the evaluator's verdict on a case).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from rta.ui import data as D
from rta.ui import guide as G
from rta.ui import learning as L
from rta.ui import meko as M
from rta.ui import parts as P
from rta.ui.learning_app import learning_section

try:
    import plotly.graph_objects as go
    import streamlit as st
except ModuleNotFoundError:  # the ui extra is missing: the module imports, but cannot run
    go = st = None  # type: ignore[assignment]

BAR, INK, GRID = "#f47230", "#191919", "#e7e7e7"  # memory on's colour; one series, labelled directly
FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'
ACCEPTED = {True: "✓ accepted", False: "✗ not accepted"}


def _load(runs: str, seed: int) -> dict[str, M.MekoRun]:
    return M.load_meko(Path(runs), seed)


def calls_figure(calls: dict[str, int]) -> go.Figure:
    tools = [t for t in M.TOOLS if t in calls]
    fig = go.Figure(
        go.Bar(
            x=[calls[t] for t in tools],
            y=tools,
            orientation="h",
            marker={"color": BAR, "cornerradius": 4},
            text=[str(calls[t]) for t in tools],
            textposition="outside",
            textfont={"color": INK},
            cliponaxis=False,  # a label past the axis runs into the margin instead of being cut
            hovertemplate="%{y}: %{x} calls<extra></extra>",
            name="Meko calls, memory on",
        )
    )
    top = max([*calls.values(), 1])
    fig.update_layout(
        height=60 + 34 * max(len(tools), 1),
        margin={"l": 10, "r": 30, "t": 10, "b": 30},
        font={"family": FONT, "color": INK, "size": 13},
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        showlegend=False,
        yaxis={"autorange": "reversed"},
        xaxis={"range": [0, top * 1.15], "gridcolor": GRID, "title": "calls"},
    )
    return fig


def usage_section(runs: dict[str, M.MekoRun]) -> None:
    used = {arm: M.usage(runs[arm]) for arm in D.ARMS}
    rows = []
    for off, on in zip(used[D.OFF].features, used[D.ON].features, strict=True):
        rows.append(
            {
                "Meko feature": on.feature,
                "Tools": on.tools,
                "Datapack": on.datapack,
                "What is counted": on.unit,
                D.ARM_NAMES[D.OFF]: off.count,
                D.ARM_NAMES[D.ON]: on.count,
                "Memory on, in detail": on.detail,
            }
        )
    with st.container(key="meko-usage"):  # the app's style gives its last column more room
        st.table(rows, hide_header=False)  # it wraps the long details instead of cutting them off
    calls, off_calls = used[D.ON].calls(), used[D.OFF].calls()
    st.markdown("##### Every Meko call, by agent, datapack and tool")
    _calls_section(used, calls, off_calls)


def _calls_section(used: dict[str, M.MekoUsage], calls: dict[str, int], off_calls: dict[str, int]) -> None:
    a, b = st.columns([4, 3], gap="medium")
    with a:
        st.markdown("**Who reads and writes which datapack (memory on)**")
        st.table(  # like the table beside it: it wraps, and shows every row
            [
                {"Agent": x.agent, "Datapack": x.datapack, "Reads or writes": x.operation,
                 "Tool": x.tool, "Calls": x.count}
                for x in used[D.ON].access
            ],
            hide_header=False,
        )  # fmt: skip
        st.caption(
            "Every channel agent writes the signals it raised; the decider reads both datapacks, "
            "writes the confirmed patterns and logs one decision turn per case update; the curator "
            "writes each confirmed pattern's card and looks into the retrieval gaps. Memory off "
            "makes no Meko call at all."
        )
    with b:
        st.markdown("**Meko calls per tool (memory on, waves 1 and 2)**")
        if calls:
            st.plotly_chart(calls_figure(calls), width="stretch", config={"displaylogo": False})
        st.table(
            [
                {"Tool": t, D.ARM_NAMES[D.OFF]: off_calls.get(t, 0), D.ARM_NAMES[D.ON]: calls.get(t, 0)}
                for t in M.TOOLS
            ],
            hide_header=False,
        )


def _hits_table(hits: Sequence[M.Hit], label: str) -> None:
    st.table(
        [
            {
                "Memory id": h.memory_id,
                "Search score": "" if h.score is None else f"{h.score:.4f}",
                label: h.source,
                "Verification by code": ACCEPTED[h.accepted],
                "Why": h.verdict,
            }
            for h in hits
        ],
        hide_header=False,
    )


def _read(read: M.Read) -> None:
    label = "Written by" if read.datapack == M.SIGNALS else "Pattern"
    st.markdown(
        f"`{read.tool}` in the **{read.datapack}** datapack, by `{read.agent}`. Query: “{read.query}”"
    )
    if not read.hits:
        st.caption(read.empty.capitalize() + ".")
        return
    checked, listed = M.split_hits(read)
    if checked:
        _hits_table(checked, label)
    if listed:
        best = max((h.score for h in listed if h.score is not None), default=None)
        with st.expander(G.listed_text(len(listed), best)):
            _hits_table(listed, label)


def _update(n: int, update: M.UpdateContext, flagged: bool, arm: str) -> None:
    accepted = sum(h.accepted for read in update.reads for h in read.hits)
    title = (
        f"Update {n}: {update.event_id} at {D.fmt_ts(D.parse_ts(update.ts))} · score {update.score} · "
        f"{D.ACTION_NAMES[update.action]} · "
        f"{G.update_counts(len(update.reads), accepted, len(update.written))}"
    )
    with st.expander(title, expanded=flagged):
        st.markdown("**Memory reads**")
        if update.no_read:
            st.caption(update.no_read.capitalize() + ".")
        for read in M.accepted_first(update.reads):
            _read(read)
        if update.reads:
            st.caption("Search scores are recorded only: verification by code decides, never a score.")
        if update.playbook is not None:
            p = update.playbook
            st.markdown(f"**Fraud playbook.** {p.title}, section {p.section}")
            st.markdown("\n".join(f"> {line}" if line else ">" for line in p.text.split("\n")))
            origin = G.playbook_origin(p.source, arm, p.score)
            st.caption(f"{origin} Explanation only: it changes no score or action.")
        for ref in update.cards:
            st.markdown(f"**Pattern card.** {L.card_ref_text(ref)}")
        if update.gap is not None:
            st.markdown(f"**Retrieval gap.** {update.gap}")
        st.markdown("**Memories written**")
        if update.written:
            st.dataframe(
                [
                    {"Memory id": w.memory_id, "Agent": w.agent, "Channel": w.channel, "Datapack": w.datapack}
                    for w in update.written
                ],
                hide_index=True,
                width="stretch",
            )
        else:
            st.caption("None at this update.")
        turn = f"`{update.turn_id}`" if update.turn_id else "none (memory is off)"
        artifacts = ", ".join(f"`{a}`" for a in update.artifacts) or M.NO_ARTIFACT
        sha = f" Case-file sha256 `{update.case_file_sha256}`." if update.case_file_sha256 else ""
        st.markdown(f"**Decision trace.** Conversation turn {turn}. Case-file artifact: {artifacts}.{sha}")


def pick_case(
    demo: D.Demo, runs: dict[str, M.MekoRun], show: D.Showcase | None
) -> tuple[str, M.CaseContext | None]:
    """The arm and the case that the tab shows: with memory on and the chosen example's case at first.

    A case that the viewer picked stays when the arm changes. The two runs number their cases on their own,
    so it is found again by its first event."""
    left, right = st.columns([5, 2], vertical_alignment="bottom")
    arm = (
        right.segmented_control("Arm", D.ARMS, default=D.ON, format_func=D.ARM_NAMES.get, key="meko-arm")
        or D.ON
    )
    meko = runs[arm]
    cases = M.case_ids(meko)
    if not cases:
        left.caption("This run opened no case with an update.")
        return arm, None
    by_event = demo.runs[arm].decision_by_event
    default = by_event[show.flag.event_id]["case_id"] if show is not None else None
    picked = by_event.get(st.session_state.get(f"meko-picked-{demo.seed}"), {}).get("case_id")
    opens_on = picked if picked in cases else default
    queue = G.queue_index(demo.runs[arm])
    recognised = G.recognised_cases(demo.runs[arm])
    case_id = left.selectbox(
        "Case (account · most severe action · recognised patterns)",
        cases,
        index=cases.index(opens_on) if opens_on in cases else 0,
        key="meko-case" if arm == D.ON else "meko-case-off",  # one key would keep the other run's label
        format_func=lambda c: G.case_label(c, queue.get(c), recognised.get(c, ())),
        help="Each label gives the case's account, its most severe action and, after "
        f"{G.RECOGNISED}, the confirmed patterns memory recognised in it. The tab opens on the case of the "
        "chosen example when there is one (see One attack, step by step).",
    )
    context = M.case_context(meko, case_id)
    if case_id != opens_on:
        st.session_state[f"meko-picked-{demo.seed}"] = context.updates[0].event_id
    return arm, context


def parts_section(meko: M.MekoRun, context: M.CaseContext, pairs: Sequence[tuple[str, str]]) -> None:
    """The six parts of Meko, three in a row: what is stored for the case, and in waves 1 and 2."""
    parts = P.parts(meko, context, pairs)
    for row in (parts[:3], parts[3:]):
        for col, part in zip(st.columns(3), row, strict=True):
            with col.container(border=True, height="stretch", key=f"meko-part-{part.name.replace(' ', '-')}"):
                st.markdown(
                    f'<div class="rta-step-title">{part.name}</div>'
                    f'<div class="rta-part">{part.case}</div>'
                    f'<div class="rta-part-more">Replay, waves 1-2: {part.replay}<br>{part.tools}</div>',
                    unsafe_allow_html=True,
                )


def case_section(demo: D.Demo, arm: str, context: M.CaseContext, pairs: Sequence[tuple[str, str]]) -> None:
    """The case update by update: what each one read, wrote and logged."""
    st.caption(G.case_section_note(arm))
    st.caption(P.case_line(context, pairs))
    st.markdown("**Decision trace: one conversation turn per case update**")
    st.dataframe(
        [
            {
                "Update": u.event_id,
                "Time (UTC)": D.fmt_ts(D.parse_ts(u.ts)),
                "Score": u.score,
                "Action": D.ACTION_NAMES[u.action],
                "Conversation turn": u.turn_id or "none (memory off)",
                "Case-file artifact": ", ".join(u.artifacts) or "none",
            }
            for u in context.updates
        ],
        hide_index=True,
        width="stretch",
    )
    if not any(u.artifacts for u in context.updates):
        st.caption(f"Case-file artifact: {M.NO_ARTIFACT}.")
    else:
        st.caption("Each case file's sha256 is also in its conversation turn's metadata.")
    first_flag = next((u.event_id for u in context.updates if u.action in D.FLAGS), None)
    for n, update in enumerate(context.updates, start=1):
        _update(n, update, update.event_id == first_flag, arm)
    with st.expander("Evaluator's view: what this case really was (labels, after the run)"):
        st.markdown(D.queue_truth(demo, demo.runs[arm], context.case_id))


def walkthrough_section(runs: dict[str, M.MekoRun], seed: int) -> None:
    markdown = M.showcase_walkthroughs(runs)
    st.caption(
        "`rta walkthrough --pick showcase` over these two replays: a wave-2 campaign, if there is one, that "
        "memory on flagged earlier than memory off once its case had matched a confirmed attack, by its "
        "steps (recalled by a search) or by an exact identifier (looked up in process; the walkthrough says "
        "which); a genuine customer blocked, held or stepped up; and a cross-channel case. The command has a "
        "rule of its own, so on some worlds its first case is not the demo's. Each walkthrough starts with "
        "the evaluator's short table, *At a glance*, and ends with the evaluator's view, both under headings "
        "of their own."
    )
    st.download_button(
        "Download the showcase walkthroughs (Markdown)",
        data=markdown,
        file_name=M.walkthrough_filename(seed),
        mime="text/markdown",
        key="meko-walkthroughs",
    )
    with st.container(height=600):  # they are long: they scroll in a box of their own
        st.markdown(markdown)


def meko_tab(demo: D.Demo, runs: Path, show: D.Showcase | None) -> None:
    with st.container(gap="xsmall"):  # close together: on world 105 all of it opens as one screen
        _meko_tab(demo, runs, show)


def _meko_tab(demo: D.Demo, runs: Path, show: D.Showcase | None) -> None:
    with st.container(key="meko-notice"):
        st.info(M.FAKE_MEKO_NOTE)
    try:
        loaded = st.cache_resource(show_spinner=False)(_load)(str(runs), demo.seed)
    except D.DemoDataError as exc:
        st.error(f"The replays cannot be shown: {exc}")
        return
    arm, context = pick_case(demo, loaded, show)
    if context is not None:
        pairs = G.recognised_cases(demo.runs[arm]).get(context.case_id, ())
        if note := G.choice_note(demo, show, arm, context.case_id):
            st.markdown(f'<div class="rta-choice">{note}</div>', unsafe_allow_html=True)
        parts_section(loaded[arm], context, pairs)
        with st.expander("This case, update by update", key="meko-fold-case"):
            case_section(demo, arm, context, pairs)
    with st.expander("What the system learned, and what it could not find", key="meko-fold-learned"):
        learning_section(loaded[D.ON], show)
    with st.expander("How Meko is used: every feature, agent and call", key="meko-fold-usage"):
        usage_section(loaded)
    with st.expander("Trace walkthroughs, to read or download", key="meko-fold-walkthroughs"):
        walkthrough_section(loaded, demo.seed)
