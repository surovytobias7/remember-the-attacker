"""A stand-in for the ``claude`` executable, run by tests/test_model_mode.py and
tests/test_investigator.py through ``IsolatedCli``.

It reads its script from ``stub.json`` next to the configuration directory (the only place it can
find through the cut-down environment), records what it was given in ``seen.jsonl`` there, and
prints the scripted ``stream-json`` lines. No network, no model. Of its environment it records the
variable names, and values only for the variables the tests check (``RECORDED``), so a proxy URL
or anything else the caller had never reaches the file.
"""

import json
import os
import sys
import time
from pathlib import Path

config = Path(os.environ["CLAUDE_CONFIG_DIR"])
home = config.parent
control = json.loads((home / "stub.json").read_text("utf-8")) if (home / "stub.json").exists() else {}
if sys.argv[1:] == ["--version"]:
    print(f"{control.get('version', '0.0.0')} (Claude Code)")
    sys.exit(0)
prompt = sys.stdin.read()
RECORDED = (
    "CLAUDE_CONFIG_DIR",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY",
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
    "DISABLE_AUTOUPDATER",
    "CLAUDE_CODE_OAUTH_TOKEN",
)
seen = {
    "argv": sys.argv[1:],
    "env_names": sorted(os.environ),
    "env": {name: os.environ[name] for name in RECORDED if name in os.environ},
    "cwd": os.getcwd(),
    "prompt": prompt,
    "config": sorted(p.name for p in config.iterdir()),
}
with (home / "seen.jsonl").open("a", encoding="utf-8") as f:
    f.write(json.dumps(seen) + "\n")
time.sleep(control.get("sleep", 0))
lines = control.get("lines", [])
if "replies" in control:  # another answer for each call, in order (tests/test_investigator.py)
    lines = control["replies"][len((home / "seen.jsonl").read_text("utf-8").splitlines()) - 1]
for line in lines:
    print(json.dumps(line))
sys.exit(control.get("exit", 0))
