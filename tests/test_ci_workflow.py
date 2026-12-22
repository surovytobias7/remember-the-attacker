"""CI runs every test file that needs the optional ``ui`` extra in its own step (docs/testing.md).

The suite itself runs without the extra, so a test that needs it is only skipped there. A new test
file with such a test must therefore join the step's list, or no CI job ever runs it. A file needs
the extra when it skips itself with ``pytest.importorskip`` (the way to skip these tests here), or
when it imports from a test file that does: a shared helper such as ``tests.test_ui._app`` skips the
tests of every file that uses it.
"""

import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
SKIPS_ITSELF = re.compile(r"""importorskip\(\s*["'](?:streamlit|plotly|PIL)\b""")
IMPORTS = re.compile(r"^\s*(?:from|import) tests\.(test_\w+)", re.MULTILINE)


def test_the_ui_step_runs_every_test_file_that_needs_the_ui_extra() -> None:
    texts = {path.stem: path.read_text("utf-8") for path in (ROOT / "tests").glob("test_*.py")}
    needed = {name for name, text in texts.items() if SKIPS_ITSELF.search(text)}
    assert needed, "no test needs the ui extra: is the pattern still right?"
    while more := {n for n, text in texts.items() if needed & set(IMPORTS.findall(text))} - needed:
        needed |= more

    workflow = (ROOT / ".github/workflows/ci.yml").read_text("utf-8")
    step = workflow.split("- name: Demo UI tests", 1)[1].split("- name:", 1)[0]
    listed = set(re.findall(r"tests/(test_\w+)\.py", step))
    assert needed <= listed, f"add to the ui step of ci.yml: {sorted(needed - listed)}"
    assert listed <= set(texts), f"the ui step of ci.yml names missing files: {sorted(listed - set(texts))}"
