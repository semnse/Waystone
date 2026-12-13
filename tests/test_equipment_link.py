"""Имитируем версии одного файла в памяти. Ни каталогов PoB, ни настоящих профилей."""

import ctypes
import io
import json
import os
import stat
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import character_file
from equipment_link import EquipmentLink

CONTEXT = ("Демо", 1, "start")
FILE = Path("X:/example/export.json" if os.name == "nt" else "/example/export.json")


def response(life=10, level=42, name="ДЕМО", league="Test", **other):
    item = {
        "realm": "poe2",
        "inventoryId": "Ring",
        "identified": True,
        "rarity": "Rare",
        "name": "Synthetic",
        "baseType": "Test Ring",
        "explicitMods": [f"+{life} to maximum Life"],
    }
    char = {"name": name, "league": league, "level": level, "equipment": [item]} | other
    return json.dumps({"character": char}).encode()


class Stream(io.BytesIO):
    def fileno(self):
        return 42


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.link = EquipmentLink()
        self.raw = response()
        self.info = SimpleNamespace(
            st_dev=2,
            st_ino=4,
            st_mtime_ns=1,
            st_ctime_ns=2,
            st_size=len(self.raw),
            st_mode=stat.S_IFREG,
            st_nlink=1,
            st_file_attributes=0,
        )
        if os.name == "nt":
            self.drive = self.enterContext(
                patch.object(ctypes.windll.kernel32, "GetDriveTypeW", return_value=3)
            )
        self.metadata = self.enterContext(patch.object(Path, "lstat", return_value=self.info))
        self.handle = self.enterContext(patch.object(os, "fstat", return_value=self.info))
        self.opened = self.enterContext(
            patch.object(Path, "open", side_effect=lambda _mode: Stream(self.raw))
        )
        self.data = character_file.preview(self.raw)

    def change(self, new):
        self.raw = new
        self.info.st_size = len(new)
        self.info.st_mtime_ns += 1

    def start(self):
        self.link.bind(FILE, self.data, CONTEXT)
        self.assertEqual(self.link.path, FILE)
        self.assertIsNone(self.link.pending)
        self.opened.assert_called_once_with("rb")

    def poll(self):
        return self.link.poll(CONTEXT)

    def test_wait_for_two_matching_observations_and_read_only_once(self):
        self.assertFalse(self.poll())
        self.start()
        for _ in range(5):
            self.assertFalse(self.poll())
        self.change(b"")
        self.assertFalse(self.poll())
        self.change(b'{"character":')
        self.assertFalse(self.poll())
        self.change(response(35))
        self.assertFalse(self.poll())
        self.assertEqual(self.opened.call_count, 1)
        self.assertTrue(self.poll())
        self.assertEqual(self.link.pending, character_file.preview(self.raw))
        for _ in range(5):
            self.assertFalse(self.poll())
        self.assertEqual(self.opened.call_count, 2)
        self.assertEqual(self.data["items"]["Ring1"]["stats"], {"life": 10})

    def test_rebind_acknowledges_only_equipment_and_deduplicates(self):
        self.start()
        self.change(response(20))
        self.assertFalse(self.poll())
        self.assertTrue(self.poll())
        proposal = self.link.pending
        assert proposal is not None
        self.link.bind(FILE, proposal, CONTEXT)
        self.assertIsNone(self.link.pending)
        self.change(response(20, level=43, skills=[{"irrelevant": 123}]))
        self.assertFalse(self.poll())
        self.assertFalse(self.poll())
        self.assertIsNone(self.link.pending)
        self.change(response(30, level=42))
        self.assertFalse(self.poll())
        self.assertFalse(self.poll())
        self.assertIsNone(self.link.pending)

    def test_foreign_incomplete_and_stale_data_invalidate_pending(self):
        self.start()
        self.change(response(11))
        self.poll()
        self.assertTrue(self.poll())
        for index, invalid in enumerate(
            [
                response(12, name="Другой"),
                response(13, league="Other"),
                response(14, level=41),
                response(15, league=""),
                b'{"characters":[]}',
                b'{"error": true}',
                b"{",
                b"",
            ]
        ):
            self.change(invalid)
            self.assertEqual(self.poll(), index == 0)
            self.assertFalse(self.poll())
            self.assertIsNone(self.link.pending)
            reads = self.opened.call_count
            self.assertFalse(self.poll())
            self.assertEqual(self.opened.call_count, reads)
        self.change(response(50))
        self.assertFalse(self.poll())
        self.assertTrue(self.poll())

    def test_context_and_explicit_clear_forget_everything(self):
        self.start()
        self.change(response(11))
        self.poll()
        self.poll()
        self.assertTrue(self.link.poll(("Демо", 1, "another-session")))
        self.assertIsNone(self.link.path)
        self.assertIsNone(self.link.pending)
        self.assertFalse(self.poll())
        self.link.bind(FILE, character_file.preview(self.raw), CONTEXT)
        self.link.clear()
        self.assertIsNone(self.link.path)
        self.assertFalse(self.poll())

    def test_manual_bind_requires_the_same_preview_a_named_hero_and_league(self):
        for context in ((), (None,), ("Другой",), ("Дем",)):
            with self.assertRaises(ValueError):
                self.link.bind(FILE, self.data, context)
        self.change(response(25))
        with self.assertRaisesRegex(ValueError, "изменился"):
            self.link.bind(FILE, self.data, CONTEXT)
        self.change(response(league=""))
        with self.assertRaisesRegex(ValueError, "лигу"):
            self.link.bind(FILE, character_file.preview(self.raw), CONTEXT)
        self.assertIsNone(self.link.path)

    def test_unsafe_network_relative_and_non_json_paths_are_not_opened(self):
        for path in (
            Path("//invalid.example/share/export.json"),
            Path("relative.json"),
            FILE.with_suffix(".xml"),
            FILE.parent / ".." / "export.json",
            FILE.with_name("unsafe:stream.json"),
        ):
            with self.assertRaises(ValueError):
                self.link.bind(path, self.data, CONTEXT)
        if os.name == "nt":
            self.drive.return_value = 4
            with self.assertRaises(ValueError):
                self.link.bind(FILE, self.data, CONTEXT)
        self.opened.assert_not_called()

    def test_symlinks_reparse_points_hardlinks_and_directories_are_rejected(self):
        for mode, flags, links in (
            (stat.S_IFLNK, 0, 1),
            (stat.S_IFREG, stat.FILE_ATTRIBUTE_REPARSE_POINT, 1),
            (stat.S_IFREG, 0, 2),
            (stat.S_IFDIR, 0, 1),
        ):
            self.info.st_mode, self.info.st_file_attributes, self.info.st_nlink = mode, flags, links
            with self.assertRaises(ValueError):
                self.link.bind(FILE, self.data, CONTEXT)
        self.opened.assert_not_called()

    def test_replaced_by_link_revokes_access_even_with_unchanged_size_and_time(self):
        self.start()
        self.info.st_mode = stat.S_IFLNK
        self.assertFalse(self.poll())
        self.assertIsNone(self.link.path)
        self.assertEqual(self.opened.call_count, 1)

    def test_transient_disappearance_and_recreated_file(self):
        self.start()
        self.metadata.side_effect = FileNotFoundError()
        self.assertFalse(self.poll())
        self.assertEqual(self.link.path, FILE)
        self.metadata.side_effect = None
        self.raw = response(90)
        self.info.st_ino += 1
        self.assertFalse(self.poll())
        self.assertTrue(self.poll())
        self.metadata.side_effect = PermissionError()
        self.assertTrue(self.poll())
        with self.assertRaisesRegex(ValueError, "проверить"):
            self.link.bind(FILE, self.data, CONTEXT)

    def test_replacement_before_during_and_after_read_is_rejected(self):
        other = SimpleNamespace(**(vars(self.info) | {"st_ino": 77}))
        for observations in ([other], [self.info, other]):
            self.handle.side_effect = observations
            with self.assertRaisesRegex(ValueError, "изменился"):
                self.link.bind(FILE, self.data, CONTEXT)
        self.handle.side_effect = None
        self.metadata.side_effect = [self.info] * (len(FILE.parents) + 1) + [other] * (len(FILE.parents) + 1)
        with self.assertRaisesRegex(ValueError, "изменился"):
            self.link.bind(FILE, self.data, CONTEXT)
        self.assertIsNone(self.link.path)


if __name__ == "__main__":
    unittest.main()
