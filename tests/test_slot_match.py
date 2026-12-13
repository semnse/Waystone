"""Synthetic F5 comparisons. No keyboard, clipboard, game or character state."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gear
import journey as j
from slot_match import choose


def card(kind, base="Example"):
    family = gear._CLASSES[kind][0]
    return {"slot": family, "kind": kind, "base": base}


def flask(resource: str):
    return gear.parse_item(f"""Item Class: {resource} Flasks
Rarity: Normal
Grand {resource} Flask
--------
Recovers 120 {resource} over 3 Seconds
--------
Item Level: 35""")


class SlotMatchTests(unittest.TestCase):
    def test_every_supported_kind_returns_an_allowed_slot(self):
        for kind in gear._CLASSES:
            item = card(kind)
            valid = j.slots_for(item)
            for active in (None, 1, 2, 3):
                for second in (False, True):
                    with self.subTest(kind=kind, active=active, second=second):
                        slot = choose(item, {}, {"weapon_set": active}, second)
                        self.assertIn(slot, valid)

    def test_unsupported_item_has_no_synthetic_target(self):
        with self.assertRaisesRegex(ValueError, "тип предмета"):
            choose({"slot": "Unknown", "kind": "unknown"}, {}, {})

    def test_ring_defaults_to_only_worn_or_first_but_shift_forces_second(self):
        a = card("ring", "Iron Ring")
        b = card("ring", "Ruby Ring")
        for worn, expected in (
            ({}, "Ring1"),
            ({"Ring1": a}, "Ring1"),
            ({"Ring2": b}, "Ring2"),
            ({"Ring2": b, "Ring1": a}, "Ring1"),
        ):
            self.assertEqual(choose(b, worn, {"weapon_set": 2}), expected)
            self.assertEqual(choose(b, worn, {}, second=True), "Ring2")

    def test_life_and_mana_match_in_either_order(self):
        life, mana = flask("Life"), flask("Mana")
        for first, second in ((life, mana), (mana, life)):
            worn = {"Flask1": first, "Flask2": second}
            for shift in (False, True):
                self.assertEqual(choose(first, worn, {}, shift), "Flask1")
                self.assertEqual(choose(second, worn, {}, shift), "Flask2")
        self.assertEqual(choose(life, {}, {}), "Flask1")
        self.assertEqual(choose(mana, {}, {}), "Flask2")

    def test_opposite_flask_uses_empty_slot_or_explicit_gear_refusal(self):
        life, mana = flask("Life"), flask("Mana")
        self.assertEqual(choose(life, {"Flask1": mana}, {}), "Flask2")
        self.assertEqual(choose(mana, {"Flask2": life}, {}), "Flask1")
        for candidate, opposite in ((life, mana), (mana, life)):
            worn = {"Flask1": opposite, "Flask2": opposite}
            slot = choose(candidate, worn, {})
            result = gear.compare(candidate | {"target_slot": slot}, worn[slot], 40, "generic")
            self.assertEqual(result["verdict"], "Разные флаконы")
            self.assertEqual(result["rows"], [])

    def test_charm_exact_base_precedes_decorated_name_and_generic_fallback(self):
        ruby = card("charm", "Ruby Charm")
        sapphire = card("charm", "Sapphire Charm")
        worn = {
            "Charm1": card("charm", "Bolstering Sapphire Charm of Order"),
            "Charm2": ruby,
            "Charm3": card("charm", " SAPPHIRE\u00a0 CHARM "),
        }
        self.assertEqual(choose(sapphire, worn, {}), "Charm3")
        self.assertEqual(choose(card("charm", "Strong Ruby Charm of Plenty"), worn, {}), "Charm2")
        self.assertEqual(choose(ruby, {"Charm3": sapphire}, {}), "Charm3")
        self.assertEqual(
            choose(
                card("charm", "Оберег от льда"),
                {"Charm1": ruby, "Charm2": card("charm", "ОБЕРЕГ ОТ ЛЬДА")},
                {},
            ),
            "Charm2",
        )

    def test_charm_matching_does_not_use_substrings_or_rare_item_names(self):
        candidate = card("charm", "Iron Charm")
        worn = {
            "Charm1": card("charm", "Ruby Charm"),
            "Charm2": card("charm", "Darkiron Charm") | {"name": "Iron Charm"},
        }
        self.assertEqual(choose(candidate, worn, {}), "Charm1")
        self.assertEqual(choose(card("charm", ""), worn, {}), "Charm1")
        self.assertEqual(choose(card("charm", "Серебряный оберег"), worn, {}), "Charm1")

    def test_magic_charms_can_have_different_prefixes_and_suffixes(self):
        candidate = card("charm", "Glowing Ruby Charm of Order")
        worn = {
            "Charm1": card("charm", "Glowing Sapphire Charm of Order"),
            "Charm2": card("charm", "Strong Ruby Charm of Plenty"),
        }
        self.assertEqual(choose(candidate, worn, {}), "Charm2")

    def test_active_set_breaks_ties_but_same_kind_beats_a_different_type(self):
        sword = card("sword2")
        worn = {"Weapon1": card("bow"), "Weapon2": sword, "Weapon3": sword}
        self.assertEqual(choose(sword, worn, {"weapon_set": 3}), "Weapon3")
        self.assertEqual(choose(sword, worn, {"weapon_set": 1}), "Weapon2")
        self.assertEqual(choose(sword, worn, {"weapon_set": 3}, True), "Weapon2")
        self.assertEqual(choose(card("bow"), worn, {"weapon_set": 2}), "Weapon1")

    def test_shift_forces_numeric_set_two_even_if_it_is_the_first_option(self):
        for kind, hand in (("dagger", "Weapon"), ("buckler", "Offhand")):
            item = card(kind)
            worn = {hand + "1": item}
            self.assertEqual(j.slots_for(item)[0], hand + "2")
            self.assertEqual(choose(item, worn, {}), hand + "1")
            self.assertEqual(choose(item, worn, {"weapon_set": 1}, True), hand + "2")

    def test_offhand_same_kind_wins_over_different_main_hand(self):
        dagger = card("dagger")
        worn = {"Weapon2": card("sword1"), "Offhand2": dagger, "Weapon3": dagger}
        self.assertEqual(choose(dagger, worn, {"weapon_set": 2}), "Offhand2")
        self.assertEqual(choose(dagger, worn, {"weapon_set": 3}), "Weapon3")
        self.assertEqual(choose(dagger, worn, {"weapon_set": 3}, True), "Offhand2")
        worn["Weapon2"] = dagger
        self.assertEqual(choose(dagger, worn, {}, True), "Weapon2")

    def test_unmatched_hand_does_not_search_for_unrelated_equipment(self):
        worn = {"Weapon1": card("bow"), "Offhand3": card("shield")}
        self.assertEqual(choose(card("wand"), worn, {"weapon_set": 2}), "Weapon2")
        self.assertEqual(choose(card("focus"), worn, {"weapon_set": 1}), "Offhand1")
        self.assertEqual(choose(card("sword1"), worn, {"weapon_set": 3}), "Weapon3")
        self.assertEqual(choose(card("dagger"), worn, {"weapon_set": True}), "Weapon2")
        unknown = {"kind": "unknown", "slot": "Weapon1"}
        self.assertEqual(choose(unknown, {"Weapon3": unknown}, {"weapon_set": 2}), "Weapon2")

    def test_input_is_never_rewritten(self):
        args = (card("sword1"), {"Offhand3": card("sword1")}, {"weapon_set": 3, "str": 120})
        original = deepcopy(args)
        self.assertEqual(choose(*args), "Offhand3")
        self.assertEqual(args, original)


if __name__ == "__main__":
    unittest.main()
