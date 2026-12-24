# Fraud playbooks: the knowledge base

Challenge 3 asks for "a knowledge base of fraud playbooks". The project keeps six original,
synthetic playbooks in [`rta/playbooks/`](../rta/playbooks/), uploads them to the Meko knowledge
base of the patterns datapack through the gateway, and names the best-matching playbook section
in each case update's decision trace. The playbook is **explanation only**: it changes no score,
action, guard verdict, memory write or search, and every evaluation arm runs without it.

## The playbooks

| Id | File | What it covers |
|---|---|---|
| `PB-AITM` | `pb-aitm.md` | Account takeover through a phishing proxy that relays the password and the SMS code |
| `PB-STUFFING` | `pb-credential-stuffing.md` | Credential stuffing with leaked passwords |
| `PB-LOOKALIKE` | `pb-legitimate-lookalikes.md` | Genuine customers who look like a takeover: a new phone, family or shared devices, travel, a forgotten password |
| `PB-MULE` | `pb-mule-cash-out.md` | Cash-out through mule payees |
| `PB-SIM-SWAP` | `pb-sim-swap.md` | SIM swap and phone number hijack |
| `PB-SUPPORT` | `pb-support-social-engineering.md` | Social engineering of the support desk |

Each file starts with `# <id>: <title>` and has four sections: **Signs**, **Step-up** (which
method to ask for, and which to distrust, such as SMS codes after a phone change), **Hold** (what
to hold and for how long) and **Analyst review** (what to check and when to release). They were
written for this project in plain words; they name no identifier of any generated world.

**Wave 3 stays out.** The evaluation protocol holds the wave-3 playbooks (stolen-cookie replay,
push bombing, the slow help-desk reset and the reordered phishing proxy) out of every playbook
passage ("Worlds"). No playbook describes them; a test fails if a playbook mentions cookies,
push approvals, MFA fatigue or sessions (`test_no_playbook_mentions_a_held_out_wave_3_playbook`).

The files are read as UTF-8 with `\n` line ends on every platform, so a playbook has the same bytes
and the same content hash on Linux and Windows.

## Meko's knowledge base through the gateway

`MemoryGateway` has three knowledge-base methods, all in the patterns datapack, where
`context_search` returns playbook passages next to the confirmed patterns:

| Method | Meko tool | Metered as |
|---|---|---|
| `upload_document(filename, data)` | `knowledgebase_upload_document`, then the file to the presigned form it answers | `kb_upload` (cap 50 a month) |
| `document_status(key)` | `knowledgebase_document_status` | `kb_search` |
| `search_knowledge(query, limit)` | `knowledgebase_search` | `kb_search` |

Whether Meko meters an upload or a status poll is not known. The ledger counts an upload in a
bucket of its own, `kb_upload`, as the research spikes did. Its cap of 50 a month is the project's
own (six playbooks need six uploads), not an allowance Meko published. A status poll counts as a
knowledge-base search. Both overcount rather than undercount. `rta usage` lists `kb_upload` with
the other buckets.

The upload follows the research spike ([`test_06_knowledge_base.py`](../spikes/meko/test_06_knowledge_base.py)):
`knowledgebase_upload_document` takes the file name, size, SHA-256 and the first 3,072 bytes and
answers the document's key and, unless Meko has those bytes already (then `already_uploaded`
is true, with an empty `url` and no `fields`), a presigned upload form. The gateway then POSTs the file to that form over HTTPS (standard library
only, [`rta/memory/upload.py`](../rta/memory/upload.py)). It follows no redirect: urllib would repeat the POST as a GET, and a final 200 would look
like a stored file. A failed POST, whatever the error, raises `TransportFailed` with a fixed message
that holds at most the HTTP status. The form is a short-lived credential, so an upload is never made through a transport that
records or replays: no cassette may hold the form, and an upload cannot be replayed. A transport
with its own `upload_file` takes the file instead of the POST, as FakeMeko does.

Each answer is read in its documented form (`transport.REPLY_FORMS`), like every other tool's
answer. The upload answers its `key` (or `document_key`), and where present `already_uploaded` and
the form (`url` and `fields`, all strings); an empty or missing `url` means no form. The status answers its state as `state`,
`document_status` or `status`, kept in lower case (Meko answered both `completed` and
`COMPLETED`). The search answers `{"results": [row, ...]}`. Meko scores a passage as
`rerank_score`, which becomes the row's `score` when the row has none, in `knowledgebase_search`
and in `context_search`'s `knowledge_base` bucket alike (its memory rows are read as before).

Meko indexes a markdown file by section and returns each passage as `chunk_text` that starts with
a breadcrumb, `Section: <document title> > <section heading>`. `rta.playbooks.parse_passage` reads
that breadcrumb, so a passage is tied to its playbook id and section without metadata.

**FakeMeko** supports the same two-step upload. It answers a form whose URL is never fetched, takes
the file through `upload_file`, checks its size and hash and indexes it at once by its `#` and
`##` sections, with the same breadcrumbs. It ranks passages by the same plain bag-of-words cosine
as its memories, from `knowledgebase_search` and in `context_search`'s `knowledge_base` bucket
(the query's `limit` applies to each bucket on its own). A datapack without documents answers that
bucket empty, as before, so nothing changes for a run that uploads nothing.

## The command

```bash
uv run rta playbooks list                                  # the playbooks and their sections
uv run rta playbooks search "caller from an unregistered number"   # on FakeMeko, offline
RTA_MEKO_MODE=live uv run rta playbooks search "..." --spend-quota  # live Meko, one kb_search
RTA_MEKO_MODE=live uv run rta playbooks upload --spend-quota        # live Meko only
```

`search` uploads the playbooks to a fresh FakeMeko through the gateway and searches there. Nothing
leaves the machine. With `RTA_MEKO_MODE=live` and `--spend-quota` it searches live Meko's patterns
datapack. `upload` needs `RTA_MEKO_MODE=live`, its settings (key and datapacks) and `--spend-quota`.
In any other mode it refuses before opening a gateway and uploads nothing: FakeMeko forgets an
upload when the process ends, and an upload is never recorded or replayed. It uploads each
playbook to the patterns datapack and polls its indexing state up to 12 times, 10 s apart (Meko
asks for polls every 10-30 s). It prints each playbook's state as it finishes. A Meko error stops
it with what was done so far, and a repeated upload is harmless, since Meko keeps one copy per
content. It exits with 0 only when every playbook is `completed`. The tests never upload to live Meko.

**Do not upload to the arms' patterns datapack before the tuning freeze** unless the frozen
configuration includes it. On live Meko, documents in the datapack may change what
`context_search` returns in its other buckets, and arm C runs live on the tuning worlds "in exactly
the configuration frozen at the freeze" (protocol, "How many worlds run live").

## In the pipeline: explanation only

`replay_world(..., playbooks=True)` and `run_world(..., playbooks=True)` turn the explanation on.
The default is off, and no arm, harness, pilot, stress or poisoning run turns it on. Only the demo
does ([`docs/ui.md`](ui.md)), and the [live showcase](live-showcase.md). With it on:

- With memory `patterns`, the playbooks are first uploaded to the run's FakeMeko through the
  decider's gateway (six uploads and six status polls per run). The live showcase uploads them to live
  Meko, with up to 12 polls per document. Each case update then reads the
  knowledge-base passages from the `knowledge_base` bucket of the `context_search` it already
  makes. No search is added. These passages are kept apart for the explanation
  (`SharedMemory.knowledge`) instead of being listed among the memories used as rejected pattern
  candidates. They carry no pattern id, so they were never verified either way.
- With memory `off` or `signals` there is no pattern search, so the sections are ranked in process
  with the same cosine, and no Meko call is added.
- The best section is picked by `PlaybookLibrary.explain`: the highest-scored passage from Meko
  that is a section of these playbooks (ties keep Meko's order), else the best in-process match
  for the update's behaviour text (`features.behaviour`, the same text the searches use). It is
  picked after the score, the action and the guard are set, and nothing reads it back.
- The trace line gains `"playbook": {"playbook_id", "section", "score", "source"}`, where `source`
  is `meko` or `local`, or `null` when nothing shares a word with the update. The decision turn
  logged to Meko carries the same object in its metadata, not in its text, so Meko's extraction
  does not see it. The run statistics gain `playbooks`: the number of playbooks and sections, the
  updates explained per source, and each upload's final state.

Each case update's trace line is where the playbook is recorded. The opt-in case files
([`docs/detection.md`](detection.md), "Case files and token usage") do not carry it: they hold ids,
names and numbers only.

**Why it is opt-in.** Decisions are byte-identical with the explanation on and off, but the
frozen arm protocol fixes each arm's Meko calls and outputs. Turning the explanation on in a
memory arm with patterns adds six uploads and six status polls per run, adds metadata to every
decision turn and adds a field to every trace line. On live Meko the uploaded documents could also
change what `context_search` returns in its memory bucket. Each of these would change the frozen
protocol, so the arms run without it.

**Tests** ([`tests/test_playbooks.py`](../tests/test_playbooks.py)) run every arm's memory
(`off`, `signals`, `patterns`, and the poisoning arms D and D-naive), with rules agents, on both
tuning worlds with and without playbooks. They check that the decisions (and the poisoning arms'
injected decisions) are byte-identical, that searches, writes and turns are equal in number, that
the traces differ only by the `playbook` field, and that the only Meko calls added are the six
uploads and six status polls. They also cover the playbooks' form, the breadcrumb parsing,
the ranking, FakeMeko's knowledge base, metering, the answer forms, the HTTPS-only upload form
whose failure holds no credential, the multipart body and the command's refusals.

## Pattern cards: what the system learned, written down

The playbooks are written before any attack. A **pattern card** is written after one: when the
analyst feed confirms an attack and code has built the confirmed pattern, code also writes a short
Markdown card and uploads it to the same knowledge base ([`rta/detect/pattern_cards.py`](../rta/detect/pattern_cards.py)).
A later case update that counts the pattern names its card in the trace line and in the decision
turn. It is opt-in (`replay_world(..., pattern_cards=True)`; not together with the
[shared patterns](shared-memory.md)), off in every arm, and only the demo
turns it on, and the [live showcase](live-showcase.md), which ran on 24 December 2026: three cards were
indexed on live Meko ([the result](live-showcase.md#the-live-result)).

**What is on a card.** Its title names the pattern, and its first line names the analyst's feed item
that confirmed it. Then four sections: **Ordered steps** (channel, time after the first step, signal
names in words and in code), **Tempo**, **How code recognises it again** (the rule of
[`docs/detection.md`](detection.md), "Behaviour-level recall", or that the pattern has too few steps
or channels for it) and **What a reviewer should check** (fixed advice per channel, and that a match
is a reason to look, not a verdict).

**What is never on a card.** No customer, device, payee, phone or network identifier, no event id,
no date and nothing a customer wrote. A card is rendered from the fixed signal vocabulary, the steps'
time offsets, the pattern id and the feed id. Apart from fixed text, that is what the pattern's own
memory already holds. In the poisoning arm D-naive the cards come out the same as without the
injected claims.

**Explanation only.**

- Code cites a card because it matched the card's pattern, never because a search found the card.
  The trace says separately whether the update's own `context_search` also returned a passage of
  it: `"pattern_cards": [{"pattern_id", "filename", "sha256", "returned"}]`, empty when the update
  counts no pattern.
- A knowledge-base passage is never a pattern candidate, so a card cannot make a case match.
- The cards are uploaded by an agent of their own, `rta-curator`. A gateway that Meko refuses for its
  quota stops calling Meko, so a refused card must not stop the decider's searches. A card that was
  not indexed is recorded with its state (`degraded`, `failed: ...`) and never cited.
- Each card makes one upload call and one status poll on FakeMeko, which indexes at once. No search,
  memory write or turn is added, and the curator opens one conversation. FakeMeko spends no quota; on
  live Meko the quota ledger would count the upload (`kb_upload`) and each poll (`kb_search`) before it
  is sent, as it does for the playbooks.
- With playbooks and cards on, cards can take playbook passages' places among the results of a search.
  Only when they leave no playbook passage at all is the section ranked in process, as with memory off,
  and its `source` is then `local`. On world 100 this happens on 10 of the 190 case updates in waves 1
  and 2, and the section named is the same.

The run statistics (`pattern_cards`) hold each card's text, SHA-256, upload state, feed id and
confirmation time. **Tests** ([`tests/test_pattern_cards.py`](../tests/test_pattern_cards.py)) compare
the patterns arm and the poisoning arms D and D-naive with and without cards on both tuning worlds:
decisions are byte-identical, traces differ only by `pattern_cards`, and every other Meko call is
the same in the same order, apart from the turns' metadata. They also cover a refused and a failed
upload, the ledger's counts, what a card may hold, and that no card mentions a held-out wave-3
playbook.

What the system still does not know is shown too: a flagged case that no confirmed pattern explains is a
[retrieval gap](retrieval-gaps.md), and a playbook or a card does not close it. Only a confirmation can.

## What live Meko has shown so far

- One run has uploaded from this code: the [live showcase](live-showcase.md#the-live-result) indexed six playbooks and three cards. The
  upload path follows the research spike, whose own live run indexed a 1.1 KB markdown file in about 5 s.
- On live Meko a card is searchable only once it is indexed, and its passages could change what
  `context_search` returns. In that run the search of 25 case updates returned the card that they name (20 on
  FakeMeko). Whether the cards changed a pattern search was not measured.
- Model agents see neither the playbook nor the cards. They reach only the trace, the decision turn
  and the demo.
