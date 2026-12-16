"""Headless Windows widget tests. Never reads or writes the Windows clipboard."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QLabel,
    QPushButton,
    QWidget,
)
from test_journey_session import LOGIN, level, node, ring, stage_data

from artwork import Landscape
from journey import campaign_preview, campaign_rows, loot, tasks, upcoming
from rehearsal import BLADE, NEW
from wardrobe import KitDialog
from waystone import QSS, Hotkeys, Session, Window, icon


class WindowsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Waystone test"])
        assert isinstance(cls.app, QApplication)
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(QSS)
        cls.app.setWindowIcon(icon())

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.log = self.dir / "Client.txt"
        for i, name in enumerate(["Lvl 23-46", "Lvl 46-65", "Endgame"]):
            (self.dir / f"{i}.build").write_bytes(stage_data(name))
        self.append(level(), node("rage2"))
        self.s = Session(self.dir, self.dir, self.log)
        self.w = Window(self.s, testing=True)
        self.w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.w.overlay.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.w.show()
        self.app.processEvents()

    def append(self, *events):
        with self.log.open("ab") as f:
            for body in events:
                f.write(f"2026/12/12 22:04:05 001 abcd [INFO Client 345] {body}\r\n".encode())

    def tearDown(self):
        self.w.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def test_hidden_level_change_and_kit_creation_show_no_windows(self):
        # A control can briefly be a window and already have a parent by the next event loop turn.
        shown = []

        class Watch(QObject):
            def eventFilter(self, obj, event):
                if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
                    shown.append(type(obj).__name__)
                return False

        self.w.hide()
        watch = Watch()
        self.app.installEventFilter(watch)
        try:
            self.append(level(46))
            self.w.poll()
            kit = KitDialog(self.w)
            self.app.processEvents()
        finally:
            self.app.removeEventFilter(watch)
        self.assertEqual(shown, [])
        self.assertIn("46", self.w.stage_combo.currentText())
        self.assertFalse(self.w.stage_combo.isHidden())
        self.assertFalse(kit.engine_button.isHidden())

    def test_auto_level_passives_refund_and_unconfirmed(self):
        w, s = self.w, self.s
        w.pin_panel()
        self.assertTrue(w.overlay.isVisible())
        self.append(LOGIN, node("rage1"))
        w.poll()
        self.assertFalse(s.snap["character_confirmed"])
        self.assertEqual(s.snap["pending_count"], 1)
        self.assertIsNotNone(w.banner)
        w.confirm()
        self.assertEqual(s.path_nodes, ["rage1", "rage6"])
        self.append(level(42), node("rage6"))
        w.poll()
        self.assertEqual(s.path_nodes, [])
        self.append(node("rage6", True), level(46))
        w.poll()
        self.assertEqual(s.path_nodes, ["rage1", "rage6"])
        assert s.stage is not None
        self.assertEqual(s.stage["title"], "Lvl 46-65")
        self.assertIn("46", w.stage_combo.currentText())
        self.assertIn("Этап", w.overlay.message)
        self.assertTrue(w.overlay.isVisible())

    def test_shortcuts_only_read_once_in_response_to_user(self):
        clip = Mock()
        with patch("waystone.QApplication.clipboard", return_value=clip):
            w, s = self.w, self.s
            for tab in w.tabs:
                tab.click()
            w.shortcut("toggle")
            for _ in range(5):
                w.shortcut("cycle")
            w.poll()
            clip.text.assert_not_called()
            clip.text.return_value = BLADE
            w.shortcut("save")
            self.assertEqual(clip.text.call_count, 1)
            self.assertIn("56", loot(s)[0][1])
            clip.text.return_value = NEW
            w.shortcut("inspect")
            self.assertEqual(clip.text.call_count, 2)
            self.assertIn("+37,8", w.overlay.message)
            self.assertIn("-18", w.overlay.message)
            self.assertEqual(w.page, 3)
            w.equip()
            w.undo_gear()
            self.assertIn("56", loot(s)[0][1])
            clip.text.return_value = ring()
            w.shortcut("save", True)
            self.assertIn("Ring2", s.items)
            clip.text.return_value = "non-item-should-never-persist"
            w.shortcut("inspect")
            self.assertIsNone(s.candidate)
            self.assertEqual(clip.text.call_count, 4)
            self.assertNotIn(clip.text.return_value, s.path.read_text(encoding="utf-8"))

    def test_do_not_save_gear_to_previous_character_between_sessions(self):
        self.append(LOGIN)
        self.w.poll()
        self.w.inspect(BLADE, True)
        self.assertFalse(self.s.items)
        self.assertIn("Подтверди", self.w.notice_text)
        self.w.confirm()
        self.assertNotIn("Подтверди", self.w.overlay.message)
        self.assertIn("Oak Edge", self.w.overlay.message)
        self.assertFalse(self.s.items)
        self.w.equip()
        self.assertEqual(self.s.items["Weapon1"]["name"], "Oak Edge")

    def test_login_prevents_writing_a_quest_gem_equipment_or_stage_to_last_hero(self):
        w, s = self.w, self.s
        w.pin_panel()
        w.inspect(ring("Old ring", 20), True)
        w.inspect(ring("Old candidate", 40))
        w.overlay.select(2)
        before = s.path.read_bytes()
        self.append(LOGIN, ": You have entered The Drowned City.", node("rage1"))
        w.poll()
        self.assertTrue(s.awaiting_hero)
        self.assertIsNone(s.candidate)
        self.assertIsNone(s.undo)
        self.assertFalse(w.stage_combo.isEnabled())
        self.assertEqual(s.qkey, "quest3.11")
        for page in (0, 1, 2, 3, 4):
            w.go(page)
            self.app.processEvents()
            controls = [
                x
                for x in w.view.findChildren(QPushButton)
                if x.isVisible()
                and x.text()
                in {"Убрать из профиля", "Уже надето", "Цель", "Отметить шаг", "Запомнить как надетую"}
            ]
            if page in (2, 4):
                checks = [x for x in w.view.findChildren(QCheckBox) if x.isVisible()]
                self.assertTrue(checks)
                self.assertFalse(any(x.isEnabled() for x in checks))
            self.assertFalse(any(x.isEnabled() for x in controls))
        self.assertFalse(
            any(x.isVisible() and x.text() == "Отметить шаг" for x in w.overlay.findChildren(QPushButton))
        )
        for op in (
            lambda: s.mark("quest3.11", True),
            lambda: s.select(goal="rage1"),
            lambda: s.remove("Ring1"),
            s.restore,
            s.equip,
        ):
            with self.assertRaisesRegex(ValueError, "Подтверди"):
                op()
        w.mark(s.qkey, True)
        w.remove_item("Ring1")
        w.goal("rage1")
        w.change_stage(s.builds[-1]["path"])
        w.change_guide("wrong")
        self.assertEqual(before, s.path.read_bytes())
        self.assertEqual(s.items["Ring1"]["name"], "Old ring")
        self.assertFalse(s.checks)

    def test_switch_character_before_level_keeps_progress_separate(self):
        w, s = self.w, self.s
        w.pin_panel()
        w.inspect(ring("Original", 20), True)
        before = s.path.read_bytes()
        self.append(LOGIN, ": You have entered The Drowned City.", node("rage1"))
        clip = Mock()
        clip.text.return_value = ring("New Find", 30)
        with patch("waystone.QApplication.clipboard", return_value=clip):
            w.shortcut("inspect")
            self.assertTrue(s.awaiting_hero)
            comparison = s.comparison()
            assert comparison is not None
            self.assertEqual(comparison["rows"], [])
            self.assertNotIn("+10", w.overlay.message)
            self.assertEqual(clip.text.call_count, 1)
            self.append(level(8, "Beta"))
            w.poll()
            self.assertEqual(s.snap["name"], "Beta")
            self.assertEqual(s.items, {})
            self.assertEqual(s.checks, {})
            self.assertIsNone(s.candidate)
            self.assertEqual(set(s.known), {"rage1"})
            self.assertEqual(s.path.read_bytes(), before)
            w.mark(s.qkey, True)
            self.assertTrue(s.checks["quest3.11"])
        self.append(LOGIN, level(42))
        w.poll()
        self.assertEqual(s.items["Ring1"]["name"], "Original")
        self.assertFalse(s.checks)

    def test_repeated_login_same_pid_and_same_second_invalidates_preview(self):
        w, s = self.w, self.s
        self.append(LOGIN)
        w.poll()
        w.inspect(ring("Pending", 35))
        first = s.context
        self.append(LOGIN)
        w.poll()
        self.assertNotEqual(first, s.context)
        self.assertIsNone(s.candidate)
        w.confirm()
        self.assertFalse(s.awaiting_hero)
        w.inspect(ring("Last", 25), True)
        self.append(LOGIN, level(42))
        w.remove_item("Ring1")
        self.assertIsNone(s.undo)
        self.assertEqual(s.items["Ring1"]["name"], "Last")

    def test_confirm_retains_only_new_find_and_resumes_previous_hud_mode(self):
        w, s = self.w, self.s
        w.pin_panel()
        w.inspect(ring("Existing", 20), True)
        w.overlay.select(2)
        saved = s.path.read_bytes()
        self.append(LOGIN, node("rage1"))
        with patch("waystone.QApplication.clipboard") as clipboard:
            clipboard.return_value.text.return_value = ring("Found", 40)
            w.shortcut("save")
            self.assertTrue(s.awaiting_hero)
            button = next(
                b for b in w.overlay.findChildren(QPushButton) if b.isVisible() and b.text() == "Это я"
            )
            button.click()
            self.assertIn("+20", w.overlay.message)
            self.assertEqual(saved, s.path.read_bytes())
            self.assertIn("rage1", s.known)
            w.equip()
            self.assertEqual(s.items["Ring1"]["name"], "Found")
            w.undo_gear()
            self.assertEqual(s.items["Ring1"]["name"], "Existing")
            w.overlay.clear()
            self.assertEqual(w.overlay.mode, 2)
            self.assertEqual(clipboard.return_value.text.call_count, 1)

    def test_ring_switch_syncs_both_windows_and_undo_without_more_reads(self):
        self.w.pin_panel()
        hud = self.w.overlay
        hud.select(2)
        clip = Mock()
        clip.text.side_effect = [ring("Amber Band", 10), ring("Jade Loop", 60), ring("Twilight Band", 35)]

        def visible_texts():
            return [q.text() for q in hud.findChildren(QLabel) if q.isVisible()]

        def click(label):
            next(
                b
                for b in hud.findChildren(QPushButton)
                if b.isVisible() and label in (b.text(), b.accessibleName())
            ).click()
            self.app.processEvents()

        def slot_picker():
            return next(
                c
                for c in self.w.view.findChildren(QComboBox)
                if c.isVisible() and c.accessibleName() == "Слот сравнения"
            )

        with patch("waystone.QApplication.clipboard", return_value=clip):
            self.w.shortcut("save")
            self.w.shortcut("save", True)
            self.w.shortcut("inspect")
            self.assertIn("+25", visible_texts())
            box = slot_picker()
            box.activated.emit(box.findData("Ring2"))
            self.app.processEvents()
            self.assertIn("Оставь надетое", visible_texts())
            self.assertIn("Здоровье −25", " ".join(visible_texts()))
            self.assertIn("-25", visible_texts())
            self.assertNotIn("+25", visible_texts())
            self.assertIn("Shift+F6", visible_texts())
            click("Кольцо I")
            self.assertEqual(slot_picker().currentData(), "Ring1")
            self.assertIn("+25", visible_texts())
            click("Кольцо II")
            self.assertEqual(slot_picker().currentData(), "Ring2")
            self.assertIn("-25", visible_texts())
            click("Уже надето")
            self.assertEqual(self.s.items["Ring2"]["name"], "Twilight Band")
            self.assertEqual(self.s.items["Ring1"]["name"], "Amber Band")
            click("Отменить")
            self.assertIn("Изменение отменено", visible_texts())
            self.assertNotIn("Запомнил", hud.message)
            self.assertEqual(self.s.items["Ring2"]["name"], "Jade Loop")
            self.assertEqual(Session(self.dir, self.dir, self.log).items, self.s.items)
            hud.timeout.timeout.emit()
            self.assertEqual(hud.mode, 2)
            self.assertFalse(hud.message)
            self.assertEqual(clip.text.call_count, 3)

    def test_selected_ring_refreshes_on_restore_and_same_verdict(self):
        w = self.w
        w.pin_panel()
        w.inspect(ring("Amber Band", 10), True)
        w.inspect(ring("Jade Loop", 20), True, True)
        w.inspect(ring("Twilight Band", 35))
        w.change_slot("Ring2")
        self.assertIn("Кольцо II", w.overlay.message)
        self.assertIn("+15", w.overlay.message)
        self.assertNotIn("+25", w.overlay.message)
        w.remove_item("Ring2")
        self.assertIn("Нет надетой вещи", w.overlay.message)
        self.assertNotIn("+15", w.overlay.message)
        w.undo_gear()
        self.assertIn("+15", w.overlay.message)
        w.change_slot("Weapon1")
        self.assertEqual(self.s.slot, "Ring2")
        w.setting("alt", True)
        self.assertIn("Shift+Alt+E", [l.text() for l in w.overlay.findChildren(QLabel) if l.isVisible()])

    def test_active_comparison_reacts_to_level_and_never_leaks_to_next_hero(self):
        w = self.w
        w.pin_panel()
        w.inspect(ring("Amber Band", 10), True)
        w.inspect(ring("Twilight Band", 35, "Level 46"))
        self.assertIn("Пока рано", w.overlay.message)
        self.append(level(46))
        w.poll()
        self.assertNotIn("Пока рано", w.overlay.message)
        self.assertIn("+25", w.overlay.message)
        self.append(LOGIN, level(20, "Beta"))
        w.poll()
        self.assertIsNone(self.s.candidate)
        self.assertFalse(self.s.items)
        self.assertNotIn("Twilight Band", w.overlay.message)
        self.assertFalse(
            any(b.isVisible() and b.text() == "Уже надето" for b in w.overlay.findChildren(QPushButton))
        )

    def test_empty_guide_and_log_all_pages(self):
        self.w.s = Session(self.dir / "fresh", self.dir / "missing", self.dir / "nowhere.txt")
        for tab in self.w.tabs:
            tab.click()
            self.app.processEvents()
        self.assertTrue(self.w.s.snap["error"])
        self.assertIsNone(self.w.s.stage)
        self.assertEqual(upcoming(self.w.s), "")

    def test_campaign_opens_correct_row_without_completing_or_skipping_a_detour(self):
        self.append("[SCENE] Set Source [The Drowned City]")
        w = self.w
        w.poll()
        w.resize(925, 635)
        w.go(4)
        self.app.processEvents()
        body = w.view.widget()
        assert body is not None
        labels = [
            label.text()
            for label in body.findChildren(QLabel)
            if label.isVisible() and label.mapTo(w.view, QPoint()).y() < w.view.height()
        ]
        self.assertIn("The Drowned City", labels)
        self.assertIn("Apex of Filth", labels)
        self.assertTrue(any("The Molten Vault" in value for value in labels))
        self.assertTrue(any("Верстак" in value for value in labels))
        box = body.findChild(QCheckBox, "quest3.11")
        assert box is not None
        next(b for b in body.findChildren(QPushButton) if b.text() == "Показать в списке").click()
        self.app.processEvents()
        for key in ("quest3.11", "quest3.12", "quest3.13"):
            tag = body.findChild(QCheckBox, key)
            assert tag is not None
            self.assertLess(tag.mapTo(w.view, QPoint()).y(), w.view.height() - tag.height())
            self.assertGreaterEqual(tag.mapTo(w.view, QPoint()).y(), 0)
        self.assertEqual(self.s.checks, {})
        box.click()
        self.app.processEvents()
        self.assertEqual(self.s.checks, {"quest3.11": True})
        self.assertEqual(self.s.qkey, "quest3.13")
        self.assertEqual(Session(self.dir, self.dir, self.log).checks, {"quest3.11": True})
        w.show_quest("quest3.12")
        task = w.view.findChild(QCheckBox, "quest3.12")
        assert task is not None
        container = task.parentWidget()
        assert container is not None
        self.assertGreaterEqual(container.mapTo(w.view, QPoint()).y(), 0)

    def test_campaign_filters_never_show_an_unrelated_action(self):
        self.append("[SCENE] Set Source [The Drowned City]")
        w = self.w
        w.poll()
        w.go(4)

        def texts():
            self.app.processEvents()
            return [obj.text() for obj in w.view.findChildren(QLabel) if obj.isVisible()]

        def choose(option):
            combo = next(
                c
                for c in w.view.findChildren(QComboBox)
                if c.isVisible() and c.accessibleName() == "Задачи кампании"
            )
            combo.activated.emit(combo.findData(option))
            self.app.processEvents()

        choose("league")
        self.assertNotIn("The Drowned City", texts())
        self.assertIn("Azak Village", texts())
        self.assertEqual(len(w.view.findChildren(QCheckBox)), 5)
        self.assertIsNotNone(w.view.findChild(QCheckBox, "quest3.58"))
        self.assertFalse(
            any(b.isVisible() and b.text() == "Отметить шаг" for b in w.view.findChildren(QPushButton))
        )
        choose("rewards")
        self.assertNotIn("Azak Village", texts())
        self.assertNotIn("The Drowned City", texts())
        self.assertIn("The Molten Vault", texts())
        choose("league")
        w.set_act(6)
        self.assertTrue(any("нет заданий лиги" in item for item in texts()))
        next(b for b in w.view.findChildren(QPushButton) if b.text() == "Показать все задачи").click()
        self.app.processEvents()
        self.assertEqual(w.act_choice, 6)
        self.assertEqual(w.quest_filter, "all")
        self.assertEqual(len(w.view.findChildren(QCheckBox)), len(tasks(6)))
        self.assertEqual(self.s.checks, {})

    def test_preview_and_filters_use_stable_keys_across_acts(self):
        for act in range(1, 7):
            rows = tasks(act)
            checks = {key: True for key, _ in rows}
            self.assertFalse(campaign_rows(rows, checks, "todo"))
            self.assertEqual(campaign_preview(rows, "missing", {}), (None, []))
            for i, (k, task) in enumerate(rows):
                remaining = rows[i + 1 :]
                expected = next((r for _, r in remaining if r[3] == "route"), None)
                self.assertEqual(campaign_preview(rows, k, {})[0], expected)
                self.assertEqual(campaign_preview(rows, k, checks), (None, []))
                self.assertEqual(
                    (k, task) in campaign_rows(rows, {}, "rewards"), bool(task[2]) and task[3] != "league"
                )
        upcoming_task, optional = campaign_preview(
            tasks(3), "quest3.11", {"quest3.12": True, "quest3.13": True}
        )
        self.assertEqual(optional, [])
        assert upcoming_task is not None
        self.assertEqual(upcoming_task[0], "Ziggurat Encampment")

    def test_switch_all_key_hints_and_modes(self):
        self.assertEqual(self.w.hot, ("F3", "F6", "F9", "F7"))
        self.w.setting("alt", True)
        self.assertEqual(self.w.hot, ("Alt+Q", "Alt+E", "Alt+W", "Alt+T"))
        self.assertIn("Alt+Q", self.w.help.text())
        for _ in range(5):
            self.w.shortcut("cycle")
        self.assertEqual(self.w.overlay.mode, 0)
        self.w.setting("alt", False)
        self.assertIn("F3", self.w.help.text())

    def test_rebind_compare_and_second_slot_and_restore_key(self):
        w = self.w
        w.go(5)
        box = next(q for q in w.view.findChildren(QComboBox) if q.accessibleName() == "Клавиша сравнения")
        self.assertEqual(box.currentData(), "F3")
        self.assertEqual(Hotkeys.bindings(w.s.data)[4101], ("F3", False, "inspect"))
        self.assertEqual(Hotkeys.bindings(w.s.data)[4105], ("F3", True, "inspect"))
        self.assertNotIn("F5", {key for key, _, _ in Hotkeys.bindings(w.s.data).values()})
        box.activated.emit(box.findData("F2"))
        self.app.processEvents()
        self.assertEqual(w.hot[0], "F2")
        self.assertIn("F2", w.help.text())
        restored = Session(self.dir, self.dir, self.log)
        self.assertEqual(Hotkeys.bindings(restored.data)[4105], ("F2", True, "inspect"))
        self.assertEqual(Hotkeys.bindings({"compare_key": "F6"})[4101], ("F3", False, "inspect"))
        self.assertEqual(Hotkeys.bindings({"compare_key": "F4", "alt": True}), Hotkeys.ALT)

    def test_compact_navigation_preserves_destinations_and_full_hero(self):
        name = "СтранствующийПутешественник"
        self.append(LOGIN, level(41, name))
        self.w.poll()
        self.w.resize(925, 635)
        self.app.processEvents()
        self.assertTrue(self.w.compact)
        self.assertTrue(all(tab.accessibleName() and tab.toolTip() for tab in self.w.tabs))
        hero = self.w.view.findChild(Landscape)
        assert hero is not None
        self.assertEqual(hero.head.toolTip(), name)
        self.assertIn("…", hero.head.text())
        self.w.tabs[1].click()
        self.w.resize(1150, 865)
        self.app.processEvents()
        self.assertFalse(self.w.compact)
        self.assertEqual(self.w.page, 1)
        self.assertTrue(self.w.tabs[1].isChecked())
        self.assertIn("Дерево", self.w.tabs[1].text())

    def test_direct_hud_selection_keeps_panel_on_screen(self):
        hud = self.w.overlay
        self.w.pin_panel()
        hud.anchor = hud.screen().availableGeometry().bottomRight()
        for i in (3, 2, 4, 1, 0):
            button = next(
                w for w in hud.findChildren(QPushButton) if w.isVisible() and w.text() == hud.MODES[i]
            )
            button.click()
            self.app.processEvents()
            self.assertEqual(hud.mode, i)
            self.assertTrue(hud.screen().availableGeometry().contains(hud.geometry()))

    def test_no_hotkeys_for_a_guide_in_other_window(self):
        with patch("overlay.ctypes.WinDLL") as api:
            hot = Hotkeys(self.w)
            try:
                for title, expected in (
                    ("Path of Exile 2", True),
                    ("Path of Exile 2 - Builds - Browser", False),
                    ("Waystone", False),
                ):

                    def fake_title(_h, buf, _length, caption=title):
                        buf.value = caption
                        return len(caption)

                    api.return_value.GetWindowTextW.side_effect = fake_title
                    self.assertEqual(hot.in_game(), expected)
            finally:
                hot.stop()

    @unittest.skipUnless(
        os.environ.get("WAYSTONE_NATIVE_CHECK") == "1" and sys.platform == "win32",
        "Windows registration check explicitly enabled during release",
    )
    def test_register_and_dispatch_to_our_hidden_window_only(self):
        # No SendInput, keyboard hooks, game interaction, or clipboard access.
        from ctypes import wintypes

        hot = Hotkeys(self.w)
        calls = []
        hot.in_game = lambda: True
        shortcut = patch.object(self.w, "shortcut", side_effect=lambda *args: calls.append(args))
        shortcut.start()
        self.addCleanup(shortcut.stop)
        try:
            hot.enable(True)
            self.assertEqual(hot.busy, [])
            for n in hot.bound:
                ok = hot.api.PostMessageW(wintypes.HWND(hot.handle), 0x0312, n, 0)
                self.assertTrue(ok)
            for _ in range(6):
                self.app.processEvents()
            self.assertEqual(calls, [(act, shift) for _, shift, act in hot.BINDINGS.values()])
        finally:
            hot.stop()


if __name__ == "__main__":
    unittest.main()
