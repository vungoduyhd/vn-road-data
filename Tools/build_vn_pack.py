#!/usr/bin/env python3
"""Build the offline Vietnam data pack (vn.wnpack) for a navigation app.

The pack holds road alert points, posted speed limits and the signs that forbid
a turn, for the whole of Vietnam. Everything is extracted from OpenStreetMap at
build time, so the phone matches a route against this file offline. There are
three exceptions. Two are tables in this project: the cameras that the police
publish, see "The cameras of the police", and speed limits that the authorities
publish, for roads where the map has none or an older one, see "The limits of the
authorities". The third are signs that riders have written down (--signs).
There are two sources for the rest:

  * A file (--osm-file): the country extract of Geofabrik, filtered with
    osmium. The job that runs every hour works this way (hourly.py next to
    this file). It is the right way for everything that runs repeatedly.
  * The public Overpass query servers (without --osm-file): for a single run
    by hand, on a PC where osmium is not installed.

Both deliver the same element structures. Everything behind that, from the
classification of a node to the checks of the finished pack, is one code path.

Usage
-----
    python build_vn_pack.py --out PATH [--date YYYY-MM-DD]
                            [--only points|ways|all] [--compare-with OLDPACK]
                            [--cameras TABLE | --no-cameras] [--no-limits]
                            [--cache DIR] [--offline] [--allow-partial]
    python build_vn_pack.py --osm-file PATH --osm-timestamp TIME
                            --out PATH [--date YYYY-MM-DD]
                            [--signs LIST [--signs-roads PATH]]
                            [--only points|ways|all] [--compare-with OLDPACK]
                            [--cameras TABLE | --no-cameras]
                            [--limits TABLE | --no-limits]
    python build_vn_pack.py --print-osmium-filters

    --out PATH       Pack file to write.
    --date D         Value of the "H generated" header line. Default: today.
    --only WHAT      points, ways or all (default: all). The signs that forbid
                     a turn come with the points.
    --compare-with OLDPACK
                     Guard against publishing a damaged pack. Nothing is
                     written when the new pack has over 25 percent less than
                     OLDPACK of any of these: points, ways, turns, points of
                     one kind (with at least 40 in OLDPACK), turns of one kind
                     (with at least 200). When such a loss turns out to be
                     real, build once without this option and compare with that
                     pack from then on.
    --cameras TABLE  The table of the cameras of the police. Default:
                     cameras/vn_official.tsv next to this file. The build
                     stops when it is missing or when a line of it is wrong.
    --no-cameras     Leave these cameras out.
    --limits TABLE   The table of the limits of the authorities. Default:
                     limits/vn_official.tsv next to this file. The build stops
                     when it is missing or when a line of it is wrong. It needs
                     --osm-file: the query servers are asked only for roads
                     that have a limit.
    --no-limits      Leave these limits out.
    --osm-file PATH  Read this OSM XML file (.osm or .osm.gz) and ask no
                     server. See "Building from a country extract".
    --osm-timestamp TIME
                     State of the data in the --osm-file, for example
                     2026-12-23T21:20:51Z. OSM XML has no place for it. The
                     build stops when it is missing, malformed, in the future
                     or more than 14 days old.
    --signs LIST     The signs that riders of NaviTap have written down, see
                     rider_signs.py. Without this option the pack has none.
                     Wrong lines are left out, and so is a sign that stands
                     beside no road.
    --signs-roads PATH
                     One more OSM XML file, for this last question alone: all
                     roads around the signs. The --osm-file has only those with
                     a limit when it was made with the filters below.
    --print-osmium-filters
                     Print the filter expressions for osmium, one per line,
                     and exit.

    These three matter for the query servers only:
    --cache DIR      Folder for the raw Overpass responses: one gzip file per
                     query, named by the SHA-256 of the query text. It also
                     holds requests.log (one line per HTTP attempt) and a
                     small .split marker for a cell that had to be cut in two.
                     Default: .packcache next to this file. Keep it out of
                     version control: a folder that the script creates gets
                     a .gitignore of its own for that. A later run reads the
                     cache instead of querying again, so an interrupted run
                     is resumed by starting the script again. Delete the
                     folder to fetch fresh data.
    --offline        Use cached responses only and fail if one is missing
                     (rebuilds the pack without any network access).
    --allow-partial  Write the pack even when some queries failed or their
                     cached answers are out of date. The summary lists them.
                     Without this flag nothing is written then.

    On Windows run it with PYTHONIOENCODING=utf-8. The script prints ASCII
    only (progress lines, then a JSON summary) and reads and writes every file
    as UTF-8. Python 3.12, standard library only.
    Exit codes: 0 pack written and complete, 1 internal check failed,
    2 input missing, failed, unusable or out of date (or wrong arguments) and
    nothing written, 3 partial pack written (--allow-partial), 4 the pack
    shrank too much against --compare-with and nothing written,
    130 interrupted.

    The same input (cache or file) and the same --date always give a byte
    identical pack.

Building from a country extract
-------------------------------
    1. Download https://download.geofabrik.de/asia/vietnam-latest.osm.pbf
    2. python build_vn_pack.py --print-osmium-filters > filters.txt
    3. osmium tags-filter --expressions=filters.txt -o vn.osm
           vietnam-latest.osm.pbf
    4. osmium fileinfo -g header.option.osmosis_replication_timestamp
           vietnam-latest.osm.pbf
    5. python build_vn_pack.py --osm-file vn.osm --osm-timestamp <answer of 4>
           --out vn.wnpack

  * The tag filters are defined once, see "What is taken from OpenStreetMap"
    in the code. The Overpass queries, the osmium expressions and the filter
    that is applied to the file here are all derived from that definition.
    osmium cannot combine two conditions and it also writes the nodes that the
    ways refer to, so its file holds more than wanted. The rest is dropped
    here.
  * A way with nodes that are not in the file (cut at the border of an
    extract) is left out and counted as "geometry incomplete": a straight line
    over the gap could put a limit on a road that has none. Geofabrik keeps
    the ways that cross the border complete, so this should not happen. More
    than 1 percent of such ways means that the file was made in a wrong way
    (osmium with --omit-referenced, for example), and the build stops.
  * A node, way or relation that is marked as deleted (visible="false" or
    action="delete") counts as not there, also as a vertex of a way. An id
    that occurs twice stops the build: that is a history file or two files
    glued together, not one state of the map.
  * The border. The extract is cut by a polygon a little wider than the
    country, the query servers use the exact area. The points and roads just
    across the border stay in the pack: they are real, they do no harm to a
    rider in Vietnam, and the exact outline would be one more file to fetch
    and to look after. What does matter is the box around the content, the
    "H bbox" line: the app takes a pack that reaches beyond latitude 8 to 24
    and longitude 102 to 110 for the pack of another region and refuses it.
    One road far enough across the border would be enough for that. So points
    outside this box and roads that are not completely inside it are dropped,
    whatever the source. The roads and points of the mainland and of the
    islands near it lie well inside.

The cameras of the police
-------------------------
OpenStreetMap knows only a few of the cameras that Vietnamese drivers are fined
by. The police publish where they stand. Those places are in the table
cameras/vn_official.tsv, a UTF-8 text with tabs between the columns:

    kind  lat  lon  heading  limit  source  name  since

kind is one of the camera kinds, lat and lon are degrees with 4 to 7 decimals,
heading is the direction of travel that the camera watches (0..359, empty when
the list names none), limit the speed limit that the list gives (km/h, empty
for none), source the place in the list ("hanoi-1/23", the lists are in
cameras/sources.tsv), name the words of the list, since the time from which the
camera is there: what the list says, else the date of the list (2026-04-01,
2026-04 or 2026). Empty lines and lines that start with "#" do not count.
cameras/README.md tells how the places were found.
  * Every line is checked. One wrong line stops the build and is named, because
    a damaged table must neither move a camera nor drop one silently.
  * A place within 40 m of a camera from OpenStreetMap is left out: that is one
    camera. So is a plain trafficCamera within 40 m of a line that says what is
    watched there, red light or speed. The summary names all of them.
  * Very wide junctions have two lines with the same source, one point for each
    side: the app counts a camera of a junction only within 40 m of the
    ridden line.

The limits of the authorities
-----------------------------
OpenStreetMap has the number of the sign for about a third of the big roads. For
some of the others a road authority has published it. Those numbers are in the
table limits/vn_official.tsv, a UTF-8 text with tabs between the columns:

    road  at  cars  motorbikes  lanes  since  until  wins  source  stretch

road is the name of the road, several spellings with "|" between them, at one
place (the whole road) or two (the road between them) as lat,lon, cars and
motorbikes the numbers in km/h (empty for none), lanes all, cars or motorbikes,
since and until the time in which it counts (until is mostly empty), wins "yes" for
an order newer than the sign in the map, source the place in the list ("tphcm-1/4",
the lists are in limits/sources.tsv), stretch the words of the list.
published_limits.py finds the road and limits/README.md tells how a row gets in. The
most important rules:
  * The map comes first: a number of the table counts only for a vehicle that has
    none there. The summary counts how often the two agree and lists where not.
  * With "yes" in wins the number replaces a higher one of the map, never a lower
    one, and not where the map says that somebody has looked at the sign since then.
  * A W line that got its number this way looks like all the others. A road is cut
    where a row begins or ends, so it can become several lines.
  * A row that finds no road is left out and named in the log. When fewer than half
    of them find one, something is wrong with the input, and nothing is written.

Data licence (read this before shipping the pack)
-------------------------------------------------
The data is (c) OpenStreetMap contributors and is published under the Open
Database License (ODbL) 1.0. An app that ships this pack must show the credit
"(c) OpenStreetMap contributors" together with a way to reach
https://www.openstreetmap.org/copyright (an About screen is enough on a small
screen). The credit is owed even when the data only drives alerts and no map
is drawn. The pack is a derived database: when it is made public it has to be
offered under ODbL as well. The table of the police cameras belongs to it: the
lists only name streets and kilometers, the positions were worked out with the
streets of OpenStreetMap. The same goes for the table of the limits. The signs of
riders are their own work, and they are published under this licence as well: the
app asks for a yes to that first. Keep points from any other source in a separate
file that does not reference OpenStreetMap objects.

Overpass etiquette (this script follows it; keep it that way)
------------------------------------------------------------
The public Overpass instances are a shared, donated resource. The OSM wiki
(page Overpass_API, "Public Overpass API instances") says who may use them:
  * maps.vk.com and overpass.private.coffee are open to any project. They are
    asked first.
  * overpass-api.de is there for the OpenStreetMap community, for one-off
    queries by hand and for quality checks. Apps and jobs that only consume
    the data are asked to stay away. It comes last here, and only because
    this way of building is a single run that somebody starts by hand.
  * So never put this way on a timer: the hourly job reads a country extract
    instead. The app itself has an optional live lookup that is off by
    default, and it uses only the two servers that are open to any project.
How the script behaves towards all of them:
  * One request at a time, never parallel, at least 5 seconds apart.
  * A descriptive User-Agent and nothing that identifies a person.
  * POST with the body "data=<url encoded query>", gzip accepted.
  * Every query carries [timeout:180] and is filtered by the Vietnam area.
    The speed limit query is split by road class and by latitude band so
    that no response is larger than roughly 15 MB.
  * HTTP 429 (rate limited), 502, 503, 504 (no resources), a network timeout
    or a "remark" in the JSON that reports a runtime error: wait 30 s, 60 s,
    120 s, then 240 s, move on to the next endpoint and try again. A query
    is given up after 8 attempts and reported; the cache keeps everything
    that did arrive.
  * A mirror whose database stopped updating still answers, with old data.
    An answer built on data older than 2 days is refused like an error, and
    cached answers that lie more than 7 days apart are never mixed into one
    pack: the run names the old files and writes nothing.
  * The guideline of the main instance is about 10,000 requests and 1 GB per
    day per user. A full build needs a few dozen requests and well under
    100 MB.

Pack format (version 1)
-----------------------
UTF-8 text, "\\n" line ends, no BOM, no trailing spaces, fields separated by
exactly one space:

    WNPACK 1
    H region VN
    H generated YYYY-MM-DD
    H osm_timestamp <oldest state of the data that was used>
    H attribution (c) OpenStreetMap contributors, ODbL 1.0, openstreetmap.org/copyright
    H bbox <minLat> <minLon> <maxLat> <maxLon>
    H points <number of P lines>
    H ways <number of W lines>
    H turns <number of T lines>
    H signs <number of S lines>
    P <kind> <lat5> <lon5> <limit> <direction> [<heading> [<expressway>]]
    W <maxspeed> <maxspeedMotorcycle> <oneway> <lanes> <zone> <class> <minLat5> <minLon5> <maxLat5> <maxLon5> <polyline>
    T <kind> <lat5> <lon5> <heading> <turned> <metres> <who> <hours>
    S <kind> <kmh> <lat5> <lon5> <heading> <vehicle> <reports>

A trafficLight is the middle of a junction with lights. The app counts a light
within 20 m of the ridden line, so a wide junction has more of them: every
light of the map lies within 20 m of one. The middle is there as well. Without
it the first and the last light on the way through would lie too far from each
other, and the app would take them for two junctions.

lat5, lon5 and the way bounds are round(degrees * 100000). limit is km/h with
0 = unknown, direction is 0..359 with -1 = unknown: the way the object faces,
as OpenStreetMap has it. heading is only there for a camera of the police that
watches one direction of travel, and it is that direction, 0..359. expressway is
1 for a point that stands on an expressway where motorbikes may not ride: it is
for cars alone, and the heading before it is -1. (A reader of version 1 leaves
alone what follows the direction.) maxspeed is the limit of a road for cars, 0
when the map has one for motorbikes alone. maxspeedMotorcycle is the one for
motorbikes where it is another one, else 0. lanes is 0 for unknown, and
100 more on a road whose limit is not for motorbikes: they may not ride there,
or the map has a limit for cars alone. An
older reader sees no more than an odd number of lanes. The polyline is a Google
encoded polyline with precision 5 and is written raw as the last field. P lines
are sorted by kind, lat5, lon5; W lines by minLat5, minLon5. When cameras of the
police or limits of the authorities are in the pack, the attribution line names
them, too.

A T line is a sign that forbids a turn, or allows only one. It is no P line,
because an older reader counts the P lines that it understands and refuses the
pack when there are more. A line with another letter it leaves alone.
  * kind is noLeftTurn, noRightTurn, noStraightOn, noUTurn, onlyLeftTurn,
    onlyRightTurn, onlyStraightOn or onlyUTurn.
  * lat5, lon5 is the junction, heading the direction of travel in which one
    arrives there, 0..359: the sign is only for those who come this way.
  * turned is the direction of travel, 0..359, at the beginning of the road
    that nobody may turn into, or with only... the one road where one may go
    on. A route makes the forbidden turn when it comes in the direction
    heading and goes on in the direction turned.
  * metres tells how far behind the junction that road begins: 0 at most
    junctions, more where a short piece of road lies between the two, as with
    most U turns on a wide road.
  * who is all, cars (the sign is not for motorbikes) or motorbikes.
  * hours is always, or the days 1 (Monday) to 7 and the hours of the day:
    12345/0600-0900,1600-1930+67/0000-2400. An end that comes before the start
    is on the next day. Between two "+" the days may be the same or others, and
    the sign counts when any part says so.
T lines are sorted by kind, lat5, lon5. turn_signs.py tells what is left out.

An S line is a sign that riders of NaviTap have written down while they passed
it. They have said yes to that. It names nobody and no day. New ones come once a
week, see rider_signs.py for what the packs of two weeks tell all the same.
  * kind is 0 for a limit, 1 where a built up area begins, 2 where it ends, kmh
    the number on the sign, 0 for the last two.
  * lat5, lon5 is the place of the sign, heading the direction of travel, 0..359,
    in which it counts.
  * vehicle is 1 when riders have read it for motorbikes, 2 for cars, 0 where a
    built up area begins or ends: that counts for all of them.
  * reports tells on how many days somebody has sent it. Riders tap at different
    places behind a sign. What they have written down along 400 m of a road is one
    line: the one that came on most days, with its place and its reports. No
    other limit for the same vehicle stands within 60 m of it on this road.
S lines are sorted by their numbers, from the first one to the last. Without any
of them the line "H signs" is not there either, and with them the attribution
line names the riders, too. rider_signs.py tells what is left out.
"""

import argparse
import bisect
import calendar
import gzip
import hashlib
import http.client
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from xml.etree import ElementTree

import published_limits
import rider_signs
import turn_signs

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

USER_AGENT = "vn-pack-builder/1.0"

# Asked in this order. The first two are open to any project.
ENDPOINTS = (
    "https://maps.vk.com/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    # Last, and for manual one-off runs only: by its usage policy this server
    # is for the OpenStreetMap community, not for apps and repeated jobs.
    "https://overpass-api.de/api/interpreter",
)

MIN_GAP_S = 5.0                  # pause between two requests, to any endpoint
GAP_MARGIN_S = 0.05              # added to that pause (clock granularity)
BACKOFF_S = (30, 60, 120, 240)   # wait after the 1st, 2nd, 3rd, 4th+ failure
MAX_ATTEMPTS = 8                 # then the query is given up and reported
HTTP_TIMEOUT_S = 300             # socket timeout; the server side limit is 180 s
QUARANTINE_S = 900               # rest after a failure for an endpoint that
                                 # has not answered yet
HEAVY_FAILURES_BEFORE_SPLIT = 2  # server ran out of time or memory twice
MIN_CELL_DEG = 0.5               # cells are never split below this size
SIZE_GUIDE_BYTES = 15 * 1024 * 1024
MAX_SERVER_LAG_S = 2 * 86400     # an answer built on older data is refused
MAX_CACHE_SPREAD_S = 7 * 86400   # answers of one pack must be this close
CHECK_LABEL = "check: maxspeed ways per class"

MAX_FILE_AGE_S = 14 * 86400      # an --osm-file with older data is refused
CLOCK_TOLERANCE_S = 3600         # its data may seem this far in the future
MAX_INCOMPLETE_SHARE = 0.01      # of the ways may lack nodes, else the input
                                 # was made in a wrong way
MAX_SHRINK = 0.25                # largest loss that --compare-with accepts
GUARD_MIN_POINTS = 40            # it watches kinds with at least this many
GUARD_MIN_TURNS = 200            # the same for turns: one mapper changes a
                                 # dozen signs in a day, and that must not keep
                                 # back the limits and the cameras

# Every query starts with this text. The echo of the area (".vn out ids;")
# proves that the server resolved the Vietnam area: without it an instance
# that has no areas would answer every filter with an empty, valid result.
QUERY_HEAD = (
    '[out:json][timeout:180];\n'
    'area["ISO3166-1"="VN"]["admin_level"="2"]->.vn;\n'
    '.vn out ids;\n'
)

# Generous box around everything that belongs to Vietnam, offshore islands
# included (south, west, north, east). The mainland lies inside latitude 8 to
# 24 and longitude 102 to 110. The server side count check reports any way
# of the Vietnam area that falls outside this box.
VN_BOX = (6.0, 102.0, 24.0, 118.0)

# The pack holds nothing beyond this box: latitude 8 to 24, longitude 102 to
# 110, as south, west, north, east in 1e-5 degrees. The app refuses a pack
# whose "H bbox" reaches further.
PACK_BOX_E5 = (800000, 10200000, 2400000, 11000000)

# The big road classes are fetched in two cells, south and north of latitude
# 16 (Da Nang). A cell that the server cannot answer in time is cut further
# automatically, see fetch_way_cell.
SOUTH_NORTH = (
    (6.0, 102.0, 16.0, 118.0),
    (16.0, 102.0, 24.0, 118.0),
)

# Road classes in pack order: the index is the <class> field of a W line.
HIGHWAY_CLASSES = (
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified",
    "residential", "motorway_link", "trunk_link", "primary_link",
    "secondary_link", "tertiary_link", "living_street", "service",
)
CLASS_INDEX = dict((name, index) for index, name in enumerate(HIGHWAY_CLASSES))
EXPRESSWAY_CLASSES = ("motorway", "motorway_link")
CLOSED_TO_MOTORBIKES = 100       # added to the lanes of such a road, and of
                                 # one that has a limit for cars alone
SPEED_KEYS = ("maxspeed", "maxspeed:motorcar", "maxspeed:motorcycle")

# (group name, highway values, cells). One query per group and cell.
WAY_PLAN = (
    ("motorway", ("motorway",), SOUTH_NORTH),
    ("trunk", ("trunk",), SOUTH_NORTH),
    ("primary", ("primary",), SOUTH_NORTH),
    ("secondary", ("secondary",), (VN_BOX,)),
    ("tertiary", ("tertiary",), (VN_BOX,)),
    ("residential", ("residential",), SOUTH_NORTH),
    ("links_minor", ("motorway_link", "trunk_link", "primary_link",
                     "secondary_link", "tertiary_link", "unclassified",
                     "living_street", "service"), (VN_BOX,)),
)

# What is taken from OpenStreetMap
# --------------------------------
# The only definition of the tag filters. The Overpass queries, the osmium
# expressions (--print-osmium-filters) and the filter that is applied to an
# --osm-file are all derived from these rules.
#
# A rule selects an object when all of its conditions hold. A condition is
#   (key, None)          the object has this key, with any value
#   (key, "value")       the key has exactly this value
#   (key, ("a", "b"))    the key has one of these values
#   (key, "*value*")     the value has this text in it. A node can be two
#                        things at once: "traffic_signals;crossing"
# The last condition of a rule has to be the one that the fewest objects meet:
# a filter expression of osmium has no AND, so it carries the last one only.
CROSSING_RULES = (               # crossings on foot that have lights
    (("highway", "crossing"), ("crossing", "traffic_signals")),
    (("highway", "crossing"), ("crossing:signals", "yes")),
)
JUNCTION_NODE_RULES = (
    (("highway", "*traffic_signals*"),),
) + CROSSING_RULES + (
    (("railway", "level_crossing"),),
    (("barrier", "toll_booth"),),
)
ALERT_NODE_RULES = (
    (("highway", "speed_camera"),),
    (("highway", "stop"),),
    (("man_made", "surveillance"), ("surveillance:zone", "traffic")),
    (("traffic_sign", None),),
    (("traffic_calming", None),),
    (("hazard", None),),
)
NODE_RULES = JUNCTION_NODE_RULES + ALERT_NODE_RULES
ENFORCEMENT_RULE = (("type", "enforcement"),)
RESTRICTION_RULE = (("type", "restriction"),)
# The big roads, also those without a limit: the ones that the authorities
# publish a number for (limits/vn_official.tsv).
PUBLISHED_ROAD_RULE = (("highway", published_limits.CLASSES),)


def speed_way_rules(classes=HIGHWAY_CLASSES):
    """The rules for roads of the given classes with a posted limit, be it for
    all, for cars alone or for motorbikes alone."""
    return tuple((("highway", tuple(classes)), (key, None))
                 for key in SPEED_KEYS)


KINDS = (
    "speedCamera", "redLightCamera", "averageSpeedCamera", "trafficCamera",
    "trafficLight", "speedLimitSign", "stopSign", "levelCrossing",
    "tollBooth", "speedBump", "hazard",
)

ENFORCEMENT_KINDS = {
    "maxspeed": "speedCamera",
    "average_speed": "averageSpeedCamera",
    "traffic_signals": "redLightCamera",
}

CALMING_VALUES = frozenset((
    "bump", "hump", "table", "cushion", "rumble_strip", "mini_bumps", "dip",
    "yes",
))

# kind -> (link distance in metres, largest allowed cluster diameter in metres)
CLUSTER_RULES = {
    "trafficLight": (45.0, 300.0),
    "tollBooth": (120.0, 300.0),
    "speedBump": (25.0, 300.0),
}

LIGHT_REACH_M = 19.0             # the app looks for a light within 20 m of
                                 # the road, rounding takes up to 1 m of it
CAMERA_DEDUPE_M = 30.0

EXPRESSWAY_POINT_M = 3.0         # a point this close to a road stands on it
# These stand where roads meet, so they are also for those who cross below.
JUNCTION_KINDS = ("trafficLight", "levelCrossing", "stopSign")

# The cameras of the police (cameras/vn_official.tsv), see the module docstring.
CAMERA_COLUMNS = ("kind", "lat", "lon", "heading", "limit", "source", "name",
                  "since")
# The camera kinds. The first one says no more than that there is a camera.
CAMERA_KINDS = ("trafficCamera", "redLightCamera", "speedCamera",
                "averageSpeedCamera")
OFFICIAL_DEDUPE_M = 40.0         # one place, one camera
SPEED_MIN_KMH = 5
SPEED_MAX_KMH = 120
TWO_WAY_CARS_KMH = 80            # so fast may cars go on a road with two
                                 # directions, and motorbikes may not
EARTH_RADIUS_M = 6371008.8
ATTRIBUTION = ("(c) OpenStreetMap contributors, ODbL 1.0, "
               "openstreetmap.org/copyright")
# Behind it when the pack holds cameras of the police. The app shows this text.
# In English: places of the enforcement cameras: from lists that the police and
# the provinces publish, located on the OpenStreetMap map.
CAMERA_CREDIT = (". V\u1ecb tr\u00ed camera ph\u1ea1t ngu\u1ed9i: theo danh "
                 "s\u00e1ch c\u00f4ng an v\u00e0 \u0111\u1ecba "
                 "ph\u01b0\u01a1ng c\u00f4ng b\u1ed1, d\u00f2 tr\u00ean "
                 "b\u1ea3n \u0111\u1ed3 OpenStreetMap.")
# The same for limits that the authorities publish. In English: speed limits on
# some roads: the numbers that the authorities have published.
LIMIT_CREDIT = (" Gi\u1edbi h\u1ea1n t\u1ed1c \u0111\u1ed9 tr\u00ean "
                "m\u1ed9t s\u1ed1 \u0111\u01b0\u1eddng: theo s\u1ed1 li"
                "\u1ec7u c\u01a1 quan ch\u1ee9c n\u0103ng \u0111\u00e3 "
                "c\u00f4ng b\u1ed1.")

TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

class BuildError(Exception):
    """A reason to stop that the user can act on. Nothing has been written."""


def to_ascii(text):
    """Return text with every non ASCII character escaped."""
    return str(text).encode("ascii", "backslashreplace").decode("ascii")


def log(message):
    """Print one ASCII line and flush, so a log file can be followed.

    Values from the map are in it. GitHub's runner obeys what looks like
    ##[...] anywhere in a line, so nobody may write that into the map.
    """
    sys.stdout.write(to_ascii(message).replace("##[", "# #[") + "\n")
    sys.stdout.flush()


def bump(counter, key, amount=1):
    counter[key] = counter.get(key, 0) + amount


def utc_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def brief(text, limit=72):
    """Cut a server message down for a progress line."""
    text = to_ascii(text)
    return text if len(text) <= limit else text[:limit - 3] + "..."


def megabytes(count):
    return "%.2f MB" % (count / 1048576.0)


def host_of(endpoint):
    return urllib.parse.urlsplit(endpoint).netloc


def timestamp_seconds(text):
    """Seconds since 1970 for an Overpass timestamp like 2026-12-23T05:41:35Z."""
    return calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ"))


def check_data_state(text, now=None):
    """Return the value of --osm-timestamp, or raise BuildError.

    osmium prints nothing at all for an extract without this header, so an
    empty value is the usual way for it to be missing.
    """
    text = (text or "").strip()
    if not text:
        raise BuildError(
            "the data state of the file is not known. Give it as "
            "--osm-timestamp 2026-12-23T21:20:51Z. For an extract this prints "
            "it: osmium fileinfo -g header.option."
            "osmosis_replication_timestamp vietnam-latest.osm.pbf")
    try:
        if not TIMESTAMP_RE.match(text):
            raise ValueError("wrong form")
        age = (time.time() if now is None else now) - timestamp_seconds(text)
    except ValueError:
        raise BuildError("--osm-timestamp is not a time of the form "
                         "2026-12-23T21:20:51Z: %s" % brief(text))
    if age < -CLOCK_TOLERANCE_S:
        raise BuildError("the data state %s lies in the future" % text)
    if age > MAX_FILE_AGE_S:
        raise BuildError("the data of %s is %.1f days old, more than %d days "
                         "are not accepted. Use a newer extract."
                         % (text, age / 86400.0, MAX_FILE_AGE_S // 86400))
    return text


def fmt_coord(value):
    """Shortest stable text for a cell edge, for example 12 or 12.5."""
    text = "%.4f" % value
    return text.rstrip("0").rstrip(".")


def fmt_cell(cell):
    return ",".join(fmt_coord(value) for value in cell)


def fmt_e5(value):
    """Integer 1e-5 degrees to decimal degrees with exactly 5 decimals."""
    sign = "-" if value < 0 else ""
    value = abs(value)
    return "%s%d.%05d" % (sign, value // 100000, value % 100000)


def e5(degrees):
    """The pack coordinate unit: round(degrees * 100000) as an integer."""
    return int(round(degrees * 100000.0))


def inside_pack_box(min_lat, min_lon, max_lat, max_lon):
    """True when an extent in 1e-5 degrees lies completely in PACK_BOX_E5."""
    south, west, north, east = PACK_BOX_E5
    return (min_lat >= south and min_lon >= west
            and max_lat <= north and max_lon <= east)


# --------------------------------------------------------------------------
# Tag filters: one definition (NODE_RULES and so on), three uses
# --------------------------------------------------------------------------

def rule_matches(rule, tags):
    """True when an object with these tags meets every condition."""
    for key, wanted in rule:
        value = tags.get(key)
        if value is None:
            return False
        if isinstance(wanted, str):
            if (wanted.strip("*") not in value if wanted.startswith("*")
                    else value != wanted):
                return False
        elif wanted is not None and value not in wanted:
            return False
    return True


def overpass_filter(rule):
    """The rule as Overpass QL, for example ["highway"="stop"]."""
    parts = []
    for key, wanted in rule:
        if wanted is None:
            parts.append('["%s"]' % key)
        elif isinstance(wanted, str) and wanted.startswith("*"):
            parts.append('["%s"~"%s"]' % (key, wanted.strip("*")))
        elif isinstance(wanted, str):
            parts.append('["%s"="%s"]' % (key, wanted))
        else:
            parts.append('["%s"~"^(%s)$"]' % (key, "|".join(wanted)))
    return "".join(parts)


def osmium_filter(object_type, rule):
    """The last condition of the rule as an expression of osmium tags-filter.

    It selects everything that the rule selects and, when the rule has other
    conditions as well, more. rule_matches() drops the rest.
    """
    key, wanted = rule[-1]
    if wanted is None:
        return "%s/%s" % (object_type, key)
    values = (wanted,) if isinstance(wanted, str) else wanted
    return "%s/%s=%s" % (object_type, key, ",".join(values))


def osmium_filters():
    """Every expression that osmium needs to select what the pack needs."""
    return ([osmium_filter("n", rule) for rule in NODE_RULES]
            + [osmium_filter("w", rule) for rule in speed_way_rules()]
            + [osmium_filter("w", PUBLISHED_ROAD_RULE),
               osmium_filter("r", ENFORCEMENT_RULE),
               osmium_filter("r", RESTRICTION_RULE)])


def osmium_road_filters():
    """What has to be kept to follow the map from hour to hour.

    All roads and paths, also those without a limit: when somebody adds the
    limit, the edit names the nodes of the road but does not say where they
    are.
    """
    return ([osmium_filter("n", rule) for rule in NODE_RULES]
            + ["w/highway", osmium_filter("r", ENFORCEMENT_RULE),
               osmium_filter("r", RESTRICTION_RULE)])


# --------------------------------------------------------------------------
# Tag parsing
# --------------------------------------------------------------------------

_SPEED_RE = re.compile(r"^([0-9]{1,6}(?:\.[0-9]+)?)\s*(km/h|kmh|kph|mph)?$")


def parse_speed(raw):
    """Parse an OSM speed value.

    Returns (kmh, reason). kmh is an integer SPEED_MIN_KMH..SPEED_MAX_KMH or
    None. reason is None, "missing", "non_numeric" or "out_of_range".
    A plain number is km/h, "<n> mph" is converted and rounded.
    """
    if raw is None:
        return None, "missing"
    text = str(raw).strip().lower()
    if not text:
        return None, "missing"
    match = _SPEED_RE.match(text)
    if not match:
        return None, "non_numeric"
    value = float(match.group(1))
    if match.group(2) == "mph":
        value *= 1.609344
    kmh = int(math.floor(value + 0.5))
    if kmh < SPEED_MIN_KMH or kmh > SPEED_MAX_KMH:
        return None, "out_of_range"
    return kmh, None


_CARDINALS = {
    "N": 0.0, "NNE": 22.5, "NE": 45.0, "ENE": 67.5,
    "E": 90.0, "ESE": 112.5, "SE": 135.0, "SSE": 157.5,
    "S": 180.0, "SSW": 202.5, "SW": 225.0, "WSW": 247.5,
    "W": 270.0, "WNW": 292.5, "NW": 315.0, "NNW": 337.5,
}
_DIRECTION_RE = re.compile(r"^[0-9]{1,3}(?:\.[0-9]+)?$")


def parse_direction(raw):
    """Compass direction in whole degrees 0..359, or -1 when unknown.

    Accepts a number from 0 to 360 (360 becomes 0) and the 16 compass point
    names. Everything else (forward, backward, negative numbers, ranges) is
    unknown.
    """
    if raw is None:
        return -1
    text = str(raw).strip()
    if not text:
        return -1
    upper = text.upper()
    if upper in _CARDINALS:
        degrees = _CARDINALS[upper]
    elif _DIRECTION_RE.match(text):
        degrees = float(text)
        if degrees > 360.0:
            return -1
    else:
        return -1
    return int(math.floor(degrees + 0.5)) % 360


def parse_lanes(raw):
    """Number of lanes 1..12, or 0 when absent or invalid."""
    if raw is None:
        return 0
    text = str(raw).strip()
    if not re.match(r"^[0-9]{1,2}$", text):
        return 0
    lanes = int(text)
    return lanes if 1 <= lanes <= 12 else 0


def limits_of(tags):
    """The limits of a road as (for cars, for motorbikes, not for motorbikes).

    The second one is 0 when motorbikes have no number of their own. Then the
    first one counts for them as well, unless the third value is True. Both
    are 0 when the road has no limit that can be used.
    """
    plain, cars, bikes = (parse_speed(tags.get(key))[0] or 0
                          for key in SPEED_KEYS)
    if closed_to_motorbikes(tags):
        return cars or plain, 0, True
    if bikes:
        return cars or plain, bikes, False
    if not cars or cars == plain:
        return cars or plain, 0, False
    # The plain number is for all the others. The app lowers it for motorbikes
    # on a road with two directions, but not one that is their own.
    if plain and (parse_oneway(tags)[0] or plain < TWO_WAY_CARS_KMH):
        return cars, plain, False
    return cars, 0, True


def closed_to_motorbikes(tags):
    """True for a road whose limit says nothing to somebody on a motorbike.

    The tag for motorbikes decides, then the kind of the road. A road with a
    limit of their own is one they ride on. The exception are car lanes beside
    their road, tagged "no" and with 80 for motorbikes, where theirs has 50:
    there the limit counts only when something says at which hours or in which
    lane they may ride.
    """
    value = str(tags.get("motorcycle", "")).strip().lower()
    if parse_speed(tags.get("maxspeed:motorcycle"))[0]:
        may_ride = "%s %s" % (tags.get("motorcycle:conditional"),
                              tags.get("motorcycle:lanes"))
        return value == "no" and not re.search("yes|designated",
                                               may_ride.lower())
    if value:
        return value == "no"
    return (tags.get("highway") in EXPRESSWAY_CLASSES
            or str(tags.get("motorroad", "")).strip().lower() == "yes")


def parse_zone(raw):
    """maxspeed:type to the zone field: 1 urban, 2 rural, 0 otherwise."""
    if raw is None:
        return 0
    text = str(raw).strip().lower()
    if text == "vn:urban":
        return 1
    if text == "vn:rural":
        return 2
    return 0


def parse_oneway(tags):
    """Return (oneway flag, reverse geometry flag) for a road way."""
    value = str(tags.get("oneway", "")).strip().lower()
    if value in ("-1", "reverse"):
        return 1, True
    if value in ("yes", "true", "1"):
        return 1, False
    if str(tags.get("junction", "")).strip().lower() == "roundabout":
        return 1, False
    if tags.get("highway") in ("motorway", "motorway_link"):
        if value not in ("no", "false", "0"):
            return 1, False
    return 0, False


_SIGN_CODE_127_RE = re.compile(r"^(P\.?\s?)?127(?![0-9A-Z])")
_SIGN_BRACKET_RE = re.compile(r"\[\s*([0-9]{1,3})(?:\.[0-9]+)?\s*\]")
_SIGN_INLINE_RE = re.compile(r"maxspeed\s*[=:\s]\s*([0-9]{1,3})(?![0-9])")


def sign_speed_items(value):
    """Return the parts of a traffic_sign value that are speed limit signs.

    A value can list several signs, separated by ';' (unrelated signs) or ','
    (signs on one post). A part counts when it contains the word maxspeed or
    is the Vietnamese sign code P.127 (written VN:P.127, VN:127, P.127 or,
    after another VN: code, just 127). The variants P.127a, b and c (night,
    per lane, per vehicle) are not plain limits and are ignored.
    """
    items = []
    text = str(value or "")
    country_vn = text.strip().upper().startswith("VN:")
    for part in re.split(r"[;,]", text):
        part = part.strip()
        if not part:
            continue
        if "maxspeed" in part.lower():
            items.append(part)
            continue
        code = part.upper()
        has_prefix = False
        if code.startswith("VN:"):
            code = code[3:].strip()
            has_prefix = True
        match = _SIGN_CODE_127_RE.match(code)
        if match and (has_prefix or country_vn or match.group(1)):
            items.append(part)
    return items


def sign_speed_from_items(items):
    """Speed limit written inside the sign value, or None.

    Understands VN:P.127[60], maxspeed[60], maxspeed=60 and maxspeed:60. Other
    numbers (the sign code itself, other codes) are never taken as a limit.
    """
    for part in items:
        numbers = _SIGN_BRACKET_RE.findall(part)
        numbers += _SIGN_INLINE_RE.findall(part.lower())
        for number in numbers:
            kmh = int(number)
            if SPEED_MIN_KMH <= kmh <= SPEED_MAX_KMH:
                return kmh
    return None


# --------------------------------------------------------------------------
# Geometry
# --------------------------------------------------------------------------

def distance_m(lat1, lon1, lat2, lon2):
    """Distance in metres, accurate for points less than a few km apart."""
    mean = math.radians((lat1 + lat2) / 2.0)
    dx = math.radians(lon2 - lon1) * math.cos(mean)
    dy = math.radians(lat2 - lat1)
    return EARTH_RADIUS_M * math.sqrt(dx * dx + dy * dy)


def polyline_encode(points):
    """Google encoded polyline, precision 5. points: [(lat5, lon5), ...]."""
    out = []
    prev_lat = 0
    prev_lon = 0
    for lat, lon in points:
        for delta in (lat - prev_lat, lon - prev_lon):
            value = delta << 1
            if delta < 0:
                value = ~value
            while value >= 0x20:
                out.append(chr((0x20 | (value & 0x1F)) + 63))
                value >>= 5
            out.append(chr(value + 63))
        prev_lat = lat
        prev_lon = lon
    return "".join(out)


def polyline_decode(text):
    """Inverse of polyline_encode. Raises ValueError on malformed input."""
    points = []
    index = 0
    size = len(text)
    lat = 0
    lon = 0
    while index < size:
        pair = []
        for _ in (0, 1):
            shift = 0
            result = 0
            while True:
                if index >= size:
                    raise ValueError("truncated polyline")
                chunk = ord(text[index]) - 63
                index += 1
                if chunk < 0 or chunk > 63:
                    raise ValueError("character outside the polyline alphabet")
                result |= (chunk & 0x1F) << shift
                shift += 5
                if chunk < 0x20:
                    break
            pair.append(~(result >> 1) if (result & 1) else (result >> 1))
        lat += pair[0]
        lon += pair[1]
        points.append((lat, lon))
    return points


def _find(parent, item):
    root = item
    while parent[root] != root:
        root = parent[root]
    while parent[item] != root:
        parent[item], item = root, parent[item]
    return root


def link_components(points, link_m):
    """Single linkage: connected components of "closer than link_m".

    points is a list of (lat, lon) in degrees. A grid whose cells are at least
    link_m wide keeps the work near linear. Returns a list of index lists.
    """
    count = len(points)
    if count == 0:
        return []
    max_abs_lat = max(abs(point[0]) for point in points)
    metres_per_degree = EARTH_RADIUS_M * math.pi / 180.0
    cell_lat = link_m / metres_per_degree * 1.001
    cos_lat = max(0.05, math.cos(math.radians(min(max_abs_lat + 0.01, 89.0))))
    cell_lon = link_m / (metres_per_degree * cos_lat) * 1.001
    grid = {}
    keys = []
    for index, (lat, lon) in enumerate(points):
        key = (int(math.floor(lat / cell_lat)), int(math.floor(lon / cell_lon)))
        keys.append(key)
        grid.setdefault(key, []).append(index)
    parent = list(range(count))
    for index, (lat, lon) in enumerate(points):
        row, col = keys[index]
        for d_row in (-1, 0, 1):
            for d_col in (-1, 0, 1):
                for other in grid.get((row + d_row, col + d_col), ()):
                    if other <= index:
                        continue
                    if distance_m(lat, lon, points[other][0],
                                  points[other][1]) <= link_m:
                        root_a = _find(parent, index)
                        root_b = _find(parent, other)
                        if root_a != root_b:
                            if root_a < root_b:
                                parent[root_b] = root_a
                            else:
                                parent[root_a] = root_b
    groups = {}
    for index in range(count):
        groups.setdefault(_find(parent, index), []).append(index)
    return [groups[root] for root in sorted(groups)]


def _local_xy(points, members):
    """Project the member points to a local plane in metres."""
    lat0 = min(points[i][0] for i in members)
    lon0 = min(points[i][1] for i in members)
    lat1 = max(points[i][0] for i in members)
    scale = math.cos(math.radians((lat0 + lat1) / 2.0))
    xy = {}
    for i in members:
        xy[i] = (EARTH_RADIUS_M * math.radians(points[i][1] - lon0) * scale,
                 EARTH_RADIUS_M * math.radians(points[i][0] - lat0))
    return xy


def _farthest_pair(xy, members):
    """Return (distance, a, b) for the two members that are farthest apart.

    Exact for up to 600 members; above that a two sweep estimate is used.
    """
    best = (0.0, members[0], members[0])
    if len(members) <= 600:
        for pos, a in enumerate(members):
            ax, ay = xy[a]
            for b in members[pos + 1:]:
                d = math.hypot(xy[b][0] - ax, xy[b][1] - ay)
                if d > best[0]:
                    best = (d, a, b)
        return best
    start = members[0]
    for _ in (0, 1):
        sx, sy = xy[start]
        far = (0.0, start)
        for b in members:
            d = math.hypot(xy[b][0] - sx, xy[b][1] - sy)
            if d > far[0]:
                far = (d, b)
        best = (far[0], start, far[1])
        start = far[1]
    return best


def split_by_diameter(points, members, cap_m):
    """Split a component until no part is wider than cap_m.

    Single linkage can run away along a chain of close points. A part that is
    too wide is cut across its longest axis at the widest gap; a gap near the
    middle is preferred, so an evenly spaced chain is cut into halves.
    Returns a list of (member list, diameter in metres).
    """
    done = []
    todo = [list(members)]
    while todo:
        part = todo.pop()
        if len(part) < 2:
            done.append((part, 0.0))
            continue
        xy = _local_xy(points, part)
        diameter, a, b = _farthest_pair(xy, part)
        if diameter <= cap_m:
            done.append((part, diameter))
            continue
        ax, ay = xy[a]
        ux = (xy[b][0] - ax) / diameter
        uy = (xy[b][1] - ay) / diameter
        along = sorted(((xy[i][0] - ax) * ux + (xy[i][1] - ay) * uy, i)
                       for i in part)
        span = along[-1][0] - along[0][0]
        cut = 0
        best_score = -1.0
        for pos in range(len(along) - 1):
            gap = along[pos + 1][0] - along[pos][0]
            middle = ((along[pos + 1][0] + along[pos][0]) / 2.0
                      - along[0][0]) / span
            score = gap * (1.0 - abs(middle - 0.5))
            if score > best_score + 1e-9:
                best_score = score
                cut = pos
        todo.append(sorted(i for _, i in along[cut + 1:]))
        todo.append(sorted(i for _, i in along[:cut + 1]))
    return done


def middle_of(points):
    return (math.fsum(lat for lat, _ in points) / len(points),
            math.fsum(lon for _, lon in points) / len(points))


def reach_of(points):
    """How far the farthest point lies from the middle of them all."""
    lat, lon = middle_of(points)
    return max(distance_m(lat, lon, *point) for point in points)


def small_groups(points, reach_m):
    """Groups whose points all lie within reach_m of the middle of theirs.

    The two groups that lie closest together become one as long as any two
    still can: that leaves few of them.
    """
    groups = [[point] for point in points]
    while True:
        best = min(((reach_of(one + other), i, j)
                    for i, one in enumerate(groups)
                    for j, other in enumerate(groups[:i])),
                   default=(math.inf, 0, 0))
        if best[0] > reach_m:
            return groups
        groups[best[2]] += groups.pop(best[1])


def away_from(points, others, reach_m):
    """The points that have none of the others within reach_m."""
    others = sorted(others)
    span = math.degrees(reach_m / EARTH_RADIUS_M) * 1.001
    return [(lat, lon) for lat, lon in points if all(
        distance_m(lat, lon, *other) > reach_m
        for other in others[bisect.bisect(others, (lat - span,)):
                            bisect.bisect(others, (lat + span,))])]


def cluster_points(points, link_m, cap_m):
    """Cluster (lat, lon) points; returns (clusters, statistics).

    Each cluster is (centroid lat, centroid lon, member points, diameter).
    The input order does not influence the result.
    """
    points = sorted(points)
    clusters = []
    stats = {
        "nodes": len(points), "clusters": 0, "components_split": 0,
        "largest_component_nodes": 0, "largest_component_diameter_m": 0.0,
        "largest_cluster_nodes": 0, "largest_cluster_diameter_m": 0.0,
        "clusters_by_size": {},
    }
    for component in link_components(points, link_m):
        parts = split_by_diameter(points, component, cap_m)
        if len(parts) > 1:
            stats["components_split"] += 1
            xy = _local_xy(points, component)
            whole = _farthest_pair(xy, component)[0]
        else:
            whole = parts[0][1]
        stats["largest_component_nodes"] = max(
            stats["largest_component_nodes"], len(component))
        stats["largest_component_diameter_m"] = max(
            stats["largest_component_diameter_m"], whole)
        for members, diameter in parts:
            inside = [points[i] for i in members]
            clusters.append(middle_of(inside) + (inside, diameter))
            stats["largest_cluster_nodes"] = max(
                stats["largest_cluster_nodes"], len(members))
            stats["largest_cluster_diameter_m"] = max(
                stats["largest_cluster_diameter_m"], diameter)
            size = len(members)
            label = str(size) if size < 5 else ("5-9" if size < 10 else "10+")
            bump(stats["clusters_by_size"], label)
    stats["clusters"] = len(clusters)
    stats["largest_component_diameter_m"] = round(
        stats["largest_component_diameter_m"], 1)
    stats["largest_cluster_diameter_m"] = round(
        stats["largest_cluster_diameter_m"], 1)
    return clusters, stats


# --------------------------------------------------------------------------
# Overpass client: sequential, polite, cached
# --------------------------------------------------------------------------

def _error_snippet(raw):
    """Short ASCII description of a non JSON body (usually an HTML error)."""
    try:
        text = raw.decode("utf-8", "replace")
    except Exception:  # pragma: no cover - decode with replace cannot fail
        return ""
    match = re.search(r"<strong[^>]*>\s*Error\s*</strong>\s*:?\s*(.*?)</p>",
                      text, re.S | re.I)
    if match:
        text = match.group(1)
    else:
        text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return to_ascii(text[:140])


def inspect_response(raw):
    """Validate a response body.

    Returns (data, problem, heavy, remark). problem is None when the body is
    a complete Overpass JSON answer. heavy is True when the server reports
    that the query ran out of time or memory, which is a property of the
    query and not of the moment.
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, "body is not UTF-8", False, None
    if not text.lstrip().startswith("{"):
        return None, "body is not JSON: " + _error_snippet(raw), False, None
    try:
        data = json.loads(text)
    except ValueError:
        return None, "invalid JSON (truncated body?)", False, None
    if not isinstance(data, dict) or not isinstance(data.get("elements"), list):
        return None, "JSON without an elements list", False, None
    remark = data.get("remark")
    if remark:
        low = str(remark).lower()
        heavy = ("timed out" in low or "out of memory" in low
                 or "run out of" in low)
        if heavy or "error" in low:
            return (None, "remark: " + to_ascii(str(remark)[:140]), heavy,
                    None)
    base = (data.get("osm3s") or {}).get("timestamp_osm_base") or ""
    if not TIMESTAMP_RE.match(str(base)):
        return None, "no osm3s.timestamp_osm_base in the answer", False, None
    if not any(isinstance(el, dict) and el.get("type") == "area"
               for el in data["elements"]):
        return (None, "the Vietnam area did not resolve on this server",
                False, None)
    return data, None, False, (to_ascii(str(remark)[:200]) if remark else None)


def check_way_answer(data):
    """Problem text when an answer to a way query is not usable, else None."""
    for el in data["elements"]:
        if el.get("type") != "way":
            continue
        if not isinstance(el.get("tags"), dict):
            return "way without tags in the answer"
        geometry = el.get("geometry")
        if not isinstance(geometry, list) or not geometry:
            return "way without geometry in the answer"
    return None


def check_turn_answer(data):
    """Problem text when the roads of the turns are not usable, else None."""
    for el in data["elements"]:
        if el.get("type") == "way" and not (
                el.get("nodes") and el.get("geometry")
                and len(el["nodes"]) == len(el["geometry"])):
            return "way without its nodes in the answer"
    return None


def check_point_answer(data):
    """Problem text when an answer to a node query is not usable, else None."""
    for el in data["elements"]:
        if el.get("type") == "node" and not (
                isinstance(el.get("lat"), (int, float))
                and isinstance(el.get("lon"), (int, float))):
            return "node without coordinates in the answer"
    return None


def check_count_answer(data):
    """Problem text when the count check carries no counts, else None."""
    for el in data["elements"]:
        if el.get("type") == "stat":
            tags = el.get("tags") or {}
            if tags.get("scope") == "all" and "ways" in tags:
                return None
    return "no counts in the answer"


class Overpass(object):
    """Runs queries one at a time and keeps every good answer on disk."""

    def __init__(self, cache_dir, offline, endpoints=ENDPOINTS):
        self.cache_dir = cache_dir
        self.offline = offline
        self.endpoints = list(endpoints)
        self.last_end = None
        self.per_endpoint = dict((ep, {"ok": 0, "failed": 0})
                                 for ep in self.endpoints)
        self.quarantine_until = dict((ep, 0.0) for ep in self.endpoints)
        self.requests_made = 0
        self.cache_hits = 0
        self.wire_bytes = 0
        self.json_bytes_fetched = 0
        self.json_bytes_used = 0
        self.largest = (0, "")
        self.oversize = []
        self.failed = []
        self.answers = []
        self.remarks = []
        self.sequence = 0
        self.planned = 0
        self.started = time.monotonic()
        # Every query starts on the endpoint that answered most recently, in
        # this run or (through requests.log) in an earlier run on this cache.
        # An endpoint that has answered is trusted: a failure does not put it
        # to rest. Only an answer built on stale data takes the trust away.
        self.last_good = 0
        self.trusted = set()
        history = read_request_log(cache_dir)
        for index, endpoint in enumerate(self.endpoints):
            names = (endpoint, host_of(endpoint))
            if any(name in history["ok_endpoints"] for name in names):
                self.trusted.add(endpoint)
            if history["last_ok_endpoint"] in names:
                self.last_good = index
        self.current = self.last_good
        if not offline and not os.path.isdir(cache_dir):
            os.makedirs(cache_dir)
            # A folder made here ignores itself (the habit of .pytest_cache),
            # so raw responses never slip into version control.
            try:
                with open(os.path.join(cache_dir, ".gitignore"), "w",
                          encoding="utf-8", newline="\n") as handle:
                    handle.write("# Raw Overpass responses of build_vn_pack.py."
                                 " Safe to delete.\n*\n")
            except OSError:
                pass

    # ---- cache ----------------------------------------------------------

    @staticmethod
    def key(query):
        return hashlib.sha256(query.encode("utf-8")).hexdigest()[:40]

    def cache_path(self, query):
        return os.path.join(self.cache_dir, self.key(query) + ".json.gz")

    def split_marker_path(self, query):
        return os.path.join(self.cache_dir, self.key(query) + ".split")

    def has_split_marker(self, query):
        return os.path.exists(self.split_marker_path(query))

    def write_split_marker(self, query, label):
        with open(self.split_marker_path(query), "w", encoding="utf-8",
                  newline="\n") as handle:
            handle.write("too heavy for one request, split into halves: %s\n"
                         % to_ascii(label))

    def _read_cache(self, query, validator):
        path = self.cache_path(query)
        if not os.path.exists(path):
            return None, 0
        try:
            with gzip.open(path, "rb") as handle:
                raw = handle.read()
        except (OSError, EOFError, zlib.error):
            return None, 0
        data, problem, _, remark = inspect_response(raw)
        if problem is None and validator is not None:
            problem = validator(data)
        if problem:
            return None, 0
        if remark:
            self.remarks.append(remark)
        return data, len(raw)

    def _write_cache(self, query, raw):
        path = self.cache_path(query)
        temp = path + ".part"
        with open(temp, "wb") as handle:
            handle.write(gzip.compress(raw, 6, mtime=0))
        os.replace(temp, path)

    def _log_request(self, label, query, endpoint, attempt, outcome, size,
                     wire, seconds):
        line = "\t".join((
            utc_now(), to_ascii(label), self.key(query), endpoint,
            "attempt=%d" % attempt, to_ascii(outcome), "bytes=%d" % size,
            "wire=%d" % wire, "seconds=%.1f" % seconds,
        ))
        try:
            with open(os.path.join(self.cache_dir, "requests.log"), "a",
                      encoding="utf-8", newline="\n") as handle:
                handle.write(line + "\n")
        except OSError:
            pass

    # ---- network --------------------------------------------------------

    def _post(self, endpoint, query):
        """One HTTP request. Returns (body or None, note, http status, wire)."""
        if self.last_end is not None:
            pause = MIN_GAP_S - (time.monotonic() - self.last_end)
            if pause > 0:
                # The margin covers the coarse monotonic clock of Windows.
                time.sleep(pause + GAP_MARGIN_S)
        body = ("data=" + urllib.parse.quote(query, safe="")).encode("ascii")
        request = urllib.request.Request(endpoint, data=body, method="POST")
        request.add_header("User-Agent", USER_AGENT)
        request.add_header("Accept-Encoding", "gzip")
        request.add_header("Content-Type",
                           "application/x-www-form-urlencoded; charset=UTF-8")
        self.requests_made += 1
        try:
            try:
                with urllib.request.urlopen(request,
                                            timeout=HTTP_TIMEOUT_S) as reply:
                    status = reply.status
                    payload = reply.read()
            except urllib.error.HTTPError as error:
                detail = ""
                try:
                    detail = _error_snippet(_gunzip(error.read(65536)))
                except Exception:
                    detail = ""
                note = "HTTP %d" % error.code
                if detail:
                    note += " (" + detail + ")"
                return None, note, error.code, 0
            except (urllib.error.URLError, http.client.HTTPException,
                    OSError) as error:
                reason = getattr(error, "reason", None) or error
                if isinstance(reason, TimeoutError) or isinstance(
                        error, TimeoutError):
                    return None, "network timeout", 0, 0
                return (None, "network error: " + to_ascii(
                    "%s %s" % (type(reason).__name__, reason))[:140], 0, 0)
        finally:
            self.last_end = time.monotonic()
        wire = len(payload)
        try:
            payload = _gunzip(payload)
        except (OSError, EOFError, zlib.error):
            return None, "broken gzip body", status, wire
        if status != 200:
            return None, "HTTP %d" % status, status, wire
        return payload, "HTTP 200", status, wire

    def _rotate(self):
        """Move to the next endpoint, skipping the ones that are resting."""
        now = time.monotonic()
        count = len(self.endpoints)
        order = [(self.current + step) % count for step in range(1, count + 1)]
        for index in order:
            if self.quarantine_until[self.endpoints[index]] <= now:
                self.current = index
                return
        # Everything rests: take the next one that is not shut out for good.
        for index in order:
            if self.quarantine_until[self.endpoints[index]] != float("inf"):
                self.current = index
                return
        self.current = order[0]

    def resolve(self, label, query, splittable=False,
                max_attempts=MAX_ATTEMPTS, validator=None):
        """Answer a query from the cache or from the network.

        Returns (status, data). status is "ok", "missing" (offline and not
        cached), "heavy" (splittable query that ran out of time or memory
        on the server) or "failed" (given up after max_attempts).
        validator(data) may return a problem text for an answer that is
        well formed but not usable for this query.
        """
        self.sequence += 1
        tag = "[%02d/%02d] %s" % (self.sequence,
                                  max(self.planned, self.sequence), label)
        data, size = self._read_cache(query, validator)
        if data is not None:
            self.cache_hits += 1
            self._note_size(label, query, size, data, "cache")
            log("%s: cache %s, %d elements, base %s" % (
                tag, megabytes(size), len(data["elements"]) - 1,
                data["osm3s"]["timestamp_osm_base"]))
            return "ok", data
        if self.offline:
            log("%s: MISSING in the cache (%s)" % (tag, self.key(query)))
            self.failed.append({"label": label,
                                "reason": "not in the cache or unreadable",
                                "key": self.key(query), "query": query})
            return "missing", None
        attempt = 0
        heavy_failures = 0
        bad_request = set()
        last_problem = ""
        self.current = self.last_good
        while True:
            attempt += 1
            endpoint = self.endpoints[self.current]
            started = time.monotonic()
            raw, note, status, wire = self._post(endpoint, query)
            seconds = time.monotonic() - started
            self.wire_bytes += wire
            problem = note
            heavy = False
            stale = False
            data = None
            remark = None
            if raw is not None:
                data, problem, heavy, remark = inspect_response(raw)
            if problem is None:
                # A mirror whose database stopped updating still answers,
                # with old data. Refuse it instead of mixing data states.
                base = data["osm3s"]["timestamp_osm_base"]
                age = time.time() - timestamp_seconds(base)
                if age > MAX_SERVER_LAG_S:
                    stale = True
                    problem = ("stale database on this server: data of %s is "
                               "%.1f days old" % (base, age / 86400.0))
            if problem is None and validator is not None:
                problem = validator(data)
            if problem is None:
                self._write_cache(query, raw)
                self._log_request(label, query, endpoint, attempt, "ok",
                                  len(raw), wire, seconds)
                self.per_endpoint[endpoint]["ok"] += 1
                self.last_good = self.current
                self.trusted.add(endpoint)
                self.json_bytes_fetched += len(raw)
                self._note_size(label, query, len(raw), data,
                                host_of(endpoint))
                if remark:
                    self.remarks.append(remark)
                log("%s: fetched %s from %s in %.0f s, %d elements, base %s"
                    % (tag, megabytes(len(raw)), host_of(endpoint), seconds,
                       len(data["elements"]) - 1,
                       data["osm3s"]["timestamp_osm_base"]))
                return "ok", data
            last_problem = problem
            self._log_request(label, query, endpoint, attempt,
                              "fail: " + problem, len(raw or b""), wire,
                              seconds)
            self.per_endpoint[endpoint]["failed"] += 1
            if stale:
                # Old data does not get fresh within a run: leave it alone.
                self.trusted.discard(endpoint)
                self.quarantine_until[endpoint] = float("inf")
            elif endpoint not in self.trusted:
                # It has not answered yet: let it rest, use the others.
                self.quarantine_until[endpoint] = (time.monotonic()
                                                   + QUARANTINE_S)
            if heavy:
                heavy_failures += 1
                if splittable and heavy_failures >= HEAVY_FAILURES_BEFORE_SPLIT:
                    log("%s: attempt %d on %s failed: %s. Too heavy as one "
                        "request." % (tag, attempt, host_of(endpoint),
                                      brief(problem)))
                    return "heavy", None
            if status == 400:
                bad_request.add(endpoint)
            give_up = attempt >= max_attempts
            if len(bad_request) == len(self.endpoints):
                give_up = True
            if give_up:
                log("%s: FAILED after %d attempts, last problem: %s"
                    % (tag, attempt, brief(problem, 160)))
                self.failed.append({"label": label, "reason": last_problem,
                                    "key": self.key(query), "query": query})
                return "failed", None
            wait = BACKOFF_S[min(attempt - 1, len(BACKOFF_S) - 1)]
            if status == 400:
                wait = 0
            self._rotate()
            log("%s: attempt %d/%d on %s failed after %.0f s: %s. "
                "Waiting %d s, then %s." % (
                    tag, attempt, max_attempts, host_of(endpoint), seconds,
                    brief(problem), wait,
                    host_of(self.endpoints[self.current])))
            if wait:
                time.sleep(wait)

    def report(self):
        """This source's part of the summary."""
        return {
            "failed_queries": [
                {"label": item["label"], "reason": item["reason"],
                 "cache_key": item["key"]} for item in self.failed],
            "network": {
                "requests_made_this_run": self.requests_made,
                "answers_from_cache_this_run": self.cache_hits,
                "endpoints_this_run": dict(
                    (host_of(ep), self.per_endpoint[ep])
                    for ep in self.endpoints
                    if self.per_endpoint[ep]["ok"]
                    or self.per_endpoint[ep]["failed"]),
                "json_megabytes_fetched_this_run": round(
                    self.json_bytes_fetched / 1048576.0, 2),
                "wire_megabytes_this_run": round(
                    self.wire_bytes / 1048576.0, 2),
                "json_megabytes_used": round(
                    self.json_bytes_used / 1048576.0, 2),
                "largest_response": {"bytes": self.largest[0],
                                     "label": self.largest[1]},
                "responses_over_15_MB": self.oversize,
                "request_log_all_runs": read_request_log(self.cache_dir),
                "run_seconds": round(time.monotonic() - self.started, 1),
            },
            "queries": self.answers,
            "server_remarks": sorted(set(self.remarks)),
        }

    def _note_size(self, label, query, size, data, source):
        self.answers.append({
            "label": label, "from": source, "bytes": size,
            "elements": len(data["elements"]) - 1,
            "osm_base": data["osm3s"]["timestamp_osm_base"],
            "generator": to_ascii(data.get("generator", "")),
            "cache_key": self.key(query),
        })
        self.json_bytes_used += size
        if size > self.largest[0]:
            self.largest = (size, label)
        if size > SIZE_GUIDE_BYTES:
            self.oversize.append({"label": label, "bytes": size})


def _gunzip(payload):
    """Decompress a gzip body; other bodies are returned unchanged."""
    if payload[:2] == b"\x1f\x8b":
        return gzip.decompress(payload)
    return payload


def read_request_log(cache_dir):
    """Totals of requests.log: every HTTP attempt of every run on this cache."""
    totals = {"attempts": 0, "ok": 0, "failed": 0, "by_endpoint": {},
              "first": None, "last": None, "last_ok_endpoint": None,
              "ok_endpoints": []}
    path = os.path.join(cache_dir, "requests.log")
    if not os.path.exists(path):
        return totals
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            fields = line.rstrip("\n").split("\t")
            if len(fields) < 6:
                continue
            totals["attempts"] += 1
            host = host_of(fields[3]) if "://" in fields[3] else fields[3]
            entry = totals["by_endpoint"].setdefault(
                host, {"ok": 0, "failed": 0})
            if fields[5] == "ok":
                totals["ok"] += 1
                entry["ok"] += 1
                totals["last_ok_endpoint"] = fields[3]
                if fields[3] not in totals["ok_endpoints"]:
                    totals["ok_endpoints"].append(fields[3])
            else:
                totals["failed"] += 1
                entry["failed"] += 1
            if totals["first"] is None:
                totals["first"] = fields[0]
            totals["last"] = fields[0]
    return totals


# --------------------------------------------------------------------------
# OSM XML file: a filtered country extract instead of a server
# --------------------------------------------------------------------------

def is_deleted(element):
    """True for the marks of an object that is no longer on the map.

    History files say visible="false", map editors action="delete".
    """
    return (element.get("visible", "true").lower() == "false"
            or element.get("action", "").lower() == "delete")


def element_tags(element):
    return dict((child.get("k"), child.get("v")) for child in element
                if child.tag == "tag")


class OsmFile(object):
    """An OSM XML file, handed on in the structures of an Overpass answer.

    Reads what "osmium tags-filter ... -o vn.osm" writes, as a stream: only
    the node positions and the objects that a rule selects stay in memory.
    Nothing behind point_answer(), way_answer() and turn_answer() can tell this
    source from a query server. How damaged and incomplete objects are treated
    is written in the module docstring, "Building from a country extract".
    """

    def __init__(self, path, timestamp):
        self.path = path
        self.timestamp = timestamp
        self.positions = {}   # node id -> (lat, lon), None when not usable
        self.nodes = []       # (id, tags) of the nodes that NODE_RULES select
        self.ways = []        # (id, tags, node ids) of the roads with a limit
        self.other_ways = []  # the same without a limit: relations name them
        self.relations = []   # enforcement relations, as finished elements
        self.restrictions = []      # the ones that forbid a turn, too
        self.way_ids = set()
        self.relation_ids = set()
        self.found = {"node": 0, "way": 0, "relation": 0}
        self.deleted = 0
        self.without_position = 0
        self.megabytes = 0.0
        self.seconds = 0.0

    def read(self, is_quiet=False):
        """Read the whole file. Raises BuildError when it is not usable."""
        started = time.monotonic()
        try:
            with open(self.path, "rb") as raw:
                self.megabytes = os.fstat(raw.fileno()).st_size / 1048576.0
                packed = raw.read(2) == b"\x1f\x8b"
                raw.seek(0)
                self._parse(gzip.GzipFile(fileobj=raw) if packed else raw)
        except ElementTree.ParseError as error:
            raise BuildError("%s is not a complete OSM XML file: %s"
                             % (self.path, error))
        except (OSError, EOFError, zlib.error) as error:
            raise BuildError("%s cannot be read: %s" % (self.path, error))
        self.seconds = time.monotonic() - started
        if is_quiet:
            return
        log("read %d nodes, %d ways and %d relations (%.1f MB) in %.0f s, "
            "taken over: %d nodes, %d ways, %d relations"
            % (self.found["node"], self.found["way"], self.found["relation"],
               self.megabytes, self.seconds, len(self.nodes), len(self.ways),
               len(self.relations) + len(self.restrictions)))

    def _parse(self, handle):
        readers = {"node": self._read_node, "way": self._read_way,
                   "relation": self._read_relation}
        root = None
        for event, element in ElementTree.iterparse(handle, ("start", "end")):
            if root is None:
                root = element
                if root.tag != "osm":
                    raise BuildError("%s is not an OSM data file: it starts "
                                     "with <%s>, not with <osm>"
                                     % (self.path, brief(root.tag)))
            if event != "end" or element.tag not in readers:
                continue
            try:
                readers[element.tag](element)
            except (TypeError, ValueError) as error:
                raise BuildError("%s is damaged at %s %s: %s" % (
                    self.path, element.tag, element.get("id"), error))
            self.found[element.tag] += 1
            root.clear()      # drops the element, or the tree would grow

    def _new_id(self, element, known):
        object_id = int(element.get("id"))
        if object_id in known:
            raise BuildError("%s holds %s %d twice. One state of the map is "
                             "needed, not a history file or two files glued "
                             "together." % (self.path, element.tag, object_id))
        return object_id

    def _read_node(self, element):
        node_id = self._new_id(element, self.positions)
        self.positions[node_id] = None
        if is_deleted(element):
            self.deleted += 1
            return
        lat, lon = element.get("lat"), element.get("lon")
        if lat is None or lon is None:
            self.without_position += 1
            return
        lat, lon = float(lat), float(lon)
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            raise ValueError("position %s, %s" % (lat, lon))
        self.positions[node_id] = (lat, lon)
        tags = element_tags(element)
        if tags and any(rule_matches(rule, tags) for rule in NODE_RULES):
            self.nodes.append((node_id, tags))

    def _read_way(self, element):
        way_id = self._new_id(element, self.way_ids)
        self.way_ids.add(way_id)
        if is_deleted(element):
            self.deleted += 1
            return
        tags = element_tags(element)
        if "highway" in tags:
            has_limit = any(rule_matches(rule, tags)
                            for rule in speed_way_rules())
            (self.ways if has_limit else self.other_ways).append(
                (way_id, tags, [int(child.get("ref")) for child in element
                                if child.tag == "nd"]))

    def _read_relation(self, element):
        relation_id = self._new_id(element, self.relation_ids)
        self.relation_ids.add(relation_id)
        if is_deleted(element):
            self.deleted += 1
            return
        tags = element_tags(element)
        for rule, relations in ((ENFORCEMENT_RULE, self.relations),
                                (RESTRICTION_RULE, self.restrictions)):
            if not rule_matches(rule, tags):
                continue
            relations.append({
                "type": "relation", "id": relation_id, "tags": tags,
                "members": [{"type": child.get("type"),
                             "ref": int(child.get("ref")),
                             "role": child.get("role")}
                            for child in element if child.tag == "member"]})

    def _answer(self, elements):
        return {"osm3s": {"timestamp_osm_base": self.timestamp},
                "elements": elements}

    def point_answer(self):
        """What the queries of points_queries() would answer, in one."""
        elements = []
        for node_id, tags in self.nodes:
            lat, lon = self.positions[node_id]
            elements.append({"type": "node", "id": node_id, "lat": lat,
                             "lon": lon, "tags": tags})
        elements.extend(self.relations)
        # The members of the relations as bare positions ("node(r); out skel").
        for relation in self.relations:
            for member in relation["members"]:
                where = (self.positions.get(member["ref"])
                         if member["type"] == "node" else None)
                if where is not None:
                    elements.append({"type": "node", "id": member["ref"],
                                     "lat": where[0], "lon": where[1]})
        return self._answer(elements)

    def way_answer(self, also=()):
        """What the way queries would answer, in one, and the roads without a
        limit whose ids are in also.

        The elements are made one at a time: as a list they would need many
        times the memory of the file.
        """
        return self._answer(self._way_elements(
            self.ways + [way for way in self.other_ways if way[0] in also]))

    def big_roads(self, is_wanted):
        """The big roads whose tags are wanted, also without a limit, as way
        elements: the ones that a published limit can be for."""
        return self._way_elements(
            way for way in self.ways + self.other_ways
            if rule_matches(PUBLISHED_ROAD_RULE, way[1])
            and is_wanted(way[1]))

    def turn_answer(self):
        """What the query of turns_query() would answer."""
        named = set(member["ref"] for relation in self.restrictions
                    for member in relation["members"]
                    if member["type"] == "way")
        ways = [way for way in self.ways + self.other_ways if way[0] in named]
        return self._answer(self.restrictions + [
            dict(element, nodes=way[2])
            for way, element in zip(ways, self._way_elements(ways))])

    def _way_elements(self, ways):
        for way_id, tags, node_ids in ways:
            geometry = []
            for node_id in node_ids:
                where = self.positions.get(node_id)
                # None is what a server writes for a vertex it cannot show.
                geometry.append(None if where is None else
                                {"lat": where[0], "lon": where[1]})
            yield {"type": "way", "id": way_id, "tags": tags,
                   "geometry": geometry}

    def report(self):
        """This source's part of the summary."""
        return {"file": {
            "path": os.path.abspath(self.path),
            "megabytes": round(self.megabytes, 2),
            "read_seconds": round(self.seconds, 1),
            "found": self.found,
            "taken_over": {"node": len(self.nodes), "way": len(self.ways),
                           "relation": len(self.relations)
                           + len(self.restrictions)},
            "marked_as_deleted": self.deleted,
            "nodes_without_position": self.without_position,
        }}


# --------------------------------------------------------------------------
# Queries
# --------------------------------------------------------------------------

def points_queries():
    """Nationwide node queries (small). Returns [(label, query text)]."""
    def nodes(rules):
        return "(\n%s);\nout body qt;\n" % "".join(
            "  node%s(area.vn);\n" % overpass_filter(rule) for rule in rules)

    junctions = QUERY_HEAD + nodes(JUNCTION_NODE_RULES)
    alerts = QUERY_HEAD + nodes(ALERT_NODE_RULES) + (
        'relation%s(area.vn);\n'
        'out body qt;\n'
        'node(r);\n'
        'out skel qt;\n' % overpass_filter(ENFORCEMENT_RULE)
    )
    return [
        ("points signals, level crossings, toll booths", junctions),
        ("points cameras, signs, calming, hazards, enforcement", alerts),
    ]


def turns_query():
    """The relations that forbid a turn, and the roads that they name."""
    return QUERY_HEAD + (
        'relation%s(area.vn);\n'
        'out body qt;\n'
        'way(r);\n'
        'out body geom qt;\n' % overpass_filter(RESTRICTION_RULE)
    )


def way_query(classes, cell):
    """Ways of the given highway classes with a limit inside one cell."""
    return QUERY_HEAD + "(\n%s);\nout tags geom qt;\n" % "".join(
        "  way%s(area.vn)(%s);\n" % (overpass_filter(rule), fmt_cell(cell))
        for rule in speed_way_rules(classes))


def check_query():
    """Server side count of ways with a limit per highway value (tiny answer).

    The first block counts the whole Vietnam area, the second one only what
    lies inside VN_BOX. Equal numbers prove that the latitude bands miss
    nothing; the per class numbers are compared with what was extracted.
    """
    block = (
        'for (t["highway"])\n'
        '{\n'
        '  make stat scope="%s",highway=_.val,ways=count(ways),'
        'points=sum(count_members());\n'
        '  out;\n'
        '}\n'
    )
    return QUERY_HEAD + (
        '(%s)->.all;\n' % "".join(
            'way["highway"]["%s"](area.vn);' % key for key in SPEED_KEYS) +
        'way.all;\n'
        + block % "all"
        + 'way.all(%s);\n' % fmt_cell(VN_BOX)
        + block % "box"
    )


def split_cell(cell):
    """Cut a cell in two halves.

    Vietnam is long from south to north and narrow from west to east, so a
    cell is cut by latitude while it is taller than 2 degrees and across its
    longer side after that.
    """
    south, west, north, east = cell
    if (north - south) > 2.0 or (north - south) >= (east - west):
        middle = (south + north) / 2.0
        return [(south, west, middle, east), (middle, west, north, east)]
    middle = (west + east) / 2.0
    return [(south, west, north, middle), (south, middle, north, east)]


def can_split(cell):
    south, west, north, east = cell
    return max(north - south, east - west) > MIN_CELL_DEG + 1e-9


# --------------------------------------------------------------------------
# Extraction: points
# --------------------------------------------------------------------------

class PointCollector(object):
    """Gathers the raw nodes and relations, then turns them into P lines."""

    def __init__(self):
        self.nodes = {}       # id -> (lat, lon, tags)
        self.coords = {}      # id -> (lat, lon), also for untagged members
        self.relations = {}   # id -> element
        self.timestamps = []

    def add_response(self, data):
        self.timestamps.append(data["osm3s"]["timestamp_osm_base"])
        for el in data["elements"]:
            kind = el.get("type")
            if kind == "node":
                if "lat" not in el or "lon" not in el:
                    continue
                self.coords[el["id"]] = (el["lat"], el["lon"])
                tags = el.get("tags")
                if tags:
                    self.nodes[el["id"]] = (el["lat"], el["lon"], tags)
            elif kind == "relation":
                self.relations[el["id"]] = el

    def build(self):
        """Return (list of P tuples, report dictionary)."""
        raw = {}
        before = dict((kind, 0) for kind in KINDS)
        notes = {}
        points = []           # (kind, lat5, lon5, limit, direction)
        cluster_input = dict((kind, []) for kind in CLUSTER_RULES)
        crossings = []        # with lights, for those who cross on foot
        calming_values = {}
        sign_values = {}
        cameras = []          # [lat, lon, limit, direction]

        for node_id in sorted(self.nodes):
            lat, lon, tags = self.nodes[node_id]
            highway = tags.get("highway")

            if highway == "speed_camera":
                bump(raw, "highway=speed_camera nodes")
                limit = parse_speed(tags.get("maxspeed"))[0] or 0
                direction = parse_direction(tags.get("direction"))
                if "direction" in tags and direction < 0:
                    bump(notes, "speed_camera direction not usable")
                cameras.append([lat, lon, limit, direction])

            if (tags.get("man_made") == "surveillance"
                    and tags.get("surveillance:zone") == "traffic"):
                bump(raw, "man_made=surveillance zone=traffic nodes")
                before["trafficCamera"] += 1
                points.append(("trafficCamera", e5(lat), e5(lon), 0, -1))

            if "traffic_signals" in [value.strip() for value in
                                     str(highway or "").split(";")]:
                bump(raw, "highway=traffic_signals nodes")
                cluster_input["trafficLight"].append((lat, lon))
            elif any(rule_matches(rule, tags) for rule in CROSSING_RULES):
                bump(raw, "highway=crossing nodes with lights")
                crossings.append((lat, lon))

            if tags.get("railway") == "level_crossing":
                bump(raw, "railway=level_crossing nodes")
                before["levelCrossing"] += 1
                points.append(("levelCrossing", e5(lat), e5(lon), 0, -1))

            if tags.get("barrier") == "toll_booth":
                bump(raw, "barrier=toll_booth nodes")
                cluster_input["tollBooth"].append((lat, lon))

            if "traffic_calming" in tags:
                bump(raw, "traffic_calming nodes")
                value = str(tags["traffic_calming"]).strip().lower()
                bump(calming_values, value)
                parts = [part.strip() for part in value.split(";")]
                if any(part in CALMING_VALUES for part in parts):
                    cluster_input["speedBump"].append((lat, lon))
                else:
                    bump(notes, "traffic_calming value not a bump (skipped)")

            if "traffic_sign" in tags:
                bump(raw, "traffic_sign nodes")
                value = str(tags["traffic_sign"])
                items = sign_speed_items(value)
                if items:
                    bump(raw, "traffic_sign speed limit nodes")
                    bump(sign_values, value)
                    limit = parse_speed(tags.get("maxspeed"))[0]
                    if limit is None:
                        limit = sign_speed_from_items(items)
                    if limit is None:
                        bump(notes, "speed limit sign without a usable "
                                    "number (skipped)")
                    else:
                        direction = parse_direction(tags.get("direction"))
                        before["speedLimitSign"] += 1
                        points.append(("speedLimitSign", e5(lat), e5(lon),
                                       limit, direction))

            if highway == "stop":
                bump(raw, "highway=stop nodes")
                before["stopSign"] += 1
                points.append(("stopSign", e5(lat), e5(lon), 0, -1))

            if "hazard" in tags:
                bump(raw, "hazard nodes")
                if str(tags["hazard"]).strip().lower() == "no":
                    bump(notes, "hazard=no (skipped)")
                else:
                    before["hazard"] += 1
                    points.append(("hazard", e5(lat), e5(lon), 0, -1))

        # Enforcement relations: one camera per device node.
        devices = {}          # (kind, node id) -> [lat, lon, limit]
        enforcement_values = {}
        for rel_id in sorted(self.relations):
            rel = self.relations[rel_id]
            tags = rel.get("tags") or {}
            if tags.get("type") != "enforcement":
                continue
            bump(raw, "type=enforcement relations")
            value = str(tags.get("enforcement", "")).strip().lower()
            bump(enforcement_values, value or "(no enforcement tag)")
            kind = ENFORCEMENT_KINDS.get(value)
            if kind is None:
                bump(notes, "enforcement relation of another type (skipped)")
                continue
            limit = 0
            if kind != "redLightCamera":
                limit = parse_speed(tags.get("maxspeed"))[0] or 0
            found = 0
            for member in rel.get("members") or ():
                if member.get("role") != "device":
                    continue
                if member.get("type") != "node":
                    bump(notes, "enforcement device that is not a node "
                                "(skipped)")
                    continue
                where = self.coords.get(member.get("ref"))
                if where is None:
                    bump(notes, "enforcement device without coordinates "
                                "(skipped)")
                    continue
                found += 1
                key = (kind, member.get("ref"))
                if key in devices:
                    bump(notes, "enforcement device shared by two relations "
                                "(kept once)")
                    known = devices[key][2]
                    if limit and (known == 0 or limit < known):
                        devices[key][2] = limit
                else:
                    devices[key] = [where[0], where[1], limit]
            if not found:
                bump(notes, "enforcement relation without a device node")

        before["speedCamera"] = len(cameras)
        for key in sorted(devices):
            kind = key[0]
            lat, lon, limit = devices[key]
            before[kind] += 1
            if kind == "speedCamera":
                nearest = None
                for camera in cameras:
                    d = distance_m(lat, lon, camera[0], camera[1])
                    if d <= CAMERA_DEDUPE_M and (nearest is None
                                                 or d < nearest[0]):
                        nearest = (d, camera)
                if nearest is not None:
                    bump(notes, "enforcement device within 30 m of a "
                                "speed_camera node (dropped)")
                    if limit and nearest[1][2] == 0:
                        nearest[1][2] = limit
                        bump(notes, "speed_camera node limit taken from its "
                                    "enforcement relation")
                    continue
            points.append((kind, e5(lat), e5(lon), limit, -1))
        for lat, lon, limit, direction in cameras:
            points.append(("speedCamera", e5(lat), e5(lon), limit, direction))

        # Most crossings with lights belong to a junction that is known.
        away = away_from(crossings, cluster_input["trafficLight"],
                         CLUSTER_RULES["trafficLight"][0])
        cluster_input["trafficLight"] += away
        if len(away) < len(crossings):
            bump(notes, "crossing with lights beside another light (skipped)",
                 len(crossings) - len(away))

        # Clustered kinds: one point per junction, plaza or row of bumps.
        clustering = {}
        for kind in sorted(CLUSTER_RULES):
            link_m, cap_m = CLUSTER_RULES[kind]
            before[kind] = len(cluster_input[kind])
            clusters, stats = cluster_points(cluster_input[kind], link_m,
                                             cap_m)
            stats["link_m"] = link_m
            stats["diameter_cap_m"] = cap_m
            clustering[kind] = stats
            for lat, lon, members, _ in clusters:
                points.append((kind, e5(lat), e5(lon), 0, -1))
                far = [node for node in members if kind == "trafficLight"
                       and distance_m(lat, lon, *node) > LIGHT_REACH_M]
                if far:
                    bump(stats, "clusters_with_several_points")
                for group in small_groups(far, LIGHT_REACH_M):
                    lat, lon = middle_of(group)
                    points.append((kind, e5(lat), e5(lon), 0, -1))

        # Level crossings are written one per node. This only reports how
        # many would merge if the app chose to group double track crossings.
        crossings = [(p[1] / 100000.0, p[2] / 100000.0) for p in points
                     if p[0] == "levelCrossing"]
        crossing_groups = len(link_components(sorted(crossings), 30.0))

        inside = [p for p in points if inside_pack_box(p[1], p[2], p[1], p[2])]
        if len(inside) < len(points):
            bump(notes, "point outside the box of the pack (dropped)",
                 len(points) - len(inside))
        unique = sorted(set(inside))
        after = dict((kind, 0) for kind in KINDS)
        for point in unique:
            after[point[0]] += 1
        report = {
            "raw": raw,
            "kinds": dict((kind, {"before": before[kind],
                                  "written": after[kind]}) for kind in KINDS),
            "clustering": clustering,
            "traffic_calming_values": calming_values,
            "speed_limit_sign_values": sign_values,
            "enforcement_values": enforcement_values,
            "notes": notes,
            "exact_duplicate_lines_removed": len(inside) - len(unique),
            "level_crossing_groups_within_30_m": crossing_groups,
            "with_limit": sum(1 for p in unique if p[3] > 0),
            "with_direction": sum(1 for p in unique if p[4] >= 0),
        }
        return unique, report


# --------------------------------------------------------------------------
# The cameras of the police
# --------------------------------------------------------------------------

_POSITION_RE = re.compile(r"^[0-9]{1,3}\.[0-9]{4,7}$")
_SOURCE_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*/[0-9A-Za-z.-]+$")
_WHOLE_RE = re.compile(r"^(0|[1-9][0-9]*)$")
_SINCE_FORMS = {4: "%Y", 7: "%Y-%m", 10: "%Y-%m-%d"}


def camera_row(line, tomorrow):
    """One line of the table: (kind, lat5, lon5, limit, heading, source).

    limit is 0 and heading -1 when the line has none. Raises ValueError with a
    text that says what is wrong.
    """
    fields = line.split("\t")
    if len(fields) != len(CAMERA_COLUMNS):
        raise ValueError("%d fields, %d are needed (is there a tab between "
                         "them?)" % (len(fields), len(CAMERA_COLUMNS)))
    if any(field != field.strip() for field in fields):
        raise ValueError("spaces at the edge of a field")
    if "\u2014" in line or any(ord(char) < 32 for char in line.replace(
            "\t", "")):
        raise ValueError("a character that does not belong there")
    kind, lat, lon, heading, limit, source, name, since = fields
    if kind not in CAMERA_KINDS:
        raise ValueError("kind %s, known are %s"
                         % (brief(kind) or "is empty", ", ".join(CAMERA_KINDS)))
    if not (_POSITION_RE.match(lat) and _POSITION_RE.match(lon)):
        raise ValueError("position %s, %s: two numbers with a point and 4 to 7 "
                         "decimals are needed" % (brief(lat), brief(lon)))
    lat5, lon5 = e5(float(lat)), e5(float(lon))
    if not inside_pack_box(lat5, lon5, lat5, lon5):
        raise ValueError("position %s, %s is not in Vietnam" % (lat, lon))
    if heading and not (_WHOLE_RE.match(heading) and int(heading) <= 359):
        raise ValueError("heading %s is not 0 to 359" % brief(heading))
    if limit and not (_WHOLE_RE.match(limit) and int(limit) % 5 == 0
                      and SPEED_MIN_KMH <= int(limit) <= SPEED_MAX_KMH):
        raise ValueError("limit %s is not on any sign" % brief(limit))
    if not _SOURCE_RE.match(source):
        raise ValueError("source %s does not look like hanoi-1/23"
                         % (brief(source) or "is empty"))
    if not name:
        raise ValueError("the name is empty")
    try:
        time.strptime(since, _SINCE_FORMS[len(since)])
        if since > tomorrow[:len(since)]:
            raise ValueError("in the future")
    except (KeyError, ValueError):
        raise ValueError("since %s is not a date up to today, like 2026-04-01"
                         % (brief(since) or "is empty"))
    return (kind, lat5, lon5, int(limit or 0), int(heading or -1), source)


def read_camera_table(path):
    """The rows of the table as camera_row() gives them, or BuildError.

    Accepts what an editor on Windows may add: a mark at the start of the file
    and other line ends.
    """
    try:
        with open(path, "rb") as handle:
            lines = handle.read().decode("utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise BuildError("the table of the cameras of the police cannot be "
                         "read: %s. To build without it: --no-cameras" % error)
    # The clock of the build machine may be a day behind the one of the owner.
    tomorrow = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 86400))
    rows = []
    first_line = {}
    problems = []
    header = None
    for number, line in enumerate(lines, 1):
        if not line.strip() or line.startswith("#"):
            continue
        if header is None:
            header = line
            if tuple(line.split("\t")) != CAMERA_COLUMNS:
                problems.append("line %d: the columns must be %s"
                                % (number, " ".join(CAMERA_COLUMNS)))
            continue
        try:
            row = camera_row(line, tomorrow)
            known = first_line.setdefault((row[0], row[1], row[2], row[5]),
                                          number)
            if known != number:
                raise ValueError("the same camera as in line %d" % known)
            rows.append(row)
        except ValueError as error:
            problems.append("line %d: %s" % (number, error))
    if not rows and not problems:
        problems.append("it holds no camera")
    if problems:
        for problem in problems[:20]:
            log("CAMERA TABLE: " + problem)
        raise BuildError("%d wrong lines in %s, the first one: %s"
                         % (len(problems), path, problems[0]))
    return rows


def watches_as_much(camera, other):
    """True when this camera warns every rider whom the other one would warn:
    it watches both directions, or the same one."""
    if camera[4] < 0:
        return True
    turn = abs(camera[4] - other[4]) % 360
    return other[4] >= 0 and min(turn, 360 - turn) <= 90


def add_official_cameras(points, rows, path):
    """Put the cameras of the table between the points from OpenStreetMap.

    Returns (points, report). The points that were there stay as they are.
    """
    def meters(one, other):
        return distance_m(one[1] / 100000.0, one[2] / 100000.0,
                          other[1] / 100000.0, other[2] / 100000.0)

    mapped = [point for point in points if point[0] in CAMERA_KINDS]
    free = []
    near_mapped = []
    for row in rows:
        distance, kind = min([(meters(row, point), point[0])
                              for point in mapped] or [(math.inf, "")])
        if distance <= OFFICIAL_DEDUPE_M:
            near_mapped.append("%s, %s, %.0f m from a %s"
                               % (row[5], row[0], distance, kind))
        else:
            free.append(row)
    # The app makes one warning of neighbours of one kind, not of two kinds.
    plain = CAMERA_KINDS[0]
    precise = [row for row in free if row[0] != plain]
    kept = []
    same_place = []
    for row in free:
        better = [other for other in precise
                  if row[0] == plain and watches_as_much(other, row)
                  and meters(row, other) <= OFFICIAL_DEDUPE_M]
        if better:
            same_place.append("%s stands at the %s of %s"
                              % (row[5], better[0][0], better[0][5]))
        else:
            kept.append(row)
    lines = set(row[:4] + ((-1,) if row[4] < 0 else (-1, row[4]))
                for row in kept)
    written = dict((kind, 0) for kind in CAMERA_KINDS)
    for line in lines:
        written[line[0]] += 1
    lists = {}
    for row in rows:
        bump(lists, row[5].split("/")[0])
    report = {
        "table": os.path.abspath(path),
        "rows": len(rows),
        "rows_by_list": lists,
        "written": written,
        "written_with_limit": sum(1 for line in lines if line[3]),
        "written_with_heading": sum(1 for line in lines if len(line) > 5),
        "left_out_near_a_camera_of_openstreetmap": sorted(near_mapped),
        "left_out_near_a_more_precise_line": sorted(same_place),
        "exact_duplicates_removed": len(kept) - len(lines),
    }
    return sorted(points + list(lines)), report


# --------------------------------------------------------------------------
# Extraction: turns that a sign forbids
# --------------------------------------------------------------------------

class TurnCollector(object):
    """Gathers the relations and their roads, then turns them into T lines."""

    def __init__(self):
        self.places = {}      # node id -> (lat, lon)
        self.roads = {}       # way id -> (tags, node ids)
        self.relations = {}   # id -> (id, tags, [(type, id, role)])
        self.timestamps = []

    def add_response(self, data):
        self.timestamps.append(data["osm3s"]["timestamp_osm_base"])
        for el in data["elements"]:
            if el.get("type") == "way":
                self.roads[el["id"]] = (el.get("tags") or {}, el["nodes"])
                for node_id, vertex in zip(el["nodes"], el["geometry"]):
                    if vertex:
                        self.places[node_id] = (vertex["lat"], vertex["lon"])
            elif el.get("type") == "relation":
                self.relations[el["id"]] = (el["id"], el.get("tags") or {}, [
                    (member.get("type"), member.get("ref"), member.get("role"))
                    for member in el.get("members") or ()])

    def build(self):
        """Return (list of T tuples, report dictionary)."""
        signs, report = turn_signs.turn_signs(
            self.places, self.roads, list(self.relations.values()),
            closed_to_motorbikes)
        inside = [sign for sign in signs if inside_pack_box(*sign[1:3] * 2)]
        report["outside_the_box_of_the_pack"] = len(signs) - len(inside)
        return inside, report


# --------------------------------------------------------------------------
# Extraction: ways
# --------------------------------------------------------------------------

def road_shape(el):
    """(points in the direction of travel, one way or not, turned around or
    not) of a way element. The points are None when one has no position."""
    points = []
    for vertex in el.get("geometry") or ():
        if not vertex or "lat" not in vertex or "lon" not in vertex:
            return None, 0, False
        point = (e5(vertex["lat"]), e5(vertex["lon"]))
        if not points or points[-1] != point:
            points.append(point)
    oneway, reverse = parse_oneway(el.get("tags") or {})
    if reverse:
        points.reverse()
    return points, oneway, reverse


def published_roads(elements):
    """Way elements as published_limits.py takes them: [(road, keys)]."""
    roads = []
    for el in elements:
        tags = el["tags"]
        points, oneway, _ = road_shape(el)
        if points and len(points) >= 2:
            roads.append((published_limits.Road(
                el["id"], points, oneway, limits_of(tags),
                closed_to_motorbikes(tags),
                published_limits.is_frontage(tags.get("name", "")),
                published_limits.checked_of(tags)),
                published_limits.keys_of(tags)))
    return roads


class WayCollector(object):
    """Turns way elements into W records as the responses come in.

    published tells which pieces of which way have a limit from the table of
    the authorities, see published_limits.Published.pieces.
    """

    def __init__(self, published=None):
        self.published = published or {}
        self.published_lines = 0
        self.seen = set()
        self.records = []     # (min_lat, min_lon, max_lat, max_lon, line)
        self.vertex_count = {}  # line -> number of points of its polyline
        self.raw_by_class = {}
        self.skipped = {}
        self.skipped_values = {}
        self.duplicates_across_cells = 0
        self.reversed = 0
        self.mph_converted = 0
        self.timestamps = []

    def add_response(self, data):
        self.timestamps.append(data["osm3s"]["timestamp_osm_base"])
        for el in data["elements"]:
            if el.get("type") != "way":
                continue
            way_id = el.get("id")
            if way_id in self.seen:
                self.duplicates_across_cells += 1
                continue
            self.seen.add(way_id)
            self._add_way(el)

    def _skip(self, reason, value=None):
        bump(self.skipped, reason)
        if value is not None:
            bump(self.skipped_values.setdefault(reason, {}), to_ascii(value))

    def _add_way(self, el):
        tags = el.get("tags") or {}
        highway = tags.get("highway")
        bump(self.raw_by_class, to_ascii(highway))
        if highway not in CLASS_INDEX:
            self._skip("highway class not in the pack", highway)
            return
        speed, moto, is_for_cars = limits_of(tags)
        pieces = self.published.get(el.get("id"))
        if not (speed or moto or pieces):
            key = next((key for key in SPEED_KEYS if key in tags),
                       SPEED_KEYS[0])
            self._skip("maxspeed " + (parse_speed(tags.get(key))[1]
                                      or "for motorbikes on a closed road"),
                       tags.get(key))
            return
        points, oneway, reverse = road_shape(el)
        if points is None:
            self._skip("geometry incomplete")
            return
        if len(points) < 2:
            self._skip("fewer than 2 distinct points")
            return
        if reverse:
            self.reversed += 1
        if any("mph" in tags.get(key, "").lower() for key in SPEED_KEYS):
            self.mph_converted += 1
        if not pieces:
            self._write(el, points, oneway, (speed, moto, is_for_cars))
            return
        for start, end, limits in pieces:
            part = published_limits.cut(points, start, end)
            if len(part) >= 2 and (limits[0] or limits[1]):
                self._write(el, part, oneway, limits)
                self.published_lines += 1

    def _write(self, el, points, oneway, limits):
        """One W record: a way, or the piece of it that has these limits."""
        tags = el["tags"]
        speed, moto, is_for_cars = limits
        min_lat = min(p[0] for p in points)
        max_lat = max(p[0] for p in points)
        min_lon = min(p[1] for p in points)
        max_lon = max(p[1] for p in points)
        if not inside_pack_box(min_lat, min_lon, max_lat, max_lon):
            self._skip("not inside the box of the pack")
            return
        lanes = parse_lanes(tags.get("lanes"))
        if is_for_cars:
            lanes += CLOSED_TO_MOTORBIKES
        zone = parse_zone(tags.get("maxspeed:type"))
        polyline = polyline_encode(points)
        if polyline_decode(polyline) != points:
            raise RuntimeError("polyline round trip failed for way %s"
                               % way_id_text(el))
        line = "W %d %d %d %d %d %d %d %d %d %d %s" % (
            speed, moto, oneway, lanes, zone, CLASS_INDEX[tags["highway"]],
            min_lat, min_lon, max_lat, max_lon, polyline)
        self.records.append((min_lat, min_lon, max_lat, max_lon, line))
        self.vertex_count[line] = len(points)

    def build(self):
        """Return (sorted list of unique W records, report dictionary).

        Two ways that give the same line (a road drawn twice in the map) are
        written once. Every statistic of the report, except the raw counts
        and the two counters named "raw_...", describes the written lines.
        """
        unique = sorted(set(self.records),
                        key=lambda rec: (rec[0], rec[1], rec[4]))
        written_by_class = {}
        histogram = {}
        motorcycle = {}
        zones = {0: 0, 1: 0, 2: 0}
        vertices = 0
        oneway = 0
        with_lanes = 0
        closed = 0
        for_motorbikes = 0
        for rec in unique:
            fields = rec[4].split(" ", 7)
            speed, moto, one, lanes, zone, index = [int(v) for v in fields[1:7]]
            bump(written_by_class, HIGHWAY_CLASSES[index])
            if speed:
                bump(histogram, speed)
            else:
                for_motorbikes += 1
            if moto:
                bump(motorcycle, moto)
            oneway += one
            zones[zone] += 1
            if lanes >= CLOSED_TO_MOTORBIKES:
                closed += 1
            if lanes % CLOSED_TO_MOTORBIKES:
                with_lanes += 1
            vertices += self.vertex_count[rec[4]]
        report = {
            "raw_unique_ways": len(self.seen),
            "raw_by_class": self.raw_by_class,
            "written": len(unique),
            "written_by_class": written_by_class,
            "skipped": self.skipped,
            "skipped_values": self.skipped_values,
            "exact_duplicate_lines_removed": len(self.records) - len(unique),
            "same_way_returned_by_two_cells": self.duplicates_across_cells,
            "maxspeed_histogram": dict(
                (str(k), histogram[k]) for k in sorted(histogram)),
            "maxspeed_motorcycle_histogram": dict(
                (str(k), motorcycle[k]) for k in sorted(motorcycle)),
            "vertices": vertices,
            "oneway": oneway,
            "with_lanes": with_lanes,
            "limit_not_for_motorbikes": closed,
            "limit_for_motorbikes_alone": for_motorbikes,
            "zone_urban": zones[1],
            "zone_rural": zones[2],
            "raw_reversed_because_oneway_minus_1": self.reversed,
            "raw_mph_converted": self.mph_converted,
        }
        return unique, report


def mark_expressway_points(points, ways):
    """Add "-1 1" to the points that stand on an expressway closed to motorbikes.

    points are the P tuples of the map, ways the W records. A point stays as it
    is when a road that is open to motorbikes runs there as well.
    Returns (points, number of marked points by kind).
    """
    cell = 100                # 1e-5 degrees, about 110 m
    wanted = {}
    for point in points:
        if point[0] not in JUNCTION_KINDS:
            wanted.setdefault((point[1] // cell, point[2] // cell),
                              []).append(point)
    closed = set()
    open_roads = set()
    for record in ways:
        fields = record[4].split(" ", 11)
        is_closed = int(fields[4]) >= CLOSED_TO_MOTORBIKES
        if is_closed and (HIGHWAY_CLASSES[int(fields[6])]
                          not in EXPRESSWAY_CLASSES):
            continue
        found = closed if is_closed else open_roads
        shape = polyline_decode(fields[11])
        for start, end in zip(shape, shape[1:]):
            for row in range(min(start[0], end[0]) // cell - 1,
                             max(start[0], end[0]) // cell + 2):
                for column in range(min(start[1], end[1]) // cell - 1,
                                    max(start[1], end[1]) // cell + 2):
                    for point in wanted.get((row, column), ()):
                        if (meters_to_segment(point[1:3], start, end)
                                <= EXPRESSWAY_POINT_M):
                            found.add(point)
    marked = closed - open_roads
    counts = {}
    for point in marked:
        bump(counts, point[0])
    return (sorted(point + (-1, 1) if point in marked else point
                   for point in points), counts)


def meters_to_segment(point, start, end):
    """Distance of a point from a piece of a road, all in 1e-5 degrees."""
    lat_m = math.radians(1e-5) * EARTH_RADIUS_M
    lon_m = lat_m * math.cos(math.radians(point[0] * 1e-5))
    ax, ay = (start[1] - point[1]) * lon_m, (start[0] - point[0]) * lat_m
    dx, dy = (end[1] - start[1]) * lon_m, (end[0] - start[0]) * lat_m
    length = dx * dx + dy * dy
    share = (min(1.0, max(0.0, -(ax * dx + ay * dy) / length)) if length
             else 0.0)
    return math.hypot(ax + share * dx, ay + share * dy)


def way_id_text(el):
    return to_ascii(el.get("id"))


def fetch_way_cell(client, group, classes, cell, collector):
    """Fetch one cell; cut it in two when the server cannot manage it."""
    label = "ways %s %s" % (group, fmt_cell(cell))
    query = way_query(classes, cell)
    if not client.has_split_marker(query):
        status, data = client.resolve(label, query, splittable=can_split(cell),
                                      validator=check_way_answer)
        if status == "ok":
            collector.add_response(data)
            return True
        if status != "heavy":
            return False
        client.write_split_marker(query, label)
    complete = True
    for part in split_cell(cell):
        if not fetch_way_cell(client, group, classes, part, collector):
            complete = False
    return complete


def read_check(data, way_report):
    """Compare the server side counts with what was extracted."""
    counts = {"all": {}, "box": {}}
    vertices = {"all": {}, "box": {}}
    for el in data["elements"]:
        if el.get("type") != "stat":
            continue
        tags = el.get("tags") or {}
        scope = tags.get("scope")
        if scope not in counts:
            continue
        try:
            counts[scope][to_ascii(tags.get("highway"))] = int(tags.get("ways"))
            vertices[scope][to_ascii(tags.get("highway"))] = int(
                tags.get("points"))
        except (TypeError, ValueError):
            continue
    per_class = {}
    worst = 0.0
    outside = 0
    for name in HIGHWAY_CLASSES:
        server = counts["all"].get(name, 0)
        inside = counts["box"].get(name, 0)
        extracted = way_report["raw_by_class"].get(name, 0)
        per_class[name] = {"server": server, "extracted": extracted}
        outside += max(0, server - inside)
        if server or extracted:
            worst = max(worst, abs(server - extracted) / float(max(server, 1)))
    listed = sum(counts["all"].get(name, 0) for name in HIGHWAY_CLASSES)
    return {
        "osm_timestamp": data["osm3s"]["timestamp_osm_base"],
        "all_highway_values_with_maxspeed": sum(counts["all"].values()),
        "classes_in_the_pack": listed,
        "classes_in_the_pack_vertices": sum(
            vertices["all"].get(name, 0) for name in HIGHWAY_CLASSES),
        "other_highway_values": dict(
            (name, counts["all"][name]) for name in sorted(counts["all"])
            if name not in CLASS_INDEX),
        "per_class": per_class,
        "ways_outside_the_query_box": outside,
        "largest_relative_difference": round(worst, 5),
        "extraction_complete": bool(outside == 0 and worst <= 0.005),
    }


# --------------------------------------------------------------------------
# Pack writer and self check
# --------------------------------------------------------------------------

def build_pack_bytes(points, ways, date, osm_timestamp, credit=ATTRIBUTION,
                     turns=(), signs=()):
    """Assemble the pack text. Returns (bytes, bbox as four e5 integers)."""
    if signs:
        credit += ("" if credit.endswith(".") else ".") + rider_signs.CREDIT
    lats = [p[1] for part in (points, turns) for p in part]
    lons = [p[2] for part in (points, turns) for p in part]
    lats += [sign[2] for sign in signs]
    lons += [sign[3] for sign in signs]
    for rec in ways:
        lats.extend((rec[0], rec[2]))
        lons.extend((rec[1], rec[3]))
    if lats:
        bbox = (min(lats), min(lons), max(lats), max(lons))
    else:
        bbox = (0, 0, 0, 0)
    lines = [
        "WNPACK 1",
        "H region VN",
        "H generated %s" % date,
        "H osm_timestamp %s" % osm_timestamp,
        "H attribution %s" % credit,
        "H bbox %s" % " ".join(fmt_e5(value) for value in bbox),
        "H points %d" % len(points),
        "H ways %d" % len(ways),
        "H turns %d" % len(turns),
    ]
    if signs:
        lines.append("H signs %d" % len(signs))
    for point in points:
        lines.append("P " + " ".join(str(value) for value in point))
    for rec in ways:
        lines.append(rec[4])
    for turn in turns:
        lines.append("T " + " ".join(str(value) for value in turn))
    for sign in signs:
        lines.append("S " + " ".join(str(value) for value in sign))
    return ("\n".join(lines) + "\n").encode("utf-8"), bbox


def self_check(blob, expect_points, expect_ways, expect_turns=0,
               expect_signs=0):
    """Parse the pack bytes again and verify every promise of the format.

    Returns a list of problems (empty when the pack is sound).
    """
    problems = []
    if blob[:3] == b"\xef\xbb\xbf":
        problems.append("file starts with a BOM")
    if b"\r" in blob:
        problems.append("file contains a carriage return")
    try:
        text = blob.decode("utf-8")
    except UnicodeDecodeError:
        return ["file is not UTF-8"]
    if "\u2014" in text:
        problems.append("file contains the forbidden long dash U+2014")
    if not text.endswith("\n"):
        problems.append("last line is not terminated")
    lines = text.split("\n")[:-1]
    head = lines[:9]
    expected_head = ("WNPACK 1", "H region VN", "H generated ",
                     "H osm_timestamp ", "H attribution ", "H bbox ",
                     "H points ", "H ways ", "H turns ")
    if len(head) < 9 or any(not line.startswith(prefix)
                            for line, prefix in zip(head, expected_head)):
        return problems + ["header lines are not the expected ones"]
    # This line is only there when there are such signs.
    has_signs = len(lines) > 9 and lines[9].startswith("H signs ")
    try:
        box = [int(round(float(value) * 100000.0))
               for value in head[5].split(" ")[2:]]
        declared_points = int(head[6].split(" ")[2])
        declared_ways = int(head[7].split(" ")[2])
        declared_turns = int(head[8].split(" ")[2])
        declared_signs = int(lines[9].split(" ")[2]) if has_signs else 0
    except (ValueError, IndexError):
        return problems + ["header numbers do not parse"]
    if len(box) != 4:
        return problems + ["bbox does not have four numbers"]
    kinds = set(KINDS)
    count_points = 0
    count_ways = 0
    count_turns = 0
    count_signs = 0
    previous_point = None
    previous_way = None
    previous_turn = None
    previous_sign = None
    seen_way = False
    low_lat = low_lon = None
    high_lat = high_lon = None
    for number, line in enumerate(lines[9 + has_signs:], 10 + has_signs):
        if line != line.strip() or "  " in line:
            problems.append("line %d has stray spaces" % number)
            continue
        fields = line.split(" ")
        try:
            if previous_sign is not None and fields[0] != "S":
                raise ValueError("another line after an S line")
            if previous_turn is not None and fields[0] not in ("T", "S"):
                raise ValueError("another line after a T line")
            if fields[0] == "P":
                if seen_way:
                    raise ValueError("P line after a W line")
                on_expressway = fields[6:] == ["-1", "1"]
                if not (fields[1] in kinds and (
                        len(fields) == 6 or on_expressway or (
                            len(fields) == 7 and fields[1] in CAMERA_KINDS))):
                    raise ValueError("bad P line")
                lat5, lon5, limit, direction = [int(v) for v in fields[2:6]]
                if not ((limit == 0
                         or SPEED_MIN_KMH <= limit <= SPEED_MAX_KMH)
                        and -1 <= direction <= 359
                        and (on_expressway
                             or all(0 <= int(v) <= 359 for v in fields[6:]))):
                    raise ValueError("limit or direction out of range")
                key = (fields[1], lat5, lon5)
                if previous_point is not None and key < previous_point:
                    raise ValueError("P lines are not sorted")
                previous_point = key
                count_points += 1
                extent = (lat5, lon5, lat5, lon5)
            elif fields[0] == "W":
                seen_way = True
                if len(fields) != 12:
                    raise ValueError("bad W line")
                numbers = [int(v) for v in fields[1:11]]
                speed, moto, oneway, lanes, zone, klass = numbers[:6]
                if not (all(limit == 0
                            or SPEED_MIN_KMH <= limit <= SPEED_MAX_KMH
                            for limit in (speed, moto))
                        and (speed or moto)
                        and oneway in (0, 1)
                        and 0 <= lanes < 2 * CLOSED_TO_MOTORBIKES
                        and lanes % CLOSED_TO_MOTORBIKES <= 12
                        and zone in (0, 1, 2)
                        and 0 <= klass < len(HIGHWAY_CLASSES)):
                    raise ValueError("W attribute out of range")
                shape = polyline_decode(fields[11])
                if len(shape) < 2:
                    raise ValueError("way with fewer than 2 points")
                extent = (min(p[0] for p in shape), min(p[1] for p in shape),
                          max(p[0] for p in shape), max(p[1] for p in shape))
                if tuple(numbers[6:10]) != extent:
                    raise ValueError("stored bounds differ from the polyline")
                if polyline_encode(shape) != fields[11]:
                    raise ValueError("polyline is not canonical")
                key = (extent[0], extent[1])
                if previous_way is not None and key < previous_way:
                    raise ValueError("W lines are not sorted")
                previous_way = key
                count_ways += 1
            elif fields[0] == "T":
                if not (len(fields) == 9
                        and fields[1] in turn_signs.KINDS.values()
                        and fields[7] in turn_signs.WHO
                        and turn_signs.HOURS_RE.match(fields[8])):
                    raise ValueError("bad T line")
                lat5, lon5, heading, turned, away = [
                    int(value) for value in fields[2:7]]
                if not (0 <= heading <= 359 and 0 <= turned <= 359
                        and away >= 0):
                    raise ValueError("heading or distance out of range")
                key = (fields[1], lat5, lon5)
                if previous_turn is not None and key < previous_turn:
                    raise ValueError("T lines are not sorted")
                previous_turn = key
                count_turns += 1
                extent = (lat5, lon5, lat5, lon5)
            elif fields[0] == "S":
                if len(fields) != 8:
                    raise ValueError("bad S line")
                sign = tuple(int(value) for value in fields[1:])
                rider_signs.check_numbers(*sign)
                if previous_sign is not None and sign <= previous_sign:
                    raise ValueError("S lines are not sorted")
                previous_sign = sign
                count_signs += 1
                extent = sign[2:4] * 2
            else:
                raise ValueError("unknown line type")
        except ValueError as error:
            problems.append("line %d: %s" % (number, error))
            if len(problems) > 20:
                break
            continue
        if low_lat is None:
            low_lat, low_lon, high_lat, high_lon = extent
        else:
            low_lat = min(low_lat, extent[0])
            low_lon = min(low_lon, extent[1])
            high_lat = max(high_lat, extent[2])
            high_lon = max(high_lon, extent[3])
    if count_points != declared_points or count_points != expect_points:
        problems.append("P lines: %d in the file, %d in the header, %d built"
                        % (count_points, declared_points, expect_points))
    if count_ways != declared_ways or count_ways != expect_ways:
        problems.append("W lines: %d in the file, %d in the header, %d built"
                        % (count_ways, declared_ways, expect_ways))
    if count_turns != declared_turns or count_turns != expect_turns:
        problems.append("T lines: %d in the file, %d in the header, %d built"
                        % (count_turns, declared_turns, expect_turns))
    if (count_signs != declared_signs or count_signs != expect_signs
            or has_signs != bool(count_signs)):
        problems.append("S lines: %d in the file, %d in the header, %d built"
                        % (count_signs, declared_signs, expect_signs))
    if low_lat is not None:
        if box != [low_lat, low_lon, high_lat, high_lon]:
            problems.append("bbox header does not match the content")
        if not inside_pack_box(low_lat, low_lon, high_lat, high_lon):
            problems.append("the content reaches beyond the box of the pack")
    return problems


# --------------------------------------------------------------------------
# Plausibility: a sound file can still be the wrong thing to publish
# --------------------------------------------------------------------------

def content_problems(do_points, do_ways, points, ways, way_report):
    """Reasons not to trust an input that was read without any error."""
    problems = []
    if do_points and not points:
        problems.append("the input holds not a single alert point")
    if do_ways:
        if not ways:
            problems.append("the input holds not a single road with a limit")
        broken = way_report["skipped"].get("geometry incomplete", 0)
        total = way_report["raw_unique_ways"]
        if broken > MAX_INCOMPLETE_SHARE * total:
            problems.append(
                "%d of %d roads have nodes that are not in the input. It needs "
                "an extract that keeps ways complete, filtered without "
                "--omit-referenced." % (broken, total))
    return problems


def pack_counts(blob):
    """Count the content of a pack: {"points": n, "ways": n, "turns": n,
    "kinds": {}}, the last one for the points and the turns of each kind.

    A pack from the time before the turns has none, and its header names none.
    The signs of riders are only compared with the header: they come and go, so
    no guard counts on them.
    Raises ValueError when the bytes are not a complete pack of version 1.
    Line ends of Windows are accepted, a checkout may have changed them.
    """
    lines = blob.replace(b"\r\n", b"\n").split(b"\n")
    if lines[0] != b"WNPACK 1":
        raise ValueError("it does not start with WNPACK 1")
    kinds = {}
    points = ways = turns = signs = 0
    header = {b"turns": b"0", b"signs": b"0"}
    for line in lines[1:]:
        if line.startswith(b"W "):
            ways += 1
        elif line.startswith((b"P ", b"T ")):
            points += line[:1] == b"P"
            turns += line[:1] == b"T"
            bump(kinds, to_ascii(line.split(b" ")[1].decode("utf-8")))
        elif line.startswith(b"S "):
            signs += 1
        elif line.startswith(b"H "):
            _, key, value = line.split(b" ", 2)
            header[key] = value
    for key, count in ((b"points", points), (b"ways", ways),
                       (b"turns", turns), (b"signs", signs)):
        if header.get(key) != b"%d" % count:
            raise ValueError("it holds %d %s, its header says %s" % (
                count, key.decode("ascii"),
                to_ascii(header.get(key, b"nothing").decode("utf-8"))))
    return {"points": points, "ways": ways, "turns": turns, "kinds": kinds}


def read_old_pack(path):
    """Counts of the pack that --compare-with names, or BuildError.

    A guard that cannot work must not look like one that found nothing.
    """
    try:
        with open(path, "rb") as handle:
            counts = pack_counts(handle.read())
        if not counts["points"] or not counts["ways"]:
            raise ValueError("it holds no points or no ways")
    except (OSError, ValueError) as error:
        raise BuildError("cannot compare with the pack %s: %s" % (path, error))
    return counts


def shrink_problems(old, new):
    """What the new pack lost by more than MAX_SHRINK, as problem texts."""
    pairs = [("points", old["points"], new["points"]),
             ("ways", old["ways"], new["ways"]),
             ("turns", old["turns"], new["turns"])]
    for kind in sorted(old["kinds"]):
        name, least = (("points", GUARD_MIN_POINTS) if kind in KINDS else
                       ("turns", GUARD_MIN_TURNS))
        if old["kinds"][kind] >= least:
            pairs.append((name + " of the kind " + kind, old["kinds"][kind],
                          new["kinds"].get(kind, 0)))
    return ["%d %s, the old pack has %d (%.1f percent less)"
            % (now, name, before, 100.0 * (before - now) / before)
            for name, before, now in pairs
            if now < before * (1.0 - MAX_SHRINK)]


def write_pack(path, blob):
    """Write the pack through a temporary file in the same folder."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    temp = path + ".part"
    try:
        with open(temp, "wb") as handle:
            handle.write(blob)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.remove(temp)


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def parse_args(argv):
    here = os.path.dirname(os.path.abspath(__file__))
    parser = argparse.ArgumentParser(
        description="Build the offline Vietnam data pack (vn.wnpack) from "
                    "OpenStreetMap: from a filtered country extract "
                    "(--osm-file) or, for a single run by hand, through the "
                    "Overpass API.",
        epilog="Data (c) OpenStreetMap contributors, ODbL 1.0. See the "
               "module docstring for the steps with an extract, the licence "
               "duties and the Overpass etiquette.")
    parser.add_argument("--out", default=None, metavar="PATH",
                        help="pack file to write")
    parser.add_argument("--osm-file", default=None, metavar="PATH",
                        help="read this OSM XML file (.osm or .osm.gz, "
                             "filtered with osmium) instead of asking a "
                             "query server; needs --osm-timestamp")
    parser.add_argument("--osm-timestamp", default=None, metavar="TIME",
                        help="state of the data in the --osm-file, for "
                             "example 2026-12-23T21:20:51Z; at most 14 days "
                             "old")
    parser.add_argument("--signs", default=None, metavar="LIST",
                        help="list of the signs that riders of NaviTap have "
                             "written down (default: none); needs --osm-file")
    parser.add_argument("--signs-roads", default=None, metavar="PATH",
                        help="OSM XML file with all roads around these signs")
    parser.add_argument("--print-osmium-filters", action="store_true",
                        help="print the filter expressions for 'osmium "
                             "tags-filter --expressions=FILE' and exit")
    parser.add_argument("--compare-with", default=None, metavar="OLDPACK",
                        help="write nothing when the new pack has over 25 "
                             "percent fewer points, ways or turns, or fewer "
                             "of a common kind, than this pack")
    cameras = parser.add_mutually_exclusive_group()
    cameras.add_argument("--cameras", metavar="TABLE",
                         default=os.path.join(here, "cameras",
                                              "vn_official.tsv"),
                         help="table of the cameras that the police publish "
                              "(default: cameras/vn_official.tsv next to this "
                              "script)")
    cameras.add_argument("--no-cameras", dest="cameras", action="store_const",
                         const=None, help="leave these cameras out")
    limits = parser.add_mutually_exclusive_group()
    limits.add_argument("--limits", metavar="TABLE",
                        default=os.path.join(here, "limits",
                                             "vn_official.tsv"),
                        help="table of the speed limits that the authorities "
                             "publish (default: limits/vn_official.tsv next "
                             "to this script); it needs --osm-file")
    limits.add_argument("--no-limits", dest="limits", action="store_const",
                        const=None, help="leave these limits out")
    parser.add_argument("--cache", default=os.path.join(here, ".packcache"),
                        metavar="DIR",
                        help="folder for raw Overpass responses "
                             "(default: .packcache next to this script)")
    parser.add_argument("--date", default=None, metavar="YYYY-MM-DD",
                        help="date for the 'H generated' line (default: today)")
    parser.add_argument("--offline", action="store_true",
                        help="use cached responses only; fail if one is "
                             "missing")
    parser.add_argument("--only", choices=("points", "ways", "all"),
                        default="all", help="what to extract (default: all)")
    parser.add_argument("--allow-partial", action="store_true",
                        help="write the pack even when some queries failed "
                             "or their cached answers are out of date")
    args = parser.parse_args(argv)
    if args.date is None:
        args.date = time.strftime("%Y-%m-%d")
    if not DATE_RE.match(args.date):
        parser.error("--date must look like 2026-12-23")
    try:
        time.strptime(args.date, "%Y-%m-%d")
    except ValueError:
        parser.error("--date is not a real calendar date")
    if args.osm_timestamp is not None and args.osm_file is None:
        parser.error("--osm-timestamp belongs to --osm-file")
    if args.signs is not None and args.osm_file is None:
        parser.error("--signs needs --osm-file")
    if args.signs_roads is not None and args.signs is None:
        parser.error("--signs-roads belongs to --signs")
    if args.compare_with is not None and args.only != "all":
        parser.error("--compare-with needs a complete build, without --only")
    if args.out is None and not args.print_osmium_filters:
        parser.error("name the pack file with --out")
    return args


def collect_from_servers(client, do_points, do_ways, point_collector,
                         turn_collector, way_collector):
    """Fill the collectors with the answers of the query servers.

    Returns (incomplete, check_data): the labels of everything that is missing
    or out of date, and the answer to the count check or None.
    """
    client.planned = ((3 if do_points else 0)
                      + (1 + sum(len(plan[2]) for plan in WAY_PLAN)
                         if do_ways else 0))
    check_data = None
    incomplete = []
    if do_points:
        for label, query in points_queries():
            status, data = client.resolve(label, query,
                                          validator=check_point_answer)
            if status == "ok":
                point_collector.add_response(data)
            else:
                incomplete.append(label)
        label = "turns that a sign forbids"
        status, data = client.resolve(label, turns_query(),
                                      validator=check_turn_answer)
        if status == "ok":
            turn_collector.add_response(data)
        else:
            incomplete.append(label)
    if do_ways:
        for group, classes, cells in WAY_PLAN:
            for cell in cells:
                if not fetch_way_cell(client, group, classes, cell,
                                      way_collector):
                    incomplete.append("ways %s %s" % (group, fmt_cell(cell)))
        # The count check is optional: the pack does not depend on it.
        before = len(client.failed)
        status, data = client.resolve(CHECK_LABEL, check_query(),
                                      splittable=True,
                                      validator=check_count_answer)
        if status == "ok":
            check_data = data
        else:
            del client.failed[before:]

    # The answers of one pack must show nearly the same state of the map. A
    # cache that was filled months apart is reported, not silently mixed.
    timestamps = (point_collector.timestamps + turn_collector.timestamps
                  + way_collector.timestamps)
    if timestamps:
        newest = max(timestamps)
        floor = timestamp_seconds(newest) - MAX_CACHE_SPREAD_S
        for answer in client.answers:
            if answer["label"] == CHECK_LABEL:
                continue
            if timestamp_seconds(answer["osm_base"]) >= floor:
                continue
            reason = ("answer in the cache is out of date: data of %s, the "
                      "newest answer is of %s. Delete %s.json.gz and run "
                      "again." % (answer["osm_base"], newest,
                                  answer["cache_key"]))
            log("OUT OF DATE: %s: %s" % (answer["label"], reason))
            client.failed.append({"label": answer["label"], "reason": reason,
                                  "key": answer["cache_key"], "query": ""})
            incomplete.append(answer["label"])
    return incomplete, check_data


def signs_of_riders(args, source):
    """Return (list of S tuples, report dictionary), see rider_signs.py."""
    sources = [source]
    if args.signs_roads is not None:
        sources.append(OsmFile(args.signs_roads, source.timestamp))
        # How much lies around the signs would tell when one more has come.
        sources[1].read(is_quiet=True)
    try:
        return rider_signs.signs_for_pack(args.signs, sources,
                                          closed_to_motorbikes)
    except (OSError, rider_signs.NotAList) as error:
        raise BuildError("cannot use the signs %s: %s" % (args.signs, error))


def publish_pack(args, points, ways, turns, signs, osm_timestamp, old_pack,
                 summary):
    """Build the pack, check it and write it. Returns the exit code.

    Nothing touches the file of --out before every check has passed.
    """
    credit = ATTRIBUTION
    if summary["official_cameras"] is not None:
        credit += CAMERA_CREDIT
    if (summary["published_limits"] or {}).get("lines"):
        credit += ("" if credit.endswith(".") else ".") + LIMIT_CREDIT
    blob, bbox = build_pack_bytes(points, ways, args.date, osm_timestamp,
                                  credit, turns, signs)
    problems = self_check(blob, len(points), len(ways), len(turns),
                          len(signs))
    if problems:
        for problem in problems:
            log("SELF CHECK FAILED: " + problem)
        summary["self_check"] = problems
        return 1
    new_pack = pack_counts(blob)
    if old_pack is not None:
        problems = shrink_problems(old_pack, new_pack)
        summary["comparison"] = {"with": os.path.abspath(args.compare_with),
                                 "old": old_pack, "new": new_pack,
                                 "problems": problems}
        if problems:
            for problem in problems:
                log("NOT WRITTEN, THE PACK SHRANK: " + problem)
            log("If this loss is real, build once without --compare-with and "
                "compare with that pack from then on.")
            return 4
    write_pack(args.out, blob)
    with open(args.out, "rb") as handle:
        on_disk = handle.read()
    summary["self_check"] = "passed" if on_disk == blob else "failed"
    summary["pack"] = {
        "path": os.path.abspath(args.out),
        "bytes": len(blob),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "points": len(points),
        "points_by_kind": dict(
            (kind, count) for kind, count in new_pack["kinds"].items()
            if kind in KINDS),
        "ways": len(ways),
        "turns": len(turns),
        "turns_by_kind": dict(
            (kind, count) for kind, count in new_pack["kinds"].items()
            if kind not in KINDS),
        "bbox": [fmt_e5(value) for value in bbox],
        "osm_timestamp": osm_timestamp,
    }
    if on_disk != blob:
        log("SELF CHECK FAILED: the file on disk differs from what was built")
        return 1
    return 0


def run(args):
    do_points = args.only in ("points", "all")
    do_ways = args.only in ("ways", "all")
    old_pack = None
    if args.compare_with is not None:
        old_pack = read_old_pack(args.compare_with)
    # Read first: a wrong line should not cost the time of a whole build.
    cameras = None
    if do_points and args.cameras is not None:
        cameras = read_camera_table(args.cameras)
    published = None
    if do_ways and args.limits is not None:
        try:
            rows = published_limits.read_table(args.limits)
        except published_limits.TableError as error:
            raise BuildError(str(error))
        # The queries ask for roads with a limit alone.
        if args.osm_file is not None:
            published = published_limits.Published(rows, args.date)
        elif rows:
            log("The published limits stay out: they need --osm-file.")

    # The source is the only part that differs, see the module docstring.
    point_collector = PointCollector()
    turn_collector = TurnCollector()
    way_collector = WayCollector()
    incomplete = []
    check_data = None
    if args.osm_file is not None:
        source = OsmFile(args.osm_file, check_data_state(args.osm_timestamp))
        log("build_vn_pack: %s, file %s, data of %s" % (
            args.only, args.osm_file, source.timestamp))
        source.read()
        if do_points:
            point_collector.add_response(source.point_answer())
            turn_collector.add_response(source.turn_answer())
        if published is not None and published.rows:
            published.lay_on(published_roads(
                source.big_roads(published.names_one)))
            way_collector.published = published.pieces
        if do_ways:
            way_collector.add_response(source.way_answer(
                way_collector.published))
    else:
        source = Overpass(args.cache, args.offline)
        log("build_vn_pack: %s, cache %s, %s" % (
            args.only, args.cache,
            "offline" if args.offline else "online, one request at a time"))
        incomplete, check_data = collect_from_servers(
            source, do_points, do_ways, point_collector, turn_collector,
            way_collector)

    points, point_report = ([], None)
    turns, turn_report = ([], None)
    signs, sign_report = ([], None)
    ways, way_report = ([], None)
    if args.signs is not None:
        signs, sign_report = signs_of_riders(args, source)
    if do_points:
        points, point_report = point_collector.build()
        turns, turn_report = turn_collector.build()
    if do_ways:
        ways, way_report = way_collector.build()
        way_report["server_count_check"] = (
            read_check(check_data, way_report) if check_data is not None
            else None)

    timestamps = (point_collector.timestamps + turn_collector.timestamps
                  + way_collector.timestamps)
    summary = {
        "format": "WNPACK 1",
        "only": args.only,
        "generated": args.date,
        "complete": not incomplete,
        "osm_timestamp_oldest": min(timestamps) if timestamps else None,
        "osm_timestamp_newest": max(timestamps) if timestamps else None,
        "points": point_report,
        "turns": turn_report,
        "rider_signs": sign_report,
        "ways": way_report,
        "official_cameras": None,
        "published_limits": None,
        "pack": None,
    }

    problems = []
    if not incomplete:
        problems = content_problems(do_points, do_ways, points, ways,
                                    way_report)
    if published is not None and published.rows:
        for key, word in (("left_out", "LEFT OUT"),
                          ("refused_to_raise", "MUST NOT RAISE THE MAP"),
                          ("held_by_a_newer_check", "OLDER THAN THE MAP"),
                          ("doubtful", "DOUBTFUL")):
            for line in published.report[key]:
                log("PUBLISHED LIMIT %s: %s" % (word, to_ascii(line)))
        summary["published_limits"] = dict(
            published.report, table=os.path.abspath(args.limits),
            lines=way_collector.published_lines)
        if published.problem():
            problems.append(published.problem())
    if do_points and do_ways:
        points, point_report["for_cars_alone"] = mark_expressway_points(
            points, ways)
    # Only now: the cameras must not hide that the map delivered nothing.
    if cameras is not None:
        points, summary["official_cameras"] = add_official_cameras(
            points, cameras, args.cameras)
    if incomplete and not args.allow_partial:
        log("NOT WRITTEN: %d queries are missing or out of date. Run the "
            "script again to resume (the cache keeps what arrived), or pass "
            "--allow-partial." % len(incomplete))
        exit_code = 2
    elif not timestamps:
        log("NOT WRITTEN: no data at all.")
        exit_code = 2
    elif problems:
        for problem in problems:
            log("NOT WRITTEN: " + problem)
        summary["input_problems"] = problems
        exit_code = 2
    else:
        exit_code = publish_pack(args, points, ways, turns, signs,
                                 min(timestamps), old_pack, summary)
        if exit_code == 0 and incomplete:
            exit_code = 3
    summary.update(source.report())
    log("SUMMARY")
    log(json.dumps(summary, ensure_ascii=True, indent=2, sort_keys=True))
    return exit_code


def main(argv=None):
    args = parse_args(argv)
    if args.print_osmium_filters:
        for expression in osmium_filters():
            log(expression)
        return 0
    try:
        return run(args)
    except BuildError as error:
        log("NOT WRITTEN: %s" % error)
        return 2
    except KeyboardInterrupt:
        log("Interrupted. Start the script again, queries that were answered "
            "come from the cache.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
