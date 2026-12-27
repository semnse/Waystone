"""Exercise the exact F5 dispatch with isolated USER32/clipboard doubles, never sending actual input."""

import ctypes
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication, QLabel
from test_journey_session import LOGIN, level, ring

import point_compare as pc
from overlay import Hotkeys
from rehearsal import BLADE, fixture
from visual_check import hidden, settle

LIFE = """Item Class: Life Flasks
Rarity: Magic
Gargantuan Life Flask
--------
Recovers 710 Life over 5 Seconds
Consumes 10 of 70 Charges on use
Currently has 30 Charges
--------
Requires: Level 40
--------
Item Level: 43
--------
25% increased Charges gained"""
FIND = LIFE.replace("710", "840").replace("over 5", "over 4").replace("of 70", "of 60")
MANA = LIFE.replace("Life", "Mana").replace("710", "271").replace("over 5", "over 2.5")
STALE = (
    BLADE.replace("Two Hand Swords", "Wands")
    .replace("Oak Edge", "Storm Spire")
    .replace("Corroded Longsword", "Withered Wand")
)


class DirectF5(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Manual copy QA"])
        assert isinstance(cls.app, QApplication)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        p = Path(self.enterContext(tempfile.TemporaryDirectory()))
        plan, self.log = fixture(p)
        self.w = self.enterContext(hidden(p, plan, self.log))
        self.s = self.w.s
        self.w.pin_panel()
        self.w.inspect(BLADE, True)
        self.w.inspect(LIFE, True)
        self.w.inspect(MANA, True)
        self.w.inspect(STALE)
        self.assertEqual(self.s.slot, "Weapon1")
        assert self.s.candidate
        self.assertEqual(self.s.candidate["name"], "Storm Spire")
        self.qt_clip = self.enterContext(patch("waystone.QApplication.clipboard")).return_value
        self.qt_clip.text.return_value = STALE
        self.user = u = Mock()
        self.kernel = k = Mock()
        with patch.object(pc.c, "WinDLL", side_effect=[u, k]):
            self.w.point.backend = pc.GameCopy(15)
        u.GetForegroundWindow.return_value = 101
        u.GetAsyncKeyState.return_value = 0
        u.GetClipboardOwner.return_value = 101
        u.WindowFromPoint.return_value = 101
        u.GetClipboardSequenceNumber.return_value = 28
        u.SendInput.return_value = 4
        k.OpenProcess.return_value = 12
        self.exe = "PathOfExileSteam.exe"
        self.caption = "Path of Exile 2"

        def get_pid(h, ref):
            ref._obj.value = {101: 121, 111: 121, 202: 223}.get(h, 0)
            return 1

        def title(h, buffer, size):
            buffer.value = self.caption
            return len(self.caption)

        def query(*args):
            args[2].value = "C:\\Games\\Path of Exile 2\\" + self.exe
            return 1

        u.GetWindowThreadProcessId.side_effect = get_pid
        u.GetWindowTextW.side_effect = title
        k.QueryFullProcessImageNameW.side_effect = query
        self.fill(STALE, 28)

    def fill(self, text, serial=29):
        raw = (text + "\x00").encode("utf-16-le")
        self.buffer = ctypes.create_string_buffer(raw)
        self.kernel.GlobalSize.return_value = len(raw)
        self.kernel.GlobalLock.return_value = ctypes.addressof(self.buffer)
        self.user.GetClipboardSequenceNumber.return_value = serial
        self.user.GetClipboardData.return_value = 35

    def press(self):
        self.w.shortcut("inspect")
        self.w.point.timer.stop()

    def labels(self):
        settle()
        return " ".join(w.text() for w in self.w.overlay.findChildren(QLabel) if w.isVisible())

    def test_f3_fresh_item_only_reaches_exchange_once_after_user_copy(self):
        import json

        from test_loot import RICH

        self.s.data["trade_exchange"] = True
        request = Mock()
        self.w.exchange.load = request
        with patch("loot_prices.league_for", return_value="Test League"):
            self.press()
            self.w.point.observe()
            request.assert_not_called()
            self.fill(RICH)
            self.w.point.observe()
            self.w.point.observe()
            self.w.refresh_screen()
            request.assert_called_once()
            sent = json.loads(request.call_args.args[0].body)
            self.assertEqual(
                sent["query"]["filters"]["type_filters"]["filters"]["category"]["option"], "accessory.ring"
            )
            self.assertNotIn("name", sent["query"])
            self.user.GetClipboardData.assert_called_once()
            self.user.SendInput.assert_called_once()
            self.qt_clip.text.assert_not_called()

    def test_life_flask_not_stale_wand_after_one_manual_press(self):
        self.press()
        self.assertIsNone(self.s.candidate)
        self.assertEqual(self.s.slot, "")
        self.w.point.observe()
        self.user.GetClipboardData.assert_not_called()
        self.fill(FIND)
        self.w.point.observe()
        self.w.point.observe()
        self.assertEqual(self.s.slot, "Flask1")
        r = self.s.comparison()
        assert r
        self.assertTrue(r["is_flask"])
        self.assertIn("Флакон жизни", self.labels())
        self.assertNotIn("Storm Spire", self.labels())
        self.assertIn("+130", self.labels())
        self.assertIn("+68", self.labels())
        self.assertEqual(self.s.items["Flask1"]["stats"]["recovery"], 710)
        self.user.GetClipboardData.assert_called_once_with(13)
        self.user.CloseClipboard.assert_called_once_with()
        self.kernel.GlobalUnlock.assert_called_once_with(35)
        self.user.SendInput.assert_called_once()
        self.qt_clip.text.assert_not_called()
        n, batch, width = self.user.SendInput.call_args.args
        self.assertEqual((n, width), (4, 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28))
        self.assertEqual(
            [(e.type, e.data.key.vk, e.data.key.flags) for e in batch],
            [(1, 17, 0), (1, 67, 0), (1, 67, 2), (1, 17, 2)],
        )

    def test_same_card_fresh_serial_and_reversed_slots(self):
        d = self.s.items
        d["Flask1"], d["Flask2"] = d["Flask2"], d["Flask1"]
        self.fill(LIFE, 28)
        self.press()
        self.fill(LIFE, 29)
        self.w.point.observe()
        self.assertEqual(self.s.slot, "Flask2")
        self.assertIn("Флакон жизни II", self.labels())
        self.press()
        self.fill(MANA, 30)
        self.w.point.observe()
        self.assertEqual(self.s.slot, "Flask1")
        self.assertIn("Флакон маны I", self.labels())
        self.assertEqual(self.user.SendInput.call_count, 2)
        self.assertEqual(self.user.GetClipboardData.call_count, 2)

    def test_one_point_f5_and_one_manual_copy_are_enough_for_first_comparison(self):
        self.press()
        self.fill(ring("Bright Find", 60))
        self.w.point.observe()
        self.assertNotIn("Ring1", self.s.items)
        self.qt_clip.text.return_value = ring("Old Band", 25)
        self.w.shortcut("save")
        self.assertIn("+35", self.labels())
        self.assertIn("Bright Find", self.labels())
        self.assertEqual(self.s.items["Ring1"]["name"], "Old Band")
        self.assertFalse(self.s.history)
        self.user.SendInput.assert_called_once()
        self.user.GetClipboardData.assert_called_once_with(13)
        self.qt_clip.text.assert_called_once()

    def test_no_change_timeout_stale_result_is_not_equippable(self):
        self.press()
        self.press()
        for _ in range(6):
            self.w.point.observe()
        with patch.object(pc, "monotonic", return_value=1e15):
            self.w.point.observe()
        self.fill(FIND)
        self.w.point.observe()
        self.user.SendInput.assert_called_once()
        self.user.GetClipboardData.assert_not_called()
        self.assertIsNone(self.s.candidate)
        self.assertIsNone(self.s.comparison())
        self.assertNotIn("Storm Spire", self.labels())
        self.assertIn("Нет новой вещи", self.labels())
        with self.assertRaises(ValueError):
            self.s.equip()

    def test_focus_lost_after_press(self):
        self.press()
        self.fill(FIND)
        self.user.GetForegroundWindow.return_value = 202
        self.w.point.observe()
        self.assertIsNone(self.s.candidate)
        self.user.GetClipboardData.assert_not_called()
        self.user.OpenClipboard.assert_not_called()

    def test_reject_foreign_clipboard_owner(self):
        self.press()
        self.fill(ring())
        self.user.GetClipboardOwner.return_value = 202
        self.w.point.observe()
        self.user.GetClipboardData.assert_not_called()
        self.user.CloseClipboard.assert_called_once_with()
        self.assertIn("другое приложение", self.labels())
        self.assertIsNone(self.s.candidate)

    def test_focus_title_cursor_executable_and_modifiers_must_match(self):
        for field, value in [("caption", "Path of Exile 2 - Guide"), ("exe", "somewhere.exe")]:
            with patch.object(self, field, value):
                self.press()
                self.assertIsNone(self.w.point.pending)
        for api, value in [
            ("WindowFromPoint", 202),
            ("GetAsyncKeyState", 0x8000),
            ("GetForegroundWindow", None),
            ("GetClipboardSequenceNumber", 0),
        ]:
            with patch.object(self.user, api, return_value=value):
                self.press()
                self.assertIsNone(self.w.point.pending)
        self.user.SendInput.assert_not_called()
        self.user.GetClipboardData.assert_not_called()

    def test_system_refusal_never_retries(self):
        self.user.SendInput.return_value = 0
        self.press()
        self.w.point.observe()
        self.assertIn("Сравнить из буфера", self.labels())
        self.user.SendInput.assert_called_once()
        self.assertIsNone(self.s.candidate)
        self.user.GetClipboardData.assert_not_called()

    def test_clipboard_busy_then_available_read_once(self):
        self.press()
        self.fill(FIND)
        self.user.OpenClipboard.side_effect = [False, False, True]
        for _ in range(4):
            self.w.point.observe()
        self.assertEqual(self.s.slot, "Flask1")
        self.user.SendInput.assert_called_once()
        self.user.GetClipboardData.assert_called_once()

    def test_invalid_text_or_missing_handle_never_retains_candidate(self):
        for serial in range(29, 33):
            self.press()
            self.fill("not an item and should not appear in UI", serial)
            if serial == 30:
                self.user.GetClipboardData.return_value = 0
            elif serial == 31:
                self.kernel.GlobalLock.return_value = 0
            elif serial == 32:
                self.kernel.GlobalSize.return_value = 1_000_000
            self.w.point.observe()
            self.assertIsNone(self.s.candidate)
            self.assertNotIn("should not appear", self.labels())
            self.assertNotIn("Storm Spire", self.labels())
        self.assertEqual(self.user.CloseClipboard.call_count, 4)
        self.assertEqual(self.user.GetClipboardData.call_count, 4)

    def test_login_during_copy_drops_the_card(self):
        self.press()
        with self.log.open("ab") as stream:
            for body in (LOGIN, level(10, "Next")):
                stream.write(f"2026/12/13 09:14:41 99 4242 [INFO Client 7] {body}\n".encode())
        self.fill(FIND)
        self.w.point.observe()
        self.assertEqual(self.s.snap["name"], "Next")
        self.assertIsNone(self.s.candidate)
        self.assertFalse(self.s.items)

    def test_explicit_manual_path_and_f6_distinct_from_comparison(self):
        self.w.setting("quick_f5", False)
        self.qt_clip.text.return_value = LIFE
        self.press()
        self.qt_clip.text.assert_called_once()
        self.assertEqual(self.s.slot, "Flask1")
        self.w.setting("quick_f5", True)
        self.w.inspect(ring("Right"), True, True)
        self.qt_clip.text.return_value = ring("Left")
        self.w.shortcut("save")
        self.assertEqual(self.s.items["Ring1"]["name"], "Left")
        self.assertEqual(self.s.items["Ring2"]["name"], "Right")
        self.user.SendInput.assert_not_called()

    def test_copy_series_disarmed_before_compare(self):
        self.w.kit.start()
        self.assertTrue(self.w.kit.active)
        self.press()
        self.assertFalse(self.w.kit.active)
        self.fill(FIND)
        self.w.point.observe()
        self.assertEqual(self.s.slot, "Flask1")
        self.assertFalse(self.w.kit.items)

    def test_native_filter_f5_reaches_backend_only_for_game(self):
        with patch("overlay.ctypes.WinDLL", return_value=self.user):
            keys = Hotkeys(self.w)
        self.addCleanup(keys.stop)
        keys.bound.append(4101)
        msg = pc.wt.MSG()
        msg.message = 0x0312
        msg.wParam = 4101
        self.assertTrue(keys.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg))[0])
        self.w.point.timer.stop()
        self.user.SendInput.assert_called_once()
        self.fill(FIND)
        self.w.point.observe()
        self.assertEqual(self.s.slot, "Flask1")

    def test_window_close_stops_both_pending_timers(self):
        self.w.shortcut("inspect")
        self.assertTrue(self.w.point.timer.isActive())
        self.assertTrue(self.w.overlay.timeout.isActive())
        self.w.close()
        self.assertFalse(self.w.point.timer.isActive())
        self.assertFalse(self.w.overlay.timeout.isActive())
        self.assertIsNone(self.w.point.pending)
