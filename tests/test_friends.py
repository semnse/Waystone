"""Separate heroes, independent guides and explicit imports. No real profiles or clipboard."""

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QUrl

import journey as j
from friends_trial import guide
from library import save_notes, split_notes
from session import Session, import_pack
from waystone import Window


class IndependentGuides(unittest.TestCase):
    def setUp(self):
        case = tempfile.TemporaryDirectory()
        self.addCleanup(case.cleanup)
        self.folder = Path(case.name)
        self.home = self.folder / "Чистый профиль"
        self.planner = self.folder / "BuildPlanner"
        self.planner.mkdir()
        self.log = self.folder / "Client.txt"
        self.log.touch()
        self.guard = patch(
            "tracking.discover_log", side_effect=AssertionError("Do not touch the installed game")
        )
        self.guard.start()
        self.addCleanup(self.guard.stop)

    def open_session(self):
        return Session(self.home, self.planner, self.log)

    def append(self, *events):
        with self.log.open("ab") as stream:
            for message in events:
                stream.write(f"2026/12/13 11:12:13 001 31 [INFO Client 45] {message}\r\n".encode())

    def test_different_builds_require_choice_and_keep_independent_stats(self):
        for idx, title in enumerate(["Огонь", "Лёд"]):
            (self.planner / f"{idx}.build").write_text(
                json.dumps(guide(title, title + " активен")), encoding="utf8"
            )
        s = self.open_session()
        self.assertEqual(len(s.groups), 2)
        self.assertIsNone(s.stage)
        first, second = s.groups
        s.select(group=first)
        s.set_priorities(["mana", "cold", "mana", "not_a_stat"])
        self.assertEqual(s.priorities, ["mana", "cold"])
        self.append(": Nina (Sorceress) is now level 15")
        s.tick()
        self.assertEqual(s.group, first)
        self.assertNotIn("next_guide", s.data)
        self.assertEqual(s.priorities, ["mana", "cold"])
        s.select(group=second)
        self.assertEqual(s.priorities, [])
        s.set_priorities(["life"])
        self.append("Connected to test.login.pathofexile2.com in 10ms.", ": Maja (Ranger) is now level 2")
        s.tick()
        self.assertEqual(s.group, "")
        self.assertIsNone(s.stage)
        s.select(group=first)
        self.append("Connected to test.login.pathofexile2.com in 10ms.", ": Nina (Sorceress) is now level 16")
        restarted = self.open_session()
        self.assertEqual(restarted.group, second)
        self.assertEqual(restarted.priorities, ["life"])
        self.assertEqual(restarted.data["players"]["maja"]["group"], first)

    def test_no_guide_fallback_after_selected_file_disappears(self):
        orig = self.planner / "1.build"
        orig.write_text(json.dumps(guide("Chosen", "One")), encoding="utf8")
        s = self.open_session()
        s.select(group=s.group)
        orig.rename(self.folder / "archived.build")
        (self.planner / "2.build").write_text(json.dumps(guide("Unrelated", "Two")), encoding="utf8")
        s.scan()
        s.refresh()
        self.assertTrue(s.missing_group)
        self.assertIsNone(s.stage)
        self.assertNotIn("Two", s.tip)

    def test_notes_reject_link_range_errors_and_read_as_an_ordinary_guide(self):
        for value in (
            "",
            "https://example.org/build",
            "1–30\nA\n29–60\nB",
            "12–8\nA",
            "1-10\n11-20\nText",
            "0–20\nText",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                split_notes(value)
        self.assertEqual(split_notes("Урон 4–12. Дальше кольцо."), [(1, 100, "Урон 4–12. Дальше кольцо.")])
        grp = save_notes(
            "Чужая сборка", "1–20\nПроверить щит.\n\n21–65\nУлучшить броню.", self.home / "guides"
        )
        self.append(": Hero (Warrior) is now level 20")
        s = self.open_session()
        self.assertEqual(s.group, grp)
        self.assertEqual(len(s.builds), 2)
        self.assertIn("щит", s.tip)
        self.assertFalse(s.targets)
        self.assertFalse(s.skills)
        self.append(": Hero (Warrior) is now level 21")
        s.tick()
        self.assertIn("броню", s.tip)
        self.assertIn("броню", s.description)
        self.assertEqual(list(self.planner.iterdir()), [])

    def test_archive_two_authors_separate_and_no_cyclone_tips(self):
        archive = self.folder / "heroes.zip"
        with zipfile.ZipFile(archive, "w") as z:
            for i, author in enumerate(("Alice", "Ivan")):
                data = guide("1–50 | Молния", "Совет от " + author)
                data.update(author=author, link="https://example.org/guide")
                z.writestr(f"guides/hero-{i}.build", json.dumps(data))
        key = import_pack([archive], self.home / "guides")
        self.append(": Archer (Ranger) is now level 30", ": You have entered Trial of the Sekhemas.")
        s = self.open_session()
        self.assertIsNone(s.stage)
        self.assertEqual(len(s.groups), 2)
        self.assertIn(key, s.groups)
        for g in s.groups:
            s.select(group=g)
            self.assertEqual(s.profile, "generic")
            self.assertNotIn("Master at Arms", str(s.quest))
            self.assertNotIn("Wake of Destruction", str(j.loot(s)))
            self.assertNotIn("Cyclone", s.tip)
            self.assertEqual(len(s.builds), 1)
        self.assertIn("Master at Arms", str(j.tasks(2, "cyclone")))
        self.assertNotIn("Master at Arms", str(j.tasks(2, "generic")))

    def test_drag_accepts_only_local_builds_and_zips(self):
        mime = Mock()
        mime.urls.return_value = [
            QUrl.fromLocalFile(str(self.folder / "Гайд.zip")),
            QUrl.fromLocalFile(str(self.folder / "1.BUILD")),
        ]
        self.assertEqual(len(Window.dropped_paths(mime)), 2)
        for item in (
            QUrl("https://example.org/1.build"),
            QUrl("file://server/guide.zip"),
            QUrl.fromLocalFile(str(self.folder / "a.exe")),
        ):
            mime.urls.return_value = [item]
            self.assertFalse(Window.dropped_paths(mime))
