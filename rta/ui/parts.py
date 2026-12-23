"""The six parts of Meko for one case: what is stored there for it, and how much in the replay (waves 1 and 2).

Pure Python, like ``rta.ui.data``: no Streamlit or Plotly import. It opens the demo's "Meko context" tab;
the names and their order are those of the scorecard in ``docs/meko-usage.md``. Everything is the
detector's view, from the case's trace lines and the counts of ``rta.ui.meko.usage``, whose limits (waves 1
and 2, FakeMeko) apply here too.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from rta.detect.retrieval_gaps import CLOSED, CONFIRMED
from rta.ui import data as D
from rta.ui import guide as G
from rta.ui import meko as M

NOTHING = "Nothing: memory off makes no Meko call."
LOCAL = "Nothing in Meko: with memory off, only the replay's own files on this machine have it."


@dataclass(frozen=True)
class Part:
    name: str
    tools: str
    case: str  # what is stored for the case
    replay: str  # and in the whole replay, waves 1 and 2


def _listed(names: Sequence[str]) -> str:
    """The names in a sentence: ``a``, ``a and b``, ``a, b and c``."""
    return " and ".join(part for part in (", ".join(names[:-1]), names[-1]) if part) if names else ""


def _memory(context: M.CaseContext, pairs: Sequence[tuple[str, str]]) -> str:
    """What the case wrote, what its searches found and what code made of it. A memory found again at a
    later update is one memory."""
    written = sum(len(u.written) for u in context.updates)
    hits = [(r.datapack, h) for u in context.updates for r in u.reads for h in r.hits]
    found = len({h.memory_id for _, h in hits})
    patterns = dict.fromkeys(h.source.split(" ")[0] for pack, h in hits if pack == M.PATTERNS and h.accepted)
    signals = len({h.memory_id for pack, h in hits if pack == M.SIGNALS and h.accepted})
    kept = list(patterns)
    if signals:
        kept.append(D.plural(signals, "signal of another case", "signals of other cases"))
    text = f"{D.plural(written, 'signal')} written. "
    if not any(u.reads for u in context.updates):
        text += "No search was made."
    elif not found:
        text += "Its searches found nothing."
    else:
        text += (
            f"Its searches found {D.plural(found, 'memory', 'memories')}; code accepted "
            f"{_listed(kept) or 'none'}."
        )
    exact = [p for p in dict.fromkeys(p for p, how in pairs if how == "indicator") if p not in patterns]
    if exact:
        text += f" {_listed(exact)} matched by an exact identifier, which needs no search."
    return text


def _learning(meko: M.MekoRun, context: M.CaseContext, pairs: Sequence[tuple[str, str]]) -> str:
    patterns = list(dict.fromkeys(p for p, _ in pairs))
    if patterns:
        named = " and ".join(f"{p}, learned from {meko.run.pattern_feed[p]}" for p in patterns)
        return f"The case matched {named}."
    gap = next((g for g in meko.gaps.gaps if g.case_id == context.case_id), None)
    if gap is None:
        return "Nothing: no confirmed attack matched it, and no step-up, hold or block needed one."
    if gap.resolution is None:
        return "No confirmed attack explains this case, so it is on the analyst's list of gaps."
    return f"No confirmed attack matched then. {_later(gap.resolution)}"


def _later(check: Mapping[str, Any]) -> str:
    """What a later confirmation did with the case's gap: ``gaps.status_text`` in a sentence."""
    feed_id, pattern_id = check["feed_id"], check["pattern_id"]
    if check["status"] == CLOSED:
        return f"{feed_id} closed the gap later."
    if check["status"] == CONFIRMED:
        why = f"its steps then did not match {pattern_id}"
        return f"{feed_id} confirmed the case later, but " + (
            f"{why}." if check["recognisable"] else "code cannot recognise it by behaviour."
        )
    return f"The case's steps match {pattern_id}, confirmed later on another case: look again."


def _knowledge(context: M.CaseContext) -> str:
    """The playbooks (without their codes) and cards that the case's updates cited, each once, in order."""
    titles = list(
        dict.fromkeys(u.playbook.title.split(": ", 1)[-1] for u in context.updates if u.playbook is not None)
    )
    playbook = _listed([f"“{title}”" for title in titles])
    playbook = f"{'Playbook' if len(titles) == 1 else 'Playbooks'} {playbook}" if titles else "No playbook"
    cards = list(dict.fromkeys(ref.filename for u in context.updates for ref in u.cards))
    if not cards:
        return f"{playbook}."
    return f"{playbook}, and {'card' if len(cards) == 1 else 'cards'} {_listed(cards)}."


def _trace(context: M.CaseContext) -> str:
    text = "The evidence, signals, score and reason are in each turn."
    flag = next((u for u in context.updates if u.action in D.FLAGS), None)
    if flag is None:
        return f"{text} No hold or block."
    return f"{text} First {D.ACTION_NAMES[flag.action]} at score {flag.score}."


def parts(meko: M.MekoRun, context: M.CaseContext, pairs: Sequence[tuple[str, str]] = ()) -> tuple[Part, ...]:
    """The six parts for one case; ``pairs`` are the patterns it counted (``guide.recognised_cases``)."""
    count = {f.unit: f.count for f in M.usage(meko).features}
    turns, files = count["decision turns"], count["case files stored"]
    off = meko.arm == D.OFF
    return (
        Part(
            "Conversations",
            "conversation_add_message",
            NOTHING
            if off
            else f"{D.plural(len(context.turn_ids), 'turn')} in the decider's conversation, "
            "one for each update of the case.",
            D.plural(turns, "turn"),
        ),
        Part(
            "Memory",
            "memory_add · memory_search · context_search",
            NOTHING if off else _memory(context, pairs),
            f"{D.plural(count['signals written'], 'signal')}, "
            f"{D.plural(count['patterns written from the analyst feed'], 'pattern')}",
        ),
        Part(
            "Learning",
            "memory_add · selflearning_query_log",
            NOTHING if off else _learning(meko, context, pairs),
            f"{D.plural(count['patterns written from the analyst feed'], 'attack')} learned, "
            f"{D.plural(count['retrieval gaps'], 'gap')}",
        ),
        Part(
            "Knowledge",
            "knowledgebase_upload_document",
            NOTHING if off else _knowledge(context),
            f"{D.plural(count['playbooks uploaded'], 'playbook')}, "
            f"{D.plural(count['pattern cards written'], 'pattern card')}",
        ),
        Part(
            "Artifacts",
            "artifact_put",
            LOCAL
            if off
            else f"{D.plural(len(context.artifacts), 'case file')}, one for each update. Each "
            "update's turn has its file's sha256.",
            D.plural(files, "case file"),
        ),
        Part(
            "Decision traces",
            "conversation_add_message",
            LOCAL if off else _trace(context),
            f"{D.plural(turns, 'decision')} traced",
        ),
    )


def case_line(context: M.CaseContext, pairs: Sequence[tuple[str, str]]) -> str:
    """The first line of the fold with the case's updates."""
    return (
        f"{context.case_id} on {context.account_id}, run `{context.run_id}`: "
        f"{D.plural(len(context.updates), 'case update')}, {M.accepted_text(context)}"
        f"{'' if context.accepted else G.in_process_text(pairs)}."
    )
