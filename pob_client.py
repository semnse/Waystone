"""One local calculator per confirmed hero. Keep the Qt thread non-blocking."""

import json
import multiprocessing as mp
from time import monotonic

from PySide6.QtCore import QTimer

import fitting
import journey
import pob_runtime
import wardrobe_import

SLOTS = {slot: name for name, slot in wardrobe_import._SLOTS.items()}
ERRORS = {
    "build": "Состав героя изменился. Загрузи свежий экспорт PoB2.",
    "skill": "Проверь умение и активный набор в PoB2.",
    "item": "Не удалось сверить все свойства с PoB2. Сравниваю по карточкам.",
    "startup": "Для расчёта нужен проверенный движок PoB2.",
    "calculation": "Расчёт PoB2 недоступен. Сравниваю по карточкам.",
}


class Calculator:
    def __init__(self, window):
        self.window = window
        self.root = pob_runtime.directory(window.s.home)
        self.timer = QTimer(window)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self.poll)
        self.process = None
        self.pipe = None
        self.pending = None
        self.loaded = None
        self.done = None
        self.failed = None
        self.owner = None
        self.status = ""
        self.baseline = {}
        self.deadline = 0

    def close(self):
        self.baseline = {}
        self.timer.stop()
        if self.pipe:
            self.pipe.close()
        if self.process and self.process.pid:
            if self.process.is_alive():
                self.process.terminate()
            self.process.join(0.3)
            if not self.process.is_alive():
                self.process.close()
        self.pipe = self.process = self.pending = self.loaded = self.done = self.owner = None

    def _send(self, kind, key, message):
        raw = json.dumps(message, ensure_ascii=False, allow_nan=False).encode()
        if len(raw) > pob_runtime.MAX_MESSAGE:
            raise ValueError
        assert self.pipe is not None
        self.pipe.send_bytes(raw)
        self.pending = (kind, key)
        self.deadline = monotonic() + (16 if kind == "load" else 5)
        self.status = "Загружаю билд PoB2…" if kind == "load" else "Считаю замену в PoB2…"
        self.timer.start()

    def fail(self, reason):
        model = self.window.s.build_model
        self.close()
        self.failed = (id(model), model["main"]) if model else None
        self.status = ERRORS.get(reason, ERRORS["calculation"])

    def sync(self):
        s = self.window.s
        model = s.build_model
        if self.owner is not model:
            self.close()
        if not model or s.awaiting_hero:
            self.status = ""
            self.failed = None
            return
        if self.failed == (id(model), model["main"]):
            return
        changes = s.model_changes()
        if changes is None:
            self.close()
            self.status = s.sync_notice or ERRORS["build"]
            return
        try:
            if not self.process:
                root = self.root
                if not root.is_dir():
                    self.fail("startup")
                    return
                self.owner = model
                ctx = mp.get_context("spawn")
                self.pipe, child = ctx.Pipe()
                self.process = ctx.Process(target=pob_runtime.worker, args=(child, root), daemon=True)
                self.process.start()
                child.close()
                self.pending = ("boot", None)
                self.status = "Запускаю PoB2…"
                self.deadline = monotonic() + 20
                self.timer.start()
                return
            if self.pending:
                return
            group = model["main"]
            key = (group, tuple((k, id(v)) for k, v in s.items.items()))
            if key != self.loaded:
                self.baseline = {}
                self._send(
                    "load",
                    key,
                    {
                        "xml": model["xml"],
                        "level": s.level,
                        "group": group,
                        "skill": model["skills"][group],
                        "set": model["set"],
                        "changes": {SLOTS[k]: v for k, v in changes.items()},
                    },
                )
                return
            if not s.candidate or s.slot.startswith(("Charm", "Flask")):
                self.status = "PoB2 · " + model["skills"][group]
                return
            token = s.fit_token()
            if token == self.done:
                return
            card = fitting.model_card(s.candidate)
            if not card or s.equip_error(s.slot):
                self.status = ERRORS["item"]
                return
            slots = {k: SLOTS[k] for k in journey.slots_for(s.candidate) if k in SLOTS and k in s.items}
            if not slots:
                self.status = "Сначала укажи надетую вещь."
                return
            self._send(
                "fit",
                token,
                {
                    "card": card,
                    "slots": slots,
                    "stats": s.candidate["stats"],
                    "needs": s.candidate["requirements"],
                },
            )
        except (OSError, EOFError, RuntimeError, ValueError, KeyError):
            self.fail("calculation")

    def explanation(self):
        if self.done == self.window.s.fit_token() and self.status.startswith("PoB2 · "):
            return "Этот слот не рассчитан в активном наборе PoB2. Сравниваю по карточкам."
        return self.status

    def poll(self):
        if not self.pending or self.pipe is None or self.process is None:
            return
        try:
            if not self.pipe.poll():
                if not self.process.is_alive() or monotonic() > self.deadline:
                    raise EOFError
                return
            payload = json.loads(self.pipe.recv_bytes(1024 * 1024))
            kind, token = self.pending
            self.timer.stop()
            self.pending = None
            s = self.window.s
            if self.owner is s.build_model and s.model_changes() is not None:
                if kind == "fit":
                    if s.candidate and token == s.fit_token():
                        self.done = token
                        if payload.get("slots"):
                            self.status = "PoB2 · " + payload["skill"]
                            s.accept_fit(token, payload)
                        else:
                            self.status = ERRORS.get(
                                payload.get("error"), "Слот неактивен в PoB2. Сравниваю по карточкам."
                            )
                elif kind == "load" and payload.get("loaded"):
                    self.loaded = token
                    self.baseline = payload.get("base", {})
                    self.done = None
                elif not payload.get("ready"):
                    self.fail(payload.get("error"))
        except (OSError, EOFError, ValueError, KeyError, TypeError):
            self.fail("calculation")
        self.window.refresh_screen()
