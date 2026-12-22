"""The video script and its recorder agree, checked without a browser, Playwright or ffmpeg."""

import importlib.util
import re
import sys
from collections import defaultdict
from datetime import UTC, datetime, timedelta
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


def test_the_shots_fill_the_video_and_stay_under_three_and_a_half_minutes():
    assert [s.number for s in SCRIPT.shots] == list(range(1, 12))
    assert SCRIPT.start_card.start == 0
    assert SCRIPT.start_card.end == SCRIPT.result_card.start < SCRIPT.result_card.end == SCRIPT.shots[0].end
    assert SCRIPT.shots[-1].start == SCRIPT.end_card.start < SCRIPT.end_card.end == SCRIPT.shots[-1].end < 210
    address = "github.com/surovytobias7/remember-the-attacker"
    assert SCRIPT.end_card.text == f"{SCRIPT.shots[-1].narration} {address}"


@pytest.mark.parametrize("shot", SCRIPT.shots, ids=lambda s: s.title)
def test_the_noted_word_count_is_right_and_can_be_spoken_calmly(shot):
    assert len(shot.words) == shot.words_noted
    assert sum(R.spoken(w) for w in shot.words) / (shot.end - shot.start) * 60 <= 125


def test_a_number_counts_as_the_words_it_is_spoken_with():
    said = {"harm.": 1, "2": 1, "13": 1, "20": 1, "34": 2, "71,": 2, "100": 2, "108": 4, "120": 4, "300.": 2}
    assert {w: R.spoken(w) for w in said} == said
    with pytest.raises(SystemExit, match="in words"):
        R.spoken("1,300")
    with pytest.raises(SystemExit, match="in words"):
        R.spoken("2026")


def test_the_result_is_spoken_and_shown_in_the_first_fifteen_seconds():
    first = SCRIPT.shots[0]
    assert SCRIPT.result_card.start <= 3
    for said in ("108 of 120", "Without memory, 75"):
        assert first.when(said) < 13
    for card, shot in ((SCRIPT.result_card.text, first), (SCRIPT.new_attacks, SCRIPT.shots[8])):
        _, bars, note = R.result_bars(card)
        assert [arm for _, _, arm in bars] == ["with shared memory", "without shared memory"]
        assert "synthetic worlds, with FakeMeko" in note
        (on, every, _), (off, same, _) = bars
        assert every == same
        shot.when(f"{on} of {every}")
        assert str(off) in [w.strip(".,") for w in shot.words]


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


def test_every_shot_has_its_caption():
    development = "Development world 105 · FakeMeko · not a result"
    study = "Frozen v1 study · worlds 3-22 · FakeMeko, not live Meko"
    live = "Tuning worlds 0-1 · live Meko · a check, not a result"
    what_if = f"What-if on d{development[1:]}"
    shown = [study, *[development] * 4, what_if, *[development] * 2, study, live, study]
    assert [s.lower_third for s in SCRIPT.shots] == shown
    assert f"evelopment world {R.SEED} " in development
    rules = re.sub(r"\s+", " ", TEXT.split("## Rules for the recording")[1])
    for caption in (development, what_if, study, live):
        assert caption in rules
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


def test_the_figures_of_the_readme_loop_are_checked_against_the_same_page():
    """The recorder checks ``FIGURES``, not ``GIF_STORY``: each figure of the loop must be in one of the
    texts that it looks for on the hard case's page."""
    told = " ".join(text for _, text in R.GIF_STORY).replace("one point", "1 point")
    checked = " ".join(t for _, _, view, found in R.FIGURES if view == "hard case" for t in found)
    figures = re.findall(
        r"pattern-\d+|\d+ min before the harm|peaks at \d+, \d+ points? under the cutoff", told
    )
    assert len(figures) == 4
    assert [f for f in figures if not re.search(rf"(?<![\w-]){re.escape(f)}(?!\w)", checked)] == []
    # No other figure is in the loop: only the numbers of the two waves are left.
    assert re.findall(r"\w+ \d+", re.sub("|".join(figures), "", told)) == ["Wave 1", "Wave 2"]


def test_the_study_figures_are_in_the_results_page():
    page = re.sub(r"\s+", " ", R.RESULTS.read_text(encoding="utf-8").replace("*", ""))
    page = re.sub(r" \|(?= )", "", page)  # a table's cells, as the browser gives them
    texts = [t for number, _, view, found in R.FIGURES if view == "results" for t in found]
    for card in (SCRIPT.result_card.text, SCRIPT.new_attacks):
        texts += [f"{caught} of {every}" for caught, every, _ in R.result_bars(card)[1]]
    assert [t for t in texts if t not in page] == []


def test_the_live_figures_are_in_the_page_of_the_tuning_runs():
    page = re.sub(r"\s+", " ", R.TUNING.read_text(encoding="utf-8").replace("*", ""))
    page = re.sub(r" \|(?= )", "", page)
    texts = [t for number, _, view, found in R.FIGURES if view == "live" for t in found]
    assert len(texts) >= 4
    assert [t for t in texts if t not in page] == []


def test_nothing_in_the_video_goes_out_of_date_with_the_january_run():
    """The video is watched after the replication on live Meko: neither the voice nor the page in the
    picture may call it planned."""
    shown = R.TUNING.read_text(encoding="utf-8").split("\n## The live runs")[0]
    said = " ".join(shot.narration for shot in SCRIPT.shots)
    for text in (shown, said, SCRIPT.result_card.text, SCRIPT.new_attacks, SCRIPT.end_card.text):
        assert "planned" not in text


def test_a_change_of_the_narration_stops_the_recorder():
    with pytest.raises(SystemExit, match="0 times"):
        SCRIPT.shots[2].when("blocks at step 4")
    with pytest.raises(SystemExit, match="without gaps"):
        R.parse_script(TEXT.replace(" (0:38-", " (0:39-"))
    with pytest.raises(SystemExit, match="end card must fill"):
        R.parse_script(re.sub(r"\(\d:\d\d(-\d:\d\d, all of shot 11)", r"(3:00\1", TEXT))
    with pytest.raises(SystemExit, match="no lower-third caption for shot 10"):
        R.parse_script(TEXT.replace("- shot 10: ", "- the last shot: "))
    with pytest.raises(SystemExit, match="shot without times"):
        R.parse_script(TEXT.replace("(0:17-0:38)\n\n", "(0:17-0:38) "))
    with pytest.raises(SystemExit, match="new-attacks card"):
        R.parse_script(TEXT.replace("**New-attacks card**", "**Another card**"))


def test_every_camera_move_and_outline_fits_its_shot():
    place = (R.Rect(200, 200, 1200, 100),)

    def view(name, width, height):
        return R.View(name, SimpleNamespace(width=width, height=height), 1, "", defaultdict(lambda: place))

    names = ("title", "note", "intro", "easy case", "hard case", "meko", "what-if", "results", "live")
    cards = ("start", "result, no bar", "result, one bar", "result", "new attacks", "end")
    camera = R.film(
        SCRIPT,
        {n: view(n, 1600, 4000) for n in names},
        {n: view(n, 1920, 930) for n in cards},
        defaultdict(lambda: None),
    )
    for shot in SCRIPT.shots:
        looks = [look for look in camera.looks if shot.start <= look.start < shot.end]
        assert looks
        assert all(look.arrive < shot.end for look in looks)
    shown = [*camera.marks, *camera.insets]
    assert all(any(s.start <= m.start < m.end <= s.end for s in SCRIPT.shots) for m in shown)


def test_the_labels_of_the_world_say_what_the_narration_says(tmp_path, monkeypatch):
    day = datetime(2026, 11, 8, 6, 30, tzinfo=UTC)

    def campaign(name, victim, playbook, phone, start, confirmed_at=None, crew="one"):
        return SimpleNamespace(
            campaign_id=name,
            victim=victim,
            playbook=playbook,
            crew=crew,
            confirmed=confirmed_at is not None,
            confirmed_at=confirmed_at,
            start=start,
            end=start + timedelta(hours=3),
            indicators={"device_fps": (phone,), "payee_ids": (f"payee of {name}",), "ips": ()},
        )

    def world(**changed):
        every = {
            "W1-01": campaign("W1-01", "a", "A1", "phone 1", day - timedelta(days=1), day),
            "W1-02": campaign("W1-02", "b", "A2", "phone 2", day, day + timedelta(days=1)),
            "W2-02": campaign("W2-02", "c", "A1", "phone 1", day + timedelta(days=11)),
            "W2-05": campaign("W2-05", "d", "A2", "phone 3", day + timedelta(days=12)),
        }
        for name, fields in changed.items():
            vars(every[name.replace("_", "-")]).update(fields)
        return SimpleNamespace(world=SimpleNamespace(campaigns=tuple(every.values())))

    def check(**changed):
        monkeypatch.setattr("rta.ui.data.load_demo", lambda runs, seed: world(**changed))
        R.check_world(tmp_path)

    check()
    for changed, message in (
        ({"W2_02": {"indicators": {"device_fps": ("phone 9",)}}}, "the phone of W1-01"),
        ({"W2_02": {"victim": "a"}}, "another customer"),
        ({"W1_01": {"confirmed": False}}, "eleven days"),
        ({"W1_01": {"confirmed_at": day - timedelta(days=1)}}, "eleven days"),
        ({"W1_02": {"confirmed": False}}, "follows a confirmed attack"),
        ({"W2_05": {"playbook": "A1"}}, "follows a confirmed attack"),
        ({"W2_05": {"crew": "two"}}, "one crew"),
        ({"W2_05": {"indicators": {"device_fps": ("phone 2",)}}}, "reuses no identifier"),
        ({"W2_05": {"start": day + timedelta(days=14)}}, "the next day"),
    ):
        with pytest.raises(SystemExit, match=message):
            check(**changed)


def test_a_failed_recording_keeps_the_files_of_the_last_one(tmp_path, monkeypatch):
    names = ("demo-captioned.mp4", "demo-clean.mp4", "demo.srt", "contact-sheet.jpg", "readme.gif")
    for name in names:
        (tmp_path / name).write_text("the last recording")

    def prepares(script, work, fonts, gif):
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


def test_the_readme_shows_the_small_loop_with_its_caption():
    loop = ROOT / "docs" / "images" / "demo.gif"
    assert loop.stat().st_size <= 3_000_000
    readme = re.sub(r"\s+", " ", (ROOT / "README.md").read_text(encoding="utf-8"))
    shown = re.search(r"!\[([^\]]{40,})\]\(docs/images/demo\.gif\) _([^_]+)_", readme)
    assert shown is not None
    for words in (
        "evelopment world 105",
        "chosen to show recall",
        "exact identifier",
        "FakeMeko",
        "not a result",
    ):
        assert words in shown[2]
    for number in ("35", "30", "3"):  # the study's split, as on the results page
        assert re.search(rf"\b{number}\b", shown[2])
