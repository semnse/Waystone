"""Integration tests for affix references, using only disposable profiles and synthetic items.

Run python prepare_data.py from the project root to enable the pinned-catalog cases.
No test downloads files or looks for an installed game.
"""

import json
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import affix_language
import affix_store
import character_file
import gear
import mod_source
import session
import wardrobe_import
from equipment_link import EquipmentLink

CATALOG = ROOT / mod_source.CATALOG_NAME
LANGUAGE = ROOT / affix_language.FILENAME
NEED_DATA = "Для проверки локальной базы запусти python prepare_data.py"
MARKER = "DO_NOT_STORE_DEMO"

BOOTS = """Item Class: Boots
Rarity: Rare
Example
Lizardscale Boots
--------
Requires: Level 33
--------
Item Level: 38
--------
+85 to maximum Life
20% increased Movement Speed
+14% to Lightning Resistance"""

PLATE = """Item Class: Body Armours
Rarity: Rare
Example
Steel Plate
--------
Requires: Level 27
--------
Item Level: 36
--------
+52 to maximum Life
+18% to Fire Resistance"""

MANA = """Item Class: Mana Flasks
Rarity: Magic
Aged Giant Mana Flask of the Constant
--------
Recovers 200 Mana over 3 Seconds
--------
Item Level: 31
--------
65% increased Mana Recovered
Removes 15% of Mana Recovered from Life when used
25% increased Charges gained"""


def boot_line(line):
    return BOOTS.split("+85", 1)[0] + line


def export(life=85, *, special=False, hero="Demo"):
    effect = {"description": f"+{life} to maximum Life", "flags": {"desecrated": special}}
    piece = {
        "realm": "poe2",
        "inventoryId": "Boots",
        "identified": True,
        "name": "Example",
        "baseType": "Lizardscale Boots",
        "rarity": "Rare",
        "ilvl": 38,
        "explicitMods": [effect, "20% increased Movement Speed"],
        "note": MARKER,
    }
    char = {"name": hero, "level": 45, "league": "Test", "equipment": [piece], "account": MARKER}
    return json.dumps({"character": char}).encode()


class Sandbox(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.root / "local"
        self.home.mkdir()
        self.log = self.root / "Client.txt"
        self.log.write_bytes(
            b"2026/01/02 12:34:56 1234 abcd [INFO Client 42] : Demo (Witch) is now level 45.\r\n"
        )
        self.enterContext(patch("tracking.discover_log", side_effect=AssertionError("Real game lookup")))
        self.enterContext(patch("mod_source.download_catalog", side_effect=AssertionError("Network access")))
        self.addCleanup(affix_language.use_file, None)

    def open_session(self):
        return session.Session(self.home, self.root / "planner", self.log)

    def without_bundled_files(self):
        for module in (affix_store, affix_language):
            self.enterContext(patch.object(module, "__file__", str(self.root / "app" / "module.py")))

    def saved_items(self):
        text = (self.home / "profile.json").read_text(encoding="utf-8")
        for token in (
            "mod_lines",
            "mod_hints",
            "unknown_lines",
            MARKER,
            " to maximum Life",
            "increased Movement Speed",
        ):
            self.assertNotIn(token, text)
        return json.loads(text)["players"]["demo"]["items"]


class MissingDataTests(Sandbox):
    def test_no_catalog_keeps_comparison_and_saves_only_normalized_stats(self):
        self.without_bundled_files()
        user = self.open_session()
        self.assertIsNone(user.catalog.index)
        result = user.examine(BOOTS + "\nNote: " + MARKER)
        self.assertNotIn("affixes", result)
        self.assertIsNone(user.catalog.report(user.candidate))
        user.equip()
        self.assertEqual(self.saved_items()["Boots1"]["stats"]["life"], 85)
        result = self.open_session().examine(BOOTS.replace("+85", "+91"))
        self.assertTrue(result["rows"])
        self.assertNotIn("highlight", result)

    def test_invalid_catalog_remains_local_and_cannot_supply_tiers(self):
        self.without_bundled_files()
        path = self.home / mod_source.CATALOG_NAME
        path.write_bytes(b"not a catalog")
        catalog = affix_store.Catalog(self.home)
        self.assertFalse(catalog.reload())
        self.assertTrue(catalog.message)
        self.assertIsNone(catalog.report(gear.parse_item(BOOTS)))
        self.assertEqual(path.read_bytes(), b"not a catalog")


@unittest.skipUnless(CATALOG.is_file() and LANGUAGE.is_file(), NEED_DATA)
class StoredAffixes(Sandbox):
    def setUp(self):
        super().setUp()
        self.s = self.open_session()
        self.catalog = self.s.catalog
        self.assertIsNotNone(self.catalog.index)
        self.assertTrue(self.catalog.localized)

    @staticmethod
    def report(catalog, item):
        result = catalog.report(item)
        assert result is not None and result["source"] != "error"
        return result

    def test_single_item_keeps_reference_not_card_and_never_reuses_old_comparison(self):
        raw = BOOTS + f"\n+1 to Foobar\nNote: {MARKER}"
        result = self.s.examine(raw, saving=True)
        self.assertFalse(self.s.path.exists())
        report = result["affixes"]
        self.assertEqual([r["tier"] for r in report["rows"]], [4, 4, 7])
        life = report["rows"][0]
        self.assertEqual((life["low"], life["high"], life["room"]), ([80], [99], [14]))
        self.assertEqual((life["next"]["level"], life["next_allowed"]), (46, False))
        highlight = affix_store.highlight(report, ["lightning"])
        assert highlight is not None
        self.assertEqual(highlight["tier"], 7)
        self.assertIn("Foobar", str(result["unparsed"]))
        self.s.equip()
        saved = self.saved_items()["Boots1"]
        self.assertNotIn("Foobar", str(saved))
        self.assertGreater(saved["unknown_count"], 0)
        refs = saved["affix_refs"]
        self.assertEqual(refs["rev"], mod_source.COMMIT)
        self.assertEqual(refs["base"], "Lizardscale Boots")
        self.assertEqual(refs["rows"][0], ["item", "IncreasedLife6", 0, [85]])
        self.assertNotIn("tier", str(refs))
        again = self.open_session()
        restored = self.report(again.catalog, again.items["Boots1"])
        self.assertEqual((restored["source"], restored["matched"]), ("stored", 3))
        self.assertEqual([r["tier"] for r in restored["rows"]], [4, 4, 7])
        other = again.examine(BOOTS.replace("+85", "+88"))
        self.assertEqual(other["affixes"]["rows"][0]["room"], [11])
        self.assertEqual(again.comparison(), other)
        self.assertEqual(self.saved_items()["Boots1"], saved)
        again.equip()
        self.assertEqual(self.saved_items()["Boots1"]["affix_refs"]["rows"][0][-1], [88])
        self.assertTrue(again.restore())
        self.assertEqual(self.saved_items()["Boots1"], saved)

    def test_localized_leech_keeps_source_and_omissions_survive_reopen(self):
        from rehearsal import BLADE, ring

        leech = "\n6,5% физического урона от атак похищается в виде здоровья"
        for text, code in ((ring("Example", 44), "LifeLeech2"), (BLADE, "LifeLeechLocal2")):
            card = gear.parse_item(text + leech, include_mod_lines=True)
            self.assertFalse(card["partial"])
            saved = self.catalog.store(card)
            self.assertIn(["item", code, 0, [6.5]], saved["affix_refs"]["rows"])
            report = self.report(self.catalog, saved)
            self.assertTrue(any(row["mod"]["id"] == code for row in report["rows"]))
            if code == "LifeLeechLocal2":
                for kind in ("sword1", "axe2"):
                    self.assertFalse(self.report(self.catalog, card | {"kind": kind})["matched"])
                    self.assertFalse(self.report(self.catalog, saved | {"kind": kind})["matched"])
        self.s.examine(ring("Example", 44) + "\nOpaque text " + MARKER, saving=True)
        self.s.equip()
        old = self.open_session().items["Ring1"]
        self.assertEqual(old["unknown_count"], 0)
        self.assertTrue(old["partial"])
        self.assertEqual(old["gaps"], ["unread"])
        self.assertEqual(self.report(self.catalog, old)["missing"], 1)
        self.assertNotIn(MARKER, str(old))

    def test_batch_commit_only_selected_slots_and_roll_back_on_failure(self):
        cards = {
            "Boots1": gear.parse_item(BOOTS, include_mod_lines=True),
            "BodyArmour1": gear.parse_item(PLATE, include_mod_lines=True),
        }
        original = deepcopy(cards)
        self.s.equip_many(cards, self.s.context)
        self.assertEqual(cards, original)
        saved = self.saved_items()
        plate = self.report(self.catalog, saved["BodyArmour1"])
        self.assertEqual([r["tier"] for r in plate["rows"]], [10, 6])
        self.assertEqual([r["room"] for r in plate["rows"]], [[7], [2]])
        update = {"Boots1": gear.parse_item(BOOTS.replace("+85", "+92"), include_mod_lines=True)}
        with patch.object(self.s, "save", return_value=False), self.assertRaises(ValueError):
            self.s.equip_many(update, self.s.context)
        self.assertEqual(self.s.items, saved)
        self.assertEqual(self.saved_items(), saved)
        self.s.equip_many(update, self.s.context)
        self.assertEqual(self.saved_items()["BodyArmour1"], saved["BodyArmour1"])
        self.assertTrue(self.s.restore())
        self.assertEqual(self.saved_items(), saved)

    def test_legacy_stats_are_estimates_not_exact_matches_or_highlights(self):
        legacy = gear.parse_item(BOOTS)
        self.s.equip_many({"Boots1": legacy}, self.s.context)
        again = self.open_session()
        before = again.path.read_bytes()
        for _ in range(2):
            report = self.report(again.catalog, again.items["Boots1"])
            self.assertEqual((report["matched"], report["estimated"]), (0, 3))
            self.assertTrue(all(r["source"] == "total" for r in report["rows"]))
            self.assertIsNone(affix_store.highlight(report))
        self.assertEqual(again.path.read_bytes(), before)
        self.assertNotIn("affix_refs", again.items["Boots1"])
        for variant in ({"item_level": 0}, {"rarity": "unique"}, {"base": "Unknown Example"}):
            self.assertFalse(self.report(self.catalog, legacy | variant)["rows"])
        self.assertIsNone(self.catalog.report(legacy | {"identified": False}))

    def test_legacy_magic_names_select_only_the_correct_pool_and_never_invent_rolls(self):
        examples = (
            ("Prudent Colossal Life Flask of the Continuous", "flask", 40, [5, 5]),
            ("Aged Giant Mana Flask of the Constant", "flask", 31, [5, 6]),
            ("Bright Ruby Charm of the Plentiful", "charm", 38, [4, 4]),
        )
        for name, pool, level, tiers in examples:
            with self.subTest(name=name):
                old = {"base": name, "name": name, "rarity": "magic", "item_level": level, "stats": {}}
                report = self.report(self.catalog, old)
                self.assertEqual((report["named"], report["matched"]), (2, 0))
                self.assertEqual([r["tier"] for r in report["rows"]], tiers)
                self.assertTrue(all(r["mod"]["pool"] == pool and not r.get("values") for r in report["rows"]))
                self.assertIsNone(affix_store.highlight(report))
                self.assertFalse(self.report(self.catalog, old | {"item_level": 0})["rows"])
        old = gear.parse_item(MANA)
        self.assertFalse(self.report(self.catalog, old | {"item_level": 10})["rows"])

    def test_a_special_or_rejected_only_line_never_becomes_a_normal_estimated_tier(self):
        for line in (
            "+18% to Fire Resistance (rune)",
            "+85 to maximum Life (desecrated)",
            "+85 to maximum Life (fractured)",
            "+85(60-79) to maximum Life",
        ):
            with self.subTest(line=line):
                report = self.s.examine(boot_line(line))["affixes"]
                self.assertEqual(report["matched"], 0)
                self.s.equip()
                saved = self.saved_items()["Boots1"]
                again = self.report(self.open_session().catalog, saved)
                self.assertEqual((again["matched"], again["estimated"]), (0, 0))
                self.assertGreaterEqual(again["unresolved"], 1)
                self.assertIsNone(affix_store.highlight(again))

    def test_corrupt_stale_and_incompatible_references_never_reconstruct_numeric_tiers(self):
        original = self.catalog.store(gear.parse_item(BOOTS, include_mod_lines=True))
        refs = original["affix_refs"]
        invalid = [
            {"affix_refs": refs | {"rev": "another-version"}},
            {"affix_refs": refs | {"base": "Steel Plate"}},
            {"affix_refs": None},
            {"affix_refs": refs | {"rows": [["item", "IncreasedLife6", 0, [999]]]}},
            {"affix_refs": refs | {"rows": [["item", "IncreasedLife6", True, [85]]]}},
            {"affix_refs": refs | {"rows": [["flask", "IncreasedLife6", 0, [85]]]}},
            {"affix_refs": refs | {"rows": [["item", "IncreasedLife6", 0, [float("nan")]]]}},
            {"affix_refs": refs | {"rows": refs["rows"] * 33}},
            {"rarity": "unique"},
            {"kind": "ring"},
            {"item_level": 1},
        ]
        for variant in invalid:
            with self.subTest(variant=str(variant)[:100]):
                report = self.report(self.catalog, original | variant)
                self.assertEqual((report["matched"], report["estimated"]), (0, 0))
                self.assertIsNone(affix_store.highlight(report))

    def test_missing_and_duplicated_parts_leave_other_references_intact(self):
        stored = self.catalog.store(gear.parse_item(BOOTS, include_mod_lines=True))
        for corrupt in ("range", "duplicate"):
            damaged = deepcopy(stored)
            links = damaged["affix_refs"]["rows"]
            if corrupt == "range":
                links[0][-1] = [199]
            else:
                links.append(deepcopy(links[0]))
            report = self.report(self.catalog, damaged)
            self.assertEqual(report["matched"], 2)
            self.assertGreaterEqual(report["missing"], 1)
            self.assertEqual([r["tier"] for r in report["rows"]], [4, 7])
            self.assertNotIn("life", [k for r in report["rows"] for k in r["stat_keys"]])

    def test_partial_hybrid_cannot_be_restored_as_an_exact_roll(self):
        card = gear.parse_item(MANA, include_mod_lines=True)
        saved = self.catalog.store(card)
        links = saved["affix_refs"]["rows"]
        self.assertEqual([(x[0], x[2]) for x in links], [("flask", 0), ("flask", 1), ("flask", 0)])
        self.assertEqual(self.report(self.catalog, saved)["matched"], 3)
        del links[1]
        partial = self.report(self.catalog, saved)
        self.assertEqual(partial["matched"], 1)
        self.assertFalse(
            any(r["status"] == "matched" and r["mod"]["id"] == links[0][1] for r in partial["rows"])
        )

    def test_json_file_refresh_preserves_provenance_and_waits_for_confirmation(self):
        path = self.root / "response.json"
        path.write_bytes(export())
        link = EquipmentLink()
        fields = character_file.read_preview(path, include_mod_lines=True)
        link.bind(path, fields, self.s.context)
        self.s.equip_many(fields["items"], self.s.context)
        before = self.saved_items()
        self.assertEqual(self.report(self.catalog, before["Boots1"])["matched"], 2)
        # Same numbers, changed source. Losing the flag would promote a special roll.
        path.write_bytes(export(special=True))
        self.assertFalse(link.poll(self.s.context))
        self.assertTrue(link.poll(self.s.context))
        pending = link.pending
        assert pending is not None
        incoming = pending["items"]["Boots1"]
        self.assertEqual(incoming["stats"], before["Boots1"]["stats"])
        self.assertEqual(self.report(self.catalog, incoming)["matched"], 1)
        self.assertEqual(self.saved_items(), before)
        self.assertNotIn(MARKER, str(pending))
        link.bind(path, pending, self.s.context)
        self.s.equip_many(pending["items"], self.s.context)
        self.assertEqual(self.report(self.catalog, self.saved_items()["Boots1"])["matched"], 1)
        self.assertFalse(link.poll(self.s.context))
        path.write_bytes(export(life=88, hero="Other"))
        self.assertFalse(link.poll(self.s.context))
        self.assertFalse(link.poll(self.s.context))
        self.assertIsNone(link.pending)

    def test_pob_xml_implicit_and_explicit_on_the_same_base_keep_separate_origins(self):
        xml = f"""<PathOfBuilding2><Items><Item id="1">
Rarity: Rare
Example
Ruby Ring
Unique ID: {MARKER}
Item Level: 38
LevelReq: 12
Implicits: 1
+24% to Fire Resistance
{{suffix}}+15% to Fire Resistance
</Item><ItemSet id="1"><Slot name="Ring 2" itemId="1"/></ItemSet></Items></PathOfBuilding2>"""
        cards = wardrobe_import.preview(xml, include_mod_lines=True)["items"]
        report = self.report(self.catalog, cards["Ring2"])
        self.assertEqual([r["status"] for r in report["rows"]], ["special", "matched"])
        self.s.equip_many(cards, self.s.context)
        saved = self.saved_items()["Ring2"]
        self.assertEqual(saved["stats"]["fire"], 39)
        self.assertEqual(saved["affix_refs"]["rows"], [["item", "FireResist2", 0, [15]]])
        self.assertEqual(self.report(self.catalog, saved)["rows"][0]["tier"], 7)

    def test_offline_reload_refuses_bad_catalog_and_recovers_from_a_verified_copy(self):
        self.without_bundled_files()
        path = self.home / mod_source.CATALOG_NAME
        (self.home / affix_language.FILENAME).write_bytes(LANGUAGE.read_bytes())
        path.write_bytes(CATALOG.read_bytes())
        self.assertTrue(self.catalog.reload())
        self.assertEqual(self.catalog.path, path)
        self.s.examine(BOOTS)
        self.s.equip()
        snapshot = self.s.path.read_bytes()
        path.write_bytes(b"broken")
        self.assertFalse(self.catalog.reload())
        self.assertIsNone(self.catalog.report(self.s.items["Boots1"]))
        path.write_bytes(CATALOG.read_bytes())
        self.assertTrue(self.catalog.reload())
        self.assertEqual(self.report(self.catalog, self.s.items["Boots1"])["matched"], 3)
        self.assertEqual(self.s.path.read_bytes(), snapshot)


if __name__ == "__main__":
    unittest.main()
