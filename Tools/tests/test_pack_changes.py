"""The small file with the changes between two packs."""

import random
import unittest

import pack_support     # noqa: F401  (makes the tools importable)
import pack_changes
from pack_changes import Changes, ChangesError, Reference, make

BASE = b"""WNPACK 1
H region VN
H generated 2026-12-23
H osm_timestamp 2026-12-23T07:19:07Z
H attribution (c) OpenStreetMap contributors
H bbox 10.50000 106.00000 10.60000 106.10000
H points 3
H ways 2
P speedBump 1050000 10600000 0 -1
P speedBump 1051000 10600000 0 -1
P stopSign 1052000 10600000 0 -1
W 60 0 0 2 0 2 1050000 10600000 1050000 10601000 abc
W 50 0 1 0 0 6 1055000 10600000 1055000 10601000 de`f
"""
NEW = BASE.replace(b"2026-12-23\n", b"2026-12-25\n").replace(
    b"T07:19:07Z", b"T23:00:00Z").replace(b"H points 3", b"H points 2").replace(
    b"P speedBump 1051000 10600000 0 -1\n", b"").replace(
    b"W 60 0 0 2 0 2", b"W 40 0 0 2 0 2")

# The app has a test with the very same two packs and the very same text.
TEXT = b"""WNCHANGES 1
H osm_timestamp 2026-12-23T23:00:00Z
H attribution (c) OpenStreetMap contributors, ODbL 1.0, openstreetmap.org/copyright
H base vn-20261223T071907Z.wnpack 399 2f0f3094
H pack vn.wnpack 365 7f8fb05f
@ 2 2 2
H generated 2026-12-25
H osm_timestamp 2026-12-23T23:00:00Z
@ 6 1 1
H points 2
@ 9 1 0
@ 11 1 1
W 40 0 0 2 0 2 1050000 10600000 1050000 10601000 abc
"""


class ChangesTests(unittest.TestCase):

    def test_the_file_as_the_app_reads_it(self):
        self.assertEqual(make(BASE, NEW, "vn-20261223T071907Z.wnpack").decode(),
                         TEXT.decode())
        read = Changes(TEXT)
        self.assertEqual(read.timestamp, "2026-12-23T23:00:00Z")
        self.assertEqual(read.base.name, "vn-20261223T071907Z.wnpack")
        self.assertEqual(read.pack.name, "vn.wnpack")
        self.assertEqual(read.apply(BASE), NEW)

    def test_the_same_pack_has_no_changes(self):
        text = make(NEW, NEW, "vn-1.wnpack")
        self.assertEqual(text.count(b"\n"), 5)
        self.assertEqual(Changes(text).apply(NEW), NEW)

    def test_any_two_lists_of_lines(self):
        """Also lines that come twice, or in another order."""
        chance = random.Random(3)
        for _ in range(500):
            packs = [
                b"H osm_timestamp 2026-12-23T07:19:07Z\n"
                + b"".join(b"%d\n" % chance.randrange(6)
                           for _ in range(chance.randrange(12)))
                for _ in range(2)]
            text = make(packs[0], packs[1], "b")
            self.assertEqual(Changes(text).apply(packs[0]), packs[1])

    def test_only_what_differs_is_in_it(self):
        lines = [b"P %d\n" % number for number in range(2000)]
        head = b"H osm_timestamp 2026-12-23T07:19:07Z\n"
        old = head + b"".join(lines)
        lines[5:5] = [b"P 4a\n", b"P 4b\n"]
        del lines[900]
        lines[1500] = b"P 1499a\n"
        found = Changes(make(old, head + b"".join(lines), "b")).hunks
        self.assertEqual(found, [
            (6, 0, [b"P 4a\n", b"P 4b\n"]), (899, 1, []),
            (1500, 1, [b"P 1499a\n"])])

    def test_a_later_version_may_say_more(self):
        text = TEXT.replace(b"H base", b"H note a \xc3\xa1 b\nH base")
        self.assertEqual(Changes(text).apply(BASE), NEW)

    def test_another_pack_is_refused(self):
        with self.assertRaisesRegex(ChangesError, "belong to"):
            Changes(TEXT).apply(NEW)

    def test_a_damaged_file_is_refused(self):
        cases = {
            "nothing": b"",
            "a web page": b"<!DOCTYPE html>\n<html></html>\n",
            "a whole pack": BASE,
            "cut in a line": TEXT[:-9],
            "cut at a line": TEXT[:TEXT.rindex(b"W 40")],
            "no head": TEXT.replace(b"H base", b"H bass"),
            "a path": TEXT.replace(b"vn-2026", b"../vn-2026"),
            "a wrong mark": TEXT.replace(b"@ 6", b"& 6"),
            "too few numbers": TEXT.replace(b"@ 9 1 0", b"@ 9 1"),
            "a negative number": TEXT.replace(b"@ 9 1 0", b"@ 9 -1 0"),
            "not a number": TEXT.replace(b"@ 9 1 0", b"@ 9 x 0"),
            "out of order": TEXT.replace(b"@ 9 1 0", b"@ 5 1 0"),
            "beyond the end": TEXT.replace(b"@ 11 1 1", b"@ 11 9 1"),
            "another result": TEXT.replace(b"W 40 0", b"W 45 0"),
        }
        for what, text in cases.items():
            with self.subTest(what), self.assertRaises(ChangesError):
                Changes(text).apply(BASE)

    def test_a_name_is_never_a_path(self):
        for name in ("", "a/b", "..", ".hidden", "a b", "a\\b", "x" * 101):
            with self.subTest(name), self.assertRaises(ValueError):
                Reference.of(name, b"")


if __name__ == "__main__":
    unittest.main()
