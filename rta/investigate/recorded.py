"""The three sessions recorded on 25 December 2026, each question asked once, and our reading of the answers.

The files are as ``rta ask`` wrote them. Nothing was asked again and nothing was left out. The reading was
written afterwards by hand, against the events and the labels of the replay, which the investigator never saw.
``tests/test_investigator_recorded.py`` checks the files and the facts that the reading rests on.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from rta.investigate.session import NotASession, load_session

FOLDER = Path(__file__).with_name("sessions")

RIGHT, IMPRECISE, MISSING = "Right", "Imprecise", "Missing"

# The page (docs/investigator.md) has the same sentences; a test compares them.
READING: dict[int, dict[str, str]] = {
    1: {
        RIGHT: "The pattern that led to the block, its signature and the rejected forgery are as recorded."
        " It was a real attack, blocked 14 minutes before the first transfer.",
        IMPRECISE: "Of its two support calls, ev-00866 was a chat.",
        MISSING: "The number that answers the question: without the pattern the score is 68, below the cutoff"
        " of 72. It did not open the case file, and says so.",
    },
    2: {
        RIGHT: "No, it matches no confirmed attack. The customer was genuine, and the forged pattern had"
        " been aimed at them.",
        IMPRECISE: "Two signed patterns, it says, but the memory holds three. The decision had recalled only"
        " two, so the third was never compared. And of its support calls, ev-01031 was a chat.",
        MISSING: "It read one decision, so it repeats the detector's verdict on the forgery without having"
        " the signature checked again. It does not say that the new payee came almost two days before"
        " the support contacts; the decision gives no times.",
    },
    3: {
        RIGHT: "By the rules a score of 64 asks for a step-up. It leaves open that the customer is genuine,"
        " and they were. It opened the case file, and the sha256 fits.",
        IMPRECISE: "Nothing it read says to call the check routine: that is its own advice under two valid"
        " ids, one of an unsigned card. The login it asks about came four minutes after the decision. It"
        " quotes the rule for one unusual channel, but two raised this score.",
        MISSING: "The support playbook's own step-up section. Its searches did not bring it; it used the one"
        " on phishing, and says so.",
    },
}


def recorded() -> dict[int, dict[str, Any]]:
    """The session of each question. Raises :class:`NotASession` for a file whose check no longer holds, and
    when a question has no session or two."""
    found: dict[int, dict[str, Any]] = {}
    for path in sorted(FOLDER.glob("ask-*.json")):
        session = load_session(path)
        number = session["question"]["number"]
        if number in found:
            raise NotASession(f"question {number} has two recorded sessions")
        found[number] = session
    if list(found) != list(READING):
        raise NotASession("a recorded session is missing")
    return found
