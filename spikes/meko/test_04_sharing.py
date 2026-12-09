"""04 - Sharing and isolation: a second "agent" (device-agent) reads what login-agent wrote;
agent_id filtering; datapack isolation; metadata round trip; cross-agent update.

Metered: ~5 memory_search, 2 context_search.
"""
import json

from meko_client import MekoMCP, dump, ensure_conversation, load_state, p, require, run

Q = "suspicious login for C-1042 from an unknown device"


def brief(res):
    rows = res.get("results", []) if isinstance(res, dict) else []
    return [{k: r.get(k) for k in ("id", "memory", "score", "agent_id", "metadata", "match_quality")
             if k in r} for r in rows]


async def main():
    st = load_state()
    sig, pat = st["dp_signals"], st["dp_patterns"]
    fact_id = require(st, "mem_login_fact", "test_03_memory_add.py")
    dup_id = require(st, "mem_login_dup", "test_03_memory_add.py")
    out = {}
    async with MekoMCP("device-agent") as m:
        cid = await ensure_conversation(m, "conv_device", sig, "device_agent", "device agent session C-1042")
        st = load_state()

        r = await m.call("memory_get_by_id", {"memory_id": fact_id,
                                              "conversation_id": cid, "datapack_id": sig})
        print("[a] get_by_id of login_agent memory with metadata:"); p(r)
        out["get_by_id_with_metadata"] = r

        r = await m.call("memory_search", {"query": Q, "conversation_id": cid, "agent_id": "device_agent",
                                           "datapack_id": sig, "limit": 5})
        print(f"[b] memory_search in signals as device_agent ({m.last_ms:.0f} ms):"); p(r, 6000)
        out["search_signals_as_device"] = r

        r = await m.call("memory_search", {"query": Q, "conversation_id": cid, "agent_id": "device_agent",
                                           "datapack_id": pat, "limit": 5})
        print(f"[c] same query in PATTERNS datapack ({m.last_ms:.0f} ms):"); p(brief(r))
        out["search_patterns_leak_check"] = r

        r = await m.call("memory_search", {"query": Q, "conversation_id": cid, "datapack_id": sig,
                                           "run_id": st["conv_device"], "limit": 5})
        print(f"[d] memory_search filtered by run_id=<device conv, which has no memories>: {brief(r)}")
        out["search_run_id_device_conv"] = r

        r = await m.call("memory_search", {"query": Q, "conversation_id": cid, "datapack_id": sig,
                                           "run_id": st["conv_login"], "limit": 5})
        print(f"[e] memory_search filtered by run_id=<login conv>: {len(brief(r))} rows")
        out["search_run_id_login_conv"] = r

        r = await m.call("context_search", {"query": Q, "conversation_id": cid, "agent_id": "device_agent",
                                            "datapack_id": sig, "limit": 5})
        print(f"[f] context_search as device_agent ({m.last_ms:.0f} ms):"); p(r, 8000)
        out["context_search_as_device"] = r

        r = await m.call("context_search", {"query": Q, "conversation_id": cid,
                                            "agent_id": "nonexistent_agent_xyz", "datapack_id": sig,
                                            "limit": 5})
        print(f"[g] context_search as unknown agent_id ({m.last_ms:.0f} ms):"); p(r, 3000)
        out["context_search_unknown_agent"] = r

        # cross-datapack id lookup: memory from signals requested with patterns datapack id
        r = await m.call("memory_get_by_id", {"memory_id": fact_id,
                                              "conversation_id": cid, "datapack_id": pat},
                         raise_on_error=False)
        print("[h] get_by_id of a signals memory via patterns datapack:"); p(r)
        out["get_by_id_wrong_datapack"] = r

        # cross-agent update: device_agent edits login_agent's duplicate row
        r = await m.call("memory_update", {"memory_id": dup_id,
                                           "text": f"[dup of {fact_id[:8]}] Login signal C-1042 02:14 UTC new device "
                                                   "fp-9f3a, Lagos IP, MFA failed twice then passed.",
                                           "conversation_id": cid, "agent_id": "device_agent",
                                           "datapack_id": sig}, raise_on_error=False)
        print(f"[i] memory_update by another agent ({m.last_ms:.0f} ms):"); p(r)
        out["cross_agent_update"] = r
        r = await m.call("memory_get_by_id", {"memory_id": dup_id,
                                              "conversation_id": cid, "datapack_id": sig})
        print("[j] after update:"); p(r)
        out["after_update"] = r
    dump("04_sharing", out)


if __name__ == "__main__":
    run(main())
