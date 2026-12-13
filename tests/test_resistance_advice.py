"""Paired rings on an isolated sheet. Check both visible surfaces, not only the score."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QScrollArea

from rehearsal import fixture, ring
from visual_check import QSS, hidden, icon, settle


def cold(life, amount, maximum=0):
    text = ring("Trial", life) + f"\n+{amount}% to Cold Resistance"
    if maximum:
        text += f"\n+{maximum}% to Maximum Cold Resistance"
    return text


class ResistanceAdvice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Hidden resistance QA"])
        assert isinstance(cls.app, QApplication)
        cls.app.setStyleSheet(QSS)
        cls.app.setWindowIcon(icon())
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        plan, log = fixture(root)
        self.enterContext(patch("waystone.QApplication.clipboard", side_effect=AssertionError("clipboard")))
        self.w = self.enterContext(hidden(root, plan, log))
        self.w.resize(925, 635)
        self.w.pin_panel()
        self.w.s.set_priorities(["life"])

    def compare(self, old, new, sheet):
        self.w.inspect(old, True)
        self.w.s.set_sheet(sheet)
        self.w.inspect(new)
        settle()
        r = self.w.s.comparison()
        assert r
        self.texts = [
            "\n".join(q.text() for q in surface.findChildren(QLabel) if q.isVisible())
            for surface in (self.w.overlay, self.w.view)
        ]
        self.both(r["decision"]["title"])
        return r

    def both(self, *phrases):
        for text in self.texts:
            for phrase in phrases:
                self.assertIn(phrase, text)

    def test_no_claim_that_card_has_no_losses_when_spare_moves_in_opposite_directions(self):
        old = cold(20, 28)
        new = cold(70, 12) + "\n+8% to Fire Resistance"
        r = self.compare(old, new, {"fire": 89, "fire_cap": 75, "cold": 97, "cold_cap": 75})
        self.assertEqual(r["decision"]["action"], "take")
        self.assertNotIn("потерь по карточке нет", r["decision"]["why"])
        self.both("Сопр. холоду 75%", "запас 22 → 6", "Сопр. огню 75%", "запас 14 → 22")
        self.assertEqual(r["effect"]["damage_pct"], {"fire": 0, "cold": 0})
        self.assertEqual(r["sample"]["x"], {"life": 50})
        self.assertEqual(r["plus_keys"], ["life"])
        self.assertFalse(r["minus_keys"])
        self.assertIn(["Сопр. холоду", "28%", "12%", "-16 п.п."], r["rows"])
        self.assertIn("−16 п.п.", self.texts[1])
        self.assertLess(self.texts[0].index("запас 22"), self.texts[0].index("запас 14"))

    def test_zero_remaining_spare_and_one_point_under_limit_are_distinct(self):
        old, new = cold(20, 28), cold(70, 12)
        at = self.compare(old, new, {"cold": 91, "cold_cap": 75})
        self.both("Сопр. холоду 75%", "запас 16 → 0")
        self.assertEqual(at["decision"]["action"], "take")
        below = self.compare(old, new, {"cold": 90, "cold_cap": 75})
        self.assertEqual(below["decision"]["action"], "block")
        self.both("холодом +4%", "75% → 74%")
        self.assertFalse(below["personal"] or below["sample"])

    def test_raising_maximum_does_not_create_spare_at_low_resistance(self):
        r = self.compare(cold(20, 10), cold(70, 10, 3), {"cold": 59, "cold_cap": 75})
        self.both("Сопр. холоду 59%", "предел 75 → 78%")
        self.assertNotIn("запас", self.texts[0])
        self.assertEqual(r["effect"]["damage_pct"], {"cold": 0})
        self.compare(cold(20, 10), cold(70, 10, 3), {"cold": 112, "cold_cap": 90})
        self.both("предел уже 90%")
        self.assertNotIn("90 → 93", self.texts[0])

    def test_maximum_and_total_are_projected_together(self):
        up = self.compare(cold(20, 10), cold(70, 4, 3), {"cold": 91, "cold_cap": 75})
        self.both("75% → 78%", "холодом −12%")
        self.assertNotIn("потерь по карточке нет", up["decision"]["why"])
        down = self.compare(cold(20, 10, 3), cold(70, 20), {"cold": 86, "cold_cap": 78})
        self.both("78% → 75%", "холодом +13,64%")
        self.assertEqual(down["decision"]["action"], "block")
        self.assertFalse(down["sample"])

    def test_both_damage_alerts_visible_with_worst_first(self):
        old = ring("Old", 20) + "\n+28% to all Elemental Resistances"
        new = ring("New", 70) + "\n+7% to all Elemental Resistances"
        r = self.compare(old, new, {"cold": 95, "fire": 108, "lightning": 88})
        self.assertEqual(r["effect"]["damage_pct"], {"cold": 4, "fire": 0, "lightning": 32})
        self.both("молнией +32%", "холодом +4%")
        self.both("Если предел не указан, расчёт по 75%.")
        self.assertLess(self.texts[0].index("молнией +32%"), self.texts[0].index("холодом +4%"))
        self.assertFalse(r["personal"])
        scroll = self.w.overlay.findChild(QScrollArea)
        assert scroll
        actions = {b.text(): b for b in self.w.overlay.findChildren(QPushButton) if b.isVisible()}
        for name in ("Подробнее", "Уже надето"):
            self.assertFalse(scroll.isAncestorOf(actions[name]))
        blocked = self.compare(
            old, new.replace("Level 10", "Level 99"), {"cold": 95, "fire": 108, "lightning": 88}
        )
        self.assertTrue(blocked["equip_error"])
        self.both("Нужен уровень 99", "молнией +32%", "холодом +4%")

    def test_priority_uses_effective_gain_instead_of_all_twenty_item_points(self):
        self.w.s.set_priorities(["cold"])
        r = self.compare(cold(20, 10), cold(20, 30), {"cold": 68, "cold_cap": 75})
        self.assertEqual(r["decision"]["action"], "take")
        self.assertIn("+7 п.п.", r["decision"]["why"])
        self.both("68% → 75%", "холодом −21,88%", "запас 0 → 13")
        self.assertEqual(r["sample"]["x"], {"cold": 7})

    def test_unknown_and_stale_sheets_never_fabricate_remaining_buffer(self):
        r = self.compare(cold(20, 28), cold(70, 12), {"dex": 75})
        self.assertFalse(r["effect"]["effective"])
        self.assertNotIn("запас 0", self.texts[0])
        self.both("от 91%")
        missing = self.compare(
            cold(20, 10, 3),
            cold(70, 5) + "\n10% increased Attack Speed while on Full Life",
            {"cold": 87, "cold_cap": 78},
        )
        self.assertTrue(missing["incomplete"])
        self.assertFalse(missing["effect"]["effective"])
        self.assertNotIn("запас 9", self.texts[0])
        self.both("Часть свойств не учтена")
        self.compare(cold(20, 28), cold(70, 12), {"cold": 97, "cold_cap": 75})
        self.w.equip()
        self.w.inspect(cold(100, 7))
        settle()
        self.assertTrue(self.w.s.stale)
        r = self.w.s.comparison()
        assert r
        self.assertFalse(r["effect"]["effective"] or r["sample"])
        self.assertNotIn("запас 22", str(r))
