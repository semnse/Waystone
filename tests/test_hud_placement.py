"""No desktop session, active game or Qt application is needed for these coordinates."""

import ctypes
import sys
import unittest
from ctypes import wintypes
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint, QRect

from hud_placement import dock, game_bounds, game_window, is_hub


class Hubs(unittest.TestCase):
    def test_every_town_and_the_endgame_in_both_languages(self):
        for en, ru in (
            ("Clearfell Encampment", "Лагерь Клирфелл"),
            ("The Ardura Caravan", "Караван Ардура"),
            ("Ziggurat Encampment", "Лагерь на зиккурате"),
            ("Kingsmarch", "Кингсмарш"),
            ("The Hideaway", "Укрытие"),
            ("All That Remains", "Уцелевшее"),
            ("The Ziggurat Refuge", "Убежище в зиккурате"),
        ):
            self.assertTrue(is_hub(en), en)
            self.assertTrue(is_hub(ru), ru)

    def test_localized_hideouts(self):
        for name in (
            "  Kraken’s  Cove Hideout ",
            "The Dreadnought Hideout",
            "Убежище в каналах",
            "СНЕСЕННОЕ УБЕЖИЩЕ",
            "Limestone Hideout",
            "Убежище гильдии",
        ):
            self.assertTrue(is_hub(name), name)

    def test_similar_and_unknown_names_do_not_displace_the_hud(self):
        for name in (
            "",
            "Mystic Refuge",
            "Убежище мистика",
            "Clearfell",
            "Imperilled Encampment",
            "Дредноут",
            "Караван бандитов",
            "Oriath Harbour",
            "Corrupted Expanse",
            "Mystery Hideout",
            "Убежище Эстазунти",
        ):
            self.assertFalse(is_hub(name), name)


def screen(geometry, ratio=1.0, available=None):
    result = Mock()
    result.geometry.return_value = geometry
    result.devicePixelRatio.return_value = ratio
    result.availableGeometry.return_value = available if available is not None else geometry
    return result


class Placement(unittest.TestCase):
    def setUp(self):
        self.screens = self.enterContext(patch("hud_placement.QGuiApplication")).screens
        self.screens.return_value = [screen(QRect(0, 0, 1920, 1080))]
        self.client = QRect(150, 80, 1200, 750)
        self.title = " Path of Exile 2 "
        self.api = Mock()
        self.api.GetForegroundWindow.return_value = 0x100000001
        self.api.IsIconic.return_value = False

        def get_title(handle, buffer, limit):
            buffer.value = self.title
            return len(self.title)

        def get_rect(hwnd, pointer):
            self.assertEqual(hwnd.value, 0x100000001)
            rect = ctypes.cast(pointer, ctypes.POINTER(wintypes.RECT)).contents
            rect.right, rect.bottom = self.client.width(), self.client.height()
            return True

        def to_screen(hwnd, pointer):
            point = ctypes.cast(pointer, ctypes.POINTER(wintypes.POINT)).contents
            point.x += self.client.x()
            point.y += self.client.y()
            return True

        self.api.GetWindowTextW.side_effect = get_title
        self.api.GetClientRect.side_effect = get_rect
        self.api.ClientToScreen.side_effect = to_screen

    def test_windowed_game_uses_client_origin_and_reuses_verified_handle(self):
        handle = game_window(self.api)
        self.assertEqual(game_bounds(self.api, handle), self.client)
        self.api.GetWindowTextW.assert_called_once()
        self.assertEqual(dock(self.client, 400, 280), QPoint(550, 94))

    def test_left_monitor_preserves_negative_origin_and_clips_the_taskbar(self):
        self.screens.return_value.append(
            screen(QRect(-2400, -300, 1600, 900), 1.5, QRect(-2400, -260, 1600, 860))
        )
        self.client = QRect(-2100, -270, 1800, 1200)
        self.assertEqual(game_bounds(self.api), QRect(-2200, -260, 1200, 780))

    def test_monitor_chosen_by_physical_overlap_before_scaling(self):
        self.screens.return_value.append(screen(QRect(1920, 0, 1280, 720), 2.0))
        self.client = QRect(1320, 20, 1400, 900)
        self.assertEqual(game_bounds(self.api), QRect(1920, 10, 400, 450))

    def test_fractional_scale_and_offscreen_client(self):
        self.screens.return_value = [screen(QRect(1920, 100, 1280, 720), 1.25)]
        self.client = QRect(2045, 225, 1600, 900)
        self.assertEqual(game_bounds(self.api), QRect(2020, 200, 1180, 620))
        self.client = QRect(0, 0, 1200, 750)
        self.assertIsNone(game_bounds(self.api))

    def test_empty_or_reserved_screen_never_falls_back_to_another_display(self):
        self.screens.return_value = []
        self.assertIsNone(game_bounds(self.api))
        self.screens.return_value = [screen(QRect(0, 0, 1920, 1080), available=QRect(0, 40, 1920, 1040))]
        self.client = QRect(0, 0, 1200, 40)
        self.assertIsNone(game_bounds(self.api))

    def test_no_foreground_game_or_focus_lost(self):
        self.title = "Path of Exile 2 - browser"
        self.assertIsNone(game_bounds(self.api))
        self.api.GetClientRect.assert_not_called()
        self.title = "Path of Exile 2"
        self.api.GetForegroundWindow.side_effect = [0, 0x100000001, 42]
        self.assertIsNone(game_bounds(self.api))
        self.assertIsNone(game_bounds(self.api))

    def test_bad_client_data_and_failed_native_calls(self):
        self.client.setWidth(0)
        self.assertIsNone(game_bounds(self.api))
        self.client.setWidth(1200)
        self.api.IsIconic.return_value = True
        self.assertIsNone(game_bounds(self.api))
        self.api.IsIconic.return_value = False
        self.api.ClientToScreen.side_effect = None
        self.api.ClientToScreen.return_value = False
        self.assertIsNone(game_bounds(self.api))
        self.api.GetClientRect.side_effect = OSError()
        self.assertIsNone(game_bounds(self.api))

    def test_margin_shrinks_without_pushing_panel_past_bottom(self):
        bounds = QRect(-1600, -100, 1201, 300)
        self.assertEqual(dock(bounds, 400, 294), QPoint(-1200, -94))
        self.assertEqual(dock(bounds, 1201, 300), bounds.topLeft())
        self.assertEqual(dock(bounds, 1500, 400), bounds.topLeft())
