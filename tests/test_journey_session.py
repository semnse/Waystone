"""Exercise real graph and session code against disposable files only."""

import json
import sys
import tempfile
import unittest
import zipfile
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import guides
import journey as j
import session

OTHER = "https://example.org/another-guide"
LOGIN = "Connected to test.login.pathofexile2.com in 10ms."
GEMS = "Metadata/Items/Gem/SkillGem"
STAGES = ("Lvl 1-23", "Lvl 23-46", "Lvl 46-65", "Early Endgame", "Endgame")


def stage_data(title="Lvl 23-46", link=guides.SOURCE):
    # List the destination first: array order does not determine a legal move.
    return json.dumps(
        {
            "name": title + " - Test",
            "author": "Ronarray" if link == guides.SOURCE else "Example",
            "link": link,
            "passives": ["rage6", "rage2", "rage1", "rage2", "absent_from_tree"],
            "skills": [GEMS + "Cyclone", GEMS + "BloodiedBlade", GEMS + "ChargedSlash"],
        }
    ).encode()


def level(n=41, name="Alpha"):
    return f": {name} (Master at Arms) is now level {n}"


def node(key, refund=False):
    return f"Successfully {'un' if refund else ''}allocated passive skill id: {key}, name: {j.title(key)}"


def ring(name="First", life=10, req="Level 10"):
    return (
        f"Item Class: Rings\nRarity: Rare\n{name}\nIron Ring\n--------\nRequires: {req}\n"
        f"--------\nItem Level: 70\n--------\n+{life} to maximum Life"
    )


BOOTS = """Item Class: Boots
Rarity: Unique
Wake of Destruction
Secured Leggings
--------
Requires: Level 38, 29 Str, 29 Int
--------
Item Level: 41
--------
10% increased Movement Speed"""


class JourneyTests(unittest.TestCase):
    def test_routes_obey_edges_prefer_notables_and_allow_explicit_goal(self):
        targets = ["rage6", "rage1", "rage3", "rage4", "rage5", "missing", "rage7"]
        paths = j.routes(targets, ["rage2"])
        self.assertEqual(paths[0], ["rage2", "rage1", "rage6"])
        self.assertEqual(j.title(paths[0][-1]), "Battle Trance")
        self.assertIn("+8", j.describe("rage6"))
        self.assertEqual(j.routes(targets, ["rage2"], "rage5")[0], ["rage2", "rage1", "rage4", "rage5"])
        for path in paths:
            self.assertEqual(len(path), len(set(path)))
            self.assertNotIn("rage7", path)
            for src, dest in pairwise(path):
                self.assertIn(dest, j.NODES[src]["links"])
                self.assertIn(dest, targets)
        self.assertEqual(j.routes(["rage6"], ["rage2"]), [])  # Missing intermediate node.
        self.assertEqual(j.routes(targets, []), [])
        self.assertEqual(j.routes(targets, ["not_in_graph"]), [])

    def test_routes_never_spend_normal_points_on_ascendancy_or_a_class_root(self):
        self.assertEqual(j.routes(["duelist597"], ["projectiles18"]), [])
        self.assertEqual(
            j.routes(["AscendancyDuelist1ThreeWeaponSetsNode_"], ["AscendancyDuelist1Style1Choice1Small3"]),
            [],
        )
        self.assertEqual(j.routes(["rage2", "rage1", "rage6"], ["rage1", "rage2"])[0], ["rage1", "rage6"])

    def test_visiting_a_zone_does_not_complete_its_tasks(self):
        snap = {"zone": "Clearfell", "area_id": "G1_2", "visited": ["The Riverbank", "Clearfell"]}
        marks = {}
        act, first, row = j.area_hint(snap, marks)
        assert row is not None
        self.assertEqual((act, row[0]), (1, "Clearfell"))
        self.assertEqual(marks, {})
        marks[first] = True
        _, second, other = j.area_hint(snap, marks)
        self.assertNotEqual(first, second)
        assert other is not None
        self.assertEqual(other[0], "Clearfell")
        self.assertFalse(j.matches(row, "Clearfell Encampment"))
        self.assertEqual(j.area_hint({"area_id": "G3_1", "zone": "Clearfell"}, {}), (3, "", None))


class SessionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT / "tests")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home, self.planner, self.log = (
            self.root / "local",
            self.root / "planner",
            self.root / "Client.txt",
        )
        self.packs = self.home / "guides"
        self.planner.mkdir()
        self.log.touch()
        # A broken fixture must not fall back to the real game installation.
        guard = patch("session.tracking.discover_log", side_effect=AssertionError("real log lookup"))
        guard.start()
        self.addCleanup(guard.stop)

    def append(self, *lines):
        with self.log.open("ab") as out:
            for body in lines:
                out.write(f"2026/01/02 12:00:00 123456 3ef23181 [INFO Client 9] {body}\r\n".encode())

    def open_session(self):
        return session.Session(self.home, self.planner, self.log)

    def prepare(self, number=41):
        (self.planner / "a.build").write_bytes(stage_data("Other", OTHER))
        for index, stage in enumerate(reversed(STAGES)):
            (self.planner / f"z{index}.build").write_bytes(stage_data(stage))
        self.append(level(number), node("rage2"))
        s = self.open_session()
        # A fresh hero must choose between two unrelated guides, regardless of their order.
        self.assertIsNone(s.stage)
        self.assertEqual(s.group, "")
        s.select(group=guides.SOURCE)
        return s

    def archive(self, entries):
        path = self.root / "stages.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in entries.items():
                z.writestr(name, data)
        return path

    def test_real_log_events_advance_then_reverse_route(self):
        s = self.prepare()
        self.assertEqual(s.path_nodes, ["rage2", "rage1", "rage6"])
        self.assertEqual(s.hit, {"rage2"})
        for key, refund, expected in [
            ("rage1", False, ["rage1", "rage6"]),
            ("rage6", False, []),
            ("rage6", True, ["rage1", "rage6"]),
            ("rage1", True, ["rage2", "rage1", "rage6"]),
        ]:
            self.append(node(key, refund))
            self.assertTrue(s.tick())
            self.assertEqual(s.path_nodes, expected)
            self.assertEqual(key in s.hit, not refund)
            self.assertFalse(s.tick())
        self.assertEqual(self.open_session().path_nodes, s.path_nodes)

    def test_group_auto_manual_and_restart(self):
        s = self.prepare(22)
        self.assertEqual(s.group, guides.SOURCE)
        self.assertEqual([b["title"] for b in s.builds], list(STAGES))
        assert s.stage is not None
        self.assertEqual(s.stage["title"], STAGES[0])
        for n, expected in [(23, 1), (41, 1), (46, 2), (66, 2)]:
            self.append(level(n))
            s.tick()
            self.assertEqual(s.level, n)
            assert s.stage is not None
            self.assertEqual(s.stage["title"], STAGES[expected])
        s.select(fixed=s.builds[-2]["path"])
        self.append(level(78))
        s.tick()
        assert s.stage is not None and s.auto is not None
        self.assertEqual((s.stage["title"], s.auto["title"]), ("Early Endgame", "Lvl 46-65"))
        s = self.open_session()
        self.assertEqual(j.readable_stage(s.stage), "Первые карты")
        s.select(fixed="")
        self.assertIs(s.stage, s.auto)
        s.select(group=OTHER)
        self.assertEqual(self.open_session().profile, "generic")
        assert s.stage is not None
        self.assertEqual(s.stage["title"], "Other")

    def test_manual_level_fallback_and_invalid_files(self):
        (self.planner / "x.build").write_bytes(b"broken")
        s = self.open_session()
        self.assertIsNone(s.stage)
        self.assertEqual(s.targets, [])
        self.assertEqual(len(s.bad), 1)
        self.assertIn("x.build", s.bad[0])
        s.track.confirm_character("Alpha")
        s.tick()
        s.select(level=33)
        self.assertEqual(s.level, 33)
        self.append(level(34))
        s.tick()
        self.assertEqual(s.level, 34)

    def test_checks_gear_and_selection_are_private_to_each_character(self):
        s = self.prepare()
        gem = j.gem_key(s.skills[0])
        s.mark(gem, True)
        s.mark("quest1.0", True)
        s.select(group=OTHER, goal="rage6")
        s.examine(ring())
        s.equip()
        s.examine(ring("Preview"))
        self.append(LOGIN, level(12, "Бета"))
        s.tick()
        self.assertEqual((s.checks, s.items, s.known), ({}, {}, {}))
        self.assertEqual((s.group, s.slot, s.candidate, s.undo), ("", "", None, None))
        self.assertIsNone(s.stage)
        self.assertNotIn("goal", s.player)
        s.mark("quest1.1", True)
        s.examine(ring("Beta ring"), second=True)
        s.equip()
        self.append(LOGIN, level(42))
        s.tick()
        self.assertEqual(s.checks, {gem: True, "quest1.0": True})
        self.assertEqual((s.group, s.player["goal"]), (OTHER, "rage6"))
        self.assertEqual(list(s.items), ["Ring1"])
        s.mark(gem, False)
        self.assertEqual(self.open_session().checks, {"quest1.0": True})
        self.append(LOGIN, level(13, "Бета"))
        beta = self.open_session()
        self.assertEqual(beta.checks, {"quest1.1": True})
        self.assertEqual(beta.items["Ring2"]["name"], "Beta ring")

    def test_save_compare_second_ring_undo_and_remove(self):
        s = self.prepare()
        self.assertEqual(s.examine(ring())["tone"], "neutral")
        self.assertEqual(s.items, {})
        s.equip()
        s.examine(ring("Second", 15), second=True)
        s.equip()
        s = self.open_session()
        result = s.examine(ring("Better", 38), second=True)
        self.assertEqual((s.slot, result["tone"]), ("Ring2", "good"))
        self.assertIn(["15", "38", "+23"], [row[1:] for row in result["rows"]])
        self.assertEqual(s.items["Ring2"]["name"], "Second")
        s.equip()
        self.assertIsNone(s.comparison())
        self.assertEqual(self.open_session().items["Ring2"]["name"], "Better")
        s.restore()
        s.restore()  # Only one saved undo.
        self.assertEqual(self.open_session().items["Ring2"]["name"], "Second")
        s.remove("Ring1")
        self.assertNotIn("Ring1", self.open_session().items)
        s.restore()
        self.assertEqual(self.open_session().items["Ring1"]["name"], "First")

    def test_wake_equipping_and_undo_change_suggested_skill(self):
        s = self.prepare()
        self.assertEqual(s.skills[0]["name"], "Charged Slash")
        self.assertIn("Ready Stance", s.tip)
        s.examine(BOOTS)
        self.assertFalse(j.wake(s.items))
        s.equip()
        self.assertTrue(j.wake(s.items))
        self.assertEqual(self.open_session().skills[0]["name"], "Cyclone")
        s.restore()
        self.assertEqual(s.skills[0]["name"], "Charged Slash")
        self.assertNotIn("Boots1", self.open_session().items)

    def test_manual_variant_keeps_its_own_guidance_at_level_41(self):
        s = self.prepare()
        s.select(fixed=s.builds[-1]["path"])
        assert s.stage is not None
        self.assertEqual(s.stage["title"], "Endgame")
        self.assertEqual(s.tip, s.tips[0])
        self.assertIn("Trinity", s.tip)
        self.append(level(46))
        s.tick()
        s.select(fixed="")
        assert s.stage is not None
        self.assertEqual(s.stage["title"], "Lvl 46-65")
        self.assertNotIn("Bloodied Blade", s.tip)

    def test_bad_paste_does_not_equip_previous_candidate_or_bypass_requirements(self):
        s = self.prepare()
        s.examine(ring())
        s.equip()
        saved = s.path.read_bytes()
        s.examine(ring("Preview"))
        with self.assertRaises(ValueError):
            s.examine("unrelated clipboard")
        self.assertIsNone(s.comparison())
        with self.assertRaises(ValueError):
            s.equip()
        for text in (ring(req="Level 62"), ring(req="Level 11, 97 (unmet) Str"), ring() + "\nUnidentified"):
            s.examine(text)
            with self.assertRaises(ValueError):
                s.equip()
        self.assertEqual(s.path.read_bytes(), saved)
        self.assertEqual(s.items["Ring1"]["name"], "First")

    def test_import_loose_build_and_zip_as_distinct_packs(self):
        s = self.prepare()
        loose = self.root / "Other.build"
        loose.write_bytes(stage_data("Imported", OTHER))
        loose_group = session.import_pack([loose], self.packs)
        pack = self.archive(
            {
                "nested/one.build": stage_data(STAGES[1]),
                "../two.BUILD": stage_data(STAGES[0]),
                "readme.txt": b"not a stage",
                "folder/": b"",
            }
        )
        zip_group = session.import_pack([pack], self.packs)
        s.scan()
        self.assertEqual(len(s.groups), 4)
        self.assertNotEqual(loose_group, OTHER)
        self.assertNotEqual(zip_group, guides.SOURCE)
        self.assertEqual(s.groups[loose_group][0]["title"], "Imported")
        self.assertEqual([b["title"] for b in s.groups[zip_group]], list(STAGES[:2]))
        for b in s.groups[zip_group]:
            self.assertEqual(Path(b["path"]).parent, self.packs / zip_group.split("/")[0])
        self.assertFalse(list(self.root.rglob("two.BUILD")))
        self.assertEqual(loose.read_bytes(), stage_data("Imported", OTHER))
        s.select(group=zip_group)
        self.assertEqual(self.open_session().group, zip_group)

    def test_import_is_atomic_with_bad_build_zip_and_size_limits(self):
        good, bad = self.root / "good.build", self.root / "bad.build"
        good.write_bytes(stage_data())
        bad.write_bytes(b"{}")
        old = session.import_pack([good], self.packs).split("/")[0]
        archive = self.root / "corrupt.zip"
        archive.write_bytes(b"not a zip")
        for files in ([bad], [good, bad], [archive], [self.log], []):
            with self.assertRaises(ValueError):
                session.import_pack(files, self.packs)
        for entries in (
            {"no.txt": b"{}"},
            {"a.build": stage_data(), "b.build": b"bad"},
            {"large.build": b" " * (session.MAX_FILE + 1)},
            {f"{i}.build": stage_data() for i in range(81)},
        ):
            with self.assertRaises(ValueError):
                session.import_pack([self.archive(entries)], self.packs)
        self.assertEqual(list(self.packs.iterdir()), [self.packs / old])
        self.assertEqual((self.packs / old / "stage-01.build").read_bytes(), stage_data())

    def test_corrupt_profile_is_preserved_on_recovery(self):
        self.home.mkdir()
        profile = self.home / "profile.json"
        profile.write_bytes(b"truncated {")
        s = self.prepare()
        self.assertTrue(s.warning)
        s.mark("quest1.1", True)
        self.assertEqual(profile.read_bytes(), b"truncated {")
        self.assertEqual(self.open_session().checks, {"quest1.1": True})

    def test_damaged_item_preserves_original_and_reopens_recovery(self):
        s = self.prepare()
        s.items["Boots1"] = None
        s.save()
        original = s.path.read_bytes()
        recovered = self.open_session()
        self.assertTrue(recovered.warning)
        recovered.mark("quest2.0", True)
        self.assertEqual(s.path.read_bytes(), original)
        self.assertTrue(self.open_session().checks["quest2.0"])

    def test_reused_name_does_not_inherit_gear(self):
        s = self.prepare()
        s.examine(ring())
        s.equip()
        s.mark("quest1.0", True)
        self.append(LOGIN, level(2))
        s.tick()
        self.assertFalse(s.items or s.checks or s.undo)
        s.mark("quest2.0", True)
        self.assertEqual(self.open_session().checks, {"quest2.0": True})
        self.assertEqual(len(s.data["players"]), 2)


if __name__ == "__main__":
    unittest.main()
