"""The Meko context tab's "What our agents could not find" section: a layout over ``rta.ui.gaps``."""

from __future__ import annotations

from rta.ui import data as D
from rta.ui import gaps as G

try:
    import streamlit as st
except ModuleNotFoundError:  # the ui extra is missing: the module imports, but cannot run
    st = None  # type: ignore[assignment]


def gaps_section(view: G.GapsView) -> None:
    """The gaps a confirmation was checked against, then every gap not closed with what would close it."""
    st.markdown("#### What our agents could not find")
    if not view.gaps:
        st.caption("Every stepped-up, held or blocked case in the shown period had a confirmed pattern.")
        return
    for n, gap in enumerate(G.settled(view)):  # the first in the open, the others folded
        title = f"{gap.case_id}, before and after a confirmation ({G.status_text(gap)})"
        with st.container(border=True) if n == 0 else st.expander(title):
            if n == 0:
                st.markdown(f"**{title}**")
            for line in G.resolution_story(gap):
                st.markdown(line)
    if view.unsettled:
        st.markdown(f"**Retrieval gaps not closed ({len(view.unsettled)}), the most severe first**")
        st.table(G.table(view.unsettled[: G.IN_SIGHT]), hide_header=False)
        rest = view.unsettled[G.IN_SIGHT :]
        if rest:
            with st.expander(f"The other {D.plural(len(rest), 'gap')} not closed"):
                st.table(G.table(rest), hide_header=False)
        with st.expander("What each of these cases searched for, and the search log's rating"):
            st.table(G.search_table(view.unsettled), hide_header=False)
    if view.recognised_later:
        st.caption(
            f"Not listed: {D.plural(len(view.recognised_later), 'case')} that a confirmed pattern explained "
            f"at a later update of the same case ({', '.join(view.recognised_later)})."
        )
    st.caption(G.GAP_NOTE)
