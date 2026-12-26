"""Tests for minicron: parsing, the day-of-month/day-of-week rule, and the
next-run search, including the cases that only break once a year."""

import io
import os
import sys
import unittest
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import minicron
from minicron import CronExpr, CronError


def runs(expr, count, start="2026-12-26 00:00"):
    return [t.strftime("%Y-%m-%d %H:%M")
            for t in CronExpr(expr).next_runs(datetime.strptime(start, "%Y-%m-%d %H:%M"), count)]


class TestParsing(unittest.TestCase):
    def test_simple_fields(self):
        c = CronExpr("5 4 3 2 1")
        self.assertEqual(c.minutes, {5})
        self.assertEqual(c.hours, {4})
        self.assertEqual(c.days, {3})
        self.assertEqual(c.months, {2})
        self.assertEqual(c.weekdays, {1})

    def test_star_is_the_whole_range(self):
        c = CronExpr("* * * * *")
        self.assertEqual(len(c.minutes), 60)
        self.assertEqual(len(c.hours), 24)
        self.assertEqual(len(c.days), 31)
        self.assertEqual(len(c.months), 12)
        self.assertEqual(len(c.weekdays), 7)

    def test_lists_and_ranges_and_steps(self):
        c = CronExpr("0,30 9-11 */2 1-6/2 1,3,5")
        self.assertEqual(c.minutes, {0, 30})
        self.assertEqual(c.hours, {9, 10, 11})
        self.assertEqual(c.days, {1, 3, 5, 7, 9, 11, 13, 15, 17, 19, 21, 23, 25, 27, 29, 31})
        self.assertEqual(c.months, {1, 3, 5})
        self.assertEqual(c.weekdays, {1, 3, 5})

    def test_step_larger_than_range_is_harmless(self):
        self.assertEqual(CronExpr("*/120 * * * *").minutes, {0})

    def test_seven_means_sunday(self):
        self.assertEqual(CronExpr("0 0 * * 7").weekdays, {0})
        self.assertEqual(CronExpr("0 0 * * 0,7").weekdays, {0})

    def test_macros(self):
        self.assertEqual(CronExpr("@daily").minutes, {0})
        self.assertEqual(CronExpr("@daily").hours, {0})
        self.assertEqual(CronExpr("@hourly").minutes, {0})
        self.assertEqual(len(CronExpr("@hourly").hours), 24)

    def test_rejects_bad_expressions(self):
        bad = [
            ("* * * *", "5 fields"),
            ("* * * * * *", "5 fields"),
            ("60 * * * *", "outside 0-59"),
            ("* 24 * * *", "outside 0-23"),
            ("* * 0 * *", "outside 1-31"),
            ("* * * 13 *", "outside 1-12"),
            ("* * * * 8", "outside 0-7"),
            ("*/0 * * * *", "step must be 1"),
            ("5-1 * * * *", "runs backwards"),
            ("a * * * *", "not a number"),
            ("1,,2 * * * *", "empty list element"),
        ]
        for expr, message in bad:
            with self.subTest(expr=expr):
                with self.assertRaises(CronError) as ctx:
                    CronExpr(expr)
                self.assertIn(message, str(ctx.exception))


class TestDayMatching(unittest.TestCase):
    def test_both_stars_matches_every_day(self):
        c = CronExpr("0 0 * * *")
        self.assertTrue(c.day_matches(datetime(2026, 12, 26)))
        self.assertTrue(c.day_matches(datetime(2026, 2, 30 - 2)))   # Feb 28

    def test_only_dom_restricted(self):
        c = CronExpr("0 0 13 * *")
        self.assertTrue(c.day_matches(datetime(2027, 1, 13)))
        self.assertFalse(c.day_matches(datetime(2027, 1, 14)))

    def test_only_dow_restricted(self):
        c = CronExpr("0 0 * * 5")
        self.assertTrue(c.day_matches(datetime(2027, 1, 1)))       # Friday
        self.assertFalse(c.day_matches(datetime(2027, 1, 2)))      # Saturday

    def test_both_restricted_means_either(self):
        # The classic cron rule: 13th OR Friday, not 13th AND Friday.
        c = CronExpr("0 0 13 * 5")
        self.assertTrue(c.day_matches(datetime(2027, 1, 13)))      # a Wednesday
        self.assertTrue(c.day_matches(datetime(2027, 1, 1)))       # a Friday
        self.assertFalse(c.day_matches(datetime(2027, 1, 14)))     # neither

    def test_month_is_a_filter_not_an_alternative(self):
        c = CronExpr("0 0 1 3 *")
        self.assertTrue(c.day_matches(datetime(2027, 3, 1)))
        self.assertFalse(c.day_matches(datetime(2027, 4, 1)))


class TestNextRuns(unittest.TestCase):
    def test_every_minute(self):
        self.assertEqual(runs("* * * * *", 3, "2026-12-26 10:07"),
                         ["2026-12-26 10:08", "2026-12-26 10:09", "2026-12-26 10:10"])

    def test_quarter_hourly(self):
        self.assertEqual(runs("*/15 * * * *", 3, "2026-12-26 10:07"),
                         ["2026-12-26 10:15", "2026-12-26 10:30", "2026-12-26 10:45"])

    def test_business_hours_skips_the_weekend(self):
        # 2026-12-26 is a Saturday, so the next weekday run is Monday.
        self.assertEqual(runs("0 9-17 * * 1-5", 2, "2026-12-26 08:00"),
                         ["2026-12-28 09:00", "2026-12-28 10:00"])

    def test_monthly_first(self):
        self.assertEqual(runs("0 0 1 * *", 3, "2026-12-26 00:00"),
                         ["2027-01-01 00:00", "2027-02-01 00:00", "2027-03-01 00:00"])

    def test_the_31st_skips_short_months(self):
        self.assertEqual(runs("0 0 31 * *", 3, "2026-12-26 00:00"),
                         ["2026-12-31 00:00", "2027-01-31 00:00", "2027-03-31 00:00"])

    def test_leap_day_is_not_every_year(self):
        self.assertEqual(runs("0 0 29 2 *", 3, "2026-12-26 00:00"),
                         ["2028-02-29 00:00", "2032-02-29 00:00", "2036-02-29 00:00"])

    def test_year_rollover(self):
        self.assertEqual(runs("30 23 31 12 *", 2, "2026-12-01 00:00"),
                         ["2026-12-31 23:30", "2027-12-31 23:30"])

    def test_a_run_exactly_at_the_start_is_not_returned(self):
        # "next" means strictly after, so a job does not fire twice.
        self.assertEqual(runs("0 12 * * *", 1, "2026-12-26 12:00"), ["2026-12-27 12:00"])

    def test_impossible_expression_is_an_error(self):
        with self.assertRaises(CronError) as ctx:
            runs("0 0 30 2 *", 1)
        self.assertIn("never runs", str(ctx.exception))

    def test_the_search_bound_is_the_gap_between_runs(self):
        # The bound is measured from the last match, not from the start, so five
        # leap days (20 years of calendar) is a normal request.
        self.assertEqual(runs("0 0 29 2 *", 5, "2026-12-26 00:00"),
                         ["2028-02-29 00:00", "2032-02-29 00:00", "2036-02-29 00:00",
                          "2040-02-29 00:00", "2044-02-29 00:00"])


class TestExplain(unittest.TestCase):
    def test_plain_star(self):
        self.assertEqual(CronExpr("* * * * *").explain(), "every minute; every hour")

    def test_stepped_star_is_not_every_minute(self):
        self.assertEqual(CronExpr("*/20 * * * *").explain(),
                         "minute 0,20,40; every hour")

    def test_weekday_only(self):
        self.assertEqual(CronExpr("0 9 * * 1-5").explain(), "minute 0; hour 9; weekday 1-5")

    def test_both_restricted_says_or(self):
        self.assertIn("or weekday", CronExpr("0 0 13 * 5").explain())


class TestCommandLine(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = minicron.main(["minicron.py"] + list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_check_ok(self):
        rc, out, _ = self.run_cli("check", "*/15 * * * *")
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("ok: "))

    def test_next_prints_times(self):
        rc, out, _ = self.run_cli("next", "0 0 * * *", "2", "--from", "2026-12-26 05:00")
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines(), ["2026-12-27 00:00", "2026-12-28 00:00"])

    def test_bad_expression_exits_1(self):
        rc, _, err = self.run_cli("check", "99 * * * *")
        self.assertEqual(rc, 1)
        self.assertIn("outside 0-59", err)

    def test_bad_usage_exits_2(self):
        rc, _, err = self.run_cli("next")
        self.assertEqual(rc, 2)
        self.assertIn("usage", err)

    def test_bad_from_timestamp_exits_2(self):
        rc, _, err = self.run_cli("next", "* * * * *", "--from", "yesterday")
        self.assertEqual(rc, 2)
        self.assertIn("YYYY-MM-DD", err)


if __name__ == "__main__":
    unittest.main(verbosity=2)
