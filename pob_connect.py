"""First connection: download on consent, then let PoB2 handle the login itself."""

from http.client import HTTPException
from queue import Empty, SimpleQueue
from threading import Event, Thread
from zipfile import BadZipFile

from PySide6.QtWidgets import QMessageBox

import journey
import pob_setup as setup
import pob_start
import pob_sync
import prepare_data
import tree_source
from design import GOLD, MINT, btn, frame, row, txt


def _prepare(home, queue, stop, want_tree):
    def report(message):
        queue.put(("progress", message))

    try:
        setup.install(home, report, stop)
        if stop.is_set():
            return
        setup.catalog(home)
        queue.put(("ready", ""))
    except setup.Cancelled:
        return
    except (ValueError, OSError, HTTPException, BadZipFile, RuntimeError):
        queue.put(
            ("failed", "Не удалось получить или проверить PoB2. Проверь сеть и 1,1 ГБ свободного места.")
        )
        return
    # Secondary downloads must not hold up the login or the first calculation.
    incomplete = []
    try:
        prepare_data.install_catalog(home)
        queue.put(("catalog", ""))
    except (ValueError, OSError, HTTPException, RuntimeError, EOFError):
        incomplete.append("переводы")
    if want_tree and not stop.is_set():
        try:
            data = tree_source.fetch_tree()
            nodes = tree_source.decode_tree(data)
            prepare_data.save_verified(home / journey.TREE_CACHE, data)
            queue.put(("tree", nodes))
        except (ValueError, OSError, HTTPException, RuntimeError):
            incomplete.append("дерево")
    if incomplete:
        queue.put(("partial", "Не загрузились " + " и ".join(incomplete) + ". Их можно загрузить отдельно."))


def arm(s):
    target = s.context[0] if s.snap.get("character_confirmed") else ""
    response = setup.response(s.home)
    before = response.stat().st_mtime_ns if response.exists() else 0
    setup.command(s.home, "connect", target)
    previous = dict(s.data)
    s.data.update(
        pob_setup=setup.WAITING,
        start_pob=True,
        pob_target=target.casefold(),
        pob_after=before,
        pob_start_items=pob_sync.digest(s.items),
    )
    if not s.save():
        s.data = previous
        setup.command(s.home, "off")
        raise OSError
    s.sync_notice = ""


class Setup:
    def __init__(self, window):
        self.window = window
        self.queue = None
        self.stop = Event()
        self.message = ""
        self.extra = ""
        self.busy = False
        self.owner = None

    def begin(self):
        s = self.window.s
        if self.busy or s.player.get(pob_sync.KEY):
            return
        if (
            s.items
            and QMessageBox.question(
                self.window,
                "Обновить комплект героя?",
                "При подключении снимок героя заменит отмеченные вещи, включая освободившиеся слоты. Продолжить?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.owner = (s.context, pob_sync.digest(s.items))
        self.busy = True
        self.message = "Подготовка PoB2…"
        self.extra = ""
        self.queue = SimpleQueue()
        self.stop = Event()
        Thread(target=_prepare, args=(s.home, self.queue, self.stop, not journey.NODES), daemon=True).start()
        self.window.refresh_screen()

    def close(self):
        self.stop.set()
        self.queue = None
        self.busy = False

    def cancel(self):
        self.close()
        self.message = ""
        s = self.window.s
        if s.data.get(setup.MODE) == setup.WAITING:
            self.window.build_watcher.close()
            self.window.build_watcher = pob_sync.Watcher()
            if not pob_sync.stop_managed(s):
                self.message = "Не удалось отключить снимки. Поставь их на паузу в PoB2."
        self.window.refresh_screen()

    def show_editor(self):
        self.message = pob_start.start(self.window.s.data, interactive=True)
        if not self.message:
            self.message = "Перейди в окно PoB2 → Import/Export Build. Проверь вход и выбор героя."
        self.window.refresh_screen()

    def poll(self):
        if self.queue is None:
            return False
        s = self.window.s
        changed = False
        try:
            while True:
                kind, value = self.queue.get_nowait()
                changed = True
                if kind == "progress":
                    self.message = value
                elif kind == "ready":
                    self.busy = False
                    if (s.context, pob_sync.digest(s.items)) != self.owner or s.player.get(pob_sync.KEY):
                        self.message = "Герой или комплект изменился. Нажми «Подключить PoB2» ещё раз."
                        continue
                    try:
                        arm(s)
                        self.window.calculator.failed = None
                        self.message = pob_start.start(s.data, interactive=True)
                    except (OSError, ValueError):
                        self.message = "Не удалось подключить PoB2. Проверь доступ к папке профиля."
                elif kind == "failed":
                    self.busy = False
                    self.message = value
                elif kind == "catalog":
                    s.catalog.reload()
                    s.refresh()
                elif kind == "tree":
                    journey.activate_tree(value)
                    s.refresh()
                elif kind == "partial":
                    self.extra = value
        except Empty:
            return changed

    def panel(self, lay, settings=False):
        w = self.window
        s = w.s
        mode = s.data.get(setup.MODE)
        if s.player.get(pob_sync.KEY):
            if mode == setup.LINKED and s.build_model and not s.awaiting_hero and not settings:
                lay.addWidget(
                    row(
                        (
                            txt(
                                f"PoB2 · {s.focus_skill}    /    Вещей {len(s.items)}    ·    "
                                + (s.sync_notice or w.build_watcher.status or "Билд подключён"),
                                "caption",
                                True,
                                MINT,
                            ),
                            1,
                        ),
                        btn("К сравнению", lambda: w.go(3), "go"),
                    )
                )
                if self.extra:
                    lay.addWidget(txt(self.extra, "caption", True, GOLD))
            return
        if mode == setup.LINKED and s.awaiting_hero:
            return
        if not settings and s.data.get("pob_later") and not self.busy and mode != setup.WAITING:
            return
        card, body = frame("panel", 14, 6)
        actions = []
        if self.busy:
            title = "Подготовка PoB2"
            detail = self.message
            actions.append(btn("Отмена", self.cancel, "mini"))
        elif mode == setup.WAITING:
            title = "Вход через Path of Building 2"
            detail = (
                self.message
                or w.build_watcher.status
                or "В PoB2 нажми Authorize with Path of Exile и подтверди вход в браузере."
            )
            actions = [btn("Открыть PoB2", self.show_editor, "go"), btn("Отмена", self.cancel, "mini")]
        else:
            title = "Примерка на твоём герое"
            detail = (
                self.message
                or "Скачаем отдельный PoB2, движок и справочники с GitHub (около 435 МБ). После входа вещи и дерево будут обновляться автоматически."
            )
            actions = [btn("Подключить PoB2", self.begin, "primary")]
            if not settings:
                actions.append(btn("Позже", lambda: w.setting("pob_later", True), "mini"))
        body.addWidget(row((txt(title, "title", True, MINT), 1), *actions))
        body.addWidget(txt(detail, "caption", True))
        lay.addWidget(card)
