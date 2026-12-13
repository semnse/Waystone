"""Синтетические карточки RU/EN. Реальный формат локализованных заголовков
проверен по https://github.com/Kvan7/Exiled-Exchange-2/issues/677.
"""

import copy
import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_character_file import piece, response
from test_gear import EN_SWORD, RU_SWORD
from test_wardrobe_import import BOOTS, RING, code, export

import affix_language as language
import character_file
import gear
import wardrobe_import
from distribution import build_affix_language


def boots(mods):
    return f"""Класс предмета: Обувь
Редкость: Редкий
Тест
Ботинки с кинжалом
--------
Уклонение: 119
Энергетический щит: 45
--------
Требуется: Уровень 65, 35 Ловк, 35 Инт
--------
Уровень предмета: 84
--------
{mods}"""


class LanguageTests(unittest.TestCase):
    def test_exact_and_embedded_magic_base_names(self):
        for ru, en in (
            ("Ржавый длинный меч", "Corroded Longsword"),
            ("Ботинки с кинжалом", "Daggerfoot Shoes"),
            ("Громадный флакон жизни", "Gargantuan Life Flask"),
            ("Великий флакон маны", "Colossal Mana Flask"),
            ("Кольцо с рубином", "Ruby Ring"),
            ("Золотое кольцо", "Gold Ring"),
        ):
            self.assertEqual(language.base_name(ru), en)
            self.assertEqual(language.display_base(en), ru)
        name = "Дальновидный Громадный флакон жизни непрерывности"
        self.assertEqual(language.base_name(name), "Gargantuan Life Flask")
        ambiguous = "Золотое кольцо Кольцо с рубином"
        self.assertEqual(language.base_name(ambiguous), ambiguous)

    def test_rolled_decimal_negative_and_multiple_values_are_preserved(self):
        pairs = [
            ("+80(70–89) к максимуму здоровья", "+80(70-89) to maximum Life"),
            ("-11(-15--8)% к сопротивлению хаосу", "-11(-15--8)% to Chaos Resistance"),
            ("2,4(2,1–2,9)% к шансу критического удара", "2.4(2.1-2.9)% to Critical Hit Chance"),
            (
                "Добавляет от 2(1-3) до 12(9-13) урона от холода к чарам",
                "Adds 2(1-3) to 12(9-13) Cold Damage to Spells",
            ),
            ("Регенерация 4,25 здоровья в секунду", "4.25 Life Regeneration per second"),
            ("Получает зарядов в секунду: 0,2", "Gains 0.2 Charges per Second"),
            ("25% от восстановления применяется мгновенно", "25% of Recovery applied Instantly"),
            ("На 37% больше урона от чар", "37% more Spell Damage"),
            ("35% повышение скорости передвижения", "35% increased Movement Speed"),
        ]
        for ru, en in pairs:
            with self.subTest(ru=ru):
                self.assertEqual(language.to_english(ru).casefold(), en.casefold())
                self.assertEqual(language.to_english(language.display(en)).casefold(), en.casefold())

    def test_no_false_translation_for_ambiguous_or_free_text(self):
        for text in (
            "5% физического урона от атак похищается в виде здоровья",
            "+28 к максимуму здоровья только по праздникам",
            "Огню +14 или +17",
        ):
            self.assertEqual(language.to_english(text), text)
        self.assertEqual(language.display("Unknown Effect while moving"), "Unknown Effect while moving")

    def test_dash_between_two_added_damage_values_is_not_a_negative_roll(self):
        self.assertEqual(
            language.to_english("Добавляет 2–12 урона от холода к чарам"),
            "Adds 2 to 12 Cold Damage to Spells",
        )
        self.assertEqual(language.to_english("Adds 3-5 Physical Damage"), "Adds 3 to 5 Physical Damage")

    def test_packaged_pairs_keep_placeholder_count_and_do_not_change_rolls(self):
        data = json.loads(gzip.decompress((ROOT / "affix_ru.json.gz").read_bytes()))
        self.assertEqual(data["pob"], "868135ae474ee4014a32e3bd6a4a1d7a6e1ad4e9")
        self.assertGreater(len(data["lines"]), 1000)
        self.assertGreater(len(data["bases"]), 1000)
        for en, ru in data["lines"]:
            self.assertEqual(en.count("#"), ru.count("#"))
            source = en
            for i in range(en.count("#")):
                source = source.replace("#", str(i + 7), 1)
            back = language.to_english(language.display(source))
            self.assertEqual(language.tokens(back), language.tokens(source), en)


class PortableLanguageTests(unittest.TestCase):
    def test_missing_builtin_file_falls_back_and_valid_local_copy_replaces_cache(self):
        packed = (ROOT / language.FILENAME).read_bytes()
        self.addCleanup(language.use_file, None)
        with tempfile.TemporaryDirectory() as temporary, patch("socket.socket.connect") as connect:
            folder = Path(temporary)
            with patch.object(language, "__file__", str(folder / "app" / "affix_language.py")):
                language.use_file(None)
                self.assertEqual(
                    language.display("12% increased Movement Speed"), "12% increased Movement Speed"
                )
                captured = language.collect(["+22 to maximum Life", "Private text"])
                self.assertEqual(captured["mod_lines"], ["+22 to maximum Life"])
                path = folder / language.FILENAME
                path.write_bytes(packed)
                language.use_file(path)
                self.assertEqual(
                    language.display("12% increased Movement Speed"), "12% повышение скорости передвижения"
                )
                path.write_bytes(packed[:-10])
                with self.assertRaises(ValueError):
                    language.use_file(path)
                self.assertEqual(
                    language.display("12% increased Movement Speed"), "12% повышение скорости передвижения"
                )
                language.use_file(None)
                self.assertEqual(
                    language.display("12% increased Movement Speed"), "12% increased Movement Speed"
                )
            connect.assert_not_called()

    def test_size_trailing_data_and_hash_checked_before_json(self):
        source = (ROOT / language.FILENAME).read_bytes()
        data = gzip.decompress(source)
        modified = gzip.compress(bytes([data[0] ^ 1]) + data[1:])
        with patch("affix_language.json.loads") as loads:
            for bad in (
                b"",
                source[:-5],
                source + b"extra",
                modified,
                gzip.compress(b"x" * 600_000),
                b"y" * 600_000,
            ):
                with self.subTest(size=len(bad)), self.assertRaises(ValueError):
                    language.verify(bad)
            loads.assert_not_called()

    def test_invalid_local_catalog_never_downloads_and_remote_mismatch_stops(self):
        with patch.object(build_affix_language, "build_opener") as openers:
            with self.assertRaises(ValueError):
                build_affix_language.fetch(b"bad catalog")
            openers.assert_not_called()
            response = openers.return_value.open.return_value.__enter__.return_value
            response.status = 200
            response.geturl.return_value = build_affix_language.URL + "ru/stats.ndjson"
            response.read.return_value = b"wrong source"
            with self.assertRaises(ValueError):
                list(build_affix_language.source("ru/stats.ndjson", None))
            response.read.assert_called_once_with(2_000_001)
            self.assertIsNone(
                openers.call_args.args[0]().redirect_request(None, None, 301, "", {}, "http://example.org")
            )
            with self.assertRaises(ValueError):
                list(build_affix_language.source("https://example.org/custom-file", None))
            openers.assert_called_once()


class CaptureTests(unittest.TestCase):
    def test_ctrl_alt_copy_preserves_groups_and_local_lines_only_when_requested(self):
        card = boots("""{ Префикс "Пробные" (Уровень: 3) — Защита }
+12 к уклонению
25% увеличение уклонения
{ Суффикс "Хааста" (Уровень: 1) — Холод }
+43(41-45)% к сопротивлению холоду
--------
35% повышение скорости передвижения (desecrated)
Осквернено""")
        before = gear.parse_item(card)
        self.assertNotIn("mod_lines", before)
        self.assertNotIn("mod_hints", before)
        item = gear.parse_item(card, include_mod_lines=True)
        self.assertEqual(item["stats"], {"evasion": 119, "es": 45, "cold": 43, "move_speed": 35})
        self.assertEqual(before, {k: v for k, v in item.items() if k not in ("mod_hints", "mod_lines")})
        copy_item = copy.deepcopy(item)
        converted, lines, hints = language.prepare(item)
        self.assertEqual(item, copy_item)
        self.assertEqual(converted["base"], "Daggerfoot Shoes")
        self.assertEqual(len(lines), 4)
        self.assertEqual(lines[-1], "35% increased Movement Speed")
        self.assertEqual(item["mod_lines"][-1], "35% повышение скорости передвижения (desecrated)")
        self.assertEqual(hints[0]["kind"], "prefix")
        self.assertEqual(hints[0]["block"], hints[1]["block"])
        self.assertNotEqual(hints[1]["block"], hints[2]["block"])
        self.assertEqual((hints[2]["kind"], hints[2]["name"], hints[2]["tier"]), ("suffix", "Хааста", 1))
        self.assertEqual(hints[-1]["kind"], "desecrated")
        self.assertFalse({"unknown_lines", "mod_lines", "mod_hints"} & converted.keys())

    def test_english_and_mixed_tags_and_rolls(self):
        for raw in (EN_SWORD, RU_SWORD):
            item = gear.parse_item(raw, include_mod_lines=True)
            _, lines, hints = language.prepare(item)
            self.assertEqual(len(item["mod_lines"]), len(hints))
            self.assertEqual(len(lines), len(hints))
            self.assertNotIn("flat_phys", item["stats"])
            if raw == RU_SWORD:
                self.assertEqual(hints[0]["kind"], "rune")
                self.assertEqual(lines[0], "40% increased Physical Damage")
            else:
                self.assertEqual(hints[0]["name"], "Test")
                self.assertIn("3(2-5) to 9(7-11)", lines[0])

    def test_no_headers_chat_notes_or_unidentified_properties(self):
        for stop in ("@From PRIVATE: hi", "Note: PRIVATE", "Примечание: PRIVATE", "~price 20 divine"):
            raw = boots(
                "+45 к максимуму здоровья (implicit)\nТекст описания PRIVATE\n"
                + "Hero: PRIVATE\n"
                + stop
                + "\n+800 к максимуму маны"
            )
            result = gear.parse_item(raw, include_mod_lines=True)
            self.assertEqual(result["mod_lines"], ["+45 к максимуму здоровья (implicit)"])
            self.assertEqual(result["mod_hints"], [{"kind": "implicit"}])
            self.assertNotIn("PRIVATE", str(result["mod_lines"]))
        hidden = gear.parse_item(boots("Неопознано\n+42 к максимуму здоровья"), include_mod_lines=True)
        self.assertEqual(hidden["mod_lines"], [])

    def test_condition_and_numeric_scope_are_preserved(self):
        card = boots("""12% увеличение физического урона от чар
15% увеличение бонуса к критическому урону от чар
Урон пробивает 9% сопротивления огню
Наносит 11% урона в виде дополнительного урона от молнии
+81 к порогу оглушения
10% повышение скорости атаки с полной маной""")
        item = gear.parse_item(card, include_mod_lines=True)
        self.assertEqual(
            item["stats"],
            {
                "evasion": 119,
                "es": 45,
                "spell_phys_pct": 12,
                "spell_crit_bonus": 15,
                "fire_pen": 9,
                "extra_lightning": 11,
                "stun_threshold": 81,
            },
        )
        self.assertIn("Full Mana", language.prepare(item)[1][-1])
        self.assertTrue(item["partial"])
        self.assertNotIn("attack_speed", item["stats"])

    def test_json_and_pob_previews_keep_opt_in_contract(self):
        raw_json = response(
            piece(
                "Ring",
                note="PRIVATE",
                implicitMods=["+11% to Cold Resistance"],
                explicitMods=[{"description": "+22 to maximum Life\n+6 to Dexterity"}],
            )
        )
        xml = export([RING, BOOTS], [("Ring 1", 1), ("Boots", 2)])
        with tempfile.TemporaryDirectory() as tmp:
            for module, source, file in (
                (character_file, raw_json, "sample.json"),
                (wardrobe_import, xml, "sample.xml"),
                (wardrobe_import, code(xml), "sample.txt"),
            ):
                path = Path(tmp) / file
                path.write_text(source, encoding="utf8")
                old = module.preview(source)
                self.assertNotIn("mod_lines", str(old))
                current = module.read_preview(path, include_mod_lines=True)
                self.assertEqual(current, module.preview(source, include_mod_lines=True))
                self.assertNotIn("PRIVATE", str(current))
                card = current["items"]["Ring1"]
                self.assertEqual(card["mod_hints"][0]["kind"], "implicit")
                self.assertEqual(len(card["mod_lines"]), 3)
                self.assertEqual(old["items"]["Ring1"]["stats"], card["stats"])
                if module is character_file:
                    self.assertEqual(card["mod_hints"][1]["block"], card["mod_hints"][2]["block"])
                else:
                    hints = current["items"]["Boots1"]["mod_hints"]
                    self.assertEqual([h["kind"] for h in hints], ["rune", "prefix", "suffix"])


if __name__ == "__main__":
    unittest.main()
