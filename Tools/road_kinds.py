#!/usr/bin/env python3
"""Work out the kind of every larger road of Vietnam and write vn.wnroads.

Most roads carry no sign with a speed limit. Their number follows from the law
(Thông tư 38/2024/TT-BGTVT): from the kind of the road, from the place (built up
or not) and from the vehicle. The map says the first two only in a roundabout
way. This tool works them out, once, on a big computer, so that the phone only
has to look them up.

    python road_kinds.py <road_base.txt> <folder for the result>

road_base.txt comes from road_base.py. The result:

    vn.wnroads        the file of the app (format: see file_text)
    measured.txt      how often the law gives the number that is posted
    kinds.tsv         kinds and names of the roads, for looking things up

How the kind is found
---------------------
1. Median. The tags say it, or the other side of the road does: a line that runs
   against this one on its left hand, 4 to 60 m away, and bears the same name.
   Or a newspaper or an office does, see medians/vn_reported.tsv.
2. Lanes of a one way road: the tag, else one.
3. Built up or not: the streets, the houses and the land around, see place_score.
   The file tells apart what is certain and what is only the better guess.
4. Pieces of one road are put in a row (strokes). What lasts only a moment there
   takes the kind of its neighbours: tags change at every crossing, the number
   for the rider does not. The two sides of a road agree about the place they lie in, see
   agree_with_the_other_side.
5. Where the signs on the rest of the road close by agree about another number,
   that is the better guess, see follow_own_signs.
6. The small streets have no line. A map of small cells says where the towns are,
   see built_up_cells: there the 50 of such a street is certain.
"""

import bisect
import math
import os
import re
import sys
import time
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_vn_pack as pack  # noqa: E402
import road_base as base  # noqa: E402
import road_measure  # noqa: E402

FORMAT = 1
M = math.radians(1e-5) * pack.EARTH_RADIUS_M      # metres per 1e-5 degrees of latitude

LINK_OF = {8: 1, 9: 2, 10: 3, 11: 4}              # class of a link -> class of its road
BIG = frozenset((1, 2, 3, 4, 8, 9, 10, 11))
SMALL = frozenset((5, 6, 12))

# Medians
PAIR_MIN_M = 2.0
PAIR_MAX_M = 60.0
PAIR_NAMELESS_MAX_M = 40.0       # nothing but the class speaks for it, so it has to be close
PAIR_QUIET_MAX_M = 30.0          # the same for small streets: the next one may be only a row of houses away
PAIR_STEP_M = 20.0
MIDDLE_M = 25.0                  # a line in the middle of a road has both of its sides that close
PAIR_COS = -0.8                  # within 37 degrees of the opposite direction
CANAL_M = 18.0                   # so far apart the two streets that bear the name of a canal are its banks: water is no median

# Two carriageways in one direction
OUTER_MIN_M = 3.0
OUTER_MAX_M = 35.0
OUTER_STEP_M = 40.0
OUTER_SIGNS_M = 10000.0          # so many metres with a sign have to speak for the lower number in a town
OUTER_OWN_M = 500.0              # and so many on the street itself: they count before those of the town
OUTER_TILE = 20000               # and they come from here and the eight tiles around, 0.2 degrees each: the town and its surroundings

# Lasting for a moment only
SHORT_M = 250.0                  # median or not
SHORT_WEAK_M = 800.0             # the same where nobody has written the lanes down
SHORT_SURE_M = 150.0             # no median although the map says so: the app closes that much by itself along a route
ZONE_MIN_M = 800.0

SIGN_GAP_M = 120.0               # the app closes gaps up to that length between two equal signs
BESIDE_M = 30.0                  # the app looks for roads up to 20 m away from the rider
SIMPLIFY_M = 4.0
LINE_MAX_M = 6000.0              # longer lines have boxes that hold half a province

# The zones of the file. A sure one is at least about three times as likely as the other side, the likely ones are the better guess.
LIKELY_BUILT_UP, BUILT_UP, OUTSIDE, LIKELY_OUTSIDE = 0, 1, 2, 3

# (vehicle, zone, divided) -> km/h
LAW = {
    ("car", 1, 1): 60, ("car", 1, 0): 50, ("car", 2, 1): 90, ("car", 2, 0): 80,
    ("motorbike", 1, 1): 60, ("motorbike", 1, 0): 50, ("motorbike", 2, 1): 70, ("motorbike", 2, 0): 60,
}


def divided(way):
    """1 for a road with a median or a one way road with two lanes or more."""
    return 1 if way % 10 >= 2 else 0


def law_kmh(vehicle, way, zone):
    return LAW[(vehicle, 2 if zone >= OUTSIDE else 1, divided(way))]


# --------------------------------------------------------------------------
# The roads
# --------------------------------------------------------------------------

_PREFIX = re.compile(r"^(duong|dai lo|pho|dl|d|tuyen duong|truc duong)\s+")
_NATIONAL = re.compile(r"\b(quoc lo|ql|qlo)\s*\.?\s*0*([0-9]+[a-z]?)\b")
_PROVINCE = re.compile(r"\b(tinh lo|duong tinh|dt|tl|ht|duong huyen|huyen lo|dh|hl)\s*\.?\s*0*([0-9]+[a-z]?)\b")


# Words of a road that leads from place to place. Any other name is that of a street in a town.
_WAY_WORDS = re.compile(r"\b(quoc lo|ql|tinh|dt|tl|huyen|dh|hl|huong lo|cao toc|vanh dai|tranh|noi|gom|song hanh|truc|ven bien|lien|tuyen|"
                        r"ho chi minh|hanh lang|bien gioi|deo|cau|ham|[a-z]*[0-9]+[a-z]*)\b")


def plain(text):
    """Lower case letters without marks: one road is spelled in many ways."""
    text = unicodedata.normalize("NFD", text.replace("Đ", "D").replace("đ", "d"))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    text = " ".join(re.sub(r"[^0-9a-z]+", " ", text).split())
    return text


def name_key(name):
    text = plain(name)
    previous = None
    while previous != text:
        previous = text
        text = _PREFIX.sub("", text)
    return text


# The road for the people beside an expressway. One runs on each side of it, but the two are no sides of one road.
_FRONTAGE = re.compile(r"\b(gom|song hanh|dan sinh)\b")
_CANAL = re.compile(r"^(?!cau\b)(?!.*\brach (gia|gam|mieu|soi)\b).*\b(kenh|rach|muong)\b")      # but Rạch Giá is a town


def is_street_name(name):
    """True for a name as streets have it: a person, a day, a place. Not for a number and not for "from here to there"."""
    text = name_key(name)
    if " thang " in text:                    # 30 Tháng 4 is a day
        return True
    return len(text) > 1 and not re.search(r"\s[-\u2013]\s", name) and not _WAY_WORDS.search(text)


def ref_keys(ref, name):
    keys = set()
    for part in re.split(r"[;,/]", ref):
        text = plain(part).replace(" ", "")
        if text:
            keys.add(text)
    text = plain(name)
    for match in _NATIONAL.finditer(text):
        keys.add("ql" + match.group(2))
    return frozenset(keys)


class Road(object):
    """One way of the map."""

    __slots__ = ("way_id", "cls", "oneway", "lanes", "width", "speed", "flags", "points", "name", "ref", "key", "refs",
                 "around", "roofs", "at", "median", "zones", "takes_over")

    def __init__(self, way_id, cls, oneway, lanes, width, speed, flags, points, name="", ref="", around=""):
        self.way_id = way_id
        self.cls = cls
        self.oneway = oneway
        self.lanes = lanes
        self.width = width
        # No sign says 87: the app takes such a road for one without a sign, so it needs its number by the law.
        self.speed = speed if speed % 5 == 0 else 0
        self.flags = flags
        self.points = points
        self.name = name
        self.ref = ref
        self.key = name_key(name)
        self.refs = ref_keys(ref, name)
        self.around = around     # letters, see road_base.SURROUNDINGS
        self.roofs = ""          # letters, see road_base.ROOFS
        self.at = [0.0]
        for a, b in zip(points, points[1:]):
            self.at.append(self.at[-1] + base.metres(a, b))
        self.median = []         # runs (from m, to m, 0 or 1, sure 0 or 1)
        self.zones = []          # runs (from m, to m, 1 or 2)
        self.takes_over = False  # a link or a roundabout: it keeps the number of its road

    @property
    def length(self):
        return self.at[-1]

    @property
    def base_class(self):
        return LINK_OF.get(self.cls, self.cls)

    def place(self, metre):
        """The point (lat5, lon5 as floats) that many metres from the start."""
        index = min(max(bisect.bisect_right(self.at, metre) - 1, 0), len(self.points) - 2)
        size = self.at[index + 1] - self.at[index]
        share = min(1.0, max(0.0, (metre - self.at[index]) / size)) if size else 0.0
        a, b = self.points[index], self.points[index + 1]
        return a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share

    def direction(self, metre):
        """Unit vector (east, north) of the travel at that place."""
        index = min(max(bisect.bisect_right(self.at, metre) - 1, 0), len(self.points) - 2)
        a, b = self.points[index], self.points[index + 1]
        x = (b[1] - a[1]) * math.cos(math.radians(a[0] * 1e-5))
        y = b[0] - a[0]
        size = math.hypot(x, y) or 1.0
        return x / size, y / size


class Country(object):
    """What road_base.txt holds."""

    def __init__(self):
        self.head = {}
        self.roads = []
        self.places = []
        self.signs = []


def read_base(lines):
    country = Country()
    last = None
    for line in lines:
        kind = line[:1]
        if kind == "U":
            if last:
                last.roofs = line.rstrip("\n")[2:]
        elif kind == "B":
            last = None
            text, name, ref, around = line.rstrip("\n").split("\t")
            fields = text.split(" ", 8)
            points = pack.polyline_decode(fields[8])
            if len(points) >= 2:
                numbers = [int(value) for value in fields[1:8]]
                last = Road(*(numbers + [points, name, ref, around]))
                country.roads.append(last)
        elif kind == "N":
            text, name = line.rstrip("\n").split("\t")
            _, lat, lon, place = text.split()
            country.places.append((int(lat), int(lon), int(place), name))
        elif kind == "S":
            text, sign = line.rstrip("\n").split("\t")
            _, lat, lon, heading = text.split()
            country.signs.append((int(lat), int(lon), int(heading), sign))
        elif kind == "H":
            _, key, value = line.rstrip("\n").split(" ", 2)
            country.head[key] = value
    return country


# --------------------------------------------------------------------------
# Median or not
# --------------------------------------------------------------------------

def same_road(a, b):
    """True when nothing speaks against the two lines being sides of one road, and something for it."""
    if a.key and b.key:
        return a.key == b.key or bool(a.refs & b.refs)
    if a.refs and b.refs:
        return bool(a.refs & b.refs)
    return a.base_class == b.base_class


def is_nameless_pair(a, b):
    return not ((a.key and a.key == b.key) or a.refs & b.refs)


class Lines(object):
    """The pieces of one way lines by place."""

    STEP = 90                    # cells of about 100 m

    def __init__(self, roads):
        self.cells = {}
        for index, road in enumerate(roads):
            if not road.oneway or road.flags & base.F_ROUNDABOUT:
                continue
            for a, b in zip(road.points, road.points[1:]):
                steps = max(abs(b[0] - a[0]), abs(b[1] - a[1])) // self.STEP + 1
                seen = None
                for step in range(steps + 1):
                    key = ((a[0] + (b[0] - a[0]) * step // steps) // self.STEP, (a[1] + (b[1] - a[1]) * step // steps) // self.STEP)
                    if key != seen:
                        self.cells.setdefault(key, []).append((index, a, b))
                        seen = key

    def around(self, lat, lon):
        row, column = int(lat) // self.STEP, int(lon) // self.STEP
        for r in (row - 1, row, row + 1):
            for c in (column - 1, column, column + 1):
                for item in self.cells.get((r, c), ()):
                    yield item


def partners(road, own, metre, lines, roads):
    """The lines that are the other side of the road on the left hand of this place: (metres to it, index, from, to, share of the way between)."""
    lat, lon = road.place(metre)
    dx, dy = road.direction(metre)
    shrink = math.cos(math.radians(lat * 1e-5)) * M
    for index, a, b in lines.around(lat, lon):
        if index == own:
            continue
        ax, ay = (a[1] - lon) * shrink, (a[0] - lat) * M
        ex, ey = (b[1] - a[1]) * shrink, (b[0] - a[0]) * M
        size = math.hypot(ex, ey)
        along = ex * dx + ey * dy
        if not size or along > PAIR_COS * size:
            continue
        share = -(ax * dx + ay * dy) / along
        if not -0.02 <= share <= 1.02:
            continue
        left = -(ax + share * ex) * dy + (ay + share * ey) * dx
        if not PAIR_MIN_M <= left <= PAIR_MAX_M:
            continue
        other = roads[index]
        if not same_road(road, other):
            continue
        if left > (PAIR_QUIET_MAX_M if road.cls in SMALL else PAIR_NAMELESS_MAX_M) and is_nameless_pair(road, other):
            continue
        if left > CANAL_M and _CANAL.search(road.key):
            continue
        yield left, index, a, b, share


def has_partner(road, own, metre, lines, roads):
    return next(partners(road, own, metre, lines, roads), None) is not None


def other_side(road, own, metre, lines, roads):
    """(index, metres from its start) of the other side of the road at this place, the nearest one, or None."""
    nearest = min(partners(road, own, metre, lines, roads), default=None)
    if nearest is None:
        return None
    _, index, a, b, share = nearest
    other = roads[index]
    first = next(i for i in range(len(other.points) - 1) if other.points[i] == a and other.points[i + 1] == b)
    return index, other.at[first] + min(1.0, max(0.0, share)) * (other.at[first + 1] - other.at[first])


def lies_between(road, metre, lines, roads):
    """True when the two sides of the same road run left and right of this place: a lane for both directions in between."""
    lat, lon = road.place(metre)
    dx, dy = road.direction(metre)
    shrink = math.cos(math.radians(lat * 1e-5)) * M
    sides = set()
    for index, a, b in lines.around(lat, lon):
        other = roads[index]
        if not (road.key and road.key == other.key or road.refs & other.refs):
            continue
        ax, ay = (a[1] - lon) * shrink, (a[0] - lat) * M
        ex, ey = (b[1] - a[1]) * shrink, (b[0] - a[0]) * M
        along = ex * dx + ey * dy
        if abs(along) <= -PAIR_COS * math.hypot(ex, ey):
            continue
        share = -(ax * dx + ay * dy) / along
        if -0.02 <= share <= 1.02:
            left = -(ax + share * ex) * dy + (ay + share * ey) * dx
            if abs(left) <= MIDDLE_M:
                sides.add(left > 0)
    return len(sides) == 2


def is_outer(road, own, lines, roads):
    """True when another line of the same street runs the same way on the left hand of this one."""
    parts = base.stretches(road.length, OUTER_STEP_M)
    beside = 0
    for start, end in parts:
        metre = (start + end) / 2.0
        lat, lon = road.place(metre)
        dx, dy = road.direction(metre)
        shrink = math.cos(math.radians(lat * 1e-5)) * M
        for index, a, b in lines.around(lat, lon):
            other = roads[index]
            if index == own or other.cls in LINK_OF or not (road.key and road.key == other.key or road.refs & other.refs):
                continue
            ax, ay = (a[1] - lon) * shrink, (a[0] - lat) * M
            ex, ey = (b[1] - a[1]) * shrink, (b[0] - a[0]) * M
            along = ex * dx + ey * dy
            if along < 0.9 * math.hypot(ex, ey) or not along:
                continue
            share = -(ax * dx + ay * dy) / along
            if -0.02 <= share <= 1.02 and OUTER_MIN_M <= -(ax + share * ex) * dy + (ay + share * ey) * dx <= OUTER_MAX_M:
                beside += 1
                break
    return 2 * beside >= len(parts)


def slow_outer_lines(roads, lines):
    """The indexes of the outer carriageways whose signs give less than 60: those of the same street, or else those of the town.

    Where a street has two carriageways in one direction the outer one is for the motorbikes. In Ho Chi Minh City the sign says 50
    there on four kilometres in five, elsewhere it mostly says 60. So the signs of the surroundings decide about the others.
    """
    outer = [index for index, road in enumerate(roads)
             if road.oneway and road.lanes in (0, 2) and road.cls in (1, 2, 3, 4) and road.length
             and not road.flags & (base.F_ROUNDABOUT | base.F_EXPRESSWAY | base.F_NO_MOTORBIKES) and is_outer(road, index, lines, roads)]
    signs = {}                       # metres that say 50 or less, and metres that say more
    tile_of = {}
    for index in outer:
        road = roads[index]
        lat, lon = road.place(road.length / 2.0)
        tile_of[index] = row, column = int(lat) // OUTER_TILE, int(lon) // OUTER_TILE
        if road.speed:
            for r in (row - 1, row, row + 1):
                for c in (column - 1, column, column + 1):
                    for key in ((r, c, ""), (r, c, road.key)):
                        signs.setdefault(key, [0.0, 0.0])[0 if road.speed <= 50 else 1] += road.length
    slow = set()
    for index in outer:
        low, high = signs.get(tile_of[index] + (roads[index].key,), (0.0, 0.0)) if roads[index].key else (0.0, 0.0)
        least = OUTER_OWN_M
        if low + high < OUTER_OWN_M:
            low, high = signs.get(tile_of[index] + ("",), (0.0, 0.0))
            least = OUTER_SIGNS_M
        if low >= least and low >= 2.0 * high:
            slow.add(index)
    return slow


# --------------------------------------------------------------------------
# What others have written down about medians
# --------------------------------------------------------------------------

REPORTED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "medians", "vn_reported.tsv")
REPORTED_SLACK_M = 100.0         # the two ends are the middles of crossings
REPORTED_BEND = 0.35             # a road may swing out so far beside the straight line between its ends, by their distance


class Reported(object):
    """One line of vn_reported.tsv: a road has a median, or has none, from one place to another, or as a whole around a place."""

    def __init__(self, name, start, end, reach, median):
        self.key = name_key(name)
        self.refs = ref_keys("", name) or frozenset((plain(name).replace(" ", ""),))
        self.start = start       # (lat5, lon5)
        self.end = end           # the same, or None for the whole road
        self.reach = reach       # so many metres around start the whole road is meant
        self.median = median     # 1 or 0

    def is_about(self, road):
        # The number has to be that of the road itself: "Song hành Quốc lộ 20" only runs beside it.
        return bool(road.key and road.key == self.key or road.ref and ref_keys(road.ref, "") & self.refs)

    def covers(self, place):
        """True between the two ends and not far beside the line that joins them."""
        if self.end is None:
            return base.metres(self.start, place) <= self.reach
        shrink = math.cos(math.radians(self.start[0] * 1e-5)) * M
        x, y = (self.end[1] - self.start[1]) * shrink, (self.end[0] - self.start[0]) * M
        px, py = (place[1] - self.start[1]) * shrink, (place[0] - self.start[0]) * M
        whole = math.hypot(x, y) or 1.0
        along, beside = (px * x + py * y) / whole, abs(px * y - py * x) / whole
        return -REPORTED_SLACK_M <= along <= whole + REPORTED_SLACK_M and beside <= REPORTED_SLACK_M + REPORTED_BEND * whole


def read_reported(lines):
    """The lines of vn_reported.tsv. What cannot be understood stops the run: the table is written by hand."""
    found = []
    head = None
    for line in lines:
        fields = line.rstrip("\r\n").split("\t")
        if line.startswith("#") or not line.strip():
            continue
        if head is None:
            head = fields
            continue
        row = dict(zip(head, fields))
        if row["median"] not in ("yes", "no"):
            raise ValueError("neither yes nor no: " + line)
        ends = [(pack.e5(float(row[end + "_lat"])), pack.e5(float(row[end + "_lon"]))) if row[end + "_lat"] else None for end in ("from", "to")]
        found.append(Reported(row["road"], ends[0], ends[1], float(row["reach_m"]) if ends[1] is None else 0.0, 1 if row["median"] == "yes" else 0))
    return found


def reported_runs(road, reported):
    """Runs (from, to, 1 median, 0 none, None nothing reported) of a line for both directions, or None where nobody has reported anything."""
    about = [item for item in reported if item.is_about(road)]
    if not about:
        return None
    parts = base.stretches(road.length, PAIR_STEP_M)
    marks = []
    for start, end in parts:
        place = road.place((start + end) / 2.0)
        marks.append(next((item.median for item in about if item.covers(place)), None))
    return runs_of(marks, parts) if any(mark is not None for mark in marks) else None


def runs_of(marks, ends):
    """[(from, to, value)] of values that belong to neighbouring stretches."""
    runs = []
    for value, (start, end) in zip(marks, ends):
        if runs and runs[-1][2] == value:
            runs[-1] = (runs[-1][0], end, value)
        else:
            runs.append((start, end, value))
    return runs


def pair_runs(roads, lines):
    """{index of a one way road: runs (from, to, 1 where the other side of the road is there)}"""
    found = {}
    for index, road in enumerate(roads):
        if road.oneway and not road.flags & (base.F_ROUNDABOUT | base.F_EXPRESSWAY) and road.cls not in LINK_OF:
            parts = base.stretches(road.length, PAIR_STEP_M)
            marks = [1 if has_partner(road, index, (start + end) / 2.0, lines, roads) else 0 for start, end in parts]
            found[index] = runs_of(marks, parts)
    return found


def mark_medians(roads, reported=()):
    """Settle for every road where it has a median, or two lanes one way.

    A line whose other side runs on its left hand is a road with a median, however many lanes it has: the law asks for the
    median and not for the lanes. Not so the lane for motorbikes beside the big lanes of a road, which is posted 50 twice as
    often as 60, and the road for the people beside an expressway.

    A one way road without another side whose lanes nobody has written down counts as one lane. Of the roads with written
    lanes 95 percent have two or more, but they do not speak for the others: lanes are written down on wide roads. Of the
    others with a posted number hardly one in ten kilometres says 60.

    A small street needs three lanes for the 60. Two lines side by side are often the two banks of a canal there, or a strip of
    green in a housing estate, and where such a street has a sign it says 50 or less on three kilometres in four.
    """
    lines = Lines(roads)
    pairs = pair_runs(roads, lines)
    slow = slow_outer_lines(roads, lines)
    for index, road in enumerate(roads):
        whole = road.length
        if road.flags & base.F_ROUNDABOUT or road.cls in LINK_OF:
            road.takes_over = True
        if road.oneway and road.flags & base.F_MEDIAN:
            road.median = [(0.0, whole, 1, 1)]
        elif not road.oneway:
            parts = base.stretches(whole, PAIR_STEP_M) if road.cls in BIG and not road.flags & base.F_MEDIAN else []
            inside = sum(lies_between(road, (start + end) / 2.0, lines, roads) for start, end in parts)
            drawn = 1 if road.flags & base.F_MEDIAN or parts and inside >= 0.6 * len(parts) else 0
            road.median = [(start, end, drawn if mark is None else mark, 1)
                           for start, end, mark in reported_runs(road, reported) or [(0.0, whole, None)]]
        elif road.cls in SMALL:
            road.median = [(0.0, whole, 1 if road.lanes >= 3 else 0, 1)]
        elif index in slow:
            road.median = [(0.0, whole, 0, 1)]
        elif road.lanes >= 2:
            road.median = [(0.0, whole, 1, 1)]
        elif _FRONTAGE.search(road.key) or road.lanes and is_outer(road, index, lines, roads):
            road.median = [(0.0, whole, 0, 1 if road.lanes else 0)]
        else:
            road.median = [(start, end, mark, 1 if mark or road.lanes else 0) for start, end, mark in pairs.get(index) or [(0.0, whole, 0)]]


# --------------------------------------------------------------------------
# Built up or not
# --------------------------------------------------------------------------

KINDS_AROUND = len(base.SURROUNDINGS)
LANES_WIDE = base.SURROUNDINGS.index("lanes wide")
SHOPS_WIDE = base.SURROUNDINGS.index("shops wide")
BUILT_UP_LAND = base.SURROUNDINGS.index("built up land near")
GREEN_LAND = base.SURROUNDINGS.index("green land near")
COMMUNE = base.SURROUNDINGS.index("commune")
ROOFS_WIDE = base.ROOFS.index("roofs wide")
WARD = "@"                       # the letter of a ward there

# What speaks for "built up", in the scale of a logarithm of the odds, for every 100 m. Fitted on the roads with a posted number, by a
# motorbike's: on two way roads 50 or less against 60 and more, on roads with a median 60 against 70. See SCORE_REACH.
SCORE_BASE = -0.6917
SCORE_ROOFS_NEAR = 0.0090        # per step of the letter
SCORE_ROOFS_BESIDE = 0.9838      # with a house right beside the road all along, on its fuller side
SCORE_NO_ROOFS = 0.68            # what the two come to on the mean road, for a base without them
SCORE_LANES_WIDE = 0.0106        # per step of the letter
SCORE_SHOPS_WIDE = 0.0646        # per step of the letter
SCORE_BUILT_UP_LAND = 0.8576     # where all the land around is built up
SCORE_WARD = 0.4053
SCORE_LIT = 0.5288
SCORE_STREET = 0.5737            # the name of the road is that of a street
SCORE_CLASS = {1: -3.1072, 2: -1.9629, 3: -1.2897, 4: -0.7879}   # a national road runs through houses at 80 far more often than a street
SCORE_BENDS = 2.4990             # on smaller roads with a bend of 90 degrees and more on every 100 m: the signs in the mountains say 50
SCORE_BENDS_MOST = 0.5           # more than that they do not say for a town that is certain: a pass between woods is none
SCORE_CITY = 1.0422              # around the two big cities the same kind of road has the number of a town more often than elsewhere
CITY = (1020000, 10620000, 1135000, 10735000)       # Hồ Chí Minh City: south, west, north, east
HANOI = (2060000, 10530000, 2140000, 10630000)
SCORE_RURAL = -3.0               # the tags say outside: believed, but not in the middle of a town
SCORE_REACH = 7                  # the score of a place is the mean of so many stretches before and behind it: 1.5 km in all

# Borders of the score. Of the posted kilometres between fields and houses that lie just beyond them two in three have the number of outside.
OUTSIDE_FROM = -0.5              # below that a two way road is more likely outside
OUTSIDE_MEDIAN = -0.5            # so much lower the border is where a median divides the road
OUTSIDE_WARD = -0.5              # and so much in a ward: the law counts the inner part of a town as built up
OUTSIDE_SURE = -1.0              # and so much lower it has to be for certain
SURE = 1.0                       # "built up" for certain from that on, in between it is only likelier or the lower number
TOWN_M = 1200.0                  # that close to the node of a town no road is outside: a road that is faster there has a sign
QUARTER_M = 600.0                # the same for a numbered quarter, which only towns have
BRIDGE_M = 400.0                 # nobody lives on a bridge that long, so the houses do not tell what it belongs to


_QUARTER = re.compile(r"^(to dan pho|tdp|khu pho|kp|khoi|khom)\b")


class Centres(object):
    """The middles of the towns and of their quarters. The map knows few houses in small towns, but it knows the town."""

    CELL = 1500                  # about 1.6 km, more than TOWN_M

    def __init__(self, places):
        self.cells = {}
        for lat, lon, kind, name in places:
            reach = (TOWN_M if kind in (base.PLACES["city"], base.PLACES["town"])
                     else QUARTER_M if _QUARTER.search(plain(name)) else 0.0)
            if reach:
                self.cells.setdefault((lat // self.CELL, lon // self.CELL), []).append(((lat, lon), reach))

    def near(self, point):
        row, column = int(point[0]) // self.CELL, int(point[1]) // self.CELL
        return any(base.metres(point, centre) <= reach
                   for r in (row - 1, row, row + 1) for c in (column - 1, column, column + 1)
                   for centre, reach in self.cells.get((r, c), ()))


def turns(road):
    """[(metre, degrees)] of the corners of the line."""
    found = []
    before = None
    for metre, a, b in zip(road.at, road.points, road.points[1:]):
        x, y = (b[1] - a[1]) * math.cos(math.radians(a[0] * 1e-5)), b[0] - a[0]
        if before:
            found.append((metre, abs(math.degrees(math.atan2(before[0] * y - before[1] * x, before[0] * x + before[1] * y)))))
        before = x, y
    return found


def road_score(road):
    """What speaks for "built up" on the whole road, in the scale of a logarithm of the odds."""
    return (SCORE_BASE + SCORE_CLASS.get(road.base_class, 0.0) + (SCORE_LIT if road.flags & base.F_LIT else 0.0)
            + (SCORE_STREET if is_street_name(road.name) else 0.0))


def place_score(letters, roofs, place):
    """What speaks for it on these 100 m, on top of road_score."""
    score = SCORE_LANES_WIDE * (ord(letters[LANES_WIDE]) - 63) + SCORE_SHOPS_WIDE * (ord(letters[SHOPS_WIDE]) - 63)
    score += SCORE_BUILT_UP_LAND * share_of(letters[BUILT_UP_LAND])
    if roofs:
        score += SCORE_ROOFS_NEAR * (ord(roofs[0]) - 63) + SCORE_ROOFS_BESIDE * share_of(roofs[2])
    else:
        score += SCORE_NO_ROOFS
    if letters[COMMUNE] == WARD:
        score += SCORE_WARD
    if inside(place, CITY) or inside(place, HANOI):
        score += SCORE_CITY
    return score


def inside(place, box):
    south, west, north, east = box
    return south <= place[0] <= north and west <= place[1] <= east


def has_lanes_with_signs(place, divided):
    """True for a road with a median around Ho Chi Minh City: there the motorbikes have signs of their own.

    Of ten such roads the numbers for the lane of the motorbikes have been published (QL.1, QL.13, QL.22, Rừng Sác, Nguyễn Văn Linh, Võ Văn
    Kiệt ...): 50 or 60 on each of them, also far from any house and where the cars have 80. The map mostly knows the number of the cars.
    """
    return bool(divided) and inside(place, CITY)


def share_of(letter):
    """The share behind a letter that counts percent."""
    return min(100.0, base.amount(letter)) / 100.0


class Stretch(object):
    """100 m of a road on the way to its zone."""

    __slots__ = ("size", "score", "bends", "border", "never", "surely", "said")

    def __init__(self, size, score, bends, border, never, surely, said):
        self.size = size
        self.score = score       # above 0 for built up
        self.bends = bends       # what the bends add to it
        self.border = border     # below that score it is outside
        self.never = never       # not outside, whatever the score
        self.surely = surely     # it may be outside for certain
        self.said = said         # what the tags say themselves: SAID, SCORE_RURAL or nothing


def scores_along(road, centres):
    """A Stretch for every 100 m of the road."""
    parts = base.stretches(road.length, base.SAMPLE_M)
    street = is_street_name(road.name)
    bridge = bool(road.flags & base.F_BRIDGE and road.length >= BRIDGE_M)
    whole = road_score(road)
    bends = [0.0] * len(parts)
    if road.base_class not in (1, 2):
        for metre, degrees in turns(road):
            bends[min(len(parts) - 1, int(metre / road.length * len(parts)))] += degrees       # that the road turns there
    found = []
    for index, (start, end) in enumerate(parts):
        letters = road.around[index * KINDS_AROUND:(index + 1) * KINDS_AROUND]
        known = len(letters) == KINDS_AROUND
        roofs = road.roofs[index * len(base.ROOFS):(index + 1) * len(base.ROOFS)]
        middle = (start + end) / 2.0
        place = road.place(middle)
        ward = known and letters[COMMUNE] == WARD
        divided = value_at(road.median, middle)
        found.append(Stretch(
            end - start, whole + place_score(letters, roofs if len(roofs) == len(base.ROOFS) else "", place) if known else 0.0,
            SCORE_BENDS * min(1.0, bends[index] / 90.0),
            OUTSIDE_FROM + (OUTSIDE_MEDIAN if divided else 0.0) + (OUTSIDE_WARD if ward else 0.0),
            bridge and bool(divided) or has_lanes_with_signs(place, divided) or centres.near(place),
            # On two way roads only the national ones: on the others the sign says 60 or 50 to a car as often as 80.
            road.base_class in ((1, 2) if divided else (1,)) and not (ward or street or bridge),
            SAID if road.flags & base.F_URBAN else SCORE_RURAL if road.flags & base.F_RURAL else 0.0))
    return found


# --------------------------------------------------------------------------
# Strokes: the pieces of one road in a row
# --------------------------------------------------------------------------

def heading_at_end(road, end):
    """Direction (east, north) in which one leaves the road over that end."""
    if end:
        return road.direction(road.length)
    x, y = road.direction(0.0)
    return -x, -y


def bond(a, b):
    """How sure two ends that meet belong to one road. 0 when they do not."""
    if a.key and b.key and a.key == b.key:
        return 3
    if a.refs & b.refs:
        return 2
    if a.key and b.key:
        return 0
    return 1 if a.base_class == b.base_class else 0


def find_strokes(roads, wanted):
    """Lists of (index, turned round). Every wanted road is in exactly one stroke."""
    ends = {}
    for index, road in enumerate(roads):
        if wanted(road):
            ends.setdefault(road.points[0], []).append((index, 0))
            ends.setdefault(road.points[-1], []).append((index, 1))
    next_of = {}
    for node in sorted(ends):
        meeting = ends[node]
        if len(meeting) < 2:
            continue
        pairs = []
        for i, (first, first_end) in enumerate(meeting):
            for second, second_end in meeting[i + 1:]:
                a, b = roads[first], roads[second]
                if first == second or (a.oneway and b.oneway and first_end == second_end):
                    continue
                strength = bond(a, b)
                if not strength:
                    continue
                ax, ay = heading_at_end(a, first_end)
                bx, by = heading_at_end(b, second_end)
                straight = -(ax * bx + ay * by)
                if straight < (0.2 if strength > 1 else 0.6):
                    continue
                pairs.append((-(strength + straight), first, first_end, second, second_end))
        for _, first, first_end, second, second_end in sorted(pairs):
            if (first, first_end) in next_of or (second, second_end) in next_of:
                continue
            next_of[(first, first_end)] = (second, second_end)
            next_of[(second, second_end)] = (first, first_end)
    strokes = []
    used = set()
    for index, road in enumerate(roads):
        if index in used or not wanted(road):
            continue
        # Go back to the beginning of the stroke first, so that it comes out in one piece.
        start, end = index, 0
        while True:
            before = next_of.get((start, end))
            if before is None or before[0] == index:
                break
            start, end = before[0], 1 - before[1]
        stroke = []
        here, into = start, end
        while here not in used:
            used.add(here)
            stroke.append((here, into == 1))
            after = next_of.get((here, 1 - into))
            if after is None:
                break
            here, into = after
        strokes.append(stroke)
    return strokes


def merge_runs(runs):
    merged = []
    for size, value, sure in runs:
        if merged and merged[-1][1] == value:
            merged[-1] = [merged[-1][0] + size, value, max(merged[-1][2], sure)]
        else:
            merged.append([size, value, sure])
    return merged


def smooth(runs, limit_of):
    """Give short runs between two equal ones their value, the shortest first. runs: [size, value, sure].

    limit_of(value, sure) says how short. A run for the higher number is no surer than the two around it: the other side of a street
    that shows up for a moment proves nothing.
    """
    runs = merge_runs(runs)
    while len(runs) > 2:
        best = None
        for index in range(1, len(runs) - 1):
            size, value, sure = runs[index]
            around = runs[index - 1][2] or runs[index + 1][2]
            if runs[index - 1][1] == runs[index + 1][1] and size < limit_of(value, sure and (around or not value)):
                if best is None or size < runs[best][0]:
                    best = index
        if best is None:
            break
        left, middle, right = runs[best - 1:best + 2]
        runs[best - 1:best + 2] = [[left[0] + middle[0] + right[0], left[1], max(left[2], right[2])]]
    return runs


def lay_on(stroke, roads, runs):
    """Cut the runs of a whole stroke into runs of its roads, in the direction of their own points."""
    result = {}
    borders = []
    metre = 0.0
    for size, value, _ in runs:
        borders.append((metre, metre + size, value))
        metre += size
    offset = 0.0
    first = 0
    for index, turned in stroke:
        size = roads[index].length
        own = []
        while first < len(borders) and borders[first][1] <= offset + 1e-6:
            first += 1
        k = first
        while k < len(borders) and borders[k][0] < offset + size - 1e-6:
            start = max(0.0, borders[k][0] - offset)
            end = min(size, borders[k][1] - offset)
            if end - start > 1e-6:
                own.append((start, end, borders[k][2]))
            k += 1
        if not own:
            own = [(0.0, size, borders[min(first, len(borders) - 1)][2])]
        if turned:
            own = [(size - end, size - start, value) for start, end, value in reversed(own)]
        own[0] = (0.0, own[0][1], own[0][2])
        own[-1] = (own[-1][0], size, own[-1][2])
        result[index] = own
        offset += size
    return result


def median_limit(value, sure):
    """How short a stretch with a median (1) or without one (0) may be to go under between two others.

    A stretch without one stays when the map says so with a line for both directions, or with one lane: the signs on such short
    stretches say 50 or less on two metres in three. Only a crossing where the two lines meet for a moment does not count.
    """
    if value:
        return SHORT_M if sure else SHORT_WEAK_M
    return SHORT_SURE_M if sure else SHORT_M


def smooth_medians(strokes, roads):
    for stroke in strokes:
        runs = []
        for index, turned in stroke:
            own = roads[index].median
            for start, end, value, sure in (reversed(own) if turned else own):
                runs.append([end - start, value, sure])
        runs = smooth(runs, median_limit)
        for index, own in lay_on(stroke, roads, runs).items():
            roads[index].median = own


def two_states(scores, switch):
    """The likeliest row of 1 (built up) and 2 (outside) when every change costs something."""
    if not scores:
        return []
    back = []
    town, land = scores[0], -scores[0]
    for score in scores[1:]:
        from_town = town >= land - switch
        from_land = land >= town - switch
        back.append((from_town, from_land))
        town, land = (town if from_town else land - switch) + score, (land if from_land else town - switch) - score
    state = 1 if town >= land else 2
    states = [state]
    for from_town, from_land in reversed(back):
        if state == 1:
            state = 1 if from_town else 2
        else:
            state = 2 if from_land else 1
        states.append(state)
    states.reverse()
    return states


def lasting(runs, least):
    """No stretch of a zone shorter than least metres: the shortest one takes the other zone first."""
    runs = merge_runs(runs)
    while len(runs) > 1:
        best = min(range(len(runs)), key=lambda i: (runs[i][0], i))
        if runs[best][0] >= least:
            break
        runs[best][1] = 3 - runs[best][1]
        runs = merge_runs(runs)
    return runs


ZONE_SWITCH = 12.0               # what a change of the zone costs, in scores
SCORE_MOST = 2.0                 # a stretch of 100 m cannot say more than that
SAID = 9.0                       # the score of a stretch whose tags say that it is built up


def segments(sizes, scores):
    """[[size, 1 where the score is above 0 for good, else 2, 1]] along a stroke."""
    # The last digits of a sum differ from one kind of computer to the other. They must not decide.
    states = two_states([round(max(-SCORE_MOST, min(SCORE_MOST, score)) * min(1.0, size / base.SAMPLE_M), 4) if score < SAID - SCORE_MOST else score
                         for size, score in zip(sizes, scores)], ZONE_SWITCH)
    return lasting([[size, state, 1] for size, state in zip(sizes, states)], ZONE_MIN_M)


def means_around(sizes, scores, reach):
    """The mean of the scores from reach stretches before to reach stretches behind each, by their lengths."""
    weights, sums = [0.0], [0.0]
    for size, score in zip(sizes, scores):
        weights.append(weights[-1] + size)
        sums.append(sums[-1] + size * score)
    count = len(sizes)
    found = []
    for index in range(count):
        low, high = max(0, index - reach), min(count, index + reach + 1)
        found.append((sums[high] - sums[low]) / max(weights[high] - weights[low], 1e-9))
    return found


def zones_along(parts):
    """Runs of the four zones along a stroke of stretches."""
    sizes = [part.size for part in parts]
    bends = means_around(sizes, [part.bends for part in parts], SCORE_REACH)
    scores = [SAID if part.said == SAID else mean + part.said
              for part, mean in zip(parts, means_around(sizes, [part.score for part in parts], SCORE_REACH))]
    runs = []
    first = 0
    for size, state, _ in segments(sizes, [max(SCORE_MOST, score) if part.never else score + bend - part.border
                                           for part, score, bend in zip(parts, scores, bends)]):
        last, reached = first, 0.0
        while last < len(sizes) and reached < size - 1e-6:
            reached += sizes[last]
            last += 1
        if state == 1:
            above, below = BUILT_UP, LIKELY_BUILT_UP
            inner = [score + min(SCORE_BENDS_MOST, bend) - SURE for score, bend in zip(scores[first:last], bends[first:last])]
        else:
            above, below = LIKELY_OUTSIDE, OUTSIDE
            inner = [score + bend - part.border - OUTSIDE_SURE if part.surely else SCORE_MOST
                     for part, score, bend in zip(parts[first:last], scores[first:last], bends[first:last])]
        runs.extend([part, above if side == 1 else below, 1] for part, side, _ in segments(sizes[first:last], inner))
        first = last
    return runs


def mark_zones(strokes, roads, centres):
    for stroke in strokes:
        # A residential street is lined with houses, that is what the word says. But it says so of that piece and not of the whole road:
        # Quốc lộ 18 begins with such a piece, and 44 kilometres between fields were a town for certain.
        quiet = [index for index, _ in stroke if roads[index].cls in (6, 12)]
        if len(quiet) == len(stroke):
            for index in quiet:
                roads[index].zones = [(0.0, roads[index].length, 1)]
            continue
        parts = []
        for index, turned in stroke:
            own = scores_along(roads[index], centres)
            parts.extend(reversed(own) if turned else own)
        for index, own in lay_on(stroke, roads, zones_along(parts)).items():
            roads[index].zones = own
        for index in quiet:
            roads[index].zones = [(0.0, roads[index].length, 1)]


def agree_with_the_other_side(strokes, roads):
    """The two sides of a road lie in one place: where one of them is not outside the other one is not either.

    Each side has surroundings and a row of zones of its own, and near the border the two came to different ends on 180 kilometres. Of
    such places with a sign hardly three kilometres in five have the number of outside, too few for a guess. What is left of a stretch
    outside has to last as long as any other zone.
    """
    lines = Lines(roads)
    found = {}
    for stroke in strokes:
        if not any(roads[index].oneway and roads[index].cls in (1, 2, 3, 4) and any(run[2] >= OUTSIDE for run in roads[index].zones)
                   for index, _ in stroke):
            continue
        parts = []                       # [size, zone, 1 where the other side has just lowered it]
        for index, turned in stroke:
            road = roads[index]
            own = []
            for start, end in base.stretches(road.length, base.SAMPLE_M):
                metre = (start + end) / 2.0
                zone, lowered = value_at(road.zones, metre), 0
                if zone >= OUTSIDE and road.oneway and value_at(road.median, metre):
                    other = other_side(road, index, metre, lines, roads)
                    # An expressway or a ramp has no zone here.
                    if other and roads[other[0]].zones and value_at(roads[other[0]].zones, other[1]) < OUTSIDE:
                        zone, lowered = LIKELY_BUILT_UP, 1
                own.append([end - start, zone, lowered])
            parts.extend(reversed(own) if turned else own)
        if not any(part[2] for part in parts):
            continue
        first = 0
        while first < len(parts):
            last = first
            while last < len(parts) and (parts[last][1] >= OUTSIDE) == (parts[first][1] >= OUTSIDE):
                last += 1
            if (parts[first][1] >= OUTSIDE and sum(part[0] for part in parts[first:last]) < ZONE_MIN_M
                    and (first and parts[first - 1][2] or last < len(parts) and parts[last][2])):
                for part in parts[first:last]:
                    part[1] = LIKELY_BUILT_UP
            first = last
        found.update(lay_on(stroke, roads, merge_runs([[size, zone, 1] for size, zone, _ in parts])))
    for index, own in found.items():
        roads[index].zones = own


# --------------------------------------------------------------------------
# The signs on other pieces of the same road
# --------------------------------------------------------------------------

OWN_REACH_M = 3000.0             # so near they stand
OWN_SIGNS_M = 1000               # so many metres have to have one
OWN_SHARE = 0.8                  # and so many of these metres have to say the same


def follow_own_signs(roads, reported=()):
    """A piece without a sign takes the number that the signs say on the rest of the road close by, as the better guess.

    On roads with a median they are right on nine kilometres in ten where the law would have said another number (each posted way
    judged by the others of its name). A number above the one of the law is not taken over on two way roads: around Ho Chi Minh City
    it is right on two in three, and for a car it is mostly 60, which the law does not know there. Nor is it on the roads with signs
    for each lane, see has_lanes_with_signs. Posted roads keep what the law says of them, so that they still show how good it is.
    """
    named = {}
    for index, road in enumerate(roads):
        if (road.key and road.cls in (1, 2, 3, 4) and road.length and not road.takes_over
                and not road.flags & (base.F_EXPRESSWAY | base.F_NO_MOTORBIKES)):
            named.setdefault(road.key, []).append(index)
    found = []
    for indexes in named.values():
        if not any(roads[index].speed for index in indexes):
            continue
        middles = dict((index, roads[index].place(roads[index].length / 2.0)) for index in indexes)
        medians = dict((index, value_at(roads[index].median, roads[index].length / 2.0)) for index in indexes)
        for index in indexes:
            if roads[index].speed:
                continue
            signs = {}
            for other in indexes:
                if (roads[other].speed and medians[other] == medians[index] and base.metres(middles[index], middles[other]) <= OWN_REACH_M):
                    number = max(50, road_measure.posted_for("motorbike", roads[other]))
                    signs[number] = signs.get(number, 0) + int(round(roads[other].length))
            total = sum(signs.values())
            if total >= OWN_SIGNS_M:
                number = max(sorted(signs), key=signs.get)
                # Where somebody reports a median the road has been widened, and the signs in the map may be those of the old one.
                widened = number <= 50 and any(item.median and item.is_about(roads[index]) and item.covers(middles[index]) for item in reported)
                if signs[number] >= OWN_SHARE * total and not widened:
                    found.append((roads[index], medians[index], number))
    for road, median, number in found:
        if median and number <= 50:
            # The file knows no 50 for a road with a median, but it knows it for one lane.
            road.median = [(0.0, road.length, 0)]
            road.zones = [(0.0, road.length, LIKELY_BUILT_UP)]
        elif number <= (60 if median else 50):
            road.zones = [(start, end, LIKELY_BUILT_UP if zone >= OUTSIDE else zone) for start, end, zone in road.zones]
        elif median and not has_lanes_with_signs(road.place(road.length / 2.0), median):
            road.zones = [(start, end, zone if zone == OUTSIDE else LIKELY_OUTSIDE) for start, end, zone in road.zones]


# --------------------------------------------------------------------------
# Links and roundabouts
# --------------------------------------------------------------------------

def value_at(runs, metre):
    for start, end, value in runs:
        if start - 1e-6 <= metre <= end + 1e-6:
            return value
    return runs[-1][2]


def follow_the_road(roads):
    """Links and roundabouts keep the number of the road they belong to.

    Only never that of a road out of town: a ramp beside a road for 90 is posted 40, 50 or 60, never more.
    """
    waiting = [i for i, road in enumerate(roads) if road.takes_over]
    if not waiting:
        return
    touch = {}
    for index, road in enumerate(roads):
        if road.cls in BIG or road.cls in SMALL:
            for place, point in enumerate(road.points):
                touch.setdefault(point, []).append((index, place))
    settled = set(i for i, road in enumerate(roads) if not road.takes_over)
    for _ in range(4):
        found = []
        for index in waiting:
            if index in settled:
                continue
            road = roads[index]
            is_ring = bool(road.flags & base.F_ROUNDABOUT)
            votes = {}
            for point in (road.points if is_ring else (road.points[0], road.points[-1])):
                for other, place in touch.get(point, ()):
                    if other == index or other not in settled:
                        continue
                    neighbour = roads[other]
                    if neighbour.flags & base.F_EXPRESSWAY:
                        continue
                    metre = neighbour.at[place]
                    kind = (value_at(neighbour.median, metre) if neighbour.median else 0,
                            value_at(neighbour.zones, metre) if neighbour.zones else 1)
                    fits = neighbour.base_class == road.base_class
                    votes[kind] = votes.get(kind, 0) + (100 if fits else 10 if neighbour.base_class < 5 else 1)
            if votes:
                # The lower number wins a draw: nobody is fined for it.
                best = max(sorted(votes), key=lambda kind: (votes[kind], -law_kmh("car", 2 * kind[0], kind[1])))
                found.append((index, best))
        if not found:
            break
        for index, (median, zone) in found:
            road = roads[index]
            road.median = [(0.0, road.length, median)]
            road.zones = [(0.0, road.length, LIKELY_BUILT_UP if zone >= OUTSIDE and road.cls in LINK_OF else zone)]
            settled.add(index)
    for index in waiting:
        road = roads[index]
        if index not in settled:
            road.median = [(start, end, value) for start, end, value in [run[:3] for run in road.median]]
            road.zones = road.zones or [(0.0, road.length, 1)]


# --------------------------------------------------------------------------
# The built up land
# --------------------------------------------------------------------------

TOWN_CELL = 200                  # 0.002 degrees, about 220 m
# Metres of small streets on the square kilometre around. Of the small streets with a sign that lie in the cells below, one
# kilometre in a hundred says more than 50, and every third one less: those numbers only a sign can know.
TOWN_WARD_M = 6000               # in a ward, which the law counts as the inner part of a town
TOWN_CENTRE_M = 8000             # near the middle of a town that is no ward
TOWN_GROWN_M = 12000             # where the streets of a town run on into the next commune
TOWN_ROOFS = 1000                # or so many roofs on the square kilometre in a ward, however few of its streets the map knows
TOWN_FIELDS = 60                 # percent of fields, forest and water beside the roads there, with
TOWN_HOUSES = 10                 # less than so many percent of built up land: the lanes of a village in what is a ward on paper
TOWN_STEP_M = 50.0
TOWN_BESIDE_M = 30.0             # a position, or the line of a route, may lie that far beside its road

AMOUNTS = tuple(int(round(base.amount(chr(63 + number)))) for number in range(64))


def town_cell(point):
    return int(point[0]) // TOWN_CELL, int(point[1]) // TOWN_CELL


def cells_around(cell):
    row, column = cell
    return [(r, c) for r in (row - 1, row, row + 1) for c in (column - 1, column, column + 1) if (r, c) != cell]


def built_up_cells(roads, centres):
    """The cells where the law leaves no doubt: a street without a line in the file has the 50 of a built up area there.

    The small streets are far too many for the file, but the surroundings of the larger roads say how many of them there are.
    Villages are left out, however dense: whether the law counts one as built up is said by the signs at its ends alone. So are
    wards that are fields and water still. The roofs count as the streets do: the map knows more of them.
    """
    seen = {}
    for road in roads:
        for index, (start, end) in enumerate(base.stretches(road.length, base.SAMPLE_M)):
            letters = road.around[index * KINDS_AROUND:(index + 1) * KINDS_AROUND]
            if len(letters) == KINDS_AROUND:
                entry = seen.setdefault(town_cell(road.place((start + end) / 2.0)), [0, 0, 0, 0, 0, 0])
                entry[0] += 1
                for place, kind in enumerate((LANES_WIDE, BUILT_UP_LAND, GREEN_LAND), 2):
                    entry[place] += AMOUNTS[min(63, ord(letters[kind]) - 63)]
                entry[1] += letters[COMMUNE] == WARD
                roofs = road.roofs[index * len(base.ROOFS):(index + 1) * len(base.ROOFS)]
                entry[5] += AMOUNTS[min(63, ord(roofs[ROOFS_WIDE]) - 63)] if len(roofs) == len(base.ROOFS) else 0
    near = {}
    for cell, numbers in seen.items():
        for other in cells_around(cell) + [cell]:
            entry = near.setdefault(other, [0, 0, 0, 0, 0, 0])
            for place, number in enumerate(numbers):
                entry[place] += number
    cells, dense = set(), set()
    for cell, (count, wards, lanes, houses, fields, roofs) in near.items():
        full = roofs >= TOWN_ROOFS * count
        if fields >= TOWN_FIELDS * count and houses < TOWN_HOUSES * count and not full:
            continue
        if lanes >= TOWN_GROWN_M * count:
            dense.add(cell)
        middle = ((cell[0] + 0.5) * TOWN_CELL, (cell[1] + 0.5) * TOWN_CELL)
        if wards == count and (full or lanes >= TOWN_WARD_M * count) or lanes >= TOWN_CENTRE_M * count and centres.near(middle):
            cells.add(cell)
    waiting = list(cells)
    while waiting:
        for other in cells_around(waiting.pop()):
            if other in dense and other not in cells:
                cells.add(other)
                waiting.append(other)
    # The middle of a block has no larger road near it that could tell. What the town surrounds belongs to it.
    for _ in range(2):
        holes = {}
        for cell in cells:
            for other in cells_around(cell):
                if other not in cells and other not in near:
                    holes[other] = holes.get(other, 0) + 1
        cells.update(cell for cell, count in holes.items() if count >= 6)
    cells = set(cell for cell in cells if sum(other in cells for other in cells_around(cell)) >= 3)
    # On an expressway the number is always posted. Where the map has none, nobody may take it for a street.
    for road in roads:
        if (road.flags & base.F_EXPRESSWAY or road.cls in (0, 7)) and not road.speed:
            cells.difference_update(cells_along(road))
    return cells


def cells_along(road):
    """The cells of a road, and those it passes so closely that somebody on it may seem to be in them."""
    found = set()
    for start, end in base.stretches(road.length, TOWN_STEP_M):
        lat, lon = road.place((start + end) / 2.0)
        high = TOWN_BESIDE_M / M
        wide = high / math.cos(math.radians(lat * 1e-5))
        found.update(town_cell((lat + north, lon + east)) for north in (-high, high) for east in (-wide, wide))
    return found


def town_lines(cells):
    """One line for every row of cells, see file_text."""
    rows = {}
    for row, column in cells:
        rows.setdefault(row, []).append(column)
    lines = []
    for row in sorted(rows):
        columns = sorted(rows[row])
        lengths = [1]
        for before, column in zip(columns, columns[1:]):
            if column == before + 1:
                lengths[-1] += 1
            else:
                lengths += [column - before - 1, 1]
        lines.append("T %d %d %d %s\n" % (TOWN_CELL, row, columns[0], " ".join(map(str, lengths))))
    return lines


# --------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------

def simplify(points, tolerance_m):
    """Douglas-Peucker without recursion. Keeps the ends.

    The distances count in whole millimetres: in a symmetrical bend two points are equally far off, and the last digit,
    which differs from one kind of computer to the other, would choose between them.
    """
    if len(points) < 3:
        return list(points)
    shrink = math.cos(math.radians(points[0][0] * 1e-5)) * M
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    waiting = [(0, len(points) - 1)]
    while waiting:
        first, last = waiting.pop()
        ax, ay = points[first][1] * shrink, points[first][0] * M
        bx, by = points[last][1] * shrink, points[last][0] * M
        dx, dy = bx - ax, by - ay
        size = dx * dx + dy * dy
        worst, where = tolerance_m, None
        for i in range(first + 1, last):
            px, py = points[i][1] * shrink - ax, points[i][0] * M - ay
            share = min(1.0, max(0.0, (px * dx + py * dy) / size)) if size else 0.0
            away = round(math.hypot(px - share * dx, py - share * dy), 3)
            if away > worst:
                worst, where = away, i
        if where is not None:
            keep[where] = True
            waiting.append((first, where))
            waiting.append((where, last))
    return [point for point, kept in zip(points, keep) if kept]


def cut(road, start, end):
    """The points of the road between two places."""
    points = []
    if start <= 1e-6:
        points.append(road.points[0])
    else:
        lat, lon = road.place(start)
        points.append((int(math.floor(lat + 0.5)), int(math.floor(lon + 0.5))))
    for metre, point in zip(road.at, road.points):
        if start + 0.5 < metre < end - 0.5:
            points.append(point)
    if end >= road.length - 1e-6:
        points.append(road.points[-1])
    else:
        lat, lon = road.place(end)
        points.append((int(math.floor(lat + 0.5)), int(math.floor(lon + 0.5))))
    return points


def pieces_of(road):
    """[(from, to, way, zone)] of a road whose median and zone are settled."""
    marks = sorted(set([run[0] for run in road.median] + [run[1] for run in road.median]
                       + [run[0] for run in road.zones] + [run[1] for run in road.zones]))
    pieces = []
    for start, end in zip(marks, marks[1:]):
        if end - start < 1e-6:
            continue
        middle = (start + end) / 2.0
        median, zone = value_at(road.median, middle), value_at(road.zones, middle)
        way = (2 if median else 1) if road.oneway else (3 if median else 0)
        if road.flags & base.F_NO_MOTORBIKES:
            way += 10
        if pieces and pieces[-1][2:] == (way, zone):
            pieces[-1] = (pieces[-1][0], end, way, zone)
        else:
            pieces.append((start, end, way, zone))
    return pieces


def needs_the_law(road):
    """No posted limit, no expressway."""
    return not (road.speed or road.flags & base.F_EXPRESSWAY or road.cls in (0, 7, 13))


def number_differs(road):
    """True when the road has another number than the 50 that the app shows where it knows nothing."""
    if road.speed:
        return road.speed != 50
    return any(run[2] for run in road.median) or any(run[2] >= OUTSIDE for run in road.zones)


def between_signs(strokes, roads):
    """The indexes of roads that fill a short gap between two stretches of the same road with one posted number.

    There the sign goes on: nobody has written it down for a bridge or a crossing. The app closes such a gap by itself,
    and another number by the law would only make it jump from 60 to 50 and back.
    """
    found = set()
    for stroke in strokes:
        gap, size, before = [], 0.0, 0
        for index, _ in stroke:
            road = roads[index]
            if road.speed:
                if gap and road.speed == before and size < SIGN_GAP_M:
                    found.update(i for i in gap if any(law_kmh("car", way, zone) != before for _, _, way, zone in pieces_of(roads[i])))
                gap, size, before = [], 0.0, road.speed
            else:
                gap.append(index)
                size += road.length
    return found


def choose_roads(roads, strokes, cells=frozenset()):
    """The indexes of the roads that get a line in the file.

    All big ones without a posted limit about which something is known. Of a two way road without a median nobody knows
    more than the app itself where the zone is open, and a small street has the 50 that the app shows anyway. They need a
    line only when a road with another number runs close beside them, whose number they would get. And a big one needs it in
    the cells that are built up: there the app takes 50 for certain where it finds no road.
    """
    chosen = set()
    signs = between_signs(strokes, roads)
    others = base.BesideIndex()
    for index, road in enumerate(roads):
        if number_differs(road) and not road.flags & base.F_EXPRESSWAY or road.cls in (0, 7):
            others.add(road.points)
        if needs_the_law(road) and (any(run[2] for run in road.median) or road.cls in BIG and any(run[2] for run in road.zones)):
            chosen.add(index)
    for index, road in enumerate(roads):
        if (index not in chosen and needs_the_law(road) and (road.cls in BIG or road.flags & base.F_BESIDE)
                and others.runs_beside(road.points, BESIDE_M)):
            chosen.add(index)
        elif index not in chosen and cells and needs_the_law(road) and road.cls in BIG and not cells.isdisjoint(cells_along(road)):
            chosen.add(index)
    chosen -= signs
    return chosen


def lines_of(strokes, roads, chosen):
    """[(class, way, zone, points)]: the pieces of one road with the same kind in one line."""
    lines = []

    def add(kind, points, against):
        # A street is followed from one end to the other, also where a two way piece of it brings us to the end of a one way road.
        # The line of that one runs the way he may go all the same, or the app takes it for the other side.
        lines.append(kind + (points[::-1] if against and kind[1] % 10 in (1, 2) else points,))

    for stroke in strokes:
        points, kind, against = None, None, False
        for index, turned in stroke:
            road = roads[index]
            if index not in chosen:
                if points:
                    add(kind, points, against)
                points = None
                continue
            pieces = pieces_of(road)
            for start, end, way, zone in (reversed(pieces) if turned else pieces):
                part = cut(road, start, end)
                if turned:
                    part.reverse()
                now = (road.cls, way, zone)
                if points and now == kind and points[-1] == part[0]:
                    points.extend(part[1:])
                else:
                    if points:
                        add(kind, points, against)
                    points, kind, against = part, now, turned
        if points:
            add(kind, points, against)
    return [line[:3] + (simplify(part, SIMPLIFY_M),) for line in join(lines) for part in in_lengths(line[3])]


def join(lines):
    """Put lines of one kind that meet end to end into one: where the name changes the number does not."""
    ends = {}
    for index, (cls, way, zone, points) in enumerate(lines):
        ends.setdefault((cls, way, zone, points[0]), []).append((index, 0))
        ends.setdefault((cls, way, zone, points[-1]), []).append((index, 1))

    def out(index, end):
        points = lines[index][3]
        a, b = (points[-2], points[-1]) if end else (points[1], points[0])
        x, y = (b[1] - a[1]) * math.cos(math.radians(a[0] * 1e-5)), b[0] - a[0]
        size = math.hypot(x, y) or 1.0
        return x / size, y / size

    next_of = {}
    for key in sorted(ends):
        meeting = ends[key]
        pairs = []
        for i, first in enumerate(meeting):
            for second in meeting[i + 1:]:
                if first[0] == second[0] or (key[1] % 10 in (1, 2) and first[1] == second[1]):
                    continue
                (ax, ay), (bx, by) = out(*first), out(*second)
                pairs.append((ax * bx + ay * by, first, second))
        for _, first, second in sorted(pairs):
            if first not in next_of and second not in next_of:
                next_of[first], next_of[second] = second, first
    joined = []
    used = set()
    for index in range(len(lines)):
        if index in used:
            continue
        here, into = index, 0
        while (here, into) in next_of and next_of[(here, into)][0] != index:
            before = next_of[(here, into)]
            here, into = before[0], 1 - before[1]
        points = []
        while here not in used:
            used.add(here)
            part = lines[here][3] if into == 0 else lines[here][3][::-1]
            points.extend(part[1:] if points else part)
            after = next_of.get((here, 1 - into))
            if after is None:
                break
            here, into = after
        # A line for both directions has no first point of its own. This one does not depend on the order of the roads.
        if lines[index][1] % 10 in (0, 3) and points[-1] < points[0]:
            points.reverse()
        joined.append(lines[index][:3] + (points,))
    return joined


def in_lengths(points):
    """The line in parts of at most LINE_MAX_M, cut at its own points."""
    parts = []
    part, size = [points[0]], 0.0
    for a, b in zip(points, points[1:]):
        part.append(b)
        size += base.metres(a, b)
        if size >= LINE_MAX_M:
            parts.append(part)
            part, size = [b], 0.0
    if len(part) > 1:
        parts.append(part)
    return parts


def file_text(lines, timestamp, cells=()):
    """The whole file as text. The same roads give the same text, in whatever order they come.

        R <way> <zone> <class> <minLat5> <minLon5> <maxLat5> <maxLon5> <polyline>
        T <size of a cell> <row> <first column> <built up> <not> <built up> ...

    A road in a line of its own, then the rows of cells that are built up: from the first column on so many cells are, then so
    many are not, and so on. The row of a place is its latitude in units of 0.00001 degrees divided by the size, the column its
    longitude, both rounded down. An app that does not know the second kind of line skips it.
    """
    records = set()
    for cls, way, zone, points in lines:
        lats = [point[0] for point in points]
        lons = [point[1] for point in points]
        if not pack.inside_pack_box(min(lats), min(lons), max(lats), max(lons)):
            continue
        records.add((cls, points[0], points[-1], "R %d %d %d %d %d %d %d %s\n" % (
            way, zone, cls, min(lats), min(lons), max(lats), max(lons), pack.polyline_encode(points))))
    ordered = sorted(records)
    head = ["WNROADS %d\n" % FORMAT, "H region Vietnam\n", "H generated %s\n" % timestamp, "H osm_timestamp %s\n" % timestamp,
            "H attribution © OpenStreetMap contributors, Overture Maps Foundation, ODbL 1.0\n", "H roads %d\n" % len(ordered)]
    return "".join(head + [record[3] for record in ordered] + town_lines(cells)), len(ordered)


# --------------------------------------------------------------------------
# All together
# --------------------------------------------------------------------------

def work_out(country, note=lambda text: None, reported=()):
    roads = country.roads

    mark_medians(roads, reported)
    note("medians")
    strokes = find_strokes(roads, lambda road: not road.takes_over and not road.flags & base.F_EXPRESSWAY and road.cls not in (0, 7))
    note("%d strokes" % len(strokes))
    smooth_medians(strokes, roads)
    mark_zones(strokes, roads, Centres(country.places))
    agree_with_the_other_side(strokes, roads)
    note("zones")
    follow_own_signs(roads, reported)
    follow_the_road(roads)
    note("links and roundabouts")
    rest = find_strokes(roads, lambda road: road.takes_over and not road.flags & base.F_EXPRESSWAY)
    return strokes + rest


def main(argv):
    source, folder = argv[1:3]
    started = time.monotonic()

    def note(text):
        print("%5.0f s  %s" % (time.monotonic() - started, text), flush=True)

    with open(source, encoding="utf-8") as lines:
        country = read_base(lines)
    note("%d roads" % len(country.roads))
    reported = []
    if os.path.exists(REPORTED):
        with open(REPORTED, encoding="utf-8") as lines:
            reported = read_reported(lines)
    note("%d reports about medians" % len(reported))
    strokes = work_out(country, note, reported)
    cells = built_up_cells(country.roads, Centres(country.places))
    note("%d cells built up" % len(cells))
    chosen = choose_roads(country.roads, strokes, cells)
    note("%d roads chosen" % len(chosen))
    lines = lines_of(strokes, country.roads, chosen)
    text, count = file_text(lines, country.head.get("osm_timestamp", "unknown"), cells)
    note("%d lines, %.2f MB" % (count, len(text.encode("utf-8")) / 1e6))
    target = os.path.join(folder, "vn.wnroads")
    with open(target + ".part", "w", encoding="utf-8", newline="\n") as out:
        out.write(text)
    os.replace(target + ".part", target)
    with open(os.path.join(folder, "measured.txt"), "w", encoding="utf-8", newline="\n") as out:
        out.write(road_measure.report(country.roads))
    with open(os.path.join(folder, "kinds.tsv"), "w", encoding="utf-8", newline="\n") as out:
        for road in country.roads:
            if road.name and road.cls in BIG and not road.flags & base.F_EXPRESSWAY:
                for start, end, way, zone in pieces_of(road):
                    lat, lon = road.place((start + end) / 2.0)
                    out.write("%s\t%d\t%d\t%d\t%d\t%d\t%d\t%d\n" % (road.name, lat, lon, end - start, way, zone, road.cls, road.speed))
    note("measured")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
