"""``check``: verify the whole setup, live and read-only. Prints one line per item."""

from __future__ import annotations

import ctypes
import sys
import unicodedata
from pathlib import Path
from typing import Iterator

from . import sheet as sheet_mod
from .okww import okww_python
from .settings import Settings
from .status import read_status

OK, WARN, FAIL = "OK  ", "WARN", "FAIL"
Line = tuple[str, str, str]  # level, item, detail


def run_checks(settings: Settings) -> Iterator[Line]:
    yield _python()
    yield from _okww(settings)
    yield _hdr()
    for account in settings.accounts.values():
        prefix = f"[{account.name}]"
        if account.game_exe is None:
            yield FAIL, f"{prefix} game", "game_exe is not set"
        elif account.game_exe.is_file():
            yield OK, f"{prefix} game", f"{account.game_exe} ({account.quality})"
        else:
            yield FAIL, f"{prefix} game", f"file not found: {account.game_exe}"
        try:
            status, notes = read_status(account)
            points = "?" if status.daily_points is None else status.daily_points
            detail = f"stamina {status.stamina}+{status.backup}, daily points {points}, via {status.source} ({status.region})"
            yield (WARN if notes else OK), f"{prefix} stamina", detail + "".join(f"; {n}" for n in notes)
        except Exception as exc:
            yield FAIL, f"{prefix} stamina", str(exc)
    yield from _sheet(settings)


def _python() -> Line:
    version = ".".join(map(str, sys.version_info[:3]))
    return (OK if sys.version_info >= (3, 11) else FAIL), "python", f"{version} at {sys.executable}"


def _okww(settings: Settings) -> Iterator[Line]:
    root = settings.okww_path
    if not (root / "main.py").is_file():
        yield FAIL, "ok-ww", f"main.py not found in {root}"
        return
    yield OK, "ok-ww", str(root)
    python = Path(okww_python(root, settings.okww_python))
    if not python.is_file():
        yield FAIL, "ok-ww python", f"file not found: {python}"
    elif python == Path(sys.executable):
        yield OK, "ok-ww python", f"{python} (the same Python as ww-runner)"
    else:
        yield OK, "ok-ww python", str(python)
    missing = [n for n in ("DailyTask.json", "TacetTask.json", "Basic Options.json") if not (root / "configs" / n).is_file()]
    if missing:
        yield WARN, "ok-ww configs", f"missing {', '.join(missing)}; open ok-ww once and save its settings"
    else:
        yield OK, "ok-ww configs", str(root / "configs")


def _sheet(settings: Settings) -> Iterator[Line]:
    try:
        store = sheet_mod.SheetStore.open(settings.sheet_id, settings.service_account_file)
    except Exception as exc:
        yield FAIL, "sheet", str(exc)
        return
    yield OK, "sheet", "spreadsheet opened"
    for account in settings.accounts.values():
        prefix = f"[{account.name}]"
        try:
            rows = store.rows(account.config_sheet)
            config = sheet_mod.parse_config(rows)
        except Exception as exc:
            yield FAIL, f"{prefix} sheet {account.config_sheet}", str(exc)
            continue
        found = set(sheet_mod.parse_cells(rows))
        absent = [label for label in sheet_mod.LABELS if label not in found]
        unknown = sheet_mod.unknown_labels(rows)
        detail = f"daily={config.run_daily} stamina={config.run_stamina} farm={config.which_to_farm}"
        if absent:
            detail += f"; using defaults for: {', '.join(absent)}"
        if unknown:
            detail += f"; unknown labels ignored: {', '.join(unknown)}"
        yield (WARN if absent or unknown else OK), f"{prefix} sheet {account.config_sheet}", detail
    try:
        rows = store.rows(settings.runs_tab)
    except Exception as exc:
        yield FAIL, f"sheet {settings.runs_tab}", f"{exc}. Create this tab; ww-runner does not create tabs"
        return
    if not any(cell for row in rows for cell in row):
        yield OK, f"sheet {settings.runs_tab}", "empty; the header is written with the first row"
    elif [_plain(cell) for cell in rows[0][:len(sheet_mod.RUNS_HEADER)]] != sheet_mod.RUNS_HEADER:
        yield WARN, f"sheet {settings.runs_tab}", "row 1 is not the expected header: " + " | ".join(sheet_mod.RUNS_HEADER)
    else:
        yield OK, f"sheet {settings.runs_tab}", f"{len(rows) - 1} rows"


def _plain(cell: object) -> str:
    """Header text as typed, with full-width brackets and the like made plain."""
    return unicodedata.normalize("NFKC", str(cell)).strip()


def _hdr() -> Line:
    state = windows_hdr_enabled()
    if state is None:
        return WARN, "windows hdr", "could not be detected"
    if state:
        return FAIL, "windows hdr", "HDR is on; ok-ww reads wrong colors with HDR. Turn it off in Windows display settings"
    return OK, "windows hdr", "off"


def windows_hdr_enabled() -> bool | None:
    """True if any active display has HDR ("advanced color") on. None if unknown."""
    if sys.platform != "win32":
        return None
    try:
        user32 = ctypes.windll.user32
        only_active = 2
        path_count, mode_count = ctypes.c_uint32(), ctypes.c_uint32()
        if user32.GetDisplayConfigBufferSizes(only_active, ctypes.byref(path_count), ctypes.byref(mode_count)):
            return None
        paths = (ctypes.c_ubyte * (72 * path_count.value))()  # DISPLAYCONFIG_PATH_INFO is 72 bytes
        modes = (ctypes.c_ubyte * (64 * mode_count.value))()  # DISPLAYCONFIG_MODE_INFO is 64 bytes
        if user32.QueryDisplayConfig(only_active, ctypes.byref(path_count), paths, ctypes.byref(mode_count), modes, None):
            return None

        class ColorInfo(ctypes.Structure):  # DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO
            _fields_ = [
                ("type", ctypes.c_uint32), ("size", ctypes.c_uint32),
                ("adapter", ctypes.c_ubyte * 8), ("id", ctypes.c_uint32),
                ("value", ctypes.c_uint32), ("encoding", ctypes.c_uint32), ("bits", ctypes.c_uint32),
            ]

        raw = bytes(paths)
        enabled = False
        for index in range(path_count.value):
            target = raw[index * 72 + 20: index * 72 + 32]  # targetInfo: adapter LUID + id
            info = ColorInfo(type=9, size=ctypes.sizeof(ColorInfo))
            info.adapter = (ctypes.c_ubyte * 8)(*target[:8])
            info.id = int.from_bytes(target[8:12], "little")
            if user32.DisplayConfigGetDeviceInfo(ctypes.byref(info)):
                return None
            enabled = enabled or bool(info.value & 0x2)  # bit 1: advancedColorEnabled
        return enabled
    except Exception:
        return None
