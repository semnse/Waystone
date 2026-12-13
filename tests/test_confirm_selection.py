"""Reconfirm the exact item and jump to a changed link using only disposable data."""

import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton
from test_guide_updates import write
from test_journey_session import LOGIN, level
from test_point_compare import FIND, LIFE, MANA
from test_stage_transition import package, skill

import guide_updates as updates
import journey as j
from rehearsal import BLADE, fixture, ring
from session import Session, import_pack
from visual_check import hidden, settle

NEW = BLADE.replace("Oak Edge", "New Horizon").replace("28-52", "53-88")


def guide(changed=False):
    names = ("Spark", "Arc", "Frostbolt", "IceNova", "ColdSnap", "IceSpear", "FrostBomb", "Fireball")
    return package(
        "23-46",
        *[
            skill(
                name,
                23,
                39 if i == 4 else 46,
                ("FasterCasting" if i == 5 and changed else "ColdPenetration", 23, 46),
            )
            for i, name in enumerate(names)
        ],
    )


class ConfirmSelection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Skills and slots"])
        assert isinstance(cls.app, QApplication)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plan, self.log = fixture(self.root)
        self.clip = Mock()
        self.enterContext(patch("waystone.QApplication.clipboard", return_value=self.clip))
        self.enterContext(patch("tracking.discover_log", side_effect=AssertionError("real log")))
        self.enterContext(patch("guide_fetch.fetch", side_effect=AssertionError("network")))
        self.w = self.enterContext(hidden(self.root, self.plan, self.log))
        self.s = self.w.s
        self.w.pin_panel()
        self.w.resize(925, 635)
        self.w.go(3)
        self.assertIsNone(self.w.point.backend)

    def press(self, card, save=False, shift=False):
        reads = self.clip.text.call_count
        self.clip.text.return_value = card
        self.w.shortcut("save" if save else "inspect", shift)
        settle()
        self.assertEqual(self.clip.text.call_count, reads + 1)

    def items(self):
        return Session(self.root, self.plan, self.log).items

    def labels(self, root):
        return "\n".join(q.text() for q in root.findChildren(QLabel) if q.isVisible())

    def equipment(self):
        key = import_pack([write(self.root / "guide.zip", guide())], self.root / "guides")
        self.s.scan()
        self.w.change_guide(key)
        self.w.go(3)
        self.press(BLADE, True)
        self.press(BLADE.replace("Oak Edge", "Silver Edge"), True, True)
        self.press(BLADE.replace("Oak Edge", "Bronze Edge"))
        self.w.change_slot("Weapon3")
        self.w.equip()

    def test_exact_f5_f6_pair_uses_selected_set_and_undo(self):
        self.equipment()
        for active in (2, 3):
            with self.subTest(active=active):
                self.s.set_sheet({"dex": 60, "str": 50, "weapon_set": active})
                prev = deepcopy(self.s.items)
                self.press(NEW)
                target = f"Weapon{active}"
                self.assertEqual(self.s.slot, target)
                self.assertIn(j.SLOTS[target], self.labels(self.w.overlay))
                self.press(NEW, True)
                self.assertEqual(self.s.slot, target)
                actual = self.items()
                self.assertEqual(actual[target]["name"], "New Horizon")
                self.assertEqual({k for k, v in prev.items() if v != actual[k]}, {target})
                self.assertEqual(self.s.history[0]["weapon_context"], f"sword2:{active}")
                self.assertTrue(self.s.stale)
                self.w.undo_gear()
                self.assertFalse(self.s.stale or self.s.history)
                self.assertEqual(self.items(), prev)

    def test_explicit_change_of_hand_and_an_incomplete_roll_do_not_require_learning(self):
        self.equipment()
        self.s.set_auto_learn(False)
        one = NEW.replace("Two Hand Swords", "One Hand Swords") + "\n10% increased Attack Speed while moving"
        self.press(one)
        self.w.change_slot("Offhand3")
        self.press(one, True)
        self.assertEqual(self.s.slot, "Offhand3")
        self.assertEqual(self.s.items["Weapon1"]["name"], "Oak Edge")
        self.assertTrue(self.s.items["Offhand3"]["partial"])
        self.assertFalse(self.s.history)

    def test_reversed_flasks_cannot_replace_the_other_resource(self):
        self.press(LIFE, True, True)
        self.press(MANA, True, True)
        for candidate, slot in [(FIND, "Flask2"), (MANA.replace("271", "342"), "Flask1")]:
            with self.subTest(slot=slot):
                prev = self.items()
                self.press(candidate)
                self.assertEqual(self.s.slot, slot)
                self.press(candidate, True)
                self.assertEqual(self.s.slot, slot)
                self.assertEqual({k for k, v in self.items().items() if v != prev[k]}, {slot})
                self.assertFalse(self.s.history)
                self.w.undo_gear()
                self.assertEqual(self.items(), prev)

    def test_repeated_confirm_cannot_overwrite_set_one_or_the_undo(self):
        self.equipment()
        before = self.items()
        self.press(NEW)
        self.w.change_slot("Weapon2")
        self.press(NEW, True)
        self.press(NEW, True)
        self.assertEqual(self.s.items["Weapon1"], before["Weapon1"])
        self.assertEqual(self.s.items["Weapon2"]["name"], "New Horizon")
        self.w.undo_gear()
        self.assertEqual(self.items(), before)

    def test_incompatible_set_still_cannot_become_a_training_example(self):
        self.press(BLADE, True, True)
        self.s.set_sheet({"dex": 60, "str": 50, "weapon_set": 2})
        self.press(NEW)
        result = self.s.comparison()
        assert result is not None
        self.assertEqual(result["verdict"], "Проверь второй набор")
        self.press(NEW, True)
        self.assertEqual(self.s.slot, "Weapon2")
        self.assertFalse(self.s.history)
        self.assertNotIn("Weapon1", self.items())

    def test_standalone_save_other_card_and_explicit_shift_are_unaffected(self):
        self.equipment()
        self.press(NEW)
        self.w.change_slot("Weapon3")
        self.press(NEW.replace("53-88", "53-90"), True)
        self.assertEqual(self.s.slot, "Weapon1")
        self.assertFalse(self.s.history)
        self.press(NEW)
        self.w.change_slot("Weapon3")
        self.press(NEW, True, True)
        self.assertEqual(self.s.slot, "Weapon2")
        self.assertFalse(self.s.history)
        self.press(ring("Right", 30), True, True)
        self.press(ring("Other", 40))
        self.assertEqual(self.s.slot, "Ring2")
        self.press(ring("Other", 40), True)
        self.assertEqual(self.s.slot, "Ring1")
        self.assertFalse(self.s.history)

    def test_explicit_vote_or_failed_read_does_not_retarget_a_different_card(self):
        self.equipment()
        self.press(NEW)
        self.w.change_slot("Weapon2")
        self.w.rate(False)
        self.press(NEW, True)
        self.assertEqual(self.s.slot, "Weapon2")
        self.assertEqual(len(self.s.history), 1)
        self.assertFalse(self.s.history[0]["take"])
        self.w.undo_gear()
        self.press(NEW)
        self.w.change_slot("Weapon2")
        self.press("not an item")
        self.assertIsNone(self.s.candidate)
        self.press(NEW, True)
        self.assertEqual(self.s.slot, "Weapon1")

    def test_unconfirmed_copy_does_not_cross_hero_switches(self):
        self.equipment()
        self.press(NEW)
        self.w.change_slot("Weapon2")
        with self.log.open("ab") as f:
            for event in (LOGIN, level(41, "Ira")):
                f.write(f"2026/12/13 11:12:13 101 3ef23181 [INFO Client 7] {event}\n".encode())
        self.w.poll()
        self.assertIsNone(self.s.candidate)
        self.press(NEW, True)
        self.assertEqual(set(self.s.items), {"Weapon1"})

    def test_changed_support_in_sixth_link_is_visible_and_reachable(self):
        path = write(self.root / "source.zip", guide())
        key = import_pack([path], self.root / "guides")
        self.s.scan()
        self.w.change_guide(key)
        assert self.s.stage is not None
        self.s.select(fixed=self.s.stage["path"])
        assert self.s.fixed is not None
        old = self.s.fixed["path"]
        for row in self.s.skills:
            if row["active"]:
                self.s.mark(j.gem_key(row), True)
        checked = dict(self.s.checks)
        initial = self.s.updates.initial(key, self.s.builds)
        version = write(self.root / "new.zip", guide(True))
        draft = updates.check_source(
            self.s.updates.root, self.s.builds, initial, source=updates.local_file(version), auto=True
        )
        self.w.guide_sync.apply_to_window(key, self.s.updates.save(draft))
        self.w.overlay.select(1)
        settle()
        text = self.labels(self.w.overlay)
        self.assertIn("Ice Spear", text)
        self.assertIn("Faster Casting", text)
        self.assertNotIn("Cold Snap", text)
        self.assertIn("6 / 7", text)
        assert self.s.fixed is not None
        self.assertEqual(self.s.fixed["path"], old)
        self.assertEqual(self.s.checks, checked)
        jump = next(
            b for b in self.w.overlay.findChildren(QPushButton) if b.isVisible() and b.text() == "К связке"
        )
        with patch.object(self.w, "restore_window", side_effect=self.w.go):
            jump.click()
            settle()
        self.assertEqual(self.w.page, 2)
        self.assertIn("6 / 7", self.labels(self.w.view))
        self.assertIn("Сверь поддержки для Ice Spear", self.labels(self.w.view))
        self.assertNotIn("Сверь поддержки для Spark", self.labels(self.w.view))
        target = next(b for b in self.w.view.findChildren(QCheckBox) if b.accessibleName() == "Ice Spear")
        y = target.mapTo(self.w.view.viewport(), QPoint()).y()
        self.assertTrue(0 <= y < self.w.view.viewport().height() - target.height())
        self.assertFalse(target.isChecked())
        self.assertEqual(self.s.checks, checked)
        target.click()
        settle()
        self.assertIn("7 / 7", self.labels(self.w.overlay))
        self.assertNotIn("Сверь поддержки", self.labels(self.w.view))
        self.assertEqual(len(self.s.checks), len(checked) + 1)
