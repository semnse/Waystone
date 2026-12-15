"""Route branches, repeated hubs and the same feedback on a hidden HUD and full page."""

import sys
import tempfile
import unittest
from itertools import permutations
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton

import itinerary as nav
from session import Session
from visual_check import QSS, fixture, hidden, icon, settle


def route(zone, checks=(), visits=(), act=0):
    state = {"zone": zone, "area_id": f"G{act}_2" if act else "", "visited": [*visits, zone]}
    markers = {"quest" + k: True for k in checks}
    original = markers.copy()
    result = nav.plan(state, markers)
    assert original == markers
    return result


class RouteTests(unittest.TestCase):
    def test_full_coverage_in_both_languages_and_no_fabricated_progress(self):
        self.assertEqual(len(nav.DETAIL), 266)
        for act, rows in nav._DATA.items():
            self.assertEqual(sorted(r["i"] for r in rows), list(range(len(rows))))
            for r in rows:
                self.assertTrue(r["action"].strip() and r["go"].strip() and r["ru"].strip())
                if r.get("important"):
                    self.assertTrue(r["reward"] and r["kind"] != "league")
                for en, ru in zip(nav._names(r["zone"]), nav._names(r["ru"]), strict=True):
                    with self.subTest(zone=en):
                        a = route(en)
                        b = route(ru)
                        self.assertEqual(a.act, int(act))
                        self.assertTrue(a.go and a.row and a.key)
                        self.assertEqual(a, b)
                        self.assertIn(a.key, dict(nav.tasks(act)))
                        self.assertNotIn(a.key, [x["key"] for x in a.nearby])
                        self.assertTrue(route(en, [a.key[5:]]).go)
        unknown = route("Unlisted Cove", visits=["Whakapanu Island"], act=4)
        self.assertEqual((unknown.act, unknown.key, unknown.go), (4, "", ""))

    def test_shark_fin_and_map_do_not_mask_each_other(self):
        for zone in ("Whakapanu Island", "Остров Вакапану", "Whakapunu Island"):
            r = route(zone)
            self.assertEqual(r.key, "quest4.4")
            self.assertTrue(nav.important(r.key))
            self.assertIn("Great White One", r.short)
            self.assertIn("Kaimana", r.row[2])
            self.assertIn("Petrified Pirate", r.nearby[0]["short"])
            self.assertIn("Singing Caverns", r.go)
            self.assertIn("Diamora", r.go)
            self.assertEqual(route(zone, ["4.3"]).key, "quest4.4")
            self.assertEqual(route(zone, ["4.4"]).key, "quest4.3")
            self.assertEqual(route(zone, ["4.4", "4.3"]).key, "quest4.5")
            self.assertEqual(route(zone, ["4.6"]).key, "quest4.3")
        cave = route("Singing Caverns", ["4.4"])
        self.assertNotIn("Ngakanu", cave.go)
        self.assertIn("Ngakanu", next(x for x in cave.nearby if x["key"] == "quest4.6")["short"])
        self.assertNotIn("Kaimana", route("Singing Caverns", ["4.4", "4.6"]).go)
        self.assertEqual(route("Кингсмарш", visits=["Поющие пещеры"]).key, "quest4.2")
        self.assertNotIn("Heart of the Tribe", str(route("Ngakanu", ["4.4", "4.6"], ["Whakapanu Island"])))
        self.assertEqual(route("Ngakanu", ["4.28"]).key, "quest4.29")
        self.assertIn("Oriath", route("Kingsmarch", visits=["Heart of the Tribe"]).go)

    def test_all_island_orders_and_distinct_map_quest(self):
        stops = [
            ("4.5", "Whakapanu Island"),
            ("4.8", "Shrike Island"),
            ("4.10", "Abandoned Prison"),
            ("4.15", "Isle of Kin"),
        ]
        for order in permutations(stops):
            flags = ["4.6"]
            for key, zone in order:
                flags.append(key)
                r = route("Kingsmarch", flags, [zone])
                missing = [t for k, t in stops if k not in flags]
                if missing:
                    self.assertTrue(any(t in r.go for t in missing), (flags, r.go))
                else:
                    self.assertIn("Arastas", r.go)
        self.assertNotIn(
            "Dannig", route("Kingsmarch", ["4.3", "4.8", "4.11", "4.20", "4.6"], ["Kedge Bay"]).go
        )
        port = route("Kingsmarch", ["4.3", "4.37", "4.11", "4.20", "4.6"], ["Kedge Bay"])
        self.assertNotIn("Dannig", port.go)
        self.assertIn("Dannig", next(x for x in port.nearby if x["key"] == "quest4.24")["short"])
        self.assertIn(
            "Matiki", next(x for x in route("Volcanic Warrens").nearby if x["key"] == "quest4.14")["short"]
        )

    def test_two_rooms_are_not_two_islands_and_the_dock_does_not_loop(self):
        for island, interior in (
            ("Whakapanu Island", "Singing Caverns"),
            ("Остров Вакапану", "Поющие пещеры"),
            ("Abandoned Prison", "Solitary Confinement"),
            ("Isle of Kin", "Volcanic Warrens"),
        ):
            port = route("Kingsmarch", visits=[island, interior])
            self.assertNotIn("quest4.23", [extra["key"] for extra in port.nearby])
        marks = ["4.0", "4.1", "4.2", "4.3", "4.4", "4.5", "4.8"]
        port = route("Kingsmarch", marks, ["Singing Caverns", "Ngakanu", "Shrike Island"])
        self.assertNotIn("Ngakanu", port.go)
        self.assertIn("Abandoned Prison", port.go)
        extras = {x["key"]: x for x in port.nearby}
        self.assertIn("quest4.23", extras)
        self.assertFalse(extras["quest4.6"]["local"])
        self.assertIn("Kaimana", extras["quest4.6"]["short"])

    def test_late_fin_turn_in_is_available_only_in_the_port(self):
        flags = ["4.4", "4.28", "4.29", "4.30"]
        after_boss = route("Ngakanu", flags, ["The Excavation", "Heart of the Tribe"])
        self.assertIn("Kingsmarch", after_boss.go)
        self.assertNotIn("Tavakai", after_boss.go)
        self.assertFalse(any(x["key"] == "quest4.6" and x["local"] for x in after_boss.nearby))
        for previous in ("Heart of the Tribe", "The Excavation", "Гавань Ориата"):
            port = route("Кингсмарш", flags, [previous])
            self.assertIn("Oriath", port.go)
            fin = next(x for x in port.nearby if x["key"] == "quest4.6")
            self.assertTrue(fin["local"])
            self.assertIn("причал", fin["action"])
            self.assertNotIn("Ngakanu", fin["short"])
            claimed = route("Кингсмарш", flags + ["4.6"], [previous])
            self.assertNotIn("Kaimana", str(claimed))
        before = route("Kingsmarch", ["4.4"], ["Singing Caverns"])
        self.assertNotIn("Ngakanu", before.go)
        self.assertIn("Ngakanu", next(x for x in before.nearby if x["key"] == "quest4.6")["short"])
        self.assertFalse(next(x for x in before.nearby if x["key"] == "quest4.6")["local"])

    def test_spikes_and_totems_prevent_repeating_captain(self):
        freya = route("Journey's End", ["4.47"], ["Kedge Bay", "Kingsmarch"])
        self.assertEqual(freya.key, "quest4.22")
        self.assertNotIn("Hartlin", str(freya))
        fight = route("Конец странствия", ["4.22"], ["Kingsmarch"])
        self.assertEqual(fight.key, "quest4.23")
        port = route("Kingsmarch", ["4.22"], ["Journey's End"])
        book = next(x for x in port.nearby if x["key"] == "quest4.23")
        self.assertTrue(book["local"])
        self.assertIn("Tujen", book["short"])
        self.assertNotIn("спаси", book["short"].casefold())
        self.assertNotIn(
            "quest4.23", [x["key"] for x in route("Kingsmarch", ["4.22", "4.23"], ["Journey's End"]).nearby]
        )

    def test_hubs_and_two_different_time_periods(self):
        for zone, previous, key, where in (
            ("Clearfell Encampment", "The Red Vale", "1.33", "Grelwood"),
            ("Clearfell Encampment", "Cemetery of the Eternals", "1.36", "Hunting Grounds"),
            ("Clearfell Encampment", "Ogham Manor", "1.45", "Vastiri"),
            ("The Ardura Caravan", "Mawdun Mine", "2.28", "Halani"),
            ("The Halani Gates", "Traitor's Passage", "2.5", "Zarka"),
            ("The Sandstorm Barrier", "Keth", "2.16", "Deshar"),
            ("The Ardura Caravan", "Dreadnought", "2.48", "Sandswept Marsh"),
            ("Jungle Ruins", "Jiquani’s Sanctum", "3.8", "Matlan"),
            ("Ziggurat Encampment", "Sandswept Marsh", "3.38", "Jungle"),
            ("Ziggurat Encampment", "The Matlan Waterways", "3.42", "Drowned"),
            ("Ziggurat Encampment", "Apex of Filth", "3.14", "Kopec"),
            ("Ziggurat Encampment", "Temple of Kopec", "3.43", "Utzaal"),
            ("Ziggurat Encampment", "The Black Chambers", "3.22", "Gateway"),
            ("The Hideaway", "The Cisterns", "5.3", "Plaza"),
            ("The Hideaway", "The Grand Arena", "5.5", "Pantheon"),
            ("The Hideaway", "Blighted Crypt", "5.8", "Gardens"),
        ):
            with self.subTest(previous=previous):
                r = route(zone, visits=[previous])
                self.assertEqual(r.key, "quest" + key)
                self.assertIn(where, r.go)
        self.assertIn("Undercroft", route("Den of Pleasure", visits=["The Undercroft"]).go)
        self.assertEqual(
            route("The Ardura Caravan", ["2.8", "2.12", "2.15", "2.16", "2.45"]).key, "quest2.49"
        )

    def test_tombs_horn_and_dream_permutations(self):
        for order in permutations(("1.11", "1.12")):
            first = route("Cemetery of the Eternals", order[:1])
            self.assertEqual(first.next_row[0], nav.DETAIL["quest" + order[1]]["zone"])
            self.assertEqual(route("Cemetery of the Eternals", order).key, "quest1.14")
        for order in permutations(("2.8", "2.12", "2.15")):
            for n in (1, 2, 3):
                r = route("The Ardura Caravan", ["2.33", "2.34", "2.36", "2.39", "2.14", *order[:n]])
                self.assertIn(r.key, ["quest" + x for x in order[n:]] if n < 3 else ["quest2.16"])
        for order in permutations(("6.2", "6.3", "6.4")):
            for n in (1, 2, 3):
                r = route("Corrupted Expanse", order[:n])
                self.assertIn(str(n) + "/3", r.progress)
                self.assertIn(
                    r.next_row[0],
                    [nav.DETAIL["quest" + x]["zone"] for x in order[n:]] if n < 3 else ["Oriana's Dream"],
                )
        visits = ["Asala's Dream", "Doryani's Dream", "Tavakai's Dream"]
        check = route("Corrupted Expanse", visits=visits)
        self.assertIn("0/3", check.progress)
        self.assertIn("кокона", check.go)


class PanelNavigation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Routes QA"])
        assert isinstance(cls.app, QApplication)
        cls.app.setQuitOnLastWindowClosed(False)
        cls.app.setWindowIcon(icon())
        cls.app.setStyleSheet(QSS)

    def test_no_new_reads_hero_specific_quick_check_and_undo_and_sticky_exit(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        plan, log = fixture(home)
        self.enterContext(patch("waystone.QApplication.clipboard", side_effect=AssertionError("clipboard")))
        w = self.enterContext(hidden(home, plan, log))
        w.pin_panel()

        def arrive(name):
            with log.open("ab") as f:
                f.write(
                    f"2026/12/13 09:52:33 101 3ef23181 [INFO Client 7] [SCENE] Set Source [{name}]\n".encode()
                )
            w.poll()
            settle()

        arrive("Остров Вакапану")
        s = w.s
        self.assertEqual(s.qkey, "quest4.4")
        for mode in range(5):
            w.overlay.select(mode)
            settle()
            label = next(
                q
                for q in w.overlay.findChildren(QLabel)
                if q.isVisible() and q.accessibleName() == "Куда дальше"
            )
            self.assertIn("Singing Caverns", label.text())
            self.assertIn("Diamora", label.text())
            self.assertFalse(s.checks)

        def click(title):
            b = next(
                b
                for b in w.overlay.findChildren(QPushButton)
                if b.isVisible() and title in (b.text(), b.accessibleName())
            )
            b.click()
            settle()

        w.overlay.select(0)
        settle()
        click("Готово · quest4.4")
        self.assertEqual(s.qkey, "quest4.3")
        self.assertEqual(Session(home, plan, log).checks, {"quest4.4": True})
        click("Отмена")
        self.assertFalse(s.checks or Session(home, plan, log).checks)
        self.assertEqual(s.qkey, "quest4.4")
        with patch("session.save_json", side_effect=OSError("disk")):
            self.assertFalse(s.mark("quest4.4", True))
        self.assertFalse(s.checks)
        w.overlay.select(2)
        settle()
        click("Готово · quest4.3")
        self.assertEqual(s.qkey, "quest4.4")
        arrive("Singing Caverns")
        w.mark_here("quest4.4", "Остров Вакапану", s.context)
        self.assertNotIn("quest4.4", s.checks)
        self.assertIsNone(s.last_task)
        self.assertEqual(s.qkey, "quest4.5")
        arrive("Heart of the Tribe")
        w.mark("quest4.30", True)
        arrive("Kingsmarch")
        with patch.object(w, "restore_window", side_effect=w.go):
            w.sidequest("quest4.6")
        settle()
        self.assertEqual(w.quest_filter, "zone")
        rows = w.view.findChildren(QCheckBox, "quest4.6")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].accessibleName(), "Kingsmarch")
        self.assertTrue(any("Kaimana в конце причала" in q.text() for q in w.view.findChildren(QLabel)))
        w.overlay.select(2)
        settle()
        click("Готово · quest4.6")
        self.assertFalse(any(x["key"] == "quest4.6" for x in s.nav.nearby))
        self.assertTrue(Session(home, plan, log).checks["quest4.6"])
        self.assertNotIn("quest4.4", s.checks)
        click("Отмена")
        self.assertNotIn("quest4.6", s.checks)
        self.assertTrue(s.checks["quest4.30"])
