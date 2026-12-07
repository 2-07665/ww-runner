import json
import unittest
from pathlib import Path

from ww_runner.sheet import RUNS_HEADER, SheetError, SheetStore, parse_cells, parse_config, protect_row, unknown_labels

FIXTURES = Path(__file__).parent / "fixtures"


def rows(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeTab:
    def __init__(self, values):
        self.values = values
        self.updates = []
        self.inserted = []

    def get_all_values(self):
        return self.values

    def update(self, values, range_name, **kwargs):
        self.updates.append((values, range_name))

    def insert_row(self, values, index, **kwargs):
        self.inserted.append((index, values))


class FakeSpreadsheet:
    def __init__(self, tabs):
        self.tabs = tabs

    def worksheet(self, title):
        return self.tabs[title]


class ConfigParsingTests(unittest.TestCase):
    """Fixtures are copies of the real Config tabs (settings only, no secrets)."""

    def test_cn_layout(self):
        config = parse_config(rows("config_cn.json"))
        self.assertTrue(config.run_daily)
        self.assertFalse(config.skip_daily_once)
        self.assertEqual(config.which_to_farm, "无音区")
        self.assertEqual(config.tacet_serial, 2)
        self.assertEqual(config.forgery_serial, 1)
        self.assertEqual(config.simulation_material, "贝币")
        self.assertTrue(config.run_nightmare)
        self.assertTrue(config.farm_tacet_discord_nest)
        self.assertFalse(config.farm_nightmare_purification)

    def test_us_layout(self):
        self.assertEqual(parse_config(rows("config_us.json")).tacet_serial, 5)

    def test_real_sheets_have_no_unknown_labels(self):
        self.assertEqual(unknown_labels(rows("config_cn.json")), [])
        self.assertEqual(unknown_labels(rows("config_us.json")), [])

    def test_cell_addresses(self):
        cells = parse_cells(rows("config_cn.json"))
        self.assertEqual(cells["日常跳过一次"].a1, "B2")
        self.assertEqual(cells["体力跳过一次"].a1, "D2")

    def test_blank_and_missing_values_use_defaults(self):
        config = parse_config([["日常任务", "", "刷什么"], ["", "ignored"]])
        self.assertTrue(config.run_daily)
        self.assertEqual(config.which_to_farm, "无音区")

    def test_errors(self):
        with self.assertRaises(SheetError):
            parse_config([["日常任务", "maybe"]])
        with self.assertRaises(SheetError):
            parse_config([["无音区序号", "two"]])
        with self.assertRaises(SheetError):
            parse_cells([["日常任务", "TRUE"], ["日常任务", "FALSE"]])


class StoreTests(unittest.TestCase):
    def test_clear_skip_once_writes_false_beside_the_label(self):
        tab = FakeTab(rows("config_cn.json"))
        SheetStore(FakeSpreadsheet({"Config": tab})).clear_skip_once("Config", "stamina")
        self.assertEqual(tab.updates, [([["FALSE"]], "D2")])

    def test_a_run_goes_on_top_and_formula_like_text_is_protected(self):
        tab = FakeTab([RUNS_HEADER, ["an older row"]])
        SheetStore(FakeSpreadsheet({"Runs": tab})).add_run("Runs", ["=1+1", "-5", 60, None, "- note"])
        self.assertEqual(tab.inserted, [(2, ["'=1+1", "-5", "60", "", "'- note"])])
        self.assertEqual(tab.updates, [])  # the header is already there
        self.assertEqual(protect_row(["+3.5", "@x"]), ["+3.5", "'@x"])

    def test_an_empty_tab_gets_the_header_first(self):
        tab = FakeTab([["", ""]])
        SheetStore(FakeSpreadsheet({"Runs": tab})).add_run("Runs", ["x"])
        self.assertEqual(tab.updates, [([RUNS_HEADER], "A1")])
        self.assertEqual(tab.inserted, [(2, ["x"])])

    def test_missing_tab(self):
        with self.assertRaises(SheetError):
            SheetStore(FakeSpreadsheet({})).rows("Config")


if __name__ == "__main__":
    unittest.main()
