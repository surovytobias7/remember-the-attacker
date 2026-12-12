"""On-disk cache of validated model answers, so a stopped model run resumes without repeating
answered calls.

An answer is stored under the hash of everything that determines it: the run it belongs to (its
scope), the model id, the CLI version, the effort, the agent's pinned configuration hash (flags,
settings, schema and system prompt), and the exact case input. The full determinants are stored
with the answer and compared on every read, so a changed prompt, schema, CLI or input never gets
an old answer, even on a hash collision or a hand-edited file. Only answers that passed
validation are stored; a failed call is never cached and is asked again on resume.

Each answer is one small JSON file, written atomically (a temporary file, then a rename), so a run
killed mid-write leaves either the old state or the new one. An unreadable file counts as a miss
and is overwritten. The cache holds case inputs (safe event fields only, as the model sees them)
and answers; no decision, score, label or campaign. It lives under ``data/generated`` (ignored by
git).
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from collections.abc import Mapping
from pathlib import Path
from typing import Any

DEFAULT_CACHE_DIR = Path("data/generated/model-cache")


def cache_key(determinants: Mapping[str, Any]) -> str:
    text = json.dumps(determinants, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class AnswerCache:
    def __init__(self, root: Path = DEFAULT_CACHE_DIR) -> None:
        self.root = root

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    def get(self, determinants: Mapping[str, Any]) -> Mapping[str, Any] | None:
        """The stored reply (``{"answer": ..., "model": ...}``) for exactly these determinants."""
        try:
            data = json.loads(self._path(cache_key(determinants)).read_text("utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or data.get("determinants") != json.loads(json.dumps(determinants)):
            return None
        reply = data.get("reply")
        return reply if isinstance(reply, dict) else None

    def put(self, determinants: Mapping[str, Any], reply: Mapping[str, Any], meta: Mapping[str, Any]) -> None:
        path = self._path(cache_key(determinants))
        path.parent.mkdir(parents=True, exist_ok=True)
        staged = path.with_name(f".{path.stem}.{secrets.token_hex(4)}.tmp")
        record = {"determinants": determinants, "reply": reply, "meta": meta}
        staged.write_text(json.dumps(record, sort_keys=True, ensure_ascii=True), encoding="utf-8")
        try:
            os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)

    def __len__(self) -> int:
        return sum(1 for _ in self.root.glob("*/*.json")) if self.root.exists() else 0
