"""Replay panel controls in hidden Qt windows with a disposable profile and log."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton
from test_journey_session import LOGIN, level

from overlay import Hotkeys
from rehearsal import fixture, ring
from session import SAVE_ERROR, read_profile
from visual_check import QSS, hidden, settle


class OverlayControl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Waystone panel QA"])
        assert isinstance(cls.app, QApplication)
        cls.app.setQuitOnLastWindowClosed(False)
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(QSS)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plan, self.log = fixture(self.root)
        self.clip = Mock()
        self.clip.text.return_value = ""
        self.enterContext(patch("waystone.QApplication.clipboard", return_value=self.clip))
        self.enterContext(patch.object(Hotkeys, "__init__", side_effect=AssertionError("native hotkeys")))
        self.enterContext(patch("tracking.discover_log", side_effect=AssertionError("game log")))
        self.enterContext(patch("guide_fetch.fetch", side_effect=AssertionError("network")))

    def window(self):
        return hidden(self.root, self.plan, self.log)

    def game(self, w, active=True):
        self.assertIsNone(w.keys)
        w.game = active
        w.visibility()
        settle()

    def panel(self, w, *, enabled, visible):
        settle()
        self.assertTrue(w.panel_button.isVisible())
        self.assertTrue(w.panel_button.isCheckable())
        self.assertIs(w.panel_button.isChecked(), enabled)
        self.assertIs(w.s.data.get("auto_hud", True), enabled)
        self.assertIs(w.overlay.isVisible(), visible)

    def checkbox(self, w, title):
        settle()
        return next(c for c in w.view.findChildren(QCheckBox) if c.isVisible() and title in c.text())

    def emit(self, w, event, kind="INFO"):
        with self.log.open("ab") as stream:
            stream.write(f"2026/12/13 10:20:30 101 3ef23181 [{kind} Client 7] {event}\n".encode())
        w.poll()
        settle()

    def arrive(self, w, zone):
        self.emit(w, f"[SCENE] Set Source [{zone}]")
        self.assertEqual(w.s.snap["zone"], zone)

    def test_header_tracks_game_preference_even_on_desktop(self):
        with self.window() as w:
            w.resize(925, 635)
            self.panel(w, enabled=True, visible=False)
            self.assertIn("F9", w.panel_button.toolTip())
            self.game(w)
            self.panel(w, enabled=True, visible=True)
            self.game(w, False)
            self.panel(w, enabled=True, visible=False)
            w.panel_button.click()
            self.panel(w, enabled=False, visible=False)
            self.assertIs(read_profile(w.s.path)["auto_hud"], False)
            self.game(w)
            self.panel(w, enabled=False, visible=False)
            w.go(5)
            box = self.checkbox(w, "Показывать панель")
            self.assertFalse(box.isChecked())
            box.click()
            self.panel(w, enabled=True, visible=True)
            self.assertIs(read_profile(w.s.path)["auto_hud"], True)
            self.clip.text.assert_not_called()

    def test_key_choices_keep_visibility_and_placement_distinct(self):
        with self.window() as w:
            for alternate, bindings, key in ((False, Hotkeys.FN, "F9"), (True, Hotkeys.ALT, "W")):
                with self.subTest(alternate=alternate):
                    w.setting("alt", alternate)
                    self.assertIn((key, False, "toggle"), bindings.values())
                    self.assertIn((key, True, "dock"), bindings.values())
                    self.assertIn(w.hot[2], w.panel_button.toolTip())
                    self.assertEqual(w.dock_hotkey, "Alt+Shift+W" if alternate else "Shift+F9")
            self.clip.text.assert_not_called()

    def test_f9_off_survives_item_actions_mode_login_and_restart(self):
        with self.window() as w:
            self.game(w)
            w.shortcut("toggle")
            self.panel(w, enabled=False, visible=False)
            self.clip.text.return_value = ring("Copper", 42)
            for action in ("inspect", "save", "cycle", "dock"):
                with self.subTest(action=action):
                    w.shortcut(action)
                    self.panel(w, enabled=False, visible=False)
            self.assertEqual(self.clip.text.call_count, 2)
            self.assertEqual(w.s.items["Ring1"]["name"], "Copper")
            self.emit(w, LOGIN)
            self.assertTrue(w.s.awaiting_hero)
            self.panel(w, enabled=False, visible=False)
            self.emit(w, level(42, "Mira"))
            self.assertEqual(w.s.snap["name"], "Mira")
            self.arrive(w, "Kingsmarch")
            self.panel(w, enabled=False, visible=False)
        with self.window() as w:
            self.game(w)
            self.panel(w, enabled=False, visible=False)
            w.shortcut("toggle")
            self.panel(w, enabled=True, visible=True)
            self.assertIs(read_profile(w.s.path)["auto_hud"], True)

    def test_desktop_preview_does_not_reenable_the_game_panel(self):
        with self.window() as w:
            w.panel_button.click()
            w.preview_button.click()
            self.panel(w, enabled=False, visible=True)
            self.game(w)
            self.panel(w, enabled=False, visible=False)
            self.game(w, False)
            self.panel(w, enabled=False, visible=True)
            w.close_hud()
            self.panel(w, enabled=False, visible=False)
            self.assertFalse(w.preview_button.isChecked())
            self.game(w)
            self.panel(w, enabled=False, visible=False)
            self.assertIs(read_profile(w.s.path)["auto_hud"], False)

    def test_town_and_hideout_keep_the_saved_position_for_combat(self):
        with self.window() as w:
            self.game(w)
            hud = w.overlay
            home = w.screen().availableGeometry().topLeft() + QPoint(41, 0)
            saved = [home.x(), home.y()]
            # Exercise the save handler directly, without synthesizing a drag.
            hud._save_position(home, w.screen())
            self.assertIs(w.s.data.get("hud_auto_dock", True), True)
            for zone in ("Kingsmarch", "Убежище гильдии"):
                with self.subTest(zone=zone):
                    self.arrive(w, zone)
                    self.assertTrue(hud.docked)
                    self.assertNotEqual(hud.pos(), home)
                    if zone == "Kingsmarch":
                        hud._save_position(hud.pos() + QPoint(6, 0), w.screen())
                    self.assertEqual(hud.anchor, home)
                    self.arrive(w, "Whakapanu Island")
                    self.assertFalse(hud.docked)
                    self.assertEqual(hud.pos(), home)
                    self.assertEqual(hud.anchor, home)
                    self.assertEqual(w.s.data["pos"], saved)
                    profile = read_profile(w.s.path)
                    self.assertEqual(profile["pos"], saved)
                    self.assertEqual(profile["dock_offset"], [6, 0])
            self.clip.text.assert_not_called()

    def test_manual_position_lasts_until_a_different_zone(self):
        with self.window() as w:
            self.game(w)
            hud = w.overlay
            self.arrive(w, "Kingsmarch")
            self.assertTrue(hud.docked)
            w.shortcut("dock")
            self.assertFalse(hud.docked)
            self.emit(w, level(42, "Demo"))
            self.emit(w, 'Generating level 42 area "G4_1" with seed 102', "DEBUG")
            self.assertEqual(w.s.snap["zone"], "")
            self.arrive(w, "Kingsmarch")
            self.assertFalse(hud.docked)
            self.arrive(w, "Guild Hideout")
            self.assertTrue(hud.docked)
            self.arrive(w, "Whakapanu Island")
            self.assertFalse(hud.docked)
            w.shortcut("dock")
            self.assertTrue(hud.docked)
            self.emit(w, 'Generating level 40 area "G3_1" with seed 103', "DEBUG")
            self.assertTrue(hud.docked)
            self.arrive(w, "Jungle Ruins")
            self.assertFalse(hud.docked)
            self.panel(w, enabled=True, visible=True)
            self.clip.text.assert_not_called()

    def test_hud_button_can_move_back_and_forth_with_hotkeys_disabled(self):
        with self.window() as w:
            w.setting("keys", False)
            self.game(w)
            self.arrive(w, "Whakapanu Island")
            for docked in (False, True):
                button = w.overlay.findChild(QPushButton, "hudDock")
                assert button is not None
                self.assertTrue(button.isVisible() and button.isEnabled())
                self.assertIs(button.isChecked(), docked)
                self.assertNotIn("F9", button.toolTip())
                button.click()
                settle()
                self.assertIs(w.overlay.docked, not docked)
                self.panel(w, enabled=True, visible=True)
            self.clip.text.assert_not_called()

    def test_auto_dock_can_be_disabled_independently_of_manual_placement(self):
        with self.window() as w:
            self.game(w)
            self.arrive(w, "Kingsmarch")
            w.go(5)
            box = self.checkbox(w, "Перемещать панель")
            self.assertTrue(box.isChecked())
            box.click()
            self.assertFalse(w.overlay.docked)
            w.shortcut("dock")
            self.assertTrue(w.overlay.docked)
            self.assertIs(read_profile(w.s.path)["hud_auto_dock"], False)
        with self.window() as w:
            self.game(w)
            self.arrive(w, "Guild Hideout")
            self.assertFalse(w.overlay.docked)
            self.panel(w, enabled=True, visible=True)
            w.go(5)
            box = self.checkbox(w, "Перемещать панель")
            self.assertFalse(box.isChecked())
            box.click()
            self.assertTrue(w.overlay.docked)
            self.assertIs(read_profile(w.s.path)["hud_auto_dock"], True)

    def test_write_error_is_visible_and_does_not_corrupt_the_previous_profile(self):
        with self.window() as w:
            self.game(w)
            self.assertTrue(w.s.save())
            original = w.s.path.read_bytes()
            with patch("session.save_json", side_effect=OSError("disk full")):
                w.panel_button.click()
                settle()
            self.assertEqual(w.s.path.read_bytes(), original)
            self.assertEqual(w.s.warning, SAVE_ERROR)
            self.assertTrue(any(q.isVisible() and SAVE_ERROR in q.text() for q in w.findChildren(QLabel)))
            self.panel(w, enabled=True, visible=True)
            w.panel_button.click()
            self.panel(w, enabled=False, visible=False)
            self.assertFalse(w.s.warning)
            self.assertIs(read_profile(w.s.path)["auto_hud"], False)

    def test_windowed_game_uses_its_own_center_and_preserves_comparison(self):
        with self.window() as w:
            self.game(w)
            hud = w.overlay
            w.game_rect = QRect(132, 76, 1280, 720)
            self.arrive(w, "Whakapanu Island")
            self.assertEqual(hud.pos(), QPoint(154, 206))
            w.inspect(ring("Old", 10), True)
            w.inspect(ring("New", 35))
            settle()
            current = w.s.candidate
            self.assertIsNotNone(current)
            saved = w.s.path.read_bytes()
            w.shortcut("dock")
            settle()
            self.assertEqual(hud.pos(), QPoint(132 + (1280 - hud.width()) // 2, 90))
            self.assertIs(w.s.candidate, current)
            self.assertEqual(hud.kind, "comparison")
            self.assertEqual(w.s.path.read_bytes(), saved)
            for scale in ("small", "normal", "large"):
                w.setting("hud_scale", scale)
                settle()
                self.assertEqual(hud.pos(), QPoint(132 + (1280 - hud.width()) // 2, 90))
                self.assertTrue(w.game_rect.contains(hud.geometry()))
            w.game_rect = QRect(36, 0, 1600, 900)
            hud.clamp()
            self.assertEqual(hud.pos(), QPoint(36 + (1600 - hud.width()) // 2, 14))
            self.clip.text.assert_not_called()

    def test_independent_positions_survive_restart_and_can_be_reset(self):
        home = QPoint(111, 123)
        with self.window() as w:
            self.game(w)
            w.game_rect = QRect(0, 0, 1366, 768)
            hud = w.overlay
            hud._save_position(home, w.screen())
            self.arrive(w, "Kingsmarch")
            hud._save_position(QPoint(440, 68), w.screen())
            self.assertEqual(hud.pos(), QPoint(440, 68))
        with self.window() as w:
            self.game(w)
            w.game_rect = QRect(0, 0, 1366, 768)
            self.arrive(w, "Guild Hideout")
            self.assertEqual(w.overlay.pos(), QPoint(440, 68))
            self.arrive(w, "Whakapanu Island")
            self.assertEqual(w.overlay.pos(), home)
            w.reset_panel()
            self.assertEqual(w.overlay.pos(), QPoint(22, 130))
            self.arrive(w, "Kingsmarch")
            self.assertEqual(w.overlay.pos(), QPoint(489, 14))
            profile = read_profile(w.s.path)
            self.assertNotIn("pos", profile)
            self.assertNotIn("dock_offset", profile)

    def test_clicking_the_title_and_crossing_zones_during_a_drag_do_not_move_the_anchor(self):
        with self.window() as w:
            self.game(w)
            hud = w.overlay
            event = Mock()
            event.button.return_value = Qt.MouseButton.LeftButton
            event.globalPosition.return_value.toPoint.return_value = hud.pos() + QPoint(13, 11)
            home = hud.anchor
            hud.mousePressEvent(event)
            hud.mouseReleaseEvent(event)
            self.assertNotIn("pos", w.s.data)
            hud.mousePressEvent(event)
            hud.move(hud.pos() + QPoint(20, 15))
            self.arrive(w, "Kingsmarch")
            hud.mouseReleaseEvent(event)
            self.assertTrue(hud.docked)
            self.assertEqual(hud.anchor, home)
            self.assertNotIn("dock_offset", w.s.data)
            self.assertNotIn("pos", w.s.data)

    def test_title_close_stays_temporary_and_f9_recovers_it(self):
        with self.window() as w:
            self.game(w)
            w.close_hud()
            self.assertFalse(w.overlay.isVisible())
            self.assertFalse(w.panel_button.isChecked())
            self.assertNotIn("auto_hud", w.s.data)
            w.shortcut("cycle")
            self.assertFalse(w.overlay.isVisible())
            w.shortcut("toggle")
            self.panel(w, enabled=True, visible=True)
