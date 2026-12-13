"""Синтетические примеры. Имена модов сверены с PoE2DB, расходуемые эффекты не постоянны.

https://poe2db.tw/ru/Wands · https://poe2db.tw/us/Wands
https://poe2db.tw/ru/Staves · https://poe2db.tw/us/Amulets · https://poe2db.tw/ru/Rings
"""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_gear import EN_SWORD, RU_SWORD, gear

import preferences
from gear import _LABEL, _PERCENT, changes, compare, parse_item


class FullModifiers(unittest.TestCase):
    def test_resistances_do_not_change_their_own_cap(self):
        item = gear(
            "Amulets",
            """+8% to all Elemental Resistances
+2% to all maximum Elemental Resistances
+3% к максимальному сопротивлению огню
-5% к сопротивлению холоду и молнии
+12% к сопротивлению хаосу
+1% to Maximum Chaos Resistance""",
        )
        self.assertEqual(
            item["stats"],
            {
                "fire": 8,
                "cold": 3,
                "lightning": 3,
                "chaos": 12,
                "max_fire": 5,
                "max_cold": 2,
                "max_lightning": 2,
                "max_chaos": 1,
            },
        )
        self.assertFalse(item["partial"])
        self.assertTrue(item["stats"].keys() <= _PERCENT)

    def test_local_defence_uses_headers_once_global_is_separate(self):
        item = gear(
            "Body Armours",
            """+12 to Armour
+25 к максимуму энергетического щита
14% increased Armour and Energy Shield
18% увеличение энергетического щита
5% increased Global Armour""",
            props="Armour: 485 (augmented)\nEnergy Shield: 135",
        )
        self.assertEqual(item["stats"], {"armour": 485, "es": 135, "armour_pct": 5})
        self.assertFalse(item["partial"])
        belt = gear(
            "Belts",
            """+40 к броне
+30 to maximum Energy Shield
9% увеличение брони и уклонения
8% increased maximum Energy Shield""",
        )
        self.assertEqual(
            belt["stats"], {"armour": 40, "es": 30, "armour_pct": 9, "evasion_pct": 9, "es_pct": 8}
        )
        missing = gear("Helmets", "20% increased Armour")
        self.assertEqual(missing["unknown_lines"], ["20% increased Armour"])

    def test_caster_weapon_without_attack_uses_spell_lines(self):
        wand = gear(
            "Wands",
            """На 38% больше урона от чар
45% increased Spell Damage
4% reduced Spell Damage
14% повышение скорости сотворения чар
+3 к уровню всех камней умений чар
+1 to Level of all Fire Spell Skills
32% increased Critical Hit Chance for Spells
Добавляет от 2 до 12 урона от холода к чарам""",
        )
        self.assertEqual(
            wand["stats"],
            {
                "spell_more": 38,
                "spell_pct": 41,
                "cast_speed": 14,
                "spell_skills": 3,
                "fire_spell_skills": 1,
                "spell_crit_pct": 32,
                "spell_flat_cold": 7,
            },
        )
        self.assertFalse(wand["partial"])
        other = gear("Wands", "32% more Spell Damage\n10% increased Cast Speed")
        result = compare(wand, other, 50, "generic", ["spell_pct", "cast_speed"])
        self.assertEqual(result["tone"], "good")
        self.assertEqual(result["rows"][0][-1], "+41 п.п.")
        self.assertEqual(result["rows"][1][-1], "+6 п.п.")

    def test_attack_and_spell_flat_damage_and_crit_bonuses_stay_separate(self):
        item = gear(
            modifiers="""Adds 2 to 6 Fire Damage to Attacks
Adds 7 to 11 Fire Damage to Spells
Добавляет от 2 до 6 урона хаосом к чарам
12% increased Critical Hit Chance
10% повышение шанса критического удара атаками
15% increased Critical Damage Bonus
18% увеличение бонуса критического урона от чар
7% increased Elemental Damage with Attacks
15% увеличение урона от стихий"""
        )
        self.assertEqual(
            item["stats"],
            {
                "flat_fire": 4,
                "spell_flat_fire": 9,
                "spell_flat_chaos": 4,
                "crit_pct": 12,
                "attack_crit_pct": 10,
                "crit_bonus": 15,
                "spell_crit_bonus": 18,
                "elem_pct": 7,
                "elemental_pct": 15,
            },
        )

    def test_local_weapon_damage_and_speed_not_counted_twice(self):
        for raw in (RU_SWORD, EN_SWORD):
            self.assertFalse(parse_item(raw)["partial"])
        sword = parse_item(
            RU_SWORD + "\n20% increased Critical Hit Chance\n12% increased Global Critical Hit Chance"
        )
        self.assertEqual(sword["stats"]["crit"], 6.5)
        self.assertEqual(sword["stats"]["crit_pct"], 12)
        self.assertEqual(sword["stats"]["dps"], 86.8)
        self.assertFalse(sword["partial"])
        self.assertFalse({"attack_speed", "flat_phys", "phys_pct"} & sword["stats"].keys())

    def test_local_critical_chance_and_dual_modifiers(self):
        bow = gear(
            "Bows",
            "+4% to Critical Hit Chance",
            props="Critical Hit Chance: 9% (augmented)\nPhysical Damage: 3-5\nAttacks per Second: 1.5",
        )
        self.assertEqual(bow["stats"]["crit"], 9)
        self.assertEqual(bow["unknown_count"], 0)
        ring = gear(
            modifiers="+10 to Strength and Intelligence\n+5 к силе и ловкости\n"
            "12% reduced Attack and Cast Speed"
        )
        self.assertEqual(
            ring["stats"], {"str": 15, "int": 10, "dex": 5, "attack_speed": -12, "cast_speed": -12}
        )

    def test_levels_and_damage_scopes_are_not_interchangeable(self):
        item = gear(
            "Amulets",
            """+1 to Level of all Skills
+2 к уровню всех камней умений снарядов
+3 to Level of all Minion Skill Gems
+1 to Level of all Cold Skills
+2 к уровню всех камней умений чар холода
+4 к уровню всех камней умений физических чар
12% increased Attack Damage
22% increased Projectile Damage
15% increased Projectile Speed
18% увеличение урона в ближнем бою
Minions deal 23% increased Damage""",
        )
        self.assertEqual(
            item["stats"],
            {
                "skills": 1,
                "projectile_skills": 2,
                "minion_skills": 3,
                "cold_skills": 1,
                "cold_spell_skills": 2,
                "physical_spell_skills": 4,
                "attack_pct": 12,
                "projectile_pct": 22,
                "projectile_speed": 15,
                "melee_pct": 18,
                "minion_pct": 23,
            },
        )

    def test_resources_and_attributes_separate_flat_and_rate(self):
        item = gear(
            "Rings",
            """+51 к максимуму маны
8% increased maximum Mana
Регенерация 1,75 маны в секунду
17% повышение скорости регенерации маны
12% increased Life Regeneration Rate
Regenerate 4.25 Life per second
+9 to all Attributes
5% increased Strength
6% повышение меткости
+55 к меткости""",
        )
        self.assertEqual(
            item["stats"],
            {
                "mana": 51,
                "mana_pct": 8,
                "mana_regen": 1.75,
                "mana_regen_pct": 17,
                "regen_pct": 12,
                "regen": 4.25,
                "str": 9,
                "dex": 9,
                "int": 9,
                "str_pct": 5,
                "accuracy_pct": 6,
                "accuracy": 55,
            },
        )

    def test_only_unparsed_effect_lines_are_returned(self):
        lines = [
            "+62 to maximum Life (while moving)",
            "15% увеличение урона от чар при полном здоровье",
            "Cannot be Frozen",
            "Adds 9 to 11 Fire Damage",
        ]
        item = gear(
            modifiers="\n".join(
                [
                    "{ Prefix Modifier (Tier: 2) }",
                    "+7 to Spirit (implicit)",
                    *lines,
                    "--------",
                    "Corrupted",
                    "some PRIVATE text",
                    "Character: SECRET",
                    "Note : TOKEN",
                    "10% increased Spell Damage",
                ]
            )
        )
        self.assertEqual(item["stats"], {"spirit": 7})
        self.assertEqual(item["unknown_lines"], lines)
        self.assertEqual(item["unknown_count"], len(lines))
        self.assertTrue(item["partial"])
        self.assertTrue(item["corrupted"])
        for text in ("PRIVATE", "SECRET", "TOKEN", "Tier:"):
            self.assertNotIn(text, json.dumps(item))
        item.pop("unknown_lines")
        self.assertNotIn("while moving", json.dumps(item))

    def test_chat_and_note_tails_are_never_treated_as_properties(self):
        for note in ("Note:", "Заметка:", "Примечание :", "@From", "#global", "https://private"):
            item = gear(modifiers=f"+10 to maximum Mana\n--------\n{note} PRIVATE\n+8 to Spirit while moving")
            self.assertEqual(item["unknown_count"], 0)
            self.assertNotIn("PRIVATE", str(item))
            self.assertNotIn("while moving", str(item))

    def test_suggestions_are_exact_and_all_options_have_labels(self):
        self.assertTrue(preferences.OPTIONS.keys() <= _LABEL.keys())
        lines = [
            "Cast Speed",
            "Урон от чар",
            "+2 to Level of all Projectile Skills",
            "20% повышение скорости регенерации маны",
            "Spell damage on full life",
        ]
        self.assertEqual(
            preferences.suggest([{"active": True, "stats": lines}]),
            ["cast_speed", "spell_pct", "projectile_skills", "mana_regen"],
        )


class AllChanges(unittest.TestCase):
    def test_physical_weapon_includes_total_and_zero_rows(self):
        bow = gear("Bows", props="Physical Damage: 20-30\nAttacks per Second: 1.4")
        self.assertEqual(
            changes(bow, bow),
            {
                "pdps": (35, 35, 0),
                "edps": (0, 0, 0),
                "dps": (35, 35, 0),
                "aps": (1.4, 1.4, 0),
            },
        )
        self.assertEqual(changes(bow, None)["dps"], (None, 35, None))

    def test_malformed_weapon_damage_is_not_a_zero_physical_roll(self):
        old = parse_item(RU_SWORD)
        item = parse_item(RU_SWORD.replace("30–70", "unknown"))
        self.assertTrue(item["partial"])
        self.assertEqual(changes(item, old)["dps"], (86.8, None, None))

    def test_only_full_known_cards_allow_a_zero_for_absent_mods(self):
        old = gear(modifiers="+20 to maximum Life")
        known = gear(modifiers="+45 to maximum Mana")
        self.assertEqual(changes(known, old), {"life": (20, 0, -20), "mana": (0, 45, 45)})
        for item in (
            gear(),
            gear(modifiers="Unidentified"),
            gear(modifiers="+5 to maximum Mana", rarity="Unique"),
            gear(modifiers="+20 to maximum Mana\n+50 to maximum Life while moving"),
        ):
            self.assertEqual(changes(item, old)["life"], (20, None, None))
            self.assertEqual(changes(old, item)["life"], (None, 20, None))


if __name__ == "__main__":
    unittest.main()
