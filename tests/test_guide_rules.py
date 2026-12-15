"""Compare one fixed pair through real guide revisions, restarts and rollbacks."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_guide_updates import write
from test_journey_session import LOGIN, level
from test_recommendation import sword

import guide_updates
import journey
from rehearsal import fixture
from session import Session, import_pack

FIND = sword(38, 77).replace("Oak Edge", "Sky Edge").replace("3-6, 10-21", "50-90, 30-50")


class GuideRules(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("tracking.discover_log", side_effect=AssertionError("game")))
        self.enterContext(patch("guide_fetch.fetch", side_effect=AssertionError("network")))
        self.planner, self.log = fixture(self.root)
        self.home = self.root / "home"
        self.log.write_text(self.log.read_text().replace("level 41", "level 52"))
        path = self.planner / "demo-2.build"
        self.row = json.loads(path.read_text()) | {"name": "Lvl 46-65 - Trinity Cyclone"}
        write(path, self.row)
        self.s = self.reopen()
        self.key = self.s.group
        self.s.examine(sword(), saving=True)
        self.s.equip()

    def reopen(self):
        return Session(self.home, self.planner, self.log)

    def update(self, **fields):
        s = self.s
        data = [
            self.row | fields if f.stem == "demo-2" else json.loads(f.read_text())
            for f in sorted(self.planner.glob("*.build"))
        ]
        path = write(self.root / "change.zip", *data)
        draft = guide_updates.check_source(
            s.updates.root,
            s.builds,
            s.updates.initial(s.group, s.builds),
            guide_updates.local_file(path),
            auto=True,
        )
        self.assertNotIn("candidate", draft)
        s.groups[s.group] = s.updates.save(draft)
        s.refresh()

    def undo(self):
        self.s.groups[self.key] = self.s.updates.action(self.key, "undo")
        self.s.refresh()

    def test_text_only_reuses_gear_rules_without_restoring_the_old_rotation(self):
        s = self.s
        prior = s.examine(FIND)
        self.assertEqual(prior["decision"]["action"], "keep")
        self.assertIn("-13,5%", prior["decision"]["why"])
        self.assertIn("+93,6%", prior["decision"]["why"])
        self.update(description="A new note")
        for session in (s, self.reopen()):
            self.assertEqual(session.description, "A new note")
            self.assertEqual(session.profile, "generic")
            self.assertFalse(any(skill["note"] for skill in session.skills))
            after = session.comparison() or session.examine(FIND)
            self.assertEqual(after["decision"], prior["decision"])
            self.assertEqual(after["rows"], prior["rows"])
            self.assertFalse(session.gear_change)
        self.undo()
        self.assertEqual(self.reopen().examine(FIND)["decision"], prior["decision"])

    def test_changed_gems_use_file_only_and_personal_order_survives_rollback(self):
        s = self.s
        s.set_priorities(["dps", "accuracy"])
        self.assertEqual(s.examine(FIND)["decision"]["action"], "take")
        self.update(skills=[{"id": "SkillGemCyclone", "support_skills": ["SupportGemRage"]}])
        self.assertEqual([x["name"] for x in s.skills], ["Cyclone"])
        self.assertNotIn("Ready Stance", str(s.tips))
        self.assertNotIn("Shroud", str(s.comparison("Weapon2")))
        for session in (s, self.reopen()):
            self.assertEqual(session.priorities, ["dps", "accuracy"])
            self.assertEqual(session.examine(FIND)["decision"]["action"], "take")
        self.undo()
        self.assertEqual(self.reopen().priorities, ["dps", "accuracy"])
        s.set_priorities([])
        self.assertEqual(s.examine(FIND)["decision"]["action"], "keep")

    def test_same_title_different_bounds_explain_fallback_and_invalidate_seen_pair(self):
        s = self.s
        title = journey.short_build(s.stage)
        s.examine(FIND)
        self.assertIsNotNone(s._viewed)
        self.update(name="Lvl 46-66 - Trinity Cyclone")
        self.assertEqual(journey.short_build(s.stage), title)
        self.assertIsNone(s._viewed)
        for session in (s, self.reopen()):
            self.assertEqual(session.examine(FIND)["decision"]["action"], "take")
            self.assertIn("Cyclone", session.gear_change)
            self.assertIn("46–66", session.gear_change)
        self.undo()
        self.assertEqual(s.examine(FIND)["decision"]["action"], "keep")
        self.assertIn("Cyclone", self.reopen().gear_change)

    def test_two_heroes_and_two_copies_do_not_share_choices_or_history(self):
        s = self.s
        other = import_pack([self.planner / "demo-2.build"], self.home / "guides")
        s.scan()
        s.select(group=self.key)
        s.set_priorities(["dps"])
        s.examine(FIND)
        self.assertTrue(s.vote(True))
        s.select(group=other)
        self.assertEqual((s.priorities, s.history), ([], []))
        s.select(group=self.key)

        def login(name):
            with self.log.open("a") as stream:
                for line in (LOGIN, level(52, name)):
                    stream.write(f"2026/12/13 10:00:00 1 1234 [INFO Client 7] {line}\n")
            self.assertTrue(s.tick())

        login("Mira")
        s.select(group=self.key)
        self.assertEqual((s.priorities, s.history), ([], []))
        s.set_priorities(["pdps"])
        self.update(description="New revision")
        self.assertEqual(self.reopen().priorities, ["pdps"])
        self.assertEqual(s.history, [])
        login("Demo")
        self.assertEqual((s.priorities, len(s.history)), (["dps"], 1))
        self.assertEqual(s.description, "New revision")
        s.select(group=other)
        self.assertEqual((s.priorities, s.history, s.description), ([], [], ""))
