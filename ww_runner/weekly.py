"""Weekly reset times per server and a small "done this week" record."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

# Game servers use fixed offsets all year. Keys are launcher API region names.
REGION_UTC_OFFSETS = {"China": 8, "America": -5, "Europe": 1, "Asia": 8, "HMT": 8, "SEA": 8}
RESET_HOUR = 4  # Monday 04:00 server time


def server_timezone(region: str, override_hours: float | None = None) -> dt.timezone:
    if override_hours is not None:
        return dt.timezone(dt.timedelta(hours=override_hours))
    if region not in REGION_UTC_OFFSETS:
        raise ValueError(f"unknown region {region!r}; set region or utc_offset for this account in settings.toml")
    return dt.timezone(dt.timedelta(hours=REGION_UTC_OFFSETS[region]))


def week_start(moment: dt.datetime, tz: dt.tzinfo) -> dt.datetime:
    """Start of the game week (Monday 04:00 server time) that contains ``moment``."""
    local = moment.astimezone(tz)
    monday = (local - dt.timedelta(days=local.weekday())).replace(
        hour=RESET_HOUR, minute=0, second=0, microsecond=0
    )
    return monday if local >= monday else monday - dt.timedelta(days=7)


def week_key(moment: dt.datetime, tz: dt.tzinfo) -> str:
    return week_start(moment, tz).astimezone(dt.timezone.utc).isoformat()


class WeeklyState:
    """JSON file: ``{account: {"week": <utc iso of week start>, "done_at": <iso>}}``."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def is_done(self, account: str, moment: dt.datetime, tz: dt.tzinfo) -> bool:
        return self._read().get(account, {}).get("week") == week_key(moment, tz)

    def mark_done(self, account: str, moment: dt.datetime, tz: dt.tzinfo) -> None:
        data = self._read()
        data[account] = {"week": week_key(moment, tz), "done_at": moment.isoformat()}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        temp.replace(self.path)

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}
