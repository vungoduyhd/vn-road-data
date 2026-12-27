#!/usr/bin/env python3
"""Pick out of the map what tells the kind of a road, as one small text file.

Reading the whole country takes minutes, working the kinds out takes seconds. So
the two are separate programs: this one reads what osmium selects and writes
road_base.txt, and road_kinds.py makes vn.wnroads of it.

The lines of road_base.txt
--------------------------
    H <key> <value>
    B <way id> <class> <one way> <lanes> <width in dm> <limit> <flags> <polyline>\\t<name>\\t<ref>\\t<surroundings>
    K <way id> <level>\\t<name of the bridge or the tunnel>
    U <roofs>
    N <lat5> <lon5> <kind of the place>\\t<name>
    S <lat5> <lon5> <direction or -1>\\t<sign>

The polyline runs in the direction of travel. The flags are the F_ constants. The
surroundings are one letter for each of SURROUNDINGS, for every 100 m of the road
(see stretches), on a scale that grows with the logarithm (see letter). The U line
belongs to the B line in front of it and has one letter for each of ROOFS.
"""

import bisect
import json
import math
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_vn_pack as pack  # noqa: E402

CELL = 100                       # 0.001 degrees, about 110 m
WIDE = 3                         # a wide cell is 3 by 3 cells
SAMPLE_M = 100.0                 # the surroundings are taken down this often along a road
UNIT_M = math.radians(1e-5) * pack.EARTH_RADIUS_M
ROW0, COLUMN0 = 800000 // CELL, 10200000 // CELL
ROWS, COLUMNS = 1600000 // CELL, 800000 // CELL

# What is counted around a place on a road. "near" are the 3 by 3 cells around it, "wide" the 3 by 3 wide cells.
SURROUNDINGS = ("lanes near",            # metres of residential and other small streets
                "lanes wide",
                "country roads near",    # metres of unclassified roads
                "country roads wide",
                "houses near", "houses wide",
                "shops near", "shops wide",
                "built up land near",    # share of the cells, in percent
                "green land near",       # fields, forest, water
                "commune",               # 1 ward, 2 rural commune, 3 township, 4 island, 0 unknown
                "crossings")             # small streets that meet the road on these 100 m
# The same from the open building map, see roofs.py, in a line of its own behind the road.
ROOFS = ("roofs near",                   # roofs in the 3 by 3 cells around the place
         "roofs wide",                   # in the 9 by 9 cells
         "roofs one side",               # percent of these 100 m with a house beside the road, on the side that has more of them
         "roofs other side")

BIG = ("trunk", "primary", "secondary", "tertiary",
       "trunk_link", "primary_link", "secondary_link", "tertiary_link")
SMALL = ("unclassified", "residential", "living_street")
# They say that people live here, but nobody asks for their number.
ALLEYS = ("service", "pedestrian")

F_MEDIAN = 1                     # the tags say that a median divides the road
F_PAINT = 2                      # the tags say that only paint divides it
F_ROUNDABOUT = 4
F_NO_MOTORBIKES = 8
F_EXPRESSWAY = 16
F_URBAN = 32                     # the tags say built up
F_RURAL = 64                     # the tags say outside
F_SIDEWALK = 128
F_LIT = 256
F_BESIDE = 512                   # a small street close beside a big road
F_BRIDGE = 1024
F_TUNNEL = 2048
F_UNPAVED = 4096

MEDIAN_WORDS = frozenset(("yes", "median", "barrier", "grass", "kerb", "curb", "raised", "physical", "fence", "guard_rail",
                          "jersey_barrier", "concrete", "wall", "hedge", "trees", "green", "separate", "island"))
PAINT_WORDS = frozenset(("no", "none", "paint", "painted", "marking", "markings", "line", "solid_line", "dashed_line",
                         "double_solid_line", "double_dashed_line", "striped"))
MEDIAN_KEYS = ("divider", "median", "central_reservation", "divided", "separation:left")
ZONE_KEYS = ("zone:traffic", "maxspeed:type", "source:maxspeed", "zone:maxspeed", "traffic:zone")
PLACES = {"city": 1, "town": 2, "suburb": 3, "quarter": 4, "neighbourhood": 5, "village": 6, "hamlet": 7,
          "isolated_dwelling": 8, "borough": 9, "locality": 10}
UNPAVED = frozenset(("unpaved", "dirt", "ground", "earth", "gravel", "sand", "mud", "compacted", "fine_gravel", "grass"))

_ESCAPED = re.compile(r"%([0-9a-fA-F]+)%")


def unescape(text):
    """The text of an OPL field: %20% stands for a space."""
    if "%" not in text:
        return text
    return _ESCAPED.sub(lambda match: chr(int(match.group(1), 16)), text)


def opl_fields(line):
    """(id, tags, text of the nodes or position) of a line of an OPL file."""
    tags = {}
    rest = {}
    parts = line.rstrip("\n").split(" ")
    for part in parts[1:]:
        if part[:1] == "T":
            for pair in part[1:].split(","):
                if pair:
                    key, _, value = pair.partition("=")
                    tags[unescape(key)] = unescape(value)
        elif part:
            rest[part[0]] = part[1:]
    return int(parts[0][1:]), tags, rest


def opl_points(text):
    """The points (lat5, lon5) of the N field of a way, without repetitions."""
    points = []
    for item in text.split(","):
        _, _, place = item.partition("x")
        lon, _, lat = place.partition("y")
        if not lon or not lat:
            return []
        point = (pack.e5(float(lat)), pack.e5(float(lon)))
        if not points or points[-1] != point:
            points.append(point)
    return points


def clean(text):
    """A name that fits between two tabs."""
    return " ".join((text or "").split())


def width_dm(raw):
    match = re.match(r"^\s*([0-9]{1,2}(?:[.,][0-9]+)?)\s*(m)?\s*$", raw or "")
    return int(round(float(match.group(1).replace(",", ".")) * 10)) if match else 0


def zone_flag(tags):
    """What the tags themselves say about built up or not."""
    if "zone:traffic" in tags or "maxspeed:type" in tags or "source:maxspeed" in tags:
        for key in ZONE_KEYS:
            value = tags.get(key, "").strip().lower()
            if value in ("vn:urban", "urban"):
                return F_URBAN
            if value in ("vn:rural", "rural"):
                return F_RURAL
    return 0


def median_flag(tags):
    if tags.get("dual_carriageway", "").strip().lower() == "yes":
        return F_MEDIAN
    for key in MEDIAN_KEYS:
        value = tags.get(key, "").strip().lower()
        if value in PAINT_WORDS:
            return F_PAINT
        if value in MEDIAN_WORDS:
            return F_MEDIAN
    if tags.get("dual_carriageway", "").strip().lower() == "no":
        return F_PAINT
    return 0


def is_expressway(tags):
    return (tags.get("highway") in pack.EXPRESSWAY_CLASSES
            or tags.get("expressway", "").strip().lower() == "yes"
            or tags.get("motorroad", "").strip().lower() == "yes")


def road_flags(tags):
    flags = median_flag(tags) | zone_flag(tags)
    if tags.get("junction", "").strip().lower() in ("roundabout", "circular"):
        flags |= F_ROUNDABOUT
    if pack.closed_to_motorbikes(tags):
        flags |= F_NO_MOTORBIKES
    if is_expressway(tags):
        flags |= F_EXPRESSWAY
    if (tags.get("sidewalk", "") in ("both", "left", "right", "yes")
            or any(tags.get("sidewalk:" + side) in ("yes", "separate") for side in ("both", "left", "right"))):
        flags |= F_SIDEWALK
    if tags.get("lit") == "yes":
        flags |= F_LIT
    if tags.get("bridge", "no") != "no":
        flags |= F_BRIDGE
    if tags.get("tunnel", "no") != "no":
        flags |= F_TUNNEL
    if tags.get("surface") in UNPAVED:
        flags |= F_UNPAVED
    return flags


def metres(a, b):
    """Distance of two points in 1e-5 degrees."""
    return pack.distance_m(a[0] * 1e-5, a[1] * 1e-5, b[0] * 1e-5, b[1] * 1e-5)


def length_m(points):
    return sum(metres(a, b) for a, b in zip(points, points[1:]))


class BesideIndex(object):
    """The pieces of the big roads, to find the small streets that run close beside them."""

    STEP = 60                    # cells of about 66 m

    def __init__(self):
        self.cells = {}

    def add(self, points):
        for a, b in zip(points, points[1:]):
            steps = max(1, int(metres(a, b) / 45.0) + 1)
            heading = math.atan2(b[0] - a[0], (b[1] - a[1]) * math.cos(math.radians(a[0] * 1e-5)))
            for step in range(steps + 1):
                key = (int(a[0] + (b[0] - a[0]) * step / steps) // self.STEP,
                       int(a[1] + (b[1] - a[1]) * step / steps) // self.STEP)
                self.cells.setdefault(key, []).append((a, b, heading))

    def runs_beside(self, points, reach=45.0):
        """True when at least 40 m of the line run within reach metres of a big road and along it."""
        beside = 0.0
        for a, b in zip(points, points[1:]):
            row, column = ((a[0] + b[0]) // 2) // self.STEP, ((a[1] + b[1]) // 2) // self.STEP
            near = None
            for r in (row - 1, row, row + 1):
                for c in (column - 1, column, column + 1):
                    for item in self.cells.get((r, c), ()):
                        if near is None:
                            near = []
                        near.append(item)
            if not near:
                continue
            heading = math.atan2(b[0] - a[0], (b[1] - a[1]) * math.cos(math.radians(a[0] * 1e-5)))
            middle = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
            for start, end, other in near:
                turn = abs(math.degrees(heading - other)) % 180.0
                if min(turn, 180.0 - turn) <= 25.0 and pack.meters_to_segment(middle, start, end) <= reach:
                    beside += metres(a, b)
                    break
            if beside >= 40.0:
                return True
        return False


def bump(counts, key, amount=1):
    counts[key] = counts.get(key, 0) + amount


def letter(amount):
    """One printable letter for an amount from 0 to about 36000, in steps of 18 percent."""
    return chr(63 + min(63, int(round(6.0 * math.log1p(max(0.0, amount))))))


def amount(sign):
    """About the amount behind a letter."""
    return math.expm1((ord(sign) - 63) / 6.0)


def stretches(length, step):
    """[(from, to)] in metres: a road cut into equal parts of about step metres."""
    count = max(1, int(round(length / step)))
    return [(length * i / count, length * (i + 1) / count) for i in range(count)]


def base_line(way_id, tags, points, flags):
    """(points in the direction of travel, the line without its surroundings)"""
    oneway, reverse = pack.parse_oneway(tags)
    if tags.get("junction", "").strip().lower() == "circular" and not oneway:
        oneway = 1
    if reverse:
        points = points[::-1]
    speed = pack.parse_speed(tags.get("maxspeed"))[0] or 0
    name = clean(tags.get("name") or tags.get("name:vi") or tags.get("alt_name"))
    return points, "B %d %d %d %d %d %d %d %s\t%s\t%s" % (
        way_id, pack.CLASS_INDEX[tags["highway"]], oneway, pack.parse_lanes(tags.get("lanes")),
        width_dm(tags.get("width")), speed, flags, pack.polyline_encode(points), name, clean(tags.get("ref")))


def level_line(way_id, tags):
    """The level of a road and the name of its bridge or tunnel, or None where the map says neither.

    The name of a B line is the one of the street. This has a line of its own, so that readers of the B lines need not change.
    """
    name = clean(tags.get("bridge:name") or tags.get("tunnel:name"))
    level = tags.get("layer", "").strip()
    level = int(level) if re.match(r"^-?[0-9]$", level) else 0
    return "K %d %d\t%s" % (way_id, level, name) if name or level else None


class Roofs(object):
    """The grid of roofs.py. Without it nothing is known of any roof."""

    EVERY_M = 20.0
    AWAY_M = (12.0, 24.0, 36.0)      # a house whose middle lies that far from the line stands at the road

    def __init__(self, path):
        import numpy
        import roofs
        grid = numpy.load(path, mmap_mode="r")
        rows, columns = grid.shape
        side = CELL // roofs.STEP
        coarse = numpy.zeros((rows // side, columns // side), dtype=numpy.uint32)
        for row in range(0, rows, 500 * side):
            part = grid[row:row + 500 * side].astype(numpy.uint32)
            coarse[row // side:row // side + part.shape[0] // side] = part.reshape(-1, side, columns // side, side).sum(axis=(1, 3))
        self.near, self.wide = self.spread(numpy, coarse, 1), self.spread(numpy, coarse, 4)
        self.view = memoryview(grid).cast("B")
        self.south, self.west, self.step, self.columns, self.rows = roofs.SOUTH, roofs.WEST, roofs.STEP, columns, rows

    @staticmethod
    def spread(numpy, coarse, reach):
        """The sum of the cells around each cell."""
        total = coarse
        for axis in (0, 1):
            padded = numpy.concatenate([numpy.zeros_like(total[:1] if axis == 0 else total[:, :1]), numpy.cumsum(total, axis=axis, dtype=numpy.uint32)],
                                       axis=axis)
            size = total.shape[axis]
            low = numpy.maximum(numpy.arange(size) - reach, 0)
            high = numpy.minimum(numpy.arange(size) + reach + 1, size)
            total = numpy.take(padded, high, axis=axis) - numpy.take(padded, low, axis=axis)
        return total

    def there(self, lat, lon):
        row, column = (int(lat) - self.south) // self.step, (int(lon) - self.west) // self.step
        return 0 <= row < self.rows and 0 <= column < self.columns and self.view[row * self.columns + column] > 0

    def letters(self, points, at, start, end):
        """Four letters for the piece of the road from start to end."""
        count = max(1, int(round((end - start) / self.EVERY_M)))
        sides = [0, 0]
        for number in range(count):
            metre = start + (end - start) * (number + 0.5) / count
            index = min(max(bisect.bisect_right(at, metre) - 1, 0), len(points) - 2)
            size = at[index + 1] - at[index]
            share = min(1.0, max(0.0, (metre - at[index]) / size)) if size else 0.0
            a, b = points[index], points[index + 1]
            lat, lon = a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share
            shrink = math.cos(math.radians(lat * 1e-5))
            north, east = b[0] - a[0], (b[1] - a[1]) * shrink
            long = math.hypot(north, east) or 1.0
            # One metre to the left of the direction, in units of 1e-5 degrees.
            up, right = east / long / UNIT_M, -north / long / UNIT_M / shrink
            for side, sign in ((0, 1.0), (1, -1.0)):
                if any(self.there(lat + sign * up * away, lon + sign * right * away) for away in self.AWAY_M):
                    sides[side] += 1
        middle = at_place(points, at, (start + end) / 2.0)
        row, column = (int(middle[0]) - self.south) // CELL, (int(middle[1]) - self.west) // CELL
        inside = 0 <= row < self.near.shape[0] and 0 <= column < self.near.shape[1]
        return "".join((letter(self.near[row, column] if inside else 0), letter(self.wide[row, column] if inside else 0),
                        letter(100.0 * max(sides) / count), letter(100.0 * min(sides) / count)))


def at_place(points, at, metre):
    index = min(max(bisect.bisect_right(at, metre) - 1, 0), len(points) - 2)
    size = at[index + 1] - at[index]
    share = min(1.0, max(0.0, (metre - at[index]) / size)) if size else 0.0
    a, b = points[index], points[index + 1]
    return a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share


class Around(object):
    """What stands around the roads, counted in cells."""

    def __init__(self, roofs=None):
        self.roofs = roofs
        # One dictionary for each of: lanes, country roads, houses, shops. First by cell, then by wide cell.
        self.near = [{}, {}, {}, {}]
        self.wide = [{}, {}, {}, {}]
        self.built = bytearray(ROWS * COLUMNS)
        self.green = bytearray(ROWS * COLUMNS)
        self.commune = bytearray(ROWS * COLUMNS)
        self.meeting = {}        # point of a big road -> number of small streets that touch it

    @staticmethod
    def cell(lat, lon):
        return (int(lat) // CELL - ROW0) * COLUMNS + int(lon) // CELL - COLUMN0

    def add(self, layer, lat, lon, value):
        key = self.cell(lat, lon)
        cells = self.near[layer]
        cells[key] = cells.get(key, 0) + value
        key = (int(lat) // (CELL * WIDE)) * COLUMNS + int(lon) // (CELL * WIDE)
        cells = self.wide[layer]
        cells[key] = cells.get(key, 0) + value

    def add_street(self, layer, points):
        """Spread the length of a street over the cells it runs through."""
        for a, b in zip(points, points[1:]):
            size = metres(a, b)
            steps = 1 if size < 70.0 else int(size / 70.0) + 1
            for step in range(steps):
                share = (step + 0.5) / steps
                self.add(layer, a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share, size / steps)
        for point in points:
            if point in self.meeting:
                self.meeting[point] += 1

    def fill(self, layer, rings, value=1):
        """Mark the cells whose middle lies in an area."""
        cells = getattr(self, layer)
        for row, first, last in scan_rows(rings, CELL):
            row, first, last = row - ROW0, max(first - COLUMN0, 0), min(last - COLUMN0, COLUMNS - 1)
            if 0 <= row < ROWS and first <= last:
                cells[row * COLUMNS + first:row * COLUMNS + last + 1] = bytes((value,)) * (last - first + 1)

    def letters(self, lat, lon, crossings):
        """The surroundings of a place, one letter each."""
        middle = self.cell(lat, lon)
        keys = [middle + r * COLUMNS + c for r in (-1, 0, 1) for c in (-1, 0, 1)]
        wide = (int(lat) // (CELL * WIDE)) * COLUMNS + int(lon) // (CELL * WIDE)
        wide_keys = [wide + r * COLUMNS + c for r in (-1, 0, 1) for c in (-1, 0, 1)]
        text = []
        for near, far in zip(self.near, self.wide):
            text.append(letter(sum(near.get(key, 0) for key in keys)))
            text.append(letter(sum(far.get(key, 0) for key in wide_keys)))
        text.append(letter(sum(self.built[key] for key in keys) * 100.0 / 9.0))
        text.append(letter(sum(self.green[key] for key in keys) * 100.0 / 9.0))
        text.append(chr(63 + self.commune[middle] % 10))
        text.append(letter(crossings))
        return "".join(text)

    def along(self, points):
        """The letters for every stretch of a road."""
        at = [0.0]
        for a, b in zip(points, points[1:]):
            at.append(at[-1] + metres(a, b))
        parts = stretches(at[-1], SAMPLE_M)
        crossings = [0] * len(parts)
        for point, metre in zip(points[1:-1], at[1:-1]):
            count = self.meeting.get(point, 0)
            if count:
                crossings[min(len(parts) - 1, int(metre / at[-1] * len(parts)))] += count
        text = []
        index = 0
        for (start, end), count in zip(parts, crossings):
            metre = (start + end) / 2.0
            while index < len(points) - 2 and at[index + 1] < metre:
                index += 1
            size = at[index + 1] - at[index]
            share = min(1.0, max(0.0, (metre - at[index]) / size)) if size else 0.0
            a, b = points[index], points[index + 1]
            text.append(self.letters(a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share, count))
        return "".join(text)

    def roofs_along(self, points):
        """The letters of ROOFS for every stretch of a road."""
        at = [0.0]
        for a, b in zip(points, points[1:]):
            at.append(at[-1] + metres(a, b))
        return "".join(self.roofs.letters(points, at, start, end) for start, end in stretches(at[-1], SAMPLE_M))


def read_roads(path, out, around, counts):
    """[(points, line)] of the big roads and the small ones that matter. All small ones count as surroundings."""
    beside = BesideIndex()
    found = []
    small = []
    with open(path, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if line[:1] != "w":
                continue
            way_id, tags, rest = opl_fields(line)
            highway = tags.get("highway")
            if highway not in BIG and highway not in SMALL and highway not in ALLEYS and highway not in pack.EXPRESSWAY_CLASSES:
                continue
            points = opl_points(rest.get("N", ""))
            if len(points) < 2 or not all(ROW0 * CELL + 500 < p[0] < (ROW0 + ROWS) * CELL - 500
                                          and COLUMN0 * CELL + 500 < p[1] < (COLUMN0 + COLUMNS) * CELL - 500 for p in points):
                bump(counts, "ways without a usable shape")
                continue
            if highway in SMALL or highway in ALLEYS:
                small.append((way_id, tags, points))
                continue
            for key in MEDIAN_KEYS + ZONE_KEYS + ("dual_carriageway", "expressway", "motorroad", "motorcycle", "junction",
                                                  "sidewalk", "lit", "maxspeed:motorcycle", "placement"):
                if key in tags:
                    bump(counts, "tag %s=%s" % (key, tags[key][:40]))
            beside.add(points)
            for point in points:
                around.meeting[point] = 0
            found.append(base_line(way_id, tags, points, road_flags(tags)))
            bump(counts, "big roads")
            level = level_line(way_id, tags)
            if level:
                out.write(level + "\n")
                bump(counts, "roads with a level or the name of a bridge")
    for way_id, tags, points in small:
        around.add_street(1 if tags["highway"] == "unclassified" else 0, points)
        if tags["highway"] not in SMALL:
            continue
        flags = road_flags(tags)
        if beside.runs_beside(points):
            flags |= F_BESIDE
            bump(counts, "small roads close beside a big one")
        if pack.parse_oneway(tags)[0] or flags & (F_MEDIAN | F_BESIDE | F_URBAN | F_RURAL) or tags.get("maxspeed"):
            found.append(base_line(way_id, tags, points, flags))
            bump(counts, "small roads")
    return found


def read_houses(path, around, counts):
    """One house is one point: the first node of its outline."""
    first = re.compile(r" Nn[0-9]+x([0-9.]+)y([0-9.]+)")
    with open(path, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            match = first.search(line)
            if match is not None:
                around.add(2, float(match.group(2)) * 1e5, float(match.group(1)) * 1e5, 1)
                bump(counts, "houses")


def rings_of(geometry):
    if geometry["type"] == "Polygon":
        return list(geometry["coordinates"])
    if geometry["type"] == "MultiPolygon":
        return [ring for polygon in geometry["coordinates"] for ring in polygon]
    return []


def scan_rows(rings, step):
    """Yield (row, first column, last column) of the cells of step units whose middle lies inside."""
    crossings = {}
    for ring in rings:
        for (lon1, lat1), (lon2, lat2) in zip([p[:2] for p in ring], [p[:2] for p in ring[1:]]):
            y1, y2 = lat1 * 1e5 / step - 0.5, lat2 * 1e5 / step - 0.5
            if y1 == y2:
                continue
            x1, x2 = lon1 * 1e5 / step - 0.5, lon2 * 1e5 / step - 0.5
            if y1 > y2:
                x1, y1, x2, y2 = x2, y2, x1, y1
            for row in range(int(math.ceil(y1)), int(math.ceil(y2))):
                crossings.setdefault(row, []).append(x1 + (x2 - x1) * (row - y1) / (y2 - y1))
    for row in sorted(crossings):
        marks = sorted(crossings[row])
        for left, right in zip(marks[::2], marks[1::2]):
            first, last = int(math.ceil(left)), int(math.floor(right))
            if first <= last:
                yield row, first, last


def features(path):
    with open(path, encoding="utf-8") as lines:
        for line in lines:
            line = line.strip("\x1e\r\n ")
            if line:
                yield json.loads(line)


BUILT = frozenset(("residential", "commercial", "retail", "industrial"))
GREEN = frozenset(("farmland", "forest", "orchard", "meadow", "farmyard", "aquaculture", "salt_pond", "plant_nursery", "vineyard",
                   "wood", "scrub", "wetland", "water", "grassland", "heath"))


def read_land(path, around, counts):
    """The land that people live and work on, and the land where nobody does."""
    for feature in features(path):
        tags = feature.get("properties") or {}
        for use in (tags.get("landuse"), tags.get("natural")):
            if use in BUILT or use in GREEN:
                bump(counts, "land %s" % use)
                around.fill("built" if use in BUILT else "green", rings_of(feature["geometry"]))


COMMUNES = (("phường", 1), ("xã", 2), ("thị trấn", 3), ("đặc khu", 4))


def read_communes(path, around, counts):
    """The level 6 is the one of today (since July 2025), what is left of the level 8 is older."""
    for wanted in ("8", "6"):
        for feature in features(path):
            tags = feature.get("properties") or {}
            name = clean(tags.get("name")).lower()
            kind = next((code for word, code in COMMUNES if name.startswith(word)), 0)
            if tags.get("admin_level") == wanted and kind:
                bump(counts, "commune level %s kind %d" % (wanted, kind))
                around.fill("commune", rings_of(feature["geometry"]), kind)


SHOPS = ("shop", "amenity", "office", "craft", "tourism", "healthcare", "leisure")


def read_nodes(path, out, around, counts):
    with open(path, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if line[:1] != "n":
                continue
            _, tags, rest = opl_fields(line)
            if not rest.get("x") or not rest.get("y"):
                continue
            lat, lon = pack.e5(float(rest["y"])), pack.e5(float(rest["x"]))
            if any(key in tags for key in SHOPS):
                around.add(3, lat, lon, 1)
                bump(counts, "shops")
            kind = PLACES.get(tags.get("place"))
            if kind:
                out.write("N %d %d %d\t%s\n" % (lat, lon, kind, clean(tags.get("name"))))
                bump(counts, "place %s" % tags["place"])
            sign = tags.get("traffic_sign") or tags.get("traffic_sign:forward") or tags.get("traffic_sign:backward")
            if sign:
                bump(counts, "sign %s" % sign[:40])
                out.write("S %d %d %d\t%s\n" % (lat, lon, pack.parse_direction(tags.get("direction")), clean(sign)))


def main(argv):
    folder, timestamp, target = argv[1:4]
    started = time.monotonic()
    around = Around(Roofs(argv[4]) if len(argv) > 4 else None)
    counts = {}

    def note(text):
        print("%5.0f s  %s" % (time.monotonic() - started, text), flush=True)

    with open(target + ".part", "w", encoding="utf-8", newline="\n") as out:
        out.write("H osm_timestamp %s\n" % timestamp)
        found = read_roads(os.path.join(folder, "roads.opl"), out, around, counts)
        note("%d roads" % len(found))
        read_houses(os.path.join(folder, "houses.opl"), around, counts)
        read_nodes(os.path.join(folder, "nodes.opl"), out, around, counts)
        note("houses and shops")
        read_land(os.path.join(folder, "land.geojsonseq"), around, counts)
        note("land")
        read_communes(os.path.join(folder, "communes.geojsonseq"), around, counts)
        note("communes")
        for points, line in found:
            out.write("%s\t%s\n" % (line, around.along(points)))
            if around.roofs:
                out.write("U %s\n" % around.roofs_along(points))
        note("surroundings")
    os.replace(target + ".part", target)
    with open(target + ".counts.txt", "w", encoding="utf-8", newline="\n") as out:
        for key in sorted(counts, key=lambda k: (k.split(" ")[0], -counts[k], k)):
            out.write("%8d  %s\n" % (counts[key], key))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
