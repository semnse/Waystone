"""Local guide library, level notes and opt-in gear priorities."""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QLineEdit,
    QPlainTextEdit,
    QVBoxLayout,
)

import guide_update_view
import guides
import journey as j
import preferences
from design import GOLD, MINT, ElidedLabel, btn, check, frame, line, row, txt
from session import import_pack

_LEVEL = re.compile(
    r"^\s*(?:(?:ур(?:овни|овень)?\.?|lvl\.?|levels?)\s*)?(\d{1,3})\s*[-–—]\s*(\d{1,3})\s*$", re.IGNORECASE
)


def concise(s, n=72):
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def split_notes(text: str) -> list[tuple[int, int, str]]:
    """Ranges are separate lines. Never turn damage ranges inside a sentence into a new stage."""
    if len(text) > 120000:
        raise ValueError("Сократи заметки до 120 000 знаков.")
    if not text.strip() or re.fullmatch(r"https?://\S+", text.strip(), re.IGNORECASE):
        raise ValueError("Вставь текст подсказок. Одна ссылка не содержит этапов гайда.")
    stages = []
    low = high = None
    lines = []
    for line_text in text.strip().splitlines():
        if found := _LEVEL.fullmatch(line_text):
            if low is None and "".join(lines).strip():
                raise ValueError(
                    "Начни с диапазона уровней на отдельной строке или оставь одну общую заметку."
                )
            if low is not None:
                stages.append((low, high, "\n".join(lines).strip()))
            low, high = map(int, found.groups())
            if not 1 <= low <= high <= 100:
                raise ValueError("Диапазон должен идти от меньшего уровня к большему в пределах 1–100.")
            if stages and low <= stages[-1][1]:
                raise ValueError("Диапазоны пересекаются. Например, укажи 1–20 и 21–40.")
            lines = []
        else:
            lines.append(line_text.strip())
    stages.append((low or 1, high or 100, "\n".join(lines).strip()))
    if any(not part for _, _, part in stages):
        raise ValueError("После каждого диапазона добавь хотя бы одну подсказку.")
    if len(stages) > 80:
        raise ValueError("Оставь до 80 этапов.")
    return stages


def save_notes(title: str, text: str, base: Path) -> str:
    title = " ".join(title.split())
    if not title or len(title) > 100:
        raise ValueError("Напиши название сборки до 100 знаков.")
    stages = split_notes(text)
    with tempfile.TemporaryDirectory() as folder:
        files = []
        for i, (start, end, note) in enumerate(stages):
            p = Path(folder) / f"notes-{i:02}.build"
            bundle = {"name": f"Lvl {start}-{end} - {title}", "description": note, "author": "Мои заметки"}
            p.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf8")
            files.append(p)
        return import_pack(files, base)


class NotesDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Мои гайды  ·  Создать по тексту")
        self.resize(620, 500)
        col = QVBoxLayout(self)
        col.setContentsMargins(22, 19, 22, 18)
        col.setSpacing(12)
        col.addWidget(txt("Подсказки по уровням", "heading"))
        col.addWidget(
            txt(
                "Запиши советы из статьи или видео. Для автоматической смены подсказок ставь диапазон на отдельной строке. Можно оставить один текст на все уровни.",
                "",
                True,
            )
        )
        self.title_edit = QLineEdit()
        self.title_edit.setAccessibleName("Название гайда")
        self.title_edit.setMaxLength(100)
        self.title_edit.setPlaceholderText("Название, например «Лучник через молнию»")
        col.addWidget(self.title_edit)
        self.editor = QPlainTextEdit()
        self.editor.setAccessibleName("Подсказки гайда")
        self.editor.setPlaceholderText(
            "1–20\nКакое умение улучшать первым и что подобрать\n\n21–45\nНа какую связку перейти\n\n46–100\nЧто поменять в экипировке"
        )
        col.addWidget(self.editor, 1)
        self.hint = txt("", "caption", True)
        col.addWidget(self.hint)
        col.addWidget(
            txt(
                "В текстовом гайде будут твои заметки. Для дерева и списка камней нужен файл .build.",
                "caption",
                True,
            )
        )
        col.addWidget(row(None, btn("Отмена", self.reject), btn("Добавить гайд", self.finish, "primary")))
        self.editor.textChanged.connect(self.preview)
        self.preview()

    def preview(self):
        try:
            parts = split_notes(self.editor.toPlainText())
        except ValueError as exc:
            self.hint.setText(str(exc))
        else:
            self.hint.setText(
                f"Этапов   {len(parts)}     ·     "
                + "   /   ".join(f"{lo}–{hi}" for lo, hi, _ in parts[:6])
                + ("   …" if len(parts) > 6 else "")
            )

    def finish(self):
        if not self.title_edit.text().strip():
            self.hint.setText("Укажи название гайда.")
            self.title_edit.setFocus()
            return
        try:
            split_notes(self.editor.toPlainText())
        except ValueError as exc:
            self.hint.setText(str(exc))
            return
        self.accept()


class PrioritiesDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.setWindowTitle("Waystone  ·  Вещи")
        self.resize(790, 596)
        s = owner.s
        self.context = s.context
        self.guide = s.group
        self.suggestion = preferences.suggest(s.planned)
        self.chosen = list(s.priorities)
        self.boxes = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 17)
        outer.setSpacing(8)
        outer.addWidget(txt("Приоритеты вещей", "heading"))
        hero = s.snap["name"]
        scope = ElidedLabel(hero or "До входа в игру", "strong")
        scope.setStyleSheet(f"color:{MINT};")
        scope.setMaximumWidth(290)
        outer.addWidget(row(scope, txt("·", "caption"), (ElidedLabel(j.short_build(s.stage), "strong"), 1)))
        if not hero:
            hint = "Выбор получит первый подтверждённый герой без своего гайда."
        elif self.chosen and self.guide not in s.player.get("priorities", {}):
            hint = "Загружены прежние общие настройки. Изменения сохранятся только для этого героя."
        else:
            hint = "Выбор сохранится для этого героя и гайда."
        outer.addWidget(
            txt(
                hint
                + " Сначала отметь самое важное. Требования вещей и потери защиты проверю по доступным данным.",
                "",
                True,
            )
        )
        grid = QGridLayout()
        grid.setHorizontalSpacing(15)
        grid.setVerticalSpacing(1)
        rows = (len(preferences.OPTIONS) + 2) // 3
        for n, (key, name) in enumerate(preferences.OPTIONS.items()):
            c = check(name, key in self.chosen, lambda value, k=key: self.toggle(k, value))
            self.boxes[key] = c
            grid.addWidget(c, n % rows, n // rows)
        outer.addLayout(grid)
        outer.addWidget(line())
        self.summary = txt("", "caption", True, GOLD)
        outer.addWidget(self.summary)
        self.summary.setMinimumHeight(35)
        self.suggest_button = btn(
            "Из свойств гайда",
            lambda: self.replace(self.suggestion),
            "mini",
            "Взять распознанные свойства активных вещей из файла. Проверь выбор перед сохранением.",
        )
        self.suggest_button.setEnabled(bool(self.suggestion))
        if not self.suggestion:
            self.suggest_button.setToolTip("В текущем этапе нет распознанных приоритетов. Выбери их вручную.")
        outer.addStretch()
        outer.addWidget(
            row(
                self.suggest_button,
                btn("Сбросить", lambda: self.replace([]), "mini"),
                None,
                btn("Отмена", self.reject),
                btn("Сохранить", self.accept, "primary"),
            )
        )
        self.describe()

    def describe(self):
        if self.chosen:
            values = "   →   ".join(preferences.OPTIONS[k] for k in self.chosen)
            self.summary.setText(concise(values, 135))
            self.summary.setToolTip(values)
        else:
            self.summary.setText(
                "Без личных приоритетов действуют правила выбранного гайда и сравнение по свойствам."
            )
            self.summary.setToolTip("")

    def toggle(self, key, value):
        if value and key not in self.chosen:
            self.chosen.append(key)
        if not value and key in self.chosen:
            self.chosen.remove(key)
        self.describe()

    def replace(self, keys):
        self.chosen = preferences.clean(keys)
        for key, c in self.boxes.items():
            c.blockSignals(True)
            c.setChecked(key in self.chosen)
            c.blockSignals(False)
        self.describe()


def _terms(text):
    text = text.casefold().replace("ё", "е")
    text = re.sub(r"(?<=\d)\s*[-–—−‑]\s*(?=\d)", "-", text)
    return re.findall(r"\d+-\d+|[^\W_]+", text)


def _matches(term, words):
    # "Автор 6" must not match the level 46 of a different guide.
    # A range belongs to a single stage, not two unrelated endpoints.
    if term.isdecimal() or "-" in term:
        return term in words
    return any(term in word for word in words)


class GuideSearch(QLineEdit):
    """Filter existing cards in memory. Typing never selects or modifies a guide."""

    def __init__(self, counter, empty):
        super().__init__()
        self.counter = counter
        self.empty = empty
        self.cards = []
        self.setObjectName("guideSearch")
        self.setAccessibleName("Поиск по гайдам")
        self.setPlaceholderText("Название, автор или этап")
        self.setClearButtonEnabled(True)
        self.setMaxLength(160)
        self.textChanged.connect(self.apply_filter)

    def add_card(self, card, builds):
        fields = [
            value
            for b in builds
            for value in (
                j.short_build(b),
                b["name"],
                b["author"],
                j.readable_stage(b),
                b.get("ascendancy") or "",
            )
        ]
        self.cards.append((card, set(_terms(" ".join(fields)))))

    def apply_filter(self, text):
        terms = _terms(text)
        matched = 0
        for card, words in self.cards:
            visible = all(_matches(term, words) for term in terms)
            card.setVisible(visible)
            matched += visible
        self.empty.setVisible(not matched)
        count = len(self.cards)
        self.counter.setText(f"Найдено   {matched} из {count}" if terms else f"Гайдов   {count}")

    def snapshot(self):
        return (
            self.text(),
            self.cursorPosition(),
            self.selectionStart(),
            self.selectionEnd(),
            self.hasFocus(),
        )

    def restore(self, state):
        text, cursor, start, end, focus = state
        self.setText(text)
        if focus:
            self.setFocus()
        if start < 0:
            self.setCursorPosition(cursor)
        elif cursor == start:
            self.setSelection(end, start - end)
        else:
            self.setSelection(start, end - start)


def _library_header(s, lay):
    who = s.snap["name"] or "первого героя"
    summary = f"Выбор для {who}" if not s.awaiting_hero else "Подтверди героя для выбора гайда."
    count = txt(f"Гайдов   {len(s.groups)}", "gold")
    title = ElidedLabel(summary, "strong")
    if len(s.groups) == 1:
        lay.addWidget(row((title, 1), count))
        return None
    empty, message = frame("panel", 16, gap=8)
    search = GuideSearch(count, empty)
    message.addWidget(
        row((txt("Гайдов по запросу нет", "strong", True), 1), btn("Показать все", search.clear, "go"))
    )
    empty.hide()
    lay.addWidget(row((title, 1), (search, 1), count))
    lay.addWidget(empty)
    return search


def guide_library(w, lay):
    s = w.s
    lay.addWidget(
        row(
            txt("Мои гайды", "heading"),
            None,
            btn("Перечитать папки", w.rescan, "mini"),
            btn("Из текста", w.create_notes),
            btn("Добавить .build или ZIP", w.import_files, "primary"),
        )
    )
    if w.import_notice:
        lay.addWidget(txt(w.import_notice, "strong", True, GOLD))
    lay.addWidget(
        txt(
            "Перетащи файлы сюда или добавь их кнопкой. Если скачал несколько этапов одного гайда, выбери их вместе.",
            "body",
            True,
        )
    )
    if not s.groups:
        card, col = frame("hero", 18, 10)
        col.addWidget(txt("С чего начать", "display"))
        col.addWidget(
            txt(
                "В Mobalytics открой выбранный билд и найди Build Planner Export → Download Build File. Загрузи полученный .build или ZIP в Waystone.",
                "",
                True,
            )
        )
        col.addWidget(line())
        col.addWidget(
            txt(
                "Если есть только статья или видео, нажми «Из текста» и запиши подсказки по уровням. Ссылку на сайт приложение не разбирает.",
                "",
                True,
            )
        )
        lay.addWidget(card)
    else:
        search = _library_header(s, lay)
        # Number before sorting to match the selector in Settings.
        groups = sorted(enumerate(s.groups.items(), 1), key=lambda item: item[1][0] != s.group)
        for i, (key, builds) in groups:
            active = s.group == key
            pinned, goal = s.guide_position(key)
            b = pinned or guides.choose_stage(builds, s.level)
            name = j.short_build(b)
            card, col = frame("hero" if active else "panel", (17, 13, 17, 13), 7)
            if search is not None:
                search.add_card(card, builds)
            label = ElidedLabel(name, "display")
            if active:
                label.setStyleSheet(f"color:{MINT};")
            controls = []
            if active:
                controls.append(txt("Выбран", "gold"))
                if b.get("author") and b.get("link"):
                    controls.append(w.player_control(btn("Обновления", w.guide_sync.show, "go")))
                controls.append(btn("Открыть", lambda: w.go(0), "go"))
            else:
                controls.append(w.player_control(btn("Выбрать", lambda g=key: w.change_guide(g), "go")))
            col.addWidget(row((label, 1), *controls))
            origin = f"Импорт {i}" if re.match(r"^[a-f0-9]{32}/", key) else "Папка игры"
            info = [origin, concise(b["author"], 45) or "Автор не указан", f"Этапов   {len(builds)}"]
            if b.get("ascendancy"):
                info.append(concise(b["ascendancy"], 32))
            col.addWidget(txt("   ·   ".join(info), "caption", True))
            names = "   /   ".join(j.readable_stage(t) for t in builds)
            col.addWidget(txt(concise(names, 116), "", True))
            priority_hint = "Подстрой сравнение под свойства своего билда."
            if not s.awaiting_hero:
                details = []
                if pinned:
                    details.append("Закреплён этап   " + j.readable_stage(pinned))
                if goal in j.NODES and goal not in s.known:
                    details.append("Цель — " + j.title(goal))
                selected = s.priorities_for(key)
                if selected:
                    stats = ", ".join(preferences.OPTIONS[k] for k in selected[:3])
                    extra = f" и ещё {len(selected) - 3}" if len(selected) > 3 else ""
                    if active and s.profile == "generic":
                        priority_hint = "Приоритеты — " + stats + extra
                    else:
                        details.append("Приоритеты — " + stats + extra)
                if details:
                    col.addWidget(txt("   ·   ".join(details), "caption", True, MINT))
            state = s.updates.states.get(key)
            if state:
                col.addWidget(
                    txt(
                        guide_update_view.description(state),
                        "caption",
                        True,
                        GOLD if state.get("candidate") else MINT,
                    )
                )
                if state.get("candidate"):
                    col.addWidget(
                        txt(
                            "Новая версия ждёт проверки. Открой «Обновления» у выбранного гайда.",
                            "caption",
                            True,
                            GOLD,
                        )
                    )
            if key in w.guide_sync.errors:
                col.addWidget(txt(w.guide_sync.errors[key], "caption", True, GOLD))
            if pinned and not guides.covers(pinned, s.level):
                col.addWidget(
                    txt(f"Герой на ур. {s.level}. Закреплённый этап вне диапазона.", "caption", True, GOLD)
                )
            elif not guides.covers(b, s.level):
                col.addWidget(
                    txt(
                        f"Для уровня {s.level} нет этапа. Диапазон можно выбрать вручную.",
                        "caption",
                        True,
                        GOLD,
                    )
                )
            elif b.get("description_text"):
                col.addWidget(txt(concise(b["description_text"], 135), "caption", True))
            if active and s.profile == "generic":
                col.addWidget(
                    row(
                        (txt(priority_hint, "caption", True), 1),
                        w.player_control(btn("Приоритеты вещей", w.edit_priorities, "ghost")),
                    )
                )
            lay.addWidget(card)
    if s.bad:
        lay.addWidget(
            txt("Не удалось прочитать   ·   " + concise(" / ".join(s.bad), 380), "caption", True, GOLD)
        )
    lay.addWidget(
        txt("Гайды и отметки остаются на этом компьютере. Доступ к аккаунту не нужен.", "caption", True)
    )
