"""Hero comparison on fabricated cards and exports only."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_wardrobe_import import RING, code, export

import fit_trial
import fitting
import gear
import wardrobe_import
from rehearsal import fixture, ring
from session import Session

EN = """Item Class: Rings
Rarity: Rare
Ruby Stone
Iron Ring
--------
Requires: Level 10
--------
Item Level: 57
--------
Adds 1 to 4 Physical Damage to Attacks (implicit)
--------
+50 to maximum Life
Adds 5 to 10 Physical Damage to Attacks"""
RU = """Класс предмета: Кольца
Редкость: Редкий
Алый камень
Железное кольцо
--------
Требуется: Уровень 10
--------
Уровень предмета: 57
--------
Добавляет от 1 до 4 физического урона к атакам (собственное свойство)
--------
+50 к максимуму здоровья
Добавляет от 5 до 10 физического урона к атакам"""


def demo():
    xml = export([RING], [("Ring 1", 1)])
    return xml.replace(
        '<Build level="85" className="Warrior"/>',
        """<Build level="41" className="Duelist" mainSocketGroup="1"/>
    <Skills activeSkillSet="1"><SkillSet id="1"><Skill enabled="true" mainActiveSkill="1">
    <Gem nameSpec="Cyclone" skillId="CyclonePlayer" gemId="Metadata/Items/Gem/SkillGemCyclone" level="10" quality="0" enabled="true"/>
    </Skill></SkillSet></Skills><Tree activeSpec="1"><Spec classId="3" treeVersion="1_0" nodes="50986"/></Tree>""",
    )


class FitInputs(unittest.TestCase):
    def test_portable_trial_copies_only_the_verified_dictionary(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        home, target = folder / "home", folder / "trial"
        home.mkdir()
        target.mkdir()
        (home / "profile.json").write_text("PRIVATE")
        fit_trial._test_dictionary(home, target)
        self.assertFalse(list(target.iterdir()))
        name = "affix_ru.json.gz"
        (home / name).write_bytes(b"invalid")
        with self.assertRaises(ValueError):
            fit_trial._test_dictionary(home, target)
        self.assertFalse(list(target.iterdir()))
        (home / name).write_bytes((Path(fitting.__file__).parent / name).read_bytes())
        fit_trial._test_dictionary(home, target)
        self.assertEqual(list(target.iterdir()), [target / name])

    def test_english_and_russian_have_the_same_calculator_input(self):
        items = [gear.parse_item(raw, include_mod_lines=True) for raw in (EN, RU)]
        self.assertEqual(items[0]["stats"], items[1]["stats"])
        self.assertEqual(items[0]["stats"]["flat_phys"], 10)
        cards = [fitting.model_card(item) for item in items]
        self.assertEqual(cards[0], cards[1])
        self.assertIn("Iron Ring", cards[0])
        self.assertIn("Implicits: 1", cards[0])
        self.assertNotIn(
            "PRIVATE", fitting.model_card(gear.parse_item(EN + "\nNote: PRIVATE", include_mod_lines=True))
        )

    def test_only_confirmed_model_fields_leave_the_importer(self):
        for raw in (demo(), code(demo())):
            model = wardrobe_import.combat_model(raw)
            assert model is not None
            self.assertEqual(model["level"], 41)
            self.assertEqual(model["skills"], {1: "Cyclone"})
            self.assertNotIn("PRIVATE", model["xml"])
        self.assertIsNone(wardrobe_import.combat_model(export([RING], [("Ring 1", 1)])))


class CombatAdvice(unittest.TestCase):
    def test_existing_estimated_deficit_is_separate_from_a_new_spirit_loss(self):
        for spirit, expected in ((-9, "take"), (-12, "block"), (-5, "wait")):
            base = {"CombinedDPS": 100, "SpiritUnreserved": -9}
            slots = {
                "Ring1": {"after": dict(base, CombinedDPS=112, SpiritUnreserved=spirit), "partial": False}
            }
            result = {}
            fitting.apply_model(
                result, {}, "Ring1", {"base": base, "slots": slots, "skill": "Cyclone", "average": False}
            )
            self.assertEqual(result["decision"]["action"], expected)
            if spirit == -9:
                self.assertIn("−9", result["model"]["spirit_note"])

    def test_verified_pob_calculation_does_not_turn_partial_cards_into_training_pairs(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        s = Session(home, *fixture(home))
        s.examine(ring("Old", 30) + "\n10% increased Attack Speed while on Full Life", saving=True)
        s.equip()
        local = s.examine(ring("New", 50))
        self.assertTrue(local["incomplete"])
        self.assertEqual(local["decision"]["action"], "wait")
        for partial, expected in ((False, "take"), (True, "wait")):
            reply = {
                "average": False,
                "skill": "Cyclone",
                "base": {"CombinedDPS": 100},
                "slots": {"Ring1": {"after": {"CombinedDPS": 112}, "partial": partial}},
            }
            self.assertTrue(s.accept_fit(s.fit_token(), reply))
            result = s.comparison()
            assert result
            self.assertEqual(result["decision"]["action"], expected)
            self.assertFalse(result["personal"] or result["sample"])
            self.assertFalse(s.vote(True))
        self.assertFalse(s.equip())
        self.assertFalse(s.history)

    def test_survival_goal_can_accept_an_accuracy_trade_but_never_a_lost_requirement(self):
        base = {"CombinedDPS": 100, "Life": 900, "PhysicalMaximumHitTaken": 1000, "TotalEHP": 1000}
        after = {"CombinedDPS": 96, "Life": 950, "PhysicalMaximumHitTaken": 1050, "TotalEHP": 1050}
        candidate = {"requirements": {"str": 72}}
        slot = {"after": after, "without": {"Str": 95}}
        reply = {"average": False, "skill": "Cyclone", "base": base, "slots": {"Helm1": slot}}
        for goal, expected in (("damage", "keep"), ("defence", "take")):
            result = {}
            fitting.apply_model(result, candidate, "Helm1", reply, goal)
            self.assertEqual(result["decision"]["action"], expected)
            self.assertIn("−4%", result["decision"]["why"])
        slot["without"] = {"Str": 70}
        result = {}
        fitting.apply_model(result, candidate, "Helm1", reply, "defence")
        self.assertEqual(result["decision"]["action"], "block")

    def test_guide_goals_use_only_the_active_slot_and_keep_special_boots(self):
        goals = [
            {"slot": "Ring1", "active": True, "name": "Iron Ring", "stats": ["Adds 1 to 4 Physical Damage"]},
            {"slot": "Ring2", "active": True, "name": "Other", "stats": ["+25 to maximum Life"]},
            {"slot": "Ring2", "active": False, "name": "Later", "stats": ["+15% to Fire Resistance"]},
        ]
        self.assertEqual(fitting.goal_keys(goals, "Ring2"), ["life"])
        self.assertEqual(fitting.goal_keys(goals, "Ring1"), ["flat_phys"])
        self.assertEqual(fitting.goal_keys(goals, "Amulet1"), [])
        decision = {"action": "take", "why": "Скорость", "title": "Надень находку"}
        result = {"decision": decision}
        old = {"name": "Wake of Destruction", "rarity": "unique"}
        fitting.guide_check(result, {"name": "Other", "stats": {}}, old, "Boots1", [], "Cyclone")
        self.assertEqual(decision["action"], "wait")
        self.assertIn("земл", decision["why"])

    def test_only_active_hero_and_current_find_can_accept_a_calculation(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        s = Session(root, *fixture(root))
        for card in [ring("First", 20), ring("Second", 25)]:
            s.examine(card, saving=True)
            s.equip()
        s.examine(EN)
        initial = s.fit_token()
        s.examine(RU)
        self.assertFalse(s.accept_fit(initial, {"slots": {}}))
        current = s.fit_token()
        s.select_slot("Ring1")
        reply = {
            "average": False,
            "skill": "Cyclone",
            "base": {"CombinedDPS": 100, "FireResist": 75},
            "slots": {
                "Ring1": {"after": {"CombinedDPS": 120, "FireResist": 58}},
                "Ring2": {"after": {"CombinedDPS": 110, "FireResist": 75}},
            },
        }
        self.assertTrue(s.accept_fit(current, reply))
        self.assertEqual(s.slot, "Ring1")
        self.assertEqual((s.comparison() or {})["decision"]["action"], "block")
        s.set_sheet({"fire": 85})
        self.assertFalse(s.accept_fit(current, reply))
        self.assertNotIn("model", s.comparison() or {})

    def test_stronger_ring_never_wins_by_ignoring_the_resistance_floor(self):
        base = {"CombinedDPS": 100, "FireMaximumHitTaken": 4000, "FireResist": 75, "Life": 1000}
        damage = dict(base, CombinedDPS=114, FireMaximumHitTaken=2700, FireResist=60)
        safe = dict(base, CombinedDPS=102, Life=1026, FireMaximumHitTaken=4080)
        results = {}
        for slot, after in (("Ring1", damage), ("Ring2", safe)):
            result = {"decision": {"action": "wait"}}
            fitting.apply_model(
                result,
                {},
                slot,
                {"average": False, "skill": "Cyclone", "base": base, "slots": {slot: {"after": after}}},
            )
            results[slot] = result
        self.assertIn("60%", results["Ring1"]["decision"]["why"])
        self.assertEqual(results["Ring1"]["decision"]["action"], "block")
        self.assertEqual(results["Ring2"]["decision"]["action"], "take")
        self.assertIn("Cyclone", results["Ring2"]["decision"]["why"])
        self.assertEqual(fitting.best_ring(results, {}, {}), "Ring2")
        damage.update(FireResist=75, FireMaximumHitTaken=4010)
        fitting.apply_model(
            results["Ring1"],
            {},
            "Ring1",
            {"average": False, "skill": "Cyclone", "base": base, "slots": {"Ring1": {"after": damage}}},
        )
        self.assertEqual(fitting.best_ring(results, {}, {}), "Ring1")
        self.assertEqual(fitting.best_ring(results, {}, {}, "defence"), "Ring2")
