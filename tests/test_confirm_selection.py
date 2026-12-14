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

    def confirm_button(self):
        return next(
            b for b in self.w.overlay.findChildren(QPushButton) if b.isVisible() and b.text() == "Уже надето"
        )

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

    def test_click_then_f6_after_receipt_keeps_one_save_one_example_and_one_undo(self):
        self.equipment()
        before = self.items()
        self.press(NEW)
        self.w.change_slot("Weapon2")
        self.confirm_button().click()
        settle()
        self.assertEqual(self.s.slot, "Weapon2")
        self.assertEqual(len(self.s.history), 1)
        self.w.overlay.timeout.timeout.emit()
        self.press(NEW, True)
        again = Session(self.root, self.plan, self.log)
        self.assertEqual({k for k in before if again.items[k] != before[k]}, {"Weapon2"})
        self.assertEqual(again.items["Weapon2"]["name"], "New Horizon")
        self.assertEqual(len(again.history), 1)
        self.w.undo_gear()
        again = Session(self.root, self.plan, self.log)
        self.assertEqual(again.items, before)
        self.assertFalse(again.history or self.s.undo)

    def test_f6_then_queued_click_and_reopened_card_keep_the_original_undo(self):
        self.equipment()
        before = self.items()
        self.press(NEW)
        self.w.change_slot("Weapon3")
        button = self.confirm_button()
        self.clip.text.return_value = NEW
        self.w.shortcut("save")
        button.click()
        settle()
        self.assertEqual(self.w.overlay.kind, "saved")
        self.w.overlay.clear()
        self.press(NEW, True)
        self.press(NEW)
        self.w.change_slot("Weapon3")
        self.confirm_button().click()
        settle()
        self.assertEqual({k for k, v in self.items().items() if v != before[k]}, {"Weapon3"})
        self.w.undo_gear()
        self.assertEqual(self.items(), before)
        self.assertFalse(self.s.history)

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

    def test_sheet_refresh_reselects_only_automatic_comparisons(self):
        self.equipment()
        sheet = {"str": 65, "dex": 58, "weapon_set": 2}
        self.s.set_sheet(sheet)
        self.press(ring("Oak Ring", 15), True)
        self.assertTrue(self.s.stale)
        self.press(NEW)
        self.assertEqual(self.s.slot, "Weapon1")
        # Rendering another slot is not a manual choice.
        self.s.comparison("Weapon3")
        self.s.set_sheet(sheet)
        self.w.overlay.compare()
        self.assertEqual(self.s.slot, "Weapon2")
        self.assertIn("Silver Edge", self.labels(self.w.overlay))
        self.assertNotIn("Снимок набора", self.labels(self.w.overlay))
        self.s.set_sheet(sheet | {"weapon_set": 3})
        self.assertEqual(self.s.slot, "Weapon3")
        self.w.change_slot("Weapon1")
        self.s.set_sheet(sheet)
        self.assertEqual(self.s.slot, "Weapon1")
        self.press(NEW, shift=True)
        self.s.set_sheet(sheet | {"weapon_set": 3})
        self.assertEqual(self.s.slot, "Weapon2")
        self.press(NEW)
        self.s.set_sheet(sheet)
        self.press(NEW, True)
        self.assertEqual(self.items()["Weapon2"]["name"], "New Horizon")
        self.assertFalse(self.s.history)

    def test_first_copy_compares_the_held_find_and_only_a_later_replacement_teaches(self):
        self.press(NEW)
        self.assertFalse(self.s.items)
        self.press(BLADE, True)
        self.assertEqual(self.w.overlay.kind, "comparison")
        self.assertIn("Oak Edge", self.labels(self.w.overlay))
        self.assertIn("New Horizon", self.labels(self.w.overlay))
        self.assertEqual(self.items()["Weapon1"]["name"], "Oak Edge")
        self.assertNotIn("New Horizon", self.s.path.read_text(encoding="utf-8"))
        self.assertFalse(self.s.history)
        self.w.overlay.clear()
        self.press(BLADE, True)
        self.assertIsNotNone(self.s.comparison())
        self.w.overlay.compare()
        self.confirm_button().click()
        settle()
        again = Session(self.root, self.plan, self.log)
        self.assertEqual(again.items["Weapon1"]["name"], "New Horizon")
        self.assertEqual(len(again.history), 1)
        self.w.undo_gear()
        self.assertEqual(self.items()["Weapon1"]["name"], "Oak Edge")
        self.assertFalse(self.s.history)

    def test_empty_selected_slots_accept_the_baseline_without_overwriting_another_slot(self):
        self.press(BLADE.replace("Oak Edge", "Keep Me"), True)
        before = self.items()
        for slot, found, worn, shift in (
            ("Weapon2", NEW, BLADE, False),
            ("Weapon3", NEW, BLADE, False),
            ("Ring1", ring("Find", 90), ring("Old", 15), False),
            ("Ring2", ring("Find", 90), ring("Old", 15), True),
            ("Flask2", FIND, LIFE, False),
            ("Flask1", MANA.replace("271", "342"), MANA, False),
        ):
            with self.subTest(slot=slot):
                self.press(found)
                self.w.change_slot(slot)
                self.w.overlay.clear()
                self.press(worn, True, shift)
                self.assertEqual(self.s.slot, slot)
                self.assertEqual(set(self.items()), {*before, slot})
                self.assertEqual(self.items()["Weapon1"], before["Weapon1"])
                self.assertEqual(self.w.overlay.kind, "comparison")
                result = self.s.comparison()
                assert result is not None
                self.assertTrue(result["rows"])
                self.assertFalse(self.s.history)
                self.w.undo_gear()
                self.assertEqual(self.items(), before)
                self.assertFalse(self.s.undo)

    def test_same_card_needs_an_explicit_new_destination_even_after_another_f5(self):
        self.equipment()
        self.press(NEW)
        self.w.change_slot("Weapon2")
        self.confirm_button().click()
        settle()
        after = self.items()
        self.press(NEW)
        self.press(NEW, True)
        self.assertEqual(self.items(), after)
        self.press(NEW)
        self.w.change_slot("Weapon3")
        self.press(NEW, True)
        self.assertEqual(self.items()["Weapon3"]["name"], "New Horizon")
        self.assertEqual(len(self.s.history), 1)
        self.w.undo_gear()
        self.assertEqual(self.items(), after)
        self.assertEqual(len(self.s.history), 1)

    def test_old_button_cannot_apply_to_a_new_comparison_after_f6(self):
        self.press(NEW)
        old_button = self.confirm_button()
        self.clip.text.return_value = BLADE
        self.w.shortcut("save")
        old_button.click()
        settle()
        self.assertEqual(self.items()["Weapon1"]["name"], "Oak Edge")
        self.assertFalse(self.s.history)
        self.assertIn("New Horizon", self.labels(self.w.overlay))
        self.confirm_button().click()
        self.assertEqual(self.items()["Weapon1"]["name"], "New Horizon")

    def test_empty_slot_explains_copy_and_click_in_both_views(self):
        self.press(ring("Dawn Loop", 55))
        self.w.change_slot("Ring2")
        settle()
        for root, label in ((self.w.overlay, "Уже надето"), (self.w.view, "Запомнить как надетую")):
            text = self.labels(root)
            self.assertIn("Ctrl+C", text)
            self.assertIn("Shift+F6", text)
            self.assertIn(f"«{label}»", text)
            button = next(b for b in root.findChildren(QPushButton) if b.isVisible() and b.text() == label)
            self.assertIn("Dawn Loop", button.toolTip())
            self.assertIn("Кольцо II", button.toolTip())
        self.s.data["alt"] = True
        self.w.overlay.compare()
        self.assertIn("Shift+Alt+E", self.labels(self.w.overlay))
        self.s.data["keys"] = False
        self.w.overlay.compare()
        self.assertNotIn("Alt+E", self.labels(self.w.overlay))
        self.confirm_button().click()
        self.assertEqual(self.items()["Ring2"]["name"], "Dawn Loop")
        self.assertIsNone(self.s.candidate)
        self.assertFalse(self.s.history)

    def test_failed_baseline_copy_or_write_can_be_retried_without_another_f5(self):
        self.press(NEW)
        self.w.change_slot("Weapon3")
        self.press("not a card", True)
        self.assertFalse(self.s.items)
        with patch("session.save_json", side_effect=OSError("write failed")):
            self.press(BLADE, True)
        self.assertFalse(self.items() or self.s.history or self.s.undo)
        self.press(BLADE, True)
        self.assertEqual(set(self.items()), {"Weapon3"})
        self.assertIn("New Horizon", self.labels(self.w.overlay))
        self.assertFalse(self.s.history)

    def test_ring_and_flask_repeats_keep_the_worn_pair_until_explicit_shift(self):
        self.press(MANA, True, True)
        self.press(LIFE, True, True)
        self.press(ring("Left", 20), True)
        self.press(ring("Right", 30), True, True)
        before = self.items()
        for slot, found in (("Ring2", ring("New", 50)), ("Flask2", FIND)):
            with self.subTest(slot=slot):
                self.press(found)
                self.w.change_slot(slot)
                self.confirm_button().click()
                settle()
                self.w.overlay.clear()
                self.press(found, True)
                self.press(found, True, True)
                self.assertEqual({k for k, v in self.items().items() if v != before[k]}, {slot})
                self.w.undo_gear()
                self.assertEqual(self.items(), before)
                self.assertFalse(self.s.history)
        self.press(ring("New", 50), True)
        self.press(ring("New", 50), True, True)
        self.assertEqual(self.items()["Ring2"]["name"], "New")
        self.w.undo_gear()
        self.assertEqual(self.items()["Ring2"]["name"], "Right")
        self.assertEqual(self.items()["Ring1"]["name"], "New")

    def test_two_plain_f6_ring_copies_fill_both_slots_and_rereads_preserve_undo(self):
        left, right = ring("Left", 25), ring("Right", 42)
        self.press(left, True)
        self.assertIn("Кольцо II", self.labels(self.w.overlay))
        self.w.overlay.clear()
        self.press(right, True)
        self.assertEqual(self.s.slot, "Ring2")
        self.press(left, True)
        self.press(right, True)
        self.assertEqual({k: v["name"] for k, v in self.items().items()}, {"Ring1": "Left", "Ring2": "Right"})
        self.assertFalse(self.s.history)
        self.w.undo_gear()
        self.assertEqual(set(self.items()), {"Ring1"})
        self.assertEqual(self.items()["Ring1"]["name"], "Left")

    def test_fitting_recommends_the_safe_ring_and_confirm_and_undo_share_the_slot(self):
        self.press(ring("Fire", 40) + "\n+25% to Fire Resistance", True)
        self.press(ring("Other", 25), True)
        self.s.set_sheet({"fire": 85, "fire_cap": 75})
        before = self.items()
        found = ring("Upgrade", 50)
        self.press(found)
        self.assertEqual(self.s.slot, "Ring2")
        for root in (self.w.overlay, self.w.view):
            text = self.labels(root)
            self.assertIn("Надень вместо кольца II", text)
            self.assertIn("огнём +60%", text)
        self.assertEqual(self.items(), before)
        self.press(found, True)
        self.assertEqual(self.items()["Ring1"], before["Ring1"])
        self.assertEqual(self.items()["Ring2"]["name"], "Upgrade")
        self.assertEqual(len(self.s.history), 1)
        self.w.undo_gear()
        self.assertEqual(self.items(), before)
        self.assertFalse(self.s.history)
        self.press(found)
        self.w.change_slot("Ring1")
        self.assertEqual(self.s.slot, "Ring1")
        self.assertIn("Не надевай", self.labels(self.w.overlay))
        self.press(found, True)
        self.assertEqual(self.items()["Ring1"]["name"], "Upgrade")
        self.assertFalse(self.s.history)

    def test_skill_and_both_ring_results_visible_before_configuration(self):
        self.press(ring("Original", 40), True)
        self.press(ring("Backup", 25), True)
        self.press(ring("New", 50))
        base = {"CombinedDPS": 100, "Life": 1322, "FireResist": 75, "FireMaximumHitTaken": 4721}
        reply = {
            "average": False,
            "skill": "Cyclone",
            "base": base,
            "slots": {
                "Ring1": {
                    "after": {**base, "CombinedDPS": 114, "FireResist": 60, "FireMaximumHitTaken": 3098}
                },
                "Ring2": {"after": {**base, "CombinedDPS": 102, "Life": 1348, "FireMaximumHitTaken": 4814}},
            },
        }
        self.assertTrue(self.s.accept_fit(self.s.fit_token(), reply))
        self.w.refresh_screen()
        settle()
        for root in (self.w.overlay, self.w.view):
            labels = self.labels(root)
            for label in ("Надень вместо кольца II", "Cyclone", "+2%", "60%", "75%"):
                self.assertIn(label, labels)
        detailed = self.labels(self.w.view)
        for value in ("Кольцо I", "Кольцо II", "+14%", "−34,38%", "+1,97%"):
            self.assertIn(value, detailed)

    def test_two_uncertain_rings_suggest_which_one_to_check_without_green_light(self):
        self.press(ring("Ward", 20) + "\n+30% to Cold Resistance\n+10% to Fire Resistance", True)
        self.press(ring("Backup", 15) + "\n+10% to Cold Resistance", True)
        self.press(ring("New", 55))
        self.assertEqual(self.s.slot, "Ring2")
        result = self.s.comparison()
        assert result is not None
        self.assertIn("Проверь кольцо II", self.labels(self.w.overlay))
        self.assertEqual(result["decision"]["action"], "wait")
        self.assertIn("85%", self.labels(self.w.overlay))
        self.assertNotIn("Надень вместо", self.labels(self.w.overlay))

    def test_matching_ring_after_restart_and_another_roll_with_the_same_name(self):
        self.press(ring("Twin", 25), True)
        with hidden(self.root, self.plan, self.log) as window:
            window.inspect(ring("Twin", 25), True)
            self.assertEqual(set(self.items()), {"Ring1"})
            self.assertIsNone(window.s.undo)
            window.inspect(ring("Twin", 30), True)
            self.assertEqual(self.items()["Ring2"]["stats"]["life"], 30)
            window.inspect(ring("Twin", 45))
            window.change_slot("Ring1")
            window.inspect(ring("Twin", 45), True)
            self.assertEqual(self.items()["Ring1"]["stats"]["life"], 45)
            self.assertEqual(self.items()["Ring2"]["stats"]["life"], 30)

    def test_selected_second_ring_accepts_plain_f6_for_both_baseline_and_swap(self):
        self.press(ring("Left", 25), True)
        self.press(ring("New", 60))
        self.w.change_slot("Ring2")
        self.press(ring("Right", 42), True)
        self.assertIn("+18", self.labels(self.w.overlay))
        self.press(ring("New", 60), True)
        self.assertEqual(self.items()["Ring1"]["name"], "Left")
        self.assertEqual(self.items()["Ring2"]["name"], "New")
        self.assertEqual(len(self.s.history), 1)
        self.w.undo_gear()
        self.assertEqual(self.items()["Ring2"]["name"], "Right")
        self.assertFalse(self.s.history)
        self.press(ring("Preview", 62))
        self.w.change_slot("Ring2")
        self.press(ring("Refreshed", 43), True)
        self.assertEqual(self.items()["Ring2"]["name"], "Refreshed")
        self.assertEqual(self.items()["Ring1"]["name"], "Left")
        self.assertFalse(self.s.history)

    def test_another_slot_or_another_find_cannot_resume_a_previous_comparison(self):
        self.press(NEW)
        self.press(BLADE, True, True)
        self.assertEqual(set(self.items()), {"Weapon2"})
        self.assertIsNone(self.s.candidate)
        self.press(ring("Forgotten", 50))
        self.press(ring("Current", 60))
        self.press(ring("Old", 15), True)
        self.assertIn("Current", self.labels(self.w.overlay))
        self.assertNotIn("Forgotten", self.labels(self.w.overlay))
        again = Session(self.root, self.plan, self.log)
        self.assertIsNone(again.candidate)
        self.assertIsNone(again.undo)
        self.assertFalse(again.history)

    def test_login_clears_both_the_receipt_and_the_waiting_find(self):
        self.press(BLADE, True, True)
        self.press(NEW)
        self.w.change_slot("Weapon3")
        with self.log.open("ab") as f:
            for event in (LOGIN, level(41, "Ira")):
                f.write(f"2026/12/13 11:12:13 101 3ef23181 [INFO Client 7] {event}\n".encode())
        self.w.poll()
        self.assertIsNone(self.s.candidate)
        self.assertIsNone(self.s.undo)
        self.press(BLADE, True)
        self.assertEqual(set(self.items()), {"Weapon1"})
        self.assertIsNone(self.s.candidate)
        self.assertFalse(self.s.history)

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
