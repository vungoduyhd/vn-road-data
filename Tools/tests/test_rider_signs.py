"""The signs that riders write down: from the server's list to the S lines.

All signs here are made up, at places that everybody knows: the market of Ben
Thanh in Ho Chi Minh City and the lake of Hoan Kiem in Ha Noi. No test asks the
living server, a small one on this computer plays it.
"""

import math
import os
import random
import re
import socket
import threading
import time
import unittest
from unittest import mock

import test_hourly
from pack_support import OsmXml, PackTestCase, builder, stamp

import hourly
import pack_changes
import rider_signs

HOUR = 3600
WEEK = 7 * 24 * HOUR
MONDAY = 1798390800              # so 2026-12-28 begins in Vietnam
TODAY = time.strftime("%Y-%m-%d")
STAMP = stamp()
BEN_THANH = 1077250, 10669800
HOAN_KIEM = 2102850, 10585420
NORTH = 1.0 / 111195.08
CREDIT = ("M\u1ed9t s\u1ed1 bi\u1ec3n b\u00e1o do ng\u01b0\u1eddi d\u00f9ng "
          "NaviTap ghi l\u1ea1i.")
SORRY = b"<!DOCTYPE html>\n<title>Error 1101</title>\n<p>Worker threw</p>\n"


def line(place=BEN_THANH, **fields):
    """A line of the list: 50 for motorbikes, on the way to the east. Another
    kind has no number and is for all."""
    values = dict(kind="limit", kmh=50, lat5=place[0], lon5=place[1],
                  heading=90, vehicle="motorbike", reports=1)
    assert set(fields) <= set(values), fields
    if fields.get("kind", "limit") != "limit":
        values.update(kmh=0, vehicle="all")
    values.update(fields)
    return "\t".join(str(value) for value in values.values())


def listing(*lines, head="# NaviTap signs 2"):
    return "".join(text + "\n" for text in (head,) + lines).encode("utf-8")


def many(count):
    """So many signs, every 500 of them along a road of their own, the first one
    past the market. A town begins behind each number, so none of them is joined
    with another."""
    return [line((1077240 + 90 * (number // 500), 10669550 + number % 500),
                 **({"kind": "town"} if number % 2 else {}))
            for number in range(count)]


def spot(north, east, place=BEN_THANH):
    """A position so many metres from this place."""
    lat, lon = place[0] / 1e5, place[1] / 1e5
    return (lat + north * NORTH,
            lon + east * NORTH / math.cos(math.radians(lat)))


# --------------------------------------------------------------------------

class ListTests(unittest.TestCase):

    def read(self, *lines):
        return rider_signs.read_list(listing(*lines))

    def test_what_a_line_says(self):
        signs, left_out = self.read(
            line(HOAN_KIEM, kind="townEnd", heading=0, reports=12),
            line(kind="town", heading=359),
            line(kmh=120, vehicle="car"), line(kmh=20))
        self.assertEqual(signs, [
            (0, 20, 1077250, 10669800, 90, 1, 1),
            (0, 120, 1077250, 10669800, 90, 2, 1),
            (1, 0, 1077250, 10669800, 359, 0, 1),
            (2, 0, 2102850, 10585420, 0, 0, 12)])
        self.assertEqual(left_out, {})

    def test_a_wrong_line_is_left_out_and_the_others_count(self):
        """Strangers write them. The reason is for the log that everybody can
        read, so it never says what was in the line."""
        good = line(HOAN_KIEM)
        for reason, wrong in (
                ("another number of fields than seven", "limit"),
                ("another number of fields than seven", line() + "\t"),
                ("another number of fields than seven",
                 line() + "\t2026-12-27\t2026-12-27\tL\u00ea L\u1ee3i"),
                ("a kind or a vehicle that is not known", line(kind="Limit")),
                ("a kind or a vehicle that is not known", line(kind="")),
                ("a kind or a vehicle that is not known", line(vehicle="bus")),
                ("a kind or a vehicle that is not known", line(vehicle="0")),
                ("a sign for somebody else", line(vehicle="all")),
                ("a sign for somebody else",
                 line(kind="town", vehicle="motorbike")),
                ("a sign for somebody else",
                 line(kind="townEnd", vehicle="car")),
                ("a number that is none", line(kmh="")),
                ("a number that is none", line(kmh="5O")),
                ("a number that is none", line(kmh="050")),
                ("a number that is none", line(kmh="50.0")),
                ("a number that is none", line(kmh="+50")),
                ("a number that is none", line(kmh="\u0665\u0660")),
                ("a number that is none", line(kmh=" 50")),
                ("a number that is none", line(kmh="-50")),
                ("a number that is none", line(lat5="10.7725")),
                ("a number that is none", line(lon5="nan")),
                ("a number that is none", line(heading="-1")),
                ("a number that is none", line(reports="1e3")),
                ("a number that is none", line(reports="9" * 5000)),
                ("a limit that no sign has", line(kmh=0)),
                ("a limit that no sign has", line(kmh=10)),
                ("a limit that no sign has", line(kmh=55)),
                ("a limit that no sign has", line(kmh=130)),
                ("a limit that no sign has", line(kind="town", kmh=50)),
                ("a limit that no sign has", line(kind="townEnd", kmh=60)),
                ("outside of Vietnam", line((829999, 10669800))),
                ("outside of Vietnam", line((2350001, 10669800))),
                ("outside of Vietnam", line((1077250, 10209999))),
                ("outside of Vietnam", line((1077250, 10960001))),
                ("outside of Vietnam", line((10669800, 1077250))),
                ("a direction that is none", line(heading=360)),
                ("a number of reports that cannot be", line(reports=0)),
                ("a number of reports that cannot be", line(reports=1000000)),
                ("a number that is none", line() + "\rH signs 0"),
                ("the same sign once more", good)):
            with self.subTest(wrong=wrong[:80]):
                signs, left_out = self.read(good, wrong)
                self.assertEqual(len(signs), 1)
                self.assertEqual(signs[0][2:4], HOAN_KIEM)
                self.assertEqual(left_out, {reason: 1})
        blob = listing(good) + line().encode("utf-8")[:-2] + b"\xff\n"
        signs, left_out = rider_signs.read_list(blob)
        self.assertEqual((len(signs), left_out),
                         (1, {"letters that are none": 1}))

    def test_what_just_counts(self):
        for right in (line((830000, 10210000)), line((2350000, 10960000)),
                      line(heading=0), line(heading=359),
                      line(reports=999999)):
            self.assertEqual(self.read(right)[1], {}, right)

    def test_what_is_no_list(self):
        for blob in (b"", b"\n", SORRY, b'{"error": "closed"}',
                     line().encode("utf-8") + b"\n",
                     listing(line(), head="# NaviTap signs 1"),
                     listing(line(), head="\ufeff# NaviTap signs 2"),
                     listing(line(), head="# NaviTap signs 20")):
            with self.assertRaisesRegex(rider_signs.NotAList, "not begin"):
                rider_signs.read_list(blob)
        # The server speaks another language, so the signs must not vanish.
        with self.assertRaisesRegex(rider_signs.NotAList, "none of its 2"):
            self.read("limit 50", "town 0")

    def test_a_list_without_signs(self):
        for blob in (listing(), listing().rstrip(), listing("# nobody yet")):
            self.assertEqual(rider_signs.read_list(blob), ([], {}))

    def test_no_more_than_20000_lines(self):
        lines = [line((1000000 + number, 10669800))
                 for number in range(20001)]
        self.assertEqual(len(self.read(*lines[1:])[0]), 20000)
        with self.assertRaisesRegex(rider_signs.NotAList, "over 20000 lines"):
            self.read(*lines)


# --------------------------------------------------------------------------

def is_inside(rings, lon, lat):
    """As osmium counts: every border that is crossed on the way out."""
    inside = False
    for ring in rings:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
            if (y1 > lat) != (y2 > lat) and lon < (
                    x1 + (lat - y1) / (y2 - y1) * (x2 - x1)):
                inside = not inside
    return inside


def rings_of(text):
    """The rings of a .poly file. There is none with a hole in it."""
    name, *lines = text.rstrip("\n").split("\n")
    assert name and lines.pop() == "END", text
    rings = []
    while lines:
        assert lines.pop(0).strip(), "the name of a ring"
        end = lines.index("END")
        rings.append([tuple(float(value) for value in corner.split())
                      for corner in lines[:end]])
        assert rings[-1][0] == rings[-1][-1] and end >= 4, "not closed"
        del lines[:end + 1]
    assert rings, "osmium would not take that"
    return rings


class BesideTests(unittest.TestCase):
    """The road runs past the market from the west to the east."""

    def counts(self, sign, line=((0, -300), (0, 300)), **tags):
        """Whether a sign (metres north, metres east, heading) counts."""
        north, east, heading = sign
        lat, lon = spot(north, east)
        entry = (0, 50, round(lat * 1e5), round(lon * 1e5), heading, 1, 1)
        road = (dict({"highway": "residential"}, **tags),
                [where and spot(*where) for where in line])
        return entry in rider_signs.beside_a_road([entry], [road])[0]

    def test_how_far_beside_the_road(self):
        for north, east, expected in ((0, 0, True), (23, 0, True),
                                      (-23, 200, True), (27, 0, False),
                                      (-27, -200, False), (0, 323, True),
                                      (0, 327, False), (0, -327, False)):
            self.assertEqual(self.counts((north, east, 90)), expected,
                             (north, east))

    def test_the_direction_of_the_road(self):
        for heading, expected in ((90, True), (51, True), (129, True),
                                  (49, False), (131, False), (0, False),
                                  (180, False), (270, True), (231, True),
                                  (309, True), (229, False), (311, False)):
            self.assertEqual(self.counts((5, 0, heading)), expected, heading)

    def test_a_road_with_one_direction(self):
        for tags, east, west in (
                ({"oneway": "yes"}, True, False),
                ({"oneway": "-1"}, False, True),
                ({"junction": "roundabout"}, True, False),
                ({"oneway": "yes", "oneway:motorcycle": "no"}, True, True)):
            self.assertEqual((self.counts((5, 0, 90), **tags),
                              self.counts((5, 0, 270), **tags)),
                             (east, west), tags)

    def test_what_is_a_road(self):
        for highway, expected in (
                ("motorway", True), ("trunk_link", True), ("road", True),
                ("unclassified", True), ("living_street", True),
                ("service", True), ("track", True), ("path", True),
                ("footway", False), ("steps", False), ("proposed", False),
                ("construction", False)):
            self.assertEqual(self.counts((5, 0, 90), highway=highway),
                             expected, highway)
        self.assertFalse(rider_signs.beside_a_road(
            [(0, 50) + BEN_THANH + (90, 1, 1)],
            [({"railway": "rail"}, [spot(0, -300), spot(0, 300)])])[0])

    def test_a_road_across_the_edge_of_a_cell(self):
        """The signs wait in cells of a grid. Five metres are five metres,
        also from one cell to the next."""
        for sign, heading, start, end in (
                ((1077295, 10669850), 90, (1077300, 10669820),
                 (1077300, 10669880)),
                ((1077305, 10669850), 90, (1077299, 10669820),
                 (1077299, 10669880)),
                ((1077250, 10669895), 0, (1077220, 10669900),
                 (1077280, 10669900)),
                ((1077250, 10669905), 0, (1077220, 10669899),
                 (1077280, 10669899))):
            signs = [(0, 50) + sign + (heading, 1, 1)]
            road = {"highway": "residential"}, [
                (lat5 / 1e5, lon5 / 1e5) for lat5, lon5 in (start, end)]
            self.assertIn(signs[0],
                          rider_signs.beside_a_road(signs, [road])[0])

    def test_a_place_of_the_road_that_is_not_known(self):
        self.assertTrue(self.counts((5, 0, 90), (None, (0, -9), (0, 9))))
        self.assertFalse(self.counts((5, 0, 90), ((0, -9), None, (0, 9))))
        for heading in (0, 90):
            self.assertFalse(self.counts((5, 0, heading), ((0, 0), (0, 0))))

    def test_a_bend_counts_with_the_direction_that_it_has_there(self):
        bend = ((0, -300), (0, 0), (300, 0))
        for sign, expected in (((0, -100, 90), True), ((100, 0, 0), True),
                               ((0, -100, 0), False), ((100, 0, 90), False)):
            self.assertEqual(self.counts(sign, bend), expected, sign)

    def test_the_pieces_of_the_map_around_the_signs(self):
        """Nothing within 400 m of a sign is missing, and what is far from all
        of them is not there. Two signs close to each other share their pieces:
        what lay in two rings would be outside."""
        chance = random.Random(1)
        for place in (BEN_THANH, HOAN_KIEM, (1099999, 10650000)):
            places = [place, (place[0] + 210, place[1] - 330),
                      (place[0] + 777, place[1]),
                      (place[0], place[1] + 6000)]
            text = rider_signs.surroundings(
                [(0, 50) + where + (90, 1, 1) for where in places])
            rings = rings_of(text)
            for _ in range(500):
                lat, lon = spot(chance.uniform(-399, 399),
                                chance.uniform(-399, 399),
                                chance.choice(places))
                self.assertTrue(is_inside(rings, lon, lat), (lat, lon))
            for east in (-3000, 3000):
                lat, lon = spot(0, east, place)
                self.assertFalse(is_inside(rings, lon, lat))


class AlongTests(unittest.TestCase):
    """Riders tap up to some hundred metres behind a sign. The same road runs
    past the market here, and the places are metres north and east of it."""

    ROAD = ((0, -1000), (0, 1000))
    HALVES = ((0, -1000), (0, 200)), ((0, 200), (0, 1000))

    def joined(self, *signs, roads=(ROAD,), tags=()):
        """signs: (metres east, further fields). A place in two numbers is one
        north and east. Comes back: (which of the signs, its reports), sorted.
        """
        entries = []
        for place, *fields in signs:
            north, east = place if isinstance(place, tuple) else (3, place)
            fields = dict(dict(kind=0, kmh=50, heading=90, vehicle=1,
                               reports=1), **(fields[0] if fields else {}))
            lat, lon = spot(north, east)
            entries.append((
                fields["kind"], fields["kmh"], round(lat * 1e5),
                round(lon * 1e5), fields["heading"], fields["vehicle"],
                fields["reports"]))
        tags = list(tags) + [{}] * (len(roads) - len(tags))
        found, self.lost = rider_signs.join_along(
            *rider_signs.beside_a_road(entries, [
                (dict({"highway": "primary"}, **more), [spot(*where) for where
                                                        in road])
                for road, more in zip(roads, tags)]))
        self.assertEqual(found, sorted(found))
        places = [entry[:6] for entry in entries]
        return sorted((places.index(sign[:6]), sign[6]) for sign in found)

    def test_they_become_one_where_one_meets_the_first(self):
        self.assertEqual(self.joined((120,), (0,), (390,)), [(1, 1)])
        # Those who ride to the west meet the one in the east first.
        west = {"heading": 270}
        self.assertEqual(self.joined((120, west), (0, west), (390, west)),
                         [(2, 1)])

    def test_nobody_makes_two_days_out_of_one_evening(self):
        """The server has counted the days of each. Two signs of one day may
        have come in the same evening, from one person."""
        days = [{"reports": count} for count in range(6)]
        for signs, expected in (
                (((0,), (100,), (200,)), (0, 1)),
                (((0, days[3]), (100, days[2])), (0, 3)),
                (((0, days[2]), (100,)), (0, 2)),
                # Nor do two evenings move what others have written down on
                # five days, which would hold 390 m too early then.
                (((0,), (390, days[5])), (1, 5)),
                (((0, days[2]), (390, days[5])), (1, 5)),
                (((0,), (200, days[2]), (300, days[5])), (2, 5)),
                # Of several with as many it is the one that is met first.
                (((0,), (100, days[3]), (200, days[3])), (1, 3))):
            self.assertEqual(self.joined(*signs), [expected], signs)
        # How far they reach is counted from the first one all the same.
        self.assertEqual(self.joined((0,), (200, days[2]), (500,)),
                         [(1, 2), (2, 1)])

    def test_how_far_along_the_road(self):
        """Counted from the first one, or a road full of signs were one."""
        self.assertEqual(self.joined((0,), (396,)), [(0, 1)])
        self.assertEqual(self.joined((0,), (404,)), [(0, 1), (1, 1)])
        self.assertEqual(self.joined((-300,), (0,), (300,), (600,)),
                         [(0, 1), (2, 1)])
        # 300 m as the crow flies, and 500 m on the way around a bend.
        bow = tuple((200 - 200 * math.cos(turn / 9), 200 * math.sin(turn / 9))
                    for turn in range(29))
        self.assertEqual(self.joined((bow[0],), (bow[14], {"heading": 0}),
                                     (bow[26], {"heading": 285}),
                                     roads=(bow,)), [(0, 1), (2, 1)])

    def test_only_what_says_the_same(self):
        for other in ({"kmh": 60}, {"vehicle": 2}, {"heading": 270},
                      {"kind": 1, "kmh": 0, "vehicle": 0},
                      {"kind": 2, "kmh": 0, "vehicle": 0}):
            self.assertEqual(self.joined((0,), (100, other)),
                             [(0, 1), (1, 1)], other)
        town = {"kind": 1, "kmh": 0, "vehicle": 0}
        self.assertEqual(self.joined((0, town), (100, town)), [(0, 1)])
        self.assertEqual(self.joined((0, town), (100, dict(town, kind=2))),
                         [(0, 1), (1, 1)])

    def test_something_else_between_them(self):
        """It ends the first number for those who heed it, as in the app."""
        town = {"kind": 1, "kmh": 0, "vehicle": 0}
        cars = {"kmh": 60, "vehicle": 2}
        for same, between, is_one in (
                ({}, {"kmh": 60}, False), ({}, town, False),
                ({}, dict(town, kind=2), False), (town, {}, False),
                (town, cars, False), (cars, dict(cars, kmh=80), False),
                # A low number for cars counts for motorbikes, too.
                ({"kmh": 60}, dict(cars, kmh=50), False),
                ({"kmh": 40}, cars, True), ({}, dict(cars, kmh=50), True),
                (cars, {}, True), ({}, {"kmh": 60, "heading": 270}, True)):
            self.assertEqual(
                self.joined((0, same), (100, between), (200, same)),
                [(0, 1), (1, 1)] if is_one else [(0, 1), (1, 1), (2, 1)],
                (same, between))

    def test_two_numbers_at_one_place(self):
        """The one that came on more days stays, and with as many the lower one.
        It does not matter which of them one meets first."""
        def sign(place, kmh, reports=1, **more):
            return place, dict(more, kmh=kmh, reports=reports)

        for here, there in ((0, 58), (58, 0), (0, 0)):
            for signs, stays in (
                    ((sign(here, 50, 3), sign(there, 120, 2)), 0),
                    ((sign(here, 50, 2), sign(there, 120, 3)), 1),
                    ((sign(here, 50, 2), sign(there, 120, 2)), 0),
                    ((sign(here, 120), sign(there, 50)), 1)):
                self.assertEqual([one for one, _ in self.joined(*signs)],
                                 [stays], signs)
                self.assertEqual(self.lost, 1)
        # So far apart it is another sign. So it is one for another vehicle,
        # for those who come the other way, or for the road beside this one.
        for other in (sign(62, 120), sign(9, 60, vehicle=2),
                      sign(9, 60, heading=270), sign((14, 9), 60),
                      sign(9, 0, kind=1, vehicle=0)):
            self.assertEqual(self.joined(sign(0, 50, 5), other, roads=(
                self.ROAD, ((14, -1000), (14, 1000)))),
                [(0, 5), (1, 1)], other)
            self.assertEqual(self.lost, 0)
        # A corner ends the road.
        self.assertEqual(self.joined(
            sign(190, 50, 5), sign((20, 200), 60, heading=0),
            roads=(((0, -1000), (0, 200), (400, 200)),)), [(0, 5), (1, 1)])

    def test_two_numbers_when_all_that_say_the_same_are_one(self):
        """What counts is the place and the days that a sign has then."""
        def signs(*places):
            return [(east, {"kmh": kmh, "reports": reports})
                    for east, kmh, reports in places]

        for given, expected, lost in (
                # The 60 stands far behind the 50.
                (((0, 50, 2), (30, 60, 1), (200, 60, 3)), [(0, 2), (2, 3)], 0),
                # All that belongs to the wrong one goes with it.
                (((0, 50, 3), (30, 60, 2), (300, 60, 1)), [(0, 3)], 2),
                # Nothing stands between the two 50 any more.
                (((0, 50, 2), (30, 60, 1), (200, 50, 1)), [(0, 2)], 1),
                (((0, 50, 2), (30, 60, 1), (200, 50, 4)), [(2, 4)], 1),
                # The 50 has to go itself, so it takes nothing away.
                (((0, 60, 1), (50, 50, 2), (100, 70, 3)), [(0, 1), (2, 3)], 1),
                # Without the 60 one more 50 belongs to the first ones, so the
                # last one stands alone, and there is a 70 beside it.
                (((0, 50, 3), (320, 60, 1), (350, 50, 4), (410, 50, 1),
                  (440, 70, 1)), [(2, 4), (3, 1)], 2)):
            self.assertEqual(self.joined(*signs(*given)), expected, given)
            self.assertEqual(self.lost, lost, given)

    def test_the_road_goes_on_in_another_piece(self):
        """The map cuts a road at every bridge and at many junctions."""
        first, second = self.HALVES
        thirds = ((0, -1000), (0, 50)), ((0, 50), (0, 140)), ((0, 140),
                                                              (0, 1000))
        crossing = ((-300, 200), (0, 200)), ((0, 200), (300, 200))
        for roads in ((first, second), (second, first), (first, second[::-1]),
                      (first[::-1], second), (first[::-1], second[::-1]),
                      thirds, (first,) + crossing + (second,)):
            self.assertEqual(self.joined((0,), (300,), roads=roads),
                             [(0, 1)], roads)
        # It has another name and another kind there, and still goes on.
        self.assertEqual(self.joined((0,), (300,), roads=self.HALVES, tags=(
            {}, {"highway": "secondary"})), [(0, 1)])
        # A second one that begins so far away is not the same road.
        self.assertEqual(self.joined((0,), (300,), roads=(
            first, ((0, 201), (0, 1000)))), [(0, 1), (1, 1)])

    def test_a_road_with_one_direction_that_comes_the_other_way(self):
        for direction, expected in (("yes", [(0, 1)]), ("no", [(0, 1)]),
                                    ("-1", [(0, 1)])):
            self.assertEqual(self.joined((0,), (300,), roads=self.HALVES, tags=(
                {}, {"oneway": direction})), expected, direction)
        # What lies between two signs counts as well.
        thirds = ((0, -1000), (0, 50)), ((0, 50), (0, 140)), ((0, 140),
                                                              (0, 1000))
        self.assertEqual(self.joined((0,), (300,), roads=thirds, tags=(
            {}, {"oneway": "-1"})), [(0, 1), (1, 1)])

    def test_a_corner_ends_a_sign(self):
        """In the app, too, so what stands behind it has to stay."""
        north = {"heading": 0}
        for degrees, is_one in ((90, False), (55, False), (45, True)):
            turn = math.radians(90 - degrees)
            away = (400 * math.sin(math.pi / 2 - turn),
                    200 + 400 * math.cos(math.pi / 2 - turn))
            behind = away[0] / 4, 200 + (away[1] - 200) / 4
            signs = (0,), (behind, {"heading": 90 - degrees})
            expected = [(0, 1)] if is_one else [(0, 1), (1, 1)]
            line = (0, -1000), (0, 200), away
            self.assertEqual(self.joined(*signs, roads=(line,)), expected,
                             degrees)
            self.assertEqual(self.joined(*signs, roads=(line[:2], line[1:])),
                             expected, degrees)
        # Another sign stands close before the corner, or close behind it.
        self.assertEqual(self.joined((0,), (190,), ((8, 200), north), roads=(
            ((0, -1000), (0, 200), (400, 200)),)), [(0, 1), (2, 1)])
        # A bend within 30 metres is a corner, too, and a wide one is none.
        for radius, is_one in ((20, False), (60, True)):
            bow = tuple((radius - radius * math.cos(step / 10),
                         200 + radius * math.sin(step / 10))
                        for step in range(16))
            self.assertEqual(self.joined((100,), (
                (radius + 40, 200 + radius), north), roads=(
                    ((0, -1000),) + bow + ((400, 200 + radius),),)),
                [(0, 1)] if is_one else [(0, 1), (1, 1)], radius)

    def test_where_roads_part_or_meet(self):
        """The straightest one is the same road, rather one of the same kind.
        What runs into it ends there."""
        first, straight = self.HALVES
        aside = (0, 200), (100, 500)
        beside = (30, 290), {"heading": 72}
        signs = (0,), (300,), beside
        self.assertEqual(self.joined(*signs, roads=(first, straight, aside)),
                         [(0, 1), (2, 1)])
        self.assertEqual(self.joined(*signs, roads=(first, aside, straight),
                                     tags=({}, {}, {"highway": "service"})),
                         [(0, 1), (1, 1)])
        # The same fork, and the riders come from there.
        back, merging = {"heading": 270}, ((30, 290), {"heading": 252})
        for roads in ((first, straight, aside), (aside, straight, first)):
            self.assertEqual(self.joined((0, back), (300, back), merging,
                                         roads=roads), [(1, 1), (2, 1)])
            self.assertEqual(self.joined((0, back), merging, roads=roads),
                             [(0, 1), (1, 1)])
        # The straight one leads far away, drawn from here or from there.
        for far in (((0, 200), (0, 4000)), ((0, 4000), (0, 200))):
            self.assertEqual(self.joined((0,), beside, roads=(
                first, aside, far)), [(0, 1), (1, 1)])
        # One of the same kind that bends much more is not the same road.
        self.assertEqual(self.joined((0,), (300,), roads=(
            first, ((0, 200), (300, 500)), straight), tags=(
                {}, {}, {"highway": "secondary"})), [(0, 1)])

    def test_where_a_road_begins_to_have_two_sides(self):
        """The side that comes towards the riders is not the one they take, also
        where it lies straight ahead."""
        first, one = self.HALVES[0], {"oneway": "yes"}
        for ahead, back in ((-12, 0), (0, 12)):
            sides = (((0, 200), (ahead, 260), (ahead, 1000)),
                     ((back, 1000), (back, 260), (0, 200)))
            for heading, north, expected in ((90, ahead, [(0, 1)]),
                                             (270, back, [(1, 1)])):
                self.assertEqual(self.joined(
                    (0, {"heading": heading}),
                    ((north, 300), {"heading": heading}),
                    roads=(first,) + sides, tags=({}, one, one)), expected,
                    (ahead, heading))

    def test_a_slip_road_is_another_road(self):
        slip = {"highway": "primary_link"}
        self.assertEqual(self.joined((0,), (300,), roads=self.HALVES, tags=(
            {}, slip)), [(0, 1), (1, 1)])
        self.assertEqual(self.joined((0,), (300,), roads=self.HALVES, tags=(
            slip, slip)), [(0, 1)])

    def test_a_short_bend_that_leads_to_the_other_side(self):
        """The first metres of it still point ahead, more than the road does."""
        bend = (0, 200), (3, 216), (12, 224), (30, 224)
        road = (0, 200), (-60, 300), (-60, 900)
        self.assertEqual(self.joined(
            (100,), ((22, 224), {"heading": 0}), ((-60, 310),),
            roads=(self.HALVES[0], bend, road)), [(0, 1), (1, 1)])

    def test_of_two_roads_side_by_side_the_nearest_counts(self):
        service = ((14, -1000), (14, 1000))
        for roads in ((self.ROAD, service), (service, self.ROAD)):
            self.assertEqual(self.joined(((5, 0),), ((9, 100),), ((6, 200),),
                                         roads=roads), [(0, 1), (1, 1)])

    def test_a_road_that_has_the_number_already_is_the_likelier_one(self):
        """An outer lane with 50 runs 11 m beside the main road with 60, and
        the receiver of a rider on one of them is off by some metres."""
        roads = self.ROAD, ((-11, -1000), (-11, 1000))
        for key in ("maxspeed", "maxspeed:motorcar", "maxspeed:motorcycle"):
            tags = {key: "60"}, {"maxspeed": "50"}
            for kmh, own, place, is_there in (
                    (60, 0, -8, True), (60, 0, -10, False),
                    (50, -11, -3, True), (50, -11, -1, False),
                    # Neither of them has this one.
                    (40, 0, -8, False), (40, 0, -5, True)):
                more = {"kmh": kmh}
                self.assertEqual(
                    self.joined(((own, 0), more), ((place, 100), more),
                                roads=roads, tags=tags),
                    [(0, 1)] if is_there else [(0, 1), (1, 1)],
                    (key, kmh, place))
        # It still may stand 25 m beside a road with another number.
        self.assertEqual(self.joined(((24, 0), {"kmh": 40}), roads=roads,
                                     tags=tags), [(0, 1)])

    def test_a_circle(self):
        """It has no beginning, and nobody runs around in it forever."""
        circle = [(60 - 60 * math.cos(math.radians(turn)),
                   60 * math.sin(math.radians(turn)))
                  for turn in range(0, 361, 15)]
        circle[-1] = circle[0]
        for roads in ((circle[:13], circle[12:]), (circle,)):
            self.assertEqual(self.joined((circle[2], {"heading": 60}), (
                circle[14], {"heading": 240}), roads=roads), [(0, 1)])
        self.assertEqual(self.joined((circle[2], {"heading": 60}),
                                     roads=(circle[:13], circle[12:])),
                         [(0, 1)])
        # It does not go on in the road that leaves it, as in the app.
        self.assertEqual(self.joined((circle[22], {"heading": 120}), (100,),
                                     roads=(circle, ((0, 0), (0, 500)))),
                         [(0, 1), (1, 1)])

    def test_nobody_looks_further_than_a_sign_is_joined(self):
        pieces = [((0, east), (0, east + 50)) for east in range(-900, 900, 50)]
        with mock.patch.object(rider_signs.Lanes, "goes_on", autospec=True,
                               side_effect=rider_signs.Lanes.goes_on) as asked:
            self.assertEqual(self.joined((-880,), (-890,), roads=pieces),
                             [(1, 1)])
        self.assertLess(asked.call_count, 11)


# --------------------------------------------------------------------------

def small_map(limit="60"):
    """A road with a limit past the market, and a light on it."""
    osm = OsmXml()
    osm.road(1, [spot(0, -300), spot(0, 300)],
             dict({"highway": "primary"}, **(
                 {"maxspeed": limit} if limit else {})))
    osm.road(2, [spot(0, 900), spot(0, 950)],
             {"highway": "primary", "maxspeed": "50"})
    osm.node(50, *spot(0, 900), {"highway": "traffic_signals"})
    return osm


def old_reader(pack):
    """(points, roads, turns) as the apps read them that came before these
    signs, see DataPack.swift: what they do not know they skip, and a pack with
    another number of lines than its header says is not complete."""
    lines = pack.decode("utf-8").split("\n")
    assert lines[0] == "WNPACK 1" and lines[-1] == "", "it was cut off"
    count = {"P": 0, "W": 0, "T": 0}
    said = {}
    for text in lines[1:-1]:
        letter, _, rest = text.partition(" ")
        if letter == "H":
            key, _, value = rest.partition(" ")
            said[key] = value
        elif letter in count:
            count[letter] += 1
    assert [said[key] for key in ("points", "ways", "turns")] == [
        str(number) for number in count.values()], said
    return tuple(count.values())


class PackTests(PackTestCase):

    def build(self, osm, *arguments, **options):
        """The list has the day of today, so the pack has it as well."""
        return super().build(osm, "--date", TODAY, *arguments,
                             timestamp=STAMP, **options)

    def with_signs(self, *lines, osm=None, more=()):
        return self.build(osm or small_map(), "--signs",
                          self.write("signs.tsv", listing(*lines)), *more)

    def test_the_lines_and_the_header(self):
        self.build(small_map(), out="without.wnpack")
        code, text = self.with_signs(
            line(kind="town", heading=270, reports=3), line(),
            line((1077250, 10669810), kmh=60), line(kmh=40, heading=0),
            line(kmh="x"))
        self.assertEqual(code, 0, text)
        signs = ["S 0 50 1077250 10669800 90 1 1",
                 # Three days would make it certain, see MOST_SHOWN.
                 "S 1 0 1077250 10669800 270 0 2"]
        without = self.read("without.wnpack").decode("utf-8").split("\n")
        credit = without[4]
        self.assertEqual(
            self.read("new.wnpack").decode("utf-8").split("\n"),
            without[:4] + [credit + ". " + CREDIT] + without[5:9]
            + ["H signs 2"] + without[9:-1] + signs + [""])
        self.assertEqual(self.summary(text)["rider_signs"], {
            "written": "under 10", "joined_with_another": "under 10",
            "left_out": {
                "a number that is none": "under 10",
                "another number holds at its place": "under 10",
                "beside no road that fits": "under 10"}})

    def test_they_stand_behind_the_signs_that_forbid_a_turn(self):
        osm = small_map()
        for number, place in ((60, (500, 0)), (61, (500, 200)),
                              (62, (700, 200))):
            osm.node(number, *spot(*place))
        osm.way(60, [60, 61], {"highway": "primary"})
        osm.way(61, [61, 62], {"highway": "primary"})
        osm.relation(1, [("way", 60, "from"), ("node", 61, "via"),
                         ("way", 61, "to")],
                     {"type": "restriction", "restriction": "no_left_turn"})
        code, text = self.with_signs(line(), line(vehicle="car"), osm=osm)
        self.assertEqual(code, 0, text)
        self.assertEqual([one[0] for one in self.read("new.wnpack").decode(
            "utf-8").split("\n")[-4:-1]], ["T", "S", "S"])

    def test_without_a_sign_the_pack_is_the_same_as_before(self):
        self.assertEqual(self.build(small_map(), out="without.wnpack")[0], 0)
        for lines in ((), (line(heading=0),), (line(HOAN_KIEM),)):
            code, text = self.with_signs(*lines)
            self.assertEqual(code, 0, text)
            self.assertEqual(self.read("new.wnpack"),
                             self.read("without.wnpack"))
        self.assertNotIn(b"NaviTap", self.read("new.wnpack"))
        self.assertNotIn(b"signs", self.read("new.wnpack"))

    def test_the_credit_goes_behind_the_one_of_the_cameras(self):
        code, text = self.with_signs(line(), more=("--cameras", self.write(
            "cameras.tsv", "\t".join(builder.CAMERA_COLUMNS)
            + "\ntrafficCamera\t10.7725\t106.6980\t\t\ttest-1/1\tx\t2026\n")))
        self.assertEqual(code, 0, text)
        self.assertEqual(self.lines("new.wnpack", "H attribution "), [
            "H attribution " + builder.ATTRIBUTION + builder.CAMERA_CREDIT
            + " " + CREDIT])

    def test_a_road_closed_to_motorbikes_has_no_sign_for_them(self):
        """Somebody on the lane beside it has written down the 60 of the main
        road three times. The app has only the lane for them, so there both
        numbers meet, and the one that came on more days holds."""
        osm = small_map()
        osm.road(3, [spot(-11, -300), spot(-11, 300)],
                 {"highway": "primary", "maxspeed": "50"})
        place = round(BEN_THANH[0] - 11 * NORTH * 1e5), BEN_THANH[1]
        lines = line(kmh=60, reports=3), line(place, reports=5)
        both = ["S 0 50 %d %d 90 1 2" % place,
                "S 0 60 %d %d 90 1 2" % BEN_THANH]
        for rides, signs in (("yes", both), ("no", both[:1])):
            osm.ways[0][2]["motorcycle"] = rides
            code, text = self.with_signs(*lines, osm=osm)
            self.assertEqual(code, 0, text)
            self.assertEqual(self.lines("new.wnpack", "S "), signs, rides)
        # A car may ride there, and where nothing else fits the map is wrong.
        for more in ({"vehicle": "car"}, {"lat5": BEN_THANH[0] + 18}):
            code, text = self.with_signs(line(kmh=60, reports=3, **more),
                                         line(place, reports=5), osm=osm)
            self.assertEqual(code, 0, text)
            self.assertEqual(len(self.lines("new.wnpack", "S ")), 2, more)

    def test_a_road_without_a_limit_comes_from_the_second_file(self):
        osm = small_map(limit=None)
        osm.ways = osm.ways[1:]     # as osmium leaves it out of the first one
        self.with_signs(line(), osm=osm)
        self.assertEqual(self.lines("new.wnpack", "S "), [])
        roads = self.write("beside.osm", small_map(limit=None))
        code, text = self.with_signs(line(), osm=osm,
                                     more=("--signs-roads", roads))
        self.assertEqual(code, 0, text)
        self.assertEqual(len(self.lines("new.wnpack", "S ")), 1)
        self.assertEqual(len(self.lines("new.wnpack", "W ")), 1)

    def test_who_runs_it_by_hand_hears_of_a_wrong_file(self):
        for blob in (SORRY, b""):
            code, text = self.build(small_map(), "--signs",
                                    self.write("signs.tsv", blob))
            self.assertEqual(code, 2)
            self.assertIn("NOT WRITTEN: cannot use the signs", text)
        self.assertEqual(self.build(small_map(), "--signs",
                                    self.path("no.tsv"))[0], 2)
        self.assertFalse(os.path.exists(self.path("new.wnpack")))

    def test_the_self_check(self):
        self.with_signs(line(), line(kmh=60, vehicle="car"))
        good = self.read("new.wnpack").decode("utf-8")
        first, second = self.lines("new.wnpack", "S ")

        def problems(*pairs):
            text = good
            for old, new in pairs:
                self.assertIn(old, text)
                text = text.replace(old, new, 1)
            return " / ".join(builder.self_check(text.encode("utf-8"), 1, 2,
                                                 0, 2))

        self.assertEqual(problems(), "")
        for message, *pairs in (
                ("S lines: 2 in the file, 3 in the header",
                 ("H signs 2", "H signs 3")),
                ("1 in the header, 2 built", (second + "\n", ""),
                 ("H signs 2", "H signs 1")),
                ("S lines: 0 in the file, 0 in the header",
                 (first + "\n" + second + "\n", ""),
                 ("H signs 2", "H signs 0")),
                ("do not parse", ("H signs 2", "H signs two")),
                ("S lines: 2 in the file, 0 in the header",
                 ("H signs 2\n", "")),
                ("S lines are not sorted",
                 (first + "\n" + second, second + "\n" + first)),
                ("S lines are not sorted", (second, first)),
                ("another line after an S line",
                 (second, second + "\nP stopSign 1077250 10669800 0 -1")),
                ("bad S line", (first, first + " 1")),
                ("a limit that no sign has", ("S 0 50", "S 0 55")),
                ("a limit that no sign has", ("S 0 50", "S 1 50"),
                 (" 90 1 1", " 90 0 1")),
                ("a kind or a vehicle", ("S 0 50", "S 3 0")),
                ("a kind or a vehicle", (" 90 1 1", " 90 3 1")),
                ("for somebody else", (" 90 1 1", " 90 0 1")),
                ("for somebody else", ("S 0 50", "S 2 0")),
                ("a direction", (" 90 1 1", " 360 1 1")),
                ("reports", (" 90 1 1", " 90 1 0")),
                ("bbox header", ("S 0 50 1077250", "S 0 50 1077000"))):
            self.assertIn(message, problems(*pairs))

    def test_the_box_of_the_pack_holds_them(self):
        """The road that they stand beside may be one without a limit."""
        far = OsmXml()
        far.road(1, [spot(0, -300, HOAN_KIEM), spot(0, 300, HOAN_KIEM)],
                 {"highway": "residential"})
        code, text = self.with_signs(line(HOAN_KIEM), more=(
            "--signs-roads", self.write("beside.osm", far)))
        self.assertEqual(code, 0, text)
        self.assertIn("21.02850", self.lines("new.wnpack", "H bbox")[0])

    def test_a_pack_that_was_cut_off_among_them_is_seen(self):
        self.with_signs(line(), line(vehicle="car"))
        pack = self.read("new.wnpack")
        builder.pack_counts(pack)
        with self.assertRaisesRegex(ValueError, "1 signs, its header says 2"):
            builder.pack_counts(pack[:pack.rindex(b"S ")])

    def test_the_guard_lets_them_come_and_go(self):
        self.with_signs(*many(300))
        self.assertEqual(len(self.lines("new.wnpack", "S ")), 300)
        full = builder.pack_counts(self.read("new.wnpack"))
        self.build(small_map())
        none = builder.pack_counts(self.read("new.wnpack"))
        self.assertEqual(builder.shrink_problems(full, none), [])
        self.assertEqual(builder.shrink_problems(none, full), [])

    def test_the_apps_that_do_not_know_them_yet(self):
        self.build(small_map(), out="without.wnpack")
        self.with_signs(line(), line(kind="town"))
        self.assertEqual(len(self.lines("new.wnpack", "S ")), 2)
        self.assertEqual(old_reader(self.read("new.wnpack")),
                         old_reader(self.read("without.wnpack")))

    def test_the_small_file_of_the_changes_has_them(self):
        packs, cars = [], line(vehicle="car")
        for lines in ((), (line(),), (line(), cars), (cars,)):
            self.with_signs(*lines)
            packs.append(self.read("new.wnpack"))
        for base, pack in zip(packs, packs[1:]):
            changes = pack_changes.make(base, pack, "vn-1.wnpack")
            self.assertEqual(pack_changes.Changes(changes).apply(base), pack)
            self.assertIn(b"\nS 0 " if pack.count(b"\nS ") >= base.count(
                b"\nS ") else b" 1 0\n", changes)
        self.assertLess(len(changes), 1000)

    def test_5000_signs(self):
        """They need a thirtieth of what the pack has anyway."""
        osm = small_map()
        lines = []
        for number in range(50):
            place = 1077350 + 100 * number, 10669800
            osm.road(100 + number, [spot(0, -10, place), spot(0, 990, place)],
                     {"highway": "residential"})
            lines += [line((place[0], place[1] + 9 * step), **(
                {"kind": "town"} if step % 2 else {})) for step in range(100)]
        self.build(osm, out="without.wnpack")
        code, text = self.with_signs(*lines, osm=osm)
        self.assertEqual(code, 0, text)
        self.assertEqual(len(self.lines("new.wnpack", "S ")), 5000)
        self.assertLess(len(self.read("new.wnpack"))
                        - len(self.read("without.wnpack")), 165000)


# --------------------------------------------------------------------------

def osmium_with_borders(command, *arguments):
    """The stand-in for osmium-tool, and one more thing: it cuts along the
    border that it is told."""
    if command != "extract":
        return test_hourly.fake_osmium(command, *arguments)
    options = dict(zip(arguments, arguments[1:]))
    assert options["--strategy"] == "complete_ways"
    with open(options["--polygon"], encoding="ascii") as handle:
        rings = rings_of(handle.read())
    everything = {test_hourly._key(element): element
                  for element in test_hourly._elements(arguments[-1])}
    inside = {key for key, element in everything.items()
              if key[0] == "node" and is_inside(
                  rings, float(element.get("lon")), float(element.get("lat")))}
    chosen = [element for key, element in everything.items() if key in inside
              or inside.intersection(test_hourly._references(element))]
    test_hourly._write(options["-o"], test_hourly._with_references(
        chosen, everything))
    return ""


class HourTestCase(test_hourly.HourlyTestCase):
    """A road runs past the market that the file for the pack does not have: it
    is a small one, and the map knows no limit there. Three more like it lie
    north of it, see many."""

    def setUp(self):
        super().setUp()
        osm = self.map_after_three_hours()
        for number in range(4):
            ends = 900 + 2 * number, 901 + 2 * number
            osm.nodes += [(end, spot(100 * number, east), {}, {"version": "1"})
                          for end, east in zip(ends, (-300, 300))]
            test_hourly.road(osm, 90 + number, ends, highway="residential")
        self.put_extract(osm, test_hourly.START + 3 * HOUR + 60)
        self.address = self.server.address + "/v1/signs.tsv"
        # Long enough for a computer that is busy: the job runs these tests,
        # and while one of them fails, it publishes nothing.
        for name, value in (("WAITS_S", (0, 0)), ("SILENCE_S", 1),
                            ("LONGEST_S", 1)):
            patch = mock.patch.object(rider_signs, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def use_osmium(self):
        patch = mock.patch.object(hourly, "osmium", osmium_with_borders)
        patch.start()
        self.addCleanup(patch.stop)

    def hand_out(self, *lines):
        self.server.files["/v1/signs.tsv"] = listing(*lines)

    def run_at(self, hours, *more, by="itself"):
        """A run so many hours after the first one. It has to go well, and the
        S lines that are published then come back."""
        code, self.text = self.go("--signs", self.address, *more,
                                  now=self.now + hours * HOUR, by=by)
        self.assertEqual(code, 0, self.text)
        return self.signs()

    def signs(self):
        return self.lines("out/vn.wnpack", "S ")

    def kept(self):
        return os.path.exists(os.path.join(self.path("work"), "signs.tsv"))

    def forget(self):
        """The folder of the job without the lists of the hours before."""
        for name in ("signs.tsv", "signs-longest.tsv"):
            os.remove(os.path.join(self.path("work"), name))


class RoadsAroundTests(HourTestCase):

    def test_from_the_server_to_the_phone(self):
        self.assertEqual(self.run_at(0), [])
        self.assertIn("no signs of riders: no answer: HTTP Error 404",
                      self.text)
        base = self.published()
        # Signs close to each other, so the pieces around them touch. Two say
        # the same: somebody has tapped later.
        self.hand_out(line(), line(HOAN_KIEM), line(kmh="fast"),
                      line((1077260, 10669600), kind="town"),
                      line((1077240, 10669990), reports=2))
        self.assertEqual(self.run_at(1), ["S 0 50 1077240 10669990 90 1 2",
                                          "S 1 0 1077260 10669600 90 0 1"])
        self.assertNotIn("::warning::", self.text)
        changes = self.published("vn.wnchanges")
        self.assertIn(b"\nS 0 50 1077240 10669990 90 1 2\n", changes)
        self.assertEqual(pack_changes.Changes(changes).apply(base),
                         self.published())
        # The road itself is not there: nobody has told its limit to the map.
        self.assertEqual(self.limits(), [50, 40, 30])

    def test_the_same_signs_an_hour_later_are_nothing_new(self):
        self.hand_out(line(), line(kind="town"))
        self.run_at(0)
        before = self.published(), self.published("vn.wnchanges")
        self.hand_out(line(kind="town"), line())
        self.let_hours_pass(4, 4)
        self.assertEqual(len(self.run_at(1)), 2)
        self.assertIn("nothing new", self.text)
        self.assertEqual((self.published(), self.published("vn.wnchanges")),
                         before)

    def test_an_hour_in_which_only_the_signs_have_changed(self):
        """An app takes only what has a newer time than the data on its phone, see
        DataPackUpdater.swift. The time is the one of OpenStreetMap, where no
        road may have changed for an hour, or which may rest."""
        self.hand_out(line())
        self.run_at(0)
        on_the_phone = self.published()
        self.let_hours_pass(4, 4)
        for hour, signs, rests in (
                (1, (line(), line(kind="town")), False),
                (1, (line(kind="town"),), False),
                (2, (line(kind="town", reports=2),), True), (2, (), True)):
            if rests:
                self.server.files["/hour/state.txt"] = 503
            self.hand_out(*signs)
            self.assertEqual(len(self.run_at(hour)), len(signs))
            changes = pack_changes.Changes(self.published("vn.wnchanges"))
            pack = changes.apply(self.published(changes.base.name))
            self.assertEqual(pack.count(b"\nS "), len(signs))
            for told in changes.timestamp, pack_changes.timestamp_of(pack):
                self.assertGreater(builder.timestamp_seconds(told),
                                   hourly.time_of(on_the_phone))
            on_the_phone = pack


class WithOsmiumTests(RoadsAroundTests):
    """The same with the real osmium-tool."""

    use_osmium = test_hourly.WithOsmiumTests.use_osmium
    as_extract = test_hourly.WithOsmiumTests.as_extract


class ServerTests(HourTestCase):

    def test_nobody_is_asked_without_an_address(self):
        with mock.patch.object(rider_signs, "fetch") as fetch:
            self.assertEqual(self.go()[0], 0)
        fetch.assert_not_called()
        self.assertEqual(self.signs(), [])
        self.assertFalse(self.kept())

    def test_whatever_the_server_does_the_hour_goes_well(self):
        """And the signs of the hour before stay."""
        self.hand_out(line())
        signs = self.run_at(0)
        self.assertEqual(len(signs), 1)
        whole = listing(line(kmh=60))
        flood = listing(*many(1200))
        for hour, (answer, reason) in enumerate((
                (404, "HTTP Error 404"), (503, "HTTP Error 503"),
                (SORRY, "it does not begin with"), (b"", "not begin with"),
                (listing("limit 50"), "none of its 1 lines"),
                (listing("#" * 2000000), "over 2000000 bytes"),
                (test_hourly.Slow(whole, 0.2), "too slow"),
                (flood, "it has 1000 or more signs that were not in the last "
                        "one")), 1):
            self.server.files["/v1/signs.tsv"] = answer
            self.server.asked.clear()
            self.assertEqual(self.run_at(hour), signs, reason)
            self.assertRegex(self.text, "::warning::the signs of riders are "
                             "the ones of 2026-12-25T03:11:40Z: .*" + reason)
            self.assertEqual(self.server.asked.count("/v1/signs.tsv"),
                             1 if "no answer" not in self.text else 2, reason)
        # One that takes the call and says nothing, and one that is not there.
        with socket.create_server(("127.0.0.1", 0)) as silent:
            self.address = "http://127.0.0.1:%d/" % silent.getsockname()[1]
            self.assertEqual(self.run_at(9), signs)
        self.assertEqual(self.run_at(10), signs)
        self.assertIn("no answer", self.text)
        self.address = self.server.address + "/v1/signs.tsv"
        self.server.files["/v1/signs.tsv"] = whole
        self.assertEqual(self.run_at(11), ["S 0 60 1077250 10669800 90 1 1"])

    def test_a_list_that_breaks_off(self):
        """What has arrived looks like a shorter list. It is none."""
        asked, part = [], listing(line())
        head = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(
            listing(line(), line(kmh=60)))

        def answer(server):
            for _ in rider_signs.WAITS_S:
                with server.accept()[0] as call:
                    asked.append(call.recv(4096))
                    call.sendall(head + part)

        with socket.create_server(("127.0.0.1", 0)) as server:
            thread = threading.Thread(target=answer, args=(server,),
                                      daemon=True)
            thread.start()
            with self.assertRaisesRegex(OSError, "only %d of the bytes" %
                                        len(part)):
                rider_signs.fetch("http://127.0.0.1:%d/v1/signs.tsv" %
                                  server.getsockname()[1])
            thread.join()
        # And the server learns nothing about who asks, or about the computer.
        self.assertEqual(len(asked), 2)
        for request in asked:
            self.assertIn(b"\r\nUser-Agent: vn-pack-builder/1.0\r\n", request)
            self.assertNotIn(b"ython", request)

    def test_a_list_that_cannot_be_written_down(self):
        """The one of the hour before stays whole then."""
        path = self.path("signs.tsv")
        self.hand_out(line())
        rider_signs.newest_list(self.folder, self.address, 1000, self.fail)
        with open(path, "rb") as handle:
            before = handle.read()
        self.hand_out(line(kmh=60))
        said = []
        with mock.patch.object(rider_signs.os, "replace",
                               side_effect=OSError("no space left")):
            self.assertEqual(rider_signs.newest_list(
                self.folder, self.address, 2000, said.append), path)
        self.assertIn("no space left", said[0])
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_they_stay_for_14_days(self):
        self.hand_out(line())
        self.run_at(0)
        self.server.files["/v1/signs.tsv"] = 503
        self.let_hours_pass(4, 14 * 24 + 4)
        self.assertEqual(len(self.run_at(14 * 24)), 1)
        self.assertEqual(self.run_at(14 * 24 + 1), [])
        self.assertIn("no signs of riders: no answer", self.text)
        self.assertTrue(self.kept(), "it tells what is new later on")

    def test_they_come_and_go(self):
        """All at once, and no guard holds back the rest."""
        lines = many(400)
        for hour, count in enumerate((400, 0, 400, 3)):
            self.hand_out(*lines[:count])
            self.assertEqual(len(self.run_at(hour)), count)
            self.assertNotIn("::warning::", self.text)

    def test_a_thousand_new_signs_and_one_wait_for_somebody_who_looks(self):
        few, more = many(300), many(1501)[500:]
        self.hand_out(*few)
        self.assertEqual(len(self.run_at(0)), 300, "there is no other yet")
        self.hand_out(*few, *more)
        for hour in (1, 2):
            self.assertEqual(len(self.run_at(hour)), 300)
            # The first hour is on a Friday. Its list has what came up to the
            # Saturday before.
            self.assertIn(
                "::warning::the signs of riders are the ones of 2026-12-25T03:"
                "11:40Z: it has 1000 or more signs that were not in the last "
                "one, more than 3 times as many as were new in that. When they "
                "are real, start this workflow by hand with accept_loss. When "
                "somebody has sent nonsense, start the workflow erase_sign of "
                "the server with each day on which it came, 2026-12-20 or "
                "later\n", self.text)
        # Somebody may start a run by hand for another reason.
        self.assertEqual(len(self.run_at(2, by="hand")), 300)
        self.hand_out(*few, *more[1:])
        self.assertEqual(len(self.run_at(3)), 1300)
        self.assertNotIn("::warning::", self.text)
        self.forget()
        self.hand_out(*few)
        self.run_at(4)
        self.hand_out(*few, *more)
        self.assertEqual(len(self.run_at(5)), 300)
        self.assertEqual(len(self.run_at(6, "--accept-loss", by="hand")), 1301)
        self.assertEqual(len(self.run_at(7)), 1301)
        self.assertNotIn("::warning::", self.text)

    def test_what_is_gone_goes_also_while_a_heap_waits(self):
        """A rider has taken a sign back, or the owner has erased it. The others
        stay as they were, and none of the heap comes in."""
        heap, town = many(1700)[500:], line(kind="town")
        self.hand_out(line(), town, line(vehicle="car"), line(kmh="fast"))
        signs = self.run_at(0)
        self.assertEqual(len(signs), 3)
        # Of what is still there one stands a little further on.
        self.hand_out(line((1077250, 10669840), reports=2), town, *heap)
        self.assertEqual(self.run_at(1), [signs[0], signs[2]])
        self.assertIn("are the ones of 2026-12-25T03:11:40Z: it has 1000 or",
                      self.text)
        # That holds in the hours in which the server says nothing, too, and
        # what is no list takes nothing away.
        for hour, answer in enumerate((503, SORRY, listing("limit 50")), 2):
            self.server.files["/v1/signs.tsv"] = answer
            self.assertEqual(self.run_at(hour), [signs[0], signs[2]])
        self.hand_out(*heap)
        self.assertEqual(self.run_at(5), [])

    def test_what_is_left_is_as_old_as_before(self):
        few, heap = many(400), many(1704)[500:]
        self.list_at(MONDAY, *few, line(HOAN_KIEM))
        for days in (7, 14):
            self.assertEqual(self.list_at(MONDAY + days * 86400, *few,
                                          *heap)[0], 400)
        self.assertEqual(self.list_at(MONDAY + 14 * 86400 + 1, *few, *heap)[0],
                         0)
        # It also still says how many were new in it: 401.
        self.assertEqual(self.list_at(MONDAY + 15 * 86400, *few, *heap[:-1]),
                         (1603, ""))

    def list_at(self, now, *lines, by_hand=False):
        """(how many lines count at this time, what was said about it)."""
        self.hand_out(*lines)
        said = []
        path = rider_signs.newest_list(self.folder, self.address, now,
                                       said.append, by_hand)
        if path is None:
            return 0, " ".join(said)
        with open(path, "rb") as handle:
            return len(rider_signs.lines_of(handle.read())), " ".join(said)

    def test_three_times_as_many_new_signs_as_the_last_time(self):
        """An app that sells well brings more of them every week, and nobody has
        to say yes to that."""
        lines, now = many(400), MONDAY + 300
        self.assertEqual(self.list_at(now, *lines), (400, ""))
        for first, count in ((500, 1200), (2000, 3600)):
            now += WEEK
            more = many(first + count + 1)[first:]
            # Five minutes after midnight it may still be the one of last week.
            self.assertEqual(self.list_at(now, *lines), (len(lines), ""))
            self.assertEqual(self.list_at(now, *lines, *more)[0], len(lines))
            lines += more[1:]
            self.assertEqual(self.list_at(now, *lines), (len(lines), ""))
            # Nothing is new in the other hours of the week. That does not make
            # the next list a flood, nor does a sign that is gone.
            for hours in (1, 24, 100):
                lines = lines[1:]
                self.assertEqual(self.list_at(now + hours * HOUR, *lines),
                                 (len(lines), ""))

    def test_what_is_new_in_the_middle_of_a_week(self):
        """The owner has erased something, and now a sign stands somewhere else.
        That is no new list: the next one is compared with the whole week."""
        few, one, more = many(400), line(HOAN_KIEM), many(1700)[500:]
        self.assertEqual(self.list_at(MONDAY + 300, *few), (400, ""))
        self.assertEqual(self.list_at(MONDAY + WEEK - 600, *few, one),
                         (401, ""))
        self.assertEqual(self.list_at(MONDAY + WEEK + 300, *few, one, *more),
                         (1601, ""))

    def test_a_week_in_which_little_was_new(self):
        """What came before it does not count."""
        few, more = many(400), many(1501)[500:]
        for now in (MONDAY + 300, MONDAY + WEEK + 300):
            self.list_at(now, *few)
        self.assertEqual(self.list_at(MONDAY + WEEK + 300 + HOUR, *few,
                                      line(HOAN_KIEM)), (401, ""))
        for week in (2, 3):
            count, said = self.list_at(MONDAY + week * WEEK + 300, *few,
                                       line(HOAN_KIEM), *more)
            self.assertEqual(count, 401)
            self.assertIn("it has 1000 or more signs that were not", said)

    def test_after_a_first_long_list(self):
        """When the folder of the job got lost, nobody knows how many of its
        signs were new. They do not open the door for three times as many."""
        long, more = many(4000), many(7001)[4000:]
        self.assertEqual(self.list_at(MONDAY, *long), (4000, ""))
        self.assertEqual(self.list_at(MONDAY + WEEK, *long, *more)[0], 4000)
        self.assertEqual(self.list_at(MONDAY + WEEK, *long, *more[1:]),
                         (7000, ""))

    def test_the_first_day_of_the_nonsense(self):
        """The list of a Monday has what came up to the Saturday before it. What
        is new after that came on the Sunday between them or later."""
        few, heap = many(9), many(2000)[500:]
        self.list_at(MONDAY - WEEK, *few)
        for last, day in (
                (MONDAY - HOUR, "2026-12-20"),
                # At 00:05 the server may still hand out what it had at 23:55.
                (MONDAY + 300, "2026-12-20"), (MONDAY + 900, "2026-12-27"),
                (MONDAY + WEEK - 1, "2026-12-27"),
                (MONDAY + WEEK + 900, "2027-01-03")):
            # The first one had more signs. That does not matter here.
            self.assertEqual(self.list_at(last, *few[:5]), (5, ""))
            for hours in (1, 30, 200):
                count, said = self.list_at(last + hours * HOUR, *few, *heap)
                self.assertEqual(count, 5)
                self.assertIn("erase_sign of the server with each day on which "
                              "it came, %s or later" % day, said)

    def test_a_flood_does_not_come_in_when_nobody_looks_for_14_days(self):
        """There are no signs then, which is better than nonsense."""
        lines, day = many(1100), 86400
        self.list_at(MONDAY, *lines[:9])
        self.assertEqual(self.list_at(MONDAY + 14 * day, *lines)[0], 9)
        for days in (15, 99):
            count, said = self.list_at(MONDAY + days * day, *lines)
            self.assertEqual(count, 0)
            self.assertIn("no signs of riders: it has 1000 or more signs that "
                          "were not in the last one", said)
        self.assertEqual(self.list_at(MONDAY + 100 * day, *lines,
                                      by_hand=True)[0], 1100)
        # And a server that was away for so long comes back with what it had.
        self.assertEqual(self.list_at(MONDAY + 200 * day, *lines,
                                      line(HOAN_KIEM)), (1101, ""))

    def test_what_is_new(self):
        """A sign moves a little when one more rider has written it down."""
        def sign(north, east, kind=0, kmh=50, heading=90, vehicle=1, reports=1):
            lat, lon = spot(north, east)
            return (kind, kmh, round(lat * 1e5), round(lon * 1e5), heading,
                    vehicle, reports)

        known = [sign(0, 0), sign(0, 900, heading=350)]
        for one, is_new in (
                (sign(0, 0), False), (sign(0, 0, reports=7), False),
                (sign(58, 0), False), (sign(0, -58), False),
                (sign(62, 0), True), (sign(0, -62), True),
                (sign(0, 0, heading=129), False),
                (sign(0, 0, heading=131), True),
                (sign(0, 900, heading=20), False), (sign(0, 0, kmh=60), True),
                (sign(0, 0, vehicle=2), True), (sign(0, 0, kind=1), True)):
            self.assertEqual(rider_signs.not_among(known, [one]),
                             [one] if is_new else [], one)
        self.assertEqual(rider_signs.not_among(known, known + [sign(0, 400)]),
                         [sign(0, 400)])

    def test_a_list_is_written_as_it_is_read(self):
        signs, _ = rider_signs.read_list(listing(
            line(), line(vehicle="car", kmh=80, reports=12),
            line(HOAN_KIEM, kind="town"), line(kind="townEnd", heading=0)))
        self.assertEqual(rider_signs.read_list(rider_signs.list_of(signs)),
                         (signs, {}))
        self.assertEqual(rider_signs.list_of([]), listing())

    def test_an_empty_hour_does_not_lock_the_signs_out(self):
        """The server has nothing for an hour, or lost most of it, and then all
        is there again. That is no flood."""
        lines = many(1200)
        for few in (0, 50):
            for hour, count in enumerate((1200, few, few, 1200)):
                self.hand_out(*lines[:count])
                self.assertEqual(len(self.run_at(hour)), count, (few, hour))
                self.assertNotIn("::warning::", self.text)
            self.forget()

    def test_how_long_a_long_list_is_remembered(self):
        """For 14 days, whatever came after it, to compare its signs."""
        lines, few, count = many(4300), 200, 4300
        for last, expected in ((14, count), (14.1, few)):
            for day, now in ((0, count), (7, few), (13, few), (last, count)):
                found = self.list_at(day * 86400, *lines[:now])[0]
            self.assertEqual(found, expected, last)
            for name in ("signs.tsv", "signs-longest.tsv"):
                os.remove(self.path(name))

    def test_the_longest_list_grows_with_the_others(self):
        lines = many(1900)
        for day, count in ((0, 150), (1, 1000), (2, 1900), (12, 1900), (20, 0),
                           (20.1, 1900)):
            self.assertEqual(self.list_at(day * 86400, *lines[:count]),
                             (count, ""), day)

    def test_a_trouble_with_the_signs_alone(self):
        """The pack comes without them then, and the next one has them."""
        self.hand_out(line())
        cut, main = hourly.osmium, builder.main

        def no_pieces(command, *arguments):
            if command == "extract":
                raise hourly.Trouble("osmium extract: no memory")
            return cut(command, *arguments)

        def refuse(arguments):
            return 1 if "--signs" in arguments else main(arguments)

        for target, name, broken in (
                (hourly, "osmium", no_pieces), (builder, "main", refuse),
                (rider_signs, "surroundings", None),
                (rider_signs, "newest_list", None),
                (rider_signs, "signs_for_pack", None)):
            with mock.patch.object(target, name, broken):
                self.assertEqual(self.run_at(0), [], name)
            self.assertIn("::warning::", self.text)
            self.assertEqual(self.limits(), [50, 40, 30])
            self.assertEqual(len(self.run_at(0)), 1)

    def test_a_damaged_list_in_the_folder(self):
        """It counts for nothing, and it is not in the way of a new one."""
        self.run_at(0)
        good = listing(line())
        for blob in (b"", SORRY, good, b"\n# fetched 1\n"):
            for answer, count in ((503, 0), (good, 1)):
                with open(os.path.join(self.path("work"), "signs.tsv"),
                          "wb") as handle:
                    handle.write(blob)
                self.server.files["/v1/signs.tsv"] = answer
                self.assertEqual(len(self.run_at(1)), count)

    def test_nobody_reads_in_the_log_where_a_sign_stands(self):
        self.hand_out(line(), line(HOAN_KIEM), line(kmh=77))
        self.run_at(0)
        for word in ("10669800", "10585420", "77\\t"):
            self.assertNotIn(word, self.text)

    def test_nobody_reads_in_the_log_when_a_sign_came(self):
        """The logs of the last months stay on the page of the job. The last
        two hours differ by one sign that counts, and by one across a road in
        another part of the map."""
        logs = []
        for hour, count in enumerate((2, 2, 3)):
            self.hand_out(*[line(kind=kind, kmh=kmh) for kind, kmh in (
                                ("limit", 50), ("town", 0),
                                ("townEnd", 0))[:count]],
                          *[line((lat5, 10600100), heading=0) for lat5 in (
                              1090000, 1060000, 1050000)[:count]])
            self.assertEqual(len(self.run_at(hour)), count)
            self.assertIn('"written": "under 10"', self.text)
            logs.append([text for text in self.text.split("\n") if not re.match(
                r'nothing new|published: |\s*"(bytes|sha256|bbox)"|wrote ',
                text)])
        self.assertEqual(logs[2], logs[1])

    def test_a_number_for_the_log(self):
        for count, expected in ((0, "under 10"), (9, "under 10"),
                                (10, "10 or more"), (19, "10 or more"),
                                (99, "90 or more"), (4999, "4000 or more")):
            self.assertEqual(rider_signs.about(count), expected)


if __name__ == "__main__":
    unittest.main()
