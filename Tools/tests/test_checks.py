"""What keeps a wrong, old or damaged pack from being written."""

import calendar
import contextlib
import gzip
import io
import os
import unittest
from unittest import mock

from pack_support import (OsmXml, PackTestCase, answer_like_a_server, builder,
                          every_query, stamp)

ROAD = {"highway": "primary", "maxspeed": "60"}


def small_map(crossings=60, stops=39, roads=60, cut_roads=0):
    """A map with countable content: one point per node, one way per road."""
    osm = OsmXml()
    for number in range(crossings):
        osm.node(number, 10.0 + number / 100.0, 106.0,
                 {"railway": "level_crossing"})
    for number in range(stops):
        osm.node(500 + number, 10.0 + number / 100.0, 107.0,
                 {"highway": "stop"})
    for number in range(roads):
        osm.road(number + 1, [(10.0 + number / 100.0, 106.5),
                              (10.0 + number / 100.0, 106.6)], ROAD)
    for number in range(cut_roads):
        osm.way(900000 + number, [1000, 77777777], ROAD)
    return osm


class DataStateTests(PackTestCase):

    NOW = calendar.timegm((2026, 12, 24, 12, 0, 0))

    def problem(self, text):
        with self.assertRaises(builder.BuildError) as caught:
            builder.check_data_state(text, self.NOW)
        return str(caught.exception)

    def test_a_good_state(self):
        for text in ("2026-12-23T21:20:51Z", "2026-12-24T12:00:00Z"):
            self.assertEqual(builder.check_data_state(text, self.NOW), text)
        self.assertEqual(
            builder.check_data_state(" 2026-12-23T21:20:51Z\n", self.NOW),
            "2026-12-23T21:20:51Z")

    def test_a_missing_state(self):
        # osmium prints nothing for a file without this header.
        for text in (None, "", "  \n"):
            self.assertIn("osmosis_replication_timestamp", self.problem(text))

    def test_a_malformed_state(self):
        for text in ("2026-12-23", "2026-12-23 21:20:51", "yesterday",
                     "2026-12-23T21:20:51", "2026-12-23T21:20:51+07:00",
                     "2026-13-23T21:20:51Z", "2026-02-30T21:20:51Z",
                     "2026-12-23T25:20:51Z", "1766524851",
                     "2026-12-23T21:20:51Z 2026-12-23T21:20:51Z"):
            self.assertIn("not a time", self.problem(text), text)

    def test_the_age_limit_is_14_days(self):
        self.assertEqual(
            builder.check_data_state("2026-12-10T12:00:00Z", self.NOW),
            "2026-12-10T12:00:00Z")
        self.assertIn("14.0 days old", self.problem("2026-12-10T11:59:59Z"))
        self.assertIn("206.6 days old", self.problem("2026-05-31T22:37:44Z"))

    def test_a_state_in_the_future(self):
        self.assertEqual(
            builder.check_data_state("2026-12-24T13:00:00Z", self.NOW),
            "2026-12-24T13:00:00Z")         # a clock may be a little wrong
        self.assertIn("future", self.problem("2026-12-24T13:00:01Z"))

    def test_the_build_stops_before_it_reads_the_file(self):
        path = self.write("map.osm", "this would not even parse")
        for value, message in (("", "data state"), ("soon", "not a time"),
                               (stamp(15), "15.0 days old"),
                               (stamp(-2), "future")):
            code, text = self.run_builder(
                "--osm-file", path, "--osm-timestamp", value,
                "--out", self.path("new.wnpack"))
            self.assertEqual(code, 2)
            self.assertIn(message, text)
        code, text = self.run_builder("--osm-file", path,
                                      "--out", self.path("new.wnpack"))
        self.assertEqual(code, 2)
        self.assertIn("--osm-timestamp", text)
        self.assertEqual(os.listdir(self.folder), ["map.osm"])


class GuardTests(PackTestCase):

    def counts(self, **changes):
        kinds = {"levelCrossing": 1000, "speedBump": 40, "stopSign": 39,
                 "noUTurn": 200, "onlyRightTurn": 199}
        kinds.update(changes.pop("kinds", {}))
        counts = {"points": 1200, "ways": 2000, "turns": 400, "kinds": kinds}
        counts.update(changes)
        return counts

    def assert_lost(self, expected, **changes):
        problems = builder.shrink_problems(self.counts(),
                                           self.counts(**changes))
        self.assertEqual(problems, expected)

    def test_up_to_25_percent_less_is_accepted(self):
        self.assert_lost([])
        self.assert_lost([], points=900, ways=1500,
                         kinds={"levelCrossing": 750, "speedBump": 30})
        self.assert_lost([], points=9000, ways=9000)

    def test_more_than_25_percent_less(self):
        self.assert_lost(["899 points, the old pack has 1200 "
                          "(25.1 percent less)"], points=899)
        self.assert_lost(["1499 ways, the old pack has 2000 "
                          "(25.1 percent less)"], ways=1499)
        self.assert_lost(["299 turns, the old pack has 400 "
                          "(25.2 percent less)"], turns=299)
        self.assert_lost(["749 points of the kind levelCrossing, the old pack "
                          "has 1000 (25.1 percent less)"],
                         kinds={"levelCrossing": 749})
        self.assert_lost(["29 points of the kind speedBump, the old pack has "
                          "40 (27.5 percent less)"], kinds={"speedBump": 29})
        self.assert_lost(["149 turns of the kind noUTurn, the old pack has "
                          "200 (25.5 percent less)"], kinds={"noUTurn": 149})

    def test_a_kind_that_is_gone(self):
        new = self.counts()
        del new["kinds"]["speedBump"]
        problems = builder.shrink_problems(self.counts(), new)
        self.assertEqual(len(problems), 1)
        self.assertIn("0 points of the kind speedBump", problems[0])

    def test_a_kind_with_fewer_than_40_points_is_not_watched(self):
        self.assert_lost([], kinds={"stopSign": 0})

    def test_a_few_signs_do_not_keep_the_rest_back(self):
        self.assert_lost([], kinds={"onlyRightTurn": 0})

    def test_the_counts_of_a_pack(self):
        code, _ = self.build(small_map(3, 2, 4))
        self.assertEqual(code, 0)
        expected = {"points": 5, "ways": 4, "turns": 0,
                    "kinds": {"levelCrossing": 3, "stopSign": 2}}
        pack = self.read("new.wnpack")
        self.assertEqual(builder.pack_counts(pack), expected)
        # A checkout on Windows may have changed the line ends.
        self.assertEqual(
            builder.pack_counts(pack.replace(b"\n", b"\r\n")), expected)
        # What was published before the turns came says nothing about them.
        old = pack.replace(b"H turns 0\n", b"")
        self.assertEqual(builder.pack_counts(old), expected)
        for sign in (b"T noUTurn 1000000 10600000 0 180 0 all always\n",
                     b"T noUTurn 1100000 10600000 0 180 0 cars always\n"):
            pack += sign
        expected["kinds"]["noUTurn"] = expected["turns"] = 2
        self.assertEqual(builder.pack_counts(pack.replace(
            b"H turns 0", b"H turns 2")), expected)
        with self.assertRaisesRegex(ValueError, "2 turns, its header says 0"):
            builder.pack_counts(pack)

    def guarded_build(self, osm):
        return self.build(osm, "--compare-with", self.path("old.wnpack"))

    def test_a_shrunken_pack_is_not_written(self):
        self.assertEqual(self.build(small_map(), out="old.wnpack")[0], 0)
        self.assertEqual(self.guarded_build(small_map())[0], 0)
        published = self.read("new.wnpack")
        for osm, lost in ((small_map(crossings=44), "levelCrossing"),
                          (small_map(crossings=30), " points,"),
                          (small_map(roads=44), " ways,")):
            code, text = self.guarded_build(osm)
            self.assertEqual(code, 4, text)
            self.assertRegex(text, "NOT WRITTEN, THE PACK SHRANK: .*" + lost)
            self.assertTrue(self.summary(text)["comparison"]["problems"])
            self.assertIsNone(self.summary(text)["pack"])
            self.assertEqual(self.read("new.wnpack"), published)
        code, text = self.guarded_build(small_map(crossings=45, roads=45,
                                                  stops=30))
        self.assertEqual(code, 0, text)
        self.assertNotEqual(self.read("new.wnpack"), published)

    def test_an_old_pack_that_proves_nothing_stops_the_build(self):
        self.assertEqual(self.build(small_map(), out="good.wnpack")[0], 0)
        good = self.read("good.wnpack")
        # Complete packs, but one part of them has nothing to compare with.
        self.build(small_map(), "--only", "points", out="points.wnpack")
        self.build(small_map(), "--only", "ways", out="ways.wnpack")
        for content in (None, b"", b"<html></html>", good[:len(good) // 2],
                        self.read("points.wnpack"), self.read("ways.wnpack"),
                        good.replace(b"WNPACK 1", b"WNPACK 2"),
                        good.replace(b"H ways 60\n", b""),
                        b"WNPACK 1\nH points 0\nH ways 0\n"):
            if content is not None:
                self.write("old.wnpack", content)
            code, text = self.guarded_build(small_map())
            self.assertEqual(code, 2, content)
            self.assertIn("NOT WRITTEN: cannot compare with the pack", text)
            self.assertFalse(os.path.exists(self.path("new.wnpack")))

    def test_the_guard_works_for_the_query_servers_as_well(self):
        self.assertEqual(self.build(small_map(), out="old.wnpack")[0], 0)
        cache = self.fill_cache(small_map(crossings=20), stamp())
        code, text = self.run_builder(
            "--offline", "--cache", cache, "--out", self.path("new.wnpack"),
            "--compare-with", self.path("old.wnpack"))
        self.assertEqual(code, 4, text)
        self.assertFalse(os.path.exists(self.path("new.wnpack")))


class ContentTests(PackTestCase):

    def assert_refused(self, osm, message):
        code, text = self.build(osm)
        self.assertEqual(code, 2, text)
        self.assertIn("NOT WRITTEN: " + message, text)
        self.assertFalse(os.path.exists(self.path("new.wnpack")))

    def test_an_input_without_points_or_without_roads(self):
        self.assert_refused(small_map(crossings=0, stops=0),
                            "the input holds not a single alert point")
        self.assert_refused(small_map(roads=0),
                            "the input holds not a single road")

    def test_a_file_that_was_filtered_without_its_nodes(self):
        # What osmium writes with --omit-referenced.
        osm = small_map(roads=300)
        osm.nodes = [node for node in osm.nodes if node[2]]
        self.assert_refused(osm, "the input holds not a single road")

    def test_a_few_cut_roads_are_left_out_many_stop_the_build(self):
        code, text = self.build(small_map(roads=198, cut_roads=2))
        self.assertEqual(code, 0, text)
        self.assertEqual(len(self.lines("new.wnpack", "W ")), 198)
        self.assertEqual(self.summary(text)["ways"]["skipped"],
                         {"geometry incomplete": 2})
        os.remove(self.path("new.wnpack"))
        self.assert_refused(small_map(roads=198, cut_roads=3),
                            "3 of 201 roads have nodes that are not")


class SelfCheckTests(PackTestCase):

    def test_every_kind_of_damage_is_found(self):
        osm = small_map(2, 1, 2)
        for number in (1, 2):   # no U turn at either end of the first road
            osm.relation(number, [("way", 1, "from"), ("way", 1, "to"),
                                  ("node", 999 + number, "via")],
                         {"type": "restriction", "restriction": "no_u_turn"})
        self.assertEqual(self.build(osm)[0], 0)
        good = self.read("new.wnpack")
        self.assertEqual(builder.self_check(good, 3, 2, 2), [])
        point, point_2, stop, way, way_2, turn, turn_2 = (
            good.decode("ascii").splitlines()[9:])
        self.assertEqual([turn, turn_2], [
            "T noUTurn 1000000 10650000 270 90 0 all always",
            "T noUTurn 1000000 10660000 90 270 0 all always"])
        line = way.split(" ")[11]

        def swap(*pairs):
            text = good.decode("ascii")
            for old, new in pairs:
                self.assertIn(old, text)
                text = text.replace(old, new, 1)
            return text.encode("utf-8")

        def field(index, value):
            fields = way.split(" ")
            fields[index] = value
            return swap((way, " ".join(fields)))

        damaged = [
            ("BOM", b"\xef\xbb\xbf" + good),
            ("carriage return", swap(("VN\n", "VN\r\n"))),
            ("not UTF-8", good.replace(b"VN", b"\xff", 1)),
            ("long dash", swap(("(c)", "\u2014"))),
            ("not terminated", good[:-1]),
            ("header lines", b"WNPACK 1\n"),
            ("header lines", swap(("H region VN\n", ""))),
            ("do not parse", swap(("H points 3", "H points three"))),
            ("four numbers", swap(("H bbox 10.00000 ", "H bbox "))),
            ("bbox header", swap(("H bbox 10.0", "H bbox 10.1"))),
            ("P lines: 3 in the file, 4 in the header",
             swap(("H points 3", "H points 4"))),
            ("2 in the header, 3 built",
             swap((stop + "\n", ""), ("H points 3", "H points 2"))),
            ("W lines: 2 in the file, 1 in the header",
             swap(("H ways 2", "H ways 1"))),
            ("1 in the header, 2 built",
             swap((way_2 + "\n", ""), ("H ways 2", "H ways 1"))),
            ("do not parse", swap(("H turns 2", "H turns two"))),
            ("T lines: 2 in the file, 1 in the header",
             swap(("H turns 2", "H turns 1"))),
            ("1 in the header, 2 built",
             swap((turn_2 + "\n", ""), ("H turns 2", "H turns 1"))),
            ("T lines are not sorted",
             swap((turn + "\n" + turn_2, turn_2 + "\n" + turn))),
            ("another line after a T line",
             swap((stop + "\n", ""), (turn_2, turn_2 + "\n" + stop))),
            ("stray spaces", swap((stop, stop + " "))),
            ("stray spaces", swap((stop, stop.replace(" ", "  ", 1)))),
            ("unknown line type", swap((stop, "Q" + stop[1:]))),
            ("bad P line", swap((stop, stop + " 0"))),
            ("bad P line", swap(("stopSign", "stopsign"))),
            ("P lines are not sorted",
             swap((point + "\n" + point_2, point_2 + "\n" + point))),
            ("P line after a W line",
             swap((stop + "\n", ""), (way_2, way_2 + "\n" + stop))),
            ("bad W line", swap((way, way + " 0"))),
            ("W lines are not sorted",
             swap((way + "\n" + way_2, way_2 + "\n" + way))),
            ("fewer than 2 points",
             field(11, builder.polyline_encode([(1000000, 10650000)]))),
            ("truncated polyline", field(11, line[:-1])),
            # The same number, written with a needless zero behind it.
            ("not canonical",
             field(11, line[:-1] + chr(ord(line[-1]) + 32) + "?"))]
        damaged += [("limit or direction", swap((stop, stop[:-4] + end)))
                    for end in ("4 -1", "121 -1", "0 360", "0 -2")]
        damaged += [("W attribute", field(index, value)) for index, value in (
            (1, "4"), (1, "121"), (2, "4"), (2, "121"), (3, "2"), (4, "13"),
            (5, "3"), (6, "14"))]
        damaged += [("bounds differ", field(index, "1"))
                    for index in (7, 8, 9, 10)]
        damaged += [("bad T line", swap((turn, turn.replace(old, new))))
                    for old, new in (
                        ("noUTurn", "noTurn"), (" all", " bikes"),
                        ("always", "0600-0900"), ("always", "8/0600-0900"),
                        ("always", "always 1"), (" 0 all", " all"))]
        damaged += [("out of range", swap((turn, turn.replace(old, new))))
                    for old, new in ((" 270", " 360"), (" 90", " 360"),
                                     (" 90", " -1"), (" 0 all", " -1 all"))]
        for message, blob in damaged:
            self.assertIn(message,
                          " / ".join(builder.self_check(blob, 3, 2, 2)))

    def test_a_pack_that_fails_is_not_written(self):
        self.write("new.wnpack", "the old pack")
        with mock.patch.object(builder, "self_check", return_value=["bad"]):
            code, text = self.build(small_map())
        self.assertEqual(code, 1)
        self.assertIn("SELF CHECK FAILED: bad", text)
        self.assertEqual(self.read("new.wnpack"), b"the old pack")

    def test_a_write_that_fails_keeps_the_old_file(self):
        self.write("new.wnpack", "the old pack")
        with mock.patch.object(builder.os, "replace", side_effect=OSError):
            with self.assertRaises(OSError):
                builder.write_pack(self.path("new.wnpack"), b"the new pack")
        self.assertEqual(self.read("new.wnpack"), b"the old pack")
        self.assertEqual(os.listdir(self.folder), ["new.wnpack"])

    def test_the_file_on_disk_is_compared_with_what_was_built(self):
        def write_half(path, blob):
            with open(path, "wb") as handle:
                handle.write(blob[:len(blob) // 2])

        with mock.patch.object(builder, "write_pack", write_half):
            code, text = self.build(small_map())
        self.assertEqual(code, 1)
        self.assertIn("the file on disk differs", text)


class CacheTests(PackTestCase):
    """Answers of the query servers that are missing or do not fit."""

    def offline(self, *arguments):
        return self.run_builder(
            "--offline", "--cache", self.path("cache"), "--out",
            self.path("new.wnpack"), *arguments)

    def answer_path(self, query):
        return os.path.join(self.path("cache"),
                            builder.Overpass.key(query) + ".json.gz")

    def test_a_missing_answer(self):
        self.fill_cache(small_map(), stamp())
        queries = every_query()
        # Roads, turns, then points.
        for query in (queries[-1], builder.turns_query(), queries[0]):
            answer = self.answer_path(query)
            os.replace(answer, answer + ".away")
            code, text = self.offline()
            self.assertEqual(code, 2, text)
            self.assertFalse(os.path.exists(self.path("new.wnpack")))
            os.replace(answer + ".away", answer)
        os.remove(answer)
        code, text = self.offline("--allow-partial")
        self.assertEqual(code, 3, text)
        self.assertFalse(self.summary(text)["complete"])
        self.assertEqual(len(self.lines("new.wnpack", "P stopSign")), 39)
        self.assertEqual(self.lines("new.wnpack", "P levelCrossing"), [])

    def test_answers_that_are_more_than_7_days_apart(self):
        osm = small_map()
        self.fill_cache(osm, stamp(1))
        query = every_query()[0]
        for age, expected in ((7.9, 0), (8.1, 2)):
            with gzip.open(self.answer_path(query), "wb") as handle:
                handle.write(answer_like_a_server(osm, query, stamp(age)))
            code, text = self.offline()
            self.assertEqual(code, expected, text)
        self.assertIn("answer in the cache is out of date", text)


class ArgumentTests(PackTestCase):

    def assert_rejected(self, message, *arguments):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            with self.assertRaises(SystemExit) as caught:
                builder.parse_args(list(arguments))
        self.assertEqual(caught.exception.code, 2)
        self.assertIn(message, errors.getvalue())

    def test_combinations_that_make_no_sense(self):
        self.assert_rejected("belongs to --osm-file",
                             "--osm-timestamp", stamp())
        self.assert_rejected("complete build", "--only", "ways", "--out", "x",
                             "--compare-with", "old.wnpack")
        self.assert_rejected("name the pack file")
        for date in ("2026-2-3", "24.12.2026", "2026-02-30"):
            self.assert_rejected("--date", "--date", date)

    def test_nobody_gives_orders_through_the_map(self):
        """GitHub's runner obeys ##[...] anywhere in what a job prints."""
        osm = small_map()
        osm.road(77, [(12.0, 106.0), (12.0, 106.1)],
                 {"highway": "primary", "maxspeed": "##[set-env name=x;]y"})
        code, text = self.build(osm)
        self.assertEqual(code, 0, text)
        self.assertIn("# #[set-env name=x;]y", text)
        self.assertNotIn("##[", text)

    def test_a_file_needs_no_cache_and_no_server(self):
        original = builder.Overpass
        builder.Overpass = None
        try:
            code, text = self.build(small_map())
        finally:
            builder.Overpass = original
        self.assertEqual(code, 0, text)
        self.assertEqual(sorted(os.listdir(self.folder)),
                         ["map.osm", "new.wnpack"])

    def test_the_order_of_the_servers(self):
        self.assertEqual([builder.host_of(url) for url in builder.ENDPOINTS], [
            "maps.vk.com", "overpass.private.coffee", "overpass-api.de"])


if __name__ == "__main__":
    unittest.main()
