"""Replay zone changes and deliberate actions in an isolated profile."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from test_route_progress import area
from test_tracking import LOGIN, event, level, skill

import atlas_passives as tree
import endgame as plan
import plan_view
from session import Session
from visual_check import QSS, fixture, hidden, settle

TEXT = """Билд | Вихрь
Цель | Проходить карты
Проверка | Бой с боссом | Хватает маны? | Да | Нет | Идём дальше | Обсуди расход
Герой | 90 | Prolonged Fury | От Rage on Hit | rage10
Герой | 91 | Physical Damage | Первая точка
Герой | 92 | Physical Damage | Вторая точка
Связка | Комплект I | Только атака
Позже | Новая ветка | После уровня 92"""
HUB = area("HideoutShoreline", "Shoreline Hideout")
MAP = area("MapRiverhold", "Riverhold")


class Format(unittest.TestCase):
    def test_headers_steps_and_editor_example(self):
        self.assertEqual(plan.parse(TEXT).title, "Вихрь")
        self.assertEqual(len(plan.parse(plan_view.EXAMPLE).steps), 5)
        self.assertEqual(plan.parse("").goal, "")
        self.assertEqual(plan.parse("Проверка | Тест | Итог | Да | Нет").steps[0].followups, ())
        for bad in (
            "Билд |",
            "Цель | A\nЦель | B",
            "Герой | 110 | Node | Via",
            "Герой | X | Node | Via",
            "Проверка | Тест | Итог | Да | Да",
            "X | a",
            "ш" * 16001,
            "Шаг | X | Y\nШаг | X | Y",
            "Шаг | X | " + "a" * 270,
            "Герой | 12 | A",
            "Герой | 12 | A | B | C | D",
        ):
            with self.subTest(bad=bad[:30]), self.assertRaises(ValueError):
                plan.parse(bad)

    def test_home_is_not_a_town_or_a_claimable_map(self):
        for snap in (
            {"zone": "Kingsmarch"},
            {"zone": "Shoreline Hideout", "area_id": "MapHideoutShoreline_Claimable"},
            {"zone": "Убежище мистика"},
            {"zone": "", "area_id": "HideoutShoreline"},
            {"zone": "Hideout", "online": False},
            {"zone": "Hideout", "error": "log"},
        ):
            self.assertFalse(plan.at_home(snap))
        self.assertTrue(plan.at_home({"zone": "Убежище"}))
        self.assertTrue(plan.at_home({"zone": "An instance", "area_id": "HideoutX"}))


class Endgame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Endgame QA"])
        assert isinstance(cls.app, QApplication)
        cls.app.setQuitOnLastWindowClosed(False)
        cls.app.setStyleSheet(QSS)

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.planner, self.log = fixture(self.home)
        with self.log.open("ab") as f:
            f.write(level(number=89) + MAP)
        self.w = self.enterContext(hidden(self.home, self.planner, self.log))
        self.w.resize(925, 635)
        self.w.game = True
        self.s, self.hud = self.w.s, self.w.overlay
        self.assertTrue(plan.update(self.s, plan.token(self.s), text=TEXT))
        self.w.setting(plan.SETTING, True)
        settle()

    def append(self, entries):
        with self.log.open("ab") as f:
            f.write(entries)
        self.w.poll()
        settle()

    def tap(self, title, root=None):
        target = root if root is not None else self.hud.card
        assert target is not None
        next(b for b in target.findChildren(QPushButton) if b.isVisible() and b.text() == title).click()
        settle()

    def labels(self):
        assert self.hud.card is not None
        return "\n".join(x.text() for x in self.hud.card.findChildren(QLabel))

    def test_manual_in_map_auto_home_close_once_and_reset_even_while_loading(self):
        w, hud = self.w, self.hud
        self.assertFalse(hud.isVisible())
        w.shortcut("cycle")
        self.assertTrue(hud.isVisible())
        self.assertIn("Бой с боссом", self.labels())
        self.assertNotIn("Сравнить", self.labels())
        self.assertNotIn("Готово", self.labels())
        w.shortcut("cycle")
        self.assertFalse(hud.isVisible())
        self.append(HUB)
        self.assertTrue(hud.isVisible())
        self.tap("×")
        self.assertTrue(w.panel_enabled)
        self.assertFalse(hud.isVisible())
        self.append(skill("test_demo", "Example"))
        self.assertFalse(hud.isVisible())
        w.shortcut("cycle")
        self.assertTrue(hud.isVisible())
        self.append(event('Generating level 78 area "MapRiverhold" with seed 12', kind="DEBUG"))
        self.assertFalse(hud.isVisible())
        self.append(MAP + level(number=90))
        self.assertFalse(hud.isVisible())
        w.shortcut("cycle")
        self.append(area("MapWillow", "Willow"))
        self.assertFalse(hud.isVisible())
        self.append(HUB)
        self.assertTrue(hud.isVisible())
        self.assertFalse(hud.plan_detail)

    def test_explicit_notice_returns_to_quiet_and_user_switches_win(self):
        self.hud.notice("Проверка по запросу", kind="info")
        self.assertTrue(self.hud.isVisible())
        self.hud.clear()
        self.assertFalse(self.hud.isVisible())
        self.append(HUB)
        self.w.setting("auto_hud", False)
        self.w.shortcut("cycle")
        self.assertFalse(self.hud.isVisible())
        self.w.setting("auto_hud", True)
        self.assertTrue(self.hud.isVisible())
        self.w.setting(plan.SETTING, False)
        self.append(MAP)
        self.assertTrue(self.hud.isVisible())
        mode = self.hud.mode
        self.w.shortcut("cycle")
        self.assertNotEqual(mode, self.hud.mode)

    def test_character_and_guide_binding_stale_actions_and_campaign(self):
        before = plan.token(self.s)
        old = plan.read(self.s).steps[0]
        group = self.s.group
        self.s.group = "Another"
        self.assertFalse(plan.read(self.s).steps)
        self.assertFalse(plan.update(self.s, before, step=old, choice="Нет"))
        self.s.group = group
        self.append(LOGIN + MAP)
        self.assertTrue(self.s.awaiting_hero)
        self.assertFalse(self.hud.isVisible())
        self.w.shortcut("cycle")
        self.assertNotIn("Бой с боссом", self.labels())
        self.assertFalse(plan.update(self.s, before, step=old, choice="Нет"))
        self.append(HUB)
        self.assertTrue(self.hud.isVisible())
        self.tap("Это я")
        self.assertIn("Бой с боссом", self.labels())
        self.append(LOGIN + level("Other", 2) + area("G1_1", "Clearfell"))
        self.assertFalse(plan.active(self.s))
        self.assertFalse(plan.read(self.s).steps)
        self.assertTrue(self.hud.isVisible())
        self.assertNotIn("Бой с боссом", self.labels())
        self.append(HUB)
        self.assertFalse(plan.active(self.s))

    def test_outcome_undo_reload_and_write_failure(self):
        self.append(HUB)
        before = plan.token(self.s)
        route = plan.read(self.s)
        task = route.steps[0]
        self.assertFalse(plan.update(self.s, before, step=task, choice="bad"))
        with patch.object(self.s, "save", return_value=False):
            self.assertFalse(plan.update(self.s, before, step=task, choice="Нет"))
        self.assertEqual(plan.answer(self.s, task), "")
        self.tap("Нет")
        self.assertIn("Обсуди расход", self.labels())
        again = Session(self.home, self.planner, self.log)
        self.assertEqual(plan.answer(again, task), "Нет")
        self.assertFalse(plan.update(self.s, before, step=task, choice="Да"))
        self.tap("Отменить")
        self.tap("Да")
        self.assertIn("Идём дальше", self.labels())
        self.assertTrue(
            plan.update(self.s, plan.token(self.s), text=TEXT.replace("Хватает маны", "Есть паузы"))
        )
        self.assertFalse(plan.answer(self.s, task))
        self.assertEqual(self.s.checks, {})

    def test_hero_nodes_match_by_id_refunds_and_manual_steps_are_distinct(self):
        self.append(HUB + skill("rage9", "Prolonged Fury"))
        self.assertIn("Prolonged Fury", self.labels())
        self.append(skill("rage10", "Prolonged Fury"))
        self.assertIn("Ур. 91", self.labels())
        self.hud.expand_plan("hero")
        self.tap("Уже взято")
        self.assertIn("Ур. 92", self.labels())
        self.append(skill("rage10", "Prolonged Fury", refund=True))
        self.assertIn("Ур. 90", self.labels())
        self.assertNotIn("rage10", self.s.known)

    def test_optional_step_can_be_promoted_and_returned_without_completion(self):
        self.append(HUB)
        self.tap("Сделать текущей", self.w.view.widget())
        self.assertIn("Новая ветка", self.labels())
        again = Session(self.home, self.planner, self.log)
        self.assertEqual(plan.record(again)["focus"], plan.read(self.s).steps[-1].key)
        self.tap("Вернуть порядок", self.w.view.widget())
        self.assertIn("Бой с боссом", self.labels())
        self.tap("Сделать текущей", self.w.view.widget())
        self.tap("Готово")
        self.assertIn("Бой с боссом", self.labels())
        self.assertNotIn("focus", plan.record(self.s))

    def test_atlas_preview_is_conditional_and_all_views_are_reachable(self):
        self.s.checks.update({"atlas_explore": True, "atlas.ash": True, tree.BY_ID[39795].key: True})
        self.append(HUB + skill("RedCityNotable1", "Civil Turmoil"))
        atlas = plan.route(self.s)
        self.assertEqual(atlas.count, 0)
        assert atlas.next and atlas.preview
        self.assertEqual(atlas.next.name, "Civil Turmoil")
        self.assertEqual(atlas.preview.name, "Spires of the Precursors")
        self.assertIn("Spires of the Precursors", self.labels())
        self.hud.expand_plan("atlas")
        self.assertIn("От Civil Turmoil", self.labels())
        with patch.object(self.w, "restore_window", side_effect=self.w.go):
            self.tap("Сверить")
            dialog = self.w.atlas_log_dialog
            assert dialog is not None
            self.assertFalse(self.hud.isVisible())
            dialog.choose(True)
            dialog.apply()
            settle()
            self.assertEqual(plan.route(self.s).count, 1)
            self.tap("Весь план")
        for name in (*plan_view.PAGES, "Обычный обзор", "Вернуться к плану"):
            self.tap(name, self.w.view.widget())
        self.assertEqual(self.w.plan_page, "Обзор")
        self.s.checks.update({tree.BY_ID[k].key: True for k in tree.EXPLORATION})
        self.w.show_plan("Атлас")
        self.assertIn("Маршрут пройден", self.labels())
