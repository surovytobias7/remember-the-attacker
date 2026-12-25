"""The report of a shadow run, for somebody who has five minutes: the answer first, then the cases.

It names customers by stand-ins unless asked not to, and never prints a device, a payee, a phone number or an
address.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from statistics import median

from rta.detect.behaviour import MIN_CHANNELS, MIN_STEPS, verified
from rta.detect.features import PHRASES
from rta.detect.pipeline import DEFAULT_CUTOFF
from rta.shadow.bank import LOOK_BACK, NOBODYS, Bank, Confirmation
from rta.shadow.compare import ALERTS, KINDS, STOPS, Case, Follow, Shadow, Side
from rta.shadow.render import Block, Bold, Bullets, Grid, Heading, Para, Text

TITLE = "Shadow run: what the detector would have done"
MAX_CASES = 30
MAX_SKIPPED = 10
DID = {"allow": "left alone", "step_up": "asked for more proof", "hold": "held", "block": "blocked"}


class Names:
    """What the report calls a customer: a number in the order the report names them, or the file's own id."""

    def __init__(self, show_ids: bool) -> None:
        self.show_ids = show_ids
        self._numbers: dict[str, int] = {}

    def __call__(self, customer: str) -> str:
        if self.show_ids:
            return f"Customer {customer}"
        return f"Customer {self._numbers.setdefault(customer, len(self._numbers) + 1)}"


def report(shadow: Shadow, *, events: str, show_ids: bool = False, simulated: bool = False) -> list[Block]:
    """The page. ``events`` is the events file's name; ``simulated``: it is the repository's sample."""
    names = Names(show_ids)
    return [
        *_top(shadow, events, simulated),
        *_added(shadow, names, events),
        *_worse(shadow, names, events),
        *_missed(shadow, names),
        *_learned(shadow, names),
        *_gaps(shadow.bank),
        *_limits(shadow),
        *_calendar(shadow),
    ]


# ----- the first screen ---------------------------------------------------------------------------


def _top(shadow: Shadow, events: str, simulated: bool) -> list[Block]:
    bank, alone, memory = shadow.bank, shadow.alone, shadow.memory
    lines: list[str] = [
        f"{_many(len(bank.events), 'event')} of {_many(len(bank.customers), 'customer')} in {events},"
        f" {_day(shadow.first)} to {_day(shadow.last)} ({_many(shadow.span, 'day')})."
        " Nobody was blocked, and nothing left this machine.",
    ]
    if simulated:
        lines.append(" This is the sample of the repository: a simulated bank, not real customers.")
    if bank.skipped:
        lines += [" ", Bold(f"{_many(len(bank.skipped), 'row')} could not be used"), " (see below)."]
    n = len(shadow.judged)
    verdict: list[str]
    if n:
        verdict = [
            Bold(f"With memory, {len(memory.caught)} of {_many(n, 'attack')} would have been held or blocked"
                 f" before the harm; with the rules alone, {len(alone.caught)}."),
            f" Genuine customers held or blocked: {shadow.disturbed(memory, STOPS)} of {shadow.genuine:,}"
            f" with memory, {shadow.disturbed(alone, STOPS)} without.",
        ]  # fmt: skip
    elif bank.attacks is not None:
        verdict = [
            Bold(f"With memory, {_many(shadow.disturbed(memory, STOPS), 'genuine customer')} of"
                 f" {shadow.genuine:,} would have been held or blocked; with the rules alone,"
                 f" {shadow.disturbed(alone, STOPS)}."),
            f" {_unjudged(bank)}, so this report cannot count catches.",
        ]  # fmt: skip
    else:
        verdict = [
            Bold(f"With memory, {_many(_customers(memory, STOPS), 'customer')} would have been held or"
                 f" blocked; with the rules alone, {_customers(alone, STOPS)}."),
            " Your files do not say which cases were fraud, so this report cannot tell a catch from a false"
            " alarm. A list of all attacks (--fraud) would let it.",
        ]  # fmt: skip
    if shadow.earlier:
        lead = median(seconds for _, seconds in shadow.earlier)
        verdict.append(
            f" Of the cases that both stopped, memory stopped {len(shadow.earlier)} earlier,"
            f" by {_span(lead)} (median)."
        )
    if not bank.confirmations:
        verdict.append(" No confirmed attack could be used, so memory had only recent cases to go by.")
    return [
        Heading(1, TITLE),
        Para(lines),
        Para(verdict),
        Grid(("", "Rules alone", "With memory"), _summary(shadow)),
        Para("An alert is one customer on one day, counted once under the strongest action of that day."
             " Memory is what the detector keeps of the attacks your team confirmed and of its own recent"
             f" cases. Days and times are in {shadow.zone}."),
        Para([
            Bold("A test, not a promise."),
            f" These are fixed rules, tuned on a simulated bank. The cutoff ({shadow.cutoff} of 100) ",
            "was not fitted to your bank, so expect other numbers after it is."
            if shadow.cutoff == DEFAULT_CUTOFF
            else f"is the one you gave; the default, {DEFAULT_CUTOFF}, was set on the simulated bank.",
        ], note=True),
    ]  # fmt: skip


def _unjudged(bank: Bank) -> str:
    """Why no attack of the fraud list can be judged."""
    if bank.attacks:
        return "No attack of your list that could be read has an event here before its harm"
    if bank.listed_rows:
        return "No row of your list of attacks could be used (see below)"
    return "Your list of attacks is empty"


def _summary(shadow: Shadow) -> list[Sequence[Text]]:
    sides = (shadow.alone, shadow.memory)
    rows: list[Sequence[Text]] = []

    def row(label: str, count: Callable[[Side], int | str]) -> None:
        rows.append((label, *(str(count(side)) for side in sides)))

    if n := len(shadow.judged):
        row(f"Attacks held or blocked before the harm, of {n}", lambda s: len(s.caught))
    for action, words in (("step_up", "asked for more proof"), ("hold", "held"), ("block", "blocked")):
        row(f"Alerts per day: {words}", lambda s, a=action: f"{s.alerts(a) / shadow.span:.1f}")
    row("Alerts per day: all", lambda s: f"{sum(map(s.alerts, ALERTS)) / shadow.span:.1f}")
    row(f"Customers disturbed at least once, of {len(shadow.bank.customers):,}", lambda s: len(s.customers))
    if shadow.bank.attacks is not None:
        row(f"Genuine customers held or blocked, of {shadow.genuine:,}", lambda s: shadow.disturbed(s, STOPS))
        row(f"Genuine customers only asked for more proof, of {shadow.genuine:,}",
            lambda s: shadow.disturbed(s, ("step_up",)))  # fmt: skip
    return rows


# ----- the cases ----------------------------------------------------------------------------------


def _added(shadow: Shadow, names: Names, events: str) -> list[Block]:
    cases = [(c, None) for c in shadow.added if c.truth != "genuine"]
    cases += sorted(((c, s) for c, s in shadow.earlier if c.truth != "genuine"), key=lambda pair: -pair[1])
    blocks: list[Block] = [Heading(2, "What memory added")]
    if not cases:
        kind = "case" if shadow.bank.attacks is None else "case of an attacked customer"
        return [*blocks, Para(f"No {kind} was held or blocked only with memory, or earlier with it.")]
    only = sum(1 for _, seconds in cases if seconds is None)
    exact = sum(1 for c, _ in cases if any(f.same for f in c.follows))
    text = f"{_many(only, 'case')} held or blocked only with memory, and {len(cases) - only} earlier with it."
    if exact:
        text += (
            f" In {exact} of the {len(cases)} an identifier of a confirmed attack came back. A plain list of"
            " confirmed devices, payees, numbers and addresses would find that too."
        )
    return [*blocks, Para(text), *_listed(cases, shadow, names, events)]


def _worse(shadow: Shadow, names: Names, events: str) -> list[Block]:
    blocks: list[Block] = [Heading(2, "What memory made worse")]
    if shadow.bank.attacks is None:
        above = shadow.added or shadow.earlier
        text = "This report cannot say which of the cases above are genuine customers." if above else ""
    else:
        cases = [(c, None) for c in shadow.added if c.truth == "genuine"]
        cases += [(c, s) for c, s in shadow.earlier if c.truth == "genuine"]
        if cases:
            blocks.append(Para(f"{_many(len(cases), 'genuine customer case')} held or blocked only because of"
                               " memory, or earlier with it:"))  # fmt: skip
            blocks += _listed(cases, shadow, names, events)
        text = "" if cases else "No genuine customer was held or blocked only because of memory, or earlier."
    asked = (
        f"Memory alone led to {_many(len(shadow.asked), 'more case')} that asked for more proof."
        if shadow.asked
        else "Memory alone asked nobody else for more proof."
    )
    weaker = (
        f"On {_many(shadow.weaker, 'event')} the action was weaker with memory."
        if shadow.weaker
        else "On no event was the action weaker with memory."
    )
    return [*blocks, Para(" ".join(filter(None, (text, asked, weaker))))]


def _missed(shadow: Shadow, names: Names) -> list[Block]:
    """The attacks of the fraud list that nothing stopped in time, with memory on."""
    if shadow.bank.attacks is None:
        return []
    items = []
    for index in shadow.judged:
        attack = shadow.bank.attacks[index]
        if index in shadow.memory.caught:
            continue
        began, harm = (datetime.fromtimestamp(t, UTC) for t in (attack.began, attack.harm))
        items.append(
            f"{names(attack.customer)}: attack from {_time(began, shadow)}, harm at {_time(harm, shadow)};"
            f" before the harm, {'asked for more proof' if shadow.asked_in(attack) else 'left alone'}."
        )
    blocks: list[Block] = [Heading(2, "What it still missed")]
    if not items:
        text = (
            "None of the attacks that can be judged."
            if shadow.judged
            else "No attack of your list can be judged."
        )
        return [*blocks, Para(text)]
    if len(items) > MAX_CASES:
        items = [*items[:MAX_CASES], f"and {len(items) - MAX_CASES:,} more."]
    return [
        *blocks,
        Para("With memory, these attacks were not held or blocked before the harm:"),
        Bullets(items),
    ]


def _listed(
    cases: Sequence[tuple[Case, int | None]], shadow: Shadow, names: Names, events: str
) -> list[Block]:
    blocks: list[Block] = []
    for case, seconds in cases[:MAX_CASES]:
        blocks += _case(case, seconds, shadow, names, events)
    if len(cases) > MAX_CASES:
        blocks.append(Para(f"Cases that are counted above and not listed: {len(cases) - MAX_CASES:,}."))
    return blocks


def _case(case: Case, seconds: int | None, shadow: Shadow, names: Names, events: str) -> list[Block]:
    when = _time(case.at, shadow)
    if seconds is None:
        alone = "only with memory"
        against = f" The rules alone {_alone(case)}."
    else:
        alone = f"{_span(seconds)} earlier with memory"
        against = ""
    later = f" Later it was {DID[case.later]}." if case.later != case.action else ""
    truth = {
        "attack": " It was an attack, and the harm had not happened yet.",
        "late": " It was an attack, but the harm had happened already.",
        "genuine": " By your list this is a genuine customer.",
        "outside": " This customer was attacked, but your list has no readable attack at that time.",
        "unlisted": " Your team confirmed an attack on this customer, but the list of attacks lacks it.",
    }.get(case.truth, "")
    why = [_why(f, shadow.bank.confirmations[f.confirmation - 1], shadow, names) for f in case.follows]
    if not why:
        why = [f"It matches no confirmed attack. {names(case.like)} went through the same steps in the days"
               " before."] if case.like else []  # fmt: skip
    return [
        Heading(3, f"{names(case.customer)}: {DID[case.action]}, {alone}"),
        Para([
            Bold(f"{when}."), " ", " ".join(why),
            f" Score {case.score} with memory, {case.score_alone} without; the cutoff is {shadow.cutoff}.",
            f"{against}{later}{truth} ({events}, line {case.line:,})",
        ]),
        Bullets([
            [f"{_time(at, shadow)}, {channel}: ",
             "; ".join(PHRASES[n] for n in signals) or "uses an identifier of the confirmed attack"]
            for at, channel, signals in case.steps
        ], numbered=True),
    ]  # fmt: skip


def _alone(case: Case) -> str:
    return {"allow": "left it alone", "step_up": "only asked for more proof"}[case.alone]


def _why(follow: Follow, confirmation: Confirmation, shadow: Shadow, names: Names) -> str:
    attack = f"the attack on {names(confirmation.customer)}, confirmed on {_time(confirmation.at, shadow)}"
    if follow.same:
        return f"It follows {attack}: the same {_and(follow.same)} came back."
    return (
        f"It follows {attack}: {follow.steps} steps of the same kind, in the same order, at a similar pace."
    )


# ----- what memory had, and what it lacked ---------------------------------------------------------


def _learned(shadow: Shadow, names: Names) -> list[Block]:
    bank, pipeline = shadow.bank, shadow.memory.pipeline
    if not bank.confirmations:
        return []
    patterns = {f["feed_id"]: pipeline.memory.patterns[f["pattern_id"]] for f in pipeline.feed_log}
    rows: list[Sequence[Text]] = []
    for c in bank.confirmations:
        pattern = patterns[f"confirmed-{c.number}"]
        kinds = Counter(kind for kind, value in pattern.indicators if not value.startswith(NOBODYS))
        held = [_many(kinds[kind], word) for kind, word in KINDS.items() if kinds[kind]]
        steps = _many(len(pattern.steps), "step")
        if not verified(pattern.steps):
            steps += f" (too few: a match needs {MIN_STEPS} in {MIN_CHANNELS} channels)"
        rows.append((names(c.customer), _time(c.at, shadow), steps, _and(held) or "none"))
    blocks: list[Block] = [
        Heading(2, "What memory learned"),
        Para("Each confirmed attack counts only for what came after its confirmation."),
        Grid(("Attack on", "Confirmed", "Steps to recognise", "Identifiers to recognise"), rows, words=True),
    ]  # fmt: skip
    if guessed := sum(c.guessed for c in bank.confirmations):
        blocks.append(Para(
            f"{_many(guessed, 'confirmation')} did not say when the attack began (attack_from). Memory took"
            f" everything the customer did in the {LOOK_BACK.days} days before as the attack, their own"
            " payments too, which can cause false alarms."
        ))  # fmt: skip
    return blocks


def _gaps(bank: Bank) -> list[Block]:
    items: list[Text] = []
    if bank.skipped:
        reasons = Counter((s.file, s.column, s.reason) for s in bank.skipped)
        first = {(s.file, s.column, s.reason): s.line for s in reversed(bank.skipped)}
        for key, count in reasons.most_common(MAX_SKIPPED):
            file, column, reason = key
            where = f", column {column}" if column else ""
            items.append(
                f"{_many(count, 'row')} of {file} skipped{where}: {reason}"
                f" (the first is line {first[key]:,})."
            )
        if len(reasons) > MAX_SKIPPED:
            items.append(f"Kinds of problems that are not listed: {len(reasons) - MAX_SKIPPED}.")
    for file, columns in bank.unknown.items():
        cut = ", ".join(c[:40] for c in columns[:10])
        items.append(f"Columns of {file} that are not used: {cut}{' and more' if len(columns) > 10 else ''}.")
    items += bank.blind
    if bank.assumed:
        items.append(
            f"For {_many(bank.assumed, 'customer')} the files name no known device or no home country"
            " (--customers). The first one in the events was taken as theirs, so an attack that comes first"
            " looks normal."
        )
    if bank.attacks is not None and (unseen := sum(not a.seen for a in bank.attacks)):
        items.append(
            f"Not counted, for want of an event before the harm: {_many(unseen, 'attack')} of the list."
        )
    if bank.attacks is not None and (lacking := len(bank.victims - bank.listed)):
        items.append(
            f"{_many(lacking, 'customer')} with a confirmed attack not in the list of attacks: neither"
            " counted as an attack nor as genuine."
        )
    text = "Every row could be used, and no gap was found."
    return [Heading(2, "What could not be used or seen"), Bullets(items) if items else Para(text)]


def _limits(shadow: Shadow) -> list[Block]:
    return [
        Heading(2, "What this report cannot tell you"),
        Bullets([
            "How well it fits your bank. "
            + ("The rules and the cutoff come from a simulated bank, and nothing here was fitted to yours."
               if shadow.cutoff == DEFAULT_CUTOFF else
               "The rules come from a simulated bank, and only the cutoff is yours."),
            "What would have happened next. A real hold changes what the attacker and the customer do.",
            "How a new kind of attack would go. Memory recognises what comes back: an identifier, or the same"
            " steps. An attack with neither gets no help from it.",
            "How it runs on live Meko or with a model. Memory was a stand-in for Meko inside this program"
            " (FakeMeko), and fixed rules decided. No model, key or network was used.",
        ]),
    ]  # fmt: skip


# ----- day by day ---------------------------------------------------------------------------------


def _calendar(shadow: Shadow) -> list[Block]:
    if shadow.span <= 31:
        word, start, step = "Day", lambda d: d, lambda d: d + timedelta(days=1)
    elif shadow.span <= 217:
        word, start, step = (
            "Week from",
            lambda d: d - timedelta(days=d.weekday()),
            lambda d: d + timedelta(days=7),
        )
    else:
        word, start = "Month from", lambda d: d.replace(day=1)
        step = lambda d: (d + timedelta(days=31)).replace(day=1)  # noqa: E731
    counts: dict[date, list[Counter[str]]] = {}
    current = start(shadow.first)
    while current <= shadow.last:
        counts[current] = [Counter(), Counter()]
        current = step(current)
    for index, side in enumerate((shadow.alone, shadow.memory)):
        for day, found in side.days.items():
            counts[start(day)][index] += found
    rows = [
        (_day(day), *(" / ".join(str(found[a]) for a in ALERTS) for found in pair))
        for day, pair in counts.items()
    ]
    return [
        Heading(2, "Alerts day by day" if word == "Day" else "Alerts over time"),
        Para("Asked for more proof / held / blocked."),
        Grid((word, "Rules alone", "With memory"), rows),
    ]


# ----- words --------------------------------------------------------------------------------------


def _customers(side: Side, actions: Sequence[str]) -> int:
    return sum(1 for action in side.customers.values() if action in actions)


def _day(day: date) -> str:
    return f"{day.day} {day:%b %Y}"


def _time(at: datetime, shadow: Shadow) -> str:
    local = at.astimezone(shadow.zone)
    return f"{local.day} {local:%b %H:%M}"


def _span(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return "less than a minute"
    if minutes < 120:
        return _many(minutes, "minute")
    if minutes < 48 * 60:
        return f"{minutes // 60} h {minutes % 60} min"
    return f"{minutes / 1440:.1f} days"


def _many(count: int, word: str) -> str:
    return f"{count:,} {word}{'' if count == 1 else 'es' if word.endswith('s') else 's'}"


def _and(words: Sequence[str]) -> str:
    return " and ".join(filter(None, (", ".join(words[:-1]), *words[-1:])))
