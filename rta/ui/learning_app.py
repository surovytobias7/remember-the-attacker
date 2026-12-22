"""The Meko context tab's "What the system learned" section: a layout over ``rta.ui.learning``."""

from __future__ import annotations

from rta.ui import data as D
from rta.ui import gaps
from rta.ui import guide as G
from rta.ui import learning as L
from rta.ui import meko as M
from rta.ui.gaps_app import gaps_section

try:
    import streamlit as st
except ModuleNotFoundError:  # the ui extra is missing: the module imports, but cannot run
    st = None  # type: ignore[assignment]


def learning_section(meko: M.MekoRun, show: D.Showcase | None) -> None:
    """Confirmed, written down, matched again, and what is still unknown; then every card with its text and
    uses, and the retrieval gaps."""
    st.markdown("#### What the system learned, and who confirmed it")
    card = L.featured(meko.cards, show.pattern_id if show is not None else None)
    if card is None:
        st.caption("The analyst confirmed no attack in the shown period, so no pattern card was written.")
        gaps_section(meko.gaps)
        return
    case_id = M.first_flag_case(meko, [show.flag.event_id]) if show is not None else None
    steps = [*L.story(card, case_id), gaps.unknown_step(meko.gaps, meko.last)]
    for col, step in zip(st.columns(len(steps)), steps, strict=True):
        with col.container(border=True):
            st.markdown(
                f'<div class="rta-step-when">{step.when}</div><div class="rta-step-title">{step.title}</div>',
                unsafe_allow_html=True,
            )
            st.write(step.text)
    st.markdown("**Pattern cards in the knowledge base (memory on)**")
    st.dataframe(
        [
            {
                "Card": c.filename,
                "Confirmed by": c.feed_id,
                "Written (UTC)": D.fmt_ts(c.confirmed_at),
                "Steps": f"{c.steps} over {D.plural(c.channels, 'channel')}",
                "Stored": "✓ indexed" if c.stored else f"✗ {c.state}",
                "Cases that matched its pattern": ", ".join(
                    f"{u.case_id} ({G.HOW_NAMES[u.how]})" for u in c.uses
                )
                or "none yet",
                "Also found by their own search": f"{sum(u.returned for u in c.uses)} of {len(c.uses)} cases"
                if c.uses
                else "",
            }
            for c in meko.cards
        ],
        hide_index=True,
        width="stretch",
    )
    st.caption(L.CARD_NOTE)
    for c in meko.cards:
        with st.expander(f"Read the card {c.filename}", expanded=False):
            st.markdown(L.shown_markdown(c.text))
    gaps_section(meko.gaps)
