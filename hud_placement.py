"""Temporary HUD placement in the visible part of the game's client area."""

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QGuiApplication

from itinerary import norm

_TOWNS = {
    "clearfell encampment",
    "ardura caravan",
    "ziggurat encampment",
    "kingsmarch",
    "hideaway",
    "all that remains",
    "ziggurat refuge",
}

# Use exact names. "Убежище мистика" and other combat zones also contain "убежище".
# Localized area names: https://poe2db.tw/us/Hideout and https://poe2db.tw/ru/Hideout
_HIDEOUTS = {
    norm(label)
    for pair in (
        ("Hideout", "Убежище"),
        ("Guild Hideout", "Убежище гильдии"),
        ("Alpine Plateau Hideout", "Убежище альпийского плато"),
        ("Arcane Isle Hideout", "Убежище на колдовском острове"),
        ("Beacon of Salvation Hideout", "Убежище спасительного маяка"),
        ("Black Cathedral Hideout", "Убежище в Чёрном соборе"),
        ("Bloodreaver Manor Hideout", "Убежище - поместье Кровавого опустошителя"),
        ("Canal Hideout", "Убежище в каналах"),
        ("Canopy Hideout", "Навесное убежище"),
        ("Chaos Hideout", "Убежище хаоса"),
        ("Civic Square Hideout", "Убежище на площади"),
        ("Dreadnought Hideout", "Убежище на Дредноуте"),
        ("Estate Hideout", "Убежище в усадьбе"),
        ("ExileCon 2023 Hideout", "Убежище ExileCon 2023"),
        ("Farmlands Hideout", "Убежище в фермерских землях"),
        ("Felled Hideout", "Снесённое убежище"),
        ("Frozen Lake Hideout", "Убежище на замёрзшем озере"),
        ("Gardens Hideout", "Убежище в садах"),
        ("Grinding Hideout", "Перемалывающее убежище"),
        ("Hourglass Hideout", "Убежище с песочными часами"),
        ("Jungle Clearing Hideout", "Убежище на просеке в джунглях"),
        ("Kraken's Cove Hideout", "Убежище в Бухте Кракена"),
        ("Labyrinth Hideout", "Убежище в лабиринте"),
        ("Limestone Hideout", "Известняковое убежище"),
        ("Mausoleum Hideout", "Убежище в мавзолее"),
        ("Monolith Hideout", "Убежище у монолита"),
        ("Overgrown Apex Hideout", "Убежище на заросшей вершине"),
        ("Plateau of the Gods Hideout", "Убежище на плато богов"),
        ("Prison Hideout", "Убежище в тюрьме"),
        ("Red Queen's Chambers Hideout", "Убежище в покоях Красной царицы"),
        ("Sacrificial Apex Hideout", "Убежище на вершине жертвоприношений"),
        ("Saints End Monastery Hideout", "Убежище в Монастыре святых"),
        ("Shoreline Hideout", "Убежище на берегу"),
        ("Shrine Hideout", "Убежище в святыне"),
        ("Sovereign Hideout", "Убежище на «Суверене»"),
        ("Sunken Palace Hideout", "Убежище в затопленном дворце"),
        ("Titan Apex Hideout", "Убежище на плечах Титана"),
        ("Transcendent Hideout", "Запредельное убежище"),
        ("Twisted Hideout", "Искажённое убежище"),
        ("Vastiri Plains Hideout", "Убежище равнин Вастири"),
        ("Vastiri Racecourse Hideout", "Убежище ипподрома Вастири"),
        ("Volcanic Cave Hideout", "Убежище в вулканической пещере"),
        ("Wildfire Clearing Hideout", "Убежище на выгоревшей поляне"),
    )
    for label in pair
}


def is_hub(zone: str) -> bool:
    name = norm(zone)
    return name in _TOWNS or name in _HIDEOUTS


def is_hideout(zone: str) -> bool:
    return norm(zone) in _HIDEOUTS


def _visible_bounds(client: QRect) -> QRect | None:
    # Windows keeps physical screen origins in Qt, even when it scales their sizes.
    # Compare intersections in native pixels before converting to the chosen screen's units.
    largest, bounds = 0, None
    for screen in QGuiApplication.screens():
        geometry, ratio = screen.geometry(), screen.devicePixelRatio()
        if not geometry.isValid() or ratio <= 0:
            continue
        origin = geometry.topLeft()
        overlap = client.intersected(QRect(origin, geometry.size() * ratio))
        area = overlap.width() * overlap.height()
        if area <= largest:
            continue
        largest = area
        point = origin + (overlap.topLeft() - origin) / ratio
        bounds = QRect(point, overlap.size() / ratio).intersected(screen.availableGeometry())
    return bounds if bounds and bounds.isValid() else None


def game_window(api) -> int | None:
    """Only a foreground window with the exact title qualifies, never a browser tab."""
    try:
        handle = api.GetForegroundWindow()
        if not handle:
            return None
        title = ctypes.create_unicode_buffer(512)
        if not api.GetWindowTextW(handle, title, len(title)):
            return None
        return handle if title.value.strip().casefold() == "path of exile 2" else None
    except (AttributeError, OSError, ctypes.ArgumentError):
        return None


def game_bounds(api, handle: int | None = None) -> QRect | None:
    """Accept a handle from game_window() and give up on focus or display changes."""
    try:
        if handle is None:
            handle = game_window(api)
        if not handle:
            return None
        hwnd = wintypes.HWND(handle)
        rect, origin = wintypes.RECT(), wintypes.POINT()
        if api.IsIconic(hwnd) or not api.GetClientRect(hwnd, ctypes.byref(rect)):
            return None
        if rect.right <= 0 or rect.bottom <= 0 or not api.ClientToScreen(hwnd, ctypes.byref(origin)):
            return None
        bounds = _visible_bounds(QRect(origin.x, origin.y, rect.right, rect.bottom))
        return bounds if api.GetForegroundWindow() == handle else None
    except (AttributeError, OSError, RuntimeError, ctypes.ArgumentError):
        return None


def dock(bounds: QRect, width: int, height: int) -> QPoint:
    """Center at the top, reducing the margin first when space is tight."""
    return bounds.topLeft() + QPoint(
        max(0, (bounds.width() - width) // 2), max(0, min(14, bounds.height() - height))
    )
