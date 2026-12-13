"""Small Build Planner fixtures. No account, game folder or network required."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guides import SOURCE, advice, choose_stage, load_build, order_key

GEM = "Metadata/Items/Gem/SkillGem"
SUP = "Metadata/Items/Gems/SupportGem"
STAGES = ["Lvl 1-23", "Lvl 23-46", "Lvl 46-65", "MY Character (Campaign End)", "Early Endgame", "Endgame"]


class GuideTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def build(self, name, **fields):
        path = self.root / (str(len(list(self.root.iterdir()))) + ".build")
        raw = json.dumps({"name": name, **fields}, ensure_ascii=False).encode("utf-8-sig")
        path.write_bytes(raw)
        result = load_build(path)
        self.assertEqual(path.read_bytes(), raw)
        return result

    def stage(self, title, **fields):
        data = {"author": "Ronarray", "link": SOURCE, "passives": [{"id": "projectiles18"}]}
        return self.build(title + " - [1.0] Trinity Cyclone / Char", **(data | fields))

    def test_stage_order_auto_and_manual(self):
        builds = sorted([self.stage(t) for t in reversed(STAGES)], key=order_key)
        self.assertEqual([b["title"] for b in builds], STAGES)
        self.assertEqual([b["manual"] for b in builds], [False] * 3 + [True] * 3)
        self.assertEqual({b["group"] for b in builds}, {SOURCE})
        for level, index in ((1, 0), (22, 0), (23, 1), (41, 1), (45, 1), (46, 2), (65, 2), (100, 2)):
            with self.subTest(level=level):
                self.assertIs(choose_stage(builds, level), builds[index])
        self.assertIn("вручную", advice(builds[2], 73)["tips"][0])
        self.assertIs(choose_stage(builds[4:], 75), builds[4])
        with self.assertRaises(ValueError):
            choose_stage([], 41)

    def test_each_phase_has_distinct_source_aware_tips(self):
        for title, level, phrase in zip(
            STAGES,
            (9, 41, 48, 65, 69, 91),
            ("Ready Stance", "Wake of Destruction", "Cyclone", "конце кампании", "меч", "Trinity"),
        ):
            with self.subTest(title=title):
                b = self.stage(title)
                self.assertEqual(b["profile"], "cyclone")
                tips = advice(b, level)["tips"]
                self.assertIn(phrase, tips[0])
                self.assertTrue(3 <= len(tips) <= 5)
                self.assertTrue(
                    all(t.startswith(("Гайд · ", "Файл · ", "Совет · ", "PoE2DB · ")) for t in tips)
                )

    def test_changed_recommendations_do_not_replace_file_supports(self):
        skills = [
            {
                "id": GEM + "Cyclone",
                "level_interval": [22, 100],
                "support_skills": [{"id": SUP + x} for x in ("MartialTempo", "Burgeon", "CloseCombat")],
            },
            {"id": GEM + "BladeConduit", "level_interval": [31, 100]},
            {
                "id": GEM + "ChargedSlash",
                "support_skills": [SUP + "LightningInfusion", SUP + "PrimalArmamentTwo"],
            },
        ]
        b = self.stage(STAGES[1], skills=skills)
        view = advice(b, 41)
        self.assertEqual(b["skills"], skills)
        self.assertTrue(b["source_url"].endswith("activeVariantId%2C5"))
        self.assertEqual(view["skills"][0]["id"], GEM + "Cyclone")
        self.assertEqual(view["skills"][0]["supports"], ["Rapid Attacks I", "Burgeon I", "Close Combat I"])
        self.assertEqual(view["skills"][2]["supports"], ["Lightning Attunement", "Elemental Armament II"])
        self.assertIn("Ancestral Call I", " ".join(view["tips"]))
        self.assertFalse(advice(b, 30)["skills"][1]["active"])
        self.assertTrue(advice(b, 31)["skills"][1]["active"])
        self.assertFalse(view["skills"][2]["has_interval"])
        self.assertIn("Blade Conduit", " ".join(view["tips"]))
        self.assertTrue(view["skills"][1]["note"])
        self.assertIn("38-й", " ".join(advice(b, 28)["tips"]))

    def test_aliases_and_support_ranks(self):
        b = self.stage(
            "Endgame",
            skills=[
                {
                    "id": GEM + "Cyclone",
                    "support_skills": [
                        SUP + s
                        for s in (
                            "RageThree",
                            "BurgeonTwo",
                            "CloseCombatTwo",
                            "AncestralCallTwo",
                            "PrimalArmamentTwo",
                        )
                    ],
                },
                {
                    "id": GEM + "PlayerDefault1HSword",
                    "support_skills": [SUP + "MartialTempo", SUP + "ConcentratedEffect"],
                },
                {"id": GEM + "Shroud", "support_skills": [SUP + "MartialTempoThree"]},
                GEM + "GladiatorsProwess",
                GEM + "HeraldOfBlood",
                GEM + "ParrySword",
            ],
        )
        skills = advice(b, 84)["skills"]
        self.assertEqual(
            skills[0]["supports"],
            ["Rage III", "Burgeon II", "Close Combat II", "Ancestral Call II", "Elemental Armament II"],
        )
        self.assertEqual(skills[1]["supports"], ["Rapid Attacks I", "Concentrated Area"])
        self.assertEqual(skills[2]["supports"], ["Rapid Attacks III"])
        self.assertEqual(
            [s["name"] for s in skills[1:]],
            ["Sword Slash", "Shroud", "Gladiator's Prowess", "Herald of Blood", "Parry"],
        )

    def test_slots_unique_items_and_ordered_passives(self):
        nodes = ["b", {"id": "a", "weapon_set": 1}, {"id": "b"}, "d", "a"]
        b = self.stage(
            STAGES[3],
            passives=nodes,
            inventory_slots=[
                {"inventory_id": "Flask1", "additional_text": "Life Flask\n1. Instant Recovery", "slot_x": 0},
                {"inventory_id": "Flask1", "additional_text": "Mana Flask\n1. 2.0 Charges", "slot_x": 1},
                {"inventory_id": "Boots1", "unique_name": "Wake of Destruction"},
                {"inventory_id": "Offhand2", "level_interval": [61, 100], "additional_text": "Aegis Buckler"},
            ],
        )
        view = advice(b, 41)
        self.assertEqual(view["passives"], ["b", "a", "d"])
        self.assertEqual(b["passives"], nodes)
        self.assertEqual([r["slot"] for r in view["gear"]], ["Flask1", "Flask1", "Boots1", "Offhand2"])
        self.assertEqual([r["slot_x"] for r in view["gear"][:2]], [0, 1])
        self.assertEqual(view["gear"][1]["stats"], ["2.0 Charges"])
        self.assertEqual(view["gear"][2]["name"], "Wake of Destruction")
        self.assertEqual(view["gear"][2]["stats"], [])
        self.assertFalse(view["gear"][3]["active"])

    def test_generic_build_markup_string_ids_and_per_support_intervals(self):
        b = self.build(
            "Ур. 11–25 - Землетрясение",
            author="Другой автор",
            skills=[
                {
                    "id": GEM + "Earthquake",
                    "additional_text": "Улучшить <green>{первым}",
                    "support_skills": [SUP + "FastForward", {"id": SUP + "Aftershock", "level_interval": 16}],
                }
            ],
            inventory_slots=[
                {
                    "inventory_id": "Weapon1",
                    "level_interval": [0, 100],
                    "additional_text": "<silver>{Any Mace}\n\n<grey>{Stat Priority\n---\n1. DPS\n2. Life}",
                }
            ],
        )
        self.assertEqual((b["profile"], b["start"], b["end"]), ("generic", 11, 25))
        self.assertEqual(
            b["group"],
            self.build("Ур. 25–50 - Землетрясение", author=b["author"], skills=[GEM + "Earthquake"])["group"],
        )
        view = advice(b, 11)
        self.assertEqual(view["skills"][0]["note"], "Улучшить первым")
        self.assertEqual(view["skills"][0]["supports"], ["Compressed Duration I", "Aftershock I"])
        self.assertNotIn("Aftershock", view["tips"][0])
        self.assertIn("Aftershock I", advice(b, 16)["tips"][0])
        self.assertEqual(view["gear"][0]["name"], "Any Mace")
        self.assertEqual(view["gear"][0]["stats"], ["DPS", "Life"])
        self.assertNotIn("Cyclone", " ".join(view["tips"]))

    def test_unknown_guide_never_inherits_ronarray_rotation(self):
        for fields in ({"author": "Other"}, {"link": SOURCE + "-different"}, {"link": "file:///C:/secret"}):
            b = self.stage(STAGES[1], skills=[GEM + "Cyclone"], **fields)
            self.assertEqual(b["profile"], "generic")
            self.assertNotIn("Wake of Destruction", str(advice(b, 41)))
            self.assertFalse(b["source_url"].startswith("file:"))

    def test_invalid_input(self):
        bad = self.root / "bad.build"
        for raw in (
            "<html>",
            "[]",
            "null",
            "{}",
            '{"name":"Empty"}',
            '{"name":42}',
            '{"name":"X","passives":false}',
            '{"name":"X","skills":[{}]}',
            '{"name":"X","passives":["ok",false]}',
            '{"name":"X","inventory_slots":["Weapon1"]}',
            '{"name":"X","skills":[{"id":"x","level_interval":[20,5]}]}',
            '{"name":"X","skills":[{"id":"x","support_skills":{}}]}',
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                bad.write_text(raw, encoding="utf-8")
                load_build(bad)


if __name__ == "__main__":
    unittest.main()
