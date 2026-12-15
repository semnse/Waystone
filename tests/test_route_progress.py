"""Replay route decisions without inferring quest completion from a scene."""

import sys
import tempfile
import unittest
from itertools import permutations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_route_guide import route
from test_tracking import LOGIN, event, level, scene

import itinerary as nav
from tracking import Tracker


def names(act, ids, lang="zone"):
    return [nav.DETAIL[f"quest{act}.{i}"][lang] for i in ids]


class Branches(unittest.TestCase):
    def test_islands_visit_count_is_independent_of_order_gaps_and_checks(self):
        for lang in ("zone", "ru"):
            port = names(4, [2], lang)[0]
            for order in permutations((5, 8, 10, 15)):
                for count in range(5):
                    seen = names(4, order[:count], lang)
                    for flags in ([], [f"4.{i}" for i in order[count:]], [f"4.{order[0]}"]):
                        arrival = route(port, flags, seen + seen)
                        self.assertIn(f"{count}/4", arrival.progress, (seen, flags))
                        self.assertIn(
                            f"Боссы по отметкам {len(flags)}/4" if flags else "Победы не отмечены",
                            arrival.progress,
                        )
                        self.assertIn("журнал", arrival.progress.casefold())
                        if all(i in order[:count] or f"4.{i}" in flags for i in order):
                            self.assertEqual(arrival.key, "quest4.43")
                            self.assertIn("The Search", arrival.short)
                            self.assertIn("Arastas", arrival.go)
                        if count and count < 4 and not flags:
                            self.assertIn("Makoru", arrival.go)
                            self.assertNotIn("Kaimana", arrival.go)

    def test_branch_pairs_and_side_quests(self):
        visits = ["Whakapanu Island", "Поющие пещеры", "Кеджский залив", "Ngakanu"]
        p = route("Кингсмарш", [], visits)
        self.assertIn("1/4", p.progress)
        self.assertIn("Shrike Island", p.go)
        self.assertNotIn("Kaimana", p.go)
        p = route("Kingsmarch", ["4.4", "4.3", "4.37", "4.11", "4.20"], visits)
        self.assertIn("Shrike Island", p.go)
        self.assertTrue({"quest4.6", "quest4.24"} <= {x["key"] for x in p.nearby})
        self.assertNotIn("Dannig", p.go)
        p = route("Kingsmarch", ["4.43"], names(4, [5, 8, 10, 15]))
        self.assertEqual(p.key, "quest4.27")
        self.assertIn("4/4", p.progress)
        self.assertIn("Arastas", p.go)

    def test_distinct_quest_lists_and_final_act_hub(self):
        rows = nav.tasks(4)
        story = dict(nav.campaign_rows(rows, {}, "route"))
        pieces = dict(nav.campaign_rows(rows, {}, "The Runeseeker"))
        fin = dict(nav.campaign_rows(rows, {}, "Tribal Medicine"))
        self.assertEqual(len(story), 15)
        self.assertEqual(set(pieces), {f"quest4.{i}" for i in (1, 3, 37, 11, 20, 24, 25, 26)})
        self.assertEqual(set(fin), {"quest4.4", "quest4.6"})
        self.assertFalse(story.keys() & (pieces.keys() | fin.keys()))
        self.assertTrue(all(k in story for k in ("quest4.5", "quest4.8", "quest4.10", "quest4.15")))
        self.assertEqual(route("All That Remains", visits=["Domain of the Beast"]).key, "quest6.6")
        self.assertEqual(route("Уцелевшее", visits=["Убежище в зиккурате"]).key, "quest6.8")

    def test_arastas_and_late_port(self):
        def arastas(code):
            return nav.plan({"zone": "Арастас", "area_id": code}, {})

        early = arastas("G4_8a")
        self.assertNotIn("Torvian", early.short + early.go)
        self.assertNotIn("Excavation", early.go)
        self.assertIn("Kingsmarch", early.go)
        self.assertIn("Torvian", arastas("G4_8b").short)
        self.assertIn("The Excavation", arastas("G4_8b").go)
        self.assertIn("Если", arastas("").short)
        for flags in ([], ["4.43", "4.27"], ["4.28"]):
            for path in ([], ["Ngakanu"], ["Кеджский залив", "Конец странствия"], ["Plunder's Point"]):
                port = route("Kingsmarch", flags, ["Arastas", "Раскопки", *path])
                self.assertEqual(port.key, "quest4.45")
                self.assertIn("Rhodri", port.go)
                self.assertFalse(port.progress)
                self.assertNotIn("quest4.23", {n["key"] for n in port.nearby})
        self.assertIn("Oriath", route("Kingsmarch", visits=["Heart of the Tribe", "Ngakanu"]).go)
        self.assertIn("Kingsmarch", route("Ngakanu", visits=["Heart of the Tribe"]).go)
        self.assertIn("The Excavation", route("Kingsmarch", ["4.27"]).go)

    def test_earlier_detours_do_not_replace_late_story_on_the_way_back(self):
        for town, later, detour, reward, goal in (
            ("Clearfell Encampment", "Ogham Manor", "Ogham Farmlands", "1.17", "1.45"),
            ("Ardura Caravan", "Dreadnought", "Deshar", "2.17", "2.48"),
            ("Ziggurat Encampment", "Black Chambers", "Molten Vault", "3.12", "3.22"),
            ("The Hideaway", "The Procession Hall", "Grand Arena", "5.5", "5.15"),
        ):
            with self.subTest(goal=goal):
                before = route(town, [], [later, detour])
                self.assertEqual(before.key, "quest" + reward)
                self.assertEqual(before.next_row[0], nav.DETAIL["quest" + goal]["zone"])
                after = route(town, [reward], [later, detour])
                self.assertEqual(after.key, "quest" + goal)
                self.assertTrue(after.go)
        self.assertEqual(route("The Hideaway", visits=["Cradle of the Nine"]).key, "quest5.14")
        self.assertEqual(route("The Hideaway", ["5.14"], ["Cradle of the Nine"]).key, "quest5.38")
        self.assertEqual(route("Ziggurat Encampment", visits=["Utzaal", "Jungle Ruins"]).key, "quest3.43")
        self.assertEqual(route("The Sandstorm Barrier", visits=["Deshar"]).key, "quest2.16")
        self.assertEqual(route("Ardura Caravan", visits=["Lost City"]).key, "quest2.33")

    def test_junctions_with_mixed_evidence_and_on_the_last_branch(self):
        for act, hub, branches, target in (
            (1, 35, [11, 12], "Lachlann"),
            (2, 33, [8, 12, 15], "Zarka"),
            (6, 1, [2, 3, 4], "Hooded One"),
        ):
            for lang in ("ru", "zone"):
                for order in permutations(branches):
                    visited = names(act, order, lang)
                    key = f"{act}.{order[-1]}"
                    port = names(act, [hub], lang)[0]
                    with self.subTest(order=order, lang=lang):
                        mixed = route(port, [key], visited[:-1])
                        self.assertIn(f"{len(order) - 1}/{len(order)}", mixed.progress)
                        self.assertIn(target, mixed.go)
                        self.assertIn(target, route(visited[-1], [], visited[:-1]).go)
                        self.assertIn(target, route(port, [], visited).go)

    def test_every_route_zone_before_a_hub_with_only_the_final_mark(self):
        for act, town, final in (
            (1, "Clearfell Encampment", 45),
            (2, "The Ardura Caravan", 48),
            (3, "Ziggurat Encampment", 23),
            (4, "Kingsmarch", 46),
            (5, "The Hideaway", 17),
            (6, "Corrupted Expanse", 8),
        ):
            for zone in {r[0] for _, r in nav.tasks(act) if r[3] == "route" and r[0] != town}:
                with self.subTest(town=town, zone=zone):
                    back = route(town, [f"{act}.{final}"], [zone])
                    self.assertTrue(back.go)
                    self.assertFalse(back.row and back.row[3] == "route")
                    self.assertIsNone(back.next_row)

    def test_final_mark_survives_a_detour(self):
        for hub, earlier, key, exit_name in (
            ("Clearfell Encampment", "Red Vale", "1.45", "Vastiri"),
            ("Ardura Caravan", "Bone Pits", "2.48", "Sandswept"),
            ("Ziggurat Encampment", "Jungle Ruins", "3.23", "Kingsmarch"),
            ("Kingsmarch", "Shrike Island", "4.46", "Oriath"),
            ("The Hideaway", "Oriath Harbour", "5.17", "All That Remains"),
            ("Corrupted Expanse", "Asala's Dream", "6.8", "Map Device"),
        ):
            with self.subTest(hub=hub):
                result = route(hub, [key], [earlier])
                self.assertFalse(result.key)
                self.assertIn(exit_name, result.go)


def area(code, name):
    return event(f'Generating level 65 area "{code}" with seed 12', kind="DEBUG") + scene(name)


class LogProgress(unittest.TestCase):
    def test_replay_new_login_and_new_hero(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "Client.txt"
            log.write_bytes(
                level() + area("G4_10", "The Excavation") + scene("Ngakanu") + scene("Kingsmarch")
            )
            for _ in range(2):
                snap = Tracker(log).poll()
                self.assertEqual(nav.plan(snap, {}).key, "quest4.45")
            with log.open("ab") as out:
                out.write(LOGIN + scene("Kingsmarch"))
            snap = Tracker(log).poll()
            self.assertNotEqual(nav.plan(snap, {"quest4.28": True}).key, "quest4.45")
            with log.open("ab") as out:
                out.write(level("Other", 3))
            fresh = Tracker(log).poll()
            self.assertEqual(nav.plan(fresh, {}).key, "quest4.0")
            self.assertNotIn("G4_10", fresh["area_ids"])
