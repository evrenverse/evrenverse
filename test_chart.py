import unittest
from datetime import date, timedelta

import chart


def year_until(today):
    return [(today - timedelta(days=i), 400 if i == 200 else 1) for i in range(364, -1, -1)]


class YearWheel(unittest.TestCase):
    def test_a_date_keeps_its_place_in_every_year(self):
        self.assertEqual(chart.angle(date(2026, 7, 24)), chart.angle(date(2031, 7, 24)))
        self.assertEqual(chart.angle(date(2027, 1, 1)), 0)
        self.assertLess(chart.angle(date(2026, 12, 31)), 360)

    def test_the_leap_day_has_a_place_of_its_own(self):
        places = {chart.angle(d) for d in (date(2028, 2, 28), date(2028, 2, 29), date(2028, 3, 1))}
        self.assertEqual(len(places), 3)

    def test_the_sweep_runs_from_a_year_ago_to_today_across_new_year(self):
        today = date(2027, 1, 3)
        order = sorted(year_until(today), key=lambda x: chart.delay(x[0], today))
        self.assertEqual([d for d, _ in order], [d for d, _ in year_until(today)])

    def test_new_years_day_shows_a_full_chart_without_naming_a_year(self):
        today = date(2027, 1, 1)
        for layout in chart.LAYOUTS:
            svg = chart.draw(year_until(today), 764, today, "dark", layout)
            self.assertEqual(svg.count('class="star'), 365)
            self.assertNotIn("2026", svg.split("</title>")[0])
            self.assertNotIn("<text", svg)  # GitHub blocks fonts inside images

    def test_labels_keep_clear_of_each_other_and_of_the_rim(self):
        for layout in chart.LAYOUTS:
            self.assertEqual(chart.collisions(layout), [])


class Readme(unittest.TestCase):
    def test_a_fixed_dark_theme_gets_the_wide_chart(self):
        # For visitors with a fixed theme GitHub replaces the whole media query of every dark source,
        # width included, so the first dark source wins on every screen.
        readme = (chart.ROOT / "README.md").read_text()
        dark = [line for line in readme.splitlines() if "prefers-color-scheme: dark" in line]
        self.assertIn("chart-wide-dark.svg", dark[0])


if __name__ == "__main__":
    unittest.main()
