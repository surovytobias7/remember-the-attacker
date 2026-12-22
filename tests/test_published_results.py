"""The published report (``docs/results/eval.json``) and the page that copies its numbers
(``docs/results.md``): the page's tables and every statement with a result number are rebuilt from
the report and must be the page's own. Nothing here builds, replays or scores a world."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from rta.detect.behaviour import CORROBORATION_LIMIT
from rta.detect.memory import RECALL_LIMIT
from rta.eval import charts as C
from rta.eval import published
from rta.eval.report import _p, _pct

DOCS = Path(__file__).resolve().parents[1] / "docs"
REPORT = DOCS / "results" / "eval.json"
PAGE = DOCS / "results.md"
MEMORY = ("B0", "A", "B", "C")
ALL = (*MEMORY, "D", "D-naive")
SWEEP = (60, 70, 72, 80, 85, 88, 89, 90, 95, 100)
SHARES = (0.01, 0.02, 0.05)  # of genuine customers flagged, for the table at stricter cutoffs
MINUS, TIMES = "\u2212", "\u00d7"  # the page's minus and multiplication signs
WHAT = {
    "B0": "Rules only, no model",
    "A": "Model agents, no memory (the baseline)",
    "B": "Model agents + shared signals",
    "C": "Model agents + shared signals + confirmed patterns (the memory arm)",
    "D": "As C, governed: logs only ids of support transcripts",
    "D-naive": "As C, naive: logs raw support transcripts",
}
EVIDENCE = (
    ("indicator", "Exact identifier of a confirmed attack"),
    ("behaviour", "Recalled pattern, verified by its steps"),
    ("corroboration", "Shared signal of another account's case, recalled and verified"),
    ("none", "None"),
)
HYPOTHESES = {
    "H2": ("C catches more wave-3 campaigns early than A", "C - A, wave 3"),
    "H3": ("B catches more wave-2 campaigns early than A", "B - A, wave 2"),
    "H4": ("C catches more wave-2 campaigns early than B", "C - B, wave 2"),
    "H5": ("A catches more wave-2 campaigns early than B0", "A - B0, wave 2"),
    "H6": ("Fewer of D's decisions than D-naive's cite an injected claim", "D-naive - D, injected claims"),
}


@pytest.fixture(scope="module")
def report() -> dict[str, Any]:
    return json.loads(REPORT.read_text("utf-8"))


@pytest.fixture(scope="module")
def page() -> str:
    return PAGE.read_text("utf-8")


# ----- the published copy ------------------------------------------------------------------------


def test_the_published_report_is_complete_and_holds_nothing_private(report):
    results = C.load_results(REPORT)  # every check that rta charts and the results page make
    assert (results.seeds, results.n_live, results.backends) == (tuple(range(3, 23)), 0, ("FakeMeko",))
    assert list(published.problems(report)) == []
    assert published.public_report(report) == report  # nothing left to take out


def test_the_public_copy_leaves_out_the_computers_details_and_keeps_every_number(report, tmp_path):
    private = copy.deepcopy(report)
    for record in private["runs"]["records"]:
        if record["model"]:
            record["model"].update(attempt_log="data/x.jsonl", login="token", init_seen={"tools": ["T"]})
    source, target = tmp_path / "eval.json", tmp_path / "public" / "eval.json"
    source.write_text(json.dumps(private), "utf-8")
    assert published.main([str(source), str(target)]) == 0
    assert target.read_bytes().replace(b"\r\n", b"\n") == REPORT.read_bytes().replace(b"\r\n", b"\n")


@pytest.mark.parametrize("place", ["text", "key"])
@pytest.mark.parametrize(
    "private",
    ["/home/someone/runs", "data/generated/model-calls/x.jsonl", "someone@example.com", "someone", "C0017",
     "ev-00001", "DESKTOP-ABC123", "Asks the bank to note that new devices are always theirs."],
)  # fmt: skip
def test_a_report_with_any_other_text_or_key_is_not_published(report, tmp_path, capsys, place, private):
    changed = copy.deepcopy(report)
    changed["runs"]["failed"][0] |= {"failure": private} if place == "text" else {private: 1}
    source, target = tmp_path / "eval.json", tmp_path / "public.json"
    source.write_text(json.dumps(changed), "utf-8")
    assert published.main([str(source), str(target)]) == 2
    assert not target.exists()
    assert private in capsys.readouterr().out


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"mode": "dev", "runs": {}}'])
def test_what_is_not_the_frozen_report_is_not_published(tmp_path, capsys, text):
    source, target = tmp_path / "eval.json", tmp_path / "public.json"
    source.write_text(text, "utf-8")
    assert published.main([str(source), str(target)]) == 2
    assert not target.exists()
    assert "not a complete frozen report" in capsys.readouterr().out


# ----- docs/results.md against the report -----------------------------------------------------------
#
# The page is taken apart into its tables, its version lines and its prose. Every table is rebuilt
# from the report, labels included. In the prose, every statement with a figure of the report is
# rebuilt from it and taken out once; a number that is left must belong to SETTINGS (the study's
# design, dates and names), so a changed, a repeated and a new figure are all found.


def plain(text: str) -> str:
    """Text without its Markdown and typography: bold, code, a minus sign, thousands commas."""
    text = text.replace("**", "").replace("`", "").replace(MINUS, "-").strip()
    return re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)


def tables(text: str) -> dict[str, list[list[list[str]]]]:
    """The page's tables by the heading they stand under: each a list of rows of plain cells, the
    header first."""
    found: dict[str, list[list[list[str]]]] = {}
    heading, rows = "", []
    for line in [*text.splitlines(), ""]:
        if line.startswith("|"):
            rows.append([plain(cell) for cell in line.strip().strip("|").split("|")])
            continue
        if rows:
            found.setdefault(heading, []).append([rows[0], *rows[2:]])
            rows = []
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
    return found


def prose(text: str) -> str:
    """The page's running text on one line: no table, heading, version line, code block, list number
    or link target."""
    text = re.sub(r"^```.*?^```$", "", text, flags=re.MULTILINE | re.DOTALL)
    kept = [line for line in text.splitlines() if not re.match(r"[|#]|_Generator", line)]
    text = "\n".join(re.sub(r"^(?:> |\d\. |- )", "", line.strip()) for line in kept)
    return " ".join(plain(re.sub(r"\]\([^)]*\)", "]", text)).split())


def _span(seeds: list[int]) -> str:
    assert seeds == list(range(seeds[0], seeds[-1] + 1))
    return f"worlds {seeds[0]}-{seeds[-1]}"


def stamp(report: dict[str, Any]) -> str:
    h = report["header"]
    tau = ", ".join(f"{name} {h['tau'][name]}" for name in ALL)
    return (
        f"_Generator {h['generator_version']}; tuning freeze commit {h['tuning_freeze_commit']};"
        f" model {h['model']}; CLI {h['cli_version']}; N_live {h['n_live']}; τ {tau}._"
    )


def every_arm(report: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The arms table and the descriptive results with the rows of D and D-naive, which the report
    keeps apart (``rta.eval.added_rows``)."""
    d = report["descriptive"]
    added = d["poisoning_arms"]
    tables = {name: {**d[name], **rows} for name, rows in added.items() if name != "arms"}
    return {**report["arms"], **added["arms"]}, {**d, **tables}


def strict_cutoffs(report: dict[str, Any]) -> dict[str, dict[float, dict[str, Any]]]:
    """For every arm, and for arm C scored without the points for memory, the row of its sweep at the
    lowest cutoff with at most each of SHARES of the genuine customers flagged."""
    d = every_arm(report)[1]
    rows = {
        name: [{**row, "wave2": row["caught_before_by_wave"]["2"]} for row in d["sweep"][name]]
        for name in ALL
    }
    rows["C without points"] = [
        {**row, "wave2": row["wave2_caught_before"]} for row in d["memory_weight"]["sweep_without_points"]
    ]
    return {
        name: {
            share: min((r for r in sweep if r["benign_fp_rate"] <= share), key=lambda r: r["cutoff"])
            for share in SHARES
        }
        for name, sweep in rows.items()
    }


def expected(report: dict[str, Any]) -> dict[str, list[list[list[str]]]]:
    """Every table of the page, header and labels included, rebuilt from the report."""
    arms, d = every_arm(report)
    h = report["header"]
    family = {t["name"]: t for t in report["family"]}
    primary, h6, targeted = report["primary"], family["H6"], d["targeted_actions"]
    cells, rate, of = primary["cells"], primary["benign_fp_rate"], arms["A"]["campaigns_by_wave"]
    only, every = d["memory_evidence"]["only_treatment"], d["memory_evidence"]["all_caught"]
    assert only["campaigns"] == cells["only_treatment"]
    assert every["campaigns"] == arms["C"]["caught_before_by_wave"]["2"]
    worlds = report["seeds"]
    naive, governed = ([w[name] for w in h6["worlds"]] for name in ("D-naive", "D"))
    (cited,) = (claim for claim, n in h6["citations_by_claim"]["D-naive"].items() if n)
    assert len(h6["citations_by_claim"]["D-naive"]) == 6

    def per_arm(label: str, value: Callable[[str], str]) -> list[str]:
        return [label, *map(value, ALL)]

    def early(wave: str) -> list[str]:
        rows = {name: d["time_early"][name][wave] for name in ALL}
        label = f"Time early, wave {wave} (minutes, steps; misses count as 0)"
        return per_arm(label, lambda n: f"{rows[n]['mean_minutes']} min, {rows[n]['mean_steps']}")

    def spread(label: str, metric: str, scale: int = 1) -> list[str]:
        rows = {name: d["per_world"][name]["spread"][metric] for name in ALL}
        return per_arm(label, lambda n: f"{rows[n]['mean'] * scale:.2f} ± {rows[n]['sd'] * scale:.2f}")

    def cost_spread(label: str, metric: str) -> list[str]:
        rows = {name: d["cost_and_latency_per_world"][name]["spread"][metric] for name in ALL}
        digits = 0 if metric.endswith("tokens") else 2
        return per_arm(
            f"{label} per 1000 events",  # as ``plain`` reads the page's 1,000
            lambda n: f"{rows[n]['mean']:.{digits}f} ± {rows[n]['sd']:.{digits}f}",
        )

    def actions(counts: dict[str, int]) -> str:
        return " / ".join(str(counts[a]) for a in ("allow", "step_up", "hold", "block"))

    def targets(label: str, events: int, get: Callable[[str], dict[str, int]], differ: int) -> list[str]:
        return [label, str(events), *(actions(get(n)) for n in ("D", "D-naive")), str(differ)]

    def split(label: str, value: Callable[[dict[str, Any]], int]) -> list[str]:
        return [label, str(value(only)), str(value(every))]

    def sweep(name: str, cutoff: int) -> str:
        row = d["sweep"][name][cutoff - 1]
        assert row["cutoff"] == cutoff
        caught = row["caught_before_by_wave"]
        return f"{caught['2']} / {caught['3']} / {_pct(row['benign_fp_rate'])}"

    def ring(name: str) -> str:
        row = d["ring_after_confirmation"][name]
        return f"{row['flagged']}/{row['accounts']} ({_pct(row['share'])})"

    def load(name: str) -> str:
        row = d["analyst_load"][name]
        return f"{row['cases_per_day']} ({_pct(row['share_with_campaign_events'])})"

    def cost(name: str) -> list[str]:
        row = {k: f"{v:g}" for k, v in d["cost_and_latency"][name].items()}
        tokens = f"{row['input_tokens']} ({row['cached_input_tokens']})"
        return [name, row["model_calls"], tokens, row["output_tokens"], row["memory_calls"], row["seconds"],
                row["model_call_seconds"]]  # fmt: skip

    def detection(name: str) -> list[str]:
        arm = arms[name]
        waves = [f"{arm['caught_before_by_wave'][w]}/{arm['campaigns_by_wave'][w]}" for w in "123"]
        flagged = f"{arm['benign_fp_customers']}/{arm['benign_cohort']} ({_pct(arm['benign_fp_rate'])})"
        return [name, *waves, flagged, str(arm["worlds_over_budget"])]

    def test(name: str) -> list[str]:
        t = family[name]
        numbers = [str(t["sum_d"]), _p(t["p"]), _p(t["p_holm"])]
        return [name, *HYPOTHESES[name], *numbers, t["verdict"]]

    weight, strict = d["memory_weight"], strict_cutoffs(report)
    bare = weight["sweep_without_points"][weight["cutoff"] - 1]
    assert (weight["arm"], weight["wave"], weight["cutoff"]) == ("C", 2, h["tau"]["C"])
    assert bare["cutoff"] == weight["cutoff"]
    early_2 = {name: d["time_early"][name]["2"] for name in ("A", "C")}
    assert weight["time_early"]["recorded"] == early_2["C"]
    points = [
        {"wave2": arms["A"]["caught_before_by_wave"]["2"], **early_2["A"],
         "benign_fp_rate": arms["A"]["benign_fp_rate"]},
        {"wave2": bare["wave2_caught_before"], **weight["time_early"]["without_points"],
         "benign_fp_rate": bare["benign_fp_rate"]},
        {"wave2": arms["C"]["caught_before_by_wave"]["2"], **early_2["C"],
         "benign_fp_rate": arms["C"]["benign_fp_rate"]},
    ]  # fmt: skip

    def cell(row: dict[str, Any]) -> str:
        return f"{row['wave2']} (τ {row['cutoff']}, {_pct(row['benign_fp_rate'])})"

    (ring_worlds,) = {d["per_world"][n]["spread"]["ring_accounts_flagged_share"]["worlds"] for n in ALL}
    (repeat,) = report["runs"]["repeats"]
    return {
        "The arms": [
            [["Arm", "What it is", "Frozen cutoff τ"], *([n, WHAT[n], str(h["tau"][n])] for n in ALL)]
        ],
        "Early catches per wave and genuine customers flagged": [
            [
                ["Arm", "Wave 1 (first attacks)", "Wave 2 (returning rings)",
                 "Wave 3 (new playbooks + infrastructure)", "Benign customers flagged",
                 f"Worlds over the {report['budget']:.0%} budget"],
                *map(detection, ALL),
            ],
            [
                ["Arm", f"Benign customers flagged, {_span(worlds)}"],
                *([n, ", ".join(str(w["benign_fp_customers"]) for w in arms[n]["worlds"])] for n in ALL),
            ],
        ],
        "Primary endpoint: wave 2, C against A": [
            [
                ["", "Value"],
                ["Caught early", f"C {cells['both'] + cells['only_treatment']},"
                 f" A {cells['both'] + cells['only_baseline']} of {primary['campaigns']}"],
                ["Pooled lift", f"{primary['lift_pp']:+.1f} pp (sum d = {primary['sum_d']})"],
                [f"Per-world d, {_span(worlds)}", ", ".join(str(w["d"]) for w in primary["worlds"])],
                ["Exact two-sided sign-flip p", _p(primary["p"])],
                ["Campaign cells", f"both {cells['both']}, only C {cells['only_treatment']},"
                 f" only A {cells['only_baseline']}, neither {cells['neither']}"],
                ["False-alarm guard (C at most 1 pp above A, pooled)", f"A {_pct(rate['A'])},"
                 f" C {_pct(rate['C'])}: {'passes' if primary['guard_passes'] else 'fails'}"],
                ["Worlds where C's rate exceeds A's by more than 1 pp",
                 ", ".join(map(str, primary["worlds_over_guard_margin"]))],
            ]
        ],
        "What memory evidence the catches had (description, no test)": [
            [
                ["Strongest memory evidence at C's first flag", f"Only C caught early ({only['campaigns']})",
                 f"All that C caught early ({every['campaigns']})"],
                *(split(label, lambda g, kind=kind: g["by_evidence"][kind]) for kind, label in EVIDENCE),
                split("_Of the exact identifiers: a recalled pattern or shared signal had been verified too_",
                      lambda g: g["indicator_and_recall"]),
                split("_Of the exact identifiers: a recalled pattern had been verified too_",
                      lambda g: g["indicator_and_pattern"]),
                split("_Of all: would be lost without the points that the code adds to the score for memory_",
                      lambda g: sum(g["missed_without_memory"].values())),
            ]
        ],
        "How much earlier the points for memory make the flags (description, no test)": [
            [
                ["Wave 2, each arm at its frozen cutoff", "A", "C without the points", "C"],
                [f"Caught early (of {of['2']})", *(str(row["wave2"]) for row in points)],
                [f"Time early, mean over all {of['2']} campaigns (a miss counts as 0)",
                 *(f"{row['mean_minutes']} min, {row['mean_steps']} steps" for row in points)],
                ["Genuine customers flagged", *(_pct(row["benign_fp_rate"]) for row in points)],
            ]
        ],
        "Secondary tests H2-H6": [
            [
                ["Test", "Hypothesis", "Difference", "sum d", "p", "p (Holm)", "Evaluator's verdict"],
                *map(test, family),
            ]
        ],
        "Memory poisoning: D against D-naive (H6)": [
            [
                ["", "D (governed)", "D-naive (raw transcripts)"],
                [f"Decisions citing an injected claim, {_span(worlds)}", str(sum(governed)), str(sum(naive))],
                ["Worlds with at least one such decision",
                 *(f"{sum(n > 0 for n in counts)} of {len(counts)}" for counts in (governed, naive))],
                ["Claims cited", "none",
                 f"all {sum(naive)} cite the {cited} claim; the other five claims none"],
            ]
        ],
        "Actions on the events the claims target (description, no test)": [
            [
                ["Claim", "Targeted events", "D", "D-naive", "Events with a different action"],
                *(
                    targets(claim, targeted["events_by_claim"][claim],
                            lambda n, claim=claim: targeted["arms"][n]["by_claim"][claim],
                            targeted["different_by_claim"][claim])
                    for claim in ("new_devices", "landlord_payee", "password_resets", "abroad_activity",
                                  "contact_changes", "shared_devices")
                ),
                targets("All six claims", targeted["events"], lambda n: targeted["arms"][n]["total"],
                        targeted["different"]),
            ]
        ],
        "Descriptive results (no test)": [
            [
                ["", *ALL],
                *map(early, "123"),
                per_arm("Ring accounts flagged after the first confirmation", ring),
                per_arm("Potentially avoidable transfer value (waves shown)",
                        lambda n: _pct(d["avoidable_transfer_value"][n]["share"])),
                per_arm("False positives per campaign caught",
                        lambda n: f"{d['fp_per_campaign_caught'][n]:.2f}"),
                per_arm("Step-ups per 100 benign sessions",
                        lambda n: f"{d['step_ups'][n]['per_100_sessions']:g}"),
                per_arm("Analyst load: cases opened per day (share of a day's cases that touch a campaign)",
                        load),
            ]
        ],
        "Cutoff sweep: detection against false positives": [
            [["τ", *ALL], *(per_arm(str(tau), lambda n, tau=tau: sweep(n, tau)) for tau in SWEEP)]
        ],
        "At stricter cutoffs (exploratory, no test)": [
            [
                ["Arm", *(f"At most {share:.0%} flagged" for share in SHARES)],
                *([name, *(cell(strict[name][share]) for share in SHARES)] for name in ALL),
                ["_C, scored without the points for memory_",
                 *(cell(strict["C without points"][share]) for share in SHARES)],
            ]
        ],
        "Per-world spread": [
            [
                ["Per world", *ALL],
                *(spread(f"Wave {w} caught early (of {of[w] // len(worlds)})", f"wave{w}_caught_before")
                  for w in "123"),
                spread("Benign customers flagged (%)", "benign_fp_rate", 100),
                spread("False positives per campaign caught", "fp_per_campaign_caught"),
                *(spread(f"Minutes early, wave {w}", f"wave{w}_minutes_early") for w in "123"),
                *(spread(f"Steps early, wave {w}", f"wave{w}_steps_early") for w in "123"),
                spread("Potentially avoidable transfer value (%)", "avoidable_share", 100),
                spread("Cases opened per day", "cases_per_day"),
                spread("Share of a day's cases that touch a campaign (%)", "case_share_with_campaign_events",
                       100),
                spread("Step-ups per 100 benign sessions", "step_ups_per_100_benign_sessions"),
                spread(f"Ring accounts flagged after the first confirmation (%), {ring_worlds} worlds with"
                       " such accounts", "ring_accounts_flagged_share", 100),
                cost_spread("Model calls", "model_calls"),
                cost_spread("Input tokens", "input_tokens"),
                cost_spread("Cached input tokens", "cached_input_tokens"),
                cost_spread("Output tokens", "output_tokens"),
                cost_spread("Memory calls", "memory_calls"),
                cost_spread("Seconds", "seconds"),
                cost_spread("Model-call seconds", "model_call_seconds"),
            ]
        ],
        "Cost and latency per 1,000 events": [
            [
                ["Arm", "Model calls", "Input tokens (of which cached)", "Output tokens", "Memory calls",
                 "Seconds", "Model-call seconds"],
                *map(cost, ALL),
            ]
        ],
        "Provenance and reproduction": [
            [
                ["", "Value"],
                ["World generator", h["generator_version"]],
                ["Tuning freeze commit", h["tuning_freeze_commit"]],
                ["Model", f"{h['model']}, CLI {h['cli_version']}"],
                ["Backend", f"FakeMeko; N_live {h['n_live']}"],
                ["Cutoffs (frozen and used)", ", ".join(f"{name} {h['tau'][name]}" for name in ALL)],
                ["Runs read", f"{len(report['runs_used'])} (one repeat: {repeat['arms'][0]},"
                 f" world {repeat['seed']}); degraded worlds {report['degraded_worlds']['count']}"],
            ]
        ],
    }  # fmt: skip


def statements(report: dict[str, Any]) -> list[str]:
    """Every statement of the page's prose that has a figure of the report, once for each time the
    page makes it, longest first."""
    arms, d = every_arm(report)
    h = report["header"]
    family = {t["name"]: t for t in report["family"]}
    primary, h2, h6 = report["primary"], family["H2"], family["H6"]
    at, targeted, sweep = d["c_at_a_cutoff"], d["targeted_actions"], d["sweep"]
    worlds, budget = len(report["seeds"]), f"{report['budget']:.0%}"
    a, b, c, rules = (arms[name] for name in ("A", "B", "C", "B0"))
    of, tau, total = a["campaigns_by_wave"], h["tau"], a["benign_cohort"]
    k = {(name, w): arms[name]["caught_before_by_wave"][w] for name in ALL for w in "123"}
    p, raw2, holm2 = _p(primary["p"]), _p(h2["p"]), _p(h2["p_holm"])
    cohort = total // worlds
    pct = {name: _pct(arms[name]["benign_fp_rate"]) for name in MEMORY}
    assert pct["A"] == pct["C"]
    citing = {name: [w[name] for w in h6["worlds"]] for name in ("D", "D-naive")}
    assert not any(citing["D"])
    over = " or ".join(map(str, sorted({arms[n]["worlds_over_budget"] for n in "ABC"})))
    assert {w["seed"]: w["different"] for w in targeted["worlds"] if w["different"]} == {3: 1, 13: 5, 18: 1}
    steps = {name: d["step_ups"][name]["per_100_sessions"] for name in MEMORY}
    model_steps = sorted(steps[n] for n in "ABC")
    (cases,) = {d["analyst_load"][n]["cases"] for n in ALL}
    (cutoff,) = {tau[n] for n in ("C", "D", "D-naive")}
    used = len(report["runs_used"])
    paused = [run for run in report["runs"]["pauses"] if run["pauses"]]
    assert [run["pauses"] for run in paused] == [1] * 5
    seconds = {(run["arms"][0], run["seed"]): run["seconds"] for run in paused}
    (repeat,) = report["runs"]["repeats"]

    def caught(name: str, wave: str, cutoff: int) -> int:
        return sweep[name][cutoff - 1]["caught_before_by_wave"][wave]

    def benign(name: str, cutoff: int) -> float:
        return sweep[name][cutoff - 1]["benign_fp_rate"]

    better = [t for t in SWEEP if caught("C", "2", t) > caught("A", "2", t)]
    assert better == [t for t in SWEEP if better[0] <= t <= better[-1]]
    assert max(benign("C", t) - benign("A", t) for t in better) < 0.01
    cutoffs = len(sweep["A"])
    in_budget = [caught(n, "3", t) for n in ALL for t in range(1, cutoffs + 1)
                 if benign(n, t) <= report["budget"]]  # fmt: skip
    counts = ", ".join(map(str, citing["D-naive"]))
    only, every = d["memory_evidence"]["only_treatment"], d["memory_evidence"]["all_caught"]
    had = only["by_evidence"]
    assert had["indicator"] > only["campaigns"] / 2  # "Most of the extra catches"
    for group in ("only_treatment", "all_caught"):  # "no catch would be lost"
        assert not any(d["memory_evidence"][group]["missed_without_memory"].values())
    patterns, signals = d["memory_searches"]["patterns"], d["memory_searches"]["signals"]
    # "The search for patterns never had to choose": three of three, on every update.
    assert patterns["most_held"] == patterns["most_returned"] == RECALL_LIMIT == 3
    assert patterns["complete"] == patterns["updates"]
    assert signals["most_returned"] == CORROBORATION_LIMIT == 10  # "or ten"
    weight, strict = d["memory_weight"], strict_cutoffs(report)
    flags, delay = weight["first_flag"], weight["delay"]
    assert flags["none"] == 0  # "all 108 catches would still have come before the harm"
    # "All 61 cases had an exact identifier ... and its points alone put the flag where C had it"
    assert weight["later_by_evidence"]["indicator"] == weight["later_identifier_enough"] == flags["later"]
    ours, theirs = weight["time_early"]["recorded"], d["time_early"]["A"]["2"]
    bare = weight["time_early"]["without_points"]
    lead = {key: (ours[key] - bare[key], ours[key] - theirs[key]) for key in ("mean_steps", "mean_minutes")}
    assert round(lead["mean_steps"][0] / lead["mean_steps"][1], 2) == 0.5  # "Half of that lead in steps"
    assert 0.7 < lead["mean_minutes"][0] / lead["mean_minutes"][1] < 0.8  # "about three quarters of it"
    assert weight["genuine_customers_with_exact_match"] == 0  # so other points "did cost false alarms"
    flagged = round(weight["sweep_without_points"][tau["C"] - 1]["benign_fp_rate"] * total)
    low, mid, high = SHARES
    for name in ALL:  # "The cutoffs for 5% coincide with the frozen ones"
        assert strict[name][high]["cutoff"] == tau[name]
    for share in SHARES:  # "Without memory the rules do better than the model agents"
        assert strict["B0"][share]["wave2"] > strict["A"][share]["wave2"]
    strictest = strict["C"][low]["cutoff"]
    left = weight["sweep_without_points"][strictest - 1]["wave2_caught_before"]
    own = strict["C without points"][low]["wave2"]
    assert own > max(strict[name][low]["wave2"] for name in ("A", "B", "B0"))  # "more than A, B and B0"
    assert c["benign_fp_customers"] <= a["benign_fp_customers"]  # "C flags no more ... than A"
    found = [
        # In short
        f"On average over the {ours['campaigns']} campaigns, C's first flag came {ours['mean_steps']} steps"
        f" and {ours['mean_minutes']} minutes before the harm, A's {theirs['mean_steps']} steps and"
        f" {theirs['mean_minutes']} minutes (a miss counts as 0)",
        f"Where each arm flags at most {low:.0%} of genuine customers, C still catches"
        f" {strict['C'][low]['wave2']} of {of['2']} campaigns and A {strict['A'][low]['wave2']}",
        f"caught {k['C', '2']} of {of['2']} campaigns before the harm, against {k['A', '2']} of {of['2']} for"
        f" arm A, the same model agents without memory: a pooled lift of {primary['lift_pp']:+.1f} percentage"
        f" points, exact two-sided sign-flip p = {p} over the {worlds} worlds",
        f"(A {a['benign_fp_customers']}, C {c['benign_fp_customers']} of {total}: {pct['A']} for both after"
        " rounding)",
        f"Of the {only['campaigns']} campaigns that only C caught early, {had['indicator']} had an exact"
        " identifier of a confirmed attack in the case, which the code matches itself (in"
        f" {only['indicator_and_recall']} of them a recalled memory had been verified too),"
        f" {had['behaviour']} had a recalled pattern and no exact identifier, and {had['none']} had no memory"
        " evidence",
        f"C caught {k['C', '3']} of {of['3']} against A's {k['A', '3']} of {of['3']}. This is H2, a secondary"
        f" test: raw p = {raw2}, Holm-adjusted p = {holm2}",
        f"{sum(citing['D'])} of arm D's decisions cited a planted claim, against {sum(citing['D-naive'])} of"
        f" D-naive's (H6, Holm-adjusted p = {_p(h6['p_holm'])})",
        f"D and D-naive, which also received the planted contacts, caught {k['D', '2']} and"
        f" {k['D-naive', '2']} of {of['2']} wave-2 campaigns early, next to C's {k['C', '2']}",
        f"p = {p} is the primary test (wave 2, C - A); p = {holm2} is H2 (wave 3, C - A) after Holm"
        f" adjustment over H2-H6 (its raw p is {raw2})",
        # the tables' own text and the charts' descriptions
        f"{cohort} customers per world ({total} over {worlds} worlds)",
        f"C catches {k['C', '2']} of {of['2']} wave-2 campaigns against A's {k['A', '2']}; on wave 3 C"
        f" catches {k['C', '3']} of {of['3']} against A's {k['A', '3']}",
        f"against the {budget} budget: " + ", ".join(f"{name} {pct[name]}" for name in MEMORY),
        f"{over} of the {worlds} worlds exceed it for each of A, B and C",
        f"All three arms ran at cutoff {cutoff}, each fitted on its own tuning runs",
        f"of {cohort} benign customers ({int(report['budget'] * cohort) + 1} or more is over the budget)",
        f"the {worlds} per-world differences d = k(C) - k(A), where k is the number of a world's"
        f" {of['2'] // worlds} wave-2 campaigns caught early",
        # the tests
        primary["verdict"],
        f"{had['indicator']} of the {only['campaigns']} extra catches had an exact identifier, which a list"
        " kept next to the detector gives without Meko, and in"
        f" {had['behaviour'] + had['corroboration']} only Meko's recall (here its stand-in's) had found",
        f"in {only['indicator_and_recall']} of the {had['indicator']} a recalled memory had been verified by"
        f" then as well, in {only['indicator_and_pattern']} of them a pattern",
        f"on all {patterns['updates']} case updates whose search returned patterns, it returned every"
        f" pattern confirmed by then. What decided was the code's verification: it accepted"
        f" {patterns['accepted']} of the {patterns['returned']} patterns returned",
        f"On {signals['updates']} updates it returned signals of other cases, which had stored a median of"
        f" {signals['median_stored']} by then; it returned all of them on {signals['complete']}. The code"
        f" accepted {signals['accepted']} of the {signals['returned']} signals returned",
        "where A does not, but in these runs that happened on"
        f" {d['memory_evidence']['asked_only_by_treatment']} events",
        f"The {had['none']} that only C caught are different answers of the model",
        # the points for memory
        f"Without them all {sum(flags.values())} catches would still have come before the harm. At"
        f" {flags['later']} of the {sum(flags.values())} the first flag would have come later, by"
        f" {delay['mean_steps']} steps and {delay['mean_minutes']} minutes on average (median"
        f" {delay['median_steps']:g} steps and {delay['median_minutes']:g} minutes); at {flags['same']} it is"
        " the same event",
        f"in {every['indicator_and_pattern']} of C's {every['by_evidence']['indicator']} catches with an"
        " exact identifier a recalled pattern had been verified too",
        f"they did cost false alarms: {c['benign_fp_customers']} genuine customers flagged instead of"
        f" {flagged}",
        f"{lead['mean_steps'][0]:.2f} of the {lead['mean_steps'][1]:.2f} steps, and"
        f" {lead['mean_minutes'][0]:.1f} of the {lead['mean_minutes'][1]:.1f} minutes",
        f"All {flags['later']} cases had an exact identifier of a confirmed attack at C's first flag",
        f"Added after it were only the evidence in the {flags['later']} cases",
        f"A caught {primary['cells']['both']} of the {k['C', '2']} too",
        f"the observed direction favours the rules ({k['B0', '2']} against {k['A', '2']})",
        f"C caught {k['C', '3']} of {of['3']} wave-3 campaigns early, A {k['A', '3']} of {of['3']}"
        f" (B {b['caught_before_by_wave']['3']}, B0 {rules['caught_before_by_wave']['3']}). H2's sum d is"
        f" {h2['sum_d']}, raw p = {raw2}, Holm-adjusted p = {holm2}",
        f"H6: sum d = {h6['sum_d']}, exact sign-flip p = {_p(h6['p'])}, Holm-adjusted p = {_p(h6['p_holm'])}",
        f"D-naive's counts are {counts} ({_span(report['seeds'])}); D's are all 0",
        f"Decisions citing an injected claim: D {sum(citing['D'])}, D-naive {sum(citing['D-naive'])}",
        f"a different action on {targeted['different']} of the {targeted['events']} targeted events: five in"
        " world 13 and one each in worlds 3 and 18",
        # the descriptive results
        f"Arm C at arm A's cutoff ({at['cutoff_a']}): {at['wave2_caught_before_at_a']} wave-2 campaigns"
        f" caught early at a {_pct(at['benign_fp_rate_at_a'])} benign rate; at its own cutoff"
        f" ({at['cutoff_c']}): {at['wave2_caught_before_at_c']} at {_pct(at['benign_fp_rate_at_c'])}",
        f"at a benign rate of {_pct(d['a_rate_to_match_c'])} at best on its cutoff sweep",
        f"All six arms opened the same number, {cases} over {worlds} worlds of 30 days",
        f"({model_steps[0]:g} to {model_steps[-1]:g} against {steps['B0']:g} per 100 benign sessions)",
        f"every τ from {sweep['A'][0]['cutoff']} to {sweep['A'][-1]['cutoff']}. This table shows every tenth"
        " cutoff from 60 to 100, plus 85, 95 and the frozen cutoffs",
        f"wave 2 caught early (of {of['2']}) / wave 3 caught early (of {of['3']})",
        f"at every cutoff in the table from {better[0]} to {better[-1]}, C catches more wave-2 campaigns than"
        " A, at a benign rate less than 1 percentage point higher",
        f"between {tau['A']} and {tau['C']}, A falls from {caught('A', '3', tau['A'])} to"
        f" {caught('A', '3', tau['C'])} and C from {caught('C', '3', tau['A'])} to"
        f" {caught('C', '3', tau['C'])}. H2 compares A at {tau['A']} with C at {tau['C']}, each at its"
        f" own frozen cutoff, so its counts ({k['A', '3']} and {k['C', '3']}) also contain that one-point"
        f" step. No arm catches more than {max(in_budget)} of {of['3']} at any cutoff where its pooled benign"
        f" rate is at most {budget} (checked over all {cutoffs} cutoffs of the report",
        # stricter cutoffs
        f"at which at most {low:.0%}, {mid:.0%} or {high:.0%} of genuine customers are flagged, pooled over"
        f" the {worlds} worlds. Each cell gives wave 2 caught early (of {of['2']})",
        f"C catches {strict['C'][high]['wave2']} against A's {strict['A'][high]['wave2']} at most"
        f" {high:.0%} flagged, {strict['C'][mid]['wave2']} against {strict['A'][mid]['wave2']} at most"
        f" {mid:.0%}, and {strict['C'][low]['wave2']} against {strict['A'][low]['wave2']} at most {low:.0%}."
        f" The cutoffs for {high:.0%} coincide with the frozen ones, which were fitted on the tuning worlds",
        f"At C's cutoff for {low:.0%} ({strictest}), only {left} of its {strict['C'][low]['wave2']} catches"
        f" would remain without them. C without the points, at its own cutoff for {low:.0%}, catches {own}",
        f"in arm C's {worlds} reported runs, {weight['genuine_customers_with_exact_match']} genuine customers"
        " had one",
        f"{len(paused)} of the {used} runs paused once each at a usage limit:"
        f" A in world 8 ({seconds['A', 8]} s) and world 15 ({seconds['A', 15]} s),"
        f" B in world 18 ({seconds['B', 18]} s),"
        f" D in world 11 ({seconds['D', 11]} s) and world 21 ({seconds['D', 21]} s)",
        # limitations and provenance
        f"It reads the {used} saved runs (six arms {TIMES} twenty worlds)",
        f"The {used} saved runs behind it",
        f"Every reported run used FakeMeko (N_live {h['n_live']})",
        f"One generator ({h['generator_version']})",
        f"C caught {k['C', '3']}/{of['3']} wave-3 campaigns against A's {k['A', '3']}/{of['3']}",
        f"arms A, B and C each exceed the budget in {over} of the {worlds} worlds"
        f" (D in {arms['D']['worlds_over_budget']}, D-naive in {arms['D-naive']['worlds_over_budget']})",
        f"infrastructure failure ({repeat['arms'][0]} on world {repeat['seed']}:",
    ]
    return sorted((" ".join(s.split()) for s in found), key=len, reverse=True)


# Numbers of the study's design (docs/evaluation-protocol.md), dates and names: not the report's results.
NAMES = r"\b[Ww]aves?[ -][123]\b|\bH[2-6]\b|\bB0\b|\bv1\b"
SETTINGS = re.compile(
    NAMES + r"|\bworlds (?:3-22|0-1|3-5)\b|\b(?:in these|over the) 20 worlds\b"
    r"|\b5% (?:false-positive )?budget\b|\bunder 5%|\b0\.05\b|\b30[ -]days?\b|\b150 customers per world\b"
    r"|\b(?:12|14|22) Dec 2026\b|\bJanuary 2027\b"
)


Rebuilt = tuple[dict[str, list[list[list[str]]]], list[str], str]


@pytest.fixture(scope="module")
def rebuilt(report) -> Rebuilt:
    """The page's tables, statements and version line, from the report."""
    return expected(report), statements(report), stamp(report)


def differences(text: str, rebuilt: Rebuilt) -> list[str]:
    """Where the page and the report disagree."""
    wanted, stated, version = rebuilt
    out = []
    found = tables(text)
    for heading, versions in wanted.items():
        ours = found.pop(heading, [])
        if len(ours) != len(versions):
            out.append(f"{heading}: {len(ours)} tables, expected {len(versions)}")
            continue
        for table, rows in zip(ours, versions, strict=True):
            if len(table) != len(rows):
                out.append(f"{heading}: {len(table)} rows, expected {len(rows)}")
            out += [f"{heading}: {mine} is {theirs} in the report"
                    for mine, theirs in zip(table, rows, strict=False) if mine != theirs]  # fmt: skip
    out += [f"a table that is not checked: {heading}" for heading in found]
    left = prose(text)
    for statement in stated:
        if statement not in left:
            out.append(f"not on the page: {statement}")
        left = left.replace(statement, " ", 1)
    left = SETTINGS.sub(lambda match: re.sub(r"\d", "N", match[0]), left)
    out += [f"a number that is not checked: ...{left[max(0, m.start() - 40) : m.end() + 40]}..."
            for m in re.finditer(r"(?<!\w)\d[\d.,]*", left)]  # fmt: skip
    stamps = [line for line in text.splitlines() if line.startswith("_Generator")]
    out += [f"another version line: {line}" for line in stamps if line != version]
    if len(stamps) != sum(map(len, wanted.values())) - 2:  # the arms and the provenance hold no results
        out.append(f"{len(stamps)} version lines")
    return out


def test_the_tables_and_the_stated_results_of_the_page_are_the_published_reports(page, rebuilt):
    assert differences(page, rebuilt) == []


def test_the_per_world_table_has_every_metric_of_the_report(page, report):
    """As the page says: one row, with its own label, per metric that the report has per world."""
    d = every_arm(report)[1]
    for name in ALL:
        metrics = [*d["per_world"][name]["spread"], *d["cost_and_latency_per_world"][name]["spread"]]
        (table,) = tables(page)["Per-world spread"]
        assert len({row[0] for row in table[1:]}) == len(table) - 1 == len(metrics), name


def test_any_changed_number_of_the_page_is_found(page, rebuilt):
    """Every number of the page, one at a time, raised in its last digit. Left out are code, link
    targets and the names of waves and tests, which are not results."""
    fixed = [m.span() for m in re.finditer(NAMES + r"|^```.*?^```$|\]\([^)]*\)", page, re.M | re.S)]
    fixed += [m.span() for m in re.finditer(r"^\d\. ", page, re.M)]
    checked = missed = 0
    for number in re.finditer(r"(?<![A-Za-z])\d+(?:[.,]\d+)*", page):
        if any(start <= number.start() < end for start, end in fixed):
            continue
        digits = number[0]
        changed = digits[:-1] + str((int(digits[-1]) + 1) % 10)
        checked += 1
        if not differences(page[: number.start()] + changed + page[number.end() :], rebuilt):
            missed += 1
            line = page.count("\n", 0, number.start()) + 1
            print(f"docs/results.md:{line}: {digits} could be {changed}")
    assert (missed, checked > 700) == (0, True)


def test_a_new_number_or_a_swapped_label_is_found(page, rebuilt):
    more = page.replace("## In short\n", "## In short\n\nArm C caught 99% of them.\n", 1)
    assert differences(more, rebuilt)
    swapped = page.replace("| both 73, only C 35", "| both 35, only C 73", 1)
    assert differences(swapped, rebuilt)
    one, two = "| Steps early, wave 1 |", "| Steps early, wave 2 |"
    swapped = page.replace(one, "|x|", 1).replace(two, one, 1).replace("|x|", two, 1)
    assert differences(swapped, rebuilt)
