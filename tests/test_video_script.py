"""The video script and its recorder agree, checked without a browser, Playwright or ffmpeg."""

import importlib.util
import re
import sys
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import pytest

from rta.detect.second_live import SEED as LIVE_SEED

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("record_demo", ROOT / "scripts" / "record_demo.py")
R = importlib.util.module_from_spec(_spec)
sys.modules["record_demo"] = R  # dataclasses look their module up
_spec.loader.exec_module(R)

TEXT = R.SCRIPT.read_text(encoding="utf-8")
SCRIPT = R.parse_script(TEXT)
WITH_PORTAL = R.parse_script(TEXT, portal=True)
PAGES = {name: R.page_text(path) for name, path in R.SOURCES.items()}
NUMBER = re.compile(
    r"\d|\b(two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|sixty|"
    r"hundred|twice|third)\b",
    re.I,
)


SHOTS = pytest.mark.parametrize(
    "shot",
    [*SCRIPT.shots, WITH_PORTAL.shots[R.SLOT - 1]],
    ids=lambda s: f"{s.number}. {s.title}" if s in SCRIPT.shots else "the slot with portal pictures",
)


def test_the_shots_fill_the_video_and_stay_under_three_and_a_half_minutes():
    assert [s.number for s in SCRIPT.shots] == list(range(1, 14))
    assert SCRIPT.shots[0].start == 0
    assert SCRIPT.shots[-1].end < 210
    address = "github.com/surovytobias7/remember-the-attacker"
    assert SCRIPT.cards["End card"] == f"{SCRIPT.shots[-1].narration} {address}"


@SHOTS
def test_the_noted_word_count_is_right_and_can_be_spoken_calmly(shot):
    assert len(shot.words) == shot.words_noted
    assert sum(R.spoken(w) for w in shot.words) / (shot.end - shot.start) * 60 <= 125


def test_a_number_counts_as_the_words_it_is_spoken_with():
    said = {
        "harm.": 1,
        "2": 1,
        "13": 1,
        "20": 1,
        "34": 2,
        "71,": 2,
        "100": 2,
        "108": 4,
        "120": 4,
        "300.": 2,
        "3.48": 4,
        "1.68.": 4,
    }
    assert {w: R.spoken(w) for w in said} == said
    with pytest.raises(SystemExit, match="in words"):
        R.spoken("1,300")
    with pytest.raises(SystemExit, match="in words"):
        R.spoken("2026")


def test_the_video_opens_with_the_two_results_and_then_the_study():
    first, second = SCRIPT.shots[:2]
    assert first.when("never flags it") < 6
    assert first.when("blocks the attack") < 10
    assert first.end - first.start >= 12  # it is the strongest picture: it stands
    assert second.when("Without memory, 75") < 30


@pytest.mark.parametrize("name", R.BARS)
def test_a_card_compares_with_and_without_memory_as_it_is_spoken(name):
    shot = SCRIPT.shots[R.CARDS[name] - 1]
    _, (on, off), _ = R.bars_of(SCRIPT.cards[name])
    assert (on.arm, off.arm) == ("with shared memory", "without shared memory")
    assert on.unit == off.unit
    said = [w.strip(".,") for w in shot.words]
    assert said.index(on.figure) < said.index(off.figure)
    assert 0 < min(on.share, off.share) <= max(on.share, off.share) <= 1
    assert on.share / off.share == pytest.approx(float(on.figure) / float(off.figure))


def test_a_card_must_compare_like_with_like():
    text = SCRIPT.cards["Result card"]
    for changed in (text.replace("75 of 120", "75 of 100"), text.replace("75 of 120", "75 steps")):
        with pytest.raises(SystemExit, match="a card compares"):
            R.bars_of(changed)
    with pytest.raises(SystemExit, match="without"):
        R.bars_of(text.replace(", 75 of 120 without shared memory", ""))


def test_every_figure_on_a_card_is_checked_against_a_page():
    for name in (*R.BARS, "Meko card", "Meko card's note"):
        text = SCRIPT.cards[name]
        for card, words, _, texts in R.ON_CARDS:
            if card == name:
                assert text.count(words) == 1
                assert texts
                text = text.replace(words, "")
        assert re.findall(r"\d[\d.,]*", text) == []


def test_the_meko_card_is_readable_and_agrees_with_the_scorecard():
    shot = SCRIPT.shots[R.CARDS["Meko card"] - 1]
    assert shot.end - shot.start >= 10
    assert len(SCRIPT.meko) == 6
    assert all(len(row.what) <= 45 and len(row.live) <= 25 for row in SCRIPT.meko)
    usage = R.SOURCES["meko usage"].read_text(encoding="utf-8")
    R.check_meko(SCRIPT, usage)


def test_the_shot_without_identifiers_does_not_credit_meko():
    """Code without any search catches as many there (docs/no-reuse.md), so the shot says "memory"."""
    shot = SCRIPT.shots[R.CARDS["No-identifier card"] - 1]
    card = SCRIPT.cards["No-identifier card"]
    assert "one attack type, the help-desk reset" in card
    assert "Meko" not in shot.narration + card
    assert "search" not in shot.narration + card


def test_the_recorder_stops_when_the_scorecard_and_the_card_disagree():
    usage = R.SOURCES["meko usage"].read_text(encoding="utf-8")
    after_a_live_run = usage.replace(
        "| Yes, by hand: a load test on Meko AMP. The detector: no, only on local PostgreSQL |",
        "| Yes, by the detector |",
    )
    assert after_a_live_run != usage
    with pytest.raises(SystemExit, match="'Yes, by the detector' of 'Postgres inside the context'"):
        R.check_meko(SCRIPT, after_a_live_run)
    with pytest.raises(SystemExit, match="says None of 'Memory'"):
        R.check_meko(SCRIPT, usage.replace("| **Memory** |", "| **Recall** |"))
    *others, last = SCRIPT.meko
    for said in ("in the detector", "by hand: three load tests"):
        changed = replace(SCRIPT, meko=(*others, replace(last, live=said)))
        with pytest.raises(SystemExit, match=f"'{said}' of 'Postgres'"):
            R.check_meko(changed, usage)
    with pytest.raises(SystemExit, match="rows are not"):
        R.check_meko(replace(SCRIPT, meko=tuple(others)), usage)


def test_the_voice_must_count_the_parts_of_meko_as_the_card_does(monkeypatch):
    """The scorecard, the recorder's copy of it and the card's rows follow a live run, the voice does not."""
    usage = R.SOURCES["meko usage"].read_text(encoding="utf-8")

    def after_a_live_run_of(*moved):
        page, rows = usage, []
        for row in SCRIPT.meko:
            if row.part in moved:
                ((name, live),) = R.SCORECARD[row.part][1].items()
                page = page.replace(f"| {live} |", "| Yes, by the detector |")
                monkeypatch.setitem(
                    R.SCORECARD, row.part, ("in the detector", {name: "Yes, by the detector"})
                )
                row = replace(row, live="in the detector")
            rows.append(row)
        return replace(SCRIPT, meko=tuple(rows)), page

    def saying(script, *changes):
        shot = script.shots[9]
        for old, new in changes:
            assert old in shot.narration
            shot = replace(shot, narration=shot.narration.replace(old, new))
        return replace(script, shots=(*script.shots[:9], shot, *script.shots[10:]))

    with pytest.raises(SystemExit, match=r"Five ran on live Meko inside the detector.+One ran live only"):
        R.check_meko(saying(SCRIPT, ("Five ran on", "Four ran on"), ("One ran live", "Two ran live")), usage)

    script, page = after_a_live_run_of("Postgres")
    script = saying(script, ("Five ran on", "Six ran on"))
    with pytest.raises(SystemExit, match="shot 10 still says 'ran live only by hand'"):
        R.check_meko(script, page)
    by_hand = script.shots[9].narration.partition(" One ran live only by hand")
    R.check_meko(saying(script, ("".join(by_hand[1:]), "")), page)


@SHOTS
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


def test_every_shot_has_its_caption():
    development = "Development world 105, a chosen example · rules agents · FakeMeko · not a result"
    what_if = "What-if on development world 105 · rules agents · FakeMeko · not a result"
    study = "Frozen v1 study · 20 synthetic worlds · FakeMeko, not live Meko"
    test = "A test on 20 development worlds · rules agents · FakeMeko · not a study result"
    live = "What ran on live Meko, 8-24 December 2026 · not a study result"
    shown = [development, study, *[development] * 3, what_if, development, test, study, live, development]
    assert [s.lower_third for s in SCRIPT.shots] == [*shown, study, study]
    assert f"evelopment world {R.SEED}" in development
    rules = re.sub(r"\s+", " ", TEXT.split("## Rules for the recording")[1])
    for caption in (development, what_if, study, test, live):
        assert caption in rules
    # The caption is there from the first to the last picture of the shot.
    for shot in SCRIPT.shots:
        for t in (shot.start, shot.end - 1 / R.FPS):
            assert R.captions_at(SCRIPT, t)[0] == shot.lower_third


def test_pictures_of_the_portal_change_only_the_words_of_their_shot():
    slot = R.SLOT - 1
    for n, (shot, other) in enumerate(zip(SCRIPT.shots, WITH_PORTAL.shots, strict=True)):
        assert (shot.start, shot.end) == (other.start, other.end)
        assert (shot == other) is (n != slot)
    assert WITH_PORTAL.cards == SCRIPT.cards
    slot = WITH_PORTAL.shots[slot]
    assert 9 <= slot.end - slot.start <= 11
    assert not NUMBER.search(slot.narration)
    # The pictures are of the live run with two detectors, not of the demo's world.
    for words in ("Live Meko", f"development world {LIVE_SEED}, chosen examples", "not a result"):
        assert words in slot.lower_third
    with pytest.raises(SystemExit, match="for the portal's pictures"):
        R.parse_script(TEXT.replace("**Caption with portal pictures:**", "**Caption:**"), portal=True)


@pytest.mark.parametrize("shot", SCRIPT.shots, ids=lambda s: f"{s.number}. {s.title}")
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


def test_the_figures_of_the_readme_loop_are_checked_against_the_same_page():
    """The recorder checks ``FIGURES``, not ``GIF_STORY``: each figure of the loop must be in one of the
    texts that it looks for on the first screen."""
    told = " ".join(text for _, text in R.GIF_STORY)
    checked = " ".join(t for _, _, view, found in R.FIGURES if view == "first screen" for t in found)
    for figure in ("13 min before the cash-out", "pattern-2", "step 5 of 6", "76 with memory and 64 without"):
        assert told.count(figure) == 1
        assert re.search(rf"(?<![\w-]){figure}(?!\w)", checked)
        told = told.replace(figure, "")
    assert re.findall(r"\d+", told) == []


def test_the_figures_of_the_study_and_the_test_are_on_their_pages():
    """The figures of the demo's own pages are checked when it is recorded."""
    rows = [row for row in (*R.FIGURES, *R.ON_CARDS) if row[2] in PAGES]
    assert {row[2] for row in rows} == set(PAGES)
    assert [(words, t) for _, words, page, found in rows for t in found if t not in PAGES[page]] == []


AHEAD = re.compile(r"\b(planned|will|soon|yet)\b", re.I)


def test_nothing_in_the_video_goes_out_of_date_with_the_january_run():
    """The video is watched after the replication on live Meko: neither the voice nor a card may speak of
    something that is still to come."""
    said = " ".join(shot.narration for shot in (*SCRIPT.shots, *WITH_PORTAL.shots))
    rows = " ".join(f"{row.what} {row.live}" for row in SCRIPT.meko)
    for text in (said, rows, *SCRIPT.cards.values()):
        assert AHEAD.search(text) is None


def test_the_sentence_after_the_january_run_fits_as_the_script_says():
    section = TEXT.split("## One more sentence after the January run")[1].split("\n## ")[0]
    section = re.sub(r"\s+", " ", section)
    sentence = re.search(r'For example: "([^"]+)"', section)[1]
    assert AHEAD.search(sentence) is None
    assert sum(R.spoken(w) for w in sentence.split()) <= 10
    shot, last = SCRIPT.shots[R.CARDS["Meko card"] - 1], SCRIPT.shots[-1]
    longer = replace(shot, end=shot.end + 5, narration=f"{shot.narration} {sentence}")
    assert sum(R.spoken(w) for w in longer.words) / (longer.end - longer.start) * 60 <= 125
    clock = [f"{int(t) // 60}:{int(t) % 60:02d}" for t in (longer.start, longer.end, last.end + 5)]
    assert f"Shot 10 then runs {clock[0]}-{clock[1]}" in section
    assert f"the video ends at {clock[2]}" in section
    assert last.end + 5 < 210


def test_a_change_of_the_narration_stops_the_recorder():
    with pytest.raises(SystemExit, match="0 times"):
        SCRIPT.shots[3].when("recognises them at step 4")
    with pytest.raises(SystemExit, match="without gaps"):
        R.parse_script(TEXT.replace(" (0:48-", " (0:49-"))
    with pytest.raises(SystemExit, match="no lower-third caption for shot 10"):
        R.parse_script(TEXT.replace("- shot 10: ", "- the last shot: "))
    with pytest.raises(SystemExit, match="shot without times"):
        R.parse_script(TEXT.replace("(0:13-0:30)\n\n", "(0:13-0:30) "))
    with pytest.raises(SystemExit, match="does not describe the Early card of shot 9"):
        R.parse_script(TEXT.replace("**Early card** (shot 9)", "**Early card** (shot 8)"))
    with pytest.raises(SystemExit, match="Meko card's rows"):
        R.parse_script(TEXT.replace("| Part | What it does here |", "Part: "))


@pytest.mark.parametrize("pictures", [0, 1, 3])
def test_every_camera_move_and_outline_fits_its_shot(pictures):
    place = (R.Rect(200, 200, 1200, 100),)

    def view(name, width, height):
        return R.View(name, SimpleNamespace(width=width, height=height), 1, "", defaultdict(lambda: place))

    names = (
        *("first screen", "result", "wide", "trace"),
        *("easy case", "easy result", "teach", "what-if", "taught", "meko"),
    )
    cards = ("Meko card", "End card", *(f"{name}, {shown}" for name in R.BARS for shown in range(3)))
    camera = R.film(
        WITH_PORTAL if pictures else SCRIPT,
        {n: view(n, 1600, 4000) for n in names},
        {n: view(n, 1920, 930) for n in cards},
        [view(f"{n}.png", 1920, 930) for n in range(pictures)],
    )
    for shot in SCRIPT.shots:
        looks = [look for look in camera.looks if shot.start <= look.start < shot.end]
        assert looks
        assert all(look.arrive < shot.end for look in looks)
        if shot.number == R.SLOT and pictures:
            assert [look.view.name for look in looks] == [f"{n}.png" for n in range(pictures)]
        if shot.number == R.CARDS["Meko card"]:  # nothing else is on the screen
            assert [look.view.name for look in looks] == ["Meko card"]
            assert looks[0].start == shot.start
    assert all(any(s.start <= m.start < m.end <= s.end for s in SCRIPT.shots) for m in camera.marks)
    # A mark is a place of one picture: it is gone when the next one appears.
    for before, look in pairwise(camera.looks):
        if look.fade or look.view is not before.view:
            across = [m for m in camera.marks if m.start < look.start < m.end - 1e-6]
            assert across == [], f"at {look.start:.1f} s"


def test_the_slot_takes_one_to_three_pictures_in_the_order_of_their_names(tmp_path):
    for folder in (tmp_path, tmp_path / "missing"):
        with pytest.raises(SystemExit, match="it has 0"):
            R.portal_files(folder)
    for name in ("2.png", "1.JPG", "notes.txt"):
        (tmp_path / name).write_text("")
    assert [f.name for f in R.portal_files(tmp_path)] == ["1.JPG", "2.png"]
    for name in ("3.jpeg", "4.png"):
        (tmp_path / name).write_text("")
    with pytest.raises(SystemExit, match="it has 4"):
        R.portal_files(tmp_path)


@pytest.mark.parametrize("size", [(3000, 400), (300, 900), (1920, 930), (5, 4000)])
def test_a_picture_of_the_portal_is_whole_and_in_the_middle(size):
    x, y, w, h = R.fitted(*size)
    assert min(x, y) >= 30
    assert abs(x - (1920 - x - w)) <= 1
    assert abs(y - (930 - y - h)) <= 1
    assert (x == 30 and w == 1860) or (y == 30 and h == 870)  # as large as the margin allows
    assert w / h == pytest.approx(size[0] / size[1], rel=0.1)


def test_the_labels_of_the_world_say_what_the_narration_says(tmp_path, monkeypatch):
    day = datetime(2026, 11, 8, 6, 30, tzinfo=UTC)

    def campaign(name, victim, playbook, device, start, confirmed_at=None, crew="one"):
        return SimpleNamespace(
            campaign_id=name,
            victim=victim,
            playbook=playbook,
            crew=crew,
            confirmed=confirmed_at is not None,
            confirmed_at=confirmed_at,
            start=start,
            end=start + timedelta(hours=3),
            indicators={"device_fps": (device,), "payee_ids": (f"payee of {name}",), "ips": ()},
        )

    def world(**changed):
        every = {
            "W1-01": campaign("W1-01", "a", "A1", "device 1", day - timedelta(days=1), day),
            "W1-02": campaign("W1-02", "b", "A2", "device 2", day, day + timedelta(days=1)),
            "W2-02": campaign("W2-02", "c", "A1", "device 1", day + timedelta(days=11)),
            "W2-05": campaign("W2-05", "d", "A2", "device 3", day + timedelta(days=12)),
        }
        for name, fields in changed.items():
            vars(every[name.replace("_", "-")]).update(fields)
        return SimpleNamespace(world=SimpleNamespace(campaigns=tuple(every.values())))

    def check(**changed):
        monkeypatch.setattr("rta.ui.data.load_demo", lambda runs, seed: world(**changed))
        R.check_world(tmp_path)

    check()
    for changed, message in (
        ({"W2_02": {"indicators": {"device_fps": ("device 9",)}}}, "the device of W1-01"),
        ({"W2_02": {"victim": "a"}}, "another customer"),
        ({"W1_01": {"confirmed": False}}, "eleven days"),
        ({"W1_01": {"confirmed_at": day - timedelta(days=1)}}, "eleven days"),
        ({"W1_02": {"confirmed": False}}, "follows a confirmed attack"),
        ({"W2_05": {"playbook": "A1"}}, "follows a confirmed attack"),
        ({"W2_05": {"crew": "two"}}, "the crew of W1-02"),
        ({"W2_05": {"indicators": {"device_fps": ("device 2",)}}}, "reuses no identifier"),
    ):
        with pytest.raises(SystemExit, match=message):
            check(**changed)


def test_a_failed_recording_keeps_the_files_of_the_last_one(tmp_path, monkeypatch):
    names = ("demo-captioned.mp4", "demo-clean.mp4", "demo.srt", "contact-sheet.jpg", "readme.gif")
    for name in names:
        (tmp_path / name).write_text("the last recording")

    def prepares(script, work, fonts, gif, portal):
        gif.write_text("a new loop")
        return None, None

    def fails(script, camera, bands, captioned, clean):
        captioned.write_text("half a video")
        raise SystemExit("ffmpeg failed")

    monkeypatch.setattr(R, "prepare", prepares)
    monkeypatch.setattr(R, "write_videos", fails)
    monkeypatch.setattr(R.signal, "signal", lambda *_: None)
    monkeypatch.setattr(
        sys, "argv", ["record_demo.py", "--out", str(tmp_path), "--gif", str(tmp_path / names[-1])]
    )
    with pytest.raises(SystemExit, match="ffmpeg failed"):
        R.main()
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(names)
    assert all((tmp_path / name).read_text() == "the last recording" for name in names)


def test_the_longer_story_shows_the_small_loop_with_its_caption():
    loop = ROOT / "docs" / "images" / "demo.gif"
    assert loop.stat().st_size <= 3_000_000
    story = re.sub(r"\s+", " ", (ROOT / "docs" / "submission.md").read_text(encoding="utf-8"))
    shown = re.search(r"!\[([^\]]{40,})\]\(images/demo\.gif\) _([^_]+)_", story)
    assert shown is not None
    for words in (
        "evelopment world 105",
        "chosen to show recall",
        "FakeMeko",
        "not a result",
    ):
        assert words in shown[2]
    # Most catches of the study rest on something else: the paragraph before the loop says so, and
    # tests/test_readme_numbers.py checks its numbers.
    assert "30 had an exact identifier of a confirmed attack" in story[: shown.start()]
