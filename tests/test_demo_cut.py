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
    seen = Counter()
    for seconds, view, line in track:
        assert len(line) <= 94
        if box := cut.focus_box(view, seen[view]):
            x, y, right, bottom = box
            assert 0 < x < right < cut.FRAME.width
            assert 0 < y < bottom < cut.FRAME.demo
        seen[view] += 1
        holds[view] += seconds
    assert holds["list"] >= 6
    assert holds["decision"] >= 6
    assert all(cut.VIEWS[v][0] in {"start", "catch", "fake"} for v, _ in cut.GIF_STORY)


def test_study_uses_both_outcomes_in_readme_order():
    table = cut.study("study")
    positions = [
        table.index(value)
        for value in ("With memory", "Without memory", "108 of 120", "75 of 120", "2 of 100", "10 of 100")
    ]
    assert positions == sorted(positions)
    for view in ("returning", "new"):
        assert cut.study(view).count('class="focus"') == 1


def test_spoken_counts_and_their_sources():
    spoken = " ".join(line for _, _, line in cut.cues())
    readme = " ".join((cut.r.ROOT / "README.md").read_text(encoding="utf-8").split())
    for words in ("13 minutes before", "mistake touched five customers"):
        assert words in readme
        assert words in spoken
    assert "108 of 120 attacks in time, against 75 without" in spoken
    assert "Two of 100 with memory, ten without" in spoken
    assert "108 of 120" in cut.study("returning")
    assert "75 of 120" in cut.study("returning")
    assert "2 of 100" in cut.study("new")
    assert "10 of 100" in cut.study("new")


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
