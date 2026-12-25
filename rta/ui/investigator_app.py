"""The demo's tab "Ask why": a layout over ``rta.ui.investigator``.

The question, then the lookups that the agent chose, code's check and our reading of the answer, all beside
the answer with its ids. The alert itself opens in the demo's replay of detector B, which decides the same.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from rta.investigate.recorded import READING, recorded
from rta.investigate.session import NotASession
from rta.ui import data as D
from rta.ui import investigator as I
from rta.ui.two_detectors_app import get_meeting

try:
    import streamlit as st
except ModuleNotFoundError:  # the ui extra is missing: the module imports, but cannot run
    st = None  # type: ignore[assignment]

Why = Callable[[D.Demo, D.WhyView], None]  # the panel "why" of the other tabs

CSS = """
<style>
.rta-ask-step {font-size: 0.9rem; line-height: 1.4; margin-bottom: 0.7rem;}
.rta-ask-claim {font-size: 0.95rem; line-height: 1.4; margin-bottom: 0.55rem;}
.rta-ask-ids {color: #666666; font-size: 0.8rem;}
.rta-ask-step code, .rta-ask-ids code {font-size: 0.78rem; overflow-wrap: anywhere;}
</style>
"""


def investigator_tab(demo: D.Demo, show: D.Showcase | None, why: Why) -> None:
    """The tab. ``demo`` and ``show`` are the first tab's; only opening the alert needs them."""
    st.fragment(_tab)(demo, show, why)


def _tab(demo: D.Demo, show: D.Showcase | None, why: Why) -> None:
    try:
        sessions = recorded()
    except (OSError, NotASession) as exc:
        st.error(f"The recorded sessions cannot be shown: {exc}")
        return
    number = st.segmented_control(
        "The analyst asks",
        list(sessions),
        default=1,
        format_func=lambda n: f"{n}. {I.SHORT[n]}",
        key="ask-question",
        required=True,
    )
    session = sessions[number]
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown(f"#### “{I.plain_markdown(session['question']['text'])}”")
    st.caption(I.intro(session))
    left, right = st.columns([2, 3], gap="medium")
    with left:
        st.markdown(f"**What it chose to look up** ({I.cost(session)})")
        st.markdown("".join(map(I.step_html, I.steps(session))), unsafe_allow_html=True)
        (st.success if I.all_good(session) else st.warning)(I.verdict(session))
        with st.container(border=True):
            st.markdown("**Is the answer right?** Our own reading, with the events and labels it never saw.")
            st.markdown("\n".join(f"- **{name}.** {text}" for name, text in READING[number].items()))
    with right:
        st.markdown("**What it answered**, each statement with its ids")
        st.markdown("".join(map(I.claim_html, I.claims(session))), unsafe_allow_html=True)
        if session["answer"] is not None and session["answer"]["not_found"]:
            st.markdown(f"*Not found out:* {I.plain_markdown(session['answer']['not_found'])}")
    with st.expander("Everything that came back, and what code found about it"):
        st.table(I.returned(session), hide_header=False)
    _alert(session, demo, show, why)


def _alert(session: Any, demo: D.Demo, show: D.Showcase | None, why: Why) -> None:
    event, world = session["question"]["event_id"], session["memory"]["world"]
    if demo.seed != world:
        st.markdown(f"The alert {event} is in world {world}: [open that world](?world={world}).")
        return
    if not st.toggle(f"Open the alert {event} in the replay of detector B (detector-2)", key="ask-alert"):
        return
    with st.spinner("Detector B replays (rules agents, FakeMeko)…"):
        cached = st.cache_resource(show_spinner=False, max_entries=40)(get_meeting)
        replayed = cached(demo.seed, demo, show).demo
    why(replayed, D.why(replayed, D.ON, event))
