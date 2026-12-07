"""Temporarily set a few keys in ok-ww's ``configs/*.json`` files.

Only the keys we own are changed. The original files are saved first and put
back afterwards, byte for byte. If a run is killed before it can restore, the
saved copies stay in the backup folder and the next run restores them first.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from .sheet import SheetConfig
from .stamina import farm_index

DAILY_FARMS = ("Tacet Suppression", "Forgery Challenge", "Simulation Challenge")
MATERIALS = {"共鸣者经验": "Resonator EXP", "武器经验": "Weapon EXP", "贝币": "Shell Credit"}
STAMINA_TASKS = ("TacetTask", "ForgeryTask", "SimulationTask")
MISSING = ".missing"  # marks a file that did not exist before the overlay

Changes = dict[str, dict[str, object]]  # file name -> {key: value}


def stamina_task(config: SheetConfig) -> str:
    return STAMINA_TASKS[farm_index(config.which_to_farm)]


def changes_for(mode: str, config: SheetConfig) -> Changes:
    """The keys each mode sets, taken from the Sheet."""
    material = MATERIALS.get(config.simulation_material.strip(), "Shell Credit")
    if mode == "weekly":
        return {}
    if mode == "stamina":
        task = stamina_task(config)
        keys = {
            "TacetTask": {"Which Tacet Suppression to Farm": config.tacet_serial},
            "ForgeryTask": {"Which Forgery Challenge to Farm": config.forgery_serial},
            "SimulationTask": {"Material Selection": material},
        }[task]
        return {f"{task}.json": keys}
    targets = []
    if config.farm_nightmare_purification:
        targets.append("Nightmare Purification")
    if config.farm_tacet_discord_nest:
        targets.append("Tacet Discord Nest")
    full_nightmare = config.run_nightmare and bool(targets)
    return {
        "DailyTask.json": {
            "Which to Farm": DAILY_FARMS[farm_index(config.which_to_farm)],
            "Which Tacet Suppression to Farm": config.tacet_serial,
            "Which Forgery Challenge to Farm": config.forgery_serial,
            "Material Selection": material,
            "Farm Nightmare Nest for Daily Echo": bool(targets),
            "Additional Tasks to Run After Daily Task": ["Auto Farm all Nightmare Nest"] if full_nightmare else [],
        },
        "NightmareNestTask.json": {"Which to Farm": targets},
    }


class ConfigOverlay:
    def __init__(self, configs_dir: Path, backup_dir: Path, changes: Changes) -> None:
        self.configs_dir = configs_dir
        self.backup_dir = backup_dir
        self.changes = changes

    def preview(self) -> list[str]:
        """One line per key, showing the current and the new value."""
        lines = []
        for name, keys in self.changes.items():
            current = _read_json(self.configs_dir / name)
            for key, value in keys.items():
                old = current.get(key, "<not set>")
                mark = "same" if old == value else "CHANGE"
                lines.append(f"{name}: {key} = {json.dumps(value, ensure_ascii=False)} "
                             f"(now {json.dumps(old, ensure_ascii=False)}, {mark})")
        return lines

    def __enter__(self) -> "ConfigOverlay":
        self.restore()  # finish the clean-up of a run that was killed
        if not self.changes:
            return self
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        for name in self.changes:  # save everything before changing anything
            source = self.configs_dir / name
            if source.exists():
                shutil.copy2(source, self.backup_dir / name)
            else:
                (self.backup_dir / (name + MISSING)).touch()
        for name, keys in self.changes.items():
            data = _read_json(self.configs_dir / name)
            data.update(keys)
            (self.configs_dir / name).write_text(
                json.dumps(data, ensure_ascii=False, indent=4), encoding="utf-8"
            )
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.restore()

    def restore(self) -> list[str]:
        """Put saved files back. Safe to call when there is nothing to restore."""
        restored = []
        if not self.backup_dir.is_dir():
            return restored
        for saved in sorted(self.backup_dir.iterdir()):
            if saved.name.endswith(MISSING):
                (self.configs_dir / saved.name.removesuffix(MISSING)).unlink(missing_ok=True)
                saved.unlink()
            else:
                shutil.move(str(saved), str(self.configs_dir / saved.name))
            restored.append(saved.name.removesuffix(MISSING))
        self.backup_dir.rmdir()
        return restored


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}
