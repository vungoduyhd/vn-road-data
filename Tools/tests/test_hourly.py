"""The hourly update: from the extract over the hours to what is published.

A small server on this computer plays Geofabrik, OpenStreetMap and GitHub. The
tests of the roads run twice: with a stand-in for osmium-tool that knows just
the four commands which are used, and with the real one where it is installed
(the job has it).
"""

import contextlib
import gzip
import hashlib
import http.server
import io
import json
import os
import random
import re
import shutil
import subprocess
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock
from xml.etree import ElementTree

from pack_support import OsmXml, PackTestCase, builder, osmium_selects

import hourly
import pack_changes

HOUR = 3600
DAY = 86400
START = builder.timestamp_seconds("2026-12-25T00:00:00Z")
FIRST = 4711                     # the number of the hour that ends at START

BORDER = """vietnam
1
   1.05E+02   1.00E+01
   1.07E+02   1.00E+01
   1.07E+02   1.10E+01
   1.05E+02   1.10E+01
   1.05E+02   1.00E+01
END
END
"""
LIGHT = {"highway": "traffic_signals"}
STOP = {"highway": "stop"}


# --------------------------------------------------------------------------
# A stand-in for osmium-tool. Its files are OSM XML, whatever they are called.
# --------------------------------------------------------------------------

def _elements(path):
    with open(path, "rb") as handle:
        blob = handle.read()
    if blob[:2] == b"\x1f\x8b":
        blob = gzip.decompress(blob)
    root = ElementTree.fromstring(blob)
    for child in root:
        if child.tag in ("create", "modify", "delete"):
            for element in child:
                element.set("gone", "yes" if child.tag == "delete" else "")
                yield element
        else:
            yield child


def _write(path, elements):
    order = {"node": 0, "way": 1, "relation": 2}
    root = ElementTree.Element("osm", version="0.6")
    root.extend(sorted(elements,
                       key=lambda e: (order[e.tag], int(e.get("id")))))
    ElementTree.ElementTree(root).write(path)


def _key(element):
    return element.tag, int(element.get("id"))


def _references(element):
    for child in element:
        if child.tag == "nd":
            yield "node", int(child.get("ref"))
        elif child.tag == "member":
            yield child.get("type"), int(child.get("ref"))


def _with_references(chosen, everything):
    result = {}
    todo = list(chosen)
    while todo:
        element = todo.pop()
        if _key(element) in result:
            continue
        result[_key(element)] = element
        todo += [everything[key] for key in _references(element)
                 if key in everything]
    return result.values()


def fake_osmium(command, *arguments):
    try:
        return _fake_osmium(command, list(arguments))
    except (EOFError, gzip.BadGzipFile, ElementTree.ParseError) as error:
        raise hourly.Trouble("osmium %s: %s" % (command, error))


def _fake_osmium(command, rest):

    def option(name):
        if name not in rest:
            return None
        place = rest.index(name)
        rest.pop(place)
        return rest.pop(place)

    if command == "--version":
        return "osmium version 1.16.0\n"
    if command == "fileinfo":
        assert option("--get") == "header.option.osmosis_replication_timestamp"
        with open(rest[0], "rb") as handle:
            return ElementTree.fromstring(handle.read()).get("said", "") + "\n"
    rest.remove("--overwrite")
    target = option("-o")
    if command == "apply-changes":
        newest = {}
        for path in rest:
            for element in _elements(path):
                old = newest.get(_key(element))
                if old is None or int(element.get("version")) >= int(
                        old.get("version")):
                    newest[_key(element)] = element
        _write(target, [element for element in newest.values()
                        if not element.get("gone")])
        return ""
    everything = {_key(element): element for element in _elements(rest[-1])}
    if command == "tags-filter":
        with open(option("--expressions"), encoding="ascii") as handle:
            rules = handle.read().split()
        chosen = [element for element in everything.values()
                  if osmium_selects(rules, element.tag,
                                    builder.element_tags(element))]
    else:
        assert command == "extract", command
        assert option("--strategy") == "complete_ways"
        assert os.path.exists(option("--polygon"))
        inside = {key for key, element in everything.items()
                  if key[0] == "node" and 10 <= float(element.get("lat")) <= 11
                  and 105 <= float(element.get("lon")) <= 107}
        chosen = [element for key, element in everything.items() if key in inside
                  or inside.intersection(_references(element))]
    _write(target, _with_references(chosen, everything))
    return ""


# --------------------------------------------------------------------------
# The servers
# --------------------------------------------------------------------------

class Slow(object):
    """A file that comes in ten pieces, one every `pause` seconds."""

    def __init__(self, content, pause):
        self.content = content
        self.pause = pause


class Servers(http.server.ThreadingHTTPServer):
    """Hands out `files`: path -> bytes, or a number for that status, or a
    text for a redirect to that path, or something Slow."""

    daemon_threads = True

    def __init__(self):
        self.files = {}
        self.asked = []
        self.github = GitHub()
        super().__init__(("127.0.0.1", 0), Handler)
        self.address = "http://127.0.0.1:%d" % self.server_address[1]
        self.thread = threading.Thread(target=self.serve_forever, args=(0.01,),
                                       daemon=True)
        self.thread.start()

    def close(self):
        self.shutdown()
        self.thread.join()
        self.server_close()


class Handler(http.server.BaseHTTPRequestHandler):

    def do_GET(self):
        if self.path.startswith("/github/"):
            return self.do_POST()
        self.server.asked.append(self.path)
        content = self.server.files.get(self.path, 404)
        if isinstance(content, str):
            return self.say(302, b"", content)
        if isinstance(content, int):
            return self.say(content, b"")
        if isinstance(content, Slow):
            return self.say(200, content.content, pause=content.pause)
        self.say(200, content)

    def do_POST(self):
        content = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.say(*self.server.github.answer(self.command, self.path[7:],
                                            self.headers, content))

    do_DELETE = do_PATCH = do_POST

    def say(self, status, content, location=None, pause=0):
        self.send_response(status)
        if location:
            if location.startswith("/"):
                location = self.server.address + location
            self.send_header("Location", location)
        if content[:1] in (b"{", b"["):
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        if not pause:
            self.wfile.write(content)
            return
        step = len(content) // 10 + 1
        try:
            for start in range(0, len(content), step):
                self.wfile.write(content[start:start + step])
                self.wfile.flush()
                time.sleep(pause)
        except OSError:
            pass                # nobody waits for the rest

    def log_message(self, *_):
        pass


class GitHub(object):
    """The releases of the repository me/roads, as the documentation of the
    REST interface describes them. Its addresses begin with /github."""

    def __init__(self):
        self.release = None     # its tag
        self.files = {}         # name: [id, state, content]
        self.last_id = 100
        self.asked = []
        # Called with the method, the path and what would be done. It may
        # return a status instead, before or after doing it.
        self.trouble = lambda method, path, act: act()

    def answer(self, method, path, headers, content):
        """(status, content) or (status, content, address of the content)."""
        self.asked.append((method, path))
        if path.startswith("/storage/"):
            # A signed address: it refuses a second kind of permission.
            if headers.get("Authorization"):
                return 400, b""
            return 200, self.by_id(path.split("/")[-1])[2]
        if path.startswith("/public/"):
            entry = self.files.get(path[8:])
            if entry is None or entry[1] != "uploaded":
                return 404, b""
            return 302, b"", "/github/storage/%d" % entry[0]
        if headers.get("Authorization") != "Bearer secret":
            return 401, b'{"message": "Bad credentials"}'
        assert headers["X-GitHub-Api-Version"] is None, "it would end one day"
        return self.trouble(method, path, lambda: self.act(
            method, path, headers, content))

    def by_id(self, number):
        for entry in self.files.values():
            if entry[0] == int(number):
                return entry
        return None

    def about(self, name):
        number, state, content = self.files[name]
        return {"id": number, "name": name, "state": state,
                "size": len(content), "url": self.api + "/assets/%d" % number}

    @property
    def api(self):
        return os.environ["GITHUB_API_URL"] + "/repos/me/roads/releases"

    def act(self, method, path, headers, content):
        place = urllib.parse.urlsplit(path)
        what = method + " " + place.path.replace("/api/repos/me/roads/", "")
        missing = 404, b'{"message": "Not Found"}'
        taken = 422, (b'{"message": "Validation Failed", "errors": '
                      b'[{"code": "already_exists"}]}')
        release = json.dumps({
            "id": 7, "upload_url": self.api.replace("/api/", "/uploads/")
            + "/7/assets{?name,label}"}).encode()
        if what == "POST releases":
            assert self.release is None
            about = json.loads(content)
            assert set(about) == {"tag_name", "name", "body"}
            self.release = about["tag_name"]
            return 201, release
        if self.release is None:
            return missing
        if what == "GET releases/tags/" + self.release:
            return 200, release
        if what == "GET releases/7/assets":
            assert place.query == "per_page=100"
            return 200, json.dumps([self.about(name)
                                    for name in self.files]).encode()
        if what == "POST /uploads/repos/me/roads/releases/7/assets":
            assert headers["Content-Type"] == "application/octet-stream"
            name = urllib.parse.parse_qs(place.query)["name"][0]
            if name in self.files:
                return taken
            self.last_id += 1
            self.files[name] = [self.last_id, "uploaded", content]
            return 201, json.dumps(self.about(name)).encode()
        entry = self.by_id(what.split("/")[-1])
        assert what.split(" ")[1].startswith("releases/assets/"), what
        if entry is None:
            return missing
        name = next(name for name in self.files if self.files[name] is entry)
        if method == "GET":
            assert headers["Accept"] == "application/octet-stream"
            return 302, b"", "/github/storage/%d" % entry[0]
        if method == "DELETE":
            del self.files[name]
            return 204, b""
        assert method == "PATCH", method
        wanted = json.loads(content)["name"]
        if wanted != name:
            if wanted in self.files:
                return taken
            self.files[wanted] = self.files.pop(name)
        return 200, json.dumps(self.about(wanted)).encode()

    def content(self, name):
        """What an app finds at the public address, None for nothing."""
        entry = self.files.get(name)
        return entry[2] if entry and entry[1] == "uploaded" else None


def road(osm, way_id, nodes, speed=None, highway="primary", version=1):
    tags = {"highway": highway}
    if speed:
        tags["maxspeed"] = str(speed)
    osm.way(way_id, nodes, tags, version=str(version))


def node(osm, node_id, lat, lon, tags=None, version=1):
    osm.node(node_id, lat, lon, tags, version=str(version))


def change(modified=None, deleted=None):
    """The file of an hour. The two parts are maps."""
    text = "<osmChange version='0.6'>"
    for name, osm in (("modify", modified), ("delete", deleted)):
        if osm is not None:
            inside = ElementTree.fromstring(osm.text())
            text += "<%s>%s</%s>" % (name, "".join(
                ElementTree.tostring(element, "unicode") for element in inside
                if element.tag in ("node", "way", "relation")), name)
    return gzip.compress((text + "</osmChange>").encode("utf-8"))


# --------------------------------------------------------------------------

def about_github(server):
    return {"GITHUB_API_URL": server.address + "/github/api",
            "GITHUB_REPOSITORY": "me/roads", "GITHUB_TOKEN": "secret"}


class HourlyTestCase(PackTestCase):
    """The extract is as old as the hour FIRST. Three more have passed."""

    def setUp(self):
        super().setUp()
        self.now = START + 3 * HOUR + 700
        self.server = Servers()
        self.addCleanup(self.server.close)
        self.output = self.path("output.txt")
        self.place = ("--to", self.path("out"))
        for target in (
                mock.patch.object(hourly, "RETRY_WAITS_S", (0, 0)),
                mock.patch.object(hourly, "HOURS",
                                  self.server.address + "/hour"),
                mock.patch.object(hourly, "EXTRACT",
                                  self.server.address + "/latest.osm.pbf"),
                mock.patch.object(hourly, "BORDER",
                                  self.server.address + "/vietnam.poly"),
                # These small maps have none of the roads in the table of the
                # project, and a pack without them would not be written.
                mock.patch.object(builder.published_limits, "read_table",
                                  return_value=[]),
                mock.patch.dict(os.environ, about_github(self.server),
                                GITHUB_OUTPUT=self.output)):
            target.start()
            self.addCleanup(target.stop)
        self.use_osmium()

        osm = OsmXml()
        node(osm, 1, 10.5, 106.0)
        node(osm, 2, 10.5, 106.01)
        node(osm, 3, 10.6, 106.0)
        node(osm, 4, 10.6, 106.01)
        node(osm, 20, 10.7, 106.0, LIGHT)
        node(osm, 21, 10.7, 106.1, STOP)
        for number, (lat, lon) in enumerate(((10.8, 106), (10.8, 106.1))):
            node(osm, 31 + number, lat, lon)
        road(osm, 10, (1, 2), speed=60)
        road(osm, 11, (3, 4))
        osm.way(30, (31, 32), {"building": "yes"}, version="1")
        self.put_extract(osm, START + 60)

        first = OsmXml()
        road(first, 10, (1, 2), speed=50, version=2)
        second = OsmXml()
        # A limit for a road that had none. Where its nodes are is not said.
        road(second, 11, (3, 4), speed=40, version=2)
        # A new road in France.
        node(second, 91, 48.0, 2.0)
        node(second, 92, 48.0, 2.1)
        road(second, 90, (91, 92), speed=50)
        third, gone = OsmXml(), OsmXml()
        node(third, 4, 10.6, 106.02, version=2)
        node(third, 40, 10.9, 106.0)
        node(third, 41, 10.9, 106.01)
        road(third, 12, (40, 41), speed=30, highway="residential")
        node(gone, 20, 10.7, 106.0, version=2)
        self.put_hour(0)
        self.put_hour(1, change(first))
        self.put_hour(2, change(second))
        self.put_hour(3, change(third, gone), newest=True)

    def use_osmium(self):
        patch = mock.patch.object(hourly, "osmium", fake_osmium)
        patch.start()
        self.addCleanup(patch.stop)

    def as_extract(self, osm, moment):
        text = osm.text()
        return text.replace("<osm ", '<osm said="%s" ' % hourly.text_of(
            moment), 1).encode("utf-8")

    def put_extract(self, osm, moment):
        blob = self.as_extract(osm, moment)
        self.server.files.update({
            "/latest.osm.pbf": "/vietnam-1.osm.pbf",
            "/vietnam-1.osm.pbf": blob,
            "/vietnam-1.osm.pbf.md5": hashlib.md5(
                blob).hexdigest().encode() + b"  vietnam-1.osm.pbf\n",
            "/vietnam.poly": BORDER.encode()})

    def state_text(self, after, number=None):
        moment = hourly.text_of(START + after * HOUR).replace(":", "\\:")
        return ("#a comment\nsequenceNumber=%d\ntimestamp=%s\n" % (
            FIRST + after if number is None else number, moment)).encode()

    def put_hour(self, after, content=None, newest=False):
        place = "/hour/%03d/%03d/%03d" % (
            FIRST // 10 ** 6, (FIRST + after) // 1000, (FIRST + after) % 1000)
        self.server.files[place + ".state.txt"] = self.state_text(after)
        if content is not None:
            self.server.files[place + ".osc.gz"] = content
        if newest:
            self.last_hour = after
            self.server.files["/hour/state.txt"] = self.state_text(after)

    def map_after_three_hours(self):
        osm = OsmXml()
        node(osm, 1, 10.5, 106.0)
        node(osm, 2, 10.5, 106.01)
        node(osm, 3, 10.6, 106.0)
        node(osm, 4, 10.6, 106.02, version=2)
        node(osm, 21, 10.7, 106.1, STOP)
        node(osm, 40, 10.9, 106.0)
        node(osm, 41, 10.9, 106.01)
        road(osm, 10, (1, 2), speed=50, version=2)
        road(osm, 11, (3, 4), speed=40, version=2)
        road(osm, 12, (40, 41), speed=30, highway="residential")
        return osm

    def state(self, **values):
        """Changes what the last run has left behind."""
        path = os.path.join(self.path("work"), "state.json")
        with open(path, encoding="ascii") as handle:
            state = json.load(handle)
        state.update(values)
        with open(path, "w", encoding="ascii") as handle:
            json.dump(state, handle)

    def let_hours_pass(self, first, last):
        """Hours in which nobody touches a road of Vietnam."""
        for after in range(first, last + 1):
            self.put_hour(after, change(OsmXml()), newest=after == last)

    def go(self, *arguments, now=None, by="itself"):
        """One run. Returns (exit code, printed text)."""
        printed = io.StringIO()
        arguments = ("--work", self.path("work"), "--history",
                     self.path("history.tsv"), "--started-by",
                     by) + self.place + arguments
        now = now or self.now
        when = mock.patch.object(hourly.time, "time", return_value=now)
        # An hour is there two minutes after its end.
        after = min(self.last_hour, int((now - START - 120) // HOUR))
        if self.server.files["/hour/state.txt"] != 503:
            self.server.files["/hour/state.txt"] = self.state_text(after)
        with contextlib.redirect_stdout(printed), \
                contextlib.redirect_stderr(printed), when:
            code = hourly.main(list(arguments))
        return code, printed.getvalue()

    def published(self, name="vn.wnpack"):
        with open(os.path.join(self.path("out"), name), "rb") as handle:
            return handle.read()

    def roads(self):
        """(limit, class, first point) of every road that is published."""
        found = []
        for line in self.published().decode().split("\n"):
            if line.startswith("W "):
                fields = line.split(" ")
                found.append((int(fields[1]), int(fields[6]),
                              int(fields[7]), int(fields[10])))
        return found

    def kinds(self):
        """The points that do not come from the table of the police."""
        return [line.split(" ")[1] for line in
                self.published().decode().split("\n")
                if line.startswith("P ") and "amera" not in line]

    def limits(self):
        return [entry[0] for entry in self.roads()]

    def outputs(self):
        with open(self.output, encoding="ascii") as handle:
            return handle.read().split()


class RoadsTests(HourlyTestCase):

    def test_the_first_run_takes_the_extract_and_all_hours_since(self):
        code, text = self.go()
        self.assertEqual(code, 0, text)
        # 50 instead of 60, the limit of the second hour with the bend of the
        # third one, the new road. France and the building are not there.
        self.assertEqual(self.roads(), [
            (50, 2, 1050000, 10601000), (40, 2, 1060000, 10602000),
            (30, 6, 1090000, 10601000)])
        self.assertEqual(self.kinds(), ["stopSign"], "the light is gone")
        self.assertEqual(
            pack_changes.timestamp_of(self.published()),
            hourly.text_of(START + 3 * HOUR))
        self.assertEqual(self.outputs(), ["line=new", "roads=changed"])
        self.assertEqual(sorted(os.listdir(self.path("work"))),
                         ["roads.osm.pbf", "state.json", "vietnam.poly"])
        # The hour before the extract is not fetched, and nothing twice.
        fetched = [path for path in self.server.asked if ".osc" in path]
        self.assertEqual(fetched, [
            "/hour/000/004/71%d.osc.gz" % number for number in (2, 3, 4)])

    def test_the_next_run_takes_only_what_is_new(self):
        self.go()
        self.server.asked.clear()
        os.remove(self.output)
        base = self.published()
        change_of_hour = OsmXml()
        road(change_of_hour, 12, (40, 41), speed=20, highway="residential",
             version=2)
        self.put_hour(4, change(change_of_hour), newest=True)
        code, text = self.go(now=self.now + HOUR)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.server.asked,
                         ["/hour/state.txt", "/hour/000/004/715.osc.gz"])
        self.assertEqual(self.limits(), [50, 40, 20])
        self.assertEqual(self.outputs(), ["roads=changed"])
        # The phone needs a few bytes for that.
        changes = self.published("vn.wnchanges")
        self.assertLess(len(changes), 800)
        self.assertEqual(pack_changes.Changes(changes).apply(base),
                         self.published())

    def test_hours_are_added_in_portions(self):
        with mock.patch.object(hourly, "HOURS_AT_ONCE", 2):
            code, text = self.go()
        self.assertEqual(code, 0, text)
        self.assertIn("added 2 hours", text)
        self.assertIn("added 1 hours", text)
        self.assertEqual(self.limits(), [50, 40, 30])

    def test_an_hour_that_is_added_twice_does_no_harm(self):
        """The run was cut off after the roads and before the state."""
        self.go()
        first = self.published()
        self.state(hour=FIRST, time=START)
        code, text = self.go()
        self.assertEqual(code, 0, text)
        self.assertEqual(self.published(), first)

    def test_a_damaged_file_is_not_taken(self):
        place = "/hour/000/004/713.osc.gz"
        whole = self.server.files[place]
        self.server.files[place] = whole[:len(whole) // 2]
        code, text = self.go(by="hand")
        self.assertEqual(code, 1, text)
        self.assertEqual(self.limits(), [60], "that is what the extract says")
        self.server.files[place] = whole
        code, text = self.go()
        self.assertEqual(code, 0, text)
        self.assertEqual(self.limits(), [50, 40, 30])

    def test_a_missing_hour_does_not_keep_the_ones_before_it(self):
        place = "/hour/000/004/713.osc.gz"
        whole = self.server.files.pop(place)
        code, text = self.go(by="hand")
        self.assertEqual(code, 1)
        self.assertIn("713.osc.gz: HTTP Error 404", text)
        self.assertEqual(self.limits(), [50])
        self.assertEqual(pack_changes.timestamp_of(self.published()),
                         hourly.text_of(START + HOUR))
        self.server.files[place] = whole
        code, text = self.go()
        self.assertEqual(code, 0, text)
        self.assertEqual(self.limits(), [50, 40, 30])


    def test_a_road_without_a_limit_gets_the_published_one(self):
        self.go()
        before = self.limits()
        new = OsmXml()
        node(new, 50, 10.65, 106.0)
        node(new, 51, 10.65, 106.01)
        new.way(14, (50, 51), {"highway": "primary", "name": "QL.22"},
                version="1")
        self.put_hour(4, change(new), newest=True)
        row = builder.published_limits.Row("\t".join((
            "Qu\u1ed1c l\u1ed9 22", "10.6500,106.0050", "", "50", "all",
            "2024", "", "", "tphcm-1/1", "x")), "2026-12-28")
        with mock.patch.object(builder.published_limits, "read_table",
                               return_value=[row]):
            code, text = self.go(now=self.now + HOUR)
        self.assertEqual(code, 0, text)
        # In the order of the pack, and 0 is the limit for cars: it has none.
        self.assertEqual(self.limits(), [before[0], before[1], 0, before[2]])
        self.assertIn(b"\nW 0 50 0 0 0 2 1065000 10600000 ",
                      self.published())


class WithOsmiumTests(RoadsTests):
    """The same with the real osmium-tool."""

    def use_osmium(self):
        if shutil.which("osmium") is None:
            self.skipTest("osmium-tool is not installed")

    def as_extract(self, osm, moment):
        source, target = self.write("a.osm", osm), self.path("a.osm.pbf")
        subprocess.run(
            ["osmium", "cat", source, "--overwrite", "-o", target,
             "--output-header",
             "osmosis_replication_timestamp=" + hourly.text_of(moment)],
            check=True)
        return self.read("a.osm.pbf")


class WhenToStartAnewTests(HourlyTestCase):

    def extracts(self):
        return self.server.asked.count("/vietnam-1.osm.pbf")

    def test_once_a_week(self):
        """Counted from the last start, not from the date of the extract."""
        self.go()
        self.let_hours_pass(4, 7 * 24 + 3)
        self.put_extract(self.map_after_three_hours(), START + 130 * HOUR)
        for later, times in ((2 * DAY, 1), (4 * DAY, 1), (6 * DAY, 1),
                             (7 * DAY, 1), (7 * DAY + 1, 2), (7.1 * DAY, 2)):
            code, text = self.go(now=self.now + later)
            self.assertEqual((code, self.extracts()), (0, times), text)
            self.assertEqual(self.limits(), [50, 40, 30])

    def test_when_too_many_hours_are_missing(self):
        self.go()
        for behind, times in ((hourly.MAX_HOURS_BEHIND, 1),
                              (hourly.MAX_HOURS_BEHIND + 1, 2)):
            self.state(hour=FIRST + 3 - behind)
            self.go(now=self.now + 7 * HOUR)
            self.assertEqual(self.extracts(), times)

    def test_when_the_filters_have_changed(self):
        self.go()
        self.state(filters=["w/highway"])
        code, text = self.go(by="hand")
        self.assertEqual((code, self.extracts()), (0, 2), text)

    def test_new_filters_begin_anew_without_anybody(self):
        """A run that nobody has started does it, too, as soon as the last
        extract is six hours old. Until then the published pack stays."""
        self.go()
        before = self.published()
        self.state(filters=["w/highway"])
        code, text = self.go(now=self.now + HOUR)
        self.assertEqual((code, self.extracts()), (0, 1), text)
        self.assertIn("a moment ago", text)
        self.assertEqual(self.published(), before)
        code, text = self.go(now=self.now + 7 * HOUR)
        self.assertEqual((code, self.extracts()), (0, 2), text)
        self.go(now=self.now + 8 * HOUR)
        self.assertEqual(self.extracts(), 2)

    def test_a_sign_that_forbids_a_turn(self):
        """It comes with the extract, and somebody changes it an hour later:
        that names the road and the junction, not where they are."""
        members = [("way", 11, "from"), ("node", 4, "via"), ("way", 11, "to")]
        osm = self.map_after_three_hours()
        osm.relation(50, members, {"type": "restriction",
                                   "restriction": "no_u_turn"}, version="1")
        # A road without a limit counts as well.
        osm.ways = [way[:2] + ({"highway": "service"},) + way[3:]
                    if way[0] == 11 else way for way in osm.ways]
        self.put_extract(osm, START + 3 * HOUR + 60)
        self.assertEqual(self.go()[0], 0)
        self.assertEqual(self.lines("out/vn.wnpack", "T "), [
            "T noUTurn 1060000 10602000 90 270 0 all always"])
        edit = OsmXml()
        edit.relation(50, members, {
            "type": "restriction", "except": "motorcycle",
            "restriction:conditional": "no_u_turn @ (06:00-09:00)"},
            version="2")
        self.put_hour(4, change(edit), newest=True)
        self.assertEqual(self.go(now=self.now + HOUR)[0], 0)
        self.assertEqual(self.extracts(), 1)
        self.assertEqual(self.lines("out/vn.wnpack", "T "), [
            "T noUTurn 1060000 10602000 90 270 0 cars 1234567/0600-0900"])

    def test_when_the_state_is_damaged(self):
        for content in (b"", b"{}", b"[]", b"null", b'{"hour": 1}'):
            self.go(by="hand")
            before = self.extracts()
            with open(os.path.join(self.path("work"), "state.json"),
                      "wb") as handle:
                handle.write(content)
            code, text = self.go(by="hand")
            self.assertEqual((code, self.extracts()), (0, before + 1), text)

    def test_not_again_and_again_when_the_folder_gets_lost(self):
        self.go()
        shutil.rmtree(self.path("work"))
        code, text = self.go(now=self.now + HOUR)
        self.assertEqual((code, self.extracts()), (0, 1), text)
        self.assertIn("a moment ago", text)
        self.assertEqual(self.go(by="schedule", now=self.now + HOUR)[0], 0)
        code, text = self.go(now=self.now + 7 * HOUR)
        self.assertEqual((code, self.extracts()), (0, 2), text)

    def test_the_old_roads_stay_when_the_new_start_fails(self):
        """And the next attempt waits a day: it is a large file."""
        self.go()
        self.let_hours_pass(4, 10 * 24)
        # It is fresh, so its checksum is all that speaks against it.
        self.put_extract(self.map_after_three_hours(), START + 7 * DAY)
        for later, times, checksum in (
                (0, 2, b"0" * 32 + b"  x\n"), (HOUR, 2, None),
                (23 * HOUR, 2, None), (25 * HOUR, 3, 503)):
            if checksum:
                self.server.files["/vietnam-1.osm.pbf.md5"] = checksum
            code, text = self.go(now=self.now + 8 * DAY + later)
            self.assertEqual((code, self.extracts()), (0, times), text)
            if checksum:
                self.assertIn("the old roads stay", text)
        self.assertEqual(self.limits(), [50, 40, 30])

    def break_a_new_start_off_at(self, name):
        """The extract is older than the roads. When its roads were kept under
        the hour of the old ones, all edits in between would be missing."""
        self.go()
        self.let_hours_pass(4, 7 * 24 + 4)
        edit = OsmXml()
        road(edit, 12, (40, 41), speed=20, highway="residential", version=2)
        self.put_hour(140, change(edit))
        for days in (2, 4, 6):
            self.go(now=self.now + days * DAY)
        self.assertEqual((self.limits(), self.extracts()), ([50, 40, 20], 1))
        self.put_extract(self.map_after_three_hours(), START + 130 * HOUR)
        later = self.now + 7 * DAY + 1
        with mock.patch.object(hourly.os, name, side_effect=OSError("no")):
            code, text = self.go(now=later, by="schedule")
        self.assertEqual((code, self.extracts()), (1, 2), text)
        self.server.files["/latest.osm.pbf"] = 503      # no second attempt
        code, text = self.go(now=later + HOUR)
        self.assertEqual((code, self.extracts()), (0, 2), text)
        self.assertEqual(self.limits(), [50, 40, 20])

    def test_a_new_start_without_room_for_the_roads(self):
        self.break_a_new_start_off_at("replace")

    def test_a_new_start_that_cannot_tidy_up(self):
        self.break_a_new_start_off_at("remove")

    def test_an_hour_without_room_for_the_roads(self):
        """The state must not name an hour that is not in the file."""
        self.go()
        edit = OsmXml()
        road(edit, 12, (40, 41), speed=20, highway="residential", version=2)
        self.put_hour(4, change(edit), newest=True)
        with mock.patch.object(hourly.os, "replace", side_effect=OSError("no")):
            code, text = self.go(now=self.now + HOUR, by="schedule")
        self.assertEqual(code, 1, text)
        code, text = self.go(now=self.now + HOUR + 60)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.limits(), [50, 40, 20])

    def test_an_extract_without_its_checksum(self):
        """The folder is new or lost. To insist on that small file would mean
        to fetch the large one again every hour."""
        del self.server.files["/vietnam-1.osm.pbf.md5"]
        code, text = self.go()
        self.assertEqual(code, 0, text)
        self.assertIn("::warning::the extract has no checksum", text)
        self.assertEqual(self.go()[0], 0)
        self.assertEqual(self.extracts(), 1)
        self.assertEqual(self.limits(), [50, 40, 30])

    def test_small_things_come_before_the_large_file(self):
        """Without roads every run would fetch it for nothing."""
        def nothing(*_):
            raise hourly.Passing("osmium-tool is not installed")

        with mock.patch.object(hourly, "osmium", nothing):
            self.assertEqual(self.go(by="hand")[0], 1)
        self.server.files["/vietnam.poly"] = 404
        self.assertEqual(self.go(by="hand")[0], 1)
        self.server.files["/vietnam.poly"] = b"half of a bor"
        code, text = self.go(by="hand")
        self.assertIn("is not a border", text)
        self.server.files["/vietnam.poly"] = BORDER.encode()
        self.place = "--release", "newest"
        self.server.github.trouble = lambda *_: (503, b"")
        self.assertEqual(self.go(by="hand")[0], 1)
        self.assertEqual(self.extracts(), 0)

    def test_an_extract_with_a_hole(self):
        """It has its checksum, but first all points and then two roads are not
        in it. The next one is good, and nobody waits a week for it."""
        self.go()
        self.let_hours_pass(4, 16 * 24)
        for days in (2, 4, 6):
            self.go(now=self.now + days * DAY)
        good, poor = self.map_after_three_hours(), OsmXml()
        node(poor, 1, 10.5, 106.0)
        node(poor, 2, 10.5, 106.01)
        road(poor, 10, (1, 2), speed=50, version=2)
        begin = self.now + 7 * DAY + 1
        for day, reason in enumerate(("ended with 2", "too much is gone")):
            self.put_extract(poor, START + (150 + 24 * day) * HOUR)
            for later in (0, HOUR, 23 * HOUR):
                code, text = self.go(now=begin + day * DAY + later)
                self.assertEqual((code, self.extracts()), (1, 2 + day), text)
                self.assertIn(reason, text)
                self.assertEqual(self.limits(), [50, 40, 30])
            node(poor, 21, 10.7, 106.1, STOP)
        self.put_extract(good, START + 200 * HOUR)
        for later, times in ((2 * DAY, 4), (4 * DAY, 4), (6 * DAY, 4),
                             (8 * DAY, 4), (9 * DAY, 4), (9 * DAY + 1, 5)):
            code, text = self.go(now=begin + later)
            self.assertEqual((code, self.extracts()), (0, times), text)
        self.assertEqual(self.limits(), [50, 40, 30])

    def test_when_no_new_start_works_for_weeks(self):
        """The data stays fresh all the same, but somebody has to know."""
        self.go()
        self.server.files["/latest.osm.pbf"] = 404
        self.let_hours_pass(4, 23 * 24)
        for days in range(2, 22, 2):
            code, text = self.go(now=self.now + days * DAY, by="schedule")
            self.assertEqual(code, 0, text)
        edit = OsmXml()
        road(edit, 12, (40, 41), speed=20, highway="residential", version=2)
        self.put_hour(21 * 24 + 6, change(edit))
        code, text = self.go(now=self.now + 22 * DAY, by="schedule")
        self.assertEqual(code, 1, text)
        self.assertIn("could not start anew since", text)
        self.assertEqual(self.limits(), [50, 40, 20])

    def test_an_extract_that_is_too_old(self):
        """Geofabrik has stood still for a week."""
        self.go()
        self.let_hours_pass(4, 8 * 24)
        later = self.now + 8 * DAY - 3 * HOUR
        code, text = self.go(now=later)
        self.assertEqual((code, self.extracts()), (0, 2), text)
        self.assertIn("too long ago", text)
        self.assertEqual(self.limits(), [50, 40, 30])
        # It is better than nothing.
        shutil.rmtree(self.path("work"))
        code, text = self.go(now=later + 7 * HOUR)
        self.assertEqual((code, self.extracts()), (0, 3), text)
        self.assertIn("nothing new", text)

    def test_an_extract_without_a_date_is_not_taken(self):
        blob = self.as_extract(OsmXml(), START).replace(b"said", b"sagt")
        self.server.files["/vietnam-1.osm.pbf"] = blob
        self.server.files["/vietnam-1.osm.pbf.md5"] = (
            hashlib.md5(blob).hexdigest().encode())
        code, text = self.go(by="hand")
        self.assertEqual(code, 1)
        self.assertIn("the data state of the file is not known", text)

    def test_the_hour_of_an_extract(self):
        """Also when OpenStreetMap left hours out and the numbers shifted."""
        with contextlib.redirect_stdout(io.StringIO()):
            newest = hourly.read_hour(hourly.HOURS + "/state.txt")
            for moment, number in ((0, 0), (60, 0), (HOUR - 1, 0), (HOUR, 1),
                                   (3 * HOUR, 3), (9 * HOUR, 3)):
                found = hourly.last_hour_within(START + moment, newest)
                self.assertEqual(found.number, FIRST + number, moment)
        # Hour 2 was never made: the third one now has the number of it.
        self.put_hour(-1)
        self.server.files["/hour/000/004/713.state.txt"] = self.state_text(
            3, FIRST + 2)
        self.server.files["/hour/state.txt"] = self.state_text(3, FIRST + 2)
        newest = hourly.read_hour(hourly.HOURS + "/state.txt")
        for moment, number in ((60, 0), (HOUR, 1), (2 * HOUR, 1),
                               (3 * HOUR, 2)):
            found = hourly.last_hour_within(START + moment, newest)
            self.assertEqual(found.number, FIRST + number, moment)


class SlowTests(HourlyTestCase):
    """Bytes that keep coming, but far too few of them. GitHub would end the
    job after 55 minutes, and everything it has done would be lost."""

    def slow(self, path):
        self.server.files[path] = Slow(self.server.files[path], 0.5)

    def test_the_extract(self):
        self.go()
        self.let_hours_pass(4, 8 * 24)
        self.slow("/vietnam-1.osm.pbf")
        began = time.monotonic()
        with mock.patch.object(hourly, "LONGEST_S", 1):
            code, text = self.go(now=self.now + 7.5 * DAY)
        self.assertLess(time.monotonic() - began, 4)
        self.assertEqual(code, 0, text)
        self.assertRegex(text, "old roads stay .* too slow, [0-9]+ bytes")
        self.assertEqual(self.limits(), [50, 40, 30])

    def test_an_hour(self):
        self.go()
        for after, speed in ((4, 20), (5, 10), (6, 15)):
            edit = OsmXml()
            road(edit, 12, (40, 41), speed=speed, version=after)
            self.put_hour(after, change(edit), newest=True)
        place = "/hour/000/004/716.osc.gz"
        whole = self.server.files[place]
        self.slow(place)
        with mock.patch.object(hourly, "FETCH_S", 1):
            code, text = self.go(by="hand", now=self.now + 3 * HOUR)
        self.assertEqual(code, 1)
        self.assertIn("too slow", text)
        self.assertEqual(self.limits(), [50, 40, 20], "one hour got through")
        self.server.files[place] = whole
        self.go(now=self.now + 3 * HOUR)
        self.assertEqual(self.limits(), [50, 40, 15])


class PublishTests(PackTestCase):
    """What a phone finds. Every pack here is small and made by hand."""

    def pack(self, hours, limits=(60, 50, 40), turns=None):
        """Without a number of turns it is a pack of the time before them."""
        moment = START + hours * HOUR
        lines = ["WNPACK 1", "H region VN",
                 "H generated " + hourly.text_of(moment)[:10],
                 "H osm_timestamp " + hourly.text_of(moment),
                 "H points 1", "H ways %d" % len(limits),
                 "P stopSign 1 1 0 -1"]
        lines += ["W %d %d" % (limit, number)
                  for number, limit in enumerate(limits)]
        if turns is not None:
            lines.insert(6, "H turns %d" % turns)
            lines += ["T noUTurn %d 1 0 180 0 all always" % number
                      for number in range(turns)]
        return ("\n".join(lines) + "\n").encode()

    def publish(self, pack, **options):
        place = hourly.Folder(self.path("out"))
        with contextlib.redirect_stdout(io.StringIO()):
            return hourly.publish(pack, place, **options)

    def names(self):
        return sorted(os.listdir(self.path("out")))

    def out(self, name):
        with open(os.path.join(self.path("out"), name), "rb") as handle:
            return handle.read()

    def check(self, pack):
        """Whoever follows the changes gets the new pack."""
        read = pack_changes.Changes(self.out("vn.wnchanges"))
        self.assertEqual(read.apply(self.out(read.base.name)), pack)
        self.assertEqual(self.out("vn.wnpack"), pack)
        return read

    def test_the_pack_of_the_app_is_the_first_base(self):
        """Then nobody has to fetch the whole one."""
        first = self.pack(-30, (60, 50, 30))
        self.assertTrue(self.publish(self.pack(0), first=first))
        read = self.check(self.pack(0))
        self.assertTrue(read.base.fits(first))
        self.assertEqual(self.names(),
                         [read.base.name, "vn.wnchanges", "vn.wnpack"])
        self.assertRegex(read.base.name, hourly.BASE_RE)

    def test_without_it_the_first_pack_is_its_own_base(self):
        self.assertTrue(self.publish(self.pack(0)))
        self.assertEqual(self.check(self.pack(0)).hunks, [])

    def test_the_base_stays_while_the_changes_are_small(self):
        self.publish(self.pack(0))
        base = self.check(self.pack(0)).base
        for hour in range(1, 4):
            pack = self.pack(hour * 1000, (60, 50, 40 + hour))
            self.assertTrue(self.publish(pack, first=self.pack(-30)))
            self.assertEqual(self.check(pack).base, base)
        self.assertEqual(len(self.names()), 3)

    def test_an_hour_without_a_change_publishes_nothing(self):
        self.publish(self.pack(0))
        self.assertFalse(self.publish(self.pack(5)))
        self.assertFalse(self.publish(self.pack(48)), "also on another day")
        self.check(self.pack(0))

    def test_when_the_changes_get_long_the_published_pack_is_the_base(self):
        """An app that is up to date has it already."""
        limits = [50] * 40
        self.publish(self.pack(0, limits))
        for hour in (1, 3, 5):
            limits[hour * 5:hour * 5 + 10] = [30 + hour] * 10
            last = self.pack(hour, limits)
            self.publish(last)
            limits[0] += 10
            pack = self.pack(hour + 1, limits)
            with mock.patch.object(hourly, "MAX_CHANGES_BYTES", 300):
                self.publish(pack)
            self.assertTrue(self.check(pack).base.fits(last))
            self.assertEqual(len(self.names()), 4, "one older base stays")

    def test_too_much_at_once_makes_the_new_pack_the_base(self):
        self.publish(self.pack(0))
        with mock.patch.object(hourly, "MAX_CHANGES_BYTES", 100):
            self.publish(self.pack(1, (60, 50, 41)))
        self.assertEqual(self.check(self.pack(1, (60, 50, 41))).hunks, [])

    def test_the_first_hour_with_turns(self):
        """They are too many for the changes, so everybody fetches the new
        pack once. From then on the changes are small again."""
        self.publish(self.pack(0))
        first, second = self.pack(1, turns=5000), self.pack(2, turns=4999)
        self.publish(first)
        read = self.check(first)
        self.assertEqual(read.hunks, [])
        self.assertTrue(read.base.fits(first))
        self.publish(second)
        read = self.check(second)
        self.assertTrue(read.base.fits(first))
        self.assertLess(len(self.out("vn.wnchanges")), 500)
        # Whatever happens to the relations, the points do not hide it.
        with self.assertRaisesRegex(hourly.Refused, "3749 turns"):
            self.publish(self.pack(3, turns=3749))
        with self.assertRaisesRegex(hourly.Refused, "0 turns"):
            self.publish(self.pack(3))

    def test_the_base_in_use_stays_whatever_the_others_are_called(self):
        self.publish(self.pack(0))
        for year in (2098, 2099):
            with open(os.path.join(self.path("out"),
                                   "vn-%d0101T000000Z.wnpack" % year), "wb"):
                pass
        self.publish(self.pack(1, (60, 50, 41)))
        self.check(self.pack(1, (60, 50, 41)))
        self.assertEqual(len(self.names()), 4)

    def test_two_packs_of_the_same_hour(self):
        """An app takes only what is newer, and a camera should not wait."""
        self.publish(self.pack(0))
        for seconds in (1, 2):
            pack = self.pack(0, (60, 50, 40 + seconds))
            self.assertTrue(self.publish(pack))
            self.assertFalse(self.publish(pack))
            moment = hourly.text_of(START + seconds).encode()
            self.check(pack.replace(b"H osm_timestamp 2026-12-25T00:00:00Z",
                                    b"H osm_timestamp " + moment))
        self.publish(self.pack(1, (60, 50, 40)))
        self.check(self.pack(1, (60, 50, 40)))

    def test_roads_that_are_older_are_not_published(self):
        """The folder was lost, and there was no time for all hours."""
        self.publish(self.pack(5))
        with self.assertRaisesRegex(hourly.Passing, "published is newer"):
            self.publish(self.pack(4, (60, 50, 41)))
        self.check(self.pack(5))

    def test_what_is_damaged_or_missing_is_replaced(self):
        for name in ("base", "vn.wnchanges", "vn.wnpack"):
            for content in (None, b"rubbish\n", self.pack(0, (60, 50, 41))):
                shutil.rmtree(self.path("out"), ignore_errors=True)
                self.publish(self.pack(0))
                target = os.path.join(self.path("out"), (
                    self.check(self.pack(0)).base.name if name == "base"
                    else name))
                os.remove(target)
                if content is not None:
                    with open(target, "wb") as handle:
                        handle.write(content)
                with self.subTest(name, content=content):
                    self.assertTrue(self.publish(self.pack(1)))
                    # What the phones have stays, the files are made anew.
                    self.check(self.pack(0))
                    self.assertFalse(self.publish(self.pack(2)))

    def test_without_the_whole_pack_the_changes_tell_what_was_in_it(self):
        """A loss was accepted, and then vn.wnpack got lost. The pack of the
        app is from before the loss, so it is no measure any more."""
        first = self.pack(-30)
        self.publish(self.pack(0, (60, 50)), first=first, accept_loss=True)
        os.remove(os.path.join(self.path("out"), "vn.wnpack"))
        self.assertTrue(self.publish(self.pack(1, (60, 51)), first=first))
        self.check(self.pack(1, (60, 51)))

    def test_when_only_the_changes_got_through(self):
        """The phones are ahead of vn.wnpack then, and take only what is newer
        than what they have."""
        write = hourly.Folder.write

        def only_small(place, name, content):
            if name == "vn.wnpack":
                raise hourly.Passing("it broke off")
            write(place, name, content)

        for ahead, then, moment in (
                ((60, 50, 41), (2, (60, 50, 40)), 2 * HOUR),    # taken back
                ((60, 50, 41), (1, (60, 50, 42)), HOUR + 1),    # a new camera
                ((60, 50, 41), (2, (60, 50, 41)), HOUR),        # nothing new
                ((60, 50), (2, (60, 51)), 2 * HOUR)):           # a loss
            shutil.rmtree(self.path("out"), ignore_errors=True)
            self.publish(self.pack(0))
            with mock.patch.object(hourly.Folder, "write", only_small), \
                    self.assertRaises(hourly.Passing):
                self.publish(self.pack(1, ahead), accept_loss=True)
            if len(ahead) == 3:
                with self.assertRaises(hourly.Refused):
                    self.publish(self.pack(2, (60, 50)))
            with self.subTest(ahead=ahead, then=then):
                pack = self.pack(*then)
                self.assertTrue(self.publish(pack))
                self.check(re.sub(rb"(?<=osm_timestamp ).*", hourly.text_of(
                    START + moment).encode(), pack))
                self.assertFalse(self.publish(self.pack(3, then[1])))

    def test_changes_that_do_not_come_out_are_made_anew(self):
        """Their head is right, so the base can stay."""
        self.publish(self.pack(0))
        self.publish(self.pack(1, (60, 50, 41)))
        base = self.check(self.pack(1, (60, 50, 41))).base
        good = self.out("vn.wnchanges")
        with open(os.path.join(self.path("out"), "vn.wnchanges"),
                  "wb") as handle:
            handle.write(good.replace(b"W 41 2", b"W 43 2"))
        self.assertTrue(self.publish(self.pack(2, (60, 50, 41))))
        self.assertEqual(self.check(self.pack(1, (60, 50, 41))).base, base)

    def test_a_great_loss_is_not_published_unless_it_is_wanted(self):
        for first, last in ((None, self.pack(0)), (self.pack(0), None)):
            shutil.rmtree(self.path("out"), ignore_errors=True)
            if last:
                self.publish(last)
            smaller = self.pack(1, (60, 50))
            with self.assertRaisesRegex(hourly.Trouble, "33.3 percent"):
                self.publish(smaller, first=first)
            self.assertTrue(self.publish(smaller, first=first,
                                         accept_loss=True))
            self.check(smaller)
            # The next runs compare with what is published now.
            self.assertTrue(self.publish(self.pack(2, (60, 51)), first=first))


class ReleaseTests(unittest.TestCase):

    def setUp(self):
        server = Servers()
        self.addCleanup(server.close)
        self.github = server.github
        for target in (mock.patch.dict(os.environ, about_github(server)),
                       mock.patch.object(hourly, "RETRY_WAITS_S", (0, 0))):
            target.start()
            self.addCleanup(target.stop)
        self.place = hourly.Release("newest")

    def test_from_the_first_file_to_the_last(self):
        self.assertEqual(self.place.names(), set())
        self.assertEqual(self.github.release, "newest")
        self.place.write("a", b"1")
        self.place.write("b", b"2")
        self.place.write("b", b"three")
        self.assertEqual(self.place.names(), {"a", "b"})
        self.assertEqual(self.place.read("b"), b"three")
        self.place.remove("a")
        self.assertEqual(hourly.Release("newest").names(), {"b"})

    def test_a_broken_upload_takes_nothing_away(self):
        """GitHub: "This may leave an empty asset with a state of starter."
        It holds its name, and the next upload would be refused."""
        self.place.names()
        self.place.write("a", b"old")

        def trouble(method, path, act):
            status = act()
            if method == "POST" and status[0] == 201:
                self.github.files[path.split("=")[-1]][1:] = "starter", b""
                return 502, b""
            return status

        self.github.trouble, well = trouble, self.github.trouble
        with self.assertRaises(hourly.Passing):
            self.place.write("a", b"new")
        self.assertEqual(self.github.content("a"), b"old")
        self.assertEqual(sorted(self.github.files), ["a", "new-a"])
        self.github.trouble = well
        place = hourly.Release("newest")
        self.assertEqual(place.names(), {"a"})
        self.assertEqual(sorted(self.github.files), ["a"])
        place.write("a", b"new")
        self.assertEqual(self.github.content("a"), b"new")

    def test_a_run_that_was_cut_off_before_its_last_request(self):
        """The old file is gone, and the new one only lacks its name."""
        self.place.write("a", b"new")
        self.github.files["new-a"] = self.github.files.pop("a")
        place = hourly.Release("newest")
        self.assertEqual(place.names(), {"a"})
        self.assertEqual(place.read("a"), b"new")
        self.assertEqual(self.github.content("a"), b"new")

    def test_an_answer_that_gets_lost(self):
        """GitHub has done it, and nobody has heard of it."""
        self.place.names()
        for lost in range(1, 8):
            count = []

            def trouble(method, path, act):
                count.append(method)
                answer = act()
                return (502, b"") if len(count) == lost else answer

            self.github.trouble = trouble
            with self.subTest(lost):
                self.place.write("a", b"%d" % lost)
                self.assertEqual(self.github.content("a"), b"%d" % lost)
                self.assertEqual(list(self.github.files), ["a"])
        self.assertLess(len(count), lost, "every request was lost once")

    def test_a_large_file_may_take_longer_than_an_answer(self):
        """While a file is sent, Python counts the time of all of it."""
        limits = {}
        real = urllib.request.urlopen

        def urlopen(request, timeout):
            limits.setdefault(request.data is None, set()).add(timeout)
            return real(request, timeout=timeout)

        with mock.patch.object(urllib.request, "urlopen", urlopen):
            self.place.write("a", b"1" * 20000)
            self.place.read("a")
        self.assertEqual(limits, {True: {60}, False: {60, 300}},
                         "the few bytes of a new name are gone at once")

    def test_a_release_is_only_made_when_github_says_that_there_is_none(self):
        for status in (503, 403):
            self.github.asked.clear()
            self.github.trouble = lambda *_: (
                status, b'{"message": "Not now, thank you"}')
            with self.assertRaisesRegex(hourly.Passing, "Not now, thank you"):
                self.place.names()
            self.assertEqual({method for method, _ in self.github.asked},
                             {"GET"})

    def test_what_has_to_be_in_the_environment(self):
        for name in ("GITHUB_TOKEN", "GITHUB_REPOSITORY"):
            with mock.patch.dict(os.environ):
                del os.environ[name]
                with self.assertRaisesRegex(hourly.Trouble, name):
                    hourly.Release("newest")


class TroubleTests(HourlyTestCase):
    """Which runs fail. For those of the schedule that is a mail."""

    def codes(self, day, by="schedule"):
        """Of some runs on this day. The first one is made on day 0."""
        return [self.go(now=START + day * DAY + hour * HOUR + 700, by=by)[0]
                for hour in (0, 1, 2, 14)]

    def test_a_server_that_rests_is_no_failure(self):
        self.go()
        self.server.files["/hour/state.txt"] = 503
        code, text = self.go(now=self.now + HOUR)
        self.assertEqual(code, 0)
        self.assertIn("::warning::not up to date", text)
        code, _ = self.go(by="hand", now=self.now + HOUR)
        self.assertEqual(code, 1, "somebody is looking")

    def test_a_long_rest_is_said_once_a_day(self):
        self.go()
        self.server.files["/hour/state.txt"] = 503
        self.assertEqual(self.codes(1), [0, 0, 0, 1], "only then a day")
        self.assertEqual(self.outputs(), ["line=new"] + ["roads=changed"] * 2,
                         "the next run has to know of the mail")
        self.assertEqual(self.codes(2), [0, 0, 0, 1])
        self.assertEqual(self.codes(3, by="itself"), [1, 1, 1, 1])
        self.assertEqual(self.codes(4), [1, 0, 0, 0])

    def test_without_roads_nothing_is_kept_and_somebody_hears_of_it(self):
        """An empty folder must not take the place of good roads that only
        could not be fetched."""
        self.server.files["/vietnam-1.osm.pbf"] = 503
        code, text = self.go(by="schedule")
        self.assertEqual(code, 1, text)
        self.assertFalse(os.path.exists(self.output))

    def test_the_page_names_the_server_that_is_the_cause(self):
        """The roads began anew, and the hours do not come. So the last word
        is that they are too old, and that alone would help nobody."""
        self.let_hours_pass(4, 9)
        edit = OsmXml()
        road(edit, 12, (40, 41), speed=20, highway="residential", version=2)
        self.put_hour(5, change(edit))
        self.go(now=self.now + 6 * HOUR)
        self.assertEqual(self.limits(), [50, 40, 20])
        self.put_extract(self.map_after_three_hours(), START + 3 * HOUR)
        shutil.rmtree(self.path("work"))
        for path in self.server.files:
            if path.endswith(".osc.gz"):
                self.server.files[path] = 503
        code, text = self.go(by="hand", now=self.now + 6 * HOUR)
        self.assertEqual(code, 1)
        self.assertRegex(text, "::warning::the newest hours are missing: "
                               "http.*osc.gz: HTTP Error 503")
        self.assertIn("::warning::not up to date: the roads are of", text)

    def test_a_file_that_github_names_but_cannot_hand_out(self):
        """It is replaced like one that is not there."""
        self.place = "--release", "newest"
        self.go()
        github = self.server.github
        self.assertEqual(len(github.files), 3)
        for after, name in enumerate(sorted(github.files), 4):
            lost = "/assets/%d" % github.files[name][0]
            github.trouble = lambda method, path, act: (
                (404, b'{"message": "Not Found"}')
                if method == "GET" and path.endswith(lost) else act())
            edit = OsmXml()
            limit = 30 + 10 * after     # not on the map so far
            road(edit, 12, (40, 41), speed=limit, version=after)
            self.put_hour(after, change(edit), newest=True)
            code, text = self.go(now=START + after * HOUR + 700)
            self.assertEqual(code, 0, text)
            read = pack_changes.Changes(github.content("vn.wnchanges"))
            pack = read.apply(github.content(read.base.name))
            self.assertEqual(pack, github.content("vn.wnpack"))
            self.assertIn(b"\nW %d " % limit, pack)

    def test_a_bug_leaves_its_place_in_the_log(self):
        with mock.patch.object(hourly.Roads, "build", side_effect=ValueError):
            self.assertIn("Traceback", self.go()[1])

    def test_openstreetmap_has_no_new_hours(self):
        """Its server answers, always the same."""
        self.go()
        self.assertEqual(self.codes(1), [0, 0, 0, 1])
        self.assertEqual(self.codes(2, by="itself"), [1, 1, 1, 1])
        self.let_hours_pass(4, 90)
        self.assertEqual(self.codes(3), [0, 0, 0, 0])

    def test_nothing_can_be_published(self):
        """Every hour gets as far as the last step."""
        self.place = "--release", "newest"
        self.go()
        edit = OsmXml()
        road(edit, 12, (40, 41), speed=20, version=2)
        self.put_hour(4, change(edit), newest=True)
        self.let_hours_pass(5, 70)
        well = self.server.github.trouble
        self.server.github.trouble = lambda method, path, act: (
            (403, b"") if method == "POST" else act())
        self.assertEqual(self.codes(1), [0, 0, 0, 1])
        self.assertEqual(self.codes(2), [0, 0, 0, 1])
        self.server.github.trouble = well
        self.assertEqual(self.go(by="hand", now=START + 63 * HOUR)[0], 0)
        self.assertIn(b"W 20 ", self.server.github.content("vn.wnpack"))

    def test_a_real_trouble_is_said_once_a_day(self):
        self.go()
        for day, problem in ((1, hourly.Trouble), (3, ValueError)):
            with mock.patch.object(hourly.Roads, "build",
                                   side_effect=problem("##[error]x")):
                self.assertEqual(self.codes(day), [1, 0, 0, 0])
                self.assertEqual(self.codes(day, by="itself"), [1, 1, 1, 1])
                code, text = self.go(by="hand")
                self.assertEqual(code, 1)
                self.assertIn("::warning::not up to date: # #[error]x", text)
                self.assertNotIn("##[", text)

    def test_a_server_cannot_give_orders(self):
        """GitHub's runner obeys a line that begins with two colons."""
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            hourly.warn("503\r::set-output name=roads::changed\n::error::x "
                        "##[error]y##[error]z")
        self.assertEqual(
            printed.getvalue(), "::warning::503 ::set-output "
            "name=roads::changed ::error::x # #[error]y# #[error]z\n")

    def test_the_hours_are_kept_when_the_pack_cannot_be_made(self):
        with mock.patch.object(hourly.Roads, "build",
                               side_effect=hourly.Trouble("x")):
            self.go()
        self.assertEqual(self.outputs(), ["roads=changed"])
        self.server.asked.clear()
        code, text = self.go()
        self.assertEqual(code, 0, text)
        self.assertEqual(self.server.asked, ["/hour/state.txt"])
        self.assertEqual(self.limits(), [50, 40, 30])

    def test_what_is_there_is_published_while_openstreetmap_rests(self):
        """For example a new camera."""
        self.go()
        before = self.published("vn.wnchanges")
        os.remove(os.path.join(self.path("out"), "vn.wnchanges"))
        self.server.files["/hour/state.txt"] = 503
        code, _ = self.go(by="hand", now=self.now + HOUR)
        self.assertEqual(code, 1)
        self.assertEqual(self.published("vn.wnchanges"), before)

    def test_a_pack_that_lost_too_much_waits_for_a_word(self):
        self.go()
        gone = OsmXml()
        for way in (11, 12):
            road(gone, way, (3, 4), version=9)
        self.put_hour(4, change(None, gone), newest=True)
        later = self.now + HOUR
        code, text = self.go(by="hand", now=later)
        self.assertEqual(code, 1)
        self.assertIn("too much is gone since", text)
        self.assertEqual(self.limits(), [50, 40, 30])
        code, text = self.go("--accept-loss", now=later, by="hand")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.limits(), [50])
        code, text = self.go(now=later + HOUR)
        self.assertEqual(code, 0)
        self.assertNotIn("too much", text)
        with self.assertRaises(SystemExit):
            self.go("--accept-loss")

    def test_a_changed_tool_has_to_pass_the_tests(self):
        folder = self.path("tests")
        os.mkdir(folder)

        def write_test(says):
            with open(os.path.join(folder, "test_it.py"), "w",
                      encoding="ascii") as handle:
                handle.write("import os, unittest\n"
                             "class T(unittest.TestCase):\n"
                             "    def test(self):\n"
                             "        os.environ.get('GITHUB_TOKEN') and 1 / 0\n"
                             "        %s\n" % says)

        def tools(digest):
            return mock.patch.object(hourly, "digest_of_the_tools",
                                     return_value=digest)

        write_test("assert False, 'broken tool'")
        with tools("one"):
            code, text = self.go("--tests", folder, by="hand")
        self.assertEqual(code, 1)
        self.assertIn("broken tool", text)
        self.assertFalse(os.path.exists(self.path("out")))
        write_test("pass")
        for digest, times in (("one", 1), ("one", 0), ("two", 1)):
            with tools(digest):
                code, text = self.go("--tests", folder, by="hand")
            self.assertEqual((code, text.count("Ran 1 test")), (0, times),
                             text)

    def test_every_tool_and_table_counts(self):
        digest = hourly.digest_of_the_tools()
        self.assertEqual(hourly.digest_of_the_tools(), digest)
        here = os.path.dirname(os.path.abspath(hourly.__file__))
        copy = self.path("Tools")
        for name in ("hourly.py", "cameras/vn_official.tsv",
                     "tests/test_hourly.py"):
            target = os.path.join(copy, name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(here, name), target)
        with mock.patch.object(hourly, "__file__",
                               os.path.join(copy, "hourly.py")):
            found = {hourly.digest_of_the_tools()}
            for folder, _, names in os.walk(copy):
                for name in names:
                    with open(os.path.join(folder, name), "ab") as handle:
                        handle.write(b"\n")
                    found.add(hourly.digest_of_the_tools())
        self.assertEqual(len(found), 4)

    def test_a_line_a_week(self):
        """Also when no new extract can be had."""
        def lines():
            return self.read("history.tsv").decode().splitlines()
        self.go()
        self.assertEqual(len(lines()), 2)
        self.assertEqual(lines()[0] + "\n", hourly.HISTORY_HEAD)
        self.assertEqual(lines()[1].split("\t")[:2], [
            hourly.text_of(self.now), hourly.text_of(START + 3 * HOUR)])
        self.assertEqual(lines()[1].split("\t")[3], "3")
        self.go(now=self.now + 6 * DAY)
        self.assertEqual(len(lines()), 2)
        self.server.files["/vietnam-1.osm.pbf"] = 503
        for days, number in ((7.5, 2), (8, 3), (9, 3)):
            self.go(now=self.now + days * DAY)
            self.assertEqual(len(lines()), number)

    def test_a_line_that_cannot_be_pushed(self):
        """The data stays fresh, but in the end GitHub would switch the
        schedule off. So somebody hears of it, once a day."""
        self.go()
        self.let_hours_pass(4, 13 * 24)
        for days in (2, 4, 6):
            self.go(now=self.now + days * DAY)
        pushed = self.read("history.tsv")
        for days, codes in ((8, [0, 0, 0]), (9, [1, 0, 0]), (10, [1, 0, 0])):
            for hours, expected in zip((0, 1, 14), codes):
                os.remove(self.output)
                code, text = self.go(
                    now=self.now + days * DAY + hours * HOUR, by="schedule")
                self.assertEqual(code, expected, text)
                self.assertIn("line=new", self.outputs(), "it is tried again")
                with open(self.path("history.tsv"), "wb") as handle:
                    handle.write(pushed)
        self.assertIn("no line could be pushed since 2026-12-25", text)
        self.assertEqual(self.go(now=self.now + 10.7 * DAY)[0], 0)
        code, text = self.go(now=self.now + 12.5 * DAY, by="schedule")
        self.assertEqual(code, 0, "it was switched off, nobody tried: " + text)

    def test_a_line_that_cannot_be_pushed_while_the_folder_gets_lost(self):
        """Then only the published data tell that somebody was at work."""
        self.go()
        pushed = self.read("history.tsv")
        self.let_hours_pass(4, 13 * 24)
        for days, expected in ((8.5, 0), (9, 1), (9.5, 1), (12, 0)):
            osm = self.map_after_three_hours()      # somebody edits all day
            road(osm, 13, (1, 3), speed=int(days * 10))
            self.put_extract(osm, START + int((days - 0.5) * DAY))
            shutil.rmtree(self.path("work"))
            with open(self.path("history.tsv"), "wb") as handle:
                handle.write(pushed)
            code, text = self.go(now=self.now + days * DAY, by="schedule")
            self.assertEqual(code, expected, text)
            self.assertIn(b"\n", self.read("history.tsv")[len(pushed):])

    def test_without_osmium_there_is_a_plain_word(self):
        with mock.patch.object(hourly, "osmium", OSMIUM), \
                mock.patch.object(hourly.subprocess, "run",
                                  side_effect=FileNotFoundError):
            code, text = self.go(by="hand")
        self.assertEqual(code, 1)
        self.assertIn("osmium-tool is not installed", text)


OSMIUM = hourly.osmium


class Killed(BaseException):
    """GitHub ends the job, and nobody tidies up."""


class Phone(object):
    """An app that looks after every single step of a publication."""

    def __init__(self, github, pack):
        self.github = github
        self.pack = self.base = pack

    def look(self):
        blob = self.github.content("vn.wnchanges")
        if blob is None:
            return              # the moment between two requests
        changes = pack_changes.Changes(blob)
        if changes.timestamp <= pack_changes.timestamp_of(self.pack):
            return
        for base in (self.base, self.pack,
                     self.github.content(changes.base.name)):
            if base is not None and changes.base.fits(base):
                self.pack, self.base = changes.apply(base), base
                return
        raise AssertionError("the base %s is not there" % changes.base.name)


class ManyHoursTests(HourlyTestCase):
    """Days in which hardly anything works. Whatever breaks off, a phone never
    gets a wrong pack, and when the servers are well again all is there."""

    def setUp(self):
        super().setUp()
        self.place = "--release", "newest"
        self.github = self.server.github
        self.cache_rests = False
        self.limit_of = {}          # way: limit
        self.version_of = {}
        osm = OsmXml()
        node(osm, 1, 10.7, 106.1, STOP)
        for way in range(100, 140):
            self.new_road(osm, way, 50)
        self.put_extract(osm, START + 60)
        self.last = 0
        for after in (1, 2, 3):
            self.put_hour(after, change(OsmXml()), newest=True)

    def new_road(self, osm, way, limit):
        for number in (0, 1):
            node(osm, way * 10 + number, 10.5,
                 106 + way / 1000 + number / 9999)
        self.limit_of[way] = limit
        self.version_of[way] = 1
        road(osm, way, (way * 10, way * 10 + 1), speed=limit)

    def edit(self, chance):
        """What people do to the map within an hour."""
        modified, deleted = OsmXml(), OsmXml()
        for _ in range(chance.randrange(3)):
            way = chance.choice(sorted(self.limit_of))
            what = chance.randrange(4)
            if what == 0:
                self.new_road(modified, max(self.version_of) + 1, 40)
                continue
            if self.version_of[way] == 99:
                continue            # only one edit an hour for each road
            self.version_of[way] += 1
            nodes = way * 10, way * 10 + 1
            if what == 1 and len(self.limit_of) > 38:
                road(deleted, way, nodes, version=self.version_of[way])
                del self.limit_of[way]
            else:
                self.limit_of[way] = chance.choice((30, 40, 60, 70, 80))
                road(modified, way, nodes, speed=self.limit_of[way],
                     version=self.version_of[way])
        return change(modified, deleted)

    def one_run(self, now, kill_at=None):
        """As the job does it: the folder comes from the cache and goes back
        there when the script says that the roads have changed."""
        for name in ("work", "history.tsv"):
            self.copy(name, name + ".kept")
        if os.path.exists(self.output):
            os.remove(self.output)
        ask, count = hourly.ask, []

        def asking(*arguments, **options):
            count.append(1)
            if len(count) == kill_at:
                raise Killed()
            try:
                return ask(*arguments, **options)
            finally:
                self.phone.look()

        with mock.patch.object(hourly, "ask", asking):
            try:
                code, text = self.go(now=now)
                said = self.outputs() if os.path.exists(self.output) else []
            except Killed:
                code, text, said = None, "", []
        if "roads=changed" not in said or self.cache_rests:
            self.copy("work.kept", "work")
        if "line=new" not in said or code != 0:
            self.copy("history.tsv.kept", "history.tsv")
        self.gaps += self.github.content("vn.wnchanges") is None
        return code, text

    def copy(self, source, target):
        source, target = self.path(source), self.path(target)
        if os.path.isdir(target):
            shutil.rmtree(target)
        elif os.path.exists(target):
            os.remove(target)
        if os.path.isdir(source):
            shutil.copytree(source, target)
        elif os.path.exists(source):
            shutil.copyfile(source, target)

    def troubles(self, chance):
        """Something else for every run. Returns when the job is ended."""
        kind = chance.randrange(8)
        limit = chance.randrange(1, 14)
        self.cache_rests = kind == 7
        count = []

        def github(method, path, act):
            count.append(1)
            if kind == 0 and len(count) >= limit:
                return 503, b""
            answer = act()
            if kind == 1 and len(count) % 4 == limit % 4:
                return 502, b""
            if kind == 2 and method == "POST" and answer[0] == 201 and (
                    "?name=" in path):
                self.github.files[path.split("=")[-1]][1:] = "starter", b""
                return 502, b""
            return answer

        self.github.trouble = github
        if kind == 3:
            self.server.files["/hour/state.txt"] = 503
        elif kind == 4:
            shutil.rmtree(self.path("work"), ignore_errors=True)
        return limit if kind in (5, 6) else None

    def test_whatever_happens(self):
        for seed in (1, 2):
            chance = random.Random(seed)
            with self.subTest(seed=seed):
                self.days(chance)

    def days(self, chance):
        self.gaps = 0
        code, text = self.one_run_of_the_first_day()
        self.assertEqual(code, 0, text)
        codes = []
        for after in range(self.hour + 1, self.hour + 60):
            self.put_hour(after, self.edit(chance), newest=True)
            kill_at = self.troubles(chance)
            codes.append(self.one_run(START + after * HOUR + 700, kill_at)[0])
            self.hour = after
        self.assertGreater(codes.count(None), 3, "runs that were ended")
        self.github.trouble = lambda method, path, act: act()
        self.cache_rests = False
        for after in (self.hour + 7, self.hour + 8):
            self.let_hours_pass(self.hour + 1, after)
            self.hour = after
            code, text = self.one_run(START + after * HOUR + 700)
        self.assertEqual(code, 0, text)
        published = self.github.content("vn.wnpack")
        self.assertEqual(
            sorted(int(line.split(b" ")[1]) for line in published.split(b"\n")
                   if line.startswith(b"W ")),
            sorted(self.limit_of.values()))
        self.assertEqual(self.phone.pack, published)
        self.assertLessEqual(len(self.github.files), 4)
        self.assertLess(self.gaps, 5, "GitHub rests at the wrong moment")

    def one_run_of_the_first_day(self):
        if not hasattr(self, "hour"):
            self.hour = 3
            code, text = self.go(by="hand")
            self.phone = Phone(self.github, self.github.content("vn.wnpack"))
            return code, text
        self.hour += 1
        self.let_hours_pass(self.hour, self.hour)
        return self.one_run(START + self.hour * HOUR + 700)


if __name__ == "__main__":
    unittest.main()
