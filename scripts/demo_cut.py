"""Film the current demo offline. See docs/video-script.md for commands and narration."""

from __future__ import annotations

import argparse
import base64
import html
import io
import json
import re
import subprocess
import tempfile
from pathlib import Path

if __package__:
    from . import record_demo as r
else:
    import record_demo as r

SCRIPT = r.ROOT / "docs/video-script.md"
FRAME = r.Frame(demo=920, band=160)
FPS = 30

# Each chapter starts from its own tab. These are local Streamlit steps, including the saved live run.
STEPS = {
    "One attack, step by step": [("attack", "", "Never flagged")],
    "Why Meko?": [
        ("start", "", "Start detector B"),
        ("catch", "Start detector B", "Plant a forged pattern"),
        ("fake", "Plant a forged pattern", "Detector B rejected"),
        ("live", "Recorded on live Meko", "Next: a forged pattern"),
        ("forged", "Next: a forged pattern", "Next: an attack it missed"),
        ("miss", "Next: an attack it missed", "Detector 2 missed"),
    ],
    "Two banks": [
        ("banks", "", "Let both detectors run"),
        ("mistake", "Let both detectors run", "Withdraw the mistake"),
        ("list", "Withdraw the mistake", "Release C0020"),
        ("decision", "Release C0020", "Confirm Bank A's attack"),
        ("end", "Confirm Bank A's attack", "Bank B's detector stopped"),
    ],
    "Ask why": [("ask", "", "Why was this customer")],
}

# Bounds in CSS pixels at 1440 x 900. Keep portal breadcrumbs outside the film.
VIEWS = {
    "attack": ("attack", 375, 267, 1365, 410),
    "timeline": ("attack", 375, 267, 1365, 727),
    "start": ("start", 375, 284, 1365, 595),
    "catch": ("catch", 375, 284, 1365, 546),
    "match": ("catch", 375, 546, 1365, 884),
    "fake": ("fake", 375, 392, 1365, 780),
    "rejected": ("fake", 785, 458, 1365, 672),
    "live": ("live", 375, 225, 1365, 435),
    "portal": ("live", 790, 515, 1358, 836),
    "forged": ("forged", 375, 285, 1365, 436),
    "unsigned": ("forged", 790, 515, 1358, 677),
    "miss": ("miss", 375, 350, 1365, 756),
    "late": ("miss", 375, 461, 778, 755),
    "banks": ("banks", 375, 260, 1365, 615),
    "mistake": ("mistake", 375, 260, 1365, 592),
    "list": ("list", 375, 260, 1365, 673),
    "rows": ("list", 375, 399, 1365, 673),
    "choice": ("list", 375, 260, 1365, 505),
    "decision": ("decision", 375, 260, 1365, 564),
    "end": ("end", 375, 260, 1365, 657),
    "comparison": ("catch", 369, 546, 1371, 889),
    "ask": ("ask", 375, 261, 1365, 452),
    "answer": ("ask", 781, 465, 1365, 737),
    "warning": ("ask", 781, 670, 1365, 846),
}
GIF_STORY = [("start", 4), ("catch", 5), ("match", 4), ("fake", 5)]
STUDY = ("study", "returning", "new")


def cues():
    return [
        (int(s), view, line)
        for s, view, line in re.findall(r"^(\d+) \| (\w+) \| (.+)$", SCRIPT.read_text(encoding="utf-8"), re.M)
    ]


def stamp(t):
    return f"00:{t // 60:02}:{t % 60:02},000"


def subtitles(track):
    t = 0
    for i, (seconds, _, line) in enumerate(track, 1):
        split = min((m.start() for m in re.finditer(" ", line)), key=lambda n: abs(n - len(line) / 2))
        if len(line) > 46:
            line = line[:split] + "\n" + line[split + 1 :]
        yield f"{i}\n{stamp(t)} --> {stamp(t + seconds)}\n{line}\n\n"
        t += seconds


def capture(browser, url, work):
    from urllib.parse import quote

    presses = {}
    for tab, steps in STEPS.items():
        page = browser.page(1440, 900, 2)
        page.goto(url + "/?tab=" + quote(tab))
        page.add_style_tag(
            content="""
        [data-testid=stMain],.stApp,[data-testid=stAppViewContainer]{
            overflow:visible!important;height:auto!important}
        header{display:none!important}"""
        )
        for name, click, wait in steps:
            if click:
                target = page.get_by_text(click, exact=True).first
                box = target.bounding_box()
                x = box["x"] + box["width"] / 2
                y = box["y"] + box["height"] / 2
                presses[name] = [x, y]
                page.mouse.move(x, y, steps=20)
                page.mouse.down()
                page.screenshot(path=work / f"press-{name}.png", full_page=True)
                page.mouse.up()
                page.mouse.move(10, 10)
            page.get_by_text(wait).first.wait_for()
            if name in ("live", "forged"):
                page.locator('[data-testid="stImage"] img').first.wait_for()
                page.evaluate("Promise.all([...document.images].map(i=>i.decode()))")
            r._settle(page)
            page.screenshot(path=work / f"{name}.png", full_page=True)
        page.close()
    (work / "clicks.json").write_text(json.dumps(presses), encoding="utf-8")


def study_counts():
    rows = (r.ROOT / "README.md").read_text(encoding="utf-8").replace("**", "").splitlines()
    start = rows.index("| | With memory | Without memory |")
    return [[(int(a), int(b)) for a, b in re.findall(r"(\d+) of (\d+)", rows[start + i])] for i in (2, 4)]


def content(view, work):
    from PIL import Image

    if view in STUDY:
        return ""
    if view == "try":
        return """<section><h1>Remember the Attacker</h1>
        <p>Click through the recorded steps</p>
        <strong>surovytobias7.github.io/remember-the-attacker/demo/</strong>
        <p>Run the demo locally</p><strong>github.com/surovytobias7/remember-the-attacker</strong>
        <p><code>uv run --extra ui rta demo</code></p></section>"""
    name, *bounds = VIEWS[view]
    with Image.open(work / f"{name}.png") as source:
        scale = source.width // 1440
        pic = source.crop(tuple(n * scale for n in bounds))
        if view in ("portal", "unsigned"):
            # Keep the masthead but omit the breadcrumb with the datapack identifier.
            logo = source.crop(tuple(n * scale for n in (790, 442, 1358, 491)))
            joined = Image.new("RGB", (pic.width, pic.height + logo.height + 8 * scale), "#d8dfe9")
            joined.paste(logo)
            joined.paste(pic, (0, logo.height + 8 * scale))
            pic = joined
    data = io.BytesIO()
    pic.save(data, format="PNG")
    return f'<img src="data:image/png;base64,{base64.b64encode(data.getvalue()).decode()}">'


def chapter(view):
    if view in STUDY:
        return "06   /   The study", "FakeMeko   ·   One detector   ·   20 simulated months"
    if view == "try":
        return "07   /   Try it", "ContextCon   /   Challenge 3"
    name = VIEWS[view][0]
    if view == "comparison":
        return (
            "04   /   A plain shared list",
            "FakeMeko   ·   Fixed rules   ·   Chosen example   ·   World 105",
        )
    if view in ("portal", "unsigned"):
        return (
            "03   /   Live Meko's own portal, cropped",
            "World 100   ·   Fixed rules   ·   Chosen example   ·   Not a result",
        )
    if name in ("live", "forged", "miss"):
        return (
            "03   /   Recorded on live Meko",
            "24 Dec 2026   ·   Fixed rules   ·   World 100   ·   Not a result",
        )
    if name == "ask":
        return "05   /   Who taught us that?", "FakeMeko   ·   Recorded answer"
    if name in {s[0] for s in STEPS["Two banks"]}:
        return "04   /   Two banks", "FakeMeko   ·   Fixed rules   ·   Chosen example   ·   World 101"
    title = "01   /   Remember the Attacker" if name == "attack" else "02   /   Can B trust A's lesson?"
    return title, "FakeMeko   ·   Fixed rules   ·   Chosen example   ·   World 105"


STYLE = """
main{width:1920px;height:920px;background:#f3f5f8;padding:0 56px 44px;color:#152842}
nav{display:flex;justify-content:space-between;align-items:center;height:116px;font-size:33px}
b{font-size:45px;letter-spacing:-1px;border-left:9px solid #ee6733;padding-left:22px}
article{height:760px;background:white;display:grid;place-items:center;border:1px solid #dce1ea;
border-radius:24px;overflow:hidden}
img{width:1740px;height:716px;object-fit:contain}
section{width:1570px;font-size:46px}
h1{font-size:80px;margin:0 0 25px;letter-spacing:-2px}
p{margin:28px 0 0;color:#516078;font-size:38px}
strong{font-size:55px;color:#1357a4}
footer{height:160px;background:#112139;color:white;font-size:46px;line-height:1.16;
display:grid;place-items:center;text-align:center;padding:0 160px;text-wrap:balance}
"""


def render(browser, work, track):
    for view in dict.fromkeys(v for _, v, _ in track):
        title, note = chapter(view)
        body = f"""<style>{STYLE}</style><main><nav><b>{title}</b>{note}</nav>
        <article>{content(view, work)}</article></main>"""
        (work / f"frame-{view}.png").write_bytes(browser.html(body, 1920, "main"))
    for i, line in enumerate(["", *(line for _, _, line in track)]):
        body = f"<style>{STYLE}</style><footer>{html.escape(line)}</footer>"
        (work / f"band-{i}.png").write_bytes(browser.html(body, 1920, "footer"))
    if __package__:
        from .demo_motion import Film
    else:
        from demo_motion import Film
    return Film(work, study_counts())


def samples(track, mode):
    elapsed = 0
    start = 0
    previous = None
    for i, (seconds, view, _) in enumerate(track, 1):
        if previous != view:
            elapsed = 0
        previous = view
        if mode == "preview":
            times = (0, seconds / 2, seconds - 3 / FPS)
        elif mode == "middle":
            times = (seconds / 2,)
        elif mode == "minute":
            times = range(start % 2, min(seconds, 60 - start), 2)
        else:
            times = (k / FPS for k in range(seconds * FPS))
        for t in times:
            yield i, view, elapsed + t, start + t
        elapsed += seconds
        start += seconds


def frames(film, track, mode):
    from PIL import Image

    for i, view, elapsed, t in samples(track, mode):
        frame = Image.new("RGB", (1920, 1240 if mode == "video" else 1080))
        frame.paste(film.picture(view, elapsed))
        if mode == "video":
            frame.paste(film.image("band-0"), (0, 920))
        frame.paste(film.image(f"band-{i}"), (0, frame.height - 160))
        yield view, t, frame


def previews(film, track, mode):
    return [(v, t, f.resize((640, 360))) for v, t, f in frames(film, track, mode)]


def gif(work, path):
    from PIL import Image

    frames = []
    durations = []
    for view, seconds in GIF_STORY:
        frame = Image.open(work / f"frame-{view}.png").convert("RGB")
        frames.append(frame)
        marked = frame.copy()
        outline(marked, focus_box(view))
        frames.append(marked)
        durations.extend([1200, seconds * 1000 - 1200])
    frames[0].save(path, save_all=True, append_images=frames[1:], loop=0, duration=durations)


# The GIF uses a different crop from the film.
GIF_FOCUS = {
    "start": (380, 290, 696, 366),
    "catch": (1044, 290, 1360, 366),
    "match": (992, 582, 1345, 668),
    "fake": (392, 502, 490, 540),
}


def focus_box(view):
    _, left, top, right, bottom = VIEWS[view]
    scale = min(1740 / (right - left), 716 / (bottom - top))
    return tuple(
        round(center + (point - mid) * scale)
        for point, mid, center in zip(
            GIF_FOCUS[view], [(left + right) / 2, (top + bottom) / 2] * 2, [960, 496] * 2, strict=True
        )
    )


def outline(frame, box, gap=0):
    from PIL import ImageDraw

    if box:
        x, y, u, v = box
        ImageDraw.Draw(frame).rounded_rectangle(
            (x - gap, y - gap, u + gap, v + gap), radius=12, outline="#e46223", width=5
        )


def encode(film, new, track):
    process = r._encoder(new / "demo-captioned.mp4", new / "demo-clean.mp4", FRAME, FPS)
    with process, process.stdin as pipe:
        for _, _, frame in frames(film, track, "video"):
            pipe.write(frame.tobytes())
    if process.returncode:
        raise SystemExit("ffmpeg failed")


def caption_sheet(folder, track):
    """Check the actual encoded frame at the midpoint of each cue."""
    from PIL import Image

    pictures = []
    for _, view, _, t in samples(track, "middle"):
        png = subprocess.run(  # noqa: S603 - bundled ffmpeg, fixed local output
            [
                r._ffmpeg(),
                "-loglevel",
                "error",
                "-ss",
                str(t),
                "-i",
                str(folder / "demo-captioned.mp4"),
                "-frames:v",
                "1",
                "-f",
                "image2pipe",
                "-c:v",
                "png",
                "-",
            ],
            check=True,
            capture_output=True,
        ).stdout
        with Image.open(io.BytesIO(png)) as frame:
            pictures.append((view, t, frame.resize((640, 360), Image.Resampling.LANCZOS)))
    r.contact_sheet(pictures, folder / "caption-frames.jpg")


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=r.ROOT / "data/generated/demo-video")
    parser.add_argument("--fonts", type=Path)
    parser.add_argument("--gif", type=Path)
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    track = cues()
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory(dir=args.out) as dest:
        work, new = Path(tmp), Path(dest)
        runs = work / "runs"
        r._rta("demo", "--prepare-only", "--seed", str(r.SEED), "--runs", str(runs))
        r.check_world(runs)
        with sync_playwright() as pw:
            browser = r.Browser(pw, args.fonts, work)
            browser.check_fonts()
            with r.running_demo(runs, work) as url:
                capture(browser, url, work)
            film = render(browser, work, track)
            browser.chromium.close()
        r.contact_sheet(previews(film, track, "preview"), new / "contact-sheet.jpg")
        r.contact_sheet(previews(film, track, "minute"), new / "first-minute.jpg")
        if not args.preview:
            encode(film, new, track)
            caption_sheet(new, track)
            (new / "demo.srt").write_text("".join(subtitles(track)), encoding="utf-8")
        if args.gif:
            gif(work, work / "demo.gif")
            args.gif.write_bytes((work / "demo.gif").read_bytes())
        for file in new.iterdir():
            file.replace(args.out / file.name)


if __name__ == "__main__":
    main()
