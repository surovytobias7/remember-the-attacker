"""The block of a page that shows a published live run (``rta publish``), built from its results file alone
(``rta.detect.publish_live``): the sentence that the page allows, with the run's numbers, what the run calls
INCOMPLETE, and FakeMeko's numbers beside the live ones.

A page has two marked places, both HTML comments that nobody sees:

- ``live-status`` inside the sentence that says the run has not happened. It becomes the date;
- ``live-result``, empty until a run is published. It gets the section "The live result".

The text must be true whatever the run showed. So every "came back", "caught" and "rejected" is counted here,
and a worse number is said the same way as a better one.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from rta.detect.publish_live import EARLIER, LIBRARY, SHOWCASE, TWO, WITHOUT_DATAPACKS, Refused
from rta.detect.second_live import (
    ACCEPTED,
    FIRST,
    NEITHER,
    ONE,
    OWN,
    REBUILD,
    SECOND,
    THIRD,
    THIS,
    TODAY,
    WITHOUT,
)

HEADING = "## The live result"
_STATUS = re.compile(r"(<!-- live-status -->)(.*?)(<!-- /live-status -->)", re.DOTALL)
_RESULT = re.compile(r"(<!-- live-result[^>]*-->\n)(.*?)(<!-- /live-result -->)", re.DOTALL)
_NUMBERS = ("no", "one", "two", "three", "four", "five", "six")


def filled(page: str, public: Mapping[str, Any]) -> tuple[str, str]:
    """The page with the run's date and its block, and the block alone."""
    block = f"\n{block_of(public)}\n"
    for name, places in (("live-status", _STATUS.findall(page)), ("live-result", _RESULT.findall(page))):
        if len(places) != 1:
            raise Refused(f"the page needs one place marked {name}, and has {len(places)}")
    status = status_of(public)
    page = _STATUS.sub(lambda m: m[1] + status + m[3], page)
    return _RESULT.sub(lambda m: m[1] + block + m[3], page), block


def status_of(public: Mapping[str, Any]) -> str:
    """What replaces "has not run": the words around it are the page's."""
    ran = f"ran on {here(public)} on {day(public)} ([the live result](#the-live-result))"
    return ran if public["kind"] == LIBRARY else f"{ran}. Every other number"


def here(public: Mapping[str, Any]) -> str:
    return "FakeMeko (a rehearsal)" if public["rehearsal"] else "live Meko"


def day(public: Mapping[str, Any]) -> str:
    started = datetime.fromisoformat(public["started"])
    return f"{started.day} {started:%B %Y}"


def block_of(public: Mapping[str, Any]) -> str:
    kind = public["kind"]
    parts = [HEADING]
    if public["rehearsal"]:
        parts.append(
            "**REHEARSAL. This is a dry run on FakeMeko, not a run on live Meko.** It only shows how the"
            " block of a live run would look."
        )
    parts += {SHOWCASE: _showcase, TWO: _two, LIBRARY: _library}[kind](public)
    parts.append(_incomplete(public["incomplete"]))
    took = f"It took {_n(public['minutes'], 'minute')}."
    earlier = {
        WITHOUT_DATAPACKS: " An earlier start got no new datapacks from Meko and spent nothing.",
        EARLIER: " It was not the first start of this run.",
    }.get(public["earlier_start"], "")
    name = f"{kind}-live.json"
    source = f"`{name}`" if public["rehearsal"] else f"[`results/{name}`](results/{name})"
    parts.append(f"{took}{earlier} Every number of this section is from {source}.")
    return "\n\n".join(parts)


def _n(count: int, thing: str, things: str | None = None) -> str:
    return f"{count:,} {thing if count == 1 else things or thing + 's'}"


def _was(count: int) -> str:
    return "was" if count == 1 else "were"


def _word(count: int) -> str:
    return _NUMBERS[count] if count < len(_NUMBERS) else str(count)


def _table(head: Iterable[str], rows: Iterable[Iterable[Any]]) -> str:
    head = list(head)
    cells = [head, ["---"] * len(head), *rows]
    return "\n".join("| " + " | ".join(map(_cell, row)) + " |" for row in cells)


def _cell(value: Any) -> str:
    return f"{value:,}" if type(value) is int else str(value)


def _listed(names: Iterable[str]) -> str:
    names = list(names)
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _incomplete(lines: list[str]) -> str:
    if not lines:
        return "The run calls nothing of it incomplete."
    return "\n".join(
        ["**INCOMPLETE, in the run's own words.** This is missing from the run or went wrong in it, and"
         " nothing above claims it:", "", *(f"- {line}" for line in lines)]
    )  # fmt: skip


def _against(ours: int, fake: int, thing: str) -> str:
    """How a count compares with FakeMeko's, the same way in both directions."""
    if ours == fake:
        return f"as many {thing}s as on FakeMeko"
    return f"{_n(abs(ours - fake), thing)} {'fewer' if ours < fake else 'more'} than on FakeMeko"


# ----- the showcase -----------------------------------------------------------------------------------

_STORED = {
    "decision_turns": "Decision turns stored",
    "memories_written": "Memories stored",
    "case_files": "Case files stored as artifacts",
    "playbooks_indexed": "Playbooks indexed in the knowledge base",
    "pattern_cards_indexed": "Pattern cards indexed in the knowledge base",
    "token_records": "Token-usage records taken (0 tokens each: rules agents call no model)",
}
_SEEN = {
    "updates_with_a_playbook_from_meko": "Case updates explained by a playbook that Meko returned",
    "updates_whose_search_returned_the_card": "Case updates whose own search returned the card that they"
    " name",
    "gap_searches_found_in_the_search_log": "Searches of cases with a retrieval gap, found in Meko's"
    " search log",
    "gaps_a_confirmation_changed": "Gaps that a later confirmation changed",
}


def _showcase(public: Mapping[str, Any]) -> list[str]:
    stored, fake, seen = public["stored"], public["fakemeko"], public["seen"]
    books, cards = stored["playbooks_indexed"], stored["pattern_cards_indexed"]
    all_books = fake["stored"]["playbooks_indexed"]
    playbooks = _word(all_books) if books == all_books else f"{books} of {_word(all_books)}"
    other, events = public["decided_otherwise"], public["events"]
    where = here(public)
    said = (
        f"> On {day(public)} one development world (105) ran on {where} with rules agents:"
        f" {_n(stored['decision_turns'], 'decision turn')},"
        f" {_n(stored['memories_written'], 'memory', 'memories')}, {_n(stored['case_files'], 'case file')}"
        f" stored as artifacts, {playbooks} playbooks and {_n(cards, 'pattern card')} indexed in the"
        f" knowledge base. {other:,} of its {events:,} events {_was(other)} decided otherwise than in the"
        " same run on FakeMeko. It is a demonstration on one development world, not a result."
    )
    names = {**_STORED, **{key: name for key, name in _SEEN.items() if key in seen}}
    ours, theirs = {**stored, **seen}, {**fake["stored"], **fake["seen"]}
    head = _head(public)
    parts = [said, *_database(public["database"], events)]
    parts.append(_table(["World 105, the whole month", *head], ((name, ours[key], theirs[key])
                                                                for key, name in names.items())))  # fmt: skip
    if short := public["turns_shortened"]:
        parts.append(f"{_n(short, 'decision turn')} {_was(short)} shortened for the length.")
    return [*parts, *_stopped(public, head)]


def _head(public: Mapping[str, Any]) -> list[str]:
    return ["This rehearsal" if public["rehearsal"] else "Live Meko", "FakeMeko"]


def _database(database: Mapping[str, Any] | None, events: int) -> list[str]:
    """The page's sentence on the event store. Of one that stopped nothing may be said but its line below."""
    if database is None or database["stopped"]:
        return []
    amp = database["database"] == "amp"
    where = "Meko's PostgreSQL (AMP)" if amp else "PostgreSQL"
    answered = database["events_answered"]
    of = f"all {events:,}" if answered == events else f"{answered:,} of {events:,}"
    return [
        f"> The same run kept its events, {_n(database['patterns'], 'confirmed pattern')},"
        f" {_n(database['cases'], 'case')} and {_n(database['decisions'], 'decision')} in {where}. SQL there"
        f" answered the exact joins of {of} events, for {database['answered_otherwise']:,} of them otherwise"
        " than the code in process does."
    ]


def _stopped(public: Mapping[str, Any], head: list[str]) -> list[str]:
    ours = {row["case_id"]: row for row in public["look_at"]}
    fake = {row["case_id"]: row for row in public["fakemeko"]["look_at"]}

    def cell(row: Mapping[str, Any] | None) -> str:
        return "not one of them" if row is None else f"{row['action']} at {row['score']}"

    def whose(row: Mapping[str, Any]) -> str:
        return f"attack {row['attack']}" if row["attack"] else "**a genuine customer**"

    rows = [
        (f"`{case}`, {whose(ours.get(case) or fake[case])}", cell(ours.get(case)), cell(fake.get(case)))
        for case in sorted({*ours, *fake})
    ]
    wrong = sum(row["attack"] is None for row in ours.values())
    missing = [f"`{case}`" for case in fake if case not in ours]
    text = [
        "Cases of waves 1 and 2 that were held or blocked on a recalled pattern alone, without an exact"
        " identifier or another case:",
        _table(["Case", *head], rows),
    ]
    if missing:
        text.append(
            f"{_listed(missing)} {'was' if len(missing) == 1 else 'were'} stopped this way on FakeMeko and"
            f" not on {here(public)}: the pattern may not have come back, or something else counted too. The"
            " run's file does not say which."
        )
    if wrong:
        text.append(f"{_n(wrong, 'genuine customer')} {_was(wrong)} stopped wrongly this way.")
    text.append(
        "World 105 was chosen because it shows a recalled pattern that counted. In the study most extra"
        " catches had an exact identifier instead ([counted"
        " here](results.md#what-memory-evidence-the-catches-had-description-no-test))."
    )
    return text


# ----- two detectors ----------------------------------------------------------------------------------


def _two(public: Mapping[str, Any]) -> list[str]:
    campaigns, flagged = public["campaigns"], public["genuine_flagged"]
    genuine, all_of = public["genuine_customers"], len(campaigns)
    caught = {row: sum(c[row] is not None for c in campaigns) for row in flagged}
    where = here(public)
    said = (
        f"> On {day(public)} two detectors ran on {where} on one development world, with rules agents. The"
        f" first learned {_word(public['returned']['patterns_confirmed'])} attacks from the analysts'"
        " confirmations. The second started empty and shared only two Meko datapacks and a signing key with"
        f" it. It caught {caught[THIS]} of {all_of} returning attackers before the harm; on FakeMeko"
        f" {caught[REBUILD]}, and offline {caught[WITHOUT]} without Meko and {caught[TODAY]} with Meko but"
        f" without the signed patterns. It flagged {flagged[THIS]} of {genuine} genuine customers."
        f" {_forged(public['planted'])} Exploratory, one development world: not a result of the study."
    )
    row_here = "**(b) in this rehearsal**" if public["rehearsal"] else "**(b) on live Meko**"
    rows = {
        "one detector that ran all the time": ONE,
        "(a) detector 2 without Meko": WITHOUT,
        "(c) with Meko, no rebuild": TODAY,
        "(b) with Meko and the rebuild, on FakeMeko": REBUILD,
        row_here: THIS,
    }
    compared = _table(
        [
            "World 100, all rows but the last offline or on FakeMeko",
            f"Caught of {all_of}",
            f"Genuine flagged of {genuine}",
        ],
        ((name, caught[row], flagged[row]) for name, row in rows.items()),
    )
    verdict = (
        f"Detector 2 caught {_against(caught[THIS], caught[REBUILD], 'attacker')} and flagged"
        f" {_against(flagged[THIS], flagged[REBUILD], 'genuine customer')}."
    )
    return [said, compared, verdict, *_catches(public), *_returned(public), *_planted(public)]


def _forged(planted: Mapping[str, Any]) -> str:
    """The sentence's part on the planted pattern, for each way it can end."""
    if "error" in planted:
        return "Of a pattern planted without a signature nothing is said: that part ended early."
    back, searches, accepted = _times(planted)
    if not back:
        return (
            f"A pattern planted without a signature never came back in {searches} searches, so this run does"
            " not show that it is rejected."
        )
    came = f"A pattern planted without a signature came back in {back} of {searches} searches and was"
    if accepted:
        return f"{came} **accepted in {accepted} of them**, which must never happen."
    return f"{came} rejected each time."


def _times(planted: Mapping[str, Any]) -> tuple[int, int, int]:
    """In how many searches the planted pattern came back, of how many, and how often it was accepted:
    detector 3's own searches and the one after them, with a place for every pattern."""
    last = [row["verdict"] for row in planted["last_search"] if row["planted"]]
    accepted = planted["verdicts"].get(ACCEPTED, 0) + (ACCEPTED in last)
    return planted["came_back"] + bool(last), planted["searches"] + 1, accepted


def _catches(public: Mapping[str, Any]) -> list[str]:
    catches = {catch["campaign_id"]: catch for catch in public["catches"]}
    rows, notes = [], []
    for campaign in public["campaigns"]:
        name = campaign["campaign_id"]
        catch = catches.get(name)
        ours = f"**caught**: {catch['action']} at {catch['score']}" if catch else "missed"
        rows.append((f"{name} ({campaign['playbook']})", ours, "caught" if campaign[REBUILD] else "missed"))
        if catch:
            notes.append(_note(catch, public["run_id"]))
    text = [_table(["Returning attack", *_head(public)], rows)]
    if notes:
        text.append("\n".join(["What each catch rests on:", "", *notes]))
    return text


def _note(catch: Mapping[str, Any], run_id: str) -> str:
    scores = catch["scores"]
    start = (
        f"- **{catch['campaign_id']}**, `{catch['event_id']}` of `{catch['case_id']}`, scores"
        f" {catch['score']}; offline {scores[TODAY]} without the signed patterns and {scores[WITHOUT]}"
        " without Meko."
    )
    if not catch["brought_by"]:
        return f"{start} No recalled pattern counts in it."
    who = [
        f"`{one['confirmation']}`, signed by {'detector 1' if one['signed_by'] == run_id else 'another run'}"
        f" (memory `{one['memory_id']}`)"
        for one in catch["brought_by"]
    ]
    return f"{start} It counts the pattern of {_listed(who)}."


def _reasons(counts: Mapping[str, int]) -> str:
    return ", ".join(f"{n:,} {reason}" for reason, n in counts.items()) or "none"


def _returned(public: Mapping[str, Any]) -> list[str]:
    ours, fake = public["returned"], public["returned_on_fakemeko"]

    def rows(name: str, value: Any) -> tuple[str, Any, Any]:
        return name, value(ours), value(fake)

    def accepted(back: Mapping[str, Any]) -> int:
        return sum(
            row["confirmation"] is not None and row["rejected"] is None
            for row in back["first_search_of_patterns"]
        )

    def of_searches(key: str) -> Any:
        return lambda back: f"{back[key]:,} of {back['pattern_searches']:,}"

    every = _word(ours["patterns_confirmed"])
    table = _table(
        ["What Meko gave detector 2, which never stored a pattern", *_head(public)],
        [
            rows("Its first signal search: signals of detector 1",
                 lambda back: back["first_search_of_signals"].get(FIRST, 0)),
            rows("Its first pattern search: signed patterns that code accepted", accepted),
            rows(f"Pattern searches with all {every} signed patterns", of_searches("with_every_pattern")),
            rows("Pattern searches with none of them", of_searches("with_none")),
            rows("Patterns that code rejected", lambda back: _reasons(back["rejected"])),
            rows("Signals in all searches: of detector 1, its own, of neither",
                 lambda back: ", ".join(f"{back['signals'].get(who, 0):,}" for who in (FIRST, OWN, NEITHER))),
        ],
    )  # fmt: skip
    changed, events = public["decided_otherwise"], public["events"]
    names = {FIRST: "detector 1", SECOND: "detector 2", THIRD: "detector 3"}
    otherwise = _listed(f"{changed[who]:,} of {events[who]:,} by {names[who]}" for who in events)
    return [table, f"Events decided otherwise than in the same run on FakeMeko: {otherwise}."]


def _planted(public: Mapping[str, Any]) -> list[str]:
    planted, fake = public["planted"], public["planted_on_fakemeko"]
    if "error" in planted:
        return ["**The planted pattern:** a Meko call failed in this part, so it shows nothing."]
    last = [row for row in planted["last_search"] if not row["planted"]]
    good = sum(row["verdict"] == ACCEPTED for row in last)
    (back, searches, _), (fake_back, fake_searches, _) = _times(planted), _times(fake)
    reasons = dict(planted["verdicts"])
    for row in planted["last_search"]:
        if row["planted"]:
            reasons[row["verdict"]] = reasons.get(row["verdict"], 0) + 1
    came = f"it came back in {back} of {searches} searches (FakeMeko: {fake_back} of {fake_searches})"
    why = f", and code said: {_reasons(reasons)}" if back else ""
    beside = (
        f" In the last search, with five places, code accepted {good} of the {len(last)} other memories that"
        " came back."
    )
    flagged = "**is flagged**" if planted["flagged"] else "is not flagged"
    return [
        f"**The planted pattern:** {came}{why}.{beside} The genuine customer it was aimed at,"
        f" {planted['customer']}, scores {planted['score']} and {flagged} (FakeMeko: {fake['score']}). Had"
        f" one of our detectors signed it, the score would be {planted['score_if_signed']} (offline)."
    ]


# ----- the pattern library ----------------------------------------------------------------------------


def _library(public: Mapping[str, Any]) -> list[str]:
    ours, fake, asked = public["this_run"], public["fakemeko"], public["asked"]
    library, answers, updates = public["library"], public["answers"], public["updates"]
    top, top_fake = ours["hit_at_3"], fake["hit_at_3"]
    where = here(public)
    said = (
        f"> On {day(public)} the {library['patterns']} confirmed patterns of 20 development worlds were"
        f" stored in one datapack on {where}. For {_of(top['updates'])} case updates ({_of(top['cases'])}"
        " cases) one of the three patterns it returned was one that code accepts. On FakeMeko it was"
        f" {top_fake['updates']['found']} ({top_fake['cases']['found']} cases); three patterns drawn at"
        f" random would do it for {round(ours['random_pick'])}. The {library['patterns']} patterns have"
        f" {library['different_texts']} different texts. Exploratory, on development worlds: not a result of"
        " the study."
    )
    rows: list[tuple[Any, ...]] = [
        (f"{name}, {unit}", _of(ours[key][unit]), _of(fake[key][unit]))
        for name, key in (
            ("Top 3 holds an accepted pattern", "hit_at_3"),
            ("Top 3 holds the own crew's accepted pattern", "own_crew"),
            ("First accepted one has the same playbook", "right_playbook"),
        )
        for unit in ("updates", "cases")
    ]
    rows += [
        (f"First accepted one at rank {rank}, updates", ours["rank"][rank], fake["rank"][rank])
        for rank in ours["rank"]
    ]
    rows.append(("Three at random would do, updates", ours["random_pick"], fake["random_pick"]))
    found = _against(top["updates"]["found"], top_fake["updates"]["found"], "update")

    def shared(key: str) -> str:
        return _listed(f"{n} of three for {answers[key][n]}" for n in ("3", "2", "1", "0"))

    lines = [
        f"- The top 3 held an accepted pattern for {found}. With all 224 updates answered, FakeMeko's own"
        " count moves between 211 and 219 with the order of writing alone, so a difference of a few updates"
        " says nothing.",
        f"- {asked['answered']} of {asked['texts']} different queries were answered, for"
        f" {_of_updates(updates)}. Both columns count only these updates.",
        f"- {_n(answers['fewer_than_three'], 'query', 'queries')} got fewer than three patterns, and"
        f" {_n(answers['hits_outside_the_library'], 'hit')} {_was(answers['hits_outside_the_library'])} no"
        " pattern of the library.",
        f"- Patterns shared with FakeMeko's answer: {shared('same_patterns_as_fakemeko')} queries. By text,"
        f" as patterns with the same text can change places: {shared('same_texts_as_fakemeko')}.",
        f"- Asked once more at the end, {answers['repeats_the_same']} of {asked['repeated']} queries got the"
        f" same answer, and {answers['repeats_the_same_in_any_order']} the same patterns in any order.",
    ]
    return [said, _table(["The case updates that were answered", *_head(public)], rows), "\n".join(lines)]


def _of(count: Mapping[str, int]) -> str:
    return f"{count['found']} of {count['of']}"


def _of_updates(updates: Mapping[str, int]) -> str:
    return f"{updates['covered']} of the {updates['of']} updates"
