"""Review a bundle of equipped items as one explicit, reversible operation."""

import ctypes
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QScrollArea,
    QVBoxLayout,
)

import character_file
import gear
import journey as j
import pob_runtime
import pob_sync
import prepare_pob
import wardrobe_import
from design import GOLD, MINT, MUTED, btn, check, combo, frame, line, row, txt
from equipment_link import EquipmentLink

SECONDS = 90
SCAN = 2


def import_file(path):
    if path.suffix.lower() == ".json":
        return character_file.read_preview(path, include_mod_lines=True)
    return wardrobe_import.read_preview(path, include_mod_lines=True, include_model=True)


def preview_code(raw):
    if isinstance(raw, str) and raw.lstrip("\ufeff \t\r\n").startswith("{"):
        return character_file.preview(raw, include_mod_lines=True)
    return wardrobe_import.preview(raw, include_mod_lines=True, include_model=True)


def preferred_slot(item, staged, session, second=False):
    options = j.slots_for(item)
    if not options or not item.get("identified"):
        raise ValueError("Нужна опознанная вещь из слота героя.")
    if item.get("unmet") or session.level and item["level"] > session.level:
        raise ValueError("Сверь уровень и требования. Вещь не добавлена.")
    if second and len(options) > 1:
        return options[1]
    for group in (staged, session.items):
        for key in options:
            if group is session.items and key in staged:
                continue
            saved = group.get(key)
            if saved and all(saved.get(k) == item.get(k) for k in ("name", "base", "stats", "item_level")):
                return key
    active = str(session.sheet.get("weapon_set", 1))
    if options[0].startswith(("Weapon", "Offhand")):
        offhand = item["slot"].startswith("Offhand")
        options.sort(key=lambda k: (not k.endswith(active), k.startswith("Offhand") != offhand))
    elif options[0].startswith(("Ring", "Charm")):
        for key in options:
            if key not in staged and key not in session.items:
                return key
    for key in options:
        if key not in staged:
            return key
    raise ValueError("Слот уже занят. Проверь список перед заменой.")


class ManualCopy:
    """A short opt-in series. Never read text just because the clipboard changed."""

    def __init__(self, main):
        self.main = main
        self.active = False
        self.items = {}
        self.last = ""
        self.context = None
        self.timer = QTimer(main)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.expire)
        self.rearm = QTimer(main)
        self.rearm.setInterval(55)
        self.rearm.timeout.connect(self.release)
        self.latched = False
        self.sequence = None
        self.clip = None

    def start(self):
        w = self.main
        if not w.player_ready() or self.active:
            return
        if self.context != w.s.context:
            self.discard()
        self.context = w.s.context
        self.active = True
        self.last = ""
        self.latched = False
        if not w.testing:
            # No permanent clipboard listener, no input injection, no polling of contents.
            self.clip = QApplication.clipboard()
            self.clip.dataChanged.connect(self.changed)
        self.timer.start(SECONDS * 1000)
        w.overlay.dismiss()
        w.refresh_screen(False)
        w.visibility()

    def stop(self):
        self.active = False
        self.timer.stop()
        self.rearm.stop()
        if self.clip is not None:
            self.clip.dataChanged.disconnect(self.changed)
            self.clip = None

    def discard(self):
        self.stop()
        self.items = {}
        self.last = ""
        self.context = None

    def cancel(self):
        self.discard()
        self.main.refresh_screen(False)
        self.main.visibility()

    def expire(self):
        self.stop()
        self.main.refresh_screen(False)
        if self.items:
            self.main.overlay.notice("Сбор завершён\nПроверь комплект во вкладке «Вещи».", "neutral")
        else:
            self.main.overlay.notice("Сбор завершён\nНи одна вещь не записана.", "neutral")

    def release(self):
        # Debounce multiple notifications for a single copy. No keyboard hooks.
        keys = self.main.keys
        if not keys or not keys.in_game() or not (keys.api.GetAsyncKeyState(0x43) & 0x8000):
            self.latched = False
            self.rearm.stop()

    def changed(self):
        if not self.active or self.latched or not self.clip:
            return
        keys = self.main.keys
        if not keys or not keys.in_game():
            return
        api = keys.api
        if not (api.GetAsyncKeyState(0x11) & 0x8000 and api.GetAsyncKeyState(0x43) & 0x8000):
            return
        # Reject a change originating in another application, even if the game has focus.
        api.GetClipboardOwner.restype = wintypes.HWND
        api.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        owner = api.GetClipboardOwner()
        if owner:
            origin, active = wintypes.DWORD(), wintypes.DWORD()
            api.GetWindowThreadProcessId(owner, ctypes.byref(origin))
            api.GetWindowThreadProcessId(api.GetForegroundWindow(), ctypes.byref(active))
            if not origin.value or active.value != origin.value:
                return
        seq = api.GetClipboardSequenceNumber()
        if self.sequence == seq or not self.main.player_ready() or self.context != self.main.s.context:
            return
        if not self.active or not self.clip or not keys.in_game():
            return
        self.sequence = seq
        self.latched = True
        self.rearm.start()
        self.add(self.clip.text())

    def add(self, text, second=False):
        if not self.active or self.context != self.main.s.context or self.main.s.awaiting_hero:
            return
        try:
            piece = gear.parse_item(text, include_mod_lines=True)
            key = preferred_slot(piece, self.items, self.main.s, second)
        except ValueError as exc:
            self.last = str(exc)
        else:
            self.items[key] = piece
            self.last = f"{j.SLOTS[key]}   ·   {piece['name']}"
        self.main.overlay.refresh()
        if self.main.page == 3:
            self.main.refresh_screen()

    def show(self, col):
        col.addWidget(txt(f"Сбор комплекта   ·   {len(self.items)}", "title", True, MINT))
        col.addWidget(
            txt("Наведи на надетую вещь и нажми Ctrl+C. Для следующей повтори. Слоты выберу сам.", "", True)
        )
        if self.last:
            col.addWidget(txt(self.last, "strong", True, GOLD))
        col.addWidget(
            txt(
                "Только в окне игры, до 90 секунд. Удерживай клавиши до отклика. Сохранение после проверки.",
                "caption",
                True,
            )
        )
        col.addWidget(
            row(btn("Проверить", self.main.open_kit, "hudAction"), None, btn("Отмена", self.cancel, "mini"))
        )


def short(value, n=62):
    return value if len(value) <= n else value[: n - 1] + "…"


class KitDialog(QDialog):
    """The preview never writes to the session or assumes a build represents a player."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.context = main.s.context
        self.initial = dict(main.s.items)
        self.preview = {}
        self.selections = []
        self.applied = 0
        self.learned = False
        self.setWindowTitle("Waystone   /   Мой комплект")
        self.setMinimumSize(700, 485)
        self.resize(802, 575)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(11)
        hero = short(main.s.snap.get("name") or "Локальный герой", 28)
        lay.addWidget(row(txt("Мой комплект", "heading"), None, txt(hero, "gold")))
        self.header = txt("Загрузи вещи своего героя. Пустые слоты останутся без изменений.", "", True)
        lay.addWidget(self.header)
        self.engine_button = btn("Подключить движок", self.install_engine)
        self.engine_button.setVisible(not pob_runtime.directory(self.main.s.home).is_dir())
        actions = row(
            btn("Собрать в игре", lambda: self.done(SCAN), "go"),
            btn("Выбрать файл", self.pick),
            btn("Из буфера PoB 2", self.paste),
            None,
            self.engine_button,
        )
        lay.addWidget(actions)
        self.list_view = QScrollArea()
        self.list_view.setWidgetResizable(True)
        self.list_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lay.addWidget(self.list_view, 1)
        self.hint = txt("", "caption", True, GOLD)
        lay.addWidget(self.hint)
        self.follow = check(
            "Предлагать изменения этого JSON до смены героя или закрытия Waystone", False, lambda _: None
        )
        lay.addWidget(self.follow)
        self.use_build = check(
            "Использовать билд для расчёта урона и защиты до выхода из Waystone",
            False,
            lambda _: self.validate(),
        )
        lay.addWidget(self.use_build)
        self.remember = check(
            "Подгружать при запуске · сохранить копию билда на этом компьютере",
            False,
            lambda _: None,
        )
        lay.addWidget(self.remember)
        self.confirm = check(
            "Проверил слоты. Выбранные вещи надеты на моём герое", False, lambda _: self.validate()
        )
        lay.addWidget(self.confirm)
        self.apply_btn = btn("Применить", self.apply, "primary")
        lay.addWidget(row(btn("Отмена", self.reject), None, self.apply_btn))
        self.show_intro()
        if main.kit.items and main.kit.context == self.context:
            self.present(
                {
                    "items": dict(main.kit.items),
                    "source": "Собрано в игре",
                    "warnings": [],
                    "skipped": 0,
                    "collected": True,
                }
            )
        elif main.gear_link.pending and main.gear_link.path:
            self.present(main.gear_link.pending, main.gear_link.path)

    def show_intro(self):
        self.use_build.hide()
        self.remember.hide()
        self.follow.hide()
        self.follow.setChecked(False)
        self.origin_path = None
        self.preview = {}
        self.selections = []
        self.selected = {}
        self.confirm.setChecked(False)
        self.header.setText("Загрузи вещи своего героя. Пустые слоты останутся без изменений.")
        self.apply_btn.setText("Применить")
        view, body = frame("panel", 17, 10)
        body.addWidget(txt("В игре   ·   без F6", "title", True, MINT))
        body.addWidget(
            txt(
                "Нажми «Собрать в игре», вернись в PoE 2 и нажми Ctrl+C на каждой надетой вещи. Оба кольца разложатся по слотам. На панели нажми «Проверить».",
                "",
                True,
            )
        )
        body.addWidget(
            txt(
                "Режим на 90 секунд. Одно чтение буфера при твоём Ctrl+C в игре. Исходный текст не сохраняется.",
                "caption",
                True,
            )
        )
        body.addWidget(line())
        body.addWidget(txt("Целиком   ·   из Path of Building 2", "title", True, GOLD))
        body.addWidget(
            txt(
                "В PoB 2 импортируй своего героя через Items and Skills. Выбери сохранённый XML или вставь код из Build Sharing → Generate → Copy.",
                "",
                True,
            )
        )
        body.addWidget(
            txt(
                "Подойдёт также локальный ответ GGG с экипировкой героя (.json). Файл гайда .build загружай в «Мои гайды».",
                "caption",
                True,
            )
        )
        body.addStretch()
        self.list_view.setWidget(view)
        self.confirm.hide()
        self.apply_btn.setEnabled(False)

    def install_engine(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Выбери папку исходников PoB2 с каталогами src и runtime"
        )
        if not folder:
            return
        try:
            prepare_pob.install(Path(folder), self.main.s.home)
        except (OSError, ValueError):
            self.hint.setText(
                "Движок не подключён. Нужна папка с src и runtime из версии PoB2 "
                + pob_runtime.REVISION[:7]
                + ". Ссылка есть в инструкции PoB2."
            )
            return
        self.main.calculator.failed = None
        self.engine_button.hide()
        self.hint.setText("Движок PoB2 подключён. Загрузи свой билд для расчёта урона и защиты.")

    def pick(self):
        name, _ = QFileDialog.getOpenFileName(
            self, "Экипировка героя", "", "Экспорт героя (*.xml *.txt *.json)"
        )
        if name:
            self.load(lambda: import_file(Path(name)), Path(name))

    def paste(self):
        self.load(lambda: preview_code(QApplication.clipboard().text()))

    def load(self, loader, path=None):
        try:
            self.present(loader(), path)
        except (OSError, ValueError) as e:
            self.show_intro()
            self.hint.setText(str(e) if isinstance(e, ValueError) else "Не удалось прочитать файл.")

    def present(self, data, path=None):
        owner = self.main.s.snap.get("name", "")
        name = data.get("name")
        if name and (not owner or owner.casefold() != name.casefold()):
            raise ValueError("В файле другой герой. Укажи в Waystone персонажа из экспорта.")
        self.origin_path = path if path and name and data.get("league") else None
        self.follow.setVisible(self.origin_path is not None)
        self.follow.setChecked(self.origin_path is not None and self.main.gear_link.path == self.origin_path)
        self.preview = data
        model = data.get("model")
        self.use_build.setVisible(bool(model))
        if model:
            main = model["skills"][model["main"]]
            self.use_build.setText(
                f"Это мой билд · ур. {model['level']} · {short(main, 28)} · считать урон и защиту"
            )
        self.use_build.setChecked(False)
        self.remember.setChecked(bool(self.main.s.player.get(pob_sync.KEY)))
        self.remember.hide()
        self.selections = []
        self.confirm.setChecked(False)
        self.confirm.show()
        entries = data["items"]
        origin = data["source"]
        if name:
            origin += f"   ·   {name}   ·   ур. {data['level']}"
            if data.get("league"):
                origin += "   ·   " + short(data["league"], 32)
        self.header.setText(f"{origin}   /   Вещей {len(entries)}   ·   Пропущено {data['skipped']}")
        view, body = frame("panel", 14, 9)
        body.addWidget(
            row(
                (txt("СЛОТ", "eyebrow"), 3),
                (txt("СЕЙЧАС", "eyebrow"), 4),
                (txt("ИЗ КОМПЛЕКТА", "eyebrow"), 5),
            )
        )
        for slot in j.SLOTS:
            if slot not in entries:
                continue
            item = entries[slot]
            options = j.slots_for(item)
            if slot not in options:
                continue
            allowed = not (
                item.get("unmet")
                or not item.get("identified")
                or self.main.s.level
                and item["level"] > self.main.s.level
            )
            select = check("", bool(allowed), lambda _: self.validate())
            select.setEnabled(bool(allowed))
            select.setAccessibleName("Добавить " + j.SLOTS[slot])
            box = combo([(j.SLOTS[k], k) for k in options], slot, lambda _: self.validate(), 152)
            box.setAccessibleName("Слот " + j.SLOTS[slot])
            box.setEnabled(bool(allowed) and len(options) > 1)
            before = txt("—", "caption", True)
            new, detail = frame(gap=1)
            label = txt(short(item["name"], 52), "strong", True, MINT if allowed else MUTED)
            label.setToolTip(item["name"])
            detail.addWidget(label)
            traits = item.get("stats", {})
            info = "  ·  ".join(
                gear._LABEL[k] + " " + gear._fmt(v, k)
                for k, v in list(traits.items())[:3]
                if k in gear._LABEL
            )
            if info:
                detail.addWidget(txt(info, "small", True))
            if not allowed or item.get("partial"):
                detail.addWidget(
                    txt(
                        "Проверь требования" if not allowed else "Часть свойств не учтена",
                        "caption",
                        True,
                        GOLD,
                    )
                )
            self.selections.append((select, box, before, item))
            body.addWidget(line())
            body.addWidget(row(select, box, (before, 4), (new, 5)))
        body.addStretch()
        self.list_view.setWidget(view)
        self.validate()

    def validate(self):
        self.remember.setVisible(
            bool(self.context[0] and self.preview.get("model")) and self.use_build.isChecked()
        )
        self.selected = {}
        conflict = False
        for select, box, before, item in self.selections:
            key = box.currentData()
            before.setText(short(self.initial.get(key, {}).get("name", "—"), 42))
            if select.isChecked():
                conflict |= key in self.selected
                self.selected[key] = item
        warnings = self.preview.get("warnings", [])
        text = (
            " ".join(warnings[:2])
            if warnings
            else "Сохранятся только отмеченные слоты. Весь комплект можно отменить одним действием."
        )
        if conflict:
            text = "Две вещи выбраны в один слот. Смените слот или снимите одну отметку."
        self.hint.setText(short(text, 215))
        self.apply_btn.setText(f"Применить   ·   {len(self.selected)}")
        self.apply_btn.setEnabled(bool(self.selected) and not conflict and self.confirm.isChecked())

    def apply(self):
        self.validate()
        if not self.apply_btn.isEnabled():
            return
        if (
            not self.main.player_ready()
            or self.main.s.context != self.context
            or self.main.s.items != self.initial
        ):
            self.hint.setText("Герой или экипировка изменились. Открой комплект заново.")
            return
        try:
            link = EquipmentLink()
            if self.origin_path and self.follow.isChecked():
                link.bind(self.origin_path, self.preview, self.context)
            elif self.origin_path and import_file(self.origin_path) != self.preview:
                raise ValueError("Данные в файле изменились. Выбери файл заново.")
            # A PoB plan can describe intended gear. Only a confirmed live collection
            # or a matching character export can corroborate a recent comparison.
            s = self.main.s
            model = self.preview.get("model") if self.use_build.isChecked() else None
            if model:
                if model["level"] != s.level:
                    raise ValueError(
                        "Уровень героя отличается от PoB2. Обнови экспорт или загрузи только вещи."
                    )
                if (
                    self.selected != self.preview["items"]
                    or self.preview["skipped"]
                    or set(s.items) - set(self.selected)
                ):
                    raise ValueError(
                        "Для расчёта сверь весь комплект и исходные слоты. Можно загрузить только вещи."
                    )
            named = self.preview.get("name")
            confirmed = self.preview.get("collected") is True or (
                bool(named)
                and named.casefold() == s.snap.get("name", "").casefold()
                and self.preview.get("level") == s.level
            )
            weapon_set = self.preview.get("weapon_set", 1)
            self.learned = s.equip_many(
                self.selected,
                self.context,
                confirmed=confirmed,
                remember=model if self.remember.isChecked() else None,
                weapon_set=weapon_set,
            )
            s.attach_build(model, weapon_set)
        except (ValueError, OSError) as e:
            self.hint.setText(str(e))
            return
        self.main.gear_link = link
        self.applied = len(self.selected)
        self.accept()
