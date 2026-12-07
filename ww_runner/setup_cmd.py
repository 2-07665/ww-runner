"""Create ``settings.toml`` by asking a few questions. Secrets are never printed."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Callable

from . import launcher

REGION_NAMES = {"China": "cn", "America": "us", "Europe": "eu", "Asia": "asia"}
SERVER_NAMES = {"cn": "CN", "global": "global"}
KEY_FILE_NAME = "service-account.json"
LOG_FILES = ("daily.log", "stamina.log", "weekly.log")


def interactive(project_root: Path, ask: Callable[[str], str] = input, say: Callable[[str], None] = print) -> str:
    """Ask a few questions and return the settings text. Reads launcher logins, read-only."""
    def question(text: str, default: str = "") -> str:
        answer = ask(f"{text}{f' [{default}]' if default else ''}: ").strip("﻿ \t\r\n\"")
        return answer or default

    say("ww-runner setup. Press Enter to accept the value in [brackets].")
    okww = Path(question("Folder of ok-wuthering-waves (the one with main.py)"))
    if not (okww / "main.py").is_file():
        raise ValueError(f"main.py not found in {okww}")
    link = question("Google Sheet link or id")
    match = re.search(r"/d/([A-Za-z0-9_-]+)", link)
    key = question("Path of the Google service-account key file (.json)")
    if key:
        json.loads(Path(key).read_text(encoding="utf-8"))  # must be a JSON key file
        if Path(key).resolve() != (project_root / KEY_FILE_NAME).resolve():
            shutil.copyfile(key, project_root / KEY_FILE_NAME)
            say(f"copied the key file to {project_root / KEY_FILE_NAME}")

    accounts: dict[str, dict] = {}
    for login in launcher.find_logins():
        label = SERVER_NAMES[login.server]
        try:
            regions = sorted(launcher.regions(login))
        except Exception as exc:
            say(f"A {label} launcher login was found but could not be read: {exc}")
            continue
        for region in regions:
            name = question(f"Found a {label} role in {region}. Short name for it, or - to skip",
                            REGION_NAMES.get(region, region.lower()))
            if name == "-":
                continue
            accounts[name.lower()] = {
                "server": login.server, "region": region,
                "game_exe": question(f"[{name}] Path of this server's 'Wuthering Waves.exe'"),
                "quality": question(f"[{name}] Game resource quality (sd, hd, uhd)", "hd"),
                "config_sheet": question(f"[{name}] Sheet tab with this account's settings", f"{name.upper()}_Config"),
                "daily_time": question(f"[{name}] Local time of the daily run in AUTO-MAS (HH:MM)", "16:00"),
            }
    if not accounts:
        raise ValueError("no launcher login found. Open the game launcher, log in once, then run setup again")
    return render(okww.resolve(), match[1] if match else link, accounts)


def render(okww_path: Path, sheet_id: str, accounts: dict[str, dict]) -> str:
    lines = [
        "# ww-runner settings for this machine. Keep this file private.",
        f"okww_path = {_q(str(okww_path))}",
        "",
        "[sheet]",
        f"id = {_q(sheet_id)}",
        f"service_account_file = {_q(KEY_FILE_NAME)}",
        'runs_tab = "Runs"',
    ]
    for name, account in accounts.items():
        lines += ["", f"[accounts.{name}]"]
        lines += [f"{key} = {_q(value)}" for key, value in account.items()]
    return "\n".join(lines) + "\n"


def create_log_files(log_dir: Path) -> list[str]:
    """AUTO-MAS only accepts a log path that exists. Returns the names of the files it made."""
    log_dir.mkdir(parents=True, exist_ok=True)
    made = [name for name in LOG_FILES if not (log_dir / name).exists()]
    for name in made:
        (log_dir / name).touch()
    return made


def _q(value: str) -> str:
    """A TOML basic string."""
    return json.dumps(str(value), ensure_ascii=False)
