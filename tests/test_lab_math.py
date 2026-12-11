import unittest
from labs.python.lab_math import clamp

class ClampTests(unittest.TestCase):
    def test_value_inside_range_is_unchanged(self):
        self.assertEqual(clamp(5, 0, 10), 5)

    def test_value_below_range_uses_lower_bound(self):
        self.assertEqual(clamp(-2, 0, 10), 0)

    def test_value_above_range_uses_upper_bound(self):
        self.assertEqual(clamp(12, 0, 10), 10)

    def test_equal_bounds_are_valid(self):
        self.assertEqual(clamp(99, 4, 4), 4)

    def test_reversed_bounds_raise(self):
        with self.assertRaises(ValueError):
            clamp(5, 10, 0)

if __name__ == "__main__":
    unittest.main()
