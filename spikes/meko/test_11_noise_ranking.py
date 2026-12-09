"""11 - Ranking under noise: does memory_search still put the right signal first when the
signals datapack holds ~180 realistic rows for 40 customers?

Writes a deterministic corpus (seeded) of benign and planted attack signals into
rta-research-signals under its own conversation, then runs four kinds of queries:
  entity      - "C-30xx <signal>": is the planted row top-1, and do near-miss ids (C-3017 vs C-3071)
                outrank it?
  link        - a shared device / payee id: how many of the linked customers come back in the top 5?
  paraphrase  - an attack described without ids: do attack rows outrank benign ones?
  negative    - queries with no true match: what top-1 score does noise reach? (threshold calibration)

Metered: 181 memory_add for noise-v1 (185 for noise-v2, which needs its own datapack via
RTA_NOISE_DATAPACK) on the first run (a rerun writes only fixtures that are not stored yet, found
via the unmetered memory_get_all), 24 memory_search, 6 context_search. Budgets are checked first.
`--rescore` recomputes the metrics from out/11_noise_ranking.json without any API call.
"""
import asyncio
import json
import os
import random
import statistics
import sys
import uuid

from meko_client import BUDGET, OUT, MekoMCP, dump, ensure_conversation, load_state, run, usage

RUN_TAG = "noise-v2"  # noise-v1 is the committed run (see the labeling note in build_corpus)
CUSTOMERS = [f"C-30{i:02d}" for i in range(1, 41)]
CITIES = ["Bratislava", "Kosice", "Zilina", "Nitra", "Presov", "Trnava", "Vienna", "Prague", "Brno"]
PHONES = ["iPhone 15", "Pixel 8", "Galaxy S24", "iPhone 13", "Xiaomi 14"]
SHARED_DEVICE = "fp-77c1"       # attacker device reused across three victims
SHARED_PAYEE = "IBAN SK00 0000 0000 0000 0000 7731"  # mule account reused across three victims
ATTACKS = {  # customer -> planted attack signals (kind, text)
    "C-3007": [("device", f"Device signal: customer C-3007 logged in from never-seen device fingerprint {SHARED_DEVICE} (Android 13, emulator traits) via a residential proxy IP 198.51.100.44."),
               ("support", "Support signal: caller for customer C-3007 failed two security questions and asked to change the registered email address.")],
    "C-3017": [("device", f"Device signal: customer C-3017 logged in from never-seen device fingerprint {SHARED_DEVICE} (Android 13) via IP 198.51.100.45; MFA push approved after 3 prompts.")],
    "C-3022": [("device", f"Device signal: customer C-3022 logged in from never-seen device fingerprint {SHARED_DEVICE} via IP 198.51.100.46."),
               ("payee", f"Transaction signal: customer C-3022 added first-time payee {SHARED_PAYEE} and sent 4,800 EUR eleven minutes later.")],
    "C-3031": [("sim", "Telco signal: customer C-3031's phone number was ported to a new SIM card; SMS one-time codes began succeeding from a new handset."),
               ("payee", f"Transaction signal: customer C-3031 sent 9,950 EUR to first-time payee {SHARED_PAYEE} 40 minutes after the SIM change.")],
    "C-3036": [("payee", f"Transaction signal: customer C-3036 sent 2,300 EUR to first-time payee {SHARED_PAYEE}; payee name does not match account holder.")],
    "C-3011": [("reset", "Login signal: customer C-3011 requested a password reset and changed the phone number within 6 minutes of a login from a new country (Nigeria).")],
    "C-3025": [("stuffing", "Login signal: customer C-3025 had 37 failed logins from rotating proxy IPs, then one successful login with no MFA challenge.")],
    "C-3039": [("support", "Support signal: caller claiming to be customer C-3039 said they lost their phone and pressured the agent to update the contact email without in-app confirmation.")],
}


def benign_rows(rng: random.Random) -> list[tuple[str, str, str]]:
    rows = []
    for c in CUSTOMERS:
        city, phone = rng.choice(CITIES), rng.choice(PHONES)
        fp = f"fp-{rng.randrange(16**4):04x}"
        rows += [
            (c, "login", f"Login signal: customer {c} signed in from known device {fp} ({phone}) in {city}; MFA passed on first try."),
            (c, "transaction", f"Transaction signal: customer {c} paid {rng.randrange(12, 400)} EUR to a long-standing payee (utility or rent)."),
            (c, "login", f"Login signal: customer {c} signed in at {rng.randrange(7, 22):02d}:{rng.randrange(60):02d} UTC from {city}, usual hours, known IP range."),
            # Kind and text are chosen together. (noise-v1 chose them independently, so 26 benign
            # support/device rows carried the other channel's label; planted rows were unaffected.)
            rng.choice([
                (c, "support", f"Support signal: customer {c} called to ask about card delivery; identity verified via in-app confirmation."),
                (c, "device", f"Device signal: customer {c} registered a new {phone} after an in-branch visit; old device deactivated by the customer."),
                (c, "support", f"Support signal: customer {c} asked to raise the daily card limit while travelling to {rng.choice(CITIES)}; verified in app."),
            ]),
        ]
        if rng.random() < 0.3:
            rows.append((c, "reset", f"Login signal: customer {c} reset a forgotten password from known device {fp}; no other changes."))
    return rows


QUERIES = [
    # (kind, query, expected = set of (customer, kind) planted rows that count as correct)
    ("entity", "customer C-3007 login from unknown device", {("C-3007", "device")}),
    ("entity", "C-3017 never-seen device login", {("C-3017", "device")}),
    ("entity", "C-3022 new payee transfer", {("C-3022", "payee")}),
    ("entity", "C-3031 SIM swap", {("C-3031", "sim")}),
    ("entity", "C-3011 password reset and phone number change", {("C-3011", "reset")}),
    ("entity", "C-3025 failed login burst", {("C-3025", "stuffing")}),
    ("entity", "C-3039 support call to change email", {("C-3039", "support")}),
    ("entity", "C-3007 support call email change", {("C-3007", "support")}),
    ("link", f"device fingerprint {SHARED_DEVICE}", {("C-3007", "device"), ("C-3017", "device"), ("C-3022", "device")}),
    ("link", f"payments to {SHARED_PAYEE}", {("C-3022", "payee"), ("C-3031", "payee"), ("C-3036", "payee")}),
    ("paraphrase", "phone number moved to another SIM and then a big transfer to a new recipient", {("C-3031", "sim"), ("C-3031", "payee")}),
    ("paraphrase", "many wrong passwords from proxies then a login without a second factor", {("C-3025", "stuffing")}),
    ("paraphrase", "caller who lost their phone wants the email address changed", {("C-3039", "support"), ("C-3007", "support")}),
    ("paraphrase", "login from an emulator on an unfamiliar device through a proxy", {("C-3007", "device"), ("C-3017", "device"), ("C-3022", "device")}),
    ("paraphrase", "password reset followed quickly by a phone number change from abroad", {("C-3011", "reset")}),
    ("paraphrase", "money sent to a first-time beneficiary whose name does not match", {("C-3036", "payee")}),
    ("negative", "customer C-3003 suspicious new device", set()),
    ("negative", "C-3014 SIM swap", set()),
    ("negative", "C-3028 high value transfer to new payee", set()),
    ("negative", "crypto exchange withdrawal after account takeover", set()),
    ("negative", "chargeback dispute for a hotel booking", set()),
    ("negative", "best pizza dough recipe with mozzarella", set()),
    ("negative", "device fingerprint fp-0000 shared by several customers", set()),
    ("negative", "C-3044 password reset", set()),  # customer id that does not exist
]
CONTEXT_QUERIES = [0, 8, 10, 13, 16, 21]  # indices into QUERIES also sent to context_search


def label(row: dict) -> tuple[str, str, bool]:
    md = row.get("metadata") or {}
    return md.get("customer_id", "?"), md.get("signal_kind", "?"), bool(md.get("planted"))


def build_corpus() -> list[tuple[str, str, str, bool]]:
    rng = random.Random(11)
    corpus = [(c, k, t, False) for c, k, t in benign_rows(rng)]
    corpus += [(c, k, t, True) for c, sigs in ATTACKS.items() for k, t in sigs]
    rng.shuffle(corpus)
    return corpus


def is_hit(row: dict, expected: set, run_tag: str = RUN_TAG) -> bool:
    """A hit is one of THIS run's planted rows for an expected (customer, kind). Routine rows of the
    same customer and kind (e.g. an ordinary password reset) and rows from earlier runs do not count."""
    return (row.get("planted") is True and row.get("run") == run_tag
            and (row["customer"], row["kind"]) in expected)


def score(out: dict) -> None:
    """(Re)compute per-query metrics and the summary from the saved ranked rows. No API calls."""
    labels = {q: (k, e) for k, q, e in QUERIES}
    tag = out.get("run_tag", RUN_TAG)  # score a saved run against its own tag
    for res in out["queries"]:
        kind, expected = labels[res["query"]]
        ranked = res["ranked"]
        hits = [i for i, r in enumerate(ranked) if is_hit(r, expected, tag)]
        res.update({
            "kind": kind, "expected": sorted(map(list, expected)),
            "top1_correct": bool(hits) and hits[0] == 0,
            "recall_at_5": (len({(ranked[i]["customer"], ranked[i]["kind"]) for i in hits}) / len(expected))
                           if expected else None,
            "top1_score": ranked[0]["score"] if ranked else None,
            "top1_raw": ranked[0]["raw"] if ranked else None,
            "margin": round(ranked[0]["score"] - ranked[1]["score"], 3) if len(ranked) > 1 else None,
            "legacy_rows_in_top5": sum(1 for r in ranked if r.get("run") != tag),
        })
    pos = [r for r in out["queries"] if r["kind"] != "negative"]
    neg = [r for r in out["queries"] if r["kind"] == "negative"]
    kinds = ("entity", "link", "paraphrase")
    out["summary"] = {
        "scoring": "hit = planted row of this run with an expected (customer, kind)",
        "top1_correct_by_kind": {k: f"{sum(r['top1_correct'] for r in pos if r['kind'] == k)}/"
                                    f"{sum(1 for r in pos if r['kind'] == k)}" for k in kinds},
        "mean_recall_at_5_by_kind": {k: round(statistics.mean(r["recall_at_5"] for r in pos if r["kind"] == k), 3)
                                     for k in kinds},
        "top1_score_positive_correct": sorted(r["top1_score"] for r in pos if r["top1_correct"]),
        "top1_score_negative": sorted(r["top1_score"] for r in neg if r["top1_score"] is not None),
        "negative_queries_without_memory_search_rows": sum(1 for r in neg if r["top1_score"] is None),
        "queries_with_legacy_top1": sum(1 for r in out["queries"] if r["ranked"] and r["ranked"][0].get("run") != tag),
    }


async def load_corpus(m: MekoMCP, cid: str, dp: str, corpus: list) -> int:
    """Write the fixtures that are not stored yet. Reconciles against the conversation's stored texts
    (memory_get_all is not metered) instead of a counter, so an interrupted run never writes a
    fixture twice, even if the last write was acknowledged but not recorded."""
    stored, ids, page, pages, total = set(), set(), 1, None, None
    fixture_texts = {text for _, _, text, _ in corpus}
    while True:
        r = await m.call("memory_get_all", {"conversation_id": cid, "datapack_id": dp, "page": page,
                                            "page_size": 100})
        # memory_get_all lists the whole datapack as {"memories": [{"data", "conversation_id", ...}],
        # "total", "total_pages"} without metadata, with conversation ids in dashed form; match on
        # conversation + text. Abort on anything unexpected: an incomplete scan would make us
        # rewrite stored fixtures. Nothing else may write to the datapack while this runs (pages
        # are newest-first and shift on writes); a changed total or page count aborts the scan.
        if not (isinstance(r, dict) and isinstance(r.get("memories"), list)
                and isinstance(r.get("total_pages"), int) and isinstance(r.get("total"), int)):
            raise SystemExit(f"Unexpected memory_get_all response on page {page}; not writing anything.")
        if r["total_pages"] == 0 and r["total"] == 0 and not r["memories"] and page == 1:
            pages, total = 0, 0
            break  # an empty datapack (the expected start for noise-v2)
        if r["total_pages"] < 1:
            raise SystemExit(f"Unexpected memory_get_all response on page {page}; not writing anything.")
        if pages is None:
            pages, total = r["total_pages"], r["total"]
        elif (r["total_pages"], r["total"]) != (pages, total):
            raise SystemExit("The datapack changed during the scan; not writing anything. Retry when it is quiet.")
        for row in r["memories"]:
            if not (isinstance(row, dict) and isinstance(row.get("id"), str)
                    and isinstance(row.get("conversation_id"), str) and isinstance(row.get("data"), str)):
                raise SystemExit(f"memory_get_all row without id, conversation_id or data on page {page}; "
                                 "not writing anything.")
            if row["id"] in ids:  # a repeated row means a page was repeated or shifted
                raise SystemExit(f"memory_get_all returned memory {row['id']} twice; not writing anything.")
            ids.add(row["id"])
            ours = row["conversation_id"].replace("-", "") == cid.replace("-", "")
            if RUN_TAG != "noise-v1" and not (ours and row["data"] in fixture_texts):
                # later runs need a datapack that holds this fixture only: other rows would compete
                # in the ranking and their text could reach the public output
                raise SystemExit(f"The datapack holds a row that is not part of the {RUN_TAG} fixture (page "
                                 f"{page}); use an empty datapack. Nothing was written.")
            if ours:
                stored.add(row["data"])
        if page >= pages:
            break
        page += 1
    if len(ids) != total:
        raise SystemExit(f"Scanned {len(ids)} distinct rows but the datapack reports {total}; not writing anything.")
    todo = [x for x in corpus if x[2] not in stored]
    left = BUDGET["memory_add"] - usage()["memory_add"]
    if len(todo) > left:
        raise SystemExit(f"{len(todo)} fixtures to write but only {left} memory_add left in the budget.")
    for i, (c, k, text, planted) in enumerate(todo, 1):
        await m.call("memory_add", {"text": text, "conversation_id": cid, "datapack_id": dp,
                                    "agent_id": f"{k}_agent",
                                    "metadata": json.dumps({"customer_id": c, "signal_kind": k,
                                                            "planted": planted, "run": RUN_TAG})})
        if i % 20 == 0 or i == len(todo):
            print(f"added {i}/{len(todo)} (corpus {len(corpus)}, already stored {len(stored)})")
    return len(todo)


MATCH_BANDS = {"high", "mid", "low", "none"}


def _score(value, q: str) -> float:
    """A search score rounded for the output; a missing score counts as 0, anything non-numeric stops."""
    if value is None:
        return 0.0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SystemExit(f"A search for {q!r} returned a non-numeric score; nothing was recorded.")
    return round(value, 3)


def _datapack_id(value: str) -> str | None:
    """Canonical UUID text, or None when the value is not a UUID."""
    try:
        return str(uuid.UUID(value.strip()))
    except (ValueError, AttributeError):
        return None


async def main():
    if sys.argv[1:] == ["--rescore"]:
        path = OUT / "11_noise_ranking.json"
        out = json.loads(path.read_text(encoding="utf-8"))
        score(out)
        print(json.dumps(out["summary"], indent=1))
        dump("11_noise_ranking", out)
        return
    st = load_state()
    # noise-v1 was loaded into rta-research-signals. Any later run needs its own datapack, or the
    # v1 rows would compete for the top five and be scored as misses.
    # The datapack must hold only this fixture: search results are archived verbatim in the
    # public output, so it must not be a project datapack. Ids are compared in normal UUID form.
    dp = st["dp_signals"] if RUN_TAG == "noise-v1" else _datapack_id(os.environ.get("RTA_NOISE_DATAPACK", ""))
    project_dps = {_datapack_id(st.get(k, "")) for k in ("dp_signals", "dp_patterns")}
    if RUN_TAG != "noise-v1" and None in project_dps:
        raise SystemExit("The local state lacks a valid dp_signals or dp_patterns id, so the project datapacks "
                         "cannot be ruled out; run test_02_datapacks.py first. Nothing was written.")
    if not dp or (RUN_TAG != "noise-v1" and dp in project_dps):
        raise SystemExit(f"{RUN_TAG} needs a dedicated fixture datapack: set RTA_NOISE_DATAPACK to the UUID "
                         "of an empty datapack created only for this benchmark (not rta-research-signals "
                         "or rta-research-patterns). Nothing was written.")
    corpus = build_corpus()
    fixture_texts = {text for _, _, text, _ in corpus}

    fixture_labels = {text: (c, k, planted) for c, k, text, planted in corpus}

    def check_fixture_rows(rows: list, q: str) -> None:
        """Later runs fail on any search row that is not fixture text: it could skew the metrics
        and its strings must not reach the public output."""
        if RUN_TAG != "noise-v1" and any(not isinstance(r, dict) or not isinstance(r.get("memory"), str)
                                         or r["memory"] not in fixture_texts for r in rows):
            raise SystemExit(f"A search for {q!r} returned a row that is not part of the {RUN_TAG} fixture; "
                             "the benchmark is invalid in this datapack. Nothing was recorded.")

    def row_label(r: dict) -> tuple[str, str, bool]:
        """noise-v1 labels come from server metadata; later runs label from the local fixture."""
        return label(r) if RUN_TAG == "noise-v1" else fixture_labels[r["memory"]]

    def excerpt(text, n: int) -> str:
        """Search-result text for the public output. noise-v1 ran in the research datapack and kept
        all excerpts; later runs archive only text that is part of the synthetic fixture."""
        text = text if isinstance(text, str) else ""
        if RUN_TAG != "noise-v1" and text not in fixture_texts:
            return "<not a fixture row; text withheld>"
        return text[:n]

    out = {"run_tag": RUN_TAG, "corpus_size": len(corpus), "planted": sum(1 for r in corpus if r[3]),
           "queries": []}
    searches = len(QUERIES)
    if usage()["memory_search"] + searches > BUDGET["memory_search"] or \
            usage()["context_search"] + len(CONTEXT_QUERIES) > BUDGET["context_search"]:
        raise SystemExit("Not enough search budget left for the query phase; nothing was written.")
    async with MekoMCP("noise-loader") as m:
        # noise-v1 used the state key "conv_noise" (local state confirms it); later runs key the
        # cached conversation by run tag and datapack
        conv_key = "conv_noise" if RUN_TAG == "noise-v1" else f"conv_{RUN_TAG.replace('-', '_')}_{dp.replace('-', '')}"
        cid = await ensure_conversation(m, conv_key, dp, "signal_loader",
                                        f"noise ranking corpus {RUN_TAG}")
        if await load_corpus(m, cid, dp, corpus):
            await asyncio.sleep(5)

        for qi, (kind, q, expected) in enumerate(QUERIES):
            ms = await m.call("memory_search", {"query": q, "conversation_id": cid, "datapack_id": dp,
                                                "agent_id": "case_agent", "limit": 5})
            if not (isinstance(ms, dict) and isinstance(ms.get("results"), list)):
                raise SystemExit(f"memory_search returned no results list for {q!r}; refusing to record it "
                                 "as an empty result.")
            rows = ms["results"]
            check_fixture_rows(rows, q)
            ranked = [{"customer": row_label(r)[0], "kind": row_label(r)[1], "planted": row_label(r)[2],
                       "score": _score(r.get("score"), q),
                       "raw": _score(r.get("raw_similarity_score"), q),
                       "run": RUN_TAG if RUN_TAG != "noise-v1" else (r.get("metadata") or {}).get("run"),
                       "text": excerpt(r.get("memory"), 90)} for r in rows]
            res = {"kind": kind, "query": q, "ms": round(m.last_ms), "ranked": ranked}
            if qi in CONTEXT_QUERIES:
                cs = await m.call("context_search", {"query": q, "conversation_id": cid, "datapack_id": dp,
                                                     "agent_id": "case_agent", "limit": 5})
                if not (isinstance(cs, dict) and isinstance(cs.get("results"), dict)
                        and isinstance(cs["results"].get("memory"), list)):
                    raise SystemExit(f"context_search returned no memory list for {q!r}; refusing to record "
                                     "it as an empty result.")
                check_fixture_rows(cs["results"]["memory"], q)  # every row, not only the archived top 3
                mq = cs.get("match_quality")
                res["context_search"] = {"match_quality": mq if RUN_TAG == "noise-v1"
                                         or (isinstance(mq, str) and mq in MATCH_BANDS) else "other",
                                         # later runs record only whether a free-form hint came back
                                         "agent_hint": cs.get("agent_hint") if RUN_TAG == "noise-v1"
                                         else bool(cs.get("agent_hint")),
                                         "memory_top": [(_score(r.get("score"), q),
                                                         excerpt(r.get("memory"), 70))
                                                        for r in cs["results"]["memory"][:3]]}
            out["queries"].append(res)
            print(f"[{kind:10s}] {q}")
    score(out)
    print(json.dumps(out["summary"], indent=1))
    dump("11_noise_ranking", out)


if __name__ == "__main__":
    run(main())
