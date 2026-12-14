# Protocol changes, one file each

This directory continues the [Changes](../evaluation-protocol.md#changes) section of the
evaluation protocol. Every change to the protocol, the arms, the detector, the evaluation or
anything else that section requires to be listed is one Markdown file here. Parallel branches then
add different files and never conflict on a shared list.

- **Name:** `<YYYY-MM-DD>-<branch-slug>.md`, with the date the entry is written and the branch name
  with `/` replaced by `-`, for example `2026-12-14-build-live-arm-path.md`. One file per branch;
  a branch with several changes lists them all in its file.
- **Content:** a title line `# <date>: <short title>`, then what changed, why, and whether any arm
  result (on tuning or development worlds) informed it, exactly as an entry in the section would
  say it.
- **Order:** the files count as entries after those in the section, in date order and then by file
  name.
- **Edits:** a later branch never edits another branch's file. A correction is a new file that names
  the file it corrects.
