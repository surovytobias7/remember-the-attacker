# 2026-12-21: pattern cards in the knowledge base, opt-in

([`docs/playbooks.md`](../playbooks.md), "Pattern cards".) With the opt-in `pattern_cards=True`, code
writes a short Markdown card for each confirmed pattern when the analyst feed confirms it, uploads the
card to the knowledge base of the patterns datapack through a gateway of its own (`rta-curator`), and
names the cards of the patterns a case update counts in its trace line and its decision turn's
metadata. A card holds the pattern id, the feed id, the ordered steps with their signal names and
time offsets, the matching rule and fixed advice for a reviewer. It holds no identifier, event id,
date or customer text.

It is off in every arm, the harness, the pilot, the stress, poisoning and model runs, and is refused
without confirmed-pattern memory and on the live path. Only the demo turns it on, on FakeMeko. It adds
one `knowledgebase_upload_document` and one `knowledgebase_document_status` per confirmed pattern and
one conversation, turn metadata and one trace field. That would change the frozen arms' Meko calls and
outputs, so the arms run without it. No score, action, guard verdict, search, memory write or turn
count depends on it: on tuning seeds 0-1 the patterns arm and the poisoning arms D and D-naive, with
rules agents, decide every event byte for byte the same with and without it
(`tests/test_pattern_cards.py`).

No arm result informed this change, and no cutoff, prompt, rule or freeze record changed.
