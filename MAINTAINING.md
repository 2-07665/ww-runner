# Maintaining ww-runner

## Tests

Run from this folder, with ww-runner's own Python:

```
.venv\Scripts\python.exe -m unittest discover -s tests
```

The tests use no network, no game and no real Sheet.

## Map

| File | Job |
| --- | --- |
| `wwrun.py` | Entry point for AUTO-MAS |
| `ww_runner/cli.py` | Commands: `run`, `stamina`, `check`, `setup` |
| `ww_runner/run.py` | One run from start to final line |
| `ww_runner/stamina.py` | Stamina prediction and the burn decision |
| `ww_runner/weekly.py` | Game-week boundaries, `state/weekly.json` |
| `ww_runner/launcher.py` | The game launcher's API: cached login, roles, stamina |
| `ww_runner/status.py` | Stamina and daily points: launcher API first, Kuro BBS second |
| `ww_runner/sheet.py` | Sheet labels, settings parsing, result rows |
| `ww_runner/overlay.py` | Writes our keys into ok-ww `configs/*.json`, restores them after |
| `ww_runner/okww.py` | Starts the game and ok-ww, follows the ok-ww log, kills on failure |
| `ww_runner/gamewin.py` | Finds the game window and the 网络异常 box, presses 重试 (Win32 only, no OCR) |
| `ww_runner/progress.py` | Progress lines while the game is alive and using CPU |
| `ww_runner/runlog.py` | Our log and the final-line contract |
| `ww_runner/checks.py`, `setup_cmd.py`, `settings.py` | `check`, `setup`, `settings.toml` |

## Contracts that must not break

- The last log line is `WWRUN_SUCCESS …` or `WWRUN_FAILURE <reason>`, written exactly once. No earlier line may contain either word.
- Each log line starts with a 26-character timestamp, `%Y-%m-%d %H:%M:%S.%f`.
- ok-ww config files are restored after every run. If a run was killed, the next run restores them first (`state/overlay-backup`).
- No secret is printed: no token, key, role id or oauth code.
- ww-runner imports nothing from ok-ww or ok-script. It only runs ok-script's own command, `python -m ok run_task <Task> -e -c wwrunner_okww_config:config`, with the Python of ok-ww's `.venv`, and reads the log.
- ww-runner's packages live in its own `.venv`, never in ok-ww's. ok-ww's `.venv` is synced exactly on every update, which removes anything ok-ww does not ask for.
- `ww_runner/okww_hook/wwrunner_okww_config.py` is the one file that runs inside ok-ww. It takes ok-ww's `config.py` and removes the `WGC_HDR` capture method.
- Success is decided by ok-ww's log. The stamina API can be 5 minutes or more behind the game, so it is only used before a run.

## ok-ww log lines we depend on

ok-ww may change its wording. When a run misbehaves after an ok-ww update, check these in `okww.read_line`.

| Line | Used for |
| --- | --- |
| `TaskExecutor:<task> exception stopped` | Task failed |
| `GardenTask:Garden finished:` | Weekly task done |
| `ok:start error … Start task failed` (ok-ww then exits with code 0) | Start failed |
| `Successfully Executed Task, Exiting Game and App!` | Task done: this decides success |
| `info_set current_stamina N` / `info_set back_up_stamina N` | The stamina the game showed before each spend, for the Sheet row |
| `current stamina: N not enough to continue` / `current stamina: N must_use completed…` | The stamina left after the last spend, for the Sheet row |
| `info_set Error …` / `info_set 错误 …` | Warnings, gives `needs review` |

A missing "task done" line fails the run.

## Game start

ww-runner starts the game and waits for a full-size `UnrealWindow` of the client before it starts ok-ww.
If ok-ww starts first and sees no window, it launches a second game and gives up after 120 s.
The 网络异常 box is recognised by owner (a program in the account's game folder), small size and shape (about 2.1 wide per 1 high).
Seen on the CN client: a `#32770` dialog, 752x356 on a 2560x1600 screen, 20 to 30 s after launch.
重试 is at a fixed place in it (`gamewin.RETRY_AT`). If the game changes that box, adjust the numbers in `gamewin.py`.
The box comes from the game's login SDK and 重试 is a child window of it, so a click posted to the box does nothing.
Each try presses the button another way: its "clicked" command to the box, then mouse messages to the button, then the real mouse pointer.
The log line of each try names the child window and the way used, so the next occurrence shows which way works.
If the box is still there after three tries, the game is closed and started again, up to three launches in one attempt.
On a failed start the log lists the game's windows with class and size.

## Clean-up

Every attempt closes the game before it starts and after it ends, pass or fail.
If AUTO-MAS stops ww-runner at one of its time limits, ok-ww and the game are left running. The next attempt stops both before it starts (`okww.kill_stray_okww`, `kill_game`). After the last attempt, an AUTO-MAS after-task script on each user closes them.

## Rules worth knowing

- Stamina: 1 per 6 minutes up to 240, then backup 1 per 12 minutes up to 480.
- A run burns in units of 60 (Tacet) or 40 (others).
- ok-ww's standalone Tacet task starts when stamina plus backup is at least 60, and confirms the game's top-up from backup. ok-ww has no setting for this. So ww-runner never starts a stamina run with less than one run of main stamina, not even with `--force`.
- The API shows new daily points and stamina only some minutes after the game closes.
- Week start is Monday 04:00 server time. Offsets are in `weekly.REGION_UTC_OFFSETS`.

## Game updates

ok-ww handles the game's update prompt (游戏即将重启) itself and starts the game again. Seen working on 2026-12-11; such a run takes a few minutes longer.

## Where the code came from

- The stamina, weekly and Sheet logic was ported from ok-ww-automator (GPL-3.0).
- `ww_runner/launcher.py` was written for ww-runner. What it knows about the launcher API comes from the ww-api project, by the same author.
- ww-runner itself is GPL-3.0.
