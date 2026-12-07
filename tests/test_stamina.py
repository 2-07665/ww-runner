import datetime as dt
import unittest

from ww_runner.stamina import burn_unit, decide_burn, minutes_until, overflow, predict


class PredictTests(unittest.TestCase):
    def test_table(self):
        cases = [
            # stamina, backup, minutes -> (stamina, backup)
            ((100, 0, 600), (200, 0)),
            ((230, 0, 120), (240, 5)),      # 60 min to fill, 60 min -> 5 backup
            ((240, 479, 600), (240, 480)),  # backup stops at its cap
            ((0, 0, 5), (0, 0)),            # less than one regeneration tick
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                self.assertEqual(predict(*args), expected)


class OverflowTests(unittest.TestCase):
    def test_table(self):
        cases = [
            ((239, 0, 6), 0),      # reaches the cap exactly
            ((239, 0, 17), 0),     # 11 minutes past full: no backup point yet
            ((239, 0, 18), 2),     # one backup point counts as 2 stamina
            ((240, 480, 60), 10),  # backup full: plain loss, 1 per 6 minutes
            ((240, 479, 30), 5),   # 1 backup point (2) then 18 minutes lost (3)
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                self.assertEqual(overflow(*args), expected)


class BurnDecisionTests(unittest.TestCase):
    def test_table(self):
        cases = [
            # stamina, backup, unit, minutes -> should_run, amount, exact
            ((100, 0, 60, 600), (False, 0, True)),    # far from the cap
            ((240, 0, 60, 0), (False, 0, True)),      # exactly at the cap, no time passes
            ((239, 0, 60, 6), (False, 0, True)),      # arrives exactly at the cap
            ((60, 0, 60, 1092), (True, 60, True)),    # can burn exactly what is needed
            ((239, 0, 60, 18), (True, 180, False)),   # more available than needed: burns it all
            ((59, 0, 60, 1098), (False, 0, False)),   # would overflow but cannot afford one run
            ((100, 0, 60, 1572), (True, 60, False)),  # needs 180, can only burn 60
            ((240, 480, 60, 60), (True, 240, False)), # backup already full
            ((40, 0, 40, 1212), (True, 40, True)),    # 40-cost farm, exact
            ((80, 0, 40, 972), (True, 80, False)),    # 40-cost farm, burns it all
            ((None, None, 60, 600), (False, 0, False)),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                burn = decide_burn(*args)
                self.assertEqual((burn.should_run, burn.amount, burn.exact), expected)
                self.assertTrue(burn.reason)

    def test_amount_is_a_multiple_of_the_unit(self):
        for stamina in range(0, 241, 7):
            for minutes in (0, 100, 500, 1500, 5000):
                for unit in (40, 60):
                    burn = decide_burn(stamina, 0, unit, minutes)
                    self.assertEqual(burn.amount % unit, 0)
                    self.assertLessEqual(burn.amount, stamina)

    def test_never_runs_with_less_than_one_run_of_main_stamina(self):
        # ok-ww would top up from backup stamina to make one run (seen live with 41+24).
        for stamina, unit in ((59, 60), (41, 60), (39, 40), (0, 60)):
            for backup in (0, 24, 480):
                self.assertFalse(decide_burn(stamina, backup, unit, 3 * 24 * 60).should_run, (stamina, backup, unit))
        self.assertEqual(decide_burn(60, 480, 60, 3 * 24 * 60).amount, 60)

    def test_unit(self):
        self.assertEqual(burn_unit("无音区"), 60)
        self.assertEqual(burn_unit("凝素领域"), 40)
        self.assertEqual(burn_unit("模拟领域"), 40)
        self.assertEqual(burn_unit("something else"), 60)

    def test_bad_unit(self):
        with self.assertRaises(ValueError):
            decide_burn(100, 0, 0, 10)


class MinutesUntilTests(unittest.TestCase):
    def test_same_day_next_day_and_exact(self):
        tz = dt.timezone(dt.timedelta(hours=-5))
        now = dt.datetime(2026, 12, 7, 14, 30, tzinfo=tz)
        self.assertEqual(minutes_until(dt.time(16, 0), now), 90)
        self.assertEqual(minutes_until(dt.time(14, 0), now), 23 * 60 + 30)
        self.assertEqual(minutes_until(dt.time(14, 30), now), 24 * 60)  # "now" means tomorrow


if __name__ == "__main__":
    unittest.main()
