"""06 - Knowledge base: upload a small markdown playbook over MCP (presigned S3 POST),
poll indexing status, then query with knowledgebase_search and context_search.
Also checks whether the memory promoted in test 05 is now searchable as knowledge.

Metered: 1 KB upload (skipped when already uploaded), 3 knowledgebase_search, 2 context_search.
"""
import asyncio
import base64
import hashlib
import time
from pathlib import Path

import httpx

from meko_client import HERE, MekoMCP, dump, load_state, p, rest, run, save_state

DOC = HERE / "fixtures" / "ato_playbook.md"
KB_QUERIES = [
    "what must happen before a large transfer right after the customer changed their password",
    "payee account receiving money from many different customers",
    "new device login then password reset from a new email",   # = promoted P-001 paraphrase
]


async def main():
    st = load_state()
    pat = st["dp_patterns"]
    cid = st["conv_patterns"]
    data = DOC.read_bytes()
    out = {}
    async with MekoMCP("pattern-curator") as m:
        if not st.get("kb_doc_key"):
            up = await m.call("knowledgebase_upload_document", {
                "filename": DOC.name, "size": len(data), "content_hash": hashlib.sha256(data).hexdigest(),
                "content_head_base64": base64.b64encode(data[:3072]).decode(), "conversation_id": cid,
                "datapack_id": pat})
            shown = {k: v for k, v in up.items() if k not in ("fields", "url")}
            print(f"knowledgebase_upload_document ({m.last_ms:.0f} ms):"); p(shown)
            print("  fields keys:", list((up.get("fields") or {}).keys()))
            out["upload_response_without_signed_fields"] = shown
            if up.get("url"):
                t0 = time.perf_counter()
                r = httpx.post(up["url"], data=up["fields"],
                               files={"file": (DOC.name, data, "text/markdown")}, timeout=60)
                print(f"S3 POST -> {r.status_code} ({(time.perf_counter() - t0) * 1000:.0f} ms) {r.text[:200]}")
                if not 200 <= r.status_code < 300:
                    raise SystemExit(f"S3 upload failed with HTTP {r.status_code}; nothing cached, retry later.")
            st = save_state(kb_doc_key=up.get("key") or up.get("document_key"), kb_upload_t0=time.time())

        # poll indexing
        t_start = time.time()
        statuses = []
        for _ in range(40):
            s = await m.call("knowledgebase_document_status", {"document_key": st["kb_doc_key"],
                                                               "conversation_id": cid, "datapack_id": pat},
                             raise_on_error=False)
            state = (s.get("state") or s.get("status")) if isinstance(s, dict) else s
            statuses.append((round(time.time() - t_start), state))
            if state in ("completed", "failed", "abandoned", "oversized", "COMPLETED", "FAILED"):
                break
            await asyncio.sleep(5)
        print("status polls (s since poll start, state):", statuses)
        print("final status:"); p(s)
        print(f"seconds since upload request: {time.time() - st['kb_upload_t0']:.0f}")
        out["status_polls"] = statuses
        out["final_status"] = s
        if statuses[-1][1] not in ("completed", "COMPLETED"):
            save_state(kb_doc_key=None)  # next run uploads again
            dump("06_knowledge_base", out)
            raise SystemExit(f"Indexing did not complete ({statuses[-1][1]}); skipping metered searches.")

        for q in KB_QUERIES:
            r = await m.call("knowledgebase_search", {"query": q, "conversation_id": cid, "datapack_id": pat,
                                                      "limit": 3})
            print(f"\nknowledgebase_search ({m.last_ms:.0f} ms) {q!r}:"); p(r, 2500)
            out.setdefault("kb_search", {})[q] = r

        for q in ("two successful logins from cities far apart within an hour", KB_QUERIES[2]):
            r = await m.call("context_search", {"query": q, "conversation_id": cid, "datapack_id": pat,
                                                "limit": 3})
            print(f"\ncontext_search ({m.last_ms:.0f} ms) {q!r}: quality={r.get('match_quality')}")
            p(r.get("results", {}).get("knowledge_base"), 2500)
            out.setdefault("context_search", {})[q] = r

    code, body = rest("GET", f"/datapacks/{pat}/knowledge-bases/documents")
    print("\nREST documents ->", code); p(body, 2000)
    out["rest_documents"] = body
    dump("06_knowledge_base", out)


if __name__ == "__main__":
    run(main())
