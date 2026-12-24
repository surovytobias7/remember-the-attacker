"""The page docs/live-evidence.md, written from the counts of ``rta.eval.live_evidence``.

Every number of the page comes from the report, and the page is exactly what ``render`` gives for the
committed docs/results/live-evidence.json (``tests/test_live_evidence.py``). The page also states
conclusions. ``conclusions`` checks each of them against the numbers, and other numbers are refused rather
than printed under a sentence that they do not carry."""

from __future__ import annotations

import re
import textwrap
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from rta.detect.pipeline import STEP_UP_AT
from rta.eval.live_evidence import MARGIN, SOON, LiveEvidenceError, pairs_of_actions, total

ACTION = {"allow": "allow", "step_up": "step-up", "hold": "hold", "block": "block"}
EVENTS = {"mfa_enroll": "a second factor is set up", "payee_add": "a new payee is added"}
DONE = {"allow": "allowed", "step_up": "stepped up", "hold": "held", "block": "blocked"}
WIDTH = 108
ISSUE = "[yugabyte/meko#588](https://github.com/yugabyte/meko/issues/588)"


def _share(n: int, of: int) -> str:
    return f"{100 * n / of:.1f}%"


def _of(n: int, of: int) -> str:
    return f"{n:,} of {of:,}"


def _table(head: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join("| " + " | ".join(line) + " |" for line in lines)


def conclusions(r: Mapping[str, Any]) -> dict[str, bool]:
    """What the page says in words, each checked against the numbers."""
    agreed, live = r["agreement"], r["questions"]["live"]
    fake = r["questions"]["fake"]
    scores, back = r["pattern_scores"], r["retrieval"]
    updates, events = total(agreed, "updates"), total(agreed, "events")
    differences = [d for a in agreed for d in a["differences"]]
    points = r["points"]
    first, last = r["trace"]["updates"]
    patterns = [m for m in last["memories"] if m["datapack"] == "patterns"]
    accepted = [m for m in patterns if m["accepted"]]
    every, other = scores["live"]["every_word"], scores["live"]["not_every_word"]
    return {
        "no action differs because of Meko": all(
            total(agreed, k) == events for k in ("fake_same_with_live_recall", "live_same_with_fake_recall")
        ),
        "the model had the same input on every update": total(agreed, "updates_same_input") == updates,
        "every update accepted the same patterns": total(agreed, "updates_same_patterns") == updates,
        "live Meko returned every stored pattern": all(
            b["returned"]["searches"] == b["returned"]["all_stored_patterns"] for b in back
        ),
        "the differences lie around a cutoff": all(
            min(d["fake"][0], d["live"][0]) < line <= max(d["fake"][0], d["live"][0])
            for d in differences
            for line in [r["cutoff"] if "block" in (d["fake"][1], d["live"][1]) else STEP_UP_AT]
        ),
        "a repeated question always brought the new pattern": total(live, "new_pattern", "repeated")
        == total(live, "new_pattern", "returned")
        > 0,
        "and every new signal that belonged in the answer": all(
            r["fresh"][k]["signals"] == r["fresh"][k]["returned"] > 0 for k in ("new_signal", "every_search")
        ),
        "few of these questions were repeated within minutes": all(
            10 * m["within_5"] < m["count"] for m in r["fresh"]["minutes"].values()
        ),
        "it hardly ever brought a memory with every word": total(live, "every_word", "returned") <= 1
        and total(live, "every_word", "first_returned") == 0
        and total(fake, "every_word", "returned") == total(fake, "every_word", "questions"),
        "patterns with every word score lower": every["highest"] < other["median"]
        and scores["live"]["lengths_where_every_word_is_lower"] == scores["live"]["lengths"]
        and scores["fake"]["lengths_where_every_word_is_higher"] == scores["fake"]["lengths"]
        and scores["fake"]["lengths"] == scores["live"]["lengths"],
        "FakeMeko puts an accepted pattern first, live Meko does not": all(
            b["rank"]["fake_first_is_accepted"] == b["rank"]["searches"] for b in back
        )
        and sum(b["rank"]["live_first_is_accepted"] for b in back)
        < sum(b["rank"]["random_order_would_give"] for b in back),
        "recalled memories changed one action, a wrong block": [
            (e["attack"], e["actions"]) for p in points for e in p["recalled"]
        ]
        == [(False, ["step_up", "block"])],
        "no action had both kinds of points where one was enough": not any(p["either"] for p in points),
        "exact identifiers changed actions on attacks only": all(
            e["attack"] and e["actions"] == ["step_up", "block"] for p in points for e in p["identifier"]
        ),
        "the trace: nothing accepted, then two patterns, no exact identifier": not any(
            m["accepted"] for m in first["memories"]
        )
        and len(accepted) == 2
        and not first["exact_identifier"]
        and not last["exact_identifier"],
        "the trace: the accepted patterns hold every word and score lowest": all(
            m["holds_every_word"] for m in accepted
        )
        and max(m["score"] for m in accepted) < min(m["score"] for m in patterns if not m["accepted"]),
        "the trace: a block with and without the points, before the attack completed": (
            last["action"] == last["without_points"][1] == last["fake"]["action"] == "block"
            and first["action"] == first["fake"]["action"] == "step_up"
            and last["fake"]["accepted_patterns"] == sorted(m["pattern"] for m in accepted)
            and last["ts"] < r["trace"]["outcome"]["completed_at"]
            and r["trace"]["outcome"]["wave"] == 2
        ),
    }


def summary(r: Mapping[str, Any]) -> list[str]:
    """The sentences that docs/tuning-results.md repeats."""
    agreed, live, fake = r["agreement"], r["questions"]["live"], r["questions"]["fake"]

    def returned(rows: Sequence[Mapping[str, Any]]) -> str:
        return _of(total(rows, "every_word", "returned"), total(rows, "every_word", "questions"))

    events, updates, new = total(agreed, "events"), total(agreed, "updates"), r["fresh"]["new_signal"]
    return [
        f"**On live Meko, {_share(total(agreed, 'same'), events)} of events got the same action as on "
        f"FakeMeko** ({_of(total(agreed, 'same'), events)}; {_of(total(agreed, 'updates_same'), updates)} "
        f"case updates). None of the {events - total(agreed, 'same')} differences comes from Meko: with the "
        "model's answers held, live Meko's evidence gives the same action on every event.",
        "**We saw no old answers to repeated questions.** On all "
        f"{total(live, 'new_pattern', 'repeated')} repeated questions with a newly stored pattern, the "
        f"answer held it. In all {new['signals']} cases in which a new signal belonged in the answer by "
        "Meko's own score, it was there. But few were repeated within minutes.",
        "**Live Meko almost always left out the signals that hold every word of the question.** It returned "
        f"one for {returned(live)} such questions, FakeMeko for {returned(fake)}. {ISSUE} says that a new "
        "memory with the exact question in it did not come back either. We saw it on first askings too, "
        "so here an old answer does not explain it.",
    ]


def render(r: Mapping[str, Any]) -> str:
    """The whole page. Raises when a number does not carry a conclusion that the page states."""
    if wrong := [name for name, holds in conclusions(r).items() if not holds]:
        raise LiveEvidenceError(f"the page says what the counts do not: {'; '.join(wrong)}")
    parts = [_head(r), _agreement(r), _questions(r), _trace(r), _limits(r), _definitions(r)]
    return "\n\n".join(_wrap(block) for part in parts for block in part.split("\n\n")) + "\n"


def _wrap(block: str) -> str:
    """A paragraph or list to the width of the repository's documents; tables, quotes, headings and code as
    they are."""
    if block.startswith(("|", "#", ">", "```", "<!--")):
        return block
    out: list[str] = []
    for line in block.split("\n"):
        if line.startswith("- ") or not out:
            out.append(line)
        else:
            out[-1] += " " + line.strip()
    options: dict[str, Any] = {"width": WIDTH, "break_long_words": False, "break_on_hyphens": False}
    whole = (re.sub(r"\[[^]]*]\([^)]*\)", lambda link: link[0].replace(" ", "\0"), line) for line in out)
    filled = (  # a link stays on one line
        textwrap.fill(line, subsequent_indent="  " if line.startswith("- ") else "", **options)
        for line in whole
    )
    return "\n".join(filled).replace("\0", " ")


def _head(r: Mapping[str, Any]) -> str:
    same, repeated, left_out = summary(r)
    return f"""<!-- Written by `rta liveruns` from results/live-evidence.json. Do not edit by hand. -->

# The live runs, next to FakeMeko

Every reported number of the study comes from FakeMeko, our local stand-in for Meko ([results](results.md)).
Arm C, the full system, also ran on **live Meko**: on the two tuning worlds. The two runs that
count began on 16 December 2026; the first live runs began on 15 December. This page
shows what those two runs say, and one of their decisions step by step.

**It is not a result of the study.** The cutoffs were fitted on these two worlds
([tuning results](tuning-results.md)), and one pair of runs counts for each. All of it was counted
after the runs, on 22 December.

- {same}
- {repeated}
- {left_out}
- [One live decision, step by step](#one-live-decision-step-by-step).

The numbers are in [`results/live-evidence.json`](results/live-evidence.json). A test checks that this page
says the same."""


def _agreement(r: Mapping[str, Any]) -> str:
    rows = r["agreement"]

    def line(name: str, n: str, of: str | None = None) -> list[str]:
        cells = [_of(a[n], a[of]) if of else f"{a[n]:,}" for a in rows]
        both = _of(total(rows, n), total(rows, of)) if of else f"{total(rows, n):,}"
        if of:
            both += f" ({_share(total(rows, n), total(rows, of))})"
        return [name, *cells, both]

    table = _table(
        ["", *(f"World {a['seed']}" for a in rows), "Together"],
        [
            line("**Events with the same action**", "same", "events"),
            line("Of them, events in an open case", "in_a_case_same", "in_a_case"),
            line("Case updates (the agents are asked) with the same action", "updates_same", "updates"),
            line("Case updates that accepted the same recalled patterns", "updates_same_patterns", "updates"),
            line("Case updates with at least one accepted pattern", "updates_with_a_pattern"),
            line("Case updates on which the model gave the same four risks", "updates_same_risks", "updates"),
        ],
    )
    events, updates = total(rows, "events"), total(rows, "updates")
    differences = [d for a in rows for d in a["differences"]]
    apart = max(abs(d["fake"][0] - d["live"][0]) for d in differences)
    kinds = pairs_of_actions(rows)
    listed = ", ".join(
        f"{n} {DONE[a]} on FakeMeko and {DONE[b]} live"
        for key, n in kinds.items()
        for a, b in [key.split("/")]
    )
    searches = sum(b["returned"]["searches"] for b in r["retrieval"])
    ranked = sum(b["rank"]["searches"] for b in r["retrieval"])
    first = sum(b["rank"]["live_first_is_accepted"] for b in r["retrieval"])
    chance = sum(b["rank"]["random_order_would_give"] for b in r["retrieval"])
    both, only_fake, only_live = (
        total(rows, "corroborated", k) for k in ("both", "only_fake", "only_live")
    )  # fmt: skip
    return f"""## The same action

{table}

Both runs are read at the fitted cutoff, {r["cutoff"]}. Most events are quiet: they open no case and are
allowed in both runs. So look at the case updates too.

**Is a difference Meko's or the model's?** The model was asked afresh in each run. On all {updates} case
updates it had the same input in both runs, and it still gave the same four risks on only
{total(rows, "updates_same_risks")}. To separate the two, we scored each run again with its own model answers
and the *other* run's memory evidence. **No action changed, on any of the {events:,} events, in either
direction.** So the {events - total(rows, "same")} different actions come from the model's answers, not from
Meko.

- The {events - total(rows, "same")} events: {listed}.
- They follow from {len(differences)} case updates. On each, the two scores lie on both sides of a cutoff
  (step-up from {STEP_UP_AT}, block from {r["cutoff"]}), at most {apart} points apart.

**What this does not show.**

- *Patterns.* Only three patterns are stored in a world, and a search returns up to three. Live Meko
  returned every stored pattern on all {searches} searches that could return one. Our code then checks each
  pattern the same way on both sides, so the accepted ones had to be equal. A search that has to choose is
  not tested here.
- *Ranking.* Where there was more than one pattern to rank, live Meko put an accepted one first on {first} of
  {ranked} searches and FakeMeko on all {ranked}. A random order would give {chance:.1f}. With three patterns
  this changes nothing. In a [larger library](pattern-library.md) the pattern that fits best could be
  pushed out of the answer.
- *Signals.* The two did return different signals. A case with the same steps was found through them on {both}
  case updates in both runs, on {only_fake} only on FakeMeko and on {only_live} only on live Meko. No action
  depended on those."""


def _questions(r: Mapping[str, Any]) -> str:
    live, fake, fresh = r["questions"]["live"], r["questions"]["fake"], r["fresh"]
    pattern, signal = fresh["minutes"]["new_pattern"], fresh["minutes"]["new_signal"]

    def of(rows: Sequence[Mapping[str, Any]], key: str, n: str, whole: str) -> str:
        return _of(total(rows, key, n), total(rows, key, whole))

    new = _table(
        ["What was new since the question was last asked", "In the answer", "Asked again after (median)",
         f"Within {SOON} minutes"],
        [
            ["A confirmed **pattern** (counted: repeated questions)",
             of(live, "new_pattern", "returned", "repeated"),
             f"{pattern['median']} minutes", str(pattern["within_5"])],
            ["A **signal** that belongs in the answer by Meko's own score (counted: one"
             " search and one signal)",
             _of(fresh["new_signal"]["returned"], fresh["new_signal"]["signals"]),
             f"{signal['median']} minutes", str(signal["within_5"])],
        ],
    )  # fmt: skip
    every = _table(
        ["A stored signal of another case holds every word of the question", "Live Meko returned one",
         "FakeMeko"],
        [
            ["All such questions", *(of(q, "every_word", "returned", "questions") for q in (live, fake))],
            ["Only questions asked for the first time",
             *(of(q, "every_word", "first_returned", "first") for q in (live, fake))],
        ],
    )  # fmt: skip
    seconds = r["seconds_to_next_search"]
    back = sorted({f"{s:.2f}" for q in live for s in q["every_word_scores"]})
    scores = r["pattern_scores"]

    def spread_of(name: str, key: str) -> list[str]:
        found, median = scores["live"][key], scores["fake"][key]["median"]
        numbers = [f"{found[k]:.2f}" for k in ("lowest", "median", "highest")]
        return [name, str(found["pairs"]), *numbers, f"{median:.2f}"]

    spread = _table(
        ["Search score of a pattern", "Different pairs", "Lowest", "Median", "Highest", "FakeMeko's median"],
        [
            spread_of("It holds every word of the question", "every_word"),
            spread_of("It does not", "not_every_word"),
        ],
    )
    asked = total(live, "every_word", "questions")
    in_place = _of(fresh["every_search"]["returned"], fresh["every_search"]["signals"])
    return f"""## Does live Meko return old answers?

Another ContextCon team reported on 19 December that Meko's search keeps returning the same memories for a
question it has already answered, even after a memory that answers it is added ({ISSUE}). Our decider often
asks the same question again: {_of(total(live, "repeated"), total(live, "searches"))} case updates searched
with a text that the run had used before. So we can count what came back.

{new}

**We saw no old answer.** Every new memory of which we can tell that it belonged in the answer was in it. For
a pattern this is simple: a world has three, and the search has a place for each. For a signal we use Meko's
own score. The same question and the same text always got the same score (within {fresh["score_spread"]}), so
another search tells us what a stored signal scores. New and old signals together, {in_place} cases in which
a signal belonged in the answer had it there.

*Two limits.* Most questions were asked again only after a longer time: {pattern["within_5"]} of the
{pattern["count"]} questions and {signal["within_5"]} of the {signal["count"]} cases came within
{SOON} minutes. So we cannot rule out answers that are kept for a few minutes. The issue's own steps wait
10 seconds or more. And we cannot judge a new signal whose text no other search with that
question returned. (The first search after a pattern was stored, with any question, came {min(seconds):.0f} to
{max(seconds):.0f} seconds later.)

**But one kind of memory was missing.** A stored signal that holds *every word* of the question should fit it
best. FakeMeko always returned one. Live Meko almost never did:

{every}

An old answer does not explain this. It also happened to questions asked for the first time, and on
{_of(total(live, "every_word", "newer_in_answer"), asked)} questions the answer held a signal that was stored
*after* the one it left out. On {total(live, "every_word", "full_answers")} of the {asked}, other cases'
signals took every place, so the case's own signals did not push it out.

The scores suggest why. Counted by single pairs of a question and a signal, live Meko returned
{of(live, "nearly_pairs", "returned", "pairs")} signals that hold at least 90% of the words but not all, and
{of(live, "pairs", "returned", "pairs")} that hold every word, with a score of {" or ".join(back)}. The
patterns show it best. There are at most three, so all of them come back, also those that score low:

{spread}

At each of the {scores["live"]["lengths"]} question lengths that have both kinds, live Meko's median is
lower for the patterns that hold every word. On FakeMeko it is higher at each.

**What we think, and what we do not know.** Live Meko seems to score a memory much lower when it holds every
word of the question. This would fit the issue: its new memory contained the exact question, and for a
question in other words it ranked first. We do not know what Meko does inside, and these runs did not
test it on purpose: this is a count over runs that were made for something else.
[A direct test](search-probe.md) on 24 December, with made-up memories, showed the effect: a memory with
every word of the question got about half its score, for 3 of 3 questions, and one more word that no memory
holds put it first again.

The issue also says that `selflearning_verify` always reports `no_change`. No arm of our study calls that
tool, and no decision depends on it. Only our opt-in explanation of [retrieval gaps](retrieval-gaps.md) shows
its verdict. The one verdict that we recorded, on 8 December, was `improved`, for a score that went from
0.3999 to 0.4 ([recorded reply](../spikes/meko/out/09_promoted_and_verify.json)).

**What it means for our system.** Live Meko almost always left out the signals that name
everything the current case shows. Signals that name nearly the same came back instead. Our code uses a
recalled signal only as a pointer to another case, and checks that case's steps itself. In these two worlds
this was enough: with FakeMeko's evidence instead, no action changes. We found this after the freeze, so the
frozen system still asks its questions in the same way."""


def _clock(ts: str) -> str:
    return ts[11:16]


def _day(ts: str) -> str:
    day = datetime.fromisoformat(ts)
    return f"{day.day} {day:%B}"


def _minutes(steps: Sequence[Mapping[str, Any]]) -> list[int]:
    at = [datetime.fromisoformat(s["ts"]) for s in steps]
    return [round((t - at[0]).total_seconds() / 60) for t in at]


def _trace(r: Mapping[str, Any]) -> str:
    t = r["trace"]
    first, last = t["updates"]
    accepted = [m["pattern"] for m in last["memories"] if m["datapack"] == "patterns" and m["accepted"]]
    known = {p["pattern"]: p["steps"] for p in t["patterns"]}
    columns = [t["steps"], *(known[p] for p in sorted(accepted))]
    times = [_minutes(c) for c in columns]
    steps = _table(
        ["Step", "What happened", "This case", *(p for p in sorted(accepted))],
        [
            [str(i + 1), f"{s['channel']}: {'; '.join(s['signals'])}",
             *(f"after {m[i]} min" if i else "start" for m in times)]
            for i, s in enumerate(t["steps"])
        ],
    )  # fmt: skip
    before, after = ({a["channel"]: a for a in u["agents"]} for u in (first, last))
    raised = next(c for c in before if c in after and after[c]["risk"] > before[c]["risk"])
    outcome = t["outcome"]
    changed = [e for p in r["points"] for e in p["recalled"]]
    identifier = sum(len(p["identifier"]) for p in r["points"])
    needed = t["needed"]
    return f"""## One live decision, step by step

World {t["seed"]}, {t["case_id"]}: one customer, on {_day(first["ts"])} of the simulated month. We chose a
case in which our code accepted patterns that live Meko returned, and no exact identifier (device, payee,
caller number or hosting address) matched. Meko's memory ids are replaced by labels (M1, M2, …). The ids of
the customer, the datapacks, the conversation and the logged turn are left out. Scores are rounded.

### {_clock(first["ts"])}, {EVENTS[first["event_type"]]}: {ACTION[first["action"]]}

{_asked(first)}

{_returned(first, needed)}

**The agents.** {_risks(first)}

> **{raised} agent, risk {before[raised]["risk"]}:** {before[raised]["rationale"]}

**The decision.** Score {first["score"]}, below the cutoff of {r["cutoff"]}: **{ACTION[first["action"]]}**.
Code accepted none of the memories, so they added nothing.

### {_clock(last["ts"])}, {EVENTS[last["event_type"]]}: {ACTION[last["action"]]}

{_asked(last)}

{_returned(last, needed)}

The new payee is the fourth step. Now the case follows two confirmed attacks on other customers, step by step:

{steps}

**The agents.** {_risks(last)} The model is told which patterns the code has accepted, never the raw search
results.

{_quotes(last)}

**The decision.** Score {last["score"]}: **{ACTION[last["action"]]}**. On FakeMeko the same two patterns were
accepted, the score was {last["fake"]["score"]} and the action the same.

### What the recalled memory did here

- The {raised} agent looked at the same event both times. Its risk went from {before[raised]["risk"]} to
  {after[raised]["risk"]}, and its text names the two accepted patterns.
- The points for the memories did not decide it: with the same risks and without them the score is
  {last["without_points"][0]}, still a {ACTION[last["without_points"][1]]}. How the model would have
  answered without the patterns, this run cannot say.
- Live Meko ranked the pattern that does not fit first, and the two that fit last. Both hold every word of the
  question ([see above](#does-live-meko-return-old-answers)). The search score decides nothing here; the
  code's check of the steps does.

**The evaluator's view** (the detector never sees it): a returning attack of wave
{outcome["wave"]}. In the data the cash-out follows at {_clock(outcome["completed_at"])}, after the block.

### How often the memories decided

Over the {total(r["points"], "updates")} case updates of the two live runs (attacks of wave 3 left out), with
the model's answers held, we took away one kind of points at a time:

- Without the points for **recalled memories**, one action changes, and **that one was a mistake**: a genuine
  customer was blocked at {changed[0]["scores"][1]}, and would have been stepped up at
  {changed[0]["scores"][0]}.
- Without the points for an **exact identifier** of a confirmed attack, {identifier} actions change, each
  from a block to a step-up, and each on an attack. Our code matches identifiers itself; they are
  never stored in Meko.
- There was no update on which either kind alone was enough, so this count hides none.

So the points for exact identifiers decided far more here than those for recalled memories. What a recalled
pattern adds through the model's own answer is not counted."""


def _asked(update: Mapping[str, Any]) -> str:
    return (
        f"**The question**, sent to both datapacks (up to {update['limit']} signals and 3 patterns):\n\n"
        f"> {update['question']}"
    )


def _returned(update: Mapping[str, Any], needed: Mapping[str, int]) -> str:
    rows = []
    signals = [m for m in update["memories"] if m["datapack"] == "signals"]
    for accepted in (False, True):
        if alike := [m for m in signals if m["accepted"] is accepted]:
            texts = list(dict.fromkeys(m["text"] for m in alike))
            what = f"signal: *{texts[0]}*"
            if len(texts) > 1:
                what += f" (the row also covers {len(texts) - 1} slightly different texts)"
            verdict = "**accepted**: that case went through the same steps" if accepted else "rejected"
            rows.append([_labels(alike), _range([m["score"] for m in alike]), what, verdict])
    for m in update["memories"]:
        if m["datapack"] == "patterns":
            steps = f"{m['steps_matched']} steps in {m['channels_matched']} channels match"
            found = steps if m["steps_matched"] else "no step matches"
            verdict = f"{'**accepted**' if m['accepted'] else 'rejected'}: {found}"
            rows.append(
                [m["memory"], f"{m['score']:.2f}", f"**{m['pattern']}**, a confirmed attack", verdict]
            )
    table = _table(["Memory", "Score", "What Meko returned", "Our code's verdict"], rows)
    return (
        f"{table}\n\nA pattern counts from {needed['steps']} matching steps in {needed['channels']} channels,"
        " in order and in time. A signal counts when the case it points to went through the same steps."
    )


def _labels(memories: Sequence[Mapping[str, Any]]) -> str:
    """ "M1-M3, M7"."""
    numbers = sorted(int(m["memory"][1:]) for m in memories)
    runs: list[list[int]] = []
    for n in numbers:
        if runs and n == runs[-1][-1] + 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    return ", ".join(f"M{run[0]}" if len(run) == 1 else f"M{run[0]}-M{run[-1]}" for run in runs)


def _range(scores: Sequence[float]) -> str:
    low, high = f"{min(scores):.2f}", f"{max(scores):.2f}"
    return low if low == high else f"{low}-{high}"


def _risks(update: Mapping[str, Any]) -> str:
    named = [f"{a['channel']} {a['risk']}" for a in update["agents"]]
    return f"Risks from the model: {', '.join(named)}. The other channels saw nothing."


def _quotes(update: Mapping[str, Any]) -> str:
    return "\n>\n".join(
        f"> **{a['channel']} agent, risk {a['risk']}:** {a['rationale']}" for a in update["agents"]
    )


def _limits(r: Mapping[str, Any]) -> str:
    return f"""## Limits

- Two worlds with one counted live run each, and both were used to fit the cutoffs. An earlier live run of
  each world was replaced ([tuning results](tuning-results.md)) and is not counted here. The live
  replication on three reported worlds is planned for January 2027 ([plan](live-january.md)).
- The FakeMeko runs beside them are replays from their own stored model answers, not from the live runs'. No
  model was asked for this page.
- The runs recorded the default cutoff, {r["runs"][0]["recorded_cutoff"]}. Their actions are read
  again at the fitted one from the saved scores; nothing else in a run depends on the cutoff.
- The separation of Meko and model holds the model's answers fixed. It covers the recalled evidence in the
  score. The text of a stored signal names what the model cited, so it can differ between the runs.
- The case above was chosen by hand to show recalled patterns at work. It is an example, not a rate."""


def _definitions(r: Mapping[str, Any]) -> str:
    live, fake = r["questions"]["live"], r["questions"]["fake"]
    runs = "\n".join(f"- World {x['seed']}: live `{x['live']}`, FakeMeko `{x['fake']}`" for x in r["runs"])
    return f"""## How it is counted

Code: [`rta/eval/live_evidence.py`](../rta/eval/live_evidence.py), with the exact definitions at its top. It
reads the saved runs, which are not in Git, and calls neither Meko nor a model:

```
uv run rta liveruns --data data/generated
```

{runs}

- **Question:** the text of a search. It is **repeated** when an earlier case update of the run searched with
  the same text. {total(live, "repeated_with_another_limit")} of the {total(live, "repeated")} asked for
  another number of signals (3 or 10) than the time before. A trace does not hold the text, so the detector's
  own code builds it again from the world's events. The run is refused unless that
  code then gives the trace's verdict on every recalled memory.
- **Stored since:** stored after the previous search with that text and before this one.
- **Belongs in the answer:** other searches with the same question returned a signal with the same text, and
  its score there (the median) is above the lowest score in this answer by more than {MARGIN}. A smaller
  difference is a tie and decides nothing. Only answers whose places are all taken by other cases' signals
  are counted.
- **Another case:** a trace leaves out the hits that belong to the case itself, so these are not counted.
- **Any new signal:** of the {total(live, "new_signal", "repeated")} repeated questions with a new signal of
  another case, {total(live, "new_signal", "returned")} brought at least one on live Meko and
  {total(fake, "new_signal", "returned")} on FakeMeko. This cannot show an old answer, because most new
  signals fit the question less well than older ones.
- **Every word:** each word of the question is somewhere in the memory's text. A word is a run of letters and
  digits, with inner hyphens, dots or underscores."""
