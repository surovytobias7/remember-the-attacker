"""The demo's what-if: memory on replayed without some analyst confirmations (``rta.ui.whatif``), on
development worlds 105 and 100 (rules agents, FakeMeko). The app tests need the ui extra and are skipped
without it.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import re
import sys
from itertools import combinations
from pathlib import Path
from typing import Any

import pytest

from rta.ui import data as D
from rta.ui import whatif as W
from rta.ui.runs import prepare
from tests.test_ui import _rendered
from tests.test_ui_guide import FORBIDDEN

SEEDS = (105, 100)
CONFIRMATIONS = ("confirmed-1", "confirmed-2", "confirmed-3")
# docs/ui.md's "caught later" statements: steps later -> campaigns.
LATER = {(105, "confirmed-3"): {2: ["W2-01"]}, (100, "confirmed-1"): {2: ["W2-01", "W1-03"], 3: ["W1-01"]}}


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("whatif-runs")
    for seed in SEEDS:
        asyncio.run(prepare(directory, seed))
    return directory


@pytest.fixture(scope="module")
def demos(runs: Path) -> dict[int, D.Demo]:
    return {seed: D.load_demo(runs, seed) for seed in SEEDS}


@pytest.fixture(scope="module")
def one(demos: dict[int, D.Demo]) -> dict[tuple[int, str], W.WhatIf]:
    """Each confirmation withheld in turn, on both worlds."""
    return {(s, c): asyncio.run(W.what_if(demos[s], (c,))) for s in SEEDS for c in CONFIRMATIONS}


# ----- the replay ----------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", SEEDS)
def test_with_nothing_withheld_it_is_the_saved_replay(seed: int, runs: Path) -> None:
    """The decisions and trace lines of the demo's saved replay, field by field, wave 3 included."""
    _, ours = asyncio.run(W.replay_without(seed, ()))
    saved = runs / f"demo-seed-{seed}-memory-patterns-rules"
    for name, rows in (("decisions", ours.decisions), ("trace", ours.traces)):
        lines = (saved / f"{name}.jsonl").read_text("utf-8").splitlines()
        assert json.loads(json.dumps(rows)) == [json.loads(line) for line in lines]
    assert (
        ours.stats["feed_items"]
        == json.loads((saved / "summary.json").read_text("utf-8"))["stats"]["feed_items"]
    )


def test_the_arm_never_gets_the_withheld_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    given: dict[str, Any] = {}

    class Spy(W.Pipeline):
        def __init__(self, accounts: Any, agents: Any, memory: Any, feed: Any, **more: Any) -> None:
            given.update(accounts=accounts, feed=list(feed))
            super().__init__(accounts, agents, memory, feed, **more)

        async def run(self, events: Any) -> Any:
            given["events"] = events
            return await super().run(events)

    monkeypatch.setattr(W, "Pipeline", Spy)
    world, result = asyncio.run(W.replay_without(105, ("confirmed-2",)))
    assert [f.feed_id for f in given["feed"]] == ["confirmed-1", "confirmed-3"]
    assert {f.name for f in dataclasses.fields(given["feed"][0])} == {"feed_id", "confirmed_at", "event_ids"}
    assert given["events"] == world.events
    assert given["accounts"] == world.accounts
    assert [f["feed_id"] for f in result.stats["feed_items"]] == ["confirmed-1", "confirmed-3"]
    assert "confirmed-2" not in json.dumps([result.traces, result.decisions])
    # Nor is it told of a what-if: it runs under the saved replay's run id.
    assert {t["run_id"] for t in result.traces} == {"seed-105-memory-patterns-rules"}


def test_no_label_reaches_the_arm(monkeypatch: pytest.MonkeyPatch) -> None:
    world, result = asyncio.run(W.replay_without(105, ("confirmed-2",)))
    feed = ("wave", "analyst_confirmed", "confirmed_at", "event_ids")  # all that the feed is built from
    scrambled = dataclasses.replace(
        world,
        labels=[{"event_id": row["event_id"]} for row in world.labels],
        campaigns=[{k: c[k] if k in feed else "scrambled" for k in c} for c in world.campaigns],
    )
    monkeypatch.setattr(W, "generate", lambda seed: scrambled)
    _, again = asyncio.run(W.replay_without(105, ("confirmed-2",)))
    assert again.decisions == result.decisions
    assert again.traces == result.traces


@pytest.mark.parametrize("seed", SEEDS)
def test_nothing_changes_before_the_withheld_confirmation(
    seed: int, one: dict[tuple[int, str], W.WhatIf]
) -> None:
    for feed_id in CONFIRMATIONS:
        wi = one[seed, feed_id]
        (item,) = wi.withheld
        assert item.feed_id == feed_id
        old, new = wi.base.runs[D.ON], wi.demo.runs[D.ON]
        assert [d["event_id"] for d in old.decisions] == [d["event_id"] for d in new.decisions]
        for a, b in zip(old.decisions, new.decisions, strict=True):
            if D.parse_ts(a["ts"]).timestamp() <= item.confirmed_at:
                assert a == b
        early = [
            [{**t, "run_id": ""} for t in run.traces if D.parse_ts(t["ts"]).timestamp() <= item.confirmed_at]
            for run in (old, new)
        ]
        assert early[0]
        assert early[0] == early[1]  # but for the label we put on the what-if afterwards


def test_the_saved_replays_stay_as_they_are(runs: Path, demos: dict[int, D.Demo]) -> None:
    def files() -> dict[str, str]:
        return {
            p.relative_to(runs).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(runs.rglob("*"))
            if p.is_file()
        }

    before = files()
    wi = asyncio.run(W.what_if(demos[105], ("confirmed-2",)))
    assert files() == before  # nothing written, nothing replaced
    assert wi.base is demos[105]
    assert wi.demo.runs[D.OFF] is demos[105].runs[D.OFF]
    assert wi.demo.runs[D.ON].run_id == "seed-105-memory-patterns-rules-what-if"
    assert D.load_demo(runs, 105) == demos[105]


def test_only_a_development_world_and_its_own_confirmations() -> None:
    with pytest.raises(D.DemoDataError, match="development worlds 100-119 only"):
        asyncio.run(W.replay_without(1, ()))
    with pytest.raises(D.DemoDataError, match="world 105 has no confirmation confirmed-9"):
        asyncio.run(W.replay_without(105, ("confirmed-9",)))


@pytest.mark.parametrize("seed", SEEDS)
def test_wave_3_stays_held_out(seed: int, one: dict[tuple[int, str], W.WhatIf]) -> None:
    for feed_id in CONFIRMATIONS:
        run = one[seed, feed_id].demo.runs[D.ON]
        world = one[seed, feed_id].demo.world
        assert all(world.visible(d["event_id"]) for d in (*run.decisions, *run.traces))
        assert set(run.outcomes) == {c.campaign_id for c in world.campaigns}
        assert {c.wave for c in world.campaigns} == {1, 2}


def test_a_pattern_keeps_its_number(one: dict[tuple[int, str], W.WhatIf]) -> None:
    wi = one[105, "confirmed-2"]
    # The replay learned two patterns and called them pattern-1 and pattern-2; the second is confirmed-3's.
    assert wi.demo.runs[D.ON].pattern_feed == {"pattern-1": "confirmed-1", "pattern-3": "confirmed-3"}
    traces = json.dumps(wi.demo.runs[D.ON].traces)
    assert set(re.findall(r"\bpattern-\d+", traces)) == {"pattern-1", "pattern-3"}
    # Both renamed at once: without confirmed-1, pattern-1 becomes pattern-2 and pattern-2 becomes pattern-3.
    assert W._renamed(["pattern-1 by behaviour", "pattern-2.md", "seed-105-memory-patterns-rules"], {
        "pattern-1": "pattern-2", "pattern-2": "pattern-3"
    }) == ["pattern-2 by behaviour", "pattern-3.md", "seed-105-memory-patterns-rules"]  # fmt: skip


# ----- what changed --------------------------------------------------------------------------------


def _by_id(wi: W.WhatIf) -> dict[str, W.Change]:
    return {c.campaign.campaign_id: c for c in W.changes(wi)}


@pytest.mark.parametrize(
    ("seed", "feed_id", "lost"),
    [
        (105, "confirmed-1", set()),
        (105, "confirmed-2", {"W2-05"}),
        (105, "confirmed-3", {"W2-06"}),
        (100, "confirmed-1", {"W2-02"}),
        (100, "confirmed-2", set()),
        (100, "confirmed-3", set()),
    ],
)
def test_which_catches_each_confirmation_carried(
    seed: int, feed_id: str, lost: set[str], one: dict[tuple[int, str], W.WhatIf]
) -> None:
    wi = one[seed, feed_id]
    changes = W.changes(wi)
    second = [c for c in changes if c.campaign.wave == 2]
    assert len(second) == 6  # every wave-2 campaign is listed, changed or not
    assert {c.campaign.campaign_id for c in changes if c.lost} == lost
    assert not any(c.gained for c in changes)
    assert all(c.moved for c in changes if c.campaign.wave == 1)
    before, after = (D.comparison(d)[D.ON].wave(2).before for d in (wi.base, wi.demo))
    assert before - after == len(lost)
    assert f"catches **{after} of 6** wave-2 campaigns before the harm, against {before}" in W.summary(wi)
    order = [(c.campaign.wave != 2, not c.lost, not c.moved, c.campaign.campaign_id) for c in changes]
    assert order == sorted(order)
    for c in changes:  # a flag carried by a withheld confirmation is never still carried by it
        assert feed_id not in (c.now or "")


def test_the_showcase_block_disappears_with_its_confirmation(one: dict[tuple[int, str], W.WhatIf]) -> None:
    wi = one[105, "confirmed-2"]
    change = _by_id(wi)["W2-05"]
    assert W.why_changed(change, 72) == (
        "**Lost.** Recalled pattern-2 (confirmed-2) carried it; without that, the score peaks at 71, 1 point "
        "under the cutoff."
    )
    event_id = W.compared_at(wi, change.campaign)
    assert change.campaign.event_ids.index(event_id) == 4  # the first step whose scores differ
    assert W.side(wi.base, change.campaign, event_id) == (
        "Step 5: score **76**, **block**.  \nThe search returned 3 patterns; code accepted pattern-2.  \n"
        "First block at step 5, caught before harm, carried by recalled pattern-2 (confirmed-2)."
    )
    assert W.side(wi.demo, change.campaign, event_id) == (
        "Step 5: score **64**, **step-up**.  \nThe search returned 2 patterns; code accepted none.  \n"
        "Never flagged: the score peaks at 71, 1 point under the cutoff.  \n"
        "Every score is the one memory off gives."
    )
    assert W.banner(wi) == (
        "**What-if, not a result** (synthetic world 105): memory on was replayed without "
        "confirmed-2. Rules agents on FakeMeko; wave 3 not shown."
    )
    assert W.reason(wi, change.campaign) == (
        "At step 5 of 6 the score is 64 without confirmed-2 and 76 with all confirmations (not drawn); "
        "a hold or block needs 72."
    )
    assert W.reason(wi, _by_id(wi)["W2-01"].campaign) == (
        "Without confirmed-2, every score of this attack stays the same."
    )


def test_the_docs_table_is_what_the_replays_give(demos: dict[int, D.Demo]) -> None:
    text = (Path(__file__).parents[1] / "docs" / "ui.md").read_text(encoding="utf-8")
    rows = re.findall(
        r"^\| (\d+) \| (confirmed-\d|all three) \| (\d) of 6 \(was (\d)\) \| (.+) \|$", text, re.M
    )
    assert len(rows) == 7
    for seed, withheld, after, before, words in rows:
        chosen = CONFIRMATIONS if withheld == "all three" else (withheld,)
        wi = asyncio.run(W.what_if(demos[int(seed)], chosen))
        assert f"catches **{after} of 6** wave-2 campaigns before the harm, against {before}" in W.summary(wi)
        assert "They are the same customers." in W.genuine_text(wi)
        if withheld == "all three":
            now = {c.now for c in W.changes(wi) if c.stays}
            off = D.comparison(wi.base)[D.OFF].wave(2).before
            assert words == "What the channels alone catch, as many as with memory off"
            assert now == {"the channels alone"}
            assert int(after) == off
            continue
        change = _by_id(wi)
        lost = [i for i, c in change.items() if c.lost]
        assert re.findall(r"(W2-\d\d)[^.]* is lost", words) == lost
        assert ("flagged only at the harm" in words) == any(change[i].after.outcome == "at" for i in lost)
        later: dict[int, list[str]] = {}
        for i, c in change.items():
            if c.stays and c.after.first_flag.index != c.before.first_flag.index:
                later.setdefault(c.after.first_flag.index - c.before.first_flag.index, []).append(i)
        assert later == LATER.get((int(seed), withheld), {})
        for i in (i for ids in later.values() for i in ids):
            assert i in words
        moved = re.search(r"(\d+) decisions? ha|Every decision has the same", W.summary(wi))
        assert moved is not None
        assert ("no decision has another score" in words) == (moved[1] is None)
        assert ("one decision has another score" in words) == (moved[1] == "1")
        if withheld == "confirmed-1" and seed == "105":
            for i in ("W2-02", "W2-03"):
                assert change[i].was == "an exact identifier of pattern-1 (confirmed-1)"
                assert change[i].now == "an exact identifier of pattern-3 (confirmed-3)"
        if "only the recalled pattern-2 carried it" in words:
            assert [change[i].was for i in lost] == ["recalled pattern-2 (confirmed-2)"]
        if "the case shown there" in words:
            show = D.pick_showcase(demos[int(seed)])
            assert show is not None
            assert [show.campaign.campaign_id] == lost
        if "takes over" in words:
            assert change["W2-06"].now == "an exact identifier of pattern-3 (confirmed-3)"
            assert [i for i, c in change.items() if c.moved] == ["W2-06"]


def test_a_catch_stays_when_something_else_carries_it(one: dict[tuple[int, str], W.WhatIf]) -> None:
    # Another confirmed attack used the same identifier.
    assert W.why_changed(_by_id(one[105, "confirmed-1"])["W2-03"], 72) == (
        "**Stays:** carried by an exact identifier of pattern-3 (confirmed-3) instead of an exact identifier "
        "of pattern-1 (confirmed-1)."
    )
    # The channels alone, but later.
    assert W.why_changed(_by_id(one[100, "confirmed-1"])["W2-01"], 72) == (
        "**Stays, 2 steps later:** carried by the channels alone instead of an exact identifier of pattern-1 "
        "(confirmed-1)."
    )
    # It never needed the withheld one.
    assert W.why_changed(_by_id(one[105, "confirmed-2"])["W2-06"], 72) == (
        "Stays: carried by recalled pattern-3 (confirmed-3)."
    )
    assert W.why_changed(_by_id(one[100, "confirmed-1"])["W2-04"], 72) == (
        "Not caught before the harm either way."
    )
    # And what still flags it, but too late.
    lost = W.why_changed(_by_id(one[100, "confirmed-1"])["W2-02"], 72)
    assert lost.endswith("without that, the first flag comes at step 7, by the channels alone.")
    assert "Every decision has the same score." in W.summary(one[100, "confirmed-2"])
    assert W.compared_at(one[100, "confirmed-2"], _by_id(one[100, "confirmed-2"])["W2-02"].campaign)


def test_the_reverse_reads_as_a_gain(one: dict[tuple[int, str], W.WhatIf]) -> None:
    wi = one[105, "confirmed-2"]
    back = dataclasses.replace(wi, base=wi.demo, demo=wi.base)
    change = _by_id(back)["W2-05"]
    assert change.gained
    assert W.why_changed(change, 72) == "**Gained.** Now carried by recalled pattern-2 (confirmed-2)."


@pytest.mark.parametrize("seed", SEEDS)
def test_the_genuine_customers_are_compared(seed: int, one: dict[tuple[int, str], W.WhatIf]) -> None:
    for feed_id in CONFIRMATIONS:
        wi = one[seed, feed_id]
        count = {105: 4, 100: 5}[seed]
        assert W.genuine_text(wi) == (
            f"**Genuine customers flagged:** {count} of 139, against {count} with all confirmations. "
            "They are the same customers."
        )
    # Against memory off, the one extra false alarm of each world is named, in both directions.
    wi = one[seed, "confirmed-1"]
    off = dataclasses.replace(wi.base, runs={**wi.base.runs, D.ON: wi.base.runs[D.OFF]})
    (alarm,) = D.extra_false_alarms(wi.base)
    freed = W.genuine_text(dataclasses.replace(wi, demo=off))
    assert (
        f"{alarm.account_id} is not flagged any more: a shared signal from another case had carried it."
        in (freed)
    )
    added = W.genuine_text(dataclasses.replace(wi, base=off, demo=wi.base))
    assert f"{alarm.account_id} is flagged now, by a shared signal from another case." in added


@pytest.mark.parametrize("seed", SEEDS)
def test_every_set_of_confirmations_can_be_withheld(seed: int, demos: dict[int, D.Demo]) -> None:
    for size in (2, 3):
        for withheld in combinations(CONFIRMATIONS, size):
            wi = asyncio.run(W.what_if(demos[seed], withheld))
            texts = [W.banner(wi), W.summary(wi), W.genuine_text(wi), *map(str, W.table(wi))]
            assert not any(f in t.lower() for t in texts for f in FORBIDDEN)
            assert len(wi.demo.world.feed) == 3 - size
            assert sum(c.confirmed for c in wi.demo.world.campaigns) == 3 - size
            if size == 3:
                run = wi.demo.runs[D.ON]
                assert not run.pattern_feed
                assert not any(t["guard"]["pattern_matches"] for t in run.traces)
                assert (
                    "without confirmed-1, confirmed-2 and confirmed-3. Rules agents on FakeMeko; wave 3 "
                    "not shown."
                ) in texts[0]


# ----- the app (ui extra only) ---------------------------------------------------------------------


def _app(runs: Path, monkeypatch: pytest.MonkeyPatch, seed: int, tab: str = "One attack, step by step"):
    """The app, opened on ``tab`` by the page's address."""
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr(sys, "argv", ["app.py", "--runs", str(runs), "--seed", str(seed)])
    at = AppTest.from_file(str(Path(D.__file__).with_name("app.py")), default_timeout=120)
    at.query_params["tab"] = tab
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _tab(at, label: str):
    (tab,) = [t for t in at.tabs if t.label == label]
    return tab


def _metrics(at) -> dict[str, tuple[str, str]]:
    return {m.label: (m.value, m.delta) for m in at.metric}


def test_switching_a_confirmation_off_replays_the_world(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch, 105)
    default = _rendered(at)
    switches = [t for t in at.sidebar.toggle if t.label.startswith("confirmed-")]
    assert [t.label.split(" · ")[0] for t in switches] == list(CONFIRMATIONS)
    assert all(t.value for t in switches)
    assert not at.warning
    assert "The chosen example matched confirmed-2." in "".join(c.value for c in at.sidebar.caption)

    switches[1].set_value(False).run()
    assert not at.exception, [e.value for e in at.exception]
    assert "memory on was replayed without confirmed-2" in at.warning[0].value
    metrics = _metrics(at)
    assert metrics["Later attacks (wave 2) caught before the harm"] == (
        "5 of 6",
        "-1 vs all confirmations (6)",
    )
    assert metrics["Genuine customers flagged"] == ("4 of 139", "same as all confirmations (4)")
    assert metrics["Confirmed attacks remembered"] == ("2", "3 with all confirmations")
    assert at.selectbox(key="campaign").value.campaign_id == "W2-05"  # the case stays selected
    text = "".join(m.value for m in at.markdown)
    # Memory off stays beside it, and the block is gone.
    assert text.count("Never flagged</div>") == 2
    assert "Blocked 13 min before the cash-out" not in text
    assert "Never flagged: the score peaks at 71" in text
    assert text.count("Every score is the one memory off gives.") == 1
    table = next(t.value for t in at.table if "What happened, and why" in t.value.columns)
    assert next(iter(table["What happened, and why"])).startswith("**Lost.**")
    learned = next(t.value for t in at.table if "Confirmed by analyst" in t.value.columns)
    assert (learned["Confirmed by analyst"] == "yes").sum() == 2
    assert _tab(at, "Memory on vs off").caption[0].value == (
        "What-if: on this tab, memory on is the replay without confirmed-2."
    )

    at.sidebar.toggle(key="confirmation-105-confirmed-2").set_value(True).run()
    assert not at.exception, [e.value for e in at.exception]
    assert _rendered(at) == default  # the saved replays, as before


def test_another_campaign_stays_selected(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch, 105)
    box = at.selectbox(key="campaign")
    other = next(i for i, title in enumerate(box.options) if title.startswith("W2-06"))
    box.select_index(other).run()
    for value in (False, True):
        at.sidebar.toggle(key="confirmation-105-confirmed-3").set_value(value).run()
        assert not at.exception, [e.value for e in at.exception]
        assert at.selectbox(key="campaign").value.campaign_id == "W2-06"


def test_the_button_under_the_title_does_the_same(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch, 100)
    at.button(key="lesson-start").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert "without confirmed-1" in at.warning[0].value
    text = "".join(m.value for m in _tab(at, "One attack, step by step").markdown)
    assert text.count("Blocked only at the cash-out</div>") == 2
    assert "Blocked 59 min before the cash-out" not in text
    at.selectbox(key="world").set_value(105).run()  # another world starts with all of them
    assert not at.exception, [e.value for e in at.exception]
    assert not at.warning
    assert all(t.value for t in at.sidebar.toggle)


@pytest.mark.parametrize("seed", SEEDS)
def test_every_tab_works_without_each_confirmation(
    seed: int, runs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _app(runs, monkeypatch, seed)
    for withheld in (*((c,) for c in CONFIRMATIONS), CONFIRMATIONS):
        for feed_id in CONFIRMATIONS:
            at.session_state[f"confirmation-{seed}-{feed_id}"] = feed_id not in withheld
        at.run()
        assert not at.exception, [e.value for e in at.exception]
        assert not at.error
        assert len(at.tabs) == 10
        assert "not a result" in at.warning[0].value
        assert all((c in at.warning[0].value) == (c in withheld) for c in CONFIRMATIONS)
        changed = ("Memory on vs off", "Analyst queue", "Activity feed", "What memory learned")
        assert all(_tab(at, t).caption[0].value.startswith("What-if: on this tab") for t in changed)
        assert all(_tab(at, t).caption[0].value == W.STAYS_NOTE for t in ("Why Meko?", "Meko context"))
