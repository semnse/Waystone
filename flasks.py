"""Разбор чисел флакона PoE 2. Учитываем только сведения самой карточки.

https://poe2db.tw/ru/Flasks и /us/Flasks — объём, время и заряды.
https://poe2db.tw/ru/Recovery и /us/Recovery — мгновенные и условные эффекты.
https://poe2db.tw/ru/Gain и /us/Gain — получение зарядов.
"""

import re

_RECOVERY = re.compile(
    r"(?:recovers|восстанавливает) (\d{1,6}) (life|mana|здоровья|жизни|маны)"
    r"(?: (?:over|за) (\d{1,4}(?:[.,]\d{1,4})?) (?:seconds?|сек(?:унд[ыау]?)?\.?)| instantly| мгновенно)?"
)
_CHARGES = re.compile(
    r"(?:consumes|расходует|использует) (\d{1,4}) (?:of|из) (\d{1,4})"
    r"(?: charges?(?: on use)?| заряд(?:а|ов)?(?: при использовании)?)?"
)


def headers(lines, kind, bonuses):
    """Сколько применений даёт полный флакон. Текущий остаток не влияет на сравнение."""
    stats = {}
    bad = False
    for line in lines:
        if match := _RECOVERY.fullmatch(line):
            is_mana = match[2] in {"mana", "маны"}
            if "recovery" in stats or (kind and is_mana != (kind == "mana_flask")):
                return {}, True
            stats["recovery"] = int(match[1])
            if match[3]:
                stats["seconds"] = float(match[3].replace(",", "."))
            elif line.endswith((" instantly", " мгновенно")) and bonuses is not None:
                bonuses["instant"] = 100
        elif match := _CHARGES.fullmatch(line):
            cost, capacity = int(match[1]), int(match[2])
            if "uses" in stats or not 0 < cost <= capacity:
                return {}, True
            stats["uses"] = capacity // cost
            if bonuses is not None:
                bonuses["cost"] = cost
        elif line.startswith(("recovers ", "восстанавливает ", "consumes ", "расходует ", "использует ")):
            bad = True
    return stats, bad


_LOCAL = {
    "recovery": "amount recovered|объема восстановления",
    "seconds": "recovery rate|duration|скорости восстановления|длительности",
    "uses": "charges|maximum charges|charges per use|максимума зарядов|количества зарядов|"
    "количества используемых зарядов|расхода зарядов",
}
_IN_HEADER = {name: key for key, names in _LOCAL.items() for name in names.split("|")}
_HELP = (
    "right click to drink.",
    "can only hold charges while in belt.",
    "refill at wells or by killing monsters.",
    "нажмите правой кнопкой мыши, чтобы выпить",
    "для использования нажмите правой кнопкой мыши",
)


def modifier(line, stats, bonuses):
    """Не применяем локальные моды повторно и не угадываем числа по имени."""
    if line.startswith(_HELP):
        return True
    match = re.fullmatch(
        r"\d{1,3}% (?:increased|reduced|повышение|снижение|увеличение|уменьшение) (.+)", line
    )
    if match and match[1] in _IN_HEADER:
        return _IN_HEADER[match[1]] in stats
    if bonuses is None:
        return False
    if line in {"instant recovery", "мгновенное восстановление"}:
        key, value = "instant", 100
    elif match := re.fullmatch(
        r"(\d{1,3})% (?:of recovery applied instantly|от восстановления применяется мгновенно)", line
    ):
        key, value = "instant", int(match[1])
        if value > 100:
            return False
    elif match := re.fullmatch(
        r"(\d{1,3})% (?:increased charges gained|увеличение количества получаемых зарядов)", line
    ):
        key, value = "gain", int(match[1])
    elif match := re.fullmatch(
        r"gains (\d(?:[.,]\d{1,3})?) charges? per second|получает зарядов в секунду: (\d(?:[.,]\d{1,3})?)",
        line,
    ):
        key, value = "regen", float((match[1] or match[2]).replace(",", "."))
    else:
        return False
    if key in bonuses:
        return key == "instant" and value == bonuses[key] == 100
    bonuses[key] = value
    return True


_LABELS = {
    "recovery": "За глоток",
    "rate": "В среднем в секунду",
    "uses": "Глотков при полном заряде",
    "instant": "Сразу за глоток",
    "efficiency": "На единицу заряда",
    "gain": "Бонус к получению зарядов",
    "regen": "Зарядов в секунду",
    "seconds": "Длительность, с",
}


def _numbers(card):
    if not card:
        return {}
    values = {
        k: v
        for k, v in card["stats"].items()
        if k in ("recovery", "seconds", "uses") and type(v) in (int, float) and 0 < v < 1e7
    }
    meta = card.get("flask_bonuses")
    if not isinstance(meta, dict):
        meta = {}
    amount = values.get("recovery")
    for key in ("instant", "gain", "regen"):
        value = meta.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1000:
            if key != "instant":
                values[key] = value
            elif amount and value <= 100:
                values[key] = round(amount * value / 100, 2)
    if amount and "seconds" in values and meta.get("instant") != 100:
        values["rate"] = round(amount / values["seconds"], 2)
    cost = meta.get("cost")
    if amount and isinstance(cost, int) and not isinstance(cost, bool) and 0 < cost <= 9999:
        values["efficiency"] = round(amount / cost, 2)
        values["cost"] = cost
    return values


def _display(value, key, delta=False):
    if value is None:
        return "—"
    suffix = (" п.п." if delta else "%") if key == "gain" else ""
    sign = "+" if delta and value > 0 else ""
    return sign + f"{value:.3f}".rstrip("0").rstrip(".").replace(".", ",") + suffix


def _partial(card):
    return bool(card and (card.get("partial") or card.get("unknown_count") or card.get("rarity") == "unique"))


def compare(item, current, level, notes):
    """Сравниваем отдельные преимущества, не складывая несопоставимые единицы."""
    old, new = _numbers(current), _numbers(item)
    mana = item["kind"] == "mana_flask"
    resource = "маны" if mana else "здоровья"
    rows, delta = [], {}
    incomplete = _partial(item) or _partial(current)
    instant_only = all(v.get("instant") and v.get("instant") == v.get("recovery") for v in (old, new))
    for key, label in _LABELS.items():
        if key not in old and key not in new or instant_only and key == "instant":
            continue
        if key == "efficiency" and ("cost" not in old or "cost" not in new or old["cost"] == new["cost"]):
            continue
        # У старой карточки с непрочитанными свойствами отсутствие бонуса не означает ноль.
        optional = key in ("instant", "gain", "regen")
        a = old.get(key, 0 if optional and current and not _partial(current) else None)
        b = new.get(key, 0 if optional and not _partial(item) else None)
        d = round(b - a, 3) if a is not None and b is not None else None
        rows.append([label, _display(a, key), _display(b, key), _display(d, key, True)])
        if key != "seconds" and d is not None:
            delta[key] = d
    if current and (
        "recovery" not in delta or "uses" not in delta or ("rate" not in delta and not instant_only)
    ):
        incomplete = True

    def result(verdict, tone, lead):
        return {
            "is_flask": True,
            "verdict": verdict,
            "tone": tone,
            "lead": lead,
            "incomplete": incomplete,
            "rows": rows,
            "reasons": [lead, *notes],
        }

    if not current:
        return result(
            "Нет надетого флакона",
            "neutral",
            "Запомни надетый флакон маны для сравнения."
            if mana
            else "Запомни надетый флакон жизни для сравнения.",
        )
    if not level and item.get("level"):
        return result("Проверь уровень", "warn", f"Новому флакону нужен уровень {item['level']}.")
    if item.get("rarity") == "unique" or current.get("rarity") == "unique":
        return result(
            "Сравни особые эффекты",
            "warn",
            "Уникальный флакон может работать иначе. Сверь его условия в игре.",
        )
    if item.get("requirements"):
        return result("Проверь требования", "warn", "Проверь, хватит ли характеристик для нового флакона.")
    if "rate" in delta:
        notes.append("Средний темп — объём за глоток, делённый на время из карточки.")
    if "efficiency" in delta:
        notes.append(f"Расход зарядов за раз меняется с {old['cost']} до {new['cost']}.")
    if "instant" in new or "instant" in old:
        notes.append(
            "Мгновенная часть уже входит в объём глотка. Для экстренного восстановления сравни её отдельно."
        )
    if incomplete:
        notes.append(
            "Сравнение только по известным числам. Сверь условия и дополнительные свойства обоих флаконов."
        )
    if "recovery" not in delta:
        return result(
            "Не хватает данных", "warn", "Не удалось сравнить объём за глоток. Скопируй полные карточки."
        )

    gains = [k for k, v in delta.items() if v > 0]
    losses = [k for k, v in delta.items() if v < 0]
    names = {
        "recovery": f"{resource} за глоток",
        "rate": f"{resource}/с",
        "uses": "к числу глотков",
        "instant": f"{resource} сразу",
        "efficiency": f"{resource} на заряд",
        "gain": "к получению зарядов",
        "regen": "заряда/с",
    }
    focus = [gains[0], losses[0]] if gains and losses else (gains or losses)[:2]

    def describe(key):
        if key != "uses":
            return f"{_display(delta[key], key, True)} {names[key]}"
        count = abs(int(delta[key]))
        noun = (
            "глотков"
            if 11 <= count % 100 <= 14
            else "глоток"
            if count % 10 == 1
            else "глотка"
            if 2 <= count % 10 <= 4
            else "глотков"
        )
        return f"на {count} {noun} " + ("больше" if delta[key] > 0 else "меньше")

    lead = ", ".join(describe(k) for k in focus) + "."
    lead = lead[0].upper() + lead[1:]
    if incomplete:
        lead += " Сверь эффекты."
    if gains and losses:
        return result("Есть плюсы и потери", "warn", lead)
    if gains:
        return result(
            "Находка лучше по цифрам" if incomplete else "Лучше взять находку",
            "warn" if incomplete else "good",
            lead,
        )
    if losses:
        return result(
            "Текущий лучше по цифрам" if incomplete else "Лучше оставить текущий",
            "warn" if incomplete else "bad",
            lead,
        )
    return result(
        "По цифрам без изменений",
        "warn" if incomplete else "neutral",
        "Известные числа совпадают. Перед заменой сверь эффекты."
        if incomplete
        else "По этим показателям менять флакон незачем.",
    )
