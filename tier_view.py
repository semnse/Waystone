"""Inspect local item rolls and browse the pinned catalogue in the same window."""

import re
from functools import lru_cache
from queue import Empty, SimpleQueue
from threading import Thread

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCompleter,
    QDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import affix_language as lang
import affix_store as store
import gear
import journey as j
import mod_source
from design import GOLD, MINT, MUTED, TEXT, btn, combo, frame, line, row, txt
from prepare_data import install_catalog

LIMIT = 140
NOW = "@candidate"
CSS = """
QListWidget {background:#121c28; border:1px solid #2f4355; border-radius:9px; outline:0;}
QListWidget::item {padding:9px 8px; color:#d2e0e9; border-bottom:1px solid #253542;}
QListWidget::item:selected {background:#234844; color:#effffb;}
QListWidget::item:hover:!selected {background:#1d2f41;}
QPushButton#mode {padding:5px 14px; background:transparent; color:#b6c8d5; border:1px solid #374859;}
QPushButton#mode:checked {background:#263f41; color:#a8f3da; border:1px solid #518f84;}
QLabel#rank {background:#1d3d3c; color:#9bf0d4; padding:5px 7px; border-radius:6px; font-weight:600; font-size:16px;}
QLabel#estimate {background:#392f24; color:#ffda91; padding:5px 7px; border-radius:6px; font-weight:600; font-size:15px;}
QProgressBar {border:0; background:#34485b; border-radius:3px;}
QProgressBar::chunk {background:#80ddc6; border-radius:3px;}
QScrollArea {border:0;}
"""


def fmt(value):
    return f"{value:,}".replace(",", " ")


def short(value, limit=40):
    return value if len(value) <= limit else value[: limit - 1] + "…"


def label_for(m):
    return (
        " · ".join(store.lines_for(m))
        or " · ".join(lang.display(s) for s in m.get("bondedLines", []))
        or m["id"]
    )


def piece_label(r):
    if r.get("source") == "name":
        return r["line"]
    return lang.display(r.get("line", "")) or r.get("original", "") or "Свойство"


def describe_roll(r):
    values = r.get("values", [])
    low = r.get("low", [])
    high = r.get("high", [])
    terms = []
    for val, lo, hi in zip(values, low, high):
        if hi != lo:
            terms.append(f"{store.number(val)} из {store.number(hi)}")
    return "  ·  ".join(terms)


def headline(report):
    if report.get("source") == "error":
        return "Не удалось разобрать свойства. Проверь карточку в игре."
    if report["source"] == "old":
        if report["named"]:
            return "По названию видны аффиксы. Точные значения не сохранены."
        if report["estimated"]:
            return "Оценка по суммам. Для проверки скопируй надетую вещь ещё раз."
        return "Для разбора скопируй вещь заново через Ctrl+C и F6."
    n = report["matched"]
    extra = report["unresolved"]
    if extra:
        return f"Совпало строк   {n}    ·    Нужно проверить   {extra}"
    if n:
        return f"Определено строк   {n}    ·    «Все тиры» откроет диапазоны этой базы"
    return "Особые свойства или нет подтверждённых тиров"


def hud_label(r):
    if not r:
        return "Тиры"
    key = next(iter(r.get("stat_keys", [])), "")
    name = {
        "life": "жизнь",
        "mana": "мана",
        "move_speed": "бег",
        "str": "сила",
        "dex": "ловк.",
        "int": "инт.",
        "fire": "огонь",
        "cold": "холод",
        "lightning": "молния",
        "chaos": "хаос",
    }.get(key)
    return f"T{r['tier']} · {name}" if name else f"Тиры · T{r['tier']}"


def compare_row(window, result):
    info = result.get("affixes")
    if not info:
        return None
    h = result.get("highlight")
    label = headline(info)
    if h:
        progress = describe_roll(h)
        label = f"T{h['tier']}   ·   {piece_label(h)}" + (f"   ·   {progress}" if progress else "")
    return row(
        (txt(label, "caption", True, MINT if h else GOLD), 1),
        btn("Все свойства", lambda: window.open_tiers(NOW), "go"),
    )


def _rank_badge(label, estimate=False):
    value = txt(label, "estimate" if estimate else "rank")
    value.setAlignment(Qt.AlignmentFlag.AlignCenter)
    value.setMinimumWidth(50)
    return value


def _roll_line(box, r):
    pairs = list(zip(r.get("values", []), r.get("low", []), r.get("high", [])))
    if not pairs:
        return
    if all(a == b for _, a, b in pairs):
        box.addWidget(txt("Фиксированное значение в этом тире.", "caption", True))
        return
    for value, a, b in pairs:
        if a == b:
            continue
        bar = QProgressBar()
        bar.setTextVisible(False)
        bar.setRange(0, 1000)
        bar.setValue(max(0, min(1000, round((value - a) / (b - a) * 1000))))
        bar.setFixedHeight(7)
        bar.setAccessibleName("Положение значения внутри диапазона")
        high = store.number(b)
        low = store.number(a)
        room = store.number(round(b - value, 6))
        tip = "Верхняя граница" if value == b else f"До верхней границы   +{room}"
        box.addWidget(
            row(
                txt(low, "caption"),
                (bar, 1),
                txt(high, "caption"),
                txt("Сейчас   " + store.number(value), "strong", color=MINT),
                txt(tip, "caption"),
                gap=12,
            )
        )


def _goal(box, r, level):
    next_one = r.get("next")
    best = r.get("best")
    if next_one:
        ready = bool(level and next_one["level"] <= level)
        need = f"с ур. предмета {next_one['level']}" if not ready else "уровня хватает"
        box.addWidget(
            row(
                txt("Следующий", "caption"),
                (txt(f"{store.tier(next_one)}   ·   {label_for(next_one)}", "", True), 1),
                txt(need, "caption", color=MINT if ready else GOLD),
            )
        )
        if best and best.get("tier") and best["tier"] < next_one.get("tier", 0):
            box.addWidget(
                row(
                    txt("Лучший сейчас", "caption"),
                    (txt(f"{store.tier(best)}   ·   {label_for(best)}", "", True, MINT), 1),
                )
            )
    elif r.get("tier") == 1:
        box.addWidget(txt("Это старший тир обычной серии на этой базе.", "caption", True, MINT))


def _card(source, r, level, open_family, important):
    base = r.get("base") or source
    mod = r.get("mod")
    estimate = r.get("source") == "total"
    named = r.get("source") == "name"
    t = r.get("tier")
    tag = ("≈ " if estimate else "") + f"T{t}" if t else "—"
    card, col = frame("panel", (16, 12, 16, 13), 7)
    title = piece_label(r)
    actions = []
    if important:
        actions.append(txt("Приоритет", "caption", color=GOLD))
    if mod:
        actions.append(btn("Все тиры" if t else "Свойство", lambda: open_family(base, mod), "mini"))
    col.addWidget(row(_rank_badge(tag, estimate or not t), (txt(title, "strong", True), 1), *actions))
    if mod:
        fields = [store.kind(mod), mod.get("affix", "")]
        if named:
            fields.append("по имени")
        elif estimate:
            fields.append("если бонус один")
        elif mod.get("level") and r.get("status") == "matched":
            fields.append(f"с ур. предмета {mod['level']}")
        col.addWidget(txt("   ·   ".join(x for x in fields if x), "caption", True))
    if estimate or r.get("status") == "matched":
        _roll_line(col, r)
    if mod and t:
        _goal(col, r, level)
    elif not estimate and r.get("reason"):
        col.addWidget(txt(r["reason"], "caption", True, GOLD if not mod else MUTED))
    elif not mod:
        col.addWidget(txt("Нет однозначного совпадения для этой базы.", "caption", True, GOLD))
    if not mod and r.get("candidates"):
        names = list(dict.fromkeys(m.get("affix") or m["group"] for m in r["candidates"]))
        col.addWidget(txt("Возможные варианты   ·   " + " / ".join(names[:4]), "caption", True))
    return card


def _search_words(s):
    return " ".join(re.sub(r"[^a-zа-я0-9]+", " ", store.simple(s)).split())


# Expand query words against the original English mod lines. In particular,
# "скорость бега" means Movement Speed, not every effect active while sprinting.
# This vocabulary is only for the library, never for identifying a rolled mod.
_SEARCH_TERMS = {
    word: term
    for term, forms in {
        "life": "жизнь жизни жизнью жизней здоровье здоровья здоровью здоровьем хп hp health",
        "maximum": "максимум максимума максимуму макс",
        "movement": "бег бега бегу передвижение передвижения перемещение перемещения движение движения move",
        "speed": "скорость скорости скоростью",
        "resistance": "сопр сопротивление сопротивления сопротивлению сопротивлениям сопротивлений резист резисты резиста резистов рез res resists",
        "lightning": "молния молнии молнией молнию",
        "fire": "огонь огню огня огнем",
        "cold": "холод холода холоду холодом",
        "chaos": "хаос хаосу хаоса хаосом",
        "mana": "мана маны мане ману",
        "spirit": "дух духа духу",
        "strength": "сила силе силы",
        "dexterity": "ловкость ловкости",
        "intelligence": "интеллект интеллекту интеллекта",
        "armour": "броня брони броне броню armor",
        "evasion": "уклонение уклонения уклонению",
        "energy": "энергетический энергетического энергетическому",
        "shield": "щит щита щиту",
        "attack": "атака атаки атак атакам",
        "damage": "урон урона урону",
        "regeneration": "реген регенерация регенерации",
    }.items()
    for word in forms.split()
}


def _query_words(text):
    return [_SEARCH_TERMS.get(word, word) for word in _search_words(text).split() if word not in {"к", "ко"}]


@lru_cache(maxsize=1)
def _text_index(index, local):
    result = {}
    for m in index.mods:
        full = label_for(m)
        words = _search_words(
            " ".join(
                [
                    m.get("affix", ""),
                    m["id"],
                    m.get("group", ""),
                    full,
                    *m.get("lines", []),
                    *m.get("modTags", []),
                    store.POOLS.get(m["pool"], ""),
                    store.kind(m),
                ]
            )
        )
        result[(m["pool"], m["id"])] = (full, words)
    return result


def mod_key(m):
    return m["pool"], m["id"]


def _choices(base):
    ru = lang.display_base(base)
    return base if base == ru else f"{ru}  /  {base}"


class Library(QWidget):
    def __init__(self, index, localized):
        super().__init__()
        self.index = index
        self.localized = localized
        self.base = ""
        self.showing = []
        self.current_level = 0
        self.target = None
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.timeout.connect(self.filter)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Поиск   ·   здоровье, скорость, Robust…")
        self.search.setAccessibleName("Найти свойство")
        self.base_edit = QLineEdit()
        self.base_edit.setClearButtonEnabled(True)
        self.base_edit.setPlaceholderText("Все базы   ·   введи название")
        self.base_edit.setAccessibleName("Название базы предмета")
        names = []
        aliases = {}
        for b in index.bases:
            shown = _choices(b)
            names.append(shown)
            for label in (shown, b, lang.display_base(b)):
                aliases.setdefault(store.simple(label), set()).add(b)
        self._lookup = {label: next(iter(bases)) for label, bases in aliases.items() if len(bases) == 1}
        self._ambiguous = {label: sorted(bases) for label, bases in aliases.items() if len(bases) > 1}
        complete = QCompleter(sorted(names), self.base_edit)
        complete.setFilterMode(Qt.MatchFlag.MatchContains)
        complete.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.base_edit.setCompleter(complete)
        self.level = QSpinBox()
        self.level.setRange(0, 100)
        self.level.setSpecialValueText("Любой")
        self.level.setFixedWidth(95)
        self.level.setAccessibleName("Уровень предмета")
        modfilters = [("Все группы", ""), ("Префиксы", "Prefix"), ("Суффиксы", "Suffix")]
        modfilters.extend((v, k) for k, v in store.POOLS.items() if any(m["pool"] == k for m in index.mods))
        self.select = combo(modfilters, "", lambda _: self.filter(), 175)
        self.select.setAccessibleName("Группа свойств")
        col.addWidget(row((self.search, 5), (self.base_edit, 4), txt("Ур. вещи", "caption"), self.level))
        self.count = txt("", "caption", True)
        self.back = btn("‹", lambda: self.filter(self.offset - LIMIT), "mini", "Предыдущая страница")
        self.forward = btn("›", lambda: self.filter(self.offset + LIMIT), "mini", "Следующая страница")
        self.offset = 0
        col.addWidget(
            row((self.count, 1), self.back, self.forward, self.select, btn("Сбросить", self.reset, "ghost"))
        )
        self.listing = QListWidget()
        self.listing.setAccessibleName("Список свойств")
        self.listing.setWordWrap(False)
        self.listing.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.detail = QScrollArea()
        self.detail.setWidgetResizable(True)
        self.detail.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        col.addWidget(row((self.listing, 4), (self.detail, 6), gap=13), 1)
        self.listing.currentRowChanged.connect(self.describe)
        self.search.textChanged.connect(lambda *_: self.debounce.start(140))
        self.base_edit.textChanged.connect(lambda *_: self.debounce.start(140))
        self.level.valueChanged.connect(self._level_changed)

    def _level_changed(self, value):
        # The level marks unavailable tiers. It never changes the search results.
        self.current_level = value
        if not self.debounce.isActive() and self.listing.currentRow() >= 0:
            self.describe(self.listing.currentRow())

    def reset(self):
        self.jump("", None, 0)

    def jump(self, base, mod=None, level=0):
        self.search.clear()
        self.select.setCurrentIndex(0)
        translated = lang.display_base(base) if base else ""
        # A jump already has a canonical base. A shared translation loses that identity.
        self.base_edit.setText(base if store.simple(translated) in self._ambiguous else translated)
        self.base_edit.home(False)
        self.level.setValue(level)
        self.target = mod_key(mod) if mod else None
        self.filter()

    def _choose_base(self, name):
        self.base_edit.setText(name)
        self.base_edit.home(False)
        self.filter()

    def filter(self, offset=0):
        self.debounce.stop()
        raw = store.simple(self.base_edit.text())
        self.base = self._lookup.get(raw, "")
        self.base_edit.setToolTip(
            _choices(self.base) if self.base else "База предмета на русском или английском"
        )
        self.current_level = self.level.value()
        group = self.select.currentData()
        words = _query_words(self.search.text())
        if self.base:
            data = self.index.available(self.base, include_special=True)
        else:
            data = [] if raw else self.index.mods
        index = _text_index(self.index, self.localized)
        rows = [
            m
            for m in data
            if (not group or (m["type"] == group if group in ("Prefix", "Suffix") else m["pool"] == group))
            and all(k in index[mod_key(m)][1] for k in words)
        ]
        if self.base:
            rows.sort(key=lambda m: (not bool(m.get("tier")), m.get("group", ""), m["level"], m["id"]))
        found = next((m for m in rows if self.target and mod_key(m) == self.target), None)
        offset = (rows.index(found) // LIMIT) * LIMIT if found else offset
        self.offset = max(0, min(offset, ((max(1, len(rows)) - 1) // LIMIT) * LIMIT))
        shown = rows[self.offset : self.offset + LIMIT]
        self.back.setEnabled(self.offset > 0)
        self.forward.setEnabled(self.offset + LIMIT < len(rows))
        self.showing = shown
        self.target = None
        self.listing.blockSignals(True)
        self.listing.clear()
        for mod in shown:
            full = index[mod_key(mod)][0]
            level = f"ур. {mod['level']}" if mod.get("level") else ""
            text = "  ·  ".join(
                x
                for x in (
                    store.tier(mod) if mod.get("tier") else None,
                    mod.get("affix") or store.kind(mod),
                    level,
                )
                if x
            )
            item = QListWidgetItem(text + "\n" + short(full, 78))
            item.setToolTip(full[:360])
            self.listing.addItem(item)
        self.listing.blockSignals(False)
        if raw in self._ambiguous:
            msg = "Уточни базу по английскому названию."
        elif not self.base and raw:
            msg = "Выбери базу из подсказок или очисти поле."
        else:
            msg = f"Найдено   {fmt(len(rows))}"
            if len(rows) > LIMIT:
                msg += f"   ·   {self.offset + 1}–{self.offset + len(shown)}"
            if not self.base:
                msg += "   ·   для тиров выбери базу"
        self.count.setText(msg)
        if shown:
            self.listing.setCurrentRow(shown.index(found) if found else 0)
        else:
            self.describe(-1)

    def describe(self, i):
        view, box = frame("panel", 15, 10)
        alternatives = self._ambiguous.get(store.simple(self.base_edit.text()))
        if alternatives:
            box.addWidget(txt("У нескольких баз одинаковый перевод", "title", True))
            box.addWidget(txt("Выбери английское название предмета.", "caption", True))
            for name in alternatives:
                box.addWidget(btn(name, lambda b=name: self._choose_base(b), "go", _choices(name)))
        elif not 0 <= i < len(self.showing):
            box.addWidget(txt("Нет подходящих свойств", "title", True))
            box.addWidget(
                txt("Попробуй часть слова на русском или английском либо другую группу.", "caption", True)
            )
        else:
            m = self.showing[i]
            box.addWidget(
                txt(
                    "   ·   ".join(
                        dict.fromkeys([store.kind(m), store.POOLS.get(m["pool"], str(m["pool"]))])
                    ),
                    "eyebrow",
                    True,
                )
            )
            box.addWidget(txt(label_for(m), "title", True))
            if m.get("affix"):
                box.addWidget(txt(m["affix"], "caption", True, GOLD))
            if m.get("bondedLines"):
                box.addWidget(
                    txt(
                        "Дополнительное условие   ·   "
                        + " / ".join(lang.display(s) for s in m["bondedLines"]),
                        "caption",
                        True,
                    )
                )
            family = self.index.family(self.base, m) if self.base else []
            if family and any(x.get("tier") for x in family):
                if self.current_level and m.get("tier") and m.get("level"):
                    threshold = m["level"]
                    if threshold > self.current_level:
                        hint = f"Для {store.tier(m)} нужен уровень предмета от {threshold}."
                        color = GOLD
                    else:
                        hint = f"{store.tier(m)} подходит по уровню   ·   от {threshold}"
                        color = MINT
                    box.addWidget(txt(hint, "caption", True, color))
                else:
                    box.addWidget(txt("Порог зависит от уровня предмета.", "caption", True))
                for alt in family:
                    selected = mod_key(alt) == mod_key(m)
                    locked = self.current_level and alt["level"] > self.current_level
                    info = f"от {alt['level']}" + ("   ↑" if locked else "")
                    box.addWidget(line())
                    box.addWidget(
                        row(
                            txt(
                                store.tier(alt), "gold", color=GOLD if selected else MUTED if locked else MINT
                            ),
                            (
                                txt(
                                    label_for(alt),
                                    "strong" if selected else "",
                                    True,
                                    GOLD if selected else MUTED if locked else TEXT,
                                ),
                                1,
                            ),
                            txt(info, "caption", color=GOLD if selected else MUTED),
                        )
                    )
            elif not self.base:
                box.addWidget(txt("Для точного ряда тиров выбери базу предмета.", "caption", True))
                if m.get("pool") in ("item", "flask", "charm", "jewel"):
                    eligible = mod_source.eligible_bases({"baseVariants": self.index.variants}, m)
                    if eligible:
                        box.addWidget(line())
                        box.addWidget(
                            txt(f"Подходящие базы по тегам   ·   {fmt(len(eligible))}", "strong", True)
                        )
                        preferred = [
                            "Iron Ring",
                            "Lizardscale Boots",
                            "Steel Plate",
                            "Leather Belt",
                            "Gold Ring",
                            "Gargantuan Life Flask",
                        ]
                        examples = list(dict.fromkeys([b for b in preferred if b in eligible] + eligible))[:3]
                        for name in examples:
                            box.addWidget(
                                row(
                                    btn(
                                        short(lang.display_base(name), 31),
                                        lambda b=name, mod=m: self.jump(b, mod, self.current_level),
                                        "go",
                                        name,
                                    ),
                                    None,
                                )
                            )
            else:
                box.addWidget(txt("Обычная шкала тиров для этой записи не подтверждена.", "caption", True))
            if self.current_level and m.get("level") and not family:
                text = "Уровня хватает" if m["level"] <= self.current_level else "Уровень ниже порога"
                box.addWidget(txt(f"{text}   ·   {self.current_level} / {m['level']}", "caption", True))
            if m.get("modTags"):
                box.addWidget(txt("   ·   ".join(m["modTags"]), "small", True))
            box.addWidget(txt(m["id"], "small", True))
        box.addStretch()
        self.detail.setWidget(view)
        self.detail.verticalScrollBar().setValue(0)


def report_card(dialog, key):
    w = dialog.main
    s = w.s
    item = dialog.cards[key]
    report = s.catalog.report(item)
    level = item.get("item_level", 0)
    root, col = frame(gap=9)
    base = report.get("base", "") if report else ""
    title = lang.display_base(base) if base else item["base"]
    header = txt(short(item["name"], 58), "title", True)
    header.setToolTip(item["name"])
    slot = item.get("slot", "") if key == NOW else key
    priorities = s.priorities or (
        list(gear._PRIORITY.get(gear._family(slot), ())) if s.gear_profile == "cyclone" else []
    )
    col.addWidget(
        row(
            (header, 1),
            txt("Ур. предмета   " + (str(level) if level else "—"), "gold"),
            btn("Что бывает на базе", lambda: dialog.library_mode(base, None, level), "go") if base else None,
        )
    )
    if title and title != item["name"]:
        col.addWidget(txt(title, "caption", True))
    if not report:
        col.addWidget(txt("Для сравнения нужны опознанная вещь и локальный справочник.", "", True))
    else:
        col.addWidget(
            txt(
                headline(report),
                "caption",
                True,
                GOLD if report["source"] in ("old", "error") or report["unresolved"] else MINT,
            )
        )
        if report["source"] == "old" and report["estimated"]:
            col.addWidget(
                txt(
                    "≈   Суммы могут включать несколько бонусов. Тир и запас показаны для случая, когда вся сумма дана одним свойством.",
                    "small",
                    True,
                )
            )
        if item.get("corrupted"):
            col.addWidget(
                txt("Предмет осквернён. Пороги описывают другие варианты этой базы.", "caption", True, GOLD)
            )
        ordered = sorted(
            report["rows"],
            key=lambda r: (
                r.get("status") not in ("estimate", "named", "matched"),
                not bool(set(r.get("stat_keys", [])).intersection(priorities)),
            ),
        )
        for r in ordered:
            if not r.get("line") and not r.get("original"):
                continue
            col.addWidget(
                _card(
                    base,
                    r,
                    level,
                    lambda b, m: dialog.library_mode(b, m, level),
                    bool(set(r.get("stat_keys", [])).intersection(priorities)),
                )
            )
        if not ordered:
            col.addWidget(
                txt(
                    "Скопируй предмет в игре через Ctrl+C и нажми F6, чтобы записать строки свойств. Для уникальных эффектов обычного тира может не быть.",
                    "",
                    True,
                )
            )
        if item.get("partial"):
            col.addWidget(
                txt(
                    "Тир описывает свойство. В расчёт замены входят только эффекты, которые удалось посчитать.",
                    "caption",
                    True,
                    GOLD,
                )
            )
    col.addStretch()
    return root


class TierDialog(QDialog):
    def __init__(self, w, key=""):
        super().__init__(w)
        self.main = w
        self.context = w.s.context
        self.job = None
        self.catalog = w.s.catalog
        self.setWindowTitle("Waystone   /   Свойства и тиры")
        self.resize(887, 588)
        self.setMinimumSize(772, 486)
        self.setStyleSheet(CSS)
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(20, 17, 20, 17)
        self.layout_box.setSpacing(11)
        self.items_tab = btn("Мои вещи", self.item_mode, "mode")
        self.search_tab = btn("Справочник", self.browse, "mode")
        self.items_tab.setCheckable(True)
        self.search_tab.setCheckable(True)
        self.layout_box.addWidget(
            row((txt("Свойства и тиры", "heading"), 1), self.items_tab, self.search_tab)
        )
        self.cards = {}
        if not w.s.awaiting_hero:
            if w.s.candidate:
                self.cards[NOW] = w.s.candidate
            self.cards.update(w.s.items)
        self.pages = QStackedWidget()
        self.layout_box.addWidget(self.pages, 1)
        self.empty, body = frame("panel", 22, 12)
        body.addStretch()
        body.addWidget(txt("Локальный справочник", "display", True))
        body.addWidget(
            txt(
                "Один раз загрузи таблицы из Path of Building 2 и словарь Exiled Exchange 2. После этого поиск, диапазоны и расчёт тиров работают без интернета.",
                "body",
                True,
            )
        )
        body.addWidget(
            txt(
                "Waystone запрашивает публичные файлы с GitHub и сверяет их контрольные суммы. Твои предметы, профиль и журнал остаются на компьютере.",
                "caption",
                True,
            )
        )
        self.status = txt(self.catalog.message, "caption", True, GOLD)
        self.download = btn("Загрузить базу", self.start, "primary")
        body.addWidget(self.status)
        body.addWidget(row(self.download, None))
        body.addStretch()
        self.pages.addWidget(self.empty)
        self.footer = txt("", "caption", True)
        self.fix = btn("Загрузить перевод", self.start, "go")
        self.fix.hide()
        self.layout_box.addWidget(row((self.footer, 1), self.fix, btn("Закрыть", self.reject)))
        self.library = None
        self.current = key if key in self.cards else next(iter(self.cards), "")
        self.items_view = None
        self.tick = QTimer(self)
        self.tick.setInterval(150)
        self.tick.timeout.connect(self.update_job)
        self.draw()
        if not key and self.catalog.index and not self.cards:
            self.browse()

    def draw(self):
        self.search_tab.setEnabled(bool(self.catalog.index))
        self.items_tab.setEnabled(bool(self.cards and self.catalog.index))
        if not self.catalog.index:
            self.footer.setText("Сравнение обычных свойств работает и без базы.")
            return
        idx = self.catalog.index
        self.footer.setText(
            f"PoB 2   {idx.version}    ·    {fmt(len(idx.mods))} записей    ·    {fmt(len(idx.bases))} баз    ·    T1 — старший тир"
        )
        self.fix.setVisible(not self.catalog.localized)
        if self.cards and self.items_view is None:
            self.items_view, body = frame(gap=8)
            choices = [
                (("Находка" if k == NOW else j.SLOTS[k]) + "   ·   " + short(card["name"], 52), k)
                for k, card in self.cards.items()
            ]
            self.slots = combo(choices, self.current, self.show_card, 490)
            self.slots.setAccessibleName("Предмет для разбора свойств")
            body.addWidget(row(self.slots, (txt("Пороги зависят от уровня предмета.", "caption", True), 1)))
            self.list_view = QScrollArea()
            self.list_view.setWidgetResizable(True)
            self.list_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            body.addWidget(self.list_view, 1)
            self.pages.addWidget(self.items_view)
        if self.cards:
            self.item_mode()
        else:
            self.browse()

    def item_mode(self):
        if not self.items_view:
            return
        self.items_tab.setChecked(True)
        self.search_tab.setChecked(False)
        self.pages.setCurrentWidget(self.items_view)
        self.show_card(self.current)

    def show_card(self, key):
        if key not in self.cards:
            return
        self.current = key
        self.slots.setCurrentIndex(self.slots.findData(key))
        self.list_view.setWidget(report_card(self, key))
        self.list_view.verticalScrollBar().setValue(0)

    def browse(self):
        self.library_mode("", None, 0)

    def library_mode(self, base, mod, level):
        if not self.catalog.index:
            return
        if self.library is None:
            self.library = Library(self.catalog.index, self.catalog.localized)
            self.pages.addWidget(self.library)
        self.items_tab.setChecked(False)
        self.search_tab.setChecked(True)
        self.pages.setCurrentWidget(self.library)
        self.library.jump(base, mod, level)

    def start(self):
        if self.job is not None:
            return
        queue = SimpleQueue()
        self.job = queue
        self.pages.setCurrentWidget(self.empty)
        self.search_tab.setEnabled(False)
        self.items_tab.setEnabled(False)
        self.download.setEnabled(False)
        self.fix.setEnabled(False)
        self.status.setText("Загружаю таблицы с GitHub…")
        folder = self.main.s.home

        def run():
            def progress(done, total):
                queue.put(
                    ("progress", f"Проверяю таблицы   {done} / {total}" if total else "Проверяю переводы…")
                )

            try:
                install_catalog(folder, progress)
            except (OSError, ValueError, RuntimeError, EOFError) as exc:
                queue.put(("error", str(exc)[:160]))
            else:
                queue.put(("done", ""))

        self.tick.start()
        Thread(target=run, daemon=True).start()

    def update_job(self):
        while self.job is not None:
            try:
                state, text = self.job.get_nowait()
            except Empty:
                break
            if state == "progress":
                self.status.setText(text)
                continue
            self.tick.stop()
            self.job = None
            self.download.setEnabled(True)
            self.fix.setEnabled(True)
            if not self.catalog.reload():
                self.status.setText(text or self.catalog.message or "Не удалось загрузить справочник.")
                self.download.setText("Повторить")
                return
            if self.library:
                self.pages.removeWidget(self.library)
                self.library.deleteLater()
                self.library = None
            self.main.s.refresh()
            self.main.refresh_screen()
            self.draw()
            if state == "error":
                self.footer.setText("База установлена. Русский словарь не загружен. Повтори загрузку.")
            return
