"""Искусственный экспорт в формате ItemsTab:Save и Item:BuildRaw из PoB2."""

import base64
import json
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gear
import wardrobe_import as wardrobe

RING = """Rarity: RARE
Storm Bond
Gold Ring
Unique ID: PRIVATE_ID
League: PRIVATE_LEAGUE
Item Level: 59
LevelReq: 23
Implicits: 1
{tags:resistance,elemental}+11% to Cold Resistance
+62 to maximum Life
{crafted}+16 to Dexterity"""

BOOTS = """Rarity: RARE
Test Track
Stone Greaves
Armour: 120
Item Level: 40
Quality: 20
Sockets: S
Rune: Test Rune
LevelReq: 33
Implicits: 1
{rune}20% increased Armour
{prefix}+40 to Armour
{suffix}25% increased Movement Speed
Corrupted"""


def export(items, slots, *, sets=None, attrs=""):
    records = "".join(f'<Item id="{i}">\n{raw}\n</Item>' for i, raw in enumerate(items, 1))
    if sets is None:
        sets = (
            '<ItemSet id="1">'
            + "".join(
                f'<Slot name="{name}" itemId="{ref}" active="false" note="PRIVATE_SLOT"/>'
                for name, ref in slots
            )
            + "</ItemSet>"
        )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<PathOfBuilding2><Build level="85" className="Warrior"/><Notes>PRIVATE_NOTES</Notes>
<Items {attrs}>{records}{sets}</Items></PathOfBuilding2>"""


def code(xml):
    return base64.urlsafe_b64encode(zlib.compress(xml.encode())).decode()


class PoB2Import(unittest.TestCase):
    def test_only_active_set_and_linked_slots_no_private_fields(self):
        sets = """<ItemSet id="2"><Slot name="Ring 1" itemId="1"/></ItemSet>
        <ItemSet id="7" weaponSet="3" title="PRIVATE_PLAN">
        <Slot name="Ring 2" itemId="2" active="false" note="PRIVATE_SLOT"/>
        <Slot name="Ring 1" itemId="0"/>
        <Slot name="Boots" itemId="3" itemPbURL="https://example.org/PRIVATE"/>
        <RuneSlot slotName="Boots Rune #1" runeName="Some Rune"/>
        </ItemSet>"""
        xml = export(
            [RING.replace("Storm Bond", "PRIVATE_SPARE"), RING, BOOTS],
            [],
            sets=sets,
            attrs='activeItemSet="7" weaponSet="1"',
        )
        data = wardrobe.preview(xml)
        self.assertEqual(data["weapon_set"], 3)
        self.assertEqual(set(data["items"]), {"Boots1", "Ring2"})
        self.assertEqual(data["skipped"], 0)
        self.assertNotIn("PRIVATE", json.dumps(data))
        self.assertIn("Подтверди", " ".join(data["warnings"]))
        ring = data["items"]["Ring2"]
        self.assertEqual(ring["slot"], "Ring1")
        self.assertEqual((ring["level"], ring["item_level"]), (23, 59))
        self.assertEqual(ring["stats"], {"life": 62, "cold": 11, "dex": 16})
        self.assertFalse(ring["partial"])
        boots = data["items"]["Boots1"]
        self.assertEqual(boots["stats"], {"armour": 120, "move_speed": 25})
        self.assertTrue(boots["corrupted"])
        self.assertTrue(boots["partial"])
        self.assertEqual(boots["requirements"], {})

    def test_equipment_result_is_compatible_with_gear(self):
        old = wardrobe.preview(export([RING], [("Ring 2", 1)]))["items"]["Ring2"]
        new = gear.parse_item("""Item Class: Rings
Rarity: Rare
Test Ring
Gold Ring
--------
Item Level: 60
--------
+9% to Cold Resistance
+72 to maximum Life""")
        self.assertEqual(set(old), set(new))
        self.assertEqual(gear.changes(new, old)["life"], (62, 72, 10))
        compared = gear.compare(new | {"target_slot": "Ring2"}, old, 40, profile="generic")
        self.assertTrue(compared["rows"])

    def test_local_xml_code_and_file_paths_agree_offline(self):
        xml = export([RING, BOOTS], [("Ring 1", 1), ("Boots", 2)])
        copied = code(xml)
        with tempfile.TemporaryDirectory() as folder, patch("socket.socket.connect") as connect:
            expected = wardrobe.preview(xml)
            for value in (copied, copied.rstrip("="), copied[:40] + "\r\n" + copied[40:], "\ufeff" + xml):
                self.assertEqual(wardrobe.preview(value), expected)
            for name, value in (("build.xml", xml), ("export.txt", copied)):
                path = Path(folder) / name
                original = value.encode("utf-8-sig")
                path.write_bytes(original)
                self.assertEqual(wardrobe.read_preview(path), expected)
                self.assertEqual(path.read_bytes(), original)
            connect.assert_not_called()

    def test_hands_weapon_sets_and_legacy_attribute(self):
        def weapon(base):
            return f"Rarity: NORMAL\n{base}\nItem Level: 45\nImplicits: 0\n+8 to Strength"

        bases = ["Corroded Longsword", "Crude Bow", "Simple Quiver", "Cocktail Dagger", "Simple Dagger"]
        slots = [
            ("Weapon 1", 1),
            ("Weapon 1 Swap", 2),
            ("Weapon 2 Swap", 3),
            ("Weapon 1 Set 3", 4),
            ("Weapon 2 Set 3", 5),
        ]
        xml = export([weapon(base) for base in bases], slots).replace(
            '<ItemSet id="1">', '<ItemSet id="1" useSecondWeaponSet="true">'
        )
        data = wardrobe.preview(xml)
        self.assertEqual(data["weapon_set"], 2)
        self.assertEqual(
            {slot: it["kind"] for slot, it in data["items"].items()},
            {
                "Weapon1": "sword2",
                "Weapon2": "bow",
                "Offhand2": "quiver",
                "Weapon3": "dagger",
                "Offhand3": "dagger",
            },
        )
        self.assertEqual(data["items"]["Offhand3"]["slot"], "Weapon1")
        for card in data["items"].values():
            self.assertTrue(card["partial"])
            self.assertNotIn("dps", card["stats"])

    def test_no_guess_for_ambiguous_base_or_unknown_level(self):
        item = "Rarity: RARE\nTest Edge\nIron Sword\nImplicits: 0\n+15 to Strength"
        raw = export([item], [], sets='<Slot name="Weapon 1" itemId="1"/>')
        old = wardrobe.preview(raw)["items"]["Weapon1"]
        self.assertEqual(old["kind"], "unknown")
        self.assertEqual((old["level"], old["item_level"]), (0, 0))
        self.assertTrue(old["partial"])
        by_id = raw.replace(
            "Implicits: 0",
            "Base Type Id: Metadata/Items/Weapons/OneHandWeapons/OneHandSwords/Example\nImplicits: 0",
        )
        self.assertEqual(wardrobe.preview(by_id)["items"]["Weapon1"]["kind"], "sword1")

    def test_rings_flasks_and_charms_remain_separate(self):
        slots = ["Ring 1", "Ring 2", "Flask 1", "Flask 2", "Charm 1", "Charm 2", "Charm 3"]
        consumables = ["Grand Life Flask", "Grand Mana Flask", "Stone Charm", "Ruby Charm", "Sapphire Charm"]
        records = [RING, RING.replace("Storm Bond", "Other Bond")]
        records.extend(f"Rarity: NORMAL\n{base}\nImplicits: 0" for base in consumables)
        data = wardrobe.preview(export(records, [(name, index) for index, name in enumerate(slots, 1)]))
        items = data["items"]
        self.assertEqual(len(items), 7)
        self.assertNotEqual(items["Ring1"]["name"], items["Ring2"]["name"])
        self.assertEqual(items["Flask1"]["kind"], "life_flask")
        self.assertEqual(items["Flask2"]["kind"], "mana_flask")
        self.assertEqual(items["Charm3"]["base"], "Sapphire Charm")
        self.assertTrue(items["Charm3"]["partial"])

    def test_unc_source_is_rejected_before_file_io(self):
        with patch.object(Path, "is_file") as check, patch.object(Path, "open") as opened:
            with self.assertRaises(ValueError):
                wardrobe.read_preview(Path(r"\\example.org\share\build.xml"))
            check.assert_not_called()
            opened.assert_not_called()

    def test_conditional_and_variant_lines_do_not_turn_into_bonuses(self):
        item = (
            RING
            + """
{disabled}+200 to maximum Life
{variant:1}+90 to maximum Life
{range:0.75}+(5-25) to maximum Mana
{custom}+3 to Level of all Skills
+37 to maximum Life while moving
<ModRange id="2" range="0.75"/>"""
        )
        card = wardrobe.preview(export([item], [("Ring 1", 1)]))["items"]["Ring1"]
        self.assertEqual(card["stats"], {"life": 62, "cold": 11, "dex": 16})
        self.assertEqual(card["unknown_count"], 4)
        self.assertEqual(card["unknown_lines"], ["+37 to maximum Life while moving"])
        self.assertTrue(card["partial"])

    def test_invalid_and_unsupported_slots_skip_but_retain_good_items(self):
        xml = export(
            [RING, "not an item", BOOTS + "\nUnidentified"],
            [("Ring 1", 1), ("Ring 3", 1), ("Helmet", 10), ("Boots", 3), ("Amulet", 2), ("Belt", 0)],
        )
        data = wardrobe.preview(xml)
        self.assertEqual(list(data["items"]), ["Ring1"])
        self.assertEqual(data["skipped"], 4)

    def test_rejects_empty_unknown_duplicate_or_ambiguous_inputs(self):
        xml = export([RING], [("Ring 1", 1)])
        for raw in (
            "",
            "https://example.org/build",
            "<PathOfBuilding/>",
            "<PathOfBuilding2/>",
            xml.replace("PathOfBuilding2", "PathOfBuilding"),
            code(xml)[:-9],
            xml.replace("<ItemSet", '<ItemSet id="2"/><ItemSet'),
            xml.replace("<Items ", '<Items activeItemSet="9" '),
            xml.replace('<Item id="1">', '<Item id="1"/><Item id="1">'),
            export([RING], [("Ring 1", 1), ("Ring 1", 1)]),
            export([RING], []),
            export([RING.replace("Gold Ring", "https://example.org/link")], [("Ring 1", 1)]),
        ):
            with self.subTest(sample=raw[:22]), self.assertRaises(ValueError):
                wardrobe.preview(raw)

    def test_size_depth_dtd_and_extra_zlib_members(self):
        xml = export([RING], [("Ring 1", 1)])
        injected = xml.replace(
            "<PathOfBuilding2>", '<!DOCTYPE PathOfBuilding2 [<!ENTITY val "value">]><PathOfBuilding2>'
        )
        too_deep = xml.replace("<Notes>", "<Notes>" + "<n>" * 50 + "</n>" * 50)
        extra = base64.urlsafe_b64encode(zlib.compress(xml.encode()) + zlib.compress(b"other"))
        for raw in (
            injected,
            too_deep,
            code(injected),
            extra,
            b"x" * (wardrobe.MAX_BYTES + 1),
            code("x" * (wardrobe.MAX_BYTES + 1)),
        ):
            with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                wardrobe.preview(raw)


if __name__ == "__main__":
    unittest.main()
