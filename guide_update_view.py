"""Per-guide update controls. Background work proposes a change; Qt commits it for the same guide."""

import time
from datetime import datetime
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QLineEdit,
    QPlainTextEdit,
    QVBoxLayout,
)

import guide_diff
import guide_updates as core
import journey
from design import GOLD, btn, check, frame, row, txt


def short(text, n=58):
    return text if len(text) <= n else text[: n - 1] + "…"


def moment(value):
    try:
        return datetime.fromtimestamp(value).strftime("%d.%m в %H:%M") if value else ""
    except (OSError, ValueError, TypeError, OverflowError):
        return ""


def source_title(state):
    source = state.get("source") or {}
    kind = source.get("kind")
    if kind == "url":
        return "GitHub   ·   " + short(source["url"].rsplit("/", 1)[-1], 43)
    if kind in ("file", "folder"):
        name = state.get("cache", {}).get("file") if kind == "file" else None
        return (
            ("Файл" if kind == "file" else "Папка") + "   ·   " + short(name or Path(source["path"]).name, 46)
        )
    return "Источник не подключён"


def description(state):
    if not state:
        return "Подключи обновления, чтобы сохранить выбор героя при смене версии."
    date = moment(state.get("checked"))
    if state.get("paused"):
        status = "Пауза" if state.get("source") else "Проверка отключена"
    elif state.get("candidate"):
        status = "Есть изменения"
    else:
        status = state.get("status", "Подключено")
    return "   ·   ".join(v for v in (status, date, source_title(state)) if v)


class Updates:
    def __init__(self, w):
        self.main = w
        self.queue = None
        self.dialog = None
        self.errors = {}
        self.next_check = {}
        self.job_key = ""
        self.timer = QTimer(w)
        self.timer.setInterval(220)
        self.timer.timeout.connect(self.complete)
        self.ticker = QTimer(w)
        self.ticker.timeout.connect(self.background)
        if not w.testing:
            self.ticker.start(4000)

    def close(self):
        self.ticker.stop()
        self.timer.stop()
        self.queue = None
        if self.dialog:
            self.dialog.reject()

    def background(self):
        s = self.main.s
        key = s.group
        state = s.updates.states.get(key)
        if (
            not state
            or state.get("paused")
            or not state.get("source")
            or s.awaiting_hero
            or self.queue is not None
            or (self.dialog and state.get("candidate"))
        ):
            return
        now = time.time()
        due = self.next_check.get(key)
        if due is None:
            due = state["checked"] + core.REMOTE_SECONDS if state["source"].get("kind") == "url" else 0
        if now >= due:
            self.launch(manual=False)

    def launch(self, source=None, auto=False, manual=True):
        w = self.main
        if self.queue is not None or not w.player_ready() or not w.s.group:
            return
        s = w.s
        key = s.group
        old = s.builds
        try:
            state = s.updates.initial(key, old)
        except ValueError as exc:
            self.error(key, str(exc))
            return
        if not source and not state.get("source"):
            return
        token = (key, s.context, s.updates.states.get(key), old)
        self.job_key = key
        local_queue = SimpleQueue()
        self.queue = local_queue
        if manual:
            self.errors.pop(key, None)
        folder = s.updates.root
        retry = core.REMOTE_SECONDS if (source or state["source"])["kind"] == "url" else core.LOCAL_SECONDS
        self.next_check[key] = time.time() + retry

        def work():
            try:
                draft = core.check_source(folder, old, state, source, auto, manual)
            except (UnicodeError, RecursionError, OverflowError, TypeError, AttributeError, KeyError):
                local_queue.put((token, None, "Неверный формат выгрузки. Сохранил прежний гайд.", manual))
            except (OSError, ValueError, RuntimeError) as exc:
                msg = (
                    str(exc)
                    if isinstance(exc, ValueError) and not isinstance(exc, UnicodeError)
                    else "Источник временно недоступен. Сохранил прежний гайд."
                )
                local_queue.put((token, None, short(msg, 170), manual))
            except (IndexError, ArithmeticError, ImportError):
                local_queue.put(
                    (token, None, "Не удалось проверить выгрузку. Сохранил прежний гайд.", manual)
                )
            else:
                local_queue.put((token, draft, None, manual))

        Thread(target=work, name="WaystoneGuide", daemon=True).start()
        self.timer.start()
        if self.dialog:
            self.dialog.refresh_view()

    def complete(self):
        if self.queue is None:
            self.timer.stop()
            return
        try:
            (key, context, old_state, old), draft, error, manual = self.queue.get_nowait()
        except Empty:
            return
        self.timer.stop()
        self.queue = None
        self.job_key = ""
        w = self.main
        s = w.s
        w.poll()
        if (
            key != s.group
            or context != s.context
            or s.awaiting_hero
            or old is not s.builds
            or s.updates.states.get(key) is not old_state
        ):
            if self.dialog:
                self.dialog.reject()
            return
        if error:
            self.error(key, error)
            return
        if not draft:
            return
        if (
            not manual
            and old_state
            and (draft["cache"] == old_state.get("cache") and draft["source"]["kind"] != "url")
        ):
            old_state["checked"] = draft["checked"]
            self.errors.pop(key, None)
            if self.dialog:
                self.dialog.refresh_view()
            if w.page == 6:
                w.refresh_screen()
            return
        active_changed = bool(
            old_state and old_state["active"] != draft["active"] or not old_state and draft.get("previous")
        )
        needs_review = draft.get("candidate") and (
            not old_state or draft["candidate"] != old_state.get("candidate")
        )
        try:
            stages = s.updates.save(draft)
        except (OSError, ValueError):
            self.error(key, "Не удалось записать версию. Действующий гайд сохранён.")
            return
        self.errors.pop(key, None)
        self.apply_to_window(key, stages)
        # Never replace an active item comparison, a login warning or a hidden player HUD.
        if (
            not manual
            and (active_changed or needs_review)
            and not w.overlay.message
            and not w.kit.active
            and s.data.get("auto_hud", True)
        ):
            if active_changed:
                first = s.gear_change or next(iter(draft["summary"]), "")
                detail = "Вещи → Приоритеты вещей" if s.gear_change else "Вещи · " + s.gear_mode
                w.overlay.notice(
                    "Гайд обновлён\n" + short(first, 108) + "\n" + detail + " · Откат в «Моих гайдах».",
                    "warn" if s.gear_change else "good",
                    9000,
                )
            else:
                w.overlay.notice("Есть новая выгрузка\nПроверь изменения в «Моих гайдах».", "warn", 8000)

    def error(self, key, message):
        self.errors[key] = message
        if self.dialog:
            self.dialog.refresh_view()
        if self.main.page == 6:
            self.main.refresh_screen()

    def action(self, key, what):
        w = self.main
        if self.queue is not None or not w.player_ready() or key != w.s.group:
            return
        try:
            stages = w.s.updates.action(key, what)
        except (ValueError, KeyError, TypeError, OSError):
            self.error(key, "Действие не выполнено. Сохранил рабочую версию.")
            return
        self.errors.pop(key, None)
        if what == "resume":
            self.next_check.pop(key, None)
        self.apply_to_window(key, stages)

    def apply_to_window(self, key, stages):
        w = self.main
        w.s.groups[key] = stages
        w.s.refresh()
        if w.overlay.kind not in ("comparison", "saved"):
            w.overlay.dismiss()
        w.refresh_screen()
        if self.dialog:
            self.dialog.refresh_view()

    def show(self):
        if not self.main.player_ready() or not self.main.s.stage:
            return
        dlg = UpdateDialog(self.main)
        self.dialog = dlg
        dlg.exec()
        self.dialog = None
        dlg.deleteLater()


class UpdateDialog(QDialog):
    def __init__(self, w):
        super().__init__(w)
        self.w = w
        self.control = w.guide_sync
        self.key = w.s.group
        self.context = w.s.context
        self.setWindowTitle("Waystone   /   Обновления гайда")
        self.resize(854, 588)
        self.setMinimumSize(785, 541)
        body = QVBoxLayout(self)
        body.setContentsMargins(18, 16, 18, 16)
        body.setSpacing(8)
        self.head = txt(short(journey.short_build(w.s.stage), 42), "heading", True)
        body.addWidget(row((self.head, 1), btn("Гайд автора", w.source, "go")))
        self.current = txt("", "strong", True)
        body.addWidget(self.current)
        self.alert = txt("", "caption", True, GOLD)
        body.addWidget(self.alert)
        self.changes = QPlainTextEdit()
        self.changes.setReadOnly(True)
        self.changes.setAccessibleName("Изменения гайда")
        self.changes.setMinimumHeight(60)
        self.changes.setMaximumHeight(125)
        body.addWidget(self.changes, 1)
        self.now = btn("Проверить сейчас", lambda: self.control.launch(), "go")
        self.install = btn("Применить", self.apply, "primary")
        self.rollback = btn("Вернуть прежнюю", lambda: self.control.action(self.key, "undo"), "mini")
        self.pause = btn("Пауза", self.toggle, "mini")
        self.forget = btn("Отключить", lambda: self.control.action(self.key, "forget"), "ghost")
        body.addWidget(row(self.now, self.install, self.rollback, None, self.pause, self.forget, gap=7))
        self.allow = check(
            "Проверил предупреждения и согласен заменить набор этапов",
            False,
            lambda yes: self.install.setEnabled(yes),
        )
        body.addWidget(self.allow)
        source, area = frame("panel", (14, 11, 14, 11), 7)
        area.addWidget(txt("ИСТОЧНИК ОБНОВЛЕНИЙ", "eyebrow"))
        area.addWidget(
            txt(
                "Для Mobalytics выбери скачанный ZIP или .build. Новые версии скачивай у автора в ту же папку. Проверяю файл каждые 15 секунд, включая копии с номером (1). Сам сайт не опрашиваю.",
                "caption",
                True,
            )
        )
        self.file = btn("Выбрать экспорт", self.pick_file, "go")
        self.folder = btn("Папка с .build", self.pick_folder)
        self.planner = btn(
            "Папка BuildPlanner", lambda: self.select_source(lambda: core.directory(w.s.planner))
        )
        area.addWidget(row(self.file, self.folder, self.planner, None, gap=7))
        self.url = QLineEdit()
        self.url.setMaxLength(1024)
        self.url.setPlaceholderText("Прямая ссылка на .build или ZIP с GitHub")
        self.url.setAccessibleName("Прямая ссылка автора на файл")
        self.link = btn(
            "Подключить ссылку", lambda: self.select_source(lambda: core.remote(self.url.text())), "go"
        )
        area.addWidget(row((self.url, 1), self.link))
        area.addWidget(
            txt(
                "По прямой ссылке GitHub файл проверяется каждые 6 часов. Страница статьи не подойдёт. GitHub получит запрос файла без твоего профиля.",
                "caption",
                True,
            )
        )
        body.addWidget(source)
        self.auto = check("Применять совместимые изменения автоматически", True, self.toggle_auto)
        body.addWidget(self.auto)
        body.addWidget(
            row(
                (
                    txt(
                        "Общая версия для героев с этим гайдом. Файлы игры и отметки героев сохраняются.",
                        "small",
                        True,
                    ),
                    1,
                ),
                btn("Закрыть", self.accept),
            )
        )
        self.refresh_view()

    def select_source(self, get_source):
        try:
            source = get_source()
        except (OSError, ValueError) as e:
            self.control.error(self.key, str(e) if isinstance(e, ValueError) else "Не удалось открыть путь.")
            return
        self.control.launch(source, self.auto.isChecked())

    def pick_file(self):
        value, _ = QFileDialog.getOpenFileName(self, "Выбери скачанный гайд", "", "Гайд (*.build *.zip)")
        if value:
            self.select_source(lambda: core.local_file(value))

    def pick_folder(self):
        value = QFileDialog.getExistingDirectory(self, "Папка с этапами .build")
        if value:
            self.select_source(lambda: core.directory(value))

    def toggle_auto(self, checked):
        state = self.w.s.updates.states.get(self.key)
        if state and state.get("source") and state["auto"] != checked:
            self.control.action(self.key, "mode")

    def toggle(self):
        state = self.w.s.updates.states.get(self.key, {})
        self.control.action(self.key, "resume" if state.get("paused") else "pause")

    def apply(self):
        state = self.w.s.updates.states.get(self.key, {})
        if state.get("risks") and not self.allow.isChecked():
            return
        self.control.action(self.key, "apply")

    def refresh_view(self):
        s = self.w.s
        state = s.updates.states.get(self.key, {})
        self.head.setText(short(journey.short_build(s.stage), 42))
        busy = self.control.queue is not None
        connected = bool(state.get("source"))
        self.current.setText(
            "Проверяю содержимое…" if busy else description(state) if state else "Подключи выгрузку автора"
        )
        self.current.setToolTip(
            str(state.get("source", {}).get("path") or state.get("source", {}).get("url", ""))
        )
        self.alert.setText(self.control.errors.get(self.key, ""))
        self.alert.setVisible(bool(self.alert.text()))
        risks = state.get("risks", [])
        pending = s.updates.pending(self.key)
        visible = bool(pending)
        previous = list(s.updates.previous.get(self.key, {}).values())
        lines = ["Сейчас " + guide_diff.revision(s.builds) + " · " + s.gear_summary]
        if visible:
            change = s.rules_transition(s.builds, pending)
            lines.append(
                "После применения "
                + guide_diff.revision(pending)
                + " · "
                + (change or "Правила сравнения сохранятся.")
            )
            lines.extend(state.get("changes", []))
        elif previous:
            if s.gear_change:
                lines.append(s.gear_change)
            lines.append("Можно вернуть версию " + guide_diff.revision(previous) + ".")
            lines.extend(state.get("summary", []))
        else:
            lines.append(
                "Проверяю этапы, связки, пассивные узлы и снаряжение. Дата файла не влияет на версию."
            )
        self.changes.setPlainText("\n".join(lines))
        self.now.setVisible(connected)
        self.pause.setVisible(connected)
        self.pause.setText("Продолжить" if state.get("paused") else "Пауза")
        self.forget.setVisible(connected)
        self.rollback.setVisible(bool(state.get("previous")))
        self.allow.setChecked(False)
        self.allow.setVisible(bool(visible and risks))
        self.install.setVisible(visible)
        self.auto.blockSignals(True)
        if connected:
            self.auto.setChecked(state["auto"])
        self.auto.blockSignals(False)
        for button in (
            self.file,
            self.folder,
            self.planner,
            self.link,
            self.url,
            self.now,
            self.pause,
            self.forget,
            self.rollback,
            self.allow,
            self.auto,
        ):
            button.setEnabled(not busy)
        self.install.setEnabled(not busy and not risks)
