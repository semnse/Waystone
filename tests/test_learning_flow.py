"""Confirm real comparison workflows using only synthetic gear and an off-screen test window."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton

from rehearsal import BLADE, fixture, ring
from session import Session
from visual_check import hidden, settle

OLD = ring("Amber Band", 10)
FOUND = ring("Dawn Loop", 60)
SWORD = BLADE.replace("Oak Edge", "Sun Crest").replace("28-52", "48-62")


class LearningFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Learning flow QA"])
        assert isinstance(cls.app, QApplication)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plan, self.log = fixture(self.root)
        self.enterContext(patch("tracking.discover_log", side_effect=AssertionError("real log")))
        self.clip = self.enterContext(patch("waystone.QApplication.clipboard")).return_value
        self.w = self.enterContext(hidden(self.root, self.plan, self.log))
        self.assertIsNone(self.w.point.backend)
        self.s = self.w.s
        self.w.pin_panel()
        self.w.go(3)

    def reopen(self):
        return Session(self.root, self.plan, self.log)

    def shortcut(self, action, text, second=False):
        reads = self.clip.text.call_count
        self.clip.text.return_value = text
        self.w.shortcut(action, second)
        settle()
        self.assertEqual(self.clip.text.call_count, reads + 1)

    def click(self, label):
        settle()
        buttons = [
            b
            for b in self.w.overlay.findChildren(QPushButton)
            if b.isVisible() and label in (b.accessibleName(), b.text())
        ]
        self.assertEqual(len(buttons), 1, label)
        buttons[0].click()
        settle()

    def sample(self):
        result = self.s.comparison()
        assert result and result.get("sample")
        return result["sample"]

    def assert_learned(self, pair):
        self.assertEqual(len(self.s.history), 1)
        row = self.s.history[0]
        self.assertIs(row.get("auto"), True)
        self.assertIs(row["take"], True)
        self.assertEqual(row["id"], pair["id"])
        self.assertEqual(row["x"], pair["x"])
        self.assertNotIn("Dawn Loop", str(row))
        self.assertEqual(self.reopen().history, self.s.history)

    def test_mock_f5_then_f6_learns_one_confirmed_swap_without_a_vote(self):
        self.shortcut("save", BLADE)
        self.shortcut("inspect", SWORD)
        pair = self.sample()
        self.assertFalse(self.s.history)
        self.shortcut("save", SWORD)
        self.assert_learned(pair)
        self.assertEqual(self.s.history[0]["weapon_context"], "sword2:1")
        self.assertEqual(self.s.items["Weapon1"]["name"], "Sun Crest")
        self.w.undo_gear()
        self.assertEqual(self.s.items["Weapon1"]["name"], "Oak Edge")
        self.assertFalse(self.s.history or self.reopen().history)

    def test_default_hud_and_settings_switch_do_not_require_a_vote(self):
        self.w.inspect(OLD, True)
        self.w.inspect(FOUND)
        labels = [b.text() for b in self.w.overlay.findChildren(QLabel) if b.isVisible()]
        self.assertTrue(any("Учусь на заменах" in label for label in labels))
        buttons = [b.accessibleName() for b in self.w.overlay.findChildren(QPushButton) if b.isVisible()]
        self.assertNotIn("Взял бы", buttons)
        self.assertNotIn("Оставил бы", buttons)
        self.w.go(5)
        settle()
        switch = next(b for b in self.w.view.findChildren(QCheckBox) if "Учиться на" in b.text())
        self.assertTrue(switch.isChecked())
        switch.click()
        settle()
        self.assertFalse(self.reopen().auto_learn)
        self.w.inspect(FOUND)
        self.click("Взял бы")
        self.assertFalse(self.s.history[0].get("auto"))

    def test_old_comparison_or_a_moved_ring_does_not_teach(self):
        self.w.inspect(OLD, True)
        with patch("auto_learning.monotonic", return_value=1):
            self.w.inspect(FOUND)
        with patch("auto_learning.monotonic", return_value=602):
            self.w.inspect(FOUND, True)
        self.assertFalse(self.s.history)
        self.w.inspect(ring("Existing", 50), True, True)
        self.w.inspect(FOUND, second=True)
        self.w.equip()
        self.assertFalse(self.s.history)

    def test_twelve_confirmations_without_votes_actually_change_the_advice(self):
        def sword(name, offset, life):
            return (
                BLADE.replace("Oak Edge", name)
                .replace("28-52", f"{28 + offset}-{52 + offset}")
                .replace("+18% to Cold Resistance", f"Gain {life} Life per enemy killed")
            )

        s = self.s
        offset, life = 0, 45
        self.w.inspect(sword("First", offset, life), True)
        for i in range(12):
            offset += 5 + i % 6
            life -= 2 + i % 3
            s.examine(sword(f"Replacement {i}", offset, life))
            self.assertTrue(s.equip())
        self.assertEqual(len(s.history), 12)
        self.assertTrue(all(row.get("auto") and row.get("take") for row in s.history))
        candidate = sword("New find", offset + 7, life - 3)
        again = self.reopen()
        answer = again.examine(candidate)
        self.assertEqual(answer["personal"]["auto_count"], 12)
        self.assertEqual(answer["decision"]["source"], "Личная модель")
        self.assertEqual(answer["decision"]["action"], "take")
        risky = again.examine(candidate.replace("Level: 1", "Level: 99"))
        self.assertEqual(risky["decision"]["action"], "block")
        self.assertFalse(risky["personal"])
        self.assertTrue(again.clear_choices())
        ordinary = again.examine(candidate)
        self.assertEqual(ordinary["rows"], answer["rows"])
        self.assertEqual(ordinary["decision"]["action"], "keep")

    def test_changed_sheet_and_manual_correction_are_not_overwritten(self):
        self.w.inspect(OLD, True)
        self.w.inspect(FOUND)
        self.s.set_sheet({"cold": 83})
        self.w.equip()
        self.assertFalse(self.s.history)
        self.w.undo_gear()
        self.s.set_sheet({})
        self.w.inspect(FOUND)
        self.w.equip()
        self.w.inspect(OLD)
        result = self.s.comparison()
        assert result
        self.assertTrue(result["personal"]["automatic"])
        self.w.rate(True)
        self.w.undo_gear()
        self.assertEqual(len(self.s.history), 1)
        self.assertFalse(self.s.history[0].get("auto"))

    def test_hud_learns_only_the_selected_ring_and_undo_reverts_both_changes(self):
        self.w.inspect(OLD, True)
        self.w.inspect(ring("Moon Coil", 40), True, True)
        self.w.inspect(FOUND)
        first = self.sample()
        self.click("Кольцо II")
        second = self.sample()
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(second["x"], {"life": 20})
        self.assertFalse(self.s.history)
        self.click("Уже надето")
        self.assert_learned(second)
        self.assertEqual(self.s.items["Ring2"]["name"], "Dawn Loop")
        self.click("Отменить")
        self.assertEqual(self.s.items["Ring1"]["name"], "Amber Band")
        self.assertEqual(self.s.items["Ring2"]["name"], "Moon Coil")
        self.assertFalse(self.s.history or self.reopen().history)

    def test_browsing_empty_slot_standalone_save_and_changed_roll_are_not_votes(self):
        self.w.inspect(OLD)
        self.w.equip()
        self.w.inspect(ring("Moon Coil", 25), True)
        self.w.inspect(FOUND)
        self.w.inspect(ring("Dusk Loop", 42))
        self.assertFalse(self.s.history or self.reopen().history)
        self.w.inspect(ring("Dusk Loop", 43), True)
        self.assertEqual(self.s.items["Ring1"]["stats"]["life"], 43)
        self.w.inspect(FOUND)
        self.w.inspect(ring("Other Name", 60), True)
        self.assertEqual(self.s.items["Ring1"]["name"], "Other Name")
        self.assertFalse(self.s.history or self.reopen().history)

    def test_shift_f6_does_not_label_a_comparison_with_the_other_ring(self):
        self.w.inspect(OLD, True)
        self.w.inspect(ring("Moon Coil", 40), True, True)
        self.shortcut("inspect", FOUND)
        self.assertEqual(self.s.slot, "Ring1")
        self.shortcut("save", FOUND, second=True)
        self.assertEqual(self.s.items["Ring2"]["name"], "Dawn Loop")
        self.assertFalse(self.s.history or self.reopen().history)

    def test_partial_weapon_and_known_resistance_risk_do_not_train(self):
        self.w.inspect(BLADE, True)
        self.w.inspect(SWORD + "\n10% increased Attack Speed while on Full Life")
        result = self.s.comparison()
        assert result and result["limited"] and result["incomplete"]
        self.w.equip()
        self.assertFalse(self.s.history)
        self.w.inspect(OLD + "\n+20% to Cold Resistance", True)
        self.s.set_sheet({"cold": 78})
        self.w.inspect(FOUND + "\n+10% to Cold Resistance")
        result = self.s.comparison()
        assert result and result["decision"]["action"] == "block"
        self.w.equip()
        self.assertFalse(self.s.history or self.reopen().history)

    def test_manual_vote_wins_even_after_confirmation_and_undo(self):
        self.w.inspect(OLD, True)
        self.w.inspect(FOUND)
        self.w.rate(False)
        manual = list(self.s.history)
        self.assertEqual(len(manual), 1)
        self.assertIs(manual[0]["take"], False)
        self.w.equip()
        self.assertEqual(self.s.history, manual)
        self.w.undo_gear()
        self.assertEqual(self.reopen().history, manual)

    def test_pause_survives_restart_and_manual_training_remains_available(self):
        self.assertTrue(self.s.auto_learn)
        self.w.inspect(OLD, True)
        self.w.inspect(FOUND)
        self.s.set_auto_learn(False)
        self.assertFalse(self.reopen().auto_learn)
        self.w.equip()
        self.assertFalse(self.s.history)
        self.w.inspect(ring("A New Find", 80))
        self.w.rate(True)
        self.assertEqual(len(self.s.history), 1)
        self.assertFalse(self.s.history[0].get("auto"))

    def test_reset_then_undo_cannot_restore_cleared_examples(self):
        self.w.inspect(OLD, True)
        for name, life in (("Dawn Loop", 60), ("Evening Coil", 82)):
            self.w.inspect(ring(name, life))
            self.w.equip()
        self.assertEqual(len(self.s.history), 2)
        self.assertTrue(self.s.clear_choices())
        self.w.undo_gear()
        self.assertEqual(self.s.items["Ring1"]["name"], "Dawn Loop")
        self.assertFalse(self.s.history or self.reopen().history)

    def test_undo_does_not_remove_a_later_manual_vote_for_another_pair(self):
        self.w.inspect(OLD, True)
        self.w.inspect(FOUND)
        self.w.equip()
        self.w.inspect(ring("Evening Coil", 82))
        pair = self.sample()
        self.w.rate(False)
        self.assertEqual(len(self.s.history), 2)
        self.w.undo_gear()
        self.assertEqual(len(self.s.history), 1)
        self.assertEqual(self.s.history[0]["id"], pair["id"])
        self.assertIs(self.s.history[0]["take"], False)
        self.assertEqual(self.reopen().history, self.s.history)

    def test_failed_save_does_not_leave_an_example_for_the_next_write(self):
        self.w.inspect(OLD, True)
        self.w.inspect(FOUND)
        with patch("session.save_json", side_effect=OSError("write failed")):
            self.w.equip()
        self.assertFalse(self.s.history or self.reopen().history)
        self.assertTrue(self.s.save())
        self.assertFalse(self.reopen().history)

    def test_failed_undo_preserves_choice_and_allows_retry(self):
        self.w.inspect(OLD, True)
        self.w.inspect(FOUND)
        pair = self.sample()
        self.w.equip()
        with patch("session.save_json", side_effect=OSError("write failed")):
            self.w.undo_gear()
        self.assertEqual(self.s.items["Ring1"]["name"], "Dawn Loop")
        self.assert_learned(pair)
        self.w.undo_gear()
        self.assertEqual(self.s.items["Ring1"]["name"], "Amber Band")
        self.assertFalse(self.s.history or self.reopen().history)

    def test_switching_guides_between_comparison_and_save_is_not_a_choice(self):
        self.w.inspect(OLD, True)
        original = self.s.group
        (self.plan / "other.build").write_text('{"name":"Another","description":"Notes"}', encoding="utf8")
        self.s.scan()
        self.s.select(group=original)
        self.w.inspect(FOUND)
        self.sample()
        self.w.change_guide(next(group for group in self.s.groups if group != original))
        self.w.inspect(FOUND, True)
        self.assertFalse(self.s.history)
        self.w.change_guide(original)
        self.assertFalse(self.s.history or self.reopen().history)
