"""Синтетические ответы Get Character. Все файлы открываются в памяти."""

import json
import sys
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import character_file as cf


def prop(name, *values):
    return {"name": name, "values": [[value, 0] for value in values]}


def piece(slot="Ring", base="Ruby Ring", **extra):
    return {
        "realm": "poe2",
        "inventoryId": slot,
        "name": "Example",
        "baseType": base,
        "typeLine": base,
        "rarity": "Rare",
        "identified": True,
        "ilvl": 49,
        "explicitMods": [{"description": "+25 to maximum Life", "flags": {"fractured": True}}],
    } | extra


def response(*items, **fields):
    char = {"name": "Пример", "level": 45, "realm": "pc", "league": "Standard", "equipment": list(items)}
    return json.dumps({"character": char | fields}, ensure_ascii=False)


class Equipment(unittest.TestCase):
    def test_preview_maps_only_equipped_slots_and_strips_private_fields(self):
        hidden = "НЕ_ПОКАЗЫВАТЬ"
        ring = piece(
            id=hidden,
            note=hidden,
            icon=hidden,
            forum_note=hidden,
            flavourTextNote=hidden,
            implicitMods=["+15% to Fire Resistance"],
            explicitMods=[{"description": "+24 to [Life|maximum Life]\n+8 to Dexterity"}],
            requirements=[prop("Level", "18"), prop("[Strength|Str]", "12")],
        )
        result = cf.preview(
            response(
                ring,
                piece("Ring2"),
                piece("MainInventory", hidden),
                id=hidden,
                account=hidden,
                access_token=hidden,
                inventory=[piece("Boots", hidden)],
                jewels=[piece("Helm", hidden)],
                skills=[piece("BodyArmour", hidden)],
            )
        )
        self.assertEqual(set(result["items"]), {"Ring1", "Ring2"})
        self.assertEqual(result["skipped"], 1)
        self.assertEqual((result["name"], result["league"], result["level"]), ("Пример", "Standard", 45))
        self.assertTrue(result["source"])
        self.assertNotIn(hidden, json.dumps(result, ensure_ascii=False))
        self.assertNotIn("unknown_lines", str(result))
        saved = result["items"]["Ring1"]
        self.assertEqual((saved["slot"], saved["kind"], saved["rarity"]), ("Ring1", "ring", "rare"))
        self.assertEqual((saved["item_level"], saved["level"], saved["requirements"]), (49, 18, {"str": 12}))
        self.assertEqual(saved["stats"], {"life": 24, "dex": 8, "fire": 15})
        self.assertFalse(saved["partial"])

    def test_weapon_headers_and_rune_mods_are_counted_once(self):
        weapon = piece(
            "Weapon2",
            "Example Blade",
            name="",
            rarity=None,
            frameType=2,
            properties=[
                prop("Two Handed Sword"),
                prop("Physical Damage", "12-28"),
                prop("Elemental Damage", "5-9", "1-5"),
                prop("Attacks per Second", "1.50"),
                prop("[CriticalHit|Critical Hit Chance]", "7.5%"),
            ],
            runeMods=["+8 to Strength"],
            socketedItems=[{"explicitMods": ["+8 to Strength"]}],
            explicitMods=["15% increased Attack Speed", "Adds 3 to 6 Physical Damage"],
        )
        result = cf.preview(response(weapon).encode("utf-8-sig"))
        item = result["items"]["Weapon2"]
        self.assertEqual(item["kind"], "sword2")
        self.assertEqual(item["slot"], "Weapon1")
        self.assertEqual(item["name"], "Example Blade")
        self.assertEqual(
            item["stats"], {"aps": 1.5, "pdps": 30, "edps": 15, "dps": 45, "str": 8, "crit": 7.5}
        )
        self.assertFalse(item["partial"])
        self.assertEqual(result["weapon_set"], 1)
        self.assertIn("набор", result["warnings"][0])

    def test_offhands_and_all_three_loadouts(self):
        result = cf.preview(
            response(
                piece("Weapon", "Long Bow"),
                piece("Weapon2", "Quarterstaff"),
                piece("Weapon3", "My Dagger"),
                piece("Offhand", "Iron Quiver"),
                piece("Offhand2", "Test Buckler"),
                piece("Offhand3", "Example Blade", properties=[prop("One Handed Sword")]),
            )
        )
        self.assertEqual(
            {s: it["kind"] for s, it in result["items"].items()},
            {
                "Weapon1": "bow",
                "Weapon2": "quarterstaff",
                "Weapon3": "dagger",
                "Offhand1": "quiver",
                "Offhand2": "buckler",
                "Offhand3": "sword1",
            },
        )
        self.assertEqual(result["items"]["Offhand3"]["slot"], "Weapon1")

    def test_unknown_weapon_type_is_never_guessed_from_damage(self):
        item = cf.preview(response(piece("Weapon", "Obscure Base")))["items"]["Weapon1"]
        self.assertEqual(item["kind"], "unknown")
        self.assertTrue(item["partial"])

    def test_unsupported_requirements_and_headers_are_visible_only_as_a_warning(self):
        item = piece(
            "Boots",
            "Test Boots",
            properties=[prop("UnsupportedHeader", "PRIVATE_VALUE"), prop("Quality", "20%")],
            requirements=[prop("Class", "PRIVATE_VALUE"), prop("Strength", "23")],
        )
        result = cf.preview(response(item))
        card = result["items"]["Boots1"]
        self.assertTrue(card["partial"])
        self.assertEqual(card["requirements"], {"str": 23})
        self.assertEqual(card["unknown_count"], 2)
        self.assertNotIn("PRIVATE_VALUE", str(result))

    def test_impossible_damage_and_malformed_structured_fields_are_skipped(self):
        weapon = piece(
            "Weapon",
            "Test Bow",
            properties=[prop("Physical Damage", "999999-999999"), prop("Attacks per Second", "999999")],
        )
        result = cf.preview(
            response(
                weapon,
                piece("Helm", requirements=[False]),
                piece("Belt", properties=[{"name": "Armour", "values": [[]]}]),
                piece("Gloves", "Test Gauntlets"),
            )
        )
        self.assertEqual(result["skipped"], 3)
        self.assertEqual(set(result["items"]), {"Gloves1"})

    def test_body_armour_charm_and_flask_coordinates(self):
        body = piece(
            "BodyArmour",
            "Test Plate",
            properties=[prop("Armour", "240")],
            explicitMods=["15% increased Armour", "+19 to maximum Life"],
        )
        flask = piece(
            "Flask",
            "Large Mana Flask",
            x=1,
            explicitMods=[],
            properties=[prop("Recovers {0} Mana over {1} Seconds", "120", "3.5")],
        )
        result = cf.preview(
            response(
                body, flask, piece("Flask", "Iron Charm", x=4), piece("Flask", x=True), piece("Flask", x=5)
            )
        )
        self.assertEqual(result["items"]["BodyArmour1"]["stats"], {"armour": 240, "life": 19})
        self.assertEqual(result["items"]["Flask2"]["kind"], "mana_flask")
        self.assertEqual(result["items"]["Flask2"]["stats"], {"recovery": 120, "seconds": 3.5})
        self.assertEqual(result["items"]["Charm3"]["kind"], "charm")
        self.assertEqual(result["skipped"], 2)

    def test_opaque_and_conditional_effects_remain_partial_without_text(self):
        item = piece(
            "Gloves",
            "Test Gloves",
            explicitMods=["+30 to maximum Life", "CUSTOM_EFFECT"],
            bondedMods=["+25 to maximum Mana"],
            corrupted=True,
            rarity=None,
            frameTypeId="Unique",
        )
        result = cf.preview(response(item))
        card = result["items"]["Gloves1"]
        self.assertEqual(card["stats"], {"life": 30})
        self.assertEqual(card["rarity"], "unique")
        self.assertTrue(card["partial"])
        self.assertTrue(card["corrupted"])
        self.assertGreaterEqual(card["unknown_count"], 2)
        self.assertNotIn("CUSTOM_EFFECT", str(result))

    def test_duplicate_slots_are_never_overwritten(self):
        result = cf.preview(response(piece(), piece(), piece("Belt", "Golden Belt"), piece()))
        self.assertEqual(set(result["items"]), {"Belt1"})
        self.assertEqual(result["skipped"], 3)
        self.assertIn("несколько", " ".join(result["warnings"]))

    def test_one_broken_item_does_not_prevent_other_valid_items(self):
        broken = [
            None,
            piece(identified=False),
            piece("Boots", properties=[None]),
            piece("Helm", ilvl=True),
            piece("BodyArmour", requirements=[{}]),
            piece("Ring2", name="<a>link</a>"),
            piece("Belt", itemClass="Bows"),
            piece("Gloves", explicitMods=[{"description": None}]),
            piece("Weapon", realm="pc"),
            piece("Amulet", rarity="opaque"),
            piece("Flask", x=[]),
            piece("Weapon2", properties=[prop("Damage", 3)]),
            piece("Weapon3", explicitMods=["\n" * 4]),
        ]
        result = cf.preview(response(piece("Offhand", "Test Shield"), *broken))
        self.assertEqual(set(result["items"]), {"Offhand1"})
        self.assertEqual(result["skipped"], len(broken))


class Boundaries(unittest.TestCase):
    def test_poe2_requires_positive_evidence_even_on_pc(self):
        item = piece(realm=None)
        for extra in ({"realm": "poe2"}, {"skills": []}, {"passives": {"specialisations": {"set1": []}}}):
            self.assertIn("Ring1", cf.preview(response(item, **extra))["items"])
        for raw in (response(item), response(item, inventory=[piece()]), response(piece(), realm="poe1")):
            with self.assertRaises(ValueError):
                cf.preview(raw)

    def test_wrong_response_deleted_character_and_missing_slots_are_rejected(self):
        for raw in (
            '{"characters":[]}',
            '{"inventory_slots":[]}',
            '{"character":null}',
            '{"character":{},"character":{}}',
            response(),
            response(piece(), deleted=True),
            response(piece(), name="BAD\nTOKEN"),
            response(piece(), level=True),
            response(piece(), level=101),
            response(piece("PassiveJewels")),
            response(piece(identified=False)),
            response(*([piece()] * 65)),
        ):
            with self.subTest(case=raw[:40]), self.assertRaises(ValueError):
                cf.preview(raw)

    def test_untrusted_bytes_cannot_leak_input_in_error_messages(self):
        for raw in (
            b"BAD_SECRET",
            b"\xff",
            "{" * 4000,
            "[" * 4000,
            "ы" * (cf.MAX_BYTES // 2 + 1),
            "x" * (cf.MAX_BYTES + 1),
            "NaN",
            "",
            response(piece(), league="<b>BAD_SECRET</b>"),
        ):
            with self.assertRaises(ValueError) as caught:
                cf.preview(raw)
            self.assertNotIn("BAD_SECRET", str(caught.exception))

    def test_reads_only_selected_local_file_and_enforces_byte_limit(self):
        path = Path("synthetic.json")
        raw = response(piece()).encode()
        with patch.object(Path, "open", return_value=BytesIO(raw)) as opened:
            self.assertEqual(cf.read_preview(path), cf.preview(raw))
            opened.assert_called_once_with("rb")
        oversized = BytesIO(b" " * (cf.MAX_BYTES + 1))
        with patch.object(Path, "open", return_value=oversized), self.assertRaises(ValueError):
            cf.read_preview(path)
        with patch.object(Path, "open", side_effect=PermissionError("BAD_SECRET")):
            with self.assertRaises(ValueError) as caught:
                cf.read_preview(path)
            self.assertNotIn("BAD_SECRET", str(caught.exception))
        with patch.object(Path, "open") as opened:
            with self.assertRaises(ValueError):
                cf.read_preview(Path("//invalid.example/share/mock.json"))
            opened.assert_not_called()


if __name__ == "__main__":
    unittest.main()
