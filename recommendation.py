"""Turn measured changes and hard constraints into one explicit, explainable action."""

import gear

# A product preference for mixed swaps, not a threshold from game mechanics.
TRADEOFF_MARGIN = 10
_TITLE = {
    "take": ("Надень находку", "Надень новый меч", "good"),
    "keep": ("Оставь надетое", "Оставь свой меч", "neutral"),
    "wait": ("Не могу сравнить", "Не могу сравнить", "warn"),
    "trade": ("Есть обмен", "Есть обмен", "warn"),
    "block": ("Не подходит", "Не подходит", "bad"),
}
_CHECKS = {
    "Другой набор оружия",
    "Проверь тип оружия",
    "Проверь второй набор",
    "Проверь парное оружие",
    "Проверь левую руку",
    "Разные флаконы",
    "Разные типы предметов",
    "Разные слоты",
    "Сравни особые эффекты",
    "Проверь уровень",
    "Проверь эффект",
    "Не хватает данных",
}
_DEFENCE = frozenset((*gear._DEFENCE, *gear._ATTRIBUTES, "spirit", "mana", "mana_pct"))
_MINOR = {"life_on_kill", "mana_on_kill", "life_on_hit", "light_radius_pct"}
_DPS = {"dps", "pdps", "edps"}
_DAMAGE = _DPS | {"aps", "crit"}


def _number(n):
    return f"{n:+.1f}".removesuffix(".0").replace(".", ",") if n else "0"


def _percent(row):
    if not row or row[2] is None or not row[0]:
        return None
    return 100 * row[2] / row[0]


def _damage(rows, primary):
    component = "edps" if primary == "edps" else "pdps"
    p, d = (_percent(rows.get(k)) for k in (component, "dps"))
    parts = []
    if p is not None:
        label = "Стих. урон/с " if component == "edps" else "Физ. урон/с "
        parts.append(label + (f"{_number(p)}%" if p else "тот же"))
    if d is not None and (not parts or rows.get("dps") != rows.get(component)):
        parts.append(("Весь урон/с " if not parts else "весь ") + (f"{_number(d)}%" if d else "тот же"))
    return " · ".join(parts)


def _stat(rows, key, *, end=False):
    text = gear._LABEL[key] + " " + gear._fmt(rows[key][2], key, True).replace("-", "−")
    return text + "." if end and not text.endswith(".") else text


def _names(keys):
    return ", ".join(gear._LABEL[k].lower() for k in keys[:2])


def _benefit(numeric, key, effect):
    """Separate the gain on an item from the resistance actually used by the hero."""
    measured = effect.get("resistances", {})
    if not measured:
        return _stat(numeric, key) + " · потерь по карточке нет"
    kind = key.removeprefix("max_")
    if kind in measured:
        net = effect["effective"][kind]
        return gear._LABEL[kind] + " " + gear._fmt(net, kind, True) + " у героя"
    change = _stat(numeric, key)
    if any(v["limit_after"] < v["limit_before"] for v in measured.values()):
        return change + " · снизится предел сопротивления"
    if any(v["spare_after"] < v["spare_before"] for v in measured.values()):
        return change + " · запас сопротивления снизится"
    return change


def decide(r, new, old, slot, profile, priorities, stale):
    """Оценка по правилам без истории. Окончательный ответ даём после проверок гайда и PoB2."""
    verdict = r["verdict"]
    effect = r.get("effect", {})
    risks = effect.get("risks", [])
    lead = r.get("lead") or next(iter(r.get("reasons", [])), verdict)
    weapon = slot.startswith("Weapon")
    sword = weapon and old and old.get("kind") in ("sword", "sword1", "sword2")
    partial = bool(r.get("incomplete"))
    positives = r.get("plus_keys", [])
    losses = r.get("minus_keys", [])
    numeric = gear.changes(new, old) if old else {}
    keys = tuple(dict.fromkeys(k for p in priorities for k in gear._PERSONAL_GROUPS.get(p, (p,))))
    if not keys and profile == "cyclone":
        keys = gear._PRIORITY.get(gear._family(slot), ())
    selected_dps = next((k for k in keys if k in _DPS), None)
    primary = selected_dps or "dps"
    damage = _damage(numeric, primary) if weapon and old and old.get("kind") == new.get("kind") else ""

    def action(key, reason, *, source="По свойствам", title=None, detail="", predict=False, protect=False):
        simple, blade, tone = _TITLE[key]
        return {
            "action": key,
            "title": title or (blade if sword else simple),
            "why": reason,
            "source": source,
            "tone": tone,
            "detail": detail,
            "damage": damage,
            "allow_prediction": predict,
            "protected": protect,
        }

    if r.get("equip_error"):
        return action("block", lead, source="Требования")
    if not old:
        return action("wait", lead, title="Сначала запомни надетую вещь", source="Нет сравнения")
    if risks:
        return action("block", risks[0], source="Требования", title="Не надевай")
    if any(v > 0 for v in effect.get("damage_pct", {}).values()):
        return action("block", lead, source="Потеря защиты", title="Не надевай")
    if stale and not slot.startswith(("Flask", "Charm")):
        return action("wait", "Обнови показатели героя, чтобы проверить замену.", source="Данные устарели")
    if verdict in _CHECKS:
        return action("wait", lead, source=verdict)
    if r.get("is_flask"):
        if verdict in ("Лучше взять находку", "Находка лучше по цифрам"):
            return action(
                "wait" if partial else "take",
                lead,
                title="Проверь новый флакон" if partial else "Замени флакон",
            )
        return action("keep", lead, title="Оставь свой флакон")
    if r.get("check_requirements"):
        needed = new.get("requirements", {})
        units = {"str": "силы", "dex": "ловкости", "int": "интеллекта"}
        names = ", ".join(f"{needed[k]} {units[k]}" for k in r["check_requirements"])
        return action(
            "wait",
            f"Нужно {names} без старой вещи.",
            source="Не проверено",
            title="Проверь требования",
            detail="В «Показателях героя» укажи характеристики и сопротивления до лимита с надетой вещью.",
        )
    if r.get("thresholds"):
        return action("wait", r["thresholds"][0], source="Проверь запас")
    if not r.get("effect") or not r.get("rows"):
        return action("wait", lead, source=verdict)
    rule = "Твои приоритеты" if priorities else "Trinity Cyclone" if profile == "cyclone" else "По свойствам"
    vital = [k for k in losses if k in _DEFENCE or k == "skills" or k == "melee" or k.endswith("_skills")]
    if vital:
        return action(
            "wait" if partial else "trade" if positives else "keep",
            "Потеряешь важное свойство. " + _stat(numeric, vital[0], end=True),
            source="Защита и умения",
            protect=True,
        )
    if partial:
        unknown = r.get("unknown", [])
        gaps = r.get("gaps", {})
        if gaps.get("find") and gaps.get("worn") == gaps["find"]:
            missing = "На обеих вещах — " + gear.GAP_TEXT[gaps["find"][0]] + "."
        else:
            missing = " ".join(
                f"{label} — {gear.GAP_TEXT[gaps[key][0]]}."
                for key, label in (("worn", "На надетой вещи"), ("find", "У находки"))
                if key in gaps
            )
        if not missing:
            missing = "Не удалось сравнить " + _names(unknown) + "." if unknown else "Проверь свойства."
        gain = _stat(numeric, positives[0], end=True) + " " if positives else ""
        return action(
            "wait",
            gain + missing,
            source="Неполные данные",
        )

    if weapon and numeric.get("dps") and numeric["dps"][2] is not None:
        # APS, physical and elemental damage are already part of total weapon
        # DPS. Compare directions and ratios instead of adding them together.
        basis = numeric.get(primary)
        total = numeric["dps"]
        if not basis or basis[2] is None or total[2] is None or not damage:
            return action("wait", "Не хватает цифр урона на одной из вещей.", source=rule)
        # Every explicit selection matters, even when total DPS is higher.
        # The built-in guide instead ranks physical DPS first.
        if priorities:
            loss = next((k for k in losses if k in keys), None)
            if loss:
                return action("keep", _stat(numeric, loss) + " · твой приоритет", source=rule)
        if total[2] < 0:
            return action("keep", damage, source=rule, detail="Суммарный урон оружия за секунду упадёт.")
        if basis[2] < 0:
            return action("keep", damage, source=rule, detail="Уменьшится приоритетный урон оружия.")
        if priorities and not any(k in keys for k in positives):
            flat = next((k for k in keys if k in numeric and numeric[k][2] == 0), None)
            if flat and len(priorities) == 1:
                value = gear._fmt(numeric[flat][0], flat)
                return action("keep", f"{gear._LABEL[flat]} {value} · прироста нет", source=rule)
            return action("keep", "По выбранным свойствам прироста нет.", source=rule)
        lost = [k for k in losses if k not in _DAMAGE]
        weak = [k for k in losses if k in ("crit", "aps")]
        growth = _percent(basis) or 0
        if not priorities or selected_dps:
            if positives and (lost or weak):
                reason = "Потери — " + _names(lost + weak) + ". "
                if any(k not in _MINOR for k in lost):
                    return action("trade", damage, detail=reason, source=rule)
                if growth < TRADEOFF_MARGIN:
                    return action(
                        "keep",
                        damage,
                        detail=f"При потере свойства «{_names(lost + weak)}» нужен прирост от {TRADEOFF_MARGIN}%.",
                        source=rule,
                        predict=basis[2] > 0,
                    )
                return action(
                    "trade",
                    damage,
                    source=rule,
                    detail=reason + "Сверь урон основного умения до и после замены.",
                    predict=True,
                )
            if basis[2] > 0:
                return action(
                    "take",
                    damage,
                    source=rule,
                    detail="Приоритетный урон растёт без потери общего урона оружия.",
                )
        if basis[2] == 0 and total[2] == 0 and not any(k in positives for k in keys):
            return action("keep", damage, source=rule, detail="Нового выигрыша по главным свойствам нет.")

    gain = next((k for k in positives if k in keys), None)
    loss = next((k for k in losses if k in keys), None)
    if not positives:
        if r.get("reserve") and not losses:
            return action("keep", "Действующее сопротивление не изменится.", source="Защита")
        return action(
            "keep",
            ("Станет ниже. " + _stat(numeric, losses[0], end=True))
            if losses
            else "По известным свойствам выигрыша нет.",
            source=rule,
        )
    if not losses:
        if not keys or gain:
            return action(
                "take",
                _benefit(numeric, gain or positives[0], effect),
                source=rule,
            )
        return action(
            "keep",
            "По твоим приоритетам прироста нет. " + _stat(numeric, positives[0], end=True),
            source=rule,
        )
    if gain and not loss and all(k in _MINOR for k in losses):
        return action(
            "trade", _stat(numeric, gain, end=True) + " Снизится " + _names(losses) + ".", source=rule
        )
    if loss and not gain:
        return action("keep", "Снизится " + _names([loss]) + " по твоему выбору.", source=rule)
    return action(
        "trade",
        _stat(numeric, gain or positives[0]) + " · " + _stat(numeric, loss or losses[0], end=True),
        source=rule,
        predict=True,
    )


def resolve(result, *, sword=False):
    """Keep the rule available for comparison. A recorded choice is never a prediction."""
    rule = result["rule"] = result["decision"].copy()
    info = result.get("personal")
    if not info or result.get("limited") or rule["action"] in ("block", "wait"):
        return
    if rule.get("protected"):
        return
    vote = info["vote"]
    if vote is not None:
        take = vote
        source = "Прошлая замена" if info["automatic"] else "Твой выбор"
        title = "Ты выбрал новую вещь" if take else "Ты выбрал надетую вещь"
        tone = "neutral"
    elif info["direction"] and rule.get("allow_prediction"):
        take = info["direction"] > 0
        source = "Личная модель"
        simple, blade, tone = _TITLE["take" if take else "keep"]
        title = blade if sword else simple
    else:
        return
    assessment = {"take": "лучше находка", "keep": "лучше надетая вещь", "trade": "есть обмен"}
    basis = rule["source"] + " ·" if result.get("model") else "По правилам"
    detail = f"{basis} {assessment[rule['action']]}."
    if rule["detail"]:
        detail += " " + rule["detail"]
    result["decision"] = {
        **rule,
        "action": "take" if take else "keep",
        "source": source,
        "title": title,
        "tone": tone,
        "detail": detail,
        "recorded": vote is not None,
        "personalized": True,
    }
