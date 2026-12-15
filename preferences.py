"""Личные приоритеты для сравнения вещей. Без доступа к профилю и игре."""

import re

OPTIONS: dict[str, str] = {
    "life": "Здоровье",
    "mana": "Мана",
    "spirit": "Дух",
    "regen": "Регенерация здоровья",
    "fire": "Сопр. огню",
    "cold": "Сопр. холоду",
    "lightning": "Сопр. молнии",
    "chaos": "Сопр. хаосу",
    "armour": "Броня",
    "evasion": "Уклонение",
    "es": "Энергетический щит",
    "block": "Шанс блока",
    "str": "Сила",
    "dex": "Ловкость",
    "int": "Интеллект",
    "accuracy": "Меткость",
    "move_speed": "Скорость бега",
    "attack_speed": "Скорость атаки",
    "crit": "Шанс крит. удара",
    "dps": "Весь урон/с оружия",
    "pdps": "Физ. урон/с оружия",
    "edps": "Стих. урон/с оружия",
    "skills": "Ур. всех умений",
    "melee": "Ур. умений ближнего боя",
    "cast_speed": "Скорость сотворения чар",
    "spell_pct": "Урон от чар",
    "spell_skills": "Ур. чар",
    "projectile_skills": "Ур. умений снарядов",
    "minion_skills": "Ур. умений приспешников",
    "attack_pct": "Урон от атак",
    "projectile_pct": "Урон снарядов",
    "minion_pct": "Урон приспешников",
    "mana_regen": "Регенерация маны",
    "crit_bonus": "Бонус крит. урона",
    "elemental_pct": "Урон от стихий",
    "spell_crit_pct": "Шанс крита чарами",
}


def clean(keys) -> list[str]:
    """Оставить только известные ключи в порядке первого выбора."""
    if not isinstance(keys, (list, tuple)):
        return []
    return list(dict.fromkeys(key for key in keys if isinstance(key, str) and key in OPTIONS))


def mode(profile, keys, inherited=False):
    if keys:
        return "Прежние настройки" if inherited else "Личные приоритеты"
    return "Cyclone" if profile == "cyclone" else "Общие правила"


def describe(profile, keys, inherited=False):
    """Describe the comparison rules without claiming they override risks or PoB2."""
    if keys:
        stats = " → ".join(OPTIONS[k] for k in keys[:3])
        more = f" и ещё {len(keys) - 3}" if len(keys) > 3 else ""
        return f"{mode(profile, keys, inherited)} · {stats}{more}"
    if profile == "cyclone":
        return "Встроенные правила Cyclone · для оружия важнее физический урон/с"
    return "Общие правила · для оружия учитывается суммарный урон/с"


# Полные названия свойств. Совпадения по отдельным словам дают ложные
# подсказки для «не нужно здоровье», Life Flask, Life on Kill и т. п.
_NAMES = {
    "life": "life|max life|maximum life|жизнь|максимум жизни|максимум здоровья|"
    "максимуму жизни|максимуму здоровья",
    "mana": "mana|max mana|maximum mana|максимум маны|максимуму маны",
    "spirit": "spirit|духу",
    "regen": "life regen|life regeneration|life regeneration per second|регенерация жизни|здоровье/с",
    "armour": "armour|armor|броне",
    "evasion": "evasion|evasion rating|уклонению",
    "es": "es|energy shield|maximum energy shield|энергощит|максимуму энергетического щита",
    "block": "block chance|chance to block|шанс блокировать|шанс заблокировать",
    "str": "strength|str|силе",
    "dex": "dexterity|dex|ловкости",
    "int": "intelligence|int|интеллекту",
    "accuracy": "accuracy|accuracy rating|меткости",
    "move_speed": "movement speed|move speed|скорость передвижения|скорость перемещения|"
    "скорости передвижения|скорости перемещения",
    "attack_speed": "attack speed|attacks per second|aps|скорость атак|скорости атаки|"
    "скорости атак|атак в секунду",
    "crit": "critical hit chance|critical strike chance|crit chance|шанс критического удара|"
    "шанс крит. попадания",
    "dps": "dps|weapon dps|total dps|damage per second|урон/с|урон в секунду|урон оружия в секунду",
    "pdps": "pdps|physical dps|physical damage per second|физический урон/с|физический урон в секунду",
    "edps": "edps|elemental dps|elemental damage per second|стихийный урон/с|"
    "стихийный урон в секунду|урон от стихий в секунду",
    "skills": "level of all skills|level of all skill gems|уровень всех умений|"
    "уровню всех умений|уровню всех камней умений",
    "melee": "level of all melee skills|level of all melee skill gems|уровень всех умений ближнего боя|"
    "уровню всех умений ближнего боя|уровню всех камней умений ближнего боя",
    "cast_speed": "cast speed|скорости сотворения чар|скорость произнесения заклинаний",
    "spell_pct": "spell damage|more spell damage|урона от чар|урон чар|урон от заклинаний",
    "spell_skills": "level of all spell skills|level of all spell skill gems|"
    "уровню всех умений чар|уровню всех камней умений чар|уровень всех умений чар",
    "projectile_skills": "level of all projectile skills|level of all projectile skill gems|"
    "уровню всех умений снарядов|уровню всех камней умений снарядов",
    "minion_skills": "level of all minion skills|level of all minion skill gems|"
    "уровню всех умений приспешников|уровню всех камней умений приспешников",
    "attack_pct": "attack damage|урона от атак|урон атаками",
    "projectile_pct": "projectile damage|урона снарядов|урон от снарядов",
    "minion_pct": "minion damage|урона приспешников",
    "mana_regen": "mana regeneration|mana regeneration rate|mana regen|скорости регенерации маны",
    "crit_bonus": "critical damage bonus|бонус критического урона|бонуса критического урона",
    "elemental_pct": "elemental damage|стихийный урон|урона от стихий",
    "spell_crit_pct": "critical hit chance for spells|critical strike chance for spells|"
    "шанс критического удара для чар|шанса критического удара для чар",
}
_LOOKUP: dict[str, tuple[str, ...]] = {label.casefold(): (key,) for key, label in OPTIONS.items()}
_LOOKUP.update({name: (key,) for key, names in _NAMES.items() for name in names.split("|")})
_ELEMENTS = ("fire", "cold", "lightning")
for name in (
    "elemental resistances",
    "all elemental resistances",
    "elemental resists",
    "сопротивления стихиям",
    "сопротивление всем стихиям",
    "сопротивлению всем стихиям",
    "сопротивления всем стихиям",
    "сопротивлениям всем стихиям",
    "всем сопротивлениям стихиям",
):
    _LOOKUP[name] = _ELEMENTS
for name in ("resistances", "all resistances", "resists", "сопротивления", "все сопротивления"):
    _LOOKUP[name] = (*_ELEMENTS, "chaos")
for name in ("all attributes", "все характеристики", "всем характеристикам", "всем атрибутам"):
    _LOOKUP[name] = ("str", "dex", "int")
_RESISTS = {"огню": "fire", "холоду": "cold", "молнии": "lightning", "хаосу": "chaos"}


def _match(raw: str) -> tuple[str, ...]:
    text = " ".join(raw.casefold().replace("ё", "е").split()).strip("•· .")
    text = re.sub(r"^\+?(?:\d+(?:[.,]\d+)?|#)%? (?:to |ко? |increased |увеличение |повышение )?", "", text)
    if text in _LOOKUP:
        return _LOOKUP[text]
    # Парные сопротивления обозначаются общим словом в начале или в конце.
    match = re.fullmatch(r"(.+) (?:resistances?|resists?|res)", text)
    if match:
        parts = match[1].split(" and ")
        if all(p in _RESISTS.values() for p in parts):
            return tuple(parts)
    match = re.fullmatch(r"сопротивлени(?:е|я|ю|ям) (.+)", text)
    if match:
        parts = match[1].split(" и ")
        if all(p in _RESISTS for p in parts):
            return tuple(_RESISTS[p] for p in parts)
    return ()


def suggest(planned: list[dict]) -> list[str]:
    """Предложить явные свойства активных вещей из advice()['gear'], сохранив их порядок."""
    found = []
    for item in planned:
        if not isinstance(item, dict) or item.get("active") is not True:
            continue
        stats = item.get("stats")
        if not isinstance(stats, list):
            continue
        for line in stats:
            if not isinstance(line, str) or len(line) > 512:
                continue
            # Учитываем перечисление только если вся строка состоит из знакомых свойств.
            groups = [_match(part) for part in re.split(r"\s+/\s+|[,;]\s+", line)]
            if all(groups):
                for group in groups:
                    found.extend(group)
    return clean(found)
