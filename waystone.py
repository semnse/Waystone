"""Waystone • a local Path of Exile 2 campaign companion for Windows."""

import ctypes
import datetime
import multiprocessing
import os
import sys
import traceback
from ctypes import wintypes
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread

from PySide6.QtCore import QLockFile, QPoint, QRect, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
)

import atlas_review
import atlas_scan
import ee2_prices
import endgame
import gear
import guide_update_view
import impact_view
import journey as j
import library
import local_choice
import loot_batch
import loot_market
import loot_prices
import loot_view
import pob_client
import pob_connect
import pob_start
import pob_sync
import point_compare
import tier_view
import tree_source
import views
import wardrobe
from artwork import with_icon
from design import (
    GOLD,
    MINT,
    QSS,
    Badge,
    ElidedLabel,
    btn,
    combo,
    frame,
    hud_font,
    icon,
    row,
    txt,
)
from overlay import Hotkeys, Overlay, compare_key
from session import Session, import_pack
from tracking import Tracker, discover_log
from tray_control import TrayControl
from views import TABS, wrap_name


def game_builds():
    return (
        Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation))
        / "My Games"
        / "Path of Exile 2"
        / "BuildPlanner"
    )


def app_home():
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Waystone"


class Window(QMainWindow):
    def no_path(self):
        return views.no_path(self)

    def __init__(self, session, testing=False):
        hud_font()
        super().__init__()
        self.s, self.testing = session, testing
        self.import_notice = ""
        self.tree_message = ""
        self.loading_tree = False
        self.tree_queue = SimpleQueue()
        self.tree_timer = QTimer(self)
        self.tree_timer.timeout.connect(self.finish_tree)
        self.setAcceptDrops(True)
        self.setWindowTitle("Waystone   /   Path of Exile 2")
        self.setWindowIcon(QApplication.windowIcon())
        self.setMinimumSize(910, 610)
        screen = self.screen().availableGeometry()
        self.resize(min(1150, screen.width() - 30), min(865, screen.height() - 62))
        self.page = 0
        self._view_context = None
        self.treefilter = self.act_choice = 0
        self.atlas_page = -1
        self.atlas_dialog = None
        self.atlas_log_dialog = None
        self.plan_page = "Обзор"
        self.quest_filter = "all"
        self.pinned = False
        self.panel_override = None
        self.game_rect = None
        self.tray = None
        self.notice_text, self.notice_tone = "", "neutral"
        self.keys = None
        self.game = False
        self.head = self.banner = None
        self.mainbox, outer = frame("root", gap=0, horiz=True)
        self.setCentralWidget(self.mainbox)
        self.nav, tabs = frame("rail", (11, 12, 11, 14), gap=6)
        self.body, self.base = frame("root", gap=0)
        outer.addWidget(self.nav)
        outer.addWidget(self.body, 1)
        self.brand = txt("Waystone", "wordmark")
        self.brandbox = row(Badge(37), self.brand, gap=7)
        tabs.addWidget(self.brandbox)
        tabs.addSpacing(22)
        self.tabs = []
        marks = ["home", "tree", "gem", "gear", "map", "settings", "book", "drops"]
        for i, label in enumerate(TABS):
            tab = with_icon(btn(label, lambda n=i: self.go(n), "tab"), marks[i], size=21)
            tab.setCheckable(True)
            tab.setToolTip(label)
            tab.setAccessibleName(label)
            self.tabs.append(tab)
            if i == 5:
                tabs.addStretch()
            if i == loot_view.PAGE:
                tabs.insertWidget(tabs.indexOf(self.tabs[3]) + 1, tab)
            elif i == 6:
                tabs.insertWidget(tabs.count() - 2, tab)
            else:
                tabs.addWidget(tab)
        self.external = with_icon(btn("Гайд автора", self.source, "guide"), "external", size=18)
        self.external.setAccessibleName("Гайд автора")
        self.external.setToolTip("Открыть гайд автора в браузере")
        tabs.addWidget(self.external)
        self.compact = None
        self.adjust_navigation()
        self.view = QScrollArea()
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setWidgetResizable(True)
        self.base.addWidget(self.view, 1)
        self.footer, foot = frame("footer", (20, 8, 20, 8), gap=9, horiz=True)
        self.bottom = txt("", "small")
        self.help = txt("", "small")
        foot.addWidget(self.bottom, 1)
        foot.addWidget(self.help)
        self.base.addWidget(self.footer)
        if not testing and sys.platform == "win32":
            self.keys = Hotkeys(self)
        self.gear_link = wardrobe.EquipmentLink()
        self.build_watcher = pob_sync.Watcher()
        self.pob_connection = pob_connect.Setup(self)
        self.guide_sync = guide_update_view.Updates(self)
        backend = point_compare.GameCopy(int(self.winId())) if self.keys else None
        self.point = point_compare.PointCompare(self, backend)
        self.kit = wardrobe.ManualCopy(self)
        self.drops = loot_view.Collector(self)
        self.overlay = Overlay(self)
        self.calculator = pob_client.Calculator(self)
        self.prices = loot_prices.Prices(self)
        self.exchange = ee2_prices.Exchange(self)
        if not testing and sys.platform == "win32":
            self.tray = TrayControl(self, self.toggle_panel)
        self.refresh_screen(False)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(950)
        self.hudtimer = QTimer(self)
        self.hudtimer.timeout.connect(self.visibility)
        if not testing:
            self.hudtimer.start(250)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "compact"):
            self.adjust_navigation()

    def adjust_navigation(self):
        compact = self.width() < 1040
        if self.compact == compact:
            return
        self.compact = compact
        self.nav.setFixedWidth(70 if compact else 176)
        self.brand.setVisible(not compact)
        self.external.setText("" if compact else "  Гайд автора")
        for tab, label in zip(self.tabs, TABS, strict=True):
            tab.setText("" if compact else "  " + label)
            tab.setProperty("compact", compact)
            tab.style().unpolish(tab)
            tab.style().polish(tab)

    def topbar(self):
        s = self.s
        personal = self.page == 0 and self.plan_page and endgame.active(s) and not s.awaiting_hero
        if self.head:
            self.head.hide()
            self.base.removeWidget(self.head)
            self.head.deleteLater()
        by = s.stage.get("author") if s.stage else ""
        pad = 12 if by else 15
        self.head, h = frame("bar", (22, pad, 22, pad), gap=14, horiz=True)
        identity, names = frame(gap=0)
        names.addWidget(ElidedLabel("Личный план" if personal else j.short_build(s.stage), "brand"))
        if personal:
            names.addWidget(txt("В убежище и по запросу", "caption", color=MINT))
        elif s.stage and not s.awaiting_hero:
            mode = txt("Вещи · " + s.gear_mode, "caption", color=MINT)
            mode.setToolTip(s.gear_summary + "\nВещи → Приоритеты вещей")
            names.addWidget(row(mode, (ElidedLabel(by, "caption"), 1), gap=10))
        elif by:
            author = ElidedLabel(by, "caption")
            author.setMaximumWidth(180)
            names.addWidget(author, 0, Qt.AlignmentFlag.AlignLeft)
        h.addWidget(identity, 1)
        if s.snap["name"] and s.snap["character_confirmed"]:
            hero = ElidedLabel(s.snap["name"], "gold")
            hero.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
            hero.setMaximumWidth(128)
            h.addWidget(hero)
        stages = [("Авто   ·   нет этапа" if s.stage_gap else f"Авто   ·   {j.readable_stage(s.auto)}", "")]
        stages.extend((j.readable_stage(b), b["path"]) for b in s.builds)
        self.stage_combo = combo(stages, s.fixed["path"] if s.fixed else "", self.change_stage, 212)
        self.player_control(self.stage_combo)
        h.addWidget(self.stage_combo)
        # A visible control without a parent briefly becomes its own desktop window.
        self.stage_combo.setVisible(bool(s.stage and not personal))
        panel_controls, buttons = frame(horiz=True, gap=6)
        self.preview_button = btn("", self.pin_panel, "preview")
        with_icon(self.preview_button, "hud", "#cfe1ed", 18)
        self.preview_button.setCheckable(True)
        buttons.addWidget(self.preview_button)
        self.panel_button = btn("", self.toggle_panel, "gamePanel")
        self.panel_button.setCheckable(True)
        buttons.addWidget(self.panel_button)
        h.addWidget(panel_controls)
        self.base.insertWidget(0, self.head)
        self.external.setVisible(bool(s.stage and s.stage.get("source_url")))
        if self.banner:
            self.base.removeWidget(self.banner)
            self.banner.hide()
            self.banner.deleteLater()
            self.banner = None
        controls = []
        if s.warning:
            controls.append((txt(s.warning, "caption", True, GOLD), 1))
        if s.goal_notice and not s.awaiting_hero and not personal:
            controls.append((txt(s.goal_notice, "caption", True, GOLD), 1))
        if s.awaiting_hero:
            name = wrap_name(s.snap["name"], 28)
            controls.extend(
                [
                    (
                        txt(
                            f"Новый вход. Профиль {name} открыт для просмотра. Выбери героя, чтобы продолжить.",
                            "caption",
                            True,
                            GOLD,
                        ),
                        1,
                    ),
                    btn("Это я", self.confirm, "primary"),
                    btn("Указать героя", self.confirm_dialog, "mini"),
                ]
            )
        elif s.snap["error"] or (not s.stage and not personal):
            what = s.snap["error"] or (
                "Выбери гайд для этого персонажа."
                if s.groups
                else "Гайд не найден. Добавь .build или ZIP с этапами."
            )
            if s.missing_group:
                what = "Ранее выбранный гайд не найден. Выбери его заново."
            if self.page != 6 or s.missing_group or s.snap["error"]:
                controls.append((txt(what, "caption", True, GOLD), 1))
                if s.snap["error"] and not s.missing_group:
                    if self.page != 5:
                        controls.append(btn("Настроить", lambda: self.go(5), "mini"))
                elif self.page != 6:
                    controls.append(btn("Мои гайды", lambda: self.go(6), "mini"))
        elif not s.snap["character_confirmed"]:
            who = s.snap["name"]
            controls.append(
                (
                    txt(
                        f"Жду повышения уровня. Последний герой — {who}. Подтверди, чтобы учесть новые узлы."
                        if who
                        else "В журнале ещё нет имени героя. Укажи его или дождись повышения уровня.",
                        "caption",
                        True,
                        GOLD,
                    ),
                    1,
                )
            )
            if who:
                controls.append(btn("Это я", self.confirm, "mini"))
            controls.append(btn("Указать героя", self.confirm_dialog, "mini"))
        elif not personal and (s.stage_notice or s.gear_change):
            message = " ".join(filter(None, (s.stage_notice, s.gear_change)))
            controls.append((txt(message, "caption", True, GOLD), 1))
            if s.fixed and s.stage_notice:
                controls.append(btn("Вернуть авто", lambda: self.change_stage(""), "go"))
            if s.gear_change:
                controls.append(btn("Приоритеты вещей", self.edit_priorities, "go"))
        if controls:
            self.banner = row(*controls)
            self.banner.setContentsMargins(22, 9, 22, 0)
            self.base.insertWidget(1, self.banner)
        msg = (
            "Журнал недоступен"
            if s.snap["error"]
            else "Игра закрыта"
            if s.snap["online"] is False
            else "Из журнала"
            if s.snap["character_confirmed"]
            else "Жду героя"
        )
        self.bottom.setText(f"{msg}   ·   {s.snap['last_event'][-8:]}   ·   ур. {s.level or '—'}")
        self.bottom.setToolTip(f"{s.snap['last_event']}   {s.track.path or ''}")
        self.refresh_hotkeys()

    @property
    def hot(self):
        if self.s.data.get("alt"):
            return ("Alt+Q", "Alt+E", "Alt+W", "Alt+T")
        return (compare_key(self.s.data), "F6", "F9", "F7")

    @property
    def quick_f5(self):
        return self.s.data.get("quick_f5", True) and not self.s.data.get("alt", False)

    def refresh_hotkeys(self):
        if endgame.active(self.s) and self.s.data.get("keys", True):
            key = self.hot[3]
            self.help.setText(
                f"{key} занята · открой «Сейчас»"
                if self.keys and key in self.keys.busy
                else f"{key}   Открыть или скрыть план"
            )
            return
        if self.keys and self.keys.busy:
            self.help.setText(
                "Заняты " + ", ".join(self.keys.busy) + "   ·   используй кнопки во вкладке «Вещи»"
            )
        elif not self.s.data.get("keys", True):
            self.help.setText("Горячие клавиши выключены")
        else:
            inspect, save, toggle, cycle = self.hot
            action = "В добычу" if self.s.data.get("quick_loot") else "Сравнить"
            self.help.setText(
                f"{inspect}  {action}      {save}  Надето      {toggle}  Панель      {cycle}  Вид"
            )

    def refresh_screen(self, keep=True):
        self.calculator.sync()
        self.prices.sync()
        context = (self.s.context, self.s.awaiting_hero, self.s.group, self.page)
        keep = keep and context == self._view_context
        self._view_context = context
        scroll = self.view.verticalScrollBar()
        y = scroll.value() if keep else 0
        previous = self.view.widget()
        search = previous.findChild(library.GuideSearch) if keep and self.page == 6 and previous else None
        query = search.snapshot() if search is not None else None
        self.topbar()
        for i, t in enumerate(self.tabs):
            t.setChecked(self.page == i)
        content, body = frame(pad=(21, 18, 21, 18), gap=14)
        renderer = (
            views.dashboard,
            views.tree,
            views.skills_page,
            views.equipment,
            views.campaign,
            views.settings,
            library.guide_library,
            loot_view.page,
        )[self.page]
        renderer(self, body)
        body.addStretch()
        old = self.view.takeWidget()
        if old is not None:
            old.hide()
            old.deleteLater()
        self.view.setWidget(content)
        content.show()
        if query is not None:
            field = content.findChild(library.GuideSearch)
            if field is not None:
                field.restore(query)
        if y:
            # A login or a navigation can supersede an already queued restore.
            QTimer.singleShot(0, lambda: scroll.setValue(y) if self.view.widget() is content else None)
        else:
            scroll.setValue(0)
        self.overlay.refresh()
        self.visibility()

    def go(self, n):
        self.page = n
        self.refresh_screen(False)

    def show_plan(self, page="Обзор"):
        self.plan_page = page
        self.go(0)

    def open_plan(self, page="Обзор"):
        self.plan_page = page
        self.restore_window(0)

    def review_plan_atlas(self):
        self.open_plan("Атлас")
        self.atlas_from_log()

    def restore_window(self, page=None):
        if page is not None:
            self.go(page)
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def poll(self):
        before = self.s.snap
        previous = self.s.context
        old_stage = self.s.stage
        was_gap = self.s.stage_gap
        changed = self.s.tick()
        linked = self.gear_link.poll(self.s.context)
        if previous != self.s.context:
            self.plan_page = "Обзор"
            self.build_watcher.close()
            self.build_watcher = pob_sync.Watcher()
        linked = self.pob_connection.poll() or linked
        if not self.kit.active and not self.kit.items and not QApplication.activeModalWidget():
            linked = self.build_watcher.poll(self.s) or linked
            changed = changed or previous != self.s.context
        if not changed:
            if linked:
                self.refresh_screen()
            return
        if previous != self.s.context:
            self.point.cancel()
            if self.atlas_dialog is not None:
                self.atlas_dialog.reject()
            if self.atlas_log_dialog is not None:
                self.atlas_log_dialog.reject()
            self.kit.discard()
            self.drops.discard()
            self.exchange.reset()
            for dialog in self.findChildren(loot_view.PriceDialog):
                dialog.reject()
            if self.guide_sync.dialog:
                self.guide_sync.dialog.reject()
            for dialog in self.findChildren(tier_view.TierDialog):
                dialog.reject()
            for dialog in self.findChildren(library.PrioritiesDialog):
                if dialog.isVisible():
                    dialog.reject()
            self.notice_text = ""
            self.import_notice = ""
            self.treefilter = self.act_choice = 0
            self.atlas_page = -1
            self.quest_filter = "all"
            self.overlay.dismiss()
        elif not before["character_confirmed"] and self.s.snap["character_confirmed"]:
            self.resume_comparison()
        if (self.overlay.kind == "comparison" and self.s.candidate) or (
            self.overlay.kind == "saved" and self.s.undo
        ):
            # Recalculate a comparison, or keep the short-lived undo action reachable.
            self.refresh_screen()
            return
        if self.overlay.kind in ("stage", "level") and before["zone"] != self.s.snap["zone"]:
            self.overlay.dismiss()
        if endgame.active(self.s):
            self.refresh_screen()
            return
        if self.s.stage_gap and not was_gap:
            self.overlay.notice("Проверь этап\n" + self.s.stage_notice, "warn", 6000, kind="stage")
        elif old_stage != self.s.stage or was_gap != self.s.stage_gap:
            self.overlay.notice(
                "Этап изменился\n" + j.readable_stage(self.s.stage) + "   ·   " + self.s.tip,
                "good",
                kind="stage",
            )
        elif self.s.snap["level"] > before["level"] and self.s.path_nodes:
            path = self.s.path_nodes
            self.overlay.notice(
                f"Уровень {self.s.level}   ·   {j.title(path[1])}\n{j.describe(path[1])}\nЦель   ·   {j.title(path[-1])}\n{self.s.tip}",
                "good",
                8500,
                kind="level",
            )
        self.refresh_screen()

    def global_shortcuts(self):
        return self.pinned and self.s.data.get("global", False)

    @property
    def panel_enabled(self):
        return self.s.data.get("auto_hud", True) is not False and self.panel_override is not False

    @property
    def dock_hotkey(self):
        return "Alt+Shift+W" if self.s.data.get("alt") else "Shift+F9"

    def _panel_controls(self):
        enabled = self.panel_enabled
        label = "Поверх игры  ·  Вкл" if enabled else "Поверх игры  ·  Выкл"
        if self.panel_button.text() != label:
            self.panel_button.setText(label)
            action = "Выключить" if enabled else "Включить"
            hint = action + " панель поверх PoE 2"
            self.panel_button.setAccessibleName(hint)
            key = f"   ·   {self.hot[2]}" if self.s.data.get("keys", True) else ""
            self.panel_button.setToolTip(hint + key + ". Выбор сохранится после перезапуска.")
            with_icon(self.panel_button, "eye" if enabled else "eye-off", "#acc1d0", 18)
        self.panel_button.setChecked(enabled)
        self.preview_button.setChecked(self.pinned)
        preview = ("Скрыть" if self.pinned else "Показать") + " панель на рабочем столе"
        if self.preview_button.accessibleName() != preview:
            self.preview_button.setAccessibleName(preview)
            self.preview_button.setToolTip(preview + " для настройки")
        if self.tray:
            self.tray.panel_state(enabled)

    def visibility(self):
        if self.keys:
            self.game = self.keys.in_game()
            rect = self.keys.bounds() if self.game else None
            rect = rect if isinstance(rect, QRect) and rect.isValid() else None
            if self.game_rect != rect:
                self.game_rect = rect
                self.overlay.clamp()
            enable = (self.game or self.isActiveWindow() or self.global_shortcuts()) and self.s.data.get(
                "keys", True
            )
            if enable != self.keys.active:
                self.keys.enable(enable)
                self.refresh_hotkeys()
                if self.keys.busy:
                    self.overlay.refresh()
        show = (
            self.atlas_dialog is None
            and self.atlas_log_dialog is None
            and (self.panel_enabled and self.overlay.show_in_game() if self.game else self.pinned)
        )
        if self.overlay.isVisible() != show:
            self.overlay.setVisible(show)
            if show:
                self.overlay.clamp()
        self._panel_controls()

    def pin_panel(self):
        self.pinned = not self.pinned
        self.visibility()

    def toggle_panel(self):
        self.setting("auto_hud", not self.panel_enabled)

    def close_hud(self):
        self.point.cancel()
        self.kit.stop()
        self.drops.stop()
        self.pinned = False
        if self.game:
            if endgame.active(self.s):
                self.overlay.plan_override = False
            else:
                self.panel_override = False
        self.overlay.clear()
        if self.page in (3, 5, loot_view.PAGE):
            self.refresh_screen()

    def reset_panel(self):
        previous = {k: self.s.data.pop(k) for k in ("pos", "dock_offset") if k in self.s.data}
        if not self.s.save():
            self.s.data.update(previous)
            self.refresh_screen()
            return
        self.pinned = True
        self.overlay.reset_position()
        self.refresh_screen()

    def setting(self, key, value):
        if key == "auto_learn":
            if not self.s.set_auto_learn(value):
                self.notice_text, self.notice_tone = self.s.warning, "warn"
            self.refresh_screen()
            return
        if key in ("keys", "alt", "quick_f5", "compare_key"):
            self.point.cancel()
        if key in ("alt", "compare_key") and self.keys:
            self.keys.enable(False)
        previous = self.s.data.get(key)
        self.s.data[key] = value
        if not self.s.save():
            if previous is None:
                self.s.data.pop(key, None)
            else:
                self.s.data[key] = previous
            self.refresh_screen()
            return
        if key == "auto_hud":
            self.panel_override = None
            self.overlay.plan_override = None
            if not value:
                self.pinned = False
                self.point.cancel()
                self.kit.stop()
                self.drops.stop()
                self.overlay.dismiss()
        if key == ee2_prices.SETTING and not value:
            self.exchange.reset()
            if self.overlay.kind == "batch":
                self.overlay.dismiss()
        if key == "hud_auto_dock":
            self.overlay.dock_override = None
        if key == endgame.SETTING:
            self.plan_page = "Обзор"
        self.refresh_screen()

    def shortcut(self, action, shifted=False):
        if isinstance(
            QApplication.activeModalWidget(), (loot_view.PriceDialog, views.guide_check.GuideCheck)
        ):
            return
        if self.atlas_dialog is not None or self.atlas_log_dialog is not None:
            return
        if self.drops.active and action in ("save", "inspect", "atlas_scan"):
            self.drops.finish()
            self.overlay.notice(
                "Сбор остановлен\nКарточки в «Добыче». Для сравнения нажми клавишу ещё раз.", kind="batch"
            )
            return
        if action == "atlas_scan":
            self.capture_atlas()
            return
        if action == "dock":
            if self.overlay.isVisible():
                self.overlay.toggle_dock()
            return
        if action == "inspect" and not shifted and self.quick_f5 and self.point.backend is not None:
            self.point.start()
            return
        self.point.cancel()
        if action == "toggle":
            self.toggle_panel()
        elif action == "cycle":
            if self.game and endgame.active(self.s):
                self.overlay.toggle_plan()
                return
            if not endgame.active(self.s):
                self.overlay.cycle()
            if not self.game and self.panel_enabled:
                self.pinned = True
            self.visibility()
        else:
            self.clip(action, shifted, from_key=True)

    def source(self):
        if self.s.stage:
            url = QUrl(self.s.stage["source_url"])
            if url.isValid() and url.scheme() in ("http", "https") and url.host():
                QDesktopServices.openUrl(url)

    def player_control(self, widget):
        if self.s.awaiting_hero:
            widget.setEnabled(False)
            widget.setToolTip("Подтверди героя после входа, чтобы изменить профиль.")
        return widget

    def player_ready(self):
        # An input can land in the gap between a login and the next timer tick.
        previous = self.s.context
        self.poll()
        return previous == self.s.context and not self.s.awaiting_hero

    def change_stage(self, path):
        if not self.player_ready():
            return
        if self.overlay.kind in ("stage", "level"):
            self.overlay.dismiss()
        self.s.select(fixed=path)
        self.refresh_screen(False)

    def preview_stage(self, stage, at=None):
        from guides import next_stage, stage_preview

        win = QDialog(self)
        win.setWindowTitle("Следующий этап   ·   текущий выбор не изменится")
        win.resize(680, 510)
        lay = QVBoxLayout(win)
        lay.addWidget(txt("Следующий этап   ·   " + j.readable_stage(stage), "heading", True))
        lay.addWidget(txt("Предпросмотр. Этап героя останется прежним.", "caption", True))
        field = QPlainTextEdit()
        field.setReadOnly(True)
        level = at or stage["start"]
        field.setPlainText(stage_preview(stage, level, next_stage(self.s.builds, level)))
        lay.addWidget(field)
        lay.addWidget(btn("Назад к герою", win.accept, "primary"))
        win.exec()

    def change_guide(self, group):
        if not self.player_ready():
            return
        if group not in self.s.groups:
            self.rescan()
            return
        if not self.s.select(group=group):
            self.refresh_screen()
            return
        self.treefilter = 0
        self.import_notice = ""
        self.overlay.dismiss()
        self.notice_text = ""
        self.go(0)

    def goal(self, key):
        if not self.player_ready():
            return
        if key and not any(path[-1] == key for path in self.s.routes):
            return
        self.s.select(goal=key)
        self.go(1)

    def mark(self, key, value, link_context=None):
        if not self.player_ready() or (link_context is not None and link_context != self.s.link_context):
            return
        if not self.s.mark(key, value) and self.s.warning:
            self.notice_text, self.notice_tone = self.s.warning, "warn"
            self.overlay.notice(self.s.warning, "warn")
        self.refresh_screen()

    def mark_here(self, key, zone, context, undo=False):
        if not self.player_ready() or self.s.context != context or self.s.snap["zone"] != zone:
            return
        if undo:
            if self.s.last_task != (context, zone, key):
                return
        elif key != self.s.qkey and not any(t["key"] == key for t in self.s.nav.nearby if t["local"]):
            return
        if not self.s.mark(key, not undo):
            self.overlay.notice(self.s.warning, "warn")
        self.refresh_screen()

    def filter_nodes(self, idx):
        self.treefilter = idx
        self.refresh_screen()

    def open_route(self):
        self.act_choice = 0
        self.restore_window(4)

    @property
    def atlas_hotkey(self):
        return "Alt+Shift+T" if self.s.data.get("alt") else "Shift+F7"

    def capture_atlas(self):
        """A manual keypress reads one visible game window. No polling, retry or desktop fallback."""
        backend = self.point.backend
        if (
            backend is None
            or QApplication.activeModalWidget()
            or self.atlas_dialog
            or self.atlas_log_dialog
            or self.kit.active
            or self.drops.active
        ):
            return
        if not self.player_ready() or not self.s.snap.get("character_confirmed"):
            self.overlay.notice("Сначала подтверди героя в Waystone.", "warn")
            return
        ctx = self.s.context
        try:
            target = backend.foreground_game()
            hwnd = target[0]
            screen = QApplication.primaryScreen()
            if not hwnd or not screen or not backend.active(target):
                return
            self.overlay.hide()
            pixmap = screen.grabWindow(hwnd)
            if not backend.active(target):
                return
            self.review_atlas(atlas_scan.prepare(pixmap.toImage()), ctx)
        except (OSError, ValueError, RuntimeError):
            self.overlay.notice(
                "Открой Atlas Passive Tree в активном окне PoE 2 или выбери файл снимка.", "warn"
            )
        finally:
            self.visibility()

    def atlas_from_file(self):
        if (
            self.atlas_dialog
            or self.atlas_log_dialog
            or not self.player_ready()
            or not self.s.snap.get("character_confirmed")
        ):
            self.notice_text, self.notice_tone = "Сначала подтверди героя для импорта Atlas.", "warn"
            self.refresh_screen()
            return
        ctx = self.s.context
        path, _ = QFileDialog.getOpenFileName(
            self, "Снимок Atlas Passive Tree", "", "Снимок (*.png *.jpg *.jpeg *.webp)"
        )
        if not path:
            return
        try:
            image = atlas_scan.read_file(path)
        except (OSError, ValueError) as error:
            self.notice_text, self.notice_tone = str(error), "warn"
            self.refresh_screen()
            return
        self.review_atlas(image, ctx)

    def review_atlas(self, image, context):
        if (
            self.atlas_dialog
            or self.atlas_log_dialog
            or not self.player_ready()
            or self.s.context != context
            or not self.s.snap.get("character_confirmed")
        ):
            return
        self.point.cancel()
        dialog = atlas_review.AtlasReview(self, image)
        if self.testing:
            dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.atlas_dialog = dialog
        dialog.finished.connect(self.atlas_closed)
        self.visibility()
        dialog.open()
        if not self.testing:
            dialog.raise_()
            dialog.activateWindow()

    def atlas_closed(self):
        self.atlas_dialog = None
        self.atlas_log_dialog = None
        self.visibility()

    def atlas_from_log(self):
        if (
            self.atlas_dialog
            or self.atlas_log_dialog
            or not self.player_ready()
            or not self.s.snap.get("character_confirmed")
        ):
            return
        self.point.cancel()
        dialog = atlas_review.LogReview(self)
        if self.testing:
            dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.atlas_log_dialog = dialog
        dialog.finished.connect(self.atlas_closed)
        self.visibility()
        dialog.open()

    def atlas_tree_page(self, page=-1):
        self.act_choice = -2
        self.atlas_page = page
        self.refresh_screen(False)

    def open_atlas_tree(self):
        self.act_choice = -2
        self.atlas_page = -1
        self.restore_window(4)

    def set_act(self, n):
        if n == 6 and self.s.nav.atlas:
            self.quest_filter = "all"
        self.act_choice = n
        self.refresh_screen(False)

    def filter_tasks(self, f):
        if f == "zone":
            self.act_choice = 0
        self.quest_filter = f
        self.refresh_screen(False)

    def sidequest(self, key):
        self.act_choice = 0
        here = any(x["key"] == key and x.get("turn_in") for x in self.s.nav.nearby)
        self.quest_filter = "zone" if here else "all"
        self.restore_window(4)
        self.show_quest(key)

    def show_quest(self, key):
        content = self.view.widget()
        if self.page != 4 or content is None:
            return
        check = content.findChild(QCheckBox, key)
        if check is not None:
            # The checkbox is vertically centred; align the task title even on multi-line rewards.
            task_row = check.parentWidget() or check
            self.view.verticalScrollBar().setValue(task_row.mapTo(content, QPoint()).y() - 10)

    def show_pending_link(self, key=None):
        self.restore_window(2)
        content = self.view.widget()
        if key is None:
            pending, _ = j.link_progress(self.s.skills, self.s.checks)
            if not pending:
                return
            key = j.gem_key(pending[0])
        if content is not None:
            target = content.findChild(QCheckBox, key)
            if target is not None:
                self.view.verticalScrollBar().setValue(target.mapTo(content, QPoint()).y() - 38)

    def rescan(self):
        self.import_notice = ""
        self.s.scan()
        self.s.refresh()
        self.refresh_screen()

    def edited_pack(self, key):
        self.s.scan()
        self.s.refresh()
        prefix = key.split("/", 1)[0] + "/"
        matching = [k for k in self.s.groups if k.startswith(prefix)]
        if len(matching) == 1 and self.player_ready():
            self.change_guide(matching[0])
            return
        self.import_notice = (
            f"Добавлено гайдов — {len(matching)}. Выбери нужный."
            if matching
            else "Не удалось перечитать добавленные файлы."
        )
        self.go(6)

    def load_paths(self, paths):
        try:
            key = import_pack(paths, self.s.home / "guides")
            self.edited_pack(key)
            return True
        except (ValueError, OSError) as e:
            self.import_notice = "Импорт не выполнен. " + str(e)
            self.go(6)
            return False

    @staticmethod
    def dropped_paths(mime):
        if not mime or not mime.hasUrls():
            return []
        urls = mime.urls()
        if not urls or len(urls) > 80 or any(not u.isLocalFile() or u.host() for u in urls):
            return []
        paths = [Path(u.toLocalFile()) for u in urls]
        if any(
            not p.is_absolute() or p.suffix.lower() not in (".build", ".zip") or str(p).startswith("\\\\")
            for p in paths
        ):
            return []
        return paths

    def dragEnterEvent(self, event):
        if self.dropped_paths(event.mimeData()):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event):
        paths = self.dropped_paths(event.mimeData())
        if paths and self.load_paths(paths):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def create_notes(self):
        win = library.NotesDialog(self)
        if win.exec():
            try:
                key = library.save_notes(
                    win.title_edit.text(), win.editor.toPlainText(), self.s.home / "guides"
                )
                self.edited_pack(key)
            except (OSError, ValueError) as exc:
                self.import_notice = "Текст не сохранён. " + str(exc)
                self.go(6)

    def edit_priorities(self):
        if not self.s.group or not self.player_ready():
            return
        dialog = library.PrioritiesDialog(self)
        try:
            if not dialog.exec() or not self.player_ready():
                return
            if (self.s.context, self.s.group) != (dialog.context, dialog.guide):
                return
            if self.s.set_priorities(dialog.chosen):
                self.notice_text = ""
                if self.s.candidate:
                    self.overlay.compare()
            self.refresh_screen(False)
        finally:
            dialog.deleteLater()

    def edit_sheet(self):
        if not self.player_ready():
            return
        dialog = impact_view.HeroDialog(self)
        if dialog.exec() and self.player_ready():
            if dialog.context != self.s.context or dialog.fingerprint != self.s.sheet_signature():
                self.notice_text = "Герой или комплект изменились. Сверь показатели ещё раз."
                self.notice_tone = "warn"
            else:
                self.s.set_sheet(dialog.values)
                self.notice_text = ""
                if self.s.candidate:
                    self.overlay.compare()
            self.refresh_screen(False)

    def rate(self, take, shown=None):
        if not self.player_ready() or (shown is not None and shown is not self.s.comparison()):
            return
        if self.s.vote(take):
            self.notice_text = ""
            if self.s.candidate:
                self.overlay.compare()
        elif self.s.warning:
            self.notice_text, self.notice_tone = self.s.warning, "warn"
            self.overlay.notice(self.s.warning, "warn")
        self.refresh_screen()

    def clear_feedback(self):
        if not self.player_ready():
            return
        key = (self.s.context, self.s.choice_key)
        confirm = QMessageBox.question(
            self,
            "История выбора",
            "Удалить примеры замен и голоса этого героя для текущего гайда? Экипировка и отметки останутся.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if (
            confirm == QMessageBox.StandardButton.Yes
            and self.player_ready()
            and key == (self.s.context, self.s.choice_key)
        ):
            self.s.clear_choices()
            self.refresh_screen()

    def open_tiers(self, key=""):
        self.point.cancel()
        if not self.testing:
            self.restore_window(3)
        if not key and self.s.candidate:
            key = tier_view.NOW
        dialog = tier_view.TierDialog(self, key)
        dialog.exec()
        dialog.deleteLater()

    def explain_math(self):
        win = QDialog(self)
        win.setWindowTitle("Как Waystone проверяет замену")
        win.resize(650, 550)
        col = QVBoxLayout(win)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText(
            "1. Условия замены\nПроверяю опознание, уровень, слот, совместимость и особые эффекты. Для находки смотрю характеристики без бонуса снимаемой вещи. Для остальных сохранённых предметов проверяю значения после замены. Прогноз не запрещает записать то, что ты уже надел в игре.\n\n"
            "2. Все сопоставимые показатели\nВ каждой строке разница равна новому значению минус старое. Прочерк означает неизвестное. Разные единицы в общий балл не складываются. Прирост по одному приоритету не скрывает потерю остальных. Условные и неизвестные эффекты сверяй вручную.\n\n"
            "3. Сопротивления\nК значению до ограничения прибавляю разницу вещей и применяю новый предел. Относительное изменение входящего урона одного типа = ((100 − защита после) / (100 − защита до) − 1) × 100%. Например, 75% → 60% даёт 40 урона вместо 25 из каждой сотни, то есть на 60% больше при прочих равных.\n\n"
            "4. Другие эффекты\nОбычно единица силы даёт 2 базового здоровья, ловкости — 6 меткости, интеллекта — 2 маны. Эти оценки показаны отдельно. Если билд меняет бонусы характеристик, итог будет другим. Урон оружия в секунду не учитывает весь билд и умения.\n\n"
            "5. Совет о замене\nДля Trinity Cyclone важен физический урон оружия за секунду. Если заданы личные приоритеты оружия, проверяю каждый. Когда один из них снижается, советую оставить надетое. Для примерки при потере вспомогательных бонусов ориентир — рост первого выбранного вида урона от 10% без снижения суммарного. Это порог помощника. Урон оружия и урон умения различаются.\n\n"
            "6. Твои решения\nПо умолчанию учусь на подтверждённых заменах. Сравни вещь и в течение 10 минут запиши её в тот же слот через «Уже надето» или F6. Отмена убирает и пример. Просмотр, пропуск, первая запись и сомнительные сравнения не идут в обучение. Ручной выбор важнее автоматического.\n\nДля прогноза нужны 10 разных пар одного типа и похожие решения. По заменам ищу, чем ты готов поступиться ради выигрыша. Риски важнее прогноза. До 160 пар хранятся только на этом компьютере для каждого героя и гайда. В настройках можно отключить автообучение и очистить историю."
        )
        col.addWidget(text)
        col.addWidget(btn("Вернуться к сравнению", win.accept, "primary"))
        win.exec()

    def tree_source_link(self):
        QDesktopServices.openUrl(QUrl(tree_source.SOURCE_URL))

    def pick_tree(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Выгрузка дерева GGG", str(Path.home() / "Downloads"), "Выгрузка (data.json *.json)"
        )
        if path:
            self.start_tree(Path(path))

    def download_tree(self):
        self.start_tree(None)

    def start_tree(self, path):
        if self.loading_tree:
            return
        self.loading_tree = True
        self.tree_message = "Проверяю справочник…" if path else "Загружаю дерево из официальной выгрузки GGG…"
        self.refresh_screen()
        queue = self.tree_queue

        def source():
            try:
                if path:
                    with path.open("rb") as f:
                        data = tree_source.encode_tree(f.read(tree_source.MAX_SOURCE_BYTES + 1))
                else:
                    data = tree_source.fetch_tree()
                queue.put((data, tree_source.decode_tree(data), ""))
            except (OSError, ValueError, RuntimeError) as exc:
                queue.put(
                    (
                        None,
                        None,
                        "Не удалось подключить дерево. Проверь интернет или выбери исходный data.json из ссылки «Источник». "
                        + str(exc)[:150],
                    )
                )

        Thread(target=source, daemon=True).start()
        self.tree_timer.start(120)

    def finish_tree(self):
        try:
            data, nodes, message = self.tree_queue.get_nowait()
        except Empty:
            return
        self.tree_timer.stop()
        self.loading_tree = False
        self.tree_message = message
        if nodes:
            j.activate_tree(nodes)
            self.s.refresh()
            try:
                p = self.s.home / j.TREE_CACHE
                p.parent.mkdir(exist_ok=True, parents=True)
                new = p.with_suffix(".tmp")
                new.write_bytes(data)
                new.replace(p)
                self.tree_message = "Карта подключена и доступна без интернета."
            except OSError:
                self.tree_message = "Карта включена до закрытия программы. Не удалось записать файл на диск."
        self.refresh_screen(False)

    def import_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Выберите гайд или архив с этапами",
            str(Path.home() / "Downloads"),
            "Файлы гайда (*.build *.zip)",
        )
        if paths:
            self.load_paths(paths)

    def pick_log(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Журнал PoE 2",
            str(self.s.track.path or Path.home()),
            "Журнал (Client.txt LatestClient.txt *.txt)",
        )
        if path:
            self.set_log(path)

    def set_log(self, path):
        self.point.cancel()
        self.kit.discard()
        self.gear_link.clear()
        self.overlay.dismiss()
        self.notice_text = ""
        self.s.clear_candidate()
        self.s.undo = None
        self.s.data["log"] = path
        self.s.save()
        self.s.track = Tracker(path or discover_log())
        self.s.tick()
        self.refresh_screen(False)

    def confirm(self):
        previous = self.s.context
        self.poll()
        if previous != self.s.context or self.s.snap["character_confirmed"]:
            return
        try:
            self.s.track.confirm_character(self.s.snap["name"])
            self.s.tick()
            self.resume_comparison()
            self.refresh_screen()
        except ValueError:
            self.confirm_dialog()

    def confirm_dialog(self):
        previous = self.s.context
        win = QDialog(self)
        win.setWindowTitle("Персонаж")
        win.setMinimumWidth(440)
        lay = QVBoxLayout(win)
        lay.setSpacing(10)
        lay.addWidget(txt("Имя из игры"))
        name = QLineEdit(self.s.snap["name"])
        name.setEnabled(not self.s.snap["character_confirmed"])
        lay.addWidget(name)
        lay.addWidget(txt("Уровень, если его нет в журнале"))
        level = QSpinBox()
        level.setRange(1, 100)
        level.setValue(self.s.level or 1)
        if name.isEnabled():
            name.textEdited.connect(lambda: level.setValue(1))
        level.setEnabled(name.isEnabled() or not self.s.snap["level"])
        lay.addWidget(level)
        lay.addWidget(txt("Запись о повышении уровня в журнале имеет приоритет.", "caption", True))
        controls = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        controls.accepted.connect(win.accept)
        controls.rejected.connect(win.reject)
        lay.addWidget(controls)
        if win.exec():
            self.poll()
            if previous != self.s.context:
                return
            try:
                self.s.track.confirm_character(name.text())
                self.s.tick()
                self.s.select(level=level.value())
                self.resume_comparison()
                self.refresh_screen()
            except ValueError as e:
                QMessageBox.warning(self, "Персонаж", str(e))

    def manual_text(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Карточка из игры")
        dialog.resize(490, 440)
        lay = QVBoxLayout(dialog)
        lay.addWidget(txt("Скопируй предмет через Ctrl+C и вставь текст сюда.", "caption", True))
        field = QPlainTextEdit()
        field.setPlaceholderText("Item Class: …\nRarity: …\n…")
        lay.addWidget(field)
        lay.addWidget(btn("Сравнить", dialog.accept, "primary"))
        if dialog.exec():
            self.inspect(field.toPlainText())

    def open_trade(self, shown, *, wide=False):
        if not self.s.candidate or shown is not self.s.comparison() or self.s.awaiting_hero:
            return
        url = loot_market.trade_url(self.s.candidate, self.prices.league, wide=wide)
        if url and not QDesktopServices.openUrl(QUrl.fromEncoded(url.encode("ascii"))):
            self.overlay.notice("Не удалось открыть торговую площадку.", "warn")

    def change_slot(self, slot):
        if not self.s.candidate or slot not in j.slots_for(self.s.candidate):
            return
        self.s.select_slot(slot)
        self.notice_text = ""
        self.overlay.compare()
        self.refresh_screen()

    def change_fit(self, *, group=None, goal=None, focus=None):
        if not self.player_ready():
            return
        s = self.s
        if group is not None and s.build_model and group in s.build_model["skills"]:
            s.build_model["main"] = group
        if goal in ("damage", "defence"):
            s.fit_goal = goal
        if s.build_model and s.player.get(pob_sync.KEY):
            s.player[pob_sync.KEY].update(skill=s.focus_skill, goal=s.fit_goal)
            s.save()
        if focus is not None and focus in [r["name"] for r in s.skills if r["active"]]:
            current = s.player.get("fit_skills", {})
            values = dict(current) if isinstance(current, dict) else {}
            values[s.choice_key] = focus
            if not s.select(fit_skills=values):
                self.notice_text, self.notice_tone = s.warning, "warn"
        s.reset_fit()
        if s.candidate:
            self.overlay.compare()
        self.refresh_screen(False)

    def resume_comparison(self):
        """Keep a held item for the same player. Never save implicitly after confirmation."""
        self.notice_text = ""
        if self.s.candidate:
            self.overlay.compare()
        else:
            self.overlay.dismiss()

    def open_kit(self):
        self.point.cancel()
        self.drops.stop()
        if not self.player_ready():
            return
        self.kit.stop()
        self.overlay.dismiss()
        self.restore_window(3)
        dlg = wardrobe.KitDialog(self)
        result = dlg.exec()
        if result == wardrobe.SCAN and dlg.context == self.s.context:
            self.kit.start()
        elif result == QDialog.DialogCode.Accepted:
            self.kit.discard()
            self.notice_text = f"Комплект сохранён   ·   {dlg.applied}"
            if dlg.learned:
                self.notice_text += "   ·   Замена учтена в обучении"
            self.notice_tone = "good"
            self.overlay.notice(
                self.notice_text + "\nДля находки нажми Ctrl+C и " + self.hot[0] + ".",
                "good",
                8000,
                kind="saved",
            )
            self.refresh_screen(False)
        else:
            self.refresh_screen()
        dlg.deleteLater()

    def link_build(self):
        if not self.player_ready():
            return
        name, _ = QFileDialog.getOpenFileName(
            self, "Снимок этого героя из PoB2", "", "Снимок PoB2 (poe_api_response.json)"
        )
        if not name:
            return
        try:
            self.poll()
            pob_sync.enable(self.s, Path(name))
            self.build_watcher.close()
            self.build_watcher = pob_sync.Watcher()
            self.notice_text = "Снимки PoB2 подключены"
            self.notice_tone = "good"
        except (ValueError, OSError) as exc:
            self.notice_text = str(exc) if isinstance(exc, ValueError) else "Не удалось сохранить билд."
            self.notice_tone = "warn"
        self.refresh_screen()

    def forget_build(self):
        if self.player_ready() and pob_sync.disable(self.s):
            self.build_watcher.close()
            self.build_watcher = pob_sync.Watcher()
            self.notice_text = "Автозагрузка выключена. Вещи остаются в профиле."
            self.notice_tone = "good"
        self.refresh_screen()

    def unlink_kit(self):
        self.gear_link.clear()
        self.refresh_screen()

    def clip(self, action, shift=False, *, from_key=False):
        self.point.cancel()
        # One read in direct response to a button or WM_HOTKEY only.
        if self.kit.active:
            if action == "save":
                if self.player_ready():
                    self.kit.add(QApplication.clipboard().text(), shift)
                return
            self.kit.stop()
        self.inspect(
            QApplication.clipboard().text(),
            action == "save",
            shift,
            expected_context=self.s.context
            if from_key
            and (self.s.data.get("quick_loot") or self.s.data.get(ee2_prices.SETTING))
            and action == "inspect"
            and not shift
            else None,
        )

    def inspect(self, text, save=False, second=False, *, expected_context=None, full=False):
        self.point.cancel()
        self.poll()
        if expected_context is not None and self.s.context != expected_context:
            return
        self.exchange.clear()
        check_trade = expected_context is not None and not (save or second or full)
        if not save:
            self.drops.priced = None
        if not save and not full and not self.s.awaiting_hero and isinstance(text, str):
            multiple = bool(loot_batch.START.search(text, 1)) and bool(loot_batch.START.match(text))
            if multiple or (expected_context is not None and self.s.data.get("quick_loot")):
                self.drops.quick(text, check_trade=check_trade and not multiple)
                return
        try:
            if not self.s.examine(text, second, saving=save):
                return
            if save:
                self.equip()
                return
            self.notice_text = ""
            self.overlay.compare()
        except ValueError as e:
            if (
                not save
                and not full
                and not self.s.awaiting_hero
                and isinstance(text, str)
                and len(text) <= 24000
            ):
                row = loot_batch.read_entry(text, 1)
                if row.item and row.item["kind"] in gear.LOOT_ONLY:
                    self.drops.quick(text, check_trade=check_trade)
                    return
            if expected_context is not None:
                self.point.fail(str(e))
                return
            self.notice_text, self.notice_tone = str(e), "warn"
            self.overlay.notice("Не удалось сравнить\n" + str(e), "warn", 6500)
        self.go(3)
        if check_trade and self.s.candidate:
            self.exchange.check()

    def baseline_hint(self, label):
        if self.s.data.get("keys", True) and not (self.keys and self.keys.busy):
            key = ("Shift+" if self.s.slot == "Ring2" else "") + self.hot[1]
            hint = f"Нажми Ctrl+C над надетой вещью, затем {key}. Сразу сравню обе вещи."
        else:
            hint = "Для записи надетой вещи настрой горячие клавиши."
        return hint + f"\n«{label}» сохранит саму находку."

    def equip_button(self, label, role):
        # A queued click belongs to the comparison that was on screen, including
        # its original worn item. F6 may already have replaced that comparison.
        shown = self.s.comparison()
        name = self.s.candidate["name"]
        tip = (
            f"Записать находку «{name}» в слот «{j.SLOTS[self.s.slot]}» этого героя. В игре вещь надень сам."
        )
        return btn(label, lambda: self.equip(shown), role, tip)

    def refine_item(self, shown, side):
        self.point.cancel()
        self.poll()
        if shown is not self.s.comparison():
            return
        try:
            result = self.s.refine(QApplication.clipboard().text(), side)
        except ValueError as error:
            self.notice_text, self.notice_tone = str(error), "warn"
            self.overlay.notice(str(error), "warn", 6500)
        else:
            label = j.SLOTS[self.s.slot] if side == "worn" else "Находка"
            if side in result.get("gaps", {}):
                self.notice_text, self.notice_tone = label + " · часть свойств всё ещё не учтена", "warn"
            else:
                self.notice_text, self.notice_tone = label + " · сравнение обновлено", "good"
            self.overlay.compare()
        self.go(3)

    def equip(self, shown=None):
        try:
            previous = self.s.context
            self.poll()
            if previous != self.s.context or self.s.candidate is None:
                return
            if shown is not None and shown is not self.s.comparison():
                return
            item = self.s.candidate
            learned = self.s.equip()
            if learned is None:
                return
            self.notice_text = "Запомнил   ·   " + j.SLOTS[self.s.slot] + "   ·   " + item["name"]
            self.notice_tone = "good"
            if self.s.warning:
                self.notice_text, self.notice_tone = self.s.warning, "warn"
                self.overlay.notice(self.s.warning, "warn", 6500)
            elif self.s.candidate:
                self.overlay.compare()
            else:
                hotkey = ("Shift+" if self.s.slot == "Ring2" else "") + self.hot[0]
                hint = (
                    (
                        f"Наведи на находку и нажми {self.hot[0]}."
                        if self.quick_f5
                        else f"Для сравнения скопируй находку и нажми {hotkey}."
                    )
                    if self.s.data.get("keys", True)
                    else "Сравнение доступно во вкладке «Вещи»."
                )
                if self.s.slot == "Ring1" and "Ring2" not in self.s.items and self.s.data.get("keys", True):
                    hint = f"Скопируй другое кольцо и нажми {self.hot[1]}. Запишу его в «Кольцо II»."
                if learned:
                    hint = (
                        "Учёл замену в обучении. Отмена уберёт и этот пример."
                        if local_choice.transferable(self.s.history[-1])
                        else "Запомнил только эту пару. Для прогноза нужны и выигрыш, и потеря."
                    )
                self.overlay.notice(self.notice_text + "\n" + hint, self.notice_tone, 5500, kind="saved")
        except ValueError as e:
            self.notice_text, self.notice_tone = str(e), "warn"
            self.overlay.notice("Не сохранено\n" + str(e), "warn", 6500)
        self.go(3)

    def remove_item(self, slot):
        if not self.player_ready() or slot not in self.s.items:
            return
        self.s.remove(slot)
        self.notice_text, self.notice_tone = "Убрано из профиля   ·   " + j.SLOTS[slot], "neutral"
        if self.s.candidate:
            self.overlay.compare()
        else:
            self.overlay.notice(self.notice_text, "neutral", 5500, kind="saved")
        self.refresh_screen()

    def undo_gear(self):
        if not self.player_ready() or not self.s.undo:
            return
        slot, previous = self.s.undo
        if not self.s.restore():
            self.notice_text, self.notice_tone = self.s.warning, "warn"
            self.overlay.notice(self.notice_text, "warn")
            self.refresh_screen()
            return
        self.notice_text, self.notice_tone = "Изменение отменено", "neutral"
        if slot == "@kit":
            self.notice_text = "Восстановлен предыдущий комплект"
            self.overlay.notice(self.notice_text, "neutral", 3500)
        elif self.s.candidate:
            self.overlay.compare()
        else:
            name = previous["name"] if previous else "без отметки"
            self.overlay.notice(f"Изменение отменено\n{j.SLOTS[slot]}   ·   {name}", "neutral", 2500)
        self.refresh_screen()

    def closeEvent(self, event):
        if self.tray and self.tray.handle_close(event):
            return
        self.calculator.close()
        self.prices.timer.stop()
        self.exchange.close()
        self.build_watcher.close()
        self.pob_connection.close()
        self.point.cancel()
        self.guide_sync.close()
        self.kit.discard()
        self.drops.discard()
        # The panel is a separate native window. Its notification timer must
        # not outlive the header buttons of the main window.
        self.overlay.dismiss()
        self.timer.stop()
        self.hudtimer.stop()
        if self.keys:
            self.keys.stop()
        self.overlay.close()
        if self.tray:
            self.tray.dispose()
        event.accept()

    def quit_waystone(self):
        if self.tray:
            self.tray.request_exit()
        else:
            self.close()


def main():
    testing = "--self-test" in sys.argv or "--preview" in sys.argv
    app = QApplication([sys.argv[0]])
    app.setApplicationName("Waystone")
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    app.setWindowIcon(icon())
    if "--fit-test" in sys.argv:
        from fit_trial import run

        try:
            return run(app, Window, Path(sys.argv[-2]), Path(sys.argv[-1]))
        except (
            AssertionError,
            RuntimeError,
            ValueError,
            OSError,
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
        ) as exc:
            # Never open a crash dialog during unattended fixture verification.
            sys.excepthook(type(exc), exc, exc.__traceback__)
            return 1
    if "--friends-test" in sys.argv:
        from friends_trial import run

        return run(
            app, Window, Path(sys.argv[-1]), "--test-download" in sys.argv, "--test-catalog" in sys.argv
        )
    if testing:
        from rehearsal import rehearse

        return rehearse(app, Window, None if "--fixture" in sys.argv else game_builds(), Path(sys.argv[-1]))
    home = app_home()
    home.mkdir(exist_ok=True, parents=True)
    lock = QLockFile(str(home / "active.lock"))
    if not lock.tryLock(150):
        if sys.platform == "win32":
            if TrayControl.restore_existing(home):
                return 0
            u = ctypes.windll.user32
            u.FindWindowW.restype = wintypes.HWND
            handle = u.FindWindowW(None, "Waystone   /   Path of Exile 2")
            if handle:
                u.ShowWindow(wintypes.HWND(handle), 9)
                u.SetForegroundWindow(wintypes.HWND(handle))
                return 0
        QMessageBox.information(None, "Waystone", "Приложение уже открыто или папка профиля занята.")
        return 0
    session = Session(home, game_builds())
    startup_warning = pob_start.start(session.data)
    if startup_warning and not session.warning:
        session.warning = startup_warning
    window = Window(session)
    if window.tray:
        window.tray.listen(home)
    if "--resume-panel" in sys.argv:
        window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        window.showMinimized()
        window.visibility()
    else:
        window.show()
    result = app.exec()
    lock.unlock()
    return result


if __name__ == "__main__":
    multiprocessing.freeze_support()

    def fail(typ, value, tb):
        # Never store the clipboard, trace locals or game chat.
        try:
            out = (
                Path(sys.argv[-1])
                if any(v in sys.argv for v in ("--friends-test", "--self-test", "--preview", "--fit-test"))
                else app_home()
            )
            out.mkdir(exist_ok=True, parents=True)
            with (out / "error.log").open("a", encoding="utf-8") as f:
                print(datetime.datetime.now(), typ.__name__, file=f)
                for entry in traceback.extract_tb(tb):
                    print(Path(entry.filename).name, entry.name, entry.lineno, file=f)
        finally:
            if sys.stderr:
                sys.__excepthook__(typ, value, tb)
            if (
                getattr(sys, "frozen", False)
                and "--self-test" not in sys.argv
                and "--preview" not in sys.argv
                and "--friends-test" not in sys.argv
                and "--fit-test" not in sys.argv
            ):
                ctypes.windll.user32.MessageBoxW(
                    None,
                    "Произошла ошибка. Подробности в %LOCALAPPDATA%\\Waystone\\error.log.",
                    "Waystone",
                    16,
                )

    sys.excepthook = fail
    sys.exit(main())
