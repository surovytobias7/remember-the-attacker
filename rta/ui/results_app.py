"""A read-only page of the frozen v1 results (docs/results.md), from the evaluator's report.

    uv run --extra ui streamlit run rta/ui/results_app.py --server.showEmailPrompt false

Another report goes after ``--``: ``-- --report <eval.json>`` (default data/generated/eval/eval.json).
Without the option, Streamlit's first run on a machine waits in the terminal for an email address.

It reads one ``eval.json`` written by ``rta eval --frozen`` and shows the same three charts as
``docs/images/results/`` (drawn by ``rta.eval.charts``) with the tables behind them. It replays
nothing, loads no run and calls no model or Meko. It is separate from the demo (``rta/ui/app.py``),
which shows development worlds only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rta.eval import charts as C

try:
    import streamlit as st
except ModuleNotFoundError:  # the ui extra is missing: the module imports, but cannot run
    st = None  # type: ignore[assignment]

DEFAULT_REPORT = Path("data/generated/eval/eval.json")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args, _ = parser.parse_known_args(sys.argv[1:])
    return args


def detection_rows(results: C.FrozenResults) -> list[dict[str, str]]:
    rows = []
    for a in (*results.arms, *results.poisoning_arms):
        row = {"Arm": a.name, "What it is": C.ARM_LABELS[a.name], "Cutoff": str(a.tau)}
        for w, k, n in zip(C.WAVES, a.caught, a.campaigns, strict=True):
            row[f"Wave {w} caught early"] = f"{k}/{n}"
        rate = C.format_pct(a.benign_rate)
        row["Benign customers flagged"] = f"{a.benign_flagged}/{a.benign_total} ({rate})"
        row["Worlds over budget"] = str(a.worlds_over_budget)
        rows.append(row)
    for name in C.POISONING_ARMS if not results.poisoning_arms else ():  # a report without their rows
        row = {"Arm": name, "What it is": C.ARM_LABELS[name], "Cutoff": str(results.tau[name])}
        row |= {f"Wave {w} caught early": "H6 only" for w in C.WAVES}
        row |= {"Benign customers flagged": "H6 only", "Worlds over budget": "H6 only"}
        rows.append(row)
    return rows


def comparison_rows(results: C.FrozenResults) -> list[dict[str, str]]:
    def row(t: C.Comparison, holm: str) -> dict[str, str]:
        wave = f", wave {t.wave}" if t.wave else ""
        return {
            "Test": t.name,
            "Difference": f"{t.treatment} - {t.baseline}{wave}",
            "sum d": str(t.sum_d),
            "p": C.format_p(t.p),
            "p (Holm)": holm,
            "Verdict": t.verdict,
        }

    rows = [row(results.primary, "not adjusted (tested alone)") | {"Test": "Primary"}]
    rows += [row(t, C.format_p(t.p_holm if t.p_holm is not None else 1.0)) for t in results.family]
    return rows


def render(results: C.FrozenResults) -> None:
    images = C.render_charts(results)
    a, c = results.arm("A"), results.arm("C")
    st.title("Frozen v1 results")
    stamp = C.version_stamp(results)
    st.caption(C.source_note(results))
    st.markdown(
        f"Arm C (shared memory of signals and confirmed attack patterns) caught **{c.caught[1]} of"
        f" {c.campaigns[1]}** wave-2 campaigns before the harm, against **{a.caught[1]}** for arm A"
        f" (no memory): lift {results.lift_pp:+.1f} pp, exact two-sided sign-flip p ="
        f" {C.format_p(results.primary.p)}, false-alarm guard"
        f" {'passes' if results.guard_passes else 'fails'}. Verdict: *{results.primary.verdict}*."
    )
    st.warning(
        f"Where memory struggled: on wave 3 (new playbooks and new infrastructure) C caught"
        f" {c.caught[2]}/{c.campaigns[2]} against A's {a.caught[2]}/{a.campaigns[2]}"
        f" (H2: p = {C.format_p(results.test('H2').p)}, Holm-adjusted"
        f" p = {C.format_p(results.test('H2').p_holm or 1.0)}, so no difference is established either"
        f" way). All runs used {', '.join(results.backends)} (N_live {results.n_live}); a live"
        " replication of arm C on Meko is planned for January 2027."
    )
    st.image(images["early-catches.png"], caption="Campaigns caught before the harm, per wave")
    st.image(images["benign-flags.png"], caption="Genuine customers flagged, against the budget")
    st.image(images["poisoning.png"], caption="Decisions citing an injected claim, D against D-naive")
    st.subheader("Per arm")
    st.table(detection_rows(results))
    st.caption(stamp)
    st.subheader("Pre-registered tests")
    st.table(comparison_rows(results))
    st.caption(stamp)
    st.caption("Full write-up and limitations: docs/results.md.")


def main() -> None:
    if st is None:
        raise SystemExit("The results page needs the ui extra: uv run --extra ui streamlit run ...")
    args = parse_args()
    st.set_page_config(page_title="Remember the Attacker · results", page_icon="🛡️", layout="wide")
    try:
        results = C.load_results(args.report)
    except C.ResultsError as exc:
        st.error(f"The results cannot be shown: {exc}")
        st.stop()
    render(results)


# Streamlit runs this file as the main script; importing it (as the tests do) runs nothing.
if __name__ == "__main__":
    main()
