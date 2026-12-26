#!/usr/bin/env python3
"""Work out the kind of every larger road of Vietnam and write vn.wnroads.

Most roads carry no sign with a speed limit. Their number follows from the law
(Thông tư 38/2024/TT-BGTVT): from the kind of the road, from the place (built up
or not) and from the vehicle. The map says the first two only in a roundabout
way. This tool works them out, once, on a big computer, so that the phone only
has to look them up.

    python road_kinds.py <road_base.txt> <folder for the result>

road_base.txt comes from road_base.py. The result:

    vn.wnroads        the file of the app (format: see write_roads)
    measured.txt      how often the law gives the number that is posted
    kinds.tsv         kinds and names of the roads, for looking things up

How the kind is found
---------------------
1. Median. The tags say it, or the other side of the road does: a line that runs
   against this one on its left hand, 4 to 60 m away, and bears the same name.
2. Lanes of a one way road: the tag, else what is nearly always so (LANES_KNOWN).
3. Built up or not: the streets, the houses and the land around, see zone_score.
4. Pieces of one road are put in a row (strokes). What lasts only a moment there
   takes the kind of its neighbours: tags change at every crossing, the number
   for the rider does not.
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

FORMAT = 1
M = math.radians(1e-5) * pack.EARTH_RADIUS_M      # metres per 1e-5 degrees of latitude

LINK_OF = {8: 1, 9: 2, 10: 3, 11: 4}              # class of a link -> class of its road
BIG = frozenset((1, 2, 3, 4, 8, 9, 10, 11))
SMALL = frozenset((5, 6, 12))

# Medians
PAIR_MIN_M = 3.0
PAIR_MAX_M = 60.0
PAIR_NAMELESS_MAX_M = 40.0       # nothing but the class speaks for it, so it has to be close
PAIR_STEP_M = 20.0
PAIR_COS = -0.8                  # within 37 degrees of the opposite direction

# Lasting for a moment only
SHORT_M = 250.0                  # median or not
SHORT_WEAK_M = 800.0             # the same where nobody has written the lanes down
ZONE_MIN_M = 800.0

SIMPLIFY_M = 4.0
LINE_MAX_M = 6000.0              # longer lines have boxes that hold half a province

# (vehicle, zone, divided) -> km/h
LAW = {
    ("car", 1, 1): 60, ("car", 1, 0): 50, ("car", 2, 1): 90, ("car", 2, 0): 80,
    ("motorbike", 1, 1): 60, ("motorbike", 1, 0): 50, ("motorbike", 2, 1): 70, ("motorbike", 2, 0): 60,
}


def divided(way):
    """1 for a road with a median or a one way road with two lanes or more."""
    return 1 if way % 10 >= 2 else 0


def law_kmh(vehicle, way, zone):
    return LAW[(vehicle, 2 if zone == 2 else 1, divided(way))]


# --------------------------------------------------------------------------
# The roads
# --------------------------------------------------------------------------

_PREFIX = re.compile(r"^(duong|dai lo|pho|dl|d|tuyen duong|truc duong)\s+")
_NATIONAL = re.compile(r"\b(quoc lo|ql|qlo)\s*\.?\s*0*([0-9]+[a-z]?)\b")
_PROVINCE = re.compile(r"\b(tinh lo|duong tinh|dt|tl|ht|duong huyen|huyen lo|dh|hl)\s*\.?\s*0*([0-9]+[a-z]?)\b")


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
                 "around", "at", "median", "zones", "takes_over")

    def __init__(self, way_id, cls, oneway, lanes, width, speed, flags, points, name="", ref="", around=""):
        self.way_id = way_id
        self.cls = cls
        self.oneway = oneway
        self.lanes = lanes
        self.width = width
        self.speed = speed
        self.flags = flags
        self.points = points
        self.name = name
        self.ref = ref
        self.key = name_key(name)
        self.refs = ref_keys(ref, name)
        self.around = around     # letters, see road_base.SURROUNDINGS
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
    for line in lines:
        kind = line[:1]
        if kind == "B":
            text, name, ref, around = line.rstrip("\n").split("\t")
            fields = text.split(" ", 8)
            points = pack.polyline_decode(fields[8])
            if len(points) >= 2:
                numbers = [int(value) for value in fields[1:8]]
                country.roads.append(Road(*(numbers + [points, name, ref, around])))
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


def has_partner(road, own, metre, lines, roads):
    """True when the other side of the road runs on the left hand of this place."""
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
        if left > PAIR_NAMELESS_MAX_M and is_nameless_pair(road, other):
            continue
        return True
    return False


def runs_of(marks, ends):
    """[(from, to, value)] of values that belong to neighbouring stretches."""
    runs = []
    for value, (start, end) in zip(marks, ends):
        if runs and runs[-1][2] == value:
            runs[-1] = (runs[-1][0], end, value)
        else:
            runs.append((start, end, value))
    return runs


# (class, town or not) -> True where at least nine of ten one way roads of that kind have two lanes or more. Filled by
# learn_lanes from the roads whose lanes somebody has written down.
def learn_lanes(roads, is_town):
    counts = {}
    for road in roads:
        if road.oneway and road.lanes and not road.flags & (base.F_ROUNDABOUT | base.F_EXPRESSWAY) and road.cls not in LINK_OF:
            key = (road.cls, is_town(road))
            total = counts.setdefault(key, [0.0, 0.0, 0, 0])
            total[0] += road.length
            total[2] += 1
            if road.lanes >= 2:
                total[1] += road.length
                total[3] += 1
    return counts


def mark_medians(roads, is_town):
    lines = Lines(roads)
    counts = learn_lanes(roads, is_town)
    known = dict((key, value[1] >= 0.9 * value[0] and value[2] >= 30) for key, value in counts.items())
    for index, road in enumerate(roads):
        whole = road.length
        if road.flags & base.F_ROUNDABOUT or road.cls in LINK_OF:
            road.takes_over = True
        if road.flags & base.F_MEDIAN:
            road.median = [(0.0, whole, 1, 1)]
        elif not road.oneway:
            road.median = [(0.0, whole, 0, 1)]
        elif road.lanes >= 2:
            road.median = [(0.0, whole, 1, 1)]
        else:
            parts = base.stretches(whole, PAIR_STEP_M)
            marks = [1 if has_partner(road, index, (start + end) / 2.0, lines, roads) else 0 for start, end in parts]
            wide = 1 if not road.lanes and known.get((road.cls, is_town(road))) else 0
            road.median = [(start, end, 1 if mark else wide, 1 if mark or road.lanes else 0)
                           for start, end, mark in runs_of(marks, parts)]
    return counts


# --------------------------------------------------------------------------
# Built up or not
# --------------------------------------------------------------------------

KINDS_AROUND = len(base.SURROUNDINGS)


def zone_score(letters, road):
    """Above 0 for built up. The weights come from the roads whose posted number tells it, see measured.txt."""
    lanes, _, _, _, houses, _, _, _, land = [base.amount(sign) for sign in letters[:9]]
    score = -1.0 + min(lanes / 1200.0, 2.0) + min(houses / 40.0, 1.5) + min(land / 60.0, 1.5)
    if letters[10] == "@":
        score += 0.4
    if road.flags & base.F_SIDEWALK:
        score += 0.6
    if road.flags & base.F_LIT:
        score += 0.3
    return score


def scores_along(road):
    """[(from, to, score)] for every stretch whose surroundings are known."""
    parts = base.stretches(road.length, base.SAMPLE_M)
    found = []
    for index, (start, end) in enumerate(parts):
        letters = road.around[index * KINDS_AROUND:(index + 1) * KINDS_AROUND]
        found.append((start, end, zone_score(letters, road) if len(letters) == KINDS_AROUND else 0.0))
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
    """Give short runs between two equal ones their value, the shortest first. runs: [size, value, sure]."""
    runs = merge_runs(runs)
    while len(runs) > 2:
        best = None
        for index in range(1, len(runs) - 1):
            size, _, sure = runs[index]
            if runs[index - 1][1] == runs[index + 1][1] and size < limit_of(sure):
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


def smooth_medians(strokes, roads):
    for stroke in strokes:
        runs = []
        for index, turned in stroke:
            own = roads[index].median
            for start, end, value, sure in (reversed(own) if turned else own):
                runs.append([end - start, value, sure])
        runs = smooth(runs, lambda sure: SHORT_M if sure else SHORT_WEAK_M)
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


ZONE_SWITCH = 6.0                # what a change of the zone costs, in scores
SAID = 6.0                       # the score of a stretch whose tags say it


def mark_zones(strokes, roads):
    for stroke in strokes:
        sizes = []
        scores = []
        for index, turned in stroke:
            road = roads[index]
            parts = scores_along(road)
            for start, end, score in (reversed(parts) if turned else parts):
                sizes.append(end - start)
                if road.flags & (base.F_URBAN | base.F_RURAL):
                    scores.append(SAID if road.flags & base.F_URBAN else -SAID)
                else:
                    scores.append(max(-2.0, min(2.0, score)) * min(1.0, (end - start) / base.SAMPLE_M))
        states = two_states(scores, ZONE_SWITCH)
        runs = lasting([[size, state, 1] for size, state in zip(sizes, states)], ZONE_MIN_M)
        for index, own in lay_on(stroke, roads, runs).items():
            roads[index].zones = own


# --------------------------------------------------------------------------
# Links and roundabouts
# --------------------------------------------------------------------------

def value_at(runs, metre):
    for start, end, value in runs:
        if start - 1e-6 <= metre <= end + 1e-6:
            return value
    return runs[-1][2]


def follow_the_road(roads):
    """Links and roundabouts keep the number of the road they belong to."""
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
                    kind = (value_at(neighbour.median, metre) if neighbour.median else 0, value_at(neighbour.zones, metre) if neighbour.zones else 1)
                    fits = neighbour.base_class == road.base_class
                    votes[kind] = votes.get(kind, 0) + (100 if fits else 10 if neighbour.base_class < 5 else 1)
            if votes:
                # The lower number wins a draw: nobody is fined for it.
                best = max(votes, key=lambda kind: (votes[kind], -LAW[("car", kind[1], kind[0])]))
                found.append((index, best))
        if not found:
            break
        for index, (median, zone) in found:
            road = roads[index]
            road.median = [(0.0, road.length, median)]
            road.zones = [(0.0, road.length, zone)]
            settled.add(index)
    for index in waiting:
        road = roads[index]
        if index not in settled:
            road.median = [(start, end, value) for start, end, value in [run[:3] for run in road.median]]
            road.zones = road.zones or [(0.0, road.length, 1)]


# --------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------

def simplify(points, tolerance_m):
    """Douglas-Peucker without recursion. Keeps the ends."""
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
            away = math.hypot(px - share * dx, py - share * dy)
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


def is_in_file(road):
    """Roads that need the law: no posted limit, no expressway."""
    if road.speed or road.flags & base.F_EXPRESSWAY or road.cls in (0, 7, 13):
        return False
    if road.cls in BIG:
        return True
    return road.wanted_small if hasattr(road, "wanted_small") else small_road_counts(road)


def small_road_counts(road):
    """A small street is 50 like the guess of the app. It needs a line when its number is another one, and when a big
    road runs close beside it, whose number it would get otherwise."""
    return bool(road.flags & (base.F_MEDIAN | base.F_BESIDE)) or bool(road.oneway and road.lanes >= 2)


def lines_of(strokes, roads):
    """[(class, way, zone, points)]: the pieces of one road with the same kind in one line."""
    lines = []

    def close(points, kind):
        points = simplify(points, SIMPLIFY_M)
        if len(points) >= 2:
            lines.append((kind[0], kind[1], kind[2], points))

    for stroke in strokes:
        points, kind, size = None, None, 0.0
        for index, turned in stroke:
            road = roads[index]
            if not is_in_file(road):
                if points:
                    close(points, kind)
                points = None
                continue
            pieces = pieces_of(road)
            for start, end, way, zone in (reversed(pieces) if turned else pieces):
                part = cut(road, start, end)
                if turned:
                    part.reverse()
                now = (road.cls, way, zone)
                if points and now == kind and points[-1] == part[0] and size < LINE_MAX_M:
                    points.extend(part[1:])
                    size += end - start
                else:
                    if points:
                        close(points, kind)
                    points, kind, size = part, now, end - start
        if points:
            close(points, kind)
    return lines


def file_text(lines, timestamp):
    """The whole file as text. The same roads give the same text, in whatever order they come."""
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
            "H attribution © OpenStreetMap contributors, ODbL 1.0\n", "H roads %d\n" % len(ordered)]
    return "".join(head + [record[3] for record in ordered]), len(ordered)


# --------------------------------------------------------------------------
# All together
# --------------------------------------------------------------------------

def work_out(country, note=lambda text: None):
    roads = country.roads

    def is_town(road):
        return sum((end - start) * score for start, end, score in scores_along(road)) > 0

    lanes = mark_medians(roads, is_town)
    note("medians")
    strokes = find_strokes(roads, lambda road: not road.takes_over and not road.flags & base.F_EXPRESSWAY and road.cls not in (0, 7))
    note("%d strokes" % len(strokes))
    smooth_medians(strokes, roads)
    mark_zones(strokes, roads)
    note("zones")
    follow_the_road(roads)
    note("links and roundabouts")
    rest = find_strokes(roads, lambda road: road.takes_over and not road.flags & base.F_EXPRESSWAY)
    return strokes + rest, lanes


def main(argv):
    source, folder = argv[1:3]
    started = time.monotonic()

    def note(text):
        print("%5.0f s  %s" % (time.monotonic() - started, text), flush=True)

    with open(source, encoding="utf-8") as lines:
        country = read_base(lines)
    note("%d roads" % len(country.roads))
    strokes, lanes = work_out(country, note)
    lines = lines_of(strokes, country.roads)
    text, count = file_text(lines, country.head.get("osm_timestamp", "unknown"))
    note("%d lines, %.2f MB" % (count, len(text.encode("utf-8")) / 1e6))
    target = os.path.join(folder, "vn.wnroads")
    with open(target + ".part", "w", encoding="utf-8", newline="\n") as out:
        out.write(text)
    os.replace(target + ".part", target)
    for key in sorted(lanes):
        total = lanes[key]
        print("one way, class %d, town %s: %.0f km of %.0f km with two lanes or more (%d of %d ways)"
              % (key[0], key[1], total[1] / 1000.0, total[0] / 1000.0, total[3], total[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
