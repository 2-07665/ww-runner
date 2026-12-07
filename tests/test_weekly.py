import datetime as dt
import tempfile
import unittest
from pathlib import Path

from ww_runner.weekly import WeeklyState, server_timezone, week_start

UTC = dt.timezone.utc


def utc(*args):
    return dt.datetime(*args, tzinfo=UTC)


class WeekStartTests(unittest.TestCase):
    # 2026-12-07 is a Monday.
    def test_reset_boundary_per_server(self):
        cases = [
            # region, instant (UTC) -> week start (server local date and hour)
            ("China", utc(2026, 12, 6, 19, 59), (2026, 11, 30)),    # Mon 03:59 +8: old week
            ("China", utc(2026, 12, 6, 20, 0), (2026, 12, 7)),      # Mon 04:00 +8: new week
            ("America", utc(2026, 12, 7, 8, 59), (2026, 11, 30)),   # Mon 03:59 -5
            ("America", utc(2026, 12, 7, 9, 0), (2026, 12, 7)),     # Mon 04:00 -5
            ("Europe", utc(2026, 12, 7, 2, 59), (2026, 11, 30)),    # Mon 03:59 +1
            ("Europe", utc(2026, 12, 7, 3, 0), (2026, 12, 7)),      # Mon 04:00 +1
            ("China", utc(2026, 12, 13, 19, 59), (2026, 12, 7)),    # next Mon 03:59 +8: still this week
        ]
        for region, moment, expected in cases:
            with self.subTest(region=region, moment=moment):
                start = week_start(moment, server_timezone(region))
                self.assertEqual((start.year, start.month, start.day), expected)
                self.assertEqual((start.weekday(), start.hour, start.minute), (0, 4, 0))

    def test_same_instant_can_be_different_weeks(self):
        moment = utc(2026, 12, 7, 0, 0)  # CN is past its reset, America is not
        self.assertNotEqual(
            week_start(moment, server_timezone("China")),
            week_start(moment, server_timezone("America")),
        )

    def test_unknown_region_and_override(self):
        with self.assertRaises(ValueError):
            server_timezone("Mars")
        self.assertEqual(server_timezone("Mars", 9).utcoffset(None), dt.timedelta(hours=9))


class WeeklyStateTests(unittest.TestCase):
    def test_done_until_the_next_reset(self):
        tz = server_timezone("China")
        with tempfile.TemporaryDirectory() as folder:
            state = WeeklyState(Path(folder) / "state" / "weekly.json")
            done_at = utc(2026, 12, 8, 12, 0)
            self.assertFalse(state.is_done("cn", done_at, tz))
            state.mark_done("cn", done_at, tz)
            self.assertTrue(state.is_done("cn", utc(2026, 12, 13, 19, 59), tz))
            self.assertFalse(state.is_done("cn", utc(2026, 12, 13, 20, 0), tz))
            self.assertFalse(state.is_done("us", done_at, tz))  # accounts are separate

    def test_broken_file_means_not_done(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "weekly.json"
            path.write_text("not json", encoding="utf-8")
            self.assertFalse(WeeklyState(path).is_done("cn", utc(2026, 12, 8), server_timezone("China")))


if __name__ == "__main__":
    unittest.main()
