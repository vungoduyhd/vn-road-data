#!/usr/bin/env python3
"""Keep the published data pack as fresh as OpenStreetMap, hour by hour.

    python3 hourly.py --work DIR (--release NAME | --to DIR)
                      [--first PACK] [--history FILE] [--tests DIR]
                      [--signs ADDRESS]
                      [--started-by hand|schedule|itself] [--accept-loss]

One run does this:

1. The tests (--tests), when a tool or a table has changed since they passed.
   While one of them fails, nothing is published.
2. The roads. DIR/roads.osm.pbf holds all roads and paths of Vietnam, and the
   points and the signs that the pack takes from the map. The first run makes
   that file from the extract of Vietnam that Geofabrik publishes every day
   (about 340 MB), and once a week it starts from there again, so that no small
   loss can add up. It also starts anew when a changed tool takes more from the
   map: what the old filters left out is not in the file. When no pack comes
   out of it, the next extract gets its turn a day later. In between
   OpenStreetMap itself says what was changed: one file for every hour with the
   edits of the whole world (2 to 6 MB). osmium-tool adds them and cuts the
   result along the border that the extract has.
3. The pack. build_vn_pack.py makes it from the roads and checks it. It must
   not have lost over 25 percent of the points, of the roads, of the turns, of
   any kind of point that there are at least 40 of or of any kind of turn with
   at least 200, compared with the published one. When such a loss is real, one
   run by hand with --accept-loss publishes it all the same.
   The signs that riders have written down come from the server at --signs, see
   rider_signs.py. Its list is a new one every Monday, and in between only what
   was wrong leaves it. They may come and go: whatever happens to that server or
   to its list, the rest of the pack is published. DIR/signs.tsv holds the last
   good list, which stands in for up to 14 days. A list with over 1,000 new
   signs, when that is over three times as many as the last one had, waits for a
   run by hand with --accept-loss, or until the server has erased what is
   nonsense. What it no longer has leaves DIR/signs.tsv at once all the same.
4. The publication, only when a line of it differs from what is there:
     vn.wnchanges          what is new since the base, at most 150 KB, see
                           pack_changes.py. The app asks for this file.
     vn-<data time>.wnpack the base: the whole pack as it was at that time
     vn.wnpack             the whole pack as it is now
   They are files of a release on GitHub (--release), or of a folder (--to, to
   try the script out). When the changes have grown too long, the pack that is
   published becomes the next base. The first base is the pack that --first
   names, the one that the app brings along.

When something goes wrong, what is published stays as it is, and the next run
takes up all hours that are missing. (Only when GitHub fails between the last
two requests for a file, its address leads nowhere until the next run.)

A run by hand counts as failed at every trouble: somebody is looking. The
others do not when a server rests, it gets a day to come back. GitHub sends
the owner of the repository a mail about failed runs of the schedule, so these
fail once a day at most (see exit_code). About runs that another run has
started it sends none. The same goes for data that is fresh while no new start
has worked for three weeks, or while no line of the history could be pushed for
nine days. All that is kept in the folder with the roads. While that is lost and
no new start works, every run of the schedule fails.

Python 3.12, standard library only, and osmium-tool. With --release the token
of the job has to be in GITHUB_TOKEN.
"""

import argparse
import collections
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request

import build_vn_pack as builder
import pack_changes
import rider_signs

HOURS = "https://planet.openstreetmap.org/replication/hour"
EXTRACT = "https://download.geofabrik.de/asia/vietnam-latest.osm.pbf"
BORDER = "https://download.geofabrik.de/asia/vietnam.poly"

RETRY_WAITS_S = (0, 15, 60)      # before each attempt to reach a server
TIMEOUT_S = 60                   # without a single byte
SEND_S = 5 * 60                  # for all of a large file that is sent
LONGEST_S = 15 * 60              # for one file, however slowly it comes
FETCH_S = 25 * 60                # for all of a run: GitHub ends it after 55
TESTS_S = 10 * 60
EXTRACT_EVERY_S = 7 * 86400      # then the roads start from a new extract
RETRY_EXTRACT_S = 86400          # when that failed
LAST_START_S = 21 * 86400        # when nothing helps, somebody has to know
MIN_EXTRACT_GAP_S = 6 * 3600     # also when the folder with the roads is lost
MAX_HOURS_BEHIND = 72            # as many hours weigh as much as an extract
HOURS_AT_ONCE = 12               # osmium holds what it adds in its memory

PACK = "vn.wnpack"
CHANGES = "vn.wnchanges"
BASE_RE = re.compile(r"^vn-\d{8}T\d{6}Z\.wnpack$")
MAX_CHANGES_BYTES = 150000       # every phone fetches them again and again
OLDER_BASES = 1                  # somebody may just be reading the last one
SAME_HOUR_S = 60                 # see newer_than
COMING = "new-"                  # so a file is called until it has arrived

HISTORY_STEP_S = 8 * 86400       # when no new start has made a line
PATIENCE_S = 86400               # with servers that do not answer
MAIL_EVERY_S = 86400


class Trouble(Exception):
    """Something does not work."""


class Passing(Trouble):
    """A server does not answer as it should. That passes by itself."""


class Missing(Passing):
    """The server says that it has nothing at this address."""


class Refused(Trouble):
    """The roads make no pack that could be published."""


log = builder.log


# --------------------------------------------------------------------------
# Files from the net
# --------------------------------------------------------------------------

def fetch(address, path=None, until=None):
    """The file at this address as (bytes, final address).

    With a path the content goes there instead, and the MD5 of it takes the
    place of the bytes. `until` is the moment of time.monotonic() at which it
    has to be there.
    """
    return ask(urllib.request.Request(
        address, headers={"User-Agent": builder.USER_AGENT}), path, until)


def ask(request, path=None, until=None, waits=None):
    """What the server answers to a request, see fetch."""
    until = until or time.monotonic() + LONGEST_S
    # What is sent has to be gone within this time, Python sees no pauses there.
    is_large = len(request.data or b"") > 10000
    timeout = SEND_S if is_large else TIMEOUT_S
    problem = "there was no time left for it"
    for wait in RETRY_WAITS_S if waits is None else waits:
        time.sleep(wait)
        if time.monotonic() >= until:
            break
        try:
            with urllib.request.urlopen(request, timeout=timeout) as answer:
                return _read(answer, path, until), answer.geturl()
        except urllib.error.HTTPError as error:
            problem = _reason_of(error)
            if error.code in (404, 410):
                raise Missing("%s: %s" % (request.full_url, problem))
            if error.code in (400, 401, 403, 422):
                break
        except (OSError, http.client.HTTPException) as error:
            problem = error
    raise Passing("%s: %s" % (request.full_url, problem))


def _reason_of(error):
    """The status, and what GitHub has to say about it."""
    reason = str(error)
    try:
        if "json" in error.headers.get("Content-Type", ""):
            reason += ", " + error.read(500).decode("utf-8", "replace")
    except (OSError, http.client.HTTPException):
        pass
    finally:
        error.close()
    return reason


def _read(answer, path, until):
    size = 0
    digest = hashlib.md5()
    parts = []
    out = open(path, "wb") if path else None
    try:
        while True:
            # read1 returns what has arrived. A server that sends a few bytes
            # a second never runs into the timeout, so look at the clock.
            block = answer.read1(1 << 16)
            if not block:
                break
            size += len(block)
            digest.update(block)
            if out:
                out.write(block)
            else:
                parts.append(block)
            if time.monotonic() >= until:
                raise OSError("too slow, %d bytes have arrived" % size)
    finally:
        if out:
            out.close()
    announced = answer.headers.get("Content-Length")
    if announced is not None and int(announced) != size:
        raise OSError("only %d of %s bytes arrived" % (size, announced))
    return digest.hexdigest() if path else b"".join(parts)


# --------------------------------------------------------------------------
# The hours of OpenStreetMap
# --------------------------------------------------------------------------

Hour = collections.namedtuple("Hour", "number time")    # time: its end


def text_of(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def read_hour(address):
    """What a state.txt says: the number of the hour and when it ended."""
    values = dict(
        line.split("=", 1)
        for line in fetch(address)[0].decode("ascii", "replace").splitlines()
        if "=" in line)
    try:
        return Hour(int(values["sequenceNumber"]), builder.timestamp_seconds(
            values["timestamp"].replace("\\", "").strip()))
    except (KeyError, ValueError):
        raise Passing("%s is not the state of an hour" % address)


def address_of(number, ending):
    digits = "%09d" % number
    return "%s/%s/%s/%s%s" % (HOURS, digits[:3], digits[3:6], digits[6:],
                              ending)


def last_hour_within(moment, newest):
    """The last hour that the data of this moment holds completely.

    Its number follows from the newest one, as long as no hour was left out.
    So the answer is looked at, and corrected.
    """
    number = newest.number - max(0, -int((moment - newest.time) // 3600))
    hour = read_hour(address_of(number, ".state.txt"))
    while hour.time > moment:
        hour = read_hour(address_of(hour.number - 1, ".state.txt"))
    while hour.number < newest.number:
        later = read_hour(address_of(hour.number + 1, ".state.txt"))
        if later.time > moment:
            break
        hour = later
    return hour


# --------------------------------------------------------------------------
# The roads
# --------------------------------------------------------------------------

def osmium(*arguments):
    """Runs osmium-tool and returns what it printed."""
    try:
        done = subprocess.run(("osmium",) + arguments, capture_output=True,
                              text=True, errors="replace")
    except FileNotFoundError:
        raise Passing("osmium-tool is not installed")
    if done.returncode != 0:
        raise Trouble("osmium %s: %s" % (
            arguments[0], done.stderr.strip()[-600:] or done.returncode))
    return done.stdout


def digest_of_the_tools():
    """Another value for every change of a tool, a table, a test or Python."""
    digest = hashlib.sha256(sys.version.encode("utf-8"))
    for folder, folders, names in os.walk(
            os.path.dirname(os.path.abspath(__file__))):
        folders.sort()
        for name in sorted(names):
            if name.endswith((".py", ".tsv")):
                with open(os.path.join(folder, name), "rb") as handle:
                    content = handle.read()
                digest.update(b"%s %d\n" % (name.encode("utf-8"),
                                            len(content)) + content)
    return digest.hexdigest()


class Roads(object):
    """The folder that one run leaves behind for the next one."""

    def __init__(self, folder):
        self.folder = folder
        self.file = os.path.join(folder, "roads.osm.pbf")
        self.border = os.path.join(folder, "vietnam.poly")
        self.temp = os.path.join(folder, "temp")
        self.hour = None        # up to the end of this one everything is in it
        self.started = 0        # when it last began with an extract
        self.tried = 0          # when that failed the last time
        self.published = 0      # the end of the last hour that is published
        self.told = 0           # when a run of the schedule failed last
        self.tested = None      # the tools that have passed their tests
        self.behind = None      # why the newest hours are not in it
        self.is_changed = False     # the next run needs what is here now
        try:
            with open(self._state, encoding="ascii") as handle:
                state = json.load(handle)
            self.published, self.tested = state["published"], state["tested"]
            self.told = state.get("told", 0)
            if (state["filters"] == builder.osmium_road_filters()
                    and os.path.exists(self.file)
                    and os.path.exists(self.border)):
                self.started, self.tried = state["started"], state["tried"]
                self.hour = Hour(state["hour"], state["time"])
        except (OSError, ValueError, KeyError, TypeError):
            pass                # there is nothing usable: start anew

    @property
    def _state(self):
        return os.path.join(self.folder, "state.json")

    def _path(self, name):
        return os.path.join(self.temp, name)

    def _save(self):
        """Last of all. After a run that is cut off before, an hour is added
        twice. That does no harm: osmium takes the newest version of all."""
        with open(self._state, "w", encoding="ascii") as handle:
            json.dump({"hour": self.hour.number, "time": self.hour.time,
                       "started": self.started, "tried": self.tried,
                       "published": self.published, "tested": self.tested,
                       "told": self.told,
                       "filters": builder.osmium_road_filters()}, handle,
                      indent=1)
        self.is_changed = True

    def _pick(self, source, target, filters):
        expressions = self._path("filters.txt")
        with open(expressions, "w", encoding="ascii") as handle:
            handle.write("\n".join(filters) + "\n")
        osmium("tags-filter", "--overwrite", "--expressions", expressions,
               "-o", target, source)

    def _replace(self, source, hour, started, tried):
        """Takes the roads out of this file. The state must never speak of
        another file than the one that is there: the hours between the two
        would be missing for good. So nothing stands between the last lines,
        and when one of them fails, there is no hour that could be saved."""
        kept = self._path("kept.osm.pbf")
        self._pick(source, kept, builder.osmium_road_filters())
        self.hour = None
        os.replace(kept, self.file)
        self.hour, self.started, self.tried = hour, started, tried
        self._save()

    def test_the_tools(self, folder):
        """Unless they are the ones that passed the last time."""
        digest = digest_of_the_tools()
        if digest == self.tested:
            return
        # No test finds the token, or the file for what the job is told.
        around = {name: value for name, value in os.environ.items()
                  if not name.startswith("GITHUB_")}
        done = subprocess.run(
            (sys.executable, "-B", "-m", "unittest"), cwd=folder, env=around,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            errors="replace", timeout=TESTS_S)
        log(done.stdout)
        if done.returncode != 0:
            raise Trouble("the tools do not pass their tests, see above")
        self.tested = digest

    def update(self, now, may_start_anew=True):
        """Takes the roads to the newest hour. True when they began anew.

        Whoever has roads keeps them when a server rests: `behind` says why
        the newest hours are missing then.
        """
        os.makedirs(self.temp, exist_ok=True)
        until = time.monotonic() + FETCH_S
        is_new = False
        try:
            newest = read_hour(HOURS + "/state.txt")
            is_new = self._start_anew_if_due(newest, now, may_start_anew)
            self._add_hours(newest, until)
            if now - self.hour.time >= PATIENCE_S:
                raise Passing("OpenStreetMap has no hour after %s" % text_of(
                    self.hour.time))
            if now - self.started >= LAST_START_S:
                raise Passing("the roads could not start anew since %s" %
                              text_of(self.started))
        except Trouble as problem:
            if self.hour is None:
                raise
            self.behind = problem
        return is_new

    def _start_anew_if_due(self, newest, now, may_start_anew):
        if self.hour is not None and (
                not may_start_anew or now - self.tried < RETRY_EXTRACT_S
                or (now - self.started <= EXTRACT_EVERY_S
                    and newest.number - self.hour.number <= MAX_HOURS_BEHIND)):
            return False
        try:
            if not may_start_anew:
                raise Passing("an extract was fetched a moment ago")
            self._start_anew(newest, now)
            return True
        except (Trouble, builder.BuildError) as problem:
            if self.hour is None:
                raise
            warn("the old roads stay for now: %s" % problem)
            self.tried = int(now)
            self._save()
            return False

    def _start_anew(self, newest, now):
        # What is small comes first, so that the large file is not fetched for
        # nothing again and again.
        osmium("--version")
        border = fetch(BORDER)[0]
        if not border.rstrip().endswith(b"END"):
            raise Passing("%s is not a border" % BORDER)
        extract = self._path("vietnam.osm.pbf")
        md5, address = fetch(EXTRACT, extract)
        # The address leads to a file with the date in its name. The checksum
        # beside "latest" is renewed at a moment of its own.
        try:
            wanted = fetch(address + ".md5")[0].split()[:1]
        except Missing as problem:
            # All bytes have arrived, and osmium checks every block of them. To
            # wait for it would mean to fetch the large file again every hour.
            warn("the extract has no checksum: %s" % problem)
        else:
            if wanted != [md5.encode("ascii")]:
                raise Passing("%s does not have its checksum" % address)
        said = osmium("fileinfo", "--get",
                      "header.option.osmosis_replication_timestamp", extract)
        moment = builder.timestamp_seconds(builder.check_data_state(said))
        hour = last_hour_within(moment, newest)
        if (self.hour is not None and hour.number <= self.hour.number
                and newest.number - hour.number > MAX_HOURS_BEHIND):
            raise Passing("%s is of %s, too long ago" % (address,
                                                         text_of(moment)))
        log("start with %s, data of %s" % (address, text_of(moment)))
        with open(self.border, "wb") as handle:
            handle.write(border)
        self._replace(extract, hour, int(now), 0)
        os.remove(extract)

    def _add_hours(self, newest, until):
        problem = None
        while self.hour.number < newest.number and problem is None:
            last = min(newest.number, self.hour.number + HOURS_AT_ONCE)
            files = []
            for number in range(self.hour.number + 1, last + 1):
                path = self._path("%d.osc.gz" % number)
                try:
                    fetch(address_of(number, ".osc.gz"), path, until)
                except Passing as error:
                    problem = error     # the ones before it are added
                    break
                files.append(path)
            if files:
                number = self.hour.number + len(files)
                self._add(files, newest if number == newest.number
                          else read_hour(address_of(number, ".state.txt")))
        if problem is not None:
            raise problem

    def _add(self, files, hour):
        world, cut = self._path("world.osm.pbf"), self._path("cut.osm.pbf")
        osmium("apply-changes", "--overwrite", "-o", world, self.file, *files)
        osmium("extract", "--overwrite", "--strategy", "complete_ways",
               "--polygon", self.border, "-o", cut, world)
        self._replace(cut, hour, self.started, self.tried)
        for path in files + [world, cut]:
            os.remove(path)
        log("added %d hours, up to %s" % (len(files), text_of(hour.time)))

    def build(self, signs=None):
        """The pack that these roads make, as bytes. signs is the list of the
        signs that riders have written down, or None."""
        picked, pack = self._path("vn.osm"), self._path(PACK)
        self._pick(self.file, picked, builder.osmium_filters())
        arguments = ["--osm-file", picked, "--osm-timestamp",
                     text_of(self.hour.time), "--out", pack]
        code = self._build_with(signs, arguments) if signs else None
        if code != 0:
            code = builder.main(arguments)
        if code != 0:
            raise Refused("build_vn_pack.py ended with %d, see above" % code)
        with open(pack, "rb") as handle:
            return handle.read()

    def _build_with(self, signs, arguments):
        """The same with these signs. None when it goes wrong: then the pack
        is made without them, and nobody waits for the rest."""
        border, beside = self._path("signs.poly"), self._path("beside.osm")
        try:
            with open(signs, "rb") as handle:
                found, _ = rider_signs.read_list(handle.read())
            if not found:
                return None
            with open(border, "w", encoding="ascii") as handle:
                handle.write(rider_signs.surroundings(found))
            # The file for the pack has the roads with a limit. A sign stands
            # beside any road, so take all of them around the signs.
            osmium("extract", "--overwrite", "--strategy", "complete_ways",
                   "--polygon", border, "-o", beside, self.file)
            code = builder.main(arguments + ["--signs", signs,
                                             "--signs-roads", beside])
        except Exception:
            log(traceback.format_exc())
            code = None
        if code != 0:
            warn("this hour goes without the signs of riders, see the log")
        return code

    def end_well(self):
        """After the publication. Raises what keeps the newest hours away."""
        if self.behind is not None:
            raise self.behind
        self.published = self.hour.time
        self._save()

    def doubt(self):
        """No pack came out. Perhaps the extract has a hole, so the next one is
        due a day after it and not a week."""
        if self.tried < self.started:
            self.tried = self.started
            self.started -= EXTRACT_EVERY_S + 1
            self._save()

    def remember_the_mail(self, now):
        self.told = int(now)
        if self.hour is not None:
            self._save()

    def tidy(self):
        shutil.rmtree(self.temp, ignore_errors=True)


# --------------------------------------------------------------------------
# What is published
# --------------------------------------------------------------------------

class Folder(object):
    """Publishes into a folder, to try the script out."""

    def __init__(self, path):
        self.path = path

    def names(self):
        os.makedirs(self.path, exist_ok=True)
        return set(os.listdir(self.path))

    def read(self, name):
        with open(os.path.join(self.path, name), "rb") as handle:
            return handle.read()

    def write(self, name, content):
        builder.write_pack(os.path.join(self.path, name), content)

    def remove(self, name):
        os.remove(os.path.join(self.path, name))


class Release(object):
    """The files of a release on GitHub, through its REST interface. A job
    finds the name of its repository in the environment, but not the token."""

    TITLE = "Vietnam road data"
    NOTES = (
        "Road alert points, posted speed limits and signs that forbid a turn "
        "for Vietnam, brought up to date every hour. vn.wnpack is the whole "
        "file. Data (c) OpenStreetMap contributors, Open Database License 1.0, "
        "https://www.openstreetmap.org/copyright. Enforcement cameras: also "
        "the places that the police and the provinces of Vietnam publish, "
        "located on OpenStreetMap.")

    def __init__(self, tag):
        try:
            self.repository = "%s/repos/%s" % (
                os.environ.get("GITHUB_API_URL", "https://api.github.com"),
                os.environ["GITHUB_REPOSITORY"])
            self.token = os.environ["GITHUB_TOKEN"]
        except KeyError as missing:
            raise Trouble("--release needs %s in the environment" % missing)
        self.tag = tag
        self.release = None
        self.files = {}         # name: what GitHub knows about this file

    def _ask(self, method, address, content=None, kind="application/json",
             accept="application/vnd.github+json"):
        # No version of the interface is named. GitHub takes the oldest one
        # then, and any that is named here would end some day.
        request = urllib.request.Request(
            address, content, method=method, headers={
                "User-Agent": builder.USER_AGENT, "Accept": accept,
                "Content-Type": kind})
        # The address of a file leads on to a storage. The token is not for it.
        request.add_unredirected_header("Authorization",
                                        "Bearer " + self.token)
        # What was sent may have arrived, although no answer came: see write.
        return ask(request, waits=(0,) if method == "POST" else None)[0]

    def _look(self):
        if self.release is None:
            try:
                said = self._ask("GET", "%s/releases/tags/%s" % (
                    self.repository, self.tag))
            except Missing:
                about = {"tag_name": self.tag, "name": self.TITLE,
                         "body": self.NOTES}
                said = self._ask("POST", self.repository + "/releases",
                                 json.dumps(about).encode("ascii"))
            self.release = json.loads(said)
        # The release itself names only the files that have arrived. One that
        # broke off holds its name all the same, and this list has it.
        self.files = {asset["name"]: asset for asset in json.loads(self._ask(
            "GET", "%s/releases/%d/assets?per_page=100" % (
                self.repository, self.release["id"])))}

    def names(self):
        self._look()
        for name, asset in list(self.files.items()):
            wanted = name[len(COMING):]
            if (name.startswith(COMING) and wanted not in self.files
                    and asset["state"] == "uploaded"):
                self._rename(asset, wanted)     # only that was left to do
                del self.files[name]
            elif name.startswith(COMING) or asset["state"] != "uploaded":
                self.remove(name)       # of a run that broke off
        return set(self.files)

    def read(self, name):
        return self._ask("GET", self.files[name]["url"],
                         accept="application/octet-stream")

    def write(self, name, content):
        """The old file goes when the new one has arrived. So a broken upload
        takes nothing away, and the address leads nowhere only for the moment
        between two requests."""
        for wait in RETRY_WAITS_S:
            time.sleep(wait)
            try:
                return self._replace(name, content)
            except Passing as error:
                problem = error
        raise problem

    def _replace(self, name, content):
        self._look()
        if COMING + name in self.files:
            self.remove(COMING + name)
        asset = json.loads(self._ask(
            "POST", "%s?name=%s" % (self.release["upload_url"].split("{")[0],
                                    COMING + name),
            content, "application/octet-stream"))
        if asset["state"] != "uploaded" or asset["size"] != len(content):
            raise Passing("%s has not arrived" % name)
        if name in self.files:
            self.remove(name)
        self._rename(asset, name)

    def _rename(self, asset, name):
        self._ask("PATCH", asset["url"],
                  json.dumps({"name": name}).encode("ascii"))
        self.files[name] = asset

    def remove(self, name):
        try:
            self._ask("DELETE", self.files[name]["url"])
        except Missing:
            pass                # the first request had arrived after all
        del self.files[name]


def content_of(pack):
    """A pack without the two lines that differ from hour to hour anyway."""
    head, rest = pack[:4096], pack[4096:]
    return re.sub(rb"(?m)^H (generated|osm_timestamp) .*\n", b"", head) + rest


def time_of(pack):
    return builder.timestamp_seconds(pack_changes.timestamp_of(pack))


def newer_than(published, pack):
    """The pack, with a time behind that of the published one.

    An app takes only what is newer than what it has. A camera that is pushed
    twice within an hour comes with the same data of OpenStreetMap, so there
    the time moves on by a second.
    """
    gap = time_of(pack) - time_of(published)
    if gap > 0:
        return pack
    if gap < -SAME_HOUR_S:
        raise Passing("the roads are of %s, what is published is newer" %
                      pack_changes.timestamp_of(pack))
    moment = "H osm_timestamp " + text_of(time_of(published) + 1)
    return re.sub(rb"(?m)^H osm_timestamp .*$", moment.encode("ascii"), pack,
                  count=1)


def published_pack(place, names):
    """None when it is missing or damaged."""
    if PACK not in names:
        return None
    try:
        pack = place.read(PACK)
        builder.pack_counts(pack)
        time_of(pack)
    except (Missing, ValueError) as problem:
        warn("the published pack is replaced: %s" % problem)
        return None
    return pack


def publish(pack, place, first=None, accept_loss=False):
    """Publishes the pack if it says anything new. Returns True when it did.

    `first` takes the place of the published pack as long as there is none.
    """
    names = place.names()
    published = published_pack(place, names)
    old = base = changed = None
    try:
        if CHANGES in names:
            old = pack_changes.Changes(place.read(CHANGES))
            if old.base.name in names:
                blob = place.read(old.base.name)
                if old.base.fits(blob):
                    base = blob
                    changed = old.apply(base)
    except (Missing, pack_changes.ChangesError) as problem:
        warn("the published changes are replaced: %s" % problem)

    # The apps go by the changes, and those are written before the whole pack.
    # When that one did not arrive, they are ahead of it.
    known = max(filter(None, (changed, published)), key=time_of, default=None)
    last = known or first
    if last and not accept_loss:
        lost = builder.shrink_problems(builder.pack_counts(last),
                                       builder.pack_counts(pack))
        if lost:
            raise Refused("too much is gone since %s: %s" % (
                pack_changes.timestamp_of(last), "; ".join(lost)))

    if known and content_of(known) == content_of(pack):
        if changed == published:
            log("nothing new since %s" % pack_changes.timestamp_of(known))
            return False
        pack = known            # only one of the files around it is damaged
    elif known:
        pack = newer_than(known, pack)

    text = None
    if base is not None:
        name = old.base.name
        text = pack_changes.make(base, pack, name, PACK)
    if text is None or len(text) > MAX_CHANGES_BYTES:
        # What is published is a good base: an app that is up to date has it
        # already. Unless too much is new at once.
        for base in filter(None, (last, pack)):
            name = "vn-%s.wnpack" % re.sub(
                "[-:]", "", pack_changes.timestamp_of(base))
            text = pack_changes.make(base, pack, name, PACK)
            if len(text) <= MAX_CHANGES_BYTES:
                break
        place.write(name, base)
        log("new base %s" % name)
    # In this order: the changes never name a file that is not there yet.
    place.write(CHANGES, text)
    place.write(PACK, pack)
    others = sorted(other for other in names
                    if BASE_RE.match(other) and other != name)
    for other in others[:-OLDER_BASES]:
        place.remove(other)
    log("published: data of %s, %d bytes of changes" % (
        pack_changes.timestamp_of(pack), len(text)))
    return True


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def warn(text):
    """A line that GitHub shows on the page of the run. It is a single one,
    whatever a server has answered: the next one could be a command."""
    log("::warning::" + " ".join(str(text).split()))


def tell_the_job(name, value):
    """An output of the step, for the conditions of the steps after it."""
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="ascii") as out:
            out.write("%s=%s\n" % (name, value))


HISTORY_HEAD = "run\tdata\tpoints\troads with a limit\n"


def last_line_of(history):
    """When the last line was written, 0 when there is none."""
    try:
        with open(history, encoding="ascii") as handle:
            return builder.timestamp_seconds(
                handle.read().splitlines()[-1].split("\t")[0])
    except (OSError, ValueError, IndexError, TypeError):
        return 0


def add_to_history(history, now, pack):
    """A line for every new start from an extract, so about one a week.

    The job commits it. GitHub switches the schedule of a public repository
    off when nothing happens in it for 60 days, and a commit is something.
    """
    counts = builder.pack_counts(pack)
    is_new = not os.path.exists(history)
    with open(history, "a", encoding="ascii", newline="\n") as handle:
        if is_new:
            handle.write(HISTORY_HEAD)
        handle.write("%s\t%s\t%d\t%d\n" % (
            text_of(now), pack_changes.timestamp_of(pack), counts["points"],
            counts["ways"]))


def signs_of_riders(args, now):
    """The list of their signs that counts now, None without one. Nothing that
    happens to it may keep back the roads."""
    try:
        return args.signs and rider_signs.newest_list(
            args.work, args.signs, now, warn, args.accept_loss)
    except Exception:
        log(traceback.format_exc())
        warn("no signs of riders, see the log")
        return None


def exit_code(problem, roads, now, started_by):
    """0 for a trouble that nobody has to know of, see the module docstring."""
    if started_by == "hand":
        return 1
    if isinstance(problem, Passing) and now - roads.published < PATIENCE_S:
        return 0
    if started_by == "schedule":
        if now - roads.told < MAIL_EVERY_S:
            return 0
        roads.remember_the_mail(now)
    return 1


def run(args, now):
    roads = Roads(args.work)
    last_line = last_line_of(args.history)
    since_line = now - last_line
    if not roads.published:         # the folder got lost
        roads.published = last_line
    was_at_work = now - roads.published < PATIENCE_S
    try:
        place = Release(args.release) if args.release else Folder(args.to)
        if args.tests:
            roads.test_the_tools(args.tests)
        if roads.hour is None:
            place.names()       # before an extract is fetched for nothing
        is_new = roads.update(now, args.started_by == "hand"
                              or since_line >= MIN_EXTRACT_GAP_S)
        first = None
        if args.first:
            with open(args.first, "rb") as handle:
                first = handle.read()
        pack = roads.build(signs_of_riders(args, now))
        if args.started_by == "schedule" and not was_at_work:
            # The folder may get lost every time. The published data tell, too.
            before = published_pack(place, place.names())
            was_at_work = bool(before) and now - time_of(before) < PATIENCE_S
        publish(pack, place, first, args.accept_loss)
        if args.history and (is_new or since_line >= HISTORY_STEP_S):
            add_to_history(args.history, now, pack)
            tell_the_job("line", "new")
        roads.end_well()
        if (args.started_by == "schedule" and last_line and was_at_work
                and since_line >= HISTORY_STEP_S + PATIENCE_S):
            raise Trouble("no line could be pushed since %s" %
                          text_of(last_line))
        return 0
    except Exception as problem:
        if not isinstance(problem, Trouble):
            log(traceback.format_exc())
        if isinstance(problem, Refused):
            roads.doubt()
        if roads.behind not in (None, problem):
            warn("the newest hours are missing: %s" % roads.behind)
        warn("not up to date: %s" % problem)
        return exit_code(problem, roads, now, args.started_by)
    finally:
        roads.tidy()
        if roads.is_changed:
            tell_the_job("roads", "changed")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Keep the published data pack as fresh as OpenStreetMap, "
                    "see the head of this file.")
    parser.add_argument("--work", required=True, metavar="DIR",
                        help="the roads, kept from one run to the next")
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--release", metavar="NAME",
                       help="publish as files of this release on GitHub")
    where.add_argument("--to", metavar="DIR", help="publish into a folder")
    parser.add_argument("--first", metavar="PACK",
                        help="the pack that the first publication is compared "
                             "with and builds on")
    parser.add_argument("--history", metavar="FILE",
                        help="gets a line every week")
    parser.add_argument("--tests", metavar="DIR",
                        help="the tests that a changed tool has to pass first")
    parser.add_argument("--signs", metavar="ADDRESS",
                        help="where the list of the signs is that riders have "
                             "written down (default: the pack has none)")
    parser.add_argument("--started-by", default="hand",
                        choices=("hand", "schedule", "itself"),
                        help="decides which trouble is a failure, see the "
                             "head of the file (default: hand)")
    parser.add_argument("--accept-loss", action="store_true",
                        help="publish also when over 25 percent are gone, or "
                             "with far more new signs of riders than the last "
                             "time")
    args = parser.parse_args(argv)
    if args.accept_loss and args.started_by != "hand":
        parser.error("--accept-loss is for a run by hand")
    return run(args, time.time())


if __name__ == "__main__":
    sys.exit(main())
