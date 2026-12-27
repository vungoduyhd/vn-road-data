"""The speed limits that the authorities publish: the table, how a row finds its road, and what gets into the pack."""

import contextlib
import io
import math
import os
import unittest

from pack_support import OsmXml, PackTestCase, builder, stamp

import hourly
import published_limits as limits

TABLE = builder.parse_args(["--out", "x"]).limits       # of the project
HEADER = "\t".join(limits.COLUMNS)
LAT, LON = 10.8, 106.7
ROAD = "V\u00f5 V\u0103n Ki\u1ec7t"


def at(north, east):
    """The place so many metres north and east of LAT, LON."""
    lat = LAT + math.degrees(north / builder.EARTH_RADIUS_M)
    return lat, LON + math.degrees(east / builder.EARTH_RADIUS_M / math.cos(math.radians(LAT)))


def near(metres):
    """The pack knows places to about a metre, and the map is no better than that."""
    return 5 * round(metres / 5.0)


def row(ends, cars="", motorbikes="", lanes="all", road=ROAD, since="2024-05-01", until="", wins="",
        source="tphcm-1/1", stretch="x"):
    """A line of the table. The ends are (north, east) in metres."""
    places = " ".join("%.5f,%.5f" % at(*end) for end in ends)
    return "\t".join((road, places, str(cars), str(motorbikes), lanes, since, until, wins, source, stretch))


class LimitsTestCase(PackTestCase):

    def setUp(self):
        super().setUp()
        self.osm = OsmXml()
        self.number = 0
        # The pack of the map alone always holds this one and a level crossing, both far away.
        self.osm.node(1, 21.2, 105.85, {"railway": "level_crossing"})
        self.osm.road(900, [(21.0, 105.8), (21.1, 105.8)], {"highway": "primary", "maxspeed": "60"})

    def way(self, places, name=ROAD, highway="primary", **tags):
        """A road through these (north, east). Roads that share a place share a node."""
        self.number += 1
        refs = []
        for place in places:
            lat, lon = at(*place)
            node = 10 ** 12 + int(round(lat * 1e5)) * 10 ** 8 + int(round(lon * 1e5))
            if all(known[0] != node for known in self.osm.nodes):
                self.osm.node(node, round(lat, 5), round(lon, 5))
            refs.append(node)
        named = {"name": name} if name else {}
        self.osm.way(self.number, refs, dict(named, highway=highway, **{key.replace("__", ":"): value
                                                                      for key, value in tags.items()}))
        return self.number

    def table(self, *rows):
        return self.write("limits.tsv", "\n".join((HEADER,) + rows) + "\n")

    def lay(self, *rows, **options):
        """Builds the pack with these rows. The answer is what the summary says of them."""
        code, text = self.build(self.osm, "--limits", self.table(*rows), **options)
        self.assertEqual(code, 0, text[-3000:])
        self.text = text
        return self.summary(text)["published_limits"]

    def roads(self, name="new.wnpack"):
        """The roads near LAT, LON as (cars, motorbikes, one way, lanes, class, (north, east) of the start, of the
        end), to 5 m."""
        found = []
        for line in self.lines(name, "W "):
            fields = line.split(" ")
            shape = builder.polyline_decode(fields[11])
            if shape[0][0] > 2000000:
                continue
            ends = [(near((lat / 1e5 - LAT) * math.radians(1) * builder.EARTH_RADIUS_M),
                     near((lon / 1e5 - LON) * math.radians(1) * builder.EARTH_RADIUS_M * math.cos(math.radians(LAT))))
                    for lat, lon in (shape[0], shape[-1])]
            found.append(tuple(int(value) for value in fields[1:5])
                         + (builder.HIGHWAY_CLASSES[int(fields[6])],) + tuple(ends))
        return sorted(found, key=lambda road: (road[5], road[6]))

    def spans(self):
        """The same, short: {(cars, motorbikes): [(from north, to north)]}."""
        spans = {}
        for cars, motorbikes, _, _, _, start, end in self.roads():
            spans.setdefault((cars, motorbikes), []).append((start[0], end[0]))
        return spans


class NameTests(unittest.TestCase):

    def test_one_road_in_many_spellings(self):
        for names in (("Qu\u1ed1c l\u1ed9 1", "QL1", "QL.1A", "ql 1a", "QL 1",
                       "\u0110\u01b0\u1eddng Qu\u1ed1c l\u1ed9 1A"),
                      ("\u0110\u01b0\u1eddng " + ROAD, ROAD, "\u0110\u1ea1i l\u1ed9 " + ROAD, "vo van kiet"),
                      ("Ph\u1ed1 Hu\u1ebf", "Hu\u1ebf"),
                      ("\u0110\u01b0\u1eddng t\u1ec9nh 741", "\u0110T.741", "\u0110T741", "T\u1ec9nh l\u1ed9 741",
                       "TL 741"),
                      ("H\u01b0\u01a1ng l\u1ed9 2", "HL2", "HL.02")):
            self.assertEqual(len(set(limits.key_of(name) for name in names)), 1, names)

    def test_other_roads_stay_others(self):
        names = ("QL1", "QL1K", "QL1D", "QL10", "QL13", "QL14", "QL14B", "\u0110T.13", "Qu\u1ed1c l\u1ed9",
                 "\u0110\u01b0\u1eddng 13", "C\u1ea7u v\u01b0\u1ee3t Qu\u1ed1c l\u1ed9 1", "\u0110\u01b0\u1eddng")
        self.assertEqual(len(set(limits.key_of(name) for name in names)), len(names))

    def test_a_road_of_the_map_has_all_its_names(self):
        for tags, keys in (
                ({"name": "\u0110\u01b0\u1eddng L\u00ea Du\u1ea9n (Qu\u1ed1c l\u1ed9 1)", "ref": "QL1;AH1"},
                 {"le duan quoc lo 1", "ql1", "ah1"}),
                ({"name": "C\u1ea7u v\u01b0\u1ee3t Qu\u1ed1c l\u1ed9 1"}, {"cau vuot quoc lo 1"}),
                ({"name": "V\u00f5 Ch\u00ed C\u00f4ng", "bridge:name": "C\u1ea7u Ph\u00fa M\u1ef9"},
                 {"vo chi cong", "cau phu my"}),
                ({}, set())):
            self.assertEqual(limits.keys_of(tags), keys)


class BetweenTests(LimitsTestCase):

    def test_a_road_gets_the_number_between_both_ends_and_not_beyond(self):
        self.way([(0, 0), (600, 0)], lanes="4")
        self.way([(600, 0), (3000, 0)], lanes="4")
        report = self.lay(row([(400, 0), (2200, 0)], 60, 50))
        self.assertEqual(self.roads(), [(60, 50, 0, 4, "primary", (400, 0), (600, 0)),
                                        (60, 50, 0, 4, "primary", (600, 0), (2200, 0))])
        self.assertEqual((report["rows"], report["rows_with_a_road"], report["lines"]), (1, 1, 2))
        self.assertEqual(report["by_row"]["tphcm-1/1"]["km"], 1.8)
        self.assertEqual(report["by_row"]["tphcm-1/1"]["new_km_cars"], 1.8)

    def test_a_line_looks_like_one_of_the_map(self):
        places = [(0, 0), (500, 40), (900, 200), (1400, 210)]
        now = stamp()
        self.way(places, oneway="yes", lanes="3", maxspeed="60", maxspeed__motorcycle="50")
        self.build(self.osm, out="map.wnpack", timestamp=now)
        del self.osm.ways[-1]
        self.way(places, oneway="yes", lanes="3")
        self.lay(row([(0, 0), (1400, 210)], 60, 50), timestamp=now)
        ours, maps = (self.read(name).decode("utf-8").splitlines() for name in ("new.wnpack", "map.wnpack"))
        self.assertEqual([line for line in ours if line not in maps], [maps[4] + "." + builder.LIMIT_CREDIT])
        self.assertEqual(len(ours), len(maps))

    def test_the_same_number_for_both_is_written_as_the_map_does(self):
        self.way([(0, 0), (1000, 0)])
        self.lay(row([(0, 0), (1000, 0)], 60, 60))
        self.assertEqual(self.spans(), {(60, 0): [(0, 1000)]})
        self.assertEqual(self.roads()[0][3], 0)

    def test_a_number_for_one_vehicle_alone(self):
        self.way([(0, 0), (1000, 0)])
        self.lay(row([(0, 0), (1000, 0)], 60))
        self.assertEqual(self.roads()[0][:4], (60, 0, 0, builder.CLOSED_TO_MOTORBIKES))
        self.lay(row([(0, 0), (1000, 0)], "", 50))
        self.assertEqual(self.roads()[0][:4], (0, 50, 0, 0))

    def test_both_sides_of_a_road_with_a_median(self):
        self.way([(0, 20), (3000, 20)], oneway="yes")
        self.way([(3000, -20), (0, -20)], oneway="yes")
        self.lay(row([(500, 20), (2000, 20)], 60, 60))
        self.assertEqual(self.spans(), {(60, 0): [(500, 2000), (2000, 500)]})

    def test_a_road_that_the_map_drew_against_its_direction(self):
        self.way([(3000, 0), (1000, 0), (0, 0)], oneway="-1")
        self.lay(row([(500, 0), (2000, 0)], 60, 60))
        self.assertEqual(self.spans(), {(60, 0): [(500, 2000)]})

    def test_a_crossing_and_a_branch_of_the_road_stay_without(self):
        self.way([(0, 0), (1000, 0), (2000, 0)])
        self.way([(1000, 0), (1000, 80)])                               # the same name, but it leads away
        self.way([(1000, -500), (1000, 0)], name="Tr\u1ea7n Ph\u00fa")
        self.lay(row([(0, 0), (2000, 0)], 60, 60))
        self.assertEqual(self.spans(), {(60, 0): [(0, 2000)]})

    def test_another_line_of_this_name_further_away_stays_without(self):
        self.way([(0, 0), (2000, 0)])
        self.way([(0, 80), (2000, 80)])
        self.way([(0, 150), (2000, 150)])
        self.lay(row([(0, 0), (2000, 0)], 60, 60))
        self.assertEqual([road[5][1] for road in self.roads()], [0, 80])

    def test_a_bend_does_not_cut_a_line_in_two(self):
        self.way([(0, 0), (2000, 0)], oneway="yes")
        self.way([(2000, -20), (1000, -20), (1000, -50), (0, -50)], oneway="yes")
        self.lay(row([(0, 0), (2000, 0)], 60, 60))
        self.assertEqual(self.spans(), {(60, 0): [(0, 2000), (2000, 0)]})

    def test_a_stub_of_a_few_metres_is_no_line_but_a_short_way_is_one(self):
        self.way([(0, 0), (1000, 0)])
        self.way([(1000, 0), (1015, 0)])
        self.way([(1015, 0), (2000, 0)])
        self.way([(1990, 20), (3000, 20)])
        self.lay(row([(0, 0), (2000, 0)], 60, 60))
        self.assertEqual(self.spans(), {(60, 0): [(0, 1000), (1000, 1015), (1015, 2000)]})

    def test_a_bridge_with_a_name_of_its_own_does_not_end_the_road(self):
        self.way([(0, 0), (1000, 0)])
        self.way([(1000, 0), (1400, 0)], name="C\u1ea7u L\u00f2 G\u1ed1m")
        self.way([(1400, 0), (3000, 0)])
        report = self.lay(row([(0, 0), (3000, 0)], 60, 60))
        self.assertEqual(self.spans(), {(60, 0): [(0, 1000), (1400, 3000)]})
        self.assertEqual(report["by_row"]["tphcm-1/1"]["km"], 3.0)

    def test_a_road_that_is_mostly_missing(self):
        self.way([(0, 0), (500, 0)])
        self.way([(1500, 0), (2000, 0)])
        report = self.lay(row([(0, 0), (2000, 0)], 60, 60))
        self.assertEqual(self.roads(), [])
        self.assertIn("1.0 of 2.0 km between its ends have no road of this name", report["left_out"][0])

    def test_an_end_that_is_not_beside_the_road(self):
        self.way([(0, 0), (3000, 0)])
        self.assertEqual(self.lay(row([(0, 0), (3000, 280)], 60, 60))["left_out"], [])
        report = self.lay(row([(0, 0), (3000, 320)], 60, 60))
        self.assertEqual(report["left_out"], [
            "tphcm-1/1, %s (x): no road of this name within 300 m of its second end" % ROAD])
        self.assertEqual(self.roads(), [])

    def test_the_same_name_in_another_town(self):
        self.way([(0, 0), (1000, 0)])
        self.way([(9000, 0), (12000, 0)])
        self.lay(row([(0, 0), (1000, 0)], 60, 60))
        self.assertEqual(self.spans(), {(60, 0): [(0, 1000)]})
        report = self.lay(row([(0, 0), (12000, 0)], 60, 60))        # one end in either town
        self.assertEqual(self.roads(), [])
        self.assertIn("not connected", report["left_out"][0])


class WholeRoadTests(LimitsTestCase):

    def test_a_whole_road_is_what_hangs_together(self):
        self.way([(0, 0), (1000, 0)])
        self.way([(1000, 0), (1000, 900)])
        self.way([(1000, 900), (1000, 1100)], name="C\u1ea7u S\u1eaft")
        self.way([(1000, 1100), (1000, 2000)])
        self.way([(1000, 2300), (1000, 3000)])                          # 300 m further: another road of this name
        self.lay(row([(500, 0)], 60, 60))
        self.assertEqual([road[5:] for road in self.roads()],
                         [((0, 0), (1000, 0)), ((1000, 0), (1000, 900)), ((1000, 1100), (1000, 2000))])

    def test_both_sides_that_nothing_joins(self):
        self.way([(0, 20), (1000, 20)], oneway="yes")
        self.way([(1000, -20), (0, -20)], oneway="yes")
        report = self.lay(row([(500, 20)], 60, 60))
        self.assertEqual(self.spans(), {(60, 0): [(0, 1000), (1000, 0)]})
        self.assertEqual(report["by_row"]["tphcm-1/1"]["km"], 1.0)

    def test_a_line_that_ends_beside_another_one_without_touching_it(self):
        self.way([(0, 0), (500, 0), (1000, 0)])
        self.way([(500, 40), (500, 1000)])
        self.way([(250, -80), (250, -1000)])
        self.lay(row([(100, 0)], 60, 60))
        self.assertEqual([road[6] for road in self.roads()], [(1000, 0), (500, 1000)])

    def test_the_place_has_to_lie_beside_the_road(self):
        self.way([(0, 0), (1000, 0)])
        report = self.lay(row([(500, 320)], 60, 60))
        self.assertEqual(self.roads(), [])
        self.assertIn("within 300 m of its place", report["left_out"][0])


class WhichRoadsTests(LimitsTestCase):

    def test_links_service_roads_and_small_streets_stay_without(self):
        self.way([(0, 0), (1000, 0)], highway="secondary")
        for east, highway in enumerate(("primary_link", "service", "residential", "unclassified", "motorway"), 1):
            self.way([(0, 10 * east), (1000, 10 * east)], highway=highway)
        self.lay(row([(0, 0), (1000, 0)], 60, 60))
        self.assertEqual([road[4] for road in self.roads()], ["secondary"])

    def test_a_road_beside_the_road_only_when_the_row_names_it(self):
        beside = "\u0110\u01b0\u1eddng song h\u00e0nh Qu\u1ed1c l\u1ed9 22"
        self.way([(0, 0), (1000, 0)], name="Qu\u1ed1c l\u1ed9 22", ref="QL22")
        self.way([(0, 40), (1000, 40)], name=beside, ref="QL22")
        self.lay(row([(0, 0), (1000, 0)], 80, 60, road="QL.22"))
        self.assertEqual([road[5][1] for road in self.roads()], [0])
        self.lay(row([(0, 40), (1000, 40)], 50, 50, road=beside))
        self.assertEqual([road[5][1] for road in self.roads()], [40])


    def test_a_line_for_both_directions_beside_the_two_sides_of_the_road(self):
        self.way([(0, 10), (2000, 10)], oneway="yes")
        self.way([(2000, -10), (0, -10)], oneway="yes")
        self.way([(1500, 40), (500, 40)])                               # to the houses, with the name of the road
        self.way([(2000, 10), (4000, 10)])                              # here the road itself is one line
        self.lay(row([(0, 10), (4000, 10)], 60, 60))
        self.assertEqual([(road[5], road[6]) for road in self.roads()],
                         [((0, 10), (2000, 10)), ((2000, -10), (0, -10)), ((2000, 10), (4000, 10))])


class LanesTests(LimitsTestCase):

    def test_the_lanes_for_motorbikes_beside_the_big_ones(self):
        # Two lines in each direction. Traffic keeps to the right, so the outer line of the one to the north lies east.
        for east, places in ((10, 1), (25, 1), (-10, -1), (-25, -1)):
            self.way([(0, east), (2000, east)][::places], oneway="yes")
        both = (row([(0, 0), (2000, 0)], 80, "", "cars", source="tphcm-1/1"),
                row([(0, 0), (2000, 0)], "", 50, "motorbikes", source="tphcm-1/2"))
        self.lay(*both)
        self.assertEqual(sorted((road[5][1], road[0], road[1]) for road in self.roads()),
                         [(-25, 0, 50), (-10, 80, 0), (10, 80, 0), (25, 0, 50)])

    def test_of_three_lines_only_the_outermost_is_for_motorbikes(self):
        for east in (0, 15, 30):
            self.way([(0, east), (2000, east)], oneway="yes")
        self.lay(row([(0, 0), (2000, 0)], "", 50, "motorbikes"))
        self.assertEqual([(road[5][1], road[1]) for road in self.roads()], [(30, 50)])

    def test_a_road_without_such_lines_holds_both_numbers(self):
        self.way([(0, 0), (2000, 0)], oneway="yes")
        self.way([(2000, -20), (0, -20)], oneway="yes")                 # the other direction is no lane of this one
        self.lay(row([(0, 0), (2000, 0)], 80, "", "cars", source="tphcm-1/1"),
                 row([(0, 0), (2000, 0)], "", 60, "motorbikes", source="tphcm-1/2"))
        self.assertEqual([road[:2] for road in self.roads()], [(80, 60), (80, 60)])

    def test_what_cars_may_do_in_the_outer_lane_is_not_for_the_middle(self):
        # The lane beside the big ones is for both, with 60. On the second way nobody has drawn it.
        for east in (0, 15):
            self.way([(0, east), (2000, east)], oneway="yes")
        self.way([(2000, 0), (4000, 0)], oneway="yes")
        self.lay(row([(0, 0), (4000, 0)], 60, 60, "motorbikes"))
        self.assertEqual([(road[5], road[0], road[1]) for road in self.roads()], [((0, 15), 60, 0), ((2000, 0), 0, 60)])
        self.assertEqual([road[3] for road in self.roads()], [0, 0])

    def test_no_number_where_motorbikes_may_not_ride(self):
        self.way([(0, 0), (2000, 0)], oneway="yes", motorcycle="no")
        self.lay(row([(0, 0), (2000, 0)], 80, 60))
        self.assertEqual([road[:4] for road in self.roads()], [(80, 0, 1, builder.CLOSED_TO_MOTORBIKES)])
        self.lay(row([(0, 0), (2000, 0)], "", 60))
        self.assertEqual(self.roads(), [])


class MapComesFirstTests(LimitsTestCase):

    def test_the_number_of_the_map_stays(self):
        self.way([(0, 0), (1000, 0)], maxspeed="60")
        self.way([(1000, 0), (3000, 0)], maxspeed="80")
        self.way([(3000, 0), (3500, 0)])
        report = self.lay(row([(0, 0), (3500, 0)], 60, 60))
        self.assertEqual(self.spans(), {(60, 0): [(0, 1000), (3000, 3500)], (80, 0): [(1000, 3000)]})
        agree_and_differ = {"cars": [1.0, 2.0], "motorbikes": [1.0, 2.0]}
        self.assertEqual(report["compared_with_the_map"], {"by_list": {"tphcm-1": agree_and_differ},
                                                           "by_year": {"2024": agree_and_differ}})
        self.assertEqual([report["by_row"]["tphcm-1/1"][key] for key in ("agree_km", "differ_km")], [2.0, 4.0])
        self.assertEqual(len(report["differ_from_the_map"]), 2)
        self.assertRegex(report["differ_from_the_map"][0],
                         r"^tphcm-1/1, .*, cars: published 60, map 80: 10\.8\d+, 106\.7\d+, 2\.00 km$")
        self.assertEqual(report["ways_with_a_new_number"], 1)

    def test_a_way_that_misses_only_one_vehicle(self):
        self.way([(0, 0), (3000, 0)], maxspeed__motorcar="80")
        self.lay(row([(1000, 0), (2000, 0)], 70, 50))
        self.assertEqual(self.spans(), {(80, 0): [(0, 1000), (2000, 3000)], (80, 50): [(1000, 2000)]})
        self.assertEqual([road[3] for road in self.roads()],
                         [builder.CLOSED_TO_MOTORBIKES, 0, builder.CLOSED_TO_MOTORBIKES])

    def test_a_way_to_which_nothing_is_added_stays_in_one_piece(self):
        self.way([(0, 0), (3000, 0)], maxspeed="60", maxspeed__motorcycle="60")
        now = stamp()
        self.build(self.osm, out="map.wnpack", timestamp=now)
        self.lay(row([(1000, 0), (2000, 0)], 70, 50), timestamp=now)
        self.assertEqual(self.read("new.wnpack"), self.read("map.wnpack"))

    def test_eighty_for_all_is_not_the_own_number_of_motorbikes(self):
        self.way([(0, 0), (1000, 0)], maxspeed__motorcar="90")
        self.lay(row([(0, 0), (1000, 0)], 80, 80))
        self.assertEqual(self.roads()[0][:4], (90, 0, 0, builder.CLOSED_TO_MOTORBIKES))


class NewerThanTheMapTests(LimitsTestCase):
    """Rows with "yes" in the column wins."""

    def test_a_row_that_wins_lowers_the_map_on_its_stretch(self):
        self.way([(0, 0), (3000, 0)], maxspeed="80")
        stretch = [(1000, 0), (2000, 0)]
        self.lay(row(stretch, "", 60))
        self.assertEqual(self.spans(), {(80, 0): [(0, 3000)]})
        report = self.lay(row(stretch, "", 60, wins="yes"))
        self.assertEqual(self.spans(), {(80, 0): [(0, 1000), (2000, 3000)], (80, 60): [(1000, 2000)]})
        self.assertEqual([road[3] for road in self.roads()], [0, 0, 0])
        counts = report["by_row"]["tphcm-1/1"]
        self.assertEqual([counts[key] for key in ("lower_km_motorbikes", "new_km_motorbikes", "lower_km_cars")],
                         [1.0, 0, 0])
        self.assertEqual(report["refused_to_raise"] + report["held_by_a_newer_check"], [])

    def test_it_never_raises_the_map(self):
        self.way([(0, 0), (1000, 0)], maxspeed="50")
        self.way([(1000, 0), (2000, 0)], maxspeed="80")
        self.way([(2000, 0), (3000, 0)], maxspeed="60")
        report = self.lay(row([(0, 0), (3000, 0)], 60, 60, wins="yes"))
        self.assertEqual(self.spans(), {(50, 0): [(0, 1000)], (60, 0): [(1000, 2000), (2000, 3000)]})
        self.assertEqual([line.split(": ")[1] for line in report["refused_to_raise"]], ["published 60, map 50"] * 2)
        self.assertIn("PUBLISHED LIMIT MUST NOT RAISE THE MAP: tphcm-1/1", self.text)

    def test_it_is_for_its_own_vehicle_alone(self):
        for tags, numbers, expected in (
                ({"maxspeed": "90"}, ("", 60), (90, 60)),
                ({"maxspeed": "90", "maxspeed__motorcycle": "50"}, (70, ""), (70, 50)),
                ({"maxspeed__motorcar": "90"}, (70, ""), (70, 0)),
                # One number for all: the order has lowered it for cars, so it is not higher for motorbikes.
                ({"maxspeed": "90"}, (70, ""), (70, 0))):
            self.osm.ways = self.osm.ways[:1]
            self.way([(0, 0), (1000, 0)], oneway="yes", **tags)
            self.lay(row([(500, 0)], *numbers, wins="yes"))
            self.assertEqual([road[:2] for road in self.roads()], [expected], (tags, numbers))
            is_for_cars = "maxspeed__motorcar" in tags
            self.assertEqual(self.roads()[0][3], builder.CLOSED_TO_MOTORBIKES if is_for_cars else 0)

    def test_it_gives_motorbikes_nothing_where_they_may_not_ride(self):
        self.way([(0, 0), (1000, 0)], oneway="yes", maxspeed="80", motorcycle="no")
        self.lay(row([(500, 0)], "", 60, wins="yes"))
        self.assertEqual([road[:4] for road in self.roads()], [(80, 0, 1, builder.CLOSED_TO_MOTORBIKES)])

    def test_a_sign_that_a_mapper_has_looked_at_since_then_holds(self):
        for tag, day, since, expected in (
                ("check_date__maxspeed", "2025-12-01", "2025-11-20", 80), ("survey__date", "2026", "2025-11-20", 80),
                ("check_date__maxspeed", "2025-11-20", "2025-11-20", 60),
                ("survey__date", "2025-10-01", "2025-11-20", 60),
                # The same month is not later, and what is no date says nothing. Neither does a look at the surface.
                ("check_date__maxspeed", "2025-11", "2025-11-20", 60), ("survey__date", "yesterday", "2025-11-20", 60),
                ("check_date__surface", "2026-06-17", "2025-11-20", 60)):
            self.osm.ways = self.osm.ways[:1]
            self.way([(0, 0), (1000, 0)], maxspeed="80", **{tag: day})
            report = self.lay(row([(500, 0)], 60, 60, since=since, wins="yes"))
            self.assertEqual([road[0] for road in self.roads()], [expected], (tag, day))
            self.assertEqual(len(report["held_by_a_newer_check"]), 2 if expected == 80 else 0)
            self.assertEqual("PUBLISHED LIMIT OLDER THAN THE MAP" in self.text, expected == 80)

    def test_the_newest_row_decides_whether_the_map_gives_way(self):
        self.way([(0, 0), (1000, 0)], maxspeed="80")
        wins = row([(500, 0)], 60, 60, since="2024-05-01", wins="yes", source="tphcm-1/1")
        for since, expected in (("2025-01-01", 80), ("2023-01-01", 60)):
            self.lay(wins, row([(500, 0)], 70, 70, since=since, source="tphcm-2/1"))
            self.assertEqual([road[0] for road in self.roads()], [expected])

    def test_the_log_warns_of_a_row_that_the_map_contradicts(self):
        self.way([(0, 0), (2600, 0)], maxspeed="80")
        self.way([(2600, 0), (10000, 0)], maxspeed="60")
        ends = [(0, 0), (10000, 0)]
        report = self.lay(row(ends, 60, 60))
        self.assertEqual(report["doubtful"], ["tphcm-1/1, %s (x): 14.8 of 20.0 km agree with the map" % ROAD])
        self.assertIn("PUBLISHED LIMIT DOUBTFUL: tphcm-1/1", self.text)
        self.assertEqual(self.lay(row(ends, 60, 60, wins="yes"))["doubtful"], [])
        self.assertEqual(self.lay(row([(200, 0), (10000, 0)], 60, 60))["doubtful"], [])


class RowsAgainstEachOtherTests(LimitsTestCase):

    def test_the_newer_row_counts(self):
        self.way([(0, 0), (3000, 0)])
        old = row([(0, 0), (3000, 0)], 60, 60, since="2016-03-01", source="tphcm-1/1")
        new = row([(1000, 0), (2000, 0)], 50, 50, since="2024-05", source="tphcm-2/1")
        for rows in ((old, new), (new, old)):
            self.lay(*rows)
            self.assertEqual(self.spans(), {(60, 0): [(0, 1000), (2000, 3000)], (50, 0): [(1000, 2000)]})

    def test_of_the_same_day_the_shorter_stretch_is_the_exception(self):
        self.way([(0, 0), (3000, 0)])
        for sources in (("tphcm-1/1", "tphcm-1/2"), ("tphcm-1/2", "tphcm-1/1")):
            self.lay(row([(0, 0), (3000, 0)], 60, 60, source=sources[0]),
                     row([(1000, 0), (2000, 0)], 50, 50, source=sources[1]))
            self.assertEqual(self.spans(), {(60, 0): [(0, 1000), (2000, 3000)], (50, 0): [(1000, 2000)]})

    def test_a_row_that_has_ended(self):
        self.way([(0, 0), (1000, 0)])
        self.assertEqual(self.lay(row([(500, 0)], 60, 60, until="2026-12-24"))["left_out"], [])
        report = self.lay(row([(500, 0)], 60, 60, until="2026-12-23"))
        self.assertIn("it was valid until 2026-12-23", report["left_out"][0])
        self.assertEqual(self.roads(), [])


class LeftOutTests(LimitsTestCase):

    def test_a_row_without_a_road(self):
        self.way([(0, 0), (1000, 0)], name="Tr\u1ea7n Ph\u00fa")
        report = self.lay(row([(0, 0), (1000, 0)], 60, 60))
        self.assertIn("no road of this name there", report["left_out"][0])
        self.assertIn("PUBLISHED LIMIT LEFT OUT: tphcm-1/1", self.text)
        self.assertEqual((report["rows_asked"], report["rows_with_a_road"], report["lines"]), (1, 0, 0))

    def test_more_than_60_km(self):
        self.way([(0, 0), (30000, 0)])
        self.way([(30000, 0), (61000, 0)])
        self.assertIn("61 km", self.lay(row([(500, 0)], 60, 60))["left_out"][0])
        self.assertIn("61 km", self.lay(row([(0, 0), (61000, 0)], 60, 60))["left_out"][0])
        self.assertEqual(self.lay(row([(0, 0), (59000, 0)], 60, 60))["left_out"], [])

    def test_a_road_that_goes_a_long_way_round(self):
        self.way([(0, 0), (0, 30500), (2000, 30500), (2000, 0)])
        self.assertIn("the road is 63 km long", self.lay(row([(0, 0), (2000, 0)], 60, 60))["left_out"][0])

    def test_a_road_that_bends_back_is_followed_and_not_jumped_over(self):
        self.way([(0, 0), (0, 1000), (600, 1000), (600, 0)])
        self.assertEqual(self.lay(row([(0, 0), (600, 0)], 60, 60))["by_row"]["tphcm-1/1"]["km"], 2.6)

    def test_a_number_that_no_sign_has(self):
        self.way([(0, 0), (1000, 0)])
        for cars, motorbikes, what in ((15, "", "15 is no limit for cars"), (125, "", "125 is no limit for cars"),
                                       ("", 95, "95 is no limit for motorbikes"),
                                       ("", 15, "15 is no limit for motorbikes"),
                                       (62, "", "62 is no limit for cars")):
            report = self.lay(row([(500, 0)], cars, motorbikes))
            self.assertIn(what, report["left_out"][0])
            self.assertEqual(self.roads(), [])
        for cars, motorbikes in ((20, 20), (120, 90)):
            self.assertEqual(self.lay(row([(500, 0)], cars, motorbikes))["left_out"], [])

    def test_most_rows_have_lost_their_road(self):
        self.way([(0, 0), (1000, 0)])
        good = [row([(500, 0)], 60, 60, source="tphcm-1/%d" % number) for number in (1, 2)]
        lost = [row([(500, 0)], 60, 60, road="Tr\u1ea7n Ph\u00fa", source="tphcm-2/%d" % number)
                for number in (1, 2, 3)]
        self.assertEqual(self.lay(*(good + lost[:2]))["rows_with_a_road"], 2)
        os.remove(self.path("new.wnpack"))
        code, text = self.build(self.osm, "--limits", self.table(*(good + lost)))
        self.assertEqual(code, 2)
        self.assertIn("NOT WRITTEN: only 2 of 5 published limits found their road", text)
        self.assertFalse(os.path.exists(self.path("new.wnpack")))


class TableTests(LimitsTestCase):

    def test_an_empty_table_changes_nothing(self):
        self.way([(0, 0), (1000, 0)])
        now = stamp()
        self.build(self.osm, out="map.wnpack", timestamp=now)
        code, text = self.build(self.osm, "--limits", self.table(), timestamp=now)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.read("new.wnpack"), self.read("map.wnpack"))
        self.assertIsNone(self.summary(text)["published_limits"])

    def test_a_wrong_line_stops_the_build_and_is_named(self):
        good = row([(500, 0)], 60, 60)
        for bad, what in ((good + "\tx", "11 fields, 10 are needed"),
                          (row([(500, 0)], 60, wins="no"), "wins no, it is yes or empty"),
                          (good.replace(ROAD, " " + ROAD), "spaces at the edge"),
                          (good.replace("\tx", "\t\u2014"), "a character that does not belong"),
                          (good.replace(ROAD, "|"), "a road without a name"),
                          (good.replace("10.8", "10,8"), "one or two like"),
                          (row([(0, 0), (1, 1), (2, 2)], 60), "3 places"),
                          (row([(500, 0)], 60, lanes="both"), "lanes both"),
                          (row([(500, 0)], "sixty"), "sixty is no number"),
                          (row([(500, 0)]), "no number"),
                          (row([(500, 0)], 60, source="tphcm 1"), "does not look like tphcm-1/23"),
                          (row([(500, 0)], 60, since=""), "an empty field is not a date"),
                          (row([(500, 0)], 60, since="2099-01-01"), "2099-01-01 is not a date"),
                          (row([(500, 0)], 60, since="2024-13"), "2024-13 is not a date"),
                          (row([(500, 0)], 60, until="soon"), "soon is not a date"),
                          (good, "source tphcm-1/1 is that of line 2")):
            code, text = self.build(self.osm, "--limits", self.table(good, bad))
            self.assertEqual(code, 2, what)
            self.assertIn("1 wrong lines", text)
            self.assertIn("line 3: ", text)
            self.assertIn(what.encode("ascii", "backslashreplace").decode("ascii"), text)
            self.assertFalse(os.path.exists(self.path("new.wnpack")))

    def test_a_table_that_is_missing_or_has_other_columns(self):
        code, text = self.build(self.osm, "--limits", self.path("nothing.tsv"))
        self.assertEqual(code, 2)
        self.assertIn("--no-limits", text)
        for content in ("", HEADER.replace("cars", "auto") + "\n"):
            code, text = self.build(self.osm, "--limits", self.write("limits.tsv", content))
            self.assertEqual(code, 2)

    def test_notes_and_the_marks_of_windows(self):
        self.way([(0, 0), (1000, 0)])
        content = "\ufeff# a note\r\n" + HEADER + "\r\n\r\n" + row([(500, 0)], 60, 60) + "\r\n"
        code, text = self.build(self.osm, "--limits", self.write("limits.tsv", content))
        self.assertEqual(code, 0, text)
        self.assertEqual(self.spans(), {(60, 0): [(0, 1000)]})

    def test_the_credit_names_the_authorities_only_when_a_number_is_theirs(self):
        self.way([(0, 0), (1000, 0)])
        self.lay(row([(500, 0)], 60, 60))
        credit = self.lines("new.wnpack", "H attribution ")[0]
        self.assertTrue(credit.endswith("." + builder.LIMIT_CREDIT), credit)
        self.assertNotIn("\u2014", credit)
        self.assertLess(len((credit + builder.CAMERA_CREDIT).encode("utf-8")), 1000)
        self.lay(row([(500, 0)], 60, 60, road="Tr\u1ea7n Ph\u00fa"))
        self.assertEqual(self.lines("new.wnpack", "H attribution "), ["H attribution " + builder.ATTRIBUTION])

    def test_the_servers_give_no_roads_without_a_limit(self):
        self.way([(0, 0), (1000, 0)])
        now = stamp()
        code, text = self.run_builder("--cache", self.fill_cache(self.osm, now), "--offline",
                                      "--out", self.path("new.wnpack"), "--limits", self.table(row([(500, 0)], 60, 60)))
        self.assertEqual(code, 0, text[-2000:])
        self.assertIn("they need --osm-file", text)
        self.assertEqual(self.roads(), [])


class TableOfTheProjectTests(unittest.TestCase):

    def test_every_row_can_be_used_and_has_its_source(self):
        with open(os.path.join(os.path.dirname(TABLE), "sources.tsv"), encoding="utf-8") as handle:
            sources = [line.rstrip("\n").split("\t") for line in handle]
        self.assertEqual(sources[0], ["key", "how", "date", "address"])
        self.assertEqual([line for line in sources if len(line) != 4 or not all(line)], [])
        keys = [line[0] for line in sources[1:]]
        self.assertEqual(len(set(keys)), len(keys))
        rows = limits.read_table(TABLE)
        self.assertEqual([entry.title for entry in rows if entry.bad_number()], [])
        self.assertLessEqual(set(entry.source.split("/")[0] for entry in rows), set(keys))
        with open(TABLE, encoding="utf-8") as handle:           # the rows that are switched off have a source, too
            text = handle.read()
        self.assertEqual([key for key in keys if "\t%s/" % key not in text], [])
        for entry in rows:
            for lat5, lon5 in entry.ends:
                self.assertTrue(builder.inside_pack_box(lat5, lon5, lat5, lon5), entry.title)


class HourTests(LimitsTestCase):
    """The hourly job publishes the first pack with the new lines, and keeps back one that has lost too much."""

    def publish(self, name):
        with contextlib.redirect_stdout(io.StringIO()):
            return hourly.publish(self.read(name), hourly.Folder(self.path("place")))

    def test_the_first_pack_with_published_limits(self):
        for number in range(8):                                         # the roads that the map has a number for
            self.way([(0, 5000 + 1000 * number), (900, 5000 + 1000 * number)], name="x", maxspeed="50")
        self.way([(0, 0), (1000, 0)])
        self.build(self.osm, timestamp=stamp(2), out="map.wnpack")
        self.assertTrue(self.publish("map.wnpack"))
        table = self.table(row([(500, 0)], 60, 60))
        code, text = self.build(self.osm, "--limits", table, "--compare-with", self.path("map.wnpack"),
                                timestamp=stamp(1))
        self.assertEqual(code, 0, text)
        self.assertTrue(self.publish("new.wnpack"))
        self.assertEqual(self.lines(os.path.join("place", "vn.wnpack"), "H ways"), ["H ways 10"])
        # A third of the roads is gone: that is no pack to publish, with or without the new lines.
        del self.osm.ways[1:5]
        self.build(self.osm, "--limits", table, out="broken.wnpack")
        with self.assertRaisesRegex(hourly.Refused, "6 ways, the old pack has 10"):
            self.publish("broken.wnpack")
        self.assertEqual(self.lines(os.path.join("place", "vn.wnpack"), "H ways"), ["H ways 10"])

    def test_the_job_asks_osmium_for_the_big_roads(self):
        self.assertIn("w/highway=" + ",".join(limits.CLASSES), builder.osmium_filters())
        self.assertLessEqual(set(limits.CLASSES), set(builder.HIGHWAY_CLASSES))
        self.assertIn("w/highway", builder.osmium_road_filters())       # so the kept roads hold them already


if __name__ == "__main__":
    unittest.main()
