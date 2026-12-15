"""Compare one replacement in context, without a scalar item score or an LLM verdict."""

import hashlib
import json

import gear
import hero_effects
import local_choice

RESISTS = ("fire", "cold", "lightning", "chaos")
ATTRS = ("str", "dex", "int")
LIMITS = {
    **{key: (-200, 2000) for key in RESISTS},
    **{key + "_cap": (1, 90) for key in RESISTS},
    **{key: (0, 9999) for key in (*ATTRS, "free_spirit", "str_min", "dex_min", "int_min")},
    "weapon_set": (1, 3),
}
ADDITIVE = {
    "life",
    "mana",
    "spirit",
    "str",
    "dex",
    "int",
    "accuracy",
    "armour",
    "es",
    "evasion",
    "regen",
    "move_speed",
    "attack_speed",
    "cast_speed",
    "flat_phys",
    "flat_cold",
    "flat_fire",
    "flat_lightning",
    "flat_chaos",
    *RESISTS,
}
RESIST_LABEL = {"cold": "холодом", "fire": "огнём", "lightning": "молнией", "chaos": "хаосом"}
STANDARD = (
    ("str", "life", 2, "База здоровья"),
    ("dex", "accuracy", 6, "База меткости"),
    ("int", "mana", 2, "База маны"),
)


class InvalidSheet(ValueError):
    """A manual character snapshot has incomplete or invalid data."""


def valid_sheet(values):
    if not isinstance(values, dict):
        raise InvalidSheet("Проверь введённые показатели.")
    clean = {}
    for key, (lo, hi) in LIMITS.items():
        val = values.get(key)
        if val is None or val == "":
            continue
        if type(val) is not int or not lo <= val <= hi:
            raise ValueError(f"Значение {key} должно быть от {lo} до {hi}.")
        clean[key] = val
    if not clean.keys() & {*RESISTS, *ATTRS, "free_spirit"}:
        return {}
    clean.setdefault("weapon_set", 1)
    return clean


def worn(items, active):
    """Choose a single weapon set. Flask and charm effects are not permanent item stats."""
    return {
        slot: piece
        for slot, piece in items.items()
        if not slot.startswith(("Flask", "Charm"))
        and (not slot.startswith(("Weapon", "Offhand")) or slot.endswith(str(active)))
    }


def fingerprint(items, snap, level, weapon_set):
    """Keep a snapshot only while its observed inputs are the same. Undo restores its validity."""
    state = [worn(items, weapon_set), level, sorted(snap.get("passives", {})), snap.get("session_start")]
    return hashlib.sha256(json.dumps(state, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def number(value):
    return f"{value:+.2f}".rstrip("0").rstrip(".").replace(".", ",") if value else "0"


def _summary(keys, rows):
    return "   ·   ".join(f"{gear._LABEL[k]} {gear._fmt(rows[k][2], k, True)}" for k in keys[:4])


def _attribute_effects(changes):
    """Show a separate conditional base, never extrapolate final life, mana or chance to hit."""
    out = []
    for attr, key, factor, label in STANDARD:
        delta = changes.get(attr, (0, 0, 0))[2]
        direct = changes.get(key, (0, 0, 0))[2]
        if not delta or direct is None or any(v != 0 for v in changes.get(attr + "_pct", (0, 0, 0))):
            continue
        effect = delta * factor
        out.append(
            {
                "label": label,
                "key": key,
                "delta": direct + effect,
                "math": f"{number(direct)} от вещи, {number(delta)} × {factor} от характеристики «{gear._LABEL[attr]}»",
            }
        )
    return out


def _gear_totals(items, slot, selected_set, changes):
    active = int(slot[-1]) if slot.startswith(("Weapon", "Offhand")) else selected_set
    counted = worn(items, active)
    result = []
    relative = {}
    if slot in counted:
        for key, (before, after, delta) in changes.items():
            if not delta or key not in ADDITIVE:
                continue
            old = sum(piece["stats"].get(key, 0) for piece in counted.values())
            # Relative to recorded flat bonuses only. Resistance changes need
            # the character's uncapped value and use a separate damage formula.
            if key in ("life", "armour", "es", "evasion", "mana") and old > 0:
                relative[key] = 100 * delta / old
            result.append(
                [
                    gear._LABEL[key],
                    gear._fmt(old, key),
                    gear._fmt(old + delta, key),
                    gear._fmt(delta, key, True),
                ]
            )
    return {"set": active, "count": len(counted), "rows": result, "relative": relative}


def _preference_order(profile, priorities, slot):
    if priorities:
        return tuple(dict.fromkeys(k for p in priorities for k in gear._PERSONAL_GROUPS.get(p, (p,))))
    if profile == "cyclone":
        return gear._PRIORITY.get(gear._family(slot), ())
    return ()


def _thresholds(items, slot, sheet, numeric, effects):
    """Show break-even requirements even without a sheet. Do not turn them into measured losses."""
    thresholds = []
    active = int(slot[-1]) if slot.startswith(("Weapon", "Offhand")) else sheet.get("weapon_set", 1)
    other = worn(items, active)
    other.pop(slot, None)
    for key in ATTRS:
        change = numeric.get(key, (0, 0, 0))[2]
        if (
            key in effects["projected"]
            or change is None
            or change >= 0
            or any(v != 0 for v in numeric.get(key + "_pct", (0, 0, 0)))
        ):
            continue
        need, name = max(
            (
                (v.get("requirements", {}).get(key, 0), v.get("name", ""))
                for v in other.values()
                if isinstance(v.get("requirements"), dict) and type(v["requirements"].get(key, 0)) is int
            ),
            default=(0, ""),
        )
        if need:
            thresholds.append(
                f"{gear._LABEL[key]} до замены нужна от {need - change:g}, чтобы сохранить «{name}» с требованием {need}."
            )
    for key in RESISTS:
        change = numeric.get(key, (0, 0, 0))[2]
        if (
            key in effects["effective"]
            or change is None
            or change >= 0
            or numeric.get("max_" + key, (0, 0, 0))[2] != 0
        ):
            continue
        cap = sheet.get(key + "_cap", 75)
        thresholds.append(f"{gear._LABEL[key]} от {cap - change:g}% сейчас → {cap}% после замены.")
    spirit = numeric.get("spirit", (0, 0, 0))[2]
    if spirit and spirit < 0 and "free_spirit" not in sheet:
        thresholds.append(f"Для прежнего резервирования нужно от {-spirit:g} свободного духа до замены.")
    return thresholds


def _keep_special(base, candidate, current, slot):
    return (
        candidate["rarity"] == "unique"
        or current["rarity"] == "unique"
        or slot.startswith("Offhand")
        or base["verdict"]
        in {
            "Проверь тип оружия",
            "Проверь второй набор",
            "Проверь парное оружие",
            "Не хватает данных",
            "Проверь уровень",
            "Проверь требования",
        }
    )


def review(candidate, items, slot, level, profile, priorities, sheet, stale, history, *, authored=True):
    old = items.get(slot)
    if old and gear.card_gaps(old):
        # Older or inconsistent records cannot prove the absence of a bonus.
        old = {**old, "partial": True}
        items = {**items, slot: old}
    item = {**candidate, "target_slot": slot}
    base = gear.compare(item, old, level, profile, priorities=priorities, authored=authored)
    if profile == "cyclone" and priorities and old:
        default = gear.compare(item, old, level, profile, authored=authored)
        if _keep_special(default, item, old, slot):
            base = default
    special = slot.startswith(("Flask", "Charm"))
    if not special:
        gaps = {}
        for side, card in (("worn", old), ("find", item)):
            if card and (codes := gear.card_gaps(card)):
                gaps[side] = codes
        base["gaps"] = gaps
        base["incomplete"] = bool(gaps)
    if not old or special or not base["rows"] or not item["identified"] or not old.get("identified", True):
        return base
    current = sheet if not stale else {}
    numeric = gear.changes(item, old)
    state = hero_effects.assess(current, items, slot, item, numeric)
    risks = state["risks"]
    notes = state["notes"]
    effective = state["effective"]
    # The wrong weapon set has its own caps, reservation and attribute bonuses.
    # No break-even values or learned comparison can be inferred from it.
    mismatch = state.get("set_mismatch")
    thresholds = [] if mismatch else _thresholds(items, slot, current, numeric, state)
    order = _preference_order(profile, priorities, slot)
    for key in ATTRS:
        floor = current.get(key + "_min")
        target = state["projected"].get(key)
        if floor and target is not None and target < floor:
            state["requirements"].setdefault(key, {})["skills"] = floor
            risks.append(
                f"{gear._LABEL[key]} после замены {target:g}. Для твоих умений нужно хотя бы {floor}."
            )
    # Use each stat at most once. A resistance lost only from the overcap is a
    # buffer change, not an increase in current incoming damage.
    ranked = list(dict.fromkeys([*order, *numeric]))
    positives = []
    negatives = []
    reserve = []
    unknown = []
    # No elemental contribution on either weapon. Keep the player's chosen
    # label, but never give a single change two slots on the in-game panel.
    duplicate = None
    if "pdps" in numeric and numeric["pdps"] == numeric.get("dps") and numeric["pdps"][2] is not None:
        duplicate = "pdps" if "dps" in order and "pdps" not in order else "dps"
    for k in ranked:
        if k not in numeric or k == duplicate:
            continue
        delta = numeric[k][2]
        if delta is None:
            unknown.append(k)
            # An absent measurement can only be noticed when the other card has it.
            # This gap belongs to this comparison and must not change the saved item.
            if k in gear._CHANCE_HEADERS:
                side = "worn" if numeric[k][0] is None else "find"
                base["gaps"].setdefault(side, []).append(f"missing_{k}")
            continue
        if not delta:
            continue
        if k in effective and not effective[k]:
            reserve.append(k)
            continue
        if k.startswith("max_") and k[4:] in effective and not effective[k[4:]]:
            reserve.append(k)
            continue
        if k in effective and delta * effective[k] < 0:
            # Mixed raw and maximum resistance changes are explained by the hero table.
            continue
        (positives if delta > 0 else negatives).append(k)
    # Treat missing/old metadata as uncertainty. A newer tooltip may expose new effects.
    incomplete = bool(base["gaps"] or unknown)
    gated = bool(item.get("unmet") or (level and item["level"] > level))
    damage = state["damage_pct"]
    dangers = [k for k, v in damage.items() if v > 0]
    losses = bool(negatives or dangers)
    gains = bool(positives or any(v < 0 for v in damage.values()))
    held = _keep_special(base, item, old, slot)
    # A manual sheet may have already proved that the higher requirement is met.
    unknown_requirements = [a for a in item.get("requirements", {}) if a not in state["projected"]]
    if base["verdict"] == "Проверь требования" and not unknown_requirements and not risks:
        held = bool(
            slot.startswith("Offhand") or item.get("rarity") == "unique" or old.get("rarity") == "unique"
        )
    conditionals = _attribute_effects(numeric)
    verdict, tone = base["verdict"], base["tone"]
    lead = ""
    if gated:
        lead = base["reasons"][0]
    elif mismatch:
        verdict, tone, lead = "Другой набор оружия", "warn", mismatch
    elif risks:
        verdict, tone = "Сначала проверь требования", "bad"
        lead = risks[0]
    elif dangers:
        key = max(dangers, key=damage.get)
        verdict, tone = "Потеря защиты", "warn"
        lead = f"Урон {RESIST_LABEL[key]} {number(damage[key])}% при прочих равных."
    elif held:
        lead = next(
            (r for r in base["reasons"] if not r.startswith(("Получишь ", "Потери "))),
            "Сверь особые условия в игре.",
        )
    elif incomplete:
        verdict, tone = "Часть свойств не учтена", "warn"
        lead = "Проверь эффекты, которые не вошли в расчёт."
    elif thresholds and any(k in numeric and (numeric[k][2] or 0) < 0 for k in (*ATTRS, "spirit")):
        verdict, tone, lead = "Проверь запас до замены", "warn", thresholds[0]
    elif gains and losses:
        verdict, tone = "Есть плюсы и потери", "warn"
        loss = next((gear._LABEL[k] for k in negatives if k in order), None)
        gain = next((gear._LABEL[k] for k in positives if k in order), None)
        lead = (
            f"Снизится важное для гайда свойство «{loss}»."
            if loss
            else f"Вырастет «{gain}», но есть потери по другим свойствам."
            if gain
            else "Сравни прирост и потери с приоритетами своего билда."
        )
    elif reserve and not losses and not gains:
        verdict, tone = "Защита сейчас та же", "neutral"
        lead = "Изменится запас или предел сопротивления. Входящий урон этих типов останется прежним."
    elif losses and not gains:
        verdict, tone = "Лучше оставить текущую", "bad"
        lead = "Есть потери без распознанного выигрыша."
    elif gains and not losses:
        if not order:
            verdict, tone = "Прирост по свойствам", "neutral"
            lead = "Укажи приоритеты гайда, чтобы оценить пользу для билда."
        elif any(k in order for k in positives):
            verdict, tone = ("Выше по твоим приоритетам" if priorities else "Похоже на улучшение"), "good"
            lead = "Есть прирост по приоритетам без потерь в сопоставимых свойствах."
        else:
            verdict, tone = "Прирост вне приоритетов", "neutral"
            lead = "По выбранным характеристикам нет подтверждённого выигрыша."
    else:
        lead = "Прямые сопоставимые свойства не изменились."
    # Do not imply that the user meets unmeasured requirements.
    if unknown_requirements and not gated and not mismatch:
        notes.insert(0, "Не проверены требования по характеристикам. Введи показатели героя.")
        if tone == "good" and any(
            item["requirements"][k] > old.get("requirements", {}).get(k, 0) for k in unknown_requirements
        ):
            verdict, tone, lead = "Проверь требования", "warn", notes[0]
    if stale:
        notes.insert(
            0,
            "Снимок устарел. После смены снаряжения, уровня, пассивок или повторного входа обнови показатели.",
        )
        if tone == "good":
            verdict, tone = "Обнови показатели героя", "warn"
            lead = "Снимок устарел. Пока сравниваются только свойства вещей."
    if risks or dangers:
        notes.append("Оценка до возможного отключения других вещей. Их бонусы остаются в расчёте.")
    if incomplete:
        notes.append("Прочерк означает неизвестное значение. Неопределённые эффекты не считаются нулевыми.")
    if "unknown_count" not in old:
        notes.append(
            "Надетая вещь сохранена в предыдущей версии. Скопируй её ещё раз для проверки новых свойств."
        )
    if reserve:
        notes.append("Без изменения действующего сопротивления — " + _summary(reserve, numeric))
        if tone == "good":
            lead = "Есть прирост по приоритетам. Изменение запаса не увеличивает входящий урон."
    if slot.startswith("Weapon"):
        notes.append(
            "Урон оружия в секунду = средний урон удара × атаки в секунду. Скорость уже учтена. Это не урон умения."
        )
    # Use all comparable fields, including those omitted by the old priority heuristic.
    rowmap = {
        k: [gear._LABEL[k], gear._fmt(a, k), gear._fmt(b, k), gear._fmt(d, k, True)]
        for k, (a, b, d) in numeric.items()
    }
    by_order = [
        k for k in dict.fromkeys([*positives, *negatives, *reserve, *unknown, *ranked]) if k in rowmap
    ]
    final_rows = [rowmap[k] for k in by_order if k != duplicate]
    family = gear._family(slot)
    weapon = family == "Weapon1" and item.get("kind") == old.get("kind")
    stronger_needs = [
        key
        for key in unknown_requirements
        if item["requirements"][key] > old.get("requirements", {}).get(key, 0)
        or old.get("stats", {}).get(key, 0) > 0
    ]
    # An equal/lower requirement with no lost enabling bonus is not by itself
    # a reason to refuse learning. Never infer a character's actual attributes.
    restricted = bool(incomplete or stronger_needs or (not weapon and unknown_requirements))
    hard_stop = bool(
        risks
        or gated
        or stale
        or mismatch
        or dangers
        or thresholds
        or (not level and item["level"])
        or (held and base["verdict"] != "Проверь требования")
        or item.get("rarity") == "unique"
        or old.get("rarity") == "unique"
    )
    context = None
    if weapon:
        context = f"{item['kind']}:{slot[-1]}" + (":limited" if restricted else "")
    can_rate = not hard_stop and (not restricted or weapon)
    sample = local_choice.sample(family, numeric, effective, weapon_context=context) if can_rate else {}
    model = local_choice.predict(history, sample) if sample else {}
    directions = [key for key in (*order, *ranked) if key in numeric]
    priority_labels = list(
        dict.fromkeys(gear._LABEL[k] for k in directions if k in order and k in gear._LABEL)
    )
    gain_text = _summary(positives, numeric)
    loss_text = _summary(negatives, numeric)
    reasons = list(
        dict.fromkeys(
            [
                lead,
                *risks,
                *(
                    x
                    for x in base["reasons"]
                    if not x.startswith(("Получишь ", "Потери ", "Не все свойства удалось сравнить"))
                ),
            ]
        )
    )
    return {
        **base,
        "verdict": verdict,
        "tone": tone,
        "lead": lead,
        "rows": final_rows,
        "reasons": reasons,
        "effect": state,
        "totals": _gear_totals(items, slot, sheet.get("weapon_set", 1), numeric),
        "conditional": conditionals,
        "thresholds": thresholds,
        "weapon_change": [
            f"{gear._LABEL[k]}   {number(100 * d / a)}% к прежнему"
            for k, (a, _, d) in numeric.items()
            if k in ("pdps", "dps") and a and d and k != duplicate
        ],
        "gains": gain_text,
        "losses": loss_text,
        "unknown": unknown,
        "incomplete": incomplete,
        "reserve": reserve,
        "markers": priority_labels,
        "personal": model,
        "sample": sample,
        "limited": bool(sample and restricted),
        "check_requirements": stronger_needs,
        "unchecked": unknown_requirements,
        "priority_names": [gear._LABEL[k] for k in order if k in gear._LABEL],
        "plus_keys": positives,
        "minus_keys": negatives,
        "missing_count": len(unknown),
    }
