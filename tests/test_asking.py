"""The count of asking instead of blocking (rta.detect.asking, docs/ask-on-exact-match.md): the page's
numbers, one world again, and the rule's reading of an attack. Rules agents and FakeMeko only."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest

from rta.cli import main
from rta.detect import asking as study
from rta.detect.asking import ASK, ASK_NO_WATCH, ASK_WEIGHT_4, BLOCKLIST, DETECTORS, MEMORY, OFF, WHEN
from rta.detect.features import WEIGHTS, risk_of_weight
from rta.world import generate

DOCS = Path(__file__).parents[1] / "docs"
TEXT = (DOCS / "ask-on-exact-match.md").read_text("utf-8")
PAGE = " ".join(TEXT.split())
REPORT = json.loads((DOCS / "results" / "ask-on-exact-match.json").read_text("utf-8"))
EARLIER = json.loads((DOCS / "results" / "shared-identifier-stress.json").read_text("utf-8"))
SHARES = REPORT["shares"]
FIVE = SHARES["5%"]["detectors"]
WORDS = {
    MEMORY: "today, with memory",
    ASK: "**variant**",
    ASK_NO_WATCH: "variant without point 4",
    ASK_WEIGHT_4: "variant, own weight 4 is enough",
    OFF: "without memory",
    BLOCKLIST: "with a blocklist",
}
SIGNS = {
    "foreign_geo": "outside the home country",
    "hosting_ip": "hosting provider",
    "limit_change": "transfer limit changed",
    "new_device": "new device",
    "credential_after_support": "credential change after a support call",
    "credential_change": "credential change",
    "sensitive_support": "sensitive support call",
    "unregistered_caller": "unknown caller number",
    "new_payee": "new payee",
    "password_only_new_device": "password-only login on a new device",
}


def row(*cells: object) -> str:
    return "| " + " | ".join(map(str, cells)) + " |"


def table(*lines: str) -> str:
    return "\n".join([lines[0], "|" + "---|" * (lines[0].count(" | ") + 1), *lines[1:]])


def counts(name: str, found: dict[str, int]) -> list[object]:
    return [found[key] for key in ("flagged", "blocked", "held_only", "asked")]


def tables() -> list[str]:
    attacks = {name: found["attacks"] for name, found in FIVE.items()}
    kinds = {"payee": "mule account", "device": "device"}
    return [
        table(
            row("Share", "Detector", "Returning attacks caught, of 120", "All caught, of 220",
                "Genuine customers flagged, of 2,680", "Blocked", "Held only", "Asked"),
            *(
                row(share, WORDS[n], found["attacks"]["returning_caught"], found["attacks"]["all_caught"],
                    *counts(n, found["genuine"]))
                for share, r in SHARES.items() for n, found in r["detectors"].items()
            ),
        ),
        table(
            row("Share", "Colliding", "Detector", "Flagged", "Blocked", "Held only", "Asked",
                "Asked, never flagged"),
            *(
                row(share, found["colliding"]["customers"], WORDS[n], *counts(n, found["colliding"]),
                    found["colliding"]["asked_only"])
                for share, r in SHARES.items() if share != "0%" for n, found in r["detectors"].items()
            ),
        ),
        table(
            row("Detector", "Before the harm", "On the harmful event", "Only after it", "Never"),
            *(row(WORDS[n], *(a["first_flag"][key] for key in WHEN)) for n, a in attacks.items()),
        ),
        table(
            row("World", "Attack", "Remembered identifier", "The customer's own signs before the harm",
                "Today flags it", "First flag of the variant", "Could the attacker answer?"),
            *(
                row(r["seed"], f"{r['campaign_id']} ({r['playbook']})", *(kinds[k] for k in r["identifiers"]),
                    ", ".join(SIGNS[s] for s in r["own_signals_before_the_harm"]),
                    f"{r['today_flagged_minutes_before']:.0f} min before the harm",
                    {"at": "the harmful transfer"}[r["first_flag_now"]], r["attacker_can_answer"])
                for r in FIVE[ASK]["lost"]
            ),
        ),
        table(
            row("Detector", "Returning attacks stopped, of 120", "All stopped, of 220"),
            *(row(WORDS[n], a["best_case"]["returning"], a["best_case"]["all"]) for n, a in attacks.items()),
        ),
        table(
            row("Share", "Detector", "Cutoff", "Genuine customers flagged", "Returning attacks caught",
                "All attacks caught", "First flag, minutes before the harm (median)"),
            *(
                line
                for share, r in SHARES.items()
                for high in [r["today_at_a_higher_cutoff"]]
                for v in [r["detectors"][ASK]]
                for line in (
                    row(share, WORDS[ASK], 72, v["genuine"]["flagged"], v["attacks"]["returning_caught"],
                        v["attacks"]["all_caught"], f"{v['attacks']['median_minutes_before_the_harm']:.0f}"),
                    row(share, WORDS[MEMORY], high["cutoff"], high["genuine_flagged"],
                        high["returning_caught"], high["all_caught"],
                        f"{high['median_minutes_before_the_harm']:.0f}"),
                )
            ),
        ),
    ]  # fmt: skip


def test_the_tables_of_the_page_are_the_count_s():
    body = TEXT[TEXT.index("## The result") :]
    assert re.findall(r"(?:^\|.*\n)+", body, re.M) == [t + "\n" for t in tables()]


def test_the_statements_of_the_page_are_the_count_s():
    today, ask, off = FIVE[MEMORY], FIVE[ASK], FIVE[OFF]
    own, still, late = ask["colliding"], ask["colliding_still_flagged"], ask["later"]
    high, high_1 = (SHARES[s]["today_at_a_higher_cutoff"] for s in ("5%", "1%"))
    one, why = SHARES["1%"]["detectors"][ASK], ask["why_flagged"]["returning"]
    caught = {name: found["attacks"]["returning_caught"] for name, found in FIVE.items()}
    flagged = {name: found["genuine"]["flagged"] for name, found in FIVE.items()}
    medians = [late["median_minutes_before_the_harm"][name] for name in (ASK, MEMORY)]
    for statement in (
        f"flags {flagged[ASK]} of 2,680 instead of {flagged[MEMORY]}. Without memory it is {flagged[OFF]}.",
        f"Of the {own['customers']} customers who meet one, it blocks {own['blocked']} instead of"
        f" {today['colliding']['blocked']}.",
        f"It catches {caught[ASK]} returning attacks of 120 instead of {caught[MEMORY]}. Without"
        f" memory it is"
        f" {caught[OFF]}.",
        f"Of the {late['both']} attacks that both catch, it catches {late['later']} later.",
        f"The first flag comes {medians[0]:.0f} minutes before the harm in the middle case, not"
        f" {medians[1]:.0f}.",
        f"from 72 to {high['cutoff']} flags {high['genuine_flagged']} customers and catches"
        f" {high['returning_caught']} returning attacks, but fewer of all attacks:"
        f" {high['all_caught']} against"
        f" {ask['attacks']['all_caught']}.",
        f"At 1% colliding customers a cutoff of {high_1['cutoff']} does better than the variant.",
        f"The variant catches {REPORT['verdict']['returning_caught']}, and the line was"
        f" {study.FEWEST_CATCHES}. It"
        f" flags {REPORT['verdict']['extra_genuine_flagged']} genuine customers more than the"
        f" rules without memory,"
        f" and the line was {study.MOST_EXTRA_FLAGGED}.",
        f"At 5% the variant makes {ask['genuine']['step_ups']:,} step-ups on genuine customers, against"
        f" {today['genuine']['step_ups']:,} today.",
        f"Point 4 is worth {caught[ASK] - caught[ASK_NO_WATCH]} returning attacks.",
        f"the variant catches {caught[ASK_NO_WATCH]}, fewer than the blocklist. The watch costs"
        f" {flagged[ASK] - flagged[ASK_NO_WATCH]} genuine customers at 5%.",
        f"and flags {flagged[ASK_WEIGHT_4]} customers instead of {flagged[ASK]}.",
        f"Of the {own['flagged']} whom the variant still flags at 5%,"
        f" {still['why']['new sign after the question']}"
        " showed a new sign after the question",
        f"{still['why']['score without the match']} are flagged by the score without the match, and"
        f" {still['why']['no exact match in the case']} have no exact match in the case",
        f"Of the {caught[ASK]} returning attacks, {why['new sign after the question']} are caught"
        f" because of a new"
        f" sign after the question, {why['score without the match']} because the score without the"
        f" match reached"
        f" the cutoff, {why['no exact match in the case']} before the case had an exact match,"
        f" {why['behaviour match']} by a behaviour match and {why['second identifier']} by a"
        f" second identifier.",
        f"{own['asked_without_a_second_factor']} of the {own['asked']} colliding customers who are"
        f" asked at 5% have"
        " no second factor",
        f"(Over all {today['attacks']['all_caught']} attacks that today's detector catches, its"
        f" middle case is {today['attacks']['median_minutes_before_the_harm']:.0f} minutes.)",
    ):
        assert statement in PAGE, statement
    assert sum(why.values()) == caught[ASK]
    assert sum(still["why"].values()) == own["flagged"]
    assert caught[ASK_NO_WATCH] < caught[BLOCKLIST]
    assert [len(FIVE[name]["lost"]) for name in (ASK, ASK_WEIGHT_4)] == [3, 1]
    assert high_1["returning_caught"] > one["attacks"]["returning_caught"]
    assert high_1["all_caught"] == one["attacks"]["all_caught"]
    assert high_1["genuine_flagged"] < one["genuine"]["flagged"]
    assert not REPORT["verdict"]["speaks_against"]
    assert off["attacks"]["returning_caught"] == 80


def test_what_holds_at_every_share():
    zero = SHARES["0%"]["detectors"]
    for r in SHARES.values():
        found = r["detectors"]
        assert (r["returning_attacks"], r["all_attacks"]) == (120, 220)
        for name in DETECTORS:
            assert found[name]["attacks"] == zero[name]["attacks"]  # no collision helps or hides an attacker
            assert sum(found[name]["attacks"]["first_flag"].values()) == 220
        assert found[ASK]["lost"] == zero[ASK]["lost"]
        assert found[ASK]["later"] == zero[ASK]["later"]
        assert "own signs" not in found[ASK]["why_flagged"]["all"]
        assert "own signs" not in found[ASK]["colliding_still_flagged"]["why"]
        others = {n: found[n]["genuine"]["flagged"] - found[n]["colliding"]["flagged"] for n in study.RULES}
        today = found[MEMORY]["genuine"]["flagged"] - found[MEMORY]["colliding"]["flagged"]
        assert set(others.values()) == {today}  # who does not collide is treated as before
    assert zero[ASK]["genuine"] == zero[MEMORY]["genuine"]


def test_today_s_numbers_are_the_earlier_count_s():
    assert REPORT["seeds"] == EARLIER["seeds"] == list(range(100, 120))
    earlier = {"0%": "none", "1%": "1%", "5%": "5%"}
    for share, r in SHARES.items():
        (old,) = [s for s in EARLIER["settings"] if s["name"] == earlier[share]]
        for name in (MEMORY, OFF, BLOCKLIST):
            now, then = r["detectors"][name], old["detectors"][name]
            assert now["attacks"]["returning_caught"] == then["wave2_caught"]
            assert now["attacks"]["all_caught"] == then["wave2_caught"] + then["wave1_caught"]
            assert now["genuine"]["flagged"] == then["genuine_flagged"]
            for key in ("flagged", "blocked", "held_only"):
                assert now["colliding"][key] == then["colliding"][key]
            assert now["colliding"]["asked_only"] == then["colliding"]["stepped_up_only"]


@pytest.fixture(scope="module")
def world() -> study.Replayed:
    return asyncio.run(study.replay_world(103, 0.05))


def test_the_count_comes_out_again_for_one_world(world):
    (saved,) = [w for w in SHARES["5%"]["worlds"] if w["seed"] == 103]
    found = study.count([world])
    assert found["worlds"] == [saved]
    assert found["detectors"][ASK]["lost"] == [r for r in FIVE[ASK]["lost"] if r["seed"] == 103]


def test_one_lost_attack_by_hand(world):
    (campaign,) = [c for c in world.world.campaigns if c["campaign_id"] == "W2-05"]
    ids = campaign["event_ids"]
    harm = ids.index(campaign["completion"]["event_id"])
    today, asked = ([world.actions[name][i] for i in ids[: harm + 1]] for name in (MEMORY, ASK))
    assert today == ["allow", "step_up", "step_up", "step_up", "block", "block"]
    assert asked == ["allow", "step_up", "step_up", "step_up", "step_up", "block"]
    assert (study.when(world, MEMORY, campaign), study.when(world, ASK, campaign)) == ("before", "at")
    assert study.answer(world, campaign) == "yes"
    assert not study.stopped_at_best(world, ASK, campaign)


def test_the_stories_of_the_lost_attacks():
    phishing, helpdesk, stuffing = FIVE[ASK]["lost"]
    assert risk_of_weight(sum(WEIGHTS[s] for s in ("hosting_ip", "foreign_geo", "new_device"))) >= 30
    assert "the same signs on the new device give 27, and a raised limit gives 10" in PAGE
    assert risk_of_weight(WEIGHTS["hosting_ip"] + WEIGHTS["foreign_geo"]) == 27
    assert risk_of_weight(WEIGHTS["limit_change"]) == 10
    assert "the support call falls just short of the 30" in PAGE
    assert risk_of_weight(WEIGHTS["sensitive_support"] + WEIGHTS["unregistered_caller"]) == 27
    assert f"the score is {helpdesk['highest_score_without_the_match']}, one point below the cutoff" in PAGE
    assert helpdesk["highest_score_without_the_match"] == REPORT["cutoff"] - 1
    assert f"The question came {stuffing['today_flagged_minutes_before']:.0f} minutes before the harm" in PAGE
    assert [r["attacker_can_answer"] for r in (phishing, helpdesk)] == ["yes", "yes"]
    assert {r["harm"] for r in FIVE[ASK]["lost"]} == {"cash_out"}
    assert {c["playbook"] for c in generate(109).campaigns if c["wave"] < 3} == {"A1", "A2", "A4", "A5"}


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 22, 99, 120, True])
def test_only_development_worlds_are_counted(seed):
    with pytest.raises(ValueError, match="a seed from 100 to 119"):
        asyncio.run(study.replay_world(seed, 0.0))


def test_the_command_writes_the_report(monkeypatch, tmp_path, capsys):
    async def saved() -> dict[str, Any]:
        return REPORT

    monkeypatch.setattr(study, "study", saved)
    assert main(["askfirst", "--out", str(tmp_path)]) == 0
    assert json.loads((tmp_path / "ask-on-exact-match.json").read_text("utf-8")) == REPORT
    out = capsys.readouterr().out
    assert "exploratory, on the worlds that suggested the variant" in out
    assert re.search(r"^5% +variant +107 +160 +108 +124 +110 +14 +655 +28 +26 +121$", out, re.M)
    assert "world 109 W2-02 A1: device" in out
