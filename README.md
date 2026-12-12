# ww-runner

Runs [ok-ww](https://github.com/ok-oldking/ok-wuthering-waves) tasks for Wuthering Waves, one account at a time, under [AUTO-MAS](https://github.com/AUTO-MAS-Project/AUTO-MAS).

AUTO-MAS does the schedule, the retries, the notifications and the shutdown.
ww-runner does one job per call: decide, run the task, check the result, write one row to a Google Sheet.

```
python wwrun.py run daily
python wwrun.py run stamina
python wwrun.py run weekly
```

AUTO-MAS says which account. For a run by hand, add `--account cn`.

Each call:

1. Reads your switches from the Sheet.
2. Reads stamina from the game launcher's API. For CN it can fall back to the Kuro BBS API.
3. Decides whether to run, and how much stamina to spend.
4. Writes your choices into ok-ww's config files. They are put back afterwards.
5. Starts the right game install, waits for the game window, then runs the ok-ww task.
6. Reads ok-ww's log to see whether the task finished, and what stamina the game showed.
7. Puts a row on top of the Sheet's results tab.
8. Ends its log with `WWRUN_SUCCESS` or `WWRUN_FAILURE <reason>`. AUTO-MAS reads that line.

## Setup

You need: Windows, the game, a working ok-ww checkout with its own `.venv`, [uv](https://docs.astral.sh/uv/), AUTO-MAS, and a Google Sheet with a service-account key file.

ww-runner has its own small Python environment, so updates of ok-ww cannot disturb it. Make it once, in this folder:

```
uv venv --python 3.12
uv pip install -r requirements.txt
```

ok-ww itself is started with the Python of its own `.venv`. Set `okww_python` in `settings.toml` only if it lives elsewhere.

1. Log in once in the game launcher for each server. ww-runner reads stamina through that login.
2. In this folder, run setup and answer the questions:

   ```
   .venv\Scripts\python.exe wwrun.py setup
   ```

   It writes `settings.toml`, copies the key file here and creates the empty log files AUTO-MAS asks for.
3. Check everything. This only reads; it starts nothing.

   ```
   .venv\Scripts\python.exe wwrun.py check
   ```

4. See what a run would do, without doing it:

   ```
   .venv\Scripts\python.exe wwrun.py run daily --account cn --dry-run
   ```

5. Add the scripts to AUTO-MAS (next section).

`settings.toml` and `service-account.json` hold secrets. Git ignores both. Do not share them.

## AUTO-MAS

Add one **General** script per task, with one AUTO-MAS user per account. Use forward slashes in the arguments.

| Field | Value |
| --- | --- |
| Script path | `.venv\Scripts\python.exe` in this folder |
| Arguments | `C:/path/to/ww-runner/wwrun.py run daily` |
| Config path | `automas.ini` in this folder, mode File |
| Config update | Never |
| Log path | `logs/daily.log` in this folder (`<task>.log`) |
| Log time format | `%Y-%m-%d %H:%M:%S.%f`, characters 1 to 26 |
| Success text | `WWRUN_SUCCESS` |
| Error text | `WWRUN_FAILURE` |
| Run as admin | Yes. ok-ww needs it to control the game. |

AUTO-MAS tells ww-runner which account to run through the config file.
Each user keeps its own copy of `automas.ini` with one more line, `account = cn`.
The copy lives in AUTO-MAS at `data/<script id>/<user id>/ConfigFile/automas.ini`.
AUTO-MAS copies it over `automas.ini` here before that user's run. ww-runner reads the line and removes it.
If the line is missing, the run fails at once and says so.

## The Sheet

One spreadsheet. Each account has its own settings tab (`config_sheet` in `settings.toml`).
All accounts share one results tab, named `Runs`. Create these tabs yourself; ww-runner does not create tabs.

A settings tab holds label and value pairs, side by side:

| Label | Meaning |
| --- | --- |
| 日常任务 | Run the daily task |
| 日常跳过一次 | Skip the next daily run. ww-runner clears it after use. |
| 体力任务 | Run the stamina task |
| 体力跳过一次 | Skip the next stamina run. Cleared after use. |
| 刷什么 | What to farm: 无音区, 凝素领域 or 模拟领域 |
| 无音区序号, 凝素领域序号, 模拟领域设置 | Which one |
| 刷声骸, 残象聚落, 梦魇祓除 | Echo farming after the daily task |

If the Sheet cannot be read, the run goes on with defaults and says so in the log.

The results tab has this first row. ww-runner writes it when the tab is empty:

| 时间 | 账号 | 任务 | 结果 | 用时(分) | 体力 | 后备 | 日常点数 | 说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |

Each run adds one row under it, so the newest run is on top.
体力, 后备 and 日常点数 are the values before the run. 说明 shows the stamina the game itself showed, such as `239→119→59`: before each spend, then what was left. 结果 is 成功, 跳过, 需检查 or 失败.

The daily task is skipped when the game's API already shows 100 daily points for today.

The stamina task only runs when stamina would overflow before the next daily run (`daily_time` in `settings.toml`).
`--force` runs anyway.

The weekly task runs until it has succeeded once in the game week. After that it ends at once, without a Sheet row. The week turns over on Monday 04:00 server time.

## When a run fails

Look here, in this order:

1. AUTO-MAS shows which account failed.
2. The last line of `logs/<task>.log` gives the reason.
3. The log names a screenshot in `screenshots/` when one was saved.
4. The top Sheet row has the same reason in the 说明 column.

Common reasons:

- **Cannot read stamina.** Open the game launcher and log in again.
- **网络异常 box, or timed out.** ww-runner clicks 重试, then starts the game again up to twice. If that still fails, AUTO-MAS retries by itself.
- **Anything else.** Run `python wwrun.py check`, then the same command with `--dry-run`.

需检查 in the Sheet means the task finished but something looked off. AUTO-MAS counts it as a success.

## Licence

GPL-3.0. See `LICENSE`.
