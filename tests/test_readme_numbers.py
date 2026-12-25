"""Numbers in the README against the published result files in ``docs/results``.

The study's table, what a bank could gain, the second detector, the stress test and the live runs. The
other limits and the money sent stand in ``docs/submission.md`` and are checked there.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = " ".join((ROOT / "README.md").read_text("utf-8").split())
SUBMISSION = " ".join((ROOT / "docs" / "submission.md").read_text("utf-8").split())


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


def test_the_study_table():
    memory, without = (result("eval.json")["arms"][arm] for arm in ("C", "A"))
    returning, new = (
        [(arm["caught_before_by_wave"][wave], arm["campaigns_by_wave"][wave]) for arm in (memory, without)]
        for wave in ("2", "3")
    )
    assert "| | With memory | Without memory |" in README
    assert (
        f"caught in time | **{returning[0][0]} of {returning[0][1]}** "
        f"| {returning[1][0]} of {returning[1][1]} |"
    ) in README
    assert (
        f"**New attacks caught in time** | **{new[0][0]} of {new[0][1]}** | **{new[1][0]} of {new[1][1]}** |"
    ) in README
    flagged = [
        f"{arm['benign_fp_customers']} ({100 * arm['benign_fp_rate']:.1f}%)" for arm in (memory, without)
    ]
    assert f"customers flagged, of {memory['benign_cohort']:,} | {flagged[0]} | {flagged[1]} |" in README
    months = sorted(arm["worlds_over_budget"] for arm in (memory, without))
    assert f"{months[0]} or {months[1]} of 20 months exceed our 5% limit" in README


def test_what_only_memory_caught():
    cells = result("eval.json")["primary"]["cells"]
    evidence = DESCRIPTIVE["memory_evidence"]["only_treatment"]["by_evidence"]
    assert (
        f"Of {cells['only_treatment']} returning attacks caught only with memory "
        f"({cells['only_baseline']} only without), {evidence['indicator']} had an exact identifier"
    ) in README
    assert f"{evidence['behaviour']} had a recalled pattern instead, {evidence['none']} neither." in README


def test_agents_against_fixed_rules():
    agents, rules = (result("eval.json")["arms"][arm]["caught_before_by_wave"]["2"] for arm in ("A", "B0"))
    assert (f"Claude agents caught {agents} returning attacks, fixed rules {rules}.") in README


def test_the_second_detector_with_claude_agents():
    total = result("second-detector-model.json")["kinds"]["normal"]["total"]
    rows = {
        "**with A's patterns from Meko**": "rebuild",
        "with Meko, without A's patterns": "no_rebuild",
        "without Meko": "without_meko",
        "one detector running throughout": "one_detector",
    }
    assert total["campaigns"] == 120
    assert total["genuine_customers"] == 2680
    for name, row in rows.items():
        caught_, flagged = total["caught"]["model"][row], total["genuine_flagged"]["model"][row]
        shown = f"**{caught_}**" if row == "rebuild" else caught_
        assert f"| {name} | {shown} | {flagged} |" in README


def test_the_catches_with_at_most_one_percent_flagged():
    memory, without, rules = (caught(arm, 0.01) for arm in ARMS)
    assert "with at most 1% of genuine customers flagged, memory catches" in README
    assert (
        f"[{memory} of 120](docs/results.md#at-stricter-cutoffs-exploratory-no-test) returning attacks, "
        f"the same agents without it {without}, fixed rules {rules}."
    ) in README


def test_the_catches_at_the_other_limits():
    two, five = ([caught(arm, share) for arm in ARMS] for share in (0.02, 0.05))
    assert (
        f"There fixed rules catch {caught('B0', 0.01)}. For memory, no memory and fixed rules the counts "
        f"are {two[0]}, {two[1]} and {two[2]} at 2%, and {five[0]}, {five[1]} and {five[2]} at 5%."
    ) in SUBMISSION


def test_one_percent_shows_the_widest_gap():
    assert "1% shows the widest gap" in SUBMISSION
    for other in ("A", "B0"):
        gap = {share: caught("C", share) - caught(other, share) for share in (0.01, 0.02, 0.05)}
        assert gap[0.01] > max(gap[0.02], gap[0.05]), other


def test_the_money_sent_after_the_first_flag():
    value = DESCRIPTIVE["avoidable_transfer_value"]
    memory, without, rules = (f"€{round(value[arm]['avoidable_eur'], -3):,.0f}" for arm in ARMS)
    assert {f"€{value[arm]['total_eur'] / 1e6:.2f} million" for arm in ARMS} == {"€1.36 million"}
    assert "Attackers were sent €1.36 million in the twenty worlds" in SUBMISSION
    assert (
        f"{memory} left after the first flag with memory, {without} without it and {rules} with fixed"
        in SUBMISSION
    )


def test_the_shared_identifiers():
    normal = result("shared-identifiers.json")["kinds"]["normal"]["total"]
    both = "meko_and_postgres"  # row (g), read from the table; (d) is the handover inside the test
    caught_ = normal["caught"]
    assert (
        "With fixed rules instead of Claude agents, a signed PostgreSQL table of exact identifiers "
        f"catches {caught_['postgres_only']}, Meko {caught_['rebuild']}, "
        f"both [{caught_[both]} of {normal['campaigns']}](docs/shared-identifiers.md)"
    ) in README


def test_the_patterns_add_nothing_where_many_more_customers_are_flagged():
    total = result("second-detector-model.json")["kinds"]["normal"]["total"]
    times = [
        round(total["by_cutoff"][cutoff]["rebuild"]["flagged"] / total["genuine_flagged"]["model"]["rebuild"])
        for cutoff in ("80", "72")
    ]
    assert (
        f"If we flag about {times[0]} to {times[1]} times as many genuine customers, "
        "the patterns add one attack or none."
    ) in README
    for cutoff in ("72", "80"):
        rows = total["by_cutoff"][cutoff]
        for other in ("no_rebuild", "without_meko"):
            assert rows["rebuild"]["caught"] - rows[other]["caught"] in (0, 1)


def test_the_customers_who_meet_a_remembered_identifier():
    settings = {row["name"]: row for row in result("shared-identifier-stress.json")["settings"]}
    none, five = settings["none"]["detectors"], settings["5%"]["detectors"]
    customers = settings["5%"]["genuine_customers"]
    share = round(100 * settings["5%"]["colliding"]["customers"] / customers)
    assert (
        f"where about {share}% did (not a study result), memory's false alarms rose from "
        f"{none['memory']['genuine_flagged']} to {five['memory']['genuine_flagged']} of {customers:,}, "
        "beyond our study's margin; without memory, "
        f"{none['off']['genuine_flagged']} to {five['off']['genuine_flagged']}"
    ) in README
    more = five["memory"]["genuine_flagged"] - five["off"]["genuine_flagged"]
    assert more / customers > 0.01  # the study's margin: one percentage point


def test_the_second_detector_on_live_meko():
    run = result("second-live.json")
    caught = {
        way: [attack["playbook"] for attack in run["campaigns"] if attack[way]]
        for way in ("this_run", "rebuild", "without_meko", "no_rebuild")
    }
    assert (
        f"detector B caught **{len(caught['this_run'])} of {len(run['campaigns'])}** returning attacks"
        in README
    )
    assert caught["this_run"] == caught["rebuild"] == ["A5"] * 3  # the help-desk reset
    assert (len(caught["without_meko"]), len(caught["no_rebuild"])) == (0, 1)
    assert "counted offline, none without Meko and one without A's patterns" in README
    planted = [hit["verdict"] for hit in run["planted"]["last_search"] if hit["planted"]]
    verdicts = run["planted"]["verdicts"]["unsigned"] + planted.count("unsigned")
    assert run["planted"]["came_back"] == run["planted"]["searches"]
    assert (
        f"came back in {verdicts} of {run['planted']['searches'] + 1} searches and was rejected each time"
        in README
    )


def test_what_the_showcase_stored_on_live_meko():
    stored = result("showcase-live.json")["stored"]
    assert stored["case_files"] == stored["decision_turns"]
    turns = stored["decision_turns"]
    assert (
        f"Meko stored {turns} decisions and their case files, six playbooks and three pattern cards" in README
    )
    assert (stored["playbooks_indexed"], stored["pattern_cards_indexed"]) == (6, 3)


def test_the_library_on_live_meko():
    run = result("library-live.json")
    live, fake = (run[side]["hit_at_3"]["updates"] for side in ("this_run", "fakemeko"))
    chance = run["this_run"]["random_pick"]
    assert live["found"] < chance  # "worse than chance"
    assert f"With {run['library']['patterns']} patterns stored" in README
    assert f"usable for {live['found']} of {live['of']} case updates;" in README
    assert f"FakeMeko reached {fake['found']}, a random pick {chance:.0f}" in README
    again = result("library-extra-live.json")["this_run"]["hit_at_3"]["updates"]
    assert again["of"] == live["of"]
    assert (
        "With one more word in each question (an opt-in, not in the study), a second run reached"
        f" {again['found']} "
    ) in README


def test_the_claude_agents_on_live_meko():
    live = result("live-evidence.json")
    updates, same = (sum(world[key] for world in live["agreement"]) for key in ("updates", "updates_same"))
    assert f"{100 * same / updates:.1f}% of actions on case updates matched FakeMeko's." in README
    recalled = [action for world in live["points"] for action in world["recalled"]]
    assert [(action["attack"], action["actions"][1]) for action in recalled] == [(False, "block")]
    counted = sum(world["updates"] for world in live["points"])
    assert (
        f"changed one action in {counted}, wrongly blocking a genuine customer (new attacks left out)."
        in README
    )
