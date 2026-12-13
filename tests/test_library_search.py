"""Find guides without changing hero settings or losing focus to an old login."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton
from test_guide_updates import write
from test_journey_session import LOGIN, level

from friends_trial import guide
from library import save_notes
from session import Session, import_pack
from visual_check import QSS, SIZES, fixture, hidden, icon, settle, text_size

LONG = "InfernalistMinionRagingSpiritsSkeletonArsonistLevelingGuide"


class GuideLibrary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Library QA"])
        assert isinstance(cls.app, QApplication)
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(QSS)
        cls.app.setWindowIcon(icon())
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plan, self.log = fixture(root)
        self.home = root / "home"
        self.enterContext(patch("waystone.QApplication.clipboard", side_effect=AssertionError("clipboard")))
        self.enterContext(patch("tracking.discover_log", side_effect=AssertionError("game log")))
        self.enterContext(patch("guide_fetch.fetch", side_effect=AssertionError("network")))
        self.keys = []
        for i, name in enumerate(
            ("Стрела молнии", "Кольцо льда", "Записки", "Ледяная стрела", "Вихрь", LONG)
        ):
            with patch("session.uuid.uuid4", return_value=UUID(int=50 + i)):
                if i == 2:
                    key = save_notes(name, "1-45\nПроверь ману.", self.home / "guides")
                else:
                    phases = [
                        guide(f"Lvl {a}-{b} - {name}", "Подсказка")
                        | {
                            "author": "Алёна" if i % 2 else "Guide Maker",
                            "link": f"https://example.invalid/guide-{i}",
                        }
                        for a, b in ((1, 23), (23, 46), (46, 65))
                    ]
                    key = import_pack([write(root / f"guide{i}.zip", *phases)], self.home / "guides")
                self.keys.append(key)
        self.w = self.enterContext(hidden(self.home, self.plan, self.log))
        self.s = self.w.s
        self.w.resize(925, 635)
        self.w.change_guide(self.keys[-1])
        self.s.set_priorities(["mana", "cold"])
        assert self.s.stage is not None
        self.w.change_stage(self.s.stage["path"])
        self.w.goal("rage1")
        self.w.go(6)
        settle()

    def emit(self, *events):
        with self.log.open("ab") as f:
            for event in events:
                f.write(f"2026/12/13 11:12:13 101 3ef23181 [INFO Client 7] {event}\n".encode())
        self.w.poll()
        settle()

    def search(self):
        box = self.w.view.findChild(QLineEdit, "guideSearch")
        assert box is not None
        return box

    def visible(self, widget):
        v = self.w.view.viewport()
        return widget.isVisible() and v.rect().adjusted(-1, -1, 1, 1).contains(
            QRect(widget.mapTo(v, QPoint()), widget.size())
        )

    def labels(self):
        return [q.text() for q in self.w.view.findChildren(QLabel) if self.visible(q)]

    def buttons(self, text):
        return [q for q in self.w.view.findChildren(QPushButton) if self.visible(q) and q.text() == text]

    def test_current_guide_actions_appear_first_at_both_sizes(self):
        for size in SIZES:
            self.w.resize(*size)
            self.w.go(6)
            settle()
            self.assertIn("Выбран", self.labels())
            self.assertEqual(len(self.buttons("Обновления")), 1)
            self.assertEqual(len(self.buttons("Приоритеты вещей")), 1)
            title = next(q for q in self.w.view.findChildren(QLabel) if q.isVisible() and q.toolTip() == LONG)
            self.assertTrue(self.visible(title))
            self.assertIsNone(text_size(title, title.text()))
            self.assertEqual(title.accessibleName(), LONG)
            if size[0] == 925:
                self.assertTrue(title.text().endswith("…"))
            self.assertTrue(any("Импорт 7" in line for line in self.labels()))

    def test_filter_matches_all_words_in_title_or_author_without_saving(self):
        before = self.s.path.read_bytes()
        self.search().setText("  алЕна   ЛЬДА  ")
        settle()
        self.assertIn("Кольцо льда", self.labels())
        self.assertIn("Найдено   1 из 7", self.labels())
        self.assertNotIn("Стрела молнии", self.labels())
        self.assertNotIn("Выбран", self.labels())
        self.assertEqual(self.s.path.read_bytes(), before)
        self.assertEqual(self.s.group, self.keys[-1])
        self.assertEqual(self.s.priorities, ["mana", "cold"])
        self.assertTrue(self.s.fixed and self.s.path_nodes[-1] == "rage1")
        self.assertEqual(len(self.buttons("Выбрать")), 1)
        self.buttons("Выбрать")[0].click()
        settle()
        self.assertEqual(self.s.group, self.keys[1])
        self.assertEqual(Session(self.home, self.plan, self.log).group, self.keys[1])
        self.w.go(6)
        settle()
        self.assertFalse(self.search().text())
        self.assertIn("Кольцо льда", self.labels())
        self.assertIn("Выбран", self.labels())

    def test_search_uses_unabridged_name_and_can_show_notes(self):
        for term, button in (("levelingguide", "Открыть"), ("мои заметки", "Выбрать")):
            self.search().setText(term)
            settle()
            self.assertEqual(len(self.buttons(button)), 1)
            self.assertIn("Найдено   1 из 7", self.labels())

    def test_author_number_does_not_match_digits_inside_a_level_range(self):
        for number, key in enumerate(self.keys, 1):
            for part in self.s.groups[key]:
                part["author"] = f"Автор {number}"
        self.w.go(6)
        for number in (1, 6):
            self.search().setText(f"23 – 46 автор {number}")
            settle()
            self.assertIn("Найдено   1 из 7", self.labels())
            self.assertTrue(any(f"Автор {number}" in label for label in self.labels()))
        self.assertEqual(self.s.group, self.keys[-1])

    def test_missing_range_is_not_reassembled_from_two_different_stages(self):
        parts = self.s.groups[self.keys[1]]
        self.s.groups[self.keys[1]] = [parts[0], parts[-1]]
        self.w.go(6)
        self.search().setText("льда 23—46")
        settle()
        self.assertIn("Найдено   0 из 7", self.labels())
        self.search().setText("льда 46-65")
        settle()
        self.assertIn("Найдено   1 из 7", self.labels())
        self.assertIn("Кольцо льда", self.labels())

    def test_no_match_has_a_way_back_to_active_card(self):
        self.search().setText("несуществующий архив")
        settle()
        self.assertIn("Найдено   0 из 7", self.labels())
        self.assertFalse(self.buttons("Выбрать"))
        self.buttons("Показать все")[0].click()
        settle()
        self.assertFalse(self.search().text())
        self.assertIn("Выбран", self.labels())
        self.assertEqual(self.s.group, self.keys[-1])

    def test_refresh_restores_the_query_and_selection_only_in_same_context(self):
        self.search().setText("Кольцо льда")
        self.search().setSelection(0, 6)
        self.emit(level(42, "Demo"))
        self.assertEqual(self.search().text(), "Кольцо льда")
        self.assertEqual(self.search().selectedText(), "Кольцо")
        self.assertIn("Найдено   1 из 7", self.labels())
        self.w.rescan()
        settle()
        self.assertEqual(self.search().text(), "Кольцо льда")
        self.emit(LOGIN)
        self.assertFalse(self.search().text())
        self.assertFalse(any(b.isEnabled() for b in self.buttons("Выбрать")))
        self.emit(level(42, "Mira"))
        self.assertFalse(self.s.group)
        self.assertFalse(self.search().text())
        self.assertIn("Выбор для Mira", self.labels())

    def test_new_login_resets_scrolled_page_even_if_old_restore_is_queued(self):
        self.emit(LOGIN, level(41, "Mira"))
        self.w.change_guide(self.keys[0])
        self.w.go(6)
        settle()
        for name, expected in (("Demo", self.keys[-1]), ("Mira", self.keys[0])):
            bar = self.w.view.verticalScrollBar()
            bar.setValue(bar.maximum())
            self.assertGreater(bar.value(), 0)
            self.w.refresh_screen()
            self.emit(LOGIN, level(41, name))
            self.assertEqual(self.s.group, expected)
            self.assertEqual(bar.value(), 0)
            self.assertIn("Выбран", self.labels())
            self.assertEqual(len(self.buttons("Обновления")), 1)

    def test_filter_does_not_suppress_new_import(self):
        self.search().setText("Нет такого")
        file = write(self.home / "test.build", guide("Ещё один гайд", "Другой этап"))
        self.assertTrue(self.w.load_paths([file]))
        self.w.go(6)
        settle()
        self.assertFalse(self.search().text())
        self.assertIn("Ещё один гайд", self.labels())
        self.assertIn("Выбран", self.labels())
