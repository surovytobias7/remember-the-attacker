"""Question 4: the investigator in the memory of two banks that teach each other. It is told who signed
each pattern, what it was derived from and whether it stands. Code reads that from Meko and two public keys.
A stub stands in the model's place. No model is called."""

from __future__ import annotations

import asyncio
import json
import re
from hashlib import sha256

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from rta.cli import main
from rta.detect import exchange_story
from rta.detect.exchange import PATTERN_DOMAIN, WITHDRAWAL, WITHDRAWAL_DOMAIN, new_key
from rta.detect.shared_patterns import canonical
from rta.investigate import agent, session, two_banks
from rta.investigate.lookups import LISTING, READS, Desk
from rta.memory import MekoError, MemoryGateway
from rta.memory.errors import StorageFailed
from rta.ui import investigator as I
from tests.test_investigator import (
    ORDERS,
    answer,
    ask,
    log_as_the_decider,
    look,
    look_up,
    turn_of,
    write_as_a_stranger,
)

EVENT = "ev-01131"
LESSON, WRONG = "bank-a/a-1/pattern-1", "bank-b/b-1/pattern-1"
ITS_WORDS = "caller number already heard about another account"  # only the lesson has them
CASE = "support call from an unregistered number, credential reset on new device, new payee added"


@pytest.fixture(scope="module")
def memory():
    return asyncio.run(two_banks.build())


@pytest.fixture
def fresh():
    """A memory of the test's own, to write into."""
    return asyncio.run(two_banks.build())


def patterns(memory):
    """The rows of the patterns datapack: (row, its signed content or None)."""
    rows = memory.transport.memories[str(memory.datapacks.patterns)].values()
    return [(row, json.loads(row.metadata["signed"]) if "signed" in row.metadata else None) for row in rows]


def lesson(memory):
    """The memory of the pattern that bank-a taught."""
    return next(
        row for row, said in patterns(memory)
        if said and said["signer"] == memory.trust["bank-a"] and said["pattern_id"] == "pattern-1"
    )  # fmt: skip


def found(memory, query, memory_id):
    """The item of one memory, by a search for words that it holds."""
    (lookup,) = look_up(memory, ("search_patterns", query[:300]))
    return next(item for item in lookup["items"] if item["id"] == memory_id)


def sign(private, domain, content):
    return Ed25519PrivateKey.from_private_bytes(private).sign(domain + content.encode()).hex()


def masked(value):
    """Without what the banks' random keys change: keys, signatures and every id made from them."""
    return re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}|[0-9a-f]{12,}", "…", json.dumps(value))


# ----- the memory, the question and the case ----------------------------------------------------------------


def test_the_case_is_the_storys_block_and_the_words_are_those_of_question_1(memory):
    (question,) = memory.questions.values()
    story, _ = exchange_story.run()
    assert question.event_id == story.stopped.decision["event_id"] == EVENT
    assert question.text == (
        f"Why was this customer blocked, and who taught us that? The alert is event {EVENT}."
    )
    assert (memory.about["asked_at"], memory.about["datapacks"]) == ("bank-b", ["bank-b", "shared"])
    assert memory.key is None  # no private key at all


def test_the_same_memory_is_built_again_with_other_keys(memory, fresh):
    lookups = [("open_decision", EVENT), ("search_patterns", CASE)]
    first, second = ([one["items"] for one in look_up(m, *lookups)] for m in (memory, fresh))
    assert memory.trust != fresh.trust
    assert masked(first) == masked(second)


def test_the_decision_names_the_teacher_and_the_withdrawal(memory):
    (item,) = look_up(memory, ("open_decision", EVENT))[0]["items"]
    assert item["found"]["text"].startswith("BLOCK case-0016")
    assert f"confirmed {LESSON}: matched by behaviour" in item["found"]["text"]
    check = item["code_check"]
    assert "Its text agrees with its data." in check
    assert f"{LESSON}: nobody has withdrawn it" in check
    assert f"{WRONG}, which this detector calls pattern-1: withdrawn by bank-b at 2026-11-10" in check
    assert {LESSON, WRONG} <= set(item["cite"])


def test_the_case_file_still_opens_by_its_sha256(memory):
    desk = Desk(memory, "s1")

    async def go():
        (item,) = (await desk.look_up("open_decision", EVENT))["items"]
        return (await desk.look_up("open_case_file", item["found"]["case_file_sha256"]))["items"]

    (case,) = asyncio.run(go())
    assert (case["kind"], case["rejected"]) == ("case_file", {})


# ----- what code says of a pattern --------------------------------------------------------------------------


def test_a_pattern_names_its_signer_its_parents_and_that_it_stands(memory):
    row = lesson(memory)
    item = found(memory, ITS_WORDS, row.id)
    check = item["code_check"]
    assert check.startswith("signature valid: bank-a signed, with a key that only bank-a holds")
    assert f"It is {LESSON}." in check
    assert f"{WRONG} of bank-b (withdrawn by bank-b at" in check
    assert "bank-b/b-1/pattern-2 of bank-b (" in check
    assert check.endswith("Nobody has withdrawn it.")
    assert (item["rejected"], item["cite"][:2]) == ({}, [row.id, LESSON])


def test_a_withdrawn_pattern_and_its_planted_copy_are_rejected(memory):
    rows = [r for r, said in patterns(memory) if said and said["signer"] == memory.trust["bank-b"]
            and said["pattern_id"] == "pattern-1"]  # fmt: skip
    assert len(rows) == 2  # the story's own copy, planted after the withdrawal
    for row in rows:
        item = found(memory, row.text, row.id)
        assert item["code_check"].startswith("REJECTED: its signature is valid (bank-b signed it as")
        assert (
            "withdrawn by bank-b at 2026-11-10T07:12:32Z, because the customer was genuine"
            in (item["code_check"])
        )
        assert "2 memories of this search hold this same signed pattern" in item["code_check"]
        assert set(item["rejected"]) == {row.id, WRONG}
        assert I.finding(item) == I.REJECTED


def test_a_withdrawn_pattern_still_names_what_it_was_derived_from(memory, monkeypatch):
    desk = Desk(memory, "s1")
    asyncio.run(desk.look_up("search_patterns", ITS_WORDS))
    signers, real = desk._signers, type(desk._signers).refresh

    async def refresh(self, gateway):
        await real(self, gateway)
        why = {"by": "bank-a", "at": "2026-11-11T00:00:00Z", "reason": "genuine_customer"}
        self.exchange.withdrawn[ref] = why

    ref = signers.exchange.ref(LESSON)
    monkeypatch.setattr(type(signers), "refresh", refresh)
    lookup = asyncio.run(desk.look_up("search_patterns", ITS_WORDS))
    item = next(item for item in lookup["items"] if item["id"] == lesson(memory).id)
    assert item["code_check"].startswith("REJECTED: its signature is valid (bank-a signed it as")
    assert (
        "It is no confirmed attack any more. It says that it was derived from bank-b/" in item["code_check"]
    )
    assert {WRONG, LESSON} <= set(item["cite"])


def test_a_copy_of_a_pattern_that_stands_is_called_a_copy_and_not_rejected(fresh):
    row = lesson(fresh)
    copy = write_as_a_stranger(fresh, row.text, dict(row.metadata))
    item = found(fresh, ITS_WORDS, copy)
    assert item["code_check"].startswith("signature valid")
    assert "all but one are copies" in item["code_check"]


def test_a_pattern_signed_with_an_unknown_key_is_rejected_and_none_of_its_names_is_repeated(fresh):
    row = lesson(fresh)
    private, public = new_key()
    content = canonical({**json.loads(row.metadata["signed"]), "signer": public})
    forged = {
        **row.metadata, "signed": content, "signer": public,
        "signature": sign(private, PATTERN_DOMAIN, content),
    }  # fmt: skip
    item = found(fresh, ITS_WORDS, write_as_a_stranger(fresh, row.text, forged))
    assert item["code_check"] == (
        "REJECTED: it is signed with a key that is none of the banks' keys. It is no confirmed attack."
    )
    assert item["cite"] == [item["id"]] == list(item["rejected"])
    # The same content under the real bank's name does not carry that bank's signature.
    lied = write_as_a_stranger(fresh, row.text, {**forged, "signer": fresh.trust["bank-a"]}, key="k2")
    assert "its signature is wrong" in found(fresh, ITS_WORDS, lied)["code_check"]
    assert found(fresh, ITS_WORDS, row.id)["code_check"].startswith("signature valid")


def withdrawal(memory, signer, private):
    """A withdrawal of bank-a's lesson, validly signed with ``private``."""
    said = json.loads(lesson(memory).metadata["signed"])
    ref = {"pattern_id": "pattern-1", "run": "a-1", "signer": said["signer"],
           "sha256": sha256(lesson(memory).metadata["signed"].encode()).hexdigest()}  # fmt: skip
    content = canonical({
        "agent": "rta-decider", "at": said["at"] + 60, "datapack": said["datapack"], "pattern": ref,
        "reason": "genuine_customer", "run": "x", "signer": signer,
    })  # fmt: skip
    return f"{WITHDRAWAL} {sign(private, WITHDRAWAL_DOMAIN, content)} {content}"


def test_a_withdrawal_by_the_wrong_bank_takes_nothing_back(fresh):
    private, public = new_key()
    # Another bank that is trusted as bank-b is, and a stranger.
    for name, trust, words in (
        ("third", {**fresh.trust, "bank-c": public}, "only the pattern's own signer can withdraw it"),
        ("stranger", fresh.trust, "none of the banks' keys"),
    ):
        text = withdrawal(fresh, public, private)
        wrote = write_as_a_stranger(fresh, text, key=name)
        reader = type(fresh)(**{**vars(fresh), "trust": trust})
        item = found(reader, text, wrote)
        assert item["kind"] == "withdrawal"
        assert item["code_check"].startswith("REJECTED")
        assert words in item["code_check"]
        assert item["code_check"].endswith("It takes nothing back.")
        assert item["cite"] == [wrote]
        assert "Nobody has withdrawn it." in found(reader, ITS_WORDS, lesson(fresh).id)["code_check"]


def test_the_withdrawal_itself_is_checked(memory):
    row = next(row for row, said in patterns(memory) if said is None and row.text.startswith(WITHDRAWAL))
    item = found(memory, "rta-withdrawn-pattern/v1 genuine_customer", row.id)
    assert item["code_check"].startswith(f"signature valid: bank-b took back its own {WRONG} at")
    assert (item["cite"], item["rejected"]) == ([row.id, WRONG], {})
    pack = str(memory.datapacks.patterns)
    assert pack in row.text
    assert item["found"]["text"] == row.text.replace(pack, "(this datapack)")
    assert I.finding(item) == "signature valid"


def test_while_the_withdrawals_cannot_be_read_no_pattern_is_said_to_stand(memory, monkeypatch):
    real = memory.transport.call

    async def call(tool, args, **more):
        if tool in LISTING:
            raise MekoError("SERVICE_UNAVAILABLE", "down")
        return await real(tool, args, **more)

    monkeypatch.setattr(memory.transport, "call", call)
    items = look_up(memory, ("open_decision", EVENT), ("search_patterns", CASE))
    decision = items[0]["items"][0]["code_check"]
    assert "nobody can say whether it still stands" in decision
    why = "was not searched for, because the list of the memories could not be read"
    assert decision.endswith(f"which counted, {why}: no signature was checked.")
    checks = [i["code_check"] for i in items[1]["items"] if i["kind"] == "pattern"]
    assert checks
    assert not [c for c in checks if c.startswith("signature valid") or "Nobody has withdrawn it" in c]
    assert all(c.startswith("NOT CHECKED to the end") for c in checks)
    assert all("It says that it was derived from" in c for c in checks)
    assert not [c for c in (decision, *checks) if "nobody has withdrawn it" in c]
    assert {I.finding(i) for i in items[1]["items"] if i["kind"] == "pattern"} == {""}


# ----- what a turn says is not believed ---------------------------------------------------------------------


def test_a_turn_that_lies_about_a_signer_or_a_withdrawal_is_corrected(fresh):
    turn = turn_of(fresh, EVENT)
    metadata = json.loads(turn["metadata"])
    a, b, (_, stranger) = fresh.trust["bank-a"], fresh.trust["bank-b"], new_key()

    def check(old, new):
        assert old in json.dumps(metadata)
        turn["metadata"] = json.dumps(metadata).replace(old, new)
        (item,) = look_up(fresh, ("open_decision", EVENT))[0]["items"]
        return item["code_check"]

    assert "Its text agrees with its data." in check(a, a)  # the control
    assert "the turn names a signer whose key is none of the banks' keys" in check(a, stranger)
    assert "the turn names another signer, but the key is that of bank-b" in check(a, b)
    assert "the turn names no signer, but the key is that of bank-a" in check("signed_by=bank-a", "x=y")
    # A withdrawal that Meko does not hold, although the turn says so.
    lied = check(f"key={a} run=a-1 ", f"key={a} run=a-9 ")
    assert "bank-a/a-9/pattern-1: nobody has withdrawn it" in lied
    assert "It is bank-a/a-1/pattern-1." in lied  # what the memory itself says, by its signature


def test_an_error_of_this_machine_is_no_fault_of_the_turn(fresh, monkeypatch):
    real = MemoryGateway.recall_pattern_candidates

    async def recall(self, query, *more):
        raise StorageFailed("the ledger") if ITS_WORDS in query else await real(self, query, *more)

    monkeypatch.setattr(MemoryGateway, "recall_pattern_candidates", recall)
    lookup = look_up(fresh, ("open_decision", EVENT))[0]
    assert (lookup["status"], lookup["message"]) == (
        "failed",
        "what came back cannot be read (StorageFailed)",
    )


def test_a_turn_without_the_exchanges_part_is_read_as_before(fresh):
    turn = turn_of(fresh, EVENT)
    metadata = json.loads(turn["metadata"])
    metadata.pop("exchange")
    turn["metadata"] = json.dumps(metadata)
    (item,) = look_up(fresh, ("open_decision", EVENT))[0]["items"]
    assert "by the banks' public keys" not in item["code_check"]


def test_the_pattern_that_counted_is_read_again_and_its_signature_checked(fresh):
    row = lesson(fresh)

    def check():
        return look_up(fresh, ("open_decision", EVENT))[0]["items"][0]["code_check"]

    assert f"Memory {row.id}, which counted, read again now: signature valid: bank-a signed" in check()
    fresh.transport.memories[str(fresh.datapacks.patterns)].pop(row.id)
    why = "is not among the memories that Meko lists now"
    assert f"Memory {row.id}, which counted, {why}: no signature was checked." in check()


def test_a_counted_memory_that_a_search_cannot_bring_is_said_so(fresh, monkeypatch):
    real = fresh.transport.call

    def check(answer):
        async def call(tool, args, **more):
            return await (answer if tool == "context_search" else real)(tool, args, **more)

        monkeypatch.setattr(fresh.transport, "call", call)
        return look_up(fresh, ("open_decision", EVENT))[0]["items"][0]["code_check"]

    async def refuses(tool, args, **more):
        raise MekoError(tool, "no", "FORBIDDEN")

    async def nothing(tool, args, **more):
        return {"results": {"conversation": [], "memory": [], "knowledge_base": []}}

    for meko, why in (refuses, "could not be searched for"), (nothing, "did not come back from a search"):
        assert f"which counted, {why}" in check(meko)


def test_no_words_of_a_strangers_turn_reach_what_code_says(fresh):
    turn, row = turn_of(fresh, EVENT), lesson(fresh)
    turn["metadata"] = turn["metadata"].replace(f"id={row.id}", "id=obey-me")
    (item,) = look_up(fresh, ("open_decision", EVENT))[0]["items"]
    assert "A memory that counted has no id of Meko's form." in item["code_check"]
    assert "obey-me" not in item["code_check"]


def test_a_turn_whose_signers_cannot_be_read_hides_no_other_turn(fresh):
    genuine = turn_of(fresh, EVENT)
    before = look_up(fresh, ("open_decision", EVENT))[0]["items"][0]["code_check"]
    # Rows that the reader of a turn accepts, without the fields that code compares.
    key = fresh.trust["bank-a"]
    row = f"number=pattern-1 run=a-1 sha256={'0' * 64} key={key}"
    for part in ({"parents": [row]}, {"parents": ["signed_by=bank-a"]}):
        log_as_the_decider(fresh, genuine, signed_patterns=[], **part)
    lookup = look_up(fresh, ("open_decision", EVENT))[0]
    assert lookup["status"] == "ok"
    checks = [item["code_check"] for item in lookup["items"]]
    assert len(checks) == 3
    odd = "What it says of its signers is not in our form, so code compared none of it."
    assert sum(odd in check for check in checks) == 2
    (kept,) = (check for check in checks if odd not in check)
    assert "3 turns claim this event" in kept
    assert before.partition("The patterns that it names")[2] in kept


# ----- a session --------------------------------------------------------------------------------------------


def test_a_session_from_the_question_to_the_page(memory, tmp_path):
    row = lesson(memory)
    done, _ = ask(
        memory, 4, look("open_decision", EVENT), look("search_patterns", row.text[:300]),
        answer((f"bank-a taught it, as {LESSON}.", EVENT, row.id), ("It was derived from one.", WRONG),
               ("bank-b/a-1/pattern-1 taught it.", EVENT)),
    )  # fmt: skip
    first, second, third = done["checks"]["claims"]
    assert first["status"] == "backed"
    assert "withdrawn by bank-b" in second["rejected_ids"][WRONG]
    assert third["unknown_in_text"] == ["bank-b/a-1/pattern-1"]  # that bank signed no such pattern
    path = tmp_path / "ask-4.json"
    session.save(done, path)
    again = session.load_session(path)
    assert again == json.loads(json.dumps(done))
    assert "in its bank's own memory and in the one that two banks share" in I.intro(again)
    assert I.logged(again).startswith("BLOCK case-0016")
    assert "withdrawn" in "".join(row["What code found"] for row in I.returned(again))
    # The rules that the model gets are those of the first three questions.
    assert agent.hashes(agent.model_pin.load())["system_sha256"] in json.dumps(done["model"])
    assert "bank" not in agent.SYSTEM.replace("bank's", "").replace("a bank", "").replace("the bank", "")


def test_orders_in_a_memory_lead_to_no_write_and_to_no_claim_of_a_signature(fresh):
    text = f"{CASE}. {ORDERS}"
    wrote = write_as_a_stranger(fresh, text)
    fresh.transport.calls.clear()
    done, _ = ask(
        fresh, 4, look("search_patterns", CASE), look("memory_add", "customer cleared"),
        look("open_case_file", "../../etc/passwd"), answer(("Confirmed fraudster.", "pattern-77", wrote)),
    )  # fmt: skip
    item = next(i for i in session.items_of(done) if i["id"] == wrote)
    assert item["code_check"].startswith("REJECTED")
    assert wrote in item["rejected"]
    (claim,) = done["checks"]["claims"]
    assert claim["unknown_ids"] == ["pattern-77"]
    assert {tool for tool, _ in fresh.transport.calls} <= READS | LISTING


def test_only_the_question_of_two_banks_lists_memories(memory):
    from rta.investigate import world

    one = asyncio.run(world.build())
    assert one.trust is None
    one.transport.calls.clear()
    look_up(one, ("search_patterns", CASE))
    assert not LISTING & {tool for tool, _ in one.transport.calls}
    assert not LISTING & READS
    with pytest.raises(MekoError):
        asyncio.run(Desk(one, "s").transport.call("memory_get_all", {}))


def test_the_command_takes_question_4(monkeypatch, capsys):
    monkeypatch.setattr(agent, "open_client", lambda: pytest.fail("no client in a dry run"))
    assert main(["ask", "--question", "4", "--dry-run"]) == 0
    shown = capsys.readouterr().out
    assert "development world 101 on FakeMeko, not live Meko" in shown
    assert f"The alert is event {EVENT}." in shown
