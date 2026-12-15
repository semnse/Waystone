"""Синтетические экспорты Build Planner. Нет сети, дисковых копий и состояния игрока."""

import copy
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import guides
from guide_diff import diff, revision


def stage(name="Lvl 1-23 - Лёд", path="old.build", **data):
    if not any(k in data for k in ("description", "skills", "passives", "inventory_slots")):
        data["skills"] = ["Spark"]
    raw = {"name": name, "author": "Пример", "link": "https://example.org/ice", **data}
    with patch.object(Path, "read_text", return_value=json.dumps(raw, ensure_ascii=False, indent=2)):
        return guides.load_build(path)


class GuideDiffTests(unittest.TestCase):
    def test_cosmetics_and_files_do_not_change_gameplay(self):
        old = stage(
            skills=["A", {"id": "B", "support_skills": ["Y", {"id": "X", "level_interval": 9}]}],
            inventory_slots=[
                {"inventory_id": "Boots1", "additional_text": "<silver>{Ботинки}\n1. Скорость"},
                {"inventory_id": "Belt1", "unique_name": "Test Belt"},
            ],
            passives=["p", {"id": "q", "weapon_set": 2}],
            description="<green>{Первый шаг}\r\n  Второй шаг",
            version=1,
        )
        new = stage(
            path="new (1).build",
            description="Первый шаг   Второй шаг",
            skills=[
                {"support_skills": [{"level_interval": [9, 100], "id": "X"}, "Y"], "id": "B"},
                {"id": "A", "level_interval": [1, 100], "additional_text": "", "support_skills": []},
            ],
            passives=[{"weapon_set": 2, "id": "q"}, {"id": "p"}],
            inventory_slots=[
                {"inventory_id": "Belt1", "slot_x": 0, "unique_name": "Test Belt"},
                {"inventory_id": "Boots1", "additional_text": "Ботинки\nСкорость"},
            ],
            version=2,
            metadata={"generated": "today"},
        )
        new.update(profile="different", source_date="future", source_url="https://example.org/unused")
        snapshot = copy.deepcopy((old, new))
        result = diff([old], [new])
        self.assertFalse(result["changed"])
        self.assertEqual(revision([old]), revision([new]))
        self.assertTrue(result["complete"])
        self.assertEqual(result["summary"], [])
        self.assertEqual(result["mapping"], {old["path"]: new["path"]})
        self.assertEqual((old, new), snapshot)

    def test_match_by_stage_not_file_position(self):
        a = stage("Lvl 1-23 - Лёд", "one.build")
        b = stage("Lvl 23-46 - Лёд", "two.build")
        c = stage("Endgame - Лёд", "three.build")
        new = [stage(b["name"], "one.build"), stage(c["name"], "two.build"), stage(a["name"], "three.build")]
        result = diff([a, b, c], new)
        self.assertEqual(revision([a, b, c]), revision(new))
        self.assertFalse(result["changed"])
        self.assertTrue(result["complete"])
        self.assertEqual(
            result["mapping"],
            {a["path"]: new[2]["path"], b["path"]: new[0]["path"], c["path"]: new[1]["path"]},
        )
        self.assertEqual(result, diff([c, b, a], list(reversed(new))))

    def test_changed_gameplay_with_same_counts_is_explained_per_section(self):
        old = stage(
            skills=[{"id": "Spark", "support_skills": ["Faster"]}],
            passives=[{"id": "Cold", "weapon_set": 1}],
            inventory_slots=[{"inventory_id": "Boots1", "unique_name": "Old Shoes"}],
            description="Начать с холода",
        )
        new = stage(
            path="new.build",
            skills=[{"id": "Spark", "support_skills": ["Slow"]}, "Frost"],
            passives=[{"id": "Cold", "weapon_set": 2}],
            inventory_slots=[{"inventory_id": "Boots1", "unique_name": "New Shoes"}],
            description="Выбрать молнию",
        )
        result = diff([old], [new])
        self.assertTrue(result["changed"])
        self.assertNotEqual(revision([old]), revision([new]))
        self.assertTrue(result["complete"])
        text = " ".join(result["summary"])
        for term in (
            "Lvl 1-23",
            "умения",
            "Frost",
            "связки",
            "Spark",
            "пассивные узлы",
            "снаряжение",
            "описание",
            "изменено 1",
        ):
            self.assertIn(term, text)

    def test_support_parent_intervals_and_notes_remain_meaningful(self):
        old = stage(
            skills=[
                {"id": "A", "support_skills": [{"id": "X", "level_interval": 10}]},
                {"id": "B", "support_skills": ["Y"]},
            ]
        )
        for first, second in (
            ("Y", {"id": "X", "level_interval": 10}),
            ({"id": "X", "level_interval": 11}, "Y"),
            ({"id": "X", "level_interval": 10, "additional_text": "Сначала"}, "Y"),
        ):
            new = stage(
                skills=[{"id": "A", "support_skills": [first]}, {"id": "B", "support_skills": [second]}]
            )
            result = diff([old], [new])
            self.assertTrue(result["changed"])
            self.assertIn("связки", " ".join(result["summary"]))
            self.assertNotIn("умения", " ".join(result["summary"]))

    def test_passive_skill_and_slot_variants_are_compared(self):
        for key, initial, updated in (
            ("passives", {"id": "p"}, {"id": "p", "level_interval": [2, 80]}),
            ("passives", {"id": "p"}, {"id": "p", "additional_text": "Важный узел"}),
            ("skills", {"id": "A"}, {"id": "A", "additional_text": "Сначала"}),
            ("skills", {"id": "A"}, {"id": "A", "level_interval": 12}),
            (
                "inventory_slots",
                {"inventory_id": "Flask1", "slot_x": 0},
                {"inventory_id": "Flask1", "slot_x": 1},
            ),
            (
                "inventory_slots",
                {"inventory_id": "Boots1", "additional_text": "Обувь\nСкорость\nЖизнь"},
                {"inventory_id": "Boots1", "additional_text": "Обувь\nЖизнь\nСкорость"},
            ),
        ):
            with self.subTest(key=key, change=updated):
                before: dict = {key: [initial]}
                after: dict = {key: [updated]}
                self.assertTrue(diff([stage(**before)], [stage(**after)])["changed"])

    def test_removed_supports_or_whole_section_are_never_applied_silently(self):
        sections = {
            "skills": [{"id": "A", "support_skills": ["X"]}],
            "inventory_slots": [{"inventory_id": "Boots1", "unique_name": "Unique Boots"}],
            "passives": ["P"],
            "description": "Инструкция",
        }
        old = stage(**sections)
        for key, value in [
            ("skills", ["A"]),
            ("skills", []),
            ("passives", []),
            ("inventory_slots", []),
            ("description", ""),
        ]:
            new = stage(**(sections | {key: value}))
            with self.subTest(key=key, value=value):
                result = diff([old], [new])
                self.assertTrue(result["changed"])
                self.assertFalse(result["complete"])
                self.assertTrue(result["risks"])

    def test_renamed_stage_keeps_unique_mapping(self):
        old = stage("Начало", "a.build", skills=["A"])
        new = stage("Начало после патча", "b.build", skills=["A"])
        result = diff([old], [new])
        self.assertTrue(result["changed"])
        self.assertTrue(result["complete"])
        self.assertEqual(result["mapping"], {old["path"]: new["path"]})
        self.assertIn("Начало после патча", " ".join(result["summary"]))

    def test_stable_variant_id_survives_rename_and_new_content(self):
        link = "https://mobalytics.gg/poe-2/builds/ice?ws-example=activeVariantId%2C5"
        a = stage("Акт 1", "old.build", link=link, skills=["Cold"])
        b = stage("Лига", "new.build", link=link, skills=["Fire"])
        result = diff([a], [b])
        self.assertTrue(result["complete"])
        self.assertEqual(result["mapping"], {a["path"]: b["path"]})
        self.assertTrue(result["changed"])

    def test_unrelated_variants_are_not_matched_by_path(self):
        old = stage("Акт 1", skills=["A"])
        new = stage("Акт 2", skills=["B"])
        result = diff([old], [new])
        self.assertFalse(result["complete"])
        self.assertFalse(result["mapping"])

    def test_only_empty_gear_slots_are_left(self):
        before = stage(inventory_slots=[{"inventory_id": "Boots1", "additional_text": "Сапоги\nБег"}])
        after = stage(inventory_slots=[{"inventory_id": "Boots1"}])
        self.assertFalse(diff([before], [after])["complete"])

    def test_moved_shared_boundary_with_repeated_gameplay(self):
        before = [stage(), stage("Lvl 23-46 - Лёд", "two.build")]
        after = [stage("Lvl 1-25 - Лёд", "new-a.build"), stage("Lvl 25-46 - Лёд", "new-b.build")]
        result = diff(before, after)
        self.assertTrue(result["complete"])
        self.assertTrue(result["changed"])
        self.assertEqual(
            result["mapping"], {a["path"]: b["path"] for a, b in zip(before, after, strict=True)}
        )

    def test_split_with_two_possible_successors_is_not_silent(self):
        original = stage("Lvl 1-40 - Лёд")
        updated = [stage("Lvl 1-20 - Лёд", "new-a.build"), stage("Lvl 21-40 - Лёд", "new-b.build")]
        result = diff([original], updated)
        self.assertFalse(result["complete"])
        self.assertFalse(result["mapping"])

    def test_no_arbitrary_matching_for_two_interchangeable_renames(self):
        old = [stage("Вариант А", "a.build"), stage("Вариант Б", "b.build")]
        new = [stage("Вариант В", "c.build"), stage("Вариант Г", "d.build")]
        result = diff(old, new)
        self.assertFalse(result["complete"])
        self.assertFalse(result["mapping"])
        self.assertEqual(result, diff(old[::-1], new[::-1]))
        self.assertIn("сопоставить", " ".join(result["summary"]))

    def test_duplicate_name_path_and_range_block_silent_installation(self):
        old = stage()
        for copy_stage in (
            stage(path="copy (1).build"),
            stage("Endgame - Лёд", path="OLD.build"),
            stage("Уровни 1–23 - Лёд", path="another.build"),
        ):
            for before, after in (([old], [old, copy_stage]), ([old, copy_stage], [old])):
                result = diff(before, after)
                self.assertFalse(result["complete"])
                self.assertFalse(result["mapping"])

    def test_removed_phase_and_empty_inputs(self):
        a, b = stage(), stage("Endgame - Лёд", "two.build")
        for old, new in (([a, b], [a]), ([a], []), ([], [a]), ([], [])):
            result = diff(old, new)
            self.assertFalse(result["complete"])
            self.assertTrue(result["risks"])
        self.assertIn("Endgame", " ".join(diff([a, b], [a])["summary"]))
        addition = diff([a], [b, a])
        self.assertTrue(addition["changed"])
        self.assertTrue(addition["complete"])
        self.assertIn("Endgame", " ".join(addition["summary"]))

    def test_range_boundaries_holes_and_new_overlaps(self):
        old = [stage(), stage("Lvl 23-46 - Лёд", "phase2.build")]
        for end, complete in ((20, False), (22, True), (23, True), (28, False)):
            with self.subTest(end=end):
                new = [stage(f"Lvl 1-{end} - Лёд", "new.build"), old[1]]
                result = diff(old, new)
                self.assertEqual(result["changed"], end != 23)
                self.assertEqual(result["complete"], complete)
                self.assertEqual(result["mapping"][old[0]["path"]], new[0]["path"])
                if end == 20:
                    self.assertIn("21–22", " ".join(result["risks"]))


if __name__ == "__main__":
    unittest.main()
