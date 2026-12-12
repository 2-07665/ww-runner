"""Start the game and ok-ww, follow ok-ww's log, and report what happened.

ok-ww is used only through ok-script's command (``python -m ok run_task <Task> -e``)
and its log file. Nothing is imported from it.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

from . import gamewin
from .progress import Progress
from .settings import Account

GAME_PROCESSES = ("Wuthering Waves.exe", "Client-Win64-Shipping.exe")
TIMEOUTS = {"daily": 40 * 60, "stamina": 20 * 60, "weekly": 40 * 60}  # seconds, whole attempt
ERROR_GRACE_SECONDS = 15  # after a task error, let ok-ww save its screenshot, then stop it

# Log lines we react to. They are listed in MAINTAINING.md.
LOG_LINE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d+ (?P<level>\w+) \S+ (?P<text>.*)$")
TASK_STOPPED = re.compile(r"TaskExecutor:(?P<name>.*?) exception stopped")
TASK_ERROR_INFO = re.compile(r":info_set (?:Error|错误|錯誤)\s+(?P<reason>\S.*)$")
STAMINA_SEEN = re.compile(r":info_set (?P<kind>current_stamina|back_up_stamina) (?P<value>\d+)\s*$")
# After its last spend ok-ww logs what is left, as plain text: "current stamina: 19 not enough to continue".
STAMINA_LEFT = re.compile(r":current stamina: (?P<value>\d+) (?:not enough to continue|must_use completed)")
TASK_FINISHED = "Successfully Executed Task"
START_FAILED = "ok:start error"  # ok-ww gave up waiting for the game window, then exits with code 0
GAME_CLIENT = GAME_PROCESSES[1]
GAME_START_SECONDS = 300  # for the game window to appear after one launch, 重试 clicks included
GAME_LAUNCHES = 3  # a fresh launch gets past a 网络异常 box that 重试 does not clear
GARDEN_DONE = ("Garden task completed; limit reached", "乐园任务完成", "已达到上限")
BENIGN_ERRORS = ("can not battle pass, maybe ended",)


@dataclass
class Outcome:
    finished: bool = False  # ok-ww said the task ran to the end
    garden_done: bool = False
    error: str = ""  # fatal: the attempt failed
    warnings: list[str] = field(default_factory=list)  # task-level errors ok-ww carried on from
    exit_code: int | None = None
    # [stamina, backup] as the game showed them before each spend, then what ok-ww said was left at the end.
    stamina_seen: list[list[int]] = field(default_factory=list)


def game_command(account: Account) -> list[str]:
    return [str(account.game_exe), "Client", f"-krqlv={account.quality}", "-SkipSplash"]


def client_exe(account: Account) -> Path:
    """The game client inside an install. ok-ww starts the game whose client path is in its devices.json."""
    return account.game_exe.parent / "Client" / "Binaries" / "Win64" / GAME_CLIENT


def device_changes(account: Account) -> dict[str, dict]:
    """Overlay entry that points ok-ww at this account's game install."""
    return {"devices.json": {"pc_full_path": str(client_exe(account))}}


HOOK_DIR = Path(__file__).resolve().parent / "okww_hook"
CONFIG_TARGET = "wwrunner_okww_config:config"  # ok-ww's config without WGC_HDR; see okww_hook


def okww_python(okww_path: Path, configured: Path | None = None) -> str:
    """The Python that runs ok-ww: ``okww_python`` from settings, else ok-ww's own .venv, else ours."""
    if configured is not None:
        return str(configured)
    own = okww_path / ".venv" / "Scripts" / "python.exe"
    return str(own) if own.is_file() else sys.executable


def okww_command(task: str, python: str = sys.executable) -> list[str]:
    """ok-script's own command for one task without the UI; ``-e`` closes game and app after success."""
    return [python, "-m", "ok", "run_task", task, "-e", "-c", CONFIG_TARGET]


def okww_environment() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(HOOK_DIR), env.get("PYTHONPATH", "")]))
    return env


def read_line(line: str, outcome: Outcome) -> str | None:
    """Update ``outcome`` from one ok-ww log line. Returns the text to relay, if any."""
    match = LOG_LINE.match(line.rstrip())
    if not match or match["level"] == "DEBUG":
        return None
    text = match["text"]
    if START_FAILED in text:
        outcome.error = outcome.error or "ok-ww could not start the task (game window not ready in time)"
    elif stopped := TASK_STOPPED.search(text):
        outcome.error = outcome.error or f"ok-ww task stopped with an exception: {stopped['name'].strip()}"
    elif info := TASK_ERROR_INFO.search(text):
        reason = info["reason"].strip()
        if not any(benign in reason for benign in BENIGN_ERRORS) and reason not in outcome.warnings:
            outcome.warnings.append(reason)
    elif TASK_FINISHED in text:
        outcome.finished = True
    if seen := STAMINA_SEEN.search(text):
        if seen["kind"] == "current_stamina":
            outcome.stamina_seen.append([int(seen["value"]), 0])
        elif outcome.stamina_seen:
            outcome.stamina_seen[-1][1] = int(seen["value"])
    elif left := STAMINA_LEFT.search(text):
        backup = outcome.stamina_seen[-1][1] if outcome.stamina_seen else 0
        outcome.stamina_seen.append([int(left["value"]), backup])
    if "GardenTask" in text and any(marker in text for marker in GARDEN_DONE):
        outcome.garden_done = True
    return f"ok-ww {match['level']} {text}"


class LogFollower:
    """Yield lines that ok-ww appends to any ``*.log`` in its logs folder."""

    def __init__(self, logs_dir: Path) -> None:
        self.logs_dir = logs_dir
        self.started = time.time()
        self.offsets = {path: path.stat().st_size for path in self._files()}

    def _files(self) -> list[Path]:
        return sorted(self.logs_dir.glob("*.log")) if self.logs_dir.is_dir() else []

    def new_lines(self) -> Iterator[str]:
        for path in self._files():
            try:
                stat = path.stat()
                size = stat.st_size
                if path not in self.offsets and stat.st_mtime < self.started - 2:
                    # An old log that was renamed by rotation (ok-script.2026-12-06.log): not new text.
                    self.offsets[path] = size
                    continue
                start = self.offsets.get(path, 0)
                if size < start:  # the file was rotated and started again
                    start = 0
                if size == start:
                    continue
                with path.open("rb") as handle:
                    handle.seek(start)
                    chunk = handle.read()
            except OSError:
                continue
            end = chunk.rfind(b"\n") + 1  # keep a half-written last line for next time
            self.offsets[path] = start + end
            yield from chunk[:end].decode("utf-8", errors="replace").splitlines()


def kill_game() -> None:
    for name in GAME_PROCESSES:
        _run_quiet(["taskkill", "/F", "/IM", name])


def kill_stray_okww(python: str) -> None:
    """Stop an ok-ww left running by an attempt that AUTO-MAS cut off at a time limit.

    AUTO-MAS then stops ww-runner only; ok-ww would go on and fight the next attempt for the game.
    Skipped when ok-ww shares our own Python: that would stop this run too.
    """
    if Path(python) == Path(sys.executable):
        return
    script = ("Get-Process python,pythonw -ErrorAction SilentlyContinue | "
              f"Where-Object {{ $_.Path -eq '{python}' }} | Stop-Process -Force")
    _run_quiet(["powershell", "-NoProfile", "-Command", script])


def start_game(account: Account, log: Callable[[str], None], progress: Progress,
               new_watcher: Callable[[], gamewin.StartWatcher] | None = None,
               launch: Callable[[], object] | None = None, kill: Callable[[], None] | None = None,
               clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> str:
    """Start the game and wait for its real window. Returns "" or the reason it failed.

    When the 网络异常 box stays after every click on 重试, the game is closed and started
    again, up to ``GAME_LAUNCHES`` launches in all.
    """
    new_watcher = new_watcher or (lambda: gamewin.StartWatcher(account.game_exe.parent))
    reason = ""
    for number in range(1, GAME_LAUNCHES + 1):
        watcher = new_watcher()
        log(f"starting game: {account.game_exe}" + (f" (launch {number} of {GAME_LAUNCHES})" if number > 1 else ""))
        try:
            (launch or (lambda: subprocess.Popen(game_command(account), cwd=str(account.game_exe.parent))))()
        except OSError as exc:
            return f"could not start the game: {exc}"
        reason = f"no game window after {GAME_START_SECONDS // 60} minutes"
        box_stayed = False
        deadline = clock() + GAME_START_SECONDS
        while clock() < deadline:
            sleep(2)
            state, note = watcher.poll(clock())
            if note:
                log(note)
            if state == "ready":
                log(f"game window is ready ({watcher.game.describe()}); bringing it to the front")
                if launch is None:
                    gamewin.bring_to_front(watcher.game)  # ok-ww cannot capture a game that is behind other windows
                return ""
            if state == "failed":
                reason, box_stayed = note or "game start failed", True
                break
            if note := progress.poll(clock()):
                log(note)
        if not box_stayed or number == GAME_LAUNCHES:
            break
        log("closing the game and starting it again")
        for line in gamewin.describe_windows(account.game_exe.parent) if launch is None else []:
            log(f"game window: {line}")
        (kill or kill_game)()
        sleep(5)
    return reason


def run_task(okww_path: Path, account: Account, task: str, timeout: float, log: Callable[[str], None],
             console_log: Path, progress: Progress | None = None,
             on_failure: Callable[[], None] | None = None, python: str = sys.executable) -> Outcome:
    """One attempt: fresh game, one ok-ww task, clean-up. Never raises for task failures.

    We start the game and wait for its window before ok-ww starts. ok-ww launches a second
    game if it finds no window, and it gives up after 120 s, which a poor connection can exceed.
    """
    outcome = Outcome()
    progress = progress or Progress()
    kill_stray_okww(python)
    kill_game()  # CN and global installs share process names; start from a known state
    time.sleep(3)
    outcome.error = start_game(account, log, progress)
    if outcome.error:
        for line in gamewin.describe_windows(account.game_exe.parent):
            log(f"game window: {line}")
        if on_failure is not None:
            on_failure()
        kill_game()
        return outcome
    follower = LogFollower(okww_path / "logs")
    console_log.parent.mkdir(parents=True, exist_ok=True)
    with console_log.open("w", encoding="utf-8", errors="replace") as console:
        log(f"starting ok-ww task {task}")
        process = subprocess.Popen(okww_command(task, python), cwd=str(okww_path), stdout=console, env=okww_environment(),
                                   stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        deadline = time.monotonic() + timeout
        stop_at: float | None = None
        last_relayed = ""
        try:
            while True:
                for line in follower.new_lines():
                    relay = read_line(line, outcome)
                    if relay and relay != last_relayed:
                        log(relay)
                        last_relayed = relay
                now = time.monotonic()
                if process.poll() is not None:
                    break
                if outcome.error and stop_at is None:
                    stop_at = now + ERROR_GRACE_SECONDS
                if stop_at is not None and now >= stop_at:
                    break
                if now >= deadline:
                    outcome.error = f"timed out after {timeout / 60:g} minutes"
                    break
                if note := progress.poll(now):
                    log(note)
                time.sleep(1)
        finally:
            if outcome.error:
                for line in gamewin.describe_windows(account.game_exe.parent):
                    log(f"game window: {line}")
            if outcome.error and on_failure is not None:
                on_failure()  # while the game is still on screen
            if process.poll() is None:
                _run_quiet(["taskkill", "/F", "/T", "/PID", str(process.pid)])
                try:
                    process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    pass
            outcome.exit_code = process.poll()
            kill_game()
    for line in follower.new_lines():  # lines written while ok-ww was closing
        read_line(line, outcome)
    if not outcome.error and not outcome.finished and outcome.exit_code:
        outcome.error = f"ok-ww exited with code {outcome.exit_code} before the task finished; see {console_log.name}"
    return outcome


def save_screenshot(path: Path) -> bool:
    """Save the whole screen as a PNG. Used on failure, for later triage."""
    path.parent.mkdir(parents=True, exist_ok=True)
    script = (  # DPI-aware first: otherwise a scaled display gives a cropped picture
        "Add-Type -Namespace W -Name U -MemberDefinition "
        "'[DllImport(\"user32.dll\")] public static extern bool SetProcessDPIAware();';"
        "[void][W.U]::SetProcessDPIAware();"
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
        "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen;"
        "$i=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
        "$g=[System.Drawing.Graphics]::FromImage($i);"
        "$g.CopyFromScreen($b.Left,$b.Top,0,0,$i.Size);"
        f"$i.Save('{path}')"
    )
    _run_quiet(["powershell", "-NoProfile", "-Command", script])
    return path.is_file()


def _run_quiet(command: list[str]) -> None:
    try:
        subprocess.run(command, capture_output=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        pass
