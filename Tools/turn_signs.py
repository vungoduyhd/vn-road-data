#!/usr/bin/env python3
"""The turns that a sign forbids, or the only one that it allows.

OpenStreetMap has such a sign as a relation of type=restriction: the road one
comes from, the junction or a short piece of road between the two (via), the
road one may not turn into, for whom the sign is not (except) and at which
hours it counts. This makes one line of the pack out of each, the T lines that
the head of build_vn_pack.py describes.

What is left out, and counted in the report: relations with a missing road,
roads that do not meet or are still being built, a road that nobody can arrive
by, a kind that does not fit the shape of the turn, conditions other than days
and hours (weights, heights), signs for lorries, buses or taxis alone, and
those that except both cars and motorbikes. A wrong sign is worse than none.

Python 3.12, standard library only.
"""

import heapq
import math
import re

KINDS = {
    "no_left_turn": "noLeftTurn", "no_right_turn": "noRightTurn",
    "no_straight_on": "noStraightOn", "no_u_turn": "noUTurn",
    "only_left_turn": "onlyLeftTurn", "only_right_turn": "onlyRightTurn",
    "only_straight_on": "onlyStraightOn", "only_u_turn": "onlyUTurn",
}
WHO = ("all", "cars", "motorbikes")
# (smallest, largest) turn in degrees, right is positive. Generous, because
# junctions are crooked.
SHAPES = {
    "left_turn": (-172.0, -12.0),
    "right_turn": (12.0, 172.0),
    "straight_on": (-65.0, 65.0),
}
U_TURN_FROM = 115.0              # a U turn bends at least this much
LOOK_M = 25.0                    # over so many metres a heading is taken
JOIN_M = 35.0                    # closer signs that say the same are one sign
JOIN_DEGREES = 45.0
EARTH_RADIUS_M = 6371008.8
DAYS = ("mo", "tu", "we", "th", "fr", "sa", "su")
NOT_YET_ROADS = (None, "construction", "proposed")

_DAY = "(?:mo|tu|we|th|fr|sa|su)"
_RULE = re.compile(r"^(?:(%s(?:-%s)?(?:,%s(?:-%s)?)*)\s*)?(.*)$"
                   % (_DAY, _DAY, _DAY, _DAY))
_SPAN = re.compile(r"^([0-9]{1,2}):([0-9]{2})-([0-9]{1,2}):([0-9]{2})$")
HOURS_RE = re.compile(
    r"^(always|[1-7]+/\d{4}-\d{4}(,\d{4}-\d{4})*"
    r"(\+[1-7]+/\d{4}-\d{4}(,\d{4}-\d{4})*)*)$")


# --------------------------------------------------------------------------
# What the tags say: which turn, for whom, when
# --------------------------------------------------------------------------

def excepted(text):
    """(motorbikes are excepted, cars are excepted). The map has motorbikes
    in many spellings: motorcyle, motorycle, motorbike."""
    bikes = cars = False
    for word in re.split(r"[;,\s]+", (text or "").strip().lower()):
        if word in ("motorcar", "car", "motor_vehicle", "vehicle"):
            cars = True
            bikes = bikes or word in ("motor_vehicle", "vehicle")
        elif word.startswith("motor") and ("cy" in word or "yc" in word
                                           or "bike" in word):
            bikes = True
    return bikes, cars


def read_hours(text):
    """The hours as the pack has them, "always" for no condition, or None when
    it is not made of days and hours alone."""
    text = (text or "").strip().lower()
    while text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    if not text:
        return "always"
    # "Fr 18:00-24:00, Sa-Su 00:00-24:00": a comma ends the rule there, too.
    text = re.sub(r"(?<=\d)\s*,\s*(?=[a-z])", ";", text)
    found = {}
    for rule in text.split(";"):
        rule = re.sub(r"\s*([-,])\s*", r"\1", rule.strip())
        if not rule:
            continue
        match = _RULE.match(rule)
        days = set()
        for piece in (match.group(1) or "mo-su").split(","):
            first, _, last = piece.partition("-")
            first, last = DAYS.index(first), DAYS.index(last or first)
            last += 7 if last < first else 0
            days.update(day % 7 for day in range(first, last + 1))
        spans = set()
        for piece in (match.group(2) or "00:00-24:00").split(","):
            span = _span_of(piece)
            if span is None:
                return None
            spans.add(span)
        name = "".join(str(day + 1) for day in sorted(days))
        # "06:00-09:00; 16:00-19:00": both are meant.
        found.setdefault(name, set()).update(spans)
    if not found:
        return None
    if all(spans == {(0, 2400)} for spans in found.values()) and (
            set("".join(found)) == set("1234567")):
        return "always"
    return "+".join("%s/%s" % (days, ",".join(
        "%04d-%04d" % span for span in sorted(found[days])))
        for days in sorted(found))


def _span_of(text):
    """(from, to) as 630 and 2400, or None when these are no hours."""
    match = _SPAN.match(text.strip())
    if match is None:
        return None
    a, b, c, d = (int(part) for part in match.groups())
    if a > 23 or c > 24 or b > 59 or d > 59 or (c == 24 and d):
        return None
    if (c, d) == (23, 59):
        c, d = 24, 0             # people write 23:59 and mean midnight
    return None if (a, b) == (c, d) else (a * 100 + b, c * 100 + d)


def split_rules(value):
    """[(turn, condition)] of a value like "no_left_turn @ (06:00-09:00;
    16:00-19:00); no_u_turn @ (Sa)", the condition "" when there is none."""
    rules, depth, start = [], 0, 0
    for index, letter in enumerate(value + ";"):
        depth += (letter == "(") - (letter == ")")
        if letter == ";" and (depth <= 0 or index == len(value)):
            piece = value[start:index].strip()
            start = index + 1
            match = re.match(r"^([a-z_]+)\s*(?:@\s*)?(.*)$", piece, re.S)
            if match:
                rules.append((match.group(1), match.group(2).strip()))
            elif piece:
                rules.append((piece, ""))
    return rules


def rules_of(tags, count):
    """[(turn, who, hours)] that a relation orders for cars and motorbikes."""
    if "motorcar" in tags or "motorcycle" in tags:
        count("tags that contradict each other")
        return []
    bikes_free, cars_free = excepted(tags.get("except"))
    found = set()
    known = False
    for key, who in (("restriction", None),
                     ("restriction:motorcycle", "motorbikes"),
                     ("restriction:motorcar", "cars")):
        if who is None:
            who = ("all" if not (bikes_free or cars_free) else
                   "cars" if not cars_free else
                   "motorbikes" if not bikes_free else None)
        timed = set()
        for name in (key + ":conditional", key):
            if name not in tags:
                continue
            known = True
            if who is None:
                count("neither for cars nor for motorbikes")
                continue
            for turn, condition in split_rules(tags[name].strip()):
                if turn not in KINDS:
                    count("a kind of restriction that is not known")
                    continue
                hours = read_hours(condition)
                if hours is None:
                    count("a condition other than days and hours")
                if hours != "always":
                    timed.add(turn)
                elif turn in timed:
                    continue     # editors ask for the plain tag as well
                if hours is None:
                    continue     # and it must not make this one an "always"
                found.add((turn, who, hours))
    if not known:
        count("for lorries, buses or taxis alone")
    return sorted(found)


# --------------------------------------------------------------------------
# Where, and in which direction
# --------------------------------------------------------------------------

def metres(a, b):
    north = math.radians(b[0] - a[0])
    east = (math.radians(b[1] - a[1])
            * math.cos(math.radians((a[0] + b[0]) / 2.0)))
    return EARTH_RADIUS_M * math.hypot(north, east)


def bearing(a, b):
    north = b[0] - a[0]
    east = (b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2.0))
    return math.degrees(math.atan2(east, north)) % 360.0


def turn_between(before, after):
    """Degrees from one heading to the next, right is positive."""
    return (after - before + 540.0) % 360.0 - 180.0


def point_along(line, reach):
    """The point so many metres along a line, or its end when it is shorter."""
    gone = 0.0
    for a, b in zip(line, line[1:]):
        size = metres(a, b)
        if gone + size >= reach and size > 0:
            share = (reach - gone) / size
            return (a[0] + (b[0] - a[0]) * share,
                    a[1] + (b[1] - a[1]) * share)
        gone += size
    return line[-1]


def direction_of(tags):
    """1: only as drawn, -1: only against it, 0: both ways, also when that is
    for motorbikes alone."""
    if tags.get("oneway:motorcycle", "").strip().lower() == "no":
        return 0
    value = tags.get("oneway", "").strip().lower()
    if value in ("-1", "reverse"):
        return -1
    if value in ("yes", "true", "1"):
        return 1
    if value in ("no", "false", "0"):
        return 0
    return int(tags.get("junction", "").strip().lower() in (
        "roundabout", "circular")
        or tags.get("highway") in ("motorway", "motorway_link"))


def lines_from(nodes, node, places, allowed):
    """The lines that start at the node and follow the road away from it, in
    the allowed directions. Two when the node lies inside the road."""
    lines = []
    for index, other in enumerate(nodes):
        if other != node:
            continue
        for step in (1, -1):
            if step not in allowed:
                continue
            part = nodes[index:] if step == 1 else nodes[index::-1]
            if len(part) > 1 and all(n in places for n in part):
                lines.append([places[n] for n in part])
    return lines


def lines_there(road, node, places):
    """The ways to arrive at the node by this road, seen from the node."""
    direction = direction_of(road[0])
    return lines_from(road[1], node, places,
                      (-direction,) if direction else (1, -1))


def lines_away(road, node, places):
    """The ways to go on by this road. A sign can also stand before a one way
    street that comes the other way: then its direction counts all the same."""
    direction = direction_of(road[0])
    return (direction and lines_from(road[1], node, places, (direction,))
            or lines_from(road[1], node, places, (1, -1)))


def length_between(start, end, roads, places):
    """Metres from one node to another over these roads, None without a way."""
    beside = {}
    for _, nodes in roads:
        for a, b in zip(nodes, nodes[1:]):
            if a in places and b in places:
                size = metres(places[a], places[b])
                beside.setdefault(a, []).append((b, size))
                beside.setdefault(b, []).append((a, size))
    todo, done = [(0.0, start)], set()
    while todo:
        gone, node = heapq.heappop(todo)
        if node == end:
            return gone
        if node in done:
            continue
        done.add(node)
        for other, size in beside.get(node, ()):
            heapq.heappush(todo, (gone + size, other))
    return None


def for_whom(who, tags, no_motorbikes):
    """Who has to look at a sign beside this road, None for nobody. A road for
    cars often runs beside one for motorbikes, and each has its own signs."""
    cars = who != "motorbikes" and "no" != (
        tags.get("motorcar") or tags.get("motor_vehicle"))
    motorbikes = who != "cars" and not no_motorbikes(tags)
    return ("all" if cars and motorbikes else "cars" if cars else
            "motorbikes" if motorbikes else None)


def fits(turn, degrees):
    """Whether the shape of the turn is the one that the kind names."""
    if turn.endswith("u_turn"):
        return abs(degrees) >= U_TURN_FROM
    low, high = SHAPES[turn.partition("_")[2]]
    return low <= degrees <= high


def meeting_points(start, end, via_nodes, via_roads):
    """(node where the first road ends, node where the last one begins)."""
    if via_nodes:
        return via_nodes[0], via_nodes[0]
    between = set(node for _, nodes in via_roads for node in nodes)
    here = [node for node in (start[1][0], start[1][-1]) if node in between]
    there = [node for node in (end[1][0], end[1][-1]) if node in between]
    if not here or not there:
        return None, None
    return here[0], next((node for node in there if node != here[0]), there[0])


def signs_of(members, rules, places, roads, no_motorbikes, count):
    """The signs of one relation, see join_signs for their form."""
    roles = {"from": [], "to": []}
    via_nodes, via_roads = [], []
    for kind, number, role in members:
        if kind == "way" and role in roles:
            roles[role].append(number)
        elif role == "via":
            (via_nodes if kind == "node" else via_roads).append(number)
    if not (roles["from"] and roles["to"] and (via_nodes or via_roads)):
        count("a member is missing in the relation")
        return []
    if any(number not in roads
           for number in roles["from"] + roles["to"] + via_roads):
        count("a road is not in the file")
        return []
    between = [roads[number] for number in via_roads]
    signs = []
    for start in (roads[number] for number in roles["from"]):
        for end in (roads[number] for number in roles["to"]):
            if (start[0].get("highway") in NOT_YET_ROADS
                    or end[0].get("highway") in NOT_YET_ROADS):
                count("a road that is not there yet")
                continue
            here, there = meeting_points(start, end, via_nodes, between)
            length = (0.0 if via_nodes else
                      length_between(here, there, between, places))
            if (here not in start[1] or there not in end[1]
                    or here not in places or length is None):
                count("the roads do not meet")
                continue
            coming = lines_there(start, here, places)
            going = lines_away(end, there, places)
            if not coming or not going:
                count("nobody can arrive that way")
                continue
            if len(coming) > 1 or (len(going) > 1 and start is not end):
                count("the road goes on behind the junction, so the way is "
                      "not certain")
                continue
            before = bearing(point_along(coming[0], LOOK_M), coming[0][0])
            after = bearing(going[0][0], point_along(going[0], LOOK_M))
            for turn, who, hours in rules:
                who = for_whom(who, start[0], no_motorbikes)
                if who is None:
                    count("a road that they may not use")
                elif fits(turn, turn_between(before, after)):
                    signs.append((
                        KINDS[turn], int(round(places[here][0] * 1e5)),
                        int(round(places[here][1] * 1e5)),
                        int(before + 0.5) % 360, int(after + 0.5) % 360,
                        int(length + 0.5), who, hours))
                else:
                    count("the shape of the turn is another one")
    return signs


def turn_signs(places, roads, relations, no_motorbikes):
    """The signs of all relations, sorted, and a report about them.

    places: node id -> (lat, lon), roads: way id -> (tags, node ids),
    relations: [(id, tags, [(type, id, role)])]. no_motorbikes tells from the
    tags of a road that motorbikes may not ride there.
    """
    left_out = {}

    def count(reason):
        left_out[reason] = left_out.get(reason, 0) + 1

    signs = []
    used = 0
    for _, tags, members in sorted(relations, key=lambda item: item[0]):
        rules = rules_of(tags, count)
        found = (signs_of(members, rules, places, roads, no_motorbikes, count)
                 if rules else [])
        used += bool(found)
        signs += found
    joined = join_signs(signs)
    return joined, {"relations": len(relations), "relations_used": used,
                    "before_joining": len(signs), "written": len(joined),
                    "left_out": left_out}


def join_signs(signs):
    """One sign for all that say the same to somebody who comes the same way.

    A wide street has a relation for each of its carriageways, and all of them
    name one sign. The place that one reaches first stays. A sign is (kind,
    lat5, lon5, heading, heading of the turn, metres, who, hours).
    """
    cells = {}
    for sign in sorted(set(signs)):
        kind, lat, lon, heading, after, _, who, hours = sign
        same = None
        for row in range(lat // 100 - 1, lat // 100 + 2):
            for column in range(lon // 100 - 1, lon // 100 + 2):
                for other in cells.get((kind, who, hours, row, column), ()):
                    if (metres((lat / 1e5, lon / 1e5),
                               (other[1] / 1e5, other[2] / 1e5)) <= JOIN_M
                            and abs(turn_between(other[3], heading))
                            <= JOIN_DEGREES
                            and abs(turn_between(other[4], after))
                            <= JOIN_DEGREES):
                        same = other
        if same is not None:
            if same[1:3] == (lat, lon) or abs(turn_between(heading, bearing(
                    (lat, lon), same[1:3]))) >= 90.0:
                continue
            cells[(kind, who, hours, same[1] // 100, same[2] // 100)].remove(
                same)
        cells.setdefault((kind, who, hours, lat // 100, lon // 100),
                         []).append(sign)
    return sorted(sign for near in cells.values() for sign in near)
