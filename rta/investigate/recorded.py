"""The five sessions recorded on 25 December 2026, each question asked once, and our reading of the answers.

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
    4: {
        RIGHT: "The block, the lesson's four steps, who signed it, its two sources and the withdrawal of one"
        " of them are as recorded. Its own sum is right too: without the lesson the score is 68, which gives"
        " a step-up and no block. It was a real attack, blocked two and a half minutes before the transfer.",
        IMPRECISE: "Of its two support contacts, ev-01120 was a chat, so it has no caller number. What it"
        " calls a credential change was a new second factor.",
        MISSING: "It asks whether the lesson still holds, though the decision has the answer: Bank A's own"
        " analyst confirmed that attack, so the lesson stands without the withdrawn source. It names two"
        " memories of the withdrawn pattern, but not that one is a copy which somebody planted. It made one"
        " lookup, did not open the case file, and does not say so.",
    },
    5: {
        RIGHT: "The withdrawn pattern, the two cases and their blocks are as recorded. Its search"
        " brought no withdrawal: it read the pattern's name in what code said of Bank A's lesson."
        " By its own count the scores without the pattern are about 83 and 79, which are holds."
        " Code's list says the same, and so does a replay without the mistaken confirmation.",
        IMPRECISE: "It says that the pattern did not count in any other turn that names it, and that those"
        " turns were allows, step-ups and one hold. The first is true. The second holds only for"
        " the six other turns of these two cases, which are all that it saw, with one allow among"
        " them. Turns of 15 more cases name the pattern, and seven of them are blocks, by a"
        " pattern derived from the lesson. It says that it could not check whether another pattern"
        " matches, but the two decisions that it opened recalled no other. What it calls a"
        " credential change was a new second factor in case-0003.",
        MISSING: "Case-0005 was a real attack, which Bank B's own analyst confirmed a day later, and the"
        " customer of case-0003 was genuine. The advice is the same for both, and code's list did"
        " not tell them apart either. Since then that list also looks at what the bank's own analyst"
        " confirmed, and for case-0005 it now says to keep the block. The answer does not name the three"
        " cases in which a pattern derived from the lesson counted; it says only that it did not check"
        " Bank A's. It opened no case file.",
    },
}

# What code's own list says today where it differs from the list in the file, which was made right after the
# answer. The tab shows it beside the comparison; the file stays as it is.
SINCE: dict[int, str] = {
    5: "Today's list keeps the block of case-0005: the bank's analyst has confirmed that attack.",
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
