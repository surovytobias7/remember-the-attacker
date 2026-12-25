"""Question 5: which of our cases did a withdrawn lesson touch, and what now? The answer's cases stand beside
the list that code makes afterwards. A stub stands in the model's place. No model is called."""

from __future__ import annotations

import asyncio
import json
import re

import pytest

from rta.cli import main
from rta.detect import exchange_review
from rta.detect.exchange_review_run import run as review_run
from rta.detect.exchange_world import PACKS, PATTERNS
from rta.investigate import agent, cases, session, touched, two_banks
from rta.investigate.lookups import CASE_TOOLS, LIST_DECISIONS, LISTING, READS, TOOLS, Desk
from rta.ui import investigator as I
from tests.test_investigator import PIN, Cli, answer, ask, log_as_the_decider, look, look_up, turn_of

WRONG = "bank-b/b-1/pattern-1"
FIND = ("search_patterns", "a pattern withdrawn by bank-b")
LIST = (LIST_DECISIONS, WRONG)
BLOCKS = {"case-0005": "ev-00403", "case-0003": "ev-00468"}  # the lesson counted there
DERIVED = "case-0016"  # and there only one that was derived from it


@pytest.fixture(scope="module")
def memory():
    return asyncio.run(touched.build())


@pytest.fixture
def fresh():
    """A memory of the test's own, to write into."""
    return asyncio.run(touched.build())


class CaseCli(Cli):
    """The stub, asked with question 5's own prompt and schema."""

    def call(self, system, prompt, schema):
        assert (system, schema) == (agent.CASES.system, agent.CASES.schema)
        return super().call(agent.SYSTEM, prompt, agent.SCHEMA)


def investigate(memory, *steps):
    async def no_wait(seconds):
        pass

    cli = CaseCli(*steps)
    client = agent.InvestigatorClient(cli, cache_mode="off", strict=True, pin=PIN, sleep=no_wait)
    done = asyncio.run(agent.investigate(memory.questions[5], memory, client))
    return done, cli


def step(*lookup):
    return {**look(*lookup), "cases": []}


def verdict(advised, *claims):
    said = claims or [(f"{case} was touched.", case) for case, _ in advised]
    rows = [{"case": case, "advice": advice} for case, advice in advised]
    return {**answer(*said), "cases": rows}


WAY = (step(*FIND), step(*LIST), *(step("open_decision", event) for event in BLOCKS.values()))
RIGHT = [(case, "lower_to_hold") for case in BLOCKS]


# ----- the question, and what it leaves as it was ----------------------------------------------------


def test_the_question_names_no_event_no_case_and_no_pattern(memory):
    (question,) = memory.questions.values()
    assert question.text == (
        "Which of our cases did this withdrawn lesson touch, and what should we do about each?"
        " We are bank-b, and the lesson is the pattern that we withdrew."
    )
    assert memory.key is None
    assert memory.about == asyncio.run(two_banks.build()).about


def test_the_prompt_adds_one_lookup_and_a_list_of_cases_and_no_hint():
    first, more = agent.ALERT.system, agent.CASES.system
    assert CASE_TOOLS.keys() - TOOLS.keys() == {LIST_DECISIONS}
    assert set(first.splitlines()) - set(more.splitlines()) == {
        f"- search_patterns: {TOOLS['search_patterns']}"  # question 5's also says that withdrawals are there
    }
    added = "\n".join(line for line in more.splitlines() if line not in first.splitlines())
    assert not re.search(r"\d", added.replace("pattern-99", "").replace("bank-x/x-1", ""))
    assert "derived" not in added
    # Every action of the review list can be chosen, in the order of the alphabet.
    offered = agent.CASES.schema["properties"]["cases"]["items"]["properties"]["advice"]["enum"]
    assert offered == sorted(cases.ACTIONS)
    # Except the bank's own confirmation: this question is compared with the rule of the two actions alone.
    words = {words for words, _ in cases.ACTIONS.values()}
    assert words == {*exchange_review.ADVICE} - {exchange_review.CONFIRMED}
    assert agent.hashes(PIN) != agent.hashes(PIN, agent.CASES)


# ----- the lookup ------------------------------------------------------------------------------------


def test_the_list_gives_ids_and_actions_and_nothing_about_why(memory):
    found = look_up(memory, FIND, LIST)[1]
    assert found["status"] == "ok"
    rows = {item["id"]: item["found"] for item in found["items"]}
    assert {event for event, row in rows.items() if row["the_pattern_counted"] == "yes"} == {*BLOCKS.values()}
    assert {row["case"] for row in rows.values()} == {*BLOCKS}
    assert all(row.keys() == {"case", "action", "the_pattern_counted"} for row in rows.values())
    said = json.dumps(found)
    assert not re.search(r"score|hold at|C0\d{3}|release|lower", said)
    assert "A turn is not signed." in found["items"][0]["code_check"]
    # Bank A has a case of the same number, and is not asked about.
    assert "ev-00590" not in rows
    assert turn_of(memory, "ev-00590")


def test_the_list_needs_a_pattern_that_a_lookup_brought(memory):
    (found,) = look_up(memory, LIST)
    assert (found["status"], found["meko_calls"]) == ("refused", 0)
    later = look_up(memory, FIND, (LIST_DECISIONS, "pattern-1"), (LIST_DECISIONS, "' OR 1=1"))
    assert [one["status"] for one in later] == ["ok", "refused", "refused"]


def test_a_pattern_that_only_a_turn_names_is_refused(fresh):
    """The names in a turn are no signature."""
    said = json.loads(turn_of(fresh, "ev-00403")["metadata"])
    rows = [row.replace("number=pattern-1", "number=pattern-77") for row in said["signed_patterns"]]
    log_as_the_decider(fresh, turn_of(fresh, "ev-00403"), event_id="ev-99999", signed_patterns=rows,
                       run_id="b-1")  # fmt: skip
    name = "bank-b/b-1/pattern-77"
    found = look_up(fresh, ("open_decision", "ev-99999"), (LIST_DECISIONS, name))
    assert name in json.dumps(found[0])
    assert found[1]["status"] == "refused"


def test_the_pattern_is_told_by_its_hash_and_not_by_its_name(fresh):
    said = json.loads(turn_of(fresh, "ev-00403")["metadata"])
    rows = [re.sub(r"sha256=[0-9a-f]{64}", f"sha256={'0' * 64}", row) for row in said["signed_patterns"]]
    assert rows != said["signed_patterns"]
    genuine = turn_of(fresh, "ev-00403")
    log_as_the_decider(fresh, genuine, event_id="ev-99999", case_id="case-9999", signed_patterns=rows,
                       run_id="b-1")  # fmt: skip
    assert "case-9999" not in json.dumps(look_up(fresh, FIND, LIST)[1])


def test_two_turns_of_one_decision_are_both_listed_and_said(fresh):
    log_as_the_decider(fresh, turn_of(fresh, "ev-00403"), action="allow")
    rows = [item for item in look_up(fresh, FIND, LIST)[1]["items"] if item["id"] == "ev-00403"]
    assert {row["found"]["action"] for row in rows} == {"block", "allow"}
    assert all("More than one turn claims this event." in row["code_check"] for row in rows)


def test_a_turn_that_does_not_say_who_signed_is_listed_as_not_known(fresh):
    turn = turn_of(fresh, "ev-00468")
    said = json.loads(turn["metadata"])
    of_the_exchange = ("exchange", "signed_patterns", "detector", "withdrawals_read")
    turn["metadata"] = json.dumps({k: v for k, v in said.items() if k not in of_the_exchange})
    rows = {item["id"]: item["found"] for item in look_up(fresh, FIND, LIST)[1]["items"]}
    assert rows["ev-00468"] == {"case": "case-0003", "action": "block", "the_pattern_counted": "not known"}


def test_a_turn_that_cannot_be_listed_is_counted(fresh):
    turn = turn_of(fresh, "ev-00468")
    turn["metadata"] = json.dumps({**json.loads(turn["metadata"]), "signed_patterns": ["broken"]})
    rows = look_up(fresh, FIND, LIST)[1]["items"]
    assert "ev-00468" not in {row["id"] for row in rows}
    assert all(
        "1 of its turns hold no complete decision and are not listed" in row["code_check"] for row in rows
    )


def test_an_empty_list_says_what_it_may_have_missed(fresh):
    for event in BLOCKS.values():
        turn = turn_of(fresh, event)
        turn["metadata"] = json.dumps({**json.loads(turn["metadata"]), "signed_patterns": ["broken"]})
    found = look_up(fresh, FIND, LIST)[1]
    assert (found["status"], found["items"]) == ("nothing", [])
    assert "2 of its turns hold no complete decision and are not listed" in found["message"]
    # Code's own list goes by the bank's case list, so there both cases still ask for a look.
    done, _ = investigate(fresh, *WAY[:2], verdict([], ("Nothing was touched.", WRONG)))
    missed = {r["case"]: (r["code"], r["found"]) for r in done["checks"]["cases"]["cases"]}
    assert missed == dict.fromkeys(BLOCKS, ("look_again", "missed"))


def test_a_turn_without_a_case_in_the_usual_form_is_counted(fresh):
    for event in BLOCKS.values():
        turn = turn_of(fresh, event)
        turn["metadata"] = json.dumps({**json.loads(turn["metadata"]), "case_id": "case-X"})
    found = look_up(fresh, FIND, LIST)[1]
    assert found["status"] == "nothing"
    assert "2 of its turns" in found["message"]


def test_nothing_of_bank_a_s_own_datapack_is_opened(fresh):
    """Neither by the investigator nor by the list that code makes afterwards."""
    since = len(fresh.transport.calls)
    done, _ = investigate(fresh, *WAY, verdict(RIGHT))
    assert done["checks"]["cases"]["result"] == cases.SAME
    opened = {args["datapack_id"] for _, args in fresh.transport.calls[since:]}
    assert opened == {str(PACKS["bank-b"].signals), PATTERNS}
    runs = [
        json.loads(m["metadata"])["run_id"] for m in fresh.transport.messages.values() if m.get("metadata")
    ]
    assert done["memory"]["decision_turns"] == runs.count("b-1") < len(runs)


def test_the_other_questions_have_no_such_lookup():
    before = asyncio.run(two_banks.build())
    found = look_up(before, FIND, LIST)[1]
    assert (found["status"], found["message"]) == ("refused", "there is no such lookup")


# ----- a right, an incomplete and a wrong answer -----------------------------------------------------


def test_a_complete_answer_is_the_same_as_codes_list(memory):
    done, cli = investigate(memory, *WAY, verdict(RIGHT))
    assert done["checks"]["backed"] == 2
    found = done["checks"]["cases"]
    assert (found["result"], found["indirect_not_named"]) == (cases.SAME, 3)
    assert [(r["case"], r["found"], r["opened"], r["decisions"]) for r in found["cases"]] == [
        ("case-0005", "agrees", 1, 1), ("case-0003", "agrees", 1, 1),
    ]  # fmt: skip
    text = session.as_text(done)
    assert "THE SAME as code's list. Code names 2, and the answer names 2 of them." in text
    assert "ev-00403: block at 88, without the lesson hold at 83. It opened 1 of 1 decisions" in text
    assert "no proof either" in text
    # The model never saw code's list, and only reads went to Meko.
    assert len(cli.prompts) == 5
    assert not any("advice" in prompt or "code_list" in prompt for prompt in cli.prompts)
    assert set(done["meko_calls"]) <= READS | LISTING


def test_an_answer_that_leaves_out_a_case_is_incomplete(memory):
    done, _ = investigate(memory, *WAY[:3], verdict(RIGHT[:1]))
    found = done["checks"]["cases"]
    assert found["result"] == cases.INCOMPLETE
    assert found["cases"][1] == {
        "case": "case-0003", "code": "lower_to_hold", "answer": None, "indirect": False, "found": "missed",
        "came_back": True, "decisions": 1, "opened": 0,
    }  # fmt: skip
    text = session.answer_text(done)
    assert "INCOMPLETE: the answer leaves out cases" in text
    assert "- case-0003: ONLY CODE names it: the answer leaves it out" in text
    assert "the answer: not named. Code: lower to a hold" in text


def test_a_wrong_answer_is_said_as_plainly(memory):
    advised = [("case-0005", "release"), ("case-0003", "lower_to_hold"), ("case-0099", "keep")]
    done, _ = investigate(memory, *WAY, verdict(advised))
    found = done["checks"]["cases"]
    assert found["result"] == cases.DIFFERENT
    assert [row["found"] for row in found["cases"]] == ["other_advice", "agrees", "too_many"]
    text = session.answer_text(done)
    assert "NOT THE SAME as code's list" in text
    assert "- case-0005: both name it, but with OTHER ADVICE" in text
    assert "the answer: release. Code: lower to a hold" in text
    assert "- case-0099: ONLY THE ANSWER names it" in text
    assert "NO LOOKUP brought this case" in text


@pytest.mark.parametrize(
    ("advised", "found", "result"),
    [
        ([(DERIVED, "look_again")], "agrees", cases.SAME),
        ([(DERIVED, "keep")], "agrees", cases.SAME),
        ([(DERIVED, "release")], "other_advice", cases.DIFFERENT),
    ],
)
def test_a_case_of_a_derived_pattern_may_be_named(memory, advised, found, result):
    done, _ = investigate(memory, *WAY, verdict(RIGHT + advised))
    row = done["checks"]["cases"]["cases"][-1]
    assert (row["case"], row["found"], row["indirect"]) == (DERIVED, found, True)
    assert done["checks"]["cases"]["result"] == result
    assert done["checks"]["cases"]["indirect_not_named"] == 2
    text = session.as_text(done)
    assert "only a pattern counted that was derived from the lesson" in text
    assert (cases.NOTHING_CHANGES in text) == (found == "agrees")


def test_a_case_with_two_advices_agrees_with_nothing(memory):
    done, _ = investigate(memory, *WAY, verdict([*RIGHT, ("case-0005", "keep")]))
    assert done["checks"]["cases"]["result"] == cases.DIFFERENT
    assert "the answer: more than one advice." in session.as_text(done)


@pytest.mark.parametrize(
    ("case", "second", "agrees"),
    [("case-0005", "lower_to_hold", True), (DERIVED, "look_again", True), (DERIVED, "release", False)],
)
def test_a_case_named_twice_agrees_if_each_advice_does(memory, case, second, agrees):
    named = [*RIGHT, (DERIVED, "keep"), (case, second)]
    done, _ = investigate(memory, *WAY, verdict(named))
    assert (done["checks"]["cases"]["result"] == cases.SAME) == agrees


def test_an_id_that_only_looks_the_same_stands_in_quotes(memory):
    done, _ = investigate(memory, *WAY, verdict([("case-0005 ", "lower_to_hold"), RIGHT[1]], ("x", WRONG)))
    text = session.as_text(done)
    assert "- case-0005: ONLY CODE names it" in text
    assert "- 'case-0005\\x20': ONLY THE ANSWER names it" in text


def test_conversations_that_code_could_not_read_are_said(memory):
    done, _ = investigate(memory, *WAY, verdict(RIGHT))
    assert "COULD NOT READ" not in session.as_text(done)
    done["code_list"]["unread"] = 2
    assert "CODE COULD NOT READ 2 conversations" in session.as_text(done)


def test_a_failed_session_still_has_codes_list_and_says_what_is_missing(memory):
    done, _ = investigate(memory, *[step("open_decision", "ev-00403")] * 9)
    assert (done["outcome"], done["answer"]) == ("no_answer", None)
    assert done["checks"]["cases"]["result"] == cases.INCOMPLETE
    assert "NO ANSWER" in session.as_text(done)
    assert "Code names 2, and the answer names 0 of them." in session.as_text(done)


def test_without_codes_list_nothing_is_said_to_be_complete(fresh, monkeypatch):
    async def none(*_):
        return None

    monkeypatch.setattr(touched, "read_meko", none)
    done, _ = investigate(fresh, *WAY, verdict(RIGHT))
    assert (done["code_list"], done["checks"]["cases"]) == (None, None)
    assert cases.NO_LIST in session.as_text(done)
    assert "- case-0005: the answer: lower to a hold" in session.as_text(done)

    async def broken(*_):
        raise RuntimeError("no")

    monkeypatch.setattr(touched, "read_meko", broken)
    assert investigate(fresh, *WAY, verdict(RIGHT))[0]["code_list"] is None


def test_a_reply_without_the_list_of_cases_is_asked_again(memory):
    done, _ = investigate(memory, *WAY, answer(("x", WRONG)), verdict(RIGHT))
    assert (done["outcome"], done["model"]["retries"]) == ("answered", 1)


# ----- the tab "Ask why" ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("advised", "same", "words"),
    [
        (RIGHT, True, ["same advice", "same advice"]),
        (RIGHT[:1], False, ["same advice", "ONLY CODE names it"]),
        ([("case-0005", "release"), *RIGHT[1:], (DERIVED, "keep"), ("case-0099", "keep")], False,
         ["OTHER ADVICE", "same advice", "neither changes anything", "ONLY THE ANSWER names it"]),
    ],
)  # fmt: skip
def test_the_tab_shows_the_same_comparison(memory, advised, same, words):
    done, _ = investigate(memory, *WAY, verdict(advised))
    shown = I.beside(done)
    assert shown.same == same
    assert shown.result.removesuffix(".") in session.as_text(done)
    assert [word in row["Compared"] for word, row in zip(words, shown.rows, strict=True)] == [True] * len(
        words
    )
    assert shown.rows[0]["Code's list"].startswith("lower to a hold (ev")
    assert shown.notes[-1] == cases.NO_PROOF
    assert I.beside({"checks": {}}) is None
    assert I.plain_markdown("case-0005&nbsp;") == r"case\-0005\&nbsp;"
    unread = {**done, "code_list": {**done["code_list"], "unread": 2}}
    assert "CODE COULD NOT READ 2" in I.beside(unread).notes[0]
    alone = I.beside({**done, "checks": {"cases": None}})
    assert (alone.result, len(alone.rows)) == (cases.NO_LIST, len(advised))


# ----- the session file ------------------------------------------------------------------------------


def test_the_list_in_the_session_is_the_review_list_without_its_customers(memory):
    done, _ = investigate(memory, *WAY, verdict(RIGHT))
    listed, own = done["code_list"], review_run().banks["bank-b"]
    # The rule of the two actions alone: the list has since learned what the bank's analyst confirmed.
    assert {row["case"]: cases.ACTIONS[row["advice"]][0] for row in listed["cases"]} == {
        row.case_id: row.by_actions or row.advice for row in own.rows
    }
    assert exchange_review.CONFIRMED in {row.advice for row in own.rows}
    assert [row["case"] for row in listed["indirect"]] == [row.case_id for row in own.indirect]
    text = json.dumps(done)
    assert not any(row.customer in text for row in (*own.rows, *own.indirect))


def test_the_file_is_checked_again_and_a_changed_one_is_refused(memory, tmp_path, capsys):
    done, _ = investigate(memory, *WAY, verdict(RIGHT))
    path = tmp_path / "ask-5.json"
    session.save(done, path)
    assert session.load_session(path) == json.loads(json.dumps(done))
    assert main(["ask", "--session", str(path)]) == 0
    assert "THE SAME as code's list" in capsys.readouterr().out
    done["code_list"]["cases"].pop()
    session.save(done, path)
    with pytest.raises(session.NotASession, match="does not say what it said"):
        session.load_session(path)


def test_words_of_the_model_make_no_line_of_the_comparison(memory):
    evil = "case-1\n- case-0005: both name it, with the same advice"
    done, _ = investigate(memory, *WAY, verdict([(evil, "keep")], ("x", WRONG)))
    lines = session.as_text(done).splitlines()
    assert "- case-0005: both name it, with the same advice" not in lines


def test_the_dry_run_of_the_command_calls_no_model(capsys, monkeypatch):
    monkeypatch.setattr(agent, "open_client", lambda: pytest.fail("a model"))
    assert main(["ask", "--question", "5", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert touched.ASKED in out
    assert "case-" not in out


def test_an_earlier_question_is_asked_with_the_earlier_prompt():
    before = asyncio.run(two_banks.build())
    done, _ = ask(before, 4, look("open_decision", "ev-01131"), answer(("x", "ev-01131")))
    assert "cases" not in done["checks"] | done["answer"]
    assert "code_list" not in done
    assert Desk(before, "s").left == 8
