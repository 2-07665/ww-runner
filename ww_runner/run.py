"""``run <daily|stamina|weekly>``: one task for one account.

Steps: Sheet settings -> stamina reading -> decision -> config overlay ->
game + ok-ww -> verdict from ok-ww's log -> Sheet row -> final line.
A skip, or "no burn needed", is a fast success.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Callable

from . import okww, overlay as overlay_mod, sheet as sheet_mod, stamina as stamina_mod
from .runlog import RunLog
from .settings import Account, Settings
from .status import Status, read_status
from .weekly import WeeklyState, server_timezone

DAILY_POINTS_GOAL = 100
DAILY_RESET_HOUR = 4  # server time
RESET_MARGIN_MINUTES = 15  # the API can be about 5 minutes old
TASK_NAMES = {"daily": "日常", "stamina": "体力", "weekly": "周常"}
STATUS_NAMES = {"success": "成功", "skipped": "跳过", "needs review": "需检查", "failure": "失败"}


@dataclass
class Report:
    """What ends up in the Sheet row and the final line."""

    mode: str
    started: dt.datetime
    status: str = "running"  # success, skipped, needs review, failure
    start: Status | None = None  # the API reading before the run; afterwards the API lags by minutes
    decision: str = ""
    error: str = ""

    def note(self, text: str) -> None:
        self.decision = f"{self.decision}; {text}" if self.decision else text

    def row(self, account: Account, ended: dt.datetime) -> list:
        """One row for the Runs tab, in the order of ``sheet.RUNS_HEADER``."""
        minutes = round(max(0.0, (ended - self.started).total_seconds()) / 60, 1)
        return [
            self.started.strftime("%Y-%m-%d %H:%M:%S"), account.name, TASK_NAMES[self.mode],
            STATUS_NAMES.get(self.status, self.status), minutes,
            _v(self.start, "stamina"), _v(self.start, "backup"), _v(self.start, "daily_points"),
            "; ".join(filter(None, [self.decision, self.error])),
        ]


def run(settings: Settings, account: Account, mode: str, log: RunLog, *, dry_run: bool = False,
        force: bool = False, now: Callable[[], dt.datetime] = lambda: dt.datetime.now().astimezone()) -> int:
    report = Report(mode, now())
    say = log.line
    say(f"{'DRY RUN: ' if dry_run else ''}{mode} for account {account.name}")
    backup_dir = settings.state_dir / "overlay-backup"
    if not dry_run:  # a run that was killed may have left ok-ww's configs changed
        for name in overlay_mod.ConfigOverlay(settings.okww_path / "configs", backup_dir, {}).restore():
            say(f"restored ok-ww config left over from an interrupted run: {name}")
    store, config = _sheet_config(settings, account, mode, report, say)
    tz = server_timezone(account.region, account.utc_offset)

    # 1. Skips that need no game.
    if mode == "weekly":
        state = WeeklyState(settings.state_dir / "weekly.json")
        if state.is_done(account.name, report.started, tz) and not force:
            say("weekly Garden is already done for this game week")
            return log.finish(True, "already done this week")  # no Sheet row: this happens every day
    else:
        enabled = config.run_daily if mode == "daily" else config.run_stamina
        skip_once = config.skip_daily_once if mode == "daily" else config.skip_stamina_once
        if (not enabled or skip_once) and not force:
            report.status = "skipped"
            report.note(f"{TASK_NAMES[mode]}任务设置为不执行")
            if skip_once and not dry_run and store is not None:
                try:
                    store.clear_skip_once(account.config_sheet, mode)
                except Exception as exc:
                    report.note(f"清除跳过一次标记失败: {exc}")
            elif skip_once:
                say("would clear the skip-once flag in the Sheet")
            report.start = _read(account, say)
            return _finish(settings, account, store, report, log, now(), dry_run)

    # 2. Stamina reading and the burn decision.
    report.start = _read(account, say)
    task = {"daily": "DailyTask", "weekly": "GardenTask"}.get(mode) or overlay_mod.stamina_task(config)
    if daily_already_done(mode, report.start, report.started.astimezone(tz)) and not force:
        report.status = "skipped"
        report.note(f"日常点数已达 {report.start.daily_points}，无需执行")
        say(f"daily points are already {report.start.daily_points}; nothing to do")
        return _finish(settings, account, store, report, log, now(), dry_run)
    if mode == "stamina":
        if report.start is None:
            report.status, report.error = "failure", "无法读取体力，不执行任务"
            return _finish(settings, account, store, report, log, now(), dry_run)
        if account.daily_time is None:
            report.status, report.error = "failure", "set daily_time in settings.toml"
            return _finish(settings, account, store, report, log, now(), dry_run)
        unit = stamina_mod.burn_unit(config.which_to_farm)
        burn = stamina_mod.decide_burn(report.start.stamina, report.start.backup, unit,
                                       stamina_mod.minutes_until(account.daily_time, report.started))
        report.note(burn.reason)
        say(f"decision: {burn.reason}")
        if force and report.start.stamina < unit:
            # ok-ww starts a farm run when stamina + backup covers it and confirms the top-up from backup.
            report.note(f"体力 {report.start.stamina} 不足一次（{unit}），强制执行会动用后备体力，已跳过")
            say(f"not forcing: stamina {report.start.stamina} is under one run ({unit}); "
                "ok-ww would top up from backup stamina")
            force = False
        if not burn.should_run and not force:
            report.status = "skipped"
            return _finish(settings, account, store, report, log, now(), dry_run)

    # 3. The game run.
    if account.game_exe is None or not okww.client_exe(account).is_file():
        report.status, report.error = "failure", f"game not found for account {account.name}; check game_exe"
        return _finish(settings, account, store, report, log, now(), dry_run)
    changes = overlay_mod.ConfigOverlay(settings.okww_path / "configs", backup_dir,
                                        {**overlay_mod.changes_for(mode, config), **okww.device_changes(account)})
    python = okww.okww_python(settings.okww_path, settings.okww_python)
    if dry_run:
        for line in changes.preview() or ["no config changes"]:
            say(f"overlay: {line}")
        say("game command: " + " ".join(okww.game_command(account)))
        say("then wait for the game window (clicking 重试 on a network-error box), then start ok-ww")
        say(f"ok-ww command (in {settings.okww_path}): " + " ".join(okww.okww_command(task, python)))
        say(f"time limit: {okww.TIMEOUTS[mode] // 60} minutes")
        return log.finish(True, "dry run, nothing was started or written")

    stamp = report.started.strftime("%Y%m%d-%H%M%S")
    shot = settings.root / "screenshots" / f"{account.name}-{mode}-{stamp}.png"
    with changes:
        outcome = okww.run_task(
            settings.okww_path, account, task, okww.TIMEOUTS[mode], say,
            settings.log_dir / f"{account.name}-{mode}.console.log",
            on_failure=lambda: say(f"screenshot saved: {shot}") if okww.save_screenshot(shot) else None,
            python=python,
        )
    say(f"ok-ww ended: exit code {outcome.exit_code}, finished={outcome.finished}, error={outcome.error or 'none'}")

    # 4. The verdict, from what ok-ww itself logged.
    report.status, problem = judge(mode, outcome)
    report.error = "; ".join(filter(None, [outcome.error, *outcome.warnings, problem]))
    if mode == "weekly" and report.status == "success":
        state.mark_done(account.name, now(), tz)
        report.note("乐园任务完成")
    if outcome.stamina_seen:
        report.note("游戏内体力 " + stamina_trail(outcome.stamina_seen))
    return _finish(settings, account, store, report, log, now(), dry_run)


def stamina_trail(seen: list[list[int]]) -> str:
    """"239→119→59": the game's stamina before each spend and at the end, without repeated readings."""
    values = [stamina for stamina, _ in seen]
    return "→".join(str(v) for i, v in enumerate(values) if i == 0 or v != values[i - 1])


def daily_already_done(mode: str, status: Status | None, server_now: dt.datetime | None = None) -> bool:
    """The API is trusted for whether to start: 100 daily points means today's daily is done.

    Not right after the server's daily reset: the API can be minutes old and still show yesterday's 100.
    """
    if mode != "daily" or status is None or (status.daily_points or 0) < DAILY_POINTS_GOAL:
        return False
    if server_now is not None:
        reset = server_now.replace(hour=DAILY_RESET_HOUR, minute=0, second=0, microsecond=0)
        if reset <= server_now < reset + dt.timedelta(minutes=RESET_MARGIN_MINUTES):
            return False
    return True


def judge(mode: str, outcome: okww.Outcome) -> tuple[str, str]:
    """(status, problem) from what ok-ww logged. The stamina API lags, so it has no say here."""
    if outcome.error:
        return "failure", ""  # the error text is already in the outcome
    if mode == "weekly":
        return ("success", "") if outcome.garden_done else ("failure", "Garden 未确认完成")
    if not outcome.finished:
        return "failure", "ok-ww 未报告任务完成"
    if outcome.warnings:
        return "needs review", ""
    return "success", ""


def _sheet_config(settings: Settings, account: Account, mode: str, report: Report, say) -> tuple:
    """Sheet settings; defaults if the Sheet cannot be read. Weekly has no settings in the Sheet."""
    if mode == "weekly":
        return None, sheet_mod.SheetConfig()
    try:
        store = sheet_mod.SheetStore.open(settings.sheet_id, settings.service_account_file)
        return store, store.read_config(account.config_sheet)
    except Exception as exc:
        report.note(f"读取表格配置失败，使用默认配置: {exc}")
        say(f"cannot read the Sheet, using defaults: {exc}")
        return None, sheet_mod.SheetConfig()


def _read(account: Account, say) -> Status | None:
    try:
        status, notes = read_status(account)
    except Exception as exc:
        say(f"cannot read stamina: {exc}")
        return None
    for note in notes:
        say(f"stamina source failed: {note}")
    say(f"stamina {status.stamina}+{status.backup}, daily points {status.daily_points} (via {status.source})")
    return status


def _finish(settings: Settings, account: Account, store, report: Report, log: RunLog,
            ended: dt.datetime, dry_run: bool) -> int:
    """Add the Sheet row (best effort) and write the final line."""
    row = report.row(account, ended)
    if dry_run:
        log.line(f"would add to {settings.runs_tab}: {row}")
    else:
        try:
            store = store or sheet_mod.SheetStore.open(settings.sheet_id, settings.service_account_file)
            store.add_run(settings.runs_tab, row)
        except Exception as exc:
            log.line(f"could not write the Sheet row: {exc}")
    ok = report.status in ("success", "skipped", "needs review")
    summary = "; ".join(filter(None, [report.status, report.decision if ok else report.error]))
    return log.finish(ok, summary + (" (dry run)" if dry_run else ""))


def _v(status: Status | None, name: str):
    value = getattr(status, name, None) if status is not None else None
    return "" if value is None else value
