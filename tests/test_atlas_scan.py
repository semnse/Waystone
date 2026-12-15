"""A real Qt preview, synthetic tree charts and a dummy capture source only."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPointF
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication
from test_tracking import LOGIN, level

import atlas_scan as scan
import point_compare
from atlas_passives import BY_ID
from overlay import Hotkeys
from rehearsal import atlas_frame, fixture
from session import Session
from visual_check import QSS, hidden, settle


class Recognition(unittest.TestCase):
    def test_complete_layout_and_alternate_routes(self):
        self.assertEqual(set(scan.CENTRES), set(BY_ID) | {0})
        for a, b in scan.LINKS:
            self.assertTrue(a in scan.CENTRES and b in scan.CENTRES)
        self.assertEqual(len({frozenset(edge) for edge in scan.LINKS}), len(scan.LINKS))
        self.assertEqual(sum(0 in edge for edge in scan.LINKS), 6)
        image = atlas_frame((9153, 58856, 23851))
        result = scan.scan(image)
        assert result is not None
        self.assertEqual(result.suggested, {9153, 58856, 23851})

    def test_short_diagonals_at_720p(self):
        image = atlas_frame(BY_ID, (1280, 720), 0.116, (640, 663))
        result = scan.scan(image)
        assert result is not None
        self.assertEqual(result.suggested, set(BY_ID))

    def test_zoom_pan_and_zero_points(self):
        for size, origin, zoom, active in (
            ((1280, 720), (640, 670), 0.13, ()),
            ((1920, 1080), (860, 970), 0.28, (43159,)),
            ((1280, 720), (670, 675), 0.44, (43159, 56321, 23851, 1963, 8064, 1621)),
            ((890, 620), (423, 562), 0.35, (1963, 8064)),
        ):
            with self.subTest(size=size, zoom=zoom):
                image = atlas_frame(active, size, zoom, origin)
                result = scan.scan(image)
                assert result is not None
                self.assertEqual(result.suggested, set(active))
                self.assertNotIn(0, result.visible)
                self.assertLess(abs(result.placement.scale - zoom), 0.01)
                self.assertLess(abs(result.placement.x - origin[0]), 8)

    def test_bad_image_or_isolated_bright_icon_does_not_create_a_path(self):
        blank = QImage(800, 450, QImage.Format.Format_RGBA8888)
        blank.fill(0)
        self.assertIsNone(scan.scan(blank))
        self.assertIsNone(scan.scan(blank, scan.Placement(400, 400, 0.3)))
        no_path = scan.scan(atlas_frame([23851]))
        assert no_path is not None
        self.assertFalse(no_path.suggested)
        with self.assertRaises(ValueError):
            scan.prepare(QImage())
        with self.assertRaises(ValueError):
            scan.prepare(QImage(170, 190, QImage.Format.Format_RGB32))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "screen.png"
            path.write_bytes(b"not a png")
            with self.assertRaises(ValueError):
                scan.read_file(path)
            self.assertTrue(atlas_frame().save(str(path)))
            result = scan.scan(scan.read_file(path))
            assert result is not None
            self.assertEqual(result.suggested, {43159, 56321, 23851})


class ScreenshotFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Atlas QA"])
        assert isinstance(cls.app, QApplication)
        cls.app.setQuitOnLastWindowClosed(False)
        cls.app.setStyleSheet(QSS)

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.planner, self.log = fixture(self.home)
        self.enterContext(patch("waystone.QApplication.clipboard", side_effect=AssertionError("clipboard")))
        self.w = self.enterContext(hidden(self.home, self.planner, self.log))
        self.w.pin_panel()
        self.w.go(4)
        self.w.atlas_tree_page()
        self.s = self.w.s
        self.screen = Mock()
        self.screen.grabWindow.return_value = QPixmap.fromImage(atlas_frame())
        self.backend = self.w.point.backend = Mock()
        self.backend.foreground_game.return_value = (87, 222)
        self.backend.active.return_value = True

    def dialog(self):
        settle()
        d = self.w.atlas_dialog
        assert d is not None
        self.assertTrue(d.isVisible())
        self.assertFalse(self.w.overlay.isVisible())
        return d

    def test_one_manual_keypress_only_game_single_merge_and_undo_by_checkbox(self):
        self.assertEqual(Hotkeys.bindings({})[4108], ("F7", True, "atlas_scan"))
        self.assertEqual(Hotkeys.bindings({"alt": True})[4108], ("T", True, "atlas_scan"))
        self.s.mark("atlas.beacon", True)
        self.s.mark("atlas_gate.gateway", True)
        self.s.mark("atlas_node.43159", True)
        self.s.mark("atlas_node.1963", True)
        before = dict(self.s.checks)
        initial = self.s.last_task
        with patch("waystone.QApplication.primaryScreen", return_value=self.screen):
            self.w.shortcut("atlas_scan", True)
            d = self.dialog()
            self.w.shortcut("atlas_scan", True)
            self.screen.grabWindow.assert_called_once_with(87)
            self.backend.request.assert_not_called()
            self.backend.read_new.assert_not_called()
            self.assertFalse(d.boxes[43159].isEnabled())
            self.assertEqual(self.s.checks, before)
            self.assertEqual(d.preview.chosen, {56321, 23851})
            d.boxes[23851].click()
            self.assertEqual(d.preview.chosen, {56321})
            with patch.object(self.s, "save", wraps=self.s.save) as save:
                d.apply_btn.click()
                settle()
                self.assertEqual(save.call_count, 1)
        self.assertIsNone(self.w.atlas_dialog)
        self.assertEqual(self.s.last_task, initial)
        self.assertEqual(self.s.checks, before | {"atlas_node.56321": True})
        self.assertEqual(Session(self.home, self.planner, self.log).checks, self.s.checks)
        self.w.mark("atlas_node.56321", False)
        self.assertEqual(self.s.checks, before)
        self.assertFalse(any(self.home.rglob("*.png")))

    def test_cancel_manual_alignment_empty_frame_and_repeated_import(self):
        self.w.review_atlas(atlas_frame([]), self.s.context)
        d = self.dialog()
        self.assertFalse(d.apply_btn.isEnabled())
        d.reject()
        self.assertEqual(self.s.checks, {})
        settle()
        self.w.review_atlas(atlas_frame(), self.s.context)
        d = self.dialog()
        d.realign()
        d.select(None, QPointF(640, 655))
        d.select(None, QPointF(640, 227))
        self.assertEqual(d.preview.chosen, {43159, 56321, 23851})
        d.select(23851, None)
        self.assertFalse(d.boxes[23851].isChecked())
        d.select(23851, None)
        d.apply_btn.click()
        settle()
        self.w.review_atlas(atlas_frame(), self.s.context)
        d = self.dialog()
        self.assertFalse(d.apply_btn.isEnabled())
        self.assertFalse(d.preview.chosen)
        d.reject()
        self.assertEqual(len(self.s.checks), 3)

    def test_cancelled_file_picker_and_focus_changes_cannot_capture_another_window(self):
        with patch("waystone.QFileDialog.getOpenFileName", return_value=("", "")):
            self.w.atlas_from_file()
        self.assertFalse(self.w.atlas_dialog or self.s.checks)
        with patch("waystone.QApplication.primaryScreen", return_value=self.screen):
            self.backend.foreground_game.return_value = (0, 0)
            self.w.shortcut("atlas_scan")
            self.screen.grabWindow.assert_not_called()
            self.backend.foreground_game.side_effect = ValueError(point_compare.NO_FOCUS)
            self.w.shortcut("atlas_scan")
            self.screen.grabWindow.assert_not_called()
            self.backend.foreground_game.side_effect = None
            self.backend.foreground_game.return_value = (87, 222)
            self.backend.active.side_effect = [True, False]
            self.w.shortcut("atlas_scan")
            self.screen.grabWindow.assert_called_once_with(87)
            self.assertFalse(self.w.atlas_dialog or self.s.checks)

    def test_failed_save_then_switch_of_character_keeps_both_clean(self):
        ctx = self.s.context
        self.assertFalse(self.s.add_atlas_nodes(ctx, {43159, 0}))
        f = self.home / "sample.png"
        self.assertTrue(atlas_frame().save(str(f)))
        with patch("waystone.QFileDialog.getOpenFileName", return_value=(str(f), "")):
            self.w.atlas_from_file()
        d = self.dialog()
        with patch("session.save_json", side_effect=OSError("disk full")):
            d.apply_btn.click()
        self.assertTrue(d.isVisible())
        self.assertFalse(self.s.checks or self.s.player["checks"])
        with self.log.open("ab") as log:
            log.write(LOGIN + level("Other", 2))
        d.apply_btn.click()
        settle()
        self.assertNotEqual(self.s.context, ctx)
        self.assertIsNone(self.w.atlas_dialog)
        self.assertFalse(self.s.add_atlas_nodes(ctx, {43159}))
        self.assertTrue(all(not v.get("checks") for v in self.s.data["players"].values()))
