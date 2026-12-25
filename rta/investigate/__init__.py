"""An investigator that answers an analyst's question from the shared memory (``rta ask``, see
docs/investigator.md).

A Claude agent that knows nothing but the question decides itself what to look up in the detectors' shared
memory, one lookup at a time, and answers with the ids that it relied on. Code runs the lookups and checks the
answer. The agent decides about no customer, changes no score and stores nothing.

- ``world``: the memory it reads, a development world replayed on FakeMeko, and the rule for the first three
  questions.
- ``two_banks`` and ``touched``: the memory and the question of questions 4 and 5.
- ``signers``: what the two banks' public keys say of a pattern, a withdrawal and a turn.
- ``lookups``: the lookups, and the transport that lets nothing but reads through.
- ``agent``: the prompt, the pinned Claude client and the loop.
- ``session``: one question's record in a file, and the check of its answer.
- ``cases``: the cases in the answer to question 5, beside code's own list.
- ``live``: question 4 on a live run of the exchange.
- ``recorded``: the published sessions, and our reading of them.

It is outside the study: no arm, prompt, rule or cutoff of the detector depends on it.
"""
