"""``rta charts``: draw the frozen v1 result charts from the evaluator's report.

It reads an ``eval.json`` that ``rta eval --frozen`` wrote and draws three PNGs into ``--out``. It
runs nothing, replays nothing and calls no model or Meko: it only reads the report.
"""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    charts = commands.add_parser(
        "charts",
        help="draw the frozen result charts (PNG) from an eval.json written by `rta eval --frozen`",
    )
    charts.add_argument(
        "--report", type=Path, required=True, help="the eval.json that `rta eval --frozen` wrote"
    )
    charts.add_argument(
        "--out", type=Path, required=True, help="directory for the PNGs (docs/images/results for the docs)"
    )
    charts.set_defaults(handler=_charts)


def _charts(args: argparse.Namespace) -> int:
    from rta.eval.charts import ResultsError, load_results, write_charts

    try:
        results = load_results(args.report)
    except ResultsError as exc:
        print(f"rta charts: {exc}")
        return 2
    if importlib.util.find_spec("PIL") is None:
        print("rta charts draws with Pillow, part of the ui extra: uv run --extra ui rta charts ...")
        return 2
    for path in write_charts(results, args.out):
        print(f"written {path}")
    return 0
