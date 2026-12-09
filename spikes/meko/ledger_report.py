"""Print metered-quota usage against the research budget and per-call latency (p50 / min / max).
Makes no API calls. Reads your own runs' ledger if it exists, otherwise the committed research
run (out/ledger_snapshot.jsonl). Pass --snapshot to force the research run."""
import statistics
import sys

from meko_client import BUDGET, LEDGER, LEDGER_SNAPSHOT, latencies, usage

ledger = LEDGER_SNAPSHOT if ("--snapshot" in sys.argv or not LEDGER.exists()) else LEDGER
print(f"Ledger: {ledger.name}")
print("Quota usage (research budget):")
for k, v in usage(ledger).items():
    print(f"  {k:22} {v:4} / {BUDGET[k]}")
print()
print("Latency per call (ok calls only, ms):")
print(f"  {'call':45} {'n':>3} {'p50':>7} {'min':>7} {'max':>7}")
for name, xs in sorted(latencies(ledger).items()):
    print(f"  {name:45} {len(xs):3} {statistics.median(xs):7.0f} {min(xs):7.0f} {max(xs):7.0f}")
