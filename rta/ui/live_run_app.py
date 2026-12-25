"""The demo's tab "Why Meko?", its recording from live Meko: a layout over ``rta.ui.live_run``."""

from __future__ import annotations

import io
from collections.abc import Callable

from rta.eval.three_decisions import DOCS
from rta.ui import live_run as R

try:
    import streamlit as st
    from PIL import Image  # Streamlit needs it too
except ModuleNotFoundError:  # the ui extra is missing: the module imports, but cannot run
    st = None  # type: ignore[assignment]

Pill = Callable[[str, str], str]  # a name in its colour
SOURCE, STEP = "why-source", "live-step"


def recording() -> R.Recording | None:
    """The recording, if the tab's switch asks for it. The page needs it before the switch is drawn: the line
    under its title and the sidebar say what the tab shows."""
    if st.session_state.get(SOURCE) != R.LIVE:
        return None
    try:
        return st.cache_resource(show_spinner=False)(R.load)()
    except (OSError, ValueError, KeyError) as exc:
        st.error(f"The recording from live Meko cannot be shown: {exc}")
        return None


def switch() -> None:
    st.segmented_control(
        "What this tab shows",
        R.SOURCES,
        default=None if SOURCE in st.session_state else R.TRY,
        key=SOURCE,
        required=True,
        label_visibility="collapsed",
    )


def go(step: str) -> None:
    st.session_state[STEP] = step


def picture(name: str, rows: tuple[tuple[int, int], ...]) -> bytes:
    """The named rows of a portal's picture, one under the other, as a PNG."""
    with Image.open(DOCS / "images" / name) as whole:
        parts = [whole.crop((0, top, whole.width, bottom)) for top, bottom in rows]
    shown = Image.new("RGB", (parts[0].width, sum(p.height for p in parts)))
    y = 0
    for part in parts:
        shown.paste(part, (0, y))
        y += part.height
    out = io.BytesIO()
    shown.save(out, "PNG")
    return out.getvalue()


def live_tab(recording: R.Recording, pill: Pill, color: str) -> None:
    step = st.session_state.get(STEP, R.CATCH)
    shown = recording.decisions[step]
    st.markdown(recording.who)
    with st.container(key="live-action"):
        text, button = st.columns([4, 1.2], vertical_alignment="center")
    (text.warning if step == R.MISS else text.success)(shown.says)
    after = R.STEPS[(R.STEPS.index(step) + 1) % len(R.STEPS)]
    button.button(
        R.NEXT[step],
        key="live-next",
        type="secondary" if after == R.CATCH else "primary",
        on_click=go,
        args=(after,),
    )
    left, right = st.columns([2, 3], gap="medium")
    with left:
        st.markdown(
            f'<div>{pill(shown.detector, color)}<span class="rta-mark">on live Meko</span>'
            f'<div class="rta-verdict">{shown.result}</div>'
            f'<div class="rta-step-ups">Evaluator\'s view: {shown.label}</div></div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            f'<div class="rta-steps">{"".join(map(moment, shown.story))}</div>', unsafe_allow_html=True
        )
        st.caption(shown.evidence)
    with right:
        if step in R.PICTURES:
            name, rows = R.PICTURES[step]
            st.image(st.cache_resource(show_spinner=False)(picture)(name, rows), width="stretch")
            st.caption(R.PICTURED)
        else:
            returned(shown)
    if step in R.PICTURES:
        returned(shown)
    with st.expander("The whole record of this decision"):
        st.code(shown.record, language=None, wrap_lines=True)
        st.caption(
            "The text that the detector stored on Meko, made again from the published trace of the run."
        )
    with st.expander("The whole run, and what speaks against it"):
        st.markdown("\n".join(f"- {line}" for line in recording.limits))
        st.caption(
            "These three decisions in words: docs/three-decisions.md. The run: docs/live-second-detector.md."
        )


def moment(m: R.Moment) -> str:
    decided = f" → {m.decided}" if m.decided else ""
    text = f"{m.at} · {m.what}{decided}"
    return f"<div><b>{text}</b></div>" if m.main else f"<div>{text}</div>"


def returned(shown: R.Decision) -> None:
    st.table(
        [
            {
                "Meko returned": a.name,
                "Memory id": f"`{a.memory_id}`",
                "Search score": f"{a.score:.3f}",
                "What our code did": f"{'✓' if a.accepted else '✗'} {a.verdict}",
            }
            for a in shown.answers
        ],
        hide_header=False,
    )
    st.caption(shown.signals)
