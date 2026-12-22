"""FakeMeko's search log and the two self-learning tools the retrieval gaps use.

Modelled from one hands-on session (``spikes/meko/out/08_artifacts_selflearning.json`` and
``09_promoted_and_verify.json``) and the tools' own descriptions (``tools_schema.json``), never run
live from this code. What was recorded or documented, and is modelled:

- every ``context_search`` is logged, no other search is; a row has the query, the best score of any
  bucket (four decimals), its source, the number of results, a band and a reason;
- bands: ``high`` from 0.75, ``mid`` from 0.50, else ``low``; reasons ``partial_match`` (mid),
  ``weak_match`` (low) and ``nothing_matched`` (no result);
- ``selflearning_query_log`` lists the rows newest first, 10 a page, ``low`` ones unless ``band`` asks
  for others;
- ``selflearning_verify`` saves a logged search, replays it, compares the best scores and answers a
  verdict. Any gain is ``improved``: Meko called 0.3999 to 0.4 so. The replay is a real search (it
  counts against the search quota) and is not logged.

What was not recorded, and is a guess: the verdicts other than ``improved``, a second replay of the
same search, and a search that first found nothing (a missing score counts as 0). Left out: the
rows' timestamps and to-dos, the owner role the tools need and the limit of 10 replays a minute.
Scores are FakeMeko's word cosine, so a band here says nothing about Meko's.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from rta.memory.errors import MekoError

_NAMESPACE = uuid.UUID("0d2f6f0a-6a53-4d0b-8c0e-2b8d9d1f7a35")
HIGH, MID = 0.75, 0.50
PAGE_SIZE = 10
BANDS = ("low", "mid", "high")


def band_of(score: float | None) -> str:
    if score is None or score < MID:
        return "low"
    return "high" if score >= HIGH else "mid"


def _best(results: Mapping[str, Any]) -> tuple[float | None, str | None, int]:
    """The best score of any bucket, its bucket, and how many results there were."""
    rows = [
        (row["score"], source) for source in ("memory", "knowledge_base") for row in results.get(source) or []
    ]
    if not rows:
        return None, None, 0
    score, source = max(rows, key=lambda r: r[0])  # the first of equals: memory before a passage
    return round(score, 4), source, len(rows)


@dataclass
class SearchLog:
    """One FakeMeko's search log. Its ids come from a count of its own, so logging a search moves no
    memory id and no tie order."""

    rows: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # datapack -> rows, oldest first
    runs: Counter[str] = field(default_factory=Counter)  # log id -> replays

    def record(self, args: Mapping[str, Any], results: Mapping[str, Any]) -> None:
        score, source, count = _best(results)
        rows = self.rows.setdefault(args["datapack_id"], [])
        band = band_of(score)
        reason = {"high": None, "mid": "partial_match", "low": "weak_match"}[band]
        rows.append(
            {
                "id": str(uuid.uuid5(_NAMESPACE, f"search:{args['datapack_id']}:{len(rows) + 1}")),
                "query": args["query"],
                "band": band,
                "best_score": score,
                "best_source": source,
                "result_count": count,
                "reason": reason if count else "nothing_matched",
                "category": "coverage" if band != "high" else None,
                "agent_id": args.get("agent_id"),
            }
        )

    def query_log(self, args: Mapping[str, Any]) -> dict[str, Any]:
        asked = str(args.get("band") or "low")
        bands = set(BANDS) if asked == "all" else {b.strip() for b in asked.split(",")}
        if not bands <= set(BANDS):
            raise MekoError("selflearning_query_log", "unknown band")
        page = int(args.get("page") or 1)
        found = [r for r in reversed(self.rows.get(args["datapack_id"], [])) if r["band"] in bands]
        chosen = found[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
        return {
            "datapack_id": args["datapack_id"],
            "band": asked,
            "page": page,
            "page_size": PAGE_SIZE,
            "total": len(found),
            "has_more": page * PAGE_SIZE < len(found),
            "rows": [dict(r) for r in chosen],
        }

    def verify(
        self, args: Mapping[str, Any], search: Callable[[Mapping[str, Any]], Mapping[str, Any]]
    ) -> dict[str, Any]:
        """Replay a logged search with ``search`` (FakeMeko's own, unlogged) and compare."""
        log_id, datapack = args.get("log_id"), args["datapack_id"]
        logged = next((r for r in self.rows.get(datapack, []) if r["id"] == log_id), None)
        if logged is None:
            raise MekoError("selflearning_verify", "no logged search with this log_id")
        score, _, _ = _best(search({"query": logged["query"], "datapack_id": datapack}))
        self.runs[logged["id"]] += 1
        was, now = logged["best_score"] or 0.0, score or 0.0
        return {
            "datapack_id": datapack,
            "test_prompt_id": str(uuid.uuid5(_NAMESPACE, f"prompt:{logged['id']}")),
            "query": logged["query"],
            "before": {
                "run_no": None,
                "band": logged["band"],
                "best_score": logged["best_score"],
                "source": "baseline",
            },
            "after": {"run_no": self.runs[logged["id"]], "band": band_of(score), "best_score": score},
            "outcome": "improved" if now > was else "worse" if now < was else "no_change",
        }
