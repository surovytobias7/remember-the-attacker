"""07 - Conversations as decision traces: conversation_create with metadata, turns with
reasoning + plan + metadata, track_token_usage, conversation_get/list/update, server-side
memory extraction from turns, the conversation bucket of context_search, and REST probes
for a programmatic way to read traces back.

Metered: 3 conversation turns, 2 context_search.
"""
import asyncio
import json

from meko_client import MekoMCP, dump, ensure_conversation, load_state, p, rest, run, save_state

TURNS = [
    {
        "input": "Case ATO-0007 for customer C-1042. Signals: login_agent: new device fp-9f3a from Lagos at 02:14 "
                 "UTC, MFA failed twice; support_agent: 02:31 caller asked to change email, failed security "
                 "question; transaction_agent: 02:40 4,900 EUR SEPA to first-time payee.",
        "output": "Decision: HOLD transfer and lock account recovery. Risk 0.91. Matched confirmed pattern P-001 "
                  "(device change followed by account recovery request) and P-004.",
        "reasoning": "Three independent agents saw parts of the same chain within 26 minutes; the sequence "
                     "new device -> recovery attempt -> payout matches P-001 exactly, and the support call "
                     "matches P-004.",
        "plan": ["Hold the 4,900 EUR transfer", "Block email change until in-app confirmation",
                 "Notify fraud desk with case ATO-0007"],
        "metadata": {"case_id": "ATO-0007", "decision": "hold", "risk": 0.91,
                     "matched_patterns": ["P-001", "P-004"],
                     "evidence_memory_ids": ["d9070666-df72-4cd9-b76c-1a179b8b44c2",
                                             "7227c5b7-6fd2-4079-b884-b0b880c74e11"]},
    },
    {
        "input": "Analyst Jana confirmed case ATO-0007 as a true account takeover. The customer always logs in "
                 "from Bratislava with an iPhone and never uses Android.",
        "output": "Recorded the confirmation. P-001 gets one more confirmed case.",
        "reasoning": "Analyst feedback closes the loop; customer baseline is useful for future cases.",
        "plan": ["Mark case confirmed", "Increase P-001 confidence"],
        "metadata": {"case_id": "ATO-0007", "event": "analyst_confirmation"},
    },
]


async def main():
    st = load_state()
    sig = st["dp_signals"]
    out = {}
    async with MekoMCP("decision-agent") as m:
        cid = await ensure_conversation(m, "conv_case", sig, "decision_agent", "Case ATO-0007 C-1042",
                                        metadata={"case_id": "ATO-0007", "customer_id": "C-1042"})
        print("conversation_create:"); p(load_state()["conv_case_create_response"])
        before = await m.call("memory_get_all", {"conversation_id": cid, "datapack_id": sig})
        out["memories_before"] = before.get("total")

        if not load_state().get("case_turns_done"):
            ids = []
            for i, t in enumerate(TURNS):
                r = await m.call("conversation_add_message", {
                    "conversation_id": cid, "agent_id": "decision_agent", "datapack_id": sig,
                    "input": t["input"], "output": t["output"], "reasoning": t["reasoning"],
                    "plan": t["plan"], "metadata": json.dumps(t["metadata"]),
                    **({"seed": "ATO-0007-turn-0"} if i == 0 else {})})
                print(f"conversation_add_message #{i} ({m.last_ms:.0f} ms):"); p(r)
                ids.append(r.get("message_id") or r.get("id"))
                out[f"add_message_{i}"] = r
            save_state(case_turns_done=True, case_message_ids=ids)
            # same seed again -> dedup?
            r = await m.call("conversation_add_message", {
                "conversation_id": cid, "agent_id": "decision_agent", "datapack_id": sig,
                "input": TURNS[0]["input"], "output": TURNS[0]["output"], "seed": "ATO-0007-turn-0"})
            print(f"conversation_add_message same seed again ({m.last_ms:.0f} ms):"); p(r)
            out["add_message_same_seed"] = r
        ids = load_state()["case_message_ids"]

        r = await m.call("track_token_usage", {"conversation_id": cid, "datapack_id": sig,
                                               "name": "decision_llm", "model": "claude-sonnet-4-5",
                                               "input_tokens": 1830, "output_tokens": 212,
                                               "total_tokens": 2042, "message_id": ids[0]},
                         raise_on_error=False)
        print(f"track_token_usage ({m.last_ms:.0f} ms):"); p(r)
        out["track_token_usage"] = r

        await asyncio.sleep(8)
        r = await m.call("conversation_get", {"conversation_id": cid, "agent_id": "decision_agent",
                                              "datapack_id": sig, "include_messages": True})
        print(f"conversation_get include_messages ({m.last_ms:.0f} ms):"); p(r, 9000)
        out["conversation_get"] = r

        r = await m.call("conversation_list", {"datapack_id": sig, "limit": 10, "conversation_id": cid})
        print(f"conversation_list ({m.last_ms:.0f} ms):"); p(r, 3000)
        out["conversation_list"] = r
        r = await m.call("conversation_list", {"datapack_id": sig, "limit": 10, "conversation_id": cid,
                                               "agent_id": "decision_agent"})
        print("conversation_list agent_id=decision_agent count:",
              len(r.get("conversations", r) if isinstance(r, dict) else r))
        out["conversation_list_agent"] = r

        r = await m.call("conversation_update", {"conversation_id": cid, "agent_id": "decision_agent",
                                                 "datapack_id": sig, "title": "Case ATO-0007 C-1042 (confirmed)",
                                                 "metadata": json.dumps({"case_id": "ATO-0007",
                                                                         "status": "confirmed"})},
                         raise_on_error=False)
        print("conversation_update:"); p(r)
        out["conversation_update"] = r

        # conversation bucket of context_search (another agent asking)
        for q in ("what was decided for customer C-1042 and why",):
            r = await m.call("context_search", {"query": q, "conversation_id": cid, "datapack_id": sig,
                                                "agent_id": "support_agent", "limit": 3,
                                                "force_source": "conversation"})
            print(f"context_search force_source=conversation ({m.last_ms:.0f} ms):"); p(r, 5000)
            out["context_conversation_only"] = r

        # did the server extract memories from the user side of the turns?
        await asyncio.sleep(30)
        after = await m.call("memory_get_all", {"conversation_id": cid, "datapack_id": sig, "page_size": 50})
        print(f"memories in signals: before={out['memories_before']} after={after.get('total')}")
        new = [x for x in after.get("memories", []) if "Bratislava" in x.get("data", "")
               or "ATO-0007" in x.get("data", "")]
        p(new)
        out["extracted_memories"] = new
        r = await m.call("context_search", {"query": "which device and city does customer C-1042 normally use",
                                            "conversation_id": cid, "datapack_id": sig, "limit": 3})
        print(f"context_search baseline question: quality={r.get('match_quality')}"); p(r, 5000)
        out["context_baseline"] = r

    # REST probes for traces / conversations (read-only GETs)
    probes = {}
    for path in (f"/conversations?datapack_id={sig}", f"/datapacks/{sig}/conversations",
                 f"/conversations/{cid}?datapack_id={sig}", f"/traces?datapack_id={sig}",
                 f"/datapacks/{sig}/traces", f"/conversations/{cid}/messages?datapack_id={sig}"):
        code, body = rest("GET", path)
        probes[path] = {"status": code, "body": body if code < 400 else body}
        print(f"REST GET {path} -> {code}")
        if code < 400:
            p(body, 1500)
    out["rest_probes"] = probes
    dump("07_conversations_traces", out)


if __name__ == "__main__":
    run(main())
