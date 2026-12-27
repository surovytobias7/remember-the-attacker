"""The page that plays the demo video says what the voice track says, at the same times."""

import html
import re

from scripts import demo_cut as cut

FOLDER = cut.r.ROOT / "docs" / "video"
PAGE = (FOLDER / "index.html").read_text(encoding="utf-8")


def test_the_lines_and_their_times_are_those_of_the_voice_track():
    said, at = [], 0
    for seconds, _, line in cut.cues():
        said.append((at, f"{at // 60}:{at % 60:02}", line))
        at += seconds
    found = re.findall(r'data-t="(\d+)">([\d:]+)</button><span>(.*?)</span>', PAGE)
    assert [(int(t), clock, html.unescape(line)) for t, clock, line in found] == said
    assert at == 3 * 60 + 30
    assert "3 minutes 30 seconds" in PAGE


def test_each_part_has_its_own_lines():
    script = cut.SCRIPT.read_text(encoding="utf-8")
    parts = [part.split("\n", 1) for part in re.split(r"^## ", script, flags=re.M)[1:]]
    wanted = [(name, re.findall(r"^\d+ \| \w+ \| (.+)$", text, re.M)) for name, text in parts]
    found = [
        (html.unescape(name), [html.unescape(line) for line in re.findall(r"<span>(.*?)</span>", text)])
        for name, text in re.findall(r"<h3>(.*?)</h3>(.*?)</ol>", PAGE, re.S)
    ]
    assert found == [(name, lines) for name, lines in wanted if lines]  # two sections hold notes only
    assert len(found) == 5


def test_the_page_loads_only_its_own_files():
    loaded = re.findall(r'(?:src|poster)="([^"]+)"', PAGE)
    assert sorted(set(loaded)) == ["poster.jpg", "remember-the-attacker.mp4"]
    for name in loaded:
        assert (FOLDER / name).stat().st_size > 0
    assert (cut.r.ROOT / "docs" / "demo" / "index.html").is_file()  # the link ../demo/
    for other in ("<link", "@import", "url("):
        assert other not in PAGE


def test_the_readme_links_the_page():
    readme = (cut.r.ROOT / "README.md").read_text(encoding="utf-8")
    assert "https://surovytobias7.github.io/remember-the-attacker/video/" in readme
    assert "VIDEO LINK GOES HERE" not in readme
