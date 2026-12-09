"""05 - Confirmed attack patterns in their own datapack: semantic recall with different
wording, memory_search vs context_search scores / match_quality, cross-datapack leak
check, then memory_promote and what "learnings" look like.

Metered: 4 memory_add (first run), ~5 memory_search, ~6 context_search.
"""
import asyncio
import json

from meko_client import MekoMCP, dump, ensure_conversation, load_state, p, rest, run, save_state

PATTERNS = [
    ("P-001", "Confirmed ATO pattern P-001 'device change followed by account recovery request': a login "
              "from a never-before-seen device is followed within 30 minutes by an account recovery request "
              "(password reset, email change or phone change). Action: hold outgoing payments and require "
              "step-up verification on the old trusted device."),
    ("P-002", "Confirmed ATO pattern P-002 'SIM swap then high-value transfer': the customer's mobile number "
              "is ported to a new SIM or carrier, SMS one-time codes start succeeding from a new handset, and "
              "a large transfer to a first-time beneficiary follows within 2 hours. Action: freeze transfers "
              "to new payees for 24 hours."),
    ("P-003", "Confirmed ATO pattern P-003 'credential stuffing burst': hundreds of failed logins across many "
              "accounts from a small pool of residential proxy IPs, followed by a few successful logins with "
              "no MFA challenge. Action: force password reset and block the proxy ASN."),
    ("P-004", "Confirmed ATO pattern P-004 'support-channel social engineering': a caller claiming a lost "
              "phone fails knowledge-based questions but pressures the agent to update contact details. "
              "Action: refuse contact changes without in-app confirmation."),
]
QUERIES = {
    "paraphrase_p001": "new device login then password reset from a new email",
    "paraphrase_p002": "phone number moved to another carrier and then a big wire to a new recipient",
    "paraphrase_p004": "someone on the phone says they lost their mobile and wants the email changed",
    "unrelated": "best pizza dough recipe with mozzarella",
}


def top(res, bucket=None):
    rows = res.get("results", []) if isinstance(res, dict) else []
    if bucket:
        rows = rows.get(bucket, []) if isinstance(rows, dict) else []
    return [(round(r.get("score") or 0, 3), (r.get("memory") or r.get("content") or r.get("text") or "")[:60])
            for r in rows]


async def main():
    st = load_state()
    pat, sig = st["dp_patterns"], st["dp_signals"]
    out = {"queries": {}}
    async with MekoMCP("pattern-curator") as m:
        if st.get("p001_promoted"):
            raise SystemExit("P-001 was already promoted (irreversible), so a rerun would measure a "
                             "post-promotion baseline. Use fresh datapacks to repeat this test.")
        cid = await ensure_conversation(m, "conv_patterns", pat, "pattern_curator", "confirmed ATO patterns")
        if not st.get("pattern_ids"):
            ids = {}
            for pid, text in PATTERNS:
                r = await m.call("memory_add", {"text": text, "conversation_id": cid, "datapack_id": pat,
                                                "agent_id": "pattern_curator",
                                                "metadata": json.dumps({"kind": "confirmed_pattern",
                                                                        "pattern_id": pid, "confirmed": True})})
                ids[pid] = r["results"][0]["id"]
            st = save_state(pattern_ids=ids)
            await asyncio.sleep(3)

        for name, q in QUERIES.items():
            ms = await m.call("memory_search", {"query": q, "conversation_id": cid, "datapack_id": pat,
                                                "agent_id": "transaction_agent", "limit": 3})
            ms_lat = m.last_ms
            cs = await m.call("context_search", {"query": q, "conversation_id": cid, "datapack_id": pat,
                                                 "agent_id": "transaction_agent", "limit": 3})
            print(f"\n## {name}: {q!r}")
            print(f"  memory_search ({ms_lat:.0f} ms): {top(ms)}")
            print(f"  context_search ({m.last_ms:.0f} ms): quality={cs.get('match_quality')} "
                  f"hint={cs.get('agent_hint')!r}")
            print(f"     memory bucket: {top(cs, 'memory')}")
            out["queries"][name] = {"query": q, "memory_search": ms, "context_search": cs}

        # leak check the other way: a pattern-style query against the signals datapack
        cs = await m.call("context_search", {"query": QUERIES["paraphrase_p001"], "conversation_id": cid,
                                             "datapack_id": sig, "limit": 3})
        print(f"\n## same P-001 query against SIGNALS datapack: quality={cs.get('match_quality')} "
              f"{top(cs, 'memory')}")
        out["signals_for_pattern_query"] = cs

        # promote P-001 -> learnings
        r = await m.call("memory_promote", {"conversation_id": cid, "datapack_id": pat,
                                            "memory_ids": [st["pattern_ids"]["P-001"]],
                                            "agent_id": "pattern_curator"}, raise_on_error=False)
        print(f"\nmemory_promote P-001 ({m.last_ms:.0f} ms):"); p(r)
        out["promote"] = r
        if not (isinstance(r, dict) and r.get("error")):
            save_state(p001_promoted=True)
        await asyncio.sleep(5)
        r = await m.call("memory_get_all", {"conversation_id": cid, "datapack_id": pat, "promoted": True})
        print("memory_get_all promoted=True:"); p(r, 3000)
        out["promoted_list"] = r
        r = await m.call("memory_get_all", {"conversation_id": cid, "datapack_id": pat})
        print("memory_get_all (regular) count:", r.get("total") if isinstance(r, dict) else r)
        out["regular_after_promote"] = r
        cs = await m.call("context_search", {"query": QUERIES["paraphrase_p001"], "conversation_id": cid,
                                             "datapack_id": pat, "limit": 3})
        print(f"context_search P-001 after promote: quality={cs.get('match_quality')}"); p(cs, 5000)
        out["context_after_promote"] = cs
    code, body = rest("GET", f"/datapacks/{pat}")
    print("REST datapack counts:", {k: body["data"].get(k) for k in
                                    ("memory_count", "learnings_count", "knowledge_count",
                                     "collective_memory_count")})
    out["datapack_counts"] = body
    code, body = rest("GET", f"/memories?datapack_id={pat}&scope=learnings")
    print("REST GET /memories?scope=learnings ->", code); p(body, 3000)
    out["rest_learnings"] = body
    dump("05_patterns_semantic", out)


if __name__ == "__main__":
    run(main())
