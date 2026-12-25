"""Reading an OSM XML file: what is taken over, and what stops the build."""

import gzip
import unittest

from pack_support import OsmXml, PackTestCase, builder, stamp

ROAD = {"highway": "primary", "maxspeed": "60"}


class TakenOverTests(PackTestCase):

    def test_nodes_ways_and_relations_become_elements(self):
        osm = OsmXml()
        osm.node(1, 21.0300001, 105.85, {"highway": "stop", "name": "A"})
        osm.node(2, 21.031, 105.85)
        osm.node(3, 21.032, 105.85, {"highway": "bus_stop"})
        osm.way(7, [3, 2, 1, 3], ROAD)
        osm.way(8, [1, 2], {"highway": "primary"})
        osm.relation(9, [("node", 2, "device"), ("way", 7, "from")],
                     {"type": "enforcement", "enforcement": "maxspeed"})
        source = self.load(osm)
        points = source.point_answer()
        self.assertEqual(points["osm3s"]["timestamp_osm_base"],
                         "2026-12-23T21:20:51Z")
        self.assertEqual(points["elements"], [
            {"type": "node", "id": 1, "lat": 21.0300001, "lon": 105.85,
             "tags": {"highway": "stop", "name": "A"}},
            {"type": "relation", "id": 9,
             "tags": {"type": "enforcement", "enforcement": "maxspeed"},
             "members": [{"type": "node", "ref": 2, "role": "device"},
                         {"type": "way", "ref": 7, "role": "from"}]},
            {"type": "node", "id": 2, "lat": 21.031, "lon": 105.85}])
        ways = source.way_answer()
        ways["elements"] = list(ways["elements"])
        self.assertEqual(ways["elements"], [
            {"type": "way", "id": 7, "tags": ROAD, "geometry": [
                {"lat": 21.032, "lon": 105.85}, {"lat": 21.031, "lon": 105.85},
                {"lat": 21.0300001, "lon": 105.85},
                {"lat": 21.032, "lon": 105.85}]}])
        # The checks for the answers of a server accept both.
        self.assertIsNone(builder.check_point_answer(points))
        self.assertIsNone(builder.check_way_answer(ways))
        self.assertEqual(source.report()["file"]["found"],
                         {"node": 3, "way": 2, "relation": 1})
        self.assertEqual(source.report()["file"]["taken_over"],
                         {"node": 1, "way": 1, "relation": 1})

    def test_text_that_xml_has_to_escape(self):
        value = "VN:P.127[50] \"a\" & <b> 'c'\nTr\u1ea1m"
        source = self.load(
            "<osm><node id='-5' lat='10' lon='106'><tag k='traffic_sign' "
            "v='VN:P.127[50] &quot;a&quot; &amp; &lt;b&gt; &apos;c&apos;"
            "&#xA;Tr\u1ea1m'/></node></osm>")
        self.assertEqual(source.nodes, [(-5, {"traffic_sign": value})])

    def test_other_elements_are_ignored(self):
        source = self.load(
            "<osm><bounds minlat='1' minlon='1' maxlat='2' maxlon='2'/>"
            "<node id='1' lat='10' lon='106'><tag k='highway' v='stop'/></node>"
            "<changeset id='1'><tag k='hazard' v='yes'/></changeset></osm>")
        self.assertEqual(source.nodes, [(1, {"highway": "stop"})])

    def test_the_order_of_the_objects_does_not_matter(self):
        osm = OsmXml()
        osm.road(1, [(21.0, 105.8), (21.1, 105.8)], ROAD)
        osm.node(5, 21.0, 105.8)
        osm.relation(6, [("node", 5, "device")], {"type": "enforcement"})
        sorted_file = self.load(osm.text())
        ways_first = self.load(osm.text(ways_first=True))
        self.assertEqual(sorted_file.point_answer(), ways_first.point_answer())
        self.assertEqual(list(sorted_file.way_answer()["elements"]),
                         list(ways_first.way_answer()["elements"]))

    def test_gzip_is_recognised_by_its_content(self):
        osm = OsmXml()
        osm.node(1, 21.03, 105.85, {"hazard": "curve"})
        plain = self.load(osm)
        packed = self.load(gzip.compress(osm.text().encode("utf-8")))
        self.assertEqual(plain.point_answer(), packed.point_answer())
        self.assertEqual(len(packed.nodes), 1)


class IncompleteObjectTests(PackTestCase):

    def collect(self, osm):
        source = self.load(osm)
        ways = builder.WayCollector()
        ways.add_response(source.way_answer())
        points = builder.PointCollector()
        points.add_response(source.point_answer())
        return source, ways, points

    def test_a_way_with_missing_nodes_is_left_out_and_counted(self):
        osm = OsmXml()
        osm.road(1, [(21.0, 105.8), (21.1, 105.8)], ROAD)
        osm.node(5, 21.0, 105.9)
        osm.node(6, 21.2, 105.9)
        osm.way(2, [5, 99, 6], ROAD)         # a gap in the middle
        osm.way(3, [5, 6, 99], ROAD)         # cut at the end
        osm.way(4, [97, 98], ROAD)           # nothing left
        _, ways, _ = self.collect(osm)
        self.assertEqual(len(ways.records), 1)
        self.assertEqual(ways.skipped, {"geometry incomplete": 3})

    def test_deleted_objects_do_not_exist(self):
        for mark in ({"visible": "false"}, {"action": "delete"}):
            osm = OsmXml()
            osm.node(1, 21.0, 105.8, {"highway": "stop"}, **mark)
            osm.node(2, 21.0, 105.8)
            osm.node(3, 21.1, 105.8)
            osm.way(4, [2, 3], ROAD, **mark)
            osm.way(5, [2, 1, 3], ROAD)      # one of its nodes is deleted
            osm.way(6, [2, 3], ROAD)
            osm.relation(7, [("node", 2, "device")],
                         {"type": "enforcement"}, **mark)
            source, ways, points = self.collect(osm)
            self.assertEqual((source.nodes, source.relations), ([], []))
            self.assertEqual([way[0] for way in source.ways], [5, 6])
            self.assertEqual(len(ways.records), 1)
            self.assertEqual(ways.skipped, {"geometry incomplete": 1})
            self.assertEqual(points.build()[0], [])
            self.assertEqual(source.report()["file"]["marked_as_deleted"], 3)

    def test_marks_of_a_living_object_change_nothing(self):
        osm = OsmXml()
        osm.node(1, 21.0, 105.8, {"highway": "stop"}, visible="true")
        osm.node(2, 21.0, 105.8, {"highway": "stop"}, action="modify")
        self.assertEqual(len(self.load(osm).nodes), 2)

    def test_a_node_without_a_position_does_not_exist(self):
        osm = OsmXml()
        osm.node(1, tags={"highway": "stop"})
        osm.node(2, 21.0, 105.8)
        osm.way(3, [2, 1], ROAD)
        osm.relation(4, [("node", 1, "device")],
                     {"type": "enforcement", "enforcement": "maxspeed"})
        source, ways, points = self.collect(osm)
        self.assertEqual(source.nodes, [])
        self.assertEqual(ways.skipped, {"geometry incomplete": 1})
        self.assertEqual(points.build()[0], [])
        self.assertEqual(source.report()["file"]["nodes_without_position"], 1)

    def test_a_device_outside_the_extract(self):
        osm = OsmXml()
        osm.node(1, 21.0, 105.8)
        for number, device in ((5, 1), (6, 99)):
            osm.relation(number, [("node", device, "device")],
                         {"type": "enforcement", "enforcement": "maxspeed"})
        _, _, points = self.collect(osm)
        written, report = points.build()
        self.assertEqual(written, [("speedCamera", 2100000, 10580000, 0, -1)])
        self.assertEqual(
            report["notes"]["enforcement device without coordinates (skipped)"],
            1)


class UnusableFileTests(PackTestCase):
    """Each of these must stop the build with a message and write nothing."""

    def assert_stops(self, content, message):
        path = self.write("map.osm", content)
        code, text = self.run_builder(
            "--osm-file", path, "--osm-timestamp", stamp(),
            "--out", self.path("new.wnpack"))
        self.assertEqual(code, 2, text)
        self.assertRegex(text, "NOT WRITTEN: .*" + message)
        with self.assertRaises(FileNotFoundError):
            self.read("new.wnpack")

    @staticmethod
    def small_map():
        osm = OsmXml()
        osm.node(1, 21.0, 105.8, {"highway": "stop"})
        osm.road(1, [(21.0, 105.8), (21.1, 105.8)], ROAD)
        return osm

    def test_the_small_map_itself_is_fine(self):
        code, text = self.build(self.small_map())
        self.assertEqual(code, 0, text)

    def test_a_file_that_is_cut_short(self):
        text = self.small_map().text()
        self.assert_stops(text[:-30], "not a complete OSM XML file")
        packed = gzip.compress(text.encode("utf-8"))
        self.assert_stops(packed[:-20], "cannot be read")
        self.assert_stops("", "not a complete OSM XML file")

    def test_a_damaged_gzip_file(self):
        packed = bytearray(gzip.compress(self.small_map().text().encode()))
        packed[len(packed) // 2] ^= 0xFF
        self.assert_stops(bytes(packed), "(cannot be read|not a complete)")

    def test_a_file_of_another_format(self):
        self.assert_stops(b"\x00\x00\x00\x0d\x0a\x09OSMHeader\x18\x7c",
                          "not a complete OSM XML file")
        self.assert_stops("<html><body>busy</body></html>", "<html>")
        self.assert_stops("<osmChange><create/></osmChange>", "<osmChange>")

    def test_an_object_that_occurs_twice(self):
        for repeat in ("node", "way", "relation"):
            osm = self.small_map()
            osm.relation(3, [], {"type": "enforcement"})
            if repeat == "node":
                osm.node(1, 21.5, 105.8)
            elif repeat == "way":
                osm.way(1, [1000, 1001], {"highway": "track"})
            else:
                osm.relation(3, [], {"type": "route"})
            self.assert_stops(osm, "holds %s [13] twice" % repeat)

    def test_a_deleted_version_of_a_living_object(self):
        osm = self.small_map()
        osm.node(1, 21.0, 105.8, {"highway": "stop"}, visible="false")
        self.assert_stops(osm, "holds node 1 twice")

    def test_numbers_that_are_none(self):
        node = '<osm><node id="%s" lat="%s" lon="%s"/></osm>'
        self.assert_stops(node % ("x1", 21, 105), "damaged at node x1")
        self.assert_stops("<osm><node lat='1' lon='1'/></osm>",
                          "damaged at node None")
        for lat, lon in (("north", 105), (21, ""), (91, 105), (21, 181),
                         ("nan", 105), (21, "inf")):
            self.assert_stops(node % (1, lat, lon), "damaged at node 1")
        self.assert_stops(
            "<osm><way id='4'><nd/><tag k='highway' v='primary'/>"
            "<tag k='maxspeed' v='50'/></way></osm>", "damaged at way 4")

    def test_a_file_that_is_not_there(self):
        code, text = self.run_builder(
            "--osm-file", self.path("missing.osm"),
            "--osm-timestamp", stamp(), "--out", self.path("new.wnpack"))
        self.assertEqual(code, 2)
        self.assertIn("cannot be read", text)


if __name__ == "__main__":
    unittest.main()
