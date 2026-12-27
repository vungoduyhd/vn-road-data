#!/usr/bin/env python3
"""Where houses stand along the roads: every roof of the open building map, as a grid of small cells.

    python3 roofs.py <folder for the result>

The map of OpenStreetMap holds one house in thirty of Vietnam. The buildings of Overture Maps (OpenStreetMap, the roofs that Google and
Microsoft have found on pictures from the air; ODbL) hold nearly all of them. road_base.py asks this grid how closely a road is lined with
houses, which is what the authorities look at before they put up the sign of a built up area.

The result is roofs.npy: rows from south to north, columns from west to east, cells of STEP (1e-5 degrees), in each the number of roofs whose
middle lies in it, 255 at most, and roofs.txt with the numbers of the run.
"""

import os
import re
import sys
import time
import urllib.parse
import urllib.request

import duckdb
import numpy

RELEASE = "2026-12-16.0"
HOST = "https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com"
FOLDER = "release/%s/theme=buildings/type=building/" % RELEASE
STEP = 20                                       # 0.0002 degrees, 22 m
SOUTH, WEST, NORTH, EAST = 830000, 10210000, 2350000, 10960000
ROWS, COLUMNS = (NORTH - SOUTH) // STEP, (EAST - WEST) // STEP
START = time.time()


def said(text):
    print("%5.0f s  %s" % (time.time() - START, text), flush=True)


def ways_in():
    """The bucket by its short address, and else file by file over the web."""
    yield "read_parquet('s3://overturemaps-us-west-2/%s*')" % FOLDER
    files, more = [], ""
    while True:
        with urllib.request.urlopen("%s/?list-type=2&prefix=%s%s" % (HOST, FOLDER, more), timeout=60) as answer:
            text = answer.read().decode()
        files += re.findall(r"<Key>([^<]+)</Key>", text)
        token = re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", text)
        if not token:
            break
        more = "&continuation-token=" + urllib.parse.quote(token.group(1), safe="")
    said("%d files over the web" % len(files))
    yield "read_parquet([" + ", ".join("'%s/%s'" % (HOST, name) for name in files if not name.endswith("/")) + "])"


def main(argv):
    folder = argv[1]
    con = duckdb.connect()
    for line in ("INSTALL httpfs", "LOAD httpfs", "SET s3_region='us-west-2'", "SET http_retries=8", "SET http_timeout=180",
                 "SET enable_http_metadata_cache=true", "SET preserve_insertion_order=false"):
        try:
            con.execute(line)
        except Exception as problem:
            said(("%s: %s" % (line, problem))[:300])
    grid = numpy.zeros((ROWS, COLUMNS), dtype=numpy.uint8)
    query = """
        SELECT CAST(floor(((bbox['ymin'] + bbox['ymax']) / 2 * 1e5 - {south}) / {step}) AS INTEGER) AS r,
               CAST(floor(((bbox['xmin'] + bbox['xmax']) / 2 * 1e5 - {west}) / {step}) AS INTEGER) AS c, count(*) AS n,
               CAST(sum(CASE WHEN sources[1]['dataset'] = 'OpenStreetMap' THEN 1 ELSE 0 END) AS BIGINT) AS osm
        FROM {source}
        WHERE bbox['xmin'] BETWEEN {w} AND {e} AND bbox['ymin'] BETWEEN {s} AND {n}
        GROUP BY 1, 2"""
    for source in ways_in():
        try:
            total = osm = 0
            # A strip of one degree at a time: the memory of the machine is small.
            for band in range(SOUTH // 100000, NORTH // 100000 + 1):
                low, high = max(band, SOUTH / 1e5), min(band + 1, NORTH / 1e5)
                if low >= high:
                    continue
                table = con.execute(query.format(south=SOUTH, west=WEST, step=STEP, source=source, w=WEST / 1e5, e=EAST / 1e5 - 0.001,
                                                 s=low, n=high - 1e-9)).fetchnumpy()
                r, c, n = table["r"], table["c"], table["n"]
                keep = (r >= 0) & (r < ROWS) & (c >= 0) & (c < COLUMNS)
                r, c, n = r[keep], c[keep], n[keep]
                # A cell on the border of two strips comes twice.
                grid[r, c] = numpy.minimum(255, grid[r, c].astype(numpy.int64) + n).astype(numpy.uint8)
                total += int(n.sum())
                osm += int(table["osm"].sum())
                said("up to %d degrees north: %d roofs" % (band + 1, total))
            break
        except Exception as problem:
            said(("not this way: %s" % problem)[:600])
            grid[:] = 0
    else:
        return 1
    numpy.save(os.path.join(folder, "roofs.npy"), grid)
    with open(os.path.join(folder, "roofs.txt"), "w", encoding="utf-8", newline="\n") as out:
        out.write("release %s\nroofs in the box %d\nfirst named by OpenStreetMap %d\ncells with a roof %d\n"
                  % (RELEASE, total, osm, int((grid > 0).sum())))
    said("%d cells hold a roof" % int((grid > 0).sum()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
