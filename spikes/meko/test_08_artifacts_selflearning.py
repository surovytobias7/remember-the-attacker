"""08 - Artifacts (JSON case report put/get, idempotency, cross-datapack), self-learning
tools, the REST search log, the conversation cache of context_search, and whether a
promoted pattern is found by context_search when the query uses its own wording.

Metered: 3 context_search.
"""
import base64
import json

from meko_client import MekoMCP, dump, load_state, p, rest, run, save_state, fill_ids

REPORT = {
    "case_id": "ATO-0007", "customer_id": "C-1042", "decision": "hold", "risk": 0.91,
    "matched_patterns": ["P-001", "P-004"],
    "signals": [
        {"agent": "login_agent", "memory_id": "<mem_login_fact>", "ts": "02:14Z"},
        {"agent": "support_agent", "memory_id": "<mem_support_call>", "ts": "02:31Z"},
        {"agent": "transaction_agent", "memory_id": "<mem_transaction>", "ts": "02:40Z"},
    ],
    "confirmed_by": "analyst:jana", "synthetic": True,
}


async def main():
    st = load_state()
    report = fill_ids(REPORT, st)
    sig, pat, cid = st["dp_signals"], st["dp_patterns"], st["conv_case"]
    out = {}
    raw = json.dumps(report, indent=2).encode()
    async with MekoMCP("decision-agent") as m:
        args = {"filename": "ATO-0007-case-report.json", "content_type": "application/json",
                "content_base64": base64.b64encode(raw).decode(), "conversation_id": cid,
                "datapack_id": sig, "agent_id": "decision_agent"}
        r1 = await m.call("artifact_put", args)
        print(f"artifact_put ({m.last_ms:.0f} ms):"); p(r1)
        r2 = await m.call("artifact_put", args)
        print("artifact_put same bytes again:"); p(r2)
        out["put"], out["put_again"] = r1, r2
        h = r1.get("content_hash")
        g = await m.call("artifact_get", {"content_hash": h, "conversation_id": cid, "datapack_id": sig})
        body = base64.b64decode(g.get("content_base64") or "").decode() if isinstance(g, dict) else ""
        print(f"artifact_get ({m.last_ms:.0f} ms): keys={list(g) if isinstance(g, dict) else g} "
              f"roundtrip_equal={body == raw.decode()}")
        out["get_meta"] = {k: v for k, v in g.items() if k != "content_base64"} if isinstance(g, dict) else g
        g2 = await m.call("artifact_get", {"content_hash": h, "conversation_id": cid, "datapack_id": pat},
                          raise_on_error=False)
        print("artifact_get from the OTHER datapack:",
              {k: v for k, v in g2.items() if k != "content_base64"} if isinstance(g2, dict) else g2)
        out["get_other_datapack"] = {k: v for k, v in g2.items() if k != "content_base64"} \
            if isinstance(g2, dict) else g2

        for tool, a in (("selflearning_status", {"datapack_id": sig}),
                        ("selflearning_status", {"datapack_id": pat}),
                        ("selflearning_query_log", {"datapack_id": pat}),
                        ("selflearning_shortfalls", {"datapack_id": pat, "todo_id": "add_context"})):
            r = await m.call(tool, {**a, "conversation_id": cid}, raise_on_error=False)
            print(f"\n{tool} {a} ({m.last_ms:.0f} ms):"); p(r, 3500)
            out[f"{tool}_{a['datapack_id'][:8]}"] = r
            if tool == "selflearning_shortfalls" and isinstance(r, dict):
                entries = r.get("examples") or r.get("searches") or []
                weak = [e.get("log_id") for e in entries if isinstance(e, dict) and e.get("log_id")]
                if weak:
                    save_state(weak_log_id=weak[0])

        # conversation cache: query close to a stored turn input, with a permissive distance
        r = await m.call("context_search", {
            "query": "Case ATO-0007 for customer C-1042 signals new device Lagos email change SEPA",
            "conversation_id": cid, "datapack_id": sig, "force_source": "conversation",
            "conversation_hit_distance": 1.0, "limit": 3})
        print("\ncontext_search conversation-only, hit_distance=1.0:"); p(r, 4000)
        out["conversation_cache"] = r

        # promoted P-001 with its own wording vs paraphrase
        for q in ("device change followed by account recovery request",
                  "login from a never-before-seen device followed by an account recovery request"):
            r = await m.call("context_search", {"query": q, "conversation_id": st["conv_patterns"],
                                                "datapack_id": pat, "limit": 3})
            kb = r.get("results", {}).get("knowledge_base") or []
            mem = r.get("results", {}).get("memory") or []
            print(f"\ncontext_search {q!r}: quality={r.get('match_quality')} "
                  f"kb={[(round(x.get('distance', 0), 3), x.get('chunk_text', '')[:50]) for x in kb]} "
                  f"mem={[(round(x.get('score', 0), 3), x.get('memory', '')[:40]) for x in mem]}")
            out.setdefault("promoted_recheck", {})[q] = r

    code, body = rest("GET", f"/datapacks/{sig}/artifacts")
    print("\nREST artifacts list:"); p(body, 1500)
    out["rest_artifacts"] = body
    code, body = rest("GET", f"/datapacks/{pat}/search-log")
    print("\nREST patterns search-log (first 3 rows):"); p((body.get("data") or {}).get("rows", [])[:3], 3000)
    out["rest_search_log_patterns"] = body
    dump("08_artifacts_selflearning", out)


if __name__ == "__main__":
    run(main())
