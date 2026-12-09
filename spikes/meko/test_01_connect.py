"""01 - Connect to the MCP server, save the real tool schemas, probe the REST API.

Costs no metered quota (initialize, list_tools, GET endpoints only).
"""
import httpx

from meko_client import MekoMCP, OUT, REST_BASE, USER_AGENT, dump, p, rest, run, _key


async def main():
    _key()  # refuses unless RTA_SPIKES_LIVE=1, before any request
    # REST health (no key) and authenticated OpenAPI spec
    r = httpx.get(REST_BASE.replace("/api/v1", "") + "/health", headers={"User-Agent": USER_AGENT})
    print("GET /health ->", r.status_code, r.text[:200])
    st, spec = rest("GET", "/openapi.json")
    print("GET /api/v1/openapi.json ->", st)
    if st == 200:
        dump("openapi", spec)
        for path, ops in spec.get("paths", {}).items():
            for m, op in ops.items():
                if isinstance(op, dict):
                    print(f"  {m.upper():6} {path}  {op.get('summary', '')}")

    st, dps = rest("GET", "/datapacks")
    print("GET /datapacks ->", st)
    p(dps, 1500)

    async with MekoMCP("rta-research-connect") as m:
        ir = m.init_result
        print("server:", ir.server_info.model_dump(exclude_none=True) if hasattr(ir, "server_info") else ir)
        print("protocol:", getattr(ir, "protocol_version", None))
        instr = getattr(ir, "instructions", None)
        if instr:
            (OUT / "server_instructions.md").write_text(instr, encoding="utf-8")
            print("instructions:", len(instr), "chars -> out/server_instructions.md")
        tools = await m.list_tools()
        dump("tools_schema", tools)
        print(f"{len(tools)} tools -> out/tools_schema.json")
        for t in tools:
            props = list((t.get("inputSchema") or t.get("input_schema") or {}).get("properties", {}))
            print(f"  {t['name']:32} {props}")


if __name__ == "__main__":
    run(main())
