"""The demo's tab "Ask why": a layout over ``rta.ui.investigator``.

The question, then the lookups that the agent chose, code's check and our reading of the answer, all beside
the answer with its ids. A switch opens the decision itself, from the run that the investigator read about.
The exchange of two banks is no world of the demo: there it opens the turn that the investigator read.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

from rta.investigate.recorded import READING, SINCE, recorded
from rta.investigate.session import NotASession
from rta.investigate.world import build
from rta.ui import data as D
from rta.ui import investigator as I

try:
    # st.table imports pandas when it draws. A click just then starts a second run of the page beside that
    # import, and its charts would find half a pandas. So it is imported before anything is drawn.
    import pandas  # noqa: F401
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


def get_decided(seed: int, _world: D.World) -> D.Demo:
    return I.as_decided(_world, asyncio.run(build()))


def investigator_tab(demo: D.Demo, why: Why) -> None:
    """The tab. Only opening the alert needs ``demo``, the other tabs' replay, for its events."""
    st.fragment(_tab)(demo, why)


def _tab(demo: D.Demo, why: Why) -> None:
    try:
        sessions = recorded()
    except (OSError, NotASession) as exc:
        st.error(f"The recorded sessions cannot be shown: {exc}")
        return
    number = st.segmented_control(
        "The analyst asks",
        I.ORDER,
        default=I.ORDER[0],
        format_func=I.SHORT.__getitem__,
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
        _beside(session, SINCE.get(number, ""))
    with st.expander("Everything that came back, and what code found about it"):
        st.markdown("".join(map(I.finding_html, I.long_findings(session))), unsafe_allow_html=True)
        if rows := I.returned(session):
            st.table(rows, hide_header=False)
    _alert(session, demo, why)


def _beside(session: Any, since: str) -> None:
    """For a question about cases: the answer's list beside the one that code made afterwards."""
    found = I.beside(session, since)
    if found is None:
        return
    st.markdown("**Its cases beside code's own list**, made after the answer. The investigator never saw it.")
    (st.success if found.same else st.warning)(found.result)
    if found.rows:
        st.table(list(found.rows), hide_header=False)
    st.caption(" ".join(found.notes))


def _alert(session: Any, demo: D.Demo, why: Why) -> None:
    event, world = session["question"]["event_id"], session["memory"]["world"]
    if event is None:  # a question about cases, not about one alert
        return
    if I.two_banks(session):  # no world of the demo: the turn itself, as the investigator read it
        text = I.logged(session)
        label = f"Open the decision at {event}, as the detector of {session['memory']['asked_at']} logged it"
        if text and st.toggle(label, key="ask-turn"):
            st.code(text, language=None, wrap_lines=True)
        return
    if demo.seed != world:
        link = f"?world={world}&tab={quote(I.TAB)}"
        st.markdown(f"The alert {event} is in world {world}: [open that world]({link}).")
        return
    if not st.toggle(f"Open the decision at {event}, as detector-2 made it", key="ask-alert"):
        return
    with st.spinner("The two detectors replay (rules agents, FakeMeko)…"):
        decided = st.cache_resource(show_spinner=False)(get_decided)(world, demo.world)
    why(decided, I.why(decided, event))
