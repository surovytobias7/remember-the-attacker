"""``rta libraryranking``: whether live Meko's lower score for a pattern with every word of the question
explains what it answered from the pattern library, counted offline from the committed live answers
(docs/library-ranking.md). ``rta.detect.library_ranking`` does the work."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from pathlib import Path
from typing import Any

READINGS = {"plain_words": "plain words", "mem0_words": "mem0's words"}
SEARCHES = {
    "fakemeko_as_it_is": "FakeMeko as it is",
    "plain_words": "the measured score, plain words",
    "mem0_words": "the measured score, mem0's words",
    "shortest_first": "the shortest texts first",
    "three_at_random": "three at random",
}


def register(commands: argparse._SubParsersAction) -> None:
    ranking = commands.add_parser(
        "libraryranking",
        help="whether live Meko's search order explains its answers from the pattern library, counted offline"
        " from the answers of the live run (docs/library-ranking.md)",
    )
    ranking.add_argument(
        "--out", type=Path, default=Path("data/generated/libraryranking"),
        help="output directory (default %(default)s, ignored by git)",
    )  # fmt: skip
    ranking.set_defaults(handler=_ranking)


def _ranking(args: argparse.Namespace) -> int:
    import asyncio

    from rta.detect import library, library_ranking
    from rta.world.generator import dumps_json

    print(f"reading the {len(library.SEEDS)} development worlds ...", flush=True)

    async def count() -> dict[str, Any]:
        worlds = [await library.read_world(seed) for seed in library.SEEDS]
        return await library_ranking.study(worlds, library_ranking.ANSWERS.read_text("utf-8").splitlines())

    counted = asyncio.run(count())
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "library-ranking.json").write_bytes(dumps_json(counted))
    _print(counted)
    print(f"written to {args.out / 'library-ranking.json'}")
    return 0


def _print(counted: Mapping[str, Any]) -> None:
    print(f"\npatterns with every word of the question, in live Meko's {counted['questions']} answers")
    for reading, name in READINGS.items():
        full = counted["full_patterns"][reading]
        print(f"  {name + ':':<14}{full['full_in_the_answers']} of {full['places']} places, by chance"
              f" {full['by_chance']} (p = {full['other_names']['p']:.4f}, stricter"
              f" {full['other_questions']['p']:.2f})")  # fmt: skip
    print(f"\n{'compared with live Meko':<34}{'texts shared, of 3':>19}{'all, in order':>15}"
          f"{'updates served':>16}{'the same verdict':>18}")  # fmt: skip
    for search, name in SEARCHES.items():
        row = counted["agreement"][search]
        print(f"{name:<34}{row['by_text']['mean']:>19}{row['all_texts_in_order']:>15}"
              f"{row['updates_served']:>16}{row['updates_that_agree']:>18}")  # fmt: skip
    print(f"{'live Meko':<34}{'':>34}{counted['live']['updates_served']:>16}{f'of {counted["updates"]}':>18}")
    for reading, name in READINGS.items():
        print(f"\nthe lowered score, {name}: {counted['verdict'][reading]}", end="")
    extra = counted["extra_word"]
    print("\n\nupdates served on FakeMeko without and with one more word in the question")
    for reading, name in READINGS.items():
        print(f"  {name + ':':<14}{extra[reading]['without']}, {extra[reading]['with']}")
    print("With the word it is FakeMeko as it is, by construction: a prediction for live Meko, not a result.")
    print("Exploratory, on development worlds: not a result of the study.")
