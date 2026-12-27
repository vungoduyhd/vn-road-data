#!/usr/bin/env python3
"""How often the law gives the number that is posted.

road_kinds.py never looks at a posted number when it works a kind out. So the
roads that have one show how good the kinds are: this compares, kilometre by
kilometre, the number by the law with the number on the map.

The weights behind "built up or not" were fitted on the posted roads of the whole
country. Fifteen numbers do not learn 15,000 km by heart: fitted without a tile
of 0.2 degrees they say the same about it, see OUTSIDE_FROM in road_kinds.py.
"""

import math

import road_base as base
import road_kinds as kinds

TOWNS = (("Sài Gòn", 10.7760, 106.6800, 14.0), ("Hà Nội", 21.0200, 105.8300, 11.0), ("Đà Nẵng", 16.0600, 108.2100, 8.0),
         ("Hải Phòng", 20.8500, 106.6900, 8.0), ("Cần Thơ", 10.0300, 105.7700, 7.0), ("Biên Hòa", 10.9500, 106.8400, 7.0),
         ("Huế", 16.4600, 107.5900, 6.0), ("Nha Trang", 12.2500, 109.1850, 6.0), ("Buôn Ma Thuột", 12.6800, 108.0400, 6.0),
         ("Vinh", 18.6800, 105.6800, 6.0))
CLASS_NAMES = {1: "trunk", 2: "primary", 3: "secondary", 4: "tertiary", 5: "unclassified", 6: "residential", 8: "trunk_link",
               9: "primary_link", 10: "secondary_link", 11: "tertiary_link", 12: "living_street"}
ZONES = ("zone built up, likely", "zone built up", "zone outside", "zone outside, likely")


def around_the_city(lat, lon):
    return kinds.CITY[0] <= lat <= kinds.CITY[2] and kinds.CITY[1] <= lon <= kinds.CITY[3]


def town_of(lat, lon):
    for name, north, east, reach in TOWNS:
        y = (lat * 1e-5 - north) * 111.195
        x = (lon * 1e-5 - east) * 111.195 * math.cos(math.radians(north))
        if x * x + y * y <= reach * reach:
            return name
    return None


def posted_for(vehicle, road):
    """The posted number as the app counts it: for a motorbike never above 70, and 60 where 80 stands on a two way line."""
    if vehicle == "car":
        return road.speed
    return min(road.speed, 60 if road.speed >= 80 and not road.oneway else 70)


class Tally(object):

    def __init__(self):
        self.km = [0.0, 0.0, 0.0]          # right, too low, too high
        self.roads = [0, 0, 0]
        self.by = {}                       # difference -> km

    def add(self, km, difference):
        self.km[0 if difference == 0 else 1 if difference < 0 else 2] += km
        self.by[difference] = self.by.get(difference, 0.0) + km

    def text(self):
        total, roads = sum(self.km) or 1.0, sum(self.roads) or 1
        return "%8.0f km  right %5.1f  low %5.1f  high %5.1f    %6d roads  right %5.1f  low %5.1f  high %5.1f" % (
            (total,) + tuple(100.0 * v / total for v in self.km) + (roads,) + tuple(100.0 * v / roads for v in self.roads))


def groups_of(road, lat, lon):
    yield "all"
    yield "around Ho Chi Minh City" if around_the_city(lat, lon) else "elsewhere"
    yield "class " + CLASS_NAMES[road.cls]
    yield "one way line" if road.oneway else "two way line"
    town = town_of(lat, lon)
    if town:
        yield "town " + town
        yield "town %s, %s" % (town, "one way line" if road.oneway else "two way line")
    middle = len(road.around) // kinds.KINDS_AROUND // 2 * kinds.KINDS_AROUND + 10
    commune = road.around[middle:middle + 1]
    yield {"@": "in a ward (phường)", "A": "in a rural commune (xã)"}.get(commune, "in neither of them")


def measure(roads, only=lambda road: True):
    """{(vehicle, group): Tally} over the roads with a posted number, expressways left out."""
    tallies = {}
    for road in roads:
        if not road.speed or road.flags & base.F_EXPRESSWAY or road.cls not in CLASS_NAMES or not only(road):
            continue
        lat, lon = road.place(road.length / 2.0)
        groups = list(groups_of(road, lat, lon))
        for vehicle in ("car", "motorbike"):
            if vehicle == "motorbike" and road.flags & base.F_NO_MOTORBIKES:
                continue
            most = {}
            for start, end, way, zone in kinds.pieces_of(road):
                difference = kinds.law_kmh(vehicle, way, zone) - posted_for(vehicle, road)
                most[difference] = most.get(difference, 0.0) + end - start
                tallies.setdefault((vehicle, ZONES[zone]), Tally()).add((end - start) / 1000.0, difference)
            settled = max(most, key=lambda d: (most[d], -abs(d)))
            for group in groups:
                tally = tallies.setdefault((vehicle, group), Tally())
                for difference, size in most.items():
                    tally.add(size / 1000.0, difference)
                tally.roads[0 if settled == 0 else 1 if settled < 0 else 2] += 1
    return tallies


def checks(roads):
    """Zone and median each by itself, where the posted number can only come from the law."""
    zone = {}
    median = {}
    for road in roads:
        if not road.speed or road.flags & base.F_EXPRESSWAY or road.cls not in (1, 2, 3, 4, 5, 6):
            continue
        lat, lon = road.place(road.length / 2.0)
        half = "around Ho Chi Minh City" if around_the_city(lat, lon) else "elsewhere"
        for start, end, way, where in kinds.pieces_of(road):
            divided = kinds.divided(way)
            size = (end - start) / 1000.0
            truth = {(0, 50): "built up", (0, 80): "outside", (1, 60): "built up", (1, 90): "outside",
                     (1, 80): "outside"}.get((divided, road.speed))
            if truth:
                key = (half, truth, ZONES[where][5:])
                zone[key] = zone.get(key, 0.0) + size
            if road.speed in (50, 60) and where == kinds.BUILT_UP:
                key = (road.speed, "median or two lanes" if divided else "neither")
                median[key] = median.get(key, 0.0) + size
    lines = ["Zone by itself (posted 50 without a median or 60 with one: built up; 80 without, 80 or 90 with one: outside), km"]
    for half in ("around Ho Chi Minh City", "elsewhere"):
        for truth in ("built up", "outside"):
            row = [zone.get((half, truth, ZONES[number][5:]), 0.0) for number in (1, 0, 3, 2)]
            total = sum(row) or 1.0
            lines.append("    %-24s posted says %-9s tool says built up %5.1f %%, likely %5.1f %%, outside likely %5.1f %%, outside %5.1f %%  (%.0f km)" % (
                (half, truth + ":") + tuple(100.0 * v / total for v in row) + (total,)))
    lines.append("Median by itself (posted 50 or 60 where the tool is sure of built up), km")
    for speed in (50, 60):
        row = [median.get((speed, name), 0.0) for name in ("neither", "median or two lanes")]
        total = sum(row) or 1.0
        lines.append("    posted %d: tool says no median %5.1f %%, median or two lanes one way %5.1f %%  (%.0f km)" % (
            speed, 100.0 * row[0] / total, 100.0 * row[1] / total, total))
    return lines


def report(roads):
    lines = []
    for title, only in (
            ("Every road with a posted number", lambda road: True),
            ("Only where the posted number is one that the law can give (50, 60, 80, 90): elsewhere only a sign can know it",
             lambda road: road.speed in (50, 60, 80, 90))):
        lines.append(title)
        tallies = measure(roads, only)
        for vehicle in ("car", "motorbike"):
            lines.append("  " + vehicle)
            for key in sorted(tallies, key=lambda k: (k[1] != "all", k[1])):
                if key[0] == vehicle:
                    lines.append("    %-28s %s" % (key[1], tallies[key].text()))
            by = tallies[(vehicle, "all")].by
            total = sum(by.values())
            lines.append("    by how much (km/h: percent of the km): "
                         + ", ".join("%+d: %.1f" % (d, 100.0 * by[d] / total) for d in sorted(by) if by[d] >= 0.001 * total))
        lines.append("")
    lines.extend(checks(roads))
    lines.append("")
    lines.append("Posted number (km) by what the tool takes the road for: car number by the law")
    table = {}
    for road in roads:
        if road.speed and not road.flags & base.F_EXPRESSWAY and road.cls in CLASS_NAMES:
            for start, end, way, zone in kinds.pieces_of(road):
                row = table.setdefault(road.speed, {})
                law = kinds.law_kmh("car", way, zone)
                row[law] = row.get(law, 0.0) + (end - start) / 1000.0
    for posted in sorted(table):
        if sum(table[posted].values()) >= 5:
            lines.append("  posted %3d: " % posted
                         + "  ".join("law %d: %5.0f" % (law, table[posted].get(law, 0.0)) for law in (50, 60, 80, 90)))
    return "\n".join(lines) + "\n"
