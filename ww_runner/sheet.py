"""Google Sheet: read an account's Config tab, clear skip-once flags, add result rows.

The Config tab is a grid of label/value pairs in adjacent columns (A/B, C/D,
...). Labels are the Chinese names below. Missing labels use the defaults.
All results go to one tab, newest row on top, under the header ``RUNS_HEADER``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

TRUE_VALUES = {"true", "1", "yes", "y", "是", "on"}
FALSE_VALUES = {"false", "0", "no", "n", "否", "off"}


class SheetError(RuntimeError):
    """The Sheet could not be opened, read, parsed or written."""


@dataclass
class SheetConfig:
    run_daily: bool = True
    skip_daily_once: bool = False
    run_stamina: bool = True
    skip_stamina_once: bool = False
    which_to_farm: str = "无音区"
    tacet_serial: int = 1
    forgery_serial: int = 1
    simulation_material: str = "贝币"
    run_nightmare: bool = False
    farm_tacet_discord_nest: bool = True
    farm_nightmare_purification: bool = True


# Sheet label -> SheetConfig field. The field's default decides the value type.
LABELS = {
    "日常任务": "run_daily",
    "日常跳过一次": "skip_daily_once",
    "体力任务": "run_stamina",
    "体力跳过一次": "skip_stamina_once",
    "刷什么": "which_to_farm",
    "无音区序号": "tacet_serial",
    "凝素领域序号": "forgery_serial",
    "模拟领域设置": "simulation_material",
    "刷声骸": "run_nightmare",
    "残象聚落": "farm_tacet_discord_nest",
    "梦魇祓除": "farm_nightmare_purification",
}
# Known labels that are notes for the reader. Unknown labels are never an error either.
IGNORED_LABELS = {
    "无音区设置", "无音区套装1", "无音区套装2",
    "凝素领域设置", "凝素领域武器类型", "凝素领域版本",
}
SKIP_ONCE_LABELS = {"daily": "日常跳过一次", "stamina": "体力跳过一次"}
RUNS_HEADER = ["时间", "账号", "任务", "结果", "用时(分)", "体力", "后备", "日常点数", "说明"]


@dataclass(frozen=True)
class Cell:
    value: str
    row: int
    column: int  # column of the value, 1-based

    @property
    def a1(self) -> str:
        letters, column = "", self.column
        while column:
            column, remainder = divmod(column - 1, 26)
            letters = chr(65 + remainder) + letters
        return f"{letters}{self.row}"


def parse_cells(rows: list[list[Any]]) -> dict[str, Cell]:
    """Map every non-empty label to the cell on its right."""
    cells: dict[str, Cell] = {}
    for row_number, row in enumerate(rows, start=1):
        for index in range(0, len(row), 2):
            label = _text(row[index])
            if not label:
                continue
            if label in cells:
                raise SheetError(f"Config 表有重复的标签: {label}")
            value = _text(row[index + 1]) if index + 1 < len(row) else ""
            cells[label] = Cell(value, row_number, index + 2)
    return cells


def parse_config(rows: list[list[Any]]) -> SheetConfig:
    cells = parse_cells(rows)
    config = SheetConfig()
    kinds = {f.name: type(getattr(config, f.name)) for f in fields(SheetConfig)}
    for label, name in LABELS.items():
        raw = cells[label].value if label in cells else ""
        if raw == "":
            continue
        try:
            if kinds[name] is bool:
                value: Any = parse_bool(raw)
            elif kinds[name] is int:
                value = int(raw)
            else:
                value = raw
        except ValueError:
            raise SheetError(f"Config 表 {label} 的值无效: {raw!r}") from None
        setattr(config, name, value)
    return config


def unknown_labels(rows: list[list[Any]]) -> list[str]:
    return sorted(set(parse_cells(rows)) - set(LABELS) - IGNORED_LABELS)


def parse_bool(raw: str) -> bool:
    text = raw.strip().lower()
    if text in TRUE_VALUES:
        return True
    if text in FALSE_VALUES:
        return False
    raise ValueError(raw)


def protect_row(values: list[Any]) -> list[str]:
    """Stop Sheets from reading log text as a formula; keep plain numbers."""
    row = []
    for value in values:
        text = "" if value is None else str(value)
        stripped = text.strip()
        if stripped.startswith(("=", "+", "-", "@")) and not re.fullmatch(r"[+-]?\d+(\.\d+)?", stripped):
            text = "'" + text
        row.append(text)
    return row


class SheetStore:
    """Thin wrapper over one spreadsheet. ``spreadsheet`` can be a fake in tests."""

    def __init__(self, spreadsheet: Any) -> None:
        self.spreadsheet = spreadsheet

    @classmethod
    def open(cls, sheet_id: str, key_file: Path | None) -> "SheetStore":
        if not sheet_id or key_file is None:
            raise SheetError("settings.toml: [sheet] id and service_account_file are required")
        if not key_file.is_file():
            raise SheetError(f"service account key file not found: {key_file}")
        try:
            import gspread
        except ImportError:
            raise SheetError("gspread is not installed: pip install gspread google-auth") from None
        try:
            return cls(gspread.service_account(filename=str(key_file)).open_by_key(sheet_id))
        except Exception as exc:
            raise SheetError(f"cannot open the spreadsheet: {type(exc).__name__}: {exc}") from exc

    def rows(self, tab: str) -> list[list[Any]]:
        return self._tab(tab).get_all_values()

    def read_config(self, tab: str) -> SheetConfig:
        return parse_config(self.rows(tab))

    def clear_skip_once(self, tab: str, mode: str) -> None:
        label = SKIP_ONCE_LABELS[mode]
        cells = parse_cells(self.rows(tab))
        if label not in cells:
            raise SheetError(f"Config 表没有标签: {label}")
        self._tab(tab).update([["FALSE"]], cells[label].a1, value_input_option="USER_ENTERED")

    def add_run(self, tab: str, values: list[Any]) -> None:
        """Put a result row on top, under the header. An empty tab gets the header first."""
        sheet = self._tab(tab)
        if not any(cell for row in sheet.get_all_values() for cell in row):
            sheet.update([RUNS_HEADER], "A1", value_input_option="USER_ENTERED")
        sheet.insert_row(protect_row(values), index=2, value_input_option="USER_ENTERED")

    def _tab(self, tab: str) -> Any:
        try:
            return self.spreadsheet.worksheet(tab)
        except Exception as exc:
            raise SheetError(f"cannot open worksheet {tab!r}: {type(exc).__name__}: {exc}") from exc


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()
