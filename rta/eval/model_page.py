"""What the counts of the exploratory model runs have in common (``rta noreusemodel score`` and ``rta
secondmodel score``): reading, drawing whole worlds again, how the runs went, and writing a page's result."""

from __future__ import annotations

import json
import random
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

PLAYBOOKS = {
    "A1": "credential stuffing", "A2": "phishing proxy", "A4": "SIM swap", "A5": "help-desk reset",
}  # fmt: skip


class ScoreRefused(ValueError):
    """The runs are not complete, or one of them does not hold."""


def jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]


def resample(worlds: Sequence[Mapping[str, int]], resamples: int, seed: int) -> dict[str, list[int]]:
    """For each number of the worlds, the total at 2.5% and at 97.5% of ``resamples`` draws of as many whole
    worlds, with replacement."""
    values_of = [tuple(world.values()) for world in worlds]
    draw = random.Random(seed)  # noqa: S311 - a repeatable draw, not a secret
    totals = [
        tuple(map(sum, zip(*draw.choices(values_of, k=len(values_of)), strict=True)))
        for _ in range(resamples)
    ]
    edge = resamples * 25 // 1000
    found = {}
    for name, values in zip(worlds[0], zip(*totals, strict=True), strict=True):
        ordered = sorted(values)
        found[name] = [ordered[edge - 1], ordered[-edge]]
    return found


def how_they_ran(summaries: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The calls behind the numbers, all starts of every run."""
    logs = [s["all_starts"] for s in summaries]
    known = [log for log in logs if log is not None]
    failed: Counter[str] = Counter()
    for log in known:
        failed.update(log["without_a_valid_answer"])
    return {
        "runs": len(summaries),
        "runs_with_a_call_log": len(known),
        **{key: sum(log[key] for log in known)
           for key in ("calls", "answered", "answered_more_than_once", "cut_off", "pauses")},
        "runs_started_again": sum(log["starts"] > 1 for log in known),
        "without_a_valid_answer": dict(sorted(failed.items())),
        "model": summaries[0]["model"]["pin"]["model"],
        "cli_version": summaries[0]["model"]["pin"]["cli_version"],
        "code": sorted({str(s["code"]) for s in summaries}),
        "first": min((log["first"] for log in known), default=None),
        "last": max((log["last"] for log in known), default=None),
    }  # fmt: skip


def table(head: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join("| " + " | ".join(map(str, line)) + " |" for line in lines)


def between(interval: Sequence[int]) -> str:
    return f"{interval[0]} to {interval[1]}"


def between_marks(page: str, start: str, end: str, text: str) -> str:
    """The page with ``text`` between its two marks."""
    if page.count(start) != 1 or page.count(end) != 1 or page.index(start) > page.index(end):
        raise ScoreRefused("the page does not have its two result marks")
    before, rest = page.split(start)
    return f"{before}{start}\n{text}\n{end}{rest.split(end)[1]}"
