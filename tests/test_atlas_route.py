"""The post-campaign route is independent from both the passive tree and campaign marks."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton
from test_route_progress import area
from test_tracking import LOGIN, level, scene

import atlas_guide
import itinerary
from session import Session
from tracking import Tracker
from visual_check import QSS, fixture, hidden, settle


class AtlasRoute(unittest.TestCase):
    def test_hideout_before_maps_and_campaign_revisits(self):
        start = {"zone": "Shoreline Hideout", "area_id": "HideoutShoreline", "level": 85}
        self.assertFalse(itinerary.plan(start, {}).atlas)
        self.assertTrue(itinerary.plan(start, {"quest6.8": True}).atlas)
        for name in ("The Ziggurat Refuge", "Убежище в зиккурате"):
            self.assertEqual(itinerary.plan({"zone": name}, {}).key, "quest6.8")
            self.assertEqual(itinerary.plan({"zone": name, "area_ids": ["MapPit"]}, {}).key, "atlas.map")
        campaign = {"zone": "Кингсмарш", "area_id": "G4_town", "area_ids": ["MapPit"]}
        self.assertEqual(itinerary.plan(campaign, {"atlas.ash": True}).act, 4)
        self.assertFalse(itinerary.plan({"zone": "Unknown", "level": 91}, {}).atlas)

    def test_id_survives_scene_overlay_replay_and_hero_change(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "Client.txt"
            log.write_bytes(
                level(number=72)
                + area("MapUniqueInitialTower", "Precursor Tower")
                + scene("Atlas")
                + scene("(null)")
                + scene("Precursor Tower")
            )
            tracker = Tracker(log)
            snap = tracker.poll()
            self.assertEqual((snap["area_id"], snap["area_level"]), ("MapUniqueInitialTower", 65))
            self.assertNotIn("Atlas", snap["visited"])
            with log.open("ab") as out:
                out.write(area("HideoutShoreline", "Shoreline Hideout"))
            self.assertEqual(tracker.poll(), Tracker(log).poll())
            snap = tracker.poll()
            p = itinerary.plan(snap, {})
            self.assertTrue(p.atlas)
            self.assertEqual(p.key, "atlas.beacon")
            self.assertIn("Precursor Beacon", p.short)
            self.assertIn("Ancient Gateway", p.go)
            self.assertEqual(itinerary.plan(snap, {"atlas.beacon": True}).key, "atlas.gateway")
            with log.open("ab") as out:
                out.write(LOGIN + level("Other", 3) + area("HideoutShoreline", "Shoreline Hideout"))
            self.assertFalse(itinerary.plan(tracker.poll(), {}).atlas)

    def test_all_stages_and_two_orders_for_both_pairs(self):
        snap = {"zone": "Pit", "area_id": "MapPit"}
        p = itinerary.plan(snap, {})
        self.assertIn("зачтена", p.short)
        for first, second in (("west", "east"), ("east", "west")):
            for a, b in (("spark", "cradle"), ("cradle", "spark")):
                checks = {}
                for name in ("map", "beacon", "gateway", "monolith", first, second, "ash", a, b, "divinity"):
                    key = "atlas." + name
                    item = atlas_guide.STEPS[key]
                    zone = item.areas[-1] if item.areas else "Pit"
                    original = checks.copy()
                    stage = itinerary.plan({**snap, "zone": zone}, checks)
                    self.assertEqual(checks, original)
                    self.assertEqual(stage.key, key)
                    self.assertTrue(stage.short and stage.go and stage.progress)
                    if name == second:
                        self.assertIn("Burning Monolith", stage.go)
                    if name == b:
                        self.assertIn("Precursor Reactor", stage.go)
                    checks[key] = True
                end = itinerary.plan(snap, checks)
                self.assertTrue(end.atlas and end.go)
                self.assertFalse(end.key or end.row)

    def test_advanced_start_does_not_invent_claims(self):
        for title in ("Башня Предтеч", "Precursor Tower"):
            checks = {}
            self.assertEqual(itinerary.plan({"zone": title}, checks).key, "atlas.beacon")
            self.assertFalse(checks)
        flags = {"atlas.east": True}
        plan = itinerary.plan({"zone": "Canal Hideout"}, flags)
        self.assertEqual(plan.key, "atlas.west")
        self.assertEqual(flags, {"atlas.east": True})
        plan = itinerary.plan({"zone": "Древние ворота"}, {"atlas.ash": True})
        self.assertEqual(plan.key, "atlas.spark")
        self.assertTrue(itinerary.plan({"zone": "Лес", "area_id": "Conquerors_Prison_Endgame"}, {}).atlas)


class RouteWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Atlas route QA"])
        assert isinstance(cls.app, QApplication)
        cls.app.setQuitOnLastWindowClosed(False)
        cls.app.setStyleSheet(QSS)

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.planner, self.log = fixture(self.home)
        self.enterContext(patch("waystone.QApplication.clipboard", side_effect=AssertionError("clipboard")))
        self.win = self.enterContext(hidden(self.home, self.planner, self.log))
        self.win.resize(925, 635)
        self.win.pin_panel()
        self.win.overlay.select(0)
        self.win.go(4)

    def visit(self, *events):
        with self.log.open("ab") as log:
            log.writelines(events)
        self.win.poll()
        settle()

    def tap(self, label):
        controls = [
            b
            for b in self.win.overlay.findChildren(QPushButton)
            if b.isVisible() and label in (b.text(), b.accessibleName())
        ]
        self.assertEqual(len(controls), 1)
        controls[0].click()
        settle()

    def test_port_focus_survives_every_filter_and_check_is_reversible(self):
        self.visit(
            *(
                scene(z, pid=7)
                for z in (
                    "Поющие пещеры",
                    "Shrike Island",
                    "Вулканические лабиринты",
                    "Solitary Confinement",
                    "Kingsmarch",
                )
            )
        )
        for choice in (
            "route",
            "The Runeseeker",
            "Tribal Medicine",
            "important",
            "league",
            "todo",
            "zone",
            "optional",
            "rewards",
            "all",
        ):
            self.win.filter_tasks(choice)
            settle()
            labels = [q.text() for q in self.win.view.findChildren(QLabel) if q.isVisible()]
            self.assertIn("ТЕКУЩИЙ ШАГ", labels)
            self.assertTrue(any(self.win.s.nav.go in label for label in labels[:8]))
            self.assertIn(self.win.s.nav.progress, labels)
        self.tap("Готово · quest4.43")
        self.assertEqual(self.win.s.qkey, "quest4.27")
        self.assertIn("4/4", self.win.s.nav.progress)
        self.assertEqual(self.win.s.checks, {"quest4.43": True})
        self.assertFalse(
            any(b.isVisible() and b.text() == "Отметить шаг" for b in self.win.view.findChildren(QPushButton))
        )
        self.win.filter_tasks("The Runeseeker")
        self.win.set_act(3)
        settle()
        self.assertEqual(len(self.win.view.findChildren(QCheckBox)), len(itinerary.tasks(3)))
        self.assertEqual(Session(self.home, self.planner, self.log).qkey, "quest4.27")
        self.tap("Отмена")
        self.assertEqual(self.win.s.qkey, "quest4.43")
        self.assertFalse(self.win.s.checks)

    def test_manual_atlas_auto_hud_undo_restart_and_new_character(self):
        self.win.set_act(-1)
        settle()
        self.assertTrue(self.win.view.findChild(QCheckBox, "atlas.beacon"))
        self.assertFalse(self.win.s.nav.atlas)
        for size in ((925, 635), (1150, 865)):
            self.win.resize(*size)
            settle()
            labels = {
                label.text(): label for label in self.win.view.findChildren(QLabel) if label.isVisible()
            }
            for heading, advice in atlas_guide.TIPS:
                self.assertLess(labels[heading].geometry().right(), labels[advice].geometry().left())
        self.win.set_act(0)
        self.visit(
            level(number=72),
            area("MapUniqueInitialTower", "Башня Предтеч"),
            area("HideoutShoreline", "Shoreline Hideout"),
        )
        self.assertEqual(self.win.s.qkey, "atlas.beacon")
        self.assertTrue(self.win.view.findChild(QCheckBox, "atlas.beacon"))
        self.tap("Готово · atlas.beacon")
        self.assertEqual(self.win.s.qkey, "atlas.gateway")
        self.assertEqual(Session(self.home, self.planner, self.log).checks, {"atlas.beacon": True})
        self.tap("Отмена")
        self.assertFalse(Session(self.home, self.planner, self.log).checks)
        flag = self.win.view.findChild(QCheckBox, "atlas.ash")
        assert flag is not None
        flag.click()
        settle()
        self.assertEqual(self.win.s.qkey, "atlas.spark")
        self.visit(LOGIN, level("Other", 3), area("G1_1", "Clearfell"))
        self.assertFalse(self.win.s.nav.atlas or self.win.s.checks)
        self.assertFalse(self.win.view.findChild(QCheckBox, "atlas.beacon"))
