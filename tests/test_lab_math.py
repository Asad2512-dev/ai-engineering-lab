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

    def test_values_at_inclusive_bounds_are_unchanged(self):
        for value in (-10, -2):
            with self.subTest(value=value):
                self.assertEqual(clamp(value, -10, -2), value)

    def test_negative_range(self):
        for value, expected in ((-11, -10), (-6, -6), (-1, -2)):
            with self.subTest(value=value):
                self.assertEqual(clamp(value, -10, -2), expected)

    def test_zero_width_range_at_zero(self):
        for value in (-1, 0, 1):
            with self.subTest(value=value):
                self.assertEqual(clamp(value, 0, 0), 0)

    def test_arbitrarily_large_integers(self):
        bound = 10 ** 100
        for value, expected in (
            (-bound - 1, -bound),
            (0, 0),
            (bound + 1, bound),
        ):
            with self.subTest(value=value):
                self.assertEqual(clamp(value, -bound, bound), expected)

    def test_reversed_bounds_raise_for_any_value(self):
        for value in (-20, -5, 0):
            with self.subTest(value=value):
                with self.assertRaisesRegex(
                    ValueError, "^lower must be less than or equal to upper$"
                ):
                    clamp(value, -2, -10)

    def test_reversed_bounds_raise(self):
        with self.assertRaises(ValueError):
            clamp(5, 10, 0)

if __name__ == "__main__":
    unittest.main()
