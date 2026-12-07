"""The log file AUTO-MAS tails, and the one final line it judges the run by.

Contract: every run ends with exactly one line that contains either
``WWRUN_SUCCESS`` or ``WWRUN_FAILURE <reason>``. No other line contains those
words. AUTO-MAS is set to match them as its success and error keywords.
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
from typing import Callable

SUCCESS = "WWRUN_SUCCESS"
FAILURE = "WWRUN_FAILURE"
TIME_FORMAT = "%Y-%m-%d %H:%M:%S.%f"  # 26 characters; set the same in AUTO-MAS
MAX_BYTES = 2_000_000


class RunLog:
    def __init__(self, path: Path | None, *, echo: bool = True,
                 clock: Callable[[], dt.datetime] = dt.datetime.now) -> None:
        self.path = path
        self.echo = echo
        self.clock = clock
        self.finished = False
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > MAX_BYTES:
                path.replace(path.with_suffix(path.suffix + ".old"))

    def line(self, text: str) -> None:
        """Write one ordinary line. It can never look like a final line."""
        self._write(" ".join(str(text).split()).replace("WWRUN_", "WWRUN-"))

    def finish(self, ok: bool, reason: str = "") -> int:
        """Write the final line once and return the process exit code."""
        if self.finished:
            raise RuntimeError("the final line was already written")
        self.finished = True
        reason = " ".join(str(reason).split()).replace("WWRUN_", "WWRUN-")
        self._write(f"{SUCCESS} {reason}".rstrip() if ok else f"{FAILURE} {reason or 'unknown error'}")
        return 0 if ok else 1

    def _write(self, text: str) -> None:
        entry = f"{self.clock().strftime(TIME_FORMAT)} {text}"
        if self.path is not None:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(entry + "\n")
        if self.echo:
            print(entry, file=sys.stdout, flush=True)
