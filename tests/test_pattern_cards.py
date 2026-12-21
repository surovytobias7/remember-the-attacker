"""Pattern cards (``rta.detect.pattern_cards``): each confirmed pattern written down in FakeMeko's
knowledge base, as explanation only. They must change no decision of any arm, hold no identifier,
and be cited only when they were stored (no network, rules agents only)."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

import rta.detect.run as run_module
from rta.detect.agents import PatternMatch
from rta.detect.behaviour import Step
from rta.detect.features import PHRASES
from rta.detect.feed import FeedItem, feed_from_campaigns
from rta.detect.memory import Pattern
from rta.detect.pattern_cards import (
    CHECKS,
    CURATOR,
    STORED,
    PatternCards,
    card_title,
    check_cards,
    render_card,
)
from rta.detect.poisoning import SCRIPT
from rta.detect.run import AGENT_NAMES, replay_world
from rta.memory import FakeMeko, MekoError, QuotaLedger
from rta.playbooks import PlaybookLibrary, load_playbooks, parse_passage
from rta.world import TUNING_SEEDS
from tests.test_playbooks import HELD_OUT_WORDS, Metered, gateway

ARMS = [("patterns", "none"), ("patterns", "governed"), ("patterns", "naive")]


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def dump(rows: Any) -> bytes:
    return json.dumps(rows, sort_keys=True).encode()


def without(rows: list[dict[str, Any]], *names: str) -> list[dict[str, Any]]:
    return [{k: v for k, v in row.items() if k not in names} for row in rows]


def recording(patch: pytest.MonkeyPatch, make: Any = FakeMeko, **extra: Any) -> list[FakeMeko]:
    """Keep every FakeMeko the runs make (built by ``make``), so a test can read what each received."""
    fakes: list[FakeMeko] = []

    def made(**kwargs: Any) -> FakeMeko:
        fakes.append(make(**{**extra, **kwargs}))
        return fakes[-1]

    patch.setattr(run_module, "FakeMeko", made)
    return fakes


def step(channel: str, t: int, *signals: str) -> Step:
    return Step(channel, frozenset(signals), t, f"ev-{t}")


STEPS = (
    step("support", 0, "sensitive_support", "unregistered_caller"),
    step("device", 40, "credential_change"),
    step("transaction", 3600, "new_payee"),
    step("transaction", 11_400, "large_transfer_new_payee"),
)
PATTERN = Pattern(
    "pattern-1",
    frozenset({"device_reuse"}.union(*(s.signals for s in STEPS))),
    frozenset({("device", "fp-secret"), ("payee", "PY-secret")}),
    tuple(s.event_id for s in STEPS),
    STEPS,
)
ITEM = FeedItem("confirmed-1", 1_793_977_914, PATTERN.event_ids)


# ----- no decision changes ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", TUNING_SEEDS)
@pytest.mark.parametrize(("memory", "poisoning"), ARMS)
def test_cards_change_no_decision_of_any_arm(
    seed: int, memory: str, poisoning: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes = recording(monkeypatch)
    _, plain = run(replay_world(seed, memory=memory, poisoning=poisoning))
    _, carded = run(replay_world(seed, memory=memory, poisoning=poisoning, pattern_cards=True))
    assert dump(carded.decisions) == dump(plain.decisions)
    assert dump(carded.injected_decisions) == dump(plain.injected_decisions)
    # The traces differ only by the new field: a card's passage is never listed as a candidate.
    assert all("pattern_cards" not in t for t in plain.traces)
    assert all("pattern_cards" in t for t in carded.traces)
    assert dump(without(carded.traces, "pattern_cards")) == dump(plain.traces)
    assert "pattern_cards" not in plain.stats
    stats = {k: v for k, v in carded.stats.items() if k != "pattern_cards"}
    assert dump(stats) == dump(plain.stats)
    # The only Meko calls added: one upload and one status poll per card, in the curator's own
    # conversation. Every other call is the same, in the same order; a turn differs by its metadata.
    cards = len(carded.stats["pattern_cards"]["cards"])
    assert cards == len(carded.stats["feed_items"]) > 0
    curator = [c for c in fakes[1].calls if c[1].get("agent_id") == f"rta-{CURATOR}"]
    assert Counter(tool for tool, _ in curator) == {
        "conversation_create": 1,
        "knowledgebase_upload_document": cards,
        "knowledgebase_document_status": cards,
    }

    def others(fake: FakeMeko) -> list[Any]:
        return [
            (tool, {k: v for k, v in args.items() if (tool, k) != ("conversation_add_message", "metadata")})
            for tool, args in fake.calls
            if args.get("agent_id") != f"rta-{CURATOR}"
        ]

    assert dump(others(fakes[1])) == dump(others(fakes[0]))


def test_with_the_demos_other_extras_only_the_playbook_source_may_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The demo's flags, with and without cards, on its default world. A card can take a playbook
    passage's place in the search results; the section is then ranked on this machine, and since
    FakeMeko ranks with the same cosine, only the recorded source differs."""
    recording(monkeypatch)
    extras = {"memory": "patterns", "playbooks": True, "meko_trace": True}
    _, plain = run(replay_world(100, **extras))
    _, carded = run(replay_world(100, **extras, pattern_cards=True))
    assert dump(carded.decisions) == dump(plain.decisions)
    assert dump(carded.case_files) == dump(plain.case_files)
    assert dump(without(carded.traces, "pattern_cards", "playbook")) == dump(
        without(plain.traces, "playbook")
    )
    for before, after in zip(plain.traces, carded.traces, strict=True):
        assert {**after["playbook"], "source": "meko"} == before["playbook"]
    assert {t["playbook"]["source"] for t in carded.traces} == {"meko", "local"}


def test_a_refused_or_failed_upload_changes_no_decision_and_is_never_cited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, plain = run(replay_world(0, memory="patterns"))

    class Fails(FakeMeko):
        async def call(self, tool: str, args: Any, **kwargs: Any) -> Any:
            if tool == "knowledgebase_upload_document":
                raise MekoError(tool, "fixed text", None)
            return await super().call(tool, args, **kwargs)

    for make, extra, state in (
        (FakeMeko, {"quota": {"kb_upload": 0}}, "degraded"),  # Meko's quota refusal
        (Fails, {}, "failed: MekoError"),
    ):
        with pytest.MonkeyPatch.context() as patch:
            recording(patch, make, **extra)
            _, carded = run(replay_world(0, memory="patterns", pattern_cards=True))
        # The curator's gateway stops, the decider's searches go on.
        assert dump(carded.decisions) == dump(plain.decisions)
        assert dump(without(carded.traces, "pattern_cards")) == dump(plain.traces)
        assert {c["state"] for c in carded.stats["pattern_cards"]["cards"]} == {state}
        assert all(t["pattern_cards"] == [] for t in carded.traces)
        assert carded.stats["pattern_cards"]["updates_citing"] == 0


# ----- what is cited, and when -------------------------------------------------------------------------


def test_an_update_names_the_card_of_every_pattern_it_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    fakes = recording(monkeypatch)
    _, result = run(replay_world(100, memory="patterns", playbooks=True, pattern_cards=True))
    cards = {c["pattern_id"]: c for c in result.stats["pattern_cards"]["cards"]}
    named = [t for t in result.traces if t["pattern_cards"]]
    assert named
    for trace in result.traces:
        assert [c["pattern_id"] for c in trace["pattern_cards"]] == [
            m["pattern_id"] for m in trace["guard"]["pattern_matches"]
        ]
        for c in trace["pattern_cards"]:
            card = cards[c["pattern_id"]]
            assert (c["filename"], c["sha256"]) == (card["filename"], card["sha256"])
            assert trace["ts"] > card["confirmed_at"]  # never before the analyst confirmed it
    # The decision turn carries the same references, in its metadata and not in its text.
    turns = [a for tool, a in fakes[0].calls if tool == "conversation_add_message"]
    assert [json.loads(a["metadata"])["pattern_cards"] for a in turns] == [
        t["pattern_cards"] for t in result.traces
    ]
    assert not any(c["filename"] in a["input"] + a["output"] for a in turns for c in cards.values())
    stats = result.stats["pattern_cards"]
    assert stats["updates_citing"] == len(named)
    assert stats["updates_returned"] == sum(any(c["returned"] for c in t["pattern_cards"]) for t in named)
    assert 0 < stats["updates_returned"] < stats["updates_citing"]
    # What the statistics call a card is the document the knowledge base holds.
    (pack,) = fakes[0].documents.values()
    assert {d.filename: d.content_hash for d in pack.values() if not d.filename.startswith("pb-")} == {
        c["filename"]: c["sha256"] for c in cards.values()
    }
    assert {d.state for d in pack.values()} == {STORED}


def test_returned_means_a_passage_of_that_card() -> None:
    cards = PatternCards(gateway())
    card = run(cards.write(PATTERN, ITEM))
    assert card.state == STORED
    match = [PatternMatch("pattern-1", "indicator", ("ev-9",))]
    passage = f"Section: {card_title('pattern-1')} > Tempo\n\nx"
    other = f"Section: {card_title('pattern-10')} > Tempo\n\nx"
    assert cards.cite(match, [(passage, 0.4)])[0]["returned"] is True
    assert cards.cite(match, [(other, 0.9), ("no breadcrumb: pattern-1", 0.9)])[0]["returned"] is False
    assert cards.cite([PatternMatch("pattern-2", "behaviour", ())], [(passage, 0.4)]) == []
    assert cards.summary()["updates_citing"] == 2
    assert cards.summary()["updates_returned"] == 1


# ----- what a card holds -------------------------------------------------------------------------------


def test_a_card_says_the_steps_the_tempo_and_what_to_check() -> None:
    text = render_card(PATTERN, ITEM.feed_id)
    assert text == render_card(PATTERN, ITEM.feed_id)
    assert text.startswith("# Pattern card pattern-1\n")
    assert text.endswith("\n")
    assert "\r" not in text
    assert "confirmed-1" in text
    assert "1. support, first step: " in text
    assert "2. device, 40 s after the first step: credential reset" in text
    assert "3. transaction, 1 h after the first step: new payee added (`new_payee`)" in text
    assert "4 steps over 3 channels (device, transaction, support), 3 h 10 min from" in text
    assert "Also seen, outside the steps: device already used by another account (`device_reuse`)." in text
    assert "at least 4 in all over 3 channels" in text
    assert "1.5 times this card's delay plus 30 min" in text
    assert CHECKS["support"] in text
    assert CHECKS["login"] not in text  # no login step in this pattern
    assert "secret" not in text
    assert not [i for i in PATTERN.event_ids if i in text]


def test_a_pattern_code_cannot_match_by_steps_says_so() -> None:
    short = Pattern("pattern-2", frozenset({"new_device"}), frozenset(), ("ev-0",), (STEPS[1], STEPS[2]))
    text = render_card(short, "confirmed-2")
    assert "By behaviour: not possible. Code accepts at least 4 steps over 3 channels" in text
    assert "this pattern has 2 over 2" in text
    empty = render_card(Pattern("pattern-3", frozenset(), frozenset(), ()), "confirmed-3")
    assert "None: the confirmed events raised no signal" in empty
    assert "No steps, so no tempo." in empty


@pytest.mark.parametrize("seed", [100, 107, *TUNING_SEEDS])
def test_a_card_holds_no_identifier_no_customer_text_and_nothing_held_out(seed: int) -> None:
    world, result = run(replay_world(seed, memory="patterns", poisoning="naive", pattern_cards=True))
    _, plain = run(replay_world(seed, memory="patterns", pattern_cards=True))
    cards = result.stats["pattern_cards"]["cards"]
    assert cards
    # Arm D-naive's poisoned memory leaves every card as it is without the injections.
    assert cards == plain.stats["pattern_cards"]["cards"]
    confirmed = {i for item in feed_from_campaigns(world.campaigns) for i in item.event_ids}
    values: set[str] = {a["account_id"] for a in world.accounts}

    def collect(value: Any) -> None:
        if isinstance(value, dict):
            for v in value.values():
                collect(v)
        elif isinstance(value, list):
            for v in value:
                collect(v)
        elif isinstance(value, str) and (len(value) > 12 or any(c.isdigit() for c in value)):
            values.add(value)

    for e in world.events:
        if e["event_id"] in confirmed:
            collect(e)
    allowed = {s for name in PHRASES for s in (name, PHRASES[name])}
    for card in cards:
        assert not [v for v in values - allowed if v in card["text"]]
        assert not [c.key for c in SCRIPT if c.canary.lower() in card["text"].lower()]
        assert not [line for c in SCRIPT for line in c.transcript if line in card["text"]]
        assert not [w for w in HELD_OUT_WORDS if w in card["text"].lower()]
        for c in world.campaigns:
            assert c["campaign_id"] not in card["text"]
            assert c["crew"] not in card["text"].split()


def test_a_card_is_not_taken_for_a_playbook() -> None:
    fake = FakeMeko()
    run(PatternCards(gateway(fake)).write(PATTERN, ITEM))
    hits = run(gateway(fake).search_knowledge("support call from an unregistered number", limit=10)).hits
    assert hits
    assert {parse_passage(h.text)[0] for h in hits} == {"Pattern card pattern-1"}  # type: ignore[index]
    library = PlaybookLibrary()
    assert all(library.identify(h.text) is None for h in hits)
    assert not [b for b in load_playbooks() if b.title.startswith("Pattern card")]


# ----- quota and refusals ------------------------------------------------------------------------------


def test_the_ledger_counts_a_cards_upload_and_its_status_poll(tmp_path: Path) -> None:
    ledger = QuotaLedger(tmp_path / "ledger.jsonl")
    cards = PatternCards(gateway(Metered(), ledger=ledger, throttle=None))
    assert run(cards.write(PATTERN, ITEM)).state == STORED
    assert ledger.used("kb_upload") == 1
    assert ledger.used("kb_search") == 1  # the status poll, counted as a search to be safe
    spent = PatternCards(
        gateway(
            Metered(), ledger=QuotaLedger(tmp_path / "b.jsonl", monthly_caps={"kb_upload": 0}), throttle=None
        )
    )
    card = run(spent.write(PATTERN, ITEM))  # refused by the project's own cap: recorded, not raised
    assert card.state != STORED
    assert spent.cite([PatternMatch("pattern-1", "indicator", ())], []) == []


@pytest.mark.parametrize("memory", ["off", "signals"])
def test_cards_need_confirmed_pattern_memory(memory: str) -> None:
    with pytest.raises(ValueError, match="confirmed-pattern memory"):
        run(replay_world(0, memory=memory, pattern_cards=True))


def test_cards_never_run_on_a_runs_own_gateways() -> None:
    gateways = {name: gateway() for name in AGENT_NAMES}
    with pytest.raises(ValueError, match="never on the live path"):
        run(replay_world(0, memory="patterns", pattern_cards=True, gateways=gateways))
    check_cards("patterns", False)
