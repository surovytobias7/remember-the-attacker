"""The three recorded sessions: they still pass the check, the lookups still bring the same, and our reading
of the answers rests on facts of the replay. No model is called."""

import asyncio
import json
import re
from datetime import datetime
from pathlib import Path

import pytest

from rta.detect import model_pin, second
from rta.investigate import agent, recorded, world
from rta.investigate.lookups import Desk
from rta.investigate.session import NotASession, as_text
from rta.ui import investigator as I

PAGE = Path(__file__).parents[1] / "docs" / "investigator.md"
SESSIONS = recorded.recorded()


@pytest.fixture(scope="module")
def memory():
    return asyncio.run(world.build())


@pytest.fixture(scope="module")
def replay():
    return second.read(second.NORMAL, world.SEED)


def test_each_question_has_one_answered_session():
    files = sorted(p.name for p in recorded.FOLDER.iterdir())
    assert files == [f"{s['session']}.json" for s in SESSIONS.values()]
    assert list(SESSIONS) == [1, 2, 3] == list(recorded.READING)
    assert all(s["outcome"] == "answered" for s in SESSIONS.values())


@pytest.mark.parametrize("number", SESSIONS)
def test_the_prompt_the_schema_and_the_model_are_the_ones_of_the_code(number, memory):
    session = SESSIONS[number]
    pin = model_pin.load()
    assert {k: session["model"][k] for k in agent.hashes(pin)} == agent.hashes(pin)
    assert (session["model"]["model"], session["model"]["cli_version"]) == (agent.MODEL, pin["cli_version"])
    question = memory.questions[number]
    assert session["question"] == {"number": number, "text": question.text, "event_id": question.event_id}
    assert session["memory"] == memory.about


@pytest.mark.parametrize("number", SESSIONS)
def test_the_same_lookups_still_bring_the_same(number, memory):
    session = SESSIONS[number]
    desk = Desk(memory, session["session"])
    for lookup in session["lookups"]:
        asyncio.run(desk.look_up(lookup["tool"], lookup["argument"], lookup["note"]))
    now = json.loads(json.dumps(desk.lookups))
    assert [{**lookup, "seconds": 0} for lookup in now] == [
        {**lookup, "seconds": 0} for lookup in session["lookups"]
    ]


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
