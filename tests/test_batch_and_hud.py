"""Windows UI tests on generated logs. No real clipboard, hotkeys or game input."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

import wardrobe
from design import QSS, hud_font
from rehearsal import BLADE, fixture, ring
from session import Session
from visual_check import hidden, settle


class KitInGame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Waystone QA"])
        assert isinstance(cls.app, QApplication)
        cls.app.setQuitOnLastWindowClosed(False)
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(QSS)

    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(home)
        self.planner, self.log = fixture(self.root)
        self.w = self.enterContext(hidden(self.root, self.planner, self.log))
        self.s = self.w.s
        self.w.pin_panel()
        self.w.go(3)
        self.k = self.w.kit
        self.clip = Mock()
        self.enterContext(patch("waystone.QApplication.clipboard", return_value=self.clip))
        self.keys = Mock()
        self.keys.in_game.return_value = True
        self.keys.active = True
        self.keys.busy = []
        self.keys.api.GetAsyncKeyState.return_value = 0x8000
        self.keys.api.GetClipboardSequenceNumber.return_value = 411
        self.keys.api.GetClipboardOwner.return_value = 0
        self.w.keys = self.keys

    def trigger(self, text):
        self.clip.text.return_value = text
        self.k.changed()
        settle()

    def activate(self):
        self.k.start()
        # Inject only a mock; production uses dataChanged during the opted-in interval.
        self.k.clip = self.clip
        self.assertTrue(self.k.active)

    def test_single_read_per_manual_copy_only_in_game(self):
        self.trigger("unrelated")
        self.activate()
        self.keys.in_game.return_value = False
        self.trigger("outside")
        self.keys.in_game.return_value = True
        self.keys.api.GetAsyncKeyState.return_value = 0
        self.trigger("no keyboard gesture")
        self.clip.text.assert_not_called()
        self.keys.api.GetAsyncKeyState.return_value = 0x8000
        self.trigger(ring("First Ring", 15))
        self.trigger("duplicate notification")
        self.assertEqual(self.clip.text.call_count, 1)
        self.keys.api.GetAsyncKeyState.return_value = 0
        self.k.release()
        self.keys.api.GetAsyncKeyState.return_value = 0x8000
        self.trigger("old sequence")
        self.assertEqual(self.clip.text.call_count, 1)
        self.keys.api.GetClipboardSequenceNumber.return_value = 412
        self.trigger(ring("Second Ring", 23))
        self.assertEqual(self.clip.text.call_count, 2)
        self.assertEqual(set(self.k.items), {"Ring1", "Ring2"})
        self.assertNotIn("Ring1", self.s.items)
        self.k.expire()
        self.assertFalse(self.k.active)
        self.clip.dataChanged.disconnect.assert_called_once()
        self.trigger("after timeout")
        self.assertEqual(self.clip.text.call_count, 2)
        self.assertEqual(len(self.k.items), 2)
        self.k.cancel()
        self.assertFalse(self.k.items)

    def test_owner_outside_foreground_is_rejected(self):
        self.activate()
        self.keys.api.GetClipboardOwner.return_value = 123
        self.keys.api.GetForegroundWindow.return_value = 456

        def process(handle, target):
            target._obj.value = handle

        self.keys.api.GetWindowThreadProcessId.side_effect = process
        self.trigger("wrong origin")
        self.clip.text.assert_not_called()
        self.keys.api.GetForegroundWindow.return_value = 123
        self.trigger(ring("Assigned", 33))
        self.assertEqual(self.k.items["Ring1"]["name"], "Assigned")

    def test_change_of_hero_disarms_and_discards_unapplied_gear(self):
        self.activate()
        self.trigger(ring("Tentative", 22))
        with self.log.open("ab") as stream:
            for body in (
                "Connected to test.login.pathofexile2.com in 21ms.",
                ": Other (Warrior) is now level 20",
            ):
                stream.write(f"2026/12/13 09:00:12 101 3ef23181 [INFO Client 7] {body}\n".encode())
        self.w.poll()
        self.assertFalse(self.k.active or self.k.items or self.s.items)
        self.assertEqual(self.s.snap["name"], "Other")
        self.trigger("ignored")
        self.assertEqual(self.clip.text.call_count, 1)

    def test_f9_and_closing_panel_stop_the_series(self):
        self.activate()
        self.w.game = True
        self.w.shortcut("toggle")
        self.assertFalse(self.k.active)
        self.activate()
        self.w.close_hud()
        self.assertFalse(self.k.active)
        self.trigger("outside")
        self.clip.text.assert_not_called()

    def test_copy_duplicates_rejection_and_unknowns(self):
        self.activate()
        self.k.add("a message that must not be saved")
        self.k.add(ring("Too Late", 30).replace("Level 10", "Level 72"))
        self.assertFalse(self.k.items)
        self.k.add(ring("A", 23))
        self.k.add(ring("A", 23))
        self.k.add(ring("B", 52))
        self.k.add(ring("C", 53))
        self.assertEqual([v["name"] for v in self.k.items.values()], ["A", "B"])
        self.assertNotIn("message", self.k.last)
        self.k.add(BLADE)
        self.assertEqual(self.k.items["Weapon1"]["name"], "Oak Edge")

    def test_saved_transparency_and_sizes_leave_text_opaque(self):
        self.assertEqual(hud_font(), "Golos Text")
        panel = self.w.overlay
        for scale in ("small", "normal", "large"):
            self.w.setting("hud_scale", scale)
            for a in (0, 15, 28, 35, 45):
                self.w.setting("hud_transparency", a)
                settle()
                image = panel.grab().toImage()
                self.assertLessEqual(abs(image.pixelColor(6, 45).alpha() - round(255 * (1 - a / 100))), 1)
                self.assertEqual(panel.windowOpacity(), 1)
                self.assertTrue(
                    any(
                        q.font().family() == "Golos Text" for q in panel.findChildren(QLabel) if q.isVisible()
                    )
                )
                self.assertTrue(panel.screen().availableGeometry().contains(panel.geometry()))
        again = Session(self.root, self.planner, self.log)
        self.assertEqual(again.data["hud_transparency"], 45)
        self.assertEqual(again.data["hud_scale"], "large")
        next(
            b
            for b in panel.findChildren(QPushButton)
            if b.isVisible() and b.accessibleName() == "Прозрачность фона"
        ).click()
        self.assertEqual(self.s.data["hud_transparency"], 0)
        self.clip.text.assert_not_called()

    def test_review_slots_cannot_use_stale_character(self):
        self.activate()
        self.k.add(BLADE)
        self.k.stop()
        self.assertEqual(self.k.context, self.s.context)
        with self.assertRaises(ValueError):
            self.s.equip_many(self.k.items, ("different",))
        self.assertFalse(self.s.items)
        self.s.set_sheet({"weapon_set": 2, "cold": 66})
        self.assertEqual(wardrobe.preferred_slot(self.k.items["Weapon1"], {}, self.s), "Weapon2")
