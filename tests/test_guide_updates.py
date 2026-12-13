"""Versioned guide updates on disposable exports, synthetic logs and mocked HTTP only."""

import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import guide_updates as updates
import guides
import session

PAGE = "https://mobalytics.gg/poe-2/builds/synthetic-frost"
DOWNLOAD = "https://example.invalid/test-guide.zip"
EARLY, LATE, NEW = 1700000000, 1700000100, 1700000200


def stage(number, revision="old", **fields):
    span = ("1-23", "24-60", "61-100")[number - 1]
    return {
        "name": f"Lvl {span} - Example",
        "link": f"{PAGE}?variantId={number}",
        "author": "Sample",
        "description": f"{revision}-{number}",
        "skills": ["Metadata/Items/Gems/SkillGemSpark"],
        "passives": [f"node{number}"],
    } | fields


def archive(*rows):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as package:
        for i, row in enumerate(rows):
            package.writestr(f"stages/{i}.build", json.dumps(row, ensure_ascii=False))
    return data.getvalue()


def write(path, *rows, when=EARLY):
    data = archive(*rows) if path.suffix.casefold() == ".zip" else json.dumps(rows[0]).encode("utf-8-sig")
    path.write_bytes(data)
    os.utime(path, (when, when))
    return path


def descriptions(stages):
    return [s["description"] for s in stages]


def snapshot(state, field="active"):
    return [r["data"]["description"] for r in state[field]]


class GuideUpdateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.planner = self.root / "planner"
        self.home = self.root / "home"
        self.exports = self.root / "exports"
        self.planner.mkdir()
        self.exports.mkdir()
        self.log = self.root / "Client.txt"
        self.enterContext(patch("tracking.discover_log", side_effect=AssertionError("Game lookup")))
        self.fetch = self.enterContext(
            patch.object(updates.guide_fetch, "fetch", side_effect=AssertionError("Network"))
        )
        self.files = [write(self.planner / f"{i}.build", stage(i)) for i in (1, 2)]
        self.original = [guides.load_build(f) for f in self.files]
        self.active = self.original
        self.key = PAGE
        self.manager = updates.GuideUpdates(self.home)
        self.initial = self.manager.initial(self.key, self.original)
        self.hero("Alpha")

    def hero(self, name):
        with self.log.open("ab") as stream:
            for text in (
                "Connected to test.login.pathofexile2.com in 5ms.",
                f": {name} (Witch) is now level 33",
            ):
                stream.write(f"2026/01/02 12:34:56 1234 abcd [INFO Client 42] {text}\r\n".encode())

    def session(self):
        return session.Session(self.home, self.planner, self.log)

    def check(self, source=None, *, auto=True, force=True):
        state = self.manager.states.get(self.key, self.initial)
        return updates.check_source(
            self.manager.root, self.active, state, source=source, auto=auto, force=force
        )

    def commit(self, proposal):
        self.active = self.manager.save(proposal)
        return self.active

    def action(self, what):
        self.active = self.manager.action(self.key, what)
        return self.active

    def restart(self):
        groups = {self.key: [guides.load_build(f) for f in self.files]}
        self.manager = updates.GuideUpdates(self.home)
        self.manager.restore(groups)
        self.assertFalse(self.manager.errors)
        self.active = groups[self.key]
        return self.manager.states[self.key]

    def test_same_mobalytics_build_matches_author_and_page_across_variant_links(self):
        other_url = PAGE.replace("https://", "https://www.") + "/?view=activeVariantId%2C1"
        rows = (stage(2, "new"), stage(1, "new", author=" SAMPLE ", link=other_url))
        path = write(self.exports / "Example.zip", *rows)
        before = {p: p.read_bytes() for p in [*self.files, path]}
        source = updates.local_file(path)
        initial = deepcopy(self.initial)
        old = deepcopy(self.original)
        proposal = self.check(source)
        self.assertEqual(self.initial, initial)
        self.assertEqual(self.original, old)
        self.assertFalse(self.manager.root.exists())
        self.assertEqual(snapshot(proposal), ["new-1", "new-2"])
        self.assertEqual(snapshot(proposal, "previous"), ["old-1", "old-2"])
        active = self.commit(proposal)
        self.assertEqual([r["path"] for r in active], [r["path"] for r in self.original])
        self.assertTrue(all(s.get("updated_export") and s["profile"] == "generic" for s in active))
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertEqual(snapshot(self.restart()), ["new-1", "new-2"])

    def test_different_author_page_or_mixed_zip_cannot_change_an_existing_subscription(self):
        seed = write(self.exports / "accepted.zip", stage(1, "ok"), stage(2, "ok"))
        self.commit(self.check(updates.local_file(seed)))
        previous = deepcopy(self.manager.states)
        for row in (
            stage(1, author="Another"),
            stage(1, link=PAGE + "-other"),
            stage(1, link=""),
            stage(1, author=""),
        ):
            for suffix in ("zip", "build"):
                path = write(self.exports / f"other.{suffix}", row, stage(2))
                with (
                    self.subTest(source=suffix, author=row["author"], link=row["link"]),
                    self.assertRaises(ValueError),
                ):
                    self.check(updates.local_file(path))
                self.assertEqual(self.manager.states, previous)
        self.assertEqual(self.restart(), previous[self.key])

    def test_subscription_needs_an_unambiguous_export_with_author_and_link(self):
        for fields in ({"author": ""}, {"link": ""}):
            raw = guides.parse_build(stage(1, **fields), self.root / "bad.build")
            with self.assertRaises(ValueError):
                self.manager.initial(self.key, [raw])
        with self.assertRaises(ValueError):
            self.manager.initial(self.key, [])

    def test_confirm_then_undo_preserves_previous_snapshot_and_pauses_updates(self):
        path = write(self.exports / "new.zip", stage(1, "new"), stage(2), stage(3, "added"))
        proposal = self.check(updates.local_file(path), auto=False)
        self.assertEqual(snapshot(proposal), ["old-1", "old-2"])
        self.assertEqual(snapshot(proposal, "candidate"), ["new-1", "old-2", "added-3"])
        self.assertTrue(proposal["changes"])
        self.assertFalse(proposal["risks"])
        self.commit(proposal)
        before = self.restart()
        self.assertEqual(snapshot(before, "candidate"), snapshot(proposal, "candidate"))
        self.assertEqual(descriptions(self.action("apply")), ["new-1", "old-2", "added-3"])
        active = self.restart()
        self.assertNotIn("candidate", active)
        self.assertTrue(active["summary"])
        self.assertEqual(snapshot(active, "previous"), ["old-1", "old-2"])
        self.assertEqual(descriptions(self.action("undo")), ["old-1", "old-2"])
        restored = self.restart()
        self.assertTrue(restored["paused"])
        self.assertEqual(snapshot(restored, "previous"), ["new-1", "old-2", "added-3"])
        self.assertNotIn("candidate", restored)
        self.assertEqual(self.check(force=False), restored)

    def test_partial_duplicate_or_lost_section_never_applies_automatically(self):
        for n, rows in enumerate(
            (
                (stage(1, "new"),),
                (stage(1), stage(1, "duplicate"), stage(2)),
                (stage(1), stage(2, skills=[])),
                (stage(1), stage(2, passives=[])),
                (stage(1), stage(2, name="Lvl 30-60 - Example")),
            )
        ):
            with self.subTest(case=n):
                path = write(self.exports / f"incomplete{n}.zip", *rows)
                pending = self.check(updates.local_file(path))
                self.assertTrue(pending["risks"])
                self.assertIn("candidate", pending)
                self.assertEqual(snapshot(pending), ["old-1", "old-2"])
                self.assertNotIn("previous", pending)
                self.commit(pending)
                saved = self.restart()
                self.assertEqual(snapshot(saved), ["old-1", "old-2"])
                repeat = self.check(force=False)
                self.assertEqual(repeat["candidate"], saved["candidate"])
                self.assertEqual(repeat["risks"], saved["risks"])

    def test_single_build_replaces_only_the_named_stage(self):
        path = write(self.exports / "part.build", stage(2, "new"))
        result = self.commit(self.check(updates.local_file(path)))
        self.assertEqual(result[0], self.original[0])
        self.assertEqual(descriptions(result), ["old-1", "new-2"])
        self.assertEqual(result[1]["path"], self.original[1]["path"])
        write(path, stage(3, "unrelated"), when=LATE)
        with self.assertRaises(ValueError):
            self.check()
        self.assertEqual(snapshot(self.restart()), ["old-1", "new-2"])

    def test_numbered_download_wins_and_removed_copy_never_causes_an_older_replacement(self):
        primary = write(self.exports / "Build.zip", stage(1), stage(2))
        extra = write(self.exports / "Build (1).zip", stage(1, "fresh"), stage(2, "fresh"), when=LATE)
        write(self.exports / "Similar Build (2).zip", stage(1, "other"), stage(2, "other"), when=NEW)
        self.commit(self.check(updates.local_file(primary)))
        self.assertEqual(descriptions(self.active), ["fresh-1", "fresh-2"])
        extra.unlink()
        with self.assertRaises(ValueError):
            self.check()
        self.action("pause")
        self.assertTrue(self.restart()["paused"])
        self.assertEqual(snapshot(self.check(force=False)), ["fresh-1", "fresh-2"])
        self.action("resume")
        self.assertFalse(self.restart()["paused"])
        with self.assertRaises(ValueError):
            self.check(force=False)
        self.assertEqual(snapshot(self.restart()), ["fresh-1", "fresh-2"])
        write(primary, stage(1, "latest"), stage(2, "latest"), when=NEW)
        self.commit(self.check(force=False))
        self.assertEqual(descriptions(self.active), ["latest-1", "latest-2"])

    def test_folder_ignores_other_guides_and_keeps_age_bound_for_temporarily_missing_stage(self):
        write(self.exports / "first.build", stage(1, "new"), when=LATE)
        second = write(self.exports / "second.build", stage(2, "new"), when=LATE)
        write(self.exports / "third.build", stage(3, author="Not Sample"), when=NEW)
        write(self.exports / "other.build", stage(1, link=PAGE + "-other"), when=NEW)
        write(self.exports / "archive.zip", stage(1), stage(2))
        self.commit(self.check(updates.directory(self.exports)))
        self.assertEqual(descriptions(self.active), ["new-1", "new-2"])
        with patch.object(updates, "_read", side_effect=AssertionError("Unchanged files were reread")):
            self.assertEqual(snapshot(self.check(force=False)), ["new-1", "new-2"])
        write(second, stage(2, "old"), when=EARLY)
        with self.assertRaises(ValueError):
            self.check()
        second.unlink()
        incomplete = self.check(force=False)
        self.assertTrue(incomplete["risks"])
        self.commit(incomplete)
        self.restart()
        write(second, stage(2, "old"), when=EARLY)
        with self.assertRaises(ValueError):
            self.check(force=False)
        self.assertEqual(snapshot(self.restart()), ["new-1", "new-2"])
        write(second, stage(2, "latest"), when=NEW)
        self.commit(self.check(force=False))
        self.assertEqual(descriptions(self.active), ["new-1", "latest-2"])

    def test_mocked_remote_conditional_request_preserves_unapplied_candidate_and_source(self):
        validators = {"etag": '"sample-v2"'}
        self.fetch.side_effect = None
        self.fetch.return_value = {
            "status": "changed",
            "filename": "test-guide.zip",
            "data": archive(stage(2), stage(1, "v2")),
            "validators": validators,
        }
        with patch.object(updates.guide_fetch, "validate", side_effect=lambda x: x):
            proposal = self.check(updates.remote("  " + DOWNLOAD + "  "), auto=False)
            self.fetch.assert_called_once_with(DOWNLOAD, None)
            self.commit(proposal)
            state = self.restart()
            self.fetch.return_value = {
                "status": "unchanged",
                "filename": "test-guide.zip",
                "data": None,
                "validators": validators,
            }
            unchanged = self.check(force=False)
            self.fetch.assert_called_with(DOWNLOAD, validators)
            self.assertEqual(unchanged["candidate"], state["candidate"])
            self.assertEqual(unchanged["active"], state["active"])
            self.action("pause")
            self.fetch.reset_mock()
            self.assertEqual(self.check(force=False), self.manager.states[self.key])
            self.fetch.assert_not_called()
            self.action("resume")
            self.action("mode")
            self.assertTrue(self.manager.states[self.key]["auto"])
            self.fetch.side_effect = ValueError("No new data")
            with self.assertRaises(ValueError):
                self.check(force=False)
            self.assertEqual(self.restart()["candidate"], state["candidate"])
            self.action("forget")
            final = self.restart()
            self.assertTrue(final["paused"])
            self.assertNotIn("source", final)
            self.assertNotIn("candidate", final)
            self.assertEqual(snapshot(final), ["old-1", "old-2"])

    def test_mocked_remote_build_does_not_erase_sibling_and_rejects_substitution(self):
        self.fetch.side_effect = None
        with patch.object(updates.guide_fetch, "validate", side_effect=lambda x: x):
            source = updates.remote("https://example.invalid/update.build")

            def answer(entry):
                return {
                    "status": "changed",
                    "data": json.dumps(entry).encode(),
                    "filename": "part.build",
                    "validators": {},
                }

            self.fetch.return_value = answer(stage(2, "fresh"))
            self.commit(self.check(source))
            self.fetch.return_value = answer(stage(2, "bad", author="Other"))
            with self.assertRaises(ValueError):
                self.check()
            self.assertEqual(snapshot(self.restart()), ["old-1", "fresh-2"])

    def test_atomic_write_failures_preserve_disk_and_in_memory_versions(self):
        path = write(self.exports / "part.build", stage(1, "fresh"))
        self.commit(self.check(updates.local_file(path), auto=False))
        saved = deepcopy(self.manager.states)
        files = {p: p.read_bytes() for p in self.manager.root.iterdir()}
        self.assertEqual(len(files), 1)
        for failure in (
            patch.object(updates.os, "fsync", side_effect=OSError("write failed")),
            patch.object(Path, "replace", side_effect=PermissionError("in use")),
        ):
            with failure, self.assertRaises(OSError):
                self.action("apply")
            self.assertEqual(self.manager.states, saved)
            self.assertEqual({p: p.read_bytes() for p in self.manager.root.iterdir()}, files)
            self.assertEqual(self.restart(), saved[self.key])
        self.assertEqual(descriptions(self.action("apply")), ["fresh-1", "old-2"])

    def test_corrupt_snapshot_falls_back_to_original_and_is_not_overwritten(self):
        path = write(self.exports / "part.build", stage(2, "new"))
        self.commit(self.check(updates.local_file(path)))
        state_file = next(self.manager.root.glob("*.json"))
        state_file.write_bytes(b"{broken")
        restored = self.session()
        self.assertTrue(restored.updates.errors)
        self.assertTrue(restored.bad)
        self.assertEqual(descriptions(restored.groups[self.key]), ["old-1", "old-2"])
        self.assertEqual(state_file.read_bytes(), b"{broken")

    def test_unchanged_content_and_truncated_zip_do_not_consume_the_rollback(self):
        path = write(self.exports / "same.zip", stage(1, "new"), stage(2))
        self.commit(self.check(updates.local_file(path)))
        write(path, stage(2), stage(1, "new"), when=LATE)
        same = self.check(force=False)
        self.assertNotIn("candidate", same)
        self.assertEqual(snapshot(same), ["new-1", "old-2"])
        self.assertEqual(snapshot(same, "previous"), ["old-1", "old-2"])
        self.commit(same)
        path.write_bytes(archive(stage(1, "next"), stage(2))[:-20])
        os.utime(path, (NEW, NEW))
        with self.assertRaises(ValueError):
            self.check(force=False)
        self.assertEqual(self.restart(), same)
        self.assertEqual(descriptions(self.action("undo")), ["old-1", "old-2"])

    def test_snapshot_cannot_change_guide_identity_on_write_or_restart(self):
        path = write(self.exports / "new.build", stage(1, "new"))
        self.commit(self.check(updates.local_file(path)))
        saved = deepcopy(self.manager.states[self.key])
        wrong = deepcopy(saved)
        for row in wrong["active"]:
            row["data"]["author"] = "Wrong"
        with self.assertRaises(ValueError):
            self.manager.save(wrong)
        self.assertEqual(self.restart(), saved)
        state_file = next(self.manager.root.glob("*.json"))
        state_file.write_text(json.dumps(wrong), encoding="utf-8")
        restored = self.session()
        self.assertTrue(restored.updates.errors)
        self.assertNotIn(self.key, restored.updates.states)
        self.assertEqual(descriptions(restored.groups[self.key]), ["old-1", "old-2"])

    def test_subscription_for_copied_pack_never_replaces_the_separate_planner_group(self):
        seed = write(self.exports / "copy.zip", stage(1), stage(2))
        imported = session.import_pack([seed], self.home / "guides")
        user = self.session()
        user.select(group=imported, fixed=user.groups[imported][1]["path"])
        fixed = user.player["fixed"]
        initial = user.updates.initial(imported, user.groups[imported])
        update = write(self.exports / "copy (1).zip", stage(1, "new"), stage(2, "new"), when=LATE)
        draft = updates.check_source(
            user.updates.root, user.groups[imported], initial, source=updates.local_file(seed), auto=True
        )
        user.updates.save(draft)
        update.unlink()
        again = self.session()
        self.assertEqual(again.group, imported)
        self.assertEqual(again.description, "new-2")
        assert again.fixed is not None
        self.assertEqual(again.fixed["path"], fixed)
        self.assertEqual(descriptions(again.groups[self.key]), ["old-1", "old-2"])
        self.assertEqual(guides.load_build(fixed)["description"], "old-2")
        self.assertEqual(set(again.updates.states), {imported})

    def test_shared_update_preserves_each_hero_selection_and_fixed_stage_on_restart(self):
        seed = write(self.exports / "Other.zip", stage(1, "other", link=PAGE + "-other"))
        other = session.import_pack([seed], self.home / "guides")
        user = self.session()
        fixed = user.groups[self.key][0]["path"]
        user.select(group=self.key, fixed=fixed)
        self.assertEqual(user.description, "old-1")
        self.hero("Beta")
        self.assertTrue(user.tick())
        user.select(group=other, fixed="")
        self.assertEqual(user.description, "other-1")
        fresh = write(self.exports / "new.zip", stage(1, "fresh"), stage(2, "fresh"))
        self.commit(self.check(updates.local_file(fresh)))
        user.scan()
        user.refresh()
        self.assertEqual((user.group, user.description), (other, "other-1"))
        self.hero("Alpha")
        self.assertTrue(user.tick())
        self.assertEqual((user.group, user.description), (self.key, "fresh-1"))
        self.assertIsNotNone(user.fixed)
        again = self.session()
        self.assertEqual((again.group, again.description), (self.key, "fresh-1"))
        assert again.fixed is not None
        self.assertEqual(again.fixed["path"], fixed)
        self.assertEqual(again.data["players"]["beta"]["group"], other)
        self.assertEqual(again.updates.states[self.key]["active"][0]["key"], fixed)


if __name__ == "__main__":
    unittest.main()
