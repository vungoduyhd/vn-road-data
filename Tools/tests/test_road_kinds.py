"""Tests of road_kinds.py with small made-up maps. Places are metres east and north of a point in Sài Gòn."""

import math
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import build_vn_pack as pack  # noqa: E402
import road_base as base  # noqa: E402
import road_kinds as kinds  # noqa: E402

LAT, LON = 1080000, 10660000
SHRINK = math.cos(math.radians(LAT * 1e-5))
TRUNK, PRIMARY, SECONDARY, TERTIARY, RESIDENTIAL, PRIMARY_LINK = 1, 2, 3, 4, 6, 9


# What road_base.SURROUNDINGS holds in the middle of a town and between rice fields.
TOWN = "".join(base.letter(v) for v in (2500, 20000, 0, 0, 100, 800, 10, 60, 100, 0)) + "@" + base.letter(1)
LAND = "".join(base.letter(v) for v in (0, 600, 100, 800, 0, 0, 0, 0, 0, 80)) + "A" + base.letter(0)
# And road_base.ROOFS: a row of houses on both sides of the road, or none far and wide.
HOUSES = "".join(base.letter(v) for v in (180, 1500, 100, 90))
NO_HOUSES = "".join(base.letter(v) for v in (0, 10, 0, 0))
# So far north that the numbers around Ho Chi Minh City do not count.
FAR = 120000


def at(east, north):
    return LAT + int(round(north / kinds.M)), LON + int(round(east / (kinds.M * SHRINK)))


class Map(object):
    """A made-up piece of country: open land, unless town() puts streets and houses there."""

    def __init__(self):
        self.country = kinds.Country()
        self.towns = []
        self.ground = "A"        # "@" stands for a ward, "A" for a rural commune
        self.lived_in = TOWN
        self.land = LAND
        self.rows = []           # where houses stand along the roads although the map knows nothing else there
        self.reported = []

    def road(self, points, cls=PRIMARY, oneway=0, lanes=0, speed=0, flags=0, name="", ref=""):
        road = kinds.Road(len(self.country.roads) + 1, cls, oneway, lanes, 0, speed, flags,
                          [at(*point) for point in points], name, ref)
        self.country.roads.append(road)
        return road

    def town(self, west, east, south=-1500, north=1500):
        self.towns.append((at(west, south), at(east, north)))

    def roofs(self, road):
        """The houses along the road as road_base.py writes them."""
        text = []
        for start, end in base.stretches(road.length, base.SAMPLE_M):
            lat, lon = road.place((start + end) / 2.0)
            text.append(HOUSES if any(low[0] <= lat <= high[0] and low[1] <= lon <= high[1] for low, high in self.towns + self.rows) else NO_HOUSES)
        return "".join(text)

    def letters(self, road):
        """The surroundings as road_base.py writes them."""
        text = []
        for start, end in base.stretches(road.length, base.SAMPLE_M):
            lat, lon = road.place((start + end) / 2.0)
            lived_in = any(low[0] <= lat <= high[0] and low[1] <= lon <= high[1] for low, high in self.towns)
            text.append(self.lived_in if lived_in else self.land[:10] + self.ground + self.land[11:])
        return "".join(text)

    def work(self):
        for road in self.country.roads:
            road.around, road.roofs = self.letters(road), self.roofs(road)
        strokes = kinds.work_out(self.country, reported=self.reported)
        return kinds.lines_of(strokes, self.country.roads, kinds.choose_roads(self.country.roads, strokes))

    def kinds_of(self, road):
        """[(way, zone)] along a road, short for a road with one kind."""
        return [(way, zone) for _, _, way, zone in kinds.pieces_of(road)]


def line(start, end, step=100, north=0):
    """Points every step metres from west to east (or back) at one latitude."""
    count = int(abs(end - start) / step)
    return [(start + (end - start) * i / count, north) for i in range(count + 1)]


class Medians(unittest.TestCase):

    def pair(self, gap, first="Võ Văn Kiệt", second="Võ Văn Kiệt", **more):
        area = Map()
        area.town(-1000, 4000)
        south = area.road(line(0, 3000), oneway=1, name=first, **more)
        north = area.road(line(3000, 0, north=gap), oneway=1, name=second, **more)
        area.work()
        return area.kinds_of(south), area.kinds_of(north)

    def test_two_lines_that_run_against_each_other_are_the_sides_of_a_median(self):
        self.assertEqual(self.pair(20), ([(2, 1)], [(2, 1)]))

    def test_the_spelling_of_the_name_does_not_matter(self):
        self.assertEqual(self.pair(20, "Đường Võ Văn Kiệt", "võ văn kiệt"), ([(2, 1)], [(2, 1)]))

    def test_the_other_side_runs_on_the_left_hand(self):
        # The same two lines with the traffic of a country that drives on the left: no median of one road.
        self.assertEqual(self.pair(-20), ([(1, 1)], [(1, 1)]))

    def test_streets_with_two_names_along_a_canal_are_no_pair(self):
        self.assertEqual(self.pair(30, "Hoàng Sa", "Trường Sa"), ([(1, 1)], [(1, 1)]))

    def test_the_roads_for_the_people_beside_an_expressway_are_no_pair(self):
        for name in ("Đường Gom Cao Tốc Pháp Vân - Cầu Giẽ", "Song Hành Cao Tốc"):
            self.assertEqual(self.pair(50, name, name), ([(1, 1)], [(1, 1)]))
            self.assertEqual(self.pair(50, name, name, lanes=2), ([(2, 1)], [(2, 1)]))

    def test_streets_a_block_apart_are_no_pair(self):
        self.assertEqual(self.pair(90, "", ""), ([(1, 1)], [(1, 1)]))
        self.assertEqual(self.pair(90), ([(1, 1)], [(1, 1)]))

    def test_without_names_only_close_lines_are_a_pair(self):
        self.assertEqual(self.pair(20, "", ""), ([(2, 1)], [(2, 1)]))
        self.assertEqual(self.pair(52, "", ""), ([(1, 1)], [(1, 1)]))

    def test_one_way_with_two_lanes_counts_like_a_median(self):
        area = Map()
        area.town(-1000, 4000)
        wide = area.road(line(0, 3000), oneway=1, lanes=2, name="Nguyễn Thị Minh Khai")
        narrow = area.road(line(0, 3000, north=400), oneway=1, lanes=1, name="Lê Thánh Tôn")
        area.work()
        self.assertEqual((area.kinds_of(wide), area.kinds_of(narrow)), ([(2, 1)], [(1, 1)]))

    def test_many_lanes_without_a_median_are_a_painted_line(self):
        area = Map()
        area.town(-1000, 4000)
        road = area.road(line(0, 3000), lanes=6, name="Trường Chinh")
        divided = area.road(line(0, 3000, north=500), lanes=6, name="Cộng Hòa", flags=base.F_MEDIAN)
        area.work()
        self.assertEqual((area.kinds_of(road), area.kinds_of(divided)), ([(0, 1)], [(3, 1)]))

    def test_a_lane_between_the_two_sides_belongs_to_the_road_with_the_median(self):
        for name, expected in (("Cộng Hòa", 3), ("Đường Khác", 0)):
            area = Map()
            area.town(-1000, 4000)
            area.road(line(0, 3000), oneway=1, name="Cộng Hòa")
            area.road(line(3000, 0, north=20), oneway=1, name="Cộng Hòa")
            middle = area.road(line(500, 2500, north=10), name=name)
            area.work()
            self.assertEqual(area.kinds_of(middle), [(expected, 1)])

    def test_lanes_nobody_has_written_down_are_one(self):
        # However many streets around it have three: lanes are written down on wide streets.
        area = Map()
        area.town(-1000, 4000, -1000, 60000)
        for i in range(40):
            area.road(line(0, 1000, north=2000 + 300 * i), oneway=1, lanes=3, name="S%d" % i)
        unknown = area.road(line(0, 1000), oneway=1, name="Không Rõ")
        area.work()
        self.assertEqual(area.kinds_of(unknown), [(1, 1)])

    def test_a_lane_for_motorbikes_beside_the_big_lanes_counts_as_one_lane(self):
        area = Map()
        area.town(-1000, 4000)
        side = area.road(line(0, 3000), oneway=1, lanes=1, name="Đỗ Mười")
        big = area.road(line(0, 3000, north=8), oneway=1, lanes=3, name="Đỗ Mười")
        back = area.road(line(3000, 0, north=30), oneway=1, name="Đỗ Mười")
        area.work()
        self.assertEqual([area.kinds_of(road) for road in (side, big, back)], [[(1, 1)], [(2, 1)], [(2, 1)]])

    def test_one_lane_with_the_other_side_beside_it_is_a_road_with_a_median(self):
        # The law asks for the median and not for the lanes.
        self.assertEqual(self.pair(10, "Nguyễn Thị Thập", "Nguyễn Thị Thập", lanes=1), ([(2, 1)], [(2, 1)]))
        self.assertEqual(self.pair(30, "Hoàng Sa", "Trường Sa", lanes=1), ([(1, 1)], [(1, 1)]))
        self.assertEqual(self.pair(-10, lanes=1), ([(1, 1)], [(1, 1)]))
        self.assertEqual(self.pair(50, "Song Hành Quốc Lộ 50", "Song Hành Quốc Lộ 50", lanes=1), ([(1, 1)], [(1, 1)]))

    def test_the_two_banks_of_a_canal_are_no_sides_of_a_road(self):
        for name, gap, expected in (("Đường Kênh Tân Hóa", 28, 1), ("Kênh Nước Đen", 26, 1), ("Đường Kênh Tân Hóa", 12, 2), ("Cầu Kênh Tẻ", 28, 2), ("Cộng Hòa", 28, 2),
                                    ("Đường tránh Thành phố Rạch Giá", 28, 2)):
            for lanes in (0, 1):
                self.assertEqual(self.pair(gap, name, name, lanes=lanes), ([(expected, 1)], [(expected, 1)]), (name, gap, lanes))

    def test_a_small_street_needs_three_lanes_for_the_higher_number(self):
        for lanes, expected in ((0, 1), (2, 1), (3, 2)):
            south, north = self.pair(12, cls=RESIDENTIAL, lanes=lanes)
            self.assertEqual((south, north), ([(expected, 1)], [(expected, 1)]), lanes)

    def test_the_signs_of_the_town_decide_about_the_outer_carriageway(self):
        # Eleven kilometres of outer carriageways with a sign lie to the north of the one without.
        for posted, own, expected in ((50, 0, 1), (60, 0, 2), (0, 0, 2), (50, 60, 2), (60, 50, 1)):
            area = Map()
            area.town(-1000, 12000)
            if own:
                # What its own signs say further on counts more.
                area.road(line(5000, 6000), oneway=1, lanes=2, speed=own, name="Kinh Dương Vương")
                area.road(line(5000, 6000, north=12), oneway=1, lanes=2, name="Kinh Dương Vương")
            if posted:
                area.road(line(0, 11000, north=1000), oneway=1, lanes=2, speed=posted, name="Võ Văn Kiệt")
                area.road(line(0, 11000, north=1012), oneway=1, lanes=3, speed=60, flags=base.F_NO_MOTORBIKES, name="Võ Văn Kiệt")
            outer = area.road(line(0, 3000), oneway=1, lanes=2, name="Kinh Dương Vương")
            inner = area.road(line(0, 3000, north=12), oneway=1, lanes=2, name="Kinh Dương Vương")
            alone = area.road(line(0, 3000, north=-500), oneway=1, lanes=2, name="Hậu Giang")
            area.work()
            self.assertEqual(area.kinds_of(outer), [(expected, 1)], (posted, own))
            self.assertEqual(area.kinds_of(inner), [(2, 1)], posted)
            self.assertEqual(area.kinds_of(alone), [(2, 1)], posted)

    def test_closed_to_motorbikes_is_said(self):
        area = Map()
        area.town(-1000, 4000)
        road = area.road(line(0, 3000), oneway=1, lanes=3, flags=base.F_NO_MOTORBIKES)
        area.work()
        self.assertEqual(area.kinds_of(road), [(12, 1)])


class ReportedMedians(unittest.TestCase):
    """What vn_reported.tsv says about roads that the map draws as one line."""

    HEAD = "road\tfrom_lat\tfrom_lon\tto_lat\tto_lon\treach_m\tmedian\tsource\n"

    def report(self, name, start, end, median="yes", reach=0):
        places = ["%.5f" % (value * 1e-5) for point in (start, end) if point for value in at(*point)] + ([] if end else ["", ""])
        return kinds.read_reported([self.HEAD, "\t".join([name] + places + [str(reach) if reach else "", median, "https://example.org\n"])])

    def runs(self, reported, name="Đồng Khởi", ref="", flags=0, **more):
        area = Map()
        area.town(-1000, 6000)
        area.reported = reported
        road = area.road(line(0, 5000), name=name, ref=ref, flags=flags, **more)
        area.work()
        return [(int(round(end - start, -2)), way) for start, end, way, _ in kinds.pieces_of(road)]

    def test_from_one_place_to_the_other(self):
        self.assertEqual(self.runs(self.report("Đường Đồng Khởi", (1000, 0), (3000, 0))), [(900, 0), (2200, 3), (1900, 0)])
        # Whichever end comes first, and also where the end lies a few steps beside the line.
        self.assertEqual(self.runs(self.report("Đồng Khởi", (3000, 60), (1000, -60))), [(900, 0), (2200, 3), (1900, 0)])

    def test_only_the_road_of_that_name_or_number(self):
        self.assertEqual(self.runs(self.report("Phạm Văn Thuận", (1000, 0), (3000, 0))), [(5000, 0)])
        self.assertEqual(self.runs(self.report("Quốc lộ 56", (1000, 0), (3000, 0)), name="Trần Hưng Đạo", ref="QL.56"), [(900, 0), (2200, 3), (1900, 0)])
        self.assertEqual(self.runs(self.report("ĐT.746", (1000, 0), (3000, 0)), name="Đường tỉnh 746", ref="ĐT.746"), [(900, 0), (2200, 3), (1900, 0)])

    def test_not_the_road_beside_the_one_with_the_number(self):
        reported = self.report("Quốc lộ 20", (0, 0), (5000, 0))
        for name, ref, expected in (("Quốc lộ 20", "QL.20", 3), ("Lê Lợi", "QL.20", 3), ("Song hành Quốc lộ 20", "", 0), ("Đường Quốc lộ 20 cũ", "", 0)):
            self.assertEqual(self.runs(reported, name=name, ref=ref), [(5000, expected)], name)

    def test_the_whole_road_around_a_place(self):
        self.assertEqual(self.runs(self.report("Đồng Khởi", (2000, 0), None, reach=3500)), [(5000, 3)])
        self.assertEqual(self.runs(self.report("Đồng Khởi", (0, 0), None, reach=2000)), [(2000, 3), (3000, 0)])

    def test_not_the_road_of_the_same_name_in_the_next_town(self):
        self.assertEqual(self.runs(self.report("Đồng Khởi", (1000, 9000), (3000, 9000))), [(5000, 0)])

    def test_no_median_counts_more_than_the_tag(self):
        self.assertEqual(self.runs([], flags=base.F_MEDIAN), [(5000, 3)])
        self.assertEqual(self.runs(self.report("Đồng Khởi", (0, 0), (5000, 0), "no"), flags=base.F_MEDIAN), [(5000, 0)])

    def test_a_one_way_line_keeps_what_the_map_says(self):
        self.assertEqual(self.runs(self.report("Đồng Khởi", (0, 0), (5000, 0), "yes"), oneway=1, lanes=1), [(5000, 1)])

    def test_a_table_that_nobody_understands_stops_the_run(self):
        with self.assertRaises(ValueError):
            self.report("Đồng Khởi", (0, 0), (1000, 0), "maybe")
        self.assertEqual(kinds.read_reported(["# only words\n", self.HEAD, "\n"]), [])

    def test_the_table_of_the_tool_can_be_read(self):
        if os.path.exists(kinds.REPORTED):
            with open(kinds.REPORTED, encoding="utf-8") as lines:
                rows = kinds.read_reported(lines)
            self.assertGreater(len(rows), 0)
            for row in rows:
                self.assertTrue(row.key and all(pack.inside_pack_box(*(place + place)) for place in (row.start, row.end) if place), row.key)


class ShortPieces(unittest.TestCase):

    def test_a_short_piece_takes_the_kind_of_its_road(self):
        # A written lane says more than nothing: the number goes up only where it would be gone again at once.
        for size, lanes, expected in ((100, 1, 2), (200, 1, 1), (200, 0, 2), (300, 0, 1)):
            area = Map()
            area.town(-1000, 4000)
            name = "Cách Mạng Tháng Tám"
            area.road(line(0, 1000), oneway=1, lanes=2, name=name)
            crossing = area.road(line(1000, 1000 + size, 50), oneway=1, lanes=lanes, name=name)
            area.road(line(1000 + size, 2400), oneway=1, lanes=2, name=name)
            lines = area.work()
            self.assertEqual(area.kinds_of(crossing), [(expected, 1)], (size, lanes))
            self.assertEqual(len(lines), 1 if expected == 2 else 3)

    def test_a_piece_for_both_directions_does_not_get_the_number_of_a_median(self):
        area = Map()
        area.town(-1000, 4000)
        name = "Nguyễn Thị Minh Khai"
        area.road(line(0, 1000), oneway=1, lanes=2, name=name)
        both = area.road(line(1000, 1200, 50), lanes=4, name=name)
        area.road(line(1200, 2400), oneway=1, lanes=2, name=name)
        area.work()
        self.assertEqual(area.kinds_of(both), [(0, 1)])

    def test_a_long_piece_keeps_its_own(self):
        area = Map()
        area.town(-1000, 4000)
        name = "Cách Mạng Tháng Tám"
        area.road(line(0, 1000), oneway=1, lanes=2, name=name)
        narrow = area.road(line(1000, 1400, 50), oneway=1, lanes=1, name=name)
        area.road(line(1400, 2400), oneway=1, lanes=2, name=name)
        area.work()
        self.assertEqual(area.kinds_of(narrow), [(1, 1)])

    def test_the_other_side_that_shows_up_for_a_moment_proves_nothing(self):
        for size, expected in ((500, [(1, 1)]), (1000, [(1, 1), (2, 1), (1, 1)])):
            area = Map()
            area.town(-1000, 5000)
            street = area.road(line(0, 4000), oneway=1, name="Bạch Đằng")
            area.road([(1000 + size, 20), (1000, 20)], oneway=1, name="Bạch Đằng")
            area.work()
            self.assertEqual(area.kinds_of(street), expected)

    def test_two_lines_that_meet_for_a_crossing_stay_one_road_with_a_median(self):
        area = Map()
        area.town(-1000, 4000)
        name = "Nguyễn Văn Linh"
        area.road(line(0, 1000), oneway=1, name=name)
        area.road([(1000, 20), (0, 20)], oneway=1, name=name)
        joined = area.road([(1000, 0), (1100, 0)], name=name)
        area.road(line(1100, 2100), oneway=1, name=name)
        area.road([(2100, 20), (1100, 20)], oneway=1, name=name)
        area.work()
        self.assertEqual(area.kinds_of(joined), [(3, 1)])


class Followers(unittest.TestCase):
    """Links and roundabouts keep the number of the road they belong to."""

    def crossing(self):
        area = Map()
        area.town(-3000, 3000)
        name = "Điện Biên Phủ"
        area.road(line(-2000, -30), oneway=1, name=name)
        area.road([(-30, 20), (-2000, 20)], oneway=1, name=name)
        area.road(line(30, 2000), oneway=1, name=name)
        area.road([(2000, 20), (30, 20)], oneway=1, name=name)
        side = area.road([(0, -30), (0, -1500)], cls=TERTIARY, name="Hẻm Lớn")
        return area, side

    def test_a_roundabout_has_the_number_of_the_big_road(self):
        area, side = self.crossing()
        ring = area.road([(-30, 0), (0, -30), (30, 0), (30, 20), (0, 50), (-30, 20), (-30, 0)], oneway=1,
                         flags=base.F_ROUNDABOUT)
        area.work()
        self.assertEqual((area.kinds_of(ring), area.kinds_of(side)), ([(2, 1)], [(0, 1)]))

    def test_a_link_has_the_number_of_its_road(self):
        area, side = self.crossing()
        link = area.road([(-30, 0), (-10, -5), (0, -30)], cls=PRIMARY_LINK, oneway=1, lanes=1)
        area.work()
        self.assertEqual(area.kinds_of(link), [(2, 1)])


    def test_a_ramp_never_has_the_number_of_a_road_out_of_town(self):
        area = Map()
        name = "Quốc lộ 13"
        road = area.road(line(-3000, 0), oneway=1, lanes=2, name=name)
        area.road(line(0, 3000), oneway=1, lanes=2, name=name)
        area.road([(3000, 20), (-3000, 20)], oneway=1, lanes=2, name=name)
        ramp = area.road([(0, 0), (150, -60), (300, -200)], cls=PRIMARY_LINK, oneway=1, lanes=1)
        area.work()
        for zone in (2, 3):
            road.zones = [(0.0, road.length, zone)]
            ramp.median, ramp.zones = [(0.0, ramp.length, 0, 1)], []
            kinds.follow_the_road(area.country.roads)
            self.assertEqual((area.kinds_of(road), area.kinds_of(ramp)), ([(2, zone)], [(2, 0)]))


class Zones(unittest.TestCase):

    def test_built_up_where_streets_and_houses_are(self):
        area = Map()
        area.town(-500, 6000)
        road = area.road(line(0, 5000), cls=TRUNK, name="Quốc lộ 1")
        far = area.road(line(20000, 26000), cls=TRUNK, name="Quốc lộ 14")
        area.work()
        self.assertEqual((area.kinds_of(road), area.kinds_of(far)), ([(0, 1)], [(0, 2)]))

    def test_a_road_out_of_town_changes_once(self):
        area = Map()
        area.town(-500, 5000)
        road = area.road(line(0, 12000), cls=TRUNK, name="Quốc lộ 1")
        area.work()
        pieces = kinds.pieces_of(road)
        self.assertEqual([piece[3] for piece in pieces], [1, 2])
        self.assertLess(abs(pieces[0][1] - 5000), 700)

    def test_a_handful_of_houses_does_not_make_a_town(self):
        area = Map()
        area.town(-500, 5000)
        area.town(9000, 9250, -200, 200)
        road = area.road(line(0, 14000), cls=TRUNK, name="Quốc lộ 1")
        area.work()
        self.assertEqual([piece[3] for piece in kinds.pieces_of(road)], [1, 2])

    def test_the_tags_count_more_than_the_houses(self):
        area = Map()
        road = area.road(line(0, 3000), cls=TRUNK, name="Quốc lộ 1", flags=base.F_URBAN)
        area.work()
        self.assertEqual(area.kinds_of(road), [(0, 1)])

    def zone_of(self, north=FAR, ground="A", houses=False, points=None, places=(), land=None, **more):
        """The zone of a road of 5 km between fields."""
        area = Map()
        area.ground, area.land = ground, land or LAND
        if houses:
            area.rows.append((at(-1000, north - 1000), at(6000, north + 1000)))
        area.country.places.extend(at(east, north + 200) + (kind, name) for east, kind, name in places)
        road = area.road(points or line(0, 5000, north=north), **more)
        area.work()
        return [piece[3] for piece in kinds.pieces_of(road)]

    def test_a_ward_is_never_called_outside_lightly(self):
        # Hardly anything around the road, but the ground belongs to a town: never for certain, and the guess needs more.
        self.assertEqual([self.zone_of(ground=ground, cls=TRUNK, name="Đường Tránh") for ground in "A@"], [[2], [3]])
        self.assertEqual([self.zone_of(ground=ground, cls=TERTIARY, name="Đường Liên Xã") for ground in "A@"], [[3], [0]])

    def test_a_road_lined_with_houses_is_not_outside_although_the_map_knows_no_house(self):
        for cls, houses, expected in ((SECONDARY, False, 3), (SECONDARY, True, 0), (TERTIARY, False, 3), (TERTIARY, True, 0)):
            self.assertEqual(self.zone_of(cls=cls, houses=houses, name="Đường tỉnh 830"), [expected], (cls, houses))

    def test_a_base_without_the_houses_counts_as_the_mean_road(self):
        letters = LAND
        bare, lined = [kinds.place_score(letters, roofs, at(0, FAR)) for roofs in (NO_HOUSES, HOUSES)]
        self.assertLess(bare + 0.5, kinds.place_score(letters, "", at(0, FAR)))
        self.assertGreater(lined, kinds.place_score(letters, "", at(0, FAR)))

    def test_outside_for_certain_only_on_national_roads(self):
        # On the others the sign says 50 or 60 to a car as often as 80.
        for cls, lanes, expected in ((TRUNK, 0, 2), (PRIMARY, 0, 3), (SECONDARY, 0, 3), (TRUNK, 2, 2), (PRIMARY, 2, 2), (SECONDARY, 2, 3)):
            self.assertEqual(self.zone_of(cls=cls, lanes=lanes, oneway=1 if lanes else 0, name="Đường tỉnh 830"), [expected], (cls, lanes))

    def test_the_number_with_a_median_needs_more_for_outside(self):
        lanes_around = LAND[:1] + base.letter(12000) + LAND[2:]
        for lanes, expected in ((0, 3), (2, 0)):
            self.assertEqual(self.zone_of(cls=TERTIARY, lanes=lanes, oneway=1 if lanes else 0, name="Đường Liên Xã", land=lanes_around), [expected])

    def test_a_road_with_a_median_around_the_city_is_not_called_outside(self):
        for lanes, expected in ((0, 2), (3, 0)):
            self.assertEqual(self.zone_of(north=0, cls=TRUNK, lanes=lanes, oneway=1 if lanes else 0, name="Quốc lộ 13"), [expected])

    def test_a_small_road_full_of_bends_is_not_called_outside(self):
        # The signs in the mountains say 50. But bends are no town: it is never certain.
        zigzag = [(50 * i, FAR + (40 if i % 2 else 0)) for i in range(101)]
        for cls, points, expected in ((TERTIARY, None, 3), (TERTIARY, zigzag, 0), (TRUNK, zigzag, 2)):
            self.assertEqual(self.zone_of(cls=cls, points=points, name="Đường Liên Xã" if cls == TERTIARY else "Quốc lộ 14"), [expected])

    def test_around_the_two_big_cities_the_signs_say_town_more_often(self):
        hanoi = int(round((2100000 - LAT) * kinds.M))
        for north, expected in ((0, 0), (FAR, 3)):
            self.assertEqual(self.zone_of(north=north, cls=TERTIARY, name="Đường Liên Xã"), [expected], north)
        self.assertGreater(kinds.place_score(LAND, NO_HOUSES, (2100000, 10580000)), kinds.place_score(LAND, NO_HOUSES, at(0, hanoi)) + 0.5)

    def test_the_likelier_number_is_the_one_of_outside(self):
        self.assertEqual([kinds.law_kmh(vehicle, way, 3) for vehicle in ("car", "motorbike") for way in (0, 1, 2, 3)], [80, 80, 90, 90, 60, 60, 70, 70])
        self.assertEqual([kinds.law_kmh(vehicle, way, 0) for vehicle in ("car", "motorbike") for way in (0, 1, 2, 3)], [50, 50, 60, 60] * 2)

    def test_the_middle_of_a_small_town_is_never_outside(self):
        # The map knows hardly a house there, but it knows the town.
        for cls, expected in ((TRUNK, 2), (TERTIARY, 3)):
            area = Map()
            area.country.places.append(at(6000, FAR + 200) + (base.PLACES["town"], "Kiến Đức"))
            area.country.places.append(at(12000, FAR + 200) + (base.PLACES["hamlet"], "Xóm Bến"))
            road = area.road(line(0, 16000, north=FAR), cls=cls, name="Quốc lộ 14")
            area.work()
            pieces = kinds.pieces_of(road)
            self.assertEqual([piece[3] for piece in pieces], [expected, 0, expected])
            self.assertLess(abs(pieces[1][0] - 4800), 200)
            self.assertLess(abs(pieces[1][1] - 7200), 200)

    def test_a_numbered_quarter_belongs_to_a_town(self):
        for name, expected in (("Tổ dân phố 4B", [2, 0, 2]), ("Khối 10", [2, 0, 2]), ("Thôn 13", [2])):
            area = Map()
            area.country.places.append(at(6000, 50) + (base.PLACES["quarter"], name))
            road = area.road(line(0, 12000), cls=TRUNK, name="Quốc lộ 14")
            area.work()
            self.assertEqual([piece[3] for piece in kinds.pieces_of(road)], expected)

    def test_a_long_bridge_is_not_outside(self):
        # On one for both directions the number of outside is the better guess, but it is never certain.
        for lanes, expected in ((3, 0), (0, 3)):
            area = Map()
            more = dict(cls=TRUNK, oneway=1 if lanes else 0, lanes=lanes)
            road = area.road(line(0, 5000, north=FAR), name="Quốc lộ 10", **more)
            bridge = area.road(line(5000, 7000, north=FAR), name="Cầu Tân Đệ", flags=base.F_BRIDGE, **more)
            area.work()
            way = 2 if lanes else 0
            self.assertEqual((area.kinds_of(road), area.kinds_of(bridge)), ([(way, 2)], [(way, expected)]))

    def test_a_national_road_with_the_name_of_a_street_is_not_outside_for_certain(self):
        for name, expected in (("Đường Nguyễn Tất Thành", 3), ("Lê Lợi", 3), ("Đường 30 Tháng 4", 3), ("Quốc lộ 14", 2), ("", 2),
                               ("Đường tránh Buôn Hồ", 2), ("Đường Quản Lộ – Phụng Hiệp", 2), ("Đèo Phượng Hoàng", 2),
                               ("Đường tỉnh 830", 2), ("Đường Hồ Chí Minh", 2)):
            area = Map()
            road = area.road(line(0, 5000), cls=TRUNK, name=name)
            area.work()
            self.assertEqual((name, area.kinds_of(road)), (name, [(0, expected)]))

    def test_where_nobody_can_tell_the_zone_stays_open(self):
        # A small road with houses along it: posted ones say 50 about as often as 60 and 80.
        area = Map()
        area.rows.append((at(-1000, FAR - 1000), at(6000, FAR + 1000)))
        road = area.road(line(0, 5000, north=FAR), cls=TERTIARY, name="Đường Liên Xã")
        area.work()
        self.assertEqual(area.kinds_of(road), [(0, 0)])


class ARoadThatBeginsAsAStreet(unittest.TestCase):

    def test_a_residential_piece_does_not_make_a_town_of_the_road_behind_it(self):
        area = Map()
        street = area.road(line(-300, 0, north=FAR), cls=RESIDENTIAL, name="Quốc lộ 18")
        road = area.road(line(0, 6000, north=FAR), cls=TRUNK, name="Quốc lộ 18")
        area.work()
        self.assertEqual([run[2] for run in street.zones], [1])
        self.assertTrue(all(run[2] >= 2 for run in road.zones), road.zones)


class BothSidesOfARoad(unittest.TestCase):

    def sides(self, town, name="Võ Văn Kiệt", second="Võ Văn Kiệt", ends=8000, flags=0):
        """The two sides of a road of eight kilometres. Houses stand only beside the northern one, and that one is drawn up to ends."""
        area = Map()
        if town:
            area.towns.append((at(town[0], FAR + 15), at(town[1], FAR + 1500)))
        south = area.road(line(0, 8000, north=FAR), oneway=1, lanes=2, name=name, ref="QL80")
        north = area.road(line(ends, 0, north=FAR + 30), oneway=1, lanes=2, flags=flags, name=second, ref="QL80" if second == name else "")
        area.work()
        return south, north

    def test_one_side_is_not_outside_where_the_other_one_is_not(self):
        south, north = self.sides((0, 8000))
        self.assertEqual([run[2] for run in north.zones], [1])
        self.assertEqual([run[2] for run in south.zones], [0])
        for road in self.sides(None):
            self.assertTrue(all(run[2] >= 2 for run in road.zones), road.zones)

    def test_only_where_the_other_one_is_not(self):
        south, north = self.sides((-1000, 4000))
        self.assertEqual([run[2] >= 2 for run in south.zones], [False, True])
        border = [run[0] for run in south.zones if run[2] >= 2][0]
        self.assertAlmostEqual(border, 8000 - [run[1] for run in north.zones if run[2] >= 2][-1], delta=110)

    def test_what_is_left_outside_has_to_last(self):
        # Where the other side is not drawn nobody contradicts, but nobody wants to see the higher number for 500 m only.
        for ends, expected in ((7500, [False]), (6000, [False, True])):
            south, north = self.sides((0, 8000), ends=ends)
            self.assertEqual([run[2] >= 2 for run in south.zones], expected, ends)

    def test_a_road_of_another_name_is_no_side_of_it(self):
        south, north = self.sides((0, 8000), second="Phạm Hùng")
        self.assertTrue(all(run[2] >= 2 for run in south.zones), south.zones)

    def test_an_expressway_on_the_other_side_says_nothing(self):
        south, north = self.sides((0, 8000), flags=base.F_EXPRESSWAY)
        self.assertEqual(north.zones, [])
        self.assertTrue(all(run[2] >= 2 for run in south.zones), south.zones)


class SignsOfTheSameRoad(unittest.TestCase):

    def kind(self, posted, town=True, first=0, metres=2000, other=0, name="Nguyễn Văn Linh", lanes=2, own=0, north=FAR, reported=()):
        """The kind of a kilometre without a sign on a road whose signs stand from first on."""
        area = Map()
        area.reported = reported
        if town:
            area.town(-1000, 20000, -1500, FAR + 1500)
        more = dict(oneway=1 if lanes else 0, lanes=lanes)
        road = area.road(line(0, 1000, north=north), name="Nguyễn Văn Linh", speed=own, **more)
        area.road(line(1000 + first, 1000 + first + metres, north=north), name=name, speed=posted, **more)
        if other:
            area.road(line(1000 + first + metres, 2000 + first + metres, north=north), name=name, speed=other, **more)
        area.work()
        return area.kinds_of(road)

    def test_the_rest_of_the_road_says_the_better_number(self):
        for posted, town, expected in ((80, True, (2, 3)), (70, True, (2, 3)), (60, True, (2, 1)), (50, True, (1, 0)), (40, True, (1, 0)),
                                       (60, False, (2, 0)), (50, False, (1, 0)), (80, False, (2, 3))):
            self.assertEqual(self.kind(posted, town), [expected], (posted, town))

    def test_only_signs_that_are_near_many_and_of_one_mind(self):
        self.assertEqual(self.kind(50, first=3000), [(2, 1)])
        self.assertEqual(self.kind(50, metres=800), [(2, 1)])
        self.assertEqual(self.kind(50, other=60), [(2, 1)])
        self.assertEqual(self.kind(50, name="Nguyễn Hữu Thọ"), [(2, 1)])

    def test_on_a_two_way_road_only_the_lower_number(self):
        self.assertEqual(self.kind(50, False, lanes=0), [(0, 0)])
        self.assertEqual(self.kind(80, True, lanes=0), [(0, 1)])

    def test_around_the_city_the_sign_for_the_cars_is_none_for_the_motorbikes(self):
        # They have a lane and a number of their own there, and the map only has the one of the cars.
        for posted, expected in ((80, (2, 1)), (60, (2, 1)), (50, (1, 0))):
            self.assertEqual(self.kind(posted, north=0), [expected], posted)

    def test_a_road_that_has_got_a_median_does_not_keep_the_signs_of_the_narrow_one(self):
        for median, name, expected in ((1, "Nguyễn Văn Linh", (2, 1)), (0, "Nguyễn Văn Linh", (1, 0)), (1, "Nguyễn Hữu Thọ", (1, 0))):
            reported = [kinds.Reported(name, at(0, FAR), at(3000, FAR), 0.0, median)]
            self.assertEqual(self.kind(50, reported=reported), [expected], (median, name))

    def test_a_posted_road_keeps_the_kind_by_the_law(self):
        # Or nobody could see any more how good the law is.
        self.assertEqual(self.kind(50, own=50), [(2, 1)])


class AlongTheRoad(unittest.TestCase):
    """The zone of a place is that of the road around it: a rider sees no number that comes and goes."""

    def test_a_village_has_to_last_to_count(self):
        for stretches, expected in ((9, [2]), (15, [2, 1, 2])):
            scores = [-1.0] * 20 + [1.0] * stretches + [-1.0] * 20
            self.assertEqual([run[1] for run in kinds.segments([100.0] * len(scores), scores)], expected, stretches)

    def test_the_score_of_a_place_is_the_mean_of_the_kilometre_and_a_half_around(self):
        around = kinds.means_around([100.0] * 30, [0.0] * 15 + [15.0] + [0.0] * 14, kinds.SCORE_REACH)
        self.assertEqual([round(value, 6) for value in around], [0.0] * 8 + [1.0] * 15 + [0.0] * 7)
        self.assertEqual(kinds.means_around([300.0, 100.0], [1.0, 5.0], 1), [2.0, 2.0])

    def test_a_group_of_houses_every_few_hundred_metres_makes_a_road_through_houses(self):
        parts = [kinds.Stretch(100.0, 6.0 if i % 6 == 3 else -1.0, 0.0, kinds.OUTSIDE_FROM, False, True, 0.0) for i in range(60)]
        self.assertEqual([run[1] for run in kinds.zones_along(parts)], [kinds.LIKELY_BUILT_UP])


class WhatIsInTheFile(unittest.TestCase):

    def test_posted_roads_expressways_and_quiet_streets_stay_out(self):
        area = Map()
        area.town(-1000, 4000)
        area.road(line(0, 3000), speed=60, name="Có Biển")
        area.road(line(0, 3000, north=300), flags=base.F_EXPRESSWAY, name="Cao Tốc")
        area.road(line(0, 3000, north=600), cls=RESIDENTIAL, name="Hẻm 1")
        self.assertEqual(area.work(), [])

    def test_a_short_gap_between_two_equal_signs_belongs_to_the_signs(self):
        for second, expected in ((60, []), (50, [(PRIMARY, 0, 1)])):
            area = Map()
            area.town(-1000, 4000)
            area.road(line(0, 1000), speed=60, name="Quang Trung")
            area.road(line(1000, 1100), name="Quang Trung")
            area.road(line(1100, 2100), speed=second, name="Quang Trung")
            self.assertEqual([item[:3] for item in area.work()], expected)

    def test_a_one_way_road_runs_the_way_he_may_go(self):
        # The two way piece is drawn the other way round, so the street is followed from the far end of the one way piece.
        area = Map()
        area.town(-1000, 4000)
        area.road(line(1000, 0), name="Võ Nguyên Giáp")
        area.road(line(1000, 2000), oneway=1, lanes=2, name="Võ Nguyên Giáp")
        lines = [points for _, way, _, points in area.work() if way == 2]
        self.assertEqual([(points[0], points[-1]) for points in lines], [(at(1000, 0), at(2000, 0))])

    def test_a_number_that_no_sign_has_counts_as_none(self):
        for speed, expected in ((87, [(PRIMARY, 2, 1)]), (85, [])):
            area = Map()
            area.town(-1000, 4000)
            area.road(line(0, 3000), oneway=1, lanes=2, speed=speed, name="Giải Phóng")
            self.assertEqual([item[:3] for item in area.work()], expected)

    def test_a_road_of_which_nothing_is_known_needs_no_line(self):
        # But beside a road with another number it does, or it would get that one.
        for north, expected in ((3000, [(PRIMARY, 2, 0)]), (-25, [(PRIMARY, 2, 0), (TERTIARY, 0, 0)])):
            area = Map()
            area.road(line(0, 3000), oneway=1, lanes=2, name="Đại Lộ", flags=0)
            area.road(line(0, 3000, north=north), cls=TERTIARY, name="Đường Liên Xã")
            lines = sorted(item[:3] for item in area.work())
            self.assertEqual([(cls, way, 0) for cls, way, _ in lines], expected)

    def test_a_small_street_has_a_line_only_where_it_would_get_the_number_of_the_road_beside(self):
        for lanes, expected in ((2, [(PRIMARY, 2, 1), (RESIDENTIAL, 0, 1)]), (1, [(PRIMARY, 1, 1)])):
            area = Map()
            area.town(-1000, 4000)
            area.road(line(0, 3000), oneway=1, lanes=lanes, name="Võ Văn Kiệt")
            area.road(line(0, 3000, north=-25), cls=RESIDENTIAL, name="Song Hành", flags=base.F_BESIDE)
            self.assertEqual(sorted(item[:3] for item in area.work()), expected)


    def test_a_road_that_is_likely_outside_has_a_line(self):
        area = Map()
        area.road(line(0, 5000, north=FAR), cls=TERTIARY, name="Đường Liên Xã")
        area.road(line(0, 5000, north=FAR - 25), cls=RESIDENTIAL, name="Song Hành", flags=base.F_BESIDE)
        self.assertEqual(sorted(item[:3] for item in area.work()), [(TERTIARY, 0, 3), (RESIDENTIAL, 0, 1)])


class Reading(unittest.TestCase):

    def test_the_houses_belong_to_the_road_in_front_of_them(self):
        shape, dot = pack.polyline_encode([at(0, 0), at(100, 0)]), pack.polyline_encode([at(0, 0)])
        country = kinds.read_base(["B 1 1 0 0 0 0 0 %s\tMột\t\t%s\n" % (shape, LAND), "U abcd\n", "K 2 1\t\n",
                                   "B 2 1 0 0 0 0 0 %s\tHai\t\t%s\n" % (dot, LAND), "U efgh\n",
                                   "B 3 1 0 0 0 0 0 %s\tBa\t\t%s\n" % (shape, LAND), "N %d %d 2\tCủ Chi\n" % at(0, 0)])
        self.assertEqual([(road.name, road.roofs) for road in country.roads], [("Một", "abcd"), ("Ba", "")])
        self.assertEqual(len(country.places), 1)


class BuiltUpLand(unittest.TestCase):
    """The cells where a street without a line has the number of a town for certain."""

    def area(self):
        area = Map()
        area.ground = "@"
        area.town(-1500, 1500)
        for north in range(-3000, 3001, 500):
            area.road(line(-3000, 3000, north=north), cls=TERTIARY, name="Phố %d" % north)
        return area

    def cells(self, area):
        area.work()
        return kinds.built_up_cells(area.country.roads, kinds.Centres(area.country.places))

    def test_the_middle_of_a_town_is_built_up_and_the_fields_are_not(self):
        cells = self.cells(self.area())
        for east, north, expected in ((0, 0, True), (100, 260, True), (-900, 900, True), (2500, 0, False), (0, 2500, False), (-2800, -2800, False)):
            self.assertEqual(kinds.town_cell(at(east, north)) in cells, expected, (east, north))

    def test_a_village_is_left_to_its_signs(self):
        area = self.area()
        area.lived_in = TOWN[:10] + "A" + TOWN[11:]
        area.ground = "A"
        self.assertEqual(self.cells(area), set())
        # The middle of a town that has become a commune is one all the same.
        area.country.places.append(at(0, 0) + (base.PLACES["town"], "Củ Chi"))
        self.assertIn(kinds.town_cell(at(0, 0)), self.cells(area))

    def test_a_ward_that_is_fields_still_is_left_to_its_signs(self):
        for houses, fields, expected in ((0, 90, False), (40, 90, True), (0, 30, True)):
            area = self.area()
            area.lived_in = TOWN[:8] + base.letter(houses) + base.letter(fields) + TOWN[10:]
            area.roofs = lambda road: NO_HOUSES * len(base.stretches(road.length, base.SAMPLE_M))
            self.assertEqual(kinds.town_cell(at(0, 0)) in self.cells(area), expected, (houses, fields))

    def test_a_ward_full_of_roofs_is_a_town_although_the_map_knows_none_of_its_streets(self):
        for ground, roofs, expected in (("@", 1300, True), ("@", 700, False), ("A", 1300, False)):
            area = self.area()
            area.towns, area.ground = [], ground
            area.roofs = lambda road, roofs=roofs: (base.letter(200) + base.letter(roofs) + base.letter(100) * 2) * len(base.stretches(road.length, base.SAMPLE_M))
            self.assertEqual(kinds.town_cell(at(0, 0)) in self.cells(area), expected, (ground, roofs))

    def test_a_road_close_beside_a_cell_counts_as_in_it(self):
        edge = at(0, 0)[0] // kinds.TOWN_CELL * kinds.TOWN_CELL
        for metres, expected in ((5, True), (25, True), (40, False)):
            road = kinds.Road(1, PRIMARY, 0, 0, 0, 0, 0, [(edge + int(metres / kinds.M), LON), (edge + int(metres / kinds.M), LON + 1000)], "", "")
            rows = set(row for row, _ in kinds.cells_along(road))
            self.assertEqual(edge // kinds.TOWN_CELL - 1 in rows, expected, metres)

    def test_an_expressway_without_a_number_takes_its_cells_away(self):
        for speed, expected in ((0, False), (80, True)):
            area = self.area()
            area.road(line(-3000, 3000, north=250), cls=0, oneway=1, lanes=2, speed=speed, flags=base.F_EXPRESSWAY)
            self.assertEqual(kinds.town_cell(at(0, 250)) in self.cells(area), expected, speed)

    def test_a_larger_road_of_which_nobody_knows_the_zone_gets_a_line_there(self):
        area = self.area()
        road = area.road(line(-3000, 3000, north=250), cls=TRUNK, ref="QL.22")
        area.work()
        road.zones = [(0.0, road.length, 0)]
        road.median = [(0.0, road.length, 0)]
        index = area.country.roads.index(road)
        cells = kinds.built_up_cells(area.country.roads, kinds.Centres(area.country.places))
        strokes = [[(i, False)] for i in range(len(area.country.roads))]
        self.assertNotIn(index, kinds.choose_roads(area.country.roads, strokes))
        self.assertIn(index, kinds.choose_roads(area.country.roads, strokes, cells))

    def test_the_rows_say_how_many_are_and_how_many_are_not(self):
        cells = {(5386, 10), (5386, 11), (5386, 14), (5390, 7)}
        self.assertEqual(kinds.town_lines(cells), ["T 200 5386 10 2 2 1\n", "T 200 5390 7 1\n"])
        text, count = kinds.file_text([], "2026-12-25T21:21:35Z", cells)
        self.assertEqual((count, text.split("\n")[-3:]), (0, ["T 200 5386 10 2 2 1", "T 200 5390 7 1", ""]))


class TheFile(unittest.TestCase):

    def roads(self):
        area = Map()
        area.town(-1000, 4000, -1500, 5000)
        for i in range(12):
            for start, end in ((0, 700), (700, 1500), (1500, 2500)):
                points = line(start, end, north=300 * i)
                if start == 700 and not i % 2:
                    points.reverse()         # nobody cares which way round a two way road is drawn
                area.road(points, cls=(PRIMARY, SECONDARY, TERTIARY)[i % 3], oneway=i % 2, lanes=i % 4, name="Phố %d" % i)
        return area

    def test_the_same_map_gives_the_same_file_in_whatever_order_it_comes(self):
        first = self.roads()
        text, count = kinds.file_text(first.work(), "2026-12-25T21:21:35Z")
        second = self.roads()
        random.Random(5).shuffle(second.country.roads)
        self.assertEqual((text, count), kinds.file_text(second.work(), "2026-12-25T21:21:35Z"))
        self.assertEqual(count, 12)

    def test_the_lines_are_sorted_and_hold_what_the_app_reads(self):
        text, count = kinds.file_text(self.roads().work(), "2026-12-25T21:21:35Z")
        lines = text.split("\n")
        self.assertEqual(lines[0], "WNROADS 1")
        self.assertIn("H roads %d" % count, lines)
        self.assertEqual(lines[-1], "")
        records = [item.split(" ", 8) for item in lines if item.startswith("R ")]
        self.assertEqual(len(records), count)
        order = []
        for _, way, zone, cls, south, west, north, east, shape in records:
            points = pack.polyline_decode(shape)
            self.assertEqual((int(south), int(north)), (min(p[0] for p in points), max(p[0] for p in points)))
            self.assertEqual((int(west), int(east)), (min(p[1] for p in points), max(p[1] for p in points)))
            self.assertIn(int(way), (0, 1, 2, 3, 10, 11, 12, 13))
            self.assertIn(int(zone), (0, 1, 2, 3))
            order.append((int(cls), points[0]))
        self.assertEqual(order, sorted(order))

    def test_a_line_is_simplified_to_a_few_metres(self):
        points = [at(x, 2 if x % 200 else 0) for x in range(0, 3000, 100)]
        self.assertEqual(kinds.simplify(points, 4.0), [points[0], points[-1]])
        bent = [at(0, 0), at(500, 30), at(1000, 0)]
        self.assertEqual(kinds.simplify(bent, 4.0), bent)

    def test_the_last_digit_does_not_choose_between_two_corners(self):
        # Both corners are equally far from the straight line. Whatever the computer, the first one stays.
        for shift in range(200):
            lat, lon = 1000000 + 7 * shift, 10600000 + 13 * shift
            points = [(lat, lon), (lat + 304, lon + 296), (lat + 604, lon + 596), (lat + 900, lon + 900)]
            self.assertEqual(kinds.simplify(points, 4.0), [points[0], points[1], points[3]])


if __name__ == "__main__":
    unittest.main()
