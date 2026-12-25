"""Opt-in Meko trace extras: a case-file artifact per decision turn, and the model's token usage.

Off in every arm, the harness, the pilot, the stress and the poisoning runs; only the demo and the
live showcase turn it on (``replay_world(..., meko_trace=True)``; docs/detection.md, "Case files and
token usage"), and so does the exchange if it is asked to (``rta.detect.exchange_record``). It
runs after the score, the action and the guard are set, and nothing reads it back, so it changes no
decision, memory read or write, or turn count.

**Case files.** At each case update the pipeline builds a case file: deterministic JSON holding the
run id, the case and event ids, the evidence ids, the signal names, each channel's risk and signal
names, the recalled and the accepted pattern ids, a corroboration's evidence, the score, the action
and the guard verdict. It holds no label, no account id and no text: no reasoning, no model
rationale, no memory text. The gateway stores it with ``artifact_put`` in the signals datapack under
the decider's conversation (``MemoryGateway.put_case_file``), and its sha256 goes into the decision
turn's metadata, so the turn and the artifact link up. Meko addresses artifacts by the same sha256,
so anyone holding the case file can check it against the turn. With memory off there is no gateway:
the case file and its sha256 are kept locally only.

**Token usage.** With model agents, every CLI call the replay makes has its token counts sent
with ``track_token_usage`` from the calling channel agent's gateway, one record per answering
model, right after the agent's observation, and the same numbers are kept in the run's statistics.
Input counts cache reads and cache writes as ``rta.eval.runs`` does. Rules agents make no model
call, so no record is made.

The model client keeps an append-only log of each call's usage per run
(``ModelClient.usage_log``), and a trace reads only the calls logged after it started, from its own
cursor. Nothing is switched on, drained or handed from one replay to another, so a replay that
fails or is cancelled anywhere cannot credit another with its calls. Calls a parallel prefetch makes
before the replay are therefore outside every trace: they are in the model record's token totals
but not sent. Runs on live Meko call the model one call at a time, inside the replay (evaluation
protocol, "Live runs call the model one call at a time"), so there every call is sent.

Neither tool is metered by the ledger (``ledger.TOOL_BUCKETS``), and neither is retried when its
outcome is unknown (``transport.REPEATABLE_TOOLS``).
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from rta.detect.agents import Observation, PatternMatch
from rta.detect.behaviour import Corroboration
from rta.memory.errors import MekoError
from rta.memory.gateway import MemoryGateway, case_file_content

CASE_FILE_VERSION = 1
# The CLI's usage keys per count, as ``rta.eval.runs.TOKEN_COLUMNS`` (a test keeps them equal).
INPUT_KEYS = ("inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
OUTPUT_KEYS = ("outputTokens",)


def case_file_sha256(case: Mapping[str, Any]) -> str:
    """The sha256 of the bytes the gateway stores for ``case`` (``case_file_content``)."""
    return hashlib.sha256(case_file_content(case)).hexdigest()


def build_case_file(
    *,
    run_id: str,
    case_id: str,
    event_id: str,
    ts: str,
    signals: Sequence[str],
    observations: Sequence[Observation],
    memories: Sequence[Mapping[str, Any]],
    patterns: Sequence[PatternMatch],
    corroboration: Corroboration | None,
    evidence_ids: Sequence[str],
    score: int,
    action: str,
    guard_ok: bool,
    independent: Sequence[str],
) -> dict[str, Any]:
    """One case update's case file (see the module docstring): ids, names and numbers only. A
    channel's signals are its observation's as validated (signal names from the fixed vocabulary,
    which a model agent may report beyond the case window), so the file says what was decided on."""
    recalled = sorted(
        {str(m["pattern_id"]) for m in memories if m.get("pack") == "patterns" and m.get("pattern_id")}
    )
    return {
        "version": CASE_FILE_VERSION,
        "run_id": run_id,
        "case_id": case_id,
        "event_id": event_id,
        "ts": ts,
        "signals": sorted(signals),
        "channels": [
            {
                "channel": o.channel,
                "risk": o.risk,
                "signals": sorted(o.signals),
                "evidence_ids": list(o.evidence_ids),
            }
            for o in observations
        ],
        "recalled_pattern_ids": recalled,
        "accepted_patterns": [
            {"pattern_id": p.pattern_id, "how": p.how, "evidence_ids": list(p.evidence_ids)} for p in patterns
        ],
        "corroboration": (
            {"evidence_ids": list(corroboration.evidence_ids), "matched_steps": corroboration.other_steps}
            if corroboration is not None
            else None
        ),
        "evidence_ids": list(evidence_ids),
        "score": score,
        "action": action,
        "guard": {"allows_block": guard_ok, "independent_channels": list(independent)},
    }


def _count(counts: Mapping[str, Any], keys: Sequence[str]) -> int:
    return sum(int(counts.get(k, 0) or 0) for k in keys)


def open_trace(
    run_id: str, gateways: Mapping[str, MemoryGateway], client: Any, *, enabled: bool
) -> MekoTrace | None:
    """The run's trace extras, or None when they are off."""
    return MekoTrace(run_id, gateways, client) if enabled else None


class MekoTrace:
    """One run's case files and token records. ``gateways`` are the run's (empty with memory off);
    ``client`` is its model client, or None for rules agents or a bare runner."""

    def __init__(self, run_id: str, gateways: Mapping[str, MemoryGateway], client: Any = None) -> None:
        self.run_id = run_id
        self.gateways = gateways
        self.client = client
        self.files: list[dict[str, Any]] = []  # the case files, in replay order
        self.stored = 0
        self.failed = 0  # case files Meko did not take (an explanation never fails a run)
        self.tokens: list[dict[str, Any]] = []
        self._reported = 0  # token records already named on a trace line
        # The client's calls of this run logged before the trace started are not this replay's.
        self._cursor = len(client.usage_log(run_id)) if client is not None else 0

    async def case_file(self, case: dict[str, Any]) -> dict[str, Any]:
        """Store one case file; returns what the decision turn's metadata and trace line carry:
        its filename, sha256 and artifact id (None with memory off, a degraded gateway or a failed
        call)."""
        filename = f"{case['case_id']}.{case['event_id']}.json"
        sha256 = case_file_sha256(case)
        artifact_id = None
        decider = self.gateways.get("decider")
        if decider is not None:
            try:
                stored = await decider.put_case_file(filename, case)
            except MekoError:  # not sent again when its outcome is unknown; nothing reads it back
                stored, self.failed = None, self.failed + 1
            if stored is not None:
                if stored.sha256 != sha256:  # pragma: no cover - one encoding, so never
                    raise RuntimeError("the gateway stored other bytes than the case file's")
                artifact_id = stored.artifact_id
                self.stored += 1
        self.files.append(case)
        return {"filename": filename, "sha256": sha256, "artifact_id": artifact_id}

    async def flush_tokens(self) -> None:
        """Send the token counts of every model call logged since the last flush, and keep them. A
        prefetch's collecting replay makes no call and records nothing."""
        if self.client is None or self.client.collecting:
            return
        log = self.client.usage_log(self.run_id)
        calls, self._cursor = log[self._cursor :], len(log)
        for call in calls:
            channel = call["channel"]
            gateway = self.gateways.get(channel, self.gateways.get("decider"))
            for model, counts in sorted(call["usage"].items()):
                record = {"channel": channel, "model": model, "input_tokens": _count(counts, INPUT_KEYS),
                          "output_tokens": _count(counts, OUTPUT_KEYS), "sent": False}  # fmt: skip
                if gateway is not None and not gateway.degraded:
                    await gateway.track_tokens(f"rta-{channel}", record["input_tokens"],
                                               record["output_tokens"], model=model)  # fmt: skip
                    record["sent"] = not gateway.degraded
                self.tokens.append(record)

    def update_tokens(self) -> dict[str, int]:
        """The token records sent to Meko since the last case update, per channel, for that update's
        trace line (so a count over shown trace lines leaves held-out events out)."""
        sent = Counter(t["channel"] for t in self.tokens[self._reported :] if t["sent"])
        self._reported = len(self.tokens)
        return dict(sorted(sent.items()))

    async def finish(self) -> dict[str, Any]:
        """Flush the last token counts and return the run's statistics."""
        await self.flush_tokens()
        return {
            "case_files": len(self.files),
            "artifacts_stored": self.stored,
            **({"artifacts_failed": self.failed} if self.failed else {}),
            "token_records": len(self.tokens),
            "token_records_sent": sum(1 for t in self.tokens if t["sent"]),
            "input_tokens": sum(t["input_tokens"] for t in self.tokens),
            "output_tokens": sum(t["output_tokens"] for t in self.tokens),
            "token_usage": self.tokens,
        }
