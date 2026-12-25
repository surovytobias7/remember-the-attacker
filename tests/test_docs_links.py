"""Every relative link and image of the pages in docs/ resolves, a fragment to a heading of its target.

The README has the same check, with a stricter form of its links, in ``tests/test_readme_links.py``.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

from tests.test_readme_links import FENCE, LINK, ROOT, _anchors, _local

PAGES = sorted((ROOT / "docs").glob("**/*.md"))
QUOTES_THE_README = ROOT / "docs" / "publishing-live-runs.md"  # with links as the README writes them


@cache
def anchors(path: Path) -> set[str]:
    return _anchors(path)


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.relative_to(ROOT / "docs").as_posix())
def test_every_local_link_of_the_page_resolves(page: Path) -> None:
    wrong = []
    for bang, target in LINK.findall(FENCE.sub("", page.read_text("utf-8"))):
        if not _local(target):
            continue
        parts = urlsplit(target)
        quoted = page == QUOTES_THE_README and target.startswith("docs/")
        path = ((ROOT if quoted else page.parent) / unquote(parts.path)).resolve() if parts.path else page
        fine = path.is_relative_to(ROOT) and (path.is_file() if bang else path.exists())
        if fine and parts.fragment and path.suffix == ".md":
            fine = unquote(parts.fragment) in anchors(path)
        if not fine:
            wrong.append(target)
    assert wrong == []
