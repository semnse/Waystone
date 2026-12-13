"""Synthetic snapshots only. Exercise projections independently of the UI and item parser."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hero_effects import assess


def piece(name="Кольцо", *, stats=None, requirements=None, **fields):
    return {
        "name": name,
        "stats": {"life": 20} if stats is None else stats,
        "requirements": requirements or {},
        **fields,
    }


def compare(sheet, changes, **kwargs):
    slot = kwargs.get("slot", "Ring1")
    old = kwargs.get("old", piece("Старое"))
    new = kwargs.get("new", piece("Находка"))
    items = {slot: old, **kwargs.get("others", {})}
    return assess(sheet, items, slot, new, changes)


def row(result, key):
    return next(r for r in result["rows"] if r["key"] == key)


class ResistanceTests(unittest.TestCase):
    def test_only_overcap_lost(self):
        result = compare({"fire": 103}, {"fire": (35, 15, -20)})
        self.assertEqual(result["effective"], {"fire": 0})
        self.assertEqual(result["damage_pct"], {"fire": 0})
        self.assertEqual(result["projected"], {"fire": 83, "fire_cap": 75})
        fire = row(result, "fire")
        self.assertEqual((fire["before"], fire["after"], fire["tone"]), ("75% (103%)", "75% (83%)", "warn"))
        self.assertIn("28 → 8", fire["detail"])
        self.assertIn("принят за 75%", fire["detail"])
        self.assertFalse(result["risks"])

    def test_crossing_cap_counts_only_lost_effective_points(self):
        result = compare({"fire": 85, "fire_cap": 75}, {"fire": (15, 0, -15)})
        self.assertEqual(result["effective"], {"fire": -5})
        self.assertEqual(result["damage_pct"], {"fire": 20})
        self.assertEqual(row(result, "fire")["tone"], "bad")
        self.assertIn("+20%", row(result, "fire")["detail"])
        self.assertIn("при прочих равных", str(result["notes"]))

    def test_maximum_only_bonus_and_hard_cap(self):
        result = compare(
            {"fire": 100, "cold": 50, "lightning": 97, "lightning_cap": 85},
            {"max_fire": (0, 5, 5), "max_cold": (0, 3, 3), "max_lightning": (0, 10, 10)},
        )
        self.assertEqual(result["projected"]["lightning_cap"], 90)
        self.assertEqual(result["effective"], {"fire": 5, "cold": 0, "lightning": 5})
        self.assertEqual(result["damage_pct"], {"fire": -20, "cold": 0, "lightning": -33.33})
        self.assertEqual(row(result, "cold")["tone"], "neutral")
        self.assertEqual(row(result, "fire")["tone"], "good")

    def test_maximum_and_total_change_simultaneously(self):
        result = compare(
            {"chaos": 81, "chaos_cap": 80},
            {"max_chaos": (5, 1, -4), "chaos": (1, 11, 10)},
        )
        self.assertEqual(result["projected"], {"chaos": 91, "chaos_cap": 76})
        self.assertEqual(result["effective"], {"chaos": -4})
        self.assertEqual(result["damage_pct"], {"chaos": 20})

    def test_negative_resistance_and_zero_are_real_values(self):
        result = compare({"cold": -20, "chaos": 0}, {"cold": (0, 30, 30), "chaos": (15, 0, -15)})
        self.assertEqual(result["damage_pct"], {"cold": -25, "chaos": 15})
        self.assertEqual(row(result, "cold")["before"], "-20% (-20%)")
        self.assertEqual(row(result, "chaos")["after"], "-15% (-15%)")

    def test_unknown_totals_or_item_bonuses_never_supply_zero(self):
        result = compare(
            {"fire": 80, "cold": 50, "chaos": 21, "chaos_cap": 110},
            {
                "fire": (20, None, None),
                "cold": (4, 8, 4),
                "max_cold": (None, 2, None),
                "lightning": (10, 15, 5),
                "chaos": (1, 5, 4),
            },
        )
        self.assertEqual(result["effective"], {})
        self.assertEqual(result["damage_pct"], {})
        self.assertEqual(result["projected"], {})
        self.assertTrue(all(r["after"] == "—" for r in result["rows"]))
        self.assertIn("90%", str(result["notes"]))

    def test_known_maximum_without_total_cannot_predict_damage(self):
        result = compare({"cold_cap": 77}, {"max_cold": (2, 4, 2)})
        self.assertEqual(result["projected"], {"cold_cap": 79})
        self.assertIn("77% → 79%", row(result, "cold")["detail"])
        self.assertEqual(row(result, "cold")["after"], "—")
        self.assertFalse(result["effective"])
        self.assertFalse(result["damage_pct"])


class AttributeTests(unittest.TestCase):
    def test_cannot_assume_candidate_enables_its_own_requirement(self):
        result = compare(
            {"str": 51},
            {"str": (15, 25, 10)},
            old=piece(stats={"str": 15}),
            new=piece(stats={"str": 25}, requirements={"str": 40}),
        )
        self.assertEqual(row(result, "str")["tone"], "bad")
        self.assertEqual(result["projected"]["str"], 61)
        self.assertIn("36 силы", str(result["risks"]))
        self.assertIn("надеть", str(result["risks"]))
        self.assertIn("40", str(result["risks"]))

    def test_no_attribute_bonus_needed_when_meeting_requirement_exactly(self):
        result = compare({"dex": 30}, {}, new=piece(requirements={"dex": 30}))
        self.assertFalse(result["risks"])
        self.assertEqual(row(result, "dex")["after"], "30")

    def test_candidate_negative_bonus_could_disable_itself(self):
        result = compare(
            {"int": 50}, {"int": (0, -15, -15)}, new=piece(stats={"int": -15}, requirements={"int": 40})
        )
        self.assertIn("Находка требует 40 интеллекта", str(result["risks"]))

    def test_other_items_use_only_shared_slots_and_active_hands(self):
        others = {
            "Weapon1": piece("Первый", requirements={"dex": 65}),
            "Offhand2": piece("Второй", requirements={"dex": 70}),
            "Weapon3": piece("Третий", requirements={"dex": 75}),
            "BodyArmour1": piece("Броня", requirements={"dex": 72}),
            "Boots1": piece("Сапоги", requirements={"dex": 60}),
            "Helm1": piece("Шлем", requirements={"dex": 100}),
        }
        result = compare(
            {"dex": 80, "weapon_set": 2},
            {"dex": (25, 5, -20)},
            old=piece("Снятое", requirements={"dex": 80}),
            others=others,
        )
        self.assertEqual(len(result["risks"]), 2)
        self.assertIn("Второй", str(result["risks"]))
        self.assertIn("Броня", str(result["risks"]))
        self.assertIn("Шлем", str(result["notes"]))
        self.assertEqual(row(result, "dex")["after"], "60")

    def test_missing_attribute_and_unreadable_old_bonus(self):
        result = compare(
            {"dex": 33},
            {"dex": (None, 4, None), "int": (5, 10, 5)},
            old=piece(partial=True),
            new=piece(requirements={"dex": 25, "int": 45}),
        )
        self.assertFalse(result["risks"])
        self.assertFalse(result["projected"])
        self.assertEqual(row(result, "dex")["after"], "—")
        self.assertEqual(row(result, "int")["before"], "—")
        self.assertIn("неучтённые", str(result["notes"]))

    def test_wrong_hand_set_does_not_evaluate_shared_snapshot_against_it(self):
        for slot in ("Weapon3", "Offhand2"):
            result = compare({"str": 65}, {"str": (10, 0, -10)}, slot=slot)
            self.assertFalse(result["rows"])
            self.assertIn("набора I", str(result["notes"]))
        result = compare({"str": 65, "weapon_set": 3}, {"str": (10, 0, -10)}, slot="Offhand3")
        self.assertEqual(result["projected"], {"str": 55})

    def test_partial_item_with_no_attribute_line_is_not_a_known_zero(self):
        result = compare({"str": 19}, {}, old=piece(unknown_count=1), new=piece(requirements={"str": 20}))
        self.assertEqual(row(result, "str")["after"], "—")
        self.assertIn("Проверь бонус", row(result, "str")["detail"])
        self.assertFalse(result["risks"])
        self.assertFalse(result["projected"])

    def test_percentage_modifiers_need_base_and_cannot_be_added_as_points(self):
        for changes in (
            {"str_pct": (0, 15, 15)},
            {"str": (2, 10, 8), "str_pct": (15, 0, -15)},
            {"str": (2, 10, 8), "str_pct": (15, 15, 0)},
        ):
            result = compare({"str": 60}, changes, others={"Weapon1": piece(requirements={"str": 59})})
            self.assertEqual(row(result, "str")["after"], "—")
            self.assertIn("множителей", row(result, "str")["detail"])
            self.assertFalse(result["risks"])
            self.assertFalse(result["projected"])

    def test_new_percentage_bonus_does_not_satisfy_entry_requirement(self):
        result = compare(
            {"str": 60}, {"str": (5, 10, 5), "str_pct": (0, 10, 10)}, new=piece(requirements={"str": 59})
        )
        self.assertIn("55 силы", str(result["risks"]))
        self.assertEqual(row(result, "str")["after"], "—")

    def test_inconsistent_snapshot_and_legacy_requirements_do_not_manufacture_deficits(self):
        result = compare(
            {"str": 4, "int": 30},
            {"str": (15, 0, -15), "int": (10, 8, -2)},
            new=piece(requirements={"str": 12}),
            others={"Boots1": piece("Сапоги", requirements=["invalid"])},
        )
        self.assertNotIn("str", result["projected"])
        self.assertEqual(row(result, "str")["after"], "—")
        self.assertFalse(result["risks"])
        self.assertIn("Проверь снимок", str(result["notes"]))


class SpiritAndInputTests(unittest.TestCase):
    def test_spirit_shortfall_is_not_displayed_as_negative_free_spirit(self):
        result = compare({"free_spirit": 5}, {"spirit": (25, 10, -15)})
        self.assertEqual(row(result, "spirit")["after"], "Дефицит 10")
        self.assertIn("10 духа", str(result["risks"]))
        self.assertNotIn("free_spirit", result["projected"])

    def test_zero_balance_is_not_a_deficit(self):
        for base, change, expected in [(15, (25, 10, -15), 0), (0, (0, 30, 30), 30)]:
            result = compare({"free_spirit": base}, {"spirit": change})
            self.assertEqual(result["projected"]["free_spirit"], expected)
            self.assertFalse(result["risks"])

    def test_spirit_needs_both_item_values_and_current_free_amount(self):
        for sheet, change in [({"dex": 1}, (20, 1, -19)), ({"free_spirit": 1}, (20, None, None))]:
            result = compare(sheet, {"spirit": change})
            self.assertFalse(result["risks"])
            self.assertEqual(row(result, "spirit")["after"], "—")

    def test_no_snapshot_or_current_item_or_invalid_data_no_projection(self):
        changes = {"cold": (10, 15, 5)}
        for result in (
            compare({}, changes),
            compare({"cold": float("nan")}, changes),
            compare({"cold": 20, "weapon_set": True}, changes),
            compare({"cold": 20}, changes, new=piece(identified=False)),
            assess({"cold": 20}, {}, "Ring1", piece(), changes),
        ):
            self.assertFalse(result["rows"])
            self.assertFalse(result["effective"])
            self.assertTrue(result["notes"])

    def test_projection_is_read_only_and_does_not_rebuild_total_from_other_items(self):
        args = (
            {"str": 20, "cold": 49},
            {"Ring1": piece(stats={"str": 5}), "Ring2": piece(stats={"str": 12})},
            "Ring1",
            piece(stats={"str": 8}),
            {"str": (5, 8, 3), "life_pct": (0, 3, 3), "pdps": (30, 45, 15)},
        )
        original = deepcopy(args)
        result = assess(*args)
        self.assertEqual(args, original)
        self.assertEqual(result["projected"], {"str": 23})
        self.assertEqual(len(result["rows"]), 1)
        self.assertEqual(set(result["rows"][0]), {"key", "label", "before", "after", "detail", "tone"})
        self.assertTrue(all(isinstance(v, str) for v in result["rows"][0].values()))

    def test_no_dps_or_life_total_from_item_damage_or_percentages_alone(self):
        result = compare({"str": 30}, {"life_pct": (3, 6, 3), "dps": (10, 20, 10)})
        self.assertFalse(result["rows"])
        self.assertFalse(result["projected"])


if __name__ == "__main__":
    unittest.main()
