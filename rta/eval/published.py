"""The public copy of the frozen evaluator report, ``docs/results/eval.json``.

``rta eval --frozen`` scores the saved reported runs, which are not in the repository, so a fresh
clone cannot make its ``eval.json``. This module turns that report into the copy the repository
holds, from which ``rta charts`` and the results page work without the runs:

    uv run python -m rta.eval.published <eval.json of rta eval --frozen> docs/results/eval.json

``public_report`` changes no number. It leaves out ``REMOVED``, three fields of each run's model
record that describe the computer the run was made on: the name of a local log file, the login kind
and what the CLI said when it started. ``problems`` then checks every text and every key of the
report against ``WORDS`` and ``SHAPES``, the only ones a report of the frozen study needs. Any other
text (a path, an address, a transcript, a customer or an event) is a problem, and nothing is
written.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

REMOVED = ("attempt_log", "login", "init_seen")
WORDS = frozenset((
    # arms, tests and how a run is made
    "B0", "A", "B", "C", "D", "D-naive", "primary", "H2", "H3", "H4", "H5", "H6", "frozen", "evaluation",
    "model", "rules", "off", "signals", "patterns", "none", "governed", "naive", "run", "medium", "FakeMeko",
    "completed", "failed", "usage limit", "the run did not finish (its process stopped)",
    # versions
    "world-v1.1", "claude-opus-5-5", "2.1.346", "rta/detect/model_pin.json",
    # the protocol's wording of the outcomes (rta.eval.stats)
    "memory (arm C at its own frozen cutoff) caught more wave-2 campaigns early in the reported worlds;"
    " no-difference rejected",
    "finding: difference in the stated direction", "positive, not confirmed", "negative, not confirmed",
))  # fmt: skip
SHAPES = re.compile(
    r"(?:repeat/)?seed-\d+-memory-(?:off|signals|patterns)-(?:rules|model)(?:-poisoning-(?:governed|naive))?"
    r"(?:-\d{8}T\d{6}Z-[0-9a-f]{6})?"  # a run's directory or its run id (rta.detect.reported)
    r"|\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"  # a pause's start or end
    r"|[0-9a-f]{40}|[0-9a-f]{64}"  # a commit or a SHA-256
)
KEY = re.compile(r"[A-Za-z0-9_-]{1,40}")


def public_report(report: Mapping[str, Any]) -> dict[str, Any]:
    """A copy of ``report`` without the ``REMOVED`` fields of its model records."""
    public = json.loads(json.dumps(report))
    for record in public["runs"]["records"]:
        for field in REMOVED:
            (record["model"] or {}).pop(field, None)
    return public


def problems(value: Any, where: str = "report") -> Iterator[str]:
    """Every key or text of ``value`` that a public report does not need."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not (KEY.fullmatch(key) or key in WORDS):
                yield f"{where} has the key {key!r}"
            yield from problems(item, f"{where}.{key}")
    elif isinstance(value, list):
        for position, item in enumerate(value):
            yield from problems(item, f"{where}[{position}]")
    elif isinstance(value, str) and value not in WORDS and not SHAPES.fullmatch(value):
        yield f"{where} is {value!r}"


def write_public(source: Path, target: Path) -> list[str]:
    """Write the public copy of ``source`` to ``target``, unless it has problems, which are returned."""
    public = public_report(json.loads(source.read_text("utf-8")))
    found = list(problems(public))
    if not found:
        target.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(public, indent=2, sort_keys=True) + "\n"
        target.write_text(text, "utf-8", newline="\n")
    return found


def main(argv: Sequence[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m rta.eval.published <eval.json of rta eval --frozen> <public copy>")
        return 2
    source, target = map(Path, argv)
    found = write_public(source, target)
    if found:
        print(f"not written: {len(found)} texts a public report does not need")
        print("\n".join(found[:20]))
        return 2
    print(f"written {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
