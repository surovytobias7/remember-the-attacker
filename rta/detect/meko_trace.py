"""Opt-in Meko trace extras: a case-file artifact per decision turn, and the model's token usage.

Off in every arm, the harness, the pilot, the stress and the poisoning runs; only the demo turns it
on (``replay_world(..., meko_trace=True)``; docs/detection.md, "Case files and token usage"). It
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

**Token usage.** With model agents, every CLI call's token counts are sent with
``track_token_usage`` from the calling channel agent's gateway, one record per answering model,
right after the agent's observation (calls a parallel prefetch made earlier go with the first
update), and the same numbers are kept in the run's statistics. Input counts cache reads and cache
writes as ``rta.eval.runs`` does. Rules agents make no model call, so no record is made.

Tracking stops when a run's real replay ends, and also, with the queued usage dropped, when a
replay fails or a prefetch's calls fail (``ModelClient.prefetch``). A real replay claims the run's
queued usage before anything else (``claim_usage``): with the extras it is that replay's to send,
without them it is dropped and tracking stops. So a replay that fails at any point, setup
included, leaves nothing queued for a later run of the same client and run id.

Neither tool is metered by the ledger (``ledger.TOOL_BUCKETS``), and neither is retried when its
outcome is unknown (``transport.REPEATABLE_TOOLS``).
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from rta.detect.agents import Observation, PatternMatch
from rta.detect.behaviour import Corroboration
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


def claim_usage(runner: Any, run_id_of: Callable[[], str], *, enabled: bool) -> list[dict[str, Any]]:
    """Called first by a replay, before anything can fail or suspend: the usage queued for the run
    (by a prefetch's calls) leaves the client. With the extras it is returned for this replay's
    trace to send, and tracking goes on; without them it is dropped and tracking stops. A prefetch's
    collecting replay claims nothing, and neither does a runner that keeps no usage."""
    if not hasattr(runner, "take_usage") or runner.collecting:
        return []
    try:
        run_id = run_id_of()
    except ValueError:  # arguments no run accepts: the replay refuses them next
        return []
    if not enabled:
        runner.untrack_usage(run_id)
        return []
    runner.track_usage(run_id)
    return runner.take_usage(run_id)


def open_trace(
    run_id: str,
    gateways: Mapping[str, MemoryGateway],
    client: Any,
    *,
    enabled: bool,
    claimed: Sequence[Mapping[str, Any]] = (),
) -> MekoTrace | None:
    """The run's trace extras with the usage the replay claimed (``claim_usage``), or None when
    they are off."""
    return MekoTrace(run_id, gateways, client, claimed=claimed) if enabled else None


class MekoTrace:
    """One run's case files and token records. ``gateways`` are the run's (empty with memory off);
    ``client`` is its model client, or None for rules agents or a bare runner."""

    def __init__(
        self,
        run_id: str,
        gateways: Mapping[str, MemoryGateway],
        client: Any = None,
        *,
        claimed: Sequence[Mapping[str, Any]] = (),
    ) -> None:
        self.run_id = run_id
        self.gateways = gateways
        self.client = client
        self.files: list[dict[str, Any]] = []  # the case files, in replay order
        self.stored = 0
        self.tokens: list[dict[str, Any]] = []
        self._reported = 0  # token records already named on a trace line
        self._claimed = list(claimed)  # queued before the replay started (a prefetch's calls)
        if client is not None:
            client.track_usage(run_id)

    async def case_file(self, case: dict[str, Any]) -> dict[str, Any]:
        """Store one case file; returns what the decision turn's metadata and trace line carry:
        its filename, sha256 and artifact id (None with memory off or a degraded gateway)."""
        filename = f"{case['case_id']}.{case['event_id']}.json"
        sha256 = case_file_sha256(case)
        artifact_id = None
        decider = self.gateways.get("decider")
        if decider is not None:
            stored = await decider.put_case_file(filename, case)
            if stored is not None:
                if stored.sha256 != sha256:  # pragma: no cover - one encoding, so never
                    raise RuntimeError("the gateway stored other bytes than the case file's")
                artifact_id = stored.artifact_id
                self.stored += 1
        self.files.append(case)
        return {"filename": filename, "sha256": sha256, "artifact_id": artifact_id}

    async def flush_tokens(self) -> None:
        """Send the token counts of every model call made since the last flush, and keep them. A
        prefetch's collecting replay makes no call and takes nothing: what an earlier prefetch's
        calls queued is left for the run's real replay."""
        if self.client is None or self.client.collecting:
            return
        calls, self._claimed = [*self._claimed, *self.client.take_usage(self.run_id)], []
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
        """Flush the last token counts and return the run's statistics. A prefetch's collecting
        replay keeps tracking, so the calls the prefetch then makes reach the run's real replay."""
        await self.flush_tokens()
        if self.client is not None and not self.client.collecting:
            self.client.untrack_usage(self.run_id)
        return self.summary()

    def abandon(self) -> None:
        """The replay failed or was cancelled: stop tracking and drop the queued usage, so no later
        run of the same client and run id is credited with this run's calls."""
        if self.client is not None:
            self.client.untrack_usage(self.run_id)

    def summary(self) -> dict[str, Any]:
        return {
            "case_files": len(self.files),
            "artifacts_stored": self.stored,
            "token_records": len(self.tokens),
            "token_records_sent": sum(1 for t in self.tokens if t["sent"]),
            "input_tokens": sum(t["input_tokens"] for t in self.tokens),
            "output_tokens": sum(t["output_tokens"] for t in self.tokens),
            "token_usage": self.tokens,
        }
