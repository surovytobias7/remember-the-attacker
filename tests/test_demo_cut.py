"""Check the current voice track, crop sequence and source table without a browser."""

from collections import Counter

from scripts import demo_cut as cut


def test_cut_and_captions():
    track = cut.cues()
    assert sum(seconds for seconds, _, _ in track) == 210
    assert {view for _, view, _ in track} == {*cut.VIEWS, *cut.STUDY, "try"}
    spoken = " ".join(line for _, _, line in track)
    assert (
        "Meko keeps the lesson, the decisions it led to and its withdrawal together, "
        "so a bank can list whom a mistake touched." in spoken
    )
    assert " ".join(" ".join(s.splitlines()[2:]).strip() for s in cut.subtitles(track)) == spoken
    assert "00:03:30,000" in list(cut.subtitles(track))[-1]
    holds = Counter()

    for seconds, view, line in track:
        assert len(line) <= 94
        if view in cut.GIF_FOCUS:
            box = cut.focus_box(view)
            x, y, right, bottom = box
            assert 0 < x < right < cut.FRAME.width
            assert 0 < y < bottom < cut.FRAME.demo
        holds[view] += seconds
    assert holds["list"] >= 6
    assert holds["decision"] >= 6
    assert all(cut.VIEWS[v][0] in {"start", "catch", "fake"} for v, _ in cut.GIF_STORY)


def test_motion_clock_and_bars():
    track = cut.cues()
    assert cut.FPS == 30
    video = list(cut.samples(track, "video"))
    assert len(video) == 6300
    assert [t for _, _, _, t in cut.samples(track, "minute")] == list(range(0, 60, 2))
    for sample in cut.samples(track, "minute"):
        assert video[sample[-1] * 30] == sample
    assert video[6 * 30][1:3] == ("attack", 6)
    assert video[11 * 30][1:3] == ("timeline", 0)
    assert cut.study_counts() == [[(108, 120), (75, 120)], [(2, 100), (10, 100)]]


def test_spoken_counts_and_their_sources():
    spoken = " ".join(line for _, _, line in cut.cues())
    readme = " ".join((cut.r.ROOT / "README.md").read_text(encoding="utf-8").split())
    for words in ("13 minutes before", "mistake touched five customers"):
        assert words in readme
        assert words in spoken
    assert "108 of 120 attacks in time, against 75 without" in spoken
    assert "Two of 100 with memory, ten without" in spoken


def test_clicks_match_the_demo():
    from rta.ui import live_run, two_banks, two_detectors

    clicks = [click for steps in cut.STEPS.values() for _, click, _ in steps if click]
    assert clicks == [
        two_detectors.START,
        two_detectors.PLANT,
        live_run.LIVE,
        live_run.NEXT[live_run.CATCH],
        live_run.NEXT[live_run.FORGED],
        two_banks.START,
        two_banks.WITHDRAW,
        two_banks.choices(two_banks.tell())[two_banks.RELEASE],
        two_banks.CONFIRM,
    ]


def test_each_press_has_a_visible_down_frame_and_changes_the_page():
    import pytest

    pytest.importorskip("PIL")
    from scripts.demo_motion import Film

    class ClickLog(Film):
        def __init__(self):
            self.presses = []

        def page(self, view, name, rect, press=None, age=-1):
            if press and age >= 1.48:
                self.presses.append(press)
            return name

        def portal(self, view, t):
            return view

    film = ClickLog()
    for _, view, elapsed, t in cut.samples(cut.cues(), "video"):
        if 40 <= t < 183:
            film.picture(view, elapsed)
    expected = [name for steps in cut.STEPS.values() for name, click, _ in steps if click]
    assert list(dict.fromkeys(film.presses)) == expected
    assert min(Counter(film.presses).values()) >= 7
