"""Local opt-in, stale server snapshots, and restart isolation. Fake characters only."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_character_file import piece, prop
from test_fitting import EN, demo

import equipment_link
import pob_sync
import wardrobe_import
from rehearsal import fixture
from session import Session


class AutoBuildTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.planner, self.log = fixture(self.root)
        self.file = self.root / "poe_api_response.json"
        self.s = self.restart()
        preview = wardrobe_import.preview(demo(), include_model=True, include_mod_lines=True)
        self.s.equip_many(preview["items"], self.s.context)
        self.s.attach_build(preview["model"], 1)
        self.hero = {
            "name": "Demo",
            "id": "id-private",
            "realm": "poe2",
            "league": "Test",
            "level": 41,
            "class": "Duelist",
            "passives": {"hashes": [123], "specialisations": {}, "quest_stats": []},
            "skills": [{"baseType": "Cyclone"}],
            "jewels": [],
            "equipment": [
                {"inventoryId": "Ring", "name": "Storm Bond", "baseType": "Gold Ring", "id": "item-private"}
            ],
        }
        self.write()

    def restart(self):
        return Session(self.root, self.planner, self.log)

    def event(self, body):
        with self.log.open("a", encoding="utf8") as f:
            f.write("2026/12/13 00:01:12 101 3ef23181 [INFO Client 7] " + body + "\n")
        self.s.tick()

    def write(self, **kw):
        self.file.write_text(json.dumps({"character": self.hero | kw}), encoding="utf8")

    def request(self):
        stamp = equipment_link._snapshot(self.file)
        return pob_sync.request(self.s, self.file, stamp)

    def accept(self, xml):
        pending = self.request()
        assert pending is not None
        _, slots, version = pending
        pob_sync.apply(self.s, {"xml": xml}, slots, version, equipment_link._snapshot(self.file))

    def test_requires_consent_remembers_skill_and_forgets(self):
        self.assertIsNone(self.restart().build_model)
        self.s.fit_goal = "defence"
        pob_sync.enable(self.s)
        s = self.restart()
        self.assertEqual((s.focus_skill, s.fit_goal, s.model_changes()), ("Cyclone", "defence", {}))
        assert s.build_model
        self.assertNotIn("PRIVATE", s.build_model["xml"])
        self.assertNotIn("<PathOfBuilding", s.path.read_text(encoding="utf8"))
        self.assertTrue(pob_sync.disable(s))
        self.assertFalse(list((self.root / "hero-builds").glob("*.xml")))
        self.assertIsNone(self.restart().build_model)

    def test_login_hero_and_incarnation_are_isolated(self):
        pob_sync.enable(self.s, self.file)
        self.event("Connected to example.login.pathofexile2.com in 21ms.")
        self.event(": Other (Master at Arms) is now level 41")
        self.assertIsNone(self.s.build_model)
        self.assertFalse(self.s.items)
        self.event("Connected to example.login.pathofexile2.com in 21ms.")
        self.event(": Demo (Master at Arms) is now level 42")
        self.assertEqual((self.s.build_model or {})["level"], 42)
        self.event(": Demo (Master at Arms) is now level 2")
        self.assertIsNone(self.s.build_model)
        self.assertFalse(self.s.items)

    def test_party_members_level_cannot_claim_a_linked_hero_or_its_next_node(self):
        pob_sync.enable(self.s, self.file)
        self.s.examine(EN)
        owner = self.s.context
        self.event(": Teammate (Titan) is now level 62")
        self.assertEqual(self.s.context, owner)
        self.assertEqual(self.s.level, 41)
        self.assertIsNotNone(self.s.candidate)
        self.assertEqual(self.s.model_changes(), {})
        self.event("Successfully allocated passive skill id: rage1, name: Demo")
        self.assertIn("rage1", self.s.known)
        again = self.restart()
        self.assertEqual(again.context, owner)
        self.assertEqual(again.focus_skill, "Cyclone")
        self.assertNotIn("teammate", again.data["players"])
        self.event(": Demo (Master at Arms) is now level 42")
        self.assertEqual(self.s.level, 42)

    def test_party_notice_after_manual_confirmation_and_real_new_login(self):
        pob_sync.enable(self.s, self.file)
        self.event("Connected to example.login.pathofexile2.com in 21ms.")
        self.assertTrue(self.s.awaiting_hero)
        self.s.track.confirm_character("Demo")
        self.s.tick()
        self.event(": Teammate (Titan) is now level 62")
        self.assertEqual(self.s.context[0], "Demo")
        self.assertEqual(self.s.model_changes(), {})
        self.event("Connected to example.login.pathofexile2.com in 21ms.")
        self.event(": Other (Titan) is now level 62")
        self.assertEqual(self.s.context[0], "Other")
        self.assertFalse(self.s.items)
        self.assertIsNone(self.s.build_model)

    def test_level_recalculates_without_applying_old_gear(self):
        pob_sync.enable(self.s, self.file)
        self.event(": Demo (Master at Arms) is now level 42")
        self.assertEqual(self.s.model_changes(), {})
        assert self.s.build_model
        self.assertIn('level="42"', self.s.build_model["xml"])
        self.assertIsNone(self.request())
        self.assertEqual((self.restart().build_model or {})["level"], 42)
        self.write(level=42)
        self.accept(demo().replace('level="41"', 'level="42"'))
        self.assertEqual(self.restart().model_changes(), {})

    def test_stale_tree_and_refund_do_not_accept_old_snapshot(self):
        pob_sync.enable(self.s, self.file)
        self.accept(demo())
        self.event("Successfully allocated passive skill id: rage1, name: Demo")
        self.assertIsNone(self.s.model_changes())
        self.assertIsNone(self.request())
        self.assertEqual(self.s.sync_notice, pob_sync.WAIT)
        self.write(passives=dict(self.hero["passives"], hashes=[123, 234]))
        request = self.request()
        assert request
        self.assertEqual(request[0]["added"], ["rage1"])
        self.accept(demo())
        self.assertEqual(self.restart().model_changes(), {})
        self.event("Successfully unallocated passive skill id: rage1, name: Demo")
        self.assertIsNone(self.s.model_changes())
        self.write()
        request = self.request()
        assert request
        self.assertEqual(request[0]["removed"], ["rage1"])
        self.accept(demo())
        self.assertEqual(self.s.model_changes(), {})

    def test_other_account_or_character_and_half_written_file_do_not_replace_profile(self):
        pob_sync.enable(self.s, self.file)
        initial = self.s.path.read_bytes()
        watcher = pob_sync.Watcher()
        for fields in (
            {"name": "Other"},
            {"id": "second"},
            {"league": "Other"},
            {"skills": []},
            {"passives": {}},
            {"equipment": []},
        ):
            self.write(**fields)
            watcher.poll(self.s)
            watcher.poll(self.s)
            self.assertEqual(self.s.path.read_bytes(), initial)
            self.assertIsNone(watcher.job)
        self.file.write_text('{"character":')
        watcher.poll(self.s)
        watcher.poll(self.s)
        self.assertEqual(self.s.path.read_bytes(), initial)
        self.assertEqual(self.s.model_changes(), {})

    def test_file_must_be_local_and_correspond_to_same_slots(self):
        with self.assertRaises(ValueError):
            pob_sync.enable(self.s, self.root / "missing.json")
        self.write(equipment=[dict(self.hero["equipment"][0], inventoryId="Ring2")])
        with self.assertRaises(ValueError):
            pob_sync.enable(self.s, self.file)
        self.assertNotIn(pob_sync.KEY, self.s.player)

    def test_reimport_both_refreshes_and_deduplicates(self):
        pob_sync.enable(self.s, self.file)
        self.accept(demo())
        self.write(experience=723)
        self.assertIsNone(self.request())
        self.write(equipment=[dict(self.hero["equipment"][0], name="New Ring")])
        self.s.examine(EN)
        self.s.select_slot("Ring1")
        self.accept(demo().replace("Storm Bond", "New Ring"))
        self.assertEqual(self.s.slot, "Ring1")
        self.assertIsNotNone(self.s.candidate)
        self.assertEqual(self.restart().items["Ring1"]["name"], "New Ring")
        self.assertEqual(len(self.s.history), 0)
        self.assertIsNone(self.request())
        self.assertEqual(len(list((self.root / "hero-builds").glob("*.xml"))), 1)
        self.assertNotIn("id-private", self.s.path.read_text(encoding="utf8"))

    def test_f6_persists_through_restart_and_stale_remote(self):
        pob_sync.enable(self.s, self.file)
        self.accept(demo())
        self.s.examine(EN, saving=True)
        self.s.select_slot("Ring1")
        self.s.equip()
        self.assertIn("Ring1", self.restart().model_changes() or {})
        self.write(skills=[{"baseType": "Cyclone", "level": 8}])
        self.accept(demo())
        self.assertEqual(self.s.items["Ring1"]["name"], "Ruby Stone")
        self.assertIn("Ring1", self.restart().model_changes() or {})
        self.assertTrue(self.s.restore())
        self.assertEqual(self.restart().model_changes(), {})

    def test_changed_source_and_corrupt_cache_fail_closed(self):
        pob_sync.enable(self.s, self.file)
        stamp = equipment_link._snapshot(self.file)
        self.write(league="Wrong")
        with self.assertRaises(ValueError):
            pob_sync.request(self.s, self.file, stamp)
        before = self.s.path.read_bytes()
        next((self.root / "hero-builds").glob("*.xml")).write_text("<broken/>")
        s = self.restart()
        self.assertIsNone(s.build_model)
        self.assertEqual(s.path.read_bytes(), before)
        self.assertTrue(s.sync_notice)

    def test_failed_profile_write_preserves_old_snapshot(self):
        pob_sync.enable(self.s, self.file)
        before = self.s.path.read_bytes()
        with patch("session.save_json", side_effect=OSError), self.assertRaises(ValueError):
            self.accept(demo().replace("Storm Bond", "Other Ring"))
        self.assertEqual(self.s.path.read_bytes(), before)
        self.assertEqual(self.s.items["Ring1"]["name"], "Storm Bond")
        self.assertEqual(self.restart().model_changes(), {})

    def source_ring(self):
        return piece(
            "Ring",
            "Gold Ring",
            name="Storm Bond",
            ilvl=59,
            requirements=[prop("Level", "23")],
            implicitMods=["+11% to Cold Resistance"],
            explicitMods=["+62 to maximum Life", "+16 to Dexterity"],
        )

    def test_verified_source_survives_modrange_and_reopening_without_a_free_vote(self):
        self.write(equipment=[self.source_ring()])
        pob_sync.enable(self.s, self.file)
        xml = demo().replace("</Item>", '<ModRange id="1" range="0.6"/></Item>')
        self.accept(xml)
        s = self.restart()
        self.assertFalse(s.items["Ring1"]["partial"])
        self.assertEqual(s.model_changes(), {})
        self.assertFalse(s.history)
        self.assertNotIn("explicitMods", s.path.read_text(encoding="utf-8"))
        self.assertNotIn("maximum Life", s.path.read_text(encoding="utf-8"))
        self.assertFalse(s.examine(EN)["incomplete"])
        s.select_slot("Ring1")
        s.equip()
        self.s = s
        self.write(equipment=[self.source_ring()], skills=[{"baseType": "Cyclone", "level": 9}])
        self.accept(xml)
        self.assertEqual(self.restart().items["Ring1"]["name"], "Ruby Stone")

    def test_old_cache_recovers_only_the_identical_slot_in_memory(self):
        data = self.source_ring()
        self.write(equipment=[data])
        pob_sync.enable(self.s, self.file)
        xml = demo().replace("</Item>", '<ModRange id="1" range="0.6"/></Item>')
        self.accept(xml)
        legacy = wardrobe_import.preview(xml, include_mod_lines=True)["items"]["Ring1"]
        old = self.s.catalog.store(legacy)
        old.pop("gaps")
        self.s.items["Ring1"] = old
        link = self.s.player[pob_sync.KEY]
        link["items"]["Ring1"] = pob_sync.digest(old)
        self.s.save()
        before = self.s.path.read_bytes()
        s = self.restart()
        self.assertTrue(s.items["Ring1"]["partial"])
        self.assertFalse(s.examine(EN)["incomplete"])
        self.assertEqual(before, s.path.read_bytes())
        for change in ({"id": "other"}, {"league": "other"}, {"equipment": [dict(data, ilvl=60)]}):
            self.write(**({"equipment": [data]} | change))
            self.assertTrue(self.restart().examine(EN)["incomplete"])
        self.file.unlink()
        self.assertTrue(self.restart().examine(EN)["incomplete"])
        self.assertEqual(before, self.s.path.read_bytes())

    def test_conflicts_and_extra_conditions_do_not_clear_gaps(self):
        data = self.source_ring()
        xml = demo().replace("</Item>", '<ModRange id="1" range="0.6"/></Item>')
        pob_sync.enable(self.s, self.file)
        for item in (
            dict(data, ilvl=60),
            dict(data, explicitMods=["+80 to maximum Life"]),
            dict(data, explicitMods=data["explicitMods"] + ["+2 to Spirit while moving"]),
        ):
            self.write(equipment=[item])
            self.accept(xml)
            self.assertTrue(self.s.items["Ring1"]["partial"])
            self.assertEqual(self.s.items["Ring1"]["stats"]["life"], 62)
            self.assertFalse(self.s.examine(EN)["sample"])
