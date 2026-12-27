"""The tag filters: Overpass, osmium and the script select the same objects."""

import itertools
import unittest

from pack_support import (OsmXml, PackTestCase, builder, every_query,
                          osmium_selects, overpass_selects)

HEAD = ('[out:json][timeout:180];\n'
        'area["ISO3166-1"="VN"]["admin_level"="2"]->.vn;\n'
        '.vn out ids;\n')


class FilterTextTests(PackTestCase):

    def test_the_overpass_queries(self):
        # Word for word: the name of a cached answer is the hash of the query.
        junctions, alerts = [q for _, q in builder.points_queries()]
        self.assertEqual(junctions, HEAD + (
            '(\n'
            '  node["highway"~"traffic_signals"](area.vn);\n'
            '  node["highway"="crossing"]["crossing"="traffic_signals"]'
            '(area.vn);\n'
            '  node["highway"="crossing"]["crossing:signals"="yes"]'
            '(area.vn);\n'
            '  node["railway"="level_crossing"](area.vn);\n'
            '  node["barrier"="toll_booth"](area.vn);\n'
            ');\n'
            'out body qt;\n'))
        self.assertEqual(alerts, HEAD + (
            '(\n'
            '  node["highway"="speed_camera"](area.vn);\n'
            '  node["highway"="stop"](area.vn);\n'
            '  node["man_made"="surveillance"]["surveillance:zone"="traffic"]'
            '(area.vn);\n'
            '  node["traffic_sign"](area.vn);\n'
            '  node["traffic_calming"](area.vn);\n'
            '  node["hazard"](area.vn);\n'
            ');\n'
            'out body qt;\n'
            'relation["type"="enforcement"](area.vn);\n'
            'out body qt;\n'
            'node(r);\n'
            'out skel qt;\n'))
        self.assertEqual(builder.turns_query(), HEAD + (
            'relation["type"="restriction"](area.vn);\n'
            'out body qt;\n'
            'way(r);\n'
            'out body geom qt;\n'))
        self.assertEqual(
            builder.way_query(("trunk", "trunk_link"), (6.0, 102.0, 16.5, 118.0)),
            HEAD + "(\n%s);\nout tags geom qt;\n" % "".join(
                '  way["highway"~"^(trunk|trunk_link)$"]["%s"]'
                '(area.vn)(6,102,16.5,118);\n' % key
                for key in ("maxspeed", "maxspeed:motorcar",
                            "maxspeed:motorcycle")))

    def test_the_osmium_expressions(self):
        expected = ["n/highway=*traffic_signals*",
                    "n/crossing=traffic_signals", "n/crossing:signals=yes",
                    "n/railway=level_crossing",
                    "n/barrier=toll_booth", "n/highway=speed_camera",
                    "n/highway=stop", "n/surveillance:zone=traffic",
                    "n/traffic_sign", "n/traffic_calming", "n/hazard",
                    "w/maxspeed", "w/maxspeed:motorcar",
                    "w/maxspeed:motorcycle",
                    "w/highway=trunk,primary,secondary,tertiary",
                    "r/type=enforcement",
                    "r/type=restriction"]
        code, text = self.run_builder("--print-osmium-filters")
        self.assertEqual((code, text), (0, "\n".join(expected) + "\n"))

    def test_what_is_kept_from_hour_to_hour_is_more_than_the_pack_takes(self):
        kept = builder.osmium_road_filters()
        for expression in builder.osmium_filters():
            if not expression.startswith("w/"):
                self.assertIn(expression, kept)
        for name in builder.HIGHWAY_CLASSES:
            self.assertTrue(osmium_selects(kept, "way", {"highway": name}))
        self.assertFalse(osmium_selects(kept, "way", {"building": "yes"}))

    def test_an_expression_with_several_values(self):
        rule = (("maxspeed", None), ("highway", ("trunk", "primary")))
        self.assertEqual(builder.osmium_filter("w", rule),
                         "w/highway=trunk,primary")

    def test_no_character_that_osmium_would_misread(self):
        # The manual: there is no way to escape "=", "*" and ",". A "#" starts
        # a comment, "!" before "=" negates, the first "/" ends the type. "*"
        # around a value is meant: that is a text inside the value.
        rules = (builder.NODE_RULES + builder.speed_way_rules()
                 + (builder.ENFORCEMENT_RULE, builder.RESTRICTION_RULE))
        for key, wanted in itertools.chain(*rules):
            values = wanted if isinstance(wanted, tuple) else (wanted or "x",)
            for text in (key,) + values:
                self.assertRegex(text, r"^(\*?)[A-Za-z0-9_:]+\1$")

    def test_every_road_class_is_asked_once(self):
        asked = [name for _, classes, _ in builder.WAY_PLAN
                 for name in classes]
        self.assertEqual(sorted(asked), sorted(builder.HIGHWAY_CLASSES))
        self.assertEqual(len(builder.HIGHWAY_CLASSES), 14)


class SameSelectionTests(PackTestCase):
    """Reads the query text and the expressions with readers of their own."""

    @staticmethod
    def tag_sets():
        """Every rule met, every condition broken in turn, and mixtures."""
        yield {}
        yield {"name": "x"}
        rules = (builder.NODE_RULES + builder.speed_way_rules()
                 + (builder.ENFORCEMENT_RULE, builder.RESTRICTION_RULE))
        singles = []
        for rule in rules:
            choices = []
            for key, wanted in rule:
                values = (("yes", "no", "50") if wanted is None else
                          wanted if isinstance(wanted, tuple) else
                          (wanted.strip("*"),))
                pairs = [(key, value) for value in values]
                singles += pairs
                choices.append(pairs + [
                    None, (key, "other"), (key, values[0] + ";other"),
                    (key, values[0].upper()), (key.upper(), values[0])])
            for choice in itertools.product(*choices):
                yield dict(pair for pair in choice if pair)
        for pair in itertools.combinations(sorted(set(singles)), 2):
            yield dict(pair)

    def test_the_file_source_takes_what_the_servers_would_send(self):
        tag_sets = list(self.tag_sets())
        osm = OsmXml()
        for number, tags in enumerate(tag_sets):
            osm.node(number, 10.0, 106.0, tags)
            osm.way(number, [0, 1], tags)
            osm.relation(number, [("node", 0, "device")], tags)
        source = self.load(osm)
        taken = {"node": [number for number, _ in source.nodes],
                 "way": [number for number, _, _ in source.ways],
                 "relation": sorted(rel["id"] for rel in source.relations
                                    + source.restrictions)}
        queries = every_query()
        expressions = builder.osmium_filters()
        more = 0
        for kind in ("node", "way", "relation"):
            by_server = [number for number, tags in enumerate(tag_sets)
                         if any(overpass_selects(query, kind, tags)
                                for query in queries)]
            by_osmium = [number for number, tags in enumerate(tag_sets)
                         if osmium_selects(expressions, kind, tags)]
            self.assertTrue(by_server)
            self.assertLess(len(by_server), len(tag_sets))
            self.assertEqual(taken[kind], by_server, kind)
            # osmium may select more, but never less.
            self.assertLessEqual(set(by_server), set(by_osmium), kind)
            more += len(set(by_osmium) - set(by_server))
        self.assertGreater(more, 0)     # so the filter of the script is needed


if __name__ == "__main__":
    unittest.main()
