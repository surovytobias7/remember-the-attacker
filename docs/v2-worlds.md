# V2 worlds

The [v2 plan](v2-protocol.md) needs fresh worlds from a separate generator version before any
calibration. This page describes that generator (`world-v2`), its scenarios and manifests, the
overlap check and the gate that keeps the test worlds closed. It covers step 1 of the plan's
"Scope and separation": commit the generator version, disjoint scenario manifests and an overlap
check, novel families included. It does not calibrate, run, score or tune anything.

The [frozen v1 study](evaluation-protocol.md) is untouched. `world-v2` lives in its own package
(`rta/world/v2/`) and changes no v1 module. Every v1 world stays byte-identical:
`tests/test_world_v1_identity.py` pins all five files of seeds 0, 1 and 100 to their hashes from
`main` before this work, generator version `world-v1.1` included.

## Scenarios and seeds

A v2 world is named by a scenario identifier, never by a seed. There are 28 scenarios:

| Scenarios | Use | Internal seed | Infrastructure pool |
|---|---|---|---|
| `v2/cal/01`-`v2/cal/08` | calibration | −(20000 + NN): −20001 … −20008 | NN: 1 … 8 |
| `v2/test/01`-`v2/test/20` | the one paired evaluation | −(21000 + NN): −21001 … −21020 | 100 + NN: 101 … 120 |

Internal seeds are negative on purpose. The v1 generator refuses every negative seed
(`rta.world.generator.check_seed`), so no v1 command can build a world from a v2 seed, and no v2
seed can equal a v1 seed: tuning 0-1, burned 2, reported 3-22, development 100-399, or any other
non-negative seed. Every random stream of a v2 world is keyed by a string: v1's builder and
attack streams contain the seed, and the v2 streams (pool identifiers and addresses, new customers,
wave 3) contain the scenario identifier. So no stream is shared with a v1 world, a negative seed
never shares one with its positive counterpart, and no two scenarios share one. Only canonical
identifiers are accepted (`v2/cal/1`, `v2/cal/09`, `v2/test/21`, a raw seed or a path are
refused).

## Manifests and the overlap check

The committed manifests are `rta/world/v2/manifests/calibration.json` and `test.json`. Each names
its schema (`rta-world-v2-manifest-v1`), the generator version (`world-v2`), its split, its novel
families and, per scenario, the seed, the infrastructure pool and the five wave-3 families in
order. Families rotate across scenarios, so no family always gets the extra slot.

`rta v2worlds check` (and `tests/test_world_v2.py`) runs the overlap check,
`rta.world.v2.scenarios.check_manifests`. It reads metadata only and builds no world. It fails
when:

- calibration and test share a world (scenario id), a seed, a novel family or an infrastructure
  pool, or two pools share a namespace;
- a seed or pool does not follow the formula above, or a seed is non-negative or a v1 seed;
- a scenario is missing, repeated or out of order, a key is repeated or unknown, or the version,
  schema or split is wrong;
- a scenario's wave 3 does not run five campaigns of its own split's families, a declared family
  is never used, a family is a v1 or known playbook, or the manifests and the family registry in
  the code disagree.

A test applies each of these overlaps to a copy of the manifests and expects the check to fail.

## What a v2 world contains

A v2 world is v1's bank with four differences. The output has v1's five files and fields, so the
detector, the analyst feed (`rta.detect.feed`) and scoring read it unchanged.

1. **Scenario, seed and manifest.** `manifest.json` records `generator_version: world-v2`, the
   scenario, split, seed, infrastructure pool and namespace, the wave-3 families, the new
   customers and a digest of everything else that fixes the world (`config_sha256`).
2. **Infrastructure pools.** Every opaque identifier (device fingerprints, payees and mules, phone
   and email hashes, session ids, credential hashes) has the pool number as three hex digits right
   after its prefix (`fp-001…`, `py-065…`), and every IPv6 address carries the pool in its fifth
   group (`2001:db8:a:b:65::c`). Two worlds of different pools therefore never share a device,
   payee, caller number or address, whatever their random draws. Genuine and attack identifiers
   follow the same rule, so the namespace says nothing about the label. Shared vocabulary is not a
   pool: account ids (`C0001`…; each world is its own bank), AS numbers, cities, support agents
   and transcripts.
3. **New customers.** Six genuine customers per world open their account during the month, on a
   day from 4 to 24. Their day-0 snapshot has no known device and no payee, nothing of theirs
   happens before their first login, and from then on their routine is the one v1 built for them,
   plus the steps of a new account: the first login on their phone, `new_device_seen` for each of
   their devices at first use, and their payees added before they are paid. They are never
   victims. Who joined when is in the manifest only; no event or account field says it.
4. **Waves.** Waves 1 and 2 run v1's known repertoire (A1, A2, A4, A5 with v1's crews, ring and
   reuse rules, days 3-10 and 12-20): wave 1 supplies the delayed analyst confirmations (3 of 5,
   24 hours after a campaign's last event), wave 2 repeats that behaviour and infrastructure.
   Wave 3 (days 22-28) runs only the novel families its manifest row names, with fresh
   infrastructure: a test checks that no wave-3 indicator appears in an earlier wave.

Genuine look-alikes stay as in v1, all fourteen kinds: travel abroad (some on a new device),
household devices shared by two accounts, family laptops, shared new payees, help-desk resets,
push retries and the rest ([world](world.md)).

## Novel wave-3 families

| Family | Split | Victims | What happens | Completes by |
|---|---|---|---|---|
| `cal-mfa-downgrade` | calibration | SMS | Relayed-SMS login on a new desktop; the attacker removes the second factor and changes the password, comes back the next day on a second new device with the password alone and pays a new payee by SEPA | cash-out |
| `cal-chat-recovery` | calibration | anyone | Recovery entirely by chat: support changes the email, a password reset follows from a hosting address, a second chat gets the phone number changed; no login, no payment | lockout |
| `test-remote-access` | test | anyone | A coached victim lets a "support" caller drive their own computer at home: known device, known network, the transfer limit is reset and money goes to a new payee | cash-out |
| `test-sleeper-enrol` | test | SMS, push | Relayed login on a new phone that enrols itself as an authenticator, then nothing for two or three days; the phone returns on a mobile network, approves its own push, pays a small test sum and cashes out | cash-out |
| `test-mule-fanout` | test | SMS, push | One relayed session on a new desktop adds three or four new payees and sends a SEPA cash-out to each; the attacker holds the SMS factor of an SMS victim, and no factor of a push victim (a relayed push approval is a one-off, as in v1) | cash-out |

None of them is a v1 playbook. No v1 playbook removes a factor, spans two days on two devices,
recovers an account by chat alone, works from the victim's own device and network, goes dormant
after enrolling, or pays more than one mule. Completion follows v1's definition: a transfer of at
least 500 euros to an attacker payee, or the lockout (a credential reset and both recovery
channels changed).

The novel test families are kept out of calibration, prompts and rules: their names and code live
only in `rta/world/v2/families.py` and the test manifest. The playbook library
(`rta/playbooks/`), the agents' prompts and the rules do not mention them. Before the v2 freeze,
their code runs only in one unit test, in memory, on the v1 development seed 110, without a
scenario, pool or output, so that a bug shows up now rather than after the freeze.

## Commands

```bash
uv run rta v2worlds check                                   # the overlap check; builds nothing
uv run rta v2worlds list                                    # scenarios, seeds, pools, families
uv run rta v2worlds generate --scenarios v2/cal/01,v2/cal/02 # -> data/generated/v2/cal-01, cal-02
uv run rta v2worlds generate --all-calibration --out data/generated/v2
```

From Python: `rta.world.v2.generator.generate("v2/cal/01")` returns a `WorldData`, written with
`rta.world.write_world`.

## The test-world gate

Every v2 test world is refused, by the command and by the Python API, before any part of it is
built or anything is written (`rta.world.v2.gate`). A request that mixes calibration and test
worlds is refused as a whole and writes nothing. Step 2 of the v2 plan opens the test worlds only
after code, model, prompts, manifest, cutoffs and policy are frozen in a separate v2 record and
calibration stayed within budget. That record would live at `rta/v2-freeze.json`. The
calibration went over budget, so none is written for this plan. Neither the record nor the code to
verify it exists, so:

- no record: refused;
- a record file: still refused, because no code exists to verify one (a file alone proves nothing).

The v1 tuning freeze record has no say over v2, and no flag, argument or environment variable can
skip the gate or point it at another file. In the tests, the builder guard of
`tests/reported_guard.py` also raises for every v2 test seed, so no test can build a test world
even past the gate.

## Limitations

- Waves 1 and 2 are v1's repertoire, so calibration and test differ only in wave 3, the seed, the
  pool and the new customers. That is the design: calibration should look like the test except
  for the held-out behaviour.
- Generating a world says nothing about detector performance. The only detector run in this work
  is a rules-only B0 smoke check on `v2/cal/01` that checks one decision per event and reads no
  score.
- The calibration launcher and cutoff fitting are `rta v2cal` ([v2 calibration](v2-calibration.md)).
  Its budget check [failed on 24 December 2026](v2-calibration.md#the-result), so the plan stopped: there is no
  test-world launcher, no v2 freeze record and no verifier, and the test worlds stay closed.
