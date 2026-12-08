"""Print metered-quota usage against the research budget and per-call latency (p50 / min / max)
from out/ledger.jsonl. Makes no API calls."""
import statistics

from meko_client import BUDGET, latencies, usage

print("Quota usage (research budget):")
for k, v in usage().items():
    print(f"  {k:22} {v:4} / {BUDGET[k]}")
print("\nLatency per call (ok calls only, ms):")
print(f"  {'call':45} {'n':>3} {'p50':>7} {'min':>7} {'max':>7}")
for name, xs in sorted(latencies().items()):
    print(f"  {name:45} {len(xs):3} {statistics.median(xs):7.0f} {min(xs):7.0f} {max(xs):7.0f}")
