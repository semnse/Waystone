"""Synthetic client events only. Tests never touch the player's game or real log."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import tracking


def event(message, *, pid=10, kind="INFO", clock="12:34:56"):
    return f"2026/01/02 {clock} 123456 3ef23181 [{kind} Client {pid}] {message}\r\n".encode()


def level(name="Demo", number=41, char_class="Master at Arms", **kwargs):
    return event(f": {name} ({char_class}) is now level {number}", **kwargs)


def skill(key, label="Attribute", refund=False, **kwargs):
    action = "unallocated" if refund else "allocated"
    return event(f"Successfully {action} passive skill id: {key}, name: {label}", **kwargs)


def scene(name, **kwargs):
    return event(f"[SCENE] Set Source [{name}]", **kwargs)


OPEN = b"2026/01/02 12:34:56 ***** LOG FILE OPENING *****\r\n"
LOGIN = event("Connected to example.login.pathofexile2.com in 21ms.")
CLOSE = event("Closing game gracefully", clock="12:56:00")
REWARD = event(": You have received 2 Weapon Set Passive Skill Points.")
AREA = event('Generating level 40 area "G3_8" with seed 42', kind="DEBUG")
LOADED = event("[LOADING SCREEN] (The Drowned City) Duration = 2.46405 seconds")


class TrackerTests(unittest.TestCase):
    def test_genesis_is_not_a_character_or_core_atlas_node(self):
        s = self.feed(
            OPEN,
            LOGIN,
            level(),
            skill("BrequelTreeRings23", "Hand in the Grave"),
            skill("BrequelTreeBelts1_"),
            skill("duelist102", "Reduced Movement Penalty"),
        )
        self.assertEqual(set(s["passives"]), {"duelist102"})
        self.assertFalse(s["atlas_log"])

    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=ROOT / "tests")
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "Client.txt"
        self.tracker = tracking.Tracker(self.path)

    def feed(self, *records):
        with self.path.open("ab") as file:
            file.writelines(records)
        return self.tracker.poll()

    def test_atlas_events_are_not_hero_passives_and_respect_refunds_and_rotation(self):
        before = self.feed(
            OPEN,
            skill("RedCityNotable1", "Civil Turmoil"),
            LOGIN,
            level(),
            skill("ordinary", "Civil Turmoil"),
            skill("RedTowerNotable_", "Spires"),
            event(": Another: Successfully allocated passive skill id: YellowBiomeMultichoice4, name: Test"),
        )
        self.assertEqual(set(before["atlas_log"]), {39067, 33910})
        self.assertEqual(before["passives"], {"ordinary": "Civil Turmoil"})
        after = self.feed(skill("RedCityNotable1", "Civil Turmoil", True))
        self.assertFalse(after["atlas_log"][39067][0])
        self.assertTrue(before["atlas_log"][39067][0])
        self.path.write_bytes(OPEN)
        self.assertEqual(self.tracker.poll()["atlas_log"], {})

    def test_area_level_is_separate_and_acts_are_not_zones(self):
        before = self.feed(OPEN, LOGIN, AREA, scene("(null)"), scene("Act 3"))
        self.assertEqual((before["level"], before["area_level"], before["zone"]), (0, 40, ""))
        result = self.feed(
            scene("The Drowned City"), LOADED, scene("Act 3"), scene("(unknown)"), level(), CLOSE
        )
        self.assertEqual(result["level"], 41)
        self.assertEqual(result["character_class"], "Master at Arms")
        self.assertEqual((result["area_id"], result["area_level"]), ("G3_8", 40))
        self.assertEqual(result["zone"], "The Drowned City")
        self.assertEqual(result["visited"], ["The Drowned City"])
        self.assertEqual(result["last_event"], "2026/01/02 12:56:00")
        self.assertIs(result["online"], False)
        self.assertEqual(len(result["history"]), 3)
        self.assertIn("Игра закрыта", result["history"][0])

    def test_allocate_refund_reallocate_and_duplicate_names(self):
        initial = self.feed(
            level(number=20, char_class="Duelist"), skill("first_1"), skill("second__"), skill("second__")
        )
        self.assertEqual(initial["passives"], {"first_1": "Attribute", "second__": "Attribute"})
        removed = self.feed(skill("first_1", refund=True), skill("unseen", refund=True))
        self.assertEqual(removed["passives"], {"second__": "Attribute"})
        again = self.feed(skill("first_1", "Weapon Mastery: Determination"), level())
        self.assertEqual(again["passives"]["first_1"], "Weapon Mastery: Determination")
        self.assertEqual(again["character_class"], "Master at Arms")
        self.assertEqual(initial["level"], 20)

    def test_chat_cannot_forge_events_and_history_is_bounded(self):
        self.feed(level(), *[skill(f"id{n}") for n in range(13)])
        before = self.tracker.poll()
        self.assertEqual(len(before["history"]), 10)
        for prefix in ("#User: ", "@From Player: ", "$User: ", ": User: ", "User: "):
            for content in (
                ": Fake (Duelist) is now level 99",
                "Successfully allocated passive skill id: fake, name: Secret",
                "Closing game gracefully",
                "[SCENE] Set Source [Fiction]",
                ": You have received 2 Passive Skill Points.",
                'Generating level 99 area "Bogus" with seed 1',
            ):
                self.feed(event(prefix + content))
        result = self.feed(
            event(": You have received 2 private messages."),
            event(": Fake (Duelist) is now level 99 — message"),
            event(": Fake (Duelist) is now level 999"),
            b"invalid header: Fake (Duelist) is now level 50\n",
        )
        self.assertEqual(before, result)
        self.assertIsNone(result["online"])

    def test_split_utf8_and_partial_lines_are_read_once(self):
        data = level("Герой")
        split = data.index("Г".encode()) + 1
        first = self.feed(b"\xef\xbb\xbf" + data[:split])
        self.assertEqual(first["name"], "")
        self.assertEqual(first, self.tracker.poll())
        self.assertEqual(first, self.feed(data[split:-1]))
        complete = self.feed(data[-1:], b"\xff\n")
        self.assertEqual(complete["name"], "Герой")
        self.assertEqual(len(complete["history"]), 1)
        self.assertEqual(complete, self.tracker.poll())

    def test_restart_queues_events_until_same_character_levels(self):
        self.feed(level(number=40), skill("first"), CLOSE)
        pending = self.feed(OPEN, LOGIN, AREA, LOADED, skill("second"), REWARD)
        self.assertFalse(pending["character_confirmed"])
        self.assertEqual((pending["name"], pending["level"]), ("Demo", 40))
        self.assertEqual(pending["pending_count"], 1)
        self.assertEqual(pending["passives"], {"first": "Attribute"})
        self.assertIsNone(pending["online"])
        confirmed = self.feed(level())
        self.assertTrue(confirmed["character_confirmed"])
        self.assertEqual(confirmed["pending_count"], 0)
        self.assertEqual(set(confirmed["passives"]), {"first", "second"})
        self.assertEqual(confirmed["visited"], ["The Drowned City"])
        self.assertEqual(
            confirmed["rewards"], ["The Drowned City · You have received 2 Weapon Set Passive Skill Points."]
        )
        self.assertEqual(confirmed, tracking.Tracker(self.path).poll())

    def test_new_character_and_pid_do_not_inherit_another_tree(self):
        self.feed(level(), skill("first"), scene("Town"), REWARD)
        other = self.feed(LOGIN, skill("other"), level("Other", 2, "Warrior"))
        self.assertEqual(other["passives"], {"other": "Attribute"})
        self.assertEqual((other["rewards"], other["visited"]), ([], []))
        self.assertFalse(self.feed(skill("second", pid=42))["character_confirmed"])
        original = self.feed(level(number=42, pid=42))
        self.assertEqual(set(original["passives"]), {"first", "second"})
        self.assertEqual(original["visited"], ["Town"])

    def test_reused_name_starts_a_fresh_profile_from_first_lower_level(self):
        self.assertEqual(self.tracker.poll()["incarnation"], "")
        old = self.feed(OPEN, LOGIN, level(), skill("old"), scene("Town"), REWARD)
        self.assertEqual(old["incarnation"], "")
        same = self.feed(LOGIN, level(clock="13:00:00"))
        self.assertEqual(same["incarnation"], "")
        pending = self.feed(LOGIN, scene("The Riverbank"), skill("spell_suppression11+"))
        self.assertEqual(pending["incarnation"], "")
        self.tracker.confirm_character("Demo")
        self.assertEqual(self.tracker.poll()["incarnation"], "")
        created = self.feed(level("Demo", 2, "Duelist", clock="13:01:02"))
        first_drop = "2026/01/02 13:01:02"
        self.assertEqual(created["incarnation"], first_drop)
        self.assertEqual(created["passives"], {"spell_suppression11+": "Attribute"})
        self.assertEqual(created["visited"], ["The Riverbank"])
        self.assertEqual(created["rewards"], [])
        self.assertEqual(old["incarnation"], "")
        later = self.feed(level("Demo", 3, "Duelist", clock="13:02:03"))
        self.assertEqual(later["incarnation"], first_drop)
        self.assertEqual(later, self.tracker.poll())
        self.assertEqual(later, tracking.Tracker(self.path).poll())

    def test_incarnation_is_per_name_and_requires_evidence_in_current_log(self):
        self.path.write_bytes(OPEN + level() + LOGIN + level(number=2, clock="13:01:02"))
        first = self.tracker.poll()
        self.assertEqual(first["incarnation"], "2026/01/02 13:01:02")
        other = self.feed(LOGIN, level("Other", 2, clock="13:02:00"))
        self.assertEqual(other["incarnation"], "")
        self.feed(LOGIN)
        self.tracker.confirm_character("Demo")
        self.assertEqual(self.tracker.poll()["incarnation"], first["incarnation"])
        back = self.feed(level("Demo", 4, clock="13:03:00"))
        self.assertEqual(back["incarnation"], first["incarnation"])
        self.assertEqual(back, tracking.Tracker(self.path).poll())
        self.path.write_bytes(OPEN + level(number=4, clock="13:03:00"))
        truncated = self.tracker.poll()
        self.assertEqual(truncated["incarnation"], "")
        self.assertEqual(truncated, tracking.Tracker(self.path).poll())

    def test_manual_confirmation_is_temporary_and_correctable(self):
        self.feed(level(), skill("first"), LOGIN, skill("other"))
        self.tracker.confirm_character("Demo")
        manual = self.feed(skill("other2"))
        self.assertTrue(manual["character_confirmed"])
        self.assertEqual(set(manual["passives"]), {"first", "other", "other2"})
        self.assertEqual(manual["pending_count"], 0)
        replay = tracking.Tracker(self.path).poll()
        self.assertFalse(replay["character_confirmed"])
        self.assertEqual(replay["pending_count"], 2)
        actual = self.feed(level("Other", 2, "Warrior"))
        self.assertEqual(set(actual["passives"]), {"other", "other2"})
        self.assertEqual(set(self.feed(LOGIN, level(number=42))["passives"]), {"first"})

    def test_manual_confirmation_commits_in_memory_for_next_session(self):
        self.feed(skill("first"), scene("Town"), REWARD)
        self.tracker.confirm_character("Demo")
        pending = self.feed(LOGIN, skill("second"))
        self.assertFalse(pending["character_confirmed"])
        self.assertEqual(set(pending["passives"]), {"first"})
        self.assertEqual(pending["visited"], ["Town"])
        result = self.feed(level())
        self.assertEqual(set(result["passives"]), {"first", "second"})
        with self.assertRaises(ValueError):
            self.tracker.confirm_character("Other")

    def test_unconfirmed_previous_login_cannot_leak_into_current_one(self):
        result = self.feed(LOGIN, scene("Town"), REWARD, skill("unknown"), LOGIN, level(), skill("normal"))
        self.assertEqual(set(result["passives"]), {"normal"})
        self.assertEqual(result["visited"], [])
        self.assertEqual(result["rewards"], [])

    def test_visited_orders_by_latest_visit_and_rewards_keep_their_zone(self):
        result = self.feed(
            level(),
            AREA,
            LOADED,
            REWARD,
            scene("Town"),
            event(": You have received 30 Spirit."),
            scene("The Drowned City"),
        )
        self.assertEqual(result["visited"], ["Town", "The Drowned City"])
        self.assertEqual(result["rewards"][-1], "Town · You have received 30 Spirit.")
        self.assertEqual((result["area_id"], result["area_level"]), ("", 0))
        result["visited"].clear()
        result["rewards"].clear()
        result["history"].append("fake")
        result["passives"]["fake"] = "Fake"
        self.assertEqual(self.tracker.poll(), tracking.Tracker(self.path).poll())

    def test_missing_rotated_truncated_and_regrown_log(self):
        self.assertTrue(self.tracker.poll()["error"])
        self.assertEqual(self.feed(level(), skill("first"))["error"], "")
        old = self.path.with_suffix(".old")
        self.path.rename(old)
        missing = self.tracker.poll()
        self.assertTrue(missing["error"])
        self.assertEqual(missing["level"], 41)
        new = self.feed(level("Other", 3), skill("other"))
        self.assertEqual((new["name"], new["error"]), ("Other", ""))
        self.assertEqual(set(new["passives"]), {"other"})
        self.path.write_bytes(level("Fresh", 5) + skill("fresh") + skill("fresh2"))
        self.assertEqual(set(self.tracker.poll()["passives"]), {"fresh", "fresh2"})
        self.path.write_bytes(b"")
        reset = self.tracker.poll()
        self.assertEqual((reset["name"], reset["level"], reset["history"]), ("", 0, []))

    def test_discover_finds_standalone_and_split_steam_library(self):
        base = self.path.parent
        standalone = base / "Grinding Gear Games" / "Path of Exile 2" / "logs" / "Client.txt"
        standalone.parent.mkdir(parents=True)
        standalone.touch()
        steam = base / "Steam" / "steamapps"
        steam.mkdir(parents=True)
        library = base / "second library"
        name = str(library).replace("\\", "\\\\")
        (steam / "libraryfolders.vdf").write_text(
            f'"libraryfolders"\n{{\n   "0"\n   {{\n     "path"    "{name}"\n   }}\n}}',
            encoding="utf-8",
        )
        client = library / "steamapps" / "common" / "Path of Exile 2" / "logs" / "Client.txt"
        with (
            patch.dict(os.environ, {"ProgramFiles(x86)": str(base), "ProgramFiles": str(base)}),
            patch.object(tracking, "_steam_roots", return_value=[]),
        ):
            self.assertEqual(tracking.discover_log(), standalone)
            client.parent.mkdir(parents=True)
            client.touch()
            os.utime(standalone, (1_000_000, 1_000_000))
            self.assertEqual(tracking.discover_log(), client)


if __name__ == "__main__":
    unittest.main()
