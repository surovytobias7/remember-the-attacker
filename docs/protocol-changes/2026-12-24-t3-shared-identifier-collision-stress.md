# 2026-12-24: exploratory, genuine customers who meet a remembered attacker identifier

After the tuning freeze and the reported results. The protocol does not ask for it. No arm, prompt, rule, cutoff,
test or published number changes, and no reported world is built, read or run. Nothing ran on live Meko and no model
was called.

- **Why.** In the simulated bank no genuine customer ever touches an identifier of a confirmed attack, so an exact
  match cannot be a false alarm there ([`docs/world.md`](../world.md#oracle-check)). In a real bank it can.
- **What.** `rta collisions` changes the development worlds 100-119 so that 0%, 1% or 5% of the genuine customers
  pay a remembered mule account, come from a remembered server or use a remembered device, once each and after the
  confirmation. It counts them with rules agents and FakeMeko at the cutoff 72, without memory, with arm C's memory
  and with a plain blocklist. The change is an overlay with random streams of its own (`rta/world/collisions.py`):
  the generator is untouched, and at 0% a world is the main world byte for byte.
- **What informed it.** The rule is in [`docs/shared-identifier-stress.md`](../shared-identifier-stress.md), "The rule",
  committed and pushed before the code of the count was written. It names what was known before: the published counts
  at 0% and the scores that follow from the fixed weights.
- **After the count.** The first run counted one customer too many among the reasons (69 instead of 68 at 5%): that flag
  was on a bot's failed login, which is an attack event and no false alarm. The code was corrected and the count run
  again; only the reasons changed. The text of the rule was corrected where it did not say exactly what the
  code does; the page lists these places, and no world changed. The example on the page was picked after the count too.
- **What follows.** Nothing is changed because of the numbers. The page names a next step for the detector.
