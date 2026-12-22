"""The README's architecture picture is what ``scripts/draw_architecture.py`` draws."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("draw_architecture", ROOT / "scripts" / "draw_architecture.py")
assert spec is not None
assert spec.loader is not None
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)


def test_the_committed_picture_is_what_the_script_draws() -> None:
    assert A.OUT.relative_to(ROOT).as_posix() == "docs/images/architecture.svg"
    assert A.OUT.read_text("utf-8") == A.draw(), "run: uv run python scripts/draw_architecture.py"


def test_the_picture_loads_nothing_and_closes_its_tags() -> None:
    """GitHub shows it as an image: a script or a link to another file would not work there."""
    opened = re.findall(r"<(\w+)[^>]*(?<!/)>", A.draw())
    closed = re.findall(r"</(\w+)>", A.draw())
    assert sorted(opened) == sorted(closed)
    drawn = {"svg", "title", "desc", "style", "defs", "marker", "path", "rect", "text"}
    assert set(re.findall(r"<(\w+)", A.draw())) == drawn
    assert not re.search(r"href|@import|url\((?!#head\))", A.draw())


def test_every_colour_has_its_dark_twin() -> None:
    light, dark = A.STYLE.split("@media (prefers-color-scheme: dark)")
    coloured = {
        name for name, rule in re.findall(r"^ *([.\w]+) \{([^}]*)\}", light, re.MULTILINE) if "#" in rule
    }
    assert coloured == set(re.findall(r"^ *([.\w]+) \{", dark, re.MULTILINE))


def test_a_text_that_does_not_fit_is_refused() -> None:
    with pytest.raises(ValueError, match="does not fit"):
        A._text(0, 0, "a text that is longer than its box", "small", 100)
