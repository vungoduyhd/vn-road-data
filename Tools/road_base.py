#!/usr/bin/env python3
"""Pick out of the map what tells the kind of a road, as one small text file.

Reading the whole country takes minutes, working the kinds out takes seconds. So
the two are separate programs: this one reads what osmium selects and writes
road_base.txt, and road_kinds.py makes vn.wnroads of it.

The lines of road_base.txt
--------------------------
    H <key> <value>
    B <way id> <class> <one way> <lanes> <width in dm> <limit> <flags> <polyline>\\t<name>\\t<ref>
    G <row> <column> <metres of small streets> <houses> <built up land, 0 to 16>
    A <row> <first column> <last column> <kind of the commune>
    N <lat5> <lon5> <kind of the place>\\t<name>
    S <lat5> <lon5> <direction or -1>\\t<sign>

Rows and columns are cells of CELL units of 1e-5 degrees. The polyline runs in the
direction of travel. The flags are the F_ constants.
"""

import json
import math
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_vn_pack as pack  # noqa: E402

CELL = 200                       # 0.002 degrees, about 220 m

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

    def runs_beside(self, points):
        """True when at least 40 m of the line run within 45 m of a big road and along it."""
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
                if min(turn, 180.0 - turn) <= 25.0 and pack.meters_to_segment(middle, start, end) <= 45.0:
                    beside += metres(a, b)
                    break
            if beside >= 40.0:
                return True
        return False


def bump(counts, key, amount=1):
    counts[key] = counts.get(key, 0) + amount


def base_line(way_id, tags, points, flags):
    oneway, reverse = pack.parse_oneway(tags)
    if tags.get("junction", "").strip().lower() == "circular" and not oneway:
        oneway = 1
    if reverse:
        points = points[::-1]
    speed = pack.parse_speed(tags.get("maxspeed"))[0] or 0
    name = clean(tags.get("name") or tags.get("name:vi") or tags.get("alt_name"))
    return "B %d %d %d %d %d %d %d %s\t%s\t%s\n" % (
        way_id, pack.CLASS_INDEX[tags["highway"]], oneway, pack.parse_lanes(tags.get("lanes")),
        width_dm(tags.get("width")), speed, flags, pack.polyline_encode(points), name, clean(tags.get("ref")))


def spread(grid, points, slot):
    """Add the length of a street to the cells it runs through."""
    for a, b in zip(points, points[1:]):
        size = metres(a, b)
        steps = 1 if size < 120.0 else int(size / 120.0) + 1
        for step in range(steps):
            share = (step + 0.5) / steps
            key = (int(a[0] + (b[0] - a[0]) * share) // CELL, int(a[1] + (b[1] - a[1]) * share) // CELL)
            cell = grid.get(key)
            if cell is None:
                cell = grid[key] = [0.0, 0, 0]
            cell[slot] += size / steps


def read_roads(path, out, grid, counts):
    """The big roads and the small ones that matter go to the file, all small ones into the grid."""
    beside = BesideIndex()
    small = []
    with open(path, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if line[:1] != "w":
                continue
            way_id, tags, rest = opl_fields(line)
            highway = tags.get("highway")
            is_big = highway in BIG
            if not is_big and highway not in SMALL and highway not in ALLEYS and highway not in pack.EXPRESSWAY_CLASSES:
                continue
            points = opl_points(rest.get("N", ""))
            if len(points) < 2:
                bump(counts, "ways without a usable shape")
                continue
            if highway in SMALL or highway in ALLEYS:
                spread(grid, points, 0)
                if highway in SMALL:
                    small.append((way_id, tags, points))
                continue
            for key in MEDIAN_KEYS + ZONE_KEYS + ("dual_carriageway", "expressway", "motorroad", "motorcycle", "junction",
                                                  "sidewalk", "lit", "maxspeed:motorcycle", "maxspeed:conditional",
                                                  "maxspeed:forward", "maxspeed:lanes", "placement"):
                if key in tags:
                    bump(counts, "tag %s=%s" % (key, tags[key][:40]))
            flags = road_flags(tags)
            beside.add(points)
            out.write(base_line(way_id, tags, points, flags))
            bump(counts, "big roads")
    for way_id, tags, points in small:
        flags = road_flags(tags)
        close = beside.runs_beside(points)
        if close:
            flags |= F_BESIDE
        oneway = pack.parse_oneway(tags)[0]
        if not (oneway or flags & (F_MEDIAN | F_BESIDE | F_URBAN | F_RURAL) or tags.get("maxspeed")):
            continue
        out.write(base_line(way_id, tags, points, flags))
        bump(counts, "small roads")
        if close:
            bump(counts, "small roads close beside a big one")


def read_houses(path, grid, counts):
    """One house is one point: the first node of its outline."""
    first = re.compile(r" Nn[0-9]+x([0-9.]+)y([0-9.]+)")
    with open(path, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            match = first.search(line)
            if match is None:
                continue
            key = (int(float(match.group(2)) * 100000) // CELL, int(float(match.group(1)) * 100000) // CELL)
            cell = grid.get(key)
            if cell is None:
                cell = grid[key] = [0.0, 0, 0]
            cell[1] += 1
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


def read_land(path, grid, counts):
    """The land that people live and trade on, as sixteenths of a cell."""
    quarter = CELL // 4
    taken = set()
    for feature in features(path):
        use = (feature.get("properties") or {}).get("landuse")
        bump(counts, "landuse %s" % use)
        if use == "industrial":
            continue
        for row, first, last in scan_rows(rings_of(feature["geometry"]), quarter):
            for column in range(first, last + 1):
                taken.add((row, column))
    for row, column in taken:
        key = (row // 4, column // 4)
        cell = grid.get(key)
        if cell is None:
            cell = grid[key] = [0.0, 0, 0]
        cell[2] += 1


COMMUNES = (("phường", 1), ("xã", 2), ("thị trấn", 3), ("đặc khu", 4))


def read_communes(path, out, counts):
    for feature in features(path):
        tags = feature.get("properties") or {}
        level = tags.get("admin_level")
        name = clean(tags.get("name"))
        bump(counts, "boundary level %s" % level)
        kind = next((code for word, code in COMMUNES if name.lower().startswith(word)), 0)
        if level not in ("6", "7", "8", "9") or not kind:
            continue
        bump(counts, "commune level %s kind %d" % (level, kind))
        for row, first, last in scan_rows(rings_of(feature["geometry"]), CELL):
            out.write("A %d %d %d %d\n" % (row, first, last, kind + 10 * int(level)))


def read_nodes(path, out, counts):
    with open(path, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if line[:1] != "n":
                continue
            _, tags, rest = opl_fields(line)
            if not rest.get("x") or not rest.get("y"):
                continue
            lat, lon = pack.e5(float(rest["y"])), pack.e5(float(rest["x"]))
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
    grid = {}
    counts = {}

    def note(text):
        print("%5.0f s  %s" % (time.monotonic() - started, text), flush=True)

    with open(target + ".part", "w", encoding="utf-8", newline="\n") as out:
        out.write("H osm_timestamp %s\n" % timestamp)
        read_roads(os.path.join(folder, "roads.opl"), out, grid, counts)
        note("roads")
        read_houses(os.path.join(folder, "houses.opl"), grid, counts)
        note("houses")
        read_land(os.path.join(folder, "land.geojsonseq"), grid, counts)
        note("land")
        read_communes(os.path.join(folder, "communes.geojsonseq"), out, counts)
        note("communes")
        read_nodes(os.path.join(folder, "nodes.opl"), out, counts)
        for row, column in sorted(grid):
            small, houses, land = grid[(row, column)]
            out.write("G %d %d %d %d %d\n" % (row, column, small + 0.5, houses, land))
        note("grid of %d cells" % len(grid))
    os.replace(target + ".part", target)
    with open(target + ".counts.txt", "w", encoding="utf-8", newline="\n") as out:
        for key in sorted(counts, key=lambda k: (k.split(" ")[0], -counts[k], k)):
            out.write("%8d  %s\n" % (counts[key], key))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
