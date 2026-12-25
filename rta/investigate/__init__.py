"""An investigator that answers an analyst's question from the shared memory (``rta ask``, see
docs/investigator.md).

A Claude agent that knows nothing but the question decides itself what to look up in the detectors' shared
memory, one lookup at a time, and answers with the ids that it relied on. Code runs the lookups and checks the
answer. The agent decides about no customer, changes no score and stores nothing.

- ``world``: the memory it reads, a development world replayed on FakeMeko, and the rule for the three cases.
- ``lookups``: the five lookups, and the transport that lets nothing but reads through.
- ``agent``: the prompt, the pinned Claude client and the loop.
- ``session``: one question's record in a file, and the check of its answer.

It is outside the study: no arm, prompt, rule or cutoff of the detector depends on it.
"""
