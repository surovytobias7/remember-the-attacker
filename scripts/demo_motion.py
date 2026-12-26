"""Frame-accurate graphics and camera moves for the silent demo."""

from __future__ import annotations

import itertools
import json
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

NAVY = "#0b1c32"
INK = "#122846"
PALE = "#b8cce1"
BLUE = "#79bcff"
GOLD = "#ffae6c"
MINT = "#65e2bd"
WHITE = "#f8fbff"


def ease(t):
    x = min(1, max(0, t))
    return x * x * (3 - 2 * x)


@lru_cache(maxsize=48)
def font(size, bold):
    for family in ("LiberationSans", "Arial", "DejaVuSans"):
        try:
            return ImageFont.truetype(family + ("-Bold" if bold else "-Regular") + ".ttf", size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def label(draw, x, y, text, size, color=WHITE, *, bold=True, center=False):
    draw.text((x, y), text, fill=color, font=font(size, bold), anchor="mm" if center else "lm")


def panel(title, note):
    screen = Image.new("RGB", (1920, 920), NAVY)
    d = ImageDraw.Draw(screen)
    d.rounded_rectangle((92, 58, 108, 97), 8, fill=GOLD)
    label(d, 132, 80, title, 34)
    d.text((1820, 80), note, font=font(31, False), anchor="rm", fill=PALE)
    d.line((92, 141, 1820, 141), fill="#34506b", width=2)
    return screen, d


def replay(runs):
    from rta.ui import data

    demo = data.load_demo(runs, 105)
    case = next(c for c in demo.world.campaigns if c.campaign_id == "W2-05")
    rows = data.timeline(demo, case)
    # The short labels below describe these six events in order.
    expected = (
        "password+push",
        "New device",
        "session_cookie",
        "Transfer limit",
        "New payee",
        "Instant transfer",
    )
    if not all(word in row.summary for word, row in zip(expected, rows, strict=True)):
        raise ValueError("Check opening labels against W2-05")
    if rows[4].cells[data.ON].action != "block" or not rows[5].harm:
        raise ValueError("Check block and harm against W2-05")
    return [(row.ts.strftime("%H:%M"), row.cells[data.OFF].score, row.cells[data.ON].score) for row in rows]


def opening(t, rows):
    screen, d = panel(
        "Remember the Attacker", "FakeMeko   /   Chosen example   /   Fixed rules   /   World 105"
    )
    if t < 6:
        label(d, 96, 250, "FRAUD DESK     /     11 DAYS EARLIER", 38, GOLD)
        label(d, 88, 395, "Account takeover", 138)
        label(d, 96, 543, "A customer loses control of their account.", 54, PALE, bold=False)
        x = 108 + round(1550 * ease(t / 1.8))
        d.line((108, 660, 1660, 660), fill="#304964", width=7)
        d.line((108, 660, x, 660), fill=GOLD, width=7)
        for cx in range(108, 1661, 155):
            if cx <= x:
                d.ellipse((cx - 14, 646, cx + 14, 674), fill=GOLD)
        if t >= 1.8:
            p = ease((t - 1.8) / 0.8)
            d.rounded_rectangle((96, 735, 96 + round(770 * p), 835), 22, fill=MINT)
            if p == 1:
                label(d, 130, 786, "Analyst confirmed the attack", 48, NAVY)
        return screen
    label(d, 94, 248, "Same crew. New customer.", 92)
    label(d, 96, 348, "Risk score at each step    /    Hold or block from 72", 40, PALE, bold=False)
    for i, (y, color) in enumerate(((596, BLUE), (775, GOLD))):
        label(d, 94, y, ("Memory off", "Memory on")[i], 42, color)
        d.line((382, y, 1740 if i == 0 else 1460, y), fill="#314967", width=6)
    events = ("Login", "New device", "Login again", "Limit raised", "New payee", "Cash-out")
    for j, (clock, off, on) in enumerate(rows):
        age = t - (6.1, 7.15, 8.2, 9.25, 10.4, 12.65)[j]
        if age < 0:
            continue
        x = 420 + 260 * j
        p = ease(age / 0.65)
        label(d, x, 437 + 20 * (1 - p), clock, 32, PALE, center=True)
        label(d, x, 492 + 20 * (1 - p), events[j], 37, center=True)
        for i, (y, color, score) in enumerate(((596, BLUE, off), (775, GOLD, on))):
            if i and j == 5:
                continue
            if j:
                d.line((x - 207, y, x - 207 + 207 * p, y), fill=color, width=8)
            if p > 0.48:
                radius = round(53 * p)
                d.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)
                label(d, x, y, str(score), 42, NAVY, center=True)
    if t >= 13.3:
        label(d, 1720, 680, "Never flagged", 34, BLUE, center=True)
    if t >= 14:
        label(d, 1720, 750, "BLOCKED", 45, GOLD, center=True)
        label(d, 1720, 810, "13 min early", 35, GOLD, center=True)
    return screen


def handover(t):
    screen, d = panel("02   /   How the lesson travels", "FakeMeko   /   Chosen example   /   World 105")
    label(d, 94, 252, "A signed pattern survives the handover", 74)
    for x in (350, 960, 1570):
        d.line((x, 526, min(x + 610, 1570), 526), fill="#446581", width=7)
    for x, name, status, color in (
        (350, "Detector A", "Offline" if t >= 4 else "Attack confirmed", PALE if t >= 4 else GOLD),
        (960, "Meko", "Signed pattern" if t >= 3 else "Shared memory", MINT),
        (
            1570,
            "Detector B",
            "Signature valid" if t >= 11 else "Starts empty" if t >= 8 else "Not started",
            BLUE,
        ),
    ):
        d.rounded_rectangle((x - 226, 379, x + 226, 674), 32, fill="#152f4c", outline=color, width=4)
        label(d, x, 462, name, 61, color, center=True)
        label(d, x, 575, status, 39, center=True)
    for start, x in ((0.5, 350), (8.2, 960)):
        if start <= t < start + 2.5:
            p = ease((t - start) / 2.5)
            cx = x + 610 * p
            cy = 680 + 35 * 4 * p * (1 - p)
            d.rounded_rectangle((cx - 115, cy - 43, cx + 115, cy + 43), 16, fill=MINT)
            label(d, cx, cy, "SIGNED", 34, NAVY, center=True)
    notes = [
        "A writes the steps, signed by the bank.",
        "Meko links the lesson to decisions and withdrawals.",
        "B retrieves the pattern from Meko.",
        "B checks the signature before it trusts the pattern.",
    ]
    label(d, 960, 799, notes[sum(t >= v for v in (4, 8, 11))], 45, center=True)
    return screen


def results(t, counts):
    screen, d = panel("06   /   The study", "FakeMeko   /   One detector   /   20 simulated months")
    label(d, 92, 237, "Attacks caught in time", 82)
    label(d, 94, 338, "Before the money left or the customer was locked out", 41, PALE, bold=False)
    if t < 6:
        label(d, 94, 501, "One detector   /   Sharing off", 57)
        for i in range(20):
            p = ease((t - i * 0.15) / 0.8)
            x = 96 + i * 86
            d.rounded_rectangle((x, 766 - 138 * p, x + 62, 766), 9, fill=BLUE)
        label(d, 96, 839, "20 simulated months", 38, PALE)
        return screen
    for i, (title, values) in enumerate(zip(("Returning crews", "New attacks"), counts, strict=True)):
        x = 96 + i * 900
        label(d, x, 453, title, 53)
        for j, (count, total) in enumerate(values):
            y = 572 + 174 * j
            color = (GOLD, BLUE)[j]
            label(d, x, y, ("With memory", "Without memory")[j], 37, color)
            d.rounded_rectangle((x, y + 40, x + 756, y + 94), 12, fill="#294460")
            age = t - (6 if i == 0 else 13) - j * 1.25
            if age >= 0:
                p = ease(age / 2.5)
                width = round(756 * count / total * p)
                if width:
                    d.rectangle((x, y + 40, x + width - 1, y + 94), fill=color)
                if p == 1:
                    label(d, x + 487, y, f"{count} of {total}", 46)
    return screen


# Each camera target is the rectangle to keep in view, in CSS pixels. Times are local to
# a run of cues on a single page. Pauses between moves leave the text readable.
START = (372, 283, 1368, 596)
CATCH = (372, 284, 1368, 546)
BANKS = (372, 258, 1368, 612)
LIST = (372, 258, 1368, 674)
CHOICE = (372, 258, 1368, 510)
DECISION = (372, 258, 1368, 567)
LIVE = (372, 230, 1368, 437)

# (seconds, target). Interpolate the previous framing into each new one.
PATHS = {
    "attack": [(0, (372, 267, 1368, 410)), (2.6, (372, 267, 1368, 725))],
    "start": [(0, START), (2.6, (372, 283, 1035, 373))],
    "catch": [
        (0, CATCH),
        (3, (1035, 284, 1366, 373)),
        (5.2, (1035, 284, 1366, 373)),
        (7, (979, 544, 1368, 666)),
        (9, (979, 544, 1368, 666)),
        (9.8, CATCH),
    ],
    "fake": [
        (0, (372, 391, 1368, 781)),
        (2.6, (372, 458, 762, 678)),
        (5, (372, 458, 762, 678)),
        (6.2, (781, 455, 1368, 675)),
        (8.2, (781, 455, 1368, 675)),
        (9.2, (372, 230, 694, 282)),
    ],
    "live": [(0, LIVE), (2.5, (372, 230, 690, 284)), (5, (372, 230, 690, 284)), (7.7, (372, 284, 1368, 437))],
    "forged": [(0, LIVE), (2.1, (372, 346, 1123, 437))],
    "miss": [
        (0, (372, 350, 1368, 755)),
        (1.25, (372, 352, 1130, 456)),
        (5, (372, 352, 1130, 456)),
        (7.8, (372, 616, 783, 755)),
    ],
    "banks": [
        (0, BANKS),
        (2.4, (372, 342, 1368, 486)),
        (5, (372, 342, 1368, 486)),
        (6, (704, 341, 1038, 485)),
        (8, (704, 341, 1038, 485)),
        (8.9, BANKS),
    ],
    "mistake": [
        (0, (372, 260, 1368, 596)),
        (2.4, (372, 354, 1120, 586)),
        (4.5, (372, 354, 1120, 586)),
        (5.4, (372, 260, 1368, 596)),
    ],
    "list": [
        (0, (372, 260, 1368, 403)),
        (2, (372, 260, 1368, 403)),
        (4, LIST),
        (10, LIST),
        (12.5, (372, 438, 1246, 670)),
        (15, (372, 438, 1246, 670)),
        (17.6, CHOICE),
    ],
    "decision": [(0, (870, 382, 1368, 568)), (2, (870, 382, 1368, 568)), (4.6, DECISION)],
    "end": [
        (0, (372, 260, 1368, 654)),
        (3, (870, 357, 1368, 452)),
        (6, (870, 357, 1368, 452)),
        (8.5, (372, 260, 1368, 654)),
    ],
    "ask": [
        (0, (372, 262, 1368, 455)),
        (2.6, (372, 327, 1368, 388)),
        (5, (372, 327, 1368, 388)),
        (7.6, (780, 462, 1368, 730)),
        (10, (780, 462, 1368, 730)),
        (13, (780, 668, 1368, 845)),
        (17, (780, 668, 1368, 845)),
        (20, (780, 736, 1368, 933)),
    ],
}


def mix(a, b, p):
    return tuple(x + (y - x) * p for x, y in zip(a, b, strict=True))


def camera(path, t):
    for (start, a), (end, b) in itertools.pairwise(path):
        if t <= end:
            return mix(a, b, ease((t - start) / (end - start)))
    return path[-1][1]


def pointer(draw, x, y, age):
    if age < 0:
        return
    p = ease(age / 1.26)
    x += (-330 if x > 960 else 330) * (1 - p)
    y += 105 * (1 - p) + 50 * 4 * p * (1 - p)
    if age >= 1.48:
        radius = 18 + 100 * (age - 1.48)
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), outline="#ed6635", width=7)
    points = [
        (x + u, y + v) for u, v in [(0, 0), (4, 61), (19, 46), (33, 74), (46, 67), (32, 41), (54, 40), (0, 0)]
    ]
    draw.polygon(points, fill="#0b1528")
    draw.line(points, fill="white", width=4, joint="curve")


class Film:
    def __init__(self, work, counts):
        self.work = work
        self.image = lru_cache(maxsize=6)(self._image)
        self.rows = replay(work / "runs")
        self.counts = counts
        self.clicks = json.loads((work / "clicks.json").read_text(encoding="utf-8"))

    def _image(self, name):
        with Image.open(self.work / f"{name}.png") as image:
            return image.convert("RGB")

    def page(self, view, name, rect, press=None, age=-1):
        frame = self.image("frame-" + view).copy()
        d = ImageDraw.Draw(frame)
        d.rectangle((58, 135, 1862, 853), fill="white")
        left, top, right, bottom = rect
        scale = min(1760 / (right - left), 708 / (bottom - top))
        cx, cy = (left + right) / 2, (top + bottom) / 2
        image = self.image("press-" + press if press and age >= 1.48 else name)
        # Pad beyond the main column with white, never the sidebar or portal breadcrumb.
        limit = 437 if name in ("live", "forged") else image.height / 2
        x1, y1 = left, top
        x2, y2 = right, min(limit, bottom)
        x, y = round(960 + (x1 - cx) * scale), round(496 + (y1 - cy) * scale)
        size = round((x2 - x1) * scale), round((y2 - y1) * scale)
        frame.paste(
            image.resize(size, Image.Resampling.BILINEAR, box=(2 * x1, 2 * y1, 2 * x2, 2 * y2)), (x, y)
        )
        if press:
            px, py = self.clicks[press]
            pointer(d, 960 + (px - cx) * scale, 496 + (py - cy) * scale, age)
        return frame

    def portal(self, view, t):
        frame = self.image("frame-" + view)
        if view == "unsigned":
            return frame
        # The portal is already cropped and joined before the zoom. Only use those safe pixels.
        p = ease(t / 2.25)
        box = mix((56, 116, 1864, 876), (452, 586, 1468, 719), p)
        out = frame.copy()
        height = round(1808 * (box[3] - box[1]) / (box[2] - box[0]))
        ImageDraw.Draw(out).rectangle((57, 137, 1862, 855), fill="white")
        out.paste(frame.resize((1808, height), Image.Resampling.BILINEAR, box=box), (56, 496 - height // 2))
        return out

    def picture(self, view, elapsed):
        if view == "attack":
            return opening(elapsed, self.rows)
        if view == "timeline":
            if elapsed < 5:
                return opening(elapsed + 11, self.rows)
            return self.page(view, "attack", camera(PATHS["attack"], elapsed - 5))
        if view == "start":
            if elapsed < 5:
                return self.page(view, "start", camera(PATHS["start"], elapsed))
            if elapsed < 18:
                return handover(elapsed - 5)
            return self.page(view, "start", START, "catch", elapsed - 19.25)
        if view in ("catch", "match"):
            t = elapsed + (6 if view == "match" else 0)
            return self.page(view, "catch", camera(PATHS["catch"], t), "fake", t - 9.25)
        if view in ("fake", "rejected"):
            t = elapsed + (5 if view == "rejected" else 0)
            return self.page(view, "fake", camera(PATHS["fake"], t), "live", t - 8.25)
        if view in ("portal", "unsigned"):
            return self.portal(view, elapsed)
        if view in ("forged", "miss"):
            name = "live" if view == "forged" else "forged"
            if elapsed < 1.75:
                return self.page(name, name, LIVE, view, elapsed)
            elapsed -= 1.75
        if view in ("study", "returning", "new"):
            return results(elapsed + {"study": 0, "returning": 6, "new": 13}[view], self.counts)
        if view == "try":
            return self.image("frame-try")
        name, offset, press, when = {
            "live": ("live", 0, None, 0),
            "forged": ("forged", 0, None, 0),
            "miss": ("miss", 0, None, 0),
            "late": ("miss", 5, None, 0),
            "banks": ("banks", 0, "mistake", 8.25),
            "mistake": ("mistake", 0, "list", 4.25),
            "list": ("list", 0, None, 0),
            "rows": ("list", 6, None, 0),
            "choice": ("list", 16, "decision", 3.25),
            "decision": ("decision", 0, "end", 9.25),
            "end": ("end", 0, None, 0),
            "ask": ("ask", 0, None, 0),
            "answer": ("ask", 5, None, 0),
            "warning": ("ask", 10, None, 0),
        }[view]
        return self.page(view, name, camera(PATHS[name], elapsed + offset), press, elapsed - when)
