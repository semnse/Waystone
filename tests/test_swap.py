"""Integrated comparisons using fabricated tooltips and isolated character profiles."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_journey_session import LOGIN, level, node, ring
from test_local_choice import trained

import gear
from rehearsal import BLADE, fixture
from session import Session

OLD = ring("Copper Pact", 20) + "\n+35% to Cold Resistance\n+12 to Strength"
NEW = (
    ring("Storm Spirit", 80)
    + "\n+10% to Cold Resistance\n+2 to Strength\n+10 to maximum Mana\n15% increased Attack Speed"
)
COAT = """Item Class: Body Armours
Rarity: Rare
Stone Guard
Rusted Cuirass
--------
Armour: 240
--------
Requires: Level 35, 88 Str
--------
Item Level: 45
--------
+22 to maximum Life"""
SHEET = {"str": 92, "cold": 82, "cold_cap": 75, "weapon_set": 1}


class ImpactTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.planner, self.log = fixture(self.home)
        self.s = self.restart()

    def restart(self):
        return Session(self.home, self.planner, self.log)

    def equip(self, text, other=False):
        self.s.examine(text, other)
        self.s.equip()

    def emit(self, *lines):
        with self.log.open("ab") as data:
            for line in lines:
                data.write(f"2026/12/13 08:00:00 101 3ef23181 [INFO Client 7] {line}\n".encode())
        self.s.tick()

    def test_hide_no_loss_when_other_stats_improve(self):
        self.equip(COAT)
        self.equip(OLD)
        r = self.s.examine(NEW)
        self.assertIn("98", r["lead"])
        self.assertIn("100%", str(r["thresholds"]))
        self.assertFalse(r["effect"]["damage_pct"])
        self.assertIn("attack_speed", r["plus_keys"])
        self.assertIn("mana", r["plus_keys"])
        self.assertIn("str", r["minus_keys"])
        self.assertIn("cold", r["minus_keys"])
        self.assertEqual(r["conditional"][0]["delta"], 40)
        self.assertTrue(self.s.set_sheet(SHEET))
        r = self.s.comparison()
        assert r
        self.assertIn("Stone Guard", r["lead"])
        self.assertIn("82", r["lead"])
        self.assertEqual(r["effect"]["damage_pct"]["cold"], 72)
        self.assertEqual(r["effect"]["effective"]["cold"], -18)
        self.assertEqual(r["totals"]["count"], 2)
        self.assertIn(["Здоровье", "42", "102", "+60"], r["totals"]["rows"])
        self.assertFalse(r["sample"])
        self.assertFalse(self.s.vote(True))
        self.assertFalse(self.s.history)

    def test_same_swap_different_sheet_different_outcome(self):
        self.equip(OLD)
        self.s.set_sheet({"str": 125, "cold": 111})
        r = self.s.examine(NEW)
        self.assertEqual(r["effect"]["damage_pct"]["cold"], 0)
        self.assertIn("cold", r["reserve"])
        self.assertNotIn("cold", r["minus_keys"])
        self.assertNotIn("Потеря защиты", r["verdict"])
        self.s.set_sheet({"str": 125, "cold": 75})
        r = self.s.comparison()
        assert r
        self.assertEqual(r["effect"]["damage_pct"]["cold"], 100)
        self.assertEqual(r["verdict"], "Потеря защиты")
        self.assertNotEqual(r["tone"], "good")

    def test_no_imaginary_gain_above_cap(self):
        self.equip(ring() + "\n+20% to Fire Resistance")
        self.s.set_sheet({"fire": 79})
        r = self.s.examine(ring() + "\n+40% to Fire Resistance")
        self.assertEqual(r["tone"], "neutral")
        self.assertFalse(r["plus_keys"])
        self.assertEqual(r["effect"]["damage_pct"], {"fire": 0})
        self.assertFalse(r["personal"])

    def test_stale_after_equipment_change_and_level_then_restore(self):
        self.equip(OLD)
        self.s.set_sheet(SHEET)
        self.equip(COAT)
        self.assertTrue(self.s.stale)
        self.assertTrue(self.restart().stale)
        r = self.s.examine(NEW)
        self.assertFalse(r["effect"]["projected"])
        self.assertFalse(r["personal"])
        self.s.restore()
        self.assertFalse(self.s.stale)
        self.assertFalse(self.restart().stale)
        self.emit(level(42, "Demo"))
        self.assertTrue(self.s.stale)
        self.s.set_sheet(SHEET)
        self.emit(node("rage1"))
        self.assertTrue(self.s.stale)
        self.emit(node("rage1", True))
        self.assertFalse(self.s.stale)
        self.emit(LOGIN)
        self.s.track.confirm_character("Demo")
        self.s.tick()
        self.assertTrue(self.s.stale)

    def test_deficits_cannot_be_hidden_by_priority_or_learning(self):
        self.equip(OLD + "\n+30 to Spirit")
        s = self.s
        s.set_priorities(["life"])
        s.set_sheet({"str": 92, "str_min": 90, "free_spirit": 10})
        r = s.examine(NEW)
        self.assertIn("духа", str(r["effect"]["risks"]))
        self.assertIn("90", str(r["effect"]["risks"]))
        self.assertEqual(r["tone"], "bad")
        self.assertFalse(r["personal"])

    def test_no_unknown_text_on_disk_and_old_profile_has_no_fictitious_zero(self):
        self.equip(ring() + "\n+17 to maximum Life while moving\nNote: PRIVATE")
        r = self.s.examine(ring(life=60) + "\n+8 to maximum Mana")
        self.assertTrue(r["incomplete"])
        self.assertIn("while moving", str(r["unparsed"]["Надето"]))
        self.assertNotIn("PRIVATE", str(r))
        self.assertIn("mana", r["unknown"])
        self.assertFalse(r["personal"])
        self.assertNotIn("unknown_lines", self.s.path.read_text(encoding="utf-8"))
        self.assertNotIn("moving", self.s.path.read_text(encoding="utf-8"))
        self.s.items["Ring1"].pop("unknown_count")
        self.s.items["Ring1"]["partial"] = False
        r = self.s.examine(ring(life=60) + "\n+8 to maximum Mana")
        self.assertIn("mana", r["unknown"])
        self.assertIn("предыдущей версии", str(r["effect"]["notes"]))

    def test_important_choice_and_hidden_tradeoff(self):
        self.equip(ring(life=30) + "\n+20 to maximum Mana")
        self.s.set_priorities(["life"])
        r = self.s.examine(ring(life=50) + "\n+7 to maximum Mana")
        self.assertEqual(r["verdict"], "Есть плюсы и потери")
        self.assertEqual(r["minus_keys"], ["mana"])
        self.assertTrue(r["sample"])
        self.assertEqual(r["personal"]["count"], 0)
        self.s.vote(True)
        self.s.vote(False)
        self.assertEqual(len(self.s.history), 1)
        self.assertNotIn("First", json.dumps(self.s.history))
        resumed = self.restart()
        self.assertEqual(resumed.history, self.s.history)
        self.s.vote(None)
        self.assertEqual(self.s.history, [])

    def test_model_only_annotates_and_never_changes_swap_verdict(self):
        self.equip(ring("A", 55) + "\n+55 to maximum Mana")
        candidate = ring("B", 68) + "\n+48 to maximum Mana"
        original = self.s.examine(candidate)
        self.s.player.setdefault("decisions", {})[self.s.choice_key] = trained()
        self.s.refresh()
        trained_result = self.s.examine(candidate)
        self.assertEqual(trained_result["verdict"], original["verdict"])
        self.assertEqual(trained_result["rows"], original["rows"])
        self.assertEqual(trained_result["personal"]["direction"], 1)
        blocked = self.s.examine(ring("B", 68, "Level 90") + "\n+48 to maximum Mana")
        self.assertEqual(blocked["verdict"], "Пока рано")
        self.assertFalse(blocked["personal"])
        self.assertFalse(self.s.vote(True))
        self.s.clear_choices()
        self.assertFalse(self.s.history)

    def test_alternate_ring_is_independent_and_other_weapon_sets_excluded(self):
        self.equip(OLD)
        self.equip(ring("Spare", 70), True)
        self.s.items["Weapon2"] = gear.parse_item(COAT)
        self.s.set_sheet(SHEET)
        self.s.examine(NEW)
        self.assertEqual(self.s.slot, "Ring2")
        self.s.select_slot("Ring1")
        first = self.s.comparison()
        assert first
        other = self.s.comparison("Ring2")
        assert other
        self.assertNotIn("Stone Guard", str(first["effect"]["risks"]))
        self.assertEqual(first["totals"]["count"], 2)
        self.assertEqual(self.s.slot, "Ring1")
        self.assertNotEqual(other["effect"]["damage_pct"], first["effect"]["damage_pct"])
        self.assertTrue(self.s.stale is False)
        self.s.set_sheet({**SHEET, "weapon_set": 2})
        alt = self.s.comparison()
        assert alt
        self.assertIn("Stone Guard", str(alt["effect"]["risks"]))

    def test_wrong_weapon_set_cannot_supply_caps_or_personal_advice(self):
        blade = BLADE.replace("Str: 24\nDex: 12\n", "")
        self.equip(blade)
        self.s.set_priorities(["pdps"])
        new = blade.replace("28-52", "48-62")
        for active in (2, 3):
            self.s.set_sheet({"cold": 102, "cold_cap": 86, "weapon_set": active})
            for candidate in (new, new.replace("18%", "11%")):
                r = self.s.examine(candidate)
                self.assertEqual(r["verdict"], "Другой набор оружия")
                self.assertEqual(r["tone"], "warn")
                self.assertFalse(r["thresholds"] or r["sample"] or r["personal"])
                self.assertFalse(r["effect"]["projected"])
                self.assertNotIn("93%", str(r))
                self.assertFalse(self.s.vote(True))
        self.s.set_sheet({"cold": 82, "cold_cap": 75, "weapon_set": 1})
        r = self.s.examine(new.replace("18%", "11%"))
        self.assertEqual(r["effect"]["damage_pct"], {"cold": 0})
        self.assertTrue(r["sample"])
        self.assertIn("cold", r["reserve"])

    def test_physical_and_total_weapon_damage_only_merge_if_identical(self):
        self.equip(BLADE)
        for priority in ("dps", "pdps"):
            self.s.set_priorities([priority])
            r = self.s.examine(BLADE.replace("28-52", "48-62"))
            self.assertEqual(r["plus_keys"], [priority])
            self.assertEqual([row[0] for row in r["rows"] if row[-1] == "+21"], [gear._LABEL[priority]])
            mixed = self.s.examine(BLADE.replace("28-52", "48-62\nElemental Damage: 5-9"))
            self.assertIn("pdps", mixed["plus_keys"])
            self.assertIn("dps", mixed["plus_keys"])

    def test_stale_snapshot_delays_positive_verdict_until_refresh(self):
        self.equip(ring(life=20))
        self.s.set_sheet(SHEET)
        self.equip(ring(life=30), True)
        r = self.s.examine(ring(life=50))
        self.assertEqual(r["tone"], "warn")
        self.assertFalse(r["sample"])
        self.assertIn("устарел", r["lead"])
        self.s.set_sheet(SHEET)
        refreshed = self.s.comparison()
        assert refreshed
        self.assertEqual(refreshed["tone"], "good")
        self.assertEqual(r["rows"], refreshed["rows"])

    def test_blocked_equip_same_message_as_f6_including_empty_slot(self):
        for requirement in ("Level 50", "Level 10, 60 (unmet) Dex"):
            r = self.s.examine(ring(req=requirement))
            self.assertTrue(r["equip_error"])
            with self.assertRaises(ValueError) as error:
                self.s.equip()
            self.assertEqual(str(error.exception), r["equip_error"])
            self.assertFalse(self.s.items)
        self.assertFalse(self.s.examine(ring())["equip_error"])

    def test_profile_and_guide_scope(self):
        self.equip(OLD)
        self.s.set_sheet(SHEET)
        self.s.examine(ring(life=21) + "\n+35% to Cold Resistance\n+12 to Strength")
        self.assertTrue(self.s.vote(True))
        initial = self.s.group
        (self.planner / "extra.build").write_text(
            json.dumps({"name": "Else", "description": "notes"}), encoding="utf8"
        )
        self.s.scan()
        self.s.select(group=initial)
        self.s.select(group=next(k for k in self.s.groups if k != initial))
        self.assertEqual(self.s.history, [])
        self.s.select(group=initial)
        self.assertEqual(len(self.s.history), 1)
        self.emit(LOGIN, level(30, "Other"))
        self.assertFalse(self.s.history or self.s.sheet or self.s.items)
        self.emit(LOGIN, level(42, "Demo"))
        self.assertEqual(len(self.s.history), 1)
        self.assertTrue(self.s.stale)

    def test_numeric_validation(self):
        for values in (
            {"fire": True},
            {"cold": -900},
            {"lightning_cap": 95, "lightning": 125},
            {"str": 1.1},
            {"int": 100, "weapon_set": 5},
        ):
            with self.assertRaises(ValueError):
                self.s.set_sheet(values)
        self.s.set_sheet({"cold": 0, "str": 0})
        self.assertEqual(self.s.sheet, {"cold": 0, "str": 0, "weapon_set": 1})
        self.s.set_sheet({})
        self.assertFalse(self.s.sheet)
