"""Long guide titles and support changes on disposable profiles, without game input."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from test_guide_updates import write
from test_journey_session import LOGIN, level
from test_stage_transition import package, skill

import guide_updates as updates
import guides
from rehearsal import fixture
from session import Session, import_pack
from visual_check import QSS, hidden, settle, text_size

TITLE = "Штормовой призыватель — Искра и Архимаг • Кампания и первые карты"
AUTHOR = "ПутешественникПоВраэкласту"
SUPPORTS = ("ColdPenetration", "FasterCasting", "ArcaneTempo", "ControlledDestruction", "ConsideredCasting")
SWAP = "Cold Penetration → Lightning Penetration"


def build(links=SUPPORTS):
    names = ["Spark", "Arc", "Frostbolt", "IceNova", "ColdSnap", "IceSpear", "FrostBomb", "Fireball"]
    phases = [
        skill(name, 23, 39 if i == 4 else 46, *((p, 23, 46) for p in (links if i >= 5 else SUPPORTS)))
        for i, name in enumerate(names)
    ]
    return package("23-46", *phases) | {"name": "Lvl 23-46 - " + TITLE, "author": AUTHOR}


class ReadableGuide(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Guide reading"])
        assert isinstance(cls.app, QApplication)
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(QSS)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plan, self.log = fixture(self.root)
        self.home = self.root / "home"
        self.enterContext(patch("tracking.discover_log", side_effect=AssertionError("game log")))
        self.enterContext(patch("guide_fetch.fetch", side_effect=AssertionError("network")))
        self.key = import_pack([write(self.root / "source.build", build())], self.home / "guides")
        self.w = self.enterContext(hidden(self.home, self.plan, self.log))
        self.w.change_guide(self.key)
        self.s = self.w.s
        self.w.pin_panel()
        self.hud = self.w.overlay
        self.hud.select(1)
        settle()

    def labels(self, root):
        return [q for q in root.findChildren(QLabel) if q.isVisible()]

    def text(self, root):
        return "\n".join(q.text().replace("\u200b", "") for q in self.labels(root))

    def test_headings_use_rendered_width_at_all_sizes(self):
        self.w.resize(925, 635)
        for scale in ("large", "small", "normal"):
            for alt in (True, False):
                with self.subTest(scale=scale, alt=alt):
                    self.s.data.update(hud_scale=scale, alt=alt)
                    self.w.go(0)
                    settle()
                    for label in self.labels(self.w.head) + self.labels(self.hud):
                        self.assertIsNone(text_size(label, label.text()), label.text())
                    for root, name in ((self.hud, TITLE), (self.w.head, TITLE), (self.w.head, AUTHOR)):
                        heading = next(q for q in self.labels(root) if q.accessibleName() == name)
                        self.assertTrue(heading.text().endswith("…"))
                        self.assertEqual(heading.toolTip(), name)
                    for button in self.hud.findChildren(QPushButton):
                        if button.isVisible():
                            self.assertIsNone(text_size(button, button.text()))

    def test_resize_can_restore_full_title_without_reopening(self):
        def heading():
            return next(q for q in self.labels(self.w.head) if q.objectName() == "brand")

        self.w.resize(925, 635)
        settle()
        compact = heading().text()
        self.w.resize(1890, 865)
        settle()
        self.assertEqual(heading().text(), TITLE)
        self.w.resize(925, 635)
        settle()
        self.assertEqual(heading().text(), compact)
        self.assertIsNone(text_size(heading(), compact))
        self.w.change_guide(guides.SOURCE)
        settle()
        self.assertEqual(heading().text(), "Trinity Cyclone")

    def mark_active(self):
        for row in self.s.skills:
            if row["active"]:
                self.assertTrue(self.s.mark(guides.gem_key(row), True))

    def apply(self, links=("LightningPenetration", *SUPPORTS[1:]), auto=True):
        initial = self.s.updates.initial(self.key, self.s.builds)
        path = write(self.root / "new.build", build(links))
        draft = updates.check_source(
            self.s.updates.root, self.s.builds, initial, source=updates.local_file(path), auto=auto
        )
        self.w.guide_sync.apply_to_window(self.key, self.s.updates.save(draft))
        self.w.go(2)
        self.hud.select(1)
        settle()

    def test_four_common_supports_do_not_obscure_the_one_replaced(self):
        self.mark_active()
        old = dict(self.s.checks)
        self.apply()
        self.assertEqual(self.text(self.hud).count(SWAP), 3)
        self.assertNotIn("Considered Casting", self.text(self.hud))
        self.assertIn(SWAP, self.text(self.w.view))
        self.assertIn("Considered Casting", self.text(self.w.view))
        self.assertEqual(self.s.checks, old)
        restored = Session(self.home, self.plan, self.log)
        self.assertEqual(restored.skills[5]["support_change"], self.s.skills[5]["support_change"])
        self.mark_active()
        self.hud.refresh()
        settle()
        self.assertNotIn(SWAP, self.text(self.hud))
        self.assertIn("7 / 7", self.text(self.hud))

    def test_unconfirmed_links_and_other_heroes_keep_the_full_list(self):
        self.apply()
        self.assertNotIn(SWAP, self.text(self.hud))
        self.assertIn("Considered Casting", self.text(self.hud))
        with self.log.open("ab") as stream:
            for event in (LOGIN, level(41, "Mira")):
                stream.write(f"2026/12/13 12:00:00 101 3ef23181 [INFO Client 7] {event}\n".encode())
        self.w.poll()
        self.w.change_guide(self.key)
        self.assertFalse(any(row.get("support_change") for row in self.s.skills))

    def test_pending_update_and_rollback_do_not_claim_an_applied_change(self):
        self.mark_active()
        self.apply(auto=False)
        self.assertNotIn(SWAP, self.text(self.hud))
        self.assertIn("7 / 7", self.text(self.hud))
        self.w.guide_sync.apply_to_window(self.key, self.s.updates.action(self.key, "apply"))
        settle()
        self.assertIn(SWAP, self.text(self.hud))
        self.w.guide_sync.apply_to_window(self.key, self.s.updates.action(self.key, "undo"))
        settle()
        self.assertNotIn(SWAP, self.text(self.hud))
        self.assertIn("7 / 7", self.text(self.hud))

    def test_added_support_does_not_imply_a_replacement(self):
        self.mark_active()
        self.apply((*SUPPORTS, "LightningPenetration"))
        self.assertIn("Добавлено   ·   Lightning Penetration", self.text(self.hud))
        self.assertNotIn(SWAP, self.text(self.hud))

    def test_dropped_support_and_complex_edits(self):
        self.mark_active()
        self.apply(SUPPORTS[1:])
        self.assertIn("Убрано   ·   Cold Penetration", self.text(self.hud))
        self.assertNotIn(SWAP, self.text(self.hud))
        self.mark_active()
        self.apply(("LightningPenetration", "ColdPenetration", *SUPPORTS[3:]))
        self.assertFalse(any(row.get("support_change") for row in self.s.skills))
        self.assertIn("Lightning Penetration", self.text(self.hud))
        self.assertIn("Considered Casting", self.text(self.hud))

    def test_no_guesses_for_ambiguous_skills_reordering_or_wrong_level(self):
        def stage(links):
            return guides.parse_build(build(links), self.root / "same.build")

        previous = stage(SUPPORTS)
        self.mark_active()
        updated = stage(("LightningPenetration", *SUPPORTS[1:]))
        variants = [
            (previous, updated, 0),
            (previous | {"end": 40}, updated, 41),
            (previous, stage(tuple(reversed(SUPPORTS))), 41),
            (previous | {"skills": previous["skills"] * 2}, updated, 41),
            (previous, updated | {"skills": updated["skills"] * 2}, 41),
        ]
        for old, new, hero_level in variants:
            rows = guides.advice(new, hero_level)["skills"]
            guides.describe_support_changes(rows, old, hero_level, self.s.checks)
            self.assertFalse(any(row.get("support_change") for row in rows))
