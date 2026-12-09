"""03 - memory_add: what is stored, latency, agent identity, metadata, duplicates,
multi-fact extraction, and the `messages` form. Writes only to rta-research-signals.

Metered: ~7 memory_add.
"""
import asyncio
import json

from meko_client import MekoMCP, dump, ensure_conversation, load_state, p, run, save_state

LOGIN_FACT = ("Login signal: customer C-1042 signed in at 02:14 UTC from a never-seen device "
              "fingerprint fp-9f3a (Android 14) via IP 198.51.100.17 in Lagos; MFA failed twice then passed.")
MULTI_FACT = ("Support call for customer C-1042 at 02:31 UTC: caller asked to change the account email "
              "to c1042.secure@example.com, could not answer the second security question, and said they "
              "had lost their phone. Agent Mira escalated the call to the fraud queue.")


async def main():
    st = load_state()
    dp = st["dp_signals"]
    out = {}
    async with MekoMCP("login-agent") as m:
        cid = await ensure_conversation(m, "conv_login", dp, "login_agent", "login agent session C-1042")

        # 1) plain fact + metadata
        r = await m.call("memory_add", {
            "text": LOGIN_FACT, "conversation_id": cid, "agent_id": "login_agent", "datapack_id": dp,
            "metadata": json.dumps({"signal_type": "login", "customer_id": "C-1042",
                                    "risk_score": 0.72, "source_agent": "login_agent"})})
        print(f"[1] memory_add fact+metadata ({m.last_ms:.0f} ms):"); p(r)
        out["add_fact"] = {"ms": m.last_ms, "resp": r}
        save_state(mem_login_fact=r["results"][0]["id"])

        # 2) exact duplicate
        r = await m.call("memory_add", {"text": LOGIN_FACT, "conversation_id": cid,
                                        "agent_id": "login_agent", "datapack_id": dp})
        print(f"[2] memory_add exact duplicate ({m.last_ms:.0f} ms):"); p(r)
        out["add_duplicate"] = {"ms": m.last_ms, "resp": r}
        save_state(mem_login_dup=r["results"][0]["id"])

        # 3) multi-fact paragraph -> does an LLM split / rewrite it?
        r = await m.call("memory_add", {"text": MULTI_FACT, "conversation_id": cid,
                                        "agent_id": "support_agent", "datapack_id": dp,
                                        "metadata": json.dumps({"signal_type": "support_call",
                                                                "customer_id": "C-1042"})})
        print(f"[3] memory_add multi-fact as support_agent ({m.last_ms:.0f} ms):"); p(r)
        out["add_multi"] = {"ms": m.last_ms, "resp": r}
        save_state(mem_support_call=r["results"][0]["id"])

        # 4) messages form (chat history instead of text)
        msgs = [{"role": "user", "content": "Device agent: fingerprint fp-9f3a was first seen 3 minutes "
                                            "before the C-1042 login and is also linked to customer C-2210."},
                {"role": "assistant", "content": "Noted: shared device across two customers."}]
        r = await m.call("memory_add", {"text": "device link", "messages": json.dumps(msgs),
                                        "conversation_id": cid, "agent_id": "device_agent",
                                        "datapack_id": dp})
        print(f"[4] memory_add messages form as device_agent ({m.last_ms:.0f} ms):"); p(r)
        out["add_messages"] = {"ms": m.last_ms, "resp": r}

        # 5) no agent_id -> expected 'meko_agent' bucket
        r = await m.call("memory_add", {"text": "Transaction signal: C-1042 sent a 4,900 EUR SEPA "
                                                "transfer to a first-time payee IBAN LT00 0000 0000 0000 0000 "
                                                "at 02:40 UTC.",
                                        "conversation_id": cid, "datapack_id": dp})
        print(f"[5] memory_add without agent_id ({m.last_ms:.0f} ms):"); p(r)
        out["add_no_agent"] = {"ms": m.last_ms, "resp": r}
        save_state(mem_transaction=r["results"][0]["id"])

        # 6) conflicting update of an existing fact
        r = await m.call("memory_add", {"text": "Correction: the C-1042 login at 02:14 UTC came from "
                                                "IP 198.51.100.99, not 198.51.100.17.",
                                        "conversation_id": cid, "agent_id": "login_agent",
                                        "datapack_id": dp})
        print(f"[6] memory_add correction ({m.last_ms:.0f} ms):"); p(r)
        out["add_correction"] = {"ms": m.last_ms, "resp": r}

        # read back: is storage async? wait a bit, then list everything
        for wait in (0, 10):
            await asyncio.sleep(wait)
            r = await m.call("memory_get_all", {"conversation_id": cid, "datapack_id": dp,
                                                "page_size": 50})
            n = len(r.get("results", r.get("memories", []))) if isinstance(r, dict) else r
            print(f"memory_get_all after +{wait}s ({m.last_ms:.0f} ms): {n} rows")
        p(r, 8000)
        out["get_all"] = r
        rows = r.get("results") or r.get("memories") or [] if isinstance(r, dict) else []
        if rows:
            mid = rows[0].get("id")
            g = await m.call("memory_get_by_id", {"memory_id": mid, "conversation_id": cid,
                                                  "datapack_id": dp})
            print("memory_get_by_id:"); p(g)
            out["get_by_id"] = g
    dump("03_memory_add", out)


if __name__ == "__main__":
    run(main())
