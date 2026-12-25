"""The cameras of the police: the table, its way into the pack, and the script
that makes the table of the project."""

import contextlib
import io
import math
import os
import sys
import time
import unittest

from pack_support import OsmXml, PackTestCase, builder, stamp

TABLE = builder.parse_args(["--out", "x"]).cameras     # of the project
sys.path.insert(0, os.path.dirname(TABLE))

import make_table                           # noqa: E402

HEADER = "kind\tlat\tlon\theading\tlimit\tsource\tname\tsince"
NAME = "Gi\u1ea3i Ph\u00f3ng - T\u01b0\u01a1ng Mai"
LAT, LON = 21.03, 105.85


def row(kind="trafficCamera", north=0.0, east=0.0, heading="", limit="",
        source="hanoi-1/1", name=NAME, since="2026-04-01"):
    """A line of the table, so many meters north and east of LAT, LON."""
    lat = LAT + math.degrees(north / builder.EARTH_RADIUS_M)
    lon = LON + math.degrees(east / builder.EARTH_RADIUS_M
                             / math.cos(math.radians(LAT)))
    return "\t".join([kind, "%.5f" % lat, "%.5f" % lon, str(heading),
                      str(limit), source, name, since])


class CameraTestCase(PackTestCase):

    def table(self, *rows):
        return self.write("cameras.tsv", "\n".join((HEADER,) + rows) + "\n")

    def map(self, *cameras):
        """A road and a railway crossing, and cameras (kind of the map, meters
        north of LAT, LON)."""
        osm = OsmXml()
        osm.node(1, 21.2, 105.85, {"railway": "level_crossing"})
        osm.road(2, [(21.0, 105.8), (21.1, 105.8)],
                 {"highway": "primary", "maxspeed": "60"})
        for number, (tags, north) in enumerate(cameras, 10):
            osm.node(number, LAT + math.degrees(
                north / builder.EARTH_RADIUS_M), LON, tags)
        return osm

    def build_with(self, rows, *arguments, **options):
        """Build the small map with these rows. Returns (code, text)."""
        osm = options.pop("osm", None) or self.map()
        return self.build(osm, "--cameras", self.table(*rows), *arguments,
                          **options)

    def cameras(self, name="new.wnpack"):
        return [line for line in self.lines(name, "P ") if "Camera" in line]


class IntoThePackTests(CameraTestCase):

    def test_every_column_that_the_app_can_use_gets_into_the_pack(self):
        code, text = self.build_with([
            row(),
            row("speedCamera", 500, limit=60, heading=0, source="ern-2/7a"),
            row("redLightCamera", 1000, since="2026"),
            row("averageSpeedCamera", 1500, limit=80, since="2025-11")])
        self.assertEqual(code, 0, text)
        self.assertEqual(self.lines("new.wnpack", "P "), [
            "P averageSpeedCamera 2104349 10585000 80 -1",
            "P levelCrossing 2120000 10585000 0 -1",
            "P redLightCamera 2103899 10585000 0 -1",
            "P speedCamera 2103450 10585000 60 -1 0",
            "P trafficCamera 2103000 10585000 0 -1"])
        self.assertEqual(self.lines("new.wnpack", "H points"), ["H points 5"])
        report = self.summary(text)["official_cameras"]
        self.assertEqual(report["rows"], 4)
        self.assertEqual(report["rows_by_list"], {"ern-2": 1, "hanoi-1": 3})
        self.assertEqual(report["written"], {
            "averageSpeedCamera": 1, "redLightCamera": 1, "speedCamera": 1,
            "trafficCamera": 1})
        self.assertEqual(report["written_with_limit"], 2)
        self.assertEqual(report["written_with_heading"], 1)
        self.assertEqual(self.summary(text)["pack"]["points_by_kind"], {
            "averageSpeedCamera": 1, "levelCrossing": 1, "redLightCamera": 1,
            "speedCamera": 1, "trafficCamera": 1})

    def test_nothing_else_in_the_pack_changes(self):
        now = stamp()       # one for both, it is a line of the pack
        self.build(self.map(), out="without.wnpack", timestamp=now)
        self.build_with([row(), row(north=500, source="hanoi-1/2")],
                        timestamp=now)
        without = self.read("without.wnpack").decode("utf-8").splitlines()
        complete = self.read("new.wnpack").decode("utf-8").splitlines()
        self.assertEqual([line for line in complete if line not in without], [
            without[4] + builder.CAMERA_CREDIT, "H points 3",
            "P trafficCamera 2103000 10585000 0 -1",
            "P trafficCamera 2103450 10585000 0 -1"])
        self.assertEqual([line for line in without if line not in complete],
                         [without[4], "H points 1"])

    def test_the_credit_names_who_publishes_the_places(self):
        self.build_with([row()])
        credit = self.lines("new.wnpack", "H attribution ")
        self.assertEqual(credit, ["H attribution " + builder.ATTRIBUTION
                                  + builder.CAMERA_CREDIT])
        self.assertIn("c\u00f4ng an", credit[0])
        self.assertNotIn("\u2014", credit[0])
        # The app looks for the header in the first 4096 bytes.
        self.assertLess(len(credit[0].encode("utf-8")), 1000)
        self.build(self.map(), "--no-cameras")
        self.assertEqual(self.lines("new.wnpack", "H attribution "),
                         ["H attribution " + builder.ATTRIBUTION])

    def test_a_camera_that_the_map_has_stays_alone(self):
        speed = {"highway": "speed_camera", "maxspeed": "50"}
        code, text = self.build_with(
            [row(north=39, source="hanoi-1/1"),
             row(north=-39, source="hanoi-1/2"),
             row(north=42, source="hanoi-1/3")],
            osm=self.map((speed, 0)))
        self.assertEqual(code, 0, text)
        self.assertEqual(self.cameras(), [
            "P speedCamera 2103000 10585000 50 -1",
            "P trafficCamera 2103038 10585000 0 -1"])
        self.assertEqual(
            self.summary(text)["official_cameras"]
            ["left_out_near_a_camera_of_openstreetmap"],
            ["hanoi-1/1, trafficCamera, 39 m from a speedCamera",
             "hanoi-1/2, trafficCamera, 39 m from a speedCamera"])

    def test_both_points_of_a_wide_junction_are_kept(self):
        code, text = self.build_with([row(), row(north=35)])
        self.assertEqual(code, 0, text)
        self.assertEqual(self.cameras(), [
            "P trafficCamera 2103000 10585000 0 -1",
            "P trafficCamera 2103031 10585000 0 -1"])

    def test_a_plain_camera_gives_way_to_one_that_says_more(self):
        code, text = self.build_with([
            row("redLightCamera", 0, source="gialai-1/3"),
            row("trafficCamera", 30, source="gialai-2/3"),
            row("speedCamera", 35, limit=50, source="gialai-3/3"),
            # Another direction than the one that the speed camera watches.
            row("speedCamera", 1000, heading=90, source="gialai-3/4"),
            row("trafficCamera", 1010, heading=270, source="gialai-2/4"),
            row("trafficCamera", 1020, heading=100, source="gialai-2/5"),
            row("trafficCamera", 1030, source="gialai-2/6")])
        self.assertEqual(code, 0, text)
        self.assertEqual(self.cameras(), [
            "P redLightCamera 2103000 10585000 0 -1",
            "P speedCamera 2103031 10585000 50 -1",
            "P speedCamera 2103899 10585000 0 -1 90",
            "P trafficCamera 2103908 10585000 0 -1 270",
            "P trafficCamera 2103926 10585000 0 -1"])
        self.assertEqual(
            self.summary(text)["official_cameras"]
            ["left_out_near_a_more_precise_line"],
            ["gialai-2/3 stands at the redLightCamera of gialai-1/3",
             "gialai-2/5 stands at the speedCamera of gialai-3/4"])

    def test_one_place_in_two_lists_is_one_point(self):
        code, text = self.build_with([row(), row(source="hanoi-2/35")])
        self.assertEqual(code, 0, text)
        self.assertEqual(self.cameras(),
                         ["P trafficCamera 2103000 10585000 0 -1"])
        self.assertEqual(self.summary(text)["official_cameras"]
                         ["exact_duplicates_removed"], 1)

    def test_the_answers_of_the_servers_get_the_same_cameras(self):
        osm = self.map(({"highway": "speed_camera"}, 0))
        rows = [row(north=20), row(north=200, source="hanoi-1/2")]
        now = stamp()
        self.build_with(rows, osm=osm, timestamp=now)
        cache = self.fill_cache(osm, now)
        code, text = self.run_builder(
            "--offline", "--cache", cache, "--date", "2026-12-24",
            "--out", self.path("servers.wnpack"),
            "--cameras", self.table(*rows))
        self.assertEqual(code, 0, text)
        self.assertEqual(self.cameras("servers.wnpack"), self.cameras())
        self.assertEqual(len(self.cameras()), 2)


class WhatStopsTheBuildTests(CameraTestCase):

    def refuse(self, table, *wanted, code=2, arguments=()):
        """The build ends with this code and these texts, writes nothing."""
        self.write("new.wnpack", "the old pack")
        got, text = self.build(self.map(), "--cameras", table, *arguments)
        self.assertEqual(got, code, text)
        for part in wanted:
            self.assertIn(part, text)
        self.assertEqual(self.read("new.wnpack"), b"the old pack")

    def test_every_wrong_line_is_named(self):
        good = row()
        next_year = str(time.gmtime().tm_year + 1)
        wrong = [
            (good.replace("trafficCamera", "TrafficCamera"), "kind"),
            (good.replace("trafficCamera", "stopSign"), "kind"),
            (good.replace("\t21.03000", "\t21,03000"), "position"),
            (good.replace("\t21.03000", "\t21.03"), "position"),
            (good.replace("\t21.03000", "\t-21.03000"), "position"),
            (good.replace("\t21.03000", "\t"), "position"),
            (good.replace("\t21.03000\t105.85000", "\t105.85000\t21.03000"),
             "not in Vietnam"),
            (good.replace("\t105.85000", "\t150.85000"), "not in Vietnam"),
            (row(heading=360), "heading"),
            (row(heading="-1"), "heading"),
            (row(heading="N"), "heading"),
            (row(heading="090"), "heading"),
            (row(limit=0), "limit"),
            (row(limit=62), "limit"),
            (row(limit=125), "limit"),
            (row(limit="50 km/h"), "limit"),
            (row(source=""), "source"),
            (row(source="hanoi-1"), "source"),
            (row(source="Hanoi 1/2"), "source"),
            (row(name=""), "name"),
            (row(name=NAME + " "), "spaces"),
            (row(name="A \u2014 B"), "character"),
            (row(since=""), "since"),
            (row(since="01/04/2026"), "since"),
            (row(since="2026-02-30"), "since"),
            (row(since=next_year), "since"),
            (row(since=next_year + "-01-01"), "since"),
            (good.replace("\t", " "), "1 fields, 8 are needed"),
            (good + "\t", "9 fields, 8 are needed"),
            (good.rsplit("\t", 1)[0], "7 fields, 8 are needed"),
        ]
        for line, part in wrong:
            with self.subTest(line):
                self.refuse(self.table(row(north=500), line), "line 3: ", part,
                            "1 wrong lines")
        # All of them at once: every line is there with its number.
        self.refuse(self.table(*[line for line, _ in wrong[:15]]),
                    *["CAMERA TABLE: line %d: " % number
                      for number in range(2, 17)])

    def test_the_same_line_twice(self):
        self.refuse(self.table(row(), row(north=500), row()),
                    "line 4: the same camera as in line 2")

    def test_other_columns(self):
        self.refuse(self.write("cameras.tsv", "\n".join([
            HEADER.replace("lat\tlon", "lon\tlat"), row()])),
            "line 1: the columns must be kind lat lon")

    def test_a_table_without_cameras(self):
        self.refuse(self.table(), "it holds no camera")
        self.refuse(self.write("cameras.tsv", ""), "it holds no camera")

    def test_a_table_that_is_missing_or_no_text(self):
        self.refuse(self.path("nothing.tsv"), "cannot be read", "--no-cameras")
        self.refuse(self.write("cameras.tsv", b"\xff\xfe\x00k"),
                    "cannot be read")

    def test_what_an_editor_leaves_behind_does_no_harm(self):
        text = "\r\n".join(["# a remark", "", HEADER, row(), "", "#" + row(
            north=500), row(north=900, source="hanoi-1/2"), ""])
        self.write("cameras.tsv", b"\xef\xbb\xbf" + text.encode("utf-8"))
        code, text = self.build(self.map(), "--cameras",
                                self.path("cameras.tsv"))
        self.assertEqual(code, 0, text)
        self.assertEqual(self.cameras(), [
            "P trafficCamera 2103000 10585000 0 -1",
            "P trafficCamera 2103809 10585000 0 -1"])

    def test_the_comparison_misses_the_cameras(self):
        rows = [row(north=100 * number, source="hanoi-1/%d" % number)
                for number in range(60)]
        code, text = self.build_with(rows, out="old.wnpack")
        self.assertEqual(code, 0, text)
        old = self.path("old.wnpack")
        self.write("new.wnpack", "the old pack")
        code, text = self.build(self.map(), "--no-cameras",
                                "--compare-with", old)
        self.assertEqual(code, 4, text)
        self.assertIn("trafficCamera", text)
        self.assertEqual(self.read("new.wnpack"), b"the old pack")
        # Half of the table is as wrong as none of it.
        self.refuse(self.table(*rows[:30]), "trafficCamera", code=4,
                    arguments=("--compare-with", old))
        code, text = self.build_with(rows, "--compare-with", old)
        self.assertEqual(code, 0, text)

    def test_the_cameras_do_not_hide_an_empty_map(self):
        osm = OsmXml()
        osm.road(2, [(21.0, 105.8), (21.1, 105.8)],
                 {"highway": "primary", "maxspeed": "60"})
        without, _ = self.build(osm)
        complete, _ = self.build_with([row()], osm=osm)
        self.assertNotEqual(without, 0)
        self.assertEqual(complete, without)

    def test_the_table_is_not_needed_for_the_roads_alone(self):
        code, text = self.build(self.map(), "--only", "ways", "--cameras",
                                self.path("nothing.tsv"))
        self.assertEqual(code, 0, text)
        self.assertEqual(self.lines("new.wnpack", "P "), [])
        self.assertIsNone(self.summary(text)["official_cameras"])
        self.assertEqual(self.lines("new.wnpack", "H attribution "),
                         ["H attribution " + builder.ATTRIBUTION])

    def test_the_self_check_knows_the_watched_direction(self):
        self.build_with([row(heading=107)])
        good = self.read("new.wnpack").decode("utf-8")
        self.assertEqual(builder.self_check(good.encode("utf-8"), 2, 1), [])
        camera = "P trafficCamera 2103000 10585000 0 -1"
        crossing = "P levelCrossing 2120000 10585000 0 -1"
        self.assertIn(camera + " 107\n", good)
        for old, new in [(camera + " 107", camera + " 360"),
                         (camera + " 107", camera + " -1"),
                         (camera + " 107", camera + " 107 0"),
                         (crossing, crossing + " 107")]:
            with self.subTest(new):
                self.assertIn(old, good)
                self.assertNotEqual(builder.self_check(
                    good.replace(old, new).encode("utf-8"), 2, 1), [])


class ProjectTableTests(CameraTestCase):
    """The table that is in the project, whatever it holds."""

    def test_it_is_the_default_and_without_a_wrong_line(self):
        self.assertEqual(TABLE, os.path.join(
            os.path.dirname(os.path.abspath(builder.__file__)),
            "cameras", "vn_official.tsv"))
        rows = builder.read_camera_table(TABLE)
        # The two lists of Hanoi alone have more than 400 places.
        self.assertGreater(len(rows), 400)

    def test_every_list_has_its_source(self):
        used = set(row[5].split("/")[0]
                   for row in builder.read_camera_table(TABLE))
        used.discard(make_table.OWN_LIST)
        sources, _ = make_table.read_rows(
            os.path.join(os.path.dirname(TABLE), make_table.SOURCES),
            make_table.SOURCE_COLUMNS)
        self.assertEqual(sorted(source["key"] for source in sources),
                         sorted(set(source["key"] for source in sources)))
        self.assertLessEqual(used, set(source["key"] for source in sources))
        for source in sources:
            with self.subTest(source["key"]):
                self.assertTrue(source["province"])
                self.assertTrue(source["authority"])
                self.assertTrue(source["address"].startswith("https://")
                                or source["address"].startswith("http://"))
                self.assertRegex(source["date"], r"^20\d\d(-\d\d(-\d\d)?)?$")

    def test_the_example_in_the_readme_is_a_correct_line(self):
        with open(os.path.join(os.path.dirname(TABLE), "README.md"),
                  encoding="utf-8") as handle:
            blocks = handle.read().split("```")[1::2]
        example = [block for block in blocks if "\t" in block]
        self.assertEqual(len(example), 1)
        rows = builder.read_camera_table(
            self.write("cameras.tsv", example[0].strip() + "\n"))
        self.assertEqual([row[5] for row in rows], [make_table.OWN_LIST + "/1"])

    def test_it_goes_into_a_pack(self):
        code, text = self.build(self.map(), "--cameras", TABLE)
        self.assertEqual(code, 0, text)
        report = self.summary(text)["official_cameras"]
        left_out = (len(report["left_out_near_a_camera_of_openstreetmap"])
                    + len(report["left_out_near_a_more_precise_line"])
                    + report["exact_duplicates_removed"])
        self.assertEqual(sum(report["written"].values()) + left_out,
                         report["rows"])
        self.assertEqual(len(self.cameras()), sum(report["written"].values()))


class MakeTableTests(CameraTestCase):

    PLACED = ("kind\tlat\tlon\theading\tlimit\tsource\tname\tquality\tnote")
    LISTS = ("key\tprovince\tauthority\tdate\turl\tplaces\n"
             "hcm-1\tTP.HCM\tPC08\t2025-11-20\thttps://example.org/1\t28\n"
             "hcm-2\tTP.HCM\tPC08\t2025\thttps://example.org/2\t3\n"
             "hue-1\tHu\u1ebf\tPC08\t2025-02-01\thttps://example.org/3\t9\n")

    def setUp(self):
        super().setUp()
        self.lists = self.write("lists.tsv", self.LISTS)

    def make(self, *arguments):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = make_table.main(["--folder", self.folder, *arguments])
        return code, output.getvalue()

    def placed(self, name, *rows):
        """A table as the colleagues write it, with quality and note."""
        return self.write(name, "\n".join([self.PLACED] + [
            line.rsplit("\t", 1)[0] + "\tjunction\t2 nodes"
            for line in rows]) + "\n")

    def own(self):
        return self.read(make_table.TABLE).decode("utf-8").splitlines()

    def test_a_table_and_its_sources(self):
        code, text = self.make("--sources", self.lists, self.placed(
            "a.tsv", row(source="hcm-1/10"), row(source="hcm-2/1"),
            row(source="hcm-1/9", heading=107, limit=60)))
        self.assertEqual(code, 0, text)
        self.assertEqual(self.own(), [
            HEADER, row(source="hcm-1/9", heading=107, limit=60,
                        since="2025-11-20"),
            row(source="hcm-1/10", since="2025-11-20"),
            row(source="hcm-2/1", since="2025")])
        self.assertEqual(
            self.read(make_table.SOURCES).decode("utf-8").splitlines(),
            ["key\tprovince\tauthority\tdate\taddress",
             "hcm-1\tTP.HCM\tPC08\t2025-11-20\thttps://example.org/1",
             "hcm-2\tTP.HCM\tPC08\t2025\thttps://example.org/2"])
        self.assertIn("2 lists, 3 trafficCamera", text)
        # The builder takes it as it is.
        code, text = self.build(self.map(), "--cameras",
                                self.path(make_table.TABLE))
        self.assertEqual(code, 0, text)

    def test_a_new_table_replaces_its_lists_and_leaves_the_others(self):
        self.make("--sources", self.lists, self.placed(
            "a.tsv", row(source="hcm-1/1"), row(source="hcm-1/2"),
            row(source="hue-1/1")))
        # The source is in the project by now, and since may be given.
        code, text = self.make(self.write("b.tsv", "\n".join(
            [HEADER, row(source="hcm-1/2", north=20, since="2026-01-02")])))
        self.assertEqual(code, 0, text)
        self.assertEqual(self.own(), [
            HEADER, row(source="hcm-1/2", north=20, since="2026-01-02"),
            row(source="hue-1/1", since="2025-02-01")])
        self.assertIn("In no new table, left as they were: hue-1\n", text)

    def test_what_was_switched_off_by_hand_stays_off(self):
        table = self.placed("a.tsv", row(source="hcm-1/1"),
                            row(source="hcm-1/2"))
        self.make("--sources", self.lists, table)
        lines = self.own()
        self.write(make_table.TABLE, "\n".join(
            ["# my remark", lines[0], "# " + lines[1], lines[2]]))
        for arguments in ((), (table,)):
            code, text = self.make(*arguments)
            self.assertEqual(code, 0, text)
            self.assertEqual(self.own(), ["# my remark", lines[0],
                                          "#" + lines[1], lines[2]])
        self.assertIn("1 lists, 1 trafficCamera", text)
        # Also when the new table has it a little beside the old place. The
        # other side of a wide junction is a point of its own.
        code, text = self.make(self.placed(
            "b.tsv", row("redLightCamera", north=30, source="hcm-1/1"),
            row(north=60, source="hcm-1/1"), row(source="hcm-1/2")))
        self.assertEqual(code, 0, text)
        self.assertEqual(self.own(), [
            "# my remark", lines[0], "#" + lines[1],
            row(north=60, source="hcm-1/1", since="2025-11-20"), lines[2]])

    def test_a_camera_that_the_owner_adds_by_hand(self):
        self.make("--sources", self.lists,
                  self.placed("a.tsv", row(source="hcm-1/1")))
        own = row(source="rieng/1", north=300, since="2026-12-24")
        self.write(make_table.TABLE, "\n".join(self.own() + [own, ""]))
        code, text = self.make()
        self.assertEqual(code, 0, text)
        self.assertEqual(self.own()[2:], [own])
        self.write(make_table.TABLE, "\n".join(
            self.own()[:2] + [row(source="rieng/1", since="")]))
        code, text = self.make()
        self.assertEqual(code, 1)
        self.assertIn("rieng/1: since is empty is not a date", text)

    def test_nothing_is_written_when_something_is_wrong(self):
        self.make("--sources", self.lists,
                  self.placed("a.tsv", row(source="hcm-1/1")))
        before = self.own()
        for number, (line, part) in enumerate([
                (row(source="saigon-1/1"), "no source is known"),
                (row(source="hcm-1/1", limit=7), "limit 7"),
                (row(source="hcm-1/1", name=""), "name is empty")]):
            with self.subTest(part):
                code, text = self.make(self.placed("%d.tsv" % number, line))
                self.assertEqual(code, 1)
                self.assertIn("NOTHING WRITTEN", text)
                self.assertIn(part, text)
                self.assertEqual(self.own(), before)
        code, text = self.make(self.write("c.tsv", "kind\tlat\n"))
        self.assertEqual(code, 1)
        self.assertIn("has no column lon", text)

    def test_a_kind_that_does_not_fit_the_words_of_the_list(self):
        speed = "\u0110o t\u1ed1c \u0111\u1ed9: Km 16+800"
        code, text = self.make("--sources", self.lists, self.placed(
            "a.tsv", row(source="hcm-1/1", name=speed),
            row("speedCamera", source="hcm-1/2", name=speed),
            row(source="hcm-1/3", name="A - B (red light, lane)"),
            row(source="hcm-1/4", name="Km 9 (camera \u0111\u00e8n \u0111"
                                       "\u1ecf)"),
            row("redLightCamera", source="hcm-1/5", name="C (red light)")))
        self.assertEqual(code, 0, text)
        self.assertEqual([line for line in text.splitlines()
                          if line.startswith("LOOK AT")], [
            "LOOK AT hcm-1/1: measures speed, but is a trafficCamera",
            "LOOK AT hcm-1/3: watches the red light, but is a trafficCamera",
            "LOOK AT hcm-1/4: watches the red light, but is a trafficCamera"])

    def test_the_table_of_the_project_is_ready_for_the_next_list(self):
        for name in (make_table.TABLE, make_table.SOURCES):
            with open(os.path.join(os.path.dirname(TABLE), name),
                      "rb") as handle:
                self.write(name, handle.read())
        count = len(builder.read_camera_table(TABLE))
        code, text = self.make("--sources", self.lists,
                               self.placed("a.tsv", row(source="hue-1/99")))
        self.assertEqual(code, 0, text)
        rows = builder.read_camera_table(self.path(make_table.TABLE))
        self.assertIn("hue-1/99", [line[5] for line in rows])
        self.assertGreater(len(rows), min(400, count - 1))


if __name__ == "__main__":
    unittest.main()
