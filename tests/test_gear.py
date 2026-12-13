"""Автономные примеры, составленные по публичным форматам Ctrl+C и Ctrl+Alt+C.

https://github.com/Kvan7/Exiled-Exchange-2/issues/1033  требования RU и EN
https://github.com/Kvan7/Exiled-Exchange-2/issues/677   тиры и смешанный язык
https://github.com/Kvan7/Exiled-Exchange-2/issues/446#issuecomment-2692863351  оружие
https://github.com/Kvan7/Exiled-Exchange-2/issues/46    флаконы
https://github.com/Kvan7/Exiled-Exchange-2/issues/971   обереги
https://github.com/Kvan7/Exiled-Exchange-2/issues/809   неопознанная вещь
"""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gear import compare, parse_item

RU_SWORD = """Класс предмета: Двуручные мечи
Редкость: Редкий
Клинок теста
Ржавый длинный меч
--------
Качество: +20% (augmented)
Физический урон: 30–70 (augmented)
Урон от холода: 2-10 (cold)
Урон от молнии: 1-11 (lightning)
Шанс крит. попадания: 6,5% (augmented)
Атак в секунду: 1,40 (augmented)
--------
Требуется: Уровень 23, 38 Сила, 18 Ловк
--------
Гнезда: S S
--------
Уровень предмета: 77
--------
40% увеличение физического урона (rune)
Добавляет от 10 до 16 физического урона
Добавляет от 2 до 10 урона от холода
10% повышение скорости атаки
+2 к уровню всех камней умений ближнего боя
--------
Осквернено"""

EN_SWORD = """Item Class: Two Hand Swords
Rarity: Rare
Test Blade
Corroded Longsword
--------
Physical Damage: 28-52 (augmented)
Elemental Damage: 2-10 (cold), 1-11 (lightning)
Attacks per Second: 1.40
--------
Requirements:
Level: 20
Str: 24
Dex: 12
--------
Item Level: 50
--------
{ Prefix Modifier "Test" (Tier: 1) — Attack }
Adds 3(2-5) to 9(7-11) Physical Damage
{ Suffix Modifier "Test" (Tier: 3) }
+2 to Level of all Melee Skills"""


def gear(kind="Rings", modifiers="", *, props="", name="Test", rarity="Rare", req="Level 10"):
    return parse_item(f"""Item Class: {kind}
Rarity: {rarity}
{name}
--------
{props}
--------
Requires: {req}
--------
Item Level: 80
--------
{modifiers}""")


def boots(speed, life=10, res=0):
    return gear(
        "Boots", f"{speed}% increased Movement Speed\n+{life} to maximum Life\n+{res}% to Fire Resistance"
    )


class Parsing(unittest.TestCase):
    def test_old_and_new_requirements_are_separate_from_ilvl(self):
        new = parse_item("\ufeff" + RU_SWORD.replace("\n", "\r\n").replace("38 Сила", "38\xa0(unmet) Сила"))
        self.assertEqual(
            (new["slot"], new["kind"], new["name"], new["base"]),
            ("Weapon1", "sword2", "Клинок теста", "Ржавый длинный меч"),
        )
        self.assertEqual((new["level"], new["item_level"]), (23, 77))
        self.assertEqual(new["requirements"], {"str": 38, "dex": 18})
        self.assertEqual(new["unmet"], ["str"])
        self.assertTrue(new["corrupted"])
        old = parse_item(EN_SWORD)
        self.assertEqual((old["level"], old["requirements"]), (20, {"str": 24, "dex": 12}))

    def test_weapon_headers_include_their_own_modifiers(self):
        stats = parse_item(RU_SWORD)["stats"]
        self.assertEqual(stats, {"pdps": 70, "aps": 1.4, "edps": 16.8, "dps": 86.8, "melee": 2, "crit": 6.5})
        en = parse_item(EN_SWORD)["stats"]
        self.assertEqual(en["pdps"], 56)
        self.assertEqual(en["edps"], 16.8)
        self.assertEqual(en["melee"], 2)
        self.assertNotIn("flat_phys", en)

    def test_no_double_counted_defence_and_no_conditional_buffs(self):
        item = parse_item("""Класс предмета: Обувь
Редкость: Редкий
Trail Steps
Меховые сапоги
--------
Броня: 121 (augmented)
Энергетический щит: 18 (augmented)
--------
Требования:
Уровень: 26
Инт: 31 (unmet)
--------
Уровень предмета: 44
--------
{ Префикс "Пробный" (Уровень: 1) — Здоровье }
+75(71-79) к максимуму здоровья
+31 к броне
+12 к максимуму энергетического щита
25% увеличение брони
20% повышение скорости передвижения (desecrated)
10% повышение скорости атаки с полной маной
+27(25-30)% к сопротивлению холоду
+10% к сопротивлению всем стихиям (implicit)
+9% к сопротивлению огню и молнии (rune)
+2% к максимальному сопротивлению холоду
Регенерация 2.5 здоровья в секунду""")
        self.assertEqual(
            item["stats"],
            {
                "armour": 121,
                "es": 18,
                "life": 75,
                "move_speed": 20,
                "fire": 19,
                "cold": 37,
                "max_cold": 2,
                "lightning": 19,
                "regen": 2.5,
            },
        )
        self.assertEqual((item["level"], item["unmet"]), (26, ["int"]))

    def test_attributes_resistances_and_added_damage(self):
        stats = gear(
            "Amulets",
            """+17 to all Attributes (implicit)
+5 to Dexterity
+14% to Fire and Chaos Resistances
-6% to all Elemental Resistances
+9% to Cold Resistance while moving
+25 to Spirit
Adds 3(1-4) to 6(5-9) Physical Damage to Attacks
Adds 1 to 4 Physical Damage to Attacks (implicit)
Adds 8 to 10 Lightning Damage to Spells
Adds 99 to 123 Cold damage to Attacks while on Full Life
+2 to Level of all Melee Skills""",
        )["stats"]
        self.assertEqual(
            stats,
            {
                "str": 17,
                "dex": 22,
                "int": 17,
                "spirit": 25,
                "melee": 2,
                "fire": 8,
                "cold": -6,
                "lightning": -6,
                "chaos": 14,
                "flat_phys": 7,
                "spell_flat_lightning": 9,
            },
        )

    def test_russian_attack_bonus_and_attributes(self):
        item = gear(
            "Перчатки",
            """+11 ко всем характеристикам
Добавляет от 8 до 16 физического урона к атакам
Добавляет от 1 до 5 урона от молнии к атакам
15% повышение скорости атаки
+8 к силе""",
        )
        self.assertEqual(
            item["stats"],
            {"str": 19, "dex": 11, "int": 11, "flat_phys": 12, "flat_lightning": 3, "attack_speed": 15},
        )

    def test_flasks_and_charms(self):
        flask = gear(
            "Life Flasks",
            "59% increased Amount Recovered",
            props="Recovers 1129 (augmented) Life over 5 Seconds\nConsumes 10 of 102 (augmented) Charges on use",
        )
        self.assertEqual(flask["stats"], {"recovery": 1129, "seconds": 5, "uses": 10})
        charm = gear(
            "Обереги",
            "+25% к сопротивлению холоду",
            props="Lasts 3.40 (augmented) Seconds\nConsumes 20 of 60 Charges on use",
        )
        self.assertEqual(charm["stats"], {"seconds": 3.4, "uses": 3})

    def test_valid_clipboard_does_not_persist_notes(self):
        item = parse_item(EN_SWORD + "\n--------\nNote: PRIVATE\n+500 to maximum Life")
        data = json.dumps(item, ensure_ascii=False)
        self.assertNotIn("PRIVATE", data)
        self.assertNotIn("Item Class:", data)
        self.assertNotIn("life", item["stats"])
        self.assertNotIn("Tier:", data)

    def test_rejects_unrelated_incomplete_and_concatenated_clipboards(self):
        bad = [
            None,
            42,
            " ",
            "CLIENT_SECRET",
            "https://example.org/?q=Item Class:",
            "Rarity: Rare\nGold Ring\n--------\nItem Level: 9",
            EN_SWORD.replace("Item Level: 50", ""),
            EN_SWORD + "\n" + RU_SWORD,
            EN_SWORD.replace("Test Blade", "https://example.com"),
            EN_SWORD.replace("Rare", "Currency"),
            RU_SWORD * 1000,
        ]
        for text in bad:
            with self.subTest(text=str(text)[:16]), self.assertRaisesRegex(ValueError, "[А-Яа-я]"):
                parse_item(text)


class Comparisons(unittest.TestCase):
    def test_weapon_change_is_local_and_numeric(self):
        result = compare(parse_item(RU_SWORD), parse_item(EN_SWORD), 23)
        self.assertEqual(result["tone"], "good")
        self.assertEqual(result["rows"][0], ["Физ. урон/с оружия", "56", "70", "+14"])
        self.assertIn("без умений", " ".join(result["reasons"]))
        self.assertEqual(compare(parse_item(EN_SWORD), parse_item(RU_SWORD), 25)["tone"], "bad")

    def test_missing_weapon_speed_is_not_zero(self):
        item = parse_item(EN_SWORD.replace("Attacks per Second: 1.40", ""))
        self.assertNotIn("pdps", item["stats"])
        result = compare(item, parse_item(RU_SWORD), 45)
        self.assertEqual(result["tone"], "warn")
        self.assertEqual(result["rows"][0][-2:], ["—", "—"])

    def test_unmet_and_level_gates(self):
        current = boots(5)
        self.assertEqual(compare(boots(20), current, 9)["tone"], "bad")
        self.assertEqual(compare(boots(20), current, 10)["tone"], "good")
        self.assertEqual(compare(boots(20), current, 0)["tone"], "warn")
        item = gear("Boots", "25% increased Movement Speed", req="Level 10, 60 (unmet) Dex")
        self.assertIn("ловкость", compare(item, current, 15)["reasons"][0])
        self.assertEqual(compare(item, current, 15)["tone"], "bad")

    def test_boots_upgrade_and_loss_of_protection(self):
        result = compare(boots(20, 80, 5), boots(15, 95, 30), 51)
        self.assertEqual(result["tone"], "warn")
        self.assertEqual(result["rows"][0][1:], ["15%", "20%", "+5 п.п."])
        self.assertIn("-25 п.п.", " ".join(result["reasons"]))
        self.assertIn("-15", " ".join(result["reasons"]))
        self.assertEqual(compare(boots(20), boots(5), 41, "generic")["tone"], "neutral")

    def test_no_current_unknown_and_unidentified(self):
        self.assertEqual(compare(boots(30), None, 60)["tone"], "neutral")
        self.assertEqual(compare(gear("Jewels"), None, 40)["rows"], [])
        for state in ("Unidentified", "Неопознано", "Не опознан"):
            item = gear("Boots", state)
            self.assertFalse(item["identified"])
            self.assertEqual(compare(item, boots(30), 60)["rows"], [])
            self.assertEqual(compare(boots(30), item, 60)["tone"], "warn")

    def test_rings_and_weapon_sets(self):
        item = gear("Rings", "Adds 4 to 9 Physical damage to Attacks") | {"target_slot": "Ring2"}
        old = gear("Кольца", "Добавляет от 1 до 4 физического урона к атакам") | {"slot": "Ring2"}
        self.assertEqual(compare(item, old, 41)["tone"], "good")
        self.assertEqual(compare(item, boots(20), 41)["rows"], [])
        self.assertEqual(compare(item | {"target_slot": "Helm1"}, old, 41)["rows"], [])
        dagger = gear("Daggers", props="Physical Damage: 10-80\nAttacks per Second: 1.6")
        self.assertIn("Shroud", compare(dagger | {"target_slot": "Weapon2"}, None, 41)["reasons"][0])
        self.assertEqual(compare(dagger, parse_item(RU_SWORD), 41)["tone"], "warn")
        self.assertEqual(compare(gear("Life Flasks"), gear("Mana Flasks"), 41)["rows"], [])

    def test_offhand_allows_one_handed_weapons_but_never_equates_them_with_shields(self):
        dagger = gear("Кинжалы", props="Physical Damage: 10-80\nAttacks per Second: 1.6")
        left = dagger | {"target_slot": "Offhand3"}
        result = compare(left, dagger, 41)
        self.assertEqual(result["tone"], "warn")
        self.assertIn("стоек", result["reasons"][0])
        self.assertTrue(result["rows"])
        buckler = gear("Баклеры", props="Block chance: 20%")
        for item, old in ((left, buckler), (buckler, dagger)):
            self.assertEqual(compare(item, old, 41)["rows"], [])
            self.assertEqual(compare(item, old, 41)["tone"], "warn")
        two_hander = parse_item(RU_SWORD) | {"target_slot": "Offhand3"}
        self.assertEqual(compare(two_hander, dagger, 41)["tone"], "bad")

    def test_wake_unique_getting_and_replacing(self):
        for name in ("Wake of Destruction", "Зачинщики разрушений"):
            wake = gear("Boots", name=name, rarity="Unique")
            found = compare(wake, boots(20), 55)
            self.assertIn("Cyclone", found["reasons"][0])
            lost = compare(boots(30), wake, 55)
            self.assertIn("шокированной земли", " ".join(lost["reasons"]))
            self.assertEqual(lost["tone"], "warn")
            generic = compare(boots(30), wake, 55, "generic")
            self.assertNotIn("Cyclone", str(generic))

    def test_other_unique_generic_and_summary_shape(self):
        rare = gear("Rings", "+60 to maximum Life")
        special = gear("Rings", "+10% to all Elemental Resistances", name="The Taming", rarity="Unique")
        for item, old in ((rare, special), (special, rare), (special, None)):
            result = compare(item, old, 50)
            self.assertEqual(result["tone"], "warn")
            self.assertLessEqual(len(result["verdict"]), 32)
            self.assertTrue(result["reasons"])
            self.assertTrue(
                all(len(row) == 4 and all(isinstance(v, str) for v in row) for row in result["rows"])
            )


if __name__ == "__main__":
    unittest.main()
