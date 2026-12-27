"""From a small map to the lines of the pack: one test per rule."""

import math
import unittest

from pack_support import OsmXml, PackTestCase, builder, stamp

ROAD = {"highway": "primary", "maxspeed": "60"}
LINE = [(21.0, 105.8), (21.001, 105.8005), (21.002, 105.8)]
DEGREE_M = 111195.08      # metres in one degree of latitude


class PointTests(PackTestCase):

    def points_of(self, osm, name="new.wnpack"):
        code, text = self.build(osm, "--only", "points", out=name)
        self.assertEqual(code, 0, text)
        return self.lines(name, "P ")

    def test_one_point_of_every_kind(self):
        osm = OsmXml()
        osm.node(1, 21.01, 105.8, {"highway": "speed_camera",
                                   "maxspeed": "60", "direction": "90"})
        osm.node(2, 21.02, 105.8, {"man_made": "surveillance",
                                   "surveillance:zone": "traffic",
                                   "direction": "45"})
        osm.node(3, 21.03, 105.8, {"highway": "traffic_signals"})
        osm.node(4, 21.04, 105.8, {"railway": "level_crossing"})
        osm.node(5, 21.05, 105.8, {"barrier": "toll_booth"})
        osm.node(6, 21.06, 105.8, {"traffic_calming": "hump"})
        osm.node(7, 21.07, 105.8, {"traffic_sign": "VN:P.127[50]",
                                   "direction": "SW"})
        osm.node(8, 21.08, 105.8, {"highway": "stop"})
        osm.node(9, 21.09, 105.8, {"hazard": "curve"})
        osm.node(10, 21.10, 105.8)
        osm.node(11, 21.11, 105.8)
        osm.relation(20, [("node", 10, "device")],
                     {"type": "enforcement", "enforcement": "average_speed",
                      "maxspeed": "80"})
        osm.relation(21, [("node", 11, "device"), ("node", 1, "from")],
                     {"type": "enforcement", "enforcement": "traffic_signals",
                      "maxspeed": "50"})
        lines = self.points_of(osm)
        self.assertEqual(lines, [
            "P averageSpeedCamera 2110000 10580000 80 -1",
            "P hazard 2109000 10580000 0 -1",
            "P levelCrossing 2104000 10580000 0 -1",
            "P redLightCamera 2111000 10580000 0 -1",
            "P speedBump 2106000 10580000 0 -1",
            "P speedCamera 2101000 10580000 60 90",
            "P speedLimitSign 2107000 10580000 50 225",
            "P stopSign 2108000 10580000 0 -1",
            "P tollBooth 2105000 10580000 0 -1",
            "P trafficCamera 2102000 10580000 0 -1",
            "P trafficLight 2103000 10580000 0 -1"])
        self.assertEqual(sorted(line.split()[1] for line in lines),
                         sorted(builder.KINDS))

    def test_nodes_that_are_no_alert(self):
        osm = OsmXml()
        osm.node(1, 21.0, 105.8, {"highway": "stop"})
        for number, tags in enumerate((
                {"highway": "crossing", "crossing": "uncontrolled"},
                {"crossing": "traffic_signals"},        # a cycle track, say
                {"highway": "no_traffic_signals"},
                {"man_made": "surveillance", "surveillance:zone": "town"},
                {"surveillance:zone": "traffic"},
                {"traffic_calming": "island"},
                {"traffic_sign": "VN:P.127"},          # no number anywhere
                {"traffic_sign": "VN:P.127a[50]"},     # at night only
                {"traffic_sign": "VN:P.102", "maxspeed": "50"},
                {"traffic_sign": "city_limit"},
                {"hazard": "no"}), 10):
            osm.node(number, 21.0 + number / 100.0, 105.8, tags)
        self.assertEqual(self.points_of(osm),
                         ["P stopSign 2100000 10580000 0 -1"])

    def test_signals_of_one_junction_become_one_light(self):
        osm = OsmXml()
        # A square of 22 m and one more signal 56 m from it: more than 45 m,
        # so that is a light of its own.
        for number, (lat, lon) in enumerate((
                (21.0000, 105.8000), (21.0002, 105.8000), (21.0000, 105.8002),
                (21.0002, 105.8002), (21.0007, 105.8001)), 1):
            osm.node(number, lat, lon, {"highway": "traffic_signals"})
        self.assertEqual(self.points_of(osm), [
            "P trafficLight 2100010 10580010 0 -1",
            "P trafficLight 2100070 10580010 0 -1"])

    def test_a_wide_junction_has_a_light_near_every_signal(self):
        """The app takes a light within 20 m of the ridden line, and at such a
        junction nobody comes that close to the middle."""
        osm = OsmXml()
        # Two signals beside each other at each of four stop lines, 44 m
        # from the middle and so no more than 45 m from the next.
        step = 1.0 / DEGREE_M
        east = step / math.cos(math.radians(21.0))
        signals = [(21.0 + n * step, 105.8 + e * east) for n, e in (
            (44, 0), (44, 8), (-44, 0), (-44, -8), (0, 44), (-8, 44), (0, -44),
            (8, -44), (0, 0))]
        for number, (lat, lon) in enumerate(signals, 1):
            osm.node(number, lat, lon, {"highway": "traffic_signals"})
        code, text = self.build(osm, "--only", "points")
        self.assertEqual(code, 0, text)
        stats = self.summary(text)["points"]["clustering"]["trafficLight"]
        self.assertEqual((stats["clusters"],
                          stats["clusters_with_several_points"]), (1, 1))
        lights = [(int(line.split()[2]) / 1e5, int(line.split()[3]) / 1e5)
                  for line in self.lines("new.wnpack", "P trafficLight")]
        self.assertEqual(len(lights), 5)
        for signal in signals:
            self.assertLess(min(builder.distance_m(*signal, *light)
                                for light in lights), 20.0)

    def test_a_wide_junction_stays_one(self):
        """The app joins lights that follow each other within 40 m, and the
        two stop lines are 44 m apart."""
        osm = OsmXml()
        for number, north in enumerate((0, 44), 1):
            osm.node(number, 21.0 + north / DEGREE_M, 105.8,
                     {"highway": "traffic_signals"})
        self.assertEqual(self.points_of(osm), [
            "P trafficLight %d 10580000 0 -1" % lat
            for lat in (2100000, 2100020, 2100040)])

    def test_a_node_that_is_a_light_and_something_else(self):
        for value in ("traffic_signals;crossing", "crossing; traffic_signals"):
            osm = OsmXml()
            osm.node(1, 21.0, 105.8, {"highway": value})
            self.assertEqual(self.points_of(osm),
                             ["P trafficLight 2100000 10580000 0 -1"], value)

    def test_crossings_with_lights_away_from_the_known_ones(self):
        osm = OsmXml()
        step = 1.0 / DEGREE_M
        osm.node(1, 21.0, 105.8, {"highway": "traffic_signals"})
        osm.node(2, 21.0 + 44.8 * step, 105.8,
                 {"highway": "crossing", "crossing": "traffic_signals"})
        osm.node(3, 21.0 - 45.2 * step, 105.8,
                 {"highway": "crossing", "crossing": "traffic_signals"})
        # The two halves of one crossing over a wide road.
        osm.node(4, 21.1, 105.8, {"highway": "crossing",
                                  "crossing:signals": "yes"})
        osm.node(5, 21.1002, 105.8, {"highway": "crossing",
                                     "crossing": "traffic_signals"})
        self.assertEqual(self.points_of(osm), [
            "P trafficLight 2099959 10580000 0 -1",
            "P trafficLight 2100000 10580000 0 -1",
            "P trafficLight 2110010 10580000 0 -1"])

    def test_booths_and_bumps_are_grouped_with_distances_of_their_own(self):
        osm = OsmXml()
        # 33 m apart: one toll plaza (120 m), but two rows of bumps (25 m).
        for number, tags in enumerate(({"barrier": "toll_booth"},
                                       {"traffic_calming": "bump"})):
            osm.node(10 * number + 1, 21.0000, 105.8, tags)
            osm.node(10 * number + 2, 21.0003, 105.8, tags)
        self.assertEqual(self.points_of(osm), [
            "P speedBump 2100000 10580000 0 -1",
            "P speedBump 2100030 10580000 0 -1",
            "P tollBooth 2100015 10580000 0 -1"])

    def test_every_value_that_is_a_bump(self):
        for value in ("bump", "hump", "table", "cushion", "rumble_strip",
                      "mini_bumps", "dip", "yes", " Table ", "island;hump"):
            osm = OsmXml()
            osm.node(1, 21.0, 105.8, {"traffic_calming": value})
            self.assertEqual(self.points_of(osm),
                             ["P speedBump 2100000 10580000 0 -1"], value)

    @staticmethod
    def row(tags, count, north, east):
        """So many nodes in a straight row, one step given in metres."""
        osm = OsmXml()
        for number in range(count):
            osm.node(number + 1, 21.0 + number * north / DEGREE_M,
                     105.8 + number * east / DEGREE_M
                     / math.cos(math.radians(21.0)), tags)
        return osm

    def test_distances_of_the_grouped_kinds_in_every_direction(self):
        for tags, link in (({"highway": "traffic_signals"}, 45.0),
                           ({"barrier": "toll_booth"}, 120.0),
                           ({"traffic_calming": "bump"}, 25.0)):
            for north, east in ((1, 0), (0, 1), (0.6, 0.8), (0.6, -0.8)):
                for count, step, expected in (
                        (2, link - 0.2, 1), (2, link + 0.2, 2),
                        # Each is linked to the next, but no group is wider
                        # than 300 m: these rows are 299.7 and 300.3 m long.
                        (16, 19.98, 1), (16, 20.02, 2)):
                    code, text = self.build(
                        self.row(tags, count, step * north, step * east),
                        "--only", "points")
                    self.assertEqual(code, 0, text)
                    groups = self.summary(text)["points"]["clustering"]
                    self.assertEqual(
                        sum(kind["clusters"] for kind in groups.values()),
                        expected, (tags, north, east, step))

    def test_a_long_row_is_cut_in_the_middle(self):
        step = 20.0 / DEGREE_M
        self.assertEqual(
            self.points_of(self.row({"traffic_calming": "bump"}, 20, 20, 0)),
            ["P speedBump %d 10580000 0 -1" % builder.e5(21.0 + middle * step)
             for middle in (4.5, 14.5)])

    def test_the_devices_of_enforcement_relations(self):
        osm = OsmXml()
        osm.node(1, 21.0, 105.8)
        osm.node(2, 21.1, 105.8, {"highway": "speed_camera", "maxspeed": "60"})
        osm.node(3, 21.2, 105.8, {"highway": "speed_camera"})
        osm.node(4, 21.2004, 105.8, {"highway": "speed_camera"})
        osm.node(5, 21.20025, 105.8)     # 28 m from camera 3, 17 m from 4
        for relation_id, member, limit in (
                (11, ("node", 1, "device"), "50"),    # one device, three
                (12, ("node", 1, "device"), "80"),    # relations: the lowest
                (13, ("node", 1, "device"), None),    # limit counts
                (14, ("node", 2, "device"), "40"),    # the camera has its own
                (15, ("node", 5, "device"), "70"),    # goes to the nearest
                (16, ("way", 1, "device"), "30"),     # not the node 1
                (17, ("node", 1, "from"), "30")):     # no device
            tags = {"type": "enforcement", "enforcement": "maxspeed"}
            if limit:
                tags["maxspeed"] = limit
            osm.relation(relation_id, [member], tags)
        self.assertEqual(self.points_of(osm), [
            "P speedCamera 2100000 10580000 50 -1",
            "P speedCamera 2110000 10580000 60 -1",
            "P speedCamera 2120000 10580000 0 -1",
            "P speedCamera 2120040 10580000 70 -1"])

    def test_a_camera_that_is_mapped_twice(self):
        osm = OsmXml()
        osm.node(1, 21.0000, 105.8, {"highway": "speed_camera"})
        osm.node(2, 21.0002, 105.8)      # 22 m away: the same camera
        osm.node(3, 21.0004, 105.8)      # 44 m away: another one
        for relation_id, device in ((5, 2), (6, 3), (7, 3)):
            osm.relation(relation_id, [("node", device, "device")],
                         {"type": "enforcement", "enforcement": "maxspeed",
                          "maxspeed": "70" if relation_id < 7 else "50"})
        self.assertEqual(self.points_of(osm), [
            "P speedCamera 2100000 10580000 70 -1",
            "P speedCamera 2100040 10580000 50 -1"])

    def test_the_limit_of_a_sign(self):
        for tags, expected in (
                ({"traffic_sign": "VN:P.127[60]"}, "60 -1"),
                ({"traffic_sign": "VN:P.127", "maxspeed": "40"}, "40 -1"),
                ({"traffic_sign": "maxspeed", "maxspeed": "80"}, "80 -1"),
                ({"traffic_sign": "maxspeed=50"}, "50 -1"),
                ({"traffic_sign": "VN:P.102,127[30]"}, "30 -1"),
                ({"traffic_sign": "P.127[60]"}, "60 -1"),
                ({"traffic_sign": "VN:127[5]"}, "5 -1"),
                ({"traffic_sign": "VN:P.127[120]"}, "120 -1"),
                ({"traffic_sign": "VN:P.127[60]", "direction": "360"}, "60 0"),
                ({"traffic_sign": "VN:P.127[60]", "direction": "359"},
                 "60 359"),
                ({"traffic_sign": "VN:P.127[60]", "direction": "361"},
                 "60 -1"),
                ({"traffic_sign": "VN:P.127[60]", "direction": "forward"},
                 "60 -1")):
            osm = OsmXml()
            osm.node(1, 21.0, 105.8, tags)
            self.assertEqual(self.points_of(osm), [
                "P speedLimitSign 2100000 10580000 " + expected], tags)


    def test_signs_on_the_same_spot(self):
        osm = OsmXml()
        for number, limit in enumerate((60, 50, 60), 1):
            osm.node(number, 21.0, 105.8,
                     {"traffic_sign": "VN:P.127[%d]" % limit})
        self.assertEqual(self.points_of(osm), [
            "P speedLimitSign 2100000 10580000 50 -1",
            "P speedLimitSign 2100000 10580000 60 -1"])


class WayTests(PackTestCase):

    def way_line(self, tags, positions=LINE):
        """The W line of one road, or None when it is not in the pack."""
        osm = OsmXml()
        osm.road(1, positions, tags)
        # A second road far away, because a pack without any road is refused.
        osm.road(2, [(10.0, 106.0), (10.1, 106.0)], ROAD)
        code, text = self.build(osm, "--only", "ways")
        self.assertEqual(code, 0, text)
        lines = [line for line in self.lines("new.wnpack", "W ")
                 if line.split()[7] != "1000000"]
        self.assertLessEqual(len(lines), 1)
        return lines[0] if lines else None

    def test_every_field_of_a_way(self):
        line = self.way_line({
            "highway": "trunk", "maxspeed": "80", "maxspeed:motorcycle": "60",
            "oneway": "yes", "lanes": "4", "maxspeed:type": "VN:rural"})
        fields = line.split(" ")
        self.assertEqual(fields[:7], ["W", "80", "60", "1", "4", "2", "1"])
        self.assertEqual(fields[7:11],
                         ["2100000", "10580000", "2100200", "10580050"])
        self.assertEqual(builder.polyline_decode(fields[11]), [
            (2100000, 10580000), (2100100, 10580050), (2100200, 10580000)])

    def test_with_and_without_a_motorcycle_limit(self):
        for value, expected in ((None, "0"), ("40", "40"), ("none", "0"),
                                ("300", "0"), ("25 mph", "40"), ("5", "5"),
                                ("120", "120")):
            tags = dict(ROAD)
            if value is not None:
                tags["maxspeed:motorcycle"] = value
            self.assertEqual(self.way_line(tags).split()[1:3],
                             ["60", expected], value)

    def test_zones(self):
        for value, expected in (("VN:urban", "1"), ("vn:URBAN", "1"),
                                ("VN:rural", "2"), ("VN:motorway", "0"),
                                ("sign", "0"), ("DE:urban", "0")):
            line = self.way_line(dict(ROAD, **{"maxspeed:type": value}))
            self.assertEqual(line.split()[5], expected, value)
        self.assertEqual(self.way_line(ROAD).split()[5], "0")

    def test_oneway(self):
        forward = [(2100000, 10580000), (2100100, 10580050),
                   (2100200, 10580000)]
        for tags, flag, reverse in (
                ({}, "0", False), ({"oneway": "yes"}, "1", False),
                ({"oneway": "no"}, "0", False), ({"oneway": "1"}, "1", False),
                ({"oneway": "true"}, "1", False),
                ({"highway": "motorway", "oneway": "false"}, "0", False),
                ({"highway": "motorway", "oneway": "0"}, "0", False),
                ({"oneway": "-1"}, "1", True),
                ({"oneway": "reverse"}, "1", True),
                ({"junction": "roundabout"}, "1", False),
                ({"highway": "motorway"}, "1", False),
                ({"highway": "motorway_link"}, "1", False),
                ({"highway": "motorway", "oneway": "no"}, "0", False),
                ({"highway": "motorway", "oneway": "-1"}, "1", True)):
            fields = self.way_line(dict(ROAD, **tags)).split()
            self.assertEqual(fields[3], flag, tags)
            # -1 means against the drawn line: the pack turns the line round.
            self.assertEqual(builder.polyline_decode(fields[11]),
                             forward[::-1] if reverse else forward, tags)

    def test_limits(self):
        for value, expected in (
                ("60", "60"), ("60 km/h", "60"), ("30 mph", "48"),
                ("5", "5"), ("120", "120"), ("4", None), ("130", None),
                ("none", None), ("signals", None), ("VN:urban", None),
                ("50;60", None), ("-50", None)):
            line = self.way_line(dict(ROAD, maxspeed=value))
            self.assertEqual(line.split()[1] if line else None, expected,
                             value)

    def test_limits_of_one_kind_of_vehicle(self):
        """Nobody gets the number of the others as his own. The app shows a
        motorbike nothing where the lanes are 100 more."""
        cars, bikes = "maxspeed:motorcar", "maxspeed:motorcycle"
        one_way = {"oneway": "yes"}
        for tags, expected in (
                ({cars: "80", bikes: "70"}, ["80", "70", "2"]),
                ({cars: "80"}, ["80", "0", "102"]),
                ({bikes: "50"}, ["0", "50", "2"]),
                ({cars: "80", "motorcycle": "no"}, ["80", "0", "102"]),
                ({cars: "80", bikes: "none"}, ["80", "0", "102"]),
                ({"maxspeed": "none", cars: "80"}, ["80", "0", "102"]),
                ({"maxspeed": "60", cars: "none"}, ["60", "0", "2"]),
                # The plain number is for all the others.
                ({"maxspeed": "60", cars: "80"}, ["80", "60", "2"]),
                ({"maxspeed": "60", cars: "60"}, ["60", "0", "2"]),
                ({"maxspeed": "60", cars: "80", bikes: "50"},
                 ["80", "50", "2"]),
                ({"maxspeed": "60", cars: "80", "motorcycle": "no"},
                 ["80", "0", "102"]),
                # A motorbike may not go 80 where two directions share a road.
                ({"maxspeed": "80", cars: "90"}, ["90", "0", "102"]),
                (dict(one_way, maxspeed="80", **{cars: "90"}),
                 ["90", "80", "2"])):
            line = self.way_line(dict(tags, highway="primary", lanes="2"))
            fields = line.split() if line else [""] * 5
            self.assertEqual(fields[1:3] + fields[4:5], expected, tags)
        self.assertIsNone(self.way_line({"highway": "primary", cars: "no"}))
        # The car lanes beside the road for motorbikes, with the number of a
        # sign for them: nobody there has a limit from it.
        self.assertIsNone(self.way_line({
            "highway": "primary", bikes: "80", "motorcycle": "no"}))

    def test_lanes_and_classes(self):
        for value, expected in (("1", "1"), ("2", "2"), ("12", "12"),
                                ("13", "0"), ("2.5", "0"), ("0", "0"),
                                ("two", "0")):
            line = self.way_line(dict(ROAD, lanes=value))
            self.assertEqual(line.split()[4], expected, value)
        self.assertEqual(self.way_line(ROAD).split()[4], "0")
        for index, name in enumerate(builder.HIGHWAY_CLASSES):
            line = self.way_line(dict(ROAD, highway=name))
            self.assertEqual(line.split()[6], str(index), name)

    def test_roads_closed_to_motorbikes(self):
        """They have 100 lanes more: the app keeps their limit for cars."""
        for tags, expected in (
                ({}, "2"), ({"motorcycle": "yes"}, "2"),
                ({"motorcycle": "designated"}, "2"),
                ({"motorcycle": "no"}, "102"), ({"motorroad": "yes"}, "102"),
                ({"motorroad": "yes", "motorcycle": "yes"}, "2"),
                ({"highway": "motorway"}, "102"),
                ({"highway": "motorway_link"}, "102"),
                ({"highway": "motorway", "motorcycle": "yes"}, "2"),
                ({"motorroad": "yes", "maxspeed:motorcycle": "50"}, "2"),
                ({"motorcycle": "no", "maxspeed:motorcycle": "50"}, "102"),
                ({"motorcycle": "no", "maxspeed:motorcycle": "50",
                  "motorcycle:conditional": "yes @ (06:00-09:00)"}, "2"),
                ({"motorcycle": "no", "maxspeed:motorcycle": "50",
                  "motorcycle:conditional": "no @ (06:00-09:00)"}, "102"),
                ({"motorcycle": "no", "maxspeed:motorcycle": "50",
                  "motorcycle:lanes": "no|designated"}, "2")):
            line = self.way_line(dict(ROAD, lanes="2", **tags))
            self.assertEqual(line.split()[4], expected, tags)
            self.assertEqual(line.split()[2], "50" if expected == "2" and
                             "maxspeed:motorcycle" in tags else "0", tags)
        line = self.way_line(dict(ROAD, motorcycle="no"))
        self.assertEqual(line.split()[4], "100")

    def test_ways_that_are_not_in_the_pack(self):
        self.assertIsNone(self.way_line({"highway": "primary"}))
        self.assertIsNone(self.way_line({"railway": "rail", "maxspeed": "60"}))
        self.assertIsNone(self.way_line(dict(ROAD, highway="track")))
        self.assertIsNone(self.way_line(dict(ROAD, highway="construction")))
        # Two nodes on the same spot are no road.
        self.assertIsNone(self.way_line(ROAD, [(21.0, 105.8)] * 2))

    def test_roads_from_the_same_corner(self):
        osm = OsmXml()
        for number in range(8):
            osm.road(number + 1, LINE,
                     dict(ROAD, maxspeed=str(30 + number * 3 % 8 * 10)))
        osm.road(9, LINE, dict(ROAD, maxspeed="50"))    # drawn twice
        code, text = self.build(osm, "--only", "ways")
        self.assertEqual(code, 0, text)
        lines = self.lines("new.wnpack", "W ")
        self.assertEqual(sorted(int(line.split()[1]) for line in lines),
                         [30, 40, 50, 60, 70, 80, 90, 100])
        self.assertEqual(lines, sorted(lines))          # a fixed order

    def test_the_polyline_example_of_google(self):
        points = [(3850000, -12020000), (4070000, -12095000),
                  (4325200, -12645300)]
        text = "_p~iF~ps|U_ulLnnqC_mqNvxq`@"
        self.assertEqual(builder.polyline_encode(points), text)
        self.assertEqual(builder.polyline_decode(text), points)
        # Where one character is no longer enough.
        for step, text in ((15, "]?"), (16, "_@?"), (-16, "^?"), (-17, "`@?")):
            self.assertEqual(builder.polyline_encode([(step, 0)]), text)
            self.assertEqual(builder.polyline_decode(text), [(step, 0)])


class ExpresswayPointTests(PackTestCase):

    def test_points_that_only_cars_can_meet(self):
        """They get "-1 1" behind the direction: a motorbike may ride below."""
        osm = OsmXml()
        osm.road(1, [(21.0, 105.8), (21.05, 105.8)],
                 {"highway": "motorway", "maxspeed": "90"})
        # Open to motorbikes, and across the expressway at 21.03.
        osm.road(2, [(21.03, 105.79), (21.03, 105.81)], ROAD)
        # Closed to motorbikes, but a street with a lane for them beside it.
        osm.road(3, [(21.0, 105.9), (21.05, 105.9)],
                 dict(ROAD, motorcycle="no"))
        # 1e-5 degrees of longitude are 1.04 m here.
        for number, (lat, lon, tags) in enumerate((
                (21.01, 105.80002, {"highway": "speed_camera",
                                    "maxspeed": "90", "direction": "45"}),
                (21.012, 105.80004, {"highway": "speed_camera"}),
                (21.02, 105.8, {"traffic_sign": "VN:P.127[90]"}),
                (21.021, 105.8, {"highway": "traffic_signals"}),
                (21.03, 105.8, {"highway": "speed_camera"}),
                (21.02, 105.9, {"highway": "speed_camera"})), 1):
            osm.node(number, lat, lon, tags)
        code, text = self.build(osm)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.lines("new.wnpack", "P "), [
            "P speedCamera 2101000 10580002 90 45 -1 1",
            "P speedCamera 2101200 10580004 0 -1",
            "P speedCamera 2102000 10590000 0 -1",
            "P speedCamera 2103000 10580000 0 -1",
            "P speedLimitSign 2102000 10580000 90 -1 -1 1",
            "P trafficLight 2102100 10580000 0 -1"])


class PackBoxTests(PackTestCase):
    """The app refuses a pack that reaches beyond 8..24 north, 102..110 east."""

    def test_nothing_outside_the_box_gets_into_the_pack(self):
        osm = OsmXml()
        osm.node(1, 21.0, 105.8, {"highway": "stop"})
        osm.node(2, 22.5, 101.9999, {"highway": "stop"})     # just outside
        osm.node(3, 22.5, 102.0, {"highway": "stop"})        # on the edge
        osm.node(4, 24.001, 105.0, {"highway": "traffic_signals"})
        osm.road(1, LINE, ROAD)
        osm.road(2, [(22.4, 102.1), (22.4, 101.9)], ROAD)    # reaches out
        osm.road(3, [(22.4, 101.8), (22.4, 101.9)], ROAD)    # outside
        osm.road(4, [(22.4, 102.1), (22.4, 102.0)], ROAD)    # to the edge
        code, text = self.build(osm)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.lines("new.wnpack", "P "), [
            "P stopSign 2100000 10580000 0 -1",
            "P stopSign 2250000 10200000 0 -1"])
        self.assertEqual(
            [line.split()[7:11] for line in self.lines("new.wnpack", "W ")],
            [["2100000", "10580000", "2100200", "10580050"],
             ["2240000", "10200000", "2240000", "10210000"]])
        self.assertEqual(self.lines("new.wnpack", "H bbox"),
                         ["H bbox 21.00000 102.00000 22.50000 105.80050"])
        summary = self.summary(text)
        self.assertEqual(summary["points"]["notes"],
                         {"point outside the box of the pack (dropped)": 2})
        self.assertEqual(summary["ways"]["skipped"],
                         {"not inside the box of the pack": 2})

    def test_every_edge(self):
        # The same numbers as in the app.
        self.assertEqual(builder.PACK_BOX_E5,
                         (800000, 10200000, 2400000, 11000000))
        on_the_edge = ((8.0, 105.0), (21.0, 102.0), (21.0, 110.0),
                       (24.0, 105.0))
        outside = ((7.99999, 105.0), (21.0, 101.99999), (21.0, 110.00001),
                   (24.00001, 105.0))
        osm = OsmXml()
        for number, (lat, lon) in enumerate(on_the_edge + outside, 1):
            osm.node(number, lat, lon, {"highway": "stop"})
            osm.road(number, [(16.0, 107.0), (lat, lon)], ROAD)
        code, text = self.build(osm)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.lines("new.wnpack", "P "), [
            "P stopSign %d %d 0 -1" % (lat * 100000, lon * 100000)
            for lat, lon in on_the_edge])
        self.assertEqual(len(self.lines("new.wnpack", "W ")), 4)
        self.assertEqual(self.lines("new.wnpack", "H bbox"),
                         ["H bbox 8.00000 102.00000 24.00000 110.00000"])

    def test_the_self_check_knows_the_box(self):
        points = [("stopSign", 2100000, 10199999, 0, -1)]
        blob, _ = builder.build_pack_bytes(points, [], "2026-12-24", stamp())
        self.assertEqual(builder.self_check(blob, 1, 0),
                         ["the content reaches beyond the box of the pack"])


class WholePackTests(PackTestCase):

    @staticmethod
    def village():
        """A map with something for every query, on both sides of 16 north."""
        osm = OsmXml()
        kinds = [dict(rule) for rule in builder.NODE_RULES]
        for number in range(60):
            tags = dict((key, (value or "bump").strip("*")) for key, value
                        in kinds[number % len(kinds)].items())
            if number % 4 == 0:
                tags["traffic_sign"] = "VN:P.127[%d]" % (30 + number)
            osm.node(number, 10.0 + number * 0.2, 106.0 + number * 0.01, tags)
        for number in range(56):
            name = builder.HIGHWAY_CLASSES[number % 14]
            south = 10.0 + number * 0.2
            osm.road(100 + number, [(south, 106.0), (south + 0.3, 106.1),
                                    (south + 0.4, 106.0)],
                     {"highway": name, "maxspeed": str(30 + number),
                      "oneway": ("yes", "-1", "no")[number % 3]})
        osm.relation(500, [("node", 100000, "device"), ("node", 7, "from")],
                     {"type": "enforcement", "enforcement": "maxspeed",
                      "maxspeed": "60"})
        # From the end of a road to the next one, without a limit of its own.
        osm.way(501, [osm.ways[2][1][-1], osm.ways[3][1][-1]],
                {"highway": "service"})
        osm.relation(502, [("way", 501, "to"), ("way", osm.ways[2][0], "from"),
                           ("node", osm.ways[2][1][-1], "via")],
                     {"type": "restriction", "restriction": "no_right_turn"})
        return osm

    def test_the_header(self):
        now = stamp()
        code, text = self.build(self.village(), timestamp=now)
        self.assertEqual(code, 0, text)
        lines = self.read("new.wnpack").decode("ascii").split("\n")
        points = [line for line in lines if line.startswith("P ")]
        ways = [line for line in lines if line.startswith("W ")]
        turns = [line for line in lines if line.startswith("T ")]
        self.assertEqual(lines[:9], [
            "WNPACK 1", "H region VN", "H generated 2026-12-24",
            "H osm_timestamp " + now,
            "H attribution (c) OpenStreetMap contributors, ODbL 1.0, "
            "openstreetmap.org/copyright",
            "H bbox 10.00000 106.00000 21.80000 106.59000",
            "H points %d" % len(points), "H ways %d" % len(ways),
            "H turns 1"])
        self.assertEqual(len(turns), 1)
        self.assertEqual(len(ways), 56)
        self.assertEqual(lines, lines[:9] + points + ways + turns + [""])
        self.assertEqual(self.summary(text)["pack"]["points"], len(points))

    def test_both_sources_give_the_same_pack(self):
        osm = self.village()
        now = stamp()
        cache = self.fill_cache(osm, now)
        code, text = self.run_builder(
            "--offline", "--cache", cache, "--date", "2026-12-24",
            "--out", self.path("servers.wnpack"))
        self.assertEqual(code, 0, text)
        code, text = self.build(osm, timestamp=now, out="file.wnpack")
        self.assertEqual(code, 0, text)
        self.assertGreater(len(self.lines("file.wnpack", "P ")), 50)
        self.assertEqual(self.read("servers.wnpack"), self.read("file.wnpack"))

    def test_the_order_in_the_file_does_not_change_the_pack(self):
        osm = self.village()
        now = stamp()
        self.build(osm, timestamp=now, out="one.wnpack")
        osm.nodes.reverse()
        osm.ways.reverse()
        code, _ = self.build(osm, timestamp=now, out="two.wnpack")
        self.assertEqual(code, 0)
        self.assertEqual(self.read("one.wnpack"), self.read("two.wnpack"))


if __name__ == "__main__":
    unittest.main()
