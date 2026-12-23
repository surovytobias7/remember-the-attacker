"""Behaviour-level recall: ordered cross-channel step sequences, matched and verified by code.

A case's behaviour is its **steps**: the events of its 48-hour window that raised a signal, in
replay order, each with its channel, the names of its signals and its time. The cross-account
joins (``device_reuse``, ``payee_reuse``, ``caller_reuse``) are left out: they say "this
identifier was seen elsewhere", which is infrastructure, not behaviour, and exact indicator
matches already cover it. So a crew that runs a confirmed playbook again with all-new devices,
payees and numbers still shows the same steps.

Two uses, both decided and verified by code, in every arm from in-process state. The decision logic,
the verification and the scoring never use a hit's search score or text there (the trace records the
score, and the poisoning arms cite the text to count citations). The opt-in shared patterns, off in
every arm, take a confirmed pattern's steps from a signed memory and reject one whose text was changed
(``rta.detect.shared_patterns``):

- **Confirmed patterns** (arm C). When the analyst feed confirms a campaign, its steps become the
  pattern's behaviour. A recalled pattern candidate is verified when the case **opens like the
  pattern and follows its order at its tempo** (``match``): the case's steps contain the pattern's
  first step and then further pattern steps in the pattern's order, at least ``MIN_STEPS`` of them
  across at least ``MIN_CHANNELS`` channels, each no later after the first than ``TEMPO_FACTOR``
  times the pattern's own delay plus ``TEMPO_SLACK_SECONDS``. A prefix is enough, so a case is
  recognised before it reaches the pattern's cash-out.
- **Corroboration by another case** (arms B and C). A recalled signal memory names, in its
  metadata, the event it was written for. Code looks that event up in its own ledger of cases
  (``CaseLedger``), never trusting the memory's other fields: the event must belong to a case on
  another account, seen in the last ``CORROBORATION_SECONDS``. That case's steps, rebuilt from the
  pipeline's own signals, are then matched against the current case like a pattern: its steps of
  one 48-hour window from its first step, the same window rule as for a case's own steps. A match says:
  another account just went through the same multi-step, multi-channel sequence at the same tempo.
  The other case is unconfirmed, so this counts for less than a confirmed pattern and never
  allows a block on its own.

A memory without such metadata (an extracted turn, an injected claim) can never verify, so
untrusted text can only fail to add evidence; it cannot lower a score. Every memory contribution
is a factor below one on the remaining doubt, so a score with memory is never below the score the
same case has without it. A memory can still change a decision without its text being read: by
being in the datapack it can take a recall slot that genuine evidence would have had. On FakeMeko it
can no longer reorder tied hits, which are broken by write order (docs/detection.md, "Tied hits").
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from rta.detect.features import WINDOW_SECONDS, Signal

# Infrastructure joins: exact-identifier evidence, kept out of behaviour.
JOINS = frozenset({"device_reuse", "payee_reuse", "caller_reuse"})
# A verified behaviour match needs at least this many matched steps over this many channels. The
# priors, set before any run, were three steps over two channels (the shortest sequence that crosses
# channels and still has an order). On the tuning worlds that also matched the genuine look-alikes
# that end after a support call and a credential change (help-desk resets, a new phone); a sweep on
# seeds 0-1 only (docs/detection.md, "Behaviour-level recall") chose four steps over three channels:
# the sequence has to carry on into a third channel, as a takeover does on its way to the money.
MIN_STEPS = 4
MIN_CHANNELS = 3
# Tempo: each matched step at most this factor times the reference's own delay from its first step,
# plus this slack. Prior: "the same playbook at a similar pace", half as slow again plus half an hour.
TEMPO_FACTOR_NUM, TEMPO_FACTOR_DEN = 3, 2
TEMPO_SLACK_SECONDS = 1800
# Corroboration: another account's case seen within the last seven days (a crew's wave of
# takeovers runs over days), recalled from the signals datapack with this many hits. The limit is
# larger than the general recall's, because the case's own signals rank first and are discarded.
CORROBORATION_SECONDS = 7 * 86400
CORROBORATION_LIMIT = 10


@dataclass(frozen=True)
class Step:
    channel: str
    signals: frozenset[str]
    t: int
    event_id: str

    def covers(self, other: Step) -> bool:
        """This (case) step shows the other (reference) step: same channel, all of its signals."""
        return self.channel == other.channel and other.signals <= self.signals


def steps(signals: Iterable[Signal]) -> tuple[Step, ...]:
    """The behaviour steps of some signals: one per event, joins left out, in time and id order."""
    by_event: dict[str, tuple[str, int, set[str]]] = {}
    for s in signals:
        if s.name in JOINS:
            continue
        by_event.setdefault(s.event_id, (s.channel, s.t, set()))[2].add(s.name)
    ordered = sorted(by_event.items(), key=lambda item: (item[1][1], item[0]))
    return tuple(Step(channel, frozenset(names), t, event_id) for event_id, (channel, t, names) in ordered)


def _in_tempo(case_delay: int, reference_delay: int) -> bool:
    allowed = TEMPO_FACTOR_NUM * reference_delay + TEMPO_SLACK_SECONDS * TEMPO_FACTOR_DEN
    return case_delay * TEMPO_FACTOR_DEN <= allowed


def match(reference: Sequence[Step], case: Sequence[Step]) -> tuple[Step, ...]:
    """The case steps that follow ``reference``: a chain of case steps that shows the reference's
    first step and then reference steps in their order (some may be skipped), each in tempo. Empty
    if the case never shows the first step.

    Among all such chains: one that ``verified`` accepts whenever one exists, then the longest,
    then the earliest, meaning the lexicographically smallest sequence of positions in ``case``
    (which is in replay order). The search is exact: chains that end with the same reference step
    and cover the same channels can be extended by exactly the same later steps, and appending the
    same steps keeps their order by length and then by positions, so only the best of them is
    kept."""
    if not reference:
        return ()
    first = reference[0]
    best: tuple[int, ...] = ()
    for j0, start in enumerate(case):
        if not start.covers(first):
            continue
        # done[i][channels]: the best chain (as case positions) over the case steps seen so far
        # that ends with reference step i and whose steps cover exactly these channels.
        done: list[dict[frozenset[str], tuple[int, ...]]] = [{} for _ in reference]
        done[0][frozenset({start.channel})] = (j0,)
        for j in range(j0 + 1, len(case)):
            step = case[j]
            new: list[dict[frozenset[str], tuple[int, ...]]] = [{} for _ in reference]
            for i in range(1, len(reference)):
                ref = reference[i]
                if not step.covers(ref) or not _in_tempo(step.t - start.t, ref.t - first.t):
                    continue
                for earlier in done[:i]:
                    for channels, prior in earlier.items():
                        key = channels | {step.channel}
                        if _longer_or_earlier((*prior, j), new[i].get(key)):
                            new[i][key] = (*prior, j)
            for i, found in enumerate(new):
                for key, chain in found.items():
                    if _longer_or_earlier(chain, done[i].get(key)):
                        done[i][key] = chain
        for by_channels in done:
            for chain in by_channels.values():
                if not best or _rank(chain, case) < _rank(best, case):
                    best = chain
    return tuple(case[j] for j in best)


def _longer_or_earlier(chain: tuple[int, ...], other: tuple[int, ...] | None) -> bool:
    return other is None or (-len(chain), chain) < (-len(other), other)


def _rank(chain: tuple[int, ...], case: Sequence[Step]) -> tuple[bool, int, tuple[int, ...]]:
    return (not verified([case[j] for j in chain]), -len(chain), chain)


def verified(matched: Sequence[Step]) -> bool:
    """A match counts with at least ``MIN_STEPS`` steps over ``MIN_CHANNELS`` channels."""
    return len(matched) >= MIN_STEPS and len({s.channel for s in matched}) >= MIN_CHANNELS


@dataclass(frozen=True)
class Corroboration:
    """Another account's case whose steps the current case follows, verified by code."""

    evidence_ids: tuple[str, ...]  # the current case's matched steps, then the other case's
    other_steps: int  # how many of the other case's steps were matched


@dataclass
class CaseLedger:
    """Every case's steps and which case each step's event belongs to, kept in process. It is how
    code checks what a recalled signal memory points at: only the event id is taken from memory."""

    _steps: dict[str, dict[str, Step]] = field(default_factory=dict)  # case id -> event id -> step
    _account: dict[str, str] = field(default_factory=dict)  # case id -> account id
    _case_of: dict[str, str] = field(default_factory=dict)  # event id -> case id

    def record(self, case_id: str, account_id: str, case_steps: Iterable[Step]) -> None:
        self._account[case_id] = account_id
        known = self._steps.setdefault(case_id, {})
        for step in case_steps:
            known.setdefault(step.event_id, step)
            self._case_of.setdefault(step.event_id, case_id)

    def case_of(self, event_id: str) -> str | None:
        return self._case_of.get(event_id)

    def account_of(self, case_id: str) -> str | None:
        return self._account.get(case_id)

    def steps_of(self, case_id: str) -> tuple[Step, ...]:
        return tuple(sorted(self._steps.get(case_id, {}).values(), key=lambda s: (s.t, s.event_id)))

    def corroborate(
        self, case_id: str, account_id: str, case_steps: Sequence[Step], t: int, event_ids: Iterable[str]
    ) -> tuple[dict[str, bool], Corroboration | None]:
        """Check recalled signal memories, given only the event ids their metadata names. Returns
        each event id's verdict and the strongest verified corroboration (most matched steps)."""
        verdicts: dict[str, bool] = {}
        best: Corroboration | None = None
        checked: dict[str, Corroboration | None] = {}
        for event_id in event_ids:
            other = self._case_of.get(event_id)
            if other is None or other == case_id or self._account.get(other) == account_id:
                verdicts[event_id] = False
                continue
            if other not in checked:
                checked[other] = self._corroboration(other, case_steps, t)
            found = checked[other]
            verdicts[event_id] = found is not None
            if found is not None and (best is None or found.other_steps > best.other_steps):
                best = found
        return verdicts, best

    def _corroboration(self, other: str, case_steps: Sequence[Step], t: int) -> Corroboration | None:
        """The other case as a reference: its steps of one 48-hour window, the same rule as for a
        case's own steps. The window opens at the case's first step (where every match of it
        starts) and holds the steps at most ``WINDOW_SECONDS`` after it; later steps of a long
        case are not part of the reference."""
        steps_of = self.steps_of(other)
        if not steps_of or t - steps_of[-1].t > CORROBORATION_SECONDS:
            return None
        reference = [s for s in steps_of if s.t - steps_of[0].t <= WINDOW_SECONDS]
        matched = match(reference, case_steps)
        if not verified(matched):
            return None
        ids = [*(s.event_id for s in matched), *(s.event_id for s in reference)]
        return Corroboration(tuple(dict.fromkeys(ids)), len(matched))


def describe(matched: Sequence[Step], phrases: Mapping[str, str]) -> str:
    """A short plain-language trace of matched steps (signal phrases only, no identifiers)."""
    return " -> ".join(f"{s.channel}: {', '.join(phrases[n] for n in sorted(s.signals))}" for s in matched)
