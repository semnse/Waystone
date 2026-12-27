"""Top-level desktop hint panel and explicit Windows hotkeys."""

import ctypes
import re
from ctypes import wintypes
from html import escape
from typing import ClassVar

from PySide6.QtCore import QAbstractNativeEventFilter, QPoint, Qt, QTimer
from PySide6.QtWidgets import QApplication, QLabel, QScrollArea, QVBoxLayout, QWidget

import atlas_guide
import atlas_passives
import endgame
import hud_placement
import impact_view
import journey as j
import plan_view
import swap
import tier_view
from design import (
    COLOR,
    GOLD,
    MINT,
    Atlas,
    Badge,
    ElidedLabel,
    btn,
    frame,
    hud_font,
    line,
    row,
    txt,
)

TRANSPARENCY = (0, 15, 28, 35, 45)
SCALE = (("Мелкий", "small"), ("Обычный", "normal"), ("Крупный", "large"))


COMPARE_KEYS = ("F3", "F2", "F4", "F5")


def compare_key(data):
    value = data.get("compare_key")
    return value if value in COMPARE_KEYS else COMPARE_KEYS[0]


class Hotkeys(QAbstractNativeEventFilter):
    ALT: ClassVar = {
        4101: ("Q", False, "inspect"),
        4102: ("E", False, "save"),
        4103: ("W", False, "toggle"),
        4104: ("T", False, "cycle"),
        4105: ("Q", True, "inspect"),
        4106: ("E", True, "save"),
        4107: ("W", True, "dock"),
        4108: ("T", True, "atlas_scan"),
    }
    FN: ClassVar = {
        4101: (COMPARE_KEYS[0], False, "inspect"),
        4102: ("F6", False, "save"),
        4103: ("F9", False, "toggle"),
        4104: ("F7", False, "cycle"),
        4105: (COMPARE_KEYS[0], True, "inspect"),
        4106: ("F6", True, "save"),
        4107: ("F9", True, "dock"),
        4108: ("F7", True, "atlas_scan"),
    }

    @classmethod
    def bindings(cls, data):
        if data.get("alt"):
            return cls.ALT
        primary = compare_key(data)
        return {
            number: (primary if action == "inspect" else key, shift, action)
            for number, (key, shift, action) in cls.FN.items()
        }

    @property
    def BINDINGS(self):
        return self.bindings(self.main.s.data)

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.bound, self.busy = [], []
        self.active = False
        self.foreground = None
        self.api = ctypes.WinDLL("user32", use_last_error=True)
        self.api.GetForegroundWindow.restype = wintypes.HWND
        self.api.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        self.api.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
        self.api.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
        self.handle = int(main.winId())
        application = QApplication.instance()
        if application is None:
            raise RuntimeError("Нет активного приложения Qt")
        application.installNativeEventFilter(self)

    def in_game(self):
        self.foreground = hud_placement.game_window(self.api)
        return self.foreground is not None

    def bounds(self):
        return hud_placement.game_bounds(self.api, self.foreground) if self.foreground else None

    def enable(self, enabled):
        if enabled == self.active:
            return
        self.active = enabled
        self.busy.clear()
        if not enabled:
            for n in self.bound:
                self.api.UnregisterHotKey(self.handle, n)
            self.bound.clear()
            return
        for n, (key, shifted, _) in self.BINDINGS.items():
            # MOD_NOREPEAT and optional MOD_ALT and MOD_SHIFT.
            alt = len(key) == 1
            vk = ord(key) if alt else 111 + int(key[1:])
            if self.api.RegisterHotKey(self.handle, n, 0x4000 | int(alt) | (4 if shifted else 0), vk):
                self.bound.append(n)
            else:
                self.busy.append(("Alt+" if alt else "") + ("Shift+" if shifted else "") + key)

    def stop(self):
        self.enable(False)
        application = QApplication.instance()
        if application is not None:
            application.removeNativeEventFilter(self)

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0312 and msg.wParam in self.bound:
                _, shifted, action = self.BINDINGS[msg.wParam]
                if self.in_game() or self.main.isActiveWindow() or self.main.global_shortcuts():
                    # Dispatch in Win32 order. Deferring only some actions would
                    # reorder F6, F5 and ring selection during a quick sequence.
                    self.main.shortcut(action, shifted)
                return True, 0
        return False, 0


class Overlay(QWidget):
    MODES = ("Маршрут", "Камни", "Зона", "Добыча", "Дерево")

    def __init__(self, main):
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Waystone · панель")
        self.main = main
        self.applied = None
        self.base_style = """
            QPushButton#hudMode, QPushButton#hudActive {
                background:transparent; border:0; border-bottom:2px solid #2d4151;
                border-radius:0; padding:2px 3px 4px; color:#a6bdcb; font-size:13px;}
            QPushButton#hudActive {color:#f4cb8a; border-color:#edbc72;}
            QPushButton#hudMode:hover, QPushButton#hudActive:hover {background:#213344;color:#f6e7d5;}
            QPushButton#hudCycle, QPushButton#hudClose {
                background:transparent; border:0; padding:2px 5px; font-size:12px; color:#afc7d6;}
            QPushButton#hudClose {font-size:18px; color:#cadce3;}
            QPushButton#hudCycle:hover, QPushButton#hudClose:hover {background:#283e50;}
            QPushButton#hudDock {background:#1b2a3a; border:1px solid #42586b; color:#dae7f1;
                font-size:12px; padding:3px 7px; border-radius:5px; min-height:18px;}
            QPushButton#hudDock:checked {background:#233e3c; color:#98e5d0; border-color:#43766c;}
            QPushButton#hudDock:hover {border-color:#f2c887;}
            QLabel#hudKey {
                background:#213649; border:1px solid #3b5266; border-radius:4px;
                color:#e2ecf3; font-size:12px; font-weight:600; padding:1px 5px;}
            QPushButton#hudAction {
                background:#285049; border:1px solid #44786f; border-radius:6px;
                color:#b4f1e2; font-size:13px; font-weight:600; padding:3px 10px;}
            QPushButton#hudAction:hover {background:#32655d;}
            QPushButton#ringChoice {padding:4px 8px; background:#1b2a3a; color:#b2c6d6;
                border:1px solid #36495d; font-size:13px;}
            QPushButton#ringChoice:hover {background:#233a4a;}
            QPushButton#ringChoice:checked {background:#303032; color:#f5cf91; border-color:#a08355;}
            QScrollArea#hudScroll, QScrollArea#hudScroll>QWidget>QWidget {
                background:transparent; border:0;}
        """
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(0)
        self.offset = None
        self._drag_from = None
        self.anchor = QPoint()
        self.dock_override = None
        self._location = None
        self.plan_location = None
        self.plan_override = None
        self.plan_detail = ""
        self.mode = 0
        self.message = ""
        self.kind = ""
        self.tone = "neutral"
        self.card = None
        self._links_for = None
        self._link_page = 0
        self._checked_at_open = set()
        self._zone_key = None
        self._zone_scroll = None
        self._zone_offset = 0
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.clear)
        self.reset_position()
        self.refresh()

    def appearance(self):
        data = self.main.s.data
        opacity = data.get("hud_transparency", 28)
        if type(opacity) is not int or opacity not in TRANSPARENCY:
            opacity = 28
        scale = data.get("hud_scale", "normal")
        size = 1 if scale == "large" else -1 if scale == "small" else 0
        if self.applied == (opacity, size):
            return
        self.applied = (opacity, size)
        self.setFixedWidth((356, 388, 432)[size + 1])
        # Alpha on the background only. Text, hotkeys and icons stay opaque.
        alpha = round(255 * (1 - opacity / 100))
        font = hud_font()
        self.setStyleSheet(
            self.base_style
            + f"""
            QFrame#hud {{background:rgba(9,18,27,{alpha}); border:1px solid rgba(143,184,186,143); border-radius:12px;}}
            QFrame#planCard {{background:rgba(11,22,32,{max(alpha, 240)}); border:1px solid #658387; border-radius:10px;}}
            QLabel, QPushButton {{font-family:"{font}"; font-size:{15 + size * 2}px;}}
            QLabel#strong {{font-size:{16 + size * 2}px;font-weight:600;}}
            QLabel#title {{font-size:{18 + size * 2}px;font-weight:600;}}
            QLabel#caption {{font-size:{14 + size * 2}px;color:#d6e2ec;}}
            QLabel#small {{font-size:{12 + size}px;color:#c6d8e4;}}
            QLabel#gold {{font-size:{14 + size}px;color:#ffda9c;}}
            QLabel#hudKey {{font-size:{12 + size}px;}}
            QPushButton#hudMode,QPushButton#hudActive {{font-size:{14 + size}px; padding:2px 3px 5px;}}
            QPushButton#hudMode {{color:#ccdde6;}}
            QPushButton#hudCycle, QPushButton#hudAction, QPushButton#mini, QPushButton#ringChoice {{
                font-size:{13 + size}px;}}
            QPushButton#hudLight {{font-family:"Segoe UI Symbol";font-size:18px;
                color:#d4e5eb; background:transparent; border:0; padding:2px 4px;}}
            QPushButton#hudLight:hover {{background:#314657; color:#ffdb96;}}
        """
        )

    def change_transparency(self):
        current = self.applied[0] if self.applied else 28
        value = TRANSPARENCY[(TRANSPARENCY.index(current) + 1) % len(TRANSPARENCY)]
        self.main.setting("hud_transparency", value)

    def reset_position(self):
        self.dock_override = None
        rect = self.main.screen().availableGeometry()
        xy = self.main.s.data.get("pos")
        self.anchor = rect.topLeft() + QPoint(22, 130)
        if (
            isinstance(xy, (list, tuple))
            and len(xy) == 2
            and all(type(n) is int and abs(n) < 1_000_000 for n in xy)
        ):
            pos = QPoint(*xy)
            if QApplication.screenAt(pos):
                self.anchor = pos
        self.clamp()

    def _update_location(self):
        # A loading frame can temporarily have no zone. Wait for the next
        # actual location rather than jumping to the other side and back.
        s = self.main.s
        zone = j.norm(s.snap["zone"])
        location = (s.context, s.snap.get("area_id"), zone, endgame.active(s))
        if self.plan_location != location:
            if self.plan_location and (self.plan_location[-1] or location[-1]):
                self.dismiss()
            self.plan_location = location
            self.plan_override = None
            self.plan_detail = ""
        if not zone and self._location and self._location[0] == s.context:
            return
        key = (s.context, zone)
        if self._location != key:
            self._location = key
            self.dock_override = None

    @property
    def docked(self):
        if self.dock_override is not None:
            return self.dock_override
        return bool(
            self.main.s.data.get("hud_auto_dock", True)
            and self._location
            and hud_placement.is_hub(self._location[1])
        )

    def toggle_dock(self):
        if self.offset is None:
            self.dock_override = not self.docked
            self.refresh()

    def _dock_button(self):
        hint = "Вернуть обычное положение" if self.docked else "Освободить место для тайника"
        key = "   ·   " + self.main.dock_hotkey if self.main.s.data.get("keys", True) else ""
        control = btn("Назад" if self.docked else "Тайник", self.toggle_dock, "hudDock", hint + key)
        control.setCheckable(True)
        control.setChecked(self.docked)
        control.setAccessibleName(hint)
        return control

    def _bounds(self, screen=None):
        if (
            self.main.game
            and self.main.game_rect is not None
            and (self.docked or "pos" not in self.main.s.data)
        ):
            rect = self.main.game_rect
            if rect.width() >= self.width() and rect.height() >= self.height():
                return rect
            screen = QApplication.screenAt(rect.center()) or screen
        return (screen or QApplication.screenAt(self.anchor) or self.main.screen()).availableGeometry()

    def _save_position(self, point, screen):
        # A drag at the stash must not overwrite the combat position.
        data = self.main.s.data
        key = "dock_offset" if self.docked else "pos"
        previous = data.get(key)
        anchor = self.anchor
        if self.docked:
            rect = self._bounds(screen)
            delta = point - hud_placement.dock(rect, self.width(), self.height())
            data[key] = [delta.x(), delta.y()]
        else:
            self.anchor = point
            data[key] = [point.x(), point.y()]
        self.clamp(screen)
        if not self.docked:
            self.anchor = self.pos()
            data[key] = [self.x(), self.y()]
        if not self.main.s.save():
            self.anchor = anchor
            if previous is None:
                data.pop(key, None)
            else:
                data[key] = previous
            self.clamp()
            self.main.refresh_screen()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self.offset = ev.globalPosition().toPoint() - self.pos()
            self._drag_from = (self.pos(), self._location, self.docked)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            ev.accept()

    def mouseMoveEvent(self, ev):
        if self.offset is not None and ev.buttons() & Qt.MouseButton.LeftButton:
            self.move(ev.globalPosition().toPoint() - self.offset)
            ev.accept()

    def mouseReleaseEvent(self, ev):
        if self.offset is not None and ev.button() == Qt.MouseButton.LeftButton:
            self.offset = None
            self.unsetCursor()
            start = self._drag_from
            self._drag_from = None
            if start and start[1:] == (self._location, self.docked) and self.pos() != start[0]:
                self._save_position(self.pos(), QApplication.screenAt(ev.globalPosition().toPoint()))
            else:
                self.clamp()
            ev.accept()

    def clamp(self, screen=None):
        if self.offset is not None:
            return
        # Keep the user's anchor when a taller mode briefly has to shift upwards.
        rect = self._bounds(screen)
        point = self.anchor
        if self.docked:
            point = hud_placement.dock(rect, self.width(), self.height())
            delta = self.main.s.data.get("dock_offset")
            if (
                isinstance(delta, list)
                and len(delta) == 2
                and all(type(n) is int and abs(n) < 1_000_000 for n in delta)
            ):
                point += QPoint(*delta)
        elif self.main.game and self.main.game_rect is not None and "pos" not in self.main.s.data:
            point = rect.topLeft() + QPoint(22, 130)
        self.move(
            max(rect.left(), min(rect.right() - self.width() + 1, point.x())),
            max(rect.top(), min(rect.bottom() - self.height() + 1, point.y())),
        )

    def dismiss(self):
        self.timeout.stop()
        self.message = ""
        self.kind = ""

    def clear(self):
        self.dismiss()
        self.refresh()
        self.main.visibility()

    def select(self, index):
        self.mode = index
        self._links_for = None
        self.clear()

    def cycle(self):
        self.select((self.mode + 1) % len(self.MODES))

    def show_in_game(self):
        s = self.main.s
        if not endgame.active(s):
            return True
        if (
            self.main.kit.active
            or self.main.drops.active
            or (self.kind and self.kind not in ("level", "stage"))
        ):
            return True
        if self.plan_override is not None:
            return self.plan_override
        return endgame.at_home(s.snap)

    def toggle_plan(self):
        self.plan_override = not self.show_in_game()
        self.plan_detail = ""
        self.clear()

    def expand_plan(self, key):
        self.plan_detail = "" if self.plan_detail == key else key
        self.refresh()

    def _plan_card(self, s):
        self.card, col = frame("planCard", (13, 8, 13, 10), 7)
        self.lay.addWidget(self.card)
        body, content = frame(gap=7)
        if s.awaiting_hero:
            content.addWidget(
                row(txt("ПЛАН ГЕРОЯ", "eyebrow"), None, btn("×", self.main.close_hud, "hudClose"))
            )
            self._login(content, s)
        else:
            plan_view.compact(self, content)
        scroll = QScrollArea()
        scroll.setObjectName("hudScroll")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        col.addWidget(scroll)
        self.card.show()
        self.card.ensurePolished()
        self.lay.activate()
        height = (QApplication.screenAt(self.anchor) or self.main.screen()).availableGeometry().height()
        self._size_body(body, content, scroll, max(180, min(392, height - 115)), 28)

    def notice(self, msg, tone="neutral", duration=11500, *, kind="info"):
        self.kind = kind
        self.message, self.tone = msg, tone
        self.refresh()
        self.timeout.start(duration)
        self.main.visibility()

    def compare(self):
        """The slot, verdict and numbers always come from the same current comparison."""
        self.notice("", kind="comparison")

    def _current_comparison(self, s):
        if self.kind != "comparison":
            return None
        result = s.comparison()
        if result is None or not s.candidate:
            self.dismiss()
            return None
        lines = [result["verdict"], j.SLOTS[s.slot] + "   ·   " + s.candidate["name"]]
        lines.extend(f"{r[0]} {r[-1]}" for r in result["rows"] if r[-1].startswith(("+", "-", "−")))
        self.message = "\n".join(lines)
        self.tone = result["tone"]
        return result

    def _ring_choices(self, col, s):
        buttons = []
        for slot in ("Ring1", "Ring2"):
            old = s.items.get(slot)
            label = j.SLOTS[slot]
            hint = old["name"] if old else "В слоте пока нет отметки"
            active = slot == s.slot
            button = btn(
                ("✓  " if active else "") + label,
                lambda key=slot: self.main.change_slot(key),
                "ringChoice",
                hint,
            )
            button.setCheckable(True)
            button.setChecked(active)
            button.setAccessibleName(label)
            buttons.append((button, 1))
        col.addWidget(row(*buttons, gap=7))

    def _heading(self, col, s, show_mode):
        _, _, toggle, cycle = self.main.hot
        keys = s.data.get("keys", True)
        emblem = Badge(38, s.level or "–")
        emblem.setToolTip("Уровень героя. Перетащи панель за заголовок.")
        emblem.setCursor(Qt.CursorShape.OpenHandCursor)
        build = ElidedLabel(j.short_build(s.stage), "strong")
        identity, names = frame(gap=0)
        identity.setCursor(Qt.CursorShape.OpenHandCursor)
        names.addWidget(build)
        if s.snap["name"] and s.snap["character_confirmed"]:
            hero = ElidedLabel(s.snap["name"], "small")
            hero.setStyleSheet(f"color:{MINT};")
            names.addWidget(hero)
        light = btn(
            "◐",
            self.change_transparency,
            "hudLight",
            f"Прозрачность фона {self.applied[0] if self.applied else 28}%. Нажми, чтобы изменить.",
        )
        light.setAccessibleName("Прозрачность фона")
        col.addWidget(
            row(
                emblem,
                identity,
                None,
                btn(f"{cycle}  ›" if keys else "Режим  ›", self.cycle, "hudCycle", "Следующий режим"),
                self._dock_button(),
                light,
                btn("×", self.main.close_hud, "hudClose", "Скрыть панель   " + (toggle if keys else "")),
                gap=5,
            )
        )
        tabs = row(
            *(
                btn(
                    title,
                    lambda n=i: self.select(n),
                    "hudActive" if i == self.mode and show_mode else "hudMode",
                )
                for i, title in enumerate(self.MODES)
            ),
            gap=0,
        )
        col.addWidget(tabs)
        if s.gear_change and self.kind == "comparison":
            col.addWidget(txt(s.gear_change + " Вещи → Приоритеты вещей", "small", True, GOLD))
        elif (
            self.kind == "comparison"
            and s.stage
            and s.stage.get("updated_export")
            and s.gear_profile == "cyclone"
        ):
            col.addWidget(txt("Камни из файла · Вещи — " + s.gear_mode, "small", True))

    def _choose_character(self):
        self.main.restore_window()
        self.main.confirm_dialog()

    def _login(self, col, s):
        col.addWidget(txt(f"Сейчас играешь за {s.snap['name']}?", "title", True))
        if s.snap["zone"]:
            col.addWidget(txt(s.snap["zone"], "strong", True, MINT))
        if s.snap["error"]:
            col.addWidget(txt(s.snap["error"], "caption", True, GOLD))
        if s.candidate:
            col.addWidget(txt("Скопировано   ·   " + s.candidate["name"], "strong", True, GOLD))
            hint = "Вещь пока не сохранена. Подтверди героя для сравнения."
        elif self.message and self.tone == "warn":
            hint = self.message
        else:
            hint = "Пока журнал не сообщил имя, выбери героя для подсказок и отметок."
        col.addWidget(txt(hint, "caption", True))
        col.addWidget(
            row(
                (btn("Это я", self.main.confirm, "hudAction"), 1),
                (btn("Указать героя", self._choose_character, "mini"), 1),
            )
        )

    def _warnings(self, col, s):
        if self.main.gear_link.pending and not self.message and not self.main.kit.active:
            col.addWidget(
                row(
                    (txt("Комплект в файле изменился", "caption", True, GOLD), 1),
                    btn("Проверить", self.main.open_kit, "mini"),
                )
            )
        if s.snap["error"]:
            col.addWidget(txt(s.snap["error"], "caption", True, GOLD))
        elif not s.snap["character_confirmed"]:
            name = s.snap["name"]
            hint = f"Сейчас играешь за {name}?" if name else "Выбери героя до первого повышения уровня."
            col.addWidget(
                row(
                    (txt(hint, "caption", True, GOLD), 1),
                    btn("Это я", self.main.confirm, "hudAction")
                    if name
                    else btn("Выбрать", self.main.restore_window, "mini"),
                )
            )
        elif s.stage_notice and not self.message and not self.main.kit.active and self.mode != 2:
            notice = txt(s.stage_notice, "caption", True, GOLD)
            if s.fixed:
                auto = btn("Вернуть авто", lambda: self.main.change_stage(""), "hudAction")
                auto.setAccessibleName("Вернуть автовыбор этапа")
                col.addWidget(row((notice, 1), auto))
            else:
                col.addWidget(notice)
        busy = self.main.keys.busy if self.main.keys else []
        if busy:
            col.addWidget(txt("Клавиши заняты · " + ", ".join(busy), "caption", True, GOLD))

    def _progress(self, col, s):
        """Show a level or guide change without covering a live route."""
        if self.kind == "stage":
            if s.stage_gap:
                caption, button, page = s.stage_notice, "Мои гайды", 6
            else:
                caption = "Этап изменился   ·   " + j.readable_stage(s.stage)
                button, page = "К этапу", 2
        else:
            caption, button, page = self.message.splitlines()[0], "К дереву", 1
        hint = txt(caption, "caption", True, COLOR[self.tone])
        hint.setToolTip(escape(self.message).replace("\n", "<br>"))
        col.addWidget(row((hint, 1), btn(button, lambda: self.main.restore_window(page), "mini")))

    def _notification(self, col, s, result):
        title, *notes = self.message.splitlines()
        ring = result and s.slot in ("Ring1", "Ring2") and s.items.get(s.slot)
        effect = result.get("effect", {}) if result else {}
        urgent = effect.get("risks", [])
        dangers = [key for key, pct in effect.get("damage_pct", {}).items() if pct > 0]
        dense = len(urgent) + len(dangers) > 1
        decision = result.get("decision") if result else None
        votes = impact_view.choice_line(self.main, result, compact=True) if decision else None
        plan = None
        weapon = bool(result and s.slot.startswith("Weapon") and s.items.get(s.slot))
        if decision:
            waiting = self.main.calculator.pending and not (
                urgent
                or dangers
                or result.get("equip_error")
                or result.get("model")
                or s.slot.startswith(("Flask", "Charm"))
            )
            plan = None if waiting else impact_view.loot_header(self.main, result)
            verdict = impact_view.loot_title(plan, decision, "title", waiting)
            search = impact_view.trade_button(self.main, result, plan)
            if search:
                col.addWidget(row((verdict, 1), search))
            elif weapon:
                col.addWidget(row((verdict, 1), txt(j.SLOTS[s.slot], "caption", color=GOLD)))
            else:
                col.addWidget(verdict)
            if (
                not dense
                or (
                    plan and (plan.kind in ("unpriced", "asking") or plan.reason.startswith("Ориентир рынка"))
                )
            ) and (info := impact_view.loot_line(self.main, result, plan, compact=True)):
                col.addWidget(info)
            if check := impact_view.gear_verdict(plan, decision):
                col.addWidget(check)
            if votes and s.auto_learn and decision.get("personalized") and not waiting:
                col.addWidget(votes)
                votes = None
        else:
            col.addWidget(txt(title, "title", True, COLOR.get(self.tone)))
        extra = 0
        if result:
            if ring and not dense:
                col.addWidget(txt("Надето   ·   " + ring["name"], "caption", True))
            item = s.candidate["name"]
            label = "Находка" if s.slot in ("Ring1", "Ring2") else j.SLOTS[s.slot]
            flask = s.candidate.get("kind") in {"life_flask", "mana_flask"}
            if flask:
                label = "Флакон жизни" if s.candidate["kind"] == "life_flask" else "Флакон маны"
                label += " " + ("II" if s.slot == "Flask2" else "I")
            if ring and dense:
                col.addWidget(
                    row(
                        (ElidedLabel(ring["name"], "caption"), 1),
                        txt("→", "caption", color=MINT),
                        (ElidedLabel(item, "strong"), 1),
                        gap=5,
                    )
                )
            elif weapon:
                old = impact_view.short(s.items[s.slot]["name"], 23)
                col.addWidget(txt(old + "   →   " + impact_view.short(item, 27), "strong", True))
            else:
                col.addWidget(txt(label + "   ·   " + item, "strong", True))
            if flask and s.items.get(s.slot):
                col.addWidget(txt("Надето   ·   " + s.items[s.slot]["name"], "caption", True))
            thresholds = result.get("thresholds", [])
            blocked = result.get("equip_error")
            mismatch = effect.get("set_mismatch")
            incomplete = result.get("incomplete")
            if (
                decision
                and not (urgent or blocked or mismatch or dangers)
                and decision["why"] not in thresholds
            ):
                why = decision["why"] if s.slot in s.items else self.main.baseline_hint("Уже надето")
                if (
                    result.get("model")
                    and not result.get("model_risk")
                    and decision["action"] not in ("wait", "trade")
                ):
                    why = result["model"]["summary"]
                col.addWidget(txt(why, "caption", True, "#e0edf5"))
            if (
                decision
                and result.get("model")
                and (result.get("model_risk") or decision["action"] in ("wait", "trade"))
                and not (blocked or urgent or dangers)
            ):
                col.addWidget(txt(result["model"]["summary"], "caption", True))
            if result.get("alternative_risk"):
                col.addWidget(txt(result["alternative_risk"], "caption", True, GOLD))
            if result.get("guide_line") and not (urgent or dangers or blocked):
                col.addWidget(txt(result["guide_line"], "small", True))
            if (
                s.build_model
                and not result.get("model")
                and not (blocked or flask or s.slot.startswith("Charm"))
            ):
                col.addWidget(txt(self.main.calculator.explanation(), "small", True, GOLD))
            if blocked:
                col.addWidget(txt(result["reasons"][0], "strong", True, COLOR["bad"]))
            if mismatch:
                col.addWidget(txt(mismatch, "caption", True, GOLD))
            requirements = impact_view.compact_requirements(effect) if urgent else ""
            if urgent:
                warning = txt(requirements or urgent[0], "caption", True, COLOR["bad"])
                if requirements:
                    warning.setToolTip(escape("\n".join(urgent)).replace("\n", "<br>"))
                col.addWidget(warning)
            elif thresholds and not dangers and not result.get("model"):
                col.addWidget(txt(thresholds[0], "caption", True, GOLD))
            flags = []
            if len(urgent) > 1 and not requirements:
                flags.append(f"Ещё рисков — {len(urgent) - 1}")
            if (
                incomplete
                and not result.get("model")
                and not (decision and decision.get("source") == "Неполные данные")
            ):
                flags.append(impact_view.partial_label(result))
            if flags:
                col.addWidget(txt("   ·   ".join(flags), "caption", True, GOLD))
            if not (blocked or urgent or dangers or mismatch or result.get("model")) and (
                relative := impact_view.gear_percentages(result)
            ):
                col.addWidget(txt(relative, "caption", True))
            if dangers:
                impact_view.resistances(col, result, compact=True)
            measured = impact_view.measured_labels(result)
            deltas = [r for r in result["rows"] if r[0] not in measured and r[-1].startswith(("+", "-", "−"))]
            if blocked or (
                self.tone == "bad" and not title.startswith("Лучше оставить") and not urgent and not flask
            ):
                deltas = []
            limit = 2 if urgent or dangers else 3 if thresholds or result.get("personal") else 4
            if result.get("check_requirements") and not (blocked or urgent or dangers or mismatch):
                limit = 5
            shown = deltas[:limit]
            if len(deltas) > limit and len({d[-1][0] for d in shown}) == 1:
                shown[-1] = next((r for r in deltas[limit:] if r[-1][0] != shown[0][-1][0]), shown[-1])
            extra = len(deltas) - len(shown)
            if shown:
                block, lines = frame(gap=1)
                values = []
                for label, before, after, change in shown:
                    color = MINT if change.startswith("+") else COLOR["bad"]
                    if label.startswith("Длительность"):
                        color = GOLD
                    amount = txt(change, "gold", color=color)
                    amount.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    values.append(amount)
                    lines.addWidget(
                        row(
                            (txt(label, "caption", True), 1),
                            txt(before + " → " + after, "caption"),
                            amount,
                            gap=8,
                        )
                    )
                # The row is measured before Qt reparents it into the HUD. Use
                # the actual bundled typeface and selected size for the numbers.
                from PySide6.QtGui import QFont, QFontMetrics

                number_font = QFont(hud_font())
                number_font.setPixelSize(14 + (self.applied[1] if self.applied else 0))
                number_font.setWeight(QFont.Weight.DemiBold)
                metrics = QFontMetrics(number_font)
                change_width = max(metrics.horizontalAdvance(amount.text()) for amount in values) + 5
                for amount in values:
                    amount.setFixedWidth(change_width)
                col.addWidget(block)
            if result.get("conditional") and not result.get("incomplete") and not blocked:
                derived = result["conditional"][0]
                col.addWidget(
                    txt(
                        f"{derived['label']}   {swap.number(derived['delta'])} до множителей",
                        "caption",
                        True,
                        GOLD,
                    )
                )
            notes = []
            if not dangers:
                impact_view.resistances(col, result, compact=True)
            if (
                decision
                and decision["detail"]
                and (decision["action"] != "take" or decision.get("personalized"))
                and not (urgent or blocked or dangers)
            ):
                notes.append(
                    "Подробнее → Показатели героя" if result.get("check_requirements") else decision["detail"]
                )
        for note in notes:
            col.addWidget(txt(note, "caption" if result else "", True))
        if result:
            if votes and (not plan or result.get("previous_choice") or result.get("personal")):
                col.addWidget(votes)
            label = "Подробнее"
            actions = [btn(label, lambda: self.main.restore_window(3), "hudAction"), None]
            if extra:
                actions[0].setToolTip(f"Открыть сравнение. Ещё изменений в таблице — {extra}.")
            if result.get("affixes"):
                h = result.get("highlight")
                action = tier_view.hud_label(h)
                b = btn(
                    action,
                    lambda: self.main.open_tiers(tier_view.NOW),
                    "mini",
                    tier_view.piece_label(h) if h else "Показать диапазоны и тиры",
                )
                b.setAccessibleName("Свойства находки")
                actions.append(b)
            if not result.get("equip_error"):
                actions.append(self.main.equip_button("Уже надето", "mini"))
            return row(*actions, gap=6)
        elif self.kind == "saved" and s.undo:
            col.addWidget(
                row(
                    btn("Отменить", self.main.undo_gear, "mini"),
                    None,
                    btn("К подсказке", self.clear, "hudAction"),
                )
            )

    def _tree(self, col, s, show_map):
        if s.goal_notice:
            col.addWidget(txt(s.goal_notice, "caption", True, GOLD))
        path = s.path_nodes
        if len(path) < 2:
            if not show_map and s.description and not s.targets and not s.stage_gap:
                note = " ".join(s.description.split())
                col.addWidget(
                    txt(
                        j.readable_stage(s.stage)
                        + "   ·   "
                        + (note if len(note) <= 145 else note[:144] + "…"),
                        "caption",
                        True,
                    )
                )
                return
            col.addWidget(txt(self.main.no_path(), "caption", True))
            return
        name, stat = j.title(path[1]), j.describe(path[1])
        node = txt("Взять " + name, "strong", True, GOLD)
        details = txt(stat, "caption", True)
        node.ensurePolished()
        details.ensurePolished()
        if (
            node.fontMetrics().horizontalAdvance(node.text()) + details.fontMetrics().horizontalAdvance(stat)
            < 307
        ):
            node.setMinimumWidth(node.fontMetrics().horizontalAdvance(node.text()) + 4)
            col.addWidget(row(node, details, gap=8))
        else:
            col.addWidget(node)
            if stat:
                col.addWidget(details)
        count = len(path) - 1
        cost = (
            "очко"
            if count % 10 == 1 and count % 100 != 11
            else ("очка" if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14) else "очков")
        )
        source, target = j.title(path[0]), j.title(path[-1])
        route = f"{source}  →  {target}" if source != target else f"До цели {target}"
        col.addWidget(txt(f"{route}   ·   {count} {cost}", "caption", True))
        if show_map:
            atlas = Atlas(s)
            atlas.setFixedHeight(155)
            atlas.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            col.addWidget(atlas)

    def _zone(self, col, s, actions):
        zone = s.snap["zone"]
        nav = s.nav
        here = bool(s.quest and j.matches(s.quest, zone))
        place = txt(zone or "Жду входа в зону", "title" if actions else "strong", True, MINT)
        ctx = s.context

        def done(key, caption, description):
            button = btn(caption, lambda: self.main.mark_here(key, zone, ctx), "hudAction", description)
            button.setAccessibleName("Готово · " + key)
            return button

        bar: list = [(place, 1)]
        if here and s.quest[3] != "route" and not s.last_task:
            tag = "Лига" if s.quest[3] == "league" else "Важно" if j.important(s.qkey) else "Бонус"
            bar.append(txt(tag, "small", color=GOLD))
        if here:
            bar.append(done(s.qkey, "Готово", s.quest[1]))
        if s.last_task and not actions:
            key = s.last_task[2]
            bar.append(
                btn(
                    "Отмена",
                    lambda: self.main.mark_here(key, zone, ctx, True),
                    "mini",
                    "Убрать последнюю отметку в этой зоне",
                )
            )
        elif actions or nav.atlas:
            bar.append(btn("Atlas" if nav.atlas else "Кампания", lambda: self.main.open_route(), "mini"))
        col.addWidget(row(*bar, gap=5))
        if nav.atlas:
            title = atlas_guide.STEPS[s.qkey].title if s.qkey else "Legacy of the Precursors"
            col.addWidget(txt("Atlas  ·  " + title, "gold", True))
        elif actions and s.snap.get("area_level"):
            col.addWidget(txt(f"Акт {s.act}   ·   Ур. зоны {s.snap['area_level']}", "small"))
        if nav.travel:
            col.addWidget(txt(nav.travel, "gold", True))
        elif s.quest:
            if not here:
                col.addWidget(txt("Цель  ·  " + s.quest[0], "gold", True))
            col.addWidget(txt(s.quest[1] if actions else nav.short, "", True))
            if s.quest[2]:
                col.addWidget(txt(s.quest[2], "caption", True, MINT if j.important(s.qkey) else GOLD))
        elif not nav.go:
            if zone:
                col.addWidget(txt("Зона не найдена. Выбери акт в кампании.", "caption", True))
            return
        if nav.progress:
            col.addWidget(txt(nav.progress, "small", True))
        if nav.atlas:
            advice = atlas_passives.for_session(s)
            col.addWidget(line())
            col.addWidget(
                row(
                    (txt(advice.summary, "caption", True, MINT), 1),
                    btn("Atlas Passive Tree", self.main.open_atlas_tree, "mini"),
                )
            )
            if advice.next_node:
                col.addWidget(txt(advice.next_node.path_hint, "small", True))
            pending = len(atlas_passives.journal_changes(s))
            if pending:
                col.addWidget(txt(f"Сверь журнал в Atlas Passive Tree   ·   {pending}", "small", True, GOLD))
            elif s.data.get("keys", True):
                col.addWidget(txt(self.main.atlas_hotkey + "  ·  Снимок дерева Atlas", "small", True))
        nearby = nav.nearby
        if (
            not actions
            and nearby
            and (nav.travel or (j.norm(zone) == "kingsmarch" and s.qkey == "quest4.43"))
        ):
            col.addWidget(
                row(btn(f"Другие задачи  ·  {len(nearby)}  ›", lambda: self.select(2), "mini"), None)
            )
            return
        limit = max(1, sum(x["important"] for x in nearby))
        for index, side in enumerate(nearby if actions else nearby[:limit]):
            if index and not actions:
                if side["quick"]:
                    col.addWidget(txt(side["quick"], "caption", True, MINT))
                    continue
                col.addWidget(txt(side["short"], "caption", True, "#edf4f6"))
                if side["reward"]:
                    col.addWidget(txt(side["reward"], "caption", True, MINT))
                continue
            col.addWidget(line())
            tag = "Важные награды" if limit > 1 and not actions else side["label"]
            heading: list = [(txt(tag, "gold", True), 1)]
            if actions:
                if side["local"]:
                    heading.append(done(side["key"], "Готово", side["action"]))
                heading.append(btn("К заданию", lambda k=side["key"]: self.main.sidequest(k), "mini"))
            else:
                more = f"Ещё {len(nearby) - limit}  ›" if len(nearby) > limit else "В зоне  ›"
                heading.append(
                    btn(more, lambda: self.select(2), "mini", "Показать задачи и награды этой зоны")
                )
            col.addWidget(row(*heading, gap=5))
            if not actions and limit > 1 and side["quick"]:
                col.addWidget(txt(side["quick"], "caption", True, MINT))
                continue
            col.addWidget(txt(side["action"] if actions else side["short"], "caption", True, "#edf4f6"))
            if side["reward"] and (
                actions or side["important"] or not side["local"] or side["key"] == "quest3.28"
            ):
                col.addWidget(txt(side["reward"], "caption", True, MINT))
            if actions and side["local"] and not side.get("turn_in") and j.direction(side["key"]) != nav.go:
                col.addWidget(txt("Путь  →  " + j.direction(side["key"]), "small", True))

    def _turn_links(self, page):
        self._link_page = page
        self.refresh()

    def _links(self, col, s):
        active = [skill for skill in s.skills if skill["active"]]
        context = s.link_context
        signature = context, tuple(j.gem_key(skill) for skill in active)
        # Prioritise unchecked links on entry. Don't slide a different action under
        # the pointer when the user checks a row and wants to undo that same row.
        if signature != self._links_for:
            self._links_for = signature
            self._link_page = 0
            self._checked_at_open = {key for key in signature[1] if s.checks.get(key)}
        active.sort(key=lambda skill: j.gem_key(skill) in self._checked_at_open)
        count = len(active)
        pages = (count + 2) // 3
        page = self._link_page
        visible = active[page * 3 : page * 3 + 3]
        _, verified = j.link_progress(active, s.checks)
        label = txt(f"Проверено   {len(verified)} / {count}", "caption", True)
        controls = []
        if pages > 1:
            previous = btn("‹", lambda: self._turn_links((page - 1) % pages), "hudCycle", "Предыдущие связки")
            following = btn("›", lambda: self._turn_links((page + 1) % pages), "hudCycle", "Следующие связки")
            previous.setAccessibleName("Предыдущие связки")
            following.setAccessibleName("Следующие связки")
            controls.extend([previous, txt(f"{page + 1}/{pages}", "small"), following])
        pending, _ = j.link_progress(visible, s.checks)
        if pending:
            first = j.gem_key(pending[0])
            jump = btn(
                "К связке",
                lambda: self.main.show_pending_link(first),
                "hudAction",
                "Открыть первую непроверенную связку на этой странице",
            )
        else:
            jump = btn("Все связки", lambda: self.main.restore_window(2), "mini")
        col.addWidget(row((label, 1), *controls, jump, gap=5))
        for skill in visible:
            key = j.gem_key(skill)
            checked = bool(s.checks.get(key))
            name = skill["name"]
            action = "Отмена" if checked else "Проверено"
            toggle = btn(
                action,
                lambda k=key, value=not checked: self.main.mark(k, value, context),
                "mini" if checked else "hudAction",
                ("Снять отметку" if checked else "Подтвердить проверку") + " · " + name,
            )
            toggle.setAccessibleName(action + " · " + name)
            title = txt(("✓  " if checked else "") + name, "strong", True, MINT if checked else GOLD)
            group, lines = frame(gap=2)
            lines.addWidget(row((title, 1), toggle, gap=5))
            detail = (
                skill.get("support_change")
                or "  ·  ".join(skill["active_supports"])
                or skill["note"]
                or "Без поддержек на этом уровне"
            )
            lines.addWidget(txt(detail, "caption", True, "#cfdee7"))
            col.addWidget(group)

    def _list(self, col, s):
        if self.mode == 3:
            col.addWidget(
                row(
                    btn("Разобрать лут", self.main.drops.review, "hudAction"),
                    None,
                    btn(f"Комплект  ·  {len(s.items)}", self.main.open_kit, "mini", "Открыть надетые вещи"),
                )
            )
            groups = j.loot(s)
        else:
            if any(skill["active"] for skill in s.skills):
                self._links(col, s)
                return
            groups = []
            if s.skills:
                col.addWidget(row(btn("Предпросмотр", lambda: self.main.restore_window(2), "mini"), None))
        if not groups and s.stage_gap:
            col.addWidget(btn("Выбрать этап", lambda: self.main.restore_window(6), "hudAction"))
        elif not groups and s.description:
            col.addWidget(txt("Заметки   ·   " + j.readable_stage(s.stage), "strong", True, GOLD))
            note = s.description
            col.addWidget(txt(note if len(note) <= 380 else note[:379] + "…", "caption", True))
            if len(note) > 380:
                col.addWidget(btn("Весь текст", lambda: self.main.restore_window(2), "hudAction"))
        elif not groups and s.skills:
            boundary = s.transition[0] if s.transition else s.stage["end"] + 1
            starts = [
                start
                for skill in s.skills
                if s.level < (start := max(skill["start"], s.stage["start"])) < boundary
                and start <= skill["end"]
            ]
            hint = (
                f"Первые умения появятся с ур. {min(starts)}."
                if s.level and starts
                else "На этом уровне нет активных умений."
            )
            col.addWidget(txt(hint, "", True))
        elif not groups:
            col.addWidget(
                txt(
                    "На этом этапе нет активных умений."
                    if s.stage
                    else "Выбери гайд во вкладке «Мои гайды».",
                    "",
                    True,
                )
            )
        for label, value in groups:
            label = label or "Предмет"
            group, lines = frame(gap=2)
            lines.addWidget(txt(label, "strong", True, MINT if label.startswith("✓") else GOLD))
            lines.addWidget(txt(value, "caption", True, "#cfdee7"))
            col.addWidget(group)

    def _remember_zone(self, s):
        # Each refresh replaces the scroll area. Only a scroll from this same
        # hero and zone may survive, including a temporary item comparison.
        key = (s.context, s.snap["zone"]) if self.mode == 2 and not s.awaiting_hero else None
        if key is None or key != self._zone_key:
            self._zone_offset = 0
        elif self._zone_scroll is not None:
            bar = self._zone_scroll.verticalScrollBar()
            if bar.maximum():
                self._zone_offset = -1 if bar.value() == bar.maximum() else bar.value()
        self._zone_key = key
        self._zone_scroll = None

    def _zone_receipt(self, col, s):
        ctx, zone, key = s.last_task
        record = next((r for k, r in j.tasks(s.act, s.profile) if k == key), None) if s.act else None
        caption = (record[2] or record[1]) if record else "Шаг кампании"
        if key in atlas_guide.STEPS:
            caption = atlas_guide.STEPS[key].title
        label = ElidedLabel("Отмечено   ·   " + caption, "caption")
        undo = btn(
            "Отмена",
            lambda: self.main.mark_here(key, zone, ctx, True),
            "mini",
            "Убрать последнюю отметку в этой зоне",
        )
        col.addWidget(row((label, 1), undo))

    def refresh(self):
        s = self.main.s
        self._update_location()
        self._remember_zone(s)
        self.appearance()
        if self.card is not None:
            self.lay.removeWidget(self.card)
            self.card.hide()
            self.card.deleteLater()
        result = self._current_comparison(s)
        if (
            endgame.active(s)
            and not (self.main.kit.active or self.main.drops.active)
            and (not self.kind or self.kind in ("level", "stage"))
        ):
            self._plan_card(s)
            return
        inline = self.kind in ("stage", "level") and bool(s.nav.go)
        takeover = bool(self.message) and not inline
        self.card, col = frame("hud", (12, 6, 12, 8), 6)
        self.lay.addWidget(self.card)
        if s.awaiting_hero:
            col.addWidget(
                row(
                    Badge(30),
                    txt("НОВЫЙ ВХОД", "eyebrow"),
                    None,
                    self._dock_button(),
                    btn("×", self.main.close_hud, "hudClose", "Скрыть панель"),
                )
            )
            col.addWidget(line())
        else:
            self._heading(col, s, not takeover)
        if result and s.slot in ("Ring1", "Ring2") and not (s.awaiting_hero or self.main.kit.active):
            self._ring_choices(col, s)
        body, content = frame(gap=6)
        compare_actions = None
        if not s.awaiting_hero:
            self._warnings(content, s)
            if inline and not self.main.kit.active:
                self._progress(content, s)
        if s.awaiting_hero:
            self._login(content, s)
        elif self.main.kit.active:
            self.main.kit.show(content)
        elif self.main.drops.active:
            self.main.drops.show(content)
        elif takeover and self.kind == "batch":
            title, *notes = self.message.splitlines()
            content.addWidget(txt(title, "title", True, MINT))
            for note in notes:
                content.addWidget(txt(note, "caption", True))
            selected = self.main.drops.selected
            fit = None
            if selected and selected.item and j.slots_for(selected.item):
                fit = btn("Примерить", lambda: self.main.drops.compare(selected), "mini")
            compare_actions = row(
                btn("Открыть добычу", self.main.drops.review, "hudAction"),
                fit,
                None,
                btn("Скрыть", self.clear, "mini"),
            )
        elif takeover:
            compare_actions = self._notification(content, s, result)
        elif self.mode in (1, 3):
            self._list(content, s)
        else:
            if self.mode in (0, 2):
                self._zone(content, s, self.mode == 2)
            if self.mode == 4 or (self.mode == 0 and (not s.nav.atlas or len(s.path_nodes) >= 2)):
                if self.mode == 0:
                    content.addWidget(line())
                self._tree(content, s, self.mode == 4)

        # Scroll only unusually long builds or warnings. Controls stay in view.
        scroll = QScrollArea()
        scroll.setObjectName("hudScroll")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # Allow exceptionally long uninterrupted item or character names to wrap.
        for label in body.findChildren(QLabel):
            if label.wordWrap():
                label.setText(re.sub(r"([^\s\u200b]{15})(?=[^\s\u200b]{6})", r"\1" + "\u200b", label.text()))
        scroll.setWidget(body)
        col.addWidget(scroll)
        if compare_actions is not None:
            col.addWidget(compare_actions)
        if self._zone_key and not (self.main.kit.active or self.main.drops.active or takeover):
            self._zone_scroll = scroll
            if s.last_task:
                self._zone_receipt(col, s)
        if not (s.awaiting_hero or self.main.kit.active or self.main.drops.active or takeover) and s.nav.go:
            col.addWidget(line())
            arrow = txt("Дальше  →  " + s.nav.go, "gold", True, GOLD)
            arrow.setAccessibleName("Куда дальше")
            col.addWidget(arrow)
        col.addWidget(line())
        inspect, save, _, _ = self.main.hot
        if s.awaiting_hero:
            col.addWidget(txt("При повышении уровня герой определится сам.", "small", True))
        elif self.main.kit.active or self.main.drops.active:
            col.addWidget(row(txt("Ctrl+C", "hudKey"), txt("Добавить вещь в список", "small"), None))
        elif not s.data.get("keys", True):
            col.addWidget(txt("Горячие клавиши выключены в настройках", "small", True))
        elif self.kind == "batch" and takeover:
            col.addWidget(txt(f"В партии  ·  {len(self.main.drops.book.rows)} из 64", "small", True))
        elif s.data.get("quick_loot"):
            label = inspect if self.main.quick_f5 else "Ctrl+C → " + inspect
            col.addWidget(
                row(
                    txt(label, "hudKey"),
                    txt("В добычу", "small"),
                    None,
                    btn(f"Список  ·  {len(self.main.drops.book.rows)}", self.main.drops.review, "mini"),
                )
            )
        elif self.main.quick_f5:
            second = (result and s.slot == "Ring2") or (
                self.kind == "saved" and s.undo and s.undo[0] == "Ring2"
            )
            hints = [txt(inspect, "hudKey"), txt("Сравнить в игре", "small"), None]
            if not (result and result.get("equip_error")):
                hints.extend(
                    [
                        txt("Ctrl+C", "hudKey"),
                        txt("→", "caption"),
                        txt("Shift+F6" if second else "F6", "hudKey"),
                        txt("Надето II" if second else "Надето", "small"),
                    ]
                )
            col.addWidget(row(*hints, gap=5))
        elif result and result.get("equip_error"):
            key = "Shift+" + inspect if s.slot == "Ring2" else inspect
            col.addWidget(
                row(
                    txt("Ctrl+C", "hudKey"),
                    txt("→", "caption"),
                    txt(key, "hudKey"),
                    txt("Сравнить другую вещь", "small"),
                    None,
                    gap=5,
                )
            )
        elif (result and s.slot == "Ring2") or (self.kind == "saved" and s.undo and s.undo[0] == "Ring2"):
            col.addWidget(
                row(
                    txt("Shift+" + inspect, "hudKey"),
                    txt("Сравнить II", "small"),
                    None,
                    txt("Shift+" + save, "hudKey"),
                    txt("Надето II", "small"),
                    gap=4,
                )
            )
        else:
            col.addWidget(
                row(
                    txt("Ctrl+C", "hudKey"),
                    txt("→", "caption"),
                    txt(inspect, "hudKey"),
                    txt("Сравнить", "small"),
                    None,
                    txt(save, "hudKey"),
                    txt("Запомнить", "small"),
                    gap=5,
                )
            )
        self.card.show()
        self.card.ensurePolished()
        self.lay.activate()
        height = (QApplication.screenAt(self.anchor) or self.main.screen()).availableGeometry().height()
        limit = max(190, min(304, int(height * 0.40) - 104))
        if result and result.get("decision", {}).get("action") == "block":
            # Include the disposition and gear verdict without pushing the last
            # risk or item gain below the fold on the large font setting.
            limit = max(limit, min(344, height - 220))
        self._size_body(body, content, scroll, limit, 26)

    def _size_body(self, body, content, scroll, limit, padding):
        assert self.card is not None
        width = self.width() - padding
        needed = (
            content.totalHeightForWidth(width) if content.hasHeightForWidth() else content.sizeHint().height()
        )
        if needed > limit:
            width -= scroll.verticalScrollBar().sizeHint().width() + 3
            if content.hasHeightForWidth():
                needed = content.totalHeightForWidth(width)
        body.setFixedSize(width, needed)
        scroll.setFixedHeight(min(limit, needed))
        self.setFixedHeight(self.card.sizeHint().height())
        if self._zone_scroll is not None and self._zone_offset:
            bar = scroll.verticalScrollBar()
            bar.setValue(bar.maximum() if self._zone_offset == -1 else self._zone_offset)
        self.clamp()
