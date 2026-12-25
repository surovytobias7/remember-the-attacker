"""Opt-in: whom did a withdrawn lesson touch, and what now? (docs/exchange.md, "The review list").

When a signer withdraws a pattern, no detector counts it any more. What was decided before stays as it was,
and somebody has to look at it. :func:`review` makes that list for one bank from the complete decision turns
in Meko (``rta.detect.exchange_record``): every case in which a withdrawn pattern counted, with the action and
the score of then, both again without the pattern, and what to do. The score is made by the detector's own
``score_case`` and ``action_for``. The list releases nobody, and nothing reads it back into a run.

**Whose pattern it was** is told by the signer's key, the run, the number and the hash of the signed content,
never by the name in a text. The withdrawals are the ones whose signature code checks now.

**A detector's turn is not signed.** Any agent of the account can log one, so it is untrusted input here. It
counts only for a decision in the bank's own case list, in the same case and under the bank's own run. Its
parts must give its own score and action. If they do not, or if Meko holds two different turns or none for a
decision, the answer is that it cannot be said, and the case is one to look at. A forged turn that passes
all of this can still make the advice wrong, and a damaged one beside the detector's own turn leaves the
decision without an answer. That is why a person decides.

**What does not come from Meko.** A turn names no customer. The bank finds them in its own case list
(:class:`Own`), so the list of one bank never holds a customer of the other. A turn that fits no decision
there is left out and counted.

**Lineage.** A pattern that was derived from a withdrawn one stands on its own confirmation and still counts.
The cases in which one counted are named as indirect, without another score: for a look, unless the bank's
analyst has confirmed them. What was derived from what is read from the bank's own turns, as far as they say
it. If it came from the mistake over a pattern that only the other bank used, the bank's turns do not say so,
and the case is missing there.

**The advice** is a fixed rule of two actions (:func:`advise`), after one question: has the bank's own analyst
confirmed the case as an attack (:class:`Confirmation`)? Then it stays as it is. The bank knows that itself,
so no turn in Meko can say it. The rule knows no label. Without confirmations, :func:`review` gives the list
of the two actions only, as it was at first: the investigator's question 5 is compared with that one.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from rta.detect.agents import Observation, PatternMatch
from rta.detect.behaviour import Corroboration
from rta.detect.decision_record import _mapping, read_turn
from rta.detect.exchange import Exchange, Ref, _ref, new_key
from rta.detect.exchange_detector import texts_of
from rta.detect.exchange_record import read_part
from rta.detect.features import epoch
from rta.detect.pipeline import STEP_UP_AT, RunResult, action_for, score_case
from rta.memory import MekoError, MemoryGateway
from rta.memory.reads import list_conversations, read_turns

READER = "reviewer"  # the name of the reader's own key, which signs nothing
SEVERITY = {"allow": 0, "step_up": 1, "hold": 2, "block": 3}

# What to do. The rule is :func:`advise`.
RELEASE = "release"
PROOF = "release, and ask for one more proof"
LOWER = "lower to a hold"
KEEP = "keep: other reasons are enough"
CONFIRMED = "keep: your analyst has confirmed this attack"
LOOK = "look again"
NOTHING = "nothing to undo"
ADVICE = (RELEASE, PROOF, LOWER, LOOK, KEEP, CONFIRMED, NOTHING)  # the order of the list

# Why the score without the pattern cannot be said from the turn.
NO_TURN = "Meko holds no turn of this decision"
TWO_TURNS = "Meko holds different turns of this decision"
NOT_READ = "its turn is not complete, or does not fit the bank's own case list"
NO_SIGNERS = "its turn does not say who signed the patterns that counted"
A_MODEL = "a model agent gave a part of the risk, and it was told of the pattern"
OTHER_SCORE = "the parts in its turn do not give the score in its turn"


@dataclass(frozen=True)
class Own:
    """A decision of the bank's detector on a case, as the bank's own case list has it: whose, when and in
    which case. No score, no action and no pattern: these come from Meko."""

    customer: str
    ts: str
    case_id: str


def case_list(decisions: Iterable[Mapping[str, Any]]) -> dict[str, Own]:
    """The case list from a detector's decisions: every event at which it updated a case and logged a turn."""
    updates = (d for d in decisions if d["agent_called"])
    return {d["event_id"]: Own(d["account_id"], d["ts"], d["case_id"]) for d in updates}


@dataclass(frozen=True)
class Confirmation:
    """The bank's own analyst confirmed an attack. Times are epoch seconds."""

    cases: frozenset[str]  # the detector's cases that hold an event of the attack
    at: int
    withdrawn_at: int | None = None

    def stood(self, moment: int) -> bool:
        """Whether it was made before ``moment`` and not taken back by then."""
        return self.at < moment and (self.withdrawn_at is None or self.withdrawn_at > moment)


def confirmations(result: RunResult) -> tuple[Confirmation, ...]:
    """What a detector's analyst confirmed, from the detector's own result."""
    case_of = {d["event_id"]: d["case_id"] for d in result.decisions if d["case_id"]}
    return tuple(
        Confirmation(
            frozenset(case_of[e] for e in one["event_ids"] if e in case_of),
            one["confirmed_at"], one["withdrawn_at"],
        )
        for one in result.stats["feed"]
    )  # fmt: skip


@dataclass(frozen=True)
class Outcome:
    action: str
    score: int


@dataclass(frozen=True)
class Look:
    """One decision, and what can be said of it."""

    event_id: str
    ts: str
    then: Outcome | None = None  # None if no readable turn says it
    without: Outcome | None = None  # without every withdrawn pattern; None if it cannot be said
    unsaid: str = ""  # why not
    derived: bool = False  # a pattern counted that was derived from the withdrawn one


@dataclass(frozen=True)
class Row:
    """One case of the list."""

    customer: str
    case_id: str
    advice: str
    shown: Look  # the decision that the advice is about
    looks: tuple[Look, ...]  # every decision in which the pattern counted, or for which it cannot be said
    other: Look | None = None  # a decision of the case without the pattern that weighs more than ``shown``
    derived: bool = False  # in one of the case's decisions a pattern counted that was derived from it
    confirmed_at: int | None = None  # when the bank's analyst confirmed the case, if that is the advice
    by_actions: str = ""  # the advice of the two actions alone, if the confirmation replaced it


@dataclass(frozen=True)
class Review:
    """One bank's list."""

    bank: str
    rows: tuple[Row, ...]
    indirect: tuple[Row, ...]  # a pattern counted that was derived from the withdrawn one
    turns: int  # the bank's own turns that were read
    left_out: int  # turns that name the bank's run or event, but not both
    lineage_cut: int  # turns that left out parents for their length
    unread: int  # conversations that Meko listed and did not give: whose decisions they hold is not known


@dataclass(frozen=True)
class Held:
    """What Meko holds for a review."""

    withdrawn: Mapping[Ref, Mapping[str, Any]]  # by whom, when and why
    turns: Sequence[Mapping[str, Any]]
    unread: int = 0  # listed conversations that could not be read


async def read_meko(gateway: MemoryGateway, trust: Mapping[str, str]) -> Held | None:
    """The withdrawals that ``trust``'s keys signed, and every decision turn in the bank's own datapack, or
    None if Meko does not list them. A conversation that cannot be read is counted: its decisions then have
    no turn."""
    key, public = new_key()
    reader = Exchange(str(gateway.datapacks.patterns), str(gateway.run_id), gateway.agent_id, key,
                      {**trust, READER: public})  # fmt: skip
    texts = await texts_of(gateway)
    if texts is None:
        return None
    reader.read(texts.values())
    try:
        conversations = await list_conversations(gateway)
    except MekoError:
        return None
    if conversations is None:
        return None
    turns: list[Mapping[str, Any]] = []
    unread = 0
    for conversation in conversations:
        try:
            found = await read_turns(gateway, conversation)
        except MekoError:
            found = None
        unread += found is None
        turns += found or ()
    return Held(reader.withdrawn, turns, unread)


# ----- one turn -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Turn:
    """What one stored turn says, or that it cannot be read (``decision`` is None)."""

    event_id: str
    run: str | None = None  # the run that it names, also if the rest cannot be read
    decision: Mapping[str, Any] | None = None
    counted: Mapping[str, Ref] | None = None  # the turn's own name of a pattern -> the pattern
    parents: Mapping[Ref, frozenset[Ref]] = field(default_factory=dict)
    cut: bool = False  # it left out parents


def _ref_of(row: Mapping[str, str]) -> Ref:
    return _ref({"pattern_id": row["number"], **{name: row[name] for name in ("run", "sha256")},
                 "signer": row["key"]})  # fmt: skip


def _read(message: Mapping[str, Any]) -> _Turn | None:
    """A stored turn, or None if it names no event. Its fields may hold anything, and a stranger's turn must
    not take another one with it, so no error leaves this function."""
    try:
        event_id = _mapping(message.get("input"), "input")["event_id"]
    except Exception:
        return None
    if not isinstance(event_id, str):
        return None
    try:
        run = _mapping(message.get("metadata"), "metadata").get("run_id")
    except Exception:
        run = None
    if not isinstance(run, str):
        return _Turn(event_id)
    try:
        decision, said = read_turn(message), read_part(message)
        words = (decision["case_id"], decision["action"])
        if decision["event_id"] != event_id or not all(isinstance(word, str) for word in words):
            return _Turn(event_id, run)
        if said is None:
            return _Turn(event_id, run, decision, None if decision["patterns"] else {})
        named = {p["pattern_id"]: _ref_of(p) for p in said["patterns"]}
        counted = sorted(p["pattern_id"] for p in said["patterns"] if p["counted"])
        scored = sorted(p["pattern_id"] for p in decision["patterns"])
        if len(named) != len(said["patterns"]) or counted != scored:
            return _Turn(event_id, run, decision)
        parents: dict[Ref, set[Ref]] = {}
        for row in said["parents"]:
            parents.setdefault(named[row["of"]], set()).add(_ref_of(row))
        return _Turn(
            event_id, run, decision, {name: named[name] for name in counted},
            {child: frozenset(above) for child, above in parents.items()},
            any("parents" in words for words in said["cut"]),
        )  # fmt: skip
    except Exception:
        return _Turn(event_id, run)


def _outcome(decision: Mapping[str, Any], gone: Collection[str]) -> Outcome:
    """The turn's parts scored by the detector's own code, without the patterns called ``gone``."""
    seen = decision["corroboration"]
    kept = [p for p in decision["patterns"] if p["pattern_id"] not in gone]
    score, guard_ok = score_case(
        [Observation(channel=c["channel"], risk=c["risk"]) for c in decision["channels"]],
        [PatternMatch(p["pattern_id"], p["how"], ()) for p in kept],
        Corroboration((), seen["steps"]) if seen else None,
    )
    return Outcome(action_for(score, decision["cutoff"], guard_ok=guard_ok, in_case=True), score)


def _look(own: Own, turn: _Turn, withdrawn: Collection[Ref], derived: Collection[Ref]) -> tuple[Look, bool]:
    """What can be said of one decision, and whether a withdrawn pattern counted in it, or may have: a turn
    that does not add up may have left it out."""
    decision = turn.decision
    if decision is None or decision["case_id"] != own.case_id or decision["action"] not in SEVERITY:
        return Look(turn.event_id, own.ts, unsaid=NOT_READ), True
    then = Outcome(decision["action"], decision["score"])
    if turn.counted is None:
        return Look(turn.event_id, own.ts, then, unsaid=NO_SIGNERS), True
    gone = {name for name, ref in turn.counted.items() if ref in withdrawn}
    later = any(ref in derived for ref in turn.counted.values())
    without, unsaid = None, ""
    try:
        if decision["step_up_at"] != STEP_UP_AT or _outcome(decision, ()) != then:
            unsaid = OTHER_SCORE
        elif gone and any(c["by"] == "model" for c in decision["channels"]):
            unsaid = A_MODEL
        else:
            without = _outcome(decision, gone)
    except Exception:  # a risk or a channel that is none
        unsaid = OTHER_SCORE
    return Look(turn.event_id, own.ts, then, without, unsaid, later), bool(gone or unsaid)


# ----- the list -----------------------------------------------------------------------------------


def advise(then: str, without: str) -> str:
    """The rule: what to do about an action, given the one that the case has without the pattern."""
    if then == "allow":
        return NOTHING
    if SEVERITY[without] >= SEVERITY[then]:
        return KEEP
    return {"hold": LOWER, "step_up": PROOF, "allow": RELEASE}[without]


def _then(look: Look) -> int:
    """How severe the action was. It may have been a block if no turn says it, or one that does not add up."""
    if look.then is None or look.unsaid in (NO_SIGNERS, OTHER_SCORE):
        return max(SEVERITY.values())
    return SEVERITY[look.then.action]


def _without(look: Look) -> int:
    return -1 if look.without is None else SEVERITY[look.without.action]


def _score(outcome: Outcome | None) -> int:
    return -1 if outcome is None else outcome.score


def _row(customer: str, case_id: str, touched: Sequence[Look], others: Sequence[Look]) -> Row:
    """One case. ``others`` are its decisions in which no withdrawn pattern counted. What the case has without
    the pattern is the most severe action among all of its decisions."""
    shown = max(touched, key=lambda x: (_then(x), _without(x), _score(x.then)))
    best = max((x for x in others if x.without), key=lambda x: (_without(x), _score(x.without)), default=None)
    other = best if best is not None and _without(best) > _without(shown) else None
    rest = max([*touched, *([best] if best else [])], key=_without)
    if rest.without is not None and _without(rest) >= _then(shown):
        advice = advise(rest.without.action, rest.without.action)
    elif any(x.without is None for x in touched) or shown.then is None or rest.without is None:
        advice = LOOK
    else:
        advice = advise(shown.then.action, rest.without.action)
    later = any(look.derived for look in (*touched, *others))
    return Row(customer, case_id, advice, shown, tuple(touched), other, later)


def _derived(turns: Iterable[_Turn], withdrawn: Collection[Ref]) -> set[Ref]:
    """Every pattern that comes from a withdrawn one, in one step or more, as far as the turns say."""
    children: dict[Ref, set[Ref]] = {}
    for turn in turns:
        for child, parents in turn.parents.items():
            for parent in parents:
                children.setdefault(parent, set()).add(child)
    found, ahead = set(), list(withdrawn)
    while ahead:
        for child in children.get(ahead.pop(), ()):
            if child not in found:
                found.add(child)
                ahead.append(child)
    return found - set(withdrawn)


def _moment(held: Held, own: Mapping[str, Own]) -> int:
    """When the list is made: after every decision and every withdrawal that it rests on."""
    times = [*(one.ts for one in own.values()), *(why["at"] for why in held.withdrawn.values())]
    return max(map(epoch, times), default=0)


def _confirmed(row: Row, cases: Mapping[str, int]) -> Row:
    """The row with the analyst's word before the rule's, if there is one and something was done."""
    at = cases.get(row.case_id)
    if at is None or row.advice == NOTHING:
        return row
    return replace(row, advice=CONFIRMED, confirmed_at=at, by_actions=row.advice)


def review(
    bank: str, held: Held, own: Mapping[str, Own], runs: Collection[str],
    confirmed: Iterable[Confirmation] = (),
) -> Review:  # fmt: skip
    """The list of the bank called ``bank``. ``own`` is its case list, ``runs`` its detector's run ids, and
    ``confirmed`` what its own analyst confirmed."""
    read = [turn for turn in map(_read, held.turns) if turn is not None]
    withdrawn, derived = set(held.withdrawn), _derived(read, held.withdrawn)
    mine: dict[str, list[_Turn]] = {event_id: [] for event_id in own}
    left_out = 0
    for turn in read:
        ours = turn.run is None or turn.run in runs  # one that names no run may be ours
        if turn.event_id in own and ours:
            if turn not in mine[turn.event_id]:
                mine[turn.event_id].append(turn)
        elif turn.event_id in own or turn.run in runs:
            left_out += 1
    cases: dict[tuple[str, str], tuple[list[Look], list[Look], list[Look]]] = {}
    for event_id, turns in mine.items():
        one = own[event_id]
        touched, others, indirect = cases.setdefault((one.customer, one.case_id), ([], [], []))
        if len(turns) != 1:
            touched.append(Look(event_id, one.ts, unsaid=TWO_TURNS if turns else NO_TURN))
            continue
        look, counted = _look(one, turns[0], withdrawn, derived)
        (touched if counted else others).append(look)
        if not counted and look.derived:
            indirect.append(Look(event_id, one.ts, look.then, derived=True))
    rows = [_row(*case, touched, others) for case, (touched, others, _) in cases.items() if touched]
    only = [
        Row(*case, LOOK, max(looks, key=lambda x: (_then(x), _score(x.then))), tuple(looks), derived=True)
        for case, (touched, _, looks) in cases.items() if looks and not touched
    ]  # fmt: skip
    moment, known = _moment(held, own), {}
    for one in sorted(confirmed, key=lambda one: one.at, reverse=True):  # the first one is the one named
        if one.stood(moment):
            known |= dict.fromkeys(one.cases, one.at)
    rows, only = ([_confirmed(row, known) for row in part] for part in (rows, only))
    return Review(
        bank,
        tuple(sorted(rows, key=lambda row: (ADVICE.index(row.advice), row.shown.ts))),
        tuple(sorted(only, key=lambda row: row.shown.ts)),
        turns=sum(map(len, mine.values())), left_out=left_out, lineage_cut=sum(turn.cut for turn in read),
        unread=held.unread,
    )  # fmt: skip
