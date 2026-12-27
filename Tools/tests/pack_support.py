"""Shared by the tests of build_vn_pack.py.

Holds the module under test, a writer for small OSM XML files that look like
the output of osmium, and two readers of filter texts that know nothing of the
rule tables in the script: one for Overpass QL, one for osmium expressions.
Standard library only, no network, everything is written to temporary folders.
"""

import contextlib
import gzip
import io
import json
import os
import re
import sys
import tempfile
import time
import unittest
from xml.sax.saxutils import quoteattr

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                os.pardir))

import build_vn_pack as builder     # noqa: E402  (needs the path above)


def stamp(days_ago=0.5):
    """A data state so many days before now, as osmium prints it."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ",
                         time.gmtime(time.time() - days_ago * 86400))


class OsmXml(object):
    """A small map. Marks are further XML attributes, for example
    visible="false" or another version than 1; a position of None leaves lat
    and lon out."""

    def __init__(self):
        self.nodes = []       # (id, (lat, lon) or None, tags, marks)
        self.ways = []        # (id, node ids, tags, marks)
        self.relations = []   # (id, [(type, ref, role)], tags, marks)

    def node(self, node_id, lat=None, lon=None, tags=None, **marks):
        where = None if lat is None else (lat, lon)
        self.nodes.append((node_id, where, tags or {}, marks))

    def way(self, way_id, node_ids, tags, **marks):
        self.ways.append((way_id, list(node_ids), tags, marks))

    def relation(self, relation_id, members, tags, **marks):
        self.relations.append((relation_id, members, tags, marks))

    def road(self, way_id, positions, tags):
        """A way together with untagged nodes of its own."""
        first = way_id * 1000
        for offset, (lat, lon) in enumerate(positions):
            self.node(first + offset, lat, lon)
        self.way(way_id, range(first, first + len(positions)), tags)

    @staticmethod
    def _element(name, attributes, lines, tags):
        head = "  <%s%s" % (name, "".join(
            " %s=%s" % (key, quoteattr(str(value)))
            for key, value in dict(attributes).items()))
        lines = lines + ["    <tag k=%s v=%s/>" % (quoteattr(k), quoteattr(v))
                         for k, v in tags.items()]
        if not lines:
            return [head + "/>"]
        return [head + ">"] + lines + ["  </%s>" % name]

    def text(self, ways_first=False):
        nodes = []
        for node_id, where, tags, marks in self.nodes:
            place = [] if where is None else [("lat", "%.7f" % where[0]),
                                              ("lon", "%.7f" % where[1])]
            nodes += self._element(
                "node", [("id", node_id), ("version", 1)]
                + sorted(marks.items()) + place, [], tags)
        ways = []
        for way_id, node_ids, tags, marks in self.ways:
            ways += self._element(
                "way", [("id", way_id), ("version", 1)]
                + sorted(marks.items()),
                ['    <nd ref="%d"/>' % ref for ref in node_ids], tags)
        relations = []
        for relation_id, members, tags, marks in self.relations:
            relations += self._element(
                "relation", [("id", relation_id), ("version", 1)]
                + sorted(marks.items()),
                ['    <member type="%s" ref="%d" role="%s"/>' % member
                 for member in members], tags)
        body = (ways + relations + nodes if ways_first
                else nodes + ways + relations)
        return "\n".join(
            ["<?xml version='1.0' encoding='UTF-8'?>",
             '<osm version="0.6" generator="osmium/1.16.0">'] + body
            + ["</osm>"]) + "\n"


# --------------------------------------------------------------------------
# Two readers of filter texts, written from the manuals
# --------------------------------------------------------------------------

_STATEMENT_RE = re.compile(
    r'^\s*(node|way|relation)((?:\["[^\]]*\])+)\(area\.vn\)', re.M)
_CONDITION_RE = re.compile(r'\["([^"]+)"(?:(=|~)"([^"]+)")?\]')


def overpass_selects(query, object_type, tags):
    """True when a statement of this Overpass QL text selects the object."""
    for kind, conditions in _STATEMENT_RE.findall(query):
        if kind != object_type:
            continue
        for key, operator, wanted in _CONDITION_RE.findall(conditions):
            value = tags.get(key)
            if value is None or (operator == "=" and value != wanted) or (
                    operator == "~" and not re.search(wanted, value)):
                break
        else:
            return True
    return False


def osmium_selects(expressions, object_type, tags):
    """True when osmium tags-filter would select the object.

    Knows the forms <types>/<keys> and <types>/<keys>=<values>, with commas
    between several keys or values, and *<value>* for a text inside a value
    (manual page osmium-tags-filter).
    """
    for expression in expressions:
        types, rest = expression.split("/", 1)
        if object_type[0] not in types:
            continue
        keys, equals, values = rest.partition("=")
        for key in keys.split(","):
            if key in tags and (not equals or any(
                    value.strip("*") in tags[key] if value[0] == "*"
                    else value == tags[key] for value in values.split(","))):
                return True
    return False


def every_query():
    """Every Overpass query of a complete build, without the count check."""
    queries = [query for _, query in builder.points_queries()]
    queries.append(builder.turns_query())
    for _, classes, cells in builder.WAY_PLAN:
        queries += [builder.way_query(classes, cell) for cell in cells]
    return queries


def answer_like_a_server(osm, query, timestamp):
    """The JSON a query server would send for this query and this map."""
    where = dict((node_id, place) for node_id, place, _, _ in osm.nodes)
    roads = dict((way[0], way) for way in osm.ways)
    elements = [{"type": "area", "id": 3600049915}]
    for node_id, (lat, lon), tags, _ in osm.nodes:
        if overpass_selects(query, "node", tags):
            elements.append({"type": "node", "id": node_id, "lat": lat,
                             "lon": lon, "tags": tags})
    cell = re.search(r"\(area\.vn\)\(([-0-9.,]+)\);", query)
    if cell:
        south, west, north, east = map(float, cell.group(1).split(","))
        for way_id, node_ids, tags, _ in osm.ways:
            line = [where[ref] for ref in node_ids]
            if overpass_selects(query, "way", tags) and any(
                    south <= lat <= north and west <= lon <= east
                    for lat, lon in line):
                elements.append({
                    "type": "way", "id": way_id, "tags": tags,
                    "geometry": [{"lat": lat, "lon": lon}
                                 for lat, lon in line]})
    for relation_id, members, tags, _ in osm.relations:
        if overpass_selects(query, "relation", tags):
            elements.append({
                "type": "relation", "id": relation_id, "tags": tags,
                "members": [{"type": kind, "ref": ref, "role": role}
                            for kind, ref, role in members]})
            if "\nway(r);\n" not in query:
                elements += [{"type": "node", "id": ref, "lat": where[ref][0],
                              "lon": where[ref][1]}
                             for kind, ref, _ in members if kind == "node"]
                continue
            for kind, ref, _ in members:
                if kind == "way":
                    way_id, node_ids, tags, _ = roads[ref]
                    elements.append({
                        "type": "way", "id": way_id, "tags": tags,
                        "nodes": node_ids, "geometry": [
                            {"lat": where[node][0], "lon": where[node][1]}
                            for node in node_ids]})
    return json.dumps({"osm3s": {"timestamp_osm_base": timestamp},
                       "elements": elements}).encode("utf-8")


# --------------------------------------------------------------------------
# Test case with a temporary folder
# --------------------------------------------------------------------------

class PackTestCase(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def path(self, name):
        return os.path.join(self.folder, name)

    def write(self, name, content):
        """Write text or bytes, or an OsmXml, and return the path."""
        if isinstance(content, OsmXml):
            content = content.text()
        if isinstance(content, str):
            content = content.encode("utf-8")
        with open(self.path(name), "wb") as handle:
            handle.write(content)
        return self.path(name)

    def read(self, name):
        with open(self.path(name), "rb") as handle:
            return handle.read()

    def lines(self, name, prefix):
        """The lines of a pack that start with this prefix."""
        text = self.read(name).decode("utf-8")
        return [line for line in text.split("\n") if line.startswith(prefix)]

    def run_builder(self, *arguments):
        """Run the script. Returns (exit code, printed text).

        The small maps of the tests are complete without the cameras of the
        police and the published limits: the tables of the project stay out
        unless a test names one.
        """
        if "--cameras" not in arguments:
            arguments += ("--no-cameras",)
        if "--limits" not in arguments:
            arguments += ("--no-limits",)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = builder.main(list(arguments))
        return code, output.getvalue()

    def build(self, osm, *arguments, out="new.wnpack", timestamp=None):
        """Build a pack from a small map. Returns (exit code, text)."""
        return self.run_builder(
            "--osm-file", self.write("map.osm", osm),
            "--osm-timestamp", timestamp or stamp(),
            "--date", "2026-12-24", "--out", self.path(out), *arguments)

    def summary(self, text):
        return json.loads(text[text.index("SUMMARY\n") + 8:])

    def load(self, content, timestamp="2026-12-23T21:20:51Z"):
        """Read a map with the file source alone."""
        source = builder.OsmFile(self.write("map.osm", content), timestamp)
        with contextlib.redirect_stdout(io.StringIO()):
            source.read()
        return source

    def fill_cache(self, osm, timestamp):
        """A cache folder as a run against the query servers leaves it."""
        folder = self.path("cache")
        os.makedirs(folder)
        for query in every_query():
            name = builder.Overpass.key(query) + ".json.gz"
            with gzip.open(os.path.join(folder, name), "wb") as handle:
                handle.write(answer_like_a_server(osm, query, timestamp))
        return folder
