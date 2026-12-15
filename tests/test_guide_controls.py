"""User controls in an isolated Windows window, never on the player's desktop or network."""

import json
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from threading import Event
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from test_guide_rules import FIND
from test_journey_session import LOGIN, level
from test_recommendation import sword

import guide_fetch
from guide_diff import revision
from guide_update_view import UpdateDialog
from library import PrioritiesDialog
from rehearsal import fixture, ring
from session import import_pack
from visual_check import hidden, settle

ADDRESS = "https://raw.githubusercontent.com/Example/guide/main/export.build"


class UpdateControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Waystone QA"])
        assert isinstance(cls.app, QApplication)
        cls.app.setQuitOnLastWindowClosed(False)
        cls.app.setStyle("Fusion")

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.planner, self.log = fixture(self.home)
        self.fetch = self.enterContext(
            patch.object(guide_fetch, "fetch", side_effect=AssertionError("network"))
        )
        self.clip = self.enterContext(
            patch("waystone.QApplication.clipboard", side_effect=AssertionError("clipboard"))
        )
        self.w = self.enterContext(hidden(self.home, self.planner, self.log))
        self.s = self.w.s
        self.source = [json.loads(p.read_text(encoding="utf8")) for p in sorted(self.planner.glob("*.build"))]
        self.w.resize(925, 635)
        self.w.pin_panel()
        self.w.go(6)
        settle()
        self.control = self.w.guide_sync
        self.key = self.s.group
        self.dialog = UpdateDialog(self.w)
        self.control.dialog = self.dialog
        self.dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.dialog.show()
        settle()

    def tearDown(self):
        self.dialog.reject()
        self.dialog.deleteLater()
        self.control.dialog = None
        self.clip.assert_not_called()

    def wait_done(self):
        end = time.monotonic() + 4
        while self.control.queue is not None and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertIsNone(self.control.queue)
        settle()

    def save(self, name, size=5):
        p = self.home / name
        with zipfile.ZipFile(p, "w") as z:
            for i, entry in enumerate(self.source[:size]):
                z.writestr(f"stage{i}.build", json.dumps(entry))
        return p

    def select_file(self):
        path = self.save("Popular.zip")
        with patch("guide_update_view.QFileDialog.getOpenFileName", return_value=(str(path), "")):
            self.dialog.file.click()
            self.wait_done()

    def test_updates_passthrough_and_downgrade_guard(self):
        self.assertIn(
            "Обновления", [b.text() for b in self.w.view.findChildren(QPushButton) if b.isVisible()]
        )
        self.select_file()
        self.s.set_priorities(["life"])
        self.s.mark("quest3.12", True)
        self.w.inspect(ring("Worn", 30), True)
        self.w.inspect(ring("Found", 55))
        before = self.w.overlay.message
        self.source[1]["skills"][0]["support_skills"].append("Metadata/Items/Gems/SupportGemFastForward")
        self.save("Popular (1).zip")
        self.control.next_check.clear()
        self.control.background()
        self.wait_done()
        self.assertEqual(self.s.group, self.key)
        self.assertEqual(self.s.priorities, ["life"])
        self.assertEqual(self.s.items["Ring1"]["name"], "Worn")
        self.assertTrue(self.s.checks["quest3.12"])
        self.assertEqual(self.w.overlay.message, before)
        self.assertIn("Charged Slash + Compressed Duration I", self.dialog.changes.toPlainText())
        self.assertIn("(1).zip", self.dialog.current.text())
        self.assertEqual(self.s.profile, "generic")
        self.assertNotIn("Wake of Destruction", self.s.tip)
        self.save("Popular (2).zip", 2)
        self.dialog.now.click()
        self.wait_done()
        self.assertTrue(self.dialog.allow.isVisible())
        self.assertFalse(self.dialog.install.isEnabled())
        self.dialog.install.click()
        self.assertEqual(len(self.s.builds), 5)
        self.dialog.allow.click()
        self.dialog.install.click()
        self.assertEqual(len(self.s.builds), 2)
        self.dialog.rollback.click()
        self.assertEqual(len(self.s.builds), 5)
        self.assertTrue(self.s.updates.states[self.key]["paused"])
        self.dialog.forget.click()
        self.assertNotIn("source", self.s.updates.states[self.key])
        self.assertFalse(self.dialog.now.isVisible())

    def test_only_life_is_visible_before_saving_and_never_replaces_manual_order(self):
        self.source[1]["inventory_slots"][1]["additional_text"] += "\n1. Life\n2. Life on Kill"
        self.select_file()
        self.assertEqual(self.s.gear_profile, "cyclone")
        self.assertEqual(self.s.priorities, [])
        dialog = PrioritiesDialog(self.w)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.suggestion, ["life"])
        self.assertTrue(any("только здоровье" in q.text() for q in dialog.findChildren(QLabel)))
        self.assertIn("Cyclone", dialog.summary.text())
        dialog.suggest_button.click()
        self.assertEqual(dialog.chosen, ["life"])
        self.assertIn("Здоровье", dialog.summary.text())
        self.assertEqual(self.s.priorities, [])
        dialog.replace(["dps", "crit"])
        dialog.suggest_button.click()
        dialog.suggest_button.click()
        self.assertEqual(dialog.chosen, ["dps", "crit", "life"])
        dialog.reject()
        self.assertEqual(self.s.priorities, [])
        self.s.set_priorities(["pdps"])

        def add_life(form):
            form.suggest_button.click()
            return True

        with patch.object(PrioritiesDialog, "exec", add_life):
            self.w.edit_priorities()
        self.assertEqual(self.s.priorities, ["pdps", "life"])
        self.dialog.rollback.click()
        self.assertEqual(self.s.priorities, ["pdps", "life"])

    def test_preview_and_applied_rules_match_open_comparison_and_rollback(self):
        self.w.inspect(sword(), True)
        self.w.inspect(FIND)
        self.assertEqual(self.s.comparison()["decision"]["action"], "keep")
        version = revision(self.s.builds)
        self.source[1]["name"] = "Lvl 23-45 - Trinity Cyclone"
        self.dialog.auto.setChecked(False)
        self.select_file()
        self.assertIn(version, self.dialog.changes.toPlainText())
        self.assertIn("23–45", self.dialog.changes.toPlainText())
        self.assertFalse(self.s.gear_change)
        self.assertEqual(self.s.comparison()["decision"]["action"], "keep")
        self.dialog.install.click()
        settle()
        self.assertIn("23–45", self.s.gear_change)
        self.assertIn(revision(self.s.builds), self.dialog.changes.toPlainText())
        self.assertIn(version, self.dialog.changes.toPlainText())
        self.assertEqual(self.s.comparison()["decision"]["action"], "take")
        for widget in (self.w, self.w.overlay):
            self.assertTrue(
                any(self.s.gear_change in q.text() and q.isVisible() for q in widget.findChildren(QLabel))
            )
        self.dialog.rollback.click()
        self.assertEqual(revision(self.s.builds), version)
        self.assertEqual(self.s.comparison()["decision"]["action"], "keep")

    def test_library_counts_each_copy_independently_including_limited_votes(self):
        self.s.examine(sword(), saving=True)
        self.s.equip()
        for damage in (40, 41, 42):
            self.s.examine(sword(damage, 80) + "\n10% increased Attack Speed while on Full Life")
            self.assertTrue(self.s.vote(True))
        version = revision(self.s.builds)
        imported = import_pack([self.save("same.zip")], self.home / "guides")
        self.s.scan()
        self.s.select(group=imported)
        self.w.go(6)
        settle()
        labels = [q.text() for q in self.w.view.findChildren(QLabel) if q.isVisible()]
        self.assertTrue(any("Импорт" in text and version in text for text in labels))
        self.assertTrue(any("Папка игры" in text and version in text for text in labels))
        self.assertTrue(any("нет решений" in text for text in labels))
        self.assertTrue(
            any("Вручную 3" in text and "Неполных пар 3" in text and "0 из 3" in text for text in labels)
        )
        self.assertFalse(self.s.history)
        self.s.select(group=self.key)
        self.assertEqual(len(self.s.history), 3)

    def test_remote_once_then_checks_on_schedule(self):
        self.fetch.side_effect = None
        self.fetch.return_value = {
            "status": "changed",
            "filename": "export.build",
            "data": json.dumps(self.source[1]).encode(),
            "validators": {"etag": '"v1"'},
        }
        self.dialog.url.setText(ADDRESS)
        self.dialog.link.click()
        self.wait_done()
        self.assertEqual(self.fetch.call_count, 1)
        self.control.background()
        self.assertEqual(self.fetch.call_count, 1)
        self.dialog.auto.click()
        self.source[1]["passives"].append("rage7")
        self.fetch.return_value = {
            "status": "changed",
            "filename": "export.build",
            "data": json.dumps(self.source[1]).encode(),
            "validators": {"etag": '"v2"'},
        }
        self.control.next_check.clear()
        with patch("guide_update_view.time.time", return_value=time.time() + 22000):
            self.control.background()
            self.wait_done()
        self.assertEqual(self.fetch.call_args.args[1], {"etag": '"v1"'})
        self.assertTrue(self.dialog.install.isEnabled())
        self.assertFalse(self.dialog.allow.isVisible())
        self.assertNotIn("rage7", self.s.targets)
        self.dialog.install.click()
        self.assertIn("rage7", self.s.targets)
        self.dialog.pause.click()
        self.control.next_check.clear()
        self.control.background()
        self.assertEqual(self.fetch.call_count, 2)
        self.dialog.rollback.click()
        self.assertNotIn("rage7", self.s.targets)
        self.assertEqual(self.s.profile, "cyclone")

    def test_change_hero_in_flight_discards_result(self):
        go = Event()

        def delayed(*_):
            go.wait(2)
            return {
                "status": "changed",
                "data": json.dumps(self.source[1]).encode(),
                "filename": "export.build",
                "validators": {},
            }

        self.fetch.side_effect = delayed
        self.dialog.url.setText(ADDRESS)
        self.dialog.link.click()
        with self.log.open("ab") as stream:
            for body in (LOGIN, level(40, "Other")):
                stream.write(f"2026/12/13 10:00:00 1 1234 [INFO Client 7] {body}\n".encode())
        self.w.poll()
        go.set()
        self.wait_done()
        self.assertFalse(self.s.updates.states)
        self.assertFalse(self.dialog.isVisible())

    def test_unknown_link_and_bad_source_do_not_change_active_guide(self):
        self.dialog.url.setText("https://mobalytics.gg/poe-2/builds/example")
        self.dialog.link.click()
        self.fetch.assert_not_called()
        self.assertTrue(self.dialog.alert.text())
        self.assertFalse(self.s.updates.states)
        self.assertEqual(self.s.group, self.key)
        self.dialog.planner.click()
        self.wait_done()
        self.assertEqual(len(self.s.builds), 5)
        self.assertTrue(self.dialog.now.isEnabled())
        self.dialog.pause.click()
        self.assertTrue(self.s.updates.states[self.key]["paused"])
        self.dialog.pause.click()
        self.assertFalse(self.s.updates.states[self.key]["paused"])
