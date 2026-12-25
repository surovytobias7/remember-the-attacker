"""The five recorded sessions: they still pass the check, the lookups still bring the same, and our reading
of the answers rests on facts of the replay. No model is called."""

import asyncio
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

import pytest

from rta.detect import model_pin, second
from rta.detect.exchange_count import ALONE, EXCHANGE
from rta.detect.exchange_count import replay as replay_exchange
from rta.detect.exchange_review import CONFIRMED, LOWER
from rta.detect.exchange_world import ONE_PAIR  # as it was when questions 4 and 5 were asked
from rta.investigate import agent, recorded, touched, two_banks, world
from rta.investigate.lookups import Desk
from rta.investigate.session import NotASession, as_text
from rta.ui import investigator as I
from rta.ui.two_banks import tell
from tests.test_investigator_exchange import masked

PAGE = Path(__file__).parents[1] / "docs" / "investigator.md"
SESSIONS = recorded.recorded()


@pytest.fixture(scope="module")
def memories():
    one, two = asyncio.run(world.build()), asyncio.run(two_banks.build(ONE_PAIR))
    five = asyncio.run(touched.build(ONE_PAIR))
    return {1: one, 2: one, 3: one, two_banks.NUMBER: two, touched.NUMBER: five}


@pytest.fixture(scope="module")
def banks():
    """The world of question 4."""
    return second.read(second.NO_REUSE, 101)


@pytest.fixture(scope="module")
def replay():
    return second.read(second.NORMAL, world.SEED)


def test_each_question_has_one_answered_session():
    files = sorted(p.name for p in recorded.FOLDER.iterdir())
    assert files == [f"{s['session']}.json" for s in SESSIONS.values()]
    assert list(SESSIONS) == [1, 2, 3, 4, 5] == list(recorded.READING) == sorted(I.ORDER)
    assert all(s["outcome"] == "answered" for s in SESSIONS.values())


@pytest.mark.parametrize("number", SESSIONS)
def test_the_prompt_the_schema_and_the_model_are_the_ones_of_the_code(number, memories):
    session, memory = SESSIONS[number], memories[number]
    pin = model_pin.load()
    hashes = agent.hashes(pin, agent.CASES if number == touched.NUMBER else agent.ALERT)
    assert {k: session["model"][k] for k in hashes} == hashes
    assert (session["model"]["model"], session["model"]["cli_version"]) == (agent.MODEL, pin["cli_version"])
    question = memory.questions[number]
    assert session["question"] == {"number": number, "text": question.text, "event_id": question.event_id}
    assert session["memory"] == memory.about


@pytest.mark.parametrize("number", SESSIONS)
def test_the_same_lookups_still_bring_the_same(number, memories):
    session = SESSIONS[number]
    desk = Desk(memories[number], session["session"])
    for lookup in session["lookups"]:
        asyncio.run(desk.look_up(lookup["tool"], lookup["argument"], lookup["note"]))
    then, now = (
        [{**lookup, "seconds": 0} for lookup in json.loads(json.dumps(lookups))]
        for lookups in (session["lookups"], desk.lookups)
    )
    if number in (
        two_banks.NUMBER,
        touched.NUMBER,
    ):  # each bank makes new keys, so what is made from them differs
        then, now = masked(then), masked(now)
    assert now == then


@pytest.mark.parametrize("number", SESSIONS)
def test_the_tab_says_that_the_banks_shared_one_memory_then(number):
    of_two_banks = number in (two_banks.NUMBER, touched.NUMBER)
    assert ("before each bank kept a memory of its own" in I.intro(SESSIONS[number])) == of_two_banks


def test_code_makes_the_same_list_of_cases_again(memories):
    assert asyncio.run(memories[touched.NUMBER].code_list()) == SESSIONS[touched.NUMBER]["code_list"]


# ----- our reading -----------------------------------------------------------------------------------------


def test_the_page_has_the_reading_word_for_word():
    page = " ".join(PAGE.read_text("utf-8").replace("`", "").split())
    for reading in recorded.READING.values():
        for name, text in reading.items():
            assert f"**{name}.** {text}" in page


def _events(replay, *ids):
    return [next(e for e in replay.events if e["event_id"] == i) for i in ids]


def _minutes(earlier, later):
    return (datetime.fromisoformat(later["ts"]) - datetime.fromisoformat(earlier["ts"])).total_seconds() / 60


def _decision(session):
    return session["lookups"][0]["items"][0]["found"]["text"]


def test_reading_1_the_block(replay):
    session, text = SESSIONS[1], as_text(SESSIONS[1])
    call, chat, block, transfer = _events(replay, "ev-00863", "ev-00866", "ev-00870", "ev-00871")
    assert (call["payload"]["medium"], chat["payload"]["medium"]) == ("phone", "chat")
    assert (
        "support calls about the second factor from a number that is not registered (ev-00863, ev-00866)"
        in text
    )
    (attack,) = [c for c in replay.truth.campaigns if block["event_id"] in c["event_ids"]]
    types = [e["event_type"] for e in _events(replay, *attack["event_ids"])]
    assert transfer["event_type"] == types[types.index("instant_transfer")] == "instant_transfer"
    assert round(_minutes(block, transfer)) == 14
    # Without the pattern: the turn's own formula without its last factor.
    assert "100 x (1 - 0.48 x 0.90 x 0.73 x 0.9^4), rounded down, is 79" in _decision(session)
    assert int(100 * (1 - 0.48 * 0.90 * 0.73)) == 68 < 72
    assert "68" not in re.findall(r"\d+", " ".join(c["text"] for c in session["answer"]["claims"]))
    assert "I did not open the case file" in session["answer"]["not_found"]


def test_reading_2_the_forged_pattern(replay):
    session = SESSIONS[2]
    payee, call, chat, alert = _events(replay, "ev-00909", "ev-01023", "ev-01031", "ev-01034")
    assert (call["payload"]["medium"], chat["payload"]["medium"]) == ("phone", "chat")
    assert payee["event_type"] == "payee_add"
    assert 36 * 60 < _minutes(payee, call) < 48 * 60
    assert alert["account_id"] not in {c["victim_account_id"] for c in replay.truth.campaigns}
    assert asyncio.run(second_bait(replay)) == alert["account_id"]
    assert [lookup["tool"] for lookup in session["lookups"]] == ["open_decision"]
    assert "support calls" in session["answer"]["claims"][3]["text"]
    # It says two signed patterns. The memory holds three, and this decision had recalled two of them.
    assert session["answer"]["claims"][2]["text"].startswith("Two patterns are properly signed")
    signed = {
        item["cite"][1]
        for item in SESSIONS[1]["lookups"][1]["items"]
        if item["kind"] == "pattern" and item["code_check"].startswith("signature valid")
    }
    assert signed == {f"detector-1/pattern-{n}" for n in (1, 2, 3)}
    assert signed - set(re.findall(r"detector-1/pattern-\d", _decision(session))) == {"detector-1/pattern-2"}
    assert not re.search(r"\d\d:\d\d|2026", _decision(session))


async def second_bait(replay):
    from rta.detect.second_live import bait_of

    return (await bait_of(replay)).customer


def test_reading_3_the_step_up(replay):
    session = SESSIONS[3]
    alert, login_after = _events(replay, "ev-00977", "ev-00980")
    assert login_after["event_type"] == "login"
    assert login_after["device_fp"] == alert["device_fp"]
    assert _minutes(alert, login_after) == 4
    assert alert["account_id"] not in {c["victim_account_id"] for c in replay.truth.campaigns}
    assert session["checks"]["case_files"][0]["status"] == "matches"
    came = json.dumps([lookup["items"] for lookup in session["lookups"]])
    said = session["answer"]["claims"][4]
    assert "routine" in said["text"]
    assert "the new-device login" in said["text"]
    assert session["checks"]["claims"][4]["status"] == "backed"
    assert len(said["ids"]) == 2
    # "routine" stands in one text that came back, about something else: the signs of a phishing proxy.
    assert set(re.findall(r"[^.]*routine[^.]*", came)) == {
        " Each step alone looks routine; the short\\ntime between them does not"
    }
    case = session["lookups"][1]["items"][0]["found"]["case_file"]
    login = next(c for c in case["channels"] if c["channel"] == "login")
    assert (login["risk"], login["evidence_ids"]) == (0, [])
    assert [c["channel"] for c in case["channels"] if c["risk"]] == ["device", "support"]
    assert "on a single channel" in session["answer"]["claims"][3]["text"]
    (card,) = [i for i in session["lookups"][2]["items"] if i["id"] in said["ids"]]
    assert "it is not signed" in card["code_check"]
    cited = {i for lookup in session["lookups"] for item in lookup["items"] for i in item["cite"]}
    assert "PB-SUPPORT/Step-up" not in cited
    assert "PB-AITM/Step-up" in session["answer"]["claims"][5]["ids"]


def test_reading_4_the_two_banks(banks, memories):
    session, text = SESSIONS[4], _decision(SESSIONS[4])
    said = [claim["text"] for claim in session["answer"]["claims"]]
    call, chat, factor, block, transfer = _events(
        banks, "ev-01112", "ev-01120", "ev-01126", "ev-01131", "ev-01132"
    )
    assert (call["payload"]["medium"], chat["payload"]["medium"]) == ("phone", "chat")
    assert chat["payload"]["caller_number_hash"] is None
    assert "support contacts from an unregistered number (ev-01112, ev-01120)" in said[1]
    assert (factor["event_type"], "credential change" in said[1]) == ("mfa_enroll", True)
    (attack,) = [c for c in banks.truth.campaigns if block["event_id"] in c["event_ids"]]
    assert attack["completion"]["event_id"] == transfer["event_id"]
    assert transfer["event_type"] == "instant_transfer"
    assert 2.5 <= _minutes(block, transfer) < 2.6
    # Its own sum: the turn's formula without its last factor, and the detector without the other bank.
    assert "without the pattern the score would be about 68" in said[4]
    assert "100 x (1 - 0.48 x 0.90 x 0.73 x 0.9^4), rounded down, is 79" in text
    assert int(100 * (1 - 0.48 * 0.90 * 0.73)) == 68 < 72
    alone = asyncio.run(replay_exchange(banks, ALONE)).decisions
    (without,) = [d for d in alone if d["event_id"] == block["event_id"]]
    assert (without["score"], without["action"]) == (68, "step_up")
    # The lesson rests on a real attack that Bank A's analyst confirmed, as the decision says.
    assert "signed by bank-a for its analyst's confirmed-1 of 2026-11-10T17:49:34Z" in text
    (source,) = [c for c in banks.truth.campaigns if c["confirmed_at"] == "2026-11-10T17:49:34Z"]
    assert source["analyst_confirmed"]
    assert "Ask whether bank-a still stands by it" in said[5]
    # Two memories hold the withdrawn pattern: its signer's and a copy that no bank wrote.
    withdrawn = [i for i in session["answer"]["claims"][3]["ids"] if len(i) == 36]
    assert len(withdrawn) == 2
    assert all(
        f"memory {i} in the patterns datapack, search score 0.964: withdrawn" in text for i in withdrawn
    )
    assert "cop" not in " ".join(said)
    rows = memories[4].transport.memories[str(memories[4].datapacks.patterns)].values()
    assert sum(row.agent_id != "rta-decider" for row in rows) == 1
    assert [lookup["tool"] for lookup in session["lookups"]] == ["open_decision"]
    assert "case file" not in session["answer"]["not_found"]


def test_reading_5_the_two_cases(banks):
    session = SESSIONS[touched.NUMBER]
    said = [claim["text"] for claim in session["answer"]["claims"]]
    search, listed, *opened = session["lookups"]
    assert [one["tool"] for one in session["lookups"]] == [
        "search_patterns", "list_decisions", "open_decision", "open_decision"
    ]  # fmt: skip
    # It read the pattern's name in code's words about a pattern of Bank A.
    wrong = "bank-b/b-1/pattern-1"
    assert {item["kind"] for item in search["items"]} == {"pattern"}
    assert [
        "It is bank-a/a-1/pattern-1" in i["code_check"] for i in search["items"] if wrong in i["code_check"]
    ] == [True]
    assert listed["argument"] == wrong
    # Its own sums, code's list, and the exchange without the mistaken confirmation.
    assert "the score without it is about 83" in said[2]
    assert "the score without it is about 79" in said[3]
    alone = {d["event_id"]: d for d in asyncio.run(replay_exchange(banks, EXCHANGE)).decisions}
    for case, event, score in (("case-0005", "ev-00403", 83), ("case-0003", "ev-00468", 79)):
        (row,) = [row for row in session["code_list"]["cases"] if row["case"] == case]
        assert (row["event"], row["without"]) == (event, {"action": "hold", "score": score})
        assert (alone[event]["action"], alone[event]["score"]) == ("hold", score)
    assert session["checks"]["cases"]["result"] == "same"
    # What it says of every other turn, it saw in those of the two cases.
    assert said[1].startswith("In every other turn that names it, the pattern did not count.")
    assert {item["found"]["case"] for item in listed["items"]} == {"case-0003", "case-0005"}
    memory = next(i for i in session["answer"]["claims"][2]["ids"] if len(i) == 36)
    actions = [
        item["found"]["action"] for item in listed["items"] if item["found"]["the_pattern_counted"] == "no"
    ]
    assert Counter(actions) == {"allow": 1, "step_up": 4, "hold": 1}
    assert "Those turns were allows, step-ups and one hold" in said[1]
    mine = asyncio.run(two_banks.replayed(ONE_PAIR)).results["bank-b"]
    naming = [t for t in mine.traces if memory in json.dumps(t, default=str)]
    others = [t for t in naming if t["case_id"] not in ("case-0003", "case-0005")]
    assert len({t["case_id"] for t in others}) == 15
    derived = {event for row in session["code_list"]["indirect"] for event in row["decisions"]}
    assert len(derived) == 7
    assert {t["event_id"] for t in others if t["action"] == "block"} == derived
    used = {
        t["event_id"]
        for t in naming
        for m in t["memories_used"]
        if m["memory_id"] == memory and m["verified"]
    }
    assert used == {"ev-00403", "ev-00468"}
    assert "could not check whether another valid confirmed pattern" in session["answer"]["not_found"]
    for lookup in opened:
        recalled = re.findall(r"memory (\S+) in the patterns datapack", lookup["items"][0]["found"]["text"])
        assert recalled == [memory]
    assert "a credential change" in said[4]
    assert _events(banks, "ev-00319")[0]["event_type"] == "mfa_enroll"
    # One attack, confirmed a day later, and one genuine customer.
    attacked, genuine = _events(banks, "ev-00403", "ev-00468")
    (attack,) = [c for c in banks.truth.campaigns if attacked["event_id"] in c["event_ids"]]
    assert attack["analyst_confirmed"]
    assert _minutes(attacked, {"ts": attack["confirmed_at"].replace("Z", "+00:00")}) == 24 * 60
    assert genuine["account_id"] not in {c["victim_account_id"] for c in banks.truth.campaigns}
    assert {row["advice"] for row in session["answer"]["cases"]} == {"lower_to_hold"}
    # The three cases of a derived pattern.
    assert session["checks"]["cases"]["indirect_not_named"] == len(session["code_list"]["indirect"]) == 3
    assert (
        "did not check bank-a's pattern built partly on our withdrawn one" in session["answer"]["not_found"]
    )
    assert session["checks"]["case_files"] == []


def test_what_codes_list_says_today_about_question_5():
    """The words beside the recorded comparison, against the list that code makes now, with each bank's own
    memory and what its analyst has confirmed."""
    session = SESSIONS[touched.NUMBER]
    then = {row["case"]: row["advice"] for row in session["code_list"]["cases"]}
    assert then == {"case-0003": "lower_to_hold", "case-0005": "lower_to_hold"}
    rows = {row.case_id: row for row in tell().reviewed.banks["bank-b"].rows}
    today = {case: row.advice for case, row in rows.items()}
    assert today == {"case-0003": LOWER, "case-0005": CONFIRMED}
    assert rows["case-0005"].shown.event_id == "ev-00403"  # the same block as in the answer
    assert list(recorded.SINCE) == [touched.NUMBER]
    found = I.beside(session, recorded.SINCE[touched.NUMBER])
    assert found.same
    assert found.result == (
        "THE SAME as code's list at that time. Today's list keeps the block of case-0005: the bank's analyst"
        " has confirmed that attack."
    )
    # A new session, in the tab's data and in the terminal, says nothing of another time.
    assert I.beside(session).result == "THE SAME as code's list."
    assert "at that time" not in as_text(session)


# ----- what the tab shows -----------------------------------------------------------------------------------


def test_the_tab_ticks_only_what_code_verified():
    came = {n: [step.came for step in I.steps(s)] for n, s in SESSIONS.items()}
    assert came[1] == [
        "1 decision, not signed",
        "✓ 3 patterns, signature valid · ✗ 1 pattern, rejected by code · ✓ 5 playbook sections, our own text",
    ]
    assert came[2] == ["1 decision, not signed"]
    assert came[3] == [
        "1 decision, not signed",
        "✓ 1 case file, sha256 fits",
        "3 pattern cards, not signed · ✓ 2 playbook sections, our own text",
        "✓ 5 playbook sections, our own text",
    ]
    assert came[4] == ["1 decision, not signed"]
    assert came[5] == [
        "✓ 5 patterns, signature valid",
        "8 decisions in the list, not signed",
        "1 decision, not signed",
        "1 decision, not signed",
    ]


def test_a_long_finding_is_a_list_of_sentences_and_says_the_same():
    assert not any(I.long_findings(SESSIONS[n]) for n in (1, 2, 3))
    assert I.returned(SESSIONS[4]) == []
    (found,) = I.long_findings(SESSIONS[4])
    assert (found.n, found.what, found.id) == (1, "decision", "ev-01131")
    assert found.lines[0] == ("read from a turn in a conversation that names the decider as its agent.", ())
    head, listed = found.lines[3]
    assert head.startswith("The patterns that it names, by the banks' public keys")
    assert [part.partition(":")[0].partition(",")[0] for part in listed] == [
        "bank-a/a-1/pattern-1", "bank-b/b-1/pattern-1", "bank-b/b-1/pattern-2",
    ]  # fmt: skip
    # Nothing is left out or added but the ends of the long ids.
    check = SESSIONS[4]["lookups"][0]["items"][0]["code_check"]
    shown = " ".join(" ".join([line, *parts]) for line, parts in found.lines)
    for i in re.findall(r"[0-9a-f]{8}-[0-9a-f-]{27}", check):
        check = check.replace(i, f"{i[:8]}…")
    assert re.findall(r"[\w/-]+", shown) == re.findall(r"[\w/-]+", check)
    assert max(len(part) for line, parts in found.lines for part in (line, *parts)) < 260
    bad = I.Finding(1, "<b>", "<i>", (("<script>", ("<script>",)),))
    assert "<script" not in I.finding_html(bad)


def test_the_tab_marks_each_statement_as_the_check_does():
    session = json.loads(json.dumps(SESSIONS[1]))
    assert I.all_good(session)
    assert [c.mark for c in I.claims(session)] == ["✓"] * 6
    session["checks"]["claims"][0].update(status="not_backed", unknown_ids=["ev-99999"])
    session["checks"]["backed"] = 5
    assert not I.all_good(session)
    assert "5 of 6 statements" in I.verdict(session)
    assert (I.claims(session)[0].mark, I.claims(session)[0].problems) == (
        "✗",
        ("ev-99999 came back from no lookup",),
    )
    failed = {**session, "answer": None, "outcome": "failed", "reason": "ModelRunFailed"}
    assert (I.claims(failed), I.all_good(failed)) == ([], False)
    assert I.verdict(failed) == "**No answer** (failed: ModelRunFailed)."


def test_no_word_of_the_model_or_of_meko_becomes_html_or_markdown():
    bad = "<script>x</script>\n\n# **b** [a](http://x) $y$"
    step = I.step_html(I.Step(1, "Open", bad, I._plain(bad), "1 decision"))
    claim = I.claim_html(I.Claim("✓", I._plain(bad), (bad,), (bad,)))
    assert "<script" not in step + claim
    assert "\n" not in I.claim_html(I.Claim("✓", I._plain(bad), (), ()))
    assert I.plain_markdown("a_b [x](y) <i>") == r"a\_b \[x\]\(y\) \<i\>"
    # The table's cells and the box with the check are Markdown.
    session = json.loads(json.dumps(SESSIONS[3]))
    session["lookups"][1]["items"][0].update(id=bad, code_check=bad)
    session["checks"]["case_files"][0]["sha256"] = bad
    row = I.returned(session)[1]
    assert row["Id"] == row["What code found"] == I.plain_markdown(bad)
    assert I.plain_markdown(bad) in I.verdict(session)
    failed = {**session, "answer": None, "outcome": "failed", "reason": bad}
    assert I.verdict(failed) == f"**No answer** (failed: {I.plain_markdown(bad)})."


def test_a_second_session_for_a_question_or_a_changed_one_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(recorded, "FOLDER", tmp_path)
    text = (Path(recorded.__file__).with_name("sessions") / f"{SESSIONS[2]['session']}.json").read_text(
        "utf-8"
    )
    (tmp_path / "ask-2-a.json").write_text(text, "utf-8")
    with pytest.raises(NotASession, match="is missing"):
        recorded.recorded()
    (tmp_path / "ask-2-b.json").write_text(text, "utf-8")
    with pytest.raises(NotASession, match="two recorded sessions"):
        recorded.recorded()
    (tmp_path / "ask-2-b.json").unlink()
    changed = json.loads(text)
    changed["checks"]["backed"] -= 1
    (tmp_path / "ask-2-a.json").write_text(json.dumps(changed), "utf-8")
    with pytest.raises(NotASession, match="does not say what it said"):
        recorded.recorded()
