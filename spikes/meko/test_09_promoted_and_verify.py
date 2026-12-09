"""09 - Is a promoted memory's vector sane? (knowledgebase_search with a shortened
excerpt of the promoted text), and selflearning_verify replay of a weak search.

Metered: 1 knowledgebase_search, 1 replay (metered as a context_search).
"""
from meko_client import MekoMCP, dump, load_state, p, require, run

EXCERPT = ("Confirmed ATO pattern P-001 'device change followed by account recovery request': a login from a "
         "never-before-seen device is followed within 30 minutes by an account recovery request")


async def main():
    st = load_state()
    pat, cid = st["dp_patterns"], st["conv_patterns"]
    log_id = require(st, "weak_log_id", "test_08_artifacts_selflearning.py")
    out = {}
    async with MekoMCP("pattern-curator") as m:
        r = await m.call("knowledgebase_search", {"query": EXCERPT, "conversation_id": cid, "datapack_id": pat,
                                                  "limit": 5})
        print("knowledgebase_search, shortened excerpt of the promoted text:")
        for x in r.get("results", []):
            print(f"  distance={x.get('distance'):.3f} rerank={x.get('rerank_score'):.3f} "
                  f"src={x.get('metadata_filters', {}).get('source')} {x.get('chunk_text', '')[:70]!r}")
        out["kb_excerpt"] = r  # named "kb_exact" in the research run's saved output
        r = await m.call("selflearning_verify", {"datapack_id": pat, "conversation_id": cid,
                                                 "log_id": log_id},
                         raise_on_error=False)
        print(f"selflearning_verify ({m.last_ms:.0f} ms):"); p(r, 3000)
        out["verify"] = r
    dump("09_promoted_and_verify", out)


if __name__ == "__main__":
    run(main())
