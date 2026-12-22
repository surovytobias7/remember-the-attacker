"""The video script and its recorder agree, checked without a browser, Playwright or ffmpeg."""

import importlib.util
import re
import sys
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("record_demo", ROOT / "scripts" / "record_demo.py")
R = importlib.util.module_from_spec(_spec)
sys.modules["record_demo"] = R  # dataclasses look their module up
_spec.loader.exec_module(R)

TEXT = R.SCRIPT.read_text(encoding="utf-8")
SCRIPT = R.parse_script(TEXT)
NUMBER = re.compile(
    r"\d|\b(two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|sixty|"
    r"hundred|twice|third)\b",
    re.I,
)


def test_the_shots_fill_the_video_and_stay_under_three_minutes():
    assert [s.number for s in SCRIPT.shots] == list(range(1, 9))
    assert SCRIPT.start_card.start == 0
    assert SCRIPT.start_card.end < SCRIPT.shots[0].end
    assert SCRIPT.shots[-1].end == SCRIPT.end_card.start < SCRIPT.end_card.end <= 180
    assert SCRIPT.end_card.text == "github.com/surovytobias7/remember-the-attacker"


@pytest.mark.parametrize("shot", SCRIPT.shots, ids=lambda s: s.title)
def test_the_noted_word_count_is_right_and_can_be_spoken_calmly(shot):
    assert len(shot.words) == shot.words_noted
    assert len(shot.words) / (shot.end - shot.start) * 60 <= 132


@pytest.mark.parametrize("shot", SCRIPT.shots, ids=lambda s: s.title)
def test_the_subtitles_are_the_narration_word_for_word_in_time(shot):
    cues = R.cues(shot)
    assert " ".join(c.text for c in cues) == shot.narration
    assert all(len(c.text) <= R.CUE_CHARS and c.end - c.start >= 1 for c in cues)
    edges = [shot.start, *(t for c in cues for t in (c.start, c.end)), shot.end]
    assert edges == sorted(edges)


def test_the_srt_has_every_cue_once():
    blocks = R.srt(SCRIPT).strip().split("\n\n")
    cues = [c for shot in SCRIPT.shots for c in R.cues(shot)]
    assert [b.split("\n")[0] for b in blocks] == [str(n) for n in range(1, len(cues) + 1)]
    assert [" ".join(b.split("\n")[2:]) for b in blocks] == [c.text for c in cues]
    assert blocks[0].split("\n")[1].startswith("00:00:00,")


def test_every_shot_with_figures_has_its_caption():
    development = "Development world 100 · FakeMeko · not a result"
    study = "Frozen v1 study · worlds 3-22 · FakeMeko, not live Meko"
    assert [s.lower_third for s in SCRIPT.shots] == [None, *[development] * 6, study]
    rules = re.sub(r"\s+", " ", TEXT.split("## Rules for the recording")[1])
    assert development in rules
    assert study in rules
    # The caption is there from the first to the last picture of the shot.
    for shot in SCRIPT.shots:
        for t in (shot.start, shot.end - 1 / R.FPS):
            assert R.captions_at(SCRIPT, t)[0] == shot.lower_third


@pytest.mark.parametrize("shot", SCRIPT.shots, ids=lambda s: s.title)
def test_every_spoken_figure_is_checked_against_a_page(shot):
    covered = set()
    for number, spoken, _, texts in R.FIGURES:
        if number == shot.number:
            shot.when(spoken)  # exactly once in the narration
            wanted = spoken.split()
            first = next(
                i for i in range(len(shot.words)) if R._same(shot.words[i : i + len(wanted)], wanted)
            )
            covered |= set(range(first, first + len(wanted)))
            assert texts
    assert [w for i, w in enumerate(shot.words) if NUMBER.search(w) and i not in covered] == []


def test_the_study_figures_are_in_the_results_page():
    page = re.sub(r"\s+", " ", R.RESULTS.read_text(encoding="utf-8").replace("*", ""))
    texts = [t for number, _, view, found in R.FIGURES if view == "results" for t in found]
    assert [t for t in [*texts, "planned for January"] if t not in page] == []


def test_a_change_of_the_narration_stops_the_recorder():
    with pytest.raises(SystemExit, match="0 times"):
        SCRIPT.shots[3].when("blocks at step 4")
    with pytest.raises(SystemExit, match="without gaps"):
        R.parse_script(TEXT.replace(" (0:17-", " (0:18-"))


def test_every_camera_move_and_outline_fits_its_shot():
    place = (R.Rect(200, 200, 1200, 100),)

    def view(name, width, height):
        return R.View(name, SimpleNamespace(width=width, height=height), 1, "", defaultdict(lambda: place))

    pages = {n: view(n, 1600, 4000) for n in ("intro", "title", "journey", "meko", "walkthroughs", "results")}
    camera = R.film(
        SCRIPT, pages, {n: view(n, 1920, 930) for n in ("start", "end")}, {"earlier": None, "genuine": None}
    )
    for shot in SCRIPT.shots:
        looks = [look for look in camera.looks if shot.start <= look.start < shot.end]
        assert looks
        assert all(look.arrive < shot.end for look in looks)
    shown = [*camera.marks, *camera.insets]
    assert all(any(s.start <= m.start < m.end <= s.end for s in SCRIPT.shots) for m in shown)


def test_folding_the_walkthroughs_keeps_headings_and_drops_only_update_bodies():
    parts = [
        f"## Walkthrough {n}: case-000{n} (`run`)\n\n### Detector's view\n\nseen {n}\n\n"
        f"#### Update 1: ev-{n}\n\nlong body\n\n### Evaluator's view\n\n"
        f"Why this case: Showcase {n}, a reason {n}: more words.\n"
        for n in (1, 2, 3)
    ]
    folded = R.fold_updates("# Trace walkthroughs: world 100\n\nintro\n\n" + "\n".join(parts))
    assert "long body" not in folded
    for n in (1, 2, 3):
        assert f"#### Update 1: ev-{n}" in folded
        assert f"seen {n}" in folded
        assert f"- **Walkthrough {n}: case-000{n}**: a reason {n}" in folded
    assert "Changed for this video only: this list was added" in folded


def test_a_failed_recording_keeps_the_files_of_the_last_one(tmp_path, monkeypatch):
    names = ("demo-captioned.mp4", "demo-clean.mp4", "demo.srt", "contact-sheet.jpg")
    for name in names:
        (tmp_path / name).write_text("the last recording")

    def fails(script, camera, bands, captioned, clean):
        captioned.write_text("half a video")
        raise SystemExit("ffmpeg failed")

    monkeypatch.setattr(R, "prepare", lambda *_: (None, None))
    monkeypatch.setattr(R, "write_videos", fails)
    monkeypatch.setattr(R.signal, "signal", lambda *_: None)
    monkeypatch.setattr(sys, "argv", ["record_demo.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit, match="ffmpeg failed"):
        R.main()
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(names)
    assert all((tmp_path / name).read_text() == "the last recording" for name in names)


def test_the_readme_shows_the_small_loop_with_its_caption():
    loop = ROOT / "docs" / "images" / "demo.gif"
    assert loop.stat().st_size <= 3_000_000
    readme = re.sub(r"\s+", " ", (ROOT / "README.md").read_text(encoding="utf-8"))
    shown = re.search(r"!\[([^\]]{40,})\]\(docs/images/demo\.gif\) _([^_]+)_", readme)
    assert shown is not None
    for words in ("evelopment world 100", "FakeMeko", "not a result"):
        assert words in shown[2]
