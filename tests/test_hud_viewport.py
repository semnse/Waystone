"""A HUD label outside the current viewport is not readable during a fight."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QScrollArea
from test_journey_session import LOGIN, level

from rehearsal import fixture, ring
from session import Session
from visual_check import QSS, hidden, icon, settle

FIRST = ring("Призрачная печать морской бездны", 34) + (
    "\n+28% to all Elemental Resistances\n+24% to Chaos Resistance\n+23 to Dexterity"
)
SECOND = ring("Истлевший узел хранителя тайн", 18) + "\n+15% to Cold Resistance\n+9% to Lightning Resistance"
FIND = ring("Кольцо мимолётного солнечного затмения", 87) + (
    "\n+7% to all Elemental Resistances\n+4 to Dexterity\n+20 to maximum Mana"
)
PARTIAL = FIND + "\n+10% increased Attack Speed while moving"
BOOTS = (
    ring("Бесшумная поступь хранителя пепла", 22)
    .replace("Rings", "Boots")
    .replace("Iron Ring", "Leather Boots")
    .replace("Level 10", "Level 39, 87 Dex")
    + "\n20% increased Movement Speed"
)
SHEET = {"dex": 96, "dex_min": 85, "fire": 87, "cold": 95, "lightning": 82, "chaos": 76, "weapon_set": 1}


class Viewport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["HUD viewport"])
        assert isinstance(cls.app, QApplication)
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(QSS)
        cls.app.setWindowIcon(icon())
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plan, self.log = fixture(self.root)
        self.clip = Mock()
        self.enterContext(patch("waystone.QApplication.clipboard", return_value=self.clip))
        self.enterContext(patch("tracking.discover_log", side_effect=AssertionError("Game log")))
        self.enterContext(patch("guide_fetch.fetch", side_effect=AssertionError("Network")))
        self.w = self.enterContext(hidden(self.root, self.plan, self.log))
        self.s, self.hud = self.w.s, self.w.overlay
        self.w.resize(925, 635)
        self.w.pin_panel()
        self.s.set_priorities(["life"])
        settle()

    def emit(self, *events):
        with self.log.open("ab") as f:
            for event in events:
                f.write(f"2026/12/13 11:12:13 101 3ef23181 [INFO Client 7] {event}\n".encode())
        self.w.poll()
        settle()

    def arrive(self, zone):
        self.emit(f"[SCENE] Set Source [{zone}]")

    def press(self, text, save=False, shift=False):
        self.clip.text.return_value = text
        reads = self.clip.text.call_count
        self.w.shortcut("save" if save else "inspect", shift)
        settle()
        self.assertEqual(self.clip.text.call_count, reads + 1)

    def area(self):
        scroll = self.hud.findChild(QScrollArea, "hudScroll")
        assert scroll is not None
        return scroll

    def visible(self, widget):
        area = self.area()
        viewport = area.viewport() if area.isAncestorOf(widget) else self.hud
        bounds = QRect(widget.mapTo(viewport, QPoint()), widget.size())
        return widget.isVisible() and viewport.rect().adjusted(-1, -1, 1, 1).contains(bounds)

    def text(self):
        return "\n".join(q.text() for q in self.hud.findChildren(QLabel) if self.visible(q))

    def click(self, title):
        button = next(
            (
                b
                for b in self.hud.findChildren(QPushButton)
                if title in (b.text(), b.accessibleName()) and self.visible(b)
            ),
            None,
        )
        self.assertIsNotNone(button, title)
        assert button is not None
        button.click()
        settle()

    def equip(self):
        self.press(BOOTS, True)
        self.press(FIRST, True)
        self.press(SECOND, True, True)
        self.s.set_sheet(SHEET)

    def test_three_hazards_two_floors_and_a_gain_visible_without_wheel(self):
        self.equip()
        for scale in ("large", "normal", "small"):
            with self.subTest(scale=scale):
                self.s.data.update(hud_scale=scale, alt=scale == "large")
                self.press(PARTIAL)
                r = self.s.comparison()
                assert r is not None
                self.assertFalse(r["personal"] or r["sample"])
                self.assertEqual(r["effect"]["projected"]["dex"], 96 - 23 + 4)
                self.assertEqual(r["unknown"], ["chaos"])
                self.assertNotIn("chaos", r["effect"]["damage_pct"])
                text = self.text()
                for token in (
                    "Не надевай",
                    "Часть свойств не учтена",
                    "Сопр. хаосу",
                    "Сапоги",
                    "87",
                    "Умения",
                    "85",
                    "77",
                    "молнией +56%",
                    "огнём +36%",
                    "холодом +4%",
                    "+53",
                    "19",
                ):
                    self.assertIn(token, text)
                self.assertLess(text.index("молнией +56%"), text.index("огнём +36%"))
                self.assertLess(text.index("огнём +36%"), text.index("холодом +4%"))
                self.assertEqual(self.area().verticalScrollBar().value(), 0)
                full = "\n".join(q.text() for q in self.w.view.findChildren(QLabel) if q.isVisible())
                for token in (
                    "Не надевай",
                    "85",
                    "87",
                    "молнией +56%",
                    "огнём +36%",
                    "холодом +4%",
                    "+53",
                    "Часть свойств не учтена",
                ):
                    self.assertIn(token, full)
                self.click("Кольцо II")
                self.assertNotIn("молнией +56%", self.text())
                self.assertNotIn("Сапоги", self.text())
                self.assertEqual(self.s.slot, "Ring2")

    def test_known_chaos_loss_and_real_cap_do_not_turn_into_an_unknown(self):
        self.equip()
        self.s.set_sheet(SHEET | {k + "_cap": 75 for k in ("fire", "cold", "lightning", "chaos")})
        self.press(FIND)
        self.assertEqual(self.s.slot, "Ring2")
        self.click("Кольцо I")  # Inspect the risky alternative explicitly.
        result = self.s.comparison()
        assert result is not None
        self.assertEqual(result["effect"]["damage_pct"]["chaos"], 92)
        text = self.text()
        self.assertIn("хаосом +92%", text)
        self.assertIn("75% → 52%", text)
        self.assertNotIn("Если предел", text)
        self.assertNotIn("Часть свойств", text)
        self.assertIn("+53", text)
        self.emit(level(46, "Demo"))
        self.assertTrue(self.s.stale)
        self.assertNotIn("хаосом +92%", self.text())
        self.assertIn("Обнови показатели", self.text())

    def test_swap_and_undo_after_switching_ring_do_not_transfer_risks(self):
        self.equip()
        self.press(PARTIAL)
        self.click("Кольцо II")
        self.click("Уже надето")
        self.assertEqual(self.s.items["Ring2"]["stats"]["life"], 87)
        self.assertFalse(self.s.history)
        self.click("Отменить")
        self.assertEqual(self.s.items["Ring2"]["stats"]["life"], 18)
        self.assertFalse(self.s.stale)
        self.assertEqual(self.s.items, Session(self.root, self.plan, self.log).items)

    def test_cannot_count_the_new_ring_towards_its_own_requirement(self):
        self.equip()
        self.press(FIND.replace("Level 10", "Level 10, 88 Dex"))
        self.assertEqual(self.s.slot, "Ring2")
        self.click("Кольцо I")
        text = self.text()
        self.assertIn("Без прежней вещи", text)
        self.assertIn("Ловкость 73 из 88", text)
        self.assertIn("Ловкость после замены 77", text)
        self.assertIn("Сапоги 87", text)
        self.assertIn("Умения 85", text)
        self.assertIn("хаосом +92%", text)
        self.assertIn("холодом +4%", text)

    def test_spirit_and_requirements_with_two_different_floors(self):
        self.equip()
        self.press(FIRST + "\n+18 to Spirit", True)
        self.s.set_sheet(SHEET | {"free_spirit": 4})
        self.press(PARTIAL + "\n+5 to Spirit")
        text = self.text()
        self.assertIn("9 духа", text)
        self.assertIn("Сапоги 87", text)
        self.assertIn("Умения 85", text)
        self.assertIn("Часть свойств не учтена", text)
        self.assertIn("молнией +56%", text)
        self.assertIn("+53", text)

    def bottom(self):
        self.arrive("Jungle Ruins")
        self.hud.select(2)
        settle()
        bar = self.area().verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(bar.maximum())
        settle()

    def test_zone_does_not_jump_away_after_check_or_undo(self):
        self.bottom()
        self.click("Готово · quest3.47")
        self.assertEqual(self.s.checks, {"quest3.47": True})
        self.assertIn("Vaal Beacon", self.text())
        self.assertNotIn("A Warning", self.text())
        self.assertIn("Отмечено", self.text())
        self.click("Отмена")
        self.assertIn("A Warning", self.text())
        self.assertFalse(self.s.checks)
        self.clip.text.assert_not_called()

    def test_middle_position_survives_refresh_and_brief_item_check(self):
        self.bottom()
        bar = self.area().verticalScrollBar()
        offset = bar.maximum() // 2
        bar.setValue(offset)
        self.w.refresh_screen()
        settle()
        self.assertEqual(self.area().verticalScrollBar().value(), offset)
        self.press(FIND)
        self.assertEqual(self.area().verticalScrollBar().value(), 0)
        self.hud.clear()
        settle()
        self.assertEqual(self.area().verticalScrollBar().value(), offset)

    def test_different_zone_and_login_start_at_the_top(self):
        self.bottom()
        self.arrive("Deshar")
        self.assertEqual(self.area().verticalScrollBar().value(), 0)
        self.bottom()
        self.emit(LOGIN, level(41, "Mira"), "[SCENE] Set Source [Jungle Ruins]")
        self.assertEqual(self.area().verticalScrollBar().value(), 0)
        self.assertFalse(self.s.checks)
        self.assertNotIn("Отмечено", self.text())
