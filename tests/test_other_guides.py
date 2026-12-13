"""Synthetic Build Planner v1 files. No user profile, game files, or network."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import guides

GEM = "Metadata/Items/Gems/SkillGem"
SUP = "Metadata/Items/Gems/SupportGem"
PAGE = "https://example.org/"


class OtherGuideTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def build(self, name="Лёд", **fields):
        path = self.root / f"{len(list(self.root.iterdir()))}.build"
        data = {"name": name, **fields}
        if not any(k in data for k in ("description", "skills", "passives", "inventory_slots")):
            data["description"] = "Мой план"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return guides.load_build(path)

    def test_stage_prefixes_suffixes_and_open_ranges(self):
        forms = [
            ("Lv. 1 - 23 | Лёд", 1, 23),
            ("Лёд — Levels 10 to 30", 10, 30),
            ("Уровни 11–24 · Лёд", 11, 24),
            ("Лёд (с 24 до 49 уровня)", 24, 49),
            ("25–50 ур. — Лёд", 25, 50),
            ("Лёд [28–42]", 28, 42),
            ("Act 1-2 (Lv. 1-28) - Лёд", 1, 28),
            ("Лёд (Lvl 55+)", 55, 100),
            ("60+ ур. - Лёд", 60, 100),
            ("Лвл. 1–20 — Лёд", 1, 20),
            ("Лёд с 40 уровня", 40, 100),
        ]
        for name, low, high in forms:
            with self.subTest(name=name):
                stage = self.build(name)
                self.assertFalse(stage["manual"])
                self.assertEqual((stage["family"], stage["start"], stage["end"]), ("Лёд", low, high))

    def test_named_variants_and_versions_are_not_level_thresholds(self):
        for name in ("Acts 1-3 - Лёд", "Акты 1 - 4 — Лёд", "Лёд | Эндгейм", "Прокачка - Лёд"):
            with self.subTest(name=name):
                stage = self.build(name)
                self.assertTrue(stage["manual"])
                self.assertEqual(stage["family"], "Лёд")
        for name in ("Лёд [1.0-1.2]", "Лёд 3-1", "[1.0] Лёд 20-101", "Карты 1–15", "5-10 divs"):
            self.assertTrue(self.build(name)["manual"])

    def test_manual_campaign_sorts_before_endgame(self):
        names = ["Endgame", "Первые карты", "Акт 1", "Конец кампании"]
        variants = [self.build(n + " - Лёд") for n in names]
        (group,) = guides.group_builds(variants).values()
        self.assertEqual([b["title"] for b in group], ["Акт 1", "Конец кампании", "Первые карты", "Endgame"])
        self.assertIs(guides.choose_stage(group, 99), variants[2])

    def test_unsorted_stages_gap_shared_boundary_and_manual_endgame(self):
        phases = [
            self.build(n) for n in ("Лёд — Эндгейм", "Лёд (ур. 23–45)", "1-23 | Лёд", "Lv. 50-70 — Лёд")
        ]
        (group,) = guides.group_builds(phases).values()
        self.assertEqual([b["start"] for b in group], [1, 23, 50, 1])
        self.assertIs(guides.choose_stage(phases, 23), phases[1])
        self.assertIs(guides.choose_stage(phases, 48), phases[1])
        self.assertIn("вне диапазона", guides.advice(phases[1], 48)["tips"][0])
        self.assertIs(guides.choose_stage(phases, 90), phases[3])

    def test_same_site_is_not_the_same_guide_or_author(self):
        files = [
            self.build("Ур. 25+ - Лёд", author="Вера", link=PAGE),
            self.build("Огонь", author="Вера", link=PAGE),
            self.build("Лёд (1–24)", author="ВЕРА", link=PAGE),
            self.build("Лёд", author="Иван", link=PAGE),
            self.build("Лёд", link=PAGE),
        ]
        groups = guides.group_builds(files)
        self.assertEqual(len(groups), 4)
        self.assertEqual(groups, guides.group_builds(files[::-1]))
        self.assertEqual(next(iter(groups.values())), [files[2], files[0]])
        self.assertEqual(guides.group_builds(files[:1]), {PAGE.rstrip("/"): files[:1]})

    def test_mobalytics_tabs_do_not_override_a_different_author(self):
        real = self.build("Lvl 1-23 - Example", author="Ronarray", link=guides.SOURCE)
        other = self.build(
            "Lvl 1-23 - Example",
            link=guides.SOURCE + "?variant=1",
            author="Someone",
            skills=[GEM + "Cyclone"],
        )
        later = self.build("Lvl 24+ - Exam", link=guides.SOURCE + "?variant=2", author="Someone")
        groups = guides.group_builds([other, real, later])
        self.assertEqual(groups[guides.SOURCE], [real])
        self.assertIn([other, later], groups.values())
        view = guides.advice(other, 5)
        self.assertEqual(view["skills"][0]["note"], "")
        self.assertNotIn("Wake of Destruction", str(view))
        self.assertNotIn("Blade Conduit", str(view))

    def test_description_only_and_author_metadata(self):
        raw = "<b>{Сначала <green>{призови}} помощника.\nЗатем наложи проклятие."
        stage = self.build(author="Маша", description=raw, link=PAGE, ascendancy="Witch1")
        self.assertEqual(stage["description"], raw)
        self.assertEqual(
            (stage["author"], stage["source_url"], stage["ascendancy"]), ("Маша", PAGE, "Witch1")
        )
        view = guides.advice(stage, 20)
        self.assertEqual(view["description"], "Сначала призови помощника.\nЗатем наложи проклятие.")
        self.assertEqual(view["tips"][0], "Файл · Сначала призови помощника.")
        self.assertIsNone(view["next_level"])
        self.assertEqual(self.build(link="https://example.org:bad/x")["source_url"], "")

    def test_description_precedes_file_notes_and_does_not_truncate_the_original(self):
        description = "Порядок действий " + "а" * 500
        stage = self.build(
            description=description, skills=[{"id": GEM + "Spark", "additional_text": "Сфера"}]
        )
        view = guides.advice(stage, 20)
        self.assertEqual(view["description"], description)
        self.assertIn("Порядок действий", view["tips"][0])
        self.assertLess(len(view["tips"][0]), 200)
        self.assertIn("Сфера", view["tips"][1])

    def test_passive_intervals_filter_before_deduplication_and_preserve_weapon_sets(self):
        nodes = [
            {"id": "ice", "level_interval": [0, 9], "weapon_set": 1, "additional_text": "Пока нет маны"},
            "common",
            {"id": "ice", "level_interval": 10, "weapon_set": 2, "additional_text": "<b>{После смены}"},
            {"id": "ice", "level_interval": 10, "weapon_set": 0},
            {"id": "new", "level_interval": 12},
        ]
        stage = self.build(passives=nodes)
        self.assertEqual(guides.advice(stage, 0)["passives"], ["common"])
        early = guides.advice(stage, 9)
        self.assertEqual(early["passives"], ["ice", "common"])
        self.assertEqual(early["next_level"], 10)
        self.assertNotIn("После смены", str(early["tips"]))
        later = guides.advice(stage, 10)
        self.assertEqual(later["passives"], ["common", "ice"])
        self.assertEqual(later["next_level"], 12)
        self.assertIn("После смены", later["tips"][0])
        self.assertEqual([x["weapon_set"] for x in later["passive_details"]], [1, None, 2, 0, None])
        self.assertEqual([x["active"] for x in later["passive_details"]], [False, True, True, True, False])
        self.assertEqual(guides.advice(stage, 12)["passives"], ["common", "ice", "new"])
        self.assertEqual(stage["passives"], nodes)

    def test_supports_require_parent_and_never_introduce_impossible_future_changes(self):
        stage = self.build(
            skills=[
                {
                    "id": GEM + "Earthquake",
                    "level_interval": [5, 20],
                    "support_skills": [
                        SUP + "FastForward",
                        {"id": SUP + "Rage", "level_interval": [2, 3], "additional_text": "Невозможно"},
                        {"id": SUP + "Aftershock", "level_interval": 8, "additional_text": "Сначала этот"},
                    ],
                }
            ]
        )
        for level, expected, following in ((2, 0, 5), (5, 1, 8), (8, 2, 21), (20, 2, 21), (21, 0, None)):
            with self.subTest(level=level):
                view = guides.advice(stage, level)
                skill = view["skills"][0]
                self.assertEqual(len(skill["supports"]), 3)
                self.assertEqual(len(skill["active_supports"]), expected)
                self.assertEqual(view["next_level"], following)
                self.assertNotIn("Невозможно", str(view["tips"]))
                self.assertEqual("Сначала этот" in view["tips"][0], expected == 2)

    def test_inventory_note_and_stage_ceiling(self):
        stage = self.build(
            "Lvl 1-20 - Лёд",
            inventory_slots=[
                {"inventory_id": "Boots1", "level_interval": [1, 15], "additional_text": "Скорость"},
                {
                    "inventory_id": "Boots1",
                    "level_interval": 16,
                    "additional_text": "<m>{Броня}\n1. Жизнь",
                },
            ],
        )
        self.assertEqual(guides.advice(stage, 15)["next_level"], 16)
        view = guides.advice(stage, 16)
        self.assertIsNone(view["next_level"])
        self.assertEqual(view["gear"][1]["note"], "Броня\n1. Жизнь")
        self.assertNotIn("Скорость", str(view["tips"]))
        self.assertIn("Броня", view["tips"][0])

    def test_no_fictitious_next_skill_at_unknown_level_or_beyond_stage(self):
        stage = self.build(
            "Lvl 1-20 - Лёд",
            skills=[GEM + "Spark", {"id": GEM + "Flameblast", "level_interval": 21}],
        )
        for level in (0, 11, 20):
            view = guides.advice(stage, level)
            self.assertIsNone(view["next_level"])
            self.assertIn("Spark", view["tips"][0])
            self.assertNotIn("Ближайшее", str(view["tips"]))

    def test_invalid_indices_or_nested_intervals_rejected(self):
        cases: list[dict] = [
            {"passives": [{"id": "ice", "weapon_set": True}]},
            {"passives": [{"id": "ice", "weapon_set": 3}]},
            {"inventory_slots": [{"inventory_id": "Boots1", "slot_y": -1}]},
            {"skills": [{"id": "a", "support_skills": [{"id": "b", "level_interval": False}]}]},
        ]
        for fields in cases:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.build(**fields)


if __name__ == "__main__":
    unittest.main()
