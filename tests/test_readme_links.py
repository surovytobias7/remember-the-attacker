"""Every relative link and image in README.md resolves from the repository root.

Inline Markdown links and images only, outside fenced code blocks. A fragment must name a heading
of its target file, slugged as GitHub does. Web and mail links are not checked.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"

FENCE = re.compile(r"^(```|~~~).*?^\1[ \t]*$", re.MULTILINE | re.DOTALL)
# [text](target) or ![alt](target), with an optional "title" after the target.
LINK = re.compile(r"(!?)\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
HEADING = re.compile(r"^#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)


def _links() -> list[tuple[bool, str]]:
    text = FENCE.sub("", README.read_text("utf-8"))
    return [(bang == "!", target) for bang, target in LINK.findall(text)]


def _slug(heading: str) -> str:
    """GitHub's heading anchor: lower case, punctuation dropped, spaces to hyphens."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)  # a link in a heading keeps its text
    text = re.sub(r"[^\w\- ]", "", text.strip().lower())
    return text.replace(" ", "-")


def _anchors(path: Path) -> set[str]:
    seen: dict[str, int] = {}
    anchors = set()
    for heading in HEADING.findall(FENCE.sub("", path.read_text("utf-8"))):
        slug = _slug(heading)
        count = seen.get(slug, 0)
        anchors.add(slug if count == 0 else f"{slug}-{count}")
        seen[slug] = count + 1
    return anchors


def _local(target: str) -> bool:
    return not urlsplit(target).scheme and not target.startswith("//")


LOCAL = [(image, target) for image, target in _links() if _local(target)]


def test_the_readme_has_local_links_and_an_image() -> None:
    assert len(LOCAL) >= 10
    assert any(image for image, _ in LOCAL)


@pytest.mark.parametrize(("image", "target"), LOCAL, ids=[target for _, target in LOCAL])
def test_every_local_link_resolves(image: bool, target: str) -> None:
    parts = urlsplit(target)
    path = (ROOT / unquote(parts.path)).resolve() if parts.path else README
    assert path.is_relative_to(ROOT), f"{target} leaves the repository"
    assert path.exists(), f"{target} does not exist"
    if image:
        assert path.is_file(), f"image {target} is not a file"
    if parts.fragment:
        assert path.is_file(), f"{target}: a fragment needs a file"
        assert path.suffix == ".md", f"{target}: a fragment is checked in Markdown files only"
        assert unquote(parts.fragment) in _anchors(path), f"{target}: no such heading"
