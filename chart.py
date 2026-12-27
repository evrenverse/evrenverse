# /// script
# requires-python = ">=3.11"
# dependencies = ["uharfbuzz==0.57.0"]
# ///
"""Draws the star chart of the profile README: one star per day of the last year.

The dial is a calendar without a year. A date has the same place every year, and the hand points at today.
All text becomes paths, because GitHub serves SVGs with a policy that blocks embedded fonts.
"""

import hashlib
import json
import math
import os
import sys
import urllib.request
from datetime import date, timedelta
from functools import cache
from pathlib import Path

import uharfbuzz as hb

ROOT = Path(__file__).parent
SWEEP = 6  # seconds the hand takes for its round

THEMES = {
    "dark": {"bg": "#0d1117", "ink": "#dfe8f7", "soft": "#8fa3c4", "grid": "#2f4060", "weekend": "#ff9d57"},
    "light": {"bg": "#ffffff", "ink": "#14264d", "soft": "#4d6187", "grid": "#bfcbdf", "weekend": "#c74a05"},
}

LAYOUTS = {
    "wide": {
        "size": (846, 624), "center": (535, 312), "radii": (85, 284, 310), "star": 8.4, "label": 14, "month": 13,
        "number": (34, -5), "caption": (13, 14, 30),
        "name": [("Evren", 57), ("Tiras", 123)], "name_size": 76,
        "intro": (19, 164, 26, ["The last twelve months,", "one star per day."]),
        "legend": (14, 520.5, 20, ["Bigger with more contributions.", "*Orange* on weekends.", "The hand points at today.",
                                   "Projects sit on the day", "their repo began.", "Redrawn every morning."]),
    },
    "narrow": {
        "size": (430, 634), "center": (215, 330), "radii": (60, 190, 213), "star": 6.4, "label": 12.5, "month": 13,
        "number": (26, -5), "caption": (12.5, 12, 27),
        "name": [("Evren Tiras", 57)], "name_size": 74,
        "intro": (19, 90, 23, ["The last twelve months, one star per day."]),
        "legend": (16, 581, 23, ["Bigger with more contributions. *Orange* on weekends.",
                                 "The hand points at today. Projects sit on the day",
                                 "their repo began. Redrawn every morning."]),
    },
}  # fmt: skip

# Label, first day of the repo, then for each layout: distance from the center, side of the label, its offset.
PROJECTS = [
    ("claude-statusline", date(2026, 4, 24), {"wide": (228, "w", 12, -7), "narrow": (176, "w", -6, -16)}),
    ("tendering thesis", date(2026, 7, 21), {"wide": (256, "e", 12, 5), "narrow": (172, "e", 10, 5)}),
    ("pdf-tool", date(2026, 7, 24), {"wide": (203, "e", 12, 0), "narrow": (152, "w", 10, 0)}),
    ("docx-tool", date(2026, 7, 24), {"wide": (162, "e", 12, 0), "narrow": (130, "e", 10, -5)}),
    ("xlsx-tool", date(2026, 7, 24), {"wide": (121, "e", 12, 0), "narrow": (108, "e", 10, -5)}),
    ("fau-lme-quarkdown", date(2026, 8, 14), {"wide": (147, "w", 12, 4), "narrow": (98, "e", 10, -2)}),
    ("proton-pass", date(2026, 8, 28), {"wide": (160, "w", 12, 0), "narrow": (174, "e", 10, 6)}),
    ("session-progress", date(2026, 12, 12), {"wide": (156, "w", 12, 0), "narrow": (84, "w", 10, 0)}),
    ("show-in-chat", date(2026, 12, 12), {"wide": (190, "w", 12, 0), "narrow": (108, "w", 10, 0)}),
    ("quick-replies", date(2026, 12, 12), {"wide": (224, "w", 12, 0), "narrow": (132, "w", 10, 0)}),
    ("magpie-quotas", date(2026, 12, 27), {"wide": (240, "e", 12, 0), "narrow": (152, "e", 10, 0)}),
]


def angle(day):
    """Degrees clockwise from the top; every date of a leap year has its own place."""
    return (day.replace(year=2028) - date(2028, 1, 1)).days / 366 * 360


def delay(day, today):
    """Seconds until the hand, which starts at today a year ago, passes the day."""
    return (angle(day) - angle(today) - 0.01) % 360 / 360 * SWEEP


@cache
def shape(text, weight, width):
    """The text as glyphs of size 1: a list of (x, advance, path commands)."""
    font = hb.Font(face())
    font.set_variations({"wght": weight, "wdth": width})
    buffer = hb.Buffer()
    buffer.add_str(text)
    buffer.guess_segment_properties()
    hb.shape(font, buffer)
    pen = hb.DrawFuncs()
    pen.set_move_to_func(lambda x, y, out: out.append(("M", [(x, y)])))
    pen.set_line_to_func(lambda x, y, out: out.append(("L", [(x, y)])))
    pen.set_quadratic_to_func(lambda a, b, x, y, out: out.append(("Q", [(a, b), (x, y)])))
    pen.set_cubic_to_func(lambda a, b, c, d, x, y, out: out.append(("C", [(a, b), (c, d), (x, y)])))
    pen.set_close_path_func(lambda out: out.append(("Z", [])))
    em, x, glyphs = face().upem, 0, []
    for info, pos in zip(buffer.glyph_infos, buffer.glyph_positions):
        out = []
        font.draw_glyph(info.codepoint, pen, out)
        glyphs.append((x / em, pos.x_advance / em, [(c, [(a / em, b / em) for a, b in pts]) for c, pts in out]))
        x += pos.x_advance
    return glyphs


@cache
def face():
    return hb.Face(hb.Blob.from_file_path(str(ROOT / "fonts/MonaSansVF[wdth,opsz,wght].ttf")))


def measure(text, size, weight=500, width=100, tracking=0):
    glyphs = shape(text, weight, width)
    return (glyphs[-1][0] + glyphs[-1][1]) * size + tracking * (len(glyphs) - 1)


def outline(glyphs, size, place):
    """Path data; `place` turns a glyph and a point on it (baseline at 0, y down) into a position on the page."""
    data = []
    for i, (x, advance, commands) in enumerate(glyphs):
        for command, points in commands:
            data.append(command + " ".join("%.1f %.1f" % place(i, x * size, advance * size, a * size, -b * size) for a, b in points))
    return "".join(data)


def text(string, x, y, size, css, weight=500, width=100, anchor="start", tracking=0):
    x -= {"start": 0, "middle": 0.5, "end": 1}[anchor] * measure(string, size, weight, width, tracking)
    data = outline(shape(string, weight, width), size, lambda i, gx, _, a, b: (x + gx + i * tracking + a, y + b))
    return f'<path class="{css}" d="{data}"/>'


def draw(days, total, today, theme, layout):
    form = LAYOUTS[layout]
    (width, height), (cx, cy), (hub, edge, rim) = form["size"], form["center"], form["radii"]
    color = THEMES[theme]

    def at(degrees, radius):
        turn = math.radians(degrees - 90)
        return cx + radius * math.cos(turn), cy + radius * math.sin(turn)

    def ray(degrees, start, end):
        (a, b), (c, d) = at(degrees, start), at(degrees, end)
        return f"M{a:.1f} {b:.1f}L{c:.1f} {d:.1f}"

    alt = f"Star chart of the last twelve months, one star per day, {total:,} contributions"
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img"><title>{alt}</title><style>',
        ".grid,.edge,.rim,.tick,.line{fill:none}"
        f".grid{{stroke:{color['grid']};stroke-width:.8}}.edge,.tick{{stroke:{color['soft']};stroke-width:.8}}"
        f".rim{{stroke:{color['soft']};stroke-width:1.6}}.ink{{fill:{color['ink']}}}.soft{{fill:{color['soft']}}}"
        f".weekend{{fill:{color['weekend']}}}.line{{stroke:{color['ink']};stroke-width:1.1;opacity:.8}}"
        f".ring{{fill:{color['bg']};stroke:{color['ink']};stroke-width:1.1}}.hand{{stroke:{color['ink']};stroke-width:2}}"
        f".halo{{fill:{color['ink']};stroke:{color['bg']};stroke-width:5;stroke-linejoin:round;paint-order:stroke}}"
        f".star{{stroke:{color['bg']};stroke-width:1.6;paint-order:stroke;transform-box:fill-box;transform-origin:center;"
        "animation:on .7s both}@keyframes on{0%{opacity:0;transform:scale(3)}}"
        f".turn{{transform-origin:{cx}px {cy}px;animation:turn {SWEEP}s linear}}@keyframes turn{{0%{{transform:rotate(-360deg)}}}}"
        "@media(prefers-reduced-motion:reduce){*{animation:none!important}}</style>",
    ]

    for i in range(4):
        out.append(f'<circle class="{"edge" if i == 3 else "grid"}" cx="{cx}" cy="{cy}" r="{hub + (edge - hub) * i / 3:.1f}"/>')
    out.append(f'<circle class="rim" cx="{cx}" cy="{cy}" r="{rim}"/>')
    leap_year = [date(2028, 1, 1) + timedelta(days=i) for i in range(366)]
    ticks = "".join(ray(angle(day), edge, edge + (7 if day.day in (5, 10, 15, 20, 25) else 3.5)) for day in leap_year)
    out.append(f'<path class="tick" d="{ticks}"/>')
    for month in range(1, 13):
        start = angle(date(2028, month, 1))
        end = angle(date(2028, month + 1, 1)) if month < 12 else 360
        out.append(f'<path class="grid" d="{ray(start, hub, rim)}"/>')
        out.append(month_name(f"{date(2028, month, 1):%B}", (start + end) / 2, form, at))

    # Under the stars and only as far as the day ticks, so that it never cuts a star or the name of a month.
    out.append(f'<g class="turn"><path class="hand" d="{ray(angle(today), hub, edge + 7)}"/></g>')
    out += stars(days, today, form, layout, at)
    nodes = [(at(angle(day), spot[layout][0]), label, spot[layout][1:]) for label, day, spot in PROJECTS]
    out.append('<path class="line" d="M' + "L".join(f"{x:.1f} {y:.1f}" for (x, y), _, _ in nodes) + '"/>')
    for (x, y), label, (side, dx, dy) in nodes:
        out.append(f'<circle class="ring" cx="{x:.1f}" cy="{y:.1f}" r="5"/><circle class="ink" cx="{x:.1f}" cy="{y:.1f}" r="2.2"/>')
        sign, anchor = (1, "start") if side == "e" else (-1, "end")
        out.append(text(label, x + sign * dx, y + dy + form["label"] * 0.35, form["label"], "halo", 650, 100, anchor))

    size, drop = form["number"]
    out.append(text(f"{total:,}", cx, cy + drop, size, "ink", 800, 115, "middle", -0.6))
    size, *drops = form["caption"]
    for drop, words in zip(drops, ("contributions", "in the last year")):
        out.append(text(words, cx, cy + drop, size, "soft", 550, 100, "middle"))
    for words, y in form["name"]:
        bearing = min(a for _, pts in shape(words, 800, 118)[0][2] for a, _ in pts) * form["name_size"]
        out.append(text(words, -bearing, y, form["name_size"], "ink", 800, 118, "start", -form["name_size"] * 0.034))
    size, y, step, lines = form["intro"]
    out += [text(words, 0, y + i * step, size, "ink") for i, words in enumerate(lines)]
    size, y, step, lines = form["legend"]
    for i, words in enumerate(lines):
        x = 0
        for j, part in enumerate(words.split("*")):  # *orange* words
            if part:
                out.append(text(part, x, y + i * step, size, "weekend" if j % 2 else "soft", 650 if j % 2 else 480))
                x += measure(part, size, 650 if j % 2 else 480)
    return "".join(out) + "</svg>\n"


def month_name(name, middle, form, at):
    """Along the rim; in the lower half the name runs the other way round, so that none stands on its head."""
    _, edge, rim = form["radii"]
    below = 90 < middle < 270
    size, turn = form["month"], -1 if below else 1
    radius = (edge + 7 + rim) / 2 + (size * 0.36 if below else -size * 0.36)
    whole = measure(name, size, 550)

    def place(_, x, advance, a, b):
        degrees = middle + turn * math.degrees((x + advance / 2 - whole / 2) / radius)
        px, py = at(degrees, radius)
        tilt = math.radians(degrees + (180 if below else 0))
        a -= advance / 2
        return px + a * math.cos(tilt) - b * math.sin(tilt), py + a * math.sin(tilt) + b * math.cos(tilt)

    return f'<path class="soft" d="{outline(shape(name, 550, 100), size, place)}"/>'


def boxes(layout, grow=0):
    """Label boxes and project nodes relative to the center."""
    form, found = LAYOUTS[layout], []
    for label, day, spot in PROJECTS:
        radius, side, dx, dy = spot[layout]
        turn = math.radians(angle(day) - 90)
        x, y, w = radius * math.cos(turn), radius * math.sin(turn), measure(label, form["label"], 650)
        left = x + dx if side == "e" else x - dx - w
        half = form["label"] * 0.55 + grow
        found.append((label, (left - grow, y + dy - half, left + w + grow, y + dy + half), (x, y)))
    return found


def collisions(layout):
    """Labels that touch each other, a node, a line, the number in the middle or the rim, and lines through the middle. Run by the test."""
    hub, edge, _ = LAYOUTS[layout]["radii"]
    found, bad = boxes(layout), []
    lines = [
        (f"{a} to {b}", [(ax + (bx - ax) * i / 200, ay + (by - ay) * i / 200) for i in range(201)])
        for (a, _, (ax, ay)), (b, _, (bx, by)) in zip(found, found[1:])
    ]
    bad += [f"the line {name} touches the hub" for name, points in lines if min(math.hypot(x, y) for x, y in points) < hub + 5]
    for i, (label, (x0, y0, x1, y1), _) in enumerate(found):
        if max(math.hypot(x, y) for x in (x0, x1) for y in (y0, y1)) > edge - 2:
            bad.append(f"{label} leaves the dial")
        if math.hypot(max(x0, 0, -x1), max(y0, 0, -y1)) < hub:
            bad.append(f"{label} touches the hub")
        bad += [f"the line {name} crosses {label}" for name, points in lines if any(x0 < x < x1 and y0 < y < y1 for x, y in points)]
        for j, (other, (a0, b0, a1, b1), (x, y)) in enumerate(found):
            if i < j and x0 < a1 and a0 < x1 and y0 < b1 and b0 < y1:
                bad.append(f"{label} touches {other}")
            if i != j and x0 - 5 < x < x1 + 5 and y0 - 5 < y < y1 + 5:
                bad.append(f"{label} covers the node of {other}")
    return bad


def stars(days, today, form, layout, at):
    """The angle is the day, the size its contributions. The distance from the center only avoids overlaps."""
    cx, cy = form["center"]
    hub, edge, _ = form["radii"]
    found = boxes(layout, 2)
    # More room beside a label than above it: a star on the line of the text reads as a bullet.
    labels = [(x0 - 5, y0, x1 + 5, y1) for _, (x0, y0, x1, y1), _ in found] + [(x - 8, y - 8, x + 8, y + 8) for _, _, (x, y) in found]
    joints = [node for _, _, node in found]

    def room(x, y):
        gaps = [math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1)) for x0, y0, x1, y1 in labels]
        for (ax, ay), (bx, by) in zip(joints, joints[1:]):
            dx, dy = bx - ax, by - ay
            t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
            gaps.append(math.hypot(x - ax - t * dx, y - ay - t * dy))
        return min(gaps)

    top, placed, out = max(count for _, count in days), [], []
    for day, count in sorted(days, key=lambda x: (-x[1], x[0])):
        if not count:
            continue
        r = max(0.9, form["star"] * math.sqrt(count / top))
        low, high, best = hub + r + 4, edge - r - 4, None
        for k in range(400):
            chance = int(hashlib.sha256(f"{day}{k}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
            x, y = at(angle(day) + 0.5, math.sqrt(low * low + (high * high - low * low) * chance))
            gap = min([math.hypot(x - a, y - b) - c - r for a, b, c in placed] + [room(x - cx, y - cy) - r + 2])
            if best is None or gap > best[0]:
                best = gap, x, y
            if gap > form["star"] * 0.6:
                break
        _, x, y = best
        placed.append((x, y, r))
        kind = "weekend" if day.weekday() > 4 else "ink"
        out.append(f'<circle class="star {kind}" cx="{x:.1f}" cy="{y:.1f}" r="{r:.2f}" style="animation-delay:{delay(day, today):.2f}s"/>')
    return out


def fetch(login, token):
    query = "query($l:String!){user(login:$l){contributionsCollection{contributionCalendar{totalContributions weeks{contributionDays{date contributionCount}}}}}}"
    request = urllib.request.Request(
        "https://api.github.com/graphql",
        json.dumps({"query": query, "variables": {"l": login}}).encode(),
        {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as answer:
        calendar = json.load(answer)["data"]["user"]["contributionsCollection"]["contributionCalendar"]
    days = [(date.fromisoformat(d["date"]), d["contributionCount"]) for w in calendar["weeks"] for d in w["contributionDays"]]
    if not calendar["totalContributions"]:
        sys.exit("GitHub returned no contributions, the charts stay as they are")
    return days[-365:], calendar["totalContributions"]


if __name__ == "__main__":
    days, total = fetch("evrenverse", os.environ["GITHUB_TOKEN"])
    (ROOT / "assets").mkdir(exist_ok=True)
    for theme in THEMES:
        for layout in LAYOUTS:
            (ROOT / f"assets/chart-{layout}-{theme}.svg").write_text(draw(days, total, days[-1][0], theme, layout))
    print(f"{total:,} contributions, {days[0][0]} to {days[-1][0]}")
