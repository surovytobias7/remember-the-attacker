"""Opt-in: one more word in every question to Meko, which no memory holds (docs/live-ranking.md).

Off everywhere but in three commands: ``rta liveranking`` turns it on for a detector
(:func:`attach_extra_word`), ``rta library`` asks with it only with ``--extra-word``, and ``rta
libraryranking`` counts what it does on FakeMeko. It is in no arm and no saved replay of the demo. It is the
way around that the live probe tested (docs/search-probe.md): live Meko gives a memory that holds every word
of the question about half its score. With one more word in the question no memory holds every word any more,
so none is lowered.

**The word** is the probe's, "ocarina": the only one of which we know what live Meko made of it. It says
nothing about banking.

**Why no memory holds it.** Our own code sends it in searches only and never writes it into Meko. The texts
of signals and patterns are made of fixed phrases (``rta.detect.features.PHRASES``), and the word is none of
theirs. It is also in no text of a decision turn, from which Meko makes memories of its own, and in no
metadata of one: the turn holds the question as the detector meant it, and a note that a word was added. The
word itself is named in the local trace only. (Meko's own log of searches holds what was sent. It is a log,
and its entries do not come back as memories.)

**What code cannot rule out**, because the word is public: somebody else's text that Meko stores. So arm
D-naive, which logs raw support chats, is refused. And every answer is looked through: the trace says how
many of the returned memories hold the word (``memories_with_it``, 0 is right).

The recalled memories are checked by code as before. No score, rule or limit is new.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from rta.detect.memory import SharedMemory
from rta.detect.poisoning import Poisoning
from rta.detect.searchprobe import EXTRA as WORD
from rta.memory import Recall

NOTE = "one more word, which no memory holds, was added for the search; the local trace names it"


@dataclass
class ExtraWord:
    """One detector's extra word, and what its answers held."""

    questions: int = 0  # the case updates that asked
    memories_with_it: int = 0  # over all answers: 0, or the word does not do its work
    _asked: str = ""
    _held: int = 0

    async def ask(self, search: Callable[[str, int], Awaitable[Recall]], question: str, limit: int) -> Recall:
        """``search`` with the word added to ``question``."""
        recall = await search(f"{question}; {WORD}", limit)
        self._asked = question
        self._held += sum(WORD in hit.text.lower() for hit in recall.hits)
        return recall

    def explain(self) -> tuple[dict[str, Any] | None, dict[str, str]]:
        """What the case update that just asked says about its question: for the trace, and for the metadata
        of its decision turn. ``None`` and nothing if it did not ask."""
        asked, held = self._asked, self._held
        self._asked, self._held = "", 0
        if not asked:
            return None, {}
        self.questions += 1
        self.memories_with_it += held
        return (
            {"asked": asked, "extra_word": WORD, "memories_with_it": held},
            {"question": asked, "question_note": NOTE},
        )

    def summary(self) -> dict[str, Any]:
        return {"word": WORD, "questions": self.questions, "memories_with_it": self.memories_with_it}


def attach_extra_word(memory: SharedMemory) -> ExtraWord:
    """Turn it on for one detector, before its first event."""
    if not memory.on:
        raise ValueError("the extra word needs a memory to ask")
    if memory.poisoning is Poisoning.NAIVE:
        raise ValueError("the extra word does not go together with raw support chats: they can hold any word")
    if memory.gaps is not None:  # they look a question up in Meko's log and ask it again, without the word
        raise ValueError("the extra word does not go together with the retrieval gaps")
    memory.extra_word = ExtraWord()
    return memory.extra_word
