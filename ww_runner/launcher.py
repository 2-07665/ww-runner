"""The game launcher's own API: roles, stamina and daily points of the logged-in account.

The launcher keeps its login in ``%APPDATA%\\KR_<game id>\\<package>\\KRSDKUserLauncherCache.json``:
a list of entries with ``cuid`` and ``oauthCode``. Each character of ``oauthCode`` is XOR-ed with 5.

Two calls, both POST with a JSON body, the same on the CN and the global host:

    /game/queryPlayerInfo  {"oauthCode"}                        -> data: {region: "<json with roleId>"}
    /game/queryRole        {"oauthCode", "region", "playerId"}  -> data: {region: "<json with Base>"}

Answer code 0 is success. 1005 means "ask again in a moment". 1001 means the login has expired.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

# server -> (game id in the cache folder name, API host)
SERVERS = {
    "cn": ("G152", "https://pc-launcher-sdk-api.kurogame.com"),
    "global": ("G153", "https://pc-launcher-sdk-api.kurogame.net"),
}
CACHE_FILE = "KRSDKUserLauncherCache.json"
RETRY_CODE, EXPIRED_CODE = 1005, 1001
RETRIES, RETRY_DELAY = 6, 1.2

Post = Callable[[str, dict], dict]  # (url, body) -> decoded answer


class LauncherError(RuntimeError):
    """The API gave no usable answer."""


class LoginExpired(LauncherError):
    """The cached login is no longer valid. Opening the launcher once renews it."""


@dataclass(frozen=True)
class Login:
    server: str
    cuid: str
    oauth_code: str


@dataclass(frozen=True)
class Role:
    region: str
    stamina: int
    backup: int
    daily_points: int
    full_at: dt.datetime | None  # when stamina will be full


def find_logins(server: str | None = None, root: str | os.PathLike | None = None) -> list[Login]:
    """Cached launcher logins, newest cache file first. ``server`` limits the search to one launcher."""
    base = Path(root) if root else Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    found: list[tuple[float, Login]] = []
    for name in [server] if server else list(SERVERS):
        for path in base.glob(f"KR_{SERVERS[name][0]}/*/{CACHE_FILE}"):
            try:
                entries = json.loads(path.read_text(encoding="utf-8-sig"))
                modified = path.stat().st_mtime
            except (OSError, ValueError):
                continue
            for entry in entries if isinstance(entries, list) else []:
                if isinstance(entry, dict) and entry.get("oauthCode"):
                    code = "".join(chr(ord(char) ^ 5) for char in str(entry["oauthCode"]))
                    found.append((modified, Login(name, str(entry.get("cuid") or ""), code)))
    found.sort(key=lambda item: item[0], reverse=True)
    return [login for _, login in found]


def regions(login: Login, post: Post | None = None) -> dict[str, str]:
    """The roles of this login: region -> role id."""
    data = _call(login, "/game/queryPlayerInfo", {}, post)
    roles = {region: str(_inner(data, region).get("roleId") or "") for region in data}
    return {region: role_id for region, role_id in roles.items() if role_id}


def read_role(login: Login, region: str, role_id: str, post: Post | None = None) -> Role:
    data = _call(login, "/game/queryRole", {"region": region, "playerId": role_id}, post)
    base = _inner(data, region).get("Base") or {}
    if not base:
        raise LauncherError(f"no role data for region {region}")
    full_at = base.get("EnergyRecoverTime")
    return Role(
        region=region,
        stamina=int(base.get("Energy") or 0),
        backup=int(base.get("StoreEnergy") or 0),
        daily_points=int(base.get("Liveness") or 0),
        full_at=dt.datetime.fromtimestamp(full_at / 1000, tz=dt.timezone.utc) if full_at else None,
    )


def _call(login: Login, path: str, body: dict, post: Post | None, sleep: Callable[[float], None] = time.sleep) -> dict:
    """One API call, asked again while the server says "retrying". Returns the ``data`` object."""
    url = SERVERS[login.server][1] + path
    for attempt in range(RETRIES + 1):
        answer = (post or _post)(url, {"oauthCode": login.oauth_code, **body})
        code = answer.get("code")
        if code == 0:
            return answer.get("data") or {}
        if code == EXPIRED_CODE:
            raise LoginExpired(f"{path}: login expired")
        if code != RETRY_CODE:
            raise LauncherError(f"{path} failed: {code} {answer.get('message', '')}".strip())
        if attempt < RETRIES and post is None:
            sleep(RETRY_DELAY)
    raise LauncherError(f"{path}: the server kept answering 'retrying'")


def _inner(data: dict, region: str) -> dict:
    """The API puts a JSON string inside the JSON answer."""
    value = data.get(region)
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def _post(url: str, body: dict) -> dict:
    request = urllib.request.Request(
        f"{url}?_t={int(time.time())}", data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "KuroLauncher/3.1.0.1"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:  # the server may still send its JSON answer
            return json.loads(exc.read().decode("utf-8", "replace"))
        except ValueError:
            raise LauncherError(f"HTTP {exc.code} from the launcher API") from None
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise LauncherError(f"launcher API unreachable: {exc}") from None
