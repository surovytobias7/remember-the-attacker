"""02 - Create (once) the two research datapacks via REST, describe them via REST + MCP,
and read the AMP (Postgres) budget. Idempotent: reuses ids saved in the local state file.

Metered: up to 2 datapack creates (first run only).
"""
from meko_client import MekoMCP, ensure_conversation, dump, load_state, p, rest, run, save_state

NAMES = {
    "signals": ("rta-research-signals", "Raw login/device/transaction/support signals (research spike)"),
    "patterns": ("rta-research-patterns", "Confirmed account-takeover attack patterns (research spike)"),
}


def ensure_datapacks() -> dict:
    st = load_state()
    _, existing = rest("GET", "/datapacks")
    by_name = {d["datapack_name"]: d["datapack_id"] for d in existing.get("data", [])}
    for key, (name, desc) in NAMES.items():
        if name in by_name:
            st = save_state(**{f"dp_{key}": by_name[name]})
            continue
        code, body = rest("POST", "/datapacks", bucket="datapack_create",
                          json={"name": name, "description": desc})
        print(f"POST /datapacks {name} ->", code)
        p(body)
        st = save_state(**{f"dp_{key}": body["data"]["datapack_id"]})
    return st


async def main():
    st = ensure_datapacks()
    for key in ("signals", "patterns"):
        code, body = rest("GET", f"/datapacks/{st['dp_' + key]}")
        body.get("data", {}).pop("datapack_owner_email_id", None)
        body.get("data", {}).pop("datapack_owner_name", None)
        print(f"GET /datapacks/{key} ->", code)
        p(body, 2000)
        dump(f"datapack_rest_{key}", body)

    async with MekoMCP("rta-research-datapacks") as m:
        cid = await ensure_conversation(m, "conv_admin", st["dp_signals"], "rta_admin",
                                        "rta research admin calls")
        print("conversation_create ->"); p(load_state()["conv_admin_create_response"])
        d = await m.call("datapack_describe", {"datapack_id": st["dp_signals"], "include_status": True,
                                               "conversation_id": cid}, raise_on_error=False)
        if isinstance(d, dict):
            d.pop("datapack_owner_email_id", None); d.pop("datapack_owner_name", None)
        print("datapack_describe:"); p(d, 3000)
        dump("datapack_describe_signals", d)
        for tool in ("amp_core_budget", "amp_cluster_list"):
            r = await m.call(tool, {"datapack_id": st["dp_signals"], "conversation_id": cid},
                             raise_on_error=False)
            print(tool, f"({m.last_ms:.0f} ms):"); p(r, 2000)
            dump(tool, r)


if __name__ == "__main__":
    run(main())
