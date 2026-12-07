"""Pure stamina maths: regeneration, overflow and the burn decision.

Rules of the game:
- Stamina regenerates 1 per 6 minutes up to 240.
- Once stamina is full, backup stamina grows 1 per 12 minutes up to 480.
- Anything after that is lost.

"Overflow" here means stamina that would spill past the 240 cap before the
next check, counting each backup point as the 2 stamina it replaced.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

CAP = 240
BACKUP_CAP = 480
REGEN_MINUTES = 6
BACKUP_REGEN_MINUTES = 12

FARM_TYPES = ("无音区", "凝素领域", "模拟领域")


@dataclass(frozen=True)
class Burn:
    should_run: bool
    amount: int  # stamina the farm task is expected to consume
    exact: bool  # False when the outcome needs a human look
    reason: str


def farm_index(which_to_farm: str) -> int:
    """0 = Tacet, 1 = Forgery, 2 = Simulation. Unknown text means Tacet."""
    text = which_to_farm.strip()
    return FARM_TYPES.index(text) if text in FARM_TYPES else 0


def burn_unit(which_to_farm: str) -> int:
    """Stamina cost of one run of the chosen farm."""
    return 60 if farm_index(which_to_farm) == 0 else 40


def predict(stamina: int, backup: int, minutes: int) -> tuple[int, int]:
    """Stamina and backup stamina after ``minutes`` of regeneration."""
    stamina = _clamp(stamina, CAP)
    backup = _clamp(backup, BACKUP_CAP)
    minutes = max(0, minutes)
    gained = min(CAP - stamina, minutes // REGEN_MINUTES)
    left = minutes - gained * REGEN_MINUTES
    backup_gained = min(BACKUP_CAP - backup, left // BACKUP_REGEN_MINUTES)
    return stamina + gained, backup + backup_gained


def overflow(stamina: int, backup: int, minutes: int) -> int:
    """Stamina that would pass the cap within ``minutes``."""
    stamina = _clamp(stamina, CAP)
    backup = _clamp(backup, BACKUP_CAP)
    after_full = max(0, minutes - (CAP - stamina) * REGEN_MINUTES)
    room = BACKUP_CAP - backup
    backup_gained = min(room, after_full // BACKUP_REGEN_MINUTES)
    # Minutes are only lost outright once the backup is full as well.
    lost_minutes = after_full - backup_gained * BACKUP_REGEN_MINUTES if backup_gained == room else 0
    return backup_gained * 2 + lost_minutes // REGEN_MINUTES


def decide_burn(stamina: int | None, backup: int | None, unit: int, minutes: int) -> Burn:
    """Decide whether to farm now so nothing overflows in the next ``minutes``."""
    if unit <= 0:
        raise ValueError("unit must be positive")
    if stamina is None:
        return Burn(False, 0, False, "无法读取体力，不执行任务")

    stamina = _clamp(stamina, CAP)
    backup = _clamp(backup or 0, BACKUP_CAP)
    future, future_backup = predict(stamina, backup, minutes)
    spill = overflow(stamina, backup, minutes)
    if spill <= 0:
        return Burn(False, 0, True, f"{minutes} 分钟后有 {future}+{future_backup} 体力，不会溢出")

    needed = round_up(spill, unit)
    available = stamina // unit * unit
    if available >= needed + unit:
        return Burn(True, available, False, f"{minutes} 分钟内会溢出 {spill} 体力，过量消耗 {available}")
    if available >= needed:
        return Burn(True, needed, True, f"{minutes} 分钟内会溢出 {spill} 体力，消耗 {needed}")
    if available == 0:
        return Burn(False, 0, False, f"{minutes} 分钟内会溢出 {spill} 体力，但当前可消耗不足一次任务")
    return Burn(True, available, False, f"{minutes} 分钟内会溢出 {spill} 体力，但当前仅可消耗 {available}")


def round_up(value: int, unit: int) -> int:
    return (value + unit - 1) // unit * unit


def minutes_until(time_of_day: dt.time, now: dt.datetime) -> int:
    """Minutes from ``now`` to the next ``time_of_day`` in the timezone of ``now``."""
    target = now.replace(hour=time_of_day.hour, minute=time_of_day.minute, second=0, microsecond=0)
    if target <= now:
        target += dt.timedelta(days=1)
    return int((target - now).total_seconds() // 60)


def _clamp(value: int, maximum: int) -> int:
    return max(0, min(int(value), maximum))
