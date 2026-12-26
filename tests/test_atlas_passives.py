"""Stable IDs, English labels, access gates and per-hero notes on the core Atlas only."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton
from test_fitting import demo
from test_route_progress import area
from test_tracking import LOGIN, level, skill

import atlas_guide
import atlas_passives as tree
import pob_sync
import wardrobe_import
from session import Session
from visual_check import QSS, fixture, hidden, settle


class AtlasOrder(unittest.TestCase):
    def test_after_mountain_plan_has_all_twenty_and_never_assumes_gate(self):
        from atlas_ids import CLIENT_IDS

        self.assertEqual(len(CLIENT_IDS), 75)
        self.assertEqual(set(CLIENT_IDS.values()), set(tree.BY_ID))
        checks = {tree.BY_ID[i].key: True for i in [39795, 23851, 52081, 59620, 56321]}
        checks["atlas_explore"] = True
        self.assertNotEqual(tree.recommend(checks).summary, "Civil Turmoil")
        checks["atlas_gate.monolith"] = True
        advice = tree.recommend(checks)
        self.assertEqual([n.skill for n in advice.upcoming(20)], list(tree.EXPLORATION))
        self.assertEqual(len(advice.marked), 5)
        self.assertEqual(len({n.skill for n in advice.order}), 75)
        self.assertIn("Every second", advice.upcoming(20)[10].pick)

    def test_english_names_and_every_parent_comes_first(self):
        for plan in (tree.CYCLONE, tree.GENERAL):
            self.assertEqual(len(plan), 75)
            self.assertEqual(len({t.name for t in plan}), 75)
            self.assertEqual(sum(bool(t.pick) for t in plan), 30)
            self.assertEqual(sum(bool(t.requirement) for t in plan), 48)
            used = {0}
            for t in plan:
                self.assertNotIn(t.skill, used)
                self.assertIn(t.parent, used)
                self.assertTrue(t.via and t.why)
                self.assertNotRegex(t.name + t.pick, "[А-Яа-я]")
                used.add(t.skill)
        self.assertEqual({t.key for t in tree.CYCLONE}, {t.key for t in tree.GENERAL})
        for step in atlas_guide.STEPS.values():
            self.assertNotRegex(step.title, "[А-Яа-я]")
        self.assertIn("Eons of Domination", str(atlas_guide.TIPS))

    def test_cyclone_takes_two_spokes_then_defers_the_rare_modifiers(self):
        nodes = tree.CYCLONE[:7]
        self.assertEqual(
            [t.name for t in nodes],
            [
                "Scattered Relics",
                "Seasonal Blessing",
                "Eons of Contamination",
                "Fellow Outcasts",
                "Dressed in Fineries",
                "Eons of Domination",
                "Mountain Adept",
            ],
        )
        self.assertEqual([t.parent for t in nodes], [0, 43159, 56321, 0, 1963, 8064, 23851])
        checks = {n.key: True for n in nodes}
        checks.update({"atlas.gateway": True, "atlas.monolith": True})
        pending = tree.recommend(checks, True)
        self.assertEqual(pending.waiting, tree.BY_ID[59620])
        self.assertEqual(pending.summary, "Divined Blessing")
        checks["atlas_gate.gateway"] = True
        unlocked = tree.recommend(checks, True)
        self.assertEqual(unlocked.summary, "Adaptive Biology")
        self.assertIn("70+", tree.BY_ID[59620].requirement)
        self.assertEqual(tree.BY_ID[52474].pick, "Magic Pack Size")
        self.assertEqual(tree.BY_ID[36527].pick, "Shrines")
        self.assertIn("75+", tree.BY_ID[58273].requirement)

    def test_no_milestones_fabricated_or_transferred(self):
        for checks, expected, blocked in (
            ({"atlas.west": True}, "west", "east"),
            ({"atlas_gate.east": True}, "chamber", "west"),
            ({"atlas.ash": True}, "monolith", "patriarch"),
            ({"atlas.cradle": True}, "matriarch", "patriarch"),
            ({"atlas.spark": True}, "patriarch", "matriarch"),
        ):
            before = checks.copy()
            advice = tree.recommend(checks, True)
            self.assertIn(expected, advice.gates)
            self.assertNotIn(blocked, advice.gates)
            self.assertIn("gateway", advice.gates)
            self.assertFalse(advice.marked)
            self.assertEqual(checks, before)
        self.assertEqual(tree.unlocked({"atlas.divinity": True}), set(tree.GATES))
        self.assertFalse(tree.unlocked({"atlas_node.59620": True, "atlas.monolith": True}))

    def test_each_route_terminates_under_every_access_combination(self):
        gates = list(tree.MILESTONES)
        for mask in range(1 << len(gates)):
            for cyclone in (True, False):
                checks = {"atlas_gate." + k: True for i, k in enumerate(gates) if mask & (1 << i)}
                for _ in range(76):
                    result = tree.recommend(checks, cyclone)
                    node = result.next_node
                    if node is None:
                        self.assertTrue(result.waiting or len(result.marked) == 75)
                        break
                    self.assertNotIn(node.skill, result.marked)
                    self.assertTrue(not node.parent or node.parent in result.marked)
                    self.assertTrue(not node.gate or node.gate in result.gates)
                    checks[node.key] = True
                else:
                    self.fail("Loop in Atlas allocation")
                if mask == (1 << len(gates)) - 1:
                    self.assertEqual(len(result.marked), 75)
                    self.assertIn("Все узлы", result.summary)

    def test_only_a_current_build_or_active_guide_personalises_the_order(self):
        s = SimpleNamespace(
            awaiting_hero=False,
            checks={"atlas_node.43159": True},
            build_model={"set": 1},
            items={"Weapon1": {"kind": "sword2"}},
            focus_skill="Cyclone",
            model_changes=dict,
        )
        self.assertEqual(tree.for_session(s).summary, "Seasonal Blessing")
        self.assertIn("Two Hand Sword", tree.for_session(s).source)
        s.model_changes = lambda: None
        self.assertEqual(tree.for_session(s).title, "Общий маршрут")
        s.build_model = None
        self.assertEqual(tree.for_session(s).title, "Cyclone")
        s.focus_skill = "Arc"
        self.assertEqual(tree.for_session(s).summary, "Treasured Caches")
        s.awaiting_hero = True
        self.assertFalse(tree.for_session(s).marked)


class AtlasWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Atlas priorities QA"])
        assert isinstance(cls.app, QApplication)
        cls.app.setQuitOnLastWindowClosed(False)
        cls.app.setStyleSheet(QSS)

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.planner, self.log = fixture(self.home)
        with self.log.open("ab") as log:
            log.write(level(number=41) + area("MapUniqueInitialTower", "Precursor Tower"))
        self.enterContext(patch("waystone.QApplication.clipboard", side_effect=AssertionError("clipboard")))
        self.w = self.enterContext(hidden(self.home, self.planner, self.log))
        self.w.resize(925, 635)
        self.s = self.w.s
        preview = wardrobe_import.preview(demo(), include_model=True, include_mod_lines=True)
        self.s.equip_many(preview["items"], self.s.context)
        self.s.attach_build(preview["model"], 1)
        pob_sync.enable(self.s)
        self.w.pin_panel()
        self.w.overlay.select(0)
        self.w.go(4)
        settle()

    def tap(self, title):
        next(b for b in self.w.view.findChildren(QPushButton) if b.isVisible() and b.text() == title).click()
        settle()

    def toggle(self, key):
        check = self.w.view.findChild(QCheckBox, key)
        assert check is not None
        check.click()
        settle()

    def test_profile_selection_restart_undo_and_other_hero(self):
        self.assertEqual(self.s.focus_skill, "Cyclone")
        self.tap("Atlas Passive Tree")
        self.assertEqual(self.w.act_choice, -2)
        self.assertTrue(
            any("PoB2" in q.text() and "Cyclone" in q.text() for q in self.w.view.findChildren(QLabel))
        )
        prior = self.s.qkey, dict(self.s.known), self.s.last_task
        self.tap("Уже взял")
        self.assertEqual(self.s.checks, {"atlas_node.43159": True})
        self.assertEqual(prior, (self.s.qkey, self.s.known, self.s.last_task))
        again = Session(self.home, self.planner, self.log)
        self.assertEqual(tree.for_session(again).summary, "Seasonal Blessing")
        self.toggle("atlas_node.43159")
        self.assertFalse(self.s.checks)
        self.tap("Доступ")
        self.toggle("atlas_gate.gateway")
        self.assertEqual(self.s.qkey, "atlas.beacon")
        self.assertEqual(self.s.checks, {"atlas_gate.gateway": True})
        self.tap("К маршруту")
        self.assertEqual(self.w.act_choice, -1)
        with self.log.open("ab") as log:
            log.write(LOGIN + level("Other", 2) + area("G1_1", "Clearfell"))
        self.w.poll()
        self.assertFalse(self.s.checks)
        self.assertFalse(tree.for_session(self.s).gates)

    def test_review_log_rejects_stale_snapshot_then_saves_only_selected(self):
        with self.log.open("ab") as f:
            f.write(skill("YellowBiomeMultichoice4", "Mountain Mastery"))
        self.w.poll()
        self.w.open_atlas_tree()
        self.w.atlas_from_log()
        dialog = self.w.atlas_log_dialog
        assert dialog is not None
        self.assertIn(39795, dialog.boxes)
        with self.log.open("ab") as f:
            f.write(skill("RedCityNotable1", "Civil Turmoil"))
        dialog.apply()
        self.assertFalse(self.s.checks)
        dialog.reject()
        self.w.atlas_from_log()
        dialog = self.w.atlas_log_dialog
        assert dialog is not None
        dialog.choose(False)
        self.assertFalse(dialog.save_btn.isEnabled())
        dialog.choose(True)
        dialog.boxes[39067].setChecked(False)
        dialog.route.setChecked(True)
        dialog.gate.setChecked(True)
        with patch.object(self.s, "save", return_value=False):
            dialog.apply()
        self.assertFalse(self.s.checks)
        dialog.apply()
        settle()
        self.assertEqual(tree.for_session(self.s).summary, "Civil Turmoil")
        self.assertEqual(Session(self.home, self.planner, self.log).checks, self.s.checks)
        self.assertNotIn("RedCityNotable1", self.s.known)
        with self.log.open("ab") as f:
            f.write(skill("YellowBiomeMultichoice4", "Mountain Mastery", True))
        self.w.poll()
        self.w.atlas_from_log()
        dialog = self.w.atlas_log_dialog
        assert dialog is not None
        self.assertFalse(dialog.boxes[39795].isChecked())
        dialog.boxes[39795].setChecked(True)
        dialog.apply()
        self.assertNotIn("atlas_node.39795", self.s.checks)
        self.assertTrue(self.s.checks["atlas_node.39067"])

    def test_all_pages_are_reachable_and_no_writes_on_preview(self):
        with patch.object(self.w, "restore_window", side_effect=self.w.go):
            next(
                b
                for b in self.w.overlay.findChildren(QPushButton)
                if b.isVisible() and b.text() == "Atlas Passive Tree"
            ).click()
        rows = set()
        for idx in range(5):
            self.w.atlas_tree_page(idx)
            settle()
            group = {c.objectName() for c in self.w.view.findChildren(QCheckBox) if c.isVisible()}
            self.assertEqual(len(group), 15)
            self.assertFalse(group & rows)
            rows.update(group)
        self.assertEqual(rows, {t.key for t in tree.CYCLONE})
        self.assertFalse(self.s.checks)
