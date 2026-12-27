"""The signs that forbid a turn: from a relation of the map to a T line."""

import math
import unittest

from pack_support import OsmXml, PackTestCase, builder

import turn_signs

NORTH, EAST = 1.0 / 111195.08, 1.0 / 111195.08 / math.cos(math.radians(21.0))
ROADS = {"south": 1, "north": 2, "east": 3, "west": 4}


def spot(north, east):
    """A position so many metres from the junction at 21.0, 105.8."""
    return 21.0 + north * NORTH, 105.8 + east * EAST


def crossroads(**tags):
    """Four roads that meet at node 1. The names say where they lead; tags
    are what one of them has besides."""
    osm = OsmXml()
    osm.node(1, *spot(0, 0))
    for name, (north, east) in (("south", (-100, 0)), ("north", (100, 0)),
                                ("east", (0, 100)), ("west", (0, -100))):
        number = ROADS[name]
        osm.node(10 + number, *spot(north, east))
        nodes = [10 + number, 1] if name == "south" else [1, 10 + number]
        osm.way(number, nodes, dict({"highway": "primary"},
                                    **tags.get(name, {})))
    return osm


class TurnTestCase(PackTestCase):

    def turns_of(self, osm):
        """(T lines without their letter, what was left out)."""
        osm.node(900, 21.1, 105.9, {"highway": "stop"})
        code, text = self.build(osm, "--only", "points")
        self.assertEqual(code, 0, text)
        lines = self.lines("new.wnpack", "T ")
        self.assertEqual(self.lines("new.wnpack", "H turns"),
                         ["H turns %d" % len(lines)])
        return ([line[2:] for line in lines],
                self.summary(text)["turns"]["left_out"])

    def turn(self, start="south", end="west", roads=None, **tags):
        """The lines of one relation, on the way from one road to another."""
        osm = crossroads(**(roads or {}))
        tags = dict((key.replace("__", ":"), value)
                    for key, value in tags.items())
        osm.relation(1, [("way", ROADS[start], "from"), ("node", 1, "via"),
                         ("way", ROADS[end], "to")],
                     dict({"type": "restriction"}, **tags))
        return self.turns_of(osm)


class PlaceTests(TurnTestCase):

    def test_every_kind(self):
        """Where, coming in which direction, turning into which one."""
        for kind, end, expected in (
                ("no_left_turn", "west", "noLeftTurn 2100000 10580000 0 270"),
                ("no_right_turn", "east", "noRightTurn 2100000 10580000 0 90"),
                ("no_straight_on", "north",
                 "noStraightOn 2100000 10580000 0 0"),
                ("no_u_turn", "south", "noUTurn 2100000 10580000 0 180"),
                ("only_left_turn", "west",
                 "onlyLeftTurn 2100000 10580000 0 270"),
                ("only_right_turn", "east",
                 "onlyRightTurn 2100000 10580000 0 90"),
                ("only_straight_on", "north",
                 "onlyStraightOn 2100000 10580000 0 0"),
                ("only_u_turn", "south",
                 "onlyUTurn 2100000 10580000 0 180")):
            self.assertEqual(self.turn(end=end, restriction=kind),
                             ([expected + " 0 all always"], {}), kind)

    def test_a_u_turn_over_a_short_road(self):
        """Two carriageways 20 m apart and the opening between them: the road
        that nobody may turn into begins 20 m behind the place."""
        osm = OsmXml()
        for number, place in enumerate((
                (-100, 0), (0, 0), (100, 0), (100, -20), (0, -20),
                (-100, -20)), 1):
            osm.node(number, *spot(*place))
        for number, nodes in enumerate(((1, 2), (2, 3), (4, 5), (5, 6),
                                        (2, 5)), 1):
            osm.way(number, nodes, {"highway": "primary", "oneway": "yes"})
        osm.relation(1, [("way", 1, "from"), ("way", 5, "via"),
                         ("way", 4, "to")],
                     {"type": "restriction", "restriction": "no_u_turn"})
        self.assertEqual(self.turns_of(osm), (
            ["noUTurn 2100000 10580000 0 180 20 all always"], {}))

    def test_the_kind_and_the_shape_have_to_agree(self):
        for kind, end in (("no_left_turn", "east"), ("no_right_turn", "west"),
                          ("no_left_turn", "north"), ("no_u_turn", "west"),
                          ("no_straight_on", "west")):
            self.assertEqual(
                self.turn(end=end, restriction=kind),
                ([], {"the shape of the turn is another one": 1}), kind)

    def test_one_way_streets(self):
        # Nobody comes from the south there: the relation is out of date.
        self.assertEqual(
            self.turn(roads={"south": {"oneway": "-1"}},
                      restriction="no_left_turn"),
            ([], {"nobody can arrive that way": 1}))
        # This one comes from the west. The sign stands there all the same.
        self.assertEqual(
            self.turn(roads={"west": {"oneway": "-1"}},
                      restriction="no_left_turn"),
            (["noLeftTurn 2100000 10580000 0 270 0 all always"], {}))

    def test_a_junction_inside_a_road(self):
        """Then nobody knows from which side one comes."""
        osm = crossroads()
        osm.way(5, [13, 1, 14], {"highway": "primary"})
        osm.way(6, [13, 1, 14], {"highway": "primary", "oneway": "yes"})
        for number, start in ((1, 5), (2, 6)):
            osm.relation(number, [("way", start, "from"), ("node", 1, "via"),
                                  ("way", ROADS["south"], "to")], {
                "type": "restriction", "restriction": "no_left_turn"})
        self.assertEqual(self.turns_of(osm), (
            ["noLeftTurn 2100000 10580000 270 180 0 all always"],
            {"the road goes on behind the junction, so the way is not "
             "certain": 1}))

    def test_a_relation_with_a_hole(self):
        osm = crossroads(east={"highway": "construction"})
        for number, members in enumerate((
                [("way", 1, "from"), ("way", 4, "to")],
                [("way", 1, "from"), ("node", 1, "via"), ("way", 77, "to")],
                [("way", 1, "from"), ("node", 12, "via"), ("way", 4, "to")],
                [("way", 1, "from"), ("node", 1, "via"), ("way", 3, "to")])):
            osm.relation(number, members, {"type": "restriction",
                                           "restriction": "no_right_turn"})
        self.assertEqual(self.turns_of(osm), ([], {
            "a member is missing in the relation": 1,
            "a road is not in the file": 1, "the roads do not meet": 1,
            "a road that is not there yet": 1}))

    def test_a_turn_beyond_the_box_of_the_pack(self):
        osm = OsmXml()
        for number, place in enumerate(((7.9, 105.8), (7.95, 105.8)), 1):
            osm.node(number, *place)
        osm.way(1, [1, 2], {"highway": "primary"})
        osm.relation(1, [("way", 1, "from"), ("node", 2, "via"),
                         ("way", 1, "to")],
                     {"type": "restriction", "restriction": "no_u_turn"})
        self.assertEqual(self.turns_of(osm), ([], {}))

    def test_one_sign_for_both_carriageways(self):
        """The road from the south crosses two carriageways 20 m apart, and
        both have a relation. The place that comes first stays."""
        for first, second in ((1, 2), (2, 1)):
            osm = OsmXml()
            for number, place in ((1, (0, 0)), (2, (20, 0)), (3, (-100, 0)),
                                  (4, (0, -100)), (5, (20, -100))):
                osm.node(number, *spot(*place))
            osm.way(1, [3, 1], {"highway": "primary"})
            osm.way(2, [1, 2], {"highway": "primary"})
            osm.way(3, [1, 4], {"highway": "primary"})
            osm.way(4, [2, 5], {"highway": "primary"})
            for number, start, via, end in ((first, 1, 1, 3),
                                            (second, 2, 2, 4)):
                osm.relation(number, [
                    ("way", start, "from"), ("node", via, "via"),
                    ("way", end, "to")],
                    {"type": "restriction", "restriction": "no_left_turn"})
            self.assertEqual(self.turns_of(osm), (
                ["noLeftTurn 2100000 10580000 0 270 0 all always"], {}))

    def test_the_first_place_also_when_it_is_the_northern_one(self):
        def sign(lat, heading, turned, who="all"):
            return ("noLeftTurn", lat, 10580000, heading, turned, 0, who,
                    "always")
        south, north = sign(2100000, 180, 90), sign(2100020, 180, 90)
        self.assertEqual(turn_signs.join_signs([south, north]), [north])
        self.assertEqual(turn_signs.join_signs([north, south]), [north])
        for other in (sign(2100020, 0, 90), sign(2100020, 180, 0),
                      sign(2100020, 180, 90, "cars"), sign(2100040, 180, 90)):
            self.assertEqual(turn_signs.join_signs([south, other]),
                             sorted([south, other]))


class WhoTests(TurnTestCase):

    def who(self, **tags):
        lines, left_out = self.turn(**tags)
        return lines[0].split(" ")[6] if lines else sorted(left_out)

    def test_who_is_excepted(self):
        for value, expected in (
                ("motorcycle", "cars"), ("bicycle;motorcycle;mofa", "cars"),
                ("motorcycle,bicycle", "cars"), ("bicycle;motorcyle", "cars"),
                ("bicycle;motorycle", "cars"), ("bicycle, motorbike", "cars"),
                ("motorcar;bus", "motorbikes"), ("car", "motorbikes"),
                ("bicycle;moped", "all"), ("bus;psv;hgv", "all"),
                ("motorcar;motorcycle",
                 ["neither for cars nor for motorbikes"]),
                ("motorcycle;motorcar",
                 ["neither for cars nor for motorbikes"]),
                ("motor_vehicle", ["neither for cars nor for motorbikes"])):
            self.assertEqual(
                self.who(restriction="no_left_turn", **{"except": value}),
                expected, value)

    def test_signs_for_one_kind_of_vehicle(self):
        for tags, expected in (
                ({"restriction__motorcar": "no_left_turn"}, "cars"),
                ({"restriction__motorcycle": "no_left_turn"}, "motorbikes"),
                ({"restriction__hgv": "no_left_turn"},
                 ["for lorries, buses or taxis alone"]),
                ({"restriction": "no_left_turn", "motorcycle": "no"},
                 ["tags that contradict each other"])):
            self.assertEqual(self.who(**tags), expected, tags)

    def test_a_road_that_not_everybody_may_use(self):
        """The road for cars and the one for motorbikes run side by side."""
        for road, rules, expected in (
                ({"motorcycle": "no"}, {}, "cars"),
                ({"motorcar": "no"}, {}, "motorbikes"),
                ({"motor_vehicle": "no", "motorcar": "yes"}, {}, "all"),
                ({"motorcycle": "no"}, {"except": "motorcar"},
                 ["a road that they may not use"]),
                ({"motorcar": "no"}, {"except": "motorcycle"},
                 ["a road that they may not use"])):
            self.assertEqual(
                self.who(roads={"south": road}, restriction="no_left_turn",
                         **rules), expected, (road, rules))


class HoursTests(TurnTestCase):

    def test_the_hours_of_a_line(self):
        for value, expected in (
                ("(06:00-09:00,16:00-19:30)",
                 "1234567/0600-0900,1600-1930"),
                ("(06:00-09:00; 16:00-19:30)",
                 "1234567/0600-0900,1600-1930"),
                ("06:00-22:00", "1234567/0600-2200"),
                ("(Mo-Fr 6:30-8:30)", "12345/0630-0830"),
                ("(Sa,Su)", "67/0000-2400"),
                ("(Sa-Mo 22:00-05:00)", "167/2200-0500"),
                ("(Fr 18:00-23:59, Sa-Su 00:00-23:59)",
                 "5/1800-2400+67/0000-2400"),
                ("(Mo-Su 00:00-24:00)", "always")):
            lines, left_out = self.turn(
                restriction__conditional="no_left_turn @ " + value)
            self.assertEqual((lines[0].split(" ")[-1], left_out),
                             (expected, {}), value)
            self.assertRegex(lines[0].split(" ")[-1], turn_signs.HOURS_RE)

    def test_conditions_that_are_no_hours(self):
        for value in ("(weight>7.5)", "(06:00:08:00)", "(2026 Dec 24)", "(PH)",
                      "(Mo-Fr 06:00-08:00 AND weight>5)", "(25:00-26:00)",
                      "(06:00-06:00)"):
            for plain in ({}, {"restriction": "no_left_turn"}):
                self.assertEqual(
                    self.turn(restriction__conditional="no_left_turn @ "
                              + value, **plain),
                    ([], {"a condition other than days and hours": 1}), value)

    def test_two_rules_in_one_relation(self):
        osm = crossroads()
        osm.relation(1, [("way", 1, "from"), ("node", 1, "via"),
                         ("way", 4, "to")], {
            "type": "restriction", "restriction": "no_left_turn",
            "restriction:conditional":
                "no_left_turn @ (06:00-08:00); no_u_turn @ (Su)"})
        self.assertEqual(self.turns_of(osm), (
            ["noLeftTurn 2100000 10580000 0 270 0 all 1234567/0600-0800"],
            {"the shape of the turn is another one": 1}))


if __name__ == "__main__":
    unittest.main()
