"""One re-read, one slot. No game, real clipboard, or personal profile."""

import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_wardrobe_import import RING, export

import affix_language
import auto_learning
import gear
import wardrobe_import
from rehearsal import BLADE, fixture, ring
from session import Session

OLD = ring("Amber Band", 44)
NEW = ring("Better Band", 94)
CONDITION = "\n10% increased Attack Speed while on Full Life"


class Recognition(unittest.TestCase):
    def test_leech_depends_on_item_and_never_adds_maximum_life(self):
        for slot, cls in (("Ring1", "Rings"), ("Gloves1", "Gloves"), ("Weapon1", "Two Hand Swords")):
            for stat, ru in (("Life", "здоровья"), ("Mana", "маны")):
                with self.subTest(slot=slot, stat=stat):
                    weapon = slot == "Weapon1"
                    en = (
                        f"Leeches 6.5% of Physical Damage as {stat}"
                        if weapon
                        else f"Leech 6.5% of Physical Attack Damage as {stat}"
                    )
                    raw = BLADE if weapon else OLD.replace("Rings", cls)
                    local = f"6,5% физического урона от атак похищается в виде {ru}"
                    for line in (en, local):
                        card = gear.parse_item(raw + "\n" + line, include_mod_lines=True)
                        self.assertFalse(card["partial"])
                        key = ("physical_" if weapon else "attack_") + stat.lower() + "_leech"
                        self.assertEqual(card["stats"], gear.parse_item(raw)["stats"] | {key: 6.5})
                        self.assertEqual(gear._fmt(6.5, key), "6,5%")
                        self.assertEqual(affix_language.prepare(card)[1][-1], en)
                        self.assertTrue(gear.parse_item(raw + "\n" + line + " while moving")["partial"])
        self.assertTrue(gear.parse_item(OLD + "\nLeeches 6% of Physical Damage as Life")["partial"])

    def test_service_lines_and_conditions_are_distinct(self):
        for marker in (" (prefix)", " (explicit) (crafted)", " (суффикс)", " (собственное свойство)"):
            full = gear.parse_item(
                OLD + marker + "\n--------\nMirrored\n~price 1\n+20 to Strength", include_mod_lines=True
            )
            self.assertFalse(full["partial"])
            self.assertEqual(full["stats"], {"life": 44})
            self.assertNotIn("incomplete_mods", full)
            conditional = gear.parse_item(OLD + "\n+30 to maximum Mana (while moving)" + marker)
            self.assertEqual(conditional["stats"], {"life": 44})
            self.assertIn("conditional_mana", conditional["gaps"])
        self.assertIn("damage", gear.parse_item(BLADE.replace("28-52", "?"))["gaps"])
        self.assertIn("requirements", gear.parse_item(OLD.replace("Level 10", "Level 10, ? Str"))["gaps"])

    def test_range_is_an_import_gap_and_zero_is_not_proof(self):
        raw = export([RING + '\n<ModRange id="2" range="0.3"/>'], [("Ring 1", 1)])
        item = wardrobe_import.preview(raw)["items"]["Ring1"]
        self.assertEqual((item["partial"], item["unknown_count"]), (True, 0))
        self.assertIn("pob_range", item["gaps"])
        self.assertFalse(auto_learning.complete(item))
        self.assertIsNone(gear.changes(gear.parse_item(NEW + "\n+50 to maximum Mana"), item)["mana"][2])

    def test_corrupt_or_missing_proof_fails_closed(self):
        full = gear.parse_item(OLD)
        for patch_card in (
            {"unknown_count": False},
            {"partial": None},
            {"unknown_count": 1},
            {"gaps": ["conditional"]},
            {"stats": {"old_key": 3}},
            {"stats": {}},
        ):
            card = full | patch_card
            self.assertFalse(auto_learning.complete(card))
            self.assertIsNone(gear.changes(gear.parse_item(NEW + "\n+5 to maximum Mana"), card)["mana"][2])


class Recheck(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plan, self.log = fixture(self.root)
        self.enterContext(patch("tracking.discover_log", side_effect=AssertionError("real log")))
        self.s = self.open()

    def open(self):
        return Session(self.root, self.plan, self.log)

    def save(self, text, second=False):
        self.s.examine(text, second, saving=True)
        self.s.equip()

    def test_both_sides_reopen_correct_one_at_a_time_and_only_learn_on_confirmation(self):
        self.save(ring("First", 23))
        self.save(OLD + CONDITION, True)
        first = deepcopy(self.s.items["Ring1"])
        self.assertNotIn("while on Full Life", self.s.path.read_text(encoding="utf8"))
        s = self.open()
        r = s.examine(NEW + CONDITION, True)
        self.assertEqual(
            r["gaps"], {"worn": ["conditional_attack_speed"], "find": ["conditional_attack_speed"]}
        )
        self.assertIn("+50", r["gains"])
        self.assertIn("услов", r["decision"]["why"].lower())
        self.assertIn("Скорость атаки", r["decision"]["why"])
        assert s._viewed is not None
        self.assertFalse(s._viewed.pair)
        s.refine(OLD, "worn")
        self.assertEqual(s.slot, "Ring2")
        self.assertEqual(s.items["Ring1"], first)
        self.assertFalse(s.items["Ring2"]["partial"])
        self.assertEqual(s.comparison()["gaps"], {"find": ["conditional_attack_speed"]})
        self.assertFalse(s.history or s._viewed.pair)
        saved = s.path.read_bytes()
        s.refine(NEW, "find")
        self.assertEqual(saved, s.path.read_bytes())
        self.assertEqual(s.slot, "Ring2")
        self.assertFalse(s.comparison()["incomplete"] or s.history)
        self.assertEqual(s.comparison()["decision"]["action"], "take")
        self.assertTrue(s._viewed.pair)
        self.assertTrue(s.equip())
        self.assertEqual(len(self.open().history), 1)
        self.assertTrue(s.restore())
        self.assertFalse(self.open().history)
        self.assertEqual(self.open().items["Ring2"]["stats"]["life"], 44)

    def test_invalid_clipboard_and_save_failure_preserve_selection_and_undo(self):
        self.save(OLD + CONDITION)
        s = self.s
        r = s.examine(NEW)
        original = s.path.read_bytes()
        token = s.fit_token()
        undo = s.undo
        for raw in (
            "",
            BLADE,
            NEW,
            ring("Amber Band", 18),
            OLD.replace("Level 10", "Level 99"),
            OLD + "\nUnidentified",
        ):
            with self.assertRaises(ValueError):
                s.refine(raw, "worn")
            self.assertIs(s.comparison(), r)
        with patch("session.save_json", side_effect=OSError), self.assertRaises(ValueError):
            s.refine(OLD, "worn")
        self.assertEqual((token, undo), (s.fit_token(), s.undo))
        self.assertEqual(s.path.read_bytes(), original)
        self.assertIs(s.comparison(), r)
        s.refine(OLD, "worn")
        self.assertFalse(s.accept_fit(token, {}))
        self.assertTrue(s.restore())
        self.assertTrue(self.open().items["Ring1"]["partial"])
        self.assertFalse(s.history)

    def test_opaque_old_record_never_guesses_a_reason(self):
        self.save(OLD)
        card = self.s.items["Ring1"]
        card.update(partial=True, unknown_count=0)
        self.s.save()
        s = self.open()
        r = s.examine(NEW + "\n+22 to maximum Mana")
        self.assertEqual(r["gaps"], {"worn": ["legacy"]})
        self.assertIn("надет", r["decision"]["why"].lower())
        self.assertIn("mana", r["unknown"])
        assert s._viewed is not None
        self.assertFalse(s._viewed.pair or r["sample"])
        self.assertFalse(s.equip())
        self.assertFalse(self.open().history)

    def test_weapon_gain_is_visible_but_the_partial_pair_cannot_train(self):
        blade = BLADE.replace("28-52", "120-160").replace("1.40", "1.00")
        new = blade.replace("Oak Edge", "New Edge").replace("120-160", "125-165")
        self.save(blade + CONDITION)
        s = self.open()
        r = s.examine(new)
        self.assertIn("+5", r["gains"])
        self.assertIn("Скорость атаки", r["decision"]["why"])
        self.assertTrue(r["limited"])
        self.assertFalse(s.equip())
        self.assertFalse(self.open().history)
        self.assertTrue(s.restore())
        s.examine(new)
        s.refine(blade, "worn")
        self.assertEqual(s.comparison()["decision"]["action"], "take")
        self.assertTrue(s.equip())
        self.assertEqual(len(self.open().history), 1)

    def test_only_the_missing_chance_header_can_be_refined(self):
        def measured(card):
            return card.replace("Attacks per Second:", "Critical Hit Chance: 5%\nAttacks per Second:")

        better = BLADE.replace("Oak Edge", "Amber Edge").replace("28-52", "33-57")
        self.save(BLADE)
        s = self.s
        r = s.examine(measured(better))
        self.assertEqual(r["gaps"], {"worn": ["missing_crit"]})
        self.assertIn("Шанс крит.", r["decision"]["why"])
        self.assertIn("надетой", r["decision"]["why"])
        self.assertTrue(r["limited"])
        with self.assertRaises(ValueError):
            s.refine(measured(better), "find")
        self.assertFalse(s.refine(measured(BLADE), "worn")["incomplete"])
        r = s.examine(better)
        self.assertEqual(r["gaps"], {"find": ["missing_crit"]})
        self.assertTrue(r["limited"])
        self.assertFalse(s.refine(measured(better), "find")["incomplete"])
        self.assertFalse(s.history)
