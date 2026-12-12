"""The demo UI: a pure-Python data layer (``rta.ui.data``) and a thin Streamlit app (``app.py``).

The data layer reads the outputs of two ``rta run`` replays of one development world (memory off
and memory on) and builds view models. It never imports Streamlit, so it is tested like the rest
of the package; the app only lays the view models out. See docs/ui.md.
"""
