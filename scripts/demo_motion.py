"""Frame-accurate graphics and camera moves for the silent demo."""

from __future__ import annotations

import json
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

NAVY = "#0b1c32"
ORANGE = "#ee671f"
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
    if t >= 16:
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


# Resting frames are bounded by whitespace between complete elements, in CSS pixels.
# The same frame stays up across successive cues when only the outline changes.
START = (369, 282, 1371, 654)
CATCH = (369, 182, 1371, 546)
LIVE = (369, 135, 1371, 435)
BANKS = (369, 211, 1371, 621)
LIST = (369, 256, 1371, 679)
DECISION = (369, 256, 1371, 646)
END = (369, 256, 1371, 664)
DOWN = 1.05
PRESS = 1.32


def pointer(draw, x, y, age):
    if age < 0:
        return
    p = ease(age / 0.94)
    x += (-330 if x > 960 else 330) * (1 - p)
    y += 105 * (1 - p) + 50 * 4 * p * (1 - p)
    if age >= DOWN:
        radius = 28 + 170 * (age - DOWN)
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), outline=ORANGE, width=9)
    points = [
        (x + 1.55 * u, y + 1.55 * v)
        for u, v in [(0, 0), (4, 61), (19, 46), (33, 74), (46, 67), (32, 41), (54, 40), (0, 0)]
    ]
    draw.polygon(points, fill="#0b1528")
    draw.line(points, fill="white", width=6, joint="curve")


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

    def stage(self, view):
        if __package__:
            from .demo_cut import chapter
        else:
            from demo_cut import chapter
        title, note = chapter(view)
        return panel(title, note.replace("   ·   ", "   /   "))

    def page(self, view, name, rect, press=None, age=-1, *, marks=()):
        frame, d = self.stage(view)
        left, top, right, bottom = rect
        if name in ("live", "forged") and bottom > 437:
            raise ValueError("Keep the portal breadcrumb outside the frame")
        image = self.image("press-" + press if press and age >= DOWN else name)
        scale = min(1816 / (right - left), 712 / (bottom - top))
        width, height = round((right - left) * scale), round((bottom - top) * scale)
        x, y = 960 - width // 2, 530 - height // 2
        d.rounded_rectangle((x - 12, y - 12, x + width + 12, y + height + 12), 12, fill="white")
        frame.paste(
            image.resize((width, height), Image.Resampling.LANCZOS, box=tuple(2 * v for v in rect)), (x, y)
        )
        for a, b, c, e in marks:
            d.rounded_rectangle(
                (
                    x + (a - left) * scale,
                    y + (b - top) * scale,
                    x + (c - left) * scale,
                    y + (e - top) * scale,
                ),
                radius=12,
                outline=ORANGE,
                width=6,
            )
        if press:
            px, py = self.clicks[press]
            if not (left < px < right and top < py < bottom):
                raise ValueError(f"{press} falls outside its shot")
            pointer(d, x + (px - left) * scale, y + (py - top) * scale, age)
        return frame

    def portal(self, view, t):
        # The browser composite already removes the private breadcrumb. Stop in
        # the whitespace after the first complete result, before the next one.
        frame, _ = self.stage(view)
        source = self.image("frame-" + view)
        if view == "portal":
            # Keep the existing tear line between the decision and the single row.
            crop = source.crop((422, 138, 1498, 558))
            crop.paste(source.crop((422, 418, 1498, 432)), (0, 280))
            crop.paste(source.crop((422, 586, 1498, 712)), (0, 294))
            ImageDraw.Draw(crop).line((42, 416, 1037, 416), fill="#e46223", width=4)
            crop = crop.resize((1816, 709), Image.Resampling.LANCZOS)
        else:
            crop = source.crop((104, 136, 1816, 856))
        frame.paste(crop, (960 - crop.width // 2, 530 - crop.height // 2))
        return frame

    def picture(self, view, elapsed):
        if view == "attack":
            return opening(elapsed, self.rows)
        if view == "timeline":
            if elapsed < 7:
                return opening(elapsed + 11, self.rows)
            return self.page(view, "attack", (369, 265, 1371, 733), marks=[(870, 270, 1353, 357)])
        if view == "start":
            if elapsed < 5:
                return self.page(view, "start", (369, 56, 1371, 460), marks=[(375, 140, 1365, 176)])
            if elapsed < 18:
                return handover(elapsed - 5)
            return self.page(
                view, "start", START, "catch", elapsed - 21 + PRESS, marks=[(375, 598, 1365, 651)]
            )
        if view == "catch":
            return self.page(view, "catch", CATCH, marks=[(1040, 286, 1364, 370)])
        if view == "match":
            return self.page(view, "catch", (994, 556, 1350, 672), marks=[(997, 560, 1347, 668)])
        if view == "fake":
            if elapsed < PRESS:
                return self.page("catch", "catch", CATCH, "fake", elapsed)
            return self.page(view, "fake", (372, 453, 764, 679), marks=[(390, 500, 491, 542)])
        if view == "rejected":
            return self.page(view, "fake", (778, 454, 1370, 784), marks=[(783, 621, 1365, 672)])
        if view == "live":
            if elapsed < PRESS:
                return self.page("fake", "fake", (369, 55, 1371, 453), "live", elapsed)
            mark = (374, 140, 1285, 176) if elapsed < 5 else (374, 284, 1365, 345)
            return self.page(view, "live", LIVE, marks=[mark])
        if view in ("portal", "unsigned"):
            return self.portal(view, elapsed)
        if view in ("forged", "miss") and elapsed < PRESS:
            name = "live" if view == "forged" else "forged"
            return self.page(name, name, LIVE, view, elapsed)
        if view == "forged":
            return self.page(view, "forged", LIVE, marks=[(375, 352, 1131, 430)])
        if view == "miss":
            return self.page(view, "miss", (369, 347, 1371, 793), marks=[(375, 352, 1131, 454)])
        if view == "late":
            return self.page(view, "miss", (369, 569, 771, 760), marks=[(375, 674, 764, 734)])
        if view == "banks":
            marks = [(376, 344, 684, 477), (1056, 344, 1364, 477)] if elapsed < 5 else [(692, 344, 1048, 477)]
            return self.page(view, "banks", BANKS, "mistake", elapsed - 10 + PRESS, marks=marks)
        if view == "mistake":
            return self.page(
                view,
                "mistake",
                (369, 211, 1371, 588),
                "list",
                elapsed - 6 + PRESS,
                marks=[(467, 483, 662, 574)],
            )
        if view == "list":
            return self.page(view, "list", LIST, marks=[(375, 260, 1365, 337)])
        if view == "rows":
            strip = (375, 586, 1365, 670) if elapsed < 5 else (375, 505, 1365, 587)
            return self.page(view, "list", LIST, marks=[strip])
        if view == "choice":
            return self.page(
                view, "list", LIST, "decision", elapsed - 5 + PRESS, marks=[(375, 475, 1365, 506)]
            )
        if view == "decision":
            marks = [(1123, 385, 1364, 563)] if elapsed < 6 else []
            return self.page(view, "decision", DECISION, marks=marks)
        if view == "end":
            if elapsed < PRESS:
                return self.page("decision", "decision", DECISION, "end", elapsed)
            return self.page(view, "end", END, marks=[(870, 369, 1240, 458)])
        if view == "comparison":
            return self.page(view, "catch", (369, 546, 1371, 889), marks=[(375, 799, 977, 875)])
        if view == "ask":
            return self.page(view, "ask", (369, 135, 1371, 460), marks=[(375, 333, 1285, 388)])
        if view == "answer":
            return self.page(view, "ask", (369, 339, 1371, 743), marks=[(375, 465, 762, 598)])
        if view == "warning":
            if elapsed < 7:
                return self.page(view, "ask", (778, 665, 1370, 850), marks=[(782, 738, 1365, 846)])
            return self.page(view, "ask", (370, 594, 763, 743), marks=[(375, 600, 760, 736)])
        if view in ("study", "returning", "new"):
            return results(elapsed + {"study": 0, "returning": 6, "new": 13}[view], self.counts)
        if view == "try":
            frame, _ = self.stage(view)
            frame.paste(self.image("frame-try").crop((60, 132, 1860, 861)), (60, 166))
            return frame
        raise ValueError(view)
