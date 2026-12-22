"""Fraud playbooks: the knowledge base that Challenge 3 asks for, and the explanation it gives.

The playbooks are original, synthetic markdown files in this package (``pb-*.md``), one per
attack or look-alike, each with a ``# <id>: <title>`` line and ``##`` sections (signs, step-up,
hold, analyst review). They name no identifier of any world, and none of the protocol's wave-3
playbooks (stolen-cookie replay, push bombing, the slow and the reordered variants): the
evaluation protocol holds those out of every playbook passage.

Meko indexes a markdown file by its sections and returns each passage as ``chunk_text`` that
starts with a breadcrumb, ``Section: <document title> > <section heading>`` (research spike
``test_06_knowledge_base.py``). :func:`parse_passage` reads that breadcrumb back, so a passage
from Meko's knowledge base, from a ``knowledgebase_search`` or from the ``knowledge_base`` bucket
of a ``context_search``, is tied to a playbook id and section without any metadata.

**Explanation only.** :meth:`PlaybookLibrary.explain` picks the best-matching section for a case
update and nothing reads it back: no score, action, guard verdict, memory write or recall depends
on it (``tests/test_playbooks.py`` checks that every arm decides byte for byte the same with and
without playbooks). It prefers a passage Meko returned in the case's own ``context_search`` and
otherwise ranks the sections in process with the same plain bag-of-words cosine FakeMeko uses,
so it never adds a Meko call.
"""

from __future__ import annotations

import asyncio
import math
import re
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rta.memory.errors import BudgetExceeded, MekoError

if TYPE_CHECKING:
    from rta.detect.memory import SharedMemory
    from rta.memory import MemoryGateway

PLAYBOOK_DIR = Path(__file__).resolve().parent
_ID = re.compile(r"^(PB-[A-Z0-9]+(?:-[A-Z0-9]+)*):\s*(.+)$")
_BREADCRUMB = re.compile(r"^Section:\s*(?P<title>.+?)(?:\s+>\s+(?P<heading>.+?))?\s*$")
_WORD = re.compile(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*")


@dataclass(frozen=True)
class Section:
    heading: str
    text: str  # the section's body, without its heading


@dataclass(frozen=True)
class Playbook:
    playbook_id: str
    title: str  # the whole ``#`` line's text, as Meko's breadcrumb repeats it
    filename: str
    data: bytes  # the file as uploaded: UTF-8 with ``\\n`` line ends on every platform
    sections: tuple[Section, ...]

    def section(self, heading: str) -> Section | None:
        return next((s for s in self.sections if s.heading == heading), None)


@dataclass(frozen=True)
class PlaybookMatch:
    """The best-matching playbook section for one case update, as the trace records it."""

    playbook_id: str
    section: str
    score: float | None
    source: str  # "meko": a passage of the case's context_search; "local": ranked in process

    def as_trace(self) -> dict[str, Any]:
        return {"playbook_id": self.playbook_id, "section": self.section, "score": self.score,
                "source": self.source}  # fmt: skip


def parse(filename: str, data: bytes) -> Playbook:
    """One playbook file. Its first line is ``# <id>: <title>``; each ``## `` line starts a
    section. Raises ``ValueError`` for a file in another form."""
    text = data.decode("utf-8").replace("\r\n", "\n")
    lines = text.split("\n")
    if not lines or not lines[0].startswith("# "):
        raise ValueError(f"{filename}: a playbook starts with '# <id>: <title>'")
    title = lines[0][2:].strip()
    found = _ID.match(title)
    if found is None:
        raise ValueError(f"{filename}: the title must start with an id such as PB-EXAMPLE")
    sections: list[Section] = []
    heading: str | None = None
    body: list[str] = []
    for line in [*lines[1:], "## "]:  # a sentinel heading closes the last section
        if line.startswith("## "):
            if heading is not None:
                sections.append(Section(heading, "\n".join(body).strip()))
            heading, body = line[3:].strip(), []
        elif line.startswith("#"):
            raise ValueError(f"{filename}: only one '#' title and '##' sections are allowed")
        else:
            body.append(line)
    headings = [s.heading for s in sections]
    if not sections or len(set(headings)) != len(headings) or "" in headings:
        raise ValueError(f"{filename}: a playbook needs sections with distinct, non-empty headings")
    return Playbook(found.group(1), title, filename, text.encode("utf-8"), tuple(sections))


def load_playbooks(directory: Path = PLAYBOOK_DIR) -> tuple[Playbook, ...]:
    """Every ``pb-*.md`` file in ``directory``, in file name order."""
    books = tuple(parse(path.name, path.read_bytes()) for path in sorted(directory.glob("pb-*.md")))
    ids = [b.playbook_id for b in books]
    if len(set(ids)) != len(ids):
        raise ValueError("two playbooks share an id")
    return books


def parse_passage(text: str) -> tuple[str, str | None] | None:
    """``(document title, section heading)`` from a knowledge-base passage's breadcrumb (its first
    line, ``Section: <title> > <heading>``), or None without one."""
    first = text.split("\n", 1)[0]
    found = _BREADCRUMB.match(first)
    if found is None:
        return None
    return found.group("title").strip(), found.group("heading")


def passage(book: Playbook, section: Section) -> str:
    """A section as Meko's knowledge base returns it: breadcrumb, blank line, body."""
    return f"Section: {book.title} > {section.heading}\n\n{section.text}"


def _vector(text: str) -> Counter[str]:
    return Counter(_WORD.findall(text.lower()))


def _cosine(a: Counter[str], b: Counter[str]) -> float:
    dot = sum(count * b[word] for word, count in a.items())
    norm = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return dot / norm if norm else 0.0


@dataclass
class PlaybookLibrary:
    """The playbooks, indexed by section for the in-process ranking and by title for Meko's
    passages."""

    playbooks: tuple[Playbook, ...] = field(default_factory=load_playbooks)
    _by_title: dict[str, Playbook] = field(default_factory=dict, init=False, repr=False)
    _index: list[tuple[Playbook, Section, Counter[str]]] = field(default_factory=list, init=False, repr=False)

    def __post_init__(self) -> None:
        self._by_title = {b.title: b for b in self.playbooks}
        self._index = [(b, s, _vector(passage(b, s))) for b in self.playbooks for s in b.sections]

    def identify(self, text: str) -> tuple[Playbook, Section] | None:
        """The playbook section a knowledge-base passage comes from, if it is one of these."""
        parsed = parse_passage(text)
        if parsed is None:
            return None
        title, heading = parsed
        book = self._by_title.get(title)
        section = book.section(heading) if book is not None and heading is not None else None
        return (book, section) if book is not None and section is not None else None

    def search(self, query: str, limit: int = 3) -> list[tuple[Playbook, Section, float]]:
        """Sections by bag-of-words cosine with ``query``, best first; ties keep file and section
        order. Sections that share no word with the query are left out."""
        wanted = _vector(query)
        ranked = [(b, s, round(_cosine(wanted, v), 6)) for b, s, v in self._index]
        ranked = [r for r in ranked if r[2] > 0]
        ranked.sort(key=lambda r: -r[2])  # stable: ties stay in file and section order
        return ranked[:limit]

    def explain(self, passages: Iterable[tuple[str, float | None]], query: str) -> PlaybookMatch | None:
        """The best playbook section for a case update: among ``passages`` (text and score of the
        knowledge-base hits of the case's own search, in Meko's order), the highest-scored one
        that is a section of these playbooks (a hit without a score ranks after scored ones, and
        ties keep Meko's order); without one, the best in-process match for ``query``; None if
        nothing shares a word with it."""
        known = [(found, score) for text, score in passages if (found := self.identify(text)) is not None]
        if known:
            # min() keeps the first of equal keys, so ties keep Meko's order.
            (book, section), score = min(known, key=lambda pair: (pair[1] is None, -(pair[1] or 0.0)))
            return PlaybookMatch(book.playbook_id, section.heading, score, "meko")
        best = self.search(query, 1)
        if not best:
            return None
        book, section, score = best[0]
        return PlaybookMatch(book.playbook_id, section.heading, score, "local")

    def summary(self) -> Mapping[str, int]:
        return {"playbooks": len(self.playbooks), "sections": len(self._index)}


# How often, and how far apart, an upload's indexing state is polled: Meko's tool description asks
# for every 10-30 s, and it indexed a 1.1 KB file in about 5 s in the research spike. Every poll is
# metered as a knowledge-base search.
STATUS_POLLS = 12
STATUS_WAIT_SECONDS = 10.0
DONE_STATES = frozenset({"completed", "failed", "abandoned", "oversized"})


@dataclass(frozen=True)
class Upload:
    playbook_id: str
    filename: str
    key: str | None  # None when the gateway was degraded
    already_uploaded: bool
    state: str  # the last indexing state seen; "degraded", "not polled" or "failed: <error>" without one

    def as_stat(self) -> dict[str, str]:
        """As a run's statistics record it: no document key (live, it names the account)."""
        return {"playbook_id": self.playbook_id, "state": self.state}


async def index_state(
    gateway: MemoryGateway,
    key: str,
    *,
    polls: int = STATUS_POLLS,
    wait: float = STATUS_WAIT_SECONDS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> str:
    """Poll one uploaded document's indexing state until it is done or ``polls`` polls were made
    (``wait`` seconds apart); the last state seen."""
    state = "not polled"
    for poll in range(polls):
        if poll:
            await sleep(wait)
        found = await gateway.document_status(key)
        state = found if found is not None else "degraded"
        if found is None or found in DONE_STATES:
            break
    return state


async def upload_playbooks(
    gateway: MemoryGateway,
    playbooks: Iterable[Playbook],
    *,
    polls: int = STATUS_POLLS,
    wait: float = STATUS_WAIT_SECONDS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> list[Upload]:
    """Upload each playbook to the knowledge base of ``gateway``'s patterns datapack and poll its
    indexing state until it is done or ``polls`` polls were made (``wait`` seconds apart)."""
    done: list[Upload] = []
    for book in playbooks:
        document = await gateway.upload_document(book.filename, book.data)
        if document is None:
            done.append(Upload(book.playbook_id, book.filename, None, False, "degraded"))
            continue
        state = await index_state(gateway, document.key, polls=polls, wait=wait, sleep=sleep)
        done.append(Upload(book.playbook_id, book.filename, document.key, document.already_uploaded, state))
    return done


async def attach_playbooks(shared: SharedMemory, decider: MemoryGateway | None) -> list[Upload]:
    """Turn the opt-in playbook explanation on for a run's memory: give it the playbooks and, with
    memory ``patterns`` (the only mode with a pattern search), upload them to the knowledge base
    of the decider's gateway first, so each update's own ``context_search`` returns their
    passages. Other modes rank in process and make no Meko call. A playbook Meko does not take, or
    whose state it does not say, is recorded as ``failed: <error>``: an explanation never fails a run."""
    shared.playbooks = PlaybookLibrary()
    if shared.mode.value != "patterns" or decider is None:
        return []
    done: list[Upload] = []
    for book in shared.playbooks.playbooks:
        try:
            done += await upload_playbooks(decider, [book])
        except (MekoError, BudgetExceeded) as exc:
            done.append(Upload(book.playbook_id, book.filename, None, False, f"failed: {type(exc).__name__}"))
    return done
