import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

from ww_runner import okww
from ww_runner.overlay import ConfigOverlay, changes_for
from ww_runner.progress import Progress, Sample, parse_tasklist
from ww_runner.runlog import FAILURE, SUCCESS, RunLog
from ww_runner.sheet import SheetConfig


class FinalLineTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "logs" / "cn-daily.log"
        self.log = RunLog(self.path, echo=False, clock=lambda: dt.datetime(2026, 12, 7, 16, 0, 5, 123456))

    def lines(self):
        return self.path.read_text(encoding="utf-8").splitlines()

    def test_success(self):
        self.log.line("working")
        self.assertEqual(self.log.finish(True, "success"), 0)
        self.assertEqual(self.lines()[-1], f"2026-12-07 16:00:05.123456 {SUCCESS} success")

    def test_failure_has_a_reason_and_exit_code_1(self):
        self.assertEqual(self.log.finish(False, ""), 1)
        self.assertEqual(self.lines()[-1], f"2026-12-07 16:00:05.123456 {FAILURE} unknown error")

    def test_timestamp_fills_the_first_26_characters(self):
        self.log.line("x")
        dt.datetime.strptime(self.lines()[0][:26], "%Y-%m-%d %H:%M:%S.%f")

    def test_only_one_final_line_and_only_at_the_end(self):
        self.log.line(f"ok-ww said {SUCCESS} and {FAILURE}\nsecond line")  # e.g. relayed text
        self.log.finish(False, f"reason mentions {SUCCESS}")
        with self.assertRaises(RuntimeError):
            self.log.finish(True)
        lines = self.lines()
        self.assertEqual(len(lines), 2)  # a multi-line message stays one line
        self.assertNotIn(SUCCESS, "\n".join(lines))
        self.assertEqual(sum(FAILURE in line for line in lines), 1)
        self.assertIn(FAILURE, lines[-1])


class OverlayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.configs = Path(folder.name) / "configs"
        self.backup = Path(folder.name) / "state" / "overlay-backup"
        self.configs.mkdir()
        self.original = '{\n  "Which to Farm": "Forgery Challenge",\n  "Exit After Task": false\n}'
        (self.configs / "DailyTask.json").write_text(self.original, encoding="utf-8")
        self.changes = changes_for("daily", SheetConfig(tacet_serial=2, run_nightmare=True,
                                                         farm_nightmare_purification=False))

    def read(self, name):
        return json.loads((self.configs / name).read_text(encoding="utf-8"))

    def test_sets_only_our_keys_then_restores_exactly(self):
        with ConfigOverlay(self.configs, self.backup, self.changes):
            daily = self.read("DailyTask.json")
            self.assertEqual(daily["Which to Farm"], "Tacet Suppression")
            self.assertEqual(daily["Which Tacet Suppression to Farm"], 2)
            self.assertEqual(daily["Additional Tasks to Run After Daily Task"], ["Auto Farm all Nightmare Nest"])
            self.assertIs(daily["Exit After Task"], False)  # a key we do not own is kept
            self.assertEqual(self.read("NightmareNestTask.json"), {"Which to Farm": ["Tacet Discord Nest"]})
        self.assertEqual((self.configs / "DailyTask.json").read_text(encoding="utf-8"), self.original)
        self.assertFalse((self.configs / "NightmareNestTask.json").exists())  # it did not exist before
        self.assertFalse(self.backup.exists())

    def test_restores_when_the_run_raises(self):
        with self.assertRaises(RuntimeError), ConfigOverlay(self.configs, self.backup, self.changes):
            raise RuntimeError("ok-ww crashed")
        self.assertEqual((self.configs / "DailyTask.json").read_text(encoding="utf-8"), self.original)

    def test_next_run_restores_after_a_kill(self):
        ConfigOverlay(self.configs, self.backup, self.changes).__enter__()  # killed: no __exit__
        self.assertNotEqual((self.configs / "DailyTask.json").read_text(encoding="utf-8"), self.original)
        restored = ConfigOverlay(self.configs, self.backup, {}).restore()
        self.assertEqual(restored, ["DailyTask.json", "NightmareNestTask.json"])
        self.assertEqual((self.configs / "DailyTask.json").read_text(encoding="utf-8"), self.original)

    def test_changes_per_mode(self):
        self.assertEqual(changes_for("weekly", SheetConfig()), {})
        self.assertEqual(changes_for("stamina", SheetConfig(tacet_serial=5)),
                         {"TacetTask.json": {"Which Tacet Suppression to Farm": 5}})
        self.assertEqual(changes_for("stamina", SheetConfig(which_to_farm="模拟领域", simulation_material="武器经验")),
                         {"SimulationTask.json": {"Material Selection": "Weapon EXP"}})
        off = changes_for("daily", SheetConfig(farm_tacet_discord_nest=False, farm_nightmare_purification=False,
                                               run_nightmare=True))["DailyTask.json"]
        self.assertEqual((off["Farm Nightmare Nest for Daily Echo"], off["Additional Tasks to Run After Daily Task"]),
                         (False, []))

    def test_preview_marks_what_changes(self):
        lines = ConfigOverlay(self.configs, self.backup, self.changes).preview()
        self.assertTrue(any("Which to Farm" in line and "CHANGE" in line for line in lines))
        self.assertEqual((self.configs / "DailyTask.json").read_text(encoding="utf-8"), self.original)


class OkwwLogTests(unittest.TestCase):
    """Line shapes copied from real ok-ww logs, except where noted."""

    def read(self, *lines):
        outcome = okww.Outcome()
        relayed = [okww.read_line(line, outcome) for line in lines]
        return outcome, relayed

    def test_task_exception(self):
        outcome, _ = self.read("2026-12-03 16:11:02,120 ERROR TaskExecutor TaskExecutor:📅 Daily Task exception stopped Traceback (most recent call last):")
        self.assertIn("Daily Task", outcome.error)

    def test_verdict_comes_from_the_ok_ww_log(self):
        """Lines from a real run."""
        from ww_runner.run import judge
        stamp = "2026-12-07 15:27:07,066 INFO TaskExecutor "
        outcome, _ = self.read(
            stamp + "TacetTask:info_set current_stamina 218", stamp + "TacetTask:info_set back_up_stamina 24",
            stamp + "TacetTask:info_set current_stamina 99", stamp + "TacetTask:info_set back_up_stamina 24",
            stamp + "DailyTask:Daily Task Completed",
        )
        self.assertEqual(outcome.stamina_seen, [[218, 24], [99, 24]])
        self.assertEqual(judge("daily", outcome), ("failure", "ok-ww 未报告任务完成"))  # no success line yet
        okww.read_line(stamp + "TaskExecutor:Successfully Executed Task, Exiting Game and App!", outcome)
        self.assertEqual(judge("daily", outcome), ("success", ""))
        self.assertEqual(judge("stamina", outcome), ("success", ""))
        self.assertEqual(judge("weekly", outcome)[0], "failure")  # weekly needs the Garden line
        outcome.warnings.append("NightmareNestTask Failed")
        self.assertEqual(judge("daily", outcome)[0], "needs review")
        outcome.error = "timed out after 40 minutes"
        self.assertEqual(judge("daily", outcome)[0], "failure")

    def test_stamina_trail_ends_with_what_was_left(self):
        """Lines from the 2026-12-11 runs: ok-ww reads before each spend, then says what is left."""
        from ww_runner.run import stamina_trail
        stamp = "2026-12-11 18:04:07,135 INFO TaskExecutor "
        outcome, _ = self.read(
            stamp + "TacetTask:info_set current_stamina 79", stamp + "TacetTask:info_set back_up_stamina 8",
            stamp + "TacetTask:info_set current_stamina 79", stamp + "TacetTask:info_set back_up_stamina 8",
            stamp + "BaseWWTask:使用单倍体力",
            stamp + "BaseWWTask:current stamina: 19 not enough to continue",
        )
        self.assertEqual(outcome.stamina_seen, [[79, 8], [79, 8], [19, 8]])
        self.assertEqual(stamina_trail(outcome.stamina_seen), "79→19")
        outcome, _ = self.read(
            stamp + "TacetTask:info_set current_stamina 239", stamp + "TacetTask:info_set current_stamina 239",
            stamp + "TacetTask:info_set current_stamina 119",
            stamp + "BaseWWTask:current stamina: 59 must_use completed, no need to use back_up",
        )
        self.assertEqual(stamina_trail(outcome.stamina_seen), "239→119→59")

    def test_sheet_row(self):
        from ww_runner.run import Report
        from ww_runner.settings import Account
        from ww_runner.sheet import RUNS_HEADER
        from ww_runner.status import Status
        started = dt.datetime(2026, 12, 7, 16, 0, 5)
        report = Report("stamina", started, status="needs review", start=Status(180, 24, 100, "China", "launcher", None),
                        decision="体力将溢出", error="NightmareNestTask Failed")
        row = report.row(Account(name="cn", server="cn"), started + dt.timedelta(seconds=754))
        self.assertEqual(row, ["2026-12-07 16:00:05", "cn", "体力", "需检查", 12.6, 180, 24, 100,
                               "体力将溢出; NightmareNestTask Failed"])
        self.assertEqual(len(row), len(RUNS_HEADER))
        empty = Report("weekly", started, status="failure").row(Account(name="us", server="global"), started)
        self.assertEqual(empty, ["2026-12-07 16:00:05", "us", "周常", "失败", 0.0, "", "", "", ""])

    def test_daily_is_skipped_only_when_the_api_shows_full_points(self):
        from ww_runner.run import daily_already_done
        from ww_runner.status import Status
        def status(points):
            return Status(100, 0, points, "China", "launcher", dt.datetime(2026, 12, 7))
        self.assertTrue(daily_already_done("daily", status(100)))
        self.assertTrue(daily_already_done("daily", status(140)))
        for mode, value in (("daily", status(80)), ("daily", status(None)), ("daily", None), ("stamina", status(100))):
            self.assertFalse(daily_already_done(mode, value))
        # Just after the 04:00 server reset the API may still show yesterday's 100: run anyway.
        at = lambda h, m: dt.datetime(2026, 12, 7, h, m)
        self.assertFalse(daily_already_done("daily", status(100), at(4, 0)))
        self.assertFalse(daily_already_done("daily", status(100), at(4, 14)))
        self.assertTrue(daily_already_done("daily", status(100), at(4, 15)))
        self.assertTrue(daily_already_done("daily", status(100), at(3, 59)))

    def test_start_failure(self):  # seen live on 2026-12-07; ok-ww then exits with code 0
        outcome, _ = self.read("2026-12-07 15:10:53,626 ERROR MainThread ok:start error Traceback (most recent call last):")
        self.assertIn("could not start", outcome.error)

    def test_garden_finished(self):
        outcome, _ = self.read("2026-12-01 16:30:00,000 INFO TaskExecutor GardenTask:Garden finished: [总天数_0.99, 本周游历值_0.99, 已达到上限_0.98]")
        self.assertTrue(outcome.garden_done)
        self.assertFalse(outcome.error)

    def test_ordinary_lines_are_relayed_and_debug_is_not(self):
        outcome, relayed = self.read(
            "2026-12-06 16:05:00,000 INFO TaskExecutor BaseWWTask:current stamina: 5 not enough to continue",
            "2026-12-06 16:05:00,001 DEBUG TaskExecutor ok:noise",
            "    a traceback continuation line",
        )
        self.assertEqual(relayed, ["ok-ww INFO BaseWWTask:current stamina: 5 not enough to continue", None, None])
        self.assertEqual((outcome.error, outcome.finished, outcome.warnings), ("", False, []))

    def test_lines_known_from_source_only(self):
        outcome, _ = self.read(
            "2026-12-06 16:20:00,000 INFO TaskExecutor TaskExecutor:Successfully Executed Task, Exiting Game and App!",
            "2026-12-06 16:10:00,000 INFO TaskExecutor DailyTask:info_set Error can not battle pass, maybe ended",
            "2026-12-06 16:10:01,000 INFO TaskExecutor DailyTask:info_set 错误 NightmareNestTask Failed",
        )
        self.assertFalse(outcome.error)
        self.assertTrue(outcome.finished)
        self.assertEqual(outcome.warnings, ["NightmareNestTask Failed"])  # the battle pass one is benign

    def test_follower_reads_only_new_complete_lines(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "ok-script.log"
            log.write_text("old line\n", encoding="utf-8")
            follower = okww.LogFollower(Path(folder))
            with log.open("a", encoding="utf-8") as handle:
                handle.write("new 一\nhalf")
            self.assertEqual(list(follower.new_lines()), ["new 一"])
            with log.open("a", encoding="utf-8") as handle:
                handle.write(" done\n")
            (Path(folder) / "ok-ww.log").write_text("other file\n", encoding="utf-8")
            self.assertEqual(sorted(follower.new_lines()), ["half done", "other file"])

    def test_follower_skips_yesterdays_log_after_rotation(self):
        import os
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "ok-script.log"
            log.write_text("yesterday: Daily Task exception stopped\n", encoding="utf-8")
            os.utime(log, (1_000_000, 1_000_000))
            follower = okww.LogFollower(Path(folder))
            log.rename(Path(folder) / "ok-script.2026-12-06.log")  # what ok-ww does on its first write of the day
            log.write_text("today\n", encoding="utf-8")
            self.assertEqual(list(follower.new_lines()), ["today"])

    def test_commands(self):
        from ww_runner.settings import Account
        account = Account(name="us", server="global", game_exe=Path("D:/G/Wuthering Waves.exe"), quality="uhd")
        self.assertEqual(okww.device_changes(account), {"devices.json": {"pc_full_path": str(
            Path("D:/G/Client/Binaries/Win64/Client-Win64-Shipping.exe"))}})
        self.assertEqual(okww.okww_python(Path("no-such-okww"), Path("X:/py.exe")), str(Path("X:/py.exe")))
        self.assertEqual(okww.okww_python(Path("no-such-okww")), sys.executable)
        self.assertEqual(okww.okww_command("TacetTask", "py")[1:],
                         ["-m", "ok", "run_task", "TacetTask", "-e", "-c", "wwrunner_okww_config:config"])
        self.assertTrue((okww.HOOK_DIR / "wwrunner_okww_config.py").is_file())
        self.assertTrue(okww.okww_environment()["PYTHONPATH"].startswith(str(okww.HOOK_DIR)))

    def test_hook_removes_only_wgc_hdr(self):
        import importlib, sys, types
        fake = types.ModuleType("config")  # stands in for ok-wuthering-waves/config.py
        fake.config = {"windows": {"capture_method": ["WGC", "WGC_HDR", "BitBlt_RenderFull"], "exe": "x"}, "a": 1}
        sys.modules["config"] = fake
        sys.path.insert(0, str(okww.HOOK_DIR))
        try:
            hook = importlib.import_module("wwrunner_okww_config")
        finally:
            sys.path.remove(str(okww.HOOK_DIR))
            del sys.modules["config"]
            sys.modules.pop("wwrunner_okww_config", None)
        self.assertEqual(hook.config["windows"], {"capture_method": ["WGC", "BitBlt_RenderFull"], "exe": "x"})
        self.assertEqual(hook.config["a"], 1)
        self.assertIn("WGC_HDR", fake.config["windows"]["capture_method"])  # ok-ww's own dict is left alone


class GameStartTests(unittest.TestCase):
    """Box size from the 2026-12-07 failure screenshot (2560x1600 screen). Its owner and class are a guess."""
    SCREEN = (2560, 1600)
    INSTALL = Path("D:/Games/WW/Wuthering Waves Game")

    def window(self, width, height, exe="Client/Binaries/Win64/Client-Win64-Shipping.exe", install=None, hwnd=7):
        from ww_runner.gamewin import Window
        return Window(hwnd, str((install or self.INSTALL) / exe), "UnrealWindow", "", width, height)

    def box(self, **kwargs):
        return self.window(1125, 532, **kwargs)

    def test_finds_the_box_and_the_retry_button(self):
        from ww_runner.gamewin import find_game_window, find_retry_box, retry_point
        box = self.box(exe="Wuthering Waves.exe")
        self.assertEqual(find_retry_box([box], self.SCREEN, self.INSTALL), box)
        self.assertIsNone(find_game_window([box], self.SCREEN, self.INSTALL))
        x, y = retry_point(box)
        self.assertGreater(x, box.width / 2)  # 重试 is the right-hand button; 退出游戏 is on the left
        self.assertEqual((x, y), (799, 388))

    def test_never_takes_another_window_for_the_box(self):
        from ww_runner.gamewin import find_game_window, find_retry_box
        other_install = self.box(install=Path("D:/Games/WW_US/Wuthering Waves Game"))
        not_boxes = [other_install, self.window(2560, 1600), self.window(1920, 1080), self.window(1280, 720),
                     self.window(1280, 800), self.window(600, 600), self.window(200, 95)]
        for window in not_boxes:
            self.assertIsNone(find_retry_box([window], self.SCREEN, self.INSTALL), window)
        for size in ((2560, 1600), (1920, 1080), (1280, 720)):
            self.assertIsNotNone(find_game_window([self.window(*size)], self.SCREEN, self.INSTALL))
        self.assertIsNone(find_game_window([other_install, self.window(2560, 1600, exe="launcher.exe")],
                                           self.SCREEN, self.INSTALL))

    def watcher(self, screens, clicks):
        from ww_runner.gamewin import StartWatcher
        frames = iter(screens)
        return StartWatcher(self.INSTALL, list_windows=lambda: (next(frames), self.SCREEN),
                            click=lambda box, point, attempt: clicks.append(point) or f"way {attempt}", wait=8, settle=5, limit=3)

    def test_clicks_retry_then_reports_ready(self):
        clicks = []
        game = self.window(2560, 1600, hwnd=9)
        watcher = self.watcher([[], [self.box()], [self.box()], [self.box()], [], [game], [game], [game]], clicks)
        states = [watcher.poll(t * 4) for t in range(8)]
        self.assertEqual([s for s, _ in states], ["waiting"] * 7 + ["ready"])
        self.assertEqual(clicks, [(799, 388)])  # one click, only after the box stayed for 8 s
        self.assertIn("clicked 重试", states[3][1])

    def test_gives_up_after_three_clicks(self):
        clicks = []
        watcher = self.watcher([[self.box()]] * 20, clicks)
        states = [watcher.poll(t * 4)[0] for t in range(20)]
        self.assertEqual(len(clicks), 3)
        self.assertEqual(states[-1], "failed")
        self.assertEqual(states.index("failed"), 8)  # 3 clicks 8 s apart, then one more wait

    def test_start_game_reports_the_reason(self):
        from ww_runner.settings import Account
        account = Account(name="cn", server="cn", game_exe=self.INSTALL / "Wuthering Waves.exe")
        clock = iter(range(0, 10_000, 2))
        lines = []
        launches, kills = [], []
        error = okww.start_game(account, lines.append, Progress(sample=lambda: Sample(False)),
                                new_watcher=lambda: self.watcher([[self.box()]] * 50, []),
                                launch=lambda: launches.append(1), kill=lambda: kills.append(1),
                                clock=lambda: next(clock), sleep=lambda s: None)
        self.assertIn("网络异常", error)
        self.assertEqual((len(launches), len(kills)), (3, 2))  # the game is started again twice, then it gives up
        self.assertEqual(sum("clicked 重试" in line for line in lines), 9)

    def test_start_game_relaunches_past_a_box_that_stays(self):
        from ww_runner.settings import Account
        account = Account(name="cn", server="cn", game_exe=self.INSTALL / "Wuthering Waves.exe")
        clock = iter(range(0, 10_000, 2))
        game = self.window(2560, 1600, hwnd=9)
        watchers = iter([self.watcher([[self.box()]] * 50, []), self.watcher([[]] * 3 + [[game]] * 10, [])])
        lines, launches = [], []
        error = okww.start_game(account, lines.append, Progress(sample=lambda: Sample(False)),
                                new_watcher=lambda: next(watchers), launch=lambda: launches.append(1),
                                kill=lambda: None, clock=lambda: next(clock), sleep=lambda s: None)
        self.assertEqual((error, len(launches)), ("", 2))
        self.assertTrue(any("launch 2 of 3" in line for line in lines))

    def test_each_try_presses_the_button_another_way(self):
        from ww_runner.gamewin import Child, child_at, click_method
        panel = Child(1, "Static", 0, 0, 0, 752, 356)
        retry = Child(2, "Button", 1002, 430, 230, 640, 290)  # a guess at the real button; the log will tell
        leave = Child(3, "Button", 1001, 110, 230, 320, 290)
        self.assertEqual(child_at([panel, leave, retry], (534, 260)), retry)
        self.assertIsNone(child_at([leave], (534, 260)))
        self.assertEqual([click_method(n, retry) for n in (1, 2, 3)], ["command", "child", "mouse"])
        self.assertEqual([click_method(n, Child(2, "Button", 0, 0, 0, 9, 9)) for n in (1, 2, 3)],
                         ["child", "child", "mouse"])
        self.assertEqual([click_method(n, None) for n in (1, 2, 3)], ["mouse"] * 3)

class ProgressTests(unittest.TestCase):
    def test_writes_only_while_the_game_uses_cpu(self):
        samples = iter([Sample(True, 10), Sample(True, 25), Sample(True, 25),
                        Sample(True, 40, responding=False), Sample(False), Sample(True, 5), Sample(True, 9)])
        progress = Progress(sample=lambda: next(samples), interval=60)
        notes = [progress.poll(t * 60) for t in range(7)]
        self.assertEqual([bool(n) for n in notes], [False, True, False, False, False, False, True])
        self.assertIn("+15s", notes[1])

    def test_respects_the_interval(self):
        calls = []
        progress = Progress(sample=lambda: calls.append(1) or Sample(True, len(calls)), interval=60)
        for second in (0, 10, 59, 60):
            progress.poll(second)
        self.assertEqual(len(calls), 2)

    def test_parse_tasklist(self):
        output = ('"Client-Win64-Shipping.exe","4321","Console","1","5,123,456 K","Running","PC\\me","0:12:34","鸣潮"\n'
                  '"INFO: No tasks are running which match the specified criteria."\n')
        self.assertEqual(parse_tasklist(output), Sample(True, 754, True))
        frozen = output.replace("Running", "Not Responding")
        self.assertFalse(parse_tasklist(frozen).responding)
        self.assertFalse(parse_tasklist("INFO: No tasks").alive)


class AccountFileTests(unittest.TestCase):
    def test_account_is_read_once_and_then_removed(self):
        import tempfile
        from pathlib import Path
        from ww_runner import cli
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "automas.ini"
            path.write_text(cli.ACCOUNT_FILE_TEXT + "account = US\n", encoding="utf-8")
            self.assertEqual(cli.take_account(path, keep=True), "US")
            self.assertEqual(cli.take_account(path), "US")
            self.assertEqual(path.read_text(encoding="utf-8"), cli.ACCOUNT_FILE_TEXT)
            self.assertIsNone(cli.take_account(path))
            self.assertIsNone(cli.take_account(Path(folder) / "missing.ini"))

    def test_setup_creates_the_log_files_auto_mas_asks_for(self):
        from ww_runner.setup_cmd import LOG_FILES, create_log_files
        with tempfile.TemporaryDirectory() as folder:
            logs = Path(folder) / "logs"
            self.assertEqual(create_log_files(logs), list(LOG_FILES))
            (logs / "daily.log").write_text("kept", encoding="utf-8")
            self.assertEqual(create_log_files(logs), [])
            self.assertEqual((logs / "daily.log").read_text(encoding="utf-8"), "kept")


if __name__ == "__main__":
    unittest.main()
