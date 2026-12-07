"""Game windows: the start-up "网络异常 / 重试" box and the real game window.

On a poor connection the game shows a small box (网络异常，请检查后重试! with
退出游戏 and 重试) instead of its window. ok-ww does not handle it. We click 重试
ourselves, with plain Win32 calls and no OCR: the box is recognised by its owner
(a program inside this account's game folder), its small size and its shape,
and 重试 sits at a fixed place inside it.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

CLIENT = "client-win64-shipping.exe"
GAME_WINDOW_CLASS = "UnrealWindow"
RETRY_AT = (0.71, 0.73)  # 重试, as a fraction of the box's width and height (退出游戏 is at 0.28)
BOX_SHAPE = (1.95, 2.3)  # width / height of the box is about 2.1; a 16:9 game window is 1.78
BOX_MAX_SCREEN_SHARE = (0.6, 0.5)
GAME_MIN_SIZE = (800, 450)


@dataclass(frozen=True)
class Window:
    hwnd: int
    path: str  # full path of the program that owns the window
    cls: str
    title: str
    width: int
    height: int

    def describe(self) -> str:
        return f"{PureWindowsPath(self.path).name} class={self.cls} title={self.title!r} {self.width}x{self.height}"


def _in_install(window: Window, install: Path) -> bool:
    return bool(window.path) and PureWindowsPath(install) in PureWindowsPath(window.path).parents


def find_retry_box(windows: list[Window], screen: tuple[int, int], install: Path) -> Window | None:
    """The network-error box of this install, or None. Never a normal game window."""
    for window in windows:
        if not _in_install(window, install) or window.width < 300 or window.height < 120:
            continue
        small = (window.width <= screen[0] * BOX_MAX_SCREEN_SHARE[0]
                 and window.height <= screen[1] * BOX_MAX_SCREEN_SHARE[1])
        if small and BOX_SHAPE[0] <= window.width / window.height <= BOX_SHAPE[1]:
            return window
    return None


def find_game_window(windows: list[Window], screen: tuple[int, int], install: Path) -> Window | None:
    """The real game window of this install: what ok-ww will attach to."""
    for window in windows:
        if (_in_install(window, install) and PureWindowsPath(window.path).name.lower() == CLIENT
                and window.cls == GAME_WINDOW_CLASS and window.width >= GAME_MIN_SIZE[0]
                and window.height >= GAME_MIN_SIZE[1] and find_retry_box([window], screen, install) is None):
            return window
    return None


def retry_point(window: Window) -> tuple[int, int]:
    """Where 重试 is, in the box's own coordinates."""
    return round(window.width * RETRY_AT[0]), round(window.height * RETRY_AT[1])


class StartWatcher:
    """Watches the game start. ``poll`` returns (state, log line or None).

    States: "waiting", "ready" (the game window has been there for ``settle`` seconds),
    "failed" (the box is still there after ``limit`` clicks).
    """

    def __init__(self, install: Path, list_windows=None, click=None, wait: float = 8, settle: float = 5,
                 limit: int = 3) -> None:
        self.install = install
        self.list_windows = list_windows or visible_windows
        self.click = click or post_click
        self.wait, self.settle, self.limit = wait, settle, limit
        self.box_seen: tuple[int, float] | None = None  # (hwnd, since)
        self.game_since: float | None = None
        self.game: Window | None = None
        self.clicks = 0

    def poll(self, now: float) -> tuple[str, str | None]:
        try:
            windows, screen = self.list_windows()
        except OSError as exc:
            return "waiting", f"could not list windows: {exc}"
        self.game = find_game_window(windows, screen, self.install)
        if self.game is not None:
            self.box_seen = None
            self.game_since = now if self.game_since is None else self.game_since
            return ("ready" if now - self.game_since >= self.settle else "waiting"), None
        self.game_since = None
        box = find_retry_box(windows, screen, self.install)
        if box is None:
            self.box_seen = None
            return "waiting", None
        if self.box_seen is None or self.box_seen[0] != box.hwnd:
            self.box_seen = (box.hwnd, now)
            return "waiting", f"network-error box on screen ({box.describe()})"
        if now - self.box_seen[1] < self.wait:
            return "waiting", None
        if self.clicks >= self.limit:
            return "failed", f"网络异常: the box is still there after {self.limit} clicks on 重试"
        self.click(box, retry_point(box))
        self.clicks += 1
        self.box_seen = (box.hwnd, now)  # the same box must stay for another wait before the next click
        return "waiting", f"clicked 重试 in the network-error box ({self.clicks} of {self.limit})"


def visible_windows() -> tuple[list[Window], tuple[int, int]]:
    """Visible top-level windows (client-area size) with their owner, and the screen size."""
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    try:
        user32.SetProcessDPIAware()  # real pixels for both windows and screen
    except OSError:
        pass
    found: list[Window] = []

    def owner_path(pid: int) -> str:
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ""
        try:
            buffer, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            return buffer.value if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)) else ""
        finally:
            kernel32.CloseHandle(handle)

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            rect, pid = wintypes.RECT(), wintypes.DWORD()
            user32.GetClientRect(hwnd, ctypes.byref(rect))
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            cls, title = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls, 256)
            user32.GetWindowTextW(hwnd, title, 256)
            if rect.right > 0 and rect.bottom > 0:
                found.append(Window(int(hwnd), owner_path(pid.value), cls.value, title.value, rect.right, rect.bottom))
        return True

    user32.EnumWindows(each, 0)
    return found, (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))


def post_click(window: Window, point: tuple[int, int]) -> None:
    """A left click sent to that window only. The mouse pointer does not move."""
    user32 = ctypes.windll.user32
    coords = (point[1] << 16) | (point[0] & 0xFFFF)
    user32.PostMessageW(window.hwnd, 0x0201, 0x0001, coords)  # WM_LBUTTONDOWN, MK_LBUTTON
    user32.PostMessageW(window.hwnd, 0x0202, 0, coords)  # WM_LBUTTONUP


def bring_to_front(window: Window) -> None:
    user32 = ctypes.windll.user32
    if user32.IsIconic(window.hwnd):
        user32.ShowWindow(window.hwnd, 9)  # SW_RESTORE
    user32.keybd_event(0x12, 0, 0, 0)  # a tap on Alt: Windows then lets a background program change the front window
    user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(window.hwnd)


def describe_windows(install: Path) -> list[str]:
    """For the log when a start fails: what this game install had on screen."""
    try:
        windows, screen = visible_windows()
    except OSError as exc:
        return [f"could not list windows: {exc}"]
    lines = [window.describe() for window in windows if _in_install(window, install)]
    return [f"screen {screen[0]}x{screen[1]}", *(lines or ["no visible window from this game install"])]
