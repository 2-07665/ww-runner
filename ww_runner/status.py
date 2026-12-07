"""Read stamina and daily points for one account.

Order: the launcher API (works for CN and global, needs no setup beyond a
launcher login), then the Kuro BBS (Waves) API (CN only, needs saved credentials).
"""

from __future__ import annotations

import datetime as dt
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

from . import launcher
from .settings import Account

WAVES_URL = "https://api.kurobbs.com/gamer/widget/game3/getData"
WAVES_CN_SERVER_ID = "76402e5b20be2c39f095a152090afddc"
WAVES_USER_AGENT = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko)  KuroGameBox/2.9.0"
)


class StatusError(RuntimeError):
    """A source could not give a usable reading."""


@dataclass(frozen=True)
class Status:
    stamina: int
    backup: int
    daily_points: int | None
    region: str
    source: str  # "launcher" or "waves"
    fetched_at: dt.datetime
    full_at: dt.datetime | None = None


Reader = Callable[[Account], Status]


def read_launcher(account: Account, *, root: str | None = None, post: launcher.Post | None = None) -> Status:
    """Read through the game launcher's own API, using its cached login."""
    logins = launcher.find_logins(account.server, root)
    if account.cuid:
        logins = [login for login in logins if login.cuid == account.cuid]
    if not logins:
        raise StatusError(f"no launcher login cached for server {account.server!r}; open the launcher and log in once")
    try:
        roles = launcher.regions(logins[0], post)
        region = _pick_region(account, sorted(roles))
        role = launcher.read_role(logins[0], region, roles[region], post)
    except launcher.LoginExpired:
        raise StatusError("launcher login expired; open the launcher and log in once") from None
    return Status(
        stamina=role.stamina,
        backup=role.backup,
        daily_points=role.daily_points,
        region=region,
        source="launcher",
        fetched_at=_utc_now(),
        full_at=role.full_at,
    )


def _pick_region(account: Account, regions: list[str]) -> str:
    if account.region:
        if account.region not in regions:
            raise StatusError(f"region {account.region!r} not found; this login has: {', '.join(regions) or 'none'}")
        return account.region
    if len(regions) != 1:
        raise StatusError(f"this login has {len(regions)} regions ({', '.join(regions)}); set region in settings.toml")
    return regions[0]


def read_waves(account: Account, *, post: Callable[[str, dict, dict], dict] | None = None) -> Status:
    """Read through the Kuro BBS widget API (CN accounts with saved credentials)."""
    if account.waves is None:
        raise StatusError("no Waves API credentials in settings.toml")
    headers = {
        "source": "ios",
        "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
        "User-Agent": WAVES_USER_AGENT,
        "devCode": f"127.0.0.1, {WAVES_USER_AGENT}",
        "token": account.waves.token,
        "did": account.waves.did,
        "b-at": "",
    }
    form = {
        "type": "2",
        "sizeType": "1",
        "gameId": 3,
        "serverId": WAVES_CN_SERVER_ID,
        "roleId": account.waves.role_id,
    }
    return parse_waves((post or _post_form)(WAVES_URL, headers, form))


def parse_waves(response: dict) -> Status:
    ok = response.get("success") is True or response.get("code") in (0, 200)
    data = response.get("data")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            data = None
    if not ok or not isinstance(data, dict):
        raise StatusError(f"Waves API refused: {response.get('code')} {response.get('msg', '')}".strip())
    try:
        return Status(
            stamina=int(data["energyData"]["cur"]),
            backup=int(data["storeEnergyData"]["cur"]),
            daily_points=int(data["livenessData"]["cur"]),
            region="China",
            source="waves",
            fetched_at=_utc_now(),
        )
    except (KeyError, TypeError, ValueError):
        raise StatusError("Waves API answer has no stamina data") from None


def read_status(account: Account, readers: list[Reader] | None = None) -> tuple[Status, list[str]]:
    """Try each source in order. Returns the reading and notes on sources that failed."""
    notes: list[str] = []
    for reader in readers or [read_launcher, read_waves]:
        name = getattr(reader, "__name__", "reader").removeprefix("read_")
        try:
            return reader(account), notes
        except Exception as exc:  # any failure moves on to the next source
            notes.append(f"{name}: {exc}")
    raise StatusError("; ".join(notes))


def _post_form(url: str, headers: dict, form: dict) -> dict:
    request = urllib.request.Request(
        url, data=urllib.parse.urlencode(form).encode("utf-8"), headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, ValueError, TimeoutError) as exc:
        raise StatusError(f"Waves API unreachable: {exc}") from None


def _utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)
