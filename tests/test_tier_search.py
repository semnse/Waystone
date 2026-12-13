"""Bilingual catalogue searches in off-screen widgets with a temporary session."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

import affix_language as lang
import affix_match
import preferences
import tier_view
import visual_check

BOOTS = "Lizardscale Boots"
STAFFS = ("Barrier Quarterstaff", "Warding Quarterstaff")
RU_STAFF = "Барьерный боевой посох"
HIDDEN = Qt.WidgetAttribute.WA_DontShowOnScreen


def demo_index():
    def make(code, label, text, kind, group, level, slot="boots"):
        return {
            "id": code,
            "affix": label,
            "lines": [text],
            "level": level,
            "type": kind,
            "group": group,
            "pool": "item",
            "weightKey": [slot, "default"],
            "weightVal": [1, 0],
        }

    return affix_match.Index(
        {
            "bases": {BOOTS: ["boots"], STAFFS[0]: ["first"], STAFFS[1]: ["second"]},
            "mods": [
                make("Life1", "Robust", "+(80-99) to maximum Life", "Prefix", "life", 38),
                make("Life2", "Rotund", "+(100-119) to maximum Life", "Prefix", "life", 46),
                make("Move", "Stallion's", "20% increased Movement Speed", "Prefix", "movement", 33),
                make(
                    "Shock", "of the Squall", "+(11-15)% to Lightning Resistance", "Suffix", "lightning", 13
                ),
                make("Cold", "of the Seal", "+(6-10)% to Cold Resistance", "Suffix", "cold", 1),
                make(
                    "Other",
                    "Other",
                    "Your speed is unaffected by Slows while Sprinting",
                    "Suffix",
                    "other",
                    1,
                ),
                make("First", "First", "+10 to maximum Life", "Prefix", "life", 1, "first"),
                make("Second", "Second", "+20 to maximum Life", "Prefix", "life", 1, "second"),
            ],
        }
    )


class TierSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["hidden-library-test"])
        assert isinstance(cls.app, QApplication)
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(visual_check.QSS)

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        log = root / "demo.txt"
        log.touch()
        self.enterContext(patch("tracking.discover_log", side_effect=AssertionError("Game log discovery")))
        self.enterContext(patch.object(QApplication, "clipboard", side_effect=AssertionError("Clipboard")))
        self.enterContext(patch("mod_source.download_catalog", side_effect=AssertionError("Network")))
        self.window = self.enterContext(visual_check.hidden(root / "local", root / "planner", log))
        self.assertTrue(self.window.testAttribute(HIDDEN))
        self.assertTrue(self.window.overlay.testAttribute(HIDDEN))

    def library(self, index=None):
        if index is None:
            index = demo_index()
            self.enterContext(
                patch.object(
                    lang, "display_base", side_effect=lambda name: RU_STAFF if name in STAFFS else name
                )
            )
        lib = tier_view.Library(index, True)
        lib.setAttribute(HIDDEN)
        lib.resize(925, 635)
        lib.show()
        visual_check.settle()
        self.assertTrue(lib.testAttribute(HIDDEN))
        self.addCleanup(lib.deleteLater)
        self.addCleanup(lib.close)
        return lib

    @staticmethod
    def search(lib, text):
        lib.search.setText(text)
        lib.filter()
        return [m["id"] for m in lib.showing]

    def test_common_names_and_inflections_find_the_same_mod(self):
        lib = self.library()
        lib.jump(BOOTS, None, 38)
        groups = {
            "Life1": ("жизнь", "жизни", "к максимуму жизни", "ЗДОРОВЬЕ", "Life", "Robust", "ХП"),
            "Move": (
                preferences.OPTIONS["move_speed"],
                "скорость передвижения",
                "скорости перемещения",
                "movement speed",
            ),
            "Shock": (
                "сопротивление молнии",
                "молния",
                "резист молнии",
                "СОПР.  МОЛНИИ",
                "lightning resistance",
            ),
            "Cold": ("сопротивление холоду", "резист холода", "cold res"),
        }
        for expected, queries in groups.items():
            for query in queries:
                with self.subTest(query=query):
                    self.assertIn(expected, self.search(lib, query))
        self.assertNotIn("Other", self.search(lib, "скорость бега"))
        self.assertNotIn("Cold", self.search(lib, "резист молнии"))
        self.assertFalse(self.search(lib, "жизни молнии"))

    def test_ambiguous_russian_name_requires_an_explicit_choice_in_both_orders(self):
        for order in (STAFFS, STAFFS[::-1]):
            index = demo_index()
            index.bases = {name: index.bases[name] for name in order}
            with patch.object(
                lang, "display_base", side_effect=lambda name: RU_STAFF if name in STAFFS else name
            ):
                lib = self.library(index)
                for base, expected in zip(STAFFS, ("First", "Second")):
                    lib.jump(base, None, 40)
                    self.assertEqual(lib.base, base)
                    self.assertEqual(lib.base_edit.text(), base)
                    self.assertEqual([m["id"] for m in lib.showing], [expected])
                    lib.search.setText("жизнь")
                    lib.base_edit.setText(RU_STAFF.upper())
                    lib.filter()
                    self.assertFalse(lib.base)
                    self.assertFalse(lib.showing)
                    self.assertEqual(lib.listing.count(), 0)
                    choices = {b.text(): b for b in lib.detail.findChildren(QPushButton)}
                    self.assertEqual(set(choices), set(STAFFS))
                    choices[base].click()
                    self.assertEqual((lib.base, lib.search.text(), lib.level.value()), (base, "жизнь", 40))
                    self.assertEqual([m["id"] for m in lib.showing], [expected])
                    lib.base_edit.setText(tier_view._choices(base))
                    lib.filter()
                    self.assertEqual(lib.base, base)

    def test_group_filter_and_level_remain_independent_of_text_search(self):
        lib = self.library()
        lib.jump(BOOTS, None, 38)
        lib.select.setCurrentIndex(lib.select.findData("Suffix"))
        self.assertFalse(self.search(lib, "здоровье"))
        self.assertEqual(self.search(lib, "сопротивление молнии"), ["Shock"])
        lib.select.setCurrentIndex(lib.select.findData("Prefix"))
        self.assertEqual(self.search(lib, "жизнь"), ["Life1", "Life2"])
        self.assertEqual([(r["tier"], r["level"]) for r in lib.showing], [(2, 38), (1, 46)])
        self.assertEqual(lib.current_level, 38)
        lib.base_edit.setText("Неизвестная база")
        lib.filter()
        self.assertFalse(lib.showing)
        lib.reset()
        self.assertFalse(lib.base)
        self.assertEqual(lib.current_level, 0)
        self.assertEqual(len(lib.showing), len(lib.index.mods))

    def test_level_updates_the_selected_tier_without_resetting_to_the_first_result(self):
        lib = self.library()
        lib.jump(BOOTS, None, 38)
        self.assertEqual(self.search(lib, "жизнь"), ["Life1", "Life2"])
        lib.listing.setCurrentRow(1)
        for level, message in (
            (45, "Для T1 нужен уровень предмета от 46"),
            (46, "T1 подходит по уровню"),
            (60, "T1 подходит по уровню"),
            (0, "Порог зависит от уровня предмета"),
        ):
            with self.subTest(level=level):
                lib.level.setValue(level)
                visual_check.settle()
                self.assertEqual(lib.current_level, level)
                self.assertFalse(lib.debounce.isActive())
                self.assertEqual(lib.listing.currentRow(), 1)
                detail = lib.detail.widget()
                assert detail is not None
                labels = [q.text() for q in detail.findChildren(QLabel)]
                self.assertIn("Rotund", labels)
                self.assertTrue(any(message in t for t in labels))
                self.assertIn("от 46   ↑" if level == 45 else "от 46", labels)
        lib.search.setText("сопротивление молнии")
        lib.level.setValue(22)
        self.assertTrue(lib.debounce.isActive())
        lib.filter()
        self.assertEqual([m["id"] for m in lib.showing], ["Shock"])
        self.assertEqual(lib.current_level, 22)

    @unittest.skipUnless(
        (ROOT / "catalog.json.gz").is_file() and (ROOT / lang.FILENAME).is_file(),
        "Run python prepare_data.py",
    )
    def test_pinned_catalogue_search_and_jumps_preserve_actual_base_and_tier(self):
        index = self.window.s.catalog.index
        assert index is not None
        lib = self.library(index)
        item = {"base": BOOTS, "kind": "boots", "item_level": 38, "rarity": "rare"}
        lines = ["+85 to maximum Life", "20% increased Movement Speed", "+14% to Lightning Resistance"]
        before = index.match(item, lines)
        self.assertEqual([entry["tier"] for entry in before], [4, 4, 7])
        lib.jump(BOOTS, None, 38)
        self.assertEqual(lib.base_edit.text(), lang.display_base(BOOTS))
        for r, queries in zip(
            before,
            (
                ("жизнь", "жизни", "maximum life"),
                ("скорость бега", "скорость передвижения", "Movement Speed"),
                ("сопротивление молнии", "молния", "резист молнии", "lightning resistance"),
            ),
        ):
            for query in queries:
                self.assertIn(r["mod"]["id"], self.search(lib, query))
                actual = next(m for m in lib.showing if tier_view.mod_key(m) == tier_view.mod_key(r["mod"]))
                self.assertEqual(actual["tier"], r["tier"])
        self.assertEqual(index.match(item, lines), before)
        self.assertEqual({lang.display_base(s) for s in STAFFS}, {RU_STAFF})
        for name in STAFFS:
            target = index.available(name)[-1]
            lib.jump(name, target, 40)
            self.assertEqual(lib.base, name)
            self.assertEqual(
                tier_view.mod_key(lib.showing[lib.listing.currentRow()]), tier_view.mod_key(target)
            )
        lib.base_edit.setText(RU_STAFF)
        lib.filter()
        self.assertFalse(lib.showing)
        self.assertFalse(lib.base)


if __name__ == "__main__":
    unittest.main()
