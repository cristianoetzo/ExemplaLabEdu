import unittest

from app.validation import parse_finite_number


class NumericValidationTests(unittest.TestCase):
    def test_accepts_italian_decimal_separator(self):
        self.assertEqual(parse_finite_number("12,50", "Importo", minimum=0), 12.5)

    def test_accepts_zero_when_allowed(self):
        self.assertEqual(parse_finite_number("0", minimum=0), 0)

    def test_rejects_nan_and_infinity(self):
        for value in ("NaN", "inf", "-inf"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_finite_number(value, "Importo", minimum=0)

    def test_rejects_invalid_text(self):
        with self.assertRaises(ValueError):
            parse_finite_number("abc", "Importo")

    def test_rejects_negative_amount(self):
        with self.assertRaises(ValueError):
            parse_finite_number("-0,01", "Importo", minimum=0)

    def test_rejects_values_above_limit(self):
        with self.assertRaises(ValueError):
            parse_finite_number("24,01", "Ore", minimum=0, maximum=24)

    def test_rounds_to_cents(self):
        self.assertEqual(parse_finite_number("10,129", "Importo", minimum=0), 10.13)


if __name__ == "__main__":
    unittest.main()
