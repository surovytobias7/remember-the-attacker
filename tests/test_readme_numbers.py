"""Numbers in the README against the published result files in ``docs/results``.

The table "What a bank could gain", the shared identifiers and the customers who meet a remembered identifier.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = " ".join((ROOT / "README.md").read_text("utf-8").split())


def result(name: str) -> dict:
    return json.loads((ROOT / "docs" / "results" / name).read_text("utf-8"))


DESCRIPTIVE = result("eval.json")["descriptive"]
ARMS = ("C", "A", "B0")  # with memory, without memory, fixed rules


def strict(arm: str, share: float) -> dict:
    """The sweep's row at the lowest cutoff that flags at most ``share`` of genuine customers."""
    rows = [row for row in DESCRIPTIVE["sweep"][arm] if row["benign_fp_rate"] <= share]
    return min(rows, key=lambda row: row["cutoff"])


def caught(arm: str, share: float) -> int:
    """Wave 2 caught early at that cutoff."""
    return strict(arm, share)["caught_before_by_wave"]["2"]


def cells(start: str) -> list[str]:
    """The three cells of the README's row that starts with ``start``, without the bold marks."""
    row = README.partition(f"| {start}")[2].split(" | ")
    return [cell.strip("* |") for cell in (*row[1:3], row[3].partition(" |")[0])]


def test_the_catches_with_at_most_one_percent_flagged():
    found = cells("Attacks by returning crews caught if [at most 1% of genuine customers]")
    assert found == [f"{caught(arm, 0.01)} of 120" for arm in ARMS]


def test_the_money_sent_after_the_first_flag():
    value = DESCRIPTIVE["avoidable_transfer_value"]
    assert cells("[Money sent after the first flag]") == [
        f"€{round(value[arm]['avoidable_eur'], -3):,.0f}" for arm in ARMS
    ]
    assert {f"€{value[arm]['total_eur'] / 1e6:.2f} million" for arm in ARMS} == {"€1.36 million"}
    assert "of €1.36 million sent to attackers" in README


def test_the_columns_are_in_the_order_the_cells_are_read():
    assert "| | With memory | Without memory | Fixed rules, no agents |" in README


def test_the_catches_at_the_other_limits():
    two, five = ([caught(arm, share) for arm in ARMS] for share in (0.02, 0.05))
    assert f"at 2% the row would read {two[0]}, {two[1]} and {two[2]}," in README
    assert f"and at 5% {five[0]}, {five[1]} and {five[2]}." in README


def test_one_percent_shows_the_widest_gap():
    for other in ("A", "B0"):
        gap = {share: caught("C", share) - caught(other, share) for share in (0.01, 0.02, 0.05)}
        assert gap[0.01] > max(gap[0.02], gap[0.05]), other


def test_the_cutoffs_of_the_row_with_at_most_one_percent():
    memory, without, rules = (strict(arm, 0.01)["cutoff"] for arm in ARMS)
    assert f"uses others: {memory} with memory, {without} without, {rules} for the fixed rules." in README


def test_the_shared_identifiers():
    kinds = result("shared-identifiers.json")["kinds"]
    normal, no_reuse = (kinds[kind]["total"] for kind in ("normal", "no_reuse"))
    both = "meko_and_postgres"  # row (g), read from the table; (d) is the handover inside the test
    assert f"[{normal['caught'][both]} of {normal['campaigns']}](docs/shared-identifiers.md)" in README
    assert (
        f"returning attacks and still flags {normal['genuine_flagged'][both]} of "
        f"{normal['genuine_customers']:,} genuine customers."
    ) in README
    assert normal["genuine_flagged"][both] == normal["genuine_flagged"]["rebuild"]  # "still"
    assert f"The table alone gives {normal['caught']['postgres_only']} caught." in README
    assert no_reuse["caught"]["postgres_only"] == 0  # "gives nothing"
    assert no_reuse["caught"]["rebuild"] == no_reuse["caught"][both]  # "all ... come with Meko"
    assert f"all {no_reuse['caught'][both]} catches come with Meko" in README


def test_the_customers_who_meet_a_remembered_identifier():
    settings = {row["name"]: row for row in result("shared-identifier-stress.json")["settings"]}
    none, five = settings["none"]["detectors"], settings["5%"]
    memory, without = five["detectors"]["memory"], five["detectors"]["off"]
    assert (
        f"flagged {memory['genuine_flagged']} of {five['genuine_customers']:,} genuine customers instead of "
        f"{none['memory']['genuine_flagged']}, and "
        f"still caught {memory['wave2_caught']} of "
        f"{five['wave2_campaigns']} attacks"
    ) in README
    assert none["memory"]["wave2_caught"] == memory["wave2_caught"]  # "still"
    more = memory["genuine_flagged"] - without["genuine_flagged"]
    assert (
        f"the flags went from {none['off']['genuine_flagged']} to {without['genuine_flagged']}, "
        f"with {without['wave2_caught']} caught: {more} fewer false "
        "alarms, a wider gap"
    ) in README
    assert none["off"]["wave2_caught"] == without["wave2_caught"]
    assert more / five["genuine_customers"] > 0.01  # the study's margin: one percentage point
    share = round(100 * five["colliding"]["customers"] / five["genuine_customers"])
    assert f"we let about {share}% of them do so, once each" in README


def test_the_option_that_asks_instead_of_blocking():
    detectors = result("ask-on-exact-match.json")["shares"]["5%"]["detectors"]
    today, asking = detectors["memory"], detectors["variant"]
    assert (
        f"brings the {today['genuine']['flagged']} down to {asking['genuine']['flagged']}, "
        f"but catches {asking['attacks']['returning_caught']} and flags many attacks later"
    ) in README
    minutes = "median_minutes_before_the_harm"
    assert asking["attacks"][minutes] < today["attacks"][minutes]


def test_the_second_detector_on_live_meko():
    run = result("second-live.json")
    caught = {
        way: [attack["playbook"] for attack in run["campaigns"] if attack[way]]
        for way in ("this_run", "rebuild", "without_meko", "no_rebuild")
    }
    assert f"It caught **{len(caught['this_run'])} of {len(run['campaigns'])}** returning attacks" in README
    assert caught["this_run"] == caught["rebuild"] == ["A5"] * 3  # the help-desk reset
    assert (len(caught["without_meko"]), len(caught["no_rebuild"])) == (0, 1)
    assert "it catches none without Meko and one without A's signed patterns" in README
    planted = [hit["verdict"] for hit in run["planted"]["last_search"] if hit["planted"]]
    verdicts = run["planted"]["verdicts"]["unsigned"] + planted.count("unsigned")
    assert run["planted"]["came_back"] == run["planted"]["searches"]
    assert f"came back in {verdicts} of {run['planted']['searches'] + 1} searches and was rejected" in README


def test_what_the_showcase_stored_on_live_meko():
    stored = result("showcase-live.json")["stored"]
    assert stored["case_files"] == stored["decision_turns"]
    turns = stored["decision_turns"]
    assert f"a case file for each of its {turns} decisions, six playbooks and three pattern cards" in README
    assert (stored["playbooks_indexed"], stored["pattern_cards_indexed"]) == (6, 3)


def test_the_library_on_live_meko():
    run = result("library-live.json")
    live, fake = (run[side]["hit_at_3"]["updates"] for side in ("this_run", "fakemeko"))
    library = run["library"]
    texts = f"{library['patterns']} patterns ({library['different_texts']} different texts)"
    assert f"In one run with {texts}" in README
    assert f"usable for {live['found']} of {live['of']} case updates." in README
    assert f"case updates. On FakeMeko it was {fake['found']}, and three" in README
    assert f"three picked at random would do for {run['this_run']['random_pick']:.0f}" in README
