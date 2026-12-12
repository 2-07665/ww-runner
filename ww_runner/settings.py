"""Load ``settings.toml``: the one local file that describes this machine."""

from __future__ import annotations

import datetime as dt
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
QUALITIES = ("sd", "hd", "uhd")
SERVERS = ("cn", "global")


class SettingsError(RuntimeError):
    """The settings file is missing or wrong. The message says what to fix."""


@dataclass(frozen=True)
class WavesCredentials:
    """Optional login for the Kuro BBS (Waves) API. CN accounts only."""

    role_id: str
    token: str
    did: str


@dataclass(frozen=True)
class Account:
    name: str
    server: str  # launcher: "cn" or "global"
    region: str = ""  # e.g. "America"; empty means "the only role of this login"
    cuid: str = ""  # only needed when several launcher logins are cached
    game_exe: Path | None = None
    quality: str = "hd"
    config_sheet: str = "Config"
    daily_time: dt.time | None = None  # local time of the daily run
    utc_offset: float | None = None  # server timezone override for weekly resets
    waves: WavesCredentials | None = None


@dataclass(frozen=True)
class Settings:
    path: Path
    okww_path: Path
    okww_python: Path | None = None  # default: the python.exe of ok-ww's own .venv
    sheet_id: str = ""
    runs_tab: str = "Runs"  # one results tab for all accounts and tasks
    service_account_file: Path | None = None
    accounts: dict[str, Account] = field(default_factory=dict)

    @property
    def root(self) -> Path:
        return self.path.parent

    @property
    def log_dir(self) -> Path:
        return self.root / "logs"

    @property
    def state_dir(self) -> Path:
        return self.root / "state"

    def account(self, name: str) -> Account:
        try:
            return self.accounts[name.lower()]
        except KeyError:
            known = ", ".join(sorted(self.accounts)) or "none"
            raise SettingsError(f"Unknown account {name!r}. Accounts in settings.toml: {known}") from None


def settings_path(explicit: str | os.PathLike | None = None) -> Path:
    return Path(explicit).expanduser().resolve() if explicit else PROJECT_ROOT / "settings.toml"


def load(explicit: str | os.PathLike | None = None) -> Settings:
    path = settings_path(explicit)
    if not path.is_file():
        raise SettingsError(f"Settings file not found: {path}. Run: python wwrun.py setup")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(f"{path} is not valid TOML: {exc}") from exc
    return parse(data, path)


def parse(data: dict, path: Path) -> Settings:
    root = path.parent
    okww = str(data.get("okww_path") or "").strip()
    if not okww:
        raise SettingsError("settings.toml: okww_path is required (the ok-wuthering-waves folder)")
    sheet = data.get("sheet") or {}
    key_file = str(sheet.get("service_account_file") or "").strip()
    accounts = {
        name.lower(): _account(name.lower(), raw)
        for name, raw in (data.get("accounts") or {}).items()
    }
    if not accounts:
        raise SettingsError("settings.toml: add at least one [accounts.<name>] section")
    return Settings(
        path=path,
        okww_path=_resolve(root, okww),
        okww_python=_resolve(root, str(data["okww_python"]).strip()) if data.get("okww_python") else None,
        sheet_id=str(sheet.get("id") or "").strip(),
        runs_tab=str(sheet.get("runs_tab") or "Runs").strip(),
        service_account_file=_resolve(root, key_file) if key_file else None,
        accounts=accounts,
    )


def _account(name: str, raw: dict) -> Account:
    where = f"settings.toml [accounts.{name}]"
    server = str(raw.get("server") or "").strip().lower()
    if server not in SERVERS:
        raise SettingsError(f"{where}: server must be \"cn\" or \"global\"")
    quality = str(raw.get("quality") or "hd").strip().lower()
    if quality not in QUALITIES:
        raise SettingsError(f"{where}: quality must be sd, hd or uhd")
    daily_time = None
    if raw.get("daily_time"):
        try:
            daily_time = dt.datetime.strptime(str(raw["daily_time"]).strip(), "%H:%M").time()
        except ValueError:
            raise SettingsError(f"{where}: daily_time must look like \"16:00\"") from None
    waves = None
    if raw.get("waves"):
        w = raw["waves"]
        if not all(w.get(key) for key in ("role_id", "token", "did")):
            raise SettingsError(f"{where}.waves: role_id, token and did are all required")
        waves = WavesCredentials(str(w["role_id"]), str(w["token"]), str(w["did"]))
    game_exe = str(raw.get("game_exe") or "").strip()
    return Account(
        name=name,
        server=server,
        region=str(raw.get("region") or "").strip(),
        cuid=str(raw.get("cuid") or "").strip(),
        game_exe=Path(game_exe) if game_exe else None,
        quality=quality,
        config_sheet=str(raw.get("config_sheet") or "Config"),
        daily_time=daily_time,
        utc_offset=float(raw["utc_offset"]) if raw.get("utc_offset") is not None else None,
        waves=waves,
    )


def _resolve(root: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (root / path).resolve()
