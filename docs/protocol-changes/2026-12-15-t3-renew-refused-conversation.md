# 2026-12-15: a call refused for a lost conversation is sent again in a new one

Live Meko stopped recognising an agent's own conversation in the first live measurement on
development world 100 (rules agents, 15 Dec 2026). The decider's 189th turn, about 35 minutes after
its conversation was opened, was refused with `agent_id_mismatch` ("belongs to agent 'None'"), in
the run and in its repeat alike, and both runs failed. A turn in a new conversation was accepted.

- "Failed calls and usage limits": a Meko call refused with this code is sent once more, at once, in
  a new conversation of the same agent, run and datapack. It stays within the five sends a call
  may make, so no worst case of the poll budget changes.
- The refusal counts as one Meko did not act on, so it leaves no write in doubt. A turn with an
  earlier attempt in doubt is not moved to another conversation (Meko could store it twice): its
  run fails as before.

The input of the call, the datapacks and what an arm reads are unchanged; no arm searches by
conversation. FakeMeko never refuses this way, so no FakeMeko result changes. The failure of the
live runs informed this change, not any arm's detection result.
