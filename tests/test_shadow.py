"""``rta shadow``: a bank's CSV files through the detector, twice, and the report (docs/shadow.md)."""

from __future__ import annotations

import asyncio
import csv
import re
import socket
from datetime import UTC
from html.parser import HTMLParser
from pathlib import Path

import pytest

from rta.cli import main
from rta.config import Settings
from rta.detect import second
from rta.detect.pipeline import DEFAULT_CUTOFF
from rta.detect.run import replay_world
from rta.detect.score import FLAGS, score_run
from rta.shadow import sample
from rta.shadow.bank import EVENT_COLUMNS, TEMPLATES, Bank, load
from rta.shadow.compare import STOPS, Shadow, run
from rta.shadow.render import Bold, Bullets, Grid, Heading, Para, markdown, page
from rta.shadow.report import TITLE, report
from rta.shadow.tables import MAX_ROWS, FileProblem, read, zone

ROOT = Path(__file__).resolve().parents[1]
FILES = {name: sample.FOLDER / f"{name}.csv" for name in ("confirmed", "customers", "fraud")}
HEADER = ",".join(c.name for c in EVENT_COLUMNS)


@pytest.fixture(scope="module")
def shadow() -> Shadow:
    return run(load(sample.FOLDER / "events.csv", **FILES), cutoff=DEFAULT_CUTOFF)


def events(path: Path, *rows: str, header: str = HEADER) -> Path:
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return path


def signals(bank: Bank) -> list[list[str]]:
    """The signals of each event, in time order."""
    found = run(bank, cutoff=DEFAULT_CUTOFF).alone.pipeline.features.by_event
    return [[s.name for s in found[e["event_id"]]] for e in bank.events]


# ----- the sample ---------------------------------------------------------------------------------


def test_the_sample_files_are_what_the_script_writes() -> None:
    files = {**sample.sample_files(), "report.md": sample.sample_report()}
    assert files == {p.name: p.read_text("utf-8") for p in sample.FOLDER.iterdir()}
    assert sum(len(text) for text in files.values()) < 150_000


@pytest.mark.parametrize("memory", ["off", "patterns"])
def test_the_sample_gives_the_decisions_of_the_normal_replay(shadow: Shadow, memory: str) -> None:
    # The sample stops before the world's third wave. The detector only looks back, so the replay of the whole
    # month decides the same up to there.
    side = shadow.memory if memory == "patterns" else shadow.alone
    _, normal = asyncio.run(replay_world(sample.SEED, memory=memory, settings=Settings()))
    assert side.result.decisions == normal.decisions[: len(shadow.bank.events)]
    # And the report counts as the study's scoring does. That one leaves out the customers who are attacked
    # only in the third wave; for this file they are ordinary customers.
    world = second.read(second.NORMAL, sample.SEED).truth
    score = score_run(world, side.result.decisions)
    assert len(side.caught) == sum(1 for o in score["outcomes"].values() if o == "before")
    later = set(shadow.bank.customers) - {a["account_id"] for a in world.accounts}
    flagged = {c for c, a in side.customers.items() if a in FLAGS} - shadow.bank.victims
    assert len(flagged - later) == score["benign_fp_customers"]
    assert shadow.disturbed(side, STOPS) == len(flagged)


def test_the_page_quotes_the_report_of_the_sample() -> None:
    text = (ROOT / "docs" / "shadow.md").read_text("utf-8")
    made = (sample.FOLDER / "report.md").read_text("utf-8")
    quoted = [line.removeprefix("> ") for line in text.split("The first lines for", 1)[1].splitlines()
              if line.startswith(("> **", "| ", "|  |"))]  # fmt: skip
    assert len(quoted) == 7
    assert [line for line in quoted if line not in made] == []
    assert len(text.split()) <= 500


# ----- memory never looks ahead -------------------------------------------------------------------


def test_a_confirmation_counts_only_from_its_own_time_on(tmp_path: Path, shadow: Shadow) -> None:
    # The first confirmation moves by three days: until then every decision is as if it did not exist.
    rows = FILES["confirmed"].read_text("utf-8").splitlines()
    late = "2026-11-12T15:00:00Z"
    customer, _, began, ended = rows[1].split(",")
    (tmp_path / "late.csv").write_text(
        "\n".join([rows[0], f"{customer},{late},{began},{ended}", *rows[2:]]), encoding="utf-8"
    )
    (tmp_path / "never.csv").write_text("\n".join([rows[0], *rows[2:]]), encoding="utf-8")

    def decisions(name: str) -> list[dict]:
        bank = load(sample.FOLDER / "events.csv", confirmed=tmp_path / name, customers=FILES["customers"])
        return run(bank, cutoff=DEFAULT_CUTOFF).memory.result.decisions

    moved, never, today = decisions("late.csv"), decisions("never.csv"), shadow.memory.result.decisions
    until = sum(1 for d in moved if d["ts"] <= late)
    assert moved[:until] == never[:until]
    assert moved[until:] != never[until:]
    assert moved[:until] != today[:until]


def test_an_event_after_the_confirmation_is_never_part_of_the_attack(tmp_path: Path) -> None:
    path = events(
        tmp_path / "e.csv",
        "2026-11-02T10:00:00.900Z,a,transaction,payee_added,d1,,,,,,,p1,,",
        "2026-11-02T10:00:00.200Z,a,login,success,d1,,,,,,,,,",
        "2026-11-03T10:00:00Z,a,transaction,payee_added,d1,,,,,,,p2,,",
    )
    (tmp_path / "c.csv").write_text(
        "customer,confirmed_at,attack_from,attack_to\n"
        "a,2026-11-02T10:00:00.500Z,2026-11-01T00:00:00Z,2026-11-30T00:00:00Z\n",
        encoding="utf-8",
    )
    bank = load(path, confirmed=tmp_path / "c.csv")
    assert bank.confirmations[0].event_ids == ("ev-00001",)  # the login; the payee came 0.4 s later
    assert [bank.lines[i] for i in ("ev-00001", "ev-00002")] == [3, 2]


@pytest.mark.parametrize("kept", [300, 700, 1100])
def test_what_is_assumed_about_a_customer_never_comes_from_later_events(tmp_path: Path, kept: int) -> None:
    # Without customers.csv the first device and country are taken from the events. Cutting the file off
    # changes no decision before the cut.
    lines = (sample.FOLDER / "events.csv").read_text("utf-8").splitlines()
    (tmp_path / "cut.csv").write_text("\n".join(lines[: kept + 1]), encoding="utf-8")
    whole, cut = (
        run(load(path, confirmed=FILES["confirmed"]), cutoff=DEFAULT_CUTOFF)
        for path in (sample.FOLDER / "events.csv", tmp_path / "cut.csv")
    )
    assert cut.bank.assumed > 0
    for side in ("alone", "memory"):
        short = getattr(cut, side).result.decisions
        assert short == getattr(whole, side).result.decisions[: len(short)]


# ----- a file that does not say everything --------------------------------------------------------


def test_what_the_file_does_not_say_raises_no_signal(tmp_path: Path) -> None:
    path = events(
        tmp_path / "e.csv",
        *(f"2026-11-02T10:{i:02}Z,{c},{rest}" for i, (c, rest) in enumerate([
            ("a", "login,success"), ("a", "device,session_seen"), ("b", "login,success"),
            ("a", "transaction,transfer"), ("a", "support,other"), ("a", "device,password_reset"),
            ("a", "device,new_device"), ("b", "device,new_device"),
            ("a", "transaction,payee_added"), ("b", "transaction,payee_added"),
        ])),
        header="time,customer,channel,event",
    )  # fmt: skip
    bank = load(path)
    # A reset, a new device and a new payee are told by the event itself, and no two of them look alike.
    assert signals(bank) == [
        [], [], [], [], [], ["credential_change"], ["new_device"], ["new_device"], ["new_payee"],
        ["new_payee"],
    ]  # fmt: skip
    assert not bank.skipped
    assert any("column device" in text for text in bank.blind)
    assert any("column payee" in text for text in bank.blind)


def test_a_session_moves_only_between_two_known_devices(tmp_path: Path) -> None:
    path = events(
        tmp_path / "e.csv",
        "2026-11-02T10:00Z,a,login,success,,s1,,,,,,,,",  # no device
        "2026-11-02T10:01Z,a,device,session_seen,d1,s1,,,,,,,,",
        "2026-11-02T10:02Z,a,login,success,d1,s2,,,,,,,,",
        "2026-11-02T10:03Z,a,device,session_seen,d2,s2,,,,,,,,",
        "2026-11-02T10:04Z,a,device,session_seen,d2,,,,,,,,,",  # no session
    )
    assert signals(load(path)) == [[], [], [], ["session_anomaly"], []]


def test_a_failed_login_says_nothing_about_the_customer(tmp_path: Path) -> None:
    path = events(
        tmp_path / "e.csv",
        "2026-11-02T10:00Z,a,login,wrong_password,evil,,XX,,,,,,,",
        "2026-11-02T10:01Z,a,login,success,mine,,SK,,,,,,,",
        "2026-11-02T10:02Z,a,login,success,evil,,XX,,,,,,,",
    )
    assert signals(load(path)) == [[], [], ["foreign_geo", "new_device"]]


def test_callers_are_compared_with_the_registered_number_where_there_is_one(tmp_path: Path) -> None:
    calls = [
        ("a", "+421 900 111 222"), ("a", "00421-900-111-222"), ("a", "+421900999999"), ("a", "withheld"),
        ("a", ""), ("b", "+421900888888"), ("b", "withheld"),
    ]  # fmt: skip
    rows = [
        f"2026-11-02T1{i}:00Z,{c},support,asks_phone_change,,,,,,,,,,{n}" for i, (c, n) in enumerate(calls)
    ]
    path = events(tmp_path / "e.csv", *rows)
    (tmp_path / "k.csv").write_text("customer,phone\na,+421900111222\n", encoding="utf-8")
    bank = load(path, customers=tmp_path / "k.csv")
    known, strange = ["sensitive_support"], ["sensitive_support", "unregistered_caller"]
    assert signals(bank) == [known, known, strange, strange, known, known, known]
    assert any(text.startswith("Calls to support") and " number: 2." in text for text in bank.blind)


def test_a_new_number_replaces_the_registered_one(tmp_path: Path) -> None:
    path = events(
        tmp_path / "e.csv",
        "2026-11-02T10:00Z,a,device,phone_change,,,,,,,,,,+1 22",
        "2026-11-02T11:00Z,a,support,asks_phone_change,,,,,,,,,,+122",
        "2026-11-02T12:00Z,a,device,phone_change,,,,,,,,,,",  # to a number the file does not name
        "2026-11-02T13:00Z,a,support,asks_phone_change,,,,,,,,,,+122",
    )
    (tmp_path / "k.csv").write_text("customer,phone\na,+11\n", encoding="utf-8")
    found = signals(load(path, customers=tmp_path / "k.csv"))
    assert found[1] == found[3] == ["sensitive_support"]


def test_a_confirmation_without_its_beginning_takes_seven_days_and_says_so(tmp_path: Path) -> None:
    path = events(
        tmp_path / "e.csv", *(f"2026-11-{d:02}T10:00Z,a,login,success,d{d},,,,,,,,," for d in (1, 5, 9, 11))
    )
    (tmp_path / "c.csv").write_text(
        "customer,confirmed_at\na,2026-11-10T00:00Z\nb,2026-11-10T00:00Z\n", encoding="utf-8"
    )
    bank = load(path, confirmed=tmp_path / "c.csv")
    assert [bank.lines[i] for i in bank.confirmations[0].event_ids] == [3, 4]
    assert "no event of this customer" in str(bank.skipped[0])
    text = markdown(report(run(bank, cutoff=DEFAULT_CUTOFF), events="e.csv"))
    assert "1 confirmation did not say when the attack began" in text


def test_a_customer_with_a_bad_row_in_the_fraud_list_is_not_called_genuine(tmp_path: Path) -> None:
    path = events(
        tmp_path / "e.csv", *(f"2026-11-02T10:0{i}Z,{c},login,success,,,,,,,,,," for i, c in enumerate("abc"))
    )
    (tmp_path / "f.csv").write_text(
        "customer,attack_from,harm_at\na,2026-11-02T10:00Z,soon\nb,2026-11-02T11:00Z,2026-11-02T12:00Z\n",
        encoding="utf-8",
    )
    shadow = run(load(path, fraud=tmp_path / "f.csv"), cutoff=DEFAULT_CUTOFF)
    assert shadow.genuine == 1
    assert shadow.judged == []  # b's attack has no event before its harm
    text = markdown(report(shadow, events="e.csv"))
    assert "Not counted, for want of an event before the harm: 1 attack of the list." in text
    assert "No attack of your list that could be read has an event here before its harm" in text


def test_without_a_fraud_list_the_report_does_not_say_who_was_genuine() -> None:
    bank = load(sample.FOLDER / "events.csv", confirmed=FILES["confirmed"])
    text = markdown(report(run(bank, cutoff=DEFAULT_CUTOFF), events="events.csv"))
    assert "cannot tell a catch from a false alarm" in text
    assert "enuine customers held" not in text
    assert "It was an attack" not in text
    assert "still missed" not in text


def test_a_confirmed_customer_who_is_not_in_the_fraud_list_is_neither_an_attack_nor_genuine(
    tmp_path: Path,
) -> None:
    rows = FILES["fraud"].read_text("utf-8").splitlines()
    (tmp_path / "f.csv").write_text("\n".join(r for r in rows if not r.startswith("C0052")), encoding="utf-8")
    bank = load(sample.FOLDER / "events.csv", **{**FILES, "fraud": tmp_path / "f.csv"})
    shadow = run(bank, cutoff=DEFAULT_CUTOFF)
    text = markdown(report(shadow, events="events.csv"))
    assert (shadow.genuine, len(shadow.judged)) == (139, 10)
    assert "1 customer with a confirmed attack not in the list of attacks" in text
    assert "but the list of attacks lacks it" in text


CALL = "support,asks_second_factor_reset,,,,,,,,,,"
SAME_NUMBER = (
    f"2026-11-02T10:00Z,a,{CALL}+99",
    f"2026-11-05T10:00Z,b,{CALL}+99",
)


@pytest.mark.parametrize("listed", ["a", "nobody", "late"])
def test_a_genuine_customer_whom_only_memory_stops_is_what_memory_made_worse(
    tmp_path: Path, listed: str
) -> None:
    path = events(tmp_path / "e.csv", *SAME_NUMBER)
    (tmp_path / "k.csv").write_text("customer,phone\na,+11\nb,+22\n", encoding="utf-8")
    (tmp_path / "c.csv").write_text("customer,confirmed_at\na,2026-11-03T10:00Z\n", encoding="utf-8")
    row = {"a": "a,2026-11-02T10:00Z,2026-11-02T12:00Z\n", "late": "a,2026-11-02T11:00Z,2026-11-02T12:00Z\n"}
    (tmp_path / "f.csv").write_text("customer,attack_from,harm_at\n" + row.get(listed, ""), encoding="utf-8")
    bank = load(path, confirmed=tmp_path / "c.csv", customers=tmp_path / "k.csv", fraud=tmp_path / "f.csv")
    shadow = run(bank, cutoff=DEFAULT_CUTOFF)
    assert [c.truth for c in shadow.added] == ["genuine"]
    text = markdown(report(shadow, events="e.csv"))
    # The two sections agree, and a list without an attack that can be judged is still a list.
    assert "No case of an attacked customer was held or blocked only with memory" in text
    assert "1 genuine customer case held or blocked only because of memory" in text
    assert "| Genuine customers held or blocked, of 1 | 0 | 1 |" in text
    assert "do not say which cases were fraud" not in text
    judged = {
        "a": "1 attack would have been", "nobody": "Your list of attacks is empty",
        "late": "No attack of your list that could be read has an event here before its harm",
    }[listed]  # fmt: skip
    assert judged in text
    assert ("No attack of your list can be judged." in text) == (listed != "a")


def test_the_same_attack_twice_counts_once(tmp_path: Path) -> None:
    path = events(tmp_path / "e.csv", *SAME_NUMBER)
    twice = "a,2026-11-02T10:00Z,2026-11-02T12:00Z\n" * 2
    (tmp_path / "f.csv").write_text("customer,attack_from,harm_at\n" + twice, encoding="utf-8")
    (tmp_path / "c.csv").write_text(
        "customer,confirmed_at,attack_from\n" + "a,2026-11-02T12:00Z,\n" * 2, encoding="utf-8"
    )
    bank = load(path, confirmed=tmp_path / "c.csv", fraud=tmp_path / "f.csv")
    assert (len(bank.attacks or ()), len(bank.confirmations)) == (1, 1)
    assert [s.reason for s in bank.skipped] == [
        "this confirmation has a row already", "this attack has a row already",
    ]  # fmt: skip


def test_the_report_speaks_of_the_cases_above_only_where_there_are_some(tmp_path: Path) -> None:
    text = markdown(
        report(run(load(events(tmp_path / "e.csv", GOOD)), cutoff=DEFAULT_CUTOFF), events="e.csv")
    )
    assert "What memory made worse" in text
    assert "cases above" not in text


def test_two_addresses_of_one_attack_and_an_end_before_the_assumed_beginning(tmp_path: Path) -> None:
    path = events(
        tmp_path / "e.csv",
        *(f"2026-11-02T10:0{i}Z,a,login,success,d,,,hosting,{i}.{i}.{i}.{i},,,,," for i in (1, 2)),
    )
    (tmp_path / "c.csv").write_text(
        "customer,confirmed_at,attack_to\na,2026-11-03T10:00Z,\na,2026-11-03T10:00Z,2026-10-01T10:00Z\n",
        encoding="utf-8",
    )
    bank = load(path, confirmed=tmp_path / "c.csv")
    assert bank.skipped[0].reason == "earlier than 7 days before confirmed_at"
    text = markdown(report(run(bank, cutoff=DEFAULT_CUTOFF), events="e.csv"))
    assert "2 server addresses |" in text


def test_two_attacks_confirmed_at_the_same_time_are_both_learned(tmp_path: Path) -> None:
    path = events(tmp_path / "e.csv", f"2026-11-02T10:00Z,a,{CALL}+99", f"2026-11-10T10:00Z,a,{CALL}+98")
    (tmp_path / "c.csv").write_text(
        "customer,confirmed_at,attack_from,attack_to\n"
        "a,2026-11-20T09:00Z,2026-11-02T00:00Z,2026-11-03T00:00Z\n"
        "a,2026-11-20T09:00Z,2026-11-10T00:00Z,2026-11-11T00:00Z\n",
        encoding="utf-8",
    )
    bank = load(path, confirmed=tmp_path / "c.csv")
    assert [c.event_ids for c in bank.confirmations] == [("ev-00001",), ("ev-00002",)]
    assert not bank.skipped


def test_a_fraud_list_that_cannot_be_read_is_not_called_a_list_without_events(tmp_path: Path) -> None:
    path = events(tmp_path / "e.csv", *SAME_NUMBER)
    (tmp_path / "f.csv").write_text(
        "customer,attack_from,harm_at\na,2026-11-02 10:00,2026-11-02 12:00\n", encoding="utf-8"
    )
    text = markdown(report(run(load(path, fraud=tmp_path / "f.csv"), cutoff=DEFAULT_CUTOFF), events="e.csv"))
    assert "No row of your list of attacks could be used (see below)" in text
    assert "has an event here" not in text


def test_the_report_says_whose_cutoff_it_is(tmp_path: Path) -> None:
    bank = load(events(tmp_path / "e.csv", *SAME_NUMBER))
    ours, theirs = (markdown(report(run(bank, cutoff=c), events="e.csv")) for c in (DEFAULT_CUTOFF, 30))
    assert "(72 of 100) was not fitted to your bank" in ours
    assert "(30 of 100) is the one you gave; the default, 72, was set on the simulated bank" in theirs
    assert "only the cutoff is yours" in theirs
    assert "The rules and the cutoff come from" not in theirs


# What the rules read, by the row that can have it. A row with everything but one of them has to be named.
READ = {
    "login,success": {"device", "session", "country", "network", "login_method", "push_prompts"},
    "login,wrong_password": {"device", "country", "network"},
    "device,session_seen": {"device", "session", "country", "network"},
    "device,password_reset": {"device", "country", "network"},
    "device,password_change": {"device", "country", "network"},
    "device,second_factor_removed": {"device", "country", "network"},
    "device,phone_change": {"device", "country", "network", "phone"},
    "transaction,payee_added": {"device", "network", "payee"},
    "transaction,transfer": {"device", "network", "payee", "amount_eur"},
    "support,other": {"phone"},
}


@pytest.mark.parametrize("row", READ)
def test_every_gap_in_what_the_rules_read_is_named(tmp_path: Path, row: str) -> None:
    path = events(tmp_path / "e.csv", f"2026-11-02T10:00Z,a,{row}", header="time,customer,channel,event")
    named = {b.split("column ")[1].split(":")[0] for b in load(path).blind if "column " in b}
    assert named == READ[row]


@pytest.mark.parametrize(
    "nothing", ["", "-", "\u2013", "NULL", "n/a", "N.A.", "<NA>", "#NV", "nil", "Unknown", "( )", "0"]
)
def test_what_an_export_writes_for_no_value_is_no_value(tmp_path: Path, nothing: str) -> None:
    device = "" if nothing in ("( )", "0") else nothing  # these two are nothing in a phone number only
    path = events(
        tmp_path / "e.csv",
        *(f"2026-11-02T10:0{i}Z,{c},login,success,{device},,{device},,,,,,," for i, c in enumerate("ab")),
        *(
            f"2026-11-02T11:0{i}Z,{c},support,asks_phone_change,,,,,,,,,,{nothing}"
            for i, c in enumerate("ab")
        ),
        "2026-11-02T12:00Z,c,support,asks_phone_change,,,,,,,,,,+99",
    )
    (tmp_path / "k.csv").write_text(
        f"customer,country,phone,devices\na,SK,+1,d1\nb,SK,+2,d2\nc,SK,{nothing},d3\n", encoding="utf-8"
    )
    bank = load(path, customers=tmp_path / "k.csv")
    assert signals(bank) == [[], [], *[["sensitive_support"]] * 3]
    assert any(text.startswith("phone is empty in 2 of 3 rows") for text in bank.blind)


@pytest.mark.parametrize("caller", ["withheld", "anonymous", "PHONE-A", "+0900"])
def test_a_caller_without_a_plain_number_is_still_a_strange_caller(tmp_path: Path, caller: str) -> None:
    path = events(tmp_path / "e.csv", f"2026-11-02T10:00Z,a,{CALL}{caller}")
    (tmp_path / "k.csv").write_text("customer,country,phone,devices\na,SK,+1,d1\n", encoding="utf-8")
    bank = load(path, customers=tmp_path / "k.csv")
    assert signals(bank) == [["sensitive_support", "unregistered_caller"]]
    assert not any("column phone" in text or "phone is empty" in text for text in bank.blind)


def test_a_column_with_gaps_is_named(tmp_path: Path) -> None:
    path = events(
        tmp_path / "e.csv",
        "2026-11-02T10:00Z,a,login,success,d,s,SK,hosting,,strong,0,,,",
        "2026-11-02T10:01Z,a,login,success,d,s,SK,,,strong,,,,",
    )
    blind = " ".join(load(path).blind)
    for start in ("network is empty in 1 of 2", "push_prompts is empty in 1 of 2", "ip is empty in 1 of 1"):
        assert start in blind


# ----- an untrusted file --------------------------------------------------------------------------

GOOD = "2026-11-02T10:00Z,a,login,success,,,,,,,,,,"


@pytest.mark.parametrize(
    ("row", "says"),
    [
        ("yesterday,a,login,success,,,,,,,,,,", "line 3, column time: not a time"),
        ("2026-11-02,a,login,success,,,,,,,,,,", "line 3, column time: not a time"),
        ("2026-11-02 10:00,a,login,success,,,,,,,,,,", "line 3, column time: no time zone"),
        ("1026-11-02T10:00Z,a,login,success,,,,,,,,,,", "line 3, column time: the year"),
        ("0001-01-01T00:00+14:00,a,login,success,,,,,,,,,,", "line 3, column time: not a time"),
        (",a,login,success,,,,,,,,,,", "line 3, column time: a value is needed"),
        ("2026-11-02T10:00Z,,login,success,,,,,,,,,,", "line 3, column customer: a value is needed"),
        ("2026-11-02T10:00Z,a,fax,success,,,,,,,,,,", "line 3, column channel: not one of login, device"),
        ("2026-11-02T10:00Z,a,login,transfer,,,,,,,,,,", "line 3, column event: not one of success"),
        ("2026-11-02T10:00Z,a,login,success,,,,tor,,,,,,", "line 3, column network: not one of hosting"),
        ("2026-11-02T10:00Z,a,login,success,,,,,,,many,,,", "line 3, column push_prompts: not a whole"),
        ("2026-11-02T10:00Z,a,transaction,transfer,,,,,,,,p,-5,", "line 3, column amount_eur: not an amount"),
        (
            "2026-11-02T10:00Z,a,transaction,transfer,,,,,,,,p,inf,",
            "line 3, column amount_eur: not an amount",
        ),
        ("2026-11-02T10:00Z,a,login", "line 3: 3 values, but the header has 14"),
        (GOOD + ",more", "line 3: 15 values, but the header has 14"),
        (f"2026-11-02T10:00Z,a,login,success,{'x' * 201},,,,,,,,,", "line 3, column device: longer than 200"),
    ],
)
def test_a_bad_row_is_skipped_with_its_line_and_column(tmp_path: Path, row: str, says: str) -> None:
    bank = load(events(tmp_path / "e.csv", GOOD, row))
    assert len(bank.events) == 1
    assert str(bank.skipped[0]).startswith(f"e.csv, {says}")


@pytest.mark.parametrize(
    ("data", "says"),
    [
        (b"", "the file is empty"),
        (b"\n , \n# only a note\n", "the file is empty"),
        (b"PK\x03\x04\x00\x00", "not a text file in UTF-8"),
        ("time,customer,channel,event\nč".encode("cp1250"), "not a text file in UTF-8"),
        (b"when,who\n1,2\n", "no column named time or customer or channel or event"),
        (b"time,customer,channel,event,event\n", "the header has the column event twice"),
        (b'time,customer,channel,event\n"2026-11-02T10:00Z,a,login,success\n', "line 2: "),
        (b'time,customer,channel,event\n"a\nb",a,login,success\n', "line 2: a value runs over the end"),
        (b"time,customer,channel,event\n", "no row can be used"),
        (
            b"time,customer,channel,event\n1,2,3,4\n",
            "no row can be used; the first: e.csv, line 2, column time",
        ),
    ],
)
def test_a_file_that_cannot_be_used_says_why_and_the_command_stops(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], data: bytes, says: str
) -> None:
    (tmp_path / "e.csv").write_bytes(data)
    with pytest.raises(FileProblem, match=re.escape(says)):
        load(tmp_path / "e.csv")
    assert main(["shadow", str(tmp_path / "e.csv"), "--out", str(tmp_path / "out")]) == 2
    assert says in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_the_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = events(tmp_path / "e.csv", GOOD, GOOD, GOOD)
    monkeypatch.setattr("rta.shadow.tables.MAX_ROWS", 2)
    with pytest.raises(FileProblem, match="more than 2 rows"):
        read(path, EVENT_COLUMNS)
    monkeypatch.setattr("rta.shadow.tables.MAX_ROWS", MAX_ROWS)
    monkeypatch.setattr("rta.shadow.tables.MAX_BYTES", 100)
    with pytest.raises(FileProblem, match="larger than"):
        read(path, EVENT_COLUMNS)
    with pytest.raises(FileProblem, match="no such file"):
        read(tmp_path, EVENT_COLUMNS)


def test_no_message_repeats_a_value_of_the_file(tmp_path: Path) -> None:
    secret = "+421900123456"
    rows = [",".join(secret if j == i else v for j, v in enumerate(GOOD.split(","))) for i in range(14)]
    bank = load(events(tmp_path / "e.csv", *rows))
    assert bank.skipped
    assert not any(secret in str(s) for s in bank.skipped)
    assert secret not in markdown(report(run(bank, cutoff=DEFAULT_CUTOFF), events="e.csv"))


def test_excel_files_of_a_european_office_are_read(tmp_path: Path) -> None:
    (tmp_path / "e.csv").write_bytes(
        "﻿Time;Customer;Channel;Event;Amount_EUR;Payee\r\n"
        '2026-11-02 10:00;"A;1";transaction;payee_added;;p\r\n'
        '2026-11-02 10:05;"A;1";transaction;Transfer;1500,50;p\r\n;;;;;\r\n'.encode()
    )
    bank = load(tmp_path / "e.csv", local=zone("Europe/Bratislava"))
    assert bank.customers == ["A;1"]
    assert [e["ts"] for e in bank.events] == ["2026-11-02T09:00:00Z", "2026-11-02T09:05:00Z"]
    assert signals(bank)[1] == ["large_transfer_new_payee"]
    assert bank.rows == 2


@pytest.mark.parametrize("text", ["Mars/Base", "+25:00", "../etc/passwd", "+1", "1", "/etc/localtime"])
def test_an_unknown_time_zone_is_refused(text: str) -> None:
    with pytest.raises(FileProblem, match="--timezone"):
        zone(text)


def test_zones() -> None:
    assert zone("utc") is UTC
    assert str(zone("-05:30")) == "UTC-05:30"


NASTY = "<script>alert(1)</script>|**x**[a](http://e.example)`$x$`&amp;www.e.example @me \"'‮"


class Tags(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: set[str] = set()
        self.attributes: set[str] = set()
        self.text = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.add(tag)
        self.attributes |= {name for name, _ in attrs}

    def handle_data(self, data: str) -> None:
        self.text += data


def test_no_text_of_a_file_becomes_markup() -> None:
    blocks = [
        Heading(1, NASTY),
        Para([Bold(NASTY), NASTY], note=True),
        Bullets([NASTY]),
        Grid(("a", NASTY), [(NASTY, NASTY)]),
    ]
    seen = Tags()
    seen.feed(page(blocks, NASTY))
    assert seen.tags == {
        "html", "head", "meta", "title", "style", "body", "h1", "p", "strong", "ul", "li", "div", "table",
        "thead", "tbody", "tr", "th", "td",
    }  # fmt: skip
    assert not {a for a in seen.attributes if a.startswith("on") or a in ("href", "src")}
    assert seen.text.count(NASTY.replace("‮", "?")) == 8
    text = markdown(blocks)
    assert "‮" not in text
    # Every character with a meaning has a backslash, but for the marks that the renderer makes itself.
    bare = re.sub(r"\\.", "", markdown([Para(NASTY)]))
    assert not re.search(r"[\\`*_\[\]<>|&@$]|://|www\.", bare)
    row = text.strip().splitlines()[-1]
    assert len(re.findall(r"(?<!\\)\|", row)) == 3  # still two cells


def test_customer_ids_with_markup_are_harmless_in_the_whole_report(tmp_path: Path) -> None:
    lines = (sample.FOLDER / "events.csv").read_text("utf-8").replace("C0075", '"<b>|C0075"').splitlines()
    (tmp_path / "e.csv").write_text("\n".join(lines), encoding="utf-8")
    text = FILES["fraud"].read_text("utf-8").replace("C0075", '"<b>|C0075"')
    (tmp_path / "f.csv").write_text(text, encoding="utf-8")
    bank = load(tmp_path / "e.csv", fraud=tmp_path / "f.csv")
    blocks = report(run(bank, cutoff=DEFAULT_CUTOFF), events="e.csv", show_ids=True)
    assert "\\<b\\>\\|C0075" in markdown(blocks)
    seen = Tags()
    seen.feed(page(blocks, TITLE))
    assert "b" not in seen.tags
    assert "<b>|C0075" in seen.text


# ----- privacy, and the command -------------------------------------------------------------------


def test_the_report_names_no_customer_and_no_identifier(shadow: Shadow) -> None:
    with (sample.FOLDER / "events.csv").open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    ids = {r["customer"] for r in rows}
    private = {r[c] for r in rows for c in ("device", "session", "ip", "payee", "phone")} - {""}
    plain, named = (
        set(re.findall(r"[\w:.]+", page(report(shadow, events="events.csv", show_ids=ids_too), TITLE)))
        for ids_too in (False, True)
    )
    assert not plain & (ids | private)
    assert named & ids
    assert not named & private


@pytest.fixture
def refused(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Refuse every connection and name lookup, and list what was asked for.

    One connection is let through: the event loop's own pair of sockets, which Python on Windows joins
    over the loopback address. The pair is made that way here on every system.
    """
    asked: list[object] = []
    pairing: list[bool] = []
    connect = socket.socket.connect
    pair = getattr(socket, "_fallback_socketpair", socket.socketpair)

    def refuse(*args: object, **_kwargs: object) -> None:
        asked.append(args)
        raise AssertionError("a shadow run opens no connection")

    def guarded(self: socket.socket, address: tuple[str, int]) -> None:
        if not (pairing and address[0] in ("127.0.0.1", "::1")):
            refuse(address)
        connect(self, address)

    def socketpair(*args: int, **kwargs: int) -> tuple[socket.socket, socket.socket]:
        pairing.append(True)
        try:
            return pair(*args, **kwargs)
        finally:
            pairing.pop()

    monkeypatch.setattr(socket.socket, "connect", guarded)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "socketpair", socketpair)
    return asked


def test_only_the_event_loops_own_sockets_are_let_through(refused: list[object]) -> None:
    asyncio.run(asyncio.sleep(0))
    assert refused == []
    for host in ("192.0.2.1", "127.0.0.1"):  # a server on this machine is refused too
        with socket.socket() as sock:
            sock.settimeout(1)
            with pytest.raises(AssertionError, match="opens no connection"):
                sock.connect((host, 443))
    with pytest.raises(AssertionError, match="opens no connection"):
        asyncio.run(asyncio.open_connection("meko.example.test", 443))
    assert len(refused) == 3


def test_the_command_writes_the_report_offline_whatever_the_settings_say(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    refused: list[object],
) -> None:
    def no_secrets(*_args: object) -> None:
        raise AssertionError("a shadow run reads no secrets file")

    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    monkeypatch.setenv("MEKO_API_KEY", "not-a-key")
    monkeypatch.setattr("rta.config.dotenv_values", no_secrets)
    out = tmp_path / "out"
    assert main(["shadow", "--sample", "--out", str(out)]) == 0
    assert refused == []
    assert sorted(p.name for p in out.iterdir()) == ["report.html", "report.md"]
    assert (out / "report.md").read_text("utf-8") == (sample.FOLDER / "report.md").read_text("utf-8")
    assert "no copy of your data is kept" in capsys.readouterr().out


def test_the_files_named_one_by_one_give_the_same_as_the_sample_option(tmp_path: Path) -> None:
    paths = [f"--{name}={path}" for name, path in FILES.items()]
    assert main(["shadow", str(sample.FOLDER / "events.csv"), *paths, "--out", str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "report.md").read_text("utf-8") == sample.sample_report()


def test_days_are_counted_in_the_zone_that_was_asked_for(tmp_path: Path) -> None:
    path = events(tmp_path / "e.csv", "2026-11-02T23:30Z,a,login,success,,,,,,,,,,")
    assert main(["shadow", str(path), "--timezone", "+01:00", "--out", str(tmp_path / "out")]) == 0
    text = (tmp_path / "out" / "report.md").read_text("utf-8")
    assert "3 Nov 2026 to 3 Nov 2026 (1 day)" in text
    assert "Days and times are in UTC+01:00." in text


@pytest.mark.parametrize("day", ["2026-12-20", "2027-10-02"])
def test_a_long_period_is_shown_by_week_or_month(tmp_path: Path, day: str) -> None:
    path = events(tmp_path / "e.csv", GOOD, f"{day}T10:00Z,a,login,success,,,,,,,,,,")
    text = markdown(report(run(load(path), cutoff=DEFAULT_CUTOFF), events="e.csv"))
    rows = text.split("## Alerts over time", 1)[1].count(" 2026 |") + text.count(" 2027 |")
    assert rows == (7 if day.startswith("2026") else 12)


def test_the_templates_are_empty_files_that_the_command_reads(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "mine"
    assert main(["shadow", "--template", str(folder)]) == 0
    for name, (columns, _) in TEMPLATES.items():
        table = read(folder / name, columns)
        assert table.columns == {c.name for c in columns}
        assert (table.rows, table.unknown) == ([], ())
        assert all(f"# {c.name}" in (folder / name).read_text("utf-8") for c in columns)
    with (folder / "events.csv").open("a", encoding="utf-8") as file:
        file.write(GOOD + "\n")
    assert [e["account_id"] for e in load(folder / "events.csv").events] == ["a"]
    assert main(["shadow", "--template", str(folder)]) == 2  # never over a file that is there
    half = tmp_path / "half"
    half.mkdir()
    (half / "fraud.csv").write_text("mine", encoding="utf-8")
    assert main(["shadow", "--template", str(half)]) == 2
    assert [p.name for p in half.iterdir()] == ["fraud.csv"]
    assert main(["shadow", "--template", str(half / "fraud.csv")]) == 2
    assert (folder / "events.csv").read_text("utf-8").endswith(GOOD + "\n")
    capsys.readouterr()


@pytest.mark.parametrize("args", [[], ["--sample", "x.csv"], ["--sample", "--fraud", "x.csv"]])
def test_the_command_needs_one_source(args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["shadow", *args]) == 2
    assert "give the events file" in capsys.readouterr().out
