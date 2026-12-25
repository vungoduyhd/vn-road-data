#!/usr/bin/env python3
"""Make vn_official.tsv and sources.tsv from tables of placed cameras.

    python make_table.py [--sources LISTS.tsv] [TABLE.tsv ...]

Each TABLE has the columns kind, lat, lon, heading, limit, source, name and may
have a column since and others, which are not needed here. The lines of a list
("hanoi-1" of the source "hanoi-1/23") take the place of all lines that the
project has of this list. The lines of the other lists stay. A camera that is
switched off in vn_official.tsv with a "#" in front of its line stays switched
off, also when a new table has the same source up to 40 m away. Without a TABLE
the two files are only checked and put in order, which is useful after a change
by hand.

Each LISTS file has the columns key, province, authority, date and address (or
url). Only the lists that have a camera get into sources.tsv. A list that is
already there needs no LISTS file. An empty since becomes the date of the list.
The list "rieng" is for cameras that the owner of the app adds by hand: it needs
no source, but every line of it needs its own since.

Nothing is written when a line would stop build_vn_pack.py, or when the source
of a list is not known. What the builder accepts but looks odd is printed under
LOOK AT, and the lists that no TABLE has are named, because a list that was
withdrawn stays until its lines are deleted by hand. Exit code 0 when both files
were written, else 1.
"""

import argparse
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import build_vn_pack as builder  # noqa: E402  (its folder had to come first)

TABLE = "vn_official.tsv"
SOURCES = "sources.tsv"
SOURCE_COLUMNS = ("key", "province", "authority", "date", "address")
OWN_LIST = "rieng"      # Vietnamese for "of one's own"


def read_rows(path, needed):
    """(rows as dictionaries, comment lines) of a text with tabs."""
    rows = []
    comments = []
    header = None
    with open(path, "r", encoding="utf-8-sig") as handle:
        for line in handle.read().splitlines():
            if line.startswith("#"):
                comments.append(line)
            elif header is None and line.strip():
                header = line.split("\t")
                missing = [name for name in needed if name not in header]
                if missing:
                    raise ValueError("%s has no column %s"
                                     % (path, ", ".join(missing)))
            elif line.strip():
                fields = [field.strip() for field in line.split("\t")]
                if len(fields) > len(header):
                    raise ValueError("%s: too many fields in: %s"
                                     % (path, line))
                fields += [""] * (len(header) - len(fields))
                rows.append(dict(zip(header, fields)))
    return rows, comments


def table_line(row):
    return "\t".join(row[name] for name in builder.CAMERA_COLUMNS)


def camera_key(line, tomorrow):
    """What makes a camera: its list and number, kind and place."""
    kind, lat5, lon5, _, _, source = builder.camera_row(line, tomorrow)
    return source, kind, lat5, lon5


def is_same_camera(one, other):
    """The same number of the same list, at most a little moved. (A very wide
    junction has two points with one source, further apart than that.)"""
    return one[0] == other[0] and builder.distance_m(
        one[2] / 100000.0, one[3] / 100000.0, other[2] / 100000.0,
        other[3] / 100000.0) <= builder.OFFICIAL_DEDUPE_M


def in_order(source):
    """Sorts hanoi-1/9 before hanoi-1/10."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part)
            for part in re.findall(r"[0-9]+|[^0-9]+", source)]


def make(folder, table_paths, source_paths):
    """Returns (camera lines, source lines, remarks for the one who runs it)."""
    tomorrow = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 86400))
    own_table = os.path.join(folder, TABLE)
    own_sources = os.path.join(folder, SOURCES)
    lists = {}
    for path in ([own_sources] if os.path.exists(own_sources) else []) \
            + source_paths:
        rows, _ = read_rows(path, SOURCE_COLUMNS[:-1])
        for row in rows:
            row["address"] = row.get("address") or row.get("url") or ""
            lists[row["key"]] = row

    rows, comments = [], []
    if os.path.exists(own_table):
        rows, comments = read_rows(own_table, builder.CAMERA_COLUMNS)
    new_rows = []
    for path in table_paths:
        new_rows += read_rows(path, builder.CAMERA_COLUMNS[:-1])[0]
    renewed = set(row["source"].split("/")[0] for row in new_rows)
    rows = [row for row in rows
            if row["source"].split("/")[0] not in renewed] + new_rows

    problems = []
    cameras = {}
    switched_off = {}
    texts = []
    for comment in comments:
        try:
            line = comment.lstrip("# ")
            switched_off[camera_key(line, tomorrow)] = "#" + line
        except ValueError:
            texts.append(comment)
    remarks = []
    for row in rows:
        name = row["source"].split("/")[0]
        if name not in lists and name != OWN_LIST:
            problems.append("%s: no source is known for the list %s"
                            % (row["source"], name))
            continue
        if not row.get("since"):
            row["since"] = lists.get(name, {}).get("date", "")
        line = table_line(row)
        try:
            key = camera_key(line, tomorrow)
        except ValueError as error:
            problems.append("%s: %s" % (row["source"], error))
            continue
        if any(is_same_camera(key, off) for off in switched_off):
            continue
        cameras[key] = line
        words = row["name"].lower()
        if (row["name"].startswith("\u0110o t\u1ed1c \u0111\u1ed9")
                and row["kind"] != "speedCamera"):
            remarks.append("LOOK AT %s: measures speed, but is a %s"
                           % (row["source"], row["kind"]))
        elif (("red light" in words or "\u0111\u00e8n \u0111\u1ecf" in words)
              and row["kind"] == "trafficCamera"):
            remarks.append("LOOK AT %s: watches the red light, but is a %s"
                           % (row["source"], row["kind"]))
    if not cameras and not problems:
        problems.append("there is no camera at all")
    if problems:
        raise ValueError("\n".join(problems))

    cameras.update(switched_off)
    order = sorted(cameras, key=lambda key: (in_order(key[0]),) + key[1:])
    used = set(key[0].split("/")[0] for key in cameras)
    if table_paths and used - renewed:
        remarks.append("In no new table, left as they were: %s"
                       % ", ".join(sorted(used - renewed, key=in_order)))
    source_lines = []
    for name in sorted(used & set(lists), key=in_order):
        source_lines.append("\t".join(lists[name][column]
                                      for column in SOURCE_COLUMNS))
    header = "\t".join(builder.CAMERA_COLUMNS)
    return (texts + [header] + [cameras[key] for key in order],
            ["\t".join(SOURCE_COLUMNS)] + source_lines, remarks)


def write(path, lines):
    with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines) + "\n")
    os.replace(path + ".tmp", path)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Make vn_official.tsv and sources.tsv from tables of "
                    "placed cameras.")
    parser.add_argument("tables", nargs="*", metavar="TABLE.tsv",
                        help="placed cameras; their lists replace those of "
                             "the project")
    parser.add_argument("--sources", action="append", default=[],
                        metavar="LISTS.tsv", help="where the lists come from")
    parser.add_argument("--folder", default=HERE,
                        help="where %s and %s are (default: next to this "
                             "script)" % (TABLE, SOURCES))
    args = parser.parse_args(argv)
    try:
        cameras, sources, remarks = make(args.folder, args.tables,
                                         args.sources)
    except (OSError, ValueError) as error:
        builder.log("NOTHING WRITTEN: %s" % error)
        return 1
    write(os.path.join(args.folder, TABLE), cameras)
    write(os.path.join(args.folder, SOURCES), sources)
    counts = {}
    for line in cameras:
        kind = line.split("\t")[0]
        if kind in builder.CAMERA_KINDS:
            builder.bump(counts, kind)
    for text in remarks:
        builder.log(text)
    builder.log("%d lists, %s" % (len(sources) - 1, ", ".join(
        "%d %s" % (counts[kind], kind) for kind in sorted(counts))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
