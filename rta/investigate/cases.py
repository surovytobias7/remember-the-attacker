"""The cases in an answer beside the cases in code's own list (question 5, ``rta.investigate.touched``).

**What is compared,** written before the question was asked (also in docs/protocol-changes/, "question 5").
Code's list is the review list (``rta.detect.exchange_review``). Its *direct* cases are those in which the
withdrawn pattern itself counted, or may have. Its *indirect* cases are those in which only a pattern counted
that was derived from it; code names them for a look and no more.

- A case is the same if its id is the same, letter for letter.
- The advice is the same if both chose the same one of the six actions in :data:`ACTIONS`.
- A direct case that the answer does not name is missed. A case that only the answer names is one too many.
- An indirect case may be left out. If the answer names it, "look again" and "keep" are the same advice as
  code's: neither changes anything.
- A case that the answer names more than once has the same advice only if each of its advices agrees.

The result is ``same`` if nothing is missed, too many or advised otherwise; ``incomplete`` if cases are missed
and the rest is the same; and ``different`` in every other case. Beside it stands in how many of the decisions
that code names the investigator looked at all.

It compares two readings of the same unsigned turns. Where they differ, a person has to look which is right.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from rta.detect.exchange_review import KEEP, LOOK, LOWER, NOTHING, PROOF, RELEASE, Look, Outcome, Review

# What an answer can advise, in the words that the model gets, and the review list's word for it.
ACTIONS: Mapping[str, tuple[str, str]] = {
    "keep": (KEEP, "the action stays, because it stands without the lesson"),
    "look_again": (LOOK, "the memory does not say what is left without the lesson, so a person has to look"),
    "lower_to_hold": (LOWER, "from a block to a hold"),
    "nothing_to_undo": (NOTHING, "the customer was not stopped"),
    "release": (RELEASE, "let the customer go on"),
    "release_with_proof": (PROOF, "let the customer go on, but ask for one more proof"),
}
_NAMES = {words: name for name, (words, _) in ACTIONS.items()}

SAME, INCOMPLETE, DIFFERENT = "same", "incomplete", "different"
AGREES, OTHER_ADVICE, MISSED, TOO_MANY = "agrees", "other_advice", "missed", "too_many"
SEVERAL = "several"  # the answer names the case more than once, with different advice

FOUND = {
    AGREES: "both name it, with the same advice",
    OTHER_ADVICE: "both name it, but with OTHER ADVICE",
    MISSED: "ONLY CODE names it: the answer leaves it out",
    TOO_MANY: "ONLY THE ANSWER names it: code's list does not",
}
NOTHING_CHANGES = "both name it, and neither changes anything"  # an indirect case, which only has to be seen
RESULT = {
    SAME: "THE SAME as code's list",
    INCOMPLETE: "INCOMPLETE: the answer leaves out cases that code's list names",
    DIFFERENT: "NOT THE SAME as code's list",
}
NO_LIST = "Code could not make its own list, so nothing says whether the cases are complete."
NO_PROOF = "Code's list is a fixed rule over turns that nobody signed: no proof either."


def listed(found: Review) -> dict[str, Any]:
    """Code's list as a session keeps it, without the customers."""
    return {
        "bank": found.bank,
        "turns": found.turns,
        "unread": found.unread,
        "cases": [
            {
                "case": row.case_id, "advice": _NAMES[row.advice], "event": row.shown.event_id,
                "then": _said(row.shown.then), "without": _said(row.shown.without),
                "decisions": [look.event_id for look in row.looks], "unsaid": _unsaid(row.looks),
            }
            for row in found.rows
        ],
        "indirect": [
            {"case": row.case_id, "decisions": [look.event_id for look in row.looks]}
            for row in found.indirect
        ],
    }  # fmt: skip


def _said(outcome: Outcome | None) -> dict[str, Any] | None:
    return None if outcome is None else {"action": outcome.action, "score": outcome.score}


def _unsaid(looks: Sequence[Look]) -> str:
    return next((look.unsaid for look in looks if look.unsaid), "")


def compare(session: Mapping[str, Any]) -> dict[str, Any] | None:
    """The comparison of the module docstring, or None if there is no list to compare with."""
    code = session["code_list"]
    if code is None:
        return None
    given: dict[str, set[str]] = {}
    for row in (session["answer"] or {"cases": []})["cases"]:
        given.setdefault(row["case"], set()).add(row["advice"])
    items = [item for lookup in session["lookups"] for item in lookup["items"]]
    came = {i for item in items for i in item["cite"]}
    opened = {item["id"] for item in items if item["kind"] == "decision"}
    direct = {row["case"]: row for row in code["cases"]}
    indirect = {row["case"]: row for row in code["indirect"]}
    rows = []
    for case in dict.fromkeys([*direct, *given]):
        row = direct.get(case) or indirect.get(case)
        advised = given.get(case, set())
        says = None if not advised else next(iter(advised)) if len(advised) == 1 else SEVERAL
        wants = None if row is None else row.get("advice", "look_again")
        agrees = advised <= ({"look_again", "keep"} if case in indirect else {wants})
        events = row["decisions"] if row else []
        rows.append(
            {
                "case": case, "code": wants, "answer": says, "indirect": case in indirect,
                "found": TOO_MANY if row is None else MISSED if says is None
                else AGREES if agrees else OTHER_ADVICE,
                "came_back": case in came, "decisions": len(events), "opened": len(opened & {*events}),
            }
        )  # fmt: skip
    found = {row["found"] for row in rows}
    result = SAME if found <= {AGREES} else INCOMPLETE if found <= {AGREES, MISSED} else DIFFERENT
    return {"result": result, "cases": rows, "indirect_not_named": len(indirect.keys() - given.keys())}


# ----- as text ------------------------------------------------------------------------------------------


def words(advice: str | None) -> str:
    """An advice as a person reads it."""
    if advice is None:
        return "not named"
    return "more than one advice" if advice == SEVERAL else ACTIONS[advice][0]


def shown(case: str) -> str:
    """A case id as a person reads it. One that is not of the usual letters stands in quotes, and a space in
    it is written out, so that it can be seen."""
    return case if re.fullmatch(r"[\w.-]+", case, re.ASCII) else ascii(case).replace(" ", "\\x20")


def found_words(row: Mapping[str, Any]) -> str:
    """What the comparison found for one of its cases."""
    return NOTHING_CHANGES if row["indirect"] and row["found"] == AGREES else FOUND[row["found"]]


def more_for_a_look(count: int) -> str:
    """The indirect cases that the answer leaves out, which it may."""
    return (
        f"Code also names {count} more for a look, in which only a pattern counted that was derived from the"
        " lesson."
    )


def could_not_read(count: int) -> str:
    return (
        f"CODE COULD NOT READ {count} conversations, so it asks for a look at each case of which it misses a"
        " decision, unless another decision of the case settles it."
    )


def facts(session: Mapping[str, Any]) -> dict[str, str]:
    """What code's list says of each direct case: the action then, and without the pattern."""
    said = {}
    for row in (session["code_list"] or {"cases": []})["cases"]:
        then, without = (
            "not known" if one is None else f"{one['action'].replace('_', ' ')} at {one['score']}"
            for one in (row["then"], row["without"])
        )
        said[row["case"]] = f"{row['event']}: {then}, without the lesson {without}"
        if row["unsaid"]:
            said[row["case"]] += f"; {row['unsaid']}"
    return said


def comparison_lines(session: Mapping[str, Any]) -> list[str]:
    """The comparison for a terminal. Of the answer it repeats only case ids, which the caller makes plain."""
    found = session["checks"]["cases"]
    if found is None:
        named = (session["answer"] or {"cases": []})["cases"]
        return [NO_LIST, *(f"- {shown(row['case'])}: the answer: {words(row['advice'])}" for row in named)]
    code = facts(session)
    direct = [row for row in found["cases"] if row["code"] is not None and not row["indirect"]]
    both = sum(row["answer"] is not None for row in direct)
    lines = [
        "The cases, beside the list that code made after the answer (the investigator never saw it):",
        f"  {RESULT[found['result']]}. Code names {len(direct)}, and the answer names {both} of them.",
    ]
    for row in found["cases"]:
        lines.append(f"- {shown(row['case'])}: {found_words(row)}")
        lines.append(f"    the answer: {words(row['answer'])}. Code: {words(row['code'])}")
        if row["case"] in code:
            lines.append(
                f"    {code[row['case']]}. It opened {row['opened']} of {row['decisions']} decisions"
            )
        if row["indirect"]:
            lines.append("    there only a pattern counted that was derived from the lesson")
        if not row["came_back"] and row["answer"] is not None:
            lines.append("    NO LOOKUP brought this case")
    if found["indirect_not_named"]:
        lines.append(more_for_a_look(found["indirect_not_named"]))
    if unread := session["code_list"]["unread"]:
        lines.append(could_not_read(unread))
    return [*lines, NO_PROOF]
