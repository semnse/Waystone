"""Character inputs and explainable sections for the item screen."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QGridLayout, QLineEdit, QVBoxLayout

import auto_learning
import fitting
import gear
import journey as j
import local_choice
import loot
import loot_market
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


def loot_header(window, result):
    """The HUD and the full view always consult the same item and price snapshot."""
    s = window.s
    item = s.candidate
    if not result.get("decision") or s.awaiting_hero:
        return None
    if s.slot not in s.items and item["rarity"] != "unique" and not window.prices.league:
        return None
    alternative = False
    if s.slot in fitting.RINGS and fitting.other_ring(s.slot) in s.items:
        other = s.comparison(fitting.other_ring(s.slot))
        alternative = bool(other and other["decision"]["action"] == "take")
    offer = loot.plan(
        item,
        result,
        quote=window.prices.lookup(item),
        worn=loot.matches_worn(item, s.items),
        alternative=alternative,
    )
    priced = window.drops.priced
    if offer.kind == "market" and priced and priced.item is item:
        manual = priced.plan(s.items, window.prices.league)
        if manual.kind == "sell":
            return loot.Plan("asking", manual.title, manual.reason)
    if (
        offer.kind == "market"
        and window.prices.pending == (window.prices.league, loot_market.category(item))
        and s.data.get("loot_prices", True)
    ):
        return loot.Plan("loading", "Ищу цену…", "Проверяю свежие объявления")
    return offer


def loot_title(plan, decision, role, waiting):
    if waiting:
        return txt("Считаю замену…", role, True, GOLD)
    label = plan.title if plan else decision["title"]
    colors = {"market": GOLD, "sell": MINT, "asking": MINT, "loading": GOLD}
    color = colors.get(plan.kind if plan else "", COLOR[decision["tone"]])
    return txt(label, role, True, color)


def gear_verdict(plan, decision):
    if not plan or plan.title == decision["title"] or plan.kind in ("worn", "identify"):
        return None
    return row(
        txt("Примерка", "small", color=MUTED),
        (txt(decision["title"], "caption", True, COLOR[decision["tone"]]), 1),
        gap=8,
    )


def loot_line(window, result, plan, compact=False):
    if not plan or plan.kind in ("equip", "identify"):
        return None
    reason = plan.reason
    if plan.kind in ("market", "sell"):
        prices = window.prices
        league = prices.league
        if not league:
            reason = "Для поиска нужна торговая лига из снимка PoB2"
        elif plan.kind == "sell":
            reason += " · " + league
            if not compact:
                reason += (
                    ". Ориентир по объявлениям этого предмета. Значения отдельных свойств могут отличаться."
                )
        elif not compact:
            reason += " · Нет подтверждённой цены · " + league
    # Keep the gear conclusion visible even when the next action is to sell.
    return txt(reason, "small" if compact else "caption", True, MUTED)


def trade_button(window, result, plan):
    if not plan or plan.kind not in ("market", "sell", "loading", "asking") or not window.prices.league:
        return None
    search = btn(
        "Аналоги",
        lambda: window.open_trade(result),
        "mini",
        "Близкие свойства за сутки · " + window.prices.league,
    )
    if window.s.candidate["rarity"] == "unique":
        return search
    wider = btn(
        "Шире",
        lambda: window.open_trade(result, wide=True),
        "mini",
        "Если аналогов мало · от 75% значений и меньше обязательных свойств",
    )
    return row(search, wider, gap=5)


def choice_line(window, result, compact=False):
    """Один набор действий. На панели по умолчанию достаточно подтверждения замены."""
    info = result.get("personal") or {}
    decision = result.get("decision")
    if not decision or window.s.slot not in window.s.items or window.s.slot.startswith(("Flask", "Charm")):
        return None
    vote = info.get("vote")
    usable = result["usable"]
    progress = f"{usable}/{local_choice.MIN_PAIRS}" if usable < local_choice.MIN_PAIRS else str(usable)
    reason = auto_learning.exclusion(result)
    parts = [decision["source"]] if compact and (not reason or result.get("model")) else []
    parts.append(
        f"Пар для прогноза — {progress}" if compact else f"Подходящих пар для этого слота — {progress}"
    )
    notes = []
    if result.get("previous_choice") and not decision.get("recorded"):
        notes.append(result["previous_choice"])
    if reason:
        notes.append("Без прогноза и автообучения — " + reason + ".")
    elif vote is None:
        if not info["direction"] and usable >= local_choice.MIN_PAIRS:
            notes.append(info["reason"])
        if pause := window.s.learning_pause(result):
            notes.append(pause)
        elif not info["direction"] and usable < local_choice.MIN_PAIRS:
            notes.append("Учусь на заменах с плюсами и потерями")
    elif not window.s.auto_learn:
        notes.append("Автообучение выключено")
    status = "\n".join(["   ·   ".join(parts), *notes])
    hint = txt(status, "small" if compact else "caption", True, MINT if decision.get("recorded") else MUTED)
    hint.setToolTip(info.get("status", status))
    if not info or compact and window.s.auto_learn:
        return hint
    controls = []
    for value, label in ((True, "Взял бы"), (False, "Оставил бы")):
        picked = vote is value
        b = btn(
            label,
            lambda pick=None if picked else value: window.rate(pick, result),
            "hudAction" if picked and compact else "gamePanel" if picked else "mini",
            "Нажми ещё раз, чтобы убрать пример." if picked else "Сохранить выбор без смены экипировки.",
        )
        b.setCheckable(True)
        b.setChecked(picked)
        b.setAccessibleName(label)
        controls.append(b)
    return row((hint, 1), *controls, gap=5 if compact else 9)


def measured_labels(result):
    """A resistance and its maximum share a single effect on the character."""
    return {
        gear._LABEL[k] for key in result.get("effect", {}).get("resistances", {}) for k in (key, "max_" + key)
    }


def reserve_labels(result):
    return {gear._LABEL[key] for key in result.get("reserve", [])}


def gear_percentages(result):
    """Summarise changes against known gear, never a percentage score for the character."""
    parts = []
    for key, percent in result.get("totals", {}).get("relative", {}).items():
        if round(percent, 1):
            value = f"{percent:+.1f}".removesuffix(".0").replace(".", ",").replace("-", "−")
            parts.append(f"{gear._LABEL[key].lower()} {value}%")
    return "Бонусы вещей · " + " · ".join(parts) if parts else ""


def model_grid(s, col, result):
    model = result["model"]
    base = model["before"]
    targets = [(s.slot, model)]
    if s.slot in fitting.RINGS:
        other = fitting.other_ring(s.slot)
        second = (s.comparison(other) or {}).get("model")
        if second:
            targets = sorted([*targets, (other, second)])
    grid = QGridLayout()
    grid.setContentsMargins(0, 3, 0, 3)
    grid.setHorizontalSpacing(14)
    grid.setVerticalSpacing(5)
    grid.setColumnStretch(0, 4)
    grid.setColumnStretch(1, 2)
    grid.addWidget(txt("По билду PoB2", "gold"), 0, 0)
    grid.addWidget(txt("Сейчас", "caption"), 0, 1)
    for i, (slot, _) in enumerate(targets, 2):
        grid.setColumnStretch(i, 3)
        grid.addWidget(
            txt(
                ("✓ " if slot == s.slot else "") + j.SLOTS[slot],
                "strong",
                True,
                MINT if slot == s.slot else MUTED,
            ),
            0,
            i,
        )
    fields = [
        (model["key"], "Урон " + model["unit"]),
        ("Life", "Здоровье"),
        ("EnergyShield", "Энерг. щит"),
        ("TotalEHP", "Эфф. здоровье"),
    ]
    fields += [(kind + "Resist", "Сопр. " + label) for kind, label in fitting.ELEMENTS.items()]
    fields += [(kind + "MaximumHitTaken", "Макс. удар " + label) for kind, label in fitting.MAX_HITS.items()]
    fields += [
        ("MovementSpeedMod", "Скорость бега"),
        ("HitChance", "Шанс попадания"),
        ("SpiritUnreserved", "Свободный дух"),
        ("ManaUnreserved", "Свободная мана"),
        ("ManaPerSecondCost", "Расход маны / с"),
        ("ManaRegenRecovery", "Восст. маны / с"),
        ("ManaLeechRateTotal", "Похищение маны / с"),
    ]
    for key, label in fields:
        before = base.get(key)
        if before is None or (key != model["key"] and all(m["after"].get(key) == before for _, m in targets)):
            continue
        points = key.endswith("Resist") or key == "HitChance"

        def display(number, field=key, pp=points):
            return gear._fmt(round(number * (100 if field == "MovementSpeedMod" else 1), 2), "life") + (
                "%" if pp or field == "MovementSpeedMod" else ""
            )

        n = grid.rowCount()
        grid.addWidget(txt(label, "caption", True), n, 0)
        grid.addWidget(txt(display(before), "caption", True), n, 1)
        for i, (_, m) in enumerate(targets, 2):
            after = m["after"].get(key)
            text, color = "—", MUTED
            if after is not None:
                text = display(after)
                if before != after:
                    d = fitting.percent(before, after)
                    change = (
                        signed(after - before) + (" п. п." if points else "")
                        if points or d is None
                        else signed(d) + "%"
                    )
                    text += "  " + change
                    better = after < before if key == "ManaPerSecondCost" else after > before
                    color = MINT if better else COLOR["bad"]
            grid.addWidget(txt(text, "strong", True, color), n, i)
    col.addLayout(grid)
    if note := fitting.mana_note(model["after"]):
        col.addWidget(txt("После замены   ·   " + note, "caption", True, GOLD))
    if model.get("spirit_note"):
        col.addWidget(txt(model["spirit_note"], "caption", True, GOLD))
    col.addWidget(
        txt(
            "Максимальный удар — сколько урона одного типа выдержит герой по модели PoB2. Условия боя взяты из экспорта.",
            "small",
            True,
        )
    )


def _resistance_line(key, values, damage):
    before, after = values["before"], values["after"]
    spare, left = values["spare_before"], values["spare_after"]
    cap, limit = values["limit_before"], values["limit_after"]
    label = gear._LABEL[key]
    if before != after:
        amount = signed(damage) + "%" if damage else "без изменений"
        headline = f"Входящий урон {swap.RESIST_LABEL[key]} {amount}"
        effective = f"сопр. {before:g}% → {after:g}%"
        if spare != left:
            text = f"{headline}\nСопр. {before:g}% → {after:g}% · запас {spare:g} → {left:g} п.п."
        else:
            text = f"{headline} · {effective}"
        return text, COLOR["bad"] if after < before else MINT
    parts = [f"{label} {after:g}%"]
    if spare != left:
        parts.append(f"запас {spare:g} → {left:g} п.п.")
    if cap != limit:
        parts.append(f"предел {cap:g} → {limit:g}%")
    elif spare == left:
        parts.append(f"предел уже {limit:g}%")
    return " · ".join(parts), GOLD if left < spare or limit < cap else MUTED


def compact_requirements(effect):
    """Keep checks before equipping distinct from the projected post-swap totals."""
    before = effect.get("before_requirements", {})
    required = effect.get("requirements", {})
    shortage = effect.get("spirit_shortage")
    count = len(before) + sum(len(slots) for slots in required.values()) + bool(shortage)
    if count < 2 or count != len(effect["risks"]):
        return ""
    lines = [
        f"Без прежней вещи   ·   {gear._LABEL[key]} {available:g} из {need:g}"
        for key, (available, need) in before.items()
    ]
    names = {**j.SLOTS, "skills": "Умения", "new": "Находка"}
    for key, limits in required.items():
        value = effect["projected"][key]
        lines.append(f"{gear._LABEL[key]} после замены {value:g}   ·   нужно {max(limits.values()):g}")
        lines.append("   ·   ".join(f"{names.get(slot, slot)} {limit:g}" for slot, limit in limits.items()))
    if shortage:
        lines.append(f"Не хватит {shortage:g} духа")
    return "\n".join(lines)


def partial_label(result, compact=True):
    text = "Часть свойств не учтена"
    unknown = result.get("unknown", [])
    if unknown:
        label = ", ".join(gear._LABEL[key] for key in unknown[:2])
        more = f" и ещё {len(unknown) - 2}" if len(unknown) > 2 else ""
        if compact:
            return f"{text} · {label}{more}" if len(unknown) > 1 else f"{text}   ·   {label} — ?"
        text += f". Не удалось сравнить «{label}»{more}"
    return text if compact else text + "."


def _damage_table(col, effect, keys):
    """Keep all simultaneous increases visible with effective defence and surplus."""
    grid = QGridLayout()
    grid.setHorizontalSpacing(5)
    grid.setVerticalSpacing(2)
    for i, (label, stretch) in enumerate((("Входящий урон", 44), ("Сопр.", 31), ("Запас, п.п.", 25))):
        grid.setColumnStretch(i, stretch)
        grid.addWidget(txt(label, "small", True, MUTED), 0, i)
    for n, key in enumerate(keys, 1):
        v = effect["resistances"][key]
        amount = signed(effect["damage_pct"][key])
        damage = txt(f"{swap.RESIST_LABEL[key]} {amount}%", "caption", True, COLOR["bad"])
        damage.setAccessibleName("После замены · " + gear._LABEL[key])
        damage.setToolTip(next(entry["detail"] for entry in effect["rows"] if entry["key"] == key))
        grid.addWidget(damage, n, 0)
        grid.addWidget(txt(f"{v['before']:g}% → {v['after']:g}%", "caption", True), n, 1)
        grid.addWidget(txt(f"{v['spare_before']:g} → {v['spare_after']:g}", "caption", True), n, 2)
    col.addLayout(grid)


def resistances(col, result, compact=False):
    """Use the same numbers in the short and detailed comparison, worst damage first."""
    effect = result.get("effect", {})
    measured = effect.get("resistances", {})
    if not measured:
        return
    damage = effect["damage_pct"]
    urgent = bool(effect["risks"] or any(pct > 0 for pct in damage.values()))

    def rank(key):
        v = measured[key]
        if damage[key] > 0:
            return (0, -damage[key])
        spent = v["spare_before"] - v["spare_after"]
        lowered = v["limit_before"] - v["limit_after"]
        if spent > 0 or lowered > 0:
            return (1, -max(spent, lowered))
        return (2, damage[key])

    ordered = sorted(measured, key=rank)
    assumed = False
    dangers = [key for key in ordered if damage[key] > 0]
    if compact and len(dangers) > 1:
        _damage_table(col, effect, dangers)
        assumed = any(measured[key]["assumed"] for key in dangers)
        ordered = ordered[len(dangers) :]
    for key in ordered:
        values = measured[key]
        if compact and result.get("equip_error") and damage[key] <= 0:
            continue
        if (
            compact
            and urgent
            and values["before"] == values["after"]
            and values["spare_after"] >= values["spare_before"]
            and values["limit_after"] >= values["limit_before"]
        ):
            # Preserve the red alerts. Harmless surplus gains remain in the full report.
            continue
        assumed |= values["assumed"]
        line_text, color = _resistance_line(key, values, damage[key])
        status = txt(line_text, "caption" if compact else "", True, color)
        status.setAccessibleName("После замены · " + gear._LABEL[key])
        status.setToolTip(next(entry["detail"] for entry in effect["rows"] if entry["key"] == key))
        col.addWidget(status)
    if assumed:
        col.addWidget(txt("Если предел не указан, расчёт по 75%.", "small", True, MUTED))


def summary(col, result):
    lead = result.get("lead")
    if not lead:
        return
    decision = result.get("decision", {})
    if not decision or (
        lead != decision.get("why")
        and (
            result.get("equip_error")
            or result.get("effect", {}).get("set_mismatch")
            or result.get("is_flask")
        )
    ):
        col.addWidget(txt(lead, "strong", True, COLOR[result["tone"]]))
    if result.get("is_flask"):
        return
    for direction, key, color in (("Плюсы", "gains", MINT), ("Потери", "losses", COLOR["bad"])):
        if key == "gains" and decision.get("source") == "Неполные данные" and result.get("gaps"):
            continue
        if result[key]:
            text = result[key].replace(" -", " −")
            affected = len(result["plus_keys" if key == "gains" else "minus_keys"])
            if affected > 4:
                text += f"   ·   ещё {affected - 4}"
            col.addWidget(row(txt(direction, "strong", color=color), (txt(text, "", True), 1)))
    if not result.get("equip_error") and not result.get("model") and (relative := gear_percentages(result)):
        col.addWidget(txt(relative, "caption", True))
    for risk in result["effect"]["risks"]:
        if risk != decision.get("why", lead):
            col.addWidget(txt(risk, "", True, COLOR["bad"]))
    for threshold in result.get("thresholds", []):
        if threshold != decision.get("why", lead):
            col.addWidget(txt(threshold, "caption", True, GOLD))
    if result["weapon_change"] and not decision.get("damage"):
        col.addWidget(txt("   ·   ".join(result["weapon_change"]), "caption", True))
    resistances(col, result)
    for entry in result["conditional"]:
        col.addWidget(
            txt(f"{entry['label']}   {signed(entry['delta'])}   ·   {entry['math']}", "caption", True, GOLD)
        )
    if result["conditional"]:
        col.addWidget(
            txt("При стандартных бонусах характеристик, до множителей и особых эффектов.", "small", True)
        )
    if (
        result["incomplete"]
        and not result.get("model")
        and (result.get("unknown") or decision.get("source") != "Неполные данные")
    ):
        col.addWidget(txt(partial_label(result, compact=False), "caption", True, GOLD))
    if result.get("verified_source"):
        col.addWidget(txt("Показатели надетой вещи сверены с исходным снимком героя.", "caption", True, MINT))
    if result.get("recovered_effects"):
        col.addWidget(
            txt(
                "Бонусы за убийство на надетом оружии восстановлены по проверенным строкам справочника.",
                "caption",
                True,
                MINT,
            )
        )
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
        buffers = reserve_labels(result)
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
                    txt(
                        diff,
                        "strong",
                        color=GOLD if label in buffers else MINT if diff.startswith("+") else COLOR["bad"],
                    ),
                )
            )
    if result["priority_names"]:
        col.addWidget(line())
        col.addWidget(
            txt("Приоритеты   ·   " + "   /   ".join(result["priority_names"]), "caption", True, GOLD)
        )
    if result["incomplete"] and any(result["unparsed"].values()):
        col.addWidget(txt("Что осталось проверить", "strong", True, GOLD))
        for source in ("Надето", "Находка"):
            raw = result["unparsed"][source]
            if raw:
                for skipped in raw:
                    col.addWidget(txt(f"{source}   ·   " + skipped, "caption", True))
    lay.addWidget(block)
    personal = result.get("personal")
    if personal:
        box, b = frame("panel", (17, 14, 17, 14), 8)
        if personal["vote"] is not None:
            title = "Прошлая замена" if personal["automatic"] else "Твой выбор"
        else:
            title = "Личный прогноз" if personal["direction"] else "История для слота"
        b.addWidget(row(txt(title, "display"), None, txt("ЛОКАЛЬНАЯ МОДЕЛЬ", "eyebrow")))
        if not result.get("limited"):
            b.addWidget(txt(personal["status"], "", True, GOLD if personal["direction"] else TEXT))
        if personal["direction"] and not result["decision"].get("personalized"):
            b.addWidget(
                txt(f"Итог определяет другая проверка — {result['decision']['source']}.", "caption", True)
            )
        if result.get("limited"):
            b.addWidget(
                txt(
                    "Неполные данные. Голос действует только для этой пары и не увеличивает число примеров для прогноза.",
                    "caption",
                    True,
                    GOLD,
                )
            )
        else:
            b.addWidget(
                txt(
                    "Для прогноза нужны 10 разных пар и минимум три похожих решения. По заменам модель учится на обменах с плюсами и потерями. Для оружия учитываются тип и набор.",
                    "caption",
                    True,
                )
            )
        if personal["factors"] and personal["usable_auto"]:
            names = [gear._LABEL[key] for key, _ in personal["factors"]]
            b.addWidget(
                txt(
                    "Похожие свойства в прошлых заменах   ·   " + "   /   ".join(names), "caption", True, MINT
                )
            )
        elif personal["factors"]:
            factors = [
                ("за  " if sign > 0 else "против  ") + gear._LABEL[key] for key, sign in personal["factors"]
            ]
            b.addWidget(txt("Влияние на прогноз   ·   " + "   /   ".join(factors), "caption", True, MINT))
        b.addWidget(
            txt(
                f"Из замен {personal.get('auto_count', 0)}   ·   Вручную {personal['count'] - personal.get('auto_count', 0)}. Ручная отметка важнее автоматической. Она не меняет экипировку.",
                "caption",
                True,
            )
        )
        if not result.get("limited") and personal["auto_count"] > personal["usable_auto"]:
            excluded = personal["auto_count"] - personal["usable_auto"]
            b.addWidget(
                txt(
                    f"Автозамен без одновременного выигрыша и потери — {excluded}. Учитываются только для этих пар.",
                    "caption",
                    True,
                )
            )
        if s.history:
            b.addWidget(row(None, btn("Очистить историю", window.clear_feedback, "ghost")))
        lay.addWidget(box)
