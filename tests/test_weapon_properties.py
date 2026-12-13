"""Вымышленные карточки оружия и локальная проверка сохранённых числовых ссылок."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import affix_language
import affix_store
import gear
import mod_source

HEADER = """Item Class: Two Hand Swords
Rarity: Rare
Sample Edge
Corroded Longsword
--------
Physical Damage: 40-60 (augmented)
Elemental Damage: 3-6 (fire), 10-20 (cold)
Critical Hit Chance: 5%
Attacks per Second: 1.40 (augmented)
--------
Requires: Level 24, 45 Str, 18 Dex
--------
Item Level: 24
--------
"""
MODS = """56% increased Physical Damage
Adds 3 to 6 Fire Damage
Adds 10 to 20 Cold Damage
Gain 9 Life per enemy killed
6% increased Attack Speed
Gain 5 Mana per enemy killed"""
RU_MODS = """{ Префикс "Пример" (Уровень: 1) }
56(50–64)% увеличение физического урона
Добавляет от 3(2-4) до 6(5-7) урона от огня
Добавляет от 10(9-13) до 20(14-22) урона от холода
{ Суффикс "Пример" (Уровень: 2) }
Дарует 9(7-9) здоровья за каждого убитого врага
6(5-7)% повышение скорости атаки
Дарует 5(4-5) маны за каждого убитого врага"""


class WeaponProperties(unittest.TestCase):
    def test_russian_and_english_kills_do_not_change_maxima_or_damage(self):
        baseline = gear.parse_item(HEADER)["stats"]
        self.assertEqual(baseline, {"dps": 97.3, "edps": 27.3, "pdps": 70, "crit": 5, "aps": 1.4})
        for mods in (MODS, RU_MODS):
            with self.subTest(first=mods.splitlines()[0]):
                item = gear.parse_item(HEADER + mods)
                self.assertFalse(item["partial"])
                self.assertEqual(item["unknown_count"], 0)
                self.assertEqual(item["stats"], baseline | {"life_on_kill": 9, "mana_on_kill": 5})
                rows = gear.changes(item, gear.parse_item(HEADER))
                self.assertEqual(rows["life_on_kill"], (0, 9, 9))
                self.assertEqual(rows["mana_on_kill"], (0, 5, 5))
                self.assertEqual(rows["dps"], (97.3, 97.3, 0))

    def test_on_hit_and_leech_have_distinct_units(self):
        for mods in (
            "Grants 3 Life per Enemy Hit\nLeeches 6.5% of Physical Damage as Life\nLeeches 5% of Physical Damage as Mana",
            "Дарует 3 здоровья за каждый удар по врагу\n6,5% физического урона от атак похищается в виде здоровья\n5% физического урона от атак похищается в виде маны",
        ):
            item = gear.parse_item(HEADER + MODS + "\n" + mods)
            self.assertFalse(item["partial"])
            self.assertEqual(item["stats"]["life_on_hit"], 3)
            self.assertEqual(item["stats"]["life_on_kill"], 9)
            self.assertEqual(item["stats"]["physical_life_leech"], 6.5)
            self.assertEqual(item["stats"]["physical_mana_leech"], 5)
            self.assertEqual(gear._fmt(6.5, "physical_life_leech"), "6,5%")
            self.assertEqual(gear._fmt(3, "life_on_hit"), "3")
            self.assertNotIn("life", item["stats"])
        self.assertFalse(
            gear._modifier({}, "6% физического урона от атак похищается в виде здоровья", "Ring1")
        )

    def test_recognized_secondary_properties_are_not_weapon_dps(self):
        before = gear.parse_item(HEADER)["stats"]
        item = gear.parse_item(
            HEADER
            + """15% увеличение радиуса обзора
Causes 35% increased Stun Buildup
80% увеличение количества разрушаемой брони
+9 к максимуму свирепости
Generate 2 Glory when you kill an enemy
31% increased Magnitude of Damaging Ailments you inflict"""
        )
        self.assertEqual(
            item["stats"],
            before
            | {
                "light_radius_pct": 15,
                "stun_buildup_pct": 35,
                "armour_break_pct": 80,
                "max_rage": 9,
                "glory_on_kill": 2,
                "ailment_magnitude_pct": 31,
            },
        )
        self.assertFalse(item["partial"])
        crossbow = gear.parse_item(
            HEADER.replace("Two Hand Swords", "Crossbows")
            + """+2 to Level of all Trap Skills
+2 to Trap Limit
32% increased Cooldown Recovery Rate for throwing Traps
38% повышение скорости перезарядки умений гранат
Grenade Skills have +2 Cooldown Uses"""
        )
        self.assertEqual(
            crossbow["stats"],
            before
            | {
                "trap_skills": 2,
                "trap_limit": 2,
                "trap_cooldown": 32,
                "grenade_cooldown": 38,
                "grenade_uses": 2,
            },
        )
        self.assertTrue(gear.WEAPON_UTILITY <= gear._LABEL.keys())
        self.assertFalse({"dps", "pdps", "edps", "life", "mana", "regen"} & gear.WEAPON_UTILITY)

    def test_reduced_requirements_use_the_printed_values_only(self):
        for line in ("20% reduced Attribute Requirements", "20% снижение требований к характеристикам"):
            item = gear.parse_item(HEADER + line)
            self.assertEqual(item["requirements"], {"str": 45, "dex": 18})
            self.assertFalse(item["partial"])
            without = HEADER.replace(", 45 Str, 18 Dex", "")
            self.assertTrue(gear.parse_item(without + line)["partial"])

    def test_unverified_conditional_lines_remain_unknown(self):
        item = gear.parse_item(
            HEADER
            + """Gain 8 Life per enemy killed while moving
Дарует 4 маны за каждого убитого врага при полном здоровье
Leeches 7% of Physical Damage as Life while on Low Life"""
        )
        self.assertTrue(item["partial"])
        self.assertEqual(item["unknown_count"], 3)
        self.assertFalse(gear.WEAPON_UTILITY & item["stats"].keys())


@unittest.skipUnless((ROOT / mod_source.CATALOG_NAME).is_file(), "Нужен локальный каталог свойств PoB2")
class RecoverOnKill(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = affix_store.Catalog(ROOT)
        cls.addClassCleanup(affix_language.use_file, None)

    def setUp(self):
        current = gear.parse_item(HEADER + MODS, include_mod_lines=True)
        self.old = self.catalog.store(current)
        self.old.update(partial=True, unknown_count=2)
        self.old["stats"].pop("life_on_kill")
        self.old["stats"].pop("mana_on_kill")
        refs = self.old["affix_refs"]
        self.assertEqual(refs["missing"], 0)
        self.assertEqual(
            {r[1] for r in refs["rows"]},
            {
                "LocalIncreasedPhysicalDamagePercent2",
                "LocalAddedFireDamageTwoHand1",
                "LocalAddedColdDamageTwoHand3",
                "LifeGainedFromEnemyDeath2",
                "LocalIncreasedAttackSpeed1",
                "ManaGainedFromEnemyDeath2",
            },
        )

    def test_recovers_only_two_fields_without_mutating_or_trusting_rank(self):
        self.old["affix_refs"]["tier"] = 99
        self.old["affix_refs"]["rows"].reverse()
        before = deepcopy(self.old)
        updated = gear.restore_weapon(self.old, self.catalog)
        self.assertEqual(self.old, before)
        self.assertIsNot(updated["stats"], self.old["stats"])
        self.assertEqual(updated["stats"], self.old["stats"] | {"life_on_kill": 9, "mana_on_kill": 5})
        self.assertFalse(updated["partial"])
        self.assertEqual(updated["unknown_count"], 0)
        self.assertEqual(gear.restore_weapon(updated, self.catalog), updated)
        self.assertFalse(
            {"tier", "rank", "flat_fire", "flat_cold", "phys_pct", "attack_speed"} & updated["stats"].keys()
        )

    def test_missing_or_incompatible_evidence_leaves_warning(self):
        for change in (
            lambda o: o.update(unknown_count=3),
            lambda o: o.update(unknown_lines=["Unverified effect"]),
            lambda o: o["affix_refs"].update(missing=1),
            lambda o: o["affix_refs"]["rows"].pop(0),
            lambda o: o["stats"].pop("pdps"),
            lambda o: o["stats"].update(edps=0),
            lambda o: o["stats"].update(dps=1),
            lambda o: o["stats"].update(unsupported=10),
            lambda o: o.update(unknown_count=1),
        ):
            damaged = deepcopy(self.old)
            change(damaged)
            updated = gear.restore_weapon(damaged, self.catalog)
            self.assertTrue(updated["partial"])
            self.assertGreaterEqual(updated["unknown_count"], 0)

    def test_arced_blade_corruption_status_is_not_an_extra_modifier(self):
        header = HEADER.replace("Corroded Longsword", "Arced Blade").replace(
            "Item Level: 24", "Item Level: 32"
        )
        current = gear.parse_item(header + MODS, include_mod_lines=True)
        old = deepcopy(self.catalog.store(current))
        old.update(unknown_count=2, partial=True, corrupted=True)
        for key in ("life_on_kill", "mana_on_kill"):
            old["stats"].pop(key)
        before = deepcopy(old)
        restored = gear.restore_weapon(old, self.catalog)
        self.assertTrue(restored["recovered_effects"])
        self.assertTrue(restored["corrupted"])
        self.assertFalse(restored["partial"])
        self.assertEqual(restored["unknown_count"], 0)
        self.assertEqual(restored["stats"], current["stats"])
        self.assertEqual(old, before)
        # +1 конкретный неразобранный эффект, в отличие от метки Corrupted.
        old["affix_refs"]["missing"] = 1
        old["unknown_count"] = 3
        uncertain = gear.restore_weapon(old, self.catalog)
        self.assertTrue(uncertain["partial"])
        self.assertEqual(uncertain["unknown_count"], 1)
        self.assertEqual(uncertain["stats"], current["stats"])

    def test_existing_base_implicit_prevents_lifting_warning(self):
        old = deepcopy(self.old)
        old["base"] = old["affix_refs"]["base"] = "Dread Longsword"
        old["item_level"] = 80
        result = gear.restore_weapon(old, self.catalog)
        self.assertTrue(result["partial"])
        self.assertEqual(result["stats"]["life_on_kill"], 9)

    def test_no_estimates_without_catalog_identity_and_eligibility(self):
        self.assertEqual(gear.restore_weapon(self.old, None), self.old)
        for change in (
            lambda o: o["affix_refs"].update(rev="not-current"),
            lambda o: o["affix_refs"].update(base="Silver Ring"),
            lambda o: o.pop("affix_refs"),
            lambda o: o.update(item_level=1),
            lambda o: o.update(identified=False),
            lambda o: o.update(rarity="unique"),
            lambda o: o.update(slot="Ring1"),
            lambda o: o.update(kind="sword1"),
        ):
            old = deepcopy(self.old)
            change(old)
            self.assertEqual(gear.restore_weapon(old, self.catalog), old)
        estimated = Mock()
        estimated.report.return_value = {"source": "old", "rows": []}
        self.assertEqual(gear.restore_weapon(self.old, estimated), self.old)

    def test_stale_or_duplicate_roll_is_not_added(self):
        for value in (0, 7.5, 10, True, "9"):
            damaged = deepcopy(self.old)
            ref = next(r for r in damaged["affix_refs"]["rows"] if r[1] == "LifeGainedFromEnemyDeath2")
            ref[3] = [value]
            current = gear.restore_weapon(damaged, self.catalog)
            self.assertTrue(current["partial"])
            self.assertNotIn("life_on_kill", current["stats"])
        doubled = deepcopy(self.old)
        refs = doubled["affix_refs"]["rows"]
        refs.append(next(r for r in refs if r[1] == "LifeGainedFromEnemyDeath2"))
        result = gear.restore_weapon(doubled, self.catalog)
        self.assertTrue(result["partial"])
        self.assertNotIn("life_on_kill", result["stats"])

    def test_existing_stat_is_never_overwritten_or_added_twice(self):
        self.old["stats"]["life_on_kill"] = 4
        updated = gear.restore_weapon(self.old, self.catalog)
        self.assertEqual(updated["stats"]["life_on_kill"], 4)
        self.assertEqual(updated["stats"]["mana_on_kill"], 5)
        self.assertTrue(updated["partial"])


if __name__ == "__main__":
    unittest.main()
