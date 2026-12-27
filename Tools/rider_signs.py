#!/usr/bin/env python3
"""The signs that riders of NaviTap write down while they pass them.

OpenStreetMap has the number on the sign for few roads, and hardly ever the
signs where a built up area begins or ends. A rider who passes such a sign taps
the right one, and when they have said yes to it, it goes to the server of the
app. The server makes one sign out of all reports that mean the same one, and
hands out a list of them, plain text with tabs between the fields:

    # NaviTap signs 2
    kind  kmh  lat5  lon5  heading  vehicle  reports

kind is limit, town (a built up area begins) or townEnd, kmh the number on the
sign, 0 for the other two. vehicle tells for whom riders have read a limit,
motorbike or car. The other two count for all. reports is the number of days on
which somebody has sent this sign.

The server makes this list once a week, at midnight before Monday in Vietnam,
out of all that had come by the end of the Saturday before. So nothing comes in
before its owner had a morning to look at it. What they erase goes at once.
There is no name and no day in the list. Whoever keeps the packs of two weeks
sees which signs are new, but not on which day of the week somebody has passed
them. This makes the S lines of the pack out of it, which the head of
build_vn_pack.py describes.

Strangers have written what is in the list, so nothing is taken on trust:
  * A line with a wrong field is left out, the others count.
  * What is no list at all (a page that says sorry, for example), or has over
    20,000 lines, is not taken. The last one stays then, for up to 14 days.
  * The same goes for a list with more than 1,000 signs that were not in the
    last one, when these are more than three times as many as were new the time
    before: somebody has to look at it first. The log tells what they can do
    then. So an app that sells well may bring more and more of them.
  * While such a list waits, the last one loses what is not in it any more:
    somebody has taken that back, or it was wrong. It must not stay because
    somebody else sends a heap of signs.
  * A sign has to stand within 25 m of a road on which one may ride in the
    direction of the sign, give or take 40 degrees. Of several it belongs to the
    nearest one. An outer lane often lies only 10 m beside the main road, and
    the receiver is off by half of that. So a road that has the number of the
    sign on the map already counts as 8 m nearer, as in the app. And one that
    is closed to motorbikes has a sign for them only where no other road fits:
    the app does not know it when somebody rides one.

Riders tap when they have passed a sign, up to some hundred metres behind it.
So signs that say the same, on one road and in one direction, within 400 m and
with nothing else between them, become one: the one that came on most days, and
of several with as many the one that is met first. The list has no days, so
nobody knows here whether two reports came on different ones: somebody may have
sent the same number twice in an evening, 100 m apart. So the reports are not
added up, and whoever sends a sign on fewer days than others never moves theirs.

Two numbers for the same vehicle can stand at one place of the list. Often they
belong to two roads side by side, and the server knows no roads. Where they are
on one road here as well, in one direction and within 60 m, the one that came on
more days stays, and with as many the lower one.

The log of the job is public. It says roughly how many signs were left out and
why, but never where one of them stands. The exact numbers would tell when one
has come or gone, see about(). In an hour in which nothing else is new the size
of the changes in the log still does.

Python 3.12, standard library only.
"""

import bisect
import collections
import http.client
import math
import os
import re
import time
import urllib.error
import urllib.request

import turn_signs

HEAD = "# NaviTap signs 2"
KINDS = {"limit": 0, "town": 1, "townEnd": 2}
VEHICLES = {"all": 0, "motorbike": 1, "car": 2}
LIMITS = range(20, 121, 10)
AREA_E5 = (830000, 10210000, 2350000, 10960000)  # south, west, north, east
MOST_REPORTS = 999999
MOST_SHOWN = 2                   # so many days the app hears of at most. From
                                 # three on it takes a number for certain, above
                                 # that of the map, and one person with three
                                 # evenings could bring that about. So all that
                                 # riders send is a guess for the others, until
                                 # the owner has seen for a while what comes in.
# Behind the credit of the pack when signs of riders are in it. The app shows
# this text. In English: users of NaviTap have written down some of the signs.
CREDIT = (" M\u1ed9t s\u1ed1 bi\u1ec3n b\u00e1o do ng\u01b0\u1eddi d\u00f9ng "
          "NaviTap ghi l\u1ea1i.")

MOST_LINES = 20000
MOST_NEW = 1000                  # so many signs of a list may be new, and
MOST_GROWTH = 3                  # so many times as many as were the last time
SAME_M = 60.0                    # one that moves less is the same sign
KEEP_S = 14 * 86400              # so long the last good list stands in, and
                                 # so long the job knows the longest one
KEPT = "signs.tsv"               # their names in the folder with the roads
LONGEST = "signs-longest.tsv"
DAY_S = 86400
WEEK_S = 7 * DAY_S
VIETNAM_S = 7 * 3600             # so much earlier the day begins there
OLD_S = 600                      # so old may be what the server hands out

USER_AGENT = "vn-pack-builder/1.0"
MOST_BYTES = 2000000
WAITS_S = (0, 2)                 # before each attempt to reach the server
SILENCE_S = 7                    # without a single byte
LONGEST_S = 8                    # so an attempt ends within 15 seconds

BESIDE_M = 25.0
FITS_DEGREES = 40.0
OTHER_ROAD_M = 8.0               # so much nearer has to be a road without the
                                 # number of the sign, as in SeenSign.swift
SPEED_KEYS = ("maxspeed", "maxspeed:motorcar", "maxspeed:motorcycle")
CELL = 100                       # 1e-5 degrees, about 110 m
PIECE = 500                      # the pieces of the map around the signs
AROUND = 400                     # they reach at least so far, about 440 m
JOIN_M = 400.0                   # so far along the road signs become one
# How a road goes on, as the app has it in SeenSign.swift: a sign counts up to
# there, so what stands behind it has to stay.
CORNER_DEGREES = 50.0
OTHER_KIND_DEGREES = 30.0        # so much straighter has another kind to be
LOOK_M = 15.0                    # a single piece may point anywhere
BEND_M = 80.0                    # shorter ones may lead to the other side
CARS_FOR_ALL = 50                # up to here motorbikes heed a sign for cars
# What one can ride on. Many alleys are drawn as paths.
ROADS = frozenset((
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified",
    "residential", "motorway_link", "trunk_link", "primary_link",
    "secondary_link", "tertiary_link", "living_street", "service", "road",
    "track", "path"))

_WHOLE_RE = re.compile(r"0|[1-9][0-9]{0,8}")
_KEPT_RE = re.compile(rb"[^\n]*\n# fetched ([0-9]{1,12})\n"
                      rb"# new ([0-9]{1,12}) ([0-9]{1,12})\n")

# A list in the folder with the roads. Of its signs so many were new when it
# came, and since is the time at which that was counted.
Kept = collections.namedtuple("Kept", "fetched new since signs")


class NotAList(ValueError):
    """What came is not a list of signs that the pack could be made with."""


# --------------------------------------------------------------------------
# The list
# --------------------------------------------------------------------------

def about(count):
    """A number of signs, as the log may tell it.

    Everybody can read the logs of the last months. With the exact number they
    say when a sign has come or gone, and the list says where it stands.
    """
    if count < 10:
        return "under 10"
    step = 10 ** (len(str(count)) - 1)
    return "%d or more" % (count // step * step)


def lines_of(blob):
    """The lines of a list with a sign in them, right or wrong."""
    lines = blob.split(b"\n")
    if lines[0] != HEAD.encode("ascii"):
        raise NotAList("it does not begin with \"%s\"" % HEAD)
    lines = [line for line in lines if line and not line.startswith(b"#")]
    if len(lines) > MOST_LINES:
        raise NotAList("it has over %d lines" % MOST_LINES)
    return lines


def sign_of(line):
    """(kind, kmh, lat5, lon5, heading, vehicle, reports), all as numbers.

    Raises ValueError for a wrong line. Its text says what is wrong in general
    and never quotes the line: it is counted in the log.
    """
    try:
        fields = line.decode("utf-8").split("\t")
    except UnicodeDecodeError:
        raise ValueError("letters that are none")
    if len(fields) != 7:
        raise ValueError("another number of fields than seven")
    kind, vehicle = fields[0], fields[5]
    if kind not in KINDS or vehicle not in VEHICLES:
        raise ValueError("a kind or a vehicle that is not known")
    numbers = fields[1:5] + fields[6:]
    if not all(_WHOLE_RE.fullmatch(number) for number in numbers):
        raise ValueError("a number that is none")
    kmh, lat5, lon5, heading, reports = [int(number) for number in numbers]
    sign = (KINDS[kind], kmh, lat5, lon5, heading, VEHICLES[vehicle], reports)
    check_numbers(*sign)
    return sign


def check_numbers(kind, kmh, lat5, lon5, heading, vehicle, reports):
    """Raises ValueError unless they are what an S line may say."""
    south, west, north, east = AREA_E5
    if kind not in KINDS.values() or vehicle not in VEHICLES.values():
        raise ValueError("a kind or a vehicle that is not known")
    if (vehicle == VEHICLES["all"]) != (kind != KINDS["limit"]):
        raise ValueError("a sign for somebody else")
    if kmh not in (LIMITS if kind == KINDS["limit"] else (0,)):
        raise ValueError("a limit that no sign has")
    if not (south <= lat5 <= north and west <= lon5 <= east):
        raise ValueError("outside of Vietnam")
    if not 0 <= heading <= 359:
        raise ValueError("a direction that is none")
    if not 1 <= reports <= MOST_REPORTS:
        raise ValueError("a number of reports that cannot be")


def read_list(blob):
    """(signs, how many lines were left out for which reason). Raises
    NotAList."""
    lines = lines_of(blob)
    signs, left_out = set(), {}
    for line in lines:
        try:
            sign = sign_of(line)
            if sign in signs:
                raise ValueError("the same sign once more")
            signs.add(sign)
        except ValueError as problem:
            left_out[str(problem)] = left_out.get(str(problem), 0) + 1
    if lines and not signs:
        # That is not one stranger who writes nonsense: the server speaks
        # another language, and the signs must not vanish because of that.
        raise NotAList("none of its %d lines can be read" % len(lines))
    return sorted(signs), left_out


# --------------------------------------------------------------------------
# From the server, or from the hour before
# --------------------------------------------------------------------------

def fetch(address):
    """What the server answers, as bytes. Raises OSError when it does not, and
    NotAList when the answer is too long to be a list."""
    problem = None
    for wait in WAITS_S:
        time.sleep(wait)
        try:
            return _fetch_once(address)
        except urllib.error.HTTPError as error:
            problem = error
            error.close()
        except (OSError, http.client.HTTPException) as error:
            problem = error
    raise OSError("no answer: %s" % problem)


def _fetch_once(address):
    until = time.monotonic() + LONGEST_S
    request = urllib.request.Request(address,
                                     headers={"User-Agent": USER_AGENT})
    parts, size = [], 0
    with urllib.request.urlopen(request, timeout=SILENCE_S) as answer:
        while True:
            # read1 returns what has arrived. A server that sends a few bytes
            # a second never runs into the timeout, so look at the clock.
            block = answer.read1(1 << 16)
            if not block:
                break
            parts.append(block)
            size += len(block)
            if size > MOST_BYTES:
                raise NotAList("it has over %d bytes" % MOST_BYTES)
            if time.monotonic() >= until:
                raise OSError("too slow, %d bytes have arrived" % size)
        announced = answer.headers.get("Content-Length")
    if announced is not None and announced != str(size):
        raise OSError("only %d of the bytes arrived" % size)
    return b"".join(parts)


def kept_list(path):
    """The list in this file, None without one that can be read."""
    try:
        with open(path, "rb") as handle:
            blob = handle.read()
        return Kept(*map(int, _KEPT_RE.match(blob).groups()),
                    read_list(blob)[0])
    except (OSError, AttributeError, NotAList):
        return None


def keep(path, blob, fetched, new, since):
    """Writes a list down in one step, see Kept."""
    head, rest = blob.split(b"\n", 1) if b"\n" in blob else (blob, b"")
    with open(path + ".part", "wb") as handle:
        handle.write(b"%s\n# fetched %d\n# new %d %d\n%s" % (
            head, fetched, new, since, rest))
    os.replace(path + ".part", path)


def list_of(signs):
    """The list that says this, see read_list."""
    kinds, vehicles = [{number: name for name, number in numbers.items()}
                       for numbers in (KINDS, VEHICLES)]
    return "".join("%s\n" % line for line in [HEAD] + [
        "\t".join(map(str, (kinds[kind], *place, vehicles[vehicle], reports)))
        for kind, *place, vehicle, reports in signs]).encode("ascii")


def not_among(known, signs):
    """Those of the signs that none of the known ones is. A sign stands in the
    middle of its reports, so it moves a little when one more comes."""
    near = {}
    for sign in known:
        near.setdefault((words_of(sign), sign[2] // CELL, sign[3] // CELL),
                        []).append(sign)
    return [sign for sign in signs if not any(
        abs(turn_signs.turn_between(sign[4], other[4])) <= FITS_DEGREES
        and turn_signs.metres([place / 1e5 for place in sign[2:4]],
                              [place / 1e5 for place in other[2:4]]) <= SAME_M
        for cell in cells_around(sign, CELL)
        for other in near.get((words_of(sign),) + cell, ()))]


def monday_of(moment):
    """When the week of this moment began in Vietnam. The clock of the computers
    began on a Thursday."""
    return int(moment) - (int(moment) + VIETNAM_S + 3 * DAY_S) % WEEK_S


def look_for_a_flood(new, last):
    """Raises NotAList when so many signs are new at once that somebody has to
    look at them."""
    if new <= max(MOST_NEW, MOST_GROWTH * last.new):
        return
    # The last list was made on a Monday and has all that had come up to the
    # Saturday before. So what is new has come from the Sunday between them on.
    sunday = monday_of(last.fetched - OLD_S) - DAY_S
    raise NotAList(
        "it has %s signs that were not in the last one, more than %d times as "
        "many as were new in that. When they are real, start this workflow by "
        "hand with accept_loss. When somebody has sent nonsense, start the "
        "workflow erase_sign of the server with each day on which it came, %s "
        "or later" % (about(MOST_NEW), MOST_GROWTH, time.strftime(
            "%Y-%m-%d", time.gmtime(sunday + VIETNAM_S))))


def newest_list(folder, address, now, say, any_number=False):
    """The path of the list that counts in this hour, None without any.

    It is the one that the server hands out now, or else the last good one: it
    stays in the folder from one hour to the next. say gets a line when
    somebody should know something. any_number takes a list that has grown all
    too fast as well: somebody has looked at it.
    """
    path, long_path = [os.path.join(folder, name) for name in (KEPT, LONGEST)]
    last, longest = kept_list(path), kept_list(long_path)
    if longest is not None and now - longest.fetched > KEEP_S:
        longest = None
    try:
        blob = fetch(address)
        signs = read_list(blob)[0]
        # A list may be empty for an hour and whole again in the next one.
        # Compared with the empty one alone it would look like a flood.
        known = [one for one in (last, longest) if one is not None]
        new = len(not_among([sign for one in known for sign in one.signs],
                            signs))
        gone = set(not_among(signs, last.signs) if last else ())
        if gone:
            # They go now, whether the new list is taken or not. What stays is
            # as old as before.
            keep(path, list_of(sign for sign in last.signs if
                               sign not in gone), *last[:3])
        if known and not any_number:
            look_for_a_flood(new, known[0])
        since = now
        if not known:
            # How many of them would have been new nobody can say.
            new = min(new, MOST_NEW)
        elif not new or monday_of(known[0].since) == monday_of(now):
            # The list of this week was there an hour ago as well. When the
            # owner erases something in between, a sign may be new after that.
            new, since = known[0].new + new, known[0].since
        keep(path, blob, now, new, since)
        if longest is None or len(signs) >= len(longest.signs):
            keep(long_path, blob, now, new, since)
        return path
    except (OSError, NotAList) as problem:
        # One that is too old for the pack still tells what is new.
        if last is None or now - last.fetched > KEEP_S:
            say("no signs of riders: %s" % problem)
            return None
        say("the signs of riders are the ones of %s: %s" % (time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.gmtime(last.fetched)), problem))
        return path


# --------------------------------------------------------------------------
# Beside a road
# --------------------------------------------------------------------------

def surroundings(signs):
    """The pieces of the map around the signs, as a .poly file for osmium.

    They are cells of a grid and do not overlap: a place that lies in two rings
    counts as one outside. A road is found by its nodes, so they reach further
    than a sign may stand beside it.
    """
    cells = set()
    for sign in signs:
        rows, columns = [range((place - AROUND) // PIECE,
                               (place + AROUND) // PIECE + 1)
                         for place in sign[2:4]]
        cells.update((row, column) for row in rows for column in columns)
    rings = []                   # (row, first column, last column)
    for row, column in sorted(cells):
        if rings and rings[-1][0] == row and rings[-1][2] == column - 1:
            rings[-1] = (row, rings[-1][1], column)
        else:
            rings.append((row, column, column))
    lines = ["signs"]
    for number, (row, first, last) in enumerate(rings, 1):
        south, north, west, east = [place * PIECE / 1e5 for place in (
            row, row + 1, first, last + 1)]
        lines.append("%d" % number)
        lines += ["   %.5f   %.5f" % corner for corner in (
            (west, south), (east, south), (east, north), (west, north),
            (west, south))]
        lines.append("END")
    return "\n".join(lines + ["END"]) + "\n"


def roads_of(source):
    """(tags, positions) of all roads in a file of the map, see OsmFile in
    build_vn_pack.py."""
    for ways in (source.ways, source.other_ways):
        for _, tags, nodes in ways:
            yield tags, [source.positions.get(node) for node in nodes]


def known_parts(line):
    """The pieces of a road without a gap, and no place twice in a row."""
    part = []
    for place in line + [None]:
        if place is None:
            if len(part) > 1:
                yield part
            part = []
        elif not part or part[-1] != place:
            part.append(place)


def metres_beside(place, start, end):
    """(distance of a place from a straight piece of a road, which share of the
    piece lies before it)."""
    north = math.radians(1.0) * turn_signs.EARTH_RADIUS_M
    east = north * math.cos(math.radians(place[0]))
    ax, ay = (start[1] - place[1]) * east, (start[0] - place[0]) * north
    dx, dy = (end[1] - start[1]) * east, (end[0] - start[0]) * north
    length = dx * dx + dy * dy
    share = (min(1.0, max(0.0, -(ax * dx + ay * dy) / length)) if length
             else 0.0)
    return math.hypot(ax + share * dx, ay + share * dy), share


def step_of(sign, bearing, direction):
    """1 when a sign counts for those who ride as this piece of a road is drawn,
    -1 for those who ride against that, 0 for nobody there. direction is 1, -1
    or 0, see turn_signs.direction_of."""
    ahead = abs(turn_signs.turn_between(bearing, sign[4]))
    if direction >= 0 and ahead <= FITS_DEGREES:
        return 1
    if direction <= 0 and 180.0 - ahead <= FITS_DEGREES:
        return -1
    return 0


def cells_around(sign, size):
    """The cell of a grid in which it stands, and the eight around that."""
    row, column = sign[2] // size, sign[3] // size
    return [(row + i, column + j) for i in (-1, 0, 1) for j in (-1, 0, 1)]


def words_of(sign):
    """What it says and for whom: the kind, the number and the vehicle."""
    return sign[0], sign[1], sign[5]


def beside_a_road(signs, roads, no_motorbikes=lambda tags: False):
    """({sign: (lane, metres from its beginning)}, the Lanes) of the signs that
    stand beside one of the roads: each belongs to the nearest one that fits,
    see OTHER_ROAD_M. roads: (tags, positions), a position of None is not
    known. no_motorbikes tells from the tags of a road that motorbikes may not
    ride there."""
    waiting, alike = {}, collections.Counter()
    for sign in signs:
        alike[words_of(sign), sign[2] // PIECE, sign[3] // PIECE] += 1
        for cell in cells_around(sign, CELL):
            waiting.setdefault(cell, []).append(sign)
    # The roads between two signs that may become one are needed as well.
    needed = set()
    for sign in signs:
        cells = cells_around(sign, PIECE)
        if sum(alike[(words_of(sign),) + cell] for cell in cells) > 1:
            needed.update(cells)
    lanes, nearest = Lanes(), {}
    for tags, line in roads:
        if tags.get("highway") not in ROADS:
            continue
        direction = turn_signs.direction_of(tags)
        numbers = [tags.get(key) for key in SPEED_KEYS]
        is_closed = no_motorbikes(tags)
        for part in known_parts(line):
            number = lanes.add(tags, part) if any(
                (math.floor(lat * 1e5) // PIECE, math.floor(lon * 1e5) // PIECE)
                in needed for lat, lon in (part[0], part[-1])) else None
            for index, (start, end) in enumerate(zip(part, part[1:])):
                rows, columns = [
                    range(math.floor(min(a, b) * 1e5) // CELL,
                          math.floor(max(a, b) * 1e5) // CELL + 1)
                    for a, b in zip(start, end)]
                here = set()
                for cell in ((row, column) for row in rows
                             for column in columns):
                    here.update(waiting.get(cell, ()))
                bearing = turn_signs.bearing(start, end) if here else None
                for sign in here:
                    step = step_of(sign, bearing, direction)
                    if not step:
                        continue
                    beside, share = metres_beside(
                        (sign[2] / 1e5, sign[3] / 1e5), start, end)
                    if beside > BESIDE_M:
                        continue
                    if str(sign[1]) not in numbers:
                        beside += OTHER_ROAD_M
                    if is_closed and sign[5] == VEHICLES["motorbike"]:
                        beside += BESIDE_M
                    if sign not in nearest or beside < nearest[sign][0]:
                        if number is None:
                            number = lanes.add(tags, part)
                        nearest[sign] = beside, (number, step), index, share
    return {sign: (lane, lanes.metres_along(lane, index, share))
            for sign, (_, lane, index, share) in nearest.items()}, lanes


# --------------------------------------------------------------------------
# Along the road
# --------------------------------------------------------------------------

class Lanes(object):
    """Roads, and how one goes on into the next. A lane is (number of the road,
    1 for those who ride as it is drawn or -1 for those who come the other way).
    """

    def __init__(self):
        self.roads = []          # (tags, positions)
        self.ends = {}           # position -> lanes that would begin there
        self._metres = {}

    def add(self, tags, line):
        self.roads.append((tags, line))
        number = len(self.roads) - 1
        if line[0] != line[-1]:
            self.ends.setdefault(line[0], []).append((number, 1))
            self.ends.setdefault(line[-1], []).append((number, -1))
        return number

    def line(self, lane):
        return self.roads[lane[0]][1][::lane[1]]

    def metres(self, lane):
        """From the beginning to each of the places of the lane."""
        if lane not in self._metres:
            gone, line = [0.0], self.line(lane)
            for start, end in zip(line, line[1:]):
                gone.append(gone[-1] + turn_signs.metres(start, end))
            self._metres[lane] = gone
        return self._metres[lane]

    def metres_along(self, lane, index, share):
        """To a place on a piece, both counted as the road is drawn."""
        gone = self.metres((lane[0], 1))
        there = gone[index] + share * (gone[index + 1] - gone[index])
        return there if lane[1] == 1 else gone[-1] - there

    def is_open(self, lane):
        return turn_signs.direction_of(self.roads[lane[0]][0]) in (0, lane[1])

    def bend(self, lane, other):
        """How little the other lane looks like the same road behind this one,
        in degrees, None when it is another road."""
        kinds = [self.roads[one[0]][0]["highway"] for one in (lane, other)]
        if lane[0] == other[0] or (kinds[0].endswith("_link")
                                   != kinds[1].endswith("_link")):
            return None
        back, line = self.line(lane)[::-1], self.line(other)
        coming = turn_signs.bearing(turn_signs.point_along(back, LOOK_M),
                                    back[0])
        going = [turn_signs.bearing(line[0],
                                    turn_signs.point_along(line, LOOK_M))]
        if self.metres(other)[-1] < BEND_M:
            going.append(turn_signs.bearing(*line[-2:]))
        turned = max(abs(turn_signs.turn_between(coming, one))
                     for one in going)
        if turned > CORNER_DEGREES:
            return None
        return turned + OTHER_KIND_DEGREES * (kinds[0] != kinds[1])

    def goes_on(self, lane):
        """The lane with which the same road goes on, None where it ends. Seen
        from there this one has to be the road one comes from as well: where two
        roads run into one, only one of them goes on."""
        def best(pairs):
            bends = [(self.bend(*pair), pair) for pair in pairs]
            return min((one for one in bends if one[0] is not None),
                       default=(None, None))[1]

        node = self.line(lane)[-1]
        away = [other for other in self.ends.get(node, ())
                if self.is_open(other)]
        there = [(number, -step) for number, step in self.ends.get(node, ())
                 if self.is_open((number, -step))]
        pair = best([(lane, other) for other in away])
        if pair is None or pair != best([(one, pair[1]) for one in there]):
            return None
        return pair[1]


def has_corner(line, metres, start, end):
    """Whether a line turns a corner between two of its places, in metres."""
    def bearing_at(place):
        index = min(bisect.bisect_right(metres, place), len(line) - 1)
        return turn_signs.bearing(line[index - 1], line[index])

    return any(abs(turn_signs.turn_between(
        bearing_at(max(start, start + 10.0 * number - LOOK_M)),
        bearing_at(min(end, start + 10.0 * number + LOOK_M)))) > CORNER_DEGREES
        for number in range(int((end - start) / 10.0) + 1))


def rows_of(places, lanes):
    """The signs along each road: ([(metres, sign)] as one meets them, places of
    the road, metres to each of these places)."""
    on_lane = {}
    for sign, (lane, metres) in places.items():
        on_lane.setdefault(lane, []).append((metres, sign))
    after = {}                   # lane -> the lanes up to the next with signs
    for lane, row in on_lane.items():
        path, left = [lane], JOIN_M + max(row)[0] - lanes.metres(lane)[-1]
        while left >= 0.0:
            here = lanes.goes_on(path[-1])
            if here is None:
                break
            path.append(here)
            if here in on_lane:
                after[lane] = path[1:]
                break
            left -= lanes.metres(here)[-1]
    # Where all roads lead in a circle, one of them has to be the first.
    inside = set(path[-1] for path in after.values())
    done = set()
    for lane in sorted(on_lane, key=lambda lane: (lane in inside, lane)):
        row, line, metres = [], [], [0.0]
        path = [lane]
        while path and path[-1] not in done:
            done.add(path[-1])
            for here in path:
                gone = metres[-1]
                row += [(gone + one, sign) for one, sign in sorted(
                    on_lane.get(here, ()))]
                line += lanes.line(here)[bool(line):]
                metres += [gone + one for one in lanes.metres(here)[1:]]
            path = after.get(path[-1])
        if row:
            yield row, line, metres


def counts_for(sign, vehicle):
    """Whether these riders heed a sign, as in the app: one for cars counts for
    motorbikes as well when it is low enough."""
    return (sign[5] == vehicle or VEHICLES["all"] in (sign[5], vehicle)
            or (sign[5] == VEHICLES["car"] and sign[1] <= CARS_FOR_ALL))


def stretches_of(places, lanes):
    """The signs along each road, [(metres, sign)] as one meets them, up to the
    next corner or a long way without any."""
    for row, line, metres in rows_of(places, lanes):
        stretch = []
        for here, sign in row:
            if stretch and (here - stretch[-1][0] > JOIN_M or has_corner(
                    line, metres, stretch[-1][0], here)):
                yield stretch
                stretch = []
            stretch.append((here, sign))
        yield stretch


def joined(stretch):
    """The same signs in groups. All of a group say the same within JOIN_M of
    the first one, and none between them says something else to them."""
    groups, going_on = [], {}
    for here, sign in stretch:
        words = words_of(sign)
        if words not in going_on or here - going_on[words][0][0] > JOIN_M:
            going_on[words] = []
            groups.append(going_on[words])
        going_on[words].append((here, sign))
        going_on = {other: group for other, group in going_on.items() if
                    other[:2] == words[:2] or not counts_for(sign, other[2])}
    return groups


def strongest(group):
    """The one that came on most days stands for all of a group. max takes the
    first of several, so the one that is met first."""
    return max(group, key=lambda one: one[1][6])


def contradicted(groups):
    """All signs in the groups whose number does not hold: another one for the
    same vehicle stands within SAME_M of it, and that one came on more days, or
    on as many and is lower."""
    stay, gone = {}, set()
    signs = [strongest(group) + (group,) for group in groups]
    for here, sign, group in sorted(signs, key=lambda one: (-one[1][6],
                                                            one[1][1])):
        # Those that stay and are so close to each other say the same, so the
        # next one on each side is enough to look at. A town has no number and
        # is for all, so nothing contradicts it.
        row = stay.setdefault(sign[5], [])
        place = bisect.bisect(row, (here, sign[1]))
        if any(kmh != sign[1] and abs(there - here) <= SAME_M
               for there, kmh in row[max(0, place - 1):place + 1]):
            gone.update(group)
        else:
            row.insert(place, (here, sign[1]))
    return gone


def join_along(places, lanes):
    """(the signs, sorted, one for all that belong together, how many had to go
    because of another number)."""
    found, lost = [], 0
    for stretch in stretches_of(places, lanes):
        while True:
            groups = joined(stretch)
            gone = contradicted(groups)
            if not gone:
                break
            # What they stood between may belong together now.
            stretch = [one for one in stretch if one not in gone]
            lost += len(gone)
        found += [strongest(group)[1] for group in groups]
    return sorted(found), lost


def signs_for_pack(path, sources, no_motorbikes):
    """(what the S lines say, sorted, and a report about them). sources are the
    files with the roads. no_motorbikes: see beside_a_road. Raises OSError or
    NotAList."""
    with open(path, "rb") as handle:
        signs, left_out = read_list(handle.read())
    places, lanes = beside_a_road(signs, (road for source in sources
                                          for road in roads_of(source)),
                                  no_motorbikes)
    if len(places) < len(signs):
        left_out["beside no road that fits"] = len(signs) - len(places)
    found, lost = join_along(places, lanes)
    if lost:
        left_out["another number holds at its place"] = lost
    # Behind the choice between two of them, which goes by the real number.
    found = [(*sign[:6], min(sign[6], MOST_SHOWN)) for sign in found]
    return found, {
        "written": about(len(found)),
        "joined_with_another": about(len(places) - lost - len(found)),
        "left_out": {reason: about(count)
                     for reason, count in left_out.items()}}
