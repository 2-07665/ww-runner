"""Tell a busy game from a frozen one, so AUTO-MAS's silence timeout can work.

While we wait, we write a log line only when the game process exists, answers
Windows, and has used CPU since the last check. Shader compilation keeps
writing lines; a frozen or idle game goes quiet and AUTO-MAS times the run out.
"""

from __future__ import annotations

import csv
import io
import subprocess
from dataclasses import dataclass
from typing import Callable

GAME_CLIENT = "Client-Win64-Shipping.exe"
NOT_RESPONDING = ("not responding", "未响应", "没有响应")


@dataclass(frozen=True)
class Sample:
    alive: bool
    cpu_seconds: int = 0
    responding: bool = True


def sample_game(image: str = GAME_CLIENT) -> Sample:
    """CPU time and status of the game client, from Windows ``tasklist``."""
    try:
        output = subprocess.run(
            ["tasklist", "/V", "/FO", "CSV", "/NH", "/FI", f"IMAGENAME eq {image}"],
            capture_output=True, text=True, encoding="oem", errors="replace", timeout=30,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return Sample(alive=False)
    return parse_tasklist(output, image)


def parse_tasklist(output: str, image: str = GAME_CLIENT) -> Sample:
    cpu, responding, alive = 0, True, False
    for row in csv.reader(io.StringIO(output)):
        if len(row) < 8 or row[0].lower() != image.lower():
            continue
        alive = True
        responding = responding and row[5].strip().lower() not in NOT_RESPONDING
        parts = row[7].split(":")
        if len(parts) == 3 and all(part.isdigit() for part in parts):
            cpu += int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    return Sample(alive, cpu, responding)


class Progress:
    def __init__(self, sample: Callable[[], Sample] = sample_game, interval: float = 60) -> None:
        self.sample = sample
        self.interval = interval
        self.next_check = 0.0
        self.last_cpu: int | None = None

    def poll(self, now: float) -> str | None:
        """A log line if the game did real work since the last check, else None."""
        if now < self.next_check:
            return None
        self.next_check = now + self.interval
        current = self.sample()
        if not current.alive:
            self.last_cpu = None
            return None
        previous, self.last_cpu = self.last_cpu, current.cpu_seconds
        if previous is None or not current.responding or current.cpu_seconds <= previous:
            return None
        return f"game is working (CPU time +{current.cpu_seconds - previous}s)"
