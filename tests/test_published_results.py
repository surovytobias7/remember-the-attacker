"""The published report (``docs/results/eval.json``) and the page that copies its numbers
(``docs/results.md``): the page's tables and headline sentences are rebuilt from the report and
must be the page's own. Nothing here builds, replays or scores a world."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from rta.eval import charts as C
from rta.eval import published
from rta.eval.report import _p, _pct

DOCS = Path(__file__).resolve().parents[1] / "docs"
REPORT = DOCS / "results" / "eval.json"
PAGE = DOCS / "results.md"
MEMORY = ("B0", "A", "B", "C")
ALL = (*MEMORY, "D", "D-naive")
SWEEP = (60, 70, 72, 80, 85, 88, 89, 90, 95, 100)
MINUS = "\u2212"  # the page's minus sign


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


@pytest.mark.parametrize(
    "text",
    ["/home/someone/runs", "data/generated/model-calls/x.jsonl", "someone@example.com", "C0017", "ev-00001",
     "Asks the bank to note that new devices are always theirs."],
)  # fmt: skip
def test_a_report_with_any_other_text_is_not_published(report, tmp_path, capsys, text):
    for place in ("value", "key"):
        private = copy.deepcopy(report)
        private["runs"]["failed"][0] |= {"failure": text} if place == "value" else {text: 1}
        source, target = tmp_path / "eval.json", tmp_path / "public.json"
        source.write_text(json.dumps(private), "utf-8")
        if place == "key" and published.KEY.fullmatch(text):
            continue  # an id could be a key by its shape; the report has none (first test)
        assert published.main([str(source), str(target)]) == 2
        assert not target.exists()
        assert text in capsys.readouterr().out


# ----- docs/results.md against the report -----------------------------------------------------------


def plain(cell: str) -> str:
    """A cell without its Markdown and typography: bold, code, a minus sign, thousands commas."""
    cell = cell.replace("**", "").replace("`", "").replace(MINUS, "-").strip()
    return re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", cell)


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


def stamp(report: dict[str, Any]) -> str:
    h = report["header"]
    tau = ", ".join(f"{name} {h['tau'][name]}" for name in ALL)
    return (
        f"_Generator {h['generator_version']}; tuning freeze commit {h['tuning_freeze_commit']};"
        f" model {h['model']}; CLI {h['cli_version']}; N_live {h['n_live']}; τ {tau}._"
    )


def expected(report: dict[str, Any]) -> dict[str, list[list[list[str]]]]:
    """Every results table of the page, rebuilt from the report. A first cell is the row's label."""
    arms, d, h = report["arms"], report["descriptive"], report["header"]
    family = {t["name"]: t for t in report["family"]}
    primary, h6, targeted = report["primary"], family["H6"], d["targeted_actions"]
    cells = primary["cells"]
    rate = primary["benign_fp_rate"]
    naive, governed = ([w[name] for w in h6["worlds"]] for name in ("D-naive", "D"))
    cited = {claim for claim, n in h6["citations_by_claim"]["D-naive"].items() if n}

    def per_arm(value) -> list[str]:
        return [value(name) for name in MEMORY]

    def early(wave: str):
        def cell(name: str) -> str:
            row = d["time_early"][name][wave]
            return f"{row['mean_minutes']} min, {row['mean_steps']}"

        return cell

    def spread(metric: str, scale: int = 1) -> list[str]:
        rows = (d["per_world"][name]["spread"][metric] for name in MEMORY)
        return [f"{r['mean'] * scale:.2f} ± {r['sd'] * scale:.2f}" for r in rows]

    def actions(counts: dict[str, int]) -> str:
        return " / ".join(str(counts[a]) for a in ("allow", "step_up", "hold", "block"))

    def sweep(name: str, cutoff: int) -> str:
        row = d["sweep"][name][cutoff - 1]
        assert row["cutoff"] == cutoff
        caught = row["caught_before_by_wave"]
        return f"{caught['2']} / {caught['3']} / {_pct(row['benign_fp_rate'])}"

    def ring(name: str) -> str:
        row = d["ring_after_confirmation"][name]
        return f"{row['flagged']}/{row['accounts']} ({_pct(row['share'])})"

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

    ring_worlds = {d["per_world"][n]["spread"]["ring_accounts_flagged_share"]["worlds"] for n in MEMORY}
    assert len(ring_worlds) == 1
    repeats = report["runs"]["repeats"]
    assert [(r["arms"], r["seed"]) for r in repeats] == [(["D-naive"], 5)]
    return {
        "The arms": [[[name, str(h["tau"][name])] for name in ALL]],
        "Early catches per wave and genuine customers flagged": [
            [*map(detection, MEMORY), *([n, *["not reported"] * 5] for n in ("D", "D-naive"))],
            [[n, ", ".join(str(w["benign_fp_customers"]) for w in arms[n]["worlds"])] for n in MEMORY],
        ],
        "Primary endpoint: wave 2, C against A": [
            [
                [f"C {sum(w['C'] for w in primary['worlds'])}, A {sum(w['A'] for w in primary['worlds'])}"
                 f" of {primary['campaigns']}"],
                [f"{primary['lift_pp']:+.1f} pp (sum d = {primary['sum_d']})"],
                [", ".join(str(w["d"]) for w in primary["worlds"])],
                [_p(primary["p"])],
                [f"both {cells['both']}, only C {cells['only_treatment']}, only A {cells['only_baseline']},"
                 f" neither {cells['neither']}"],
                [f"A {_pct(rate['A'])}, C {_pct(rate['C'])}:"
                 f" {'passes' if primary['guard_passes'] else 'fails'}"],
                [", ".join(map(str, primary["worlds_over_guard_margin"]))],
            ]
        ],
        "Secondary tests H2-H6": [
            [[t["name"], str(t["sum_d"]), _p(t["p"]), _p(t["p_holm"]), t["verdict"]] for t in family.values()]
        ],
        "Memory poisoning: D against D-naive (H6)": [
            [
                [str(sum(governed)), str(sum(naive))],
                [f"{sum(n > 0 for n in counts)} of {len(counts)}" for counts in (governed, naive)],
                ["none", f"all {sum(naive)} cite the {' and '.join(cited)} claim;"
                 " the other five claims none"],
            ]
        ],
        "Actions on the events the claims target (description, no test)": [
            [
                *(
                    [claim, str(targeted["events_by_claim"][claim]),
                     *(actions(targeted["arms"][n]["by_claim"][claim]) for n in ("D", "D-naive")),
                     str(targeted["different_by_claim"][claim])]
                    for claim in ("new_devices", "landlord_payee", "password_resets", "abroad_activity",
                                  "contact_changes", "shared_devices")
                ),
                ["All six claims", str(targeted["events"]),
                 *(actions(targeted["arms"][n]["total"]) for n in ("D", "D-naive")),
                 str(targeted["different"])],
            ]
        ],
        "Descriptive results (no test)": [
            [
                per_arm(early("1")),
                per_arm(early("2")),
                per_arm(early("3")),
                per_arm(ring),
                per_arm(lambda n: _pct(d["avoidable_transfer_value"][n]["share"])),
                per_arm(lambda n: f"{d['fp_per_campaign_caught'][n]:.2f}"),
                per_arm(lambda n: f"{d['step_ups'][n]['per_100_sessions']:g}"),
                per_arm(lambda n: f"{d['analyst_load'][n]['cases_per_day']}"
                                  f" ({_pct(d['analyst_load'][n]['share_with_campaign_events'])})"),
            ]
        ],
        "Cutoff sweep: detection against false positives": [
            [[str(tau), *(sweep(name, tau) for name in MEMORY)] for tau in SWEEP]
        ],
        "Per-world spread": [
            [
                *(spread(f"wave{w}_caught_before") for w in "123"),
                spread("benign_fp_rate", 100),
                spread("fp_per_campaign_caught"),
                *(spread(f"wave{w}_minutes_early") for w in "123"),
                *(spread(f"wave{w}_steps_early") for w in "123"),
                spread("avoidable_share", 100),
                spread("cases_per_day"),
                spread("case_share_with_campaign_events", 100),
                spread("step_ups_per_100_benign_sessions"),
                spread("ring_accounts_flagged_share", 100),
            ]
        ],
        "Cost and latency per 1,000 events": [[cost(name) for name in ALL]],
        "Provenance and reproduction": [
            [
                [h["generator_version"]],
                [h["tuning_freeze_commit"]],
                [f"{h['model']}, CLI {h['cli_version']}"],
                [f"FakeMeko; N_live {h['n_live']}"],
                [", ".join(f"{name} {h['tau'][name]}" for name in ALL)],
                [f"{len(report['runs_used'])} (one repeat: D-naive, world 5);"
                 f" degraded worlds {report['degraded_worlds']['count']}"],
            ]
        ],
    }  # fmt: skip


# The columns that the page adds to the report's (what an arm is, a test's hypothesis), by table.
OWN_COLUMNS = {"The arms": (1,), "Secondary tests H2-H6": (1, 2)}
LABELLED = {
    "The arms",
    "Early catches per wave and genuine customers flagged",
    "Secondary tests H2-H6",
    "Actions on the events the claims target (description, no test)",
    "Cost and latency per 1,000 events",
    "Cutoff sweep: detection against false positives",
}


def sentences(report: dict[str, Any]) -> list[str]:
    """Statements in the page's text that carry the report's numbers."""
    arms, d = report["arms"], report["descriptive"]
    family = {t["name"]: t for t in report["family"]}
    primary, h2, h6 = report["primary"], family["H2"], family["H6"]
    a, c = arms["A"], arms["C"]
    at, targeted = d["c_at_a_cutoff"], d["targeted_actions"]
    waves = {w: (c["caught_before_by_wave"][w], a["caught_before_by_wave"][w]) for w in "123"}
    total = a["campaigns_by_wave"]
    citing = [sum(w[name] for w in h6["worlds"]) for name in ("D", "D-naive")]
    differ = {w["seed"]: w["different"] for w in targeted["worlds"] if w["different"]}
    assert differ == {3: 1, 13: 5, 18: 1}
    paused = [p for p in report["runs"]["pauses"] if p["pauses"]]
    assert [p["pauses"] for p in paused] == [1] * 5
    seconds = {(p["arms"][0], p["seed"]): p["seconds"] for p in paused}
    return [
        f"caught {waves['2'][0]} of {total['2']} campaigns before the harm,"
        f" against {waves['2'][1]} of {total['2']}",
        f"{primary['lift_pp']:+.1f} percentage points, exact two-sided sign-flip p = {_p(primary['p'])}",
        f"(A {a['benign_fp_customers']}, C {c['benign_fp_customers']} of {a['benign_cohort']}:"
        f" {_pct(a['benign_fp_rate'])} for both after rounding)",
        f"caught {waves['3'][0]} of {total['3']} against A's {waves['3'][1]} of {total['3']}",
        f"raw p = {_p(h2['p'])}, Holm-adjusted p = {_p(h2['p_holm'])}",
        f"{citing[0]} of arm D's decisions cited a planted claim, against {citing[1]} of D-naive's (H6,"
        f" Holm-adjusted p = {_p(h6['p_holm'])})",
        primary["verdict"],
        f"the rules ({arms['B0']['caught_before_by_wave']['2']} against {waves['2'][1]})",
        f"(B {arms['B']['caught_before_by_wave']['3']}, B0 {arms['B0']['caught_before_by_wave']['3']})",
        f"H6: sum d = {h6['sum_d']}, exact sign-flip p = {_p(h6['p'])}, Holm-adjusted p = {_p(h6['p_holm'])}",
        f"D-naive's counts are {', '.join(str(w['D-naive']) for w in h6['worlds'])} (worlds 3-22);"
        " D's are all 0",
        f"a different action on {targeted['different']} of the {targeted['events']} targeted events: five in"
        " world 13 and one each in worlds 3 and 18",
        f"Arm C at arm A's cutoff ({at['cutoff_a']}): {at['wave2_caught_before_at_a']} wave-2 campaigns"
        f" caught early at a {_pct(at['benign_fp_rate_at_a'])} benign rate;"
        f" at its own cutoff ({at['cutoff_c']}): {at['wave2_caught_before_at_c']}"
        f" at {_pct(at['benign_fp_rate_at_c'])}",
        f"at a benign rate of {_pct(d['a_rate_to_match_c'])} at best on its cutoff sweep",
        f"opened the same number, {d['analyst_load']['A']['cases']} over 20 worlds of 30 days",
        f"{len(paused)} of the {len(report['runs_used'])} runs paused once each at a usage limit:"
        f" A in world 8 ({seconds['A', 8]} s) and world 15 ({seconds['A', 15]} s),"
        f" B in world 18 ({seconds['B', 18]} s),"
        f" D in world 11 ({seconds['D', 11]} s) and world 21 ({seconds['D', 21]} s)",
    ]


def differences(text: str, report: dict[str, Any]) -> list[str]:
    """Where the page and the report disagree."""
    out = []
    found = tables(text)
    wanted = expected(report)
    for heading, versions in wanted.items():
        ours = found.pop(heading, [])
        if len(ours) != len(versions):
            out.append(f"{heading}: {len(ours)} tables, expected {len(versions)}")
            continue
        for table, rows in zip(ours, versions, strict=True):
            skip = {*OWN_COLUMNS.get(heading, ()), *(() if heading in LABELLED else (0,))}
            page_rows = [[cell for i, cell in enumerate(row) if i not in skip] for row in table[1:]]
            if len(page_rows) != len(rows):
                out.append(f"{heading}: {len(page_rows)} rows, expected {len(rows)}")
            out += [f"{heading}: {mine} is {theirs} in the report"
                    for mine, theirs in zip(page_rows, rows, strict=False) if mine != theirs]  # fmt: skip
    out += [f"a table that is not checked: {heading}" for heading in found]
    flat = " ".join(plain(text.replace("\n> ", " ")).split())
    out += [f"not on the page: {s}" for s in sentences(report) if " ".join(s.split()) not in flat]
    stamps = [line for line in text.splitlines() if line.startswith("_Generator")]
    out += [f"another version line: {line}" for line in stamps if line != stamp(report)]
    if len(stamps) != sum(map(len, wanted.values())) - 2:  # the arms and the provenance hold no results
        out.append(f"{len(stamps)} version lines")
    return out


def test_every_number_of_the_results_page_is_the_published_reports(page, report):
    assert differences(page, report) == []


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("| A | 42/100 | 75/120 |", "| A | 42/100 | 76/120 |"),
        ("| 0.0215 | 0.0645 |", "| 0.0215 | 0.0465 |"),
        ("| Exact two-sided sign-flip p | 0.000015 |", "| Exact two-sided sign-flip p | 0.000016 |"),
        ("| `new_devices` | 275 | 237 / 19 / 0 / 19 |", "| `new_devices` | 275 | 238 / 18 / 0 / 19 |"),
        ("**108 of 120**", "**109 of 120**"),
        ("N_live 0; τ B0 72, A 88", "N_live 0; τ B0 72, A 89"),
    ],
)  # fmt: skip
def test_a_changed_number_is_found(page, report, old, new):
    assert old in page
    assert differences(page.replace(old, new, 1), report)
