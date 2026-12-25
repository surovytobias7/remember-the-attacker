"""The pictures of Meko's portal in docs/images/: small, without metadata, and never without what they are.
That no name, address or account id is on them was checked by eye; no test can do that."""

from __future__ import annotations

import re
import struct
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
IMAGES = ROOT / "docs" / "images"
PICTURES = sorted(IMAGES.glob("meko-portal*.png"))
PAGES = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
SHOWN = re.compile(r"!\[([^\]]+)\]\((?:docs/)?images/(meko-portal[^)]*)\)\n\n_((?:[^_]|_(?=\w))+)_\n")


def chunks(data: bytes) -> list[bytes]:
    names, at = [], 8
    while at < len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        names.append(data[at + 4 : at + 8])
        at += length + 12
    return names


@pytest.mark.parametrize("path", PICTURES, ids=lambda p: p.name)
def test_a_picture_is_small_and_says_nothing_beside_its_pixels(path):
    data = path.read_bytes()
    assert len(data) <= 250 * 1024
    assert set(chunks(data)) <= {b"IHDR", b"PLTE", b"IDAT", b"IEND"}


def test_every_picture_is_shown_with_what_it_is():
    shown = [found for page in PAGES for found in SHOWN.findall(page.read_text("utf-8"))]
    assert sorted(name for _, name, _ in shown) == [p.name for p in PICTURES]
    for alt, name, caption in shown:
        said = " ".join(caption.split()).lower()
        assert len(alt) >= 60, name
        for words in (
            "development world, fixed rules",
            "not a study result",
            "cropped",
            "account details",
            "hidden",
        ):
            assert words in said, (name, words)
