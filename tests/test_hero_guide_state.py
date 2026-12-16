"""A shared guide must not exchange choices between two characters or their sessions."""

import json
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QLabel
from test_guide_updates import write
from test_journey_session import LOGIN, level, node
from test_recommendation import sword

import gear
import guide_updates
from friends_trial import guide
from library import PrioritiesDialog, save_notes
from rehearsal import fixture, ring
from session import Session, import_pack
from visual_check import QSS, hidden, icon, settle, text_size

FIND = sword(66, 106).replace("Oak Edge", "Sun Crest")


class HeroGuideState(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Private guide settings"])
        assert isinstance(cls.app, QApplication)
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(QSS)
        cls.app.setWindowIcon(icon())
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plan, self.log = fixture(self.root)
        self.home = self.root / "home"
        self.clip = Mock()
        self.enterContext(patch("waystone.QApplication.clipboard", return_value=self.clip))
        self.enterContext(patch("tracking.discover_log", side_effect=AssertionError("real log")))
        self.enterContext(patch("guide_fetch.fetch", side_effect=AssertionError("network")))
        pack = write(
            self.root / "friend.zip",
            guide("Lvl 1-45 - Два клинка", "Первый этап"),
            guide("Lvl 46-65 - Два клинка", "Второй этап"),
        )
        self.shared = import_pack([pack], self.home / "guides")
        self.notes = save_notes(
            "Другой гайд", "1-40\nПроверь ману.\n41-60\nПроверь защиту.", self.home / "guides"
        )
        self.w = self.enterContext(hidden(self.home, self.plan, self.log))
        self.s = self.w.s
        self.w.resize(925, 635)
        self.w.pin_panel()
        self.w.change_guide(self.shared)
        settle()

    def emit(self, *events):
        with self.log.open("ab") as f:
            for event in events:
                f.write(f"2026/12/13 11:12:13 101 3ef23181 [INFO Client 7] {event}\n".encode())
        self.w.poll()
        settle()

    def press(self, card, save=False):
        self.clip.text.return_value = card
        reads = self.clip.text.call_count
        self.w.shortcut("save" if save else "inspect")
        settle()
        self.assertEqual(self.clip.text.call_count, reads + 1)

    @staticmethod
    def labels(surface):
        return "\n".join(q.text() for q in surface.findChildren(QLabel) if q.isVisible())

    def advice(self, expected):
        self.s.set_sheet({"str": 84, "dex": 42, "cold": 81, "weapon_set": 1})
        self.press(FIND)
        result = self.s.comparison()
        assert result is not None
        self.assertEqual(result["decision"]["action"], expected)
        for root in (self.w.overlay, self.w.view):
            self.assertIn(result["decision"]["title"], self.labels(root))

    def reopen(self):
        return Session(self.home, self.plan, self.log)

    def test_same_file_opposite_recommendations_survive_login_and_restart(self):
        self.assertTrue(self.s.set_priorities(["crit"]))
        self.press(sword(), True)
        self.advice("keep")
        self.emit(LOGIN, level(41, "Mira"))
        self.w.change_guide(self.shared)
        self.assertEqual(self.s.priorities, [])
        self.assertTrue(self.s.set_priorities(["pdps"]))
        self.press(sword(), True)
        self.advice("take")
        self.press(FIND, True)
        self.assertEqual(len(self.s.history), 1)
        self.emit(LOGIN, level(41, "Demo"))
        self.assertEqual(self.s.priorities, ["crit"])
        self.assertFalse(self.s.history)
        self.assertEqual(self.s.items["Weapon1"]["name"], "Oak Edge")
        self.assertTrue(self.s.stale)
        self.press(FIND)
        result = self.s.comparison()
        assert result is not None
        self.assertEqual(result["decision"]["action"], "wait")
        self.advice("keep")
        self.assertEqual(self.reopen().priorities, ["crit"])
        self.emit(LOGIN, level(41, "Mira"))
        self.assertEqual(self.reopen().priorities, ["pdps"])
        self.assertEqual(self.s.items["Weapon1"]["name"], "Sun Crest")
        self.assertEqual(len(self.s.history), 1)

    def test_switch_guide_and_restart_recovers_pin_and_manual_tree_node(self):
        stage = self.s.builds[0]["path"]
        self.w.change_stage(stage)
        self.w.goal("rage1")
        self.assertEqual(self.s.path_nodes, ["rage2", "rage1"])
        self.s.set_priorities(["crit"])
        self.w.change_guide(self.notes)
        self.assertFalse(self.s.fixed or self.s.player.get("goal") or self.s.priorities)
        self.s.set_priorities(["life", "cold"])
        again = self.reopen()
        again.select(group=self.shared)
        self.assertEqual(again.priorities, ["crit"])
        self.assertEqual(again.path_nodes, ["rage2", "rage1"])
        self.assertTrue(again.fixed and again.fixed["path"] == stage)
        again.select(goal="", fixed="")
        again.select(group=self.notes)
        self.assertEqual(again.priorities, ["life", "cold"])
        again.select(group=self.shared)
        self.assertFalse(again.fixed or again.player.get("goal"))

    def test_same_hero_same_guide_keeps_explicit_selection(self):
        self.w.change_stage(self.s.builds[1]["path"])
        self.w.goal("rage1")
        self.w.change_guide(self.shared)
        self.assertTrue(self.s.fixed)
        self.assertEqual(self.s.player.get("goal"), "rage1")

    def test_manual_goal_survives_pin_another_stage_auto_and_level_boundary(self):
        self.w.goal("rage1")
        for path in (self.s.builds[0]["path"], self.s.builds[1]["path"], ""):
            self.w.change_stage(path)
            self.assertEqual(self.s.player.get("goal"), "rage1")
            self.assertEqual(self.reopen().path_nodes, ["rage2", "rage1"])
        self.emit(level(46, "Demo"))
        self.assertEqual(self.s.path_nodes, ["rage2", "rage1"])
        self.assertEqual(self.reopen().player.get("goal"), "rage1")

    def test_removed_goal_after_guide_update_is_explained_and_does_not_revive(self):
        current = guide("Lvl 1-45 - Два клинка", "Первый этап") | {"link": "https://example.invalid/blades"}
        later = guide("Lvl 46-65 - Два клинка", "Второй этап") | {"link": current["link"]}
        key = import_pack([write(self.root / "original.zip", current, later)], self.home / "guides")
        self.w.rescan()
        self.w.change_guide(key)
        self.w.change_stage(self.s.builds[0]["path"])
        self.w.goal("rage1")
        self.assertEqual(self.s.player.get("goal"), "rage1")
        source = write(self.root / "new.zip", current | {"passives": ["rage2", "rage3"]}, later)
        changes = self.s.updates
        draft = guide_updates.check_source(
            changes.root,
            self.s.builds,
            changes.initial(key, self.s.builds),
            source=guide_updates.local_file(source),
        )
        changes.save(draft)
        self.w.guide_sync.apply_to_window(key, changes.action(key, "apply"))
        self.w.overlay.select(4)
        settle()
        self.assertFalse(self.s.player.get("goal"))
        self.assertFalse(self.reopen().player.get("goal"))
        for surface in (self.w, self.w.overlay):
            self.assertIn("Maximum Rage", self.labels(surface))
            self.assertIn("нет на этом этапе", self.labels(surface))
        self.w.change_stage(self.s.builds[1]["path"])
        self.assertFalse(self.s.player.get("goal"))
        self.assertNotIn("нет на этом этапе", self.labels(self.w))

    def test_unavailable_goal_is_cleared_with_the_stage_only_after_successful_save(self):
        self.w.goal("rage1")
        self.s.builds[1]["passives"] = ["rage2"]
        path = self.s.builds[1]["path"]
        with patch("session.save_json", side_effect=OSError("full disk")):
            self.w.change_stage(path)
        self.assertIsNone(self.s.fixed)
        self.assertEqual(self.s.player.get("goal"), "rage1")
        self.assertEqual(self.reopen().player.get("goal"), "rage1")
        self.w.change_stage(path)
        settle()
        self.assertFalse(self.s.player.get("goal"))
        self.assertIn("нет на этом этапе", self.labels(self.w))
        self.w.change_stage("")
        self.assertFalse(self.reopen().player.get("goal"))

    def test_missing_path_preserves_a_goal_but_a_taken_or_expired_node_does_not(self):
        self.w.goal("rage1")
        self.emit(node("rage2", refund=True), node("rage3", refund=True))
        self.assertIn("Цель сохранена", self.s.goal_notice)
        self.assertEqual(self.reopen().player.get("goal"), "rage1")
        self.emit(node("rage2"))
        self.assertEqual(self.s.path_nodes, ["rage2", "rage1"])
        self.assertFalse(self.s.goal_notice)
        self.emit(node("rage1"))
        self.assertIn("уже взят", self.s.goal_notice)
        self.assertFalse(self.reopen().player.get("goal"))
        self.emit(node("rage1", refund=True))
        self.w.goal("rage1")
        self.s.builds[0]["passives"] = ["rage2", {"id": "rage1", "level_interval": [23, 41]}]
        self.emit(level(42, "Demo"))
        self.assertIn("недоступен на уровне 42", self.s.goal_notice)
        self.assertFalse(self.reopen().player.get("goal"))

    def test_removed_target_does_not_reappear_on_return(self):
        self.w.goal("rage1")
        self.w.overlay.select(4)
        settle()
        self.assertNotIn("Maximum Rage  →  Maximum Rage", self.labels(self.w.overlay))
        self.w.change_guide(self.notes)
        self.s.groups[self.shared][0]["passives"] = ["rage2"]
        self.w.change_guide(self.shared)
        self.assertFalse(self.s.player.get("goal"))
        self.assertFalse(self.s.path_nodes)

    def test_preview_and_switch_ignore_a_removed_stage_and_its_goal(self):
        self.w.change_stage(self.s.builds[0]["path"])
        self.w.goal("rage1")
        self.s.set_priorities(["crit"])
        self.w.change_guide(self.notes)
        self.w.go(6)
        settle()
        preview = self.labels(self.w.view)
        self.assertIn("Закреплён этап", preview)
        self.assertIn("Цель — Maximum Rage", preview)
        self.assertIn("Приоритеты — Шанс крит. удара", preview)
        self.s.groups[self.shared] = self.s.groups[self.shared][1:]
        self.w.go(6)
        settle()
        self.assertNotIn("Закреплён этап", self.labels(self.w.view))
        self.assertNotIn("Цель — Maximum Rage", self.labels(self.w.view))
        self.w.change_guide(self.shared)
        self.assertFalse(self.s.fixed or self.s.player.get("goal"))
        self.assertTrue(self.s.stage_gap)
        self.assertEqual(self.s.priorities, ["crit"])

    def test_reset_preferences_does_not_clear_another_guide_or_character(self):
        self.s.set_priorities(["crit"])
        self.w.change_guide(self.notes)
        self.s.set_priorities(["life"])
        self.emit(LOGIN, level(41, "Mira"))
        self.w.change_guide(self.shared)
        self.s.set_priorities(["mana"])
        self.emit(LOGIN, level(41, "Demo"))
        self.w.change_guide(self.shared)
        self.assertEqual(self.s.priorities, ["crit"])
        self.s.set_priorities([])
        self.assertFalse(self.reopen().priorities)
        self.w.change_guide(self.notes)
        self.assertEqual(self.s.priorities, ["life"])
        self.emit(LOGIN, level(41, "Mira"))
        self.assertEqual(self.reopen().priorities, ["mana"])

    def test_switch_hero_does_not_transfer_filters_or_kit(self):
        self.w.filter_nodes(3)
        self.s.set_priorities(["pdps"])
        self.s.equip_many({"Ring1": gear.parse_item(ring("Jade Loop", 28))}, self.s.context, confirmed=True)
        self.emit(LOGIN, level(41, "Mira"), node("rage3"), node("rage2"))
        self.assertEqual(self.w.treefilter, 0)
        self.w.change_guide(self.shared)
        self.assertFalse(self.s.items or self.s.priorities or self.s.undo)
        self.s.equip_many({"Ring2": gear.parse_item(ring("Bronze Ring", 30))}, self.s.context, confirmed=True)
        self.w.undo_gear()
        self.assertFalse(self.s.items)
        self.emit(LOGIN, level(41, "Demo"))
        self.assertEqual(set(self.s.items), {"Ring1"})

    def test_legacy_preferences_remain_available_until_personal_change_or_reset(self):
        data = json.loads(self.s.path.read_text(encoding="utf8"))
        data["priorities"] = {self.shared: ["life", "mana", "life", "wrong"]}
        self.s.path.write_text(json.dumps(data), encoding="utf8")
        again = self.reopen()
        self.assertEqual(again.priorities, ["life", "mana"])
        again.set_priorities([])
        self.assertFalse(self.reopen().priorities)
        with self.log.open("ab") as f:
            for line in (LOGIN, level(41, "Mira")):
                f.write(f"2026/12/13 11:12:13 101 3ef23181 [INFO Client 7] {line}\n".encode())
        again.tick()
        again.select(group=self.shared)
        self.assertEqual(again.priorities, ["life", "mana"])
        again.set_priorities(["pdps"])
        self.assertEqual(self.reopen().data["priorities"], data["priorities"])

    def test_unconfirmed_and_recreated_hero_do_not_inherit_new_overrides(self):
        self.s.set_priorities(["crit"])
        self.emit(LOGIN)
        self.assertTrue(self.s.awaiting_hero)
        with self.assertRaises(ValueError):
            self.s.set_priorities(["mana"])
        self.emit(level(2, "Demo"))
        self.w.change_guide(self.shared)
        self.assertEqual(self.s.priorities, [])

    def test_prelogin_selection_is_adopted_once_without_inventory(self):
        log = self.root / "prelogin.txt"
        log.touch()
        home = self.root / "first"
        first = Session(home, self.plan, log)
        self.assertEqual(len(first.groups), 1)
        first.set_priorities(["crit"])
        first.examine(sword(), saving=True)
        first.equip()
        for name, wanted in (("Nina", ["crit"]), ("Oli", []), ("Nina", ["crit"])):
            with log.open("ab") as stream:
                for ev in (LOGIN, level(41, name)):
                    stream.write(f"2026/12/13 11:12:13 101 3ef23181 [INFO Client 7] {ev}\n".encode())
            first = Session(home, self.plan, log)
            self.assertEqual(first.priorities, wanted)
            self.assertFalse(first.items or first.checks or first.history)

    def test_failed_save_keeps_the_current_advice_and_position(self):
        self.s.set_priorities(["crit"])
        self.press(sword(), True)
        self.advice("keep")
        self.w.change_stage(self.s.builds[0]["path"])
        self.w.goal("rage1")
        previous = deepcopy(self.s.data)
        with patch("session.save_json", side_effect=OSError("full disk")):
            self.assertFalse(self.s.set_priorities(["pdps"]))
            self.assertEqual(self.s.priorities, ["crit"])
            self.assertEqual(self.s.data, previous)
            self.w.change_guide(self.notes)
            self.assertEqual(self.s.group, self.shared)
            self.assertEqual(self.s.data, previous)
            self.assertTrue(self.s.fixed)
        self.assertEqual(self.reopen().priorities, ["crit"])
        self.assertTrue(self.s.set_priorities(["pdps"]))
        self.advice("take")

    def test_preferences_cannot_follow_an_open_dialog_to_the_other_player(self):
        self.s.set_priorities(["crit"])
        self.emit(LOGIN, level(41, "Mira"))
        self.w.change_guide(self.shared)
        self.s.set_priorities(["pdps"])
        self.emit(LOGIN, level(41, "Demo"))

        def accept_after_login(dialog):
            dialog.replace(["lightning"])
            self.emit(LOGIN, level(41, "Mira"))
            return QDialog.DialogCode.Accepted

        with patch.object(PrioritiesDialog, "exec", accept_after_login):
            self.w.edit_priorities()
        self.assertEqual(self.s.priorities, ["pdps"])
        self.assertEqual(self.reopen().priorities, ["pdps"])
        self.emit(LOGIN, level(41, "Demo"))
        self.assertEqual(self.s.priorities, ["crit"])

    def test_identity_is_visible_on_the_panel_and_changes_with_the_character(self):
        for name in ("Demo", "Mira"):
            if name != "Demo":
                self.emit(LOGIN, level(41, name))
                self.w.change_guide(self.shared)
            for mode in range(5):
                self.w.overlay.select(mode)
                settle()
                self.assertIn(name, self.labels(self.w.overlay))
            dialog = PrioritiesDialog(self.w)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
            dialog.show()
            settle()
            self.assertIn(name, self.labels(dialog))
            self.emit(LOGIN)
            self.assertFalse(dialog.isVisible())
            self.assertNotIn("Приоритеты вещей", self.labels(self.w.overlay))
            dialog.deleteLater()

    def test_long_paths_keep_the_filename_and_expose_the_exact_path(self):
        stage = self.s.stage
        assert stage is not None
        name = self.root / ("К" * 110) / "Два  клинка.build"
        stage["path"] = str(name)
        self.w.go(5)
        settle()
        label = next(q for q in self.w.view.findChildren(QLabel) if q.accessibleName() == str(name))
        self.assertEqual(label.toolTip(), str(name))
        self.assertIn("…", label.text())
        self.assertTrue(label.text().endswith(name.name))
        self.assertIsNone(text_size(label, label.text()))
