# 2026-12-24: exploratory, three prepared runs ran on live Meko

After the tuning freeze and the reported results. The protocol does not ask for them. No arm, prompt, rule, cutoff,
search limit or reported number changes. All three use development worlds with rules agents and follow the rules
committed before them.

- **`rta showcase`**, world 105, 15:10-16:24 UTC. Earlier starts on 22 and 23 December failed because Meko could not
  make new datapacks; this was the first that ran. It stored 233 decision turns with their case files, six playbooks
  and three pattern cards. 6 of 2,087 events were decided otherwise than on FakeMeko. Incomplete: the
  run looked in Meko's search log too early and did not find 55 of the 88 searches behind its retrieval gaps, although
  the log holds them ([the result](../live-showcase.md#the-live-result)).
- **`rta secondlive`**, world 100 without reused identifiers, 16:25-17:19 UTC, first start. The second detector caught 3
  of 6 returning attackers, as on FakeMeko; offline, none without Meko
  ([the result](../live-second-detector.md#the-live-result)).
- **`rta library`**, the 60 patterns of worlds 100-119, 17:19-17:22 UTC, first start. The three patterns returned held
  an accepted one for 110 of 224 case updates; on FakeMeko 219, three at random 171
  ([the result](../pattern-library.md#the-live-result)).
- **What it corrects.** The pages that said these parts had never run on live Meko.
