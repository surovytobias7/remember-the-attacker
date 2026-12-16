# 2026-12-16: a conversation Meko does not find counts as a lost one

The first live tuning run of seed 1 (arm C, model agents) failed on 16 Dec 2026 at 01:38 UTC on the
decider's 254th turn, about two hours after its conversation was opened. The gateway had withheld
the error's text. Asked again later, Meko answered for that conversation with `not_found` and the
sentence "Conversation … not found", which is most likely what the run met: its list of the agent's
conversations still shows this one, with 253 messages, so the refused turn was not stored.
Meko's skill documentation names a likely cause: a conversation whose trace outgrows a size limit
comes back as `not_found`. The reported live worlds would meet it too.

- "Failed calls and usage limits": this answer is treated as `agent_id_mismatch` is
  ([change of 15 Dec 2026](2026-12-15-t3-renew-refused-conversation.md)): the call is sent once more,
  at once, in a new conversation, within the five sends, and the refusal leaves no write in doubt.
  A turn with an earlier attempt in doubt is still not moved.
- Only the whole sentence about a conversation counts. `not_found` is a generic code, so about
  anything else, or in another wording, it stays an unknown error: the write is in doubt and the run
  fails, as before.

The input of the call, the datapacks and what an arm reads are unchanged. FakeMeko never refuses
this way, so no FakeMeko result changes. This is a change to code after the live tuning runs of
15-16 Dec 2026, so arm C's two live tuning runs are made again before the freeze ("How many worlds
run live", step 1), as declared reruns (`--live-rerun`), and τ(C, live), the settle time and the
cost per world come from the new runs. The failure informed this change, not any arm's detection
result; the replaced runs' results (τ(C, live) = 89, 12 of 12 second-wave cases and 5 of 10
first-wave cases caught before completion, 13 false positives among 268 legitimate cases) were
known when it was made.
