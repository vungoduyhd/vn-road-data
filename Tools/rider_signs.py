#!/usr/bin/env python3
"""The signs that riders of NaviTap write down while they pass them.

OpenStreetMap has the number on the sign for few roads, and hardly ever the
signs where a built up area begins or ends. A rider who passes such a sign taps
the right one, and when they have said yes to it, it goes to the server of the
app. The server makes one sign out of all reports that mean the same one, and
hands out a list of them, UTF-8 text with tabs between the fields:

    # NaviTap signs 1
    kind  kmh  lat5  lon5  heading  vehicle  reports  first day  last day  road

kind is limit, town (a built up area begins) or townEnd, kmh the number on the
sign, 0 for the other two, vehicle motorbike or car: for whom the rider has
read it. This makes one line of the pack out of each, the S lines that the head
of build_vn_pack.py describes. The days and the name of the road stay out.

Strangers have written what is in the list, so nothing is taken on trust:
  * A line with a wrong field is left out, the others count.
  * What is no list at all (a page that says sorry, for example), what has over
    20,000 lines, or suddenly ten times as many as any list of the last 14 days,
    is not taken. The list of the hour before stays then, for up to 14 days.
  * A sign has to stand within 25 m of a road on which one may ride in the
    direction of the sign, give or take 40 degrees.
The log of the job is public. It says roughly how many signs were left out and
why, but never where one of them stands. The exact numbers would tell the hour
in which one came, see about(). In an hour in which nothing else is new the size
of the changes in the log still does.

Python 3.12, standard library only.
"""

import datetime
import http.client
import math
import os
import re
import time
import urllib.error
import urllib.request

import turn_signs

HEAD = "# NaviTap signs 1"
KINDS = {"limit": 0, "town": 1, "townEnd": 2}
VEHICLES = {"motorbike": 1, "car": 2}
LIMITS = range(20, 121, 10)
AREA_E5 = (830000, 10210000, 2350000, 10960000)  # south, west, north, east
MOST_REPORTS = 999999
LONGEST_NAME = 80
OLDEST_DAYS = 3 * 366 + 31       # the server forgets after three years, and a
                                 # list may be two weeks old here
# Behind the credit of the pack when signs of riders are in it. The app shows
# this text. In English: users of NaviTap have written down some of the signs.
CREDIT = (" M\u1ed9t s\u1ed1 bi\u1ec3n b\u00e1o do ng\u01b0\u1eddi d\u00f9ng "
          "NaviTap ghi l\u1ea1i.")

MOST_LINES = 20000
MANY_LINES = 500                 # up to here a list may grow at any speed
MOST_GROWTH = 10
KEEP_S = 14 * 86400              # so long the last good list stands in, and
                                 # so long the job knows how long lists were
KEPT = "signs.tsv"               # its name in the folder with the roads

USER_AGENT = "vn-pack-builder/1.0"
MOST_BYTES = 2000000
WAITS_S = (0, 2)                 # before each attempt to reach the server
SILENCE_S = 7                    # without a single byte
LONGEST_S = 8                    # so an attempt ends within 15 seconds

BESIDE_M = 25.0
FITS_DEGREES = 40.0
CELL = 100                       # 1e-5 degrees, about 110 m
PIECE = 500                      # the pieces of the map around the signs
AROUND = 400                     # they reach at least so far, about 440 m
# What one can ride on. Many alleys are drawn as paths.
ROADS = frozenset((
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified",
    "residential", "motorway_link", "trunk_link", "primary_link",
    "secondary_link", "tertiary_link", "living_street", "service", "road",
    "track", "path"))

_WHOLE_RE = re.compile(r"0|[1-9][0-9]{0,8}")
_DAY_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_KEPT_RE = re.compile(rb"[^\n]*\n# fetched ([0-9]{1,12})\n"
                      rb"# ([0-9]{1,9}) lines at ([0-9]{1,12})\n")


class NotAList(ValueError):
    """What came is not a list of signs that the pack could be made with."""


# --------------------------------------------------------------------------
# The list
# --------------------------------------------------------------------------

def about(count):
    """A number of signs, as the log may tell it.

    Everybody can read the logs of the last months. With the exact number they
    say in which hour somebody has written down a sign, and the list says where
    and on which day.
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


def day_of(text):
    try:
        if _DAY_RE.fullmatch(text):
            return datetime.date.fromisoformat(text)
    except ValueError:
        pass                     # the 31st of June
    raise ValueError("a day that is none")


def sign_of(line, today):
    """(kind, kmh, lat5, lon5, heading, vehicle, reports), all as numbers.

    Raises ValueError for a wrong line. Its text says what is wrong in general
    and never quotes the line: it is counted in the log.
    """
    try:
        fields = line.decode("utf-8").split("\t")
    except UnicodeDecodeError:
        raise ValueError("letters that are none")
    if len(fields) != 10:
        raise ValueError("another number of fields than ten")
    kind, vehicle, road = fields[0], fields[5], fields[9]
    if kind not in KINDS or vehicle not in VEHICLES:
        raise ValueError("a kind or a vehicle that is not known")
    numbers = fields[1:5] + fields[6:7]
    if not all(_WHOLE_RE.fullmatch(number) for number in numbers):
        raise ValueError("a number that is none")
    kmh, lat5, lon5, heading, reports = [int(number) for number in numbers]
    check_numbers(KINDS[kind], kmh, lat5, lon5, heading, VEHICLES[vehicle],
                  reports)
    first, last = day_of(fields[7]), day_of(fields[8])
    # In Vietnam the day begins seven hours earlier than where the job runs.
    if first > last or last > today + datetime.timedelta(1):
        raise ValueError("days that cannot be")
    if last < today - datetime.timedelta(OLDEST_DAYS):
        raise ValueError("too long ago")
    if len(road) > LONGEST_NAME or _CONTROL_RE.search(road):
        raise ValueError("a name that is none")
    return (KINDS[kind], kmh, lat5, lon5, heading, VEHICLES[vehicle], reports)


def check_numbers(kind, kmh, lat5, lon5, heading, vehicle, reports):
    """Raises ValueError unless they are what an S line may say."""
    south, west, north, east = AREA_E5
    if kind not in KINDS.values() or vehicle not in VEHICLES.values():
        raise ValueError("a kind or a vehicle that is not known")
    if kmh not in (LIMITS if kind == KINDS["limit"] else (0,)):
        raise ValueError("a limit that no sign has")
    if not (south <= lat5 <= north and west <= lon5 <= east):
        raise ValueError("outside of Vietnam")
    if not 0 <= heading <= 359:
        raise ValueError("a direction that is none")
    if not 1 <= reports <= MOST_REPORTS:
        raise ValueError("a number of reports that cannot be")


def read_list(blob, today):
    """(signs, how many lines were left out for which reason). today is a day
    as 2026-12-27. Raises NotAList."""
    today = day_of(today)
    lines = lines_of(blob)
    signs, left_out = set(), {}
    for line in lines:
        try:
            sign = sign_of(line, today)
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


def kept_list(path, now):
    """(when it was fetched, (lines, when) of the longest list of the last 14
    days) for the last good list, None without one that is young enough.

    A list may be empty for an hour and whole again in the next one. Compared
    with the empty one alone the whole one would look like a flood, and the
    signs would be gone for 14 days.
    """
    try:
        with open(path, "rb") as handle:
            blob = handle.read()
        fetched, *longest = map(int, _KEPT_RE.match(blob).groups())
        if now - fetched > KEEP_S:
            return None
        return fetched, max(mark for mark in (
            (len(lines_of(blob)), fetched), tuple(longest))
            if now - mark[1] <= KEEP_S)
    except (OSError, AttributeError, NotAList):
        return None


def newest_list(folder, address, now, say, any_number=False):
    """The path of the list that counts in this hour, None without any.

    It is the one that the server hands out now, or else the last good one: it
    stays in the folder from one hour to the next. say gets a line when
    somebody should know something. any_number takes a list that has grown all
    too fast as well: somebody has looked at it.
    """
    path = os.path.join(folder, KEPT)
    kept = kept_list(path, now)
    try:
        blob = fetch(address)
        read_list(blob, time.strftime("%Y-%m-%d"))
        count = len(lines_of(blob))
        longest = kept[1] if kept is not None else (0, now)
        if (kept is not None and not any_number and count > MANY_LINES
                and count >= MOST_GROWTH * longest[0]):
            raise NotAList("it has %s lines, no list of the last 14 days had "
                           "over %d" % (about(count), longest[0]))
        head, rest = blob.split(b"\n", 1) if b"\n" in blob else (blob, b"")
        with open(path + ".part", "wb") as handle:
            handle.write(b"%s\n# fetched %d\n# %d lines at %d\n%s" % (
                (head, now) + max(longest, (count, int(now))) + (rest,)))
        os.replace(path + ".part", path)
        return path
    except (OSError, NotAList) as problem:
        if kept is None:
            say("no signs of riders: %s" % problem)
            if os.path.exists(path):
                os.remove(path)     # too old, or damaged
            return None
        say("the signs of riders are the ones of %s: %s" % (time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.gmtime(kept[0])), problem))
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


def metres_beside(place, start, end):
    """Distance of a place from a straight piece of a road."""
    north = math.radians(1.0) * turn_signs.EARTH_RADIUS_M
    east = north * math.cos(math.radians(place[0]))
    ax, ay = (start[1] - place[1]) * east, (start[0] - place[0]) * north
    dx, dy = (end[1] - start[1]) * east, (end[0] - start[0]) * north
    length = dx * dx + dy * dy
    share = (min(1.0, max(0.0, -(ax * dx + ay * dy) / length)) if length
             else 0.0)
    return math.hypot(ax + share * dx, ay + share * dy)


def stands_beside(sign, start, end, direction):
    """Whether the sign counts for those who ride on this piece of a road.
    direction is 1, -1 or 0, see turn_signs.direction_of."""
    ahead = abs(turn_signs.turn_between(turn_signs.bearing(start, end),
                                        sign[4]))
    if not ((direction >= 0 and ahead <= FITS_DEGREES)
            or (direction <= 0 and 180.0 - ahead <= FITS_DEGREES)):
        return False
    return metres_beside((sign[2] / 1e5, sign[3] / 1e5), start,
                         end) <= BESIDE_M


def beside_a_road(signs, roads):
    """The signs that stand beside one of the roads, in the same order. roads:
    (tags, positions), a position of None is not known."""
    waiting = {}
    for sign in signs:
        row, column = sign[2] // CELL, sign[3] // CELL
        for near in ((row + i, column + j) for i in (-1, 0, 1)
                     for j in (-1, 0, 1)):
            waiting.setdefault(near, []).append(sign)
    found = set()
    for tags, line in roads:
        if tags.get("highway") not in ROADS:
            continue
        direction = turn_signs.direction_of(tags)
        for start, end in zip(line, line[1:]):
            if start is None or end is None or start == end:
                continue
            rows, columns = [
                range(math.floor(min(a, b) * 1e5) // CELL,
                      math.floor(max(a, b) * 1e5) // CELL + 1)
                for a, b in zip(start, end)]
            for cell in ((row, column) for row in rows for column in columns):
                for sign in waiting.get(cell, ()):
                    if sign not in found and stands_beside(sign, start, end,
                                                           direction):
                        found.add(sign)
    return [sign for sign in signs if sign in found]


def signs_for_pack(path, sources, today):
    """(what the S lines say, sorted, and a report about them). sources are the
    files with the roads. Raises OSError or NotAList."""
    with open(path, "rb") as handle:
        signs, left_out = read_list(handle.read(), today)
    beside = beside_a_road(signs, (road for source in sources
                                   for road in roads_of(source)))
    if len(beside) < len(signs):
        left_out["beside no road that fits"] = len(signs) - len(beside)
    return beside, {"written": about(len(beside)), "left_out": {
        reason: about(count) for reason, count in left_out.items()}}
