# 2026-12-14: Changes entries move to files of their own

Every branch so far appended its entry to the end of the protocol's Changes section, so any two
open branches conflicted there, and each merge into `main` forced a local merge in every other open
branch. From 14 Dec 2026 on, each entry is a file of its own in this directory (see the
[README](README.md)); the entries already in the section stay there. The rule for what must be
listed, and the content of an entry, are unchanged. This is a process change only: no arm,
detector, evaluation or protocol rule changed, and no arm result informed it.
