"""CI runs every test file that needs the optional ``ui`` extra in its own step (docs/testing.md).

The suite itself runs without the extra, so a test that needs it is only skipped there. A new test
file with such a test must therefore join the step's list, or no CI job ever runs it.
"""

import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
NEEDS_UI = re.compile(r"""importorskip\(\s*["'](?:streamlit|plotly|PIL)\b""")


def test_the_ui_step_runs_every_test_file_that_needs_the_ui_extra() -> None:
    workflow = (ROOT / ".github/workflows/ci.yml").read_text("utf-8")
    step = workflow.split("- name: Demo UI tests", 1)[1].split("- name:", 1)[0]
    listed = set(re.findall(r"tests/(test_\w+\.py)", step))
    needed = {
        path.name for path in (ROOT / "tests").glob("test_*.py") if NEEDS_UI.search(path.read_text("utf-8"))
    }
    assert needed, "no test needs the ui extra: is the pattern still right?"
    assert needed <= listed, f"add to the ui step of ci.yml: {sorted(needed - listed)}"
    assert all((ROOT / "tests" / name).is_file() for name in listed)
