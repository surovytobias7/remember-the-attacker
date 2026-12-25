"""``rta exchange --publish`` (rta.detect.exchange_publish): what a live run of the exchange may show in
public. Offline, on a record made here; ``tests/test_exchange_live.py`` takes one from a dry run."""

from __future__ import annotations

import copy
import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

from rta.detect.exchange_publish import PAGE, RESULTS, block_of, public_of, publish
from rta.detect.publish_live import Refused

DOCS = Path(__file__).parents[1] / "docs"
RUN_ID = "exchange-101-20270201T090000Z-1a2b3c"


def memory(n: int) -> str:
    return f"{n:08x}-1111-5222-8333-abcdefabcdef"


PACKS = {"bank-a": memory(900), "bank-b": memory(902), "patterns": memory(901)}
KEYS = {"bank-a": "ab12" * 16, "bank-b": "cd34" * 16}
RECORD: dict[str, Any] = {
    "run_id": RUN_ID, "seed": 101, "variant": "no_reuse", "memory": "exchange", "agents": "rules",
    "backend": "live", "again": None, "pool": "exchange", "allocation": {}, "reconciliation": {},
    "directory": f"/srv/runs/{RUN_ID}", "datapacks": PACKS, "public_keys": KEYS,
    "datapack_names": {pack: f"rta-{RUN_ID}-{pack}" for pack in PACKS},
    "started": "2027-02-01T09:00:00+00:00", "probes": {}, "waits": {}, "run_ids": {}, "until": "ev-01131",
    "used_by": {}, "memories": {}, "degradations": [], "used": {}, "calls": {}, "status": "completed",
    "reason": None, "minutes": 34, "incomplete": [], "processes": 2,
    "events": {"bank-a": 569, "bank-b": 562}, "decided_otherwise": {"bank-a": 0, "bank-b": 1},
    "block": {
        "event_id": "ev-01131", "case_id": "case-0016", "score": 79, "action": "block", "alone": 68,
        "caught": True, "on_fakemeko": 79,
        "brought_by": [{"pattern": "bank-a pattern-1", "signed_by": "bank-a", "memory_id": memory(1)}],
    },
    "patterns": [
        {"pattern": "bank-a pattern-1", "signed_by": "bank-a", "confirmation": "confirmed-1",
         "confirmed_at": "2026-11-10T17:49:34Z", "derived_from": ["bank-b pattern-1"], "withdrawn": False,
         "memory_id": memory(1)},
        {"pattern": "bank-b pattern-1", "signed_by": "bank-b", "confirmation": "confirmed-1",
         "confirmed_at": "2026-11-07T07:12:32Z", "derived_from": [], "withdrawn": True,
         "memory_id": memory(2)},
    ],
    "withdrawal": {"by": "bank-b", "at": "2026-11-10T07:12:32Z", "reason": "genuine_customer",
                   "memory_id": memory(3)},
    "after": {
        "bank-a": {"updates": 23, "counted": 0,
                   "lost": [{"event_id": "ev-00615", "score_before": 83, "score": 74}]},
        "bank-b": {"updates": 24, "counted": 0, "lost": []},
    },
    "planted": memory(4),
    "delays": [
        {"what": "bank-b pattern-1", "memory_id": memory(2), "listed": {"by": 0.8, "not_by": None},
         "found": {"by": 5.9, "not_by": 2.1}},
        {"what": "bank-a pattern-1", "memory_id": memory(1), "listed": {"by": None, "not_by": 30.4},
         "ended": True},
    ],
    "read_back": {"turn": True, "names_the_signers": True, "case_file": "matches"},
}  # fmt: skip


def changed(**new: Any) -> dict[str, Any]:
    return copy.deepcopy(RECORD) | new


def words(record: dict[str, Any]) -> str:
    return block_of(public_of(record))


@pytest.fixture
def docs(tmp_path) -> Path:
    folder = tmp_path / "docs"
    folder.mkdir()
    shutil.copy(DOCS / PAGE, folder / PAGE)
    return folder


def saved(tmp_path: Path, record: dict[str, Any]) -> Path:
    run = tmp_path / "run"
    run.mkdir(exist_ok=True)
    (run / "live.json").write_text(json.dumps(record), "utf-8")
    return run


def test_the_page_gets_the_date_and_the_result_and_nothing_private(docs, tmp_path):
    done = publish(saved(tmp_path, RECORD), docs)
    page, results = done.page.read_text("utf-8"), done.results.read_text("utf-8")
    assert done.results == docs / "results" / RESULTS
    assert "ran on live Meko on 1 February 2027 ([the live result](#the-live-result))" in page
    assert "has not run" not in page
    assert "Never run" not in page
    assert "It counts pattern-1 of Bank A." in page
    assert "| pattern-1 of Bank B | at the first look, 0.8 s | 5.9 s, not yet after 2.1 s |" in page
    assert "| pattern-1 of Bank A (ended early) | not after 30.4 s | not asked |" in page
    assert all(memory(n) in page for n in (1, 2, 3, 4))
    for private in (*PACKS.values(), *KEYS.values(), "/srv", *RECORD["datapack_names"].values()):
        assert private not in page + results
    # The same run again writes the same, and another run is not put in its place.
    assert publish(saved(tmp_path, RECORD), docs).page.read_text("utf-8") == page
    other = changed(run_id=RUN_ID.replace("1a2b3c", "ffffff"))
    with pytest.raises(Refused, match="holds another run already"):
        publish(saved(tmp_path, other), docs)


def test_a_worse_run_is_said_as_plainly():
    lost = "no copy of the withdrawn pattern was planted"
    worse = changed(withdrawal=None, planted=None, incomplete=[lost])
    worse["patterns"][1]["withdrawn"] = False
    worse["block"] |= {"score": 68, "action": "hold", "caught": False, "brought_by": []}
    worse["read_back"] = {"turn": False, "names_the_signers": False, "case_file": "missing"}
    said = words(worse)
    assert "scores 68: `hold`. That **does not reach** the cutoff of 72" in said
    assert "**No recalled pattern counts in it.**" in said
    assert "No pattern was withdrawn, so the run shows nothing of it." in said
    assert "did not come back whole from Meko" in said
    assert f"- {lost}" in said
    late = changed()
    late["after"]["bank-a"]["counted"] = 2
    late["read_back"]["case_file"] = "differs"
    assert "**It counted in 2 of them all the same**" in words(late)
    assert "**its case file has other bytes than the turn names**" in words(late)
    assert "It was not the first start of this run." in words(changed(again="any words, never published"))
    assert "any words" not in words(changed(again="any words, never published"))


@pytest.mark.parametrize(
    ("new", "why"),
    [
        ({"status": "failed"}, "the run failed"), ({"status": "unconfirmed"}, "does not say"),
        ({"backend": "fake-dry-run"}, "did not use live Meko"), ({"pool": "second"}, "no run of"),
        ({"seed": 100}, "about world 101"), ({"account": "x"}, "does not know: account"),
        ({"planted": "somebody@example.org"}, "not of the form"),
        ({"incomplete": ["Meko said: hello"]}, "not of the form"),
        ({"block": {**RECORD["block"], "score": 60}}, "do not agree"),
        ({"withdrawal": None}, "do not agree"), ({"processes": None}, "not of the form"),
    ],
)  # fmt: skip
def test_what_the_command_does_not_know_is_refused_and_nothing_is_written(docs, tmp_path, new, why):
    before = (docs / PAGE).read_text("utf-8")
    with pytest.raises(Refused, match=why):
        publish(saved(tmp_path, changed(**new)), docs)
    assert (docs / PAGE).read_text("utf-8") == before
    assert not (docs / "results").exists()


def test_a_datapack_in_the_place_of_a_memory_is_refused(docs, tmp_path):
    with pytest.raises(Refused, match="names a datapack"):
        publish(saved(tmp_path, changed(planted=PACKS["patterns"])), docs)


def test_every_line_that_a_run_can_write_may_be_published():
    lines = [
        "decider of bank-a stopped calling Meko (ledger: run budget for context_search is used up (60))",
        "watcher stopped calling Meko (meko: None)", "reader stopped calling Meko (meko: None)",
        "searches without an answer: 3 of 101",
        "2 of 101 listings of the withdrawals not read", "1 withdrawals that did not reach Meko",
        "4 decision turns logged without the whole decision", "4 decision turns that name no signer",
        "1 new conversations not opened", "2 case files not stored", "5 memories never seen in a listing",
        "1 memories never found by a search", "the decision of the story was not read back from Meko",
        "the case file of the story's decision: differs",
    ]  # fmt: skip
    assert words(changed(incomplete=lines)).count("\n- ") == len(lines)


def test_the_committed_page_has_one_place_for_each():
    page = (DOCS / PAGE).read_text("utf-8")
    assert len(re.findall("<!-- live-status -->", page)) == len(re.findall("<!-- live-result", page)) == 1
    assert not (DOCS / "results" / RESULTS).exists() or "the live result" in page
