"""Returning to a hub keeps the reward, the onward route and the hero independent."""

import sys
import tempfile
import unittest
from itertools import permutations
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton
from test_journey_session import LOGIN, level
from test_route_guide import route

import itinerary as nav
from library import save_notes
from rehearsal import BLADE, NEW, fixture
from session import Session
from visual_check import QSS, hidden, settle

# The user already checked a story step, then went back for an optional turn-in.
RETURNS = (
    ("Ogham Farmlands", "Clearfell Encampment", "1.40", "1.17", "Una", "1.20"),
    ("Деревня Огам", "Лагерь Клирфелл", "1.20", "1.18", "Renly", "1.43"),
    ("Дешар", "The Ardura Caravan", "2.19", "2.17", "Shambrin", "2.45"),
    ("The Venom Crypts", "Ziggurat Encampment", "3.40", "3.2", "Servi", "3.3"),
    ("Расплавленные залы", "Лагерь на зиккурате", "3.11", "3.12", "Освальд", "3.13"),
    ("The Cisterns", "Укрытие", "5.22", "5.3", "Elwynian", "5.4"),
    ("The Grand Arena", "The Hideaway", "5.6", "5.5", "Veronica", "5.7"),
    ("Заражённая крипта", "The Hideaway", "5.9", "5.8", "Elwynian", "5.10"),
)


class ReturnRoute(unittest.TestCase):
    def test_marked_story_does_not_consume_a_side_reward(self):
        for source, hub, story, task, name, goal in RETURNS:
            with self.subTest(source=source):
                before = route(hub, [story], [source])
                self.assertEqual(before.key, "quest" + task)
                self.assertTrue(before.arrival)
                self.assertIn(name, before.short)
                self.assertTrue(nav.matches(before.row, hub))
                self.assertEqual(before.row[2], nav.DETAIL[before.key]["reward"])
                self.assertEqual(before.next_row[0], nav.DETAIL["quest" + goal]["zone"])
                after = route(hub, [story, task], [source])
                self.assertEqual(after.key, "quest" + goal)
                self.assertFalse(after.arrival)
                self.assertTrue(after.go)
                self.assertNotIn(before.key, [item["key"] for item in after.nearby])

    def test_no_rewind_on_a_late_return(self):
        later = ["1.40", "1.20", "1.43"]
        todo = route("Лагерь Клирфелл", later, ["Ogham Farmlands"])
        self.assertEqual(todo.key, "quest1.17")
        self.assertIn("Ramparts", todo.go)
        claimed = route("Лагерь Клирфелл", [*later, "1.17"], ["Ogham Farmlands"])
        self.assertEqual(claimed.key, "quest1.44")
        end = route("Clearfell Encampment", ["1.40", "1.45", "1.17"], ["Ogham Farmlands"])
        self.assertFalse(end.key)
        self.assertIn("Vastiri", end.go)

    def test_return_needs_the_actual_previous_zone(self):
        trip = route("Clearfell Encampment", ["1.40"], ["Ogham Farmlands", "The Red Vale"])
        self.assertEqual(trip.key, "quest1.33")
        self.assertFalse(trip.arrival)
        self.assertNotEqual(route("The Hideaway", visits=["Plaza of Patrons"]).key, "quest5.3")

    def test_a_late_trip_for_renly_does_not_skip_the_other_tomb(self):
        for done, left in (("1.11", "1.12"), ("1.12", "1.11")):
            saved = route("Clearfell Encampment", ["1.4", done], ["Mud Burrow"])
            self.assertEqual(saved.key, "quest" + left)
            self.assertIn(saved.row[0], saved.go)

    def test_checked_rewards_do_not_reappear_in_the_hub_story_hint(self):
        tools = route("Clearfell Encampment", ["1.18", "1.20"], ["Ogham Village"])
        self.assertIn("Leitis", tools.short)
        self.assertNotIn("Renly", tools.short)
        venom = route("Ziggurat Encampment", ["3.2"], ["The Venom Crypts"])
        self.assertIn("ядро", venom.short)
        self.assertNotIn("зелье", venom.short)

    def test_each_dream_can_be_confirmed_after_return_in_any_order(self):
        for order in permutations(("6.2", "6.3", "6.4")):
            checked = ["6.1"]
            seen = []
            for index, current in enumerate(order):
                key = "quest" + current
                seen.append(nav.DETAIL[key]["ru"])
                pending = route("Осквернённые просторы", checked, seen)
                self.assertEqual(pending.key, key)
                self.assertIn("кокон", pending.short)
                self.assertIn(f"{index}/3", pending.progress)
                checked.append(current)
                saved = route("Corrupted Expanse", checked, seen)
                self.assertIn(f"{index + 1}/3", saved.progress)
                if index < 2:
                    self.assertNotIn(saved.key[5:], checked)
                    self.assertIn(saved.key, ("quest6.2", "quest6.3", "quest6.4"))
                else:
                    self.assertEqual(saved.key, "quest6.10")
                    self.assertIn("Oriana", saved.go)

    def test_late_act_six_does_not_send_the_player_back_into_dreams(self):
        for flags, visits in ((["6.10"], ["Asala's Dream"]), ([], ["Oriana's Dream", "Сон Тавакаи"])):
            self.assertFalse(route("Corrupted Expanse", flags, visits).arrival)

    def test_three_visits_are_not_three_rescues(self):
        partial = route("Corrupted Expanse", ["6.2"], ["Сон Дориани", "Сон Тавакаи", "Сон Асалы"])
        self.assertIn("1/3", partial.progress)
        self.assertIn("кокона", partial.go)


class ReturnPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Route replay"])
        assert isinstance(cls.app, QApplication)
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(QSS)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plan, self.log = fixture(self.root)
        self.clip = Mock()
        self.enterContext(patch("waystone.QApplication.clipboard", return_value=self.clip))
        self.enterContext(patch("tracking.discover_log", side_effect=AssertionError("game log")))
        self.enterContext(patch("guide_fetch.fetch", side_effect=AssertionError("network")))
        self.w = self.enterContext(hidden(self.root, self.plan, self.log))
        self.w.resize(925, 635)
        self.w.pin_panel()
        self.hud = self.w.overlay
        self.s = self.w.s
        settle()

    def emit(self, *events):
        with self.log.open("ab") as f:
            for event in events:
                f.write(f"2026/12/13 10:20:30 101 3ef23181 [INFO Client 7] {event}\n".encode())
        self.w.poll()
        settle()

    def arrive(self, name, *events):
        self.emit(f"[SCENE] Set Source [{name}]", *events)

    def text(self, widget):
        return "\n".join(q.text() for q in widget.findChildren(QLabel) if q.isVisible())

    def button(self, title):
        return next(
            b
            for b in self.hud.findChildren(QPushButton)
            if b.isVisible() and title in (b.text(), b.accessibleName())
        )

    def rows(self, key):
        return [q for q in self.w.view.findChildren(QCheckBox) if q.isVisible() and q.objectName() == key]

    def test_town_check_is_reversible_in_the_zone_list_and_uses_one_id(self):
        self.w.go(4)
        self.w.filter_tasks("zone")
        self.arrive("Ogham Farmlands")
        self.w.mark("quest1.40", True)
        self.arrive("Clearfell Encampment")
        key = "quest1.17"
        for mode in (0, 2):
            self.hud.select(mode)
            settle()
            self.assertIn("Una", self.text(self.hud))
            self.assertIn("Ogham Village", self.text(self.hud))
            self.assertEqual(len(self.rows(key)), 1)
        self.button("Готово · " + key).click()
        settle()
        self.assertEqual(self.s.checks, {"quest1.40": True, key: True})
        self.assertEqual(len(self.rows(key)), 1)
        self.assertTrue(self.rows(key)[0].isChecked())
        self.assertNotIn("лютню", self.text(self.hud))
        self.button("Отмена").click()
        settle()
        self.assertFalse(self.rows(key)[0].isChecked())
        self.rows(key)[0].click()
        settle()
        self.assertTrue(Session(self.root, self.plan, self.log).checks[key])
        self.arrive("Ogham Farmlands")
        self.assertEqual(len(self.rows(key)), 1)
        self.assertTrue(self.rows(key)[0].isChecked())
        self.emit(LOGIN, level(41, "Mira"))
        self.assertFalse(self.s.checks)
        self.clip.text.assert_not_called()

    def test_stage_and_level_toasts_do_not_mask_the_exit(self):
        self.arrive("Whakapanu Island")
        self.emit(level(46, "Demo"))
        self.assertIn("Этап", self.text(self.hud))
        self.assertIn("46", self.text(self.hud))
        self.assertIn("Great White One", self.text(self.hud))
        self.assertIn("Singing Caverns", self.text(self.hud))
        self.arrive("Singing Caverns")
        self.arrive("Kingsmarch")
        self.assertIn("Kaimana", self.text(self.hud))
        self.arrive("Остров Вакапану", level(47, "Demo"))
        self.assertIn("Diamora", self.text(self.hud))
        self.assertIn("Great White One", self.text(self.hud))
        self.assertEqual(self.s.checks, {})
        note = save_notes("Новый гайд", "21-50\nПроверь ману.", self.root / "guides")
        self.s.scan()
        self.w.change_guide(note)
        settle()
        self.assertIn("Новый гайд", self.text(self.hud))
        self.assertNotIn("Cyclone", self.text(self.hud))
        self.assertIn("Singing Caverns", self.text(self.hud))
        self.clip.text.assert_not_called()

    def test_level_does_not_interrupt_comparison_or_undo(self):
        def press(card, save=False):
            self.clip.text.return_value = card
            self.w.shortcut("save" if save else "inspect")
            settle()

        press(BLADE, True)
        press(NEW)
        self.arrive("Whakapanu Island", level(46, "Demo"))
        self.assertEqual(self.hud.kind, "comparison")
        self.assertIn("Dusk Sever", self.text(self.hud))
        press(NEW, True)
        self.emit(level(47, "Demo"))
        self.assertEqual(self.hud.kind, "saved")
        self.button("Отменить").click()
        settle()
        self.assertEqual(self.s.items["Weapon1"]["name"], "Oak Edge")

    def test_all_modes_keep_a_direction_and_the_tree_action_is_reachable(self):
        self.arrive("Whakapanu Island")
        for mode in range(5):
            self.hud.select(mode)
            self.emit(level(42 + mode, "Demo"))
            self.assertIn("Singing Caverns", self.text(self.hud))
            self.assertEqual(self.hud.mode, mode)
            with patch.object(self.w, "restore_window", side_effect=self.w.go):
                self.button("К этапу" if mode == 4 else "К дереву").click()
                settle()
            self.assertEqual(self.w.page, 2 if mode == 4 else 1)
        self.w.change_stage(self.s.builds[0]["path"])
        self.assertNotIn("Этап изменился", self.text(self.hud))
        self.assertIn("Singing Caverns", self.text(self.hud))
