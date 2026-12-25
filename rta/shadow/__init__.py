"""``rta shadow``: the detector on a bank's own past events, with nobody blocked (docs/shadow.md).

It reads CSV files, replays them twice on this machine (the rules alone, and with memory of the attacks the
bank confirmed) and writes a report. Rules agents and FakeMeko in the process: no model, no network, no key,
no setting is read. It uses the detector as it is, and no arm, rule, cutoff or published number depends on it.

- ``tables``: the CSV files, their columns and their limits. The input is untrusted.
- ``bank``: rows to the detector's events, and what the files do not let it see.
- ``compare``: the two replays, side by side.
- ``report`` and ``render``: the page, as Markdown and as HTML. The renderers escape every text.
- ``sample``: the sample files in ``rta/shadow/sample/``, made from development world 102.
"""
