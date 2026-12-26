"""No live downloads, no writes to a real profile, no system clipboard."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication
from test_fitting import demo
from test_wardrobe_import import code

import fitting
import guide_check as g
import pob_sync
from visual_check import fixture, hidden


def export():
    return demo().replace(
        "</Skill>",
        '<Gem nameSpec="Heft" gemId="Metadata/Items/Gems/SupportGemHeft"/><Gem nameSpec="Unused" enabled="false" gemId="Support"/> </Skill>',
    )


class GuideChecks(unittest.TestCase):
    def test_code_active_set_honors_disabled_gems_and_skips_overlapping_names(self):
        raw = export().replace(
            "</Skills>", '<SkillSet id="2"><Skill><Gem nameSpec="Other" /></Skill></SkillSet></Skills>'
        )
        self.assertEqual(g.exported_links(code(raw)), {"Cyclone": ("Heft",)})
        for value in (
            "nonsense",
            "",
            raw.replace('activeSkillSet="1"', 'activeSkillSet="3"'),
            raw.replace('enabled="true"', 'enabled="false"'),
        ):
            with self.assertRaises(ValueError):
                g.exported_links(value)
        self.assertEqual(g._unique([("A", ["B"]), ("A", ["C"])]), {"A": None})

    def test_no_false_action_or_cross_stage(self):
        old = {"Cyclone": ("Rapid", "Call"), "Active": ("A", "B"), "Dup": None, "Past": ()}
        newer = {"Cyclone": ("Rapid", "Heft"), "Active": ("B", "A"), "Dup": (), "Other": ()}
        result = g.diff(old, newer, {"Cyclone": ("Heft", "Rapid", "Third")}, "Cyclone")
        self.assertIn("уже есть", result)
        self.assertIn("−  Call", result)
        self.assertIn("несколько", result)
        self.assertIn("без изменений 1", result)
        self.assertIn("В снимке нет   Heft", g.diff(old, newer, {"Cyclone": ("Rapid",)}, "Cyclone"))
        with self.assertRaises(ValueError):
            g.diff(old, {"Active": ()}, {}, "Cyclone")
        self.assertEqual(
            g.reference_url("https://mobalytics.gg/poe-2/builds/demo?token=test#variant"),
            "https://mobalytics.gg/poe-2/builds/demo",
        )
        self.assertEqual(g.reference_url("https://alice:test@mobalytics.gg/poe-2/builds/demo"), "")
        self.assertEqual(g.reference_url("https://other.com/poe-2/builds/demo"), "")

    def test_bound_snapshot_and_mismatch(self):
        s = SimpleNamespace(
            context=("Demo", "", 0), awaiting_hero=False, level=89, player={}, build_model=None
        )
        link = {"path": "example", "identity": "id", "owner": pob_sync._owner(s)}
        s.player[pob_sync.KEY] = link
        hero = {
            "level": 88,
            "skills": [{"typeLine": "Cyclone", "socketedItems": [{"typeLine": "Heft", "support": True}]}],
        }
        with (
            patch("equipment_link._snapshot", return_value=(1, 1, 1, 1)),
            patch("pob_sync._read", return_value=("demo", "id", hero, {}, None)),
        ):
            links, note = g.hero_links(s)
            self.assertEqual(links["Cyclone"], ("Heft",))
            self.assertIn("журнал 89", note)
            link["identity"] = "different"
            self.assertFalse(g.hero_links(s)[0])
        s.awaiting_hero = True
        self.assertFalse(g.hero_links(s)[0])

    def test_mana_flask_is_context_not_a_veto(self):
        self.assertEqual(fitting.mana_note({}), "")
        self.assertEqual(fitting.mana_note({"ManaPerSecondCost": 10, "ManaRegenRecovery": 11}), "")
        note = fitting.mana_note(
            {"ManaPerSecondCost": 82.73, "ManaRegenRecovery": 42.4, "ManaLeechRateTotal": 0}
        )
        self.assertIn("40.3", note)
        self.assertIn("фласку", note)

    def test_dialog_copy_and_invalid_input_are_read_only(self):
        app = QApplication.instance() or QApplication(["Guide QA"])
        self.assertIsNotNone(app)
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        clip = Mock()
        self.enterContext(patch("guide_check.QApplication.clipboard", return_value=clip))
        w = self.enterContext(hidden(root, *fixture(root)))
        before = dict(w.s.checks)
        w.go(2)
        dialog = g.GuideCheck(w)
        clip.text.assert_not_called()
        clip.text.return_value = code(export())
        dialog.compare()
        self.assertIn("Heft", dialog.report.toPlainText())
        clip.text.return_value = "Invalid"
        dialog.compare()
        self.assertEqual(dialog.report.toPlainText(), dialog.baseline)
        dialog.copy()
        msg = clip.setText.call_args.args[0]
        self.assertIn("Cyclone", msg)
        self.assertNotIn("<PathOfBuilding", msg)
        self.assertEqual(w.s.checks, before)
        with patch.object(w, "player_ready", return_value=False):
            dialog.copy()
        clip.setText.assert_called_once()
        dialog.deleteLater()
