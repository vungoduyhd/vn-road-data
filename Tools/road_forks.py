#!/usr/bin/env python3
"""Find the places where a road parts into a way up onto a bridge and a way that stays on the ground.

A rider who goes on nearly straight there can go wrong: the steel overpass over
the crossing, the street beside the ramp of a bridge over a canal, the lane
beside the mouth of a tunnel. A plain crossing is no such place.

    python road_forks.py <road_base.txt> <vn.wnforks>

road_base.txt comes from road_base.py. The lines of the result:

    WNFORKS 1
    H <key> <value>
    F <kind> <lat5> <lon5> <heading> <meters> <flags> <name or ->\\t<polyline up>\\t<polyline that stays>\\t<length>

kind     0 overpass over a crossing, a street or a railway, 1 bridge over water
         and every bridge that does not say what it crosses,
         2 underpass or tunnel (the first line is the way into it),
         3 elevated road for a long way
heading  direction of travel just before the two part, 0 to 359
meters   from there to the first metre of the bridge or to the mouth of the tunnel
flags    1 motorbikes may not go up, 2 motorbikes may not use the other way,
         4 the name is the one of the street and not of the bridge,
         8 the way that stays is only a small street beside a larger road: who
         goes on over the bridge there needs no word, who leaves does
length   of the bridge or the tunnel in metres: a turn above it is not possible

How it is found
---------------
From the first metre of every bridge and every tunnel the roads are walked back
against the traffic, straight on only, for up to REACH_M. Wherever a second way
leaves on that walk in nearly the same direction, that way is followed too. It
counts when it is still beside the first one where the bridge begins, is no
bridge itself and has not come back to the first one before.
"""

import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_vn_pack as pack  # noqa: E402
import road_base as base  # noqa: E402

FORMAT = 1
M = math.radians(1e-5) * pack.EARTH_RADIUS_M      # metres per 1e-5 degrees of latitude

OVERPASS, WATER, TUNNEL, ELEVATED = 0, 1, 2, 3
NO_MOTORBIKES_UP, NO_MOTORBIKES_BELOW, NAME_OF_STREET, SIDE_STREET = 1, 2, 4, 8
ONE_LINE = 16                    # the maker of the routes draws one line for both ways. Set by hand, not by this program

REACH_M = 550.0                  # so far before the bridge the two ways may part: the ramps of the long tunnels need it
LINE_M = 500.0                   # length of the two lines in the file
BEYOND_M = 60.0                  # but both go on so far behind the far end of the bridge: a route may turn off below it
LINE_MAX_M = 1000.0
CHORD_M = 30.0                   # a direction is taken over that length: the first metres of a ramp are drawn at any angle
TURN_MAX = 48.0                  # a way that leaves at a larger angle is a turn, and nobody takes it by mistake
APART_MAX = 50.0                 # between the two ways
BEND_MAX = 70.0                  # of the whole way from the fork to the bridge: the loop of a cloverleaf is no "straight on"
CLOSE_M = 60.0                   # so far from the ramp the other way still counts as beside it
SURE_M = 80.0                    # a fork right at the bridge is judged on at least that length
NATURAL_MAX = 60.0               # where nothing goes on straighter than this a way ends
CONNECTOR_M = 45.0               # a piece that short between two lines side by side is a change of lanes, drawn at any angle
CONNECTOR_MAX = 80.0
CROSSING_M = 20.0                # the middle road of a wide street is often tied to its sides only by the streets that cross
CROSSING_MAX = 115.0
TUNNEL_MIN_M = 40.0              # the road beneath a footbridge or a building is no tunnel, unless it is called one
DITCH_M = 20.0                   # a shorter bridge without a name of its own is a road over a ditch, nobody sees a bridge there
OVERPASS_MAX_M = 200.0           # a longer bridge without a name may cross a river together with the road on its bank
CROSSED_CLASS = 3                # secondary roads and larger ones: the small ones run along every canal
ELEVATED_M = 900.0               # a nameless bridge from this length on is an elevated road
SHORT_M = 60.0                   # a bridge over a canal just before the overpass, with the way below on a bridge beside it
EXIT_M = 350.0                   # a lane that leaves so close to an overpass is the way not to take it, wherever it leads
CELL = 1000                      # 0.01 degrees, for leaving out what is far from every bridge

MOTORWAY = frozenset((0, 7))
SMALL = frozenset((5, 6, 12, 13))


class Way(object):
    """One way of the map."""

    __slots__ = ("id", "cls", "oneway", "lanes", "flags", "points", "name", "ref", "bridge")

    def __init__(self, way_id, cls, oneway, lanes, flags, points, name="", ref=""):
        self.id = way_id
        self.cls = cls
        self.oneway = oneway
        self.lanes = lanes
        self.flags = flags
        self.points = points
        self.name = name
        self.ref = ref
        self.bridge = ""         # the name of the bridge where the map has one beside the name of the street

    @property
    def high(self):
        return self.flags & (base.F_BRIDGE | base.F_TUNNEL)

    @property
    def closed(self):
        return bool(self.flags & base.F_NO_MOTORBIKES) or self.cls in MOTORWAY


def read_ways(lines):
    """(values of the head, all ways)"""
    head, ways, bridges = {}, [], {}
    for line in lines:
        if line[:1] == "B":
            text, name, ref = line.rstrip("\n").split("\t")[:3]
            fields = text.split(" ", 8)
            points = pack.polyline_decode(fields[8])
            if len(points) >= 2:
                ways.append(Way(int(fields[1]), int(fields[2]), int(fields[3]), int(fields[4]), int(fields[7]), points, name, ref))
        elif line[:1] == "H":
            _, key, value = line.rstrip("\n").split(" ", 2)
            head[key] = value
        elif line[:1] == "K":
            text, name = line.rstrip("\n").split("\t")
            if bridge_name(name):
                bridges[int(text.split(" ")[1])] = name
    for way in ways:
        way.bridge = bridges.get(way.id, "")
    return head, ways


def near_bridges(ways):
    """The ways that come within about a kilometre of a bridge or a tunnel."""
    wanted = set()
    for way in ways:
        if way.high:
            for lat, lon in (way.points[0], way.points[-1]):
                row, column = lat // CELL, lon // CELL
                wanted.update((r, c) for r in (row - 1, row, row + 1) for c in (column - 1, column, column + 1))
    return [way for way in ways if any((lat // CELL, lon // CELL) in wanted for lat, lon in way.points)]


def metres(a, b):
    """Quick and good to a millimetre over the length of a street."""
    return math.hypot((b[0] - a[0]) * M, (b[1] - a[1]) * M * math.cos(math.radians(a[0] * 1e-5)))


def heading(a, b):
    """Direction from a to b in degrees, 0 is north and 90 is east."""
    return math.degrees(math.atan2((b[1] - a[1]) * math.cos(math.radians(a[0] * 1e-5)), b[0] - a[0])) % 360.0


def turn(first, second):
    """Degrees from one direction to another one, to the right positive."""
    return (second - first + 180.0) % 360.0 - 180.0


def length_of(way):
    return sum(metres(a, b) for a, b in zip(way.points, way.points[1:]))


def distance_to_line(point, line):
    return min(pack.meters_to_segment(point, a, b) for a, b in zip(line, line[1:]))


class Net(object):
    """The ways put together where they meet. An edge is (way, index of the point it starts from, +1 or -1)."""

    def __init__(self, ways):
        self.ways = ways
        ends = set()
        seen = set()
        for way in ways:
            ends.add(way.points[0])
            ends.add(way.points[-1])
        shared = set()
        for way in ways:
            for point in set(way.points):
                if point in seen:
                    shared.add(point)
                else:
                    seen.add(point)
        del seen
        shared |= ends
        self.at = {}
        for number, way in enumerate(ways):
            for index, point in enumerate(way.points):
                if point in shared:
                    self.at.setdefault(point, []).append((number, index))

    def leaving(self, point):
        """The edges a rider may take from a point."""
        found = []
        for number, index in self.at.get(point, ()):
            way = self.ways[number]
            if index < len(way.points) - 1:
                found.append((number, index, 1))
            if index > 0 and not way.oneway:
                found.append((number, index, -1))
        return found

    def arriving(self, point):
        """(way, index of this point, direction of travel) of everything that comes to a point."""
        found = []
        for number, index in self.at.get(point, ()):
            way = self.ways[number]
            if index > 0:
                found.append((number, index, 1))
            if index < len(way.points) - 1 and not way.oneway:
                found.append((number, index, -1))
        return found

    def ahead(self, edge, length=CHORD_M):
        """The direction of an edge, taken over some metres so that the drawing of the first ones does not matter."""
        number, index, step = edge
        points = self.ways[number].points
        start = place = points[index]
        done = 0.0
        while True:
            following = index + step
            if not 0 <= following < len(points):
                # A short piece between two others: go on with what is straightest there.
                before = heading(points[index - step], points[index])
                best = None
                for other in self.leaving(points[index]):
                    if other[0] == number:
                        continue
                    line = self.ways[other[0]].points
                    bend = abs(turn(before, heading(line[other[1]], line[other[1] + other[2]])))
                    if bend < 50.0 and (best is None or bend < best[0]):
                        best = (bend, other)
                if best is None or done > length / 2.0:
                    break
                number, index, step = best[1]
                points = self.ways[number].points
                continue
            size = metres(points[index], points[following])
            if done + size >= length:
                share = (length - done) / size
                a, b = points[index], points[following]
                place = (a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share)
                break
            done += size
            index = following
            place = points[index]
        if place == start:
            place = points[index]
        return heading(start, place)

    def behind(self, arrival, length=CHORD_M):
        """The direction of travel over the last metres before a point."""
        number, index, step = arrival
        points = self.ways[number].points
        end = place = points[index]
        done = 0.0
        while True:
            before = index - step
            if not 0 <= before < len(points):
                # Some ways are a metre long: their direction says nothing, so go on with what leads straight into it.
                after = heading(points[index], points[index + step])
                best = None
                for other in self.arriving(points[index]):
                    if other[0] == number:
                        continue
                    line = self.ways[other[0]].points
                    bend = abs(turn(heading(line[other[1] - other[2]], line[other[1]]), after))
                    if bend < 50.0 and (best is None or bend < best[0]):
                        best = (bend, other)
                if best is None or done > length / 2.0:
                    break
                number, index, step = best[1]
                points = self.ways[number].points
                continue
            size = metres(points[index], points[before])
            if size and done + size >= length:
                share = (length - done) / size
                a, b = points[index], points[before]
                place = (a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share)
                break
            done += size
            index = before
            place = points[index]
        return heading(place, end)

    def follow(self, edge, length, taken=()):
        """(points, metres at them, way of each piece) of the way that goes on most naturally.

        taken: edges to take first, where the way is already known.
        """
        taken = dict((self.ways[number].points[index], (number, index, step)) for number, index, step in taken)
        number, index, step = edge
        points = [self.ways[number].points[index]]
        at = [0.0]
        used = []
        visited = {points[0]}
        while at[-1] < length:
            way = self.ways[number]
            following = index + step
            if not 0 <= following < len(way.points):
                break
            place = way.points[following]
            size = metres(points[-1], place)
            if place in visited:
                break
            visited.add(place)
            points.append(place)
            at.append(at[-1] + size)
            used.append(number)
            index = following
            if place in taken:
                number, index, step = taken[place]
            elif place in self.at:
                best = None
                before = self.behind((number, index, step), 20.0)
                for other in self.leaving(place):
                    if other[0] == number and other[1] == index and other[2] == -step:
                        continue
                    road = self.ways[other[0]]
                    bend = abs(turn(before, self.ahead(other, 20.0)))
                    if bend > NATURAL_MAX:
                        continue
                    if other[0] == number or (road.name and road.name == way.name):
                        bend -= 20.0
                    if road.cls % 7 == way.cls % 7:
                        bend -= 5.0
                    if best is None or bend < best[0]:
                        best = (bend, other)
                if best is None:
                    break
                number, index, step = best[1]
        return points, at, used


def cut(points, at, length):
    """The first metres of a line."""
    if at[-1] <= length:
        return points
    found = [points[0]]
    for index in range(1, len(points)):
        if at[index] >= length:
            share = (length - at[index - 1]) / (at[index] - at[index - 1])
            a, b = points[index - 1], points[index]
            place = (int(round(a[0] + (b[0] - a[0]) * share)), int(round(a[1] + (b[1] - a[1]) * share)))
            if place != found[-1]:
                found.append(place)
            break
        found.append(points[index])
    return found


def place_at(points, at, metre):
    """The place some metres along a line."""
    if metre >= at[-1]:
        return points[-1]
    for index in range(1, len(points)):
        if at[index] >= metre:
            size = at[index] - at[index - 1]
            share = (metre - at[index - 1]) / size if size else 0.0
            a, b = points[index - 1], points[index]
            return a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share
    return points[-1]


def bridge_name(name):
    """True for the name of a bridge or a tunnel, not of a street."""
    return name.lower().startswith(("cầu ", "hầm "))


class Fork(object):
    """One place where the two ways part."""

    __slots__ = ("kind", "point", "heading", "meters", "flags", "name", "up", "stay", "up_way", "stay_way", "in_way",
                 "run", "bridge", "angle", "apart")

    def key(self):
        return (self.point, self.up[:2], self.stay[:2])

    def line(self):
        return "F %d %d %d %d %d %d %s\t%s\t%s" % (
            self.kind, self.point[0], self.point[1], int(round(self.heading)) % 360, int(round(self.meters)), self.flags,
            self.name or "-", pack.polyline_encode(self.up), pack.polyline_encode(self.stay)) + "\t%d" % int(round(self.run))


class Finder(object):

    def __init__(self, ways):
        self.ways = ways
        self.net = Net(ways)
        self.crossed = None
        self.counts = {}

    def note(self, key):
        self.counts[key] = self.counts.get(key, 0) + 1

    def find(self):
        """All forks, each place and pair of ways once."""
        found = {}
        for number, way in enumerate(self.ways):
            if not way.high:
                continue
            for step in ((1,) if way.oneway else (1, -1)):
                index = 0 if step == 1 else len(way.points) - 1
                for fork in self.before((number, index, step)):
                    old = found.get((fork.point, fork.up[1]))
                    # From one place one way up is enough: the nearer bridge, and the way below that goes on straighter.
                    if old is None or (fork.meters, fork.angle) < (old.meters, old.angle):
                        found[(fork.point, fork.up[1])] = fork
        return sorted(found.values(), key=lambda fork: (fork.point, fork.heading, fork.up, fork.stay))

    def before(self, first):
        """Walk back from the first metre of a bridge and yield the forks on the way."""
        ways, net = self.ways, self.net
        sort = ways[first[0]].high
        goal = ways[first[0]].points[first[1]]
        first_heading = net.ahead(first)
        stack = [(goal, first, 0.0, (first,), None)]
        seen = {goal}
        while stack:
            point, edge, done, trail, aim = stack.pop()
            out = net.ahead(edge) if aim is None else aim
            if abs(turn(out, first_heading)) > BEND_MAX:
                continue
            arrivals = []
            for arrival in net.arriving(point):
                if arrival[0] == edge[0] and arrival[1] == edge[1] and arrival[2] == -edge[2]:
                    continue
                into = net.behind(arrival)
                bend = abs(turn(into, out))
                if bend > (CROSSING_MAX if aim is None else TURN_MAX):
                    continue
                same = ways[arrival[0]].name == ways[edge[0]].name and ways[edge[0]].name != ""
                arrivals.append((bend - (10.0 if same or arrival[0] == edge[0] else 0.0), arrival, into))
            arrivals.sort()
            if arrivals and abs(turn(arrivals[0][2], out)) <= TURN_MAX and not ways[arrivals[0][1][0]].high & sort:
                fork = self.fork(point, edge, arrivals[0][1], arrivals[0][2], out, done, trail, first)
                if fork is not None:
                    yield fork
            for _, arrival, into in arrivals[:4]:
                number, index, step = arrival
                way = ways[number]
                if way.high & sort and (not done or length_of(way) > SHORT_M):
                    continue
                length = done
                while 0 <= index - step < len(way.points):
                    length += metres(way.points[index], way.points[index - step])
                    index -= step
                    if way.points[index] in net.at:
                        break
                place = way.points[index]
                if length > REACH_M or place in seen or place == point:
                    continue
                # Behind a piece from one line to the one beside it the rider goes on in the direction he had before.
                aim = None
                bend = abs(turn(into, out))
                if bend > TURN_MAX:
                    if length - done > (CONNECTOR_M if bend <= CONNECTOR_MAX else CROSSING_M):
                        continue
                    aim = out
                seen.add(place)
                stack.append((place, (number, index, step), length, ((number, index, step),) + trail, aim))

    def fork(self, point, edge, arrival, into, out, done, trail, first):
        """The fork at one point of the walk, or None."""
        ways, net = self.ways, self.net
        arriving = ways[arrival[0]]
        if arriving.cls in MOTORWAY:
            return None          # the exit of an expressway, with signs and words of its own
        sort = ways[first[0]].high
        best = None
        up = None
        for other in net.leaving(point):
            if other == edge or (other[0] == arrival[0] and other[1] == arrival[1] and other[2] == -arrival[2]):
                continue
            direction = net.ahead(other)
            if abs(turn(into, direction)) > TURN_MAX or abs(turn(out, direction)) > APART_MAX:
                continue
            canal = any(ways[number].high & sort for number, _, _ in trail[:-1])
            if ways[other[0]].high & sort and not canal:
                self.note("both ways are bridges")
                continue
            if up is None:
                up = net.follow(edge, LINE_MAX_M, trail)
                if up[1][-1] < done:
                    return None  # the drawing runs over itself: nothing to go by
            stay = net.follow(other, LINE_MAX_M)
            leaves = (done <= EXIT_M and ways[other[0]].cls not in SMALL and abs(turn(into, net.ahead(first))) <= TURN_MAX
                      and "vượt" in (ways[first[0]].bridge or ways[first[0]].name).lower())
            reason = self.no_choice(up, stay, done, sort, abs(turn(out, direction)), canal, leaves)
            if reason:
                self.note(reason)
                continue
            rank = abs(turn(into, direction)) + (15.0 if ways[other[0]].cls in SMALL else 0.0)
            if best is None or rank < best[0]:
                best = (rank, other, direction, stay)
        if best is None:
            return None
        _, other, direction, stay = best
        fork = Fork()
        fork.point = point
        fork.heading = into
        fork.meters = done
        fork.in_way, fork.up_way, fork.stay_way = arriving, ways[edge[0]], ways[other[0]]
        fork.angle = abs(turn(into, direction))
        fork.apart = turn(out, direction)
        fork.bridge = first
        self.describe(fork, first, trail, done, stay)
        length = max(LINE_M, min(LINE_MAX_M, done + fork.run + BEYOND_M))
        fork.up = cut(up[0], up[1], length)
        fork.stay = cut(stay[0], stay[1], length)
        return fork

    def no_choice(self, up, stay, done, sort, apart, canal=False, leaves=False):
        """Why the second way is no way that stays below, or an empty text.

        canal: both cross a canal first, on bridges side by side. leaves: beside the ramp of an overpass the second way
        may lead anywhere, it need not go on below.
        """
        ways = self.ways
        need = SURE_M if leaves else max(SURE_M, done + 20.0)
        points, at, used = stay
        if at[-1] < min(need, max(40.0, 0.7 * done)):
            return "the other way ends"
        for index, number in enumerate(used):
            if at[index] < done + 30.0 and ways[number].high & sort and not (canal and at[index + 1] <= done - 10.0):
                return "the other way is a bridge too"
        before = set(place for place, metre in zip(up[0][1:], up[1][1:]) if metre <= done + 1.0)
        if any(place in before for place, metre in zip(points[1:], at[1:]) if metre <= done + 50.0):
            return "the two meet before the bridge"
        close = CLOSE_M if apart <= 35.0 else 40.0
        metre = 20.0
        while metre <= min(need, at[-1]):
            if distance_to_line(place_at(points, at, metre), up[0]) > close:
                return "the other way goes away"
            metre += 20.0
        return ""

    def describe(self, fork, first, trail, done, stay):
        """Kind, name and flags."""
        ways = self.ways
        sort = ways[first[0]].high
        points, at, used = self.net.follow(first, 4000.0)
        run = 0.0
        over = []
        for index, number in enumerate(used):
            if ways[number].high & sort:
                run = at[index + 1]
                over.append(number)
            elif at[index + 1] - run > 40.0:
                break
        fork.run = run
        names = [ways[number].bridge or ways[number].name for number in over] + [ways[number].name for number, _, _ in reversed(trail[:-1])]
        own = [name for name in names if bridge_name(name)]
        fork.name = own[0] if own else next((name for name in names if name), "")
        words = fork.name.lower()
        if sort & base.F_TUNNEL:
            fork.kind = TUNNEL
        elif own and "vượt" in words:
            fork.kind = OVERPASS
        elif "trên cao" in " ".join(names).lower() or (not own and run >= ELEVATED_M):
            fork.kind = ELEVATED
        elif own:
            fork.kind = WATER
        else:
            fork.kind = OVERPASS if run <= OVERPASS_MAX_M and self.over_road(points, at, run) else WATER
        fork.flags = 0
        if any(ways[number].closed for number in over) or any(ways[number].closed for number, _, _ in trail):
            fork.flags |= NO_MOTORBIKES_UP
        if any(ways[number].closed for index, number in enumerate(stay[2]) if stay[1][index] <= done + 30.0):
            fork.flags |= NO_MOTORBIKES_BELOW
        if fork.name and not own:
            fork.flags |= NAME_OF_STREET
        if rank_of(fork.stay_way) >= rank_of(fork.in_way) + 2 and rank_of(fork.up_way) <= rank_of(fork.in_way):
            fork.flags |= SIDE_STREET

    def over_road(self, points, at, run):
        """True when a larger road runs beneath the middle of the bridge."""
        if self.crossed is None:
            self.crossed = {}
            for way in self.ways:
                if way.high or rank_of(way) > CROSSED_CLASS:
                    continue
                for a, b in zip(way.points, way.points[1:]):
                    for cell in cells_of(a, b):
                        self.crossed.setdefault(cell, []).append((a, b))
        for index, (a, b) in enumerate(zip(points, points[1:])):
            if at[index] >= run:
                break
            for c, d in set(piece for cell in cells_of(a, b) for piece in self.crossed.get(cell, ())):
                share = crossing(a, b, c, d)
                if share is not None and 0.35 * run <= at[index] + share * (at[index + 1] - at[index]) <= 0.65 * run:
                    return True
        return False


def cells_of(a, b):
    """The cells of about 200 m that a piece of a road may touch."""
    return [(row, column) for row in range(min(a[0], b[0]) // 200, max(a[0], b[0]) // 200 + 1)
            for column in range(min(a[1], b[1]) // 200, max(a[1], b[1]) // 200 + 1)]


def rank_of(way):
    """Position of a road among its like, a ramp counts as the road it belongs to."""
    return way.cls - 7 if 7 <= way.cls <= 11 else min(way.cls, 6)


def crossing(a, b, c, d):
    """Where on a-b the piece c-d crosses it, from 0 to 1, or None."""
    rx, ry = b[1] - a[1], b[0] - a[0]
    sx, sy = d[1] - c[1], d[0] - c[0]
    area = rx * sy - ry * sx
    if not area:
        return None
    qx, qy = c[1] - a[1], c[0] - a[0]
    t = (qx * sy - qy * sx) / float(area)
    u = (qx * ry - qy * rx) / float(area)
    return t if 0.0 <= t <= 1.0 and 0.0 < u < 1.0 else None


def worth_a_word(fork):
    """False where nobody rides wrong, or where other words are said."""
    if fork.up_way.cls in SMALL and fork.in_way.cls in SMALL:
        return False
    if fork.kind == TUNNEL and fork.run < TUNNEL_MIN_M and not bridge_name(fork.name):
        return False
    if fork.kind == WATER and fork.run < DITCH_M and not bridge_name(fork.name):
        return False
    # In a roundabout the route counts the exits, and left and right mean nothing there.
    if fork.in_way.flags & base.F_ROUNDABOUT:
        return False
    # The way onto an expressway is told as such. That it has a bridge somewhere is nothing a rider sees.
    return not (fork.up_way.cls in MOTORWAY and fork.kind in (OVERPASS, WATER))


def write_forks(path, forks, timestamp):
    lines = ["WNFORKS %d" % FORMAT, "H region Vietnam", "H osm_timestamp %s" % timestamp,
             "H attribution © OpenStreetMap contributors, ODbL 1.0", "H forks %d" % len(forks)]
    lines += [fork.line() for fork in forks]
    with open(path + ".part", "w", encoding="utf-8", newline="\n") as out:
        out.write("\n".join(lines) + "\n")
    os.replace(path + ".part", path)


def read_forks(path):
    """[(kind, point, heading, meters, flags, name, up, stay, length)] of a file."""
    found = []
    with open(path, encoding="utf-8") as lines:
        if next(lines).strip() != "WNFORKS %d" % FORMAT:
            raise ValueError("another format")
        for line in lines:
            if line[:2] == "F ":
                text, up, stay, length = line.rstrip("\n").split("\t")[:4]
                fields = text.split(" ", 7)
                kind, lat, lon, direction, meters, flags = (int(value) for value in fields[1:7])
                found.append((kind, (lat, lon), direction, meters, flags, "" if fields[7] == "-" else fields[7],
                              pack.polyline_decode(up), pack.polyline_decode(stay), int(length)))
    return found


def main(argv):
    source, target = argv[1:3]
    started = time.monotonic()

    def note(text):
        print("%5.0f s  %s" % (time.monotonic() - started, text), flush=True)

    with open(source, encoding="utf-8") as lines:
        head, ways = read_ways(lines)
    note("%d roads" % len(ways))
    ways = near_bridges(ways)
    note("%d near a bridge or a tunnel" % len(ways))
    finder = Finder(ways)
    note("%d points where roads meet" % len(finder.net.at))
    forks = finder.find()
    note("%d forks" % len(forks))
    forks = [fork for fork in forks if worth_a_word(fork)]
    write_forks(target, forks, head.get("osm_timestamp", "-"))
    note("%d worth a word, %.2f MB" % (len(forks), os.path.getsize(target) / 1e6))
    for key in sorted(finder.counts):
        print("%8d  %s" % (finder.counts[key], key))
    for kind, text in enumerate(("overpass", "bridge over water", "tunnel", "elevated road")):
        print("%8d  %s" % (sum(1 for fork in forks if fork.kind == kind), text))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
