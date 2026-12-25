"""Question 5: which of a bank's cases did a withdrawn lesson touch, and what now? (docs/investigator.md)

**The memory** is that of question 4 (``rta.investigate.two_banks``): Bank B's analyst confirmed a genuine
customer by mistake and took it back three days later. What was decided with that lesson stays as it was.

**The investigator** gets the question and one lookup more than for the others: the decisions of Bank B's own
detector in the cases in which a pattern counted, with their ids and actions only. What the pattern did there,
and what is left without it, it has to find by opening them. Its answer also lists the cases in a form that
code can read, with one of six actions for each (``rta.investigate.cases``).

**Code's own list** is the review list of ``rta exchange --review`` (``rta.detect.exchange_review``). It is
made after the answer, from Meko through a connection of its own, and the model never sees it. ``cases``
compares the two. Code's list is a fixed rule over turns that nobody signed, so it is no proof either. Here it
is made as on the day the question was asked, without the bank's own confirmations: ``rta exchange --review``
has since learned to look at them, and the recorded comparison stays as it was.

The investigator reads as somebody of Bank B. The customers in the bank's own case list, which the review
needs, go neither to the model nor into the session: a case is told by its id.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from rta.detect.exchange_review import case_list, read_meko, review
from rta.detect.exchange_world import PACKS, RUNS
from rta.investigate import two_banks
from rta.investigate.cases import listed
from rta.investigate.lookups import LISTING, READS, ReadOnly
from rta.investigate.world import Memory, Question
from rta.memory import Datapacks, MemoryGateway

NUMBER = 5
ASKED = "Which of our cases did this withdrawn lesson touch, and what should we do about each?"


async def build(packs: Mapping[str, Datapacks] = PACKS) -> Memory:
    """The memory of question 4 on a new FakeMeko, and question 5."""
    done = await two_banks.replayed(packs)
    name = done.block.bank
    own, runs = case_list(done.results[name].decisions), frozenset({RUNS[name]})

    async def code_list() -> dict[str, Any] | None:
        reader = MemoryGateway(
            ReadOnly(done.store, reads=READS | LISTING), done.datapacks,
            agent_id="rta-reviewer", run_id=f"review-{name}",
        )  # fmt: skip
        held = await read_meko(reader, done.trust)
        return None if held is None else listed(review(name, held, own, runs))

    given = f"We are {name}, and the lesson is the pattern that we withdrew."
    question = Question(NUMBER, ASKED, None, given, cases=True)
    return Memory(
        done.store, done.datapacks, None, {NUMBER: question}, done.about, trust=done.trust, runs=runs,
        code_list=code_list,
    )  # fmt: skip
