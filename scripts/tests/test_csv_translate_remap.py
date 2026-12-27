import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from csv_translate import remap_cache  # noqa: E402


class RemapCacheTest(unittest.TestCase):
    def test_edited_and_shifted_rows(self):
        old = [["甲"], ["乙"], ["丙"]]
        new = [["甲"], ["新"], ["乙改"], ["丙"]]  # a row inserted, a row edited
        cache = {"r1": {"t": "A"}, "r2": {"t": "B"}, "r3": {"t": "C"}}
        out, kept, left = remap_cache(cache, old, ["r1", "r2", "r3"], new, ["r1", "r2", "r3", "r4"],
                                      {"t": 0}, {"t": 0})
        self.assertEqual(out, {"r1": {"t": "A"}, "r4": {"t": "C"}})
        self.assertEqual((kept, left), (2, 2))


if __name__ == "__main__":
    unittest.main()
