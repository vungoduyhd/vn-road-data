"""Tests of road_forks.py and fork_side.py with small made-up nets of roads. Places are metres east and north of a point."""

import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import build_vn_pack as pack  # noqa: E402
import fork_side as side  # noqa: E402
import road_base as base  # noqa: E402
import road_forks as forks  # noqa: E402

LAT, LON = 1080000, 10660000
SHRINK = math.cos(math.radians(LAT * 1e-5))
PRIMARY, SECONDARY, TERTIARY, RESIDENTIAL, MOTORWAY = 2, 3, 4, 6, 0
BRIDGE, TUNNEL, CLOSED = base.F_BRIDGE, base.F_TUNNEL, base.F_NO_MOTORBIKES


def at(east, north):
    return LAT + int(round(north / forks.M)), LON + int(round(east / (forks.M * SHRINK)))


class Town(object):
    """Roads by hand. A one way road runs in the order of its points."""

    def __init__(self):
        self.ways = []

    def road(self, points, cls=PRIMARY, oneway=1, flags=0, name=""):
        self.ways.append(forks.Way(len(self.ways) + 1, cls, oneway, 0, flags, [at(*point) for point in points], name))

    def find(self):
        return [fork for fork in forks.Finder(self.ways).find() if forks.worth_a_word(fork)]


def overpass(town, name="Cầu vượt Ngã Tư", street="Đường Lớn", closed=0, kind=BRIDGE, gap=8):
    """A street from west to east that parts at 0: the bridge from 60 to 240, the lanes on the ground beside it, one again at 400."""
    town.road([(-300, 0), (0, 0)], name=street)
    town.road([(0, 0), (30, 0), (60, 0)], name=name, flags=closed)
    town.road([(60, 0), (150, 0), (240, 0)], name=name, flags=kind | closed)
    town.road([(240, 0), (400, 0)], name=name, flags=closed)
    town.road([(0, 0), (30, -gap), (150, -gap), (370, -gap), (400, 0)], name=street)
    town.road([(400, 0), (700, 0)], name=street)
    town.road([(150, -300), (150, -gap), (150, 300)], cls=SECONDARY, oneway=0, name="Đường Ngang")


class Forks(unittest.TestCase):

    def test_overpass_over_a_crossing(self):
        town = Town()
        overpass(town)
        found = town.find()
        self.assertEqual(len(found), 1)
        fork = found[0]
        self.assertEqual((fork.kind, fork.name, fork.flags), (forks.OVERPASS, "Cầu vượt Ngã Tư", 0))
        self.assertEqual(fork.point, at(0, 0))
        self.assertAlmostEqual(fork.heading, 90, delta=1)
        self.assertAlmostEqual(fork.meters, 60, delta=1)
        self.assertAlmostEqual(fork.run, 180, delta=1)
        self.assertIn(at(150, 0), fork.up)
        self.assertIn(at(150, -8), fork.stay)

    def test_motorbikes_may_not_go_up(self):
        town = Town()
        overpass(town, closed=CLOSED)
        self.assertEqual(town.find()[0].flags, forks.NO_MOTORBIKES_UP)

    def test_name_of_the_street_is_marked(self):
        town = Town()
        overpass(town, name="Đường Lớn")
        fork = town.find()[0]
        self.assertEqual((fork.kind, fork.name, fork.flags), (forks.OVERPASS, "Đường Lớn", forks.NAME_OF_STREET))

    def test_a_nameless_bridge_over_a_small_street_may_cross_a_canal(self):
        """A lane runs along every canal. Only a larger road under the middle makes an overpass of a bridge without a name."""
        town = Town()
        overpass(town, name="Đường Lớn")
        town.ways[-1].cls = TERTIARY
        self.assertEqual(town.find()[0].kind, forks.WATER)

    def test_tunnel(self):
        town = Town()
        overpass(town, name="Hầm chui Ngã Tư", kind=TUNNEL)
        self.assertEqual(town.find()[0].kind, forks.TUNNEL)

    def test_a_few_covered_metres_are_no_tunnel(self):
        town = Town()
        town.road([(-300, 0), (0, 0)], name="Đường Lớn")
        town.road([(0, 0), (60, 0)], name="Đường Lớn")
        town.road([(60, 0), (75, 0)], name="Đường Lớn", flags=TUNNEL)
        town.road([(75, 0), (500, 0)], name="Đường Lớn")
        town.road([(0, 0), (30, -10), (500, -10)], name="Song Hành")
        self.assertEqual(town.find(), [])

    def test_street_beside_the_ramp_of_a_bridge_over_a_canal(self):
        town = Town()
        town.road([(-300, 0), (0, 0)], oneway=0, name="Phố Dài")
        town.road([(0, 0), (90, 0)], oneway=0, name="Phố Dài")
        town.road([(90, 0), (150, 0)], oneway=0, name="Cầu Kênh", flags=BRIDGE)
        town.road([(150, 0), (500, 0)], oneway=0, name="Phố Dài")
        town.road([(0, 0), (25, -10), (95, -10), (95, -200)], cls=RESIDENTIAL, oneway=0, name="Bờ Kênh")
        found = town.find()
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0].kind, found[0].name), (forks.WATER, "Cầu Kênh"))
        self.assertEqual(found[0].flags, forks.SIDE_STREET)

    def test_each_direction_of_a_dual_road_has_its_own_fork(self):
        town = Town()
        overpass(town)
        for points in ([(700, 40), (400, 40)], [(400, 40), (340, 40)]):
            town.road(points, name="Đường Lớn")
        town.road([(340, 40), (140, 40)], name="Cầu vượt Ngã Tư", flags=BRIDGE)
        town.road([(140, 40), (0, 40), (-300, 40)], name="Đường Lớn")
        town.road([(400, 40), (370, 48), (30, 48), (0, 40)], name="Đường Lớn")
        found = town.find()
        self.assertEqual(sorted(int(round(fork.heading)) for fork in found), [90, 270])

    def test_a_turn_at_a_crossing_is_no_fork(self):
        town = Town()
        town.road([(-300, 0), (0, 0)], name="Đường Lớn")
        town.road([(0, 0), (60, 0)], name="Đường Lớn")
        town.road([(60, 0), (160, 0)], name="Cầu vượt", flags=BRIDGE)
        town.road([(160, 0), (400, 0)], name="Đường Lớn")
        town.road([(0, 0), (100, -173)], cls=SECONDARY, oneway=0, name="Đường Chéo")
        self.assertEqual(town.find(), [])

    def test_a_road_that_goes_away_before_the_bridge_is_no_fork(self):
        town = Town()
        town.road([(-300, 0), (0, 0)], name="Đường Lớn")
        town.road([(0, 0), (300, 0)], name="Đường Lớn")
        town.road([(300, 0), (400, 0)], name="Cầu Kênh", flags=BRIDGE)
        town.road([(0, 0), (100, -40), (400, -160)], cls=SECONDARY, name="Đường Khác")
        self.assertEqual(town.find(), [])

    def test_a_canal_just_before_the_overpass(self):
        """Both ways cross the canal on bridges of their own, and only behind it one of them goes up."""
        town = Town()
        town.road([(-300, 0), (0, 0)], name="Đường Lớn")
        town.road([(0, 0), (60, 0)], name="Đường Lớn")
        town.road([(60, 0), (100, 0)], name="Cầu vượt Ngã Tư", flags=BRIDGE)
        town.road([(100, 0), (160, 0)], name="Cầu vượt Ngã Tư")
        town.road([(160, 0), (460, 0)], name="Cầu vượt Ngã Tư", flags=BRIDGE)
        town.road([(0, 0), (30, -9), (60, -9)], name="Đường Lớn")
        town.road([(60, -9), (100, -9)], name="Cầu Mới", flags=BRIDGE)
        town.road([(100, -9), (700, -9)], name="Đường Lớn")
        found = town.find()
        self.assertEqual([(fork.point, round(fork.meters, -1), round(fork.run, -1)) for fork in found], [(at(0, 0), 160, 300)])
        town.ways[2].points = [at(60, 0), at(140, 0)]
        town.ways[3].points = [at(140, 0), at(160, 0)]
        self.assertEqual(town.find(), [])

    def test_a_lane_that_leaves_before_an_overpass_is_the_way_not_to_take_it(self):
        def town_of(name, cls=SECONDARY, far=250):
            town = Town()
            town.road([(-300, 0), (0, 0)], name="Đường Lớn")
            town.road([(0, 0), (far, 0)], name="Đường Lớn")
            town.road([(far, 0), (far + 200, 0)], name=name, flags=BRIDGE)
            town.road([(0, 0), (100, -40), (400, -160)], cls=cls, name="Đường Khác")
            return town
        self.assertEqual(len(town_of("Cầu vượt Đường Sắt").find()), 1)
        self.assertEqual(town_of("Cầu Kênh").find(), [])
        self.assertEqual(town_of("Cầu vượt Đường Sắt", cls=RESIDENTIAL).find(), [])
        self.assertEqual(town_of("Cầu vượt Đường Sắt", far=400).find(), [])

    def test_a_road_over_a_ditch_is_no_bridge_to_a_rider(self):
        def town_of(name, end):
            town = Town()
            town.road([(-300, 0), (0, 0)], name="Phố Dài")
            town.road([(0, 0), (90, 0)], name="Phố Dài")
            town.road([(90, 0), (end, 0)], name=name, flags=BRIDGE)
            town.road([(end, 0), (500, 0)], name="Phố Dài")
            town.road([(0, 0), (25, -10), (95, -10), (95, -200)], cls=RESIDENTIAL, oneway=0, name="Bờ Kênh")
            return town
        self.assertEqual(town_of("Phố Dài", 105).find(), [])
        self.assertEqual(len(town_of("Cầu Kênh", 105).find()), 1)
        self.assertEqual(len(town_of("Phố Dài", 120).find()), 1)

    def test_the_way_out_of_a_roundabout_is_no_fork(self):
        town = Town()
        overpass(town)
        town.ways[0].flags = base.F_ROUNDABOUT
        self.assertEqual(town.find(), [])

    def test_two_bridges_side_by_side_are_no_choice(self):
        town = Town()
        overpass(town)
        town.ways = [way for way in town.ways if way.points[1] != at(30, -8)]
        town.road([(0, 0), (30, -8), (60, -8)], name="Đường Lớn")
        town.road([(60, -8), (240, -8)], name="Cầu vượt 2", flags=BRIDGE)
        self.assertEqual(town.find(), [])

    def test_two_ways_that_meet_before_the_bridge_are_no_choice(self):
        town = Town()
        town.road([(-300, 0), (0, 0)], name="Đường Lớn")
        town.road([(0, 0), (60, 0)], name="Đường Lớn")
        town.road([(60, 0), (120, 0)], name="Đường Lớn")
        town.road([(120, 0), (220, 0)], name="Cầu Kênh", flags=BRIDGE)
        town.road([(0, 0), (30, -8), (60, 0)], name="Đường Lớn")
        self.assertEqual(town.find(), [])

    def test_only_the_place_behind_an_island_counts(self):
        """The road runs round an island on both sides and parts for good behind it."""
        town = Town()
        town.road([(-300, 0), (0, 0)], name="Đường Lớn")
        town.road([(0, 0), (60, 0)], name="Đường Lớn")
        town.road([(0, 0), (30, -8), (60, 0)], name="Đường Lớn")
        town.road([(60, 0), (120, 0)], name="Dốc Cầu")
        town.road([(120, 0), (220, 0)], name="Cầu Kênh", flags=BRIDGE)
        town.road([(60, 0), (90, -10), (500, -10)], name="Đường Lớn")
        self.assertEqual([fork.point for fork in town.find()], [at(60, 0)])

    def test_the_exit_of_an_expressway_is_no_fork(self):
        town = Town()
        overpass(town)
        town.ways[0].cls = MOTORWAY
        self.assertEqual(town.find(), [])

    def test_village_lanes_are_left_out(self):
        town = Town()
        overpass(town)
        for way in town.ways:
            way.cls = RESIDENTIAL
        self.assertEqual(town.find(), [])

    def test_a_piece_of_a_metre_does_not_turn_the_road(self):
        town = Town()
        overpass(town)
        town.ways[0].points = [at(-300, -1), at(-1, -1)]
        town.road([(-1, -1), (0, 0)], name="Đường Lớn")
        found = town.find()
        self.assertEqual(len(found), 1)
        self.assertAlmostEqual(found[0].heading, 90, delta=6)

    def test_the_middle_road_is_reached_over_a_short_piece(self):
        """The bridge stands in the middle road, the rider comes along the side of it."""
        town = Town()
        town.road([(-300, 0), (0, 0)], name="Đường Lớn")
        town.road([(0, 0), (600, 0)], name="Đường Lớn")
        town.road([(0, 0), (1, 10)], cls=SECONDARY, oneway=0)
        town.road([(-300, 10), (1, 10)], oneway=0, name="Đường Lớn")
        town.road([(1, 10), (200, 10)], oneway=0, name="Đường Lớn")
        town.road([(200, 10), (400, 10)], oneway=0, name="Cầu vượt Giữa", flags=BRIDGE)
        town.road([(400, 10), (600, 10)], oneway=0, name="Đường Lớn")
        found = [fork for fork in town.find() if fork.point == at(0, 0)]
        self.assertEqual(len(found), 1)
        self.assertEqual(set(point[0] for point in found[0].stay), {at(0, 0)[0]})
        self.assertAlmostEqual(found[0].meters, 209, delta=2)

    def test_the_file_is_read_as_it_was_written(self):
        town = Town()
        overpass(town)
        found = town.find()
        with tempfile.TemporaryDirectory() as folder:
            name = os.path.join(folder, "x.wnforks")
            forks.write_forks(name, found, "2026-12-25T21:21:35Z")
            again = forks.read_forks(name)
            with open(name, encoding="utf-8") as text:
                head = text.read().split("\n")[:5]
        self.assertEqual(head[0], "WNFORKS 1")
        self.assertEqual(head[4], "H forks 1")
        fork = found[0]
        self.assertEqual(again, [(fork.kind, fork.point, 90, 60, 0, fork.name, fork.up, fork.stay, 180)])

    def test_a_line_of_the_base_is_understood(self):
        line = "B 7 2 1 2 0 0 %d %s\tCầu vượt\tQL1\txx\n" % (BRIDGE, pack.polyline_encode([at(0, 0), at(50, 0)]))
        head, ways = forks.read_ways(["H osm_timestamp 2026\n", "N 1 2 3\tx\n", line])
        self.assertEqual(head, {"osm_timestamp": "2026"})
        self.assertEqual((ways[0].id, ways[0].cls, ways[0].oneway, ways[0].name, ways[0].high), (7, 2, 1, "Cầu vượt", BRIDGE))


    def test_the_name_of_the_bridge_goes_before_the_name_of_the_street(self):
        tags = {"highway": "primary", "name": "Đường Lớn", "bridge": "yes", "layer": "1", "bridge:name": "Cầu  Kênh"}
        self.assertEqual(base.level_line(7, tags), "K 7 1\tCầu Kênh")
        self.assertEqual(base.level_line(7, {"highway": "primary", "layer": "-1"}), "K 7 -1\t")
        self.assertIsNone(base.level_line(7, {"highway": "primary", "layer": "x", "name": "Cầu Kênh"}))
        town = Town()
        overpass(town, name="Đường Lớn")
        lines = ["K 3 1\tCầu vượt Mới\n", "K 2 0\tKênh\n"]
        lines += ["B %d %d %d 0 0 0 %d %s\t%s\t\txx\n" % (way.id, way.cls, way.oneway, way.flags, pack.polyline_encode(way.points), way.name)
                  for way in town.ways]
        fork = forks.Finder(forks.read_ways(lines)[1]).find()[0]
        self.assertEqual((fork.kind, fork.name, fork.flags), (forks.OVERPASS, "Cầu vượt Mới", 0))


class Sides(unittest.TestCase):

    def setUp(self):
        town = Town()
        overpass(town, gap=10)
        fork = town.find()[0]
        self.item = (fork.kind, fork.point, 90, int(round(fork.meters)), fork.flags, fork.name, fork.up, fork.stay, int(round(fork.run)))
        self.index = side.Index([self.item])

    def answer(self, points, instructions=(), item=None):
        index = side.Index([item]) if item else self.index
        found = side.answers_for(side.Line([at(*point) for point in points]), index, instructions)
        return [answer for _, _, answer, _ in found]

    def test_over_the_bridge(self):
        self.assertEqual(self.answer([(-300, 0), (700, 0)]), [side.UP])

    def test_on_the_ground(self):
        self.assertEqual(self.answer([(-300, 0), (0, 0), (30, -10), (370, -10), (400, 0), (700, 0)]), [side.STAYS])

    def test_another_map_is_drawn_some_metres_beside(self):
        self.assertEqual(self.answer([(-300, 2), (700, 2)]), [side.UP])
        self.assertEqual(self.answer([(-300, -3), (0, -3), (30, -13), (370, -13), (400, -3)]), [side.STAYS])

    def test_between_the_two_nothing_is_said(self):
        self.assertEqual(self.answer([(-300, 0), (0, 0), (30, -5), (370, -5), (400, 0)]), [side.NOT_SURE])

    def test_a_map_that_is_far_off_at_the_fork_says_nothing(self):
        """Seven metres beside the way up looks just like the way that stays. The fork tells that the whole map is off."""
        self.assertEqual(self.answer([(-300, -8), (700, -8)]), [side.NOT_SURE])

    def test_who_turns_off_below_the_bridge_was_not_up(self):
        """Even where the line lies between the two ways, the corner under the bridge tells it."""
        self.assertEqual(self.answer([(-300, 0), (0, 0), (30, -5), (160, -5), (160, -200)]), [side.STAYS])
        self.assertEqual(self.answer([(-300, 0), (0, 0), (30, -5), (160, -5), (160, 200)]), [side.STAYS])

    def test_who_turns_off_behind_the_bridge_may_have_been_up(self):
        self.assertEqual(self.answer([(-300, 0), (330, 0), (330, -200)]), [side.UP])

    def test_a_crossing_up_on_the_bridge_is_not_taken_for_one_below(self):
        self.assertEqual(self.answer([(-300, 0), (160, 0), (160, 200)]), [side.NOT_SURE])

    def test_a_street_that_turns_off_before_the_fork_passes_none(self):
        self.assertEqual(self.answer([(-300, 0), (-100, 0), (-100, 200)]), [])

    def test_the_other_direction_passes_none(self):
        self.assertEqual(self.answer([(700, 0), (-300, 0)]), [])

    def test_the_road_beside_passes_none(self):
        self.assertEqual(self.answer([(-300, -25), (700, -25)]), [])

    def test_an_instruction_to_turn_before_the_bridge_takes_up_back(self):
        self.assertEqual(self.answer([(-300, 0), (700, 0)], [(2, 340.0, "Đường Ngang")]), [side.NOT_SURE])

    def test_an_elevated_road_asks_for_silence_along_its_whole_length(self):
        long = (forks.ELEVATED,) + self.item[1:8] + (3000,)
        line = [(-300, 0), (4000, 0)]
        self.assertEqual(self.answer(line, item=long), [side.UP])
        self.assertEqual(self.answer(line, [(7, 600.0, "Đi Hà Đông")], item=long), [side.NOT_SURE])
        self.assertEqual(self.answer(line, [(2, 2500.0, "Phố Dưới")], item=long), [side.NOT_SURE])

    def test_who_is_on_the_ground_later_was_not_up_before(self):
        long = side.Fork(self.item[:8] + (3000,))
        later = side.Fork(self.item)
        found = side.one_for_each_bridge([(300.0, long, side.UP, ""), (1500.0, later, side.STAYS, "")])
        self.assertEqual([answer for _, _, answer, _ in found], [side.NOT_SURE, side.STAYS])
        found = side.one_for_each_bridge([(300.0, side.Fork(self.item), side.UP, ""), (1500.0, later, side.STAYS, "")])
        self.assertEqual([answer for _, _, answer, _ in found], [side.UP, side.STAYS])

    def test_an_instruction_far_behind_the_bridge_does_not(self):
        self.assertEqual(self.answer([(-300, 0), (700, 0)], [(2, 900.0, "Đường Ngang")]), [side.UP])

    def test_the_name_of_the_street_decides_where_the_lines_do_not(self):
        between = [(-300, 0), (0, 0), (30, -5), (370, -5), (400, 0)]
        self.assertEqual(self.answer(between, [(7, 300.0, "Gầm Cầu")]), [side.STAYS])
        self.assertEqual(self.answer(between, [(-7, 300.0, "Cầu Vượt Ngã Tư")]), [side.UP])

    def test_the_name_of_another_road_does_not_say_up(self):
        between = [(-300, 0), (0, 0), (30, -5), (370, -5), (400, 0)]
        said = lambda street, kind, name: self.answer(between, [(2, 300.0, street)], (kind,) + self.item[1:5] + (name,) + self.item[6:])
        self.assertEqual(said("Hàm Nghi", forks.WATER, ""), [side.NOT_SURE])
        self.assertEqual(said("Cầu Giấy", forks.OVERPASS, "Cầu vượt Nút giao Cầu Giấy"), [side.NOT_SURE])
        self.assertEqual(said("Cầu Số 1", forks.WATER, "Cầu Số 10"), [side.NOT_SURE])
        self.assertEqual(said("Cầu Sài Gòn", forks.WATER, "Cầu Sài Gòn 2"), [side.UP])
        # A street beside a larger road goes below its overpass. Over the water it may have a bridge of its own.
        self.assertEqual(said("Song Hành Xa Lộ", forks.OVERPASS, "Cầu vượt Ngã Tư"), [side.STAYS])
        self.assertEqual(said("Song Hành Xa Lộ", forks.WATER, "Cầu Kênh"), [side.NOT_SURE])

    def test_where_one_line_stands_for_both_ways_only_the_water_tells(self):
        marked = self.item[:4] + (forks.ONE_LINE,) + self.item[5:]
        self.assertEqual(self.answer([(-300, 0), (700, 0)], item=marked), [side.NOT_SURE])
        self.assertEqual(self.answer([(-300, 0), (0, 0), (30, -10), (370, -10), (400, 0), (700, 0)], item=marked), [side.NOT_SURE])
        self.assertEqual(self.answer([(-300, 0), (700, 0)], [(7, 300.0, "Gầm Cầu")], marked), [side.STAYS])
        ground = [(0, 0), (25, -8), (30, -200)]
        canal = (forks.WATER, at(0, 0), 90, 30, forks.ONE_LINE, "Cầu Kênh", [at(0, 0), at(500, 0)], [at(*point) for point in ground], 60)
        self.assertEqual(self.answer([(-300, 0), (500, 0)], item=canal), [side.UP])
        self.assertEqual(self.answer([(-300, 0)] + ground, item=canal), [side.NOT_SURE])

    def test_a_later_round_is_looked_at_anew(self):
        """Up on the first round and below on the second one: the lane beside the bridge is passed after all."""
        below = (forks.OVERPASS, at(150, -10), 90, 40, 0, "Cầu vượt Khác", [at(150, -10), at(700, -60)], [at(150, -10), at(700, -14)], 100)
        round_trip = [(-300, 0), (700, 0), (700, 2000), (-2000, 2000), (-2000, 0), (0, 0), (30, -10), (150, -10), (700, -14)]
        found = side.answers_for(side.Line([at(*point) for point in round_trip]), side.Index([self.item, below]))
        self.assertEqual([answer for _, _, answer, _ in found], [side.UP, side.STAYS, side.STAYS])

    def test_keep_right_against_the_lines_means_silence(self):
        self.assertEqual(self.answer([(-300, 0), (700, 0)], [(7, 300.0, "")]), [side.NOT_SURE])
        self.assertEqual(self.answer([(-300, 0), (700, 0)], [(-7, 300.0, "")]), [side.UP])

    def test_only_the_bridge_goes_over_the_water(self):
        """The lane beside the ramp is too short to tell the lines apart, but it ends at the canal."""
        item = (forks.WATER, at(0, 0), 90, 30, 0, "Cầu Kênh", [at(0, 0), at(500, 0)], [at(0, 0), at(25, -8), at(30, -200)], 60)
        self.assertEqual(self.answer([(-300, -4), (500, -4)], item=item), [side.UP])
        self.assertEqual(self.answer([(-300, -4), (500, -4)], item=(forks.OVERPASS,) + item[1:]), [side.NOT_SURE])
        nameless = item[:4] + (forks.NAME_OF_STREET, "Phố Dài") + item[6:]
        self.assertEqual(self.answer([(-300, -4), (500, -4)], item=nameless), [side.NOT_SURE])

    def test_a_fork_of_the_lane_below_is_not_passed_up_on_the_bridge(self):
        """The lane beside the bridge parts again 10 m beside the route."""
        below = (forks.OVERPASS, at(150, -10), 90, 40, 0, "Cầu vượt Khác", [at(150, -10), at(700, -60)], [at(150, -10), at(700, -14)], 100)
        index = side.Index([self.item, below])
        up = side.answers_for(side.Line([at(-300, 0), at(700, 0)]), index)
        self.assertEqual([(fork.name, answer) for _, fork, answer, _ in up], [("Cầu vượt Ngã Tư", side.UP)])
        ground = side.Line([at(-300, 0), at(0, 0), at(30, -10), at(150, -10), at(700, -14)])
        self.assertEqual([(fork.name, answer) for _, fork, answer, _ in side.answers_for(ground, index)],
                         [("Cầu vượt Ngã Tư", side.STAYS), ("Cầu vượt Khác", side.STAYS)])

    def test_one_word_for_a_bridge_with_two_forks(self):
        second = (self.item[0], at(-150, 0), 90, 210, 0, self.item[5], [at(-150, 0), at(500, 0)], [at(-150, 0), at(-120, -12), at(400, -12)], 200)
        index = side.Index([self.item, second])
        line = side.Line([at(-300, 0), at(700, 0)])
        every = side.answers_for(line, index)
        self.assertEqual([answer for _, _, answer, _ in every], [side.UP, side.UP])
        one = side.one_for_each_bridge(every)
        self.assertEqual([(round(metre, -1), answer) for metre, _, answer, _ in one], [(150, side.UP)])

    def test_a_small_street_before_the_bridge_leaves_the_word_to_the_real_fork(self):
        second = (self.item[0], at(-150, 0), 90, 210, forks.SIDE_STREET, self.item[5], [at(-150, 0), at(500, 0)],
                  [at(-150, 0), at(-120, -12), at(400, -12)], 200)
        every = side.answers_for(side.Line([at(-300, 0), at(700, 0)]), side.Index([self.item, second]))
        self.assertEqual([int(round(item[0])) for item in side.one_for_each_bridge(every)], [300])

    def test_a_route_that_ends_on_the_ramp_was_never_up(self):
        self.assertEqual(self.answer([(-300, 0), (85, 0)]), [side.NOT_SURE])
        self.assertEqual(self.answer([(-300, 0), (120, 0)]), [side.UP])

    def test_keep_right_farther_up_the_ramp_takes_up_back(self):
        """The other map lets its lane leave later than ours."""
        self.assertEqual(self.answer([(-300, 0), (700, 0)], [(7, 350.0, "")]), [side.NOT_SURE])
        self.assertEqual(self.answer([(-300, 0), (700, 0)], [(-7, 350.0, "")]), [side.UP])

    def test_nobody_turns_in_the_middle_of_a_long_overpass(self):
        long = self.item[:6] + ([at(0, 0), at(900, 0)], [at(0, 0), at(30, -10), at(900, -10)], 600)
        line, told = [(-300, 0), (900, 0)], [(-2, 660.0, "Đường Ngang")]
        self.assertEqual(self.answer(line, told, item=long), [side.NOT_SURE])
        self.assertEqual(self.answer(line, told, item=(forks.WATER,) + long[1:]), [side.UP])

    def test_the_lane_of_a_map_that_is_off_lies_on_our_ramp(self):
        self.assertEqual(self.answer([(-300, 6), (0, 6), (30, -1), (370, -1), (400, 6)]), [side.NOT_SURE])

    def test_every_instruction_has_one_point_more_than_it_says(self):
        line = side.Line([at(east, 0) for east in (0, 100, 200, 300, 400, 500, 600)])
        told = [{"sign": 0, "interval": [0, 1], "distance": 185.0}, {"sign": 2, "interval": [1, 1], "distance": 100.0},
                {"sign": -2, "interval": [1, 3], "distance": 315.0}, {"sign": 4, "interval": [3, 3], "distance": 0.0}]
        self.assertEqual([int(round(metre)) for metre in side.begins_of(line, told)], [0, 200, 300, 600])
        by_the_book = [{"sign": 0, "interval": [0, 2], "distance": 185.0}, {"sign": 2, "interval": [2, 6], "distance": 415.0},
                       {"sign": 4, "interval": [6, 6], "distance": 0.0}]
        self.assertEqual([int(round(metre)) for metre in side.begins_of(line, by_the_book)], [0, 200, 600])
        for item in told:
            item["interval"] = [0, 0]
        self.assertEqual([int(round(metre)) for metre in side.begins_of(line, told)], [0, 185, 285, 600])
        self.assertEqual(side.begins_of(line, told[:2]), [])


if __name__ == "__main__":
    unittest.main()
