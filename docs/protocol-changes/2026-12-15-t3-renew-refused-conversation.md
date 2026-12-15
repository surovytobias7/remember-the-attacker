# 2026-12-15: a call refused for a lost conversation is sent again in a new one

Live Meko stopped recognising an agent's own conversation in the first live measurement on
development world 100 (rules agents, 15 Dec 2026). The decider's 189th turn, about 35 minutes after
its conversation was opened, was refused with `agent_id_mismatch` ("belongs to agent 'None'"), in
the run and in its repeat alike, and both runs failed. A turn in a new conversation was accepted.

- "Failed calls and usage limits": a Meko call refused with this code is sent once more, at once, in
  a new conversation of the same agent, run and datapack. The resend is one of the five sends a
  call may make, not a sixth: a call that also used its rate-limit retry then has at most two
  retries after transport or server errors left, instead of three. This qualifies the count in
  item (c) of the protocol's entry of 13 Dec 2026 ("three server-error retries and one rate-limit
  retry per call").
- The poll budget's worst case stays at five metered attempts per call. Opening the new conversation
  is a `conversation_create` call of its own, with its own retries; no quota bucket counts it, so it
  is in no worst case, as the first conversation's was not.
- The refusal counts as one Meko did not act on, so it leaves no write in doubt. A turn with an
  earlier attempt in doubt, in this call or an earlier one under the same seed, is not moved to another conversation (Meko could store it twice): its
  run fails as before.

The input of the call, the datapacks and what an arm reads are unchanged; no arm searches by
conversation. FakeMeko never refuses this way, so no FakeMeko result changes. The failure of the
live runs informed this change, not any arm's detection result.
