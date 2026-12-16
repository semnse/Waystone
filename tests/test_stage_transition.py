"""Guide boundaries, real next-stage previews and local updates on a disposable hero."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QLabel,
    QPlainTextEdit,
    QPushButton,
)
from test_guide_updates import write
from test_journey_session import LOGIN, level

import guide_updates as updates
import guides
import journey
from library import save_notes
from session import Session, import_pack
from visual_check import hidden, settle

BASE = "Metadata/Items/Gems/SkillGem"
SUPPORT = "Metadata/Items/Gems/SupportGem"


def skill(name, start, end, *links):
    return {
        "id": BASE + name,
        "level_interval": [start, end],
        "support_skills": [{"id": SUPPORT + n, "level_interval": [a, b]} for n, a, b in links],
    }


def package(span, *skills):
    return {
        "name": f"Lvl {span} - Frozen Road",
        "link": "https://example.invalid/demo",
        "author": "Test author",
        "skills": list(skills),
        "passives": ["root"],
        "inventory_slots": [{"inventory_id": "Boots1", "additional_text": "Movement Speed"}],
    }


def fixtures():
    return [
        package("1-23", skill("Spark", 1, 23), skill("IceNova", 23, 23)),
        package(
            "23-46",
            skill("Arc", 33, 46),
            skill("FrostBomb", 36, 46),
            skill("IceNova", 23, 46, ("ColdPenetration", 23, 33), ("FasterCasting", 25, 46)),
            skill("Frostbolt", 23, 46),
            skill("IceSpear", 40, 46),
        ),
        package("50-65", BASE + "GlacialCascade"),
    ]


class StageSelection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Guide stage QA"])
        assert isinstance(cls.app, QApplication)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.root / "profile"
        self.planner = self.root / "planner"
        self.planner.mkdir()
        self.log = self.root / "Client.txt"
        self.enterContext(patch("tracking.discover_log", side_effect=AssertionError("game")))
        self.enterContext(patch("waystone.QApplication.clipboard", side_effect=AssertionError("clipboard")))
        self.enterContext(patch("guide_fetch.fetch", side_effect=AssertionError("network")))
        self.emit(level(22, "Ava"))
        self.bundle = write(self.root / "First.zip", *fixtures())
        self.guide = import_pack([self.bundle], self.home / "guides")
        self.notes = save_notes(
            "Советы лучницы",
            "1-20\nУсиль ледяную стрелу.\n21-65\nПоставь вторую поддержку.\nПроверь ману.",
            self.home / "guides",
        )
        self.w = self.enterContext(hidden(self.home, self.planner, self.log))
        self.w.resize(925, 635)
        self.w.pin_panel()
        self.w.change_guide(self.guide)
        self.s = self.w.s
        self.s.set_priorities(["cold", "life"])

    def emit(self, *lines):
        with self.log.open("ab") as stream:
            for line in lines:
                stream.write(f"2026/12/13 11:12:13 001 31 [INFO Client 45] {line}\n".encode())
        if hasattr(self, "w"):
            self.w.poll()
            settle()

    def panel(self, mode=1):
        self.w.overlay.select(mode)
        settle()
        return "\n".join(q.text() for q in self.w.overlay.findChildren(QLabel) if q.isVisible())

    def button(self, name):
        buttons = [b for b in self.w.overlay.findChildren(QPushButton) if b.isVisible()]
        found = [b for b in buttons if name in (b.text(), b.accessibleName())]
        self.assertEqual(len(found), 1, name)
        return found[0]

    def checks(self):
        return {
            q.accessibleName(): q.isChecked() for q in self.w.view.findChildren(QCheckBox) if q.isVisible()
        }

    def test_future_arc_is_read_only_and_needs_a_real_check_at_33(self):
        self.emit(level(23, "Ava"))
        self.w.go(2)
        self.assertIn("0 / 2", self.panel())
        labels = [q.text() for q in self.w.view.findChildren(QLabel) if q.isVisible()]
        self.assertIn("Arc", labels)
        self.assertTrue(any("Предпросмотр" in line for line in labels))
        self.assertEqual(self.checks(), {"Ice Nova": False, "Frostbolt": False})
        arc = next(x for x in self.s.skills if x["name"] == "Arc")
        saved = self.s.path.read_bytes()
        self.assertFalse(self.s.mark(guides.gem_key(arc), True))
        self.assertEqual(self.s.path.read_bytes(), saved)
        self.emit(level(33, "Ava"))
        self.assertIn("0 / 3", self.panel())
        self.assertFalse(self.checks()["Arc"])
        again = Session(self.home, self.planner, self.log)
        self.assertFalse(guides.link_progress(again.skills, again.checks)[1])
        self.button("Проверено · Arc").click()
        settle()
        self.assertTrue(self.checks()["Arc"])
        self.assertIn("1 / 3", self.panel())
        again = Session(self.home, self.planner, self.log)
        self.assertEqual([x["name"] for x in guides.link_progress(again.skills, again.checks)[1]], ["Arc"])
        self.button("Отмена · Arc").click()
        settle()
        self.assertFalse(self.checks()["Arc"])
        self.assertFalse(Session(self.home, self.planner, self.log).checks)

    def test_details_and_check_on_one_two_and_three_active_links(self):
        for n, count, first in ((22, 1, "Spark"), (23, 2, "Ice Nova"), (33, 3, "Arc")):
            with self.subTest(level=n):
                self.emit(level(n, "Ava"))
                self.w.go(0)
                self.assertIn(f"0 / {count}", self.panel())
                with patch.object(self.w, "restore_window", side_effect=self.w.go) as restore:
                    self.button(f"Проверено · {first}").click()
                    settle()
                    restore.assert_not_called()
                    self.assertEqual(self.w.page, 0)
                    self.button(f"Отмена · {first}").click()
                    settle()
                    self.button("К связке").click()
                    settle()
                self.assertEqual(self.w.page, 2)
                self.assertEqual(len(self.checks()), count)
                self.assertFalse(any(self.checks().values()))
                check = next(c for c in self.w.view.findChildren(QCheckBox) if c.accessibleName() == first)
                self.assertTrue(0 <= check.mapTo(self.w.view.viewport(), QPoint()).y() < self.w.view.height())
                check.click()
                settle()
                self.button(f"Отмена · {first}").click()
                settle()
                self.assertFalse(self.checks()[first])

    def test_level_support_change_and_live_login_do_not_credit_other_links(self):
        self.emit(level(23, "Ava"))
        self.w.go(2)
        self.panel()
        for name in ("Ice Nova", "Frostbolt"):
            self.button("Проверено · " + name).click()
            settle()
        self.assertIn("2 / 2", self.panel())
        self.emit(level(25, "Ava"))
        self.assertIn("1 / 2", self.panel())
        self.assertEqual(self.checks(), {"Ice Nova": False, "Frostbolt": True})
        stale = self.button("Проверено · Ice Nova")
        with self.log.open("ab") as stream:
            for event in (LOGIN, level(25, "Ira")):
                stream.write(f"2026/12/13 11:12:13 001 31 [INFO Client 45] {event}\n".encode())
        stale.click()
        settle()
        self.assertEqual(self.s.snap["name"], "Ira")
        self.w.change_guide(self.guide)
        self.assertIn("0 / 2", self.panel())
        self.emit(LOGIN, level(25, "Ava"))
        self.assertIn("1 / 2", self.panel())

    def test_pinning_a_future_stage_does_not_unlock_an_unbounded_skill(self):
        self.w.change_stage(self.s.builds[2]["path"])
        self.w.go(2)
        self.assertIn("с ур. 50", self.panel())
        self.assertFalse(self.checks())
        self.assertFalse(self.s.mark(guides.gem_key(self.s.skills[0]), True))
        self.assertTrue(self.button("Предпросмотр").isEnabled())
        self.emit(level(50, "Ava"))
        self.assertEqual(self.checks(), {"Glacial Cascade": False})

    def test_failed_panel_write_does_not_change_the_checkbox_or_saved_progress(self):
        self.w.go(2)
        self.panel()
        self.button("Проверено · Spark").click()
        settle()
        saved = self.s.path.read_bytes()
        with patch("session.save_json", side_effect=OSError("full disk")):
            self.button("Отмена · Spark").click()
            settle()
        self.assertEqual(self.checks(), {"Spark": True})
        self.assertEqual(self.s.path.read_bytes(), saved)
        self.assertTrue(self.s.warning)
        self.assertIn("1 / 1", self.panel())

    def test_long_list_keeps_undo_on_the_same_page_and_opens_that_pages_details(self):
        self.emit(level(41, "Ava"))
        self.w.go(2)
        self.panel()
        self.button("Следующие связки").click()
        settle()
        with patch.object(self.w, "restore_window", side_effect=self.w.go):
            self.button("К связке").click()
            settle()
        target = next(q for q in self.w.view.findChildren(QCheckBox) if q.accessibleName() == "Frostbolt")
        self.assertTrue(0 <= target.mapTo(self.w.view.viewport(), QPoint()).y() < self.w.view.height())
        self.button("Проверено · Ice Spear").click()
        settle()
        self.assertTrue(self.checks()["Ice Spear"])
        self.button("Отмена · Ice Spear").click()
        settle()
        self.assertFalse(self.checks()["Ice Spear"])
        self.button("Предыдущие связки").click()
        settle()
        self.assertTrue(self.button("Проверено · Arc").isEnabled())

    def test_prediction_matches_first_level_and_does_not_invent_early_supports(self):
        self.preview = ""
        s = self.s
        tip = journey.upcoming(s)
        self.assertIn("Ice Nova", tip)
        self.assertIn("Frostbolt", tip)
        self.assertNotIn("Arc", tip)
        self.assertNotIn("Ice Spear", tip)
        self.assertIn("23", tip)

        def show(dialog):
            dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
            dialog.show()
            settle()
            field = dialog.findChild(QPlainTextEdit)
            assert field
            self.preview = field.toPlainText()
            dialog.reject()
            dialog.deleteLater()
            return 0

        self.w.go(0)
        with patch.object(QDialog, "exec", show):
            next(b for b in self.w.view.findChildren(QPushButton) if b.text() == "Посмотреть этап").click()
        first, later = self.preview.split("Позже на этапе")
        self.assertIn("Cold Penetration", first)
        self.assertNotIn("Faster Casting", first)
        self.assertNotIn("Ice Spear", first)
        self.assertIn("25", later)
        self.assertIn("Faster Casting", later)
        self.assertIn("Ice Spear", later)
        self.assertIn("40", later)
        self.assertEqual(s.level, 22)
        self.assertFalse(s.fixed)
        self.emit(level(23, "Ava"))
        actual = self.panel()
        self.assertIn("Ice Nova", actual)
        self.assertIn("Cold Penetration", actual)
        self.assertNotIn("Faster Casting", actual)
        self.assertNotIn("Arc", actual)
        self.emit(level(25, "Ava"))
        self.assertIn("Faster Casting", self.panel())

    def test_no_unbounded_skill_or_item_during_gap_or_after_last_stage(self):
        self.emit(level(48, "Ava"))
        hint = self.panel()
        self.assertIn("48", hint)
        self.assertIn("50", hint)
        self.assertFalse(self.s.targets or self.s.skills or self.s.planned)
        self.assertIn("50", journey.upcoming(self.s))
        self.emit(level(50, "Ava"))
        self.assertIn("Glacial Cascade", self.panel())
        self.assertTrue(self.s.targets and self.s.planned)
        self.emit(level(70, "Ava"))
        for mode in (0, 1, 3, 4):
            label = self.panel(mode)
            self.assertIn("65", label)
            self.assertNotIn("Glacial Cascade", label)
        self.assertFalse(self.s.targets or self.s.skills or self.s.planned)
        self.assertEqual(journey.upcoming(self.s), "")

    def test_pin_survives_level_change_and_intentional_return_to_auto(self):
        self.w.change_stage(self.s.builds[1]["path"])
        self.emit(level(50, "Ava"))
        self.assertIn("Закреплён", self.panel())
        self.assertTrue(self.s.fixed)
        self.assertEqual(journey.upcoming(self.s), "")
        btn = next(
            b
            for b in self.w.overlay.findChildren(QPushButton)
            if b.isVisible() and b.accessibleName() == "Вернуть автовыбор этапа"
        )
        btn.click()
        settle()
        self.assertIsNone(self.s.fixed)
        self.assertIn("Glacial Cascade", self.panel())
        self.assertEqual(self.s.priorities, ["cold", "life"])

    def test_foreign_update_then_return_from_text_guide(self):
        s = self.s
        self.emit(level(23, "Ava"))
        before = s.updates.initial(self.guide, s.builds)
        current = fixtures()
        current[1]["skills"][2]["support_skills"][0]["id"] = SUPPORT + "ColdInfusion"
        nxt = write(self.root / "Patch.zip", *current)
        draft = updates.check_source(
            s.updates.root, s.builds, before, source=updates.local_file(nxt), auto=True
        )
        s.updates.save(draft)
        s.scan()
        s.refresh()
        changed = self.panel()
        self.assertNotIn("Cold Penetration", changed)
        self.assertIn("Ice Nova", changed)
        self.emit(LOGIN, level(21, "Ira"))
        self.w.change_guide(self.notes)
        s.set_priorities(["mana"])
        for mode in (0, 1):
            text = self.panel(mode)
            self.assertIn("Поставь вторую поддержку", text)
            self.assertNotIn("Добавь гайд", text)
            self.assertNotIn("Ice Nova", text)
        self.emit(LOGIN, level(24, "Ava"))
        self.assertEqual(self.panel(), changed)
        self.assertEqual(s.priorities, ["cold", "life"])
        again = Session(self.home, self.planner, self.log)
        self.assertEqual(again.stage, s.stage)
        self.assertEqual(again.skills, s.skills)
        self.assertEqual(again.group, self.guide)

    def test_auto_preview_uses_real_transitions_in_overlaps_and_after_a_hole(self):
        rows = [
            guides.parse_build(package(span, BASE + name), self.root / f"{name}.build")
            for span, name in [
                ("25-30", "Arc"),
                ("10-60", "Spark"),
                ("70-90", "IceNova"),
                ("70-75", "Frostbolt"),
            ]
        ]
        self.assertIsNone(guides.next_stage(rows, 0))
        for level0, threshold, expected in ((5, 10, 1), (24, 25, 0), (27, 31, 1), (60, 70, 2), (64, 70, 2)):
            transition = guides.next_stage(rows, level0)
            assert transition
            self.assertEqual(transition, (threshold, rows[expected]))
            self.assertIs(guides.choose_stage(rows, threshold), rows[expected])
        self.assertIsNone(guides.next_stage(rows, 90))

    def test_later_stage_supersedes_the_old_support_schedule(self):
        wide = guides.parse_build(
            package("10-60", skill("Spark", 10, 60, ("ColdPenetration", 20, 23), ("FasterCasting", 27, 50))),
            self.root / "wide.build",
        )
        narrow = guides.parse_build(package("25-30", BASE + "Frostbolt"), self.root / "narrow.build")
        stages = [wide, narrow]
        preview = guides.stage_preview(wide, 10, guides.next_stage(stages, 10))
        self.assertIn("Cold Penetration", preview)
        self.assertNotIn("Faster Casting", preview)
        again = guides.stage_preview(wide, 31, guides.next_stage(stages, 31))
        self.assertIn("Faster Casting", again)
        self.assertNotIn("Cold Penetration", again)

    def test_only_a_support_changes_on_the_boundary(self):
        data = fixtures()
        data[1]["skills"] = [skill("Spark", 23, 46, ("ColdPenetration", 23, 30), ("FasterCasting", 28, 46))]
        stages = [guides.parse_build(row, self.root / f"set-{i}.build") for i, row in enumerate(data)]
        self.s.groups[self.guide] = stages
        self.s.refresh()
        self.assertIsNone(self.s.next_level)
        text = journey.upcoming(self.s)
        self.assertIn("Spark", text)
        self.assertIn("Cold Penetration", text)
        self.assertNotIn("Faster Casting", text)
