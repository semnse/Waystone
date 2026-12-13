"""Stable campaign marks and live-zone side hints, on synthetic client events only."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import journey as j
import tracking


class SideQuestTests(unittest.TestCase):
    def test_old_slots_still_address_the_same_rows(self):
        for act, count in enumerate((31, 27, 37, 35, 22, 10), start=1):
            rows = j.tasks(act)
            index = dict(rows)
            self.assertEqual(len(index), len(rows))
            for i in range(count):
                key = f"quest{act}.{i}"
                self.assertEqual(index[key][0], j.ACTS[str(act)][i][0])
                self.assertEqual(len(index[key]), 4)
            old_checks = {f"quest{act}.{i}": True for i in range(count)}
            pending = j.campaign_rows(rows, old_checks, "todo")
            self.assertEqual(len(pending), (18, 23, 23, 13, 21, 6)[act - 1])
            self.assertEqual({k for k, _ in pending}, {f"quest{act}.{i}" for i in range(count, len(rows))})
        rows = dict(j.tasks(3))
        self.assertEqual(rows["quest3.13"][0], "Apex of Filth")
        self.assertEqual(rows["quest3.14"][0], "Ziggurat Encampment")
        self.assertEqual(rows["quest3.27"][0], "Foreboding Village")
        self.assertEqual(rows["quest3.28"][0], "Apex of Filth")

    def test_synthetic_scene_drives_story_and_side_hint_independently(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "Client.txt"
            log.write_bytes(
                b"2026/12/13 01:02:02 12345 abcd [INFO Client 42] : Demo (Witch) is now level 42\r\n"
                b"2026/12/13 01:02:03 12345 abcd [INFO Client 42] [SCENE] Set Source [Apex of Filth]\r\n"
            )
            snap = tracking.Tracker(log).poll()
        self.assertEqual(snap["zone"], "Apex of Filth")
        for idol in (False, True):
            for mushrooms in (False, True):
                checks = {"quest3.13": idol, "quest3.28": mushrooms}
                act, key, target = j.area_hint(snap, checks)
                self.assertIsNotNone(target)
                assert target is not None
                self.assertEqual(act, 3)
                self.assertEqual(key, "quest3.14" if idol else "quest3.13")
                self.assertIn("Alva" if idol else "Temple Door Idol", target[1])
                sides = j.zone_sidequests(snap, checks, "generic", key)
                self.assertEqual(len(sides), int(not mushrooms))
                if not mushrooms:
                    hint = sides[0]
                    self.assertEqual(hint["key"], "quest3.28")
                    self.assertFalse(hint["important"])
                    for word in ("Красный", "зелёный", "синий", "котёл", "Cauldron Keeper"):
                        self.assertIn(word, hint["action"])
                    self.assertIn("Флаконы жизни и маны", hint["reward"])
                    self.assertIn("без постоянного бонуса", hint["reward"])
                self.assertEqual(checks, {"quest3.13": idol, "quest3.28": mushrooms})

    def test_zone_selection_and_no_stale_mushrooms_after_transition(self):
        rows = j.tasks(3)
        for zone in ("Вершина мерзости", "The Apex of Filth", "Apex of Filth"):
            selected = j.campaign_rows(rows, {}, "zone", zone)
            self.assertEqual([key for key, _ in selected], ["quest3.13", "quest3.28", "quest3.58"])
            self.assertEqual(selected[-1][1][3], "league")
            self.assertIn("Bubbling Respite", selected[1][1][1])
        for zone in ("", "Неизвестная зона", "Лагерь на зиккурате", "Temple of Kopec"):
            snap = {"visited": ["Вершина мерзости"], "zone": zone}
            self.assertEqual(j.zone_sidequests(snap, {}), [])
        self.assertEqual(j.zone_sidequests({"zone": "Apex of Filth", "area_id": "G4_6"}, {}), [])
        self.assertEqual(j.campaign_rows(rows, {}, "zone", ""), [])

    def test_detours_follow_their_own_objective_in_the_preview(self):
        rows = j.tasks(3)
        next_story, detours = j.campaign_preview(rows, "quest3.11", {})
        assert next_story is not None
        self.assertEqual(next_story[0], "Apex of Filth")
        self.assertEqual([r[0] for r in detours], ["The Molten Vault"])
        next_story, detours = j.campaign_preview(rows, "quest3.13", {})
        assert next_story is not None
        self.assertEqual(next_story[0], "Ziggurat Encampment")
        self.assertEqual([r[0] for r in detours], ["Apex of Filth"])
        self.assertFalse(j.campaign_preview(rows, "quest3.11", {"quest3.12": True, "quest3.13": True})[1])

    def test_important_detours_are_visible_at_the_junction_until_claimed(self):
        for zone, bonus, reward in [
            ("Затопленный город", "quest3.12", "Верстак"),
            ("Jungle Ruins", "quest3.2", "25%"),
            ("Водотоки Матлан", "quest3.10", "+30"),
            ("Утцааль", "quest3.19", "+2"),
            ("Hunting Grounds", "quest1.16", "+30"),
            ("Plaza of Patrons", "quest5.5", "+2"),
            ("The Hallowed Tombs", "quest5.8", "+40"),
            ("Fallen Estates", "quest5.12", "+2"),
            ("Nexus of Nightmare", "quest6.9", "+2"),
        ]:
            with self.subTest(zone=zone):
                snap = {"zone": zone}
                _, current, _ = j.area_hint(snap, {})
                hints = j.zone_sidequests(snap, {}, "generic", current)
                self.assertTrue(hints[0]["important"])
                self.assertEqual(hints[0]["key"], bonus)
                self.assertIn(reward, hints[0]["reward"])
                marked = j.zone_sidequests(snap, {bonus: True}, "generic", current)
                self.assertNotIn(bonus, [h["key"] for h in marked])

    def test_detour_only_zone_and_story_in_the_same_map(self):
        self.assertEqual(j.area_hint({"zone": "Расплавленные залы"}, {})[1], "quest3.12")
        snap = {"zone": "Aggorat"}
        _, current, _ = j.area_hint(snap, {})
        self.assertEqual(current, "quest3.20")
        hints = j.zone_sidequests(snap, {}, "generic", current)
        self.assertIn("алтарь", hints[0]["action"])
        self.assertTrue(hints[0]["important"])
        self.assertFalse(hints[1]["important"])
        self.assertEqual(j.area_hint(snap, {current: True})[1], "quest3.21")
        self.assertEqual(j.zone_sidequests(snap, {current: True})[0]["key"], "quest3.19")

    def test_filters_do_not_mix_permanent_bonuses_with_flasks_or_league(self):
        for act in range(1, 7):
            rows = j.tasks(act)
            important = dict(j.campaign_rows(rows, {}, "important"))
            extra = dict(j.campaign_rows(rows, {}, "optional"))
            league = dict(j.campaign_rows(rows, {}, "league"))
            self.assertFalse(important.keys() & extra.keys())
            self.assertFalse((important.keys() | extra.keys()) & league.keys())
            self.assertTrue(all(row[2] for row in (*important.values(), *extra.values())))
        self.assertIn("quest3.28", dict(j.campaign_rows(j.tasks(3), {}, "optional")))
        self.assertIn("quest6.9", dict(j.campaign_rows(j.tasks(6), {}, "important")))
        self.assertIn("Если получил", dict(j.tasks(6))["quest6.9"][1])

    def test_generic_guides_keep_the_final_ngakanu_objective(self):
        generic = dict(j.tasks(4))
        self.assertNotIn("Kaom's Lesson", generic["quest4.6"][1])
        self.assertIn("Heart of the Tribe", generic["quest4.29"][1])
        self.assertIn("Kaom's Lesson", dict(j.tasks(4, "cyclone"))["quest4.6"][1])


if __name__ == "__main__":
    unittest.main()
