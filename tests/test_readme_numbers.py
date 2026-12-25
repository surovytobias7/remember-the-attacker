"""Numbers in the README against the published result files in ``docs/results``.

The study's table, the second detector, the stress test and two live runs. What the
README leaves out stands in ``docs/submission.md`` and is checked there: the other limits, the money sent,
all rows of the second detector, the shared identifiers and the other live runs.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = " ".join((ROOT / "README.md").read_text("utf-8").split())
SUBMISSION = " ".join((ROOT / "docs" / "submission.md").read_text("utf-8").split())

RESULTS_PAGE = " ".join((ROOT / "docs" / "results.md").read_text("utf-8").split())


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


def test_the_study_table_has_the_header_that_the_protocol_asks_for():
    (header,) = set(re.findall(r"_Generator world-v1\.1; .+?_(?= )", RESULTS_PAGE))
    assert header in README
    assert header in SUBMISSION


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
    kinds = result("second-detector-model.json")["kinds"]
    total = kinds["normal"]["total"]
    assert (total["campaigns"], total["genuine_customers"]) == (120, 2680)
    caught_, flagged = total["caught"]["model"], total["genuine_flagged"]["model"]
    cells = [f"{caught_[row]} ({flagged[row]})" for row in ("without_meko", "plain_list")]
    assert (
        "| [A detector that starts empty](docs/second-detector-model.md), Claude agents | "
        f"{cells[0]} | **{caught_['rebuild']}** ({flagged['rebuild']}) | {cells[1]} |"
    ) in README
    assert "| | No sharing | Signed patterns on Meko | A plain shared list |" in README
    assert caught_["plain_list"] >= caught_["rebuild"]  # "a plain shared list catches as many"
    resets = total["by_playbook"]["A5"]
    assert resets["rebuild"] - resets["without_meko"] >= 0.9 * (caught_["rebuild"] - caught_["without_meko"])
    # The table in the submission: Claude, Claude without reuse, rules agents, rules agents without reuse.
    for name, row in {
        "with the signed patterns": "rebuild",
        "with Meko but without them: only its own memory": "no_rebuild",
        "without Meko": "without_meko",
        "the detector that ran all the time": "one_detector",
    }.items():
        cells = [
            (
                kinds[kind]["total"]["caught"][agents][row],
                kinds[kind]["total"]["genuine_flagged"][agents][row],
            )
            for agents in ("model", "rules")
            for kind in ("normal", "no_reuse")
        ]
        bold = 2 if row == "rebuild" else 0
        shown = [f"**{c}** ({f})" if at < bold else f"{c} ({f})" for at, (c, f) in enumerate(cells)]
        assert f"| {name} | {' | '.join(shown)} |" in SUBMISSION


def test_the_catches_with_at_most_one_percent_flagged():
    memory, without = (caught(arm, 0.01) for arm in ("C", "A"))
    assert (
        f"With at most 1% of genuine customers flagged, memory still catches **{memory} of 120** returning "
        f"campaigns and the same agents without memory **{without}**;"
    ) in SUBMISSION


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
        "with rules agents, a signed table in the project's own PostgreSQL catches "
        f"{caught_['postgres_only']} of the {normal['campaigns']} alone, the signed patterns from Meko "
        f"{caught_['rebuild']}, and both together [{caught_[both]}](shared-identifiers.md)."
    ) in SUBMISSION
    assert caught_["postgres_only"] > caught_["rebuild"]
    assert (
        "Where attackers do reuse identifiers, [a shared table of them](docs/shared-identifiers.md) without "
        "Meko gives an empty detector more"
    ) in README
    no_reuse = result("shared-identifiers.json")["kinds"]["no_reuse"]["total"]["caught"]
    assert (no_reuse["postgres_only"], no_reuse[both]) == (0, no_reuse["rebuild"])
    assert "Where no identifier is reused, the table adds nothing." in SUBMISSION


def test_the_patterns_add_nothing_where_many_more_customers_are_flagged():
    total = result("second-detector-model.json")["kinds"]["normal"]["total"]
    times = [
        round(total["by_cutoff"][cutoff]["rebuild"]["flagged"] / total["genuine_flagged"]["model"]["rebuild"])
        for cutoff in ("80", "72")
    ]
    assert (
        "in the first it is all but gone if the detector flags "
        f"about {times[0]} to {times[1]} times as many genuine customers"
    ) in README
    assert (
        f"at cutoffs of 72 and 80, where about {times[1]} and {times[0]} times as many genuine customers "
        "are flagged, the patterns add one attack or none."
    ) in SUBMISSION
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
        f"where about {share}% did, memory's false alarms rose from "
        f"{none['memory']['genuine_flagged']} to {five['memory']['genuine_flagged']} of {customers:,}, "
        "more than our study allowed; without memory, "
        f"{none['off']['genuine_flagged']} to {five['off']['genuine_flagged']}"
    ) in README
    assert (
        f"about {share}% of the genuine customers used such an identifier once. Memory's false alarms rose "
        f"from {none['memory']['genuine_flagged']} to {five['memory']['genuine_flagged']} of {customers:,}, "
        "beyond the study's margin of 1 percentage point; without memory they rose from "
        f"{none['off']['genuine_flagged']} to {five['off']['genuine_flagged']}."
    ) in SUBMISSION
    more = five["memory"]["genuine_flagged"] - five["off"]["genuine_flagged"]
    assert more / customers > 0.01  # the study's margin: one percentage point


def test_the_second_detector_on_live_meko():
    run = result("second-live.json")
    caught = {
        way: [attack["playbook"] for attack in run["campaigns"] if attack[way]]
        for way in ("this_run", "rebuild", "without_meko", "no_rebuild")
    }
    assert (
        "with crews that reuse no identifier: detector B caught "
        f"**{len(caught['this_run'])} of {len(run['campaigns'])}** returning attacks, all help-desk resets;"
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
        f"{turns} decision turns with their case files, six playbooks and three pattern cards" in SUBMISSION
    )
    assert (stored["playbooks_indexed"], stored["pattern_cards_indexed"]) == (6, 3)


def test_the_library_on_live_meko():
    run = result("library-live.json")
    live, fake = (run[side]["hit_at_3"]["updates"] for side in ("this_run", "fakemeko"))
    chance = run["this_run"]["random_pick"]
    assert live["found"] < chance  # "worse than chance"
    assert f"With {run['library']['patterns']} patterns stored" in README
    assert (
        f"at least one of the three returned was usable for {live['found']} of {live['of']} case updates; "
        f"FakeMeko reached {fake['found']}, a random pick {chance:.0f}." in README
    )
    assert (
        f"On FakeMeko it was {fake['found']}, and three at random would do it for {chance:.0f}." in SUBMISSION
    )
    again = result("library-extra-live.json")["this_run"]["hit_at_3"]["updates"]
    assert again["of"] == live["of"]
    assert (
        "With one more word in each question, a setting the study does not use, it was "
        f"{again['found']} ([why](docs/library-ranking.md)," in README
    )


def test_the_claude_agents_on_live_meko():
    live = result("live-evidence.json")
    updates, same = (sum(world[key] for world in live["agreement"]) for key in ("updates", "updates_same"))
    assert f"{same} of {updates} did ({100 * same / updates:.1f}%)." in SUBMISSION
    recalled = [action for world in live["points"] for action in world["recalled"]]
    assert [(action["attack"], action["actions"][1]) for action in recalled] == [(False, "block")]
    counted = sum(world["updates"] for world in live["points"])
    assert (
        f"The points for recalled memories changed one action in {counted} case updates, and that one was a "
        "mistake:** a genuine customer was blocked"
    ) in SUBMISSION


def test_two_banks_that_teach_each_other():
    totals = {kind: counts["total"] for kind, counts in result("exchange.json")["kinds"].items()}
    usual, no_reuse = totals["normal"], totals["no_reuse"]
    assert usual["campaigns"] == no_reuse["campaigns"] == 120
    assert usual["genuine_customers"] == no_reuse["genuine_customers"] == 2680
    for label, total in {
        "[Two banks that teach each other](docs/exchange.md), fixed rules": usual,
        "The same banks, attackers reuse no device or payee": no_reuse,
    }.items():
        caught_, flagged = total["caught"], total["genuine_flagged"]
        assert (
            f"| {label} | {caught_['alone']} ({flagged['alone']}) | **{caught_['exchange']}** "
            f"({flagged['exchange']}) | {caught_['plain_list']} ({flagged['plain_list']}) |"
        ) in README
    # In the usual worlds the gain is not mostly resets, and the README does not say it of that row.
    resets = no_reuse["by_playbook"]["A5"]
    gain = no_reuse["caught"]["exchange"] - no_reuse["caught"]["alone"]
    assert resets["exchange"] - resets["alone"] >= 0.9 * gain
    assert "In the first and the last row nearly all the gain is against help-desk resets" in README
    rows = {
        "each bank alone": "alone",
        "**both teach each other**": "exchange",
        "a plain list that both can read": "plain_list",
        "one detector for both banks": "one_detector",
    }
    for label, row in rows.items():
        cells = " | ".join(
            (f"**{total['caught'][row]}**" if row == "exchange" else str(total["caught"][row]))
            + f" ({total['genuine_flagged'][row]})"
            for total in (usual, no_reuse)
        )
        assert f"| {label} | {cells} |" in SUBMISSION
    assert "**A plain shared list catches as many attacks,**" in README
    assert all(t["caught"]["plain_list"] >= t["caught"]["exchange"] for t in totals.values())


def test_what_the_investigator_said_of_the_two_banks():
    (path,) = (ROOT / "rta" / "investigate" / "sessions").glob("ask-4-*.json")
    session = json.loads(path.read_text("utf-8"))
    assert session["question"]["text"].startswith("Why was this customer blocked, and who taught us that?")
    said = " ".join(claim["text"] for claim in session["answer"]["claims"]).lower()
    assert session["memory"]["asked_at"] == "bank-b"
    assert "who taught us: bank-a" in said
    assert "built its pattern from two bank-b patterns" in said
    assert "bank-b/b-1/pattern-1, was withdrawn by bank-b" in said
    assert "nobody has withdrawn it" in said  # bank A's own pattern
    for page in (README, SUBMISSION):
        assert "unasked that one of the two patterns behind" in page
        assert "had been withdrawn; the lesson itself had not." in page


def test_what_the_investigator_said_of_several_cases():
    sessions = list((ROOT / "rta" / "investigate" / "sessions").glob("ask-*.json"))
    assert len(sessions) == 5
    assert "has answered five questions on FakeMeko" in SUBMISSION
    (path,) = (path for path in sessions if path.name.startswith("ask-5-"))
    session = json.loads(path.read_text("utf-8"))
    assert [lookup["tool"] for lookup in session["lookups"]] == [
        "search_patterns",
        "list_decisions",
        "open_decision",
        "open_decision",
    ]
    named = {case["case"]: case["advice"] for case in session["answer"]["cases"]}
    code = session["code_list"]
    assert named == {case["case"]: case["advice"] for case in code["cases"]}
    assert list(named.values()) == ["lower_to_hold", "lower_to_hold"]
    assert not {case["case"] for case in code["indirect"]} & set(named)
    assert len(code["indirect"]) == 3
    assert "Code's list also names three cases for a pattern built on the withdrawn one" in SUBMISSION
    # The other turns that name the pattern: the agent saw six, and said this of all of them.
    other_turns = session["answer"]["claims"][1]
    assert other_turns["text"].startswith("In every other turn that names it, the pattern did not count.")
    assert other_turns["text"].endswith("so there is nothing to undo there.")
    assert len(other_turns["ids"]) == 6
    assert (
        "a withdrawn lesson had touched, it advised to lower two blocks to a hold, as code's list did then."
    ) in README
    assert (
        "a withdrawn lesson had touched, it listed the decisions in which the pattern counted, opened two "
        "and advised to lower both blocks to a hold, as code's list did then."
    ) in SUBMISSION
    nothing_to_undo = "there was nothing to undo in the other turns, but it had seen only a few of them."
    assert nothing_to_undo in SUBMISSION
    for page in (README, SUBMISSION):
        assert "One was a real attack, which neither said; code's list now keeps that block." in page
    # Since then code's list also looks at what the bank's own analyst confirmed. C0086 is that attack.
    (world,) = (w for w in result("exchange-review.json")["kinds"]["normal"]["worlds"] if w["seed"] == 101)
    (attack,) = (case for case in world["cases"] if case["customer"] == "C0086")
    assert not attack["genuine"]
    assert (attack["by_actions"], attack["advice"]) == (
        "lower to a hold",
        "keep: your analyst has confirmed this attack",
    )


def test_whom_a_withdrawn_mistake_touched():
    counts = result("exchange-review.json")["kinds"]["normal"]
    total = counts["total"]
    (world,) = (world for world in counts["worlds"] if world["seed"] == 101)
    advice = sorted((case["advice"], case["genuine"]) for case in world["cases"])
    assert advice == [
        ("keep: other reasons are enough", False),
        ("keep: other reasons are enough", True),
        ("keep: your analyst has confirmed this attack", False),
        ("keep: your analyst has confirmed this attack", False),
        ("lower to a hold", True),
    ]
    for page in (README, SUBMISSION):
        assert (
            "the mistake touched five customers. Two are attacks that their bank's analyst has confirmed, "
            "and two were blocked for other reasons too. One is left"
        ) in page
    changed, worlds = total["with_an_action_changed"], total["worlds"]
    assert f"Such a mistake changed a case in {changed} of the {worlds} months we developed on." in README
    release = [
        (world["seed"], case["genuine"])
        for world in counts["worlds"]
        for case in world.get("cases", [])
        if case["advice"] == "release, and ask for one more proof"
    ]
    assert len({seed for seed, _ in release}) == len(release) == 3  # one customer in each of three worlds
    assert sorted(genuine for _, genuine in release) == [False, True, True]
    assert (
        "In three of these the advice was to release the customer with one more proof, and one of them "
        "really was under attack."
    ) in README
    assert (
        "In three of these worlds the advice was to release a customer and ask for one more proof: two were "
        "genuine, one really was under attack"
    ) in SUBMISSION
    assert (
        f"in {changed} of the {worlds} development worlds such a mistake changed what a case came to, "
        f"{total['cases_changed']} of {total['cases']} cases, {total['genuine_cases_changed']} of them of "
        "genuine customers"
    ) in SUBMISSION


def test_the_sample_of_the_shadow_run():
    report = (ROOT / "rta" / "shadow" / "sample" / "report.md").read_text("utf-8")
    with_memory, attacks, rules = re.search(
        r"\*\*With memory, (\d+) of (\d+) attacks .+? with the rules alone, (\d+)\.", report
    ).groups()
    held, genuine, without = re.search(
        r"Genuine customers held or blocked: (\d+) of (\d+) with memory, (\d+) without", report
    ).groups()
    assert held == without
    assert (
        f"memory holds or blocks {with_memory} of {attacks} attacks before the harm, "
        f"the rules alone {rules}, and both hold or block {held} of {genuine} genuine customers."
    ) in SUBMISSION
    assert "and 6 earlier with it. In 5 of the 6 an identifier of a confirmed attack came back." in report
    assert "Six cases are stopped earlier, five of them through an identifier" in SUBMISSION
