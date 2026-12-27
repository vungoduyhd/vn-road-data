#!/usr/bin/env python3
"""Say for every fork of vn.wnforks on the line of a route: up, stays, or not sure.

    python fork_side.py <vn.wnforks> <answers of a route service>...

An answer is a JSON file as GraphHopper writes it: paths, each with points (an
encoded polyline) and instructions (sign, interval, street_name).

The line of a route comes from another map than the two lines of a fork. Both
lie a few metres apart, about as far as an overpass from the lane beside it. So
one place says nothing and the whole way along the ramp has to be taken
together, see side_of. What the route service itself says there can only take a
sure answer back, see answer_of, but for the two names that leave no doubt.
"Not sure" is a good answer: a wrong word is worse than none.
"""

import glob
import json
import math
import os
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_vn_pack as pack  # noqa: E402
import road_forks as forks  # noqa: E402

UP, STAYS, NOT_SURE = "up", "stays", "not sure"

AT_FORK_M = 12.0                 # so near the route passes the place where the two ways part: farther off it is on the road beside
SAME_WAY = 45.0                  # degrees between the route and the direction of travel there
ONE_PASS_M = 200.0               # two passes closer than this are one
STEP_M = 10.0                    # the route is looked at that often
APART_MIN_M = 4.0                # two lines closer than that cannot be told apart
APART_MAX_M = 30.0               # from there on the second way is no longer beside the ramp
ON_IT_M = 12.0                   # a route that near a line runs on it
OFF_M = 20.0                     # a route that far from a line has left it
CORNER = 35.0                    # degrees between the route and the way up: a real turn
CLOSER_M = 3.0                   # so much nearer to one line than to the other, on average, and more where the maps differ more
SHARE = 0.5                      # the same as a share of the distance of the two lines
STILL_UP = 0.25                  # and that share has to be left when the offset of the whole map is taken away
SAMPLES_MIN = 4                  # of STEP_M each
TURNS = frozenset((-8, -3, -2, -1, 1, 2, 3, 6, 8))
KEEPS = frozenset((-7, 7))
TURN_FROM_M = 15.0               # a turn that close to the fork may be the one that led there
RAMP_M = 200.0                   # farther up a long bridge may have ramps of its own
ON_OUR_LINE_M = 1.5              # a fork that lies on one of our own lines, both come from the same map
BESIDE_OUR_LINE_M = 3.0
ON_BRIDGE_M = 30.0               # who goes up is still on his way so far behind the first metre of the bridge
SAME_BRIDGE_M = 40.0             # two forks before one bridge see its first metre at the same place of the route


class Line(object):
    """A polyline that knows its metres."""

    def __init__(self, points):
        self.points = points
        self.at = [0.0]
        for a, b in zip(points, points[1:]):
            self.at.append(self.at[-1] + forks.metres(a, b))

    @property
    def length(self):
        return self.at[-1]

    def place(self, metre):
        return forks.place_at(self.points, self.at, max(0.0, metre))

    def heading(self, metre):
        """Direction over the ten metres around a place."""
        return forks.heading(self.place(metre - 5.0), self.place(metre + 5.0))

    def distance(self, point):
        return forks.distance_to_line(point, self.points)


class Fork(object):
    """One F line of the file, with its lines ready for measuring."""

    def __init__(self, item):
        self.kind, self.point, self.direction, self.meters, self.flags, self.name, up, stay, self.length = item
        self.up = Line(up)
        self.stay = Line(stay)


def passes(route, fork):
    """The metres of the route at which it comes through the fork in the direction of travel."""
    found = []
    for index, (a, b) in enumerate(zip(route.points, route.points[1:])):
        size = route.at[index + 1] - route.at[index]
        if not size or min(abs(a[0] - fork.point[0]), abs(b[0] - fork.point[0])) > size / forks.M + 40:
            continue
        if abs(forks.turn(forks.heading(a, b), fork.direction)) > SAME_WAY:
            continue
        distance = pack.meters_to_segment(fork.point, a, b)
        if distance > AT_FORK_M:
            continue
        lon_m = forks.M * math.cos(math.radians(a[0] * 1e-5))
        dx, dy = (b[1] - a[1]) * lon_m, (b[0] - a[0]) * forks.M
        share = ((fork.point[1] - a[1]) * lon_m * dx + (fork.point[0] - a[0]) * forks.M * dy) / (size * size)
        metre = route.at[index] + min(1.0, max(0.0, share)) * size
        if found and metre - found[-1][0] < ONE_PASS_M:
            if distance < found[-1][1]:
                found[-1] = (metre, distance)
        else:
            found.append((metre, distance))
    return [metre for metre, _ in found]


def moved_back(place, direction, metres):
    """The place that lies some metres to the left, seen in a direction."""
    turned = math.radians(direction)
    return (place[0] + metres * math.sin(turned) / forks.M,
            place[1] - metres * math.cos(turned) / (forks.M * math.cos(math.radians(place[0] * 1e-5))))


def off_at_fork(route, start, fork):
    """Metres the route lies to the right of the place where the ways part. Both ways are one there, so that far the two maps differ."""
    place = route.place(start)
    turned = math.radians(fork.direction)
    east = (place[1] - fork.point[1]) * forks.M * math.cos(math.radians(place[0] * 1e-5))
    north = (place[0] - fork.point[0]) * forks.M
    return east * math.cos(turned) - north * math.sin(turned)


def share_without_offset(route, start, fork, count):
    """Like the share of along_ramp, with the route moved by what it was off at the fork. count: samples to take."""
    off = off_at_fork(route, start, fork)
    found = []
    for number in range(1, count + 1):
        metre = number * STEP_M
        place = moved_back(route.place(start + metre), route.heading(start + metre), off)
        apart = fork.stay.distance(fork.up.place(metre))
        if apart > APART_MAX_M:
            break
        if apart >= APART_MIN_M:
            found.append(max(-1.0, min(1.0, (fork.stay.distance(place) - fork.up.distance(place)) / apart)))
    return sum(found) / len(found) if found else 0.0


def along_ramp(samples):
    """(nearer to the way up, share of the distance of the two, samples) where the ways run side by side."""
    beside = []
    for _, up, stay, apart in samples:
        if apart > APART_MAX_M:
            break
        if apart >= APART_MIN_M and min(up, stay) <= OFF_M:
            beside.append((stay - up, max(-1.0, min(1.0, (stay - up) / apart))))
    if not beside:
        return 0.0, 0.0, 0
    return sum(item[0] for item in beside) / len(beside), sum(item[1] for item in beside) / len(beside), len(beside)


def side_of(route, start, fork):
    """(answer, reason) for the pass that begins at a metre of the route. Only the lines are asked."""
    bridge_end = fork.meters + fork.length
    last = min(fork.up.length, bridge_end + 60.0, route.length - start)
    samples = []                 # (metre, from the way up, from the way that stays, between the two)
    metre = STEP_M
    while metre <= last:
        place = route.place(start + metre)
        samples.append((metre, fork.up.distance(place), fork.stay.distance(place), fork.stay.distance(fork.up.place(metre))))
        metre += STEP_M
    if len(samples) < SAMPLES_MIN:
        return NOT_SURE, "the route ends"

    # Where the routes come with one line for both ways it says nothing by where it lies, only by where it goes on.
    if fork.flags & forks.ONE_LINE:
        return (UP, "it goes over the water") if over_the_water(samples, fork, bridge_end) else (NOT_SURE, "one line stands for both")

    # Has it left the way up while that one was on the ramp, on the bridge or in the tunnel? Nobody turns off up there.
    for index in range(len(samples) - 1):
        metre, up, stay, _ = samples[index]
        if up <= OFF_M or samples[index + 1][1] <= OFF_M:
            continue
        corner = max([item[0] for item in samples[:index] if item[1] <= ON_IT_M] or [0.0])
        if corner >= bridge_end - 10.0:
            break
        if stay <= ON_IT_M and samples[index + 1][2] <= ON_IT_M:
            return STAYS, "it goes on along the way that stays"
        turned = max(abs(forks.turn(fork.up.heading(m), route.heading(start + m))) for m, _, _, _ in samples[:index + 2] if m >= corner)
        if turned >= CORNER:
            # Some elevated roads do have a crossing up there. Then the route lay on the way up until it turned.
            closer, share, count = along_ramp([item for item in samples if item[0] <= corner])
            if count >= SAMPLES_MIN and closer >= CLOSER_M and share > 0.2:
                return NOT_SURE, "it turns off, but from the way up"
            return STAYS, "it turns off before the end of the bridge"
        return NOT_SURE, "it lies beside both ways"

    # Which of the two lines does it follow along the ramp? Where the route already lies seven metres off at the fork it
    # may do so all along, and then six metres nearer to one line mean nothing.
    needed = max(CLOSER_M, forks.metres(route.place(start), fork.point))
    closer, share, count = along_ramp(samples)
    if count >= SAMPLES_MIN:
        # A map that lies ten metres beside ours puts the lane on the ground right onto our ramp. What it was off at the
        # fork is taken away once, and an "up" that does not outlive that is none. The other answer is not asked: the
        # other map often lets its lane leave some metres earlier, and then the route is beside the fork by right.
        if closer >= needed and share >= SHARE:
            if share_without_offset(route, start, fork, len(samples)) < STILL_UP:
                return NOT_SURE, "the whole map is off"
            return UP, "it lies on the way up"
        if closer <= -needed and share <= -SHARE:
            return STAYS, "it lies on the way that stays"
        if share < 0.0:
            return NOT_SURE, "it lies between the two"

    if over_the_water(samples, fork, bridge_end):
        return UP, "it goes over the water"
    return NOT_SURE, "the two lie too close together"


def over_the_water(samples, fork, bridge_end):
    """Only the bridge goes on over the water. Under an overpass the street does too, so this says nothing there, nor at a
    bridge without a name: it may cross a railway."""
    if fork.kind != forks.WATER or not fork.name or fork.flags & forks.NAME_OF_STREET:
        return False
    over = [item for item in samples if fork.meters < item[0]]
    gone = [item for item in over if item[2] > APART_MAX_M]
    if not over or any(item[1] > ON_IT_M for item in over):
        return False
    return len(gone) >= 2 and samples[-1][0] >= bridge_end - 10.0 or fork.length > 200.0 and len(gone) >= 5


def plain(text):
    """Lower case letters without marks."""
    text = unicodedata.normalize("NFD", text.replace("Đ", "D").replace("đ", "d"))
    return " ".join("".join(ch for ch in text if not unicodedata.combining(ch)).lower().split())


BELOW = ("gam cau", "duoi cau", "chui cau")
BESIDE = ("duong gom", "song hanh", "duong dan sinh")   # over the water such a street may have a bridge of its own


def words_of(route, start, fork, instructions):
    """(answer, certain) of the names of the streets in the instructions: [(sign, metre, name)]. Only a certain one speaks alone.

    An instruction counts when it stands near the fork, or when the road it leads to is still the one in the middle of
    the bridge.
    """
    name = plain(fork.name)
    middle = start + fork.meters + fork.length / 2.0
    last = max([metre for _, metre, _ in instructions if metre <= middle] or [None], key=lambda metre: -1.0 if metre is None else metre)
    for _, metre, street in instructions:
        if metre != last and not start - 60.0 <= metre <= start + fork.meters + 60.0:
            continue
        street = plain(street)
        if street.startswith(BELOW):
            return STAYS, True
        if street.startswith(BESIDE):
            return STAYS, fork.kind != forks.WATER
        if not street.startswith(("cau ", "ham ")) or fork.flags & forks.NAME_OF_STREET:
            continue
        if name and ((name + " ").startswith(street + " ") or (street + " ").startswith(name + " ")):
            return UP, True
        if street in name or name in street:
            return UP, False
    return NOT_SURE, False


def keep_of(route, start, fork, instructions):
    """What "keep left" and "keep right" say.

    At the fork both say something. Farther up the ramp the other map may have its own fork, so there a word to the side
    of the way that stays still speaks against going up, but one to the other side says nothing.
    """
    metre = min(60.0, fork.up.length, fork.stay.length)
    a, b = fork.up.place(metre), fork.stay.place(metre)
    if fork.up.distance(b) < APART_MIN_M:
        return NOT_SURE
    side = forks.turn(fork.direction, forks.heading(a, b))
    right = 20.0 < side < 160.0
    left = -160.0 < side < -20.0
    for sign, place, _ in instructions:
        if sign in KEEPS and (left or right):
            below = (sign == 7) == right
            if abs(place - start) <= 40.0:
                return STAYS if below else UP
            if below and 0.0 < place - start <= fork.meters:
                return STAYS
    return NOT_SURE


def begins_of(line, instructions):
    """The metre at which every instruction begins, or nothing where that cannot be told.

    By the book "interval" counts the points of the line. In the answers kept here every instruction has one point more
    than it says, so all later ones lie one point further back each time, up to kilometres. The lengths tell which way of
    counting is right, and without a fitting one the lengths alone are added up.
    """
    last = len(line.points) - 1
    for more in (0, 1):
        begins, added, end = [], 0, 0
        for item in instructions:
            first = item["interval"][0] + added
            if item.get("sign") not in (4, 5):
                added += more
            end = item["interval"][1] + added
            if end > last or abs(line.at[end] - line.at[first] - item["distance"]) > max(20.0, 0.1 * item["distance"]):
                break
            begins.append(line.at[first])
        if len(begins) == len(instructions) and end == last:
            return begins
    total = sum(item["distance"] for item in instructions)
    if not total or abs(total - line.length) > max(30.0, 0.03 * line.length):
        return []
    begins, done = [], 0.0
    for item in instructions:
        begins.append(done * line.length / total)
        done += item["distance"]
    return begins


def paths_of(name):
    """[(line, [(sign, metre, name of the street)])] of one answer."""
    with open(name, encoding="utf-8") as text:
        answer = json.load(text)
    answer = answer.get("answer", answer)
    found = []
    for path in (answer.get("paths") or []) if isinstance(answer, dict) else []:
        points = path.get("points")
        if isinstance(points, dict):
            points = [(pack.e5(item[1]), pack.e5(item[0])) for item in points.get("coordinates", ())]
        elif points:
            points = pack.polyline_decode(points)
        if not points or len(points) < 2:
            continue
        line = Line(points)
        told = [item for item in path.get("instructions", ()) if item.get("interval") and item.get("distance") is not None]
        found.append((line, [(item.get("sign"), metre, item.get("street_name") or "") for item, metre in zip(told, begins_of(line, told))]))
    return found


class Index(object):
    """The forks by place."""

    STEP = 100

    def __init__(self, items):
        self.cells = {}
        for item in items:
            self.cells.setdefault((item[1][0] // self.STEP, item[1][1] // self.STEP), []).append(item)

    def along(self, line):
        """The forks near a line, in no order."""
        found = {}
        for a, b in zip(line.points, line.points[1:]):
            for row in range(min(a[0], b[0]) // self.STEP - 1, max(a[0], b[0]) // self.STEP + 2):
                for column in range(min(a[1], b[1]) // self.STEP - 1, max(a[1], b[1]) // self.STEP + 2):
                    for item in self.cells.get((row, column), ()):
                        found[id(item)] = item
        return [Fork(item) for item in found.values()]


def turns_early(start, fork, instructions):
    """True when the instructions have a turn between the fork and the first part of the bridge: nobody turns there going up.

    An elevated road stands on the middle of the street below, so the lines alone cannot be trusted there. It is asked
    that the instructions are silent for its whole length. Nobody turns on an overpass either: the crossing in the middle
    of its length is the one below it.
    """
    elevated = fork.kind == forks.ELEVATED
    whole = elevated or fork.kind in (forks.OVERPASS, forks.TUNNEL)
    last = start + fork.meters + (fork.length if whole else min(fork.length, RAMP_M)) - TURN_FROM_M
    return any((sign in TURNS or elevated and sign in KEEPS) and start + TURN_FROM_M < metre < last for sign, metre, _ in instructions)


def answer_of(route, start, fork, instructions):
    """(answer, reason) of the lines and of the words of the instructions together."""
    answer, reason = side_of(route, start, fork)
    named, certain = words_of(route, start, fork, instructions)
    if answer == NOT_SURE:
        return (named, "its street bears the name") if certain else (answer, reason)
    if named not in (NOT_SURE, answer) or keep_of(route, start, fork, instructions) not in (NOT_SURE, answer):
        return NOT_SURE, "the lines and the instructions differ"
    if answer == UP and route.length - start < fork.meters + min(fork.length, ON_BRIDGE_M):
        return NOT_SURE, "the route ends before the bridge"
    if answer == UP and turns_early(start, fork, instructions):
        return NOT_SURE, "an instruction to turn on the way up"
    return answer, reason


def answers_for(line, index, instructions=()):
    """[(metre of the route, fork, answer, reason)] in the order of the ride, every pass of every fork."""
    found = []
    for fork in index.along(line):
        for start in passes(line, fork):
            found.append((start, fork) + answer_of(line, start, fork, instructions))
    return on_the_way_taken(sorted(found, key=lambda item: (item[0], item[1].point)))


def on_the_way_taken(answers):
    """The answers without the forks of the lane beside the bridge, for a rider who is up on it, and the other way round.

    The lane parts again, a few metres beside the route, and that place looks as if the route came through it. That ends with
    the other way: on a later round the rider may well be down there.
    """
    found = []
    for item in answers:
        point = item[1].point
        for begin, fork, answer, _ in found:
            if answer == NOT_SURE:
                continue
            taken, other = (fork.up, fork.stay) if answer == UP else (fork.stay, fork.up)
            if (item[0] - begin <= other.length + ONE_PASS_M
                    and other.distance(point) <= ON_OUR_LINE_M and taken.distance(point) >= BESIDE_OUR_LINE_M):
                break
        else:
            found.append(item)
    return found


def one_for_each_bridge(answers):
    """The answers without the forks that say the same bridge twice.

    A road has several places before one bridge where a lane leaves. Who goes up
    passes them all and can go wrong at the first one already, so that one
    speaks, but not where only a small street leaves. Who has left at one of
    them passes no other. Where a later place says up although an earlier one
    says stays the lines have misled, and nothing is said.
    """
    groups = []
    for item in answers:
        begin = item[0] + item[1].meters
        for group in groups:
            if abs(group[0][0] + group[0][1].meters - begin) <= SAME_BRIDGE_M and (group[0][1].kind == forks.TUNNEL) == (item[1].kind == forks.TUNNEL):
                group.append(item)
                break
        else:
            groups.append([item])
    found = []
    for group in groups:
        sure = [item for item in group if item[2] != NOT_SURE]
        if not sure:
            found.append(group[-1])
        elif sure[-1][2] == UP and any(item[2] == STAYS for item in sure):
            found.append(group[-1][:2] + (NOT_SURE, "two forks before one bridge differ"))
        elif sure[-1][2] == UP:
            found.append(next((item for item in sure if not item[1].flags & forks.SIDE_STREET), sure[-1]))
        else:
            found.append(sure[-1])
    # Who is up on a bridge does not pass a place on the ground before it ends.
    return [item if item[2] != UP or not any(
        other[2] == STAYS and item[0] < other[0] < item[0] + item[1].meters + item[1].length for other in found)
        else item[:2] + (NOT_SURE, "it is on the ground before the bridge ends") for item in found]


def main(argv):
    index = Index(forks.read_forks(argv[1]))
    names = [name for pattern in argv[2:] for name in sorted(glob.glob(pattern))]
    seen, counts, reasons, table = set(), {}, {}, {}
    passed = 0
    for name in names:
        for line, instructions in paths_of(name):
            if tuple(line.points) in seen:
                continue
            seen.add(tuple(line.points))
            every = answers_for(line, index, instructions)
            passed += len(every)
            for start, fork, answer, reason in one_for_each_bridge(every):
                pack.bump(counts, (fork.kind, answer))
                pack.bump(reasons, (answer, reason))
                alone = side_of(line, start, fork)[0]
                early = STAYS if turns_early(start, fork, instructions) else NOT_SURE
                for label, other in (("name", words_of(line, start, fork, instructions)),
                                     ("keep left or right", keep_of(line, start, fork, instructions)), ("turn on the way up", early)):
                    if other != NOT_SURE:
                        pack.bump(table, (label, alone, other))
    print("%d different routes, %d passes of a fork, %d bridges and tunnels" % (len(seen), passed, sum(counts.values())))
    for title, numbers in (("kind and answer", counts), ("answer and reason", reasons), ("the lines alone against the instructions: what is looked at, lines, instructions", table)):
        print(title)
        for key in sorted(numbers, key=str):
            print("%8d  %s" % (numbers[key], ", ".join(str(part) for part in key)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
