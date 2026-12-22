"""The demo's "Meko context" tab: a layout over ``rta.ui.meko``'s view models.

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
    st.markdown("#### How Meko is used")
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
    with st.expander("Every Meko call, by agent, datapack and tool"):
        _calls_section(used, calls, off_calls)


def _calls_section(used: dict[str, M.MekoUsage], calls: dict[str, int], off_calls: dict[str, int]) -> None:
    a, b = st.columns([3, 2], gap="large")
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


def case_section(demo: D.Demo, runs: dict[str, M.MekoRun], show: D.Showcase | None) -> None:
    st.markdown("#### A case's Meko context")
    arm = (
        st.segmented_control("Arm", D.ARMS, default=D.ON, format_func=D.ARM_NAMES.get, key="meko-arm") or D.ON
    )
    meko = runs[arm]
    cases = M.case_ids(meko)
    if not cases:
        st.caption("This run opened no case with an update.")
        return
    default = M.first_flag_case(meko, [show.flag.event_id]) if show is not None else None
    index = cases.index(default) if default in cases else 0
    queue = G.queue_index(demo.runs[arm])
    recognised = G.recognised_cases(demo.runs[arm])
    st.caption(G.case_section_note(arm))
    case_id = st.selectbox(
        "Case (account · most severe action · recognised patterns)",
        cases,
        index=index,
        key="meko-case",
        format_func=lambda c: G.case_label(c, queue.get(c), recognised.get(c, ())),
        help="Opens on the showcase campaign's case when there is one (see the first tab).",
    )
    context = M.case_context(meko, case_id)
    st.caption(
        f"{context.case_id} on {context.account_id}, run `{context.run_id}`: "
        f"{D.plural(len(context.updates), 'case update')}, {M.accepted_text(context)}"
        f"{'' if context.accepted else G.in_process_text(recognised.get(case_id, ()))}."
    )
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
        st.markdown(D.queue_truth(demo, demo.runs[arm], case_id))


def walkthrough_section(runs: dict[str, M.MekoRun], seed: int) -> None:
    st.markdown("#### Showcase trace walkthroughs")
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
    with st.expander("Show the walkthroughs here"):
        st.markdown(markdown)


def meko_tab(demo: D.Demo, runs: Path, show: D.Showcase | None) -> None:
    st.subheader("Meko context")
    st.info(M.FAKE_MEKO_NOTE)
    note = G.choice_note(demo, show)
    if note:
        st.caption(note)
    try:
        loaded = st.cache_resource(show_spinner=False)(_load)(str(runs), demo.seed)
    except D.DemoDataError as exc:
        st.error(f"The replays cannot be shown: {exc}")
        return
    learning_section(loaded[D.ON], show)
    usage_section(loaded)
    case_section(demo, loaded, show)
    walkthrough_section(loaded, demo.seed)
