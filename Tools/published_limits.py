#!/usr/bin/env python3
"""Speed limits that the authorities have published, for roads where the map has none.

OpenStreetMap has the number of the sign for about a third of the big roads. For
some of the others a decision of the road authority, or a newspaper that copies its
list, names the road, the stretch and the number. These are the rows of
limits/vn_official.tsv. This file reads them, finds the road of each row on the map
and tells which part of which way gets which number.

  * The map comes first. A number of the table counts only for a vehicle that has
    none on that way. Where both have one, the map stays, and the report says how
    many kilometres agree and where they do not. That tells how good a list is.
  * A row that "wins" is one for an order newer than the sign in the map. Its number
    takes the place of a higher one of the map, for its own vehicle and on its own
    stretch. It never raises a number: too low costs a rider time, too high a fine.
    A sign that a mapper has looked at after the order holds (CHECK_TAGS).
  * A row with both ends counts for the road of that name between them, and not one
    metre further: a way that runs on is cut there. A row with one place counts for
    the road of that name that is connected with it. So it never gets onto a road of
    the same name in another town.
  * Links, service roads and small streets never get a number, a road beside the road
    ("song hanh", "duong gom") only when the row names it. A line for both directions
    beside the two sides of the road is one of those, whatever its name.
  * Where the motorbikes have lines of their own beside the big lanes, a row for the
    lanes of the motorbikes counts on those and a row for the lanes of the cars on the
    others. Elsewhere both count on the road itself, each for its own vehicle alone.
  * A row that finds no road, more than 60 km of it or a road with large holes is left
    out and named, and so is a number that no sign has.

Python 3.12, standard library only.
"""

import heapq
import math
import re
import time
import unicodedata

COLUMNS = ("road", "at", "cars", "motorbikes", "lanes", "since", "until", "wins", "source", "stretch")
# A published list is about roads of this size. Below them are too many streets of one name.
CLASSES = ("trunk", "primary", "secondary", "tertiary")
LANES = ("all", "cars", "motorbikes")
VEHICLES = ("cars", "motorbikes")
NUMBERS = {"cars": (20, 120), "motorbikes": (20, 90)}
NAME_TAGS = ("name", "name:vi", "alt_name", "official_name", "bridge:name", "tunnel:name")
CHECK_TAGS = ("check_date:maxspeed", "survey:date")      # when a mapper has looked at the number on the road

MAX_ROW_M = 60000.0              # a longer road is more likely a mistake than a row
END_REACH_M = 300.0              # an end may lie so far from the road: junctions are wide
END_WEIGHT = 3.0                 # so the path begins at the place beside the end and not further on
GAP_M = 1500.0                   # a bridge or a junction with a name of its own, between two known ends
WHOLE_GAP_M = 250.0              # the same where only the name tells how far the road goes
GAP_WEIGHT = 5.0                 # rather along a road that bends back than straight over the gap between its arms
JOIN_M = 60.0                    # a line that ends beside another one without touching it
MAX_HOLES = 0.4                  # of the way between both ends may have no road of this name
BESIDE_M = 90.0                  # so far from each other may the sides of one road run
ALONG_COS = 0.7                  # within 45 degrees of the direction of the road
STEP_M = 15.0
CLOSE_M = 50.0                   # a shorter break is a bend, not the end of the road
MIN_PIECE_M = 25.0
# Two lines in one direction: the outer one is for the motorbikes.
OUTER_MIN_M = 3.0
OUTER_MAX_M = 35.0
OUTER_COS = 0.9
OUTER_STEP_M = 40.0
TWO_WAY_KMH = 80                 # the app lowers such a number for motorbikes on a road with two directions, but not
                                 # one of their own
MIN_ROWS = 4                     # so many rows are enough to see that the roads are missing in the input
MIN_FOUND = 0.5
MIN_AGREE = 0.75                 # of the kilometres where both have a number, or the log warns of the row

M = math.radians(1e-5) * 6371008.8       # metres in 1e-5 degrees of latitude

_POSITION = re.compile(r"^([0-9]{1,2}\.[0-9]{4,7}),([0-9]{2,3}\.[0-9]{4,7})$")
_WHOLE = re.compile(r"^[1-9][0-9]*$")
_SOURCE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*/[0-9]+$")
_DATES = {4: "%Y", 7: "%Y-%m", 10: "%Y-%m-%d"}
_DAY = re.compile(r"^[0-9]{4}(-[0-9]{2}){0,2}$")


class TableError(Exception):
    """The table is damaged. The text names the first wrong line."""


# --------------------------------------------------------------------------
# Names
# --------------------------------------------------------------------------

_KINDS = {"quoc lo": "ql", "ql": "ql", "duong tinh": "dt", "tinh lo": "dt", "dt": "dt", "tl": "dt",
          "huong lo": "hl", "hl": "hl", "duong huyen": "dh", "huyen lo": "dh", "dh": "dh"}
_NUMBERED = re.compile(r"^(%s) ?0*([1-9][0-9]*) ?([a-z]?)$" % "|".join(sorted(_KINDS, key=len, reverse=True)))
_PREFIX = re.compile(r"^(duong pho|duong|dai lo|pho) +(?=.)")
_FRONTAGE = re.compile(r"\b(gom|song hanh|dan sinh)\b")


def plain(text):
    """Small letters without marks: one road is spelled in many ways."""
    text = unicodedata.normalize("NFD", text.replace("\u0110", "D").replace("\u0111", "d"))
    text = "".join(char for char in text if not unicodedata.combining(char)).lower()
    return " ".join(re.sub(r"[^0-9a-z]+", " ", text).split())


def key_of(name):
    """What two spellings of one name have in common: "Quốc lộ 1", "QL.1A" and "QL1" give ql1."""
    text = plain(name)
    while True:
        number = _NUMBERED.match(text)
        if number:
            key = _KINDS[number.group(1)] + number.group(2) + number.group(3)
            return "ql1" if key == "ql1a" else key      # only this one has two names for the same road
        shorter = _PREFIX.sub("", text)
        if shorter == text:
            return text
        text = shorter


def keys_of(tags):
    """The keys of all names and numbers of a road of the map."""
    keys = set()
    for tag in NAME_TAGS:
        for name in tags.get(tag, "").split(";"):
            keys.add(key_of(name))
            # "Lê Duẩn (Quốc lộ 1)". Only a number counts here: "Cầu vượt Quốc lộ 1" is another road.
            for part in re.split(r"[()/,]| - ", name):
                if _NUMBERED.match(plain(part)):
                    keys.add(key_of(part))
    for ref in re.split(r"[;,/]", tags.get("ref", "")):
        keys.add(key_of(ref))
    keys.discard("")
    return keys


def checked_of(tags):
    """The last day on which a mapper has looked at the number, "" when the map does not say so."""
    return max((tags[tag] for tag in CHECK_TAGS if _DAY.match(tags.get(tag, ""))), default="")


def is_frontage(name):
    return bool(_FRONTAGE.search(plain(name)))


# --------------------------------------------------------------------------
# The table
# --------------------------------------------------------------------------

class Row(object):
    """One line of the table."""

    def __init__(self, line, tomorrow):
        fields = line.split("\t")
        if len(fields) != len(COLUMNS):
            raise ValueError("%d fields, %d are needed" % (len(fields), len(COLUMNS)))
        if any(field != field.strip() for field in fields):
            raise ValueError("spaces at the edge of a field")
        if "\u2014" in line or any(ord(char) < 32 for char in line.replace("\t", "")):
            raise ValueError("a character that does not belong there")
        road, at, cars, motorbikes, self.lanes, self.since, self.until, wins, self.source, self.stretch = fields
        self.names = [name.strip() for name in road.split("|")]
        self.keys = set(key_of(name) for name in self.names)
        if "" in self.keys:
            raise ValueError("a road without a name")
        self.is_frontage = any(is_frontage(name) for name in self.names)
        self.ends = []
        for place in at.split(" "):
            match = _POSITION.match(place)
            if not match:
                raise ValueError("place %s: one or two like 10.75123,106.65123 are needed" % (at or "is empty"))
            self.ends.append(tuple(int(round(float(value) * 100000.0)) for value in match.groups()))
        if len(self.ends) > 2:
            raise ValueError("%d places, one or two are needed" % len(self.ends))
        if self.lanes not in LANES:
            raise ValueError("lanes %s, known are %s" % (self.lanes or "is empty", ", ".join(LANES)))
        self.number = {}
        for vehicle, text in zip(VEHICLES, (cars, motorbikes)):
            if text and not _WHOLE.match(text):
                raise ValueError("%s is no number" % text)
            if text:
                self.number[vehicle] = int(text)
        if not self.number:
            raise ValueError("no number")
        if wins not in ("", "yes"):
            raise ValueError("wins %s, it is yes or empty" % wins)
        self.wins = bool(wins)
        if not _SOURCE.match(self.source):
            raise ValueError("source %s does not look like tphcm-1/23" % (self.source or "is empty"))
        for date, may_come in ((self.since, False), (self.until, True)):
            try:
                if date or not may_come:
                    time.strptime(date, _DATES[len(date)])
                    if date > tomorrow[:len(date)] and not may_come:
                        raise ValueError
            except (KeyError, ValueError):
                raise ValueError("%s is not a date like 2026-04-01, or not one up to today"
                                 % (date or "an empty field"))

    @property
    def title(self):
        return "%s, %s (%s)" % (self.source, self.names[0], self.stretch)

    def bad_number(self):
        """What is wrong with the numbers, None when a sign can have them."""
        for vehicle, number in sorted(self.number.items()):
            least, most = NUMBERS[vehicle]
            if not least <= number <= most or number % 5:
                return "%d is no limit for %s" % (number, vehicle)
        return None


def read_table(path):
    """The rows of the table. A table without rows is one, a wrong line is not."""
    try:
        with open(path, "rb") as handle:
            lines = handle.read().decode("utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise TableError("the table of the published limits cannot be read: %s. To build without it: --no-limits"
                         % error)
    tomorrow = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 86400))
    rows, problems, first_line, header = [], [], {}, None
    for number, line in enumerate(lines, 1):
        if not line.strip() or line.startswith("#"):
            continue
        if header is None:
            header = line
            if tuple(line.split("\t")) != COLUMNS:
                problems.append("line %d: the columns must be %s" % (number, " ".join(COLUMNS)))
            continue
        try:
            row = Row(line, tomorrow)
            known = first_line.setdefault(row.source, number)
            if known != number:
                raise ValueError("source %s is that of line %d" % (row.source, known))
            rows.append(row)
        except ValueError as error:
            problems.append("line %d: %s" % (number, error))
    if header is None:
        problems.append("it has no header")
    if problems:
        raise TableError("%d wrong lines in %s: %s" % (len(problems), path, "; ".join(problems[:5])))
    return rows


# --------------------------------------------------------------------------
# Lines on the ground
# --------------------------------------------------------------------------

def metres(a, b):
    """Distance of two points in 1e-5 degrees, good to a few millimetres a kilometre."""
    return math.hypot((b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) * 0.5e-5)), b[0] - a[0]) * M


def nearest_on(a, b, place):
    """(distance, share) of the place on the piece from a to b that is nearest to a point."""
    shrink = math.cos(math.radians(place[0] * 1e-5))
    ax, ay = (a[1] - place[1]) * shrink * M, (a[0] - place[0]) * M
    dx, dy = (b[1] - a[1]) * shrink * M, (b[0] - a[0]) * M
    size = dx * dx + dy * dy
    share = min(1.0, max(0.0, -(ax * dx + ay * dy) / size)) if size else 0.0
    return math.hypot(ax + share * dx, ay + share * dy), share


def between(a, b, share):
    return a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share


def direction(a, b):
    """Unit vector (east, north)."""
    x, y = (b[1] - a[1]) * math.cos(math.radians(a[0] * 1e-5)), b[0] - a[0]
    size = math.hypot(x, y) or 1.0
    return x / size, y / size


class Road(object):
    """One way of the map, its points in the direction of travel."""

    __slots__ = ("way_id", "points", "oneway", "limits", "closed", "is_frontage", "checked", "at")

    def __init__(self, way_id, points, oneway, limits, closed, frontage=False, checked=""):
        self.way_id = way_id
        self.points = points
        self.oneway = oneway
        self.limits = limits     # for cars, for motorbikes where they have another one, True when not for motorbikes
        self.closed = closed     # motorbikes may not ride there
        self.is_frontage = frontage
        self.checked = checked   # the day on which a mapper has looked at the number, "" for unknown
        self.at = [0.0]
        for a, b in zip(points, points[1:]):
            self.at.append(self.at[-1] + metres(a, b))

    @property
    def length(self):
        return self.at[-1]

    def is_checked_after(self, day):
        """True when the number of the map is newer than that day. The same month is not newer than a month."""
        size = min(len(self.checked), len(day))
        return self.checked[:size] > day[:size]

    def pieces(self, step):
        """(metre, index of the piece, share on it) for the start, the end, every point and all step metres."""
        for index in range(len(self.points) - 1):
            size = self.at[index + 1] - self.at[index]
            count = max(1, int(math.ceil(size / step)))
            for part in range(count):
                yield self.at[index] + size * part / count, index, part / count
        yield self.length, len(self.points) - 2, 1.0

    def number_of_the_map(self, vehicle):
        speed, moto, for_cars = self.limits
        if vehicle == "cars":
            return speed
        return 0 if self.closed else moto or (0 if for_cars else speed)


def cut(points, start, end):
    """The part of a line from one metre to another."""
    part, done = [], 0.0
    for a, b in zip(points, points[1:]):
        size = metres(a, b)
        low, high = max(start - done, 0.0), min(end - done, size)
        for metre in (low, high) if size and low <= high else ():
            place = tuple(int(round(value)) for value in between(a, b, metre / size))
            if not part or part[-1] != place:
                part.append(place)
        done += size
    return part


class Grid(object):
    """Pieces of lines by place."""

    STEP = 100                   # cells of about 110 m

    def __init__(self):
        self.cells = {}

    def add(self, a, b, what):
        steps = int(max(abs(b[0] - a[0]), abs(b[1] - a[1])) // self.STEP) + 1
        last = None
        for step in range(steps + 1):
            lat, lon = between(a, b, step / steps)
            key = int(lat // self.STEP), int(lon // self.STEP)
            if key != last:
                self.cells.setdefault(key, []).append((a, b, what))
                last = key

    def around(self, place):
        row, column = int(place[0] // self.STEP), int(place[1] // self.STEP)
        for r in (row - 1, row, row + 1):
            for c in (column - 1, column, column + 1):
                for item in self.cells.get((r, c), ()):
                    yield item


# --------------------------------------------------------------------------
# From a row to its road
# --------------------------------------------------------------------------

class NoRoad(Exception):
    """Why a row is left out."""


class Net(object):
    """The ways of one name as a net. Its nodes are places: ways that meet share them."""

    def __init__(self, roads, ends, gap):
        self.edges = {}
        self.starts = [[] for _ in ends]     # for every end the places on the road beside it
        for road in roads:
            cuts = {}
            for number, end in enumerate(ends):
                (distance, share), index = min(
                    (nearest_on(a, b, end), index) for index, (a, b) in enumerate(zip(road.points, road.points[1:])))
                if distance <= END_REACH_M:
                    place = tuple(int(round(v)) for v in between(road.points[index], road.points[index + 1], share))
                    cuts.setdefault(index, []).append((share, place))
                    self.starts[number].append((distance, place, road))
            for index, (a, b) in enumerate(zip(road.points, road.points[1:])):
                line = [a] + [place for _, place in sorted(cuts.get(index, ()))] + [b]
                for one, other in zip(line, line[1:]):
                    if one != other:
                        self._join(one, other, metres(one, other), False)
        self._bridge(gap)

    def _join(self, a, b, size, is_gap):
        self.edges.setdefault(a, []).append((b, size, is_gap))
        self.edges.setdefault(b, []).append((a, size, is_gap))

    def _bridge(self, gap):
        """Joins the loose ends: a bridge has a name of its own, a roundabout has none."""
        loose = sorted(place for place, ways in self.edges.items() if len(ways) == 1)
        reach = gap / M
        for index, place in enumerate(loose):
            for other in loose[index + 1:]:
                if other[0] - place[0] > reach:
                    break
                size = metres(place, other)
                if size <= gap:
                    self._join(place, other, size, True)
        cells = {}
        size = JOIN_M / M
        for place in self.edges:
            cells.setdefault((place[0] // size, place[1] // size), []).append(place)
        for place in loose:
            row, column = place[0] // size, place[1] // size
            known = set(other for other, _, _ in self.edges[place])
            near = min(((metres(place, other), other) for r in (row - 1, row, row + 1)
                        for c in (column - 1, column, column + 1) for other in cells.get((r, c), ())
                        if other != place and other not in known), default=None)
            if near and near[0] <= JOIN_M:
                self._join(place, near[1], near[0], True)

    def path(self):
        """The road from the first end to the second one as [places], and the metres of it that are holes."""
        for number, starts in enumerate(self.starts):
            if not starts:
                raise NoRoad("no road of this name within %d m of its %s end" % (
                    END_REACH_M, ("first", "second")[number]))
        goals = {}
        for distance, place, _ in self.starts[1]:
            goals[place] = min(distance, goals.get(place, math.inf))
        best, queue, before = {}, [], {}
        for distance, place, _ in self.starts[0]:
            heapq.heappush(queue, (distance * END_WEIGHT, place, None, 0.0))
        reached = None
        while queue:
            cost, place, last, hole = heapq.heappop(queue)
            if reached and cost >= reached[0]:
                break
            if place in best:
                continue
            best[place] = cost
            before[place] = last, hole
            if place in goals:
                total = cost + goals[place] * END_WEIGHT
                if reached is None or total < reached[0]:
                    reached = total, place
            for other, size, is_gap in self.edges.get(place, ()):
                if other not in best:
                    heapq.heappush(queue, (cost + size * (GAP_WEIGHT if is_gap else 1.0), other, place,
                                           size if is_gap else 0.0))
        if reached is None:
            raise NoRoad("the road of this name is not connected between its ends")
        path, holes, place = [], 0.0, reached[1]
        while place is not None:
            path.append(place)
            place, hole = before[place]
            holes += hole
        return path[::-1], holes

    def connected(self, places):
        """All places of the net that one gets to from these."""
        seen, queue = set(places), list(places)
        while queue:
            for other, _, _ in self.edges.get(queue.pop(), ()):
                if other not in seen:
                    seen.add(other)
                    queue.append(other)
        return seen


class Track(object):
    """The road between both ends as one line."""

    def __init__(self, points):
        self.points = points
        self.grid = Grid()
        self.at = [0.0]
        for index, (a, b) in enumerate(zip(points, points[1:])):
            self.at.append(self.at[-1] + metres(a, b))
            self.grid.add(a, b, index)

    def has_beside(self, place, heading):
        """True when the line runs beside this place, in the same or in the opposite direction, and does not end
        before it."""
        best = None
        for a, b, index in self.grid.around(place):
            distance, share = nearest_on(a, b, place)
            if best is None or distance < best[0]:
                best = distance, index, share
        if best is None or best[0] > BESIDE_M:
            return False
        _, index, share = best
        a, b = self.points[index], self.points[index + 1]
        x, y = direction(a, b)
        if abs(x * heading[0] + y * heading[1]) < ALONG_COS:
            return False
        for is_end, end, sign in ((index == 0 and share <= 0.0, a, -1.0),
                                  (index == len(self.points) - 2 and share >= 1.0, b, 1.0)):
            if is_end:
                east, north = (place[1] - end[1]) * math.cos(math.radians(end[0] * 1e-5)) * M, (place[0] - end[0]) * M
                if sign * (east * x + north * y) > 0.5:
                    return False
        return True

    def runs_on(self, road):
        """The parts [(from metre, to metre)] of a road that run beside this line."""
        def is_beside(index, share):
            a, b = road.points[index], road.points[index + 1]
            return self.has_beside(between(a, b, share), direction(a, b))

        def edge(outside, inside):
            """The metre where the line begins or ends, between two spots that follow each other."""
            index = min(outside[1], inside[1])
            size = road.at[index + 1] - road.at[index]
            far, near = outside[0], inside[0]
            for _ in range(8):
                middle = (far + near) / 2.0
                if is_beside(index, (middle - road.at[index]) / size if size else 0.0):
                    near = middle
                else:
                    far = middle
            return near

        runs, last, was_beside = [], None, False
        for spot in road.pieces(STEP_M):
            now = is_beside(spot[1], spot[2])
            if now and not was_beside:
                runs.append([spot[0] if last is None else edge(last, spot), spot[0]])
            elif now:
                runs[-1][1] = spot[0]
            elif was_beside:
                runs[-1][1] = edge(spot, last)
            last, was_beside = spot, now
        joined = []
        for start, end in runs:
            if joined and start - joined[-1][1] <= CLOSE_M:
                joined[-1][1] = end
            else:
                joined.append([start, end])
        return [(start, end) for start, end in joined
                if end - start >= MIN_PIECE_M or end - start >= 0.9 * road.length > 0.0]


def lanes_of(roads):
    """{way id: "cars" or "motorbikes"} where two lines run in one direction: the outer one is for the motorbikes.

    Of three lines side by side only the outermost one is theirs. "beside" is a line for both directions that runs
    beside the lines for one direction: it leads to the houses or turns around below a bridge.
    """
    grid = Grid()
    for road in roads:
        if road.oneway:
            for a, b in zip(road.points, road.points[1:]):
                grid.add(a, b, road.way_id)
    found = {}
    for road in roads:
        parts = max(1, int(round(road.length / OUTER_STEP_M)))
        left = right = 0
        for part in range(parts):
            metre = road.length * (part + 0.5) / parts
            index = next(i for i in range(len(road.points) - 1) if metre <= road.at[i + 1])
            a, b = road.points[index], road.points[index + 1]
            place = between(a, b, (metre - road.at[index]) / ((road.at[index + 1] - road.at[index]) or 1.0))
            x, y = direction(a, b)
            shrink = math.cos(math.radians(place[0] * 1e-5)) * M
            sides = set()
            for start, end, way_id in grid.around(place):
                if way_id == road.way_id:
                    continue
                sx, sy = (start[1] - place[1]) * shrink, (start[0] - place[0]) * M
                ex, ey = (end[1] - start[1]) * shrink, (end[0] - start[0]) * M
                along = ex * x + ey * y
                if abs(along) < OUTER_COS * math.hypot(ex, ey) or not along or road.oneway and along < 0.0:
                    continue
                share = -(sx * x + sy * y) / along
                if -0.02 <= share <= 1.02:
                    side = -(sx + share * ex) * y + (sy + share * ey) * x
                    if OUTER_MIN_M <= abs(side) <= (OUTER_MAX_M if road.oneway else BESIDE_M):
                        sides.add(side > 0.0 if road.oneway else True)
            left += True in sides
            right += False in sides
        if not road.oneway:
            if 2 * left >= parts:
                found[road.way_id] = "beside"
        elif 2 * right >= parts:
            found[road.way_id] = "cars"
        elif 2 * left >= parts:
            found[road.way_id] = "motorbikes"
    return found


def roads_of(row, index):
    """[(road, from metre, to metre, vehicles)] for a row, and the metres of the road. Raises NoRoad."""
    known = {}
    for key in row.keys:
        for road in index.get(key, ()):
            if not road.is_frontage or row.is_frontage:
                known[road.way_id] = road
    lats, lons = [end[0] for end in row.ends], [end[1] for end in row.ends]
    size = metres(row.ends[0], row.ends[-1])
    if size > MAX_ROW_M:
        raise NoRoad("its ends are %.0f km apart" % (size / 1000.0))
    # The road may swing out between its ends. A whole road may go as far as a row may.
    wide = (size / 2.0 + 3000.0 if len(row.ends) == 2 else MAX_ROW_M) / M
    roads = [road for road in known.values()
             if any(min(lats) - wide <= p[0] <= max(lats) + wide and min(lons) - wide <= p[1] <= max(lons) + wide
                    for p in (road.points[0], road.points[-1]))]
    if not roads:
        raise NoRoad("no road of this name there")
    roads.sort(key=lambda road: road.way_id)
    net = Net(roads, row.ends, GAP_M if len(row.ends) == 2 else WHOLE_GAP_M)
    if len(row.ends) == 2:
        path, holes = net.path()
        if len(path) < 2:
            raise NoRoad("both ends lie at the same place of the road")
        track = Track(path)
        length = track.at[-1]
        if holes > MAX_HOLES * length:
            raise NoRoad("%.1f of %.1f km between its ends have no road of this name"
                         % (holes / 1000.0, length / 1000.0))
        parts = [(road, start, end) for road in roads for start, end in track.runs_on(road)]
    else:
        near = sorted(net.starts[0], key=lambda item: item[0])
        if not near:
            raise NoRoad("no road of this name within %d m of its place" % END_REACH_M)
        places = net.connected([place for distance, place, _ in near if distance <= near[0][0] + JOIN_M])
        parts = [(road, 0.0, road.length) for road in roads if road.points[0] in places]
    lanes = lanes_of([road for road, _, _ in parts])
    if not row.is_frontage:
        parts = [part for part in parts if lanes.get(part[0].way_id) != "beside"]
    if len(row.ends) == 1:
        # A road with a line for each direction is as long as one of them.
        length = sum(road.length * (0.5 if road.oneway else 1.0) for road, _, _ in parts
                     if lanes.get(road.way_id) != "motorbikes")
    if length > MAX_ROW_M:
        raise NoRoad("the road is %.0f km long" % (length / 1000.0))
    found = []
    for road, start, end in parts:
        mine = lanes.get(road.way_id)
        # What the list says of cars in the outer lane is not for the middle of a road that is drawn as one line.
        vehicles = VEHICLES if row.lanes == "all" or mine == row.lanes else (row.lanes,) if mine is None else ()
        vehicles = [vehicle for vehicle in vehicles if vehicle in row.number]
        if vehicles:
            found.append((road, start, end, vehicles))
    if not found:
        raise NoRoad("no road of this name between its ends has these lanes")
    return found, length


# --------------------------------------------------------------------------
# All rows together
# --------------------------------------------------------------------------

def merged(road, cars, motorbikes):
    """(cars, motorbikes, not for motorbikes) as a W line has them, with these published numbers (0 for none)."""
    speed = cars or road.number_of_the_map("cars")
    moto = motorbikes or road.number_of_the_map("motorbikes")
    if not motorbikes and not road.limits[1] and speed:
        moto = min(moto, speed)  # one number of the map for all vehicles, and the order has lowered it for cars
    if moto >= TWO_WAY_KMH and not road.oneway and moto != speed:
        moto = 0                 # see limits_of() in build_vn_pack.py: such a number is one for all vehicles
    if not moto:
        return speed, 0, True
    return (speed, 0, False) if moto == speed else (speed, moto, False)


class Published(object):
    """What the table adds to the roads of the map."""

    def __init__(self, rows, today):
        self.rows = rows
        self.today = today
        self.wanted = set(key for row in rows for key in row.keys)
        self.pieces = {}         # way id: [(from metre, to metre, limits of the piece)] for the whole way
        self.left_out = []
        self.found = 0
        self.report = {"rows": len(rows)}

    def names_one(self, tags):
        """True for a road of the map that has the name of a row."""
        return not self.wanted.isdisjoint(keys_of(tags))

    def lay_on(self, roads_with_keys):
        """Finds the road of every row. Takes [(road, keys)]."""
        index = {}
        for road, keys in roads_with_keys:
            for key in keys & self.wanted:
                index.setdefault(key, []).append(road)
        parts = {}               # way id: (road, [(from, to, row, metres of the row, vehicles)])
        by_row = {}
        asked = 0
        for row in self.rows:
            problem = row.bad_number()
            if problem is None and row.until and row.until < self.today[:len(row.until)]:
                problem = "it was valid until %s" % row.until
            if problem is None:
                asked += 1
                try:
                    found, length = roads_of(row, index)
                except NoRoad as reason:
                    problem = str(reason)
            if problem is not None:
                self.left_out.append("%s: %s" % (row.title, problem))
                continue
            self.found += 1
            by_row[row.source] = {"road": row.names[0], "stretch": row.stretch, "km": round(length / 1000.0, 2),
                                  "new_km_cars": 0.0, "new_km_motorbikes": 0.0, "lower_km_cars": 0.0,
                                  "lower_km_motorbikes": 0.0, "agree_km": 0.0, "differ_km": 0.0}
            for road, start, end, vehicles in found:
                parts.setdefault(road.way_id, (road, []))[1].append((start, end, row, length, vehicles))
        self.compared = {"by_list": {}, "by_year": {}}
        self.differ, self.raises, self.held = {}, {}, {}
        for way_id in sorted(parts):
            self._cut_up(way_id, parts[way_id][0], parts[way_id][1], by_row)
        self.report.update({
            "rows_asked": asked, "rows_with_a_road": self.found, "left_out": self.left_out,
            "compared_with_the_map": self.compared, "differ_from_the_map": self._told(self.differ),
            "refused_to_raise": self._told(self.raises), "held_by_a_newer_check": self._told(self.held),
            "doubtful": self._doubtful(by_row),
            "ways_with_a_new_number": len(self.pieces), "by_row": by_row})
        for counts in list(self.compared["by_list"].values()) + list(self.compared["by_year"].values()):
            for vehicle in counts:
                counts[vehicle] = [round(value / 1000.0, 2) for value in counts[vehicle]]
        for row in by_row.values():
            for key in [key for key in row if key.endswith("_km") or "_km_" in key]:
                row[key] = round(row[key], 2)

    def _cut_up(self, way_id, road, parts, by_row):
        """Cuts a way where a row begins or ends, and gives every piece its numbers."""
        marks = sorted(set([0.0, road.length] + [metre for part in parts for metre in part[:2]]))
        # Less than a metre is an edge that was found twice.
        marks = [mark for index, mark in enumerate(marks) if index == 0 or mark - marks[index - 1] >= 1.0]
        marks[-1] = road.length
        pieces, is_new = [], False
        for start, end in zip(marks, marks[1:]):
            middle = (start + end) / 2.0
            numbers = {"cars": 0, "motorbikes": 0}
            for vehicle in VEHICLES:
                # The newer row counts, of the same day the one for the shorter stretch: it is the exception.
                rows = sorted(((row.since, -length, row.source, row) for a, b, row, length, vehicles in parts
                               if a <= middle <= b and vehicle in vehicles), key=lambda item: item[:3])
                mine = road.number_of_the_map(vehicle)
                piece = end - start, cut(road.points, start, end)
                for _, _, _, row in rows:
                    if mine:
                        self._compare(row, vehicle, mine, piece)
                        by_row[row.source]["agree_km" if mine == row.number[vehicle] else "differ_km"] += (
                            piece[0] / 1000.0)
                if rows and not (vehicle == "motorbikes" and road.closed):
                    numbers[vehicle] = self._chosen(rows[-1][3], vehicle, mine, road, piece, by_row)
            limits = road.limits
            if any(numbers.values()):
                limits = merged(road, numbers["cars"], numbers["motorbikes"])
                is_new = is_new or limits != road.limits
            if pieces and pieces[-1][2] == limits:
                pieces[-1] = pieces[-1][0], end, limits
            else:
                pieces.append((start, end, limits))
        if is_new:
            self.pieces[way_id] = pieces

    def _chosen(self, row, vehicle, mine, road, piece, by_row):
        """The number of the row, or 0 where the map keeps its own."""
        number = row.number[vehicle]
        if mine:
            if not row.wins or number == mine:
                return 0
            if number > mine:
                self._tell(self.raises, row, vehicle, mine, piece)
                return 0
            if road.is_checked_after(row.since):
                self._tell(self.held, row, vehicle, mine, piece)
                return 0
        by_row[row.source][("lower_km_" if mine else "new_km_") + vehicle] += piece[0] / 1000.0
        return number

    def _compare(self, row, vehicle, mine, piece):
        agrees = mine == row.number[vehicle]
        for group, key in (("by_list", row.source.split("/")[0]), ("by_year", row.since[:4])):
            counts = self.compared[group].setdefault(key, {})
            counts.setdefault(vehicle, [0.0, 0.0])[0 if agrees else 1] += piece[0]
        if not agrees:
            self._tell(self.differ, row, vehicle, mine, piece)

    @staticmethod
    def _tell(where, row, vehicle, mine, piece):
        """Adds a piece of a road to a list of the report, with the place where one can look at it."""
        size, points = piece
        if points:
            what = "%s, %s, %s: published %d, map %d" % (row.source, row.names[0], vehicle, row.number[vehicle], mine)
            known = where.get(what, (0.0, points[len(points) // 2]))
            where[what] = known[0] + size, known[1]

    @staticmethod
    def _told(where):
        return ["%s: %.5f, %.5f, %.2f km" % (what, at[0] * 1e-5, at[1] * 1e-5, size / 1000.0)
                for what, (size, at) in sorted(where.items(), key=lambda item: (-item[1][0], item[0]))]

    def _doubtful(self, by_row):
        """The rows that the map contradicts and that do not win: one of the two is wrong or old."""
        lines = []
        for row in self.rows:
            counts = by_row.get(row.source)
            if counts and not row.wins:
                both = counts["agree_km"] + counts["differ_km"]
                if counts["agree_km"] < MIN_AGREE * both:
                    lines.append("%s: %.1f of %.1f km agree with the map" % (row.title, counts["agree_km"], both))
        return lines

    def problem(self):
        """A pack without the published numbers looks sound. So say when most of the rows have lost their road."""
        asked = self.report["rows_asked"]
        if asked >= MIN_ROWS and self.found < MIN_FOUND * asked:
            return ("only %d of %d published limits found their road. Does the input hold all big roads, also those "
                    "without a limit?" % (self.found, asked))
        return None
