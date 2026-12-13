"""Character inputs and explainable sections for the item screen."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QGridLayout, QLineEdit, QVBoxLayout

import gear
import swap
from design import COLOR, GOLD, MINT, MUTED, TEXT, btn, combo, frame, line, row, txt


def signed(value):
    return swap.number(value).replace("-", "−")


def short(value, limit=128):
    return value if len(value) <= limit else value[: limit - 1] + "…"


class HeroDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.setWindowTitle("Waystone   /   Показатели героя")
        self.resize(770, 560)
        self.context = owner.s.context
        self.fingerprint = owner.s.sheet_signature()
        self.values = dict(owner.s.sheet)
        self.fields = {}
        self.captions = {}
        self.weapon_set = self.values.get("weapon_set", 1)
        body = QVBoxLayout(self)
        body.setContentsMargins(21, 19, 21, 18)
        body.setSpacing(13)
        body.addWidget(
            row(
                txt("Показатели героя", "heading"),
                None,
                txt(short(owner.s.snap["name"] or "Локальный герой", 24), "gold"),
            )
        )
        body.addWidget(
            txt(
                "Сначала запомни надетые вещи через Ctrl+C и F6. Затем перенеси числа из окна героя с этими вещами и без временных усилений. Ненужные поля оставь пустыми.",
                "",
                True,
            )
        )
        panel, group = frame("hero", (15, 14, 15, 14), gap=12)
        selection = combo(
            [(f"Набор {num}", i) for i, num in enumerate(["I", "II", "III"], 1)],
            self.weapon_set,
            self.select_set,
            145,
        )
        selection.setAccessibleName("Активный набор оружия")
        group.addWidget(row(txt("Активный набор оружия", "strong"), None, selection))
        group.addWidget(line())

        def number_field(key, label, placeholder="—"):
            edit = QLineEdit()
            edit.setMaxLength(5)
            edit.setFixedWidth(83)
            edit.setAlignment(Qt.AlignmentFlag.AlignRight)
            edit.setPlaceholderText(placeholder)
            edit.setAccessibleName(label)
            edit.setToolTip(label)
            if key in self.values:
                edit.setText(str(self.values[key]))
            self.fields[key] = edit
            self.captions[key] = label
            return edit

        def side(first, second, third):
            block = QGridLayout()
            block.setHorizontalSpacing(9)
            block.setVerticalSpacing(10)
            block.setColumnStretch(0, 1)
            for index, head in enumerate((first, second, third)):
                label = txt(head, "caption")
                if index:
                    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                block.addWidget(label, 0, index)
            return block

        grids = QGridLayout()
        grids.setHorizontalSpacing(27)
        res = side("Сопротивление", "До лимита", "Предел")
        attrs = side("Показатель", "Сейчас", "Мин. камней")
        for i, k in enumerate(swap.RESISTS, 1):
            label = {"fire": "Огонь", "cold": "Холод", "lightning": "Молния", "chaos": "Хаос"}[k]
            res.addWidget(txt(label, "strong"), i, 0)
            res.addWidget(number_field(k, f"{label} · до ограничения, %"), i, 1)
            res.addWidget(number_field(k + "_cap", f"{label} · максимум, %", "75"), i, 2)
        for i, k in enumerate(swap.ATTRS, 1):
            label = gear._LABEL[k]
            attrs.addWidget(txt(label, "strong"), i, 0)
            attrs.addWidget(number_field(k, label), i, 1)
            attrs.addWidget(number_field(k + "_min", f"{label} · минимум для твоих умений"), i, 2)
        attrs.addWidget(txt("Свободный дух", "strong"), 4, 0)
        attrs.addWidget(number_field("free_spirit", "Свободный дух после резервирования"), 4, 1)
        grids.addLayout(res, 0, 0)
        grids.addLayout(attrs, 0, 1)
        group.addLayout(grids)
        group.addWidget(
            txt(
                "Сопротивления вводи в процентах. Если видишь 75% (82%), укажи 82 и предел 75. Для камней можно указать самое высокое требование по каждой характеристике.",
                "caption",
                True,
            )
        )
        body.addWidget(panel)
        self.hint = txt(
            "После смены экипировки, нового входа, уровня или пассивок проверь значения заново. Пустое поле не считается нулём.",
            "caption",
            True,
            GOLD if owner.s.stale else MUTED,
        )
        self.hint.setMinimumHeight(41)
        body.addWidget(self.hint)
        body.addStretch()
        body.addWidget(
            row(
                btn("Очистить поля", self.clear_fields, "mini"),
                None,
                btn("Отмена", self.reject),
                btn("Сохранить показатели", self.finish, "primary"),
            )
        )

    def select_set(self, value):
        self.weapon_set = value

    def clear_fields(self):
        for field in self.fields.values():
            field.clear()
        self.hint.setText("Сохранение пустой формы отключит расчёт по показателям героя.")

    def finish(self):
        draft = {"weapon_set": self.weapon_set}
        for k, edit in self.fields.items():
            text = edit.text().strip().replace("−", "-").removesuffix("%")
            if not text:
                continue
            lo, hi = swap.LIMITS[k]
            try:
                value = int(text)
                if not lo <= value <= hi:
                    raise ValueError
            except ValueError:
                self.hint.setText(f"{self.captions[k]} — введи целое число от {lo} до {hi}.")
                edit.setFocus()
                return
            draft[k] = value
        for k in (*swap.ATTRS, *swap.RESISTS):
            if (k + "_min" in draft or k + "_cap" in draft) and k not in draft:
                self.hint.setText(f"Добавь текущее значение «{self.captions[k]}» или очисти соседнее поле.")
                self.fields[k].setFocus()
                return
        self.values = swap.valid_sheet(draft)
        self.accept()


def status(window):
    s = window.s
    if s.stale:
        message = "Данные устарели. Для оценки героя обнови значения с текущим снаряжением."
        color = GOLD
    elif s.sheet:
        pieces = [
            gear._LABEL[k]
            + " "
            + (
                f"{min(s.sheet[k], s.sheet.get(k + '_cap', 75))}% ({s.sheet[k]}%)"
                if k in swap.RESISTS
                else str(s.sheet[k])
            )
            for k in (*swap.ATTRS, *swap.RESISTS)
            if k in s.sheet
        ]
        if "free_spirit" in s.sheet:
            pieces.append("Свободный дух " + str(s.sheet["free_spirit"]))
        message = "Набор " + str(s.sheet["weapon_set"]) + "   ·   " + "   ·   ".join(pieces)
        color = MINT
    else:
        message = "Для проверки сопротивлений, духа и требований укажи показатели героя."
        color = MUTED
    return row(
        (txt(message, "caption", True, color), 1),
        btn("Обновить показатели" if s.stale else "Показатели героя", window.edit_sheet, "go"),
    )


def summary(col, result):
    lead = result.get("lead")
    if not lead:
        return
    col.addWidget(txt(lead, "strong", True, COLOR[result["tone"]]))
    if result.get("is_flask"):
        return
    for direction, key, color in (("Плюсы", "gains", MINT), ("Потери", "losses", COLOR["bad"])):
        if result[key]:
            text = result[key].replace(" -", " −")
            affected = len(result["plus_keys" if key == "gains" else "minus_keys"])
            if affected > 3:
                text += f"   ·   ещё {affected - 3}"
            col.addWidget(row(txt(direction, "strong", color=color), (txt(text, "", True), 1)))
    for risk in result["effect"]["risks"]:
        if risk != lead:
            col.addWidget(txt(risk, "", True, COLOR["bad"]))
    for threshold in result.get("thresholds", []):
        if threshold != lead:
            col.addWidget(txt(threshold, "caption", True, GOLD))
    if result["weapon_change"]:
        col.addWidget(txt("   ·   ".join(result["weapon_change"]), "caption", True))
    for entry in result["effect"]["rows"]:
        if entry["key"] in swap.RESISTS and entry["tone"] == "bad":
            col.addWidget(
                txt(
                    f"{entry['label']}   {entry['before']} → {entry['after']}   ·   Входящий урон {swap.RESIST_LABEL[entry['key']]} {signed(result['effect']['damage_pct'][entry['key']])}% при прочих равных.",
                    "",
                    True,
                    COLOR["bad"],
                )
            )
    for entry in result["conditional"]:
        col.addWidget(
            txt(f"{entry['label']}   {signed(entry['delta'])}   ·   {entry['math']}", "caption", True, GOLD)
        )
    if result["conditional"]:
        col.addWidget(
            txt("При стандартных бонусах характеристик, до множителей и особых эффектов.", "small", True)
        )
    if result["incomplete"] and result["verdict"] != "Часть свойств не учтена":
        col.addWidget(txt("Часть свойств не учтена. Список ниже.", "caption", True, GOLD))
    col.addWidget(line())


def details(window, result, lay):
    effect = result.get("effect")
    if not effect:
        return
    s = window.s
    block, col = frame("panel", (17, 14, 17, 14), 9)
    col.addWidget(
        row(txt("Влияние на героя", "display"), None, btn("Как считаем", window.explain_math, "ghost"))
    )
    for entry in effect["rows"]:
        color = COLOR[entry["tone"]]
        col.addWidget(
            row(
                (txt(entry["label"], "strong", True), 3),
                (txt(entry["before"] + "  →  " + entry["after"], "strong", True, color), 4),
                (txt(entry["detail"], "caption", True), 8),
            )
        )
    for note in effect["notes"]:
        col.addWidget(txt(note, "caption", True))
    if not effect["rows"] and not effect["notes"]:
        col.addWidget(
            txt("Введённые показатели не изменятся по прямым свойствам этой пары.", "caption", True)
        )
    known = result["totals"]
    if known["rows"]:
        col.addWidget(line())
        col.addWidget(
            txt(
                f"Сумма бонусов на сохранённых вещах   ·   {known['count']} шт.   ·   набор {known['set']}",
                "strong",
                True,
            )
        )
        col.addWidget(
            txt(
                "Показаны изменившиеся прямые свойства. Незаписанные слоты, умения, дерево, штрафы и временные эффекты не входят в сумму.",
                "caption",
                True,
            )
        )
        for label, old, new, diff in known["rows"]:
            col.addWidget(
                row(
                    (txt(label, "", True), 5),
                    (txt(old + "  →  " + new, "", True), 4),
                    txt(diff, "strong", color=MINT if diff.startswith("+") else COLOR["bad"]),
                )
            )
    if result["priority_names"]:
        col.addWidget(line())
        col.addWidget(
            txt("Приоритеты   ·   " + "   /   ".join(result["priority_names"]), "caption", True, GOLD)
        )
    if result["incomplete"]:
        col.addWidget(txt("Что осталось проверить", "strong", True, GOLD))
        for source, entry in (("Надето", s.items.get(s.slot, {})), ("Находка", s.candidate)):
            raw = result["unparsed"][source]
            if raw:
                for skipped in raw:
                    col.addWidget(txt(f"{source}   ·   " + skipped, "caption", True))
            elif entry.get("partial") or entry.get("unknown_count"):
                col.addWidget(
                    txt(
                        source
                        + "   ·   Остались непрочитанные свойства. Скопируй предмет повторно и сверь текст в игре.",
                        "caption",
                        True,
                    )
                )
    lay.addWidget(block)
    personal = result.get("personal")
    if personal:
        box, b = frame("panel", (17, 14, 17, 14), 8)
        b.addWidget(row(txt("Твой выбор", "display"), None, txt("ЛОКАЛЬНАЯ МОДЕЛЬ", "eyebrow")))
        b.addWidget(txt(personal["status"], "", True, GOLD if personal["direction"] else TEXT))
        if personal["factors"]:
            factors = [
                ("за  " if sign > 0 else "против  ") + gear._LABEL[key] for key, sign in personal["factors"]
            ]
            b.addWidget(txt("Влияние на прогноз   ·   " + "   /   ".join(factors), "caption", True, MINT))
        b.addWidget(
            txt(
                "Учитываются только твои отметки для героя, гайда и типа слота. Они не меняют экипировку или расчёт.",
                "caption",
                True,
            )
        )
        vote = personal["vote"]
        actions: list = [
            btn(("✓  " if vote is True else "") + "Взял бы", lambda: window.rate(True), "go"),
            btn(("✓  " if vote is False else "") + "Оставил бы", lambda: window.rate(False), "go"),
        ]
        if vote is not None:
            actions.append(btn("Убрать голос", lambda: window.rate(None), "mini"))
        if s.history:
            actions.extend([None, btn("Очистить историю", window.clear_feedback, "ghost")])
        b.addWidget(row(*actions))
        lay.addWidget(box)
