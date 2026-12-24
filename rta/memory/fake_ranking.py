"""Opt-in: FakeMeko scores a memory that holds every word of the question as live Meko did.

Off everywhere unless a ``FakeMeko`` is made with ``every_word=measured``: in no arm and no saved
replay of the demo, only in the counts of ``rta liveranking`` and ``rta libraryranking``. Without it
FakeMeko's score is the similarity, as in every published number (docs/live-ranking.md).

**Measured**, by the live probe of 24 December 2026 (docs/search-probe.md, docs/results/search-probe.json),
for three made-up questions with 12 to 14 words that count, in all 12 answers that held such a memory:

- a memory with every word of the question scored ``(similarity + 0.0070336) / 2``;
- the other memories of the same answer scored their similarity.

**Assumed:**

- *What counts as a word.* We use FakeMeko's own words (a run of letters and digits, with inner hyphens,
  dots or underscores), as the count of the live tuning runs did. The probe used plain words, so it cannot
  tell.
- *Every length of question.* The probe asked one length. mem0's public code turns the same raw value into
  another number for shorter and longer questions, from 0.0026 to 0.031. Beside a similarity this is little.
- *The similarity.* FakeMeko's is a cosine of word counts, live Meko's comes from a language model.
- *The floor.* ``memory_search`` drops a memory by its similarity, not by its lowered score, as Meko's
  documentation and mem0's code have it.
- Live Meko also raises some scores for named entities. That is left out.

``published`` is the check of the first two points: words and numbers as mem0's public code has them
(https://github.com/mem0ai/mem0/blob/01e71093f862b7a76d83384433f7be3a955da06e/mem0/utils, ``scoring.py`` and
``lemmatization.py``). It assumes that PostgreSQL's own value is 0.1 for every question, as it was for the
probe's texts.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable

# (the question's words, the memory's words, their similarity) -> the memory's score
Ranking = Callable[[Counter[str], Counter[str], float], float]

WORD_SCORE = 0.0070336  # what a full match added on live Meko, before the division by two


def measured(asked: Counter[str], held: Counter[str], similarity: float) -> float:
    """The score that live Meko gave: about half the similarity for a memory with every word."""
    if asked and asked.keys() <= held.keys():
        return (similarity + WORD_SCORE) / 2
    return similarity


# ----- the check: words and numbers as in mem0's public code ----------------------------------------

RAW = 0.1  # PostgreSQL's value for a full match, as we saw it for the probe's texts; taken for every question

# What mem0's word reader (spaCy 3.8, en_core_web_sm) makes of the words in our signals and patterns: it
# leaves the first ones out and changes the second. A word that is in neither table stays as it is.
LEFT_OUT = frozenset({
    "a", "about", "after", "already", "an", "another", "by", "call", "from", "in", "of", "on", "or", "the",
    "to", "used",
})  # fmt: skip
FORMS: dict[str, tuple[str, ...]] = {
    "added": ("add",), "changed": ("change",), "confirmed": ("confirm",), "continued": ("continue",),
    "failed": ("fail",), "heard": ("hear",), "hosting": ("host", "hosting"), "logins": ("login",),
    "password-only": ("password",), "prompts": ("prompt",),
}  # fmt: skip


def published_words(words: Counter[str]) -> Counter[str]:
    found: Counter[str] = Counter()
    for word, count in words.items():
        if word not in LEFT_OUT:
            for form in FORMS.get(word, (word,)):
                found[form] += count
    return found


# (up to this many words, middle, steepness) of the curve that turns PostgreSQL's value into mem0's number
CURVES = ((3, 5.0, 0.7), (6, 7.0, 0.6), (9, 9.0, 0.5), (15, 10.0, 0.5), (math.inf, 12.0, 0.5))


def published_word_score(length: int) -> float:
    """mem0's number for the raw value ``RAW`` and a question of ``length`` words."""
    middle, steepness = next((m, s) for most, m, s in CURVES if length <= most)
    return 1 / (1 + math.exp(-steepness * (RAW - middle)))


def published(asked: Counter[str], held: Counter[str], similarity: float) -> float:
    asks = published_words(asked)
    if asks and asks.keys() <= published_words(held).keys():
        return (similarity + published_word_score(asks.total())) / 2
    return similarity
