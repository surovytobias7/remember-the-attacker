"""One question's session in a file, the check of its answer, and the session as text.

**What the check proves.** Every id in the answer is one that a lookup of this session returned, and the case
file has the sha256 that the decision turn names. That is all. An id can be right and the sentence wrong, so a
reader still reads. A statement without a valid id is marked, never hidden.

The check needs the file alone: no model, no Meko and no key. So it runs again whenever a session is opened,
and must say what it said when the session was recorded. The signatures of the patterns cannot be checked
again, because the key is never stored. The session keeps what code found at the time.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from rta.detect.meko_trace import case_file_sha256
from rta.investigate.cases import compare, comparison_lines
from rta.world.generator import dumps_json

RECORD = "rta-investigation/1"

BACKED, PARTLY, NOT_BACKED = "backed", "partly", "not_backed"
# An id in the words of a statement, in any case, which must be one that came back, too.
_NAMED = re.compile(
    r"(?<![a-z0-9])(?:(?:ev|case|confirmed)-\d+|(?:[a-z0-9._-]+/){0,2}pattern-\d+|(?-i:PB-[A-Z]+(?:-[A-Z]+)*)"
    r"|[0-9a-f]{64}(?![0-9a-f])|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?![0-9a-f]))",
    re.IGNORECASE,
)
_DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2212"), "-")


class NotASession(ValueError):
    """The file holds no recorded session, or not in a form that this reader knows."""


def items_of(session: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [item for lookup in session["lookups"] for item in lookup["items"]]


def check(session: Mapping[str, Any]) -> dict[str, Any]:
    """The check of the module docstring, from the session's own data."""
    items = items_of(session)
    returned: dict[str, set[str]] = {}  # each id with the kinds of item that it came with
    for item in items:
        for i in item["cite"]:
            returned.setdefault(i, set()).add(item["kind"])
    rejected = {i: why for item in items for i, why in item["rejected"].items()}
    # The question names its event, so a statement may, too. As a source it counts only once looked up.
    # "detector-1/pattern-3" may be called "pattern-3" in a sentence, and so may "bank-a/a-1/pattern-3".
    parts = {part for i in returned for part in (i.partition("/")[2], i.rpartition("/")[2])}
    names = {*returned, *parts, session["question"]["event_id"] or ""}
    known = {name.lower() for name in names}
    claims = []
    for claim in (session["answer"] or {"claims": []})["claims"]:
        unknown = [i for i in claim["ids"] if i not in returned]
        good = len(claim["ids"]) - len(unknown)
        text = claim["text"].translate(_DASHES)
        named = [i for i in dict.fromkeys(_NAMED.findall(text)) if not _known(i.lower(), known)]
        claims.append(
            {
                "status": NOT_BACKED if not good else PARTLY if unknown or named else BACKED,
                "unknown_ids": unknown,
                "unknown_in_text": named,
                "came_with": {i: sorted(returned[i]) for i in claim["ids"] if i in returned},
                "rejected_ids": {i: rejected[i] for i in claim["ids"] if i in rejected},
            }
        )
    return {
        "claims": claims,
        "backed": sum(c["status"] == BACKED for c in claims),
        "case_files": _case_files(items),
        # A question about cases: what the answer lists, beside code's own list.
        **({"cases": compare(session)} if "code_list" in session else {}),
    }


def _known(name: str, known: set[str]) -> bool:
    """Whether an id came back, also when two are written as one: ``ev-00001/pattern-3``."""
    return name in known or all(part in known for part in name.split("/"))


def _case_files(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each case file that was opened, and what its content says (:data:`FILES`): the sha256 is computed again
    and compared with the one that a decision turn names, and the event with that turn's."""
    named: dict[str, list[str]] = {}  # more than one turn may name a file
    for item in items:
        if item["kind"] == "decision" and item["found"].get("case_file_sha256"):
            named.setdefault(item["found"]["case_file_sha256"], []).append(item["id"])
    files = {}
    for item in items:
        if item["kind"] == "case_file":
            case = item["found"].get("case_file")
            if case is None:
                status = "rejected"
            elif case_file_sha256(case) != item["id"]:
                status = "other_sha256"
            elif item["id"] not in named:
                status = "not_named"
            else:
                status = "matches" if case.get("event_id") in named[item["id"]] else "other_event"
            files[item["id"]] = {"sha256": item["id"], "status": status}
    return list(files.values())


def save(session: Mapping[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(dumps_json(session))


def load_session(path: Path) -> dict[str, Any]:
    """A recorded session. Raises :class:`NotASession`, also when its checks no longer say what they said."""
    try:
        session = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise NotASession("the file is not JSON") from None
    if not isinstance(session, dict) or session.get("record") != RECORD:
        raise NotASession(f"the file holds no recorded session ({RECORD})")
    try:
        again = check(session)
        as_text(session)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise NotASession(f"the recorded session is damaged ({type(exc).__name__})") from None
    if again != session["checks"]:
        raise NotASession("the check of the answer does not say what it said when it was recorded")
    return session


# ----- as text ------------------------------------------------------------------------------------------

MARKS = {
    BACKED: "[ids found]",
    PARTLY: "[SOME IDS NOT FOUND]",
    NOT_BACKED: "[NO VALID ID]",
}


FILES = {
    "matches": "its sha256 is the one in the decision turn",
    "other_event": "its sha256 is the one in the decision turn, but it is about ANOTHER EVENT",
    "other_sha256": "its content DOES NOT HAVE the sha256 that it was asked for",
    "not_named": "its sha256 is right, but no decision that is shown here names it",
    "rejected": "code REJECTED it and did not show it, for the reason at its lookup",
}


def _plain(text: str) -> str:
    """One line without control characters. Words of a model and ids from Meko may hold any, and a line break
    could write a mark of the check that the check did not make."""
    return "".join(c if c.isprintable() else "?" for c in " ".join(text.split()))


def lookup_text(lookup: Mapping[str, Any]) -> str:
    """One step: why, what was looked up, and what came back with what code found about it."""
    lines = [f"{lookup['n']}. {lookup['tool']}: {_plain(lookup['argument'])}"]
    if lookup["note"]:
        lines.append(f"   why: {_plain(lookup['note'])}")
    if lookup["status"] != "ok":
        lines.append(f"   {lookup['status'].upper()}: {lookup['message']}")
    elif lookup["message"]:
        lines.append(f"   {lookup['message']}")
    for item in lookup["items"]:
        lines.append(f"   - {item['kind']} {_plain(item['id'])}: {item['code_check']}")
    return "\n".join(lines)


def answer_text(session: Mapping[str, Any]) -> str:
    """The answer with the mark of each statement, or why there is none."""
    checks, answer = session["checks"], session["answer"]
    if answer is None:
        why = "the model call failed" if session["outcome"] == "failed" else "no answer"
        return "\n".join([f"NO ANSWER: {why} ({session['reason']})", *_cases(session)])
    lines = ["Answer:"]
    for claim, found in zip(answer["claims"], checks["claims"], strict=True):
        lines.append(f"- {_plain(claim['text'])}")
        ids = [
            f"{_plain(i)} ({', '.join(found['came_with'].get(i, ['?'])).replace('_', ' ')})"
            for i in claim["ids"]
        ]
        lines.append(f"  {MARKS[found['status']]} {', '.join(ids) or 'none given'}")
        for name in [*found["unknown_ids"], *found["unknown_in_text"]]:
            lines.append(f"  not returned by any lookup: {_plain(name)}")
        for name, why in found["rejected_ids"].items():
            lines.append(f"  code rejected {name}: {why}")
    if answer["not_found"]:
        lines.append(f"Not found out: {_plain(answer['not_found'])}")
    lines.append(
        f"Check: {checks['backed']} of {len(checks['claims'])} statements give only ids that came back."
    )
    for file in checks["case_files"]:
        lines.append(f"Case file {file['sha256'][:12]}: {FILES[file['status']]}.")
    if not checks["case_files"]:
        lines.append("No case file was opened.")
    lines.append("The check says where a statement comes from, not that it is true.")
    return "\n".join([*lines, *_cases(session)])


def _cases(session: Mapping[str, Any]) -> list[str]:
    return ["", *map(_line, comparison_lines(session))] if "cases" in session["checks"] else []


def _line(text: str) -> str:
    """A line of ours with a case id of the model in it: its indent, and the rest plain."""
    words = text.lstrip(" ")
    return text[: len(text) - len(words)] + _plain(words)


def as_text(session: Mapping[str, Any]) -> str:
    model = session["model"]
    tokens = sum(count.get("outputTokens", 0) for count in model["tokens"].values())
    head = [
        f"Question {session['question']['number']}: {session['question']['text']}",
        f"{model['model']} knew only this question. {len(session['lookups'])} lookups, {model['cli_calls']}"
        f" model calls, {tokens} output tokens, {session['seconds']} s, on {session['started'][:10]}.",
        f"Memory: {session['memory']['meko']} Meko, development world {session['memory']['world']}.",
    ]
    steps = [lookup_text(lookup) for lookup in session["lookups"]]
    return "\n\n".join(["\n".join(head), *steps, answer_text(session)])
