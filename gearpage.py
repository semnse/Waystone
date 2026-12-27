"""Equipment view. All actions go through the existing, explicit window commands."""

import re

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QGridLayout, QSizePolicy, QWidget

import fitting
import gear
import impact_view
import journey as j
import pob_sync
import tier_view
from design import (
    BG,
    COLOR,
    GOLD,
    LINE,
    MINT,
    MUTED,
    TEXT,
    btn,
    combo,
    frame,
    line,
    row,
    txt,
)


def _number(value):
    return float(str(value).split()[0].replace("−", "-").replace(",", ".").rstrip("%"))


def _wrap(text):
    """Soft breaks for long words in imported names. Do not modify the stored item."""
    return re.sub(r"(\S{10})(?=\S{3})", r"\1" + "\u200b", text)


class _Change(QWidget):
    """Signed difference with a separate scale for each pair. No cross-stat score."""

    def __init__(self, cells, color):
        super().__init__()
        name, old, new, diff = cells
        self.setFixedHeight(20)
        self.setMinimumWidth(75)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(f"{name}. {old} → {new}. Разница {diff}")
        self.color = color
        try:
            a, b = _number(old), _number(new)
        except (ValueError, IndexError):
            self.fraction = None
        else:
            extent = max(a, b, 0) - min(a, b, 0)
            self.fraction = (b - a) / extent if extent else 0
            self.setToolTip(
                "Влево — уменьшение, вправо — рост. Масштаб каждой строки зависит от двух значений и нуля."
            )

    def paintEvent(self, event):
        if self.fraction is None:
            return
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            center = self.width() / 2
            y = self.height() / 2
            painter.setBrush(QColor(LINE))
            painter.drawRoundedRect(QRectF(0, y - 2, self.width(), 4), 2, 2)
            if self.fraction:
                length = max(2, abs(self.fraction) * center)
                x = center - length if self.fraction < 0 else center
                painter.setBrush(QColor(self.color))
                painter.drawRoundedRect(QRectF(x, y - 3, length, 6), 2, 2)
            painter.fillRect(QRectF(center - 0.75, y - 6, 1.5, 12), QColor(MUTED))
        finally:
            painter.end()


def _key(label):
    w = txt(label)
    w.setAlignment(Qt.AlignmentFlag.AlignCenter)
    w.setStyleSheet(
        f"background:{BG};color:{TEXT};border:1px solid {LINE};border-bottom-width:3px;"
        "border-radius:5px;padding:4px 11px;font-size:14px;font-weight:600;"
    )
    return w


def _first_steps(window):
    inspect, save, *_ = window.hot
    ready = window.s.data.get("keys", True) and not (window.keys and window.keys.busy)
    card, col = frame("hero", (19, 16, 19, 15), 12)
    steps, content = frame(horiz=True, gap=22)
    for n, (heading, action, shortcut) in enumerate(
        (
            ("Добавь надетые вещи", "Целиком через «Мой комплект» или по одной вручную.", save),
            ("Сравни находку", "Наведи курсор на новый предмет в инвентаре.", inspect),
        ),
        1,
    ):
        if n == 2:
            sep = line()
            sep.setFixedWidth(1)
            sep.setMaximumHeight(16777215)
            content.addWidget(sep)
        step, body = frame(gap=6)
        body.addWidget(row(txt(f"0{n}", "gold"), (txt(heading, "title", True), 1)))
        body.addWidget(txt(action, "", True))
        body.addStretch()
        if ready and n == 2 and window.quick_f5:
            body.addWidget(row(_key(inspect), (txt("Сравнить в игре", "strong", True, MINT), 1)))
        elif ready:
            body.addWidget(row(_key("Ctrl+C"), txt("→", "strong", color=MUTED), _key(shortcut), None))
        else:
            body.addWidget(
                row(
                    _key("Ctrl+C"),
                    (
                        txt(
                            "Запомни через «Сравнить из буфера»."
                            if n == 1
                            else "Выбери «Сравнить из буфера».",
                            "caption",
                            True,
                        ),
                        1,
                    ),
                )
            )
        content.addWidget(step, 1)
    col.addWidget(steps)
    col.addWidget(line())
    if ready:
        col.addWidget(
            txt(
                (
                    f"{inspect} отправит Ctrl+C в игре. Для двух разных колец повтори Ctrl+C и F6 на каждом."
                    if window.quick_f5
                    else f"Для одной вещи нажимай сочетания по очереди. Для второго кольца добавь Shift к {save} или {inspect}."
                ),
                "",
                True,
            )
        )
    else:
        col.addWidget(
            txt(
                "Горячие клавиши выключены или заняты. Слот для второго кольца можно выбрать вручную.",
                "strong",
                True,
                GOLD,
            )
        )
    col.addWidget(
        txt(
            "Буфер читается один раз по твоей команде. Вещи в игре меняешь ты, здесь сохраняются только отметки.",
            "caption",
            True,
        )
    )
    return card


def _loot(s):
    card, col = frame("panel", (18, 15, 18, 15), 9)
    col.addWidget(txt("ЧТО ПОДОБРАТЬ", "eyebrow"))
    for title, advice in j.loot(s):
        col.addWidget(row((txt(_wrap(title), "strong", True, MINT), 3), (txt(_wrap(advice), "", True), 10)))
    return card


def _item_header(label, item):
    box, col = frame(gap=3)
    col.addWidget(txt(label, "eyebrow"))
    name = txt(_wrap(item["name"]) if item else "Пустой слот", "strong", True, TEXT if item else MUTED)
    if item and item["base"] != item["name"]:
        name.setToolTip(item["base"])
    col.addWidget(name)
    return box


def _table(old, item, rows, buffers=()):
    table = QWidget()
    grid = QGridLayout(table)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(16)
    grid.setVerticalSpacing(9)
    for i, stretch in enumerate((27, 20, 20, 22, 11) if old else (60, 40)):
        grid.setColumnStretch(i, stretch)
    if old:
        grid.addWidget(txt("СВОЙСТВО", "eyebrow"), 0, 0, Qt.AlignmentFlag.AlignBottom)
        grid.addWidget(_item_header("НАДЕТО", old), 0, 1)
        grid.addWidget(_item_header("НАХОДКА", item), 0, 2)
        grid.addWidget(
            txt("ИЗМЕНЕНИЕ", "eyebrow"),
            0,
            3,
            1,
            2,
            Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight,
        )
    else:
        grid.addWidget(_item_header("НАХОДКА", item), 0, 0)
        grid.addWidget(
            txt("ЗНАЧЕНИЕ", "eyebrow"), 0, 1, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight
        )
    grid.addWidget(line(), 1, 0, 1, 5 if old else 2)
    for i, cells in enumerate(rows, 2):
        name, before, after, delta = cells
        change = delta.startswith(("+", "-", "−"))
        color = MINT if delta.startswith("+") else COLOR["bad"] if change else MUTED
        if name.startswith("Длительность") or name in buffers:
            color = GOLD if change else MUTED
        primary = i == 2 and change
        grid.addWidget(
            txt(name, "strong" if primary else "", True, TEXT if change or not old else MUTED), i, 0
        )
        if old:
            grid.addWidget(txt(before, "", False, MUTED), i, 1)
            grid.addWidget(txt(after, "strong" if change else "", False, TEXT if change else MUTED), i, 2)
            grid.addWidget(_Change(cells, color), i, 3)
            delta = delta.replace("-", "−")
            grid.addWidget(
                txt(delta, "strong" if change else "", False, color), i, 4, Qt.AlignmentFlag.AlignRight
            )
        else:
            grid.addWidget(txt(after, "strong"), i, 1, Qt.AlignmentFlag.AlignRight)
    return table


def _comparison(window):
    s = window.s
    slot, item = s.slot, s.candidate
    old = s.items.get(slot)
    result = s.comparison()

    def slot_label(key):
        if key.startswith("Flask"):
            kind = s.items.get(key, {}).get("kind")
            if kind in ("life_flask", "mana_flask"):
                group = "Жизнь" if kind == "life_flask" else "Мана"
                return group + "   ·   " + ("I" if key == "Flask1" else "II")
        return j.SLOTS[key]

    choices = [(slot_label(key), key) for key in j.slots_for(item)]
    card, col = frame("hero", (18, 15, 18, 15), 11)
    verdict = result["verdict"]
    if not old and verdict == "Нет надетой вещи":
        verdict = "В слоте пока нет отметки"
    decision = result.get("decision")
    pending = window.calculator.pending and not (
        result.get("model")
        or result.get("equip_error")
        or slot.startswith(("Flask", "Charm"))
        or not old
        or decision
        and decision["action"] == "block"
    )
    plan = None if pending else impact_view.loot_header(window, result)
    title = (
        impact_view.loot_title(plan, decision, "display", pending)
        if decision
        else txt(verdict, "display", True, COLOR[result["tone"]])
    )
    choose = combo(choices, slot, window.change_slot, 158)
    choose.setAccessibleName("Слот сравнения")
    actions = []
    if not result.get("equip_error") and not s.awaiting_hero:
        actions.append(
            window.equip_button(
                "Запомнить как надетую", "go" if result["tone"] in {"warn", "bad"} else "primary"
            )
        )
    col.addWidget(row((title, 1), choose, *actions))
    if decision:
        if info := impact_view.loot_line(window, result, plan):
            search = impact_view.trade_button(window, result, plan)
            price = None
            if plan and plan.kind in ("market", "asking", "unpriced"):
                price = btn(
                    "Ввести цены",
                    lambda: window.drops.price_current(result),
                    "go",
                    "По выборке объявлений в одной валюте",
                )
            col.addWidget(row((info, 1), search, price) if price or search else info)
        if check := impact_view.gear_verdict(plan, decision):
            col.addWidget(check)
        why = decision["why"]
        if decision["source"] == "Неполные данные" and result.get("gaps"):
            why = result.get("gains") or "Часть свойств не учтена"
        if not old and not result.get("equip_error"):
            why = window.baseline_hint("Запомнить как надетую")
        col.addWidget(row((txt(why, "strong", True), 1), txt(decision["source"], "gold")))
        if gaps := result.get("gaps"):
            for side, codes in gaps.items():
                worn = side == "worn"
                label = "Надето · " + slot_label(slot) if worn else "Находка"
                reasons = ", ".join(gear.GAP_TEXT[k] for k in codes)
                action = "Уточнить надетую вещь" if worn else "Уточнить находку"
                target = old if worn else item
                tip = f"Скопируй «{target['name']}» через Ctrl+C и нажми здесь. Слот останется прежним."
                message = label + " · " + _wrap(target["name"]) + " — " + reasons
                control = btn(action, lambda side=side: window.refine_item(result, side), "mini", tip)
                col.addWidget(row((txt(message, "caption", True, GOLD), 1), control))
            col.addWidget(
                txt("Скопируй нужную вещь в игре через Ctrl+C, затем нажми «Уточнить».", "small", True)
            )
        if result.get("alternative_risk"):
            col.addWidget(txt(result["alternative_risk"], "caption", True, GOLD))
        if result.get("model"):
            impact_view.model_grid(s, col, result)
        elif window.calculator.status and not slot.startswith(("Flask", "Charm")):
            col.addWidget(txt(window.calculator.explanation(), "caption", True, GOLD))
        if result.get("guide_line"):
            col.addWidget(txt(result["guide_line"], "caption", True))
        if decision["detail"]:
            col.addWidget(txt(decision["detail"], "caption", True))
        if decision["damage"] and decision["why"] != decision["damage"]:
            col.addWidget(txt(decision["damage"], "caption", True))
        if votes := impact_view.choice_line(window, result):
            col.addWidget(votes)
    rows = result["rows"]
    impact_view.summary(col, result)
    affixes = tier_view.compare_row(window, result)
    if affixes:
        col.addWidget(affixes)
    if slot in ("Ring1", "Ring2"):
        alternative = "Ring2" if slot == "Ring1" else "Ring1"
        if alternative in s.items:
            other = s.comparison(alternative)
            if other:
                hint = other.get("decision", {}).get("title", other["verdict"])
                if other.get("effect", {}).get("risks"):
                    hint += "   ·   " + other["effect"]["risks"][0]
                elif other.get("losses") or other.get("gains"):
                    hint += "   ·   " + (other.get("losses") or other["gains"])
                col.addWidget(
                    row(
                        txt(j.SLOTS[alternative], "gold"),
                        (
                            txt(
                                "Вместо «" + _wrap(s.items[alternative]["name"]) + "»   ·   " + hint,
                                "caption",
                                True,
                                COLOR[other["tone"]],
                            ),
                            1,
                        ),
                        btn("Сравнить", lambda: window.change_slot(alternative), "mini"),
                    )
                )
    # Numeric gains and losses are already in the table. All other guidance stays visible.
    detailed = result.get("effect", {})
    reasons = [
        r
        for r in result["reasons"]
        if r != result.get("lead")
        and r != (decision or {}).get("why")
        and r not in detailed.get("risks", [])
        and not (rows and r.startswith(("Получишь ", "Потери ")))
    ]
    notes = []
    for reason in reasons:
        if reason.startswith(("Урон/с рассчитан", "Требуется ")):
            notes.append(reason)
        else:
            col.addWidget(txt(reason, "", True))
    if rows:
        col.addWidget(_table(old, item, rows, impact_view.reserve_labels(result)))
    else:
        col.addWidget(row((_item_header("НАДЕТО", old), 1), (_item_header("НАХОДКА", item), 1)))
    col.addWidget(line())
    if item["level"] and not any("Нужен уровень" in r for r in result["reasons"]):
        notes.insert(0, f"Нужен уровень {item['level']}.")
    if notes:
        col.addWidget(txt("  ".join(notes), "caption", True))
    if not detailed and not result.get("is_flask"):
        col.addWidget(txt("Сверь условия и особые эффекты предмета в игре.", "caption", True))
    for skipped in result.get("unparsed", {}).get("Находка", []) if not detailed else []:
        col.addWidget(txt("Не учтено   ·   " + _wrap(skipped), "caption", True, GOLD))
    return card


def _summary(item):
    labels = (
        ("pdps", " физ. урона/с"),
        ("move_speed", "% скорости бега"),
        ("life", " здоровья"),
        ("fire", "% сопр. огню"),
        ("cold", "% сопр. холоду"),
        ("lightning", "% сопр. молнии"),
        ("spirit", " духа"),
        ("armour", " брони"),
        ("evasion", " уклонения"),
    )
    stats = item["stats"]
    parts = [f"{stats[k]:g}".replace(".", ",") + label for k, label in labels if k in stats]
    return "   ·   ".join(parts[:4]) or item["base"]


def _inventory(window, lay):
    s = window.s
    if s.candidate and not s.items and not s.undo:
        # The comparison already explains how to fill this empty slot.
        return
    heading = txt(
        f"Надето по твоим отметкам   ·   {len(s.items)}" if s.items else "В профиле пока нет вещей",
        "display",
        True,
    )
    if s.undo:
        lay.addWidget(row((heading, 1), btn("Отменить изменение", window.undo_gear, "mini")))
    else:
        lay.addWidget(heading)
    if not s.items:
        lay.addWidget(
            txt(
                "Для ручной отметки вставь текст надетого предмета и выбери «Запомнить как надетую».",
                "caption",
                True,
            )
        )
        return
    card, col = frame("panel", (17, 12, 17, 12), 10)
    for n, (key, item) in enumerate(s.items.items()):
        if n:
            col.addWidget(line())
        details, stack = frame(gap=3)
        stack.addWidget(txt(_wrap(item["name"]), "strong", True))
        summary = _summary(item)
        if summary != item["name"]:
            stack.addWidget(txt(_wrap(summary), "caption", True))
        remove = btn("Убрать из профиля", lambda k=key: window.remove_item(k), "mini")
        col.addWidget(
            row(
                (txt(j.SLOTS[key], "gold", True), 2),
                (details, 9),
                btn("Свойства", lambda k=key: window.open_tiers(k), "go"),
                remove,
            )
        )
    lay.addWidget(card)


def _examples(s, lay):
    if not s.planned:
        return
    lay.addWidget(txt("Примеры из гайда", "display"))
    lay.addWidget(
        txt("Во время прокачки сверяй свойства и требования. База предмета служит примером.", "caption", True)
    )
    card, col = frame("panel", (17, 13, 17, 13), 11)
    for n, item in enumerate(s.planned):
        if n:
            col.addWidget(line())
        slot = item["slot"]
        if slot == "Flask1" and item["slot_x"] == 1:
            slot = "Flask2"
        label = j.SLOTS.get(slot, slot)
        bound = f"   ·   с ур. {item['start']}" if item["has_interval"] and item["start"] > 1 else ""
        details, stack = frame(gap=4)
        stack.addWidget(txt(_wrap(item["name"]) + bound, "strong", True, TEXT if item["active"] else MUTED))
        if item["stats"]:
            stack.addWidget(txt(_wrap("   ·   ".join(item["stats"])), "", True))
        if not s.priorities and (hint := j.priorities(s.gear_profile, slot, authored=s.profile == "cyclone")):
            stack.addWidget(txt(hint, "caption", True))
        col.addWidget(row((txt(label, "gold", True), 2), (details, 10)))
    lay.addWidget(card)


def _fit_controls(window, lay):
    s = window.s
    model = s.build_model
    if model:
        options = [(impact_view.short(name, 19), k) for k, name in model["skills"].items()]
        skill = combo(options, model["main"], lambda k: window.change_fit(group=k), 184)
        skill.setAccessibleName("Умение PoB2")
        goal = combo(
            [("Урон умения", "damage"), ("Выживаемость", "defence")],
            s.fit_goal,
            lambda value: window.change_fit(goal=value),
            159,
        )
        goal.setAccessibleName("Приоритет примерки")
        lay.addWidget(
            row((txt(window.calculator.status or "Умение для расчёта", "caption", True), 1), skill, goal)
        )
        if (
            window.calculator.owner is model
            and not s.candidate
            and s.model_changes() is not None
            and (note := fitting.mana_note(window.calculator.baseline))
        ):
            lay.addWidget(txt(note, "caption", True, GOLD))
    else:
        options = [(impact_view.short(v["name"], 21), v["name"]) for v in s.skills if v["active"]]
        label = "По карточкам · для урона навыка загрузи свой билд PoB2 через «Мой комплект»."
        controls = []
        if options:
            if not s.focus_skill:
                options.insert(0, ("Умение из гайда", ""))
            skill = combo(options, s.focus_skill, lambda name: window.change_fit(focus=name), 192)
            skill.setAccessibleName("Основное умение из гайда")
            controls.append(skill)
        lay.addWidget(row((txt(label, "caption", True), 1), *controls))


def equipment(self, lay):
    """Build the complete equipment page using only the current session snapshot."""
    s = self.s
    lay.addWidget(
        row(
            (txt("Сравнение вещей", "heading", True), 1),
            btn("Свойства и тиры", self.open_tiers, "go"),
            btn("Вставить текст", self.manual_text),
            btn("Сравнить из буфера", lambda: self.clip("inspect"), "" if s.candidate else "primary"),
        )
    )
    if s.candidate and not s.awaiting_hero:
        lay.addWidget(_comparison(self))
    if not s.awaiting_hero:
        kit = self.kit
        if kit.active:
            lay.addWidget(
                row(
                    (
                        txt(
                            "Сбор включён   ·   Перейди в игру и копируй надетые вещи через Ctrl+C.",
                            "",
                            True,
                            MINT,
                        ),
                        1,
                    ),
                    btn(f"Проверить   ·   {len(kit.items)}", self.open_kit, "primary"),
                    btn("Отмена", kit.cancel, "mini"),
                )
            )
        elif kit.items:
            lay.addWidget(
                row(
                    (txt("Вещи готовы к проверке. Профиль ещё не изменён.", "", True, MINT), 1),
                    btn(f"Проверить   ·   {len(kit.items)}", self.open_kit, "primary"),
                    btn("Сбросить", kit.cancel, "mini"),
                )
            )
        elif self.gear_link.path:
            new = self.gear_link.pending is not None
            lay.addWidget(
                row(
                    (
                        txt(
                            "В файле героя новые вещи. Проверь изменения."
                            if new
                            else "Проверяю обновления выбранного JSON героя.",
                            "caption",
                            True,
                            MINT,
                        ),
                        1,
                    ),
                    btn("Отключить", self.unlink_kit, "mini"),
                    btn("Проверить" if new else "Мой комплект", self.open_kit, "primary" if new else "go"),
                )
            )
        elif s.player.get(pob_sync.KEY):
            link = s.player[pob_sync.KEY]
            status = s.sync_notice or self.build_watcher.status or "Автозагрузка билда включена"
            controls = []
            if s.build_model and isinstance(link, dict) and not link.get("path"):
                controls.append(btn("Подключить снимки PoB2", self.link_build, "go"))
            lay.addWidget(
                row(
                    (txt(status, "caption", True, GOLD if s.sync_notice else MINT), 1),
                    *controls,
                    btn("Отключить", self.forget_build, "mini"),
                    btn("Мой комплект", self.open_kit, "go"),
                )
            )
        else:
            lay.addWidget(
                row(
                    (txt("Из игры без F6 или целиком из экспорта героя", "caption", True), 1),
                    btn("Мой комплект", self.open_kit, "go" if s.items else "primary"),
                )
            )
        _fit_controls(self, lay)
        lay.addWidget(impact_view.status(self))
    if s.stage and not s.awaiting_hero:
        lay.addWidget(
            row(
                (txt(s.gear_summary, "caption", True, MINT if s.priorities else MUTED), 1),
                btn("Приоритеты вещей", self.edit_priorities, "go"),
            )
        )
    if self.notice_text:
        lay.addWidget(txt(_wrap(self.notice_text), "strong", True, COLOR[self.notice_tone]))
    if not s.awaiting_hero and s.history and not s.candidate:
        lay.addWidget(
            row(
                (
                    txt(
                        f"Сохранено сравнений для этого героя и гайда   ·   {len(s.history)}", "caption", True
                    ),
                    1,
                ),
                btn("Очистить историю", self.clear_feedback, "ghost"),
            )
        )
    if s.awaiting_hero:
        card, body = frame("hero", 17, 8)
        if s.candidate:
            body.addWidget(txt("СКОПИРОВАНО", "eyebrow"))
            body.addWidget(txt(_wrap(s.candidate["name"]), "display", True))
            body.addWidget(
                txt(
                    "Вещь пока не сохранена. Нажми «Это я» для сравнения. При выборе другого героя скопируй вещь заново.",
                    "",
                    True,
                )
            )
        else:
            body.addWidget(txt("Выбери героя перед сравнением", "display", True))
            body.addWidget(
                txt("У каждого героя свой набор вещей. После подтверждения откроются его слоты.", "", True)
            )
        lay.addWidget(card)
        return
    if s.candidate:
        impact_view.details(self, s.comparison(), lay)
    else:
        lay.addWidget(_first_steps(self))
        lay.addWidget(_loot(s))
    _inventory(self, lay)
    _examples(s, lay)
