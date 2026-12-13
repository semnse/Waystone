"""Синтетические вещи и строки гайдов, без обращения к профилю или игре."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_gear import boots, gear

import preferences
from gear import compare


def custom(item, current, *keys, level=50):
    return compare(item, current, level, profile="generic", priorities=list(keys))


def bow(speed="1.40", damage="20-40", mods=""):
    return gear("Bows", mods, props=f"Physical Damage: {damage}\nAttacks per Second: {speed}")


class Suggestions(unittest.TestCase):
    def test_clean_keeps_only_unique_known_keys_in_order(self):
        keys = ["accuracy", [], 1, "life", "accuracy", None, "life_pct", "unknown", {}]
        self.assertEqual(preferences.clean(keys), ["accuracy", "life"])
        for invalid in (None, 5, "life", {"life": True}):
            self.assertEqual(preferences.clean(invalid), [])

    def test_active_stat_lines_only(self):
        planned = [
            {"name": "Spirit", "active": True, "stats": ["DPS", "Life", "Accuracy Rating", "Life"]},
            {"active": False, "stats": ["Mana", "Уклонение"]},
            {"stats": ["Movement Speed"]},
            {"active": True, "stats": "Armour"},
            {"active": True, "stats": [None, {}, "+24% к сопротивлению холоду", "Скорость атаки"]},
        ]
        self.assertEqual(preferences.suggest(planned), ["dps", "life", "accuracy", "cold", "attack_speed"])
        self.assertEqual(planned[0]["stats"], ["DPS", "Life", "Accuracy Rating", "Life"])

    def test_supported_positive_modifiers_and_groups(self):
        lines = [
            "+80 к максимуму здоровья",
            "+21% to Fire and Chaos Resistances",
            "Elemental Resistances",
            "Armour / Уклонение",
            "+2 to Level of all Skills",
            "20% повышение скорости передвижения",
            "Energy Shield",
            "Физический урон в секунду",
        ]
        self.assertEqual(
            preferences.suggest([{"active": True, "stats": lines}]),
            [
                "life",
                "fire",
                "chaos",
                "cold",
                "lightning",
                "armour",
                "evasion",
                "skills",
                "move_speed",
                "es",
                "pdps",
            ],
        )

    def test_no_guessing_from_prose_negation_or_unrelated_effects(self):
        lines = [
            "Life Flask",
            "Life on Kill",
            "No life",
            "Не нужна броня",
            "Урон от огня",
            "If possible, Life",
            "+12% to Fire Resistance while moving",
            "-20% to Cold Resistance",
            "Spell DPS",
            "+3 to Level of all Fire Skills",
            "Critical Strike Damage",
            "Armour Break",
        ]
        self.assertEqual(preferences.suggest([{"active": True, "stats": lines}]), [])

    def test_every_option_maps_to_a_real_row(self):
        for key, label in preferences.OPTIONS.items():
            with self.subTest(key=key):
                self.assertEqual(preferences.suggest([{"active": True, "stats": [label]}]), [key])
                old = bow()
                old["stats"][key] = 1
                new = old | {"stats": old["stats"] | {key: 2}}
                result = custom(new, old, key)
                self.assertEqual(result["tone"], "good")
                self.assertTrue(result["rows"][0][-1].startswith("+1"))


class PersonalComparisons(unittest.TestCase):
    def test_explicit_order_drives_comparison_and_preserves_other_rows(self):
        old = gear(modifiers="+40 to maximum Life\n+20 to Accuracy Rating\n+10 to maximum Mana")
        new = gear(modifiers="+60 to maximum Life\n+25 to Accuracy Rating\n+20 to maximum Mana")
        result = custom(new, old, "mana", "accuracy", "mana")
        self.assertEqual([row[0] for row in result["rows"]], ["Мана", "Меткость", "Здоровье"])
        self.assertEqual(result["tone"], "good")
        self.assertEqual(custom(old, new, "accuracy")["tone"], "warn")
        self.assertEqual(custom(new, old, "spirit")["tone"], "neutral")

    def test_no_custom_selection_preserves_both_profiles(self):
        old, new = boots(10), boots(15)
        for profile in ("generic", "cyclone"):
            before = compare(new, old, 50, profile)
            for keys in ([], ["unsupported"], None):
                self.assertEqual(compare(new, old, 50, profile, keys), before)

    def test_own_weapon_priorities_work_with_any_weapon_set(self):
        old, new = bow(), bow("1.60")
        for slot in ("Weapon1", "Weapon2", "Weapon3"):
            result = custom(new | {"target_slot": slot}, old, "dps")
            self.assertEqual(result["tone"], "good")
            self.assertEqual(result["rows"][0], ["Весь урон/с оружия", "42", "48", "+6"])
            self.assertNotIn("меч", str(result))
        self.assertEqual(custom(new, old, "attack_speed")["rows"][0][0], "Атак в секунду")
        self.assertEqual(compare(new, old, 50, priorities=["pdps"])["tone"], "good")
        self.assertEqual(custom(bow(""), old, "dps")["tone"], "warn")

    def test_flat_and_percentage_life_are_not_added(self):
        old = gear(modifiers="+40 to maximum Life\n5% increased maximum Life")
        new = gear(modifiers="+60 to maximum Life\n3% increased maximum Life")
        result = custom(new, old, "life")
        self.assertEqual(result["tone"], "warn")
        self.assertEqual([row[-1] for row in result["rows"]], ["+20", "-2 п.п."])

    def test_gains_do_not_hide_protection_losses_and_requirements(self):
        result = custom(boots(30, 10, 5), boots(20, 65, 20), "move_speed")
        self.assertEqual(result["tone"], "warn")
        self.assertIn("-55", str(result["reasons"]))
        self.assertIn("-15 п.п.", str(result["reasons"]))
        old = gear(modifiers="+5 to maximum Mana\n+15 to Dexterity")
        for req, tone in (("Level 65", "bad"), ("40 (unmet) Dex", "bad"), ("40 Dex", "warn")):
            item = gear(modifiers="+20 to maximum Mana\n+15 to Dexterity", req=req)
            self.assertEqual(custom(item, old, "mana")["tone"], tone)
        self.assertEqual(custom(gear(modifiers="+20 to maximum Mana"), old, "mana")["tone"], "warn")
        self.assertEqual(custom(boots(25), boots(10), "move_speed", level=0)["tone"], "warn")

    def test_unique_unidentified_and_incompatible_items(self):
        unique = gear("Boots", rarity="Unique", name="Wake of Destruction")
        for new, old in ((boots(20), unique), (unique, boots(20))):
            result = custom(new, old, "move_speed")
            self.assertEqual(result["tone"], "warn")
            self.assertNotIn("Cyclone", str(result))
        for new, old in (
            (boots(20), gear()),
            (bow(), gear("Wands")),
            (gear("Boots", "Unidentified"), boots(20)),
        ):
            self.assertEqual(custom(new, old, "life")["rows"], [])
        old = gear("Shields", props="Block Chance: 20%")
        new = gear("Shields", props="Block Chance: 30%")
        self.assertEqual(custom(new, old, "block")["tone"], "warn")

    def test_absent_chance_header_has_no_delta(self):
        for key, item, old in (
            ("crit", bow("1.60\nCritical Hit Chance: 9%"), bow()),
            ("block", gear("Shields", props="Block Chance: 25%"), gear("Shields", props="Armour: 50")),
        ):
            result = custom(item, old, key, "dps")
            self.assertEqual(result["tone"], "warn")
            self.assertEqual(result["rows"][0][1], "—")
            self.assertEqual(result["rows"][0][-1], "—")

    def test_unknown_effects_and_empty_cards_are_not_zero(self):
        old = gear(modifiers="+25 to maximum Life")
        partial = gear(modifiers="+50 to maximum Life\n+60 to Spirit while moving")
        self.assertEqual(partial["unknown_lines"], ["+60 to Spirit while moving"])
        self.assertNotIn("while moving", str({k: v for k, v in partial.items() if k != "unknown_lines"}))
        self.assertEqual(custom(partial, old, "life")["tone"], "warn")
        for item in (gear(), gear(modifiers="+50 to maximum Life while moving")):
            result = custom(old, item, "life")
            self.assertEqual(result["tone"], "warn")
            self.assertEqual(result["rows"][0][1:], ["—", "25", "—"])


if __name__ == "__main__":
    unittest.main()
