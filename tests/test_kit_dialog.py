"""Скрытое окно, временный герой, подменённые системные диалоги и буфер обмена."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication, QDialog, QPushButton
from test_character_file import piece, prop, response
from test_journey_session import LOGIN, level, ring
from test_wardrobe_import import BOOTS, RING, code, export

from wardrobe import KitDialog
from waystone import QSS, Session, Window


def kit_xml():
    return export([RING + "\n+55 to Spirit while moving", BOOTS], [("Ring 1", 1), ("Boots", 2)])


def kit_json(name="Alpha"):
    return response(
        piece("Ring", name="Ruby Band", note="PRIVATE_NOTE", id="PRIVATE_ID"),
        piece("Ring2", name="Level Gate", requirements=[prop("Level", "72")]),
        piece("Boots", "Trial Boots", name="Trial Steps", explicitMods=["25% increased Movement Speed"]),
        name=name,
        level=41,
        account="PRIVATE_ACCOUNT",
    )


class KitDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Waystone kit test"])
        assert isinstance(cls.app, QApplication)
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(QSS)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.log = self.root / "Client.txt"
        self.append(level())
        self.clip = self.enterContext(patch("wardrobe.QApplication.clipboard")).return_value
        self.chooser = self.enterContext(patch("wardrobe.QFileDialog.getOpenFileName"))
        self.s = Session(self.root, self.root, self.log)
        self.main = Window(self.s, testing=True)
        self.main.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.main.overlay.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.main.show()
        self.app.processEvents()
        self.assertEqual(self.s.snap["name"], "Alpha")

    def append(self, *lines):
        with self.log.open("ab") as out:
            for line in lines:
                out.write(f"2026/12/13 01:02:03 001 abcd [INFO Client 345] {line}\r\n".encode())

    def tearDown(self):
        self.main.close()
        self.main.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def show(self, dialog=None):
        dialog = dialog or KitDialog(self.main)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        dialog.show()
        self.app.processEvents()
        return dialog

    def test_engine_picker_is_optional_and_never_applies_a_kit(self):
        dlg = self.show()
        self.assertTrue(dlg.engine_button.isVisible())
        before = self.s.path.read_bytes() if self.s.path.exists() else None
        with patch("wardrobe.QFileDialog.getExistingDirectory", return_value=""):
            dlg.engine_button.click()
        self.assertTrue(dlg.engine_button.isVisible())
        with patch("wardrobe.QFileDialog.getExistingDirectory", return_value=str(self.root)):
            dlg.engine_button.click()
            self.assertIn("не подключён", dlg.hint.text())
            self.assertTrue(dlg.engine_button.isVisible())
            with patch("wardrobe.prepare_pob.install") as install:
                dlg.engine_button.click()
                install.assert_called_once_with(self.root, self.s.home)
        self.assertFalse(dlg.engine_button.isVisible())
        self.assertFalse(self.s.items)
        self.assertEqual(before, self.s.path.read_bytes() if self.s.path.exists() else None)

    def choose(self, dialog, name, raw):
        path = self.root / name
        data = raw.encode("utf-8-sig")
        path.write_bytes(data)
        self.chooser.return_value = (str(path), "")
        button = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Выбрать файл")
        button.click()
        self.assertEqual(path.read_bytes(), data)

    def paste(self, dialog, raw):
        self.clip.text.return_value = raw
        before = self.clip.text.call_count
        button = next(b for b in dialog.findChildren(QPushButton) if "буфера" in b.text().lower())
        button.click()
        self.assertEqual(self.clip.text.call_count, before + 1)

    def saved(self):
        return json.loads(self.s.path.read_text(encoding="utf-8"))["players"]["alpha"]["items"]

    def test_main_window_opens_xml_one_commit_and_one_undo(self):
        self.s.examine(ring("Previous") + "\n+20 to Spirit while moving")
        self.s.equip()
        self.s.examine(ring("Unchanged"), second=True)
        self.s.equip()
        old = self.saved()

        def review(dialog):
            self.show(dialog)
            self.choose(dialog, "hero.xml", kit_xml())
            self.assertEqual(dialog.initial, old)
            self.assertEqual(set(dialog.selected), {"Boots1", "Ring1"})
            self.assertFalse(dialog.apply_btn.isEnabled())
            dialog.apply_btn.click()
            self.assertEqual(self.saved(), old)
            self.assertEqual(self.s.items, old)
            dialog.confirm.click()
            self.assertTrue(dialog.apply_btn.isEnabled())
            dialog.apply_btn.click()
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
            self.assertEqual(dialog.applied, 2)
            return dialog.result()

        # Идём через настоящее окно и обработчики кнопок, без блокирующего системного цикла.
        with patch.object(KitDialog, "exec", review):
            self.main.open_kit()
        self.clip.text.assert_not_called()
        self.assertEqual(self.main.notice_tone, "good")
        self.assertEqual(self.saved(), self.s.items)
        self.assertEqual(self.saved()["Ring2"], old["Ring2"])
        self.assertEqual(self.saved()["Ring1"]["name"], "Storm Bond")
        self.assertEqual(self.saved()["Boots1"]["stats"]["armour"], 120)
        self.assertEqual(self.s._unknown[id(self.s.items["Ring1"])], ["+55 to Spirit while moving"])
        stored = self.s.path.read_text(encoding="utf-8")
        for secret in ("PathOfBuilding2", "Rarity:", "PRIVATE_", "unknown_lines", "while moving"):
            self.assertNotIn(secret, stored)
        self.assertEqual(Session(self.root, self.root, self.log).items, self.saved())
        self.main.undo_gear()
        self.assertEqual(self.saved(), old)
        self.assertEqual(self.s.items, old)
        self.assertEqual(self.s._unknown[id(self.s.items["Ring1"])], ["+20 to Spirit while moving"])
        self.assertIsNone(self.s.undo)

    def test_pob_code_conflicting_ring_slots_block_until_resolved(self):
        dialog = self.show()
        raw = code(export([RING, RING.replace("Storm Bond", "Rain Bond")], [("Ring 1", 1), ("Ring 2", 2)]))
        self.paste(dialog, raw)
        first, second = dialog.selections
        box = second[1]
        box.setCurrentIndex(box.findData("Ring1"))
        box.activated.emit(box.currentIndex())
        dialog.confirm.click()
        self.assertFalse(dialog.apply_btn.isEnabled())
        self.assertIn("один слот", dialog.hint.text())
        dialog.apply_btn.click()
        self.assertFalse(self.s.items)
        first[0].click()
        if not dialog.confirm.isChecked():
            dialog.confirm.click()
        self.assertTrue(dialog.apply_btn.isEnabled())
        dialog.apply_btn.click()
        self.assertEqual(set(self.saved()), {"Ring1"})
        self.assertEqual(self.saved()["Ring1"]["name"], "Rain Bond")
        self.assertNotIn(raw, self.s.path.read_text(encoding="utf-8"))

    def test_json_file_respects_level_and_unchecked_slots(self):
        dialog = self.show()
        self.choose(dialog, "hero.json", kit_json())
        self.assertIn("Alpha", dialog.header.text())
        rows = {item["name"]: check for check, _, _, item in dialog.selections}
        self.assertFalse(rows["Level Gate"].isEnabled())
        self.assertFalse(rows["Level Gate"].isChecked())
        rows["Trial Steps"].click()
        dialog.confirm.click()
        self.assertEqual(set(dialog.selected), {"Ring1"})
        dialog.apply_btn.click()
        self.assertEqual(set(self.saved()), {"Ring1"})
        self.assertEqual(self.saved()["Ring1"]["name"], "Ruby Band")
        stored = self.s.path.read_text(encoding="utf-8")
        for text in ("PRIVATE_", "inventoryId", "explicitMods", "unknown_lines"):
            self.assertNotIn(text, stored)
        self.clip.text.assert_not_called()

    def test_matching_export_teaches_only_after_approval_of_one_real_change(self):
        self.main.inspect(ring("Worn", 12), True)
        self.main.inspect(ring("Dawn Loop", 60))
        item = piece(
            "Ring",
            "Iron Ring",
            name="Dawn Loop",
            ilvl=70,
            requirements=[prop("Level", "10")],
            explicitMods=["+60 to maximum Life"],
        )
        dialog = self.show()
        self.choose(dialog, "correct.json", response(item, name="Alpha", level=41))
        self.assertFalse(self.s.history)
        dialog.confirm.click()
        self.assertFalse(self.s.history)
        dialog.apply_btn.click()
        self.assertTrue(dialog.learned)
        self.assertEqual(len(self.s.history), 1)
        self.assertIs(self.s.history[0]["auto"], True)
        self.assertTrue(self.s.restore())
        self.assertEqual(self.saved()["Ring1"]["name"], "Worn")
        self.assertFalse(self.s.history)
        for number, (hero_level, items) in enumerate(((40, [item]), (41, [item, piece("Ring2")]))):
            self.main.inspect(ring("Dawn Loop", 60))
            dialog = self.show()
            self.choose(dialog, f"unclear-{number}.json", response(*items, name="Alpha", level=hero_level))
            dialog.confirm.click()
            dialog.apply_btn.click()
            self.assertFalse(dialog.learned or self.s.history)
            self.assertTrue(self.s.restore())

    def test_single_base_name_in_pob_and_missing_json_item_names(self):
        # У обычной вещи в PoB одна строка имени. У ответа GGG остаются typeLine и baseType.
        pob = export(
            [
                "Rarity: NORMAL\nGold Ring\nItem Level: 39\nLevelReq: 12\nImplicits: 1\n+15 to maximum Life",
                "Rarity: NORMAL\nStone Greaves\nArmour: 112\nItem Level: 31\nLevelReq: 16\nImplicits: 0",
            ],
            [("Ring 1", 1), ("Boots", 2)],
        )
        golden = piece(
            "Ring", "Gold Ring", rarity="Normal", implicitMods=["+15 to maximum Life"], explicitMods=[]
        )
        boots = piece(
            "Boots", "Stone Greaves", rarity="Normal", properties=[prop("Armour", "112")], explicitMods=[]
        )
        for item in (golden, boots):
            item.pop("name")
        for filename, raw in (
            ("hero.xml", pob),
            ("hero.json", response(golden, boots, name="Alpha", level=41)),
        ):
            with self.subTest(filename=filename):
                dialog = self.show()
                self.choose(dialog, filename, raw)
                self.assertEqual(set(dialog.selected), {"Ring1", "Boots1"})
                self.assertFalse(dialog.apply_btn.isEnabled())
                dialog.confirm.click()
                dialog.apply_btn.click()
                self.assertEqual(dialog.applied, 2)
                saved = self.saved()
                self.assertEqual(saved["Ring1"]["name"], "Gold Ring")
                self.assertEqual(saved["Ring1"]["stats"], {"life": 15})
                self.assertEqual(saved["Boots1"]["name"], "Stone Greaves")
                self.assertEqual(saved["Boots1"]["stats"], {"armour": 112})
                self.main.undo_gear()
                self.assertEqual(self.saved(), {})

    def test_cancel_after_confirming_never_writes(self):
        self.s.examine(ring("Previous"))
        self.s.equip()
        before = self.s.path.read_bytes()
        dialog = self.show()
        self.paste(dialog, kit_json())
        dialog.confirm.click()
        self.assertTrue(dialog.apply_btn.isEnabled())
        cancel = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Отмена")
        cancel.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertEqual(dialog.applied, 0)
        self.assertEqual(self.s.path.read_bytes(), before)
        self.assertEqual(self.s.items, self.saved())

    def test_failed_reload_discards_previous_review_and_keeps_error(self):
        dialog = self.show()
        for invalid in (kit_json("Beta"), "https://example.org/invalid"):
            self.paste(dialog, kit_json())
            dialog.confirm.click()
            self.assertTrue(dialog.apply_btn.isEnabled())
            self.paste(dialog, invalid)
            self.assertFalse(dialog.preview)
            self.assertFalse(dialog.selections)
            self.assertFalse(dialog.selected)
            self.assertTrue(dialog.confirm.isHidden())
            self.assertFalse(dialog.apply_btn.isEnabled())
            self.assertTrue(dialog.hint.text())
            if invalid.startswith("{"):
                self.assertIn("другой герой", dialog.hint.text())
            self.assertEqual(self.s.items, {})

    def test_character_change_between_review_and_click_never_writes_either_profile(self):
        self.s.examine(ring("First Hero"))
        self.s.equip()
        before = self.s.path.read_bytes()
        dialog = self.show()
        self.paste(dialog, code(kit_xml()))
        dialog.confirm.click()
        self.append(LOGIN, level(42, "Beta"))
        dialog.apply_btn.click()
        self.assertEqual(self.s.snap["name"], "Beta")
        self.assertFalse(self.s.items)
        self.assertFalse(dialog.applied)
        self.assertIn("изменились", dialog.hint.text())
        self.assertEqual(self.s.path.read_bytes(), before)
        self.assertEqual(self.s.data["players"]["alpha"]["items"]["Ring1"]["name"], "First Hero")
        self.assertIsNone(self.s.undo)

    def test_manual_slot_change_while_dialog_open_cannot_be_overwritten(self):
        dialog = self.show()
        self.paste(dialog, kit_json())
        dialog.confirm.click()
        self.s.examine(ring("Other choice"))
        self.s.equip()
        dialog.apply_btn.click()
        self.assertEqual(dialog.applied, 0)
        self.assertEqual(self.saved()["Ring1"]["name"], "Other choice")
        self.assertEqual(self.s.items, self.saved())

    def test_write_error_rolls_back_apply_and_undo_with_retry(self):
        self.s.examine(ring("Before failure"))
        self.s.equip()
        self.s.examine(ring("Pending"))
        self.s.comparison()
        old = self.saved()
        old_undo = self.s.undo
        old_candidate = self.s.candidate
        old_lines = dict(self.s._unknown)
        before = self.s.path.read_bytes()
        dialog = self.show()
        self.paste(dialog, code(kit_xml()))
        dialog.confirm.click()
        with patch("session.save_json", side_effect=OSError("write failure")) as save:
            dialog.apply_btn.click()
            save.assert_called_once()
        self.assertEqual(dialog.applied, 0)
        self.assertIn("Не удалось", dialog.hint.text())
        self.assertEqual(self.s.items, old)
        self.assertEqual(self.s.undo, old_undo)
        self.assertIs(self.s.candidate, old_candidate)
        self.assertEqual(self.s._unknown, old_lines)
        self.assertEqual(self.s.path.read_bytes(), before)
        dialog.apply_btn.click()
        self.assertEqual(dialog.applied, 2)
        self.assertFalse(self.s.warning)
        self.assertIsNone(self.s.candidate)
        committed = self.saved()
        self.assertNotEqual(committed, old)
        undo = self.s.undo
        with patch("session.save_json", side_effect=OSError("undo failure")) as save:
            self.main.undo_gear()
            save.assert_called_once()
        self.assertEqual(self.s.items, committed)
        self.assertEqual(self.saved(), committed)
        self.assertEqual(self.s.undo, undo)
        self.assertEqual(self.main.notice_tone, "warn")
        self.main.undo_gear()
        self.assertEqual(self.saved(), old)
        self.assertEqual(self.s.items, old)
        self.assertIsNone(self.s.undo)
        self.assertFalse(self.s.warning)

    def test_json_subscription_suggests_updated_slots_only_after_confirm(self):
        path = self.root / "character.json"
        first = self.show()
        self.choose(first, path.name, kit_json())
        self.assertTrue(first.follow.isVisible())
        self.assertFalse(first.follow.isChecked())
        first.follow.click()
        first.confirm.click()
        first.apply_btn.click()
        self.assertEqual(self.main.gear_link.path, path)
        self.assertEqual(self.s.items["Ring1"]["name"], "Ruby Band")
        path.write_text(kit_json().replace("Ruby Band", "Moon Spark"), encoding="utf8")
        self.main.poll()
        self.main.poll()
        self.assertIsNotNone(self.main.gear_link.pending)
        self.assertEqual(self.s.items["Ring1"]["name"], "Ruby Band")
        next_dialog = self.show()
        self.assertTrue(next_dialog.follow.isChecked())
        self.assertFalse(next_dialog.apply_btn.isEnabled())
        next_dialog.confirm.click()
        next_dialog.apply_btn.click()
        self.assertEqual(self.s.items["Ring1"]["name"], "Moon Spark")
        self.assertIsNone(self.main.gear_link.pending)
        self.assertNotIn("character.json", self.s.path.read_text(encoding="utf8"))
        self.main.unlink_kit()
        self.assertIsNone(self.main.gear_link.path)


if __name__ == "__main__":
    unittest.main()
