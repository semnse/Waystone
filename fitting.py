"""Compare outcomes of legal swaps, without changing any equipment."""

import re

import affix_language
import gear
import journey as j
import preferences
import swap

RINGS = ("Ring1", "Ring2")


def goal_keys(planned, slot):
    """Recognise slot-specific stat lines, never make a sample roll a required floor."""
    keys = []
    for row in planned:
        if row.get("slot") != slot or not row.get("active"):
            continue
        for text in row.get("stats", []):
            line = affix_language.to_english(text)
            keys.extend(preferences.suggest([{"active": True, "stats": [line]}]))
            # The planner exports some examples without a "to Attacks" suffix.
            # This is a goal, never a value to add to the actual character.
            if re.fullmatch(r"adds \d+ to \d+ physical damage", line, re.IGNORECASE):
                if slot in RINGS or slot == "Gloves1":
                    keys.append("flat_phys")
                elif slot.startswith("Weapon"):
                    keys.append("pdps")
            stats = {}
            if gear._modifier(stats, gear._normal(line), slot):
                keys.extend(stats)
    return list(dict.fromkeys(k for k in keys if k in gear._LABEL))


def guide_check(result, item, old, slot, planned, skill):
    decision = result["decision"]
    goals = goal_keys(planned, slot)
    if goals:
        present = [k for k in goals if item["stats"].get(k, 0) > 0]
        result["guide_line"] = (f"План {skill} · " if skill else "Гайд · ") + ", ".join(
            gear._LABEL[k].lower() for k in goals[:3]
        )
        result["guide_line"] += f" · совпало {len(present)} из {len(goals)}"
        result["guide_keys"] = goals
    if decision["action"] == "wait" and result.get("thresholds") and not result.get("check_requirements"):
        decision["title"] = "Проверь запас"
    goal_names = {gear._normal(p["name"]) for p in planned if p["active"] and p["slot"] == slot}
    if not old or decision["action"] == "block":
        if (
            item.get("rarity") == "unique"
            and gear._normal(item["name"]) in goal_names
            and result.get("equip_error")
            and item.get("identified")
        ):
            decision.update(title="Забери на потом", source="Вещь из гайда")
        return
    if gear._normal(old["name"]) == gear._normal(item["name"]):
        return
    guard = ""
    if slot == "Boots1" and skill == "Cyclone" and j.wake({slot: old}):
        guard = "Для Cyclone проверь другой источник заряженной земли."
    elif old.get("rarity") == "unique" and gear._normal(old["name"]) in goal_names:
        guard = "Снимаешь уникальную вещь из гайда. Проверь, чем заменишь её эффект."
    if guard:
        result["guide_guard"] = guard
        decision.update(action="wait", title="Проверь связку", why=guard, source="Гайд", tone="warn")
        result["sample"] = {}
        result["personal"] = {}


def model_card(item):
    """Generate PoB input only from the parsed base and validated modifiers."""
    if not item.get("identified") or item.get("incomplete_mods") or item.get("unmet"):
        return ""
    card, lines, hints = affix_language.prepare(item)
    base = card["base"]
    if not base or re.search("[а-яА-ЯёЁ]", base) or any(re.search("[а-яА-ЯёЁ]", x) for x in lines):
        return ""
    if not lines and item["stats"]:
        return ""
    implicit, explicit = [], []
    for line, hint in zip(lines, hints, strict=True):
        kind = hint.get("kind")
        if kind in ("rune", "enchant", "desecrated"):
            return ""
        (implicit if kind == "implicit" else explicit).append(gear._ROLL.sub("", line))
    rarity = card["rarity"]
    raw = ["Rarity: " + rarity.upper()]
    if rarity in ("rare", "unique"):
        raw.append("Waystone Find" if rarity == "rare" else item["name"])
    raw.extend(
        [
            base,
            f"Item Level: {card['item_level']}",
            f"Quality: {item.get('quality', 0)}",
            f"Implicits: {len(implicit)}",
            *implicit,
            *explicit,
        ]
    )
    if item.get("corrupted"):
        raw.append("Corrupted")
    return "\n".join(raw)


def other_ring(slot):
    return "Ring2" if slot == "Ring1" else "Ring1"


def risk(result):
    if result.get("model_risk"):
        return result["model_risk"]
    effect = result.get("effect", {})
    damage = effect.get("damage_pct", {})
    if result.get("equip_error"):
        return result["equip_error"]
    if effect.get("risks"):
        return effect["risks"][0]
    if any(n > 0 for n in damage.values()):
        key = max(damage, key=damage.get)
        return f"входящий урон {swap.RESIST_LABEL[key]} {swap.number(damage[key])}%"
    return ""


def best_ring(results, item, items, goal="damage"):
    """Only promote a clear improvement. Preserve the initial choice on ties."""
    if all(results[k].get("model") for k in RINGS):
        allowed = [k for k in RINGS if not risk(results[k])]
        if len(allowed) == 1:
            return allowed[0]
    # Voting on a pair must not redirect the next F5 to the other ring.
    viable = [
        slot
        for slot in RINGS
        if not risk(results[slot])
        and results[slot].get("rule", results[slot]["decision"])["action"] == "take"
    ]
    if len(viable) == 1:
        return viable[0]
    if all(results[k].get("thresholds") and results[k]["decision"]["action"] == "wait" for k in RINGS):
        # Suggest which ring to CHECK. Compare like-for-like losses only.
        changes = [gear.changes(item, items[k]) for k in RINGS]
        losses = []
        for key in (*swap.RESISTS, *swap.ATTRS, "spirit"):
            left, right = (x.get(key, (0, 0, 0))[2] for x in changes)
            if left is None or right is None:
                return None
            losses.append(min(0, right) - min(0, left))
        if min(losses) >= 0 and max(losses) > 0:
            return "Ring2"
    if len(viable) == 2:
        if all(results[k].get("model") for k in RINGS):

            def rank(k):
                model = results[k]["model"]
                values = (model["damage"], model["defence"])
                return values[::-1] if goal == "defence" else values

            return max(viable, key=rank)
        for key in results["Ring1"].get("guide_keys", []):
            if key not in results["Ring2"].get("guide_keys", []):
                continue
            if all(not items[slot].get("partial") for slot in RINGS):
                first, second = (items[slot]["stats"].get(key, 0) for slot in RINGS)
                if first != second:
                    return "Ring1" if first < second else "Ring2"
        # If replacing II gives at least the same gain on every measured
        # property, prefer it. Never add unrelated units into one item score.
        a, b = (gear.changes(item, items[slot]) for slot in RINGS)
        differences = []
        for k in a.keys() | b.keys():
            left, right = a.get(k, (0, 0, 0))[2], b.get(k, (0, 0, 0))[2]
            if left is None or right is None:
                return None
            differences.append(right - left)
        if differences and min(differences) >= 0 and max(differences) > 0:
            return "Ring2"
    return None


def describe_ring(slot, results):
    result = results[slot]
    decision = result["decision"]
    if decision["action"] == "wait" and result.get("thresholds") and not result.get("model"):
        decision["title"] = "Проверь кольцо " + ("II" if slot == "Ring2" else "I")
        other = other_ring(slot)
        if results[other].get("losses"):
            result["alternative_risk"] = f"{j.SLOTS[other]} · " + results[other]["losses"].replace(" -", " −")
        return
    if result.get("rule", decision)["action"] != "take":
        return
    if not decision.get("recorded"):
        decision["title"] = "Надень вместо кольца " + ("II" if slot == "Ring2" else "I")
    other = other_ring(slot)
    warning = risk(results[other])
    if warning:
        result["alternative_risk"] = f"{j.SLOTS[other]} · {warning}"


ELEMENTS = {"Fire": "огню", "Cold": "холоду", "Lightning": "молнии", "Chaos": "хаосу"}
MAX_HITS = {
    "Physical": "физический",
    "Fire": "огнём",
    "Cold": "холодом",
    "Lightning": "молнией",
    "Chaos": "хаосом",
}


def percent(before, after):
    if before is None or after is None or before <= 0:
        return None
    return round(100 * (after / before - 1), 2)


def signed(value):
    return swap.number(value).replace("-", "−")


def mana_note(stats):
    cost = stats.get("ManaPerSecondCost")
    regen = stats.get("ManaRegenRecovery")
    if cost is None or regen is None or cost <= 0 or regen >= cost:
        return ""
    extra = stats.get("ManaLeechRateTotal")
    leech = f" Похищение по модели {extra:.1f}/с." if extra is not None else ""
    return (
        f"Мана · расход {cost:.1f}/с, восстановление {regen:.1f}/с. "
        f"Одной регенерации не хватает на {cost - regen:.1f}/с.{leech} Учитывай фласку."
    )


def apply_model(result, item, slot, reply, goal="damage"):
    """Prefer risks to any gain. Compare only the selected skill and its current form."""
    data = reply.get("slots", {}).get(slot)
    if not data:
        return
    base, after = reply["base"], data["after"]
    key = "AverageDamage" if reply["average"] else "CombinedDPS"
    unit = "за удар" if reply["average"] else "в секунду"
    damage = percent(base.get(key), after.get(key))
    if damage is None:
        return
    hits = {}
    for kind in MAX_HITS:
        name = kind + "MaximumHitTaken"
        delta = percent(base.get(name), after.get(name))
        if delta is not None:
            hits[kind] = delta
    worst = min(hits.values(), default=0)
    defence = percent(base.get("TotalEHP"), after.get("TotalEHP"))
    if defence is None:
        defence = worst
    life = after.get("Life", 0) - base.get("Life", 0)
    speed = percent(base.get("MovementSpeedMod"), after.get("MovementSpeedMod")) or 0
    skill = reply["skill"]
    headline = f"{skill} · урон {unit} {signed(damage)}%" if damage else f"{skill} · урон {unit} прежний"
    changes = [headline]
    if life:
        changes.append("здоровье " + signed(life))
    if speed:
        changes.append("скорость бега " + signed(speed) + "%")
    if hits:
        kind = min(hits, key=lambda k: hits[k])
        if hits[kind]:
            changes.append("макс. удар " + MAX_HITS[kind] + " " + signed(hits[kind]) + "%")
    result["model"] = {
        "before": base,
        "after": after,
        "skill": skill,
        "key": key,
        "unit": unit,
        "damage": damage,
        "defence": defence,
        "hits": hits,
        "complete_pair": data.get("partial") is False and not item.get("partial"),
        "summary": " · ".join(changes),
    }
    result.pop("model_risk", None)
    warning = risk(result)
    for attr, label in (("Str", "силы"), ("Dex", "ловкости"), ("Int", "интеллекта")):
        need = item.get("requirements", {}).get(attr.lower(), 0)
        available = (data.get("without") or {}).get(attr)
        if need and available is not None and available < need:
            warning = warning or f"Без старой вещи {available:g} {label}, нужно {need}."
        if after.get(attr, 0) < after.get("Req" + attr, 0):
            warning = warning or f"Останется {after.get(attr, 0):g} {label}, нужно {after['Req' + attr]:g}."
    # Some older snapshots have an estimated campaign reward. An existing
    # shortfall that stays exactly the same is not a new cost of the swap.
    old_spirit = base.get("SpiritUnreserved")
    new_spirit = after.get("SpiritUnreserved")
    uncertain_spirit = (
        old_spirit is not None
        and old_spirit < 0
        and (
            new_spirit is None
            or old_spirit < new_spirit < 0
            or (old_spirit == new_spirit and data.get("partial") is None)
        )
    )
    if new_spirit is not None and new_spirit < 0 and (old_spirit is None or new_spirit < old_spirit):
        warning = warning or "Не хватит духа для поддержания умений."
    if old_spirit is not None and old_spirit < 0 and new_spirit == old_spirit:
        result["model"]["spirit_note"] = (
            f"Свободный дух по PoB2 {signed(old_spirit)} до и после. Исходный дефицит от замены не меняется."
        )
    for kind, label in ELEMENTS.items():
        stat = kind + "Resist"
        if stat in after and stat in base and after[stat] < base[stat]:
            warning = warning or f"Сопротивление {label} {base[stat]:g}% → {after[stat]:g}%."
    if damage <= -100:
        warning = warning or f"Умение {skill} теряет урон. Проверь совместимость."
    if (
        result.get("equip_error")
        or result.get("effect", {}).get("risks")
        or result.get("effect", {}).get("set_mismatch")
    ):
        return
    if warning:
        action, title, why = "block", "Не надевай", warning
        result["model_risk"] = warning
    elif uncertain_spirit:
        action, title, why = (
            "wait",
            "Пока не меняй",
            "PoB2 не подтверждает достаточный запас духа после замены.",
        )
    elif (
        data.get("partial")
        or item.get("partial")
        # An imported card may be incomplete locally even when PoB2 verified
        # every line on the original. This never unlocks local learning.
        or (result.get("incomplete") and data.get("partial") is not False)
        or item.get("rarity") == "unique"
        or result.get("verdict")
        in (
            "Проверь тип оружия",
            "Проверь второй набор",
            "Проверь парное оружие",
            "Проверь левую руку",
            "Разные типы предметов",
        )
        or result.get("guide_guard")
    ):
        action, title, why = (
            "wait",
            "Не могу сравнить",
            result.get("guide_guard") or "PoB2 не учитывает часть эффектов этой пары.",
        )
    elif damage < 0 and defence > 0 and worst >= 0 and speed >= 0:
        prefer_defence = goal == "defence"
        action = "take" if prefer_defence else "keep"
        title = "Надень для защиты" if prefer_defence else "Сохрани урон"
        why = f"{headline} · эфф. здоровье {signed(defence)}%"
        result["model"]["summary"] = why
    elif (worst < 0 or damage < 0 or speed < 0 or defence < 0) and (damage > 0 or defence > 0 or speed > 0):
        action, title, why = "trade", "Есть обмен", "Прирост требует уступки. Сверь изменения ниже."
    elif damage > 0 or defence > 0 or speed > 0 or life > 0 and worst >= 0 and damage >= 0:
        action, title, why = "take", "Надень находку", changes[0]
    else:
        action, title, why = "keep", "Оставь надетое", changes[0]
    if action in ("wait", "block", "trade"):
        result["sample"] = {}
        result["personal"] = {}
    result["decision"] = {
        "action": action,
        "title": title,
        "why": why,
        "source": "PoB2 · " + skill,
        "detail": "",
        "damage": "",
        "tone": {"block": "bad", "take": "good", "wait": "warn", "trade": "warn"}.get(action, "neutral"),
    }
