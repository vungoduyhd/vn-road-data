"""The houses beside a road: python3 -m unittest test_roofs (in this folder). Without numpy there is nothing to test."""

import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import road_base as base  # noqa: E402

try:
    import numpy
except ImportError:
    numpy = None


@unittest.skipIf(numpy is None, "numpy is not here")
class RoofTests(unittest.TestCase):

    def roofs(self, places):
        """A small piece of the country with a roof at each place (lat5, lon5)."""
        made_up = types.ModuleType("roofs")
        made_up.STEP, made_up.SOUTH, made_up.WEST = 20, 1080000, 10660000
        grid = numpy.zeros((1000, 1000), dtype=numpy.uint8)
        for lat, lon in places:
            grid[(lat - made_up.SOUTH) // 20, (lon - made_up.WEST) // 20] += 1
        before = sys.modules.get("roofs")
        sys.modules["roofs"] = made_up
        try:
            # The grid stays open, and Windows does not delete a file that is open.
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                path = os.path.join(folder, "roofs.npy")
                numpy.save(path, grid)
                return base.Roofs(path)
        finally:
            if before is None:
                del sys.modules["roofs"]
            else:
                sys.modules["roofs"] = before

    def amounts(self, roofs, points):
        at = [0.0]
        for a, b in zip(points, points[1:]):
            at.append(at[-1] + base.metres(a, b))
        return [round(base.amount(sign)) for sign in roofs.letters(points, at, 0.0, at[-1])]

    def test_houses_on_both_sides(self):
        """A road to the north, 100 m, with a house every 20 m, 20 m to the east, and the same to the west."""
        road = [(1090000, 10670000), (1090090, 10670000)]
        east = [(1090000 + step, 10670018) for step in range(0, 100, 10)]
        west = [(1090000 + step, 10669978) for step in range(0, 100, 10)]
        near, wide, one, other = self.amounts(self.roofs(east + west), road)
        self.assertGreater(one, 90)
        self.assertGreater(other, 90)
        self.assertGreaterEqual(near, 15)
        self.assertGreaterEqual(wide, near)

    def test_houses_on_one_side(self):
        """The fuller side comes first, whichever way the road runs."""
        east = [(1090000 + step, 10670018) for step in range(0, 100, 10)]
        for road in ([(1090000, 10670000), (1090090, 10670000)], [(1090090, 10670000), (1090000, 10670000)]):
            _, _, one, other = self.amounts(self.roofs(east), road)
            self.assertGreater(one, 90)
            self.assertEqual(other, 0)

    def test_a_road_to_the_east(self):
        road = [(1090000, 10670000), (1090000, 10670090)]
        north = [(1090018, 10670000 + step) for step in range(0, 100, 10)]
        _, _, one, other = self.amounts(self.roofs(north), road)
        self.assertGreater(one, 90)
        self.assertEqual(other, 0)

    def test_houses_far_from_the_road(self):
        """They count for the surroundings and not as houses at the road."""
        road = [(1090000, 10670000), (1090090, 10670000)]
        far = [(1090000 + step, 10670090) for step in range(0, 100, 10)]
        near, wide, one, other = self.amounts(self.roofs(far), road)
        self.assertEqual((one, other), (0, 0))
        self.assertGreater(near, 5)

    def test_out_of_the_grid(self):
        road = [(900000, 10670000), (900090, 10670000)]
        self.assertEqual(self.amounts(self.roofs([]), road), [0, 0, 0, 0])


if __name__ == "__main__":
    unittest.main()
