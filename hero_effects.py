"""Оценка одной замены по ручному снимку героя с уже надетой вещью.

Сопротивления и пределы: https://mobalytics.gg/poe-2/guides/resistances
https://poe2db.tw/us/Maximum_Resistances
Требования: https://www.poe2wiki.net/wiki/Equipment
Наборы оружия: https://mobalytics.gg/poe-2/guides/dual-specialisation
Резервирование: https://mobalytics.gg/poe-2/guides/spirit
"""

import math
from collections.abc import Mapping

_RESISTS = {
    "fire": ("Сопр. огню", "огнём"),
    "cold": ("Сопр. холоду", "холодом"),
    "lightning": ("Сопр. молнии", "молнией"),
    "chaos": ("Сопр. хаосу", "хаосом"),
}
_ATTRIBUTES = {"str": ("Сила", "силы"), "dex": ("Ловкость", "ловкости"), "int": ("Интеллект", "интеллекта")}
_SETS = ("", "I", "II", "III")
_HANDS = {f"{hand}{n}": n for n in (1, 2, 3) for hand in ("Weapon", "Offhand")}
_STANDARD_CAP = 75
_HARD_CAP = 90


def _number(value):
    if type(value) in (int, float) and math.isfinite(value):
        return value
    return None


def _requirement(item, key):
    needs = item.get("requirements")
    return _number(needs.get(key)) if isinstance(needs, dict) else None


def _fmt(value, suffix="", signed=False):
    if value is None:
        return "—"
    sign = "+" if signed and value > 0 else ""
    return sign + f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",") + suffix


def _add(value, delta):
    return round(value + delta, 4) if value is not None and delta is not None else None


def _row(key, label, before, after, detail, tone):
    return {"key": key, "label": label, "before": before, "after": after, "detail": detail, "tone": tone}


def _delta(changes, key):
    # An absent key means no such direct modifier was found on either item.
    # Explicit None means at least one side could not be measured.
    if key not in changes:
        return 0
    old, new, delta = changes[key]
    return _number(delta) if _number(old) is not None and _number(new) is not None else None


def _resistance(result, sheet, changes, key):
    delta = _delta(changes, key)
    max_delta = _delta(changes, "max_" + key)
    if delta == max_delta == 0:
        return
    label, kind = _RESISTS[key]
    raw = _number(sheet.get(key))
    cap_key = key + "_cap"
    cap = _number(sheet.get(cap_key))
    assumed = sheet.get(cap_key) is None
    if assumed:
        cap = _STANDARD_CAP
    if cap is None or cap > _HARD_CAP:
        result["notes"].append(f"{label} · Проверь максимум в окне героя. Верхний предел равен 90%.")
        return

    def display(total, limit):
        return "—" if total is None else f"{_fmt(min(total, limit))}% ({_fmt(total)}%)"

    before = display(raw, cap)
    total = _add(raw, delta)
    limit = min(_HARD_CAP, cap + max_delta) if max_delta is not None else None
    assumption = " Исходный максимум принят за 75%." if assumed else ""
    if raw is None or total is None or limit is None:
        detail = (
            "Введи значение в скобках из окна героя."
            if raw is None
            else "Не удалось сравнить бонусы сопротивления или его максимума на обеих вещах."
        )
        if limit is not None and max_delta:
            result["projected"][cap_key] = limit
            detail = f"Максимум {_fmt(cap)}% → {_fmt(limit)}%. " + detail
        result["rows"].append(_row(key, label, before, "—", detail + assumption, "neutral"))
        return

    old, new = min(raw, cap), min(total, limit)
    change = round(new - old, 4)
    # Relative change in damage of one type, using the old damage taken as denominator.
    damage = round(-100 * change / (100 - old), 2) if change else 0
    spare, remaining = max(raw - cap, 0), max(total - limit, 0)
    result["projected"].update({key: total, cap_key: limit})
    result["effective"][key] = change
    result["damage_pct"][key] = damage
    # Reuse the measured values on both surfaces. An unknown total, a stale
    # snapshot or an unmeasured cap change must never yield a reserve of zero.
    result["resistances"][key] = {
        "before": old,
        "after": new,
        "spare_before": spare,
        "spare_after": remaining,
        "limit_before": cap,
        "limit_after": limit,
        "assumed": assumed,
    }
    detail = (
        f"Максимум {_fmt(cap)}% → {_fmt(limit)}%, запас {_fmt(spare)} → {_fmt(remaining)} п. п. "
        f"Входящий урон {kind} {_fmt(damage, '%', signed=True) if damage else 'без изменений'}."
    )
    tone = (
        "good"
        if change > 0
        else "bad"
        if change < 0
        else "warn"
        if remaining < spare or limit < cap
        else "neutral"
    )
    result["rows"].append(_row(key, label, before, display(total, limit), detail + assumption, tone))


def _attribute(result, sheet, current, item, others, changes, key):
    label, unit = _ATTRIBUTES[key]
    need = _requirement(item, key)
    delta = _delta(changes, key)
    pct_key = key + "_pct"
    if not need and delta == 0 and _delta(changes, pct_key) == 0:
        return
    base = _number(sheet.get(key))
    if base is None or base < 0:
        detail = f"Для находки нужно {_fmt(need)} {unit}. " if need else ""
        detail += "Введи текущее значение в окне героя."
        result["rows"].append(_row(key, label, "—", "—", detail, "neutral"))
        return
    # The sheet gives the final attribute, not its base before percentage increases.
    old_pct, new_pct, _ = changes.get(pct_key, (0, 0, 0))
    scaled = old_pct != 0 or new_pct != 0
    if scaled or (key not in changes and (_incomplete(current) or _incomplete(item))):
        delta = None
    final = _add(base, delta)
    if final is not None and final < 0:
        result["notes"].append(
            f"{label} · Проверь снимок и бонус старой вещи. Расчёт даёт значение ниже нуля."
        )
        final = None
    if final is not None:
        result["projected"][key] = final
    details, risks = [], []
    # A replacement cannot safely be assumed to enable its own requirements.
    if need:
        if key in changes:
            bonus = _number(changes[key][0])
        else:
            bonus = _number(current.get("stats", {}).get(key))
            if bonus is None and not _incomplete(current):
                bonus = 0
        available = None if old_pct != 0 or bonus is None or bonus > base else base - bonus
        details.append(f"Находке нужно {_fmt(need)}. Без прежней вещи {_fmt(available)}.")
        if available is None:
            details.append("Проверь бонус снятой вещи.")
        elif available < need:
            result["before_requirements"][key] = (available, need)
            risks.append(
                f"Без прежней вещи останется {_fmt(available)} {unit}. Чтобы надеть находку, нужно {_fmt(need)}."
            )
        elif final is not None and final < need:
            result["requirements"].setdefault(key, {})["new"] = need
            risks.append(f"Находка требует {_fmt(need)} {unit}, после замены останется {_fmt(final)}.")
    if scaled:
        details.append("Для процентного бонуса нужна база до множителей. Сверь требования в игре.")
    elif final is None:
        details.append("Не все бонусы удалось сравнить.")
    elif final < base:
        for slot, other in others.items():
            required = _requirement(other, key)
            if required is None or required <= final:
                continue
            name = other.get("name") or slot
            if required > base:
                result["notes"].append(
                    f"Проверь снимок. Для «{name}» нужно {_fmt(required)} {unit}, сейчас указано {_fmt(base)}."
                )
                continue
            risks.append(
                f"«{name}» может отключиться. Нужно {_fmt(required)} {unit}, останется {_fmt(final)}."
            )
            result["requirements"].setdefault(key, {})[slot] = required
            details.append(f"Для «{name}» нужно {_fmt(required)}.")
    if not details:
        details.append("Проверь требования камней." if final < base else "Учтены прямые бонусы вещей.")
    result["risks"].extend(risks)
    tone = "neutral"
    if risks:
        tone = "bad"
    elif scaled or (final is not None and final < base):
        tone = "warn"
    elif final is not None and final > base:
        tone = "good"
    result["rows"].append(_row(key, label, _fmt(base), _fmt(final), " ".join(details), tone))


def _spirit(result, sheet, changes):
    delta = _delta(changes, "spirit")
    if delta == 0:
        return
    free = _number(sheet.get("free_spirit"))
    balance = _add(free, delta)
    after = _fmt(balance)
    if free is None or free < 0:
        free, after = None, "—"
        detail, tone = "Укажи свободный дух после резервирования.", "neutral"
    elif balance is None:
        detail, tone = "Не удалось сравнить бонусы духа обеих вещей.", "neutral"
    elif balance < 0:
        after, tone = f"Дефицит {_fmt(-balance)}", "bad"
        detail = "Проверь постоянные эффекты и приспешников."
        result["spirit_shortage"] = -balance
        result["risks"].append(f"Для прежнего резервирования не хватит {_fmt(-balance)} духа.")
    else:
        detail, tone = "При том же резервировании.", "good" if balance > free else "warn"
        result["projected"]["free_spirit"] = balance
    result["rows"].append(_row("spirit", "Свободный дух", _fmt(free), after, detail, tone))


def _incomplete(item):
    return (
        not item.get("stats")
        or item.get("partial")
        or item.get("unknown_count")
        or item.get("rarity") == "unique"
    )


def assess(
    sheet: dict,
    items: dict,
    slot: str,
    item: dict,
    changes: Mapping[str, tuple[float | None, float | None, float | None]],
) -> dict:
    """Project direct item changes only. Never reconstruct a sheet by summing equipped items.

    effective is the change in percentage points after capping. damage_pct compares
    damage of each type with its own previous value. projected contains only known
    fields touched by this comparison, not a fresh character snapshot.
    """
    result = {
        "rows": [],
        "risks": [],
        "before_requirements": {},
        "requirements": {},
        "notes": [],
        "effective": {},
        "damage_pct": {},
        "projected": {},
        "resistances": {},
    }
    notes = result["notes"]
    current = items.get(slot)
    active = sheet.get("weapon_set", 1)
    if not current:
        notes.append("Сначала запомни вещь, которая сейчас надета в этом слоте.")
        return result
    if type(active) is not int or active not in (1, 2, 3):
        notes.append("Укажи активный набор оружия на момент замера.")
        return result
    if sheet and slot in _HANDS and _HANDS[slot] != active:
        message = f"Снимок набора {_SETS[active]}. Введи данные набора {_SETS[_HANDS[slot]]}."
        result["set_mismatch"] = message
        notes.append(message)
        return result
    if not item.get("identified", True) or not current.get("identified", True):
        notes.append("Для оценки нужны две опознанные вещи.")
        return result
    fields = (*_ATTRIBUTES, *_RESISTS, *(key + "_cap" for key in _RESISTS), "free_spirit")
    if not any(_number(sheet.get(k)) is not None for k in fields):
        notes.append("Введи текущие показатели героя с надетой вещью.")
        return result

    others = {
        key: equipment
        for key, equipment in items.items()
        if key != slot and _HANDS.get(key, active) == active and not key.startswith(("Flask", "Charm"))
    }
    for key in _RESISTS:
        _resistance(result, sheet, changes, key)
    for key in _ATTRIBUTES:
        _attribute(result, sheet, current, item, others, changes, key)
    _spirit(result, sheet, changes)
    if result["rows"]:
        notes.append(
            f"Набор {_SETS[active]}. Оценка при прочих равных по прямым бонусам двух вещей. "
            "Множители, условия, требования камней и потеря бонусов отключённых вещей не учтены."
        )
        if _incomplete(current) or _incomplete(item):
            notes.append("Возможны неучтённые свойства. Сверь результат в игре.")
    return result
