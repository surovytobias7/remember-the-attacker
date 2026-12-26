"""Film the current demo offline. See docs/video-script.md for commands and narration."""

from __future__ import annotations

import argparse
import base64
import html
import io
import re
import tempfile
from pathlib import Path

if __package__:
    from . import record_demo as r
else:
    import record_demo as r

SCRIPT = r.ROOT / "docs/video-script.md"
FRAME = r.Frame(demo=920, band=160)
FPS = 12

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
                page.get_by_text(click, exact=True).first.click()
            page.get_by_text(wait).first.wait_for()
            if name in ("live", "forged"):
                page.locator('[data-testid="stImage"] img').first.wait_for()
                page.evaluate("Promise.all([...document.images].map(i=>i.decode()))")
            r._settle(page)
            page.screenshot(path=work / f"{name}.png", full_page=True)
        page.close()


def study(view):
    rows = (r.ROOT / "README.md").read_text(encoding="utf-8").replace("**", "").splitlines()
    start = rows.index("| | With memory | Without memory |")
    table = ""
    for i in (0, 2, 4):
        cells = rows[start + i].strip("|").split("|")
        active = (view == "returning" and i == 2) or (view == "new" and i == 4)
        table += (
            f'<tr class="{"focus" if active else ""}">'
            + "".join(f"<td>{html.escape(c)}</td>" for c in cells)
            + "</tr>"
        )
    return f"""<section><h1>Does remembering help?</h1><table>{table}</table>
    <p>In time = before the money left or the customer was locked out.</p></section>"""


def content(view, work):
    from PIL import Image

    if view in STUDY:
        return study(view)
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
table{font:inherit;width:100%;border-collapse:collapse;font-weight:600}
td{padding:28px 20px;border-bottom:2px solid #dce1ea}
td+td{text-align:center;white-space:nowrap}
tr:first-child{color:#516078;font-size:37px}
.focus{background:#ffeadc;color:#8f350b}
strong{font-size:55px;color:#1357a4}
footer{height:160px;background:#112139;color:white;font-size:46px;line-height:1.16;
display:grid;place-items:center;text-align:center;padding:0 160px;text-wrap:balance}
"""


def render(browser, work, track):
    from PIL import Image

    for view in dict.fromkeys(v for _, v, _ in track):
        title, note = chapter(view)
        body = f"""<style>{STYLE}</style><main><nav><b>{title}</b>{note}</nav>
        <article>{content(view, work)}</article></main>"""
        (work / f"frame-{view}.png").write_bytes(browser.html(body, 1920, "main"))
    for i, line in enumerate(["", *(line for _, _, line in track)]):
        body = f"<style>{STYLE}</style><footer>{html.escape(line)}</footer>"
        (work / f"band-{i}.png").write_bytes(browser.html(body, 1920, "footer"))
    pictures = []
    seen = {}
    t = 0
    for i, (seconds, view, _) in enumerate(track, 1):
        frame = Image.new("RGB", (1920, 1080))
        frame.paste(Image.open(work / f"frame-{view}.png"))
        frame.paste(Image.open(work / f"band-{i}.png"), (0, 920))
        outline(frame, focus_box(view, seen.get(view, 0)))
        seen[view] = seen.get(view, 0) + 1
        pictures.append((view, t, frame.resize((640, 360))))
        t += seconds
    return pictures


def gif(work, path):
    from PIL import Image

    frames = []
    durations = []
    for view, seconds in GIF_STORY:
        frame = Image.open(work / f"frame-{view}.png").convert("RGB")
        frames.append(frame)
        marked = frame.copy()
        outline(marked, focus_box(view, 1 if view == "start" else 0))
        frames.append(marked)
        durations.extend([1200, seconds * 1000 - 1200])
    frames[0].save(path, save_all=True, append_images=frames[1:], loop=0, duration=durations)


# One outline at a time, in page coordinates. Each entry follows a spoken cue.
FOCUS = {
    "attack": [(380, 300, 555, 334), (875, 300, 1250, 334)],
    "timeline": [(930, 542, 1060, 582), (930, 486, 1060, 530)],
    "start": [None, (380, 290, 696, 366), (712, 290, 1028, 366), (1140, 394, 1262, 438)],
    "catch": [(1044, 290, 1360, 366)],
    "match": [(992, 582, 1345, 668)],
    "fake": [(392, 502, 490, 540)],
    "rejected": [(790, 619, 1358, 672)],
    "live": [(490, 239, 663, 277), (380, 290, 1350, 345)],
    "miss": [(382, 360, 663, 391)],
    "late": [(378, 676, 763, 735)],
    "mistake": [(1138, 285, 1305, 333)],
    "rows": [(380, 585, 1359, 668), (380, 506, 1359, 585)],
    "choice": [(711, 348, 1028, 389)],
    "decision": [(1126, 389, 1359, 559), None],
    "warning": [(784, 736, 1358, 823), None],
}


def focus_box(view, index):
    if view not in FOCUS or not (box := FOCUS[view][index]):
        return None
    _, left, top, right, bottom = VIEWS[view]
    scale = min(1740 / (right - left), 716 / (bottom - top))
    return tuple(
        round(center + (point - mid) * scale)
        for point, mid, center in zip(
            box, [(left + right) / 2, (top + bottom) / 2] * 2, [960, 496] * 2, strict=True
        )
    )


def outline(frame, box, gap=0):
    from PIL import ImageDraw

    if box:
        x, y, u, v = box
        ImageDraw.Draw(frame).rounded_rectangle(
            (x - gap, y - gap, u + gap, v + gap), radius=12, outline="#e46223", width=5
        )


def encode(work, new, track):
    from PIL import Image, ImageDraw

    process = r._encoder(new / "demo-captioned.mp4", new / "demo-clean.mp4", FRAME, FPS)
    frame = Image.new("RGB", (1920, 1240))
    frame.paste(Image.open(work / "band-0.png"), (0, 920))
    total = sum(s for s, _, _ in track) * FPS
    tick = 0
    seen = {}
    with process, process.stdin as pipe:
        for i, (seconds, view, _) in enumerate(track, 1):
            still = Image.open(work / f"frame-{view}.png").convert("RGB")
            frame.paste(still)
            frame.paste(Image.open(work / f"band-{i}.png"), (0, 1080))
            draw = ImageDraw.Draw(frame)
            index = seen.get(view, 0)
            seen[view] = index + 1
            box = focus_box(view, index)
            for k in range(seconds * FPS):
                if box and k < FPS:
                    frame.paste(still)
                    outline(frame, box, round(16 * (1 - k / FPS) ** 3))
                tick += 1
                draw.rectangle((0, 912, 1920 * tick // total, 919), fill="#ed6635")
                pipe.write(frame.tobytes())
    if process.returncode:
        raise SystemExit("ffmpeg failed")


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
            pictures = render(browser, work, track)
            browser.chromium.close()
        r.contact_sheet(pictures, new / "contact-sheet.jpg")
        if not args.preview:
            encode(work, new, track)
            (new / "demo.srt").write_text("".join(subtitles(track)), encoding="utf-8")
        if args.gif:
            gif(work, work / "demo.gif")
            args.gif.write_bytes((work / "demo.gif").read_bytes())
        for file in new.iterdir():
            file.replace(args.out / file.name)


if __name__ == "__main__":
    main()
