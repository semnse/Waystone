"""No live data, programs, accounts or downloads are used here."""

import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_fitting import demo

import equipment_link
import fitting
import pob_connect
import pob_setup
import pob_start
import pob_sync
from session import Session


class Connect(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.root / "Waystone"
        self.log = self.root / "Client.txt"
        self.log.touch()
        self.path = pob_setup.response(self.home)
        self.path.parent.mkdir(parents=True)
        self.enterContext(patch("pob_setup.ready", return_value=True))
        self.s = self.session()
        self.hero = {
            "name": "Demo",
            "level": 41,
            "class": "Duelist",
            "league": "Trial",
            "realm": "poe2",
            "id": "id-private",
            "equipment": [{"inventoryId": "Ring", "name": "Storm Bond", "baseType": "Gold Ring"}],
            "passives": {"hashes": [50986], "specialisations": {}, "quest_stats": []},
            "skills": [{"baseType": "Cyclone"}],
            "jewels": [],
        }

    def session(self):
        return Session(self.home, self.root / "empty", self.log)

    def change(self, body):
        with self.log.open("a", encoding="utf8") as f:
            f.write("2026/12/14 00:01:12 101 3ef23181 [INFO Client 7] " + body + "\n")
        self.s.tick()

    def server(self, **fields):
        self.path.write_text(json.dumps({"character": self.hero | fields}), encoding="utf8")
        return equipment_link._snapshot(self.path)

    def initial(self):
        stamp = self.server()
        r = pob_sync._first_request(self.s, self.path, stamp)
        assert r
        message, slots, version, first = r
        self.assertNotIn("template", message)
        self.assertNotIn("id-private", str(message))
        pob_sync.apply(self.s, {"xml": demo()}, slots, version, stamp, first)

    def test_no_file_picker_or_guide_with_single_hero(self):
        pob_connect.arm(self.s)
        self.assertEqual((self.path.parent / "WaystoneLink.txt").read_text(), "connect\n\n")
        self.initial()
        s = self.session()
        self.assertEqual(s.context[0], "Demo")
        self.assertEqual(s.level, 41)
        self.assertEqual(s.focus_skill, "Cyclone")
        self.assertEqual(s.model_changes(), {})
        self.assertTrue(s.data["start_pob"])
        self.assertEqual(s.data["pob_setup"], "linked")
        self.assertEqual(s.items["Ring1"]["name"], "Storm Bond")
        self.assertNotIn("id-private", s.path.read_text(encoding="utf8"))
        self.assertTrue(pob_sync.disable(s))
        self.assertFalse(s.data[pob_start.SETTING])
        self.assertEqual((self.path.parent / "WaystoneLink.txt").read_text(), "off\n\n")
        self.assertIsNone(self.session().build_model)

    def test_old_file_wrong_hero_and_level_never_claim_profile(self):
        self.change(": Demo (Master at Arms) is now level 41")
        stamp = self.server()
        pob_connect.arm(self.s)
        self.assertEqual((self.path.parent / "WaystoneLink.txt").read_text(), "connect\nDemo\n")
        self.assertIsNone(pob_sync._first_request(self.s, self.path, stamp))
        self.assertIsNone(pob_sync._first_request(self.s, self.path, self.server(name="Other")))
        self.assertIsNone(pob_sync._first_request(self.s, self.path, self.server(level=40)))
        self.assertFalse(self.s.items)
        self.assertIsNone(self.s.build_model)

    def test_list_and_partial_write_are_not_equipment(self):
        pob_connect.arm(self.s)
        watcher = pob_sync.Watcher()
        before = self.s.path.read_bytes()
        for raw in ('{"characters":[]}', '{"character":', '{"character":{}}'):
            self.path.write_text(raw)
            watcher.poll(self.s)
            watcher.poll(self.s)
            self.assertIsNone(watcher.job)
            self.assertEqual(self.s.path.read_bytes(), before)

    def test_level_can_advance_from_authenticated_snapshot_without_log(self):
        pob_connect.arm(self.s)
        self.initial()
        stamp = self.server(level=42)
        req = pob_sync.request(self.s, self.path, stamp)
        assert req
        xml = demo().replace('level="41"', 'level="42"')
        pob_sync.apply(self.s, {"xml": xml}, req[1], req[2], stamp)
        self.assertEqual(self.session().level, 42)
        self.assertEqual(self.session().model_changes(), {})

    def test_cancel_and_retry(self):
        pob_connect.arm(self.s)
        self.assertTrue(pob_sync.stop_managed(self.s))
        self.assertNotIn(pob_setup.MODE, self.session().data)
        pob_connect.arm(self.s)
        self.initial()
        self.assertTrue(self.s.build_model)

    def test_failing_profile_commit_does_not_install_partial_build(self):
        self.change(": Demo (Master at Arms) is now level 41")
        pob_connect.arm(self.s)
        before = self.s.path.read_bytes()
        with patch("session.save_json", side_effect=OSError), self.assertRaises(ValueError):
            self.initial()
        self.assertEqual(self.s.path.read_bytes(), before)
        self.assertFalse(self.s.items)
        self.assertIsNone(self.s.build_model)
        self.assertEqual(self.s.data["pob_setup"], "connecting")
        self.assertNotIn("auto_build", self.s.player)

    def test_snapshot_missing_a_slot_fails_whole_import(self):
        pob_connect.arm(self.s)
        self.hero["equipment"].append({"inventoryId": "Ring2", "name": "Other", "baseType": "Iron Ring"})
        with self.assertRaises(ValueError):
            self.initial()
        self.assertFalse(self.s.items)
        self.assertIsNone(self.s.build_model)

    def test_ambiguous_spirit_does_not_claim_replacement_created_shortage(self):
        for before, action in ((-89, "wait"), (0, "block")):
            report = {}
            fitting.apply_model(
                report,
                {},
                "Ring1",
                {
                    "base": {"CombinedDPS": 50, "SpiritUnreserved": before},
                    "slots": {"Ring1": {"after": {"CombinedDPS": 70, "SpiritUnreserved": -89}}},
                    "skill": "Spark",
                    "average": False,
                },
            )
            self.assertEqual(report["decision"]["action"], action)


class Installer(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.root / "Waystone"
        self.home.mkdir()
        self.dst = pob_setup.editor(self.home)

    def test_module_is_pinned_and_does_not_contain_credentials(self):
        text = pob_setup._module().decode()
        self.assertIn("DownloadCharacterList", text)
        self.assertNotIn("Settings.xml", text)
        self.assertNotIn("authToken", text)

    def test_foreign_directory_is_never_merged_or_replaced(self):
        self.dst.mkdir(parents=True)
        item = self.dst / "user.txt"
        item.write_text("mine")
        with patch("pob_setup.download") as fetch, self.assertRaises(ValueError):
            pob_setup.install(self.home, Mock(), Event())
        fetch.assert_not_called()
        self.assertEqual(item.read_text(), "mine")

    def test_cancelled_or_incomplete_archive_not_published(self):
        for entry in ("src/../../outside", "src/a.lua", "src/a:stream", "src/foo\\other"):
            with self.subTest(entry=entry):

                def fake(path, progress, stop, entry=entry):
                    with zipfile.ZipFile(path, "w") as z:
                        z.writestr(pob_setup.PREFIX + entry, "not a program")

                with patch("pob_setup.download", fake), self.assertRaises(ValueError):
                    pob_setup.install(self.home, Mock(), Event())
                self.assertFalse(self.dst.exists())
                self.assertFalse((self.root / "outside").exists())
        event = Event()
        event.set()
        with patch("pob_setup.download"), self.assertRaises(pob_setup.Cancelled):
            pob_setup.install(self.home, Mock(), event)
        self.assertFalse(self.dst.exists())

    def test_no_request_outside_the_fixed_host(self):
        stream = io.BytesIO(b"example")
        api = Mock()
        api.status = 200
        api.geturl.return_value = "https://example.org/other"
        api.read = stream.read
        from contextlib import nullcontext

        with patch("pob_setup.build_opener") as build:
            build.return_value.open.return_value = nullcontext(api)
            with self.assertRaises(ValueError):
                pob_setup.download(self.root / "source.zip", Mock(), Event())
            self.assertEqual(build.return_value.open.call_args.args[0].full_url, pob_setup.URL)
