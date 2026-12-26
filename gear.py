"""Разбор Ctrl+C PoE 2 и локальное сравнение двух вещей. Ввода-вывода нет.

Уровень, требования и итоговые свойства читаются с карточки. Местные
модификаторы оружия и защиты уже входят в её числовые заголовки.
Приоритеты cyclone взяты из раздела Stat Priority for Rares у Ronarray:
https://mobalytics.gg/poe-2/builds/cyclone-duelist-build-leveling-starter
"""

import re
import unicodedata

import affix_language
import flasks
import preferences

_CLASSES = {
    # Род предмета, тип слота, варианты строки Item Class / Класс предмета.
    "ring": ("Ring1", "rings|ring|кольца|кольцо"),
    "amulet": ("Amulet1", "amulets|amulet|амулеты|амулет"),
    "belt": ("Belt1", "belts|belt|пояса|пояс|ремни"),
    "helm": ("Helm1", "helmets|helmet|helms|шлемы|шлем"),
    "body": (
        "BodyArmour1",
        "body armours|body armour|body armors|body armor|нательные доспехи|нательный доспех",
    ),
    "gloves": ("Gloves1", "gloves|перчатки"),
    "boots": ("Boots1", "boots|обувь|сапоги"),
    "life_flask": ("Flask1", "life flasks|life flask|флаконы жизни|флаконы здоровья"),
    "mana_flask": ("Flask1", "mana flasks|mana flask|флаконы маны"),
    "charm": ("Charm1", "charms|charm|обереги|оберег"),
    "shield": ("Offhand1", "shields|shield|щиты|щит"),
    "buckler": ("Offhand1", "bucklers|buckler|баклеры|баклер"),
    "quiver": ("Offhand1", "quivers|quiver|колчаны|колчан"),
    "focus": ("Offhand1", "foci|focus|focuses|фокусы|фокус"),
    "targe": ("Offhand1", "targes|targe|тарчи|тарч"),
    "tower_shield": ("Offhand1", "tower shields|tower shield|башенные щиты|башенный щит"),
    "sword2": (
        "Weapon1",
        "two hand swords|two handed swords|two hand sword|two handed sword|двуручные мечи|двуручный меч",
    ),
    "sword1": (
        "Weapon1",
        "one hand swords|one handed swords|one hand sword|one handed sword|одноручные мечи|одноручный меч",
    ),
    "sword": ("Weapon1", "swords|sword|мечи|меч"),
    "dagger": ("Weapon1", "daggers|dagger|knives|кинжалы|кинжал|ножи"),
    "spear": ("Weapon1", "spears|spear|копья|копье"),
    "bow": ("Weapon1", "bows|bow|луки|лук"),
    "crossbow": ("Weapon1", "crossbows|crossbow|самострелы|арбалеты"),
    "quarterstaff": ("Weapon1", "quarterstaves|quarterstaff|боевые посохи|боевой посох"),
    "staff": ("Weapon1", "staves|staff|посохи|посох"),
    "wand": ("Weapon1", "wands|wand|жезлы|жезл"),
    "sceptre": ("Weapon1", "sceptres|scepters|sceptre|скипетры|скипетр"),
    "talisman": ("Weapon1", "talismans|talisman|талисманы"),
    "mace1": ("Weapon1", "one hand maces|one handed maces|одноручные булавы|одноручные дробящие"),
    "mace2": ("Weapon1", "two hand maces|two handed maces|двуручные булавы|двуручные дробящие"),
    "axe1": ("Weapon1", "one hand axes|one handed axes|одноручные топоры"),
    "axe2": ("Weapon1", "two hand axes|two handed axes|двуручные топоры"),
    "claw": ("Weapon1", "claws|когти"),
    "flail": ("Weapon1", "flails|цепы"),
}
# _CLASSES is also the list of valid equipment targets for F6/import.
# Loot-only types must not be assigned an arbitrary equipment slot.
LOOT_ONLY = {
    "trap": ("Trap", "traps|trap|ловушки|ловушка"),
    "jewel": ("Jewel", "jewels|jewel|самоцветы|самоцвет"),
}
_CLASS_INDEX = {
    alias: (kind, slot)
    for kind, (slot, names) in (_CLASSES | LOOT_ONLY).items()
    for alias in names.split("|")
}
DUAL_WIELD = frozenset({"dagger", "sword1", "mace1", "axe1"})
_RARITY = {
    "normal": "normal",
    "обычный": "normal",
    "обычная": "normal",
    "magic": "magic",
    "волшебный": "magic",
    "магический": "magic",
    "волшебная": "magic",
    "rare": "rare",
    "редкий": "rare",
    "редкая": "rare",
    "unique": "unique",
    "уникальный": "unique",
    "уникальная": "unique",
}
_CLASS_HEADER = re.compile(
    r"(?:item class|класс предмета|класс предметов):\s*([a-zа-яё -]{2,60})", re.IGNORECASE
)
_RARITY_HEADER = re.compile(r"(?:rarity|редкость):\s*([a-zа-яё]+)", re.IGNORECASE)
_ITEM_LEVEL = re.compile(r"(?:item level|уровень предмета):\s*(\d{1,3})", re.IGNORECASE)
_UNMET = re.compile(r"\((?:unmet|не выполнено|не соблюдено|недостаточно|не выполнены)\)")
_NUMBER = r"[+-]?\d{1,6}(?:[.,]\d{1,4})?"
_ROLL = re.compile(r"(?<=\d)\(" + _NUMBER + r"(?:-" + _NUMBER + r")?\)")
_TAG = re.compile(r" ?\((?:[a-zа-яё -]+)\)")
_FORMAT_ERROR = "Скопируйте один предмет в PoE 2 через Ctrl+C. Нужен текст на русском или английском."


def _normal(text):
    return text.casefold().replace("ё", "е").replace("’", "'")


def _number(raw):
    value = float(raw.replace(",", "."))
    return int(value) if value.is_integer() else value


_REQ_LABELS = {
    "level": "level|уровень|ур",
    "str": "str|strength|сил|сила|силы",
    "dex": "dex|dexterity|ловк|ловкость|ловкости",
    "int": "int|intelligence|инт|интеллект|интеллекта",
}


def _requirements(lines, gaps=None):
    """Поддерживает Requires: Level 14, 20 (unmet) Str и старую запись по строкам."""
    required, unmet = {}, []
    for line in lines:
        if not re.match(
            r"^(?:requires?\b|requirements?\b|требу(?:ет|ют)ся\b|требования\b|"
            r"(?:level|str|dex|int|strength|dexterity|intelligence|уровень|сил\w*|ловк\w*|инт\w*)\s*:)",
            line,
        ):
            continue
        line = re.sub(r"^(?:requirements?|requires?|требу(?:ет|ют)ся|требования)\b\s*:?\s*", "", line)
        if not line:
            continue
        for part in re.split(r"[,;]", line):
            clean = _TAG.sub("", part).strip()
            for key, names in _REQ_LABELS.items():
                match = re.fullmatch(
                    rf"(?:{names})\.?\s*:?\s*(\d{{1,4}})|(\d{{1,4}})\s*(?:{names})\.?", clean
                )
                if match:
                    required[key] = int(match[1] or match[2])
                    if _UNMET.search(part):
                        unmet.append(key)
                    break
            else:
                if gaps is not None:
                    gaps.append("requirements")
    return required.pop("level", 0), required, unmet


_PROPS = {
    "armour": "armour|armor|броня",
    "evasion": "evasion rating|evasion|уклонение",
    "es": "energy shield|энергетический щит",
    "spirit": "spirit|дух",
    "aps": "attacks per second|атак в секунду|атаки в секунду",
    "crit": "critical hit chance|critical strike chance|шанс крит. попадания|шанс критического удара",
    "block": "chance to block|block chance|шанс блока|шанс блокировать|шанс заблокировать",
}
_DAMAGE = {
    "phys": "physical damage|физический урон",
    "fire": "fire damage|урон от огня",
    "cold": "cold damage|урон от холода",
    "lightning": "lightning damage|урон от молнии",
    "elem": "elemental damage|урон от стихий|стихийный урон",
    "chaos": "chaos damage|урон хаосом",
}
_PROP_KEYS = {alias: key for key, names in (_PROPS | _DAMAGE).items() for alias in names.split("|")}
_HEADER_TAG = re.compile(
    r" ?\((?:augmented|повышено|изменено|увеличено|усилено|fire|cold|lightning|chaos|"
    r"огонь|холод|молния|хаос)\)"
)


def _properties(lines, slot, kind=None, flask_bonuses=None, gaps=None):
    if slot == "Flask1":
        return flasks.headers((_HEADER_TAG.sub("", line) for line in lines), kind, flask_bonuses)
    stats, damage = {}, {}
    bad_header = False
    bad_damage = False
    for line in lines:
        line = _HEADER_TAG.sub("", line)
        label, _, value = line.partition(":")
        key = _PROP_KEYS.get(label.strip())
        value = value.strip()
        if key in _PROPS:
            if re.fullmatch(_NUMBER + "%?", value):
                stats[key] = _number(value.rstrip("%"))
            else:
                bad_header = True
        elif key in _DAMAGE and slot == "Weapon1":
            for pair in value.split(","):
                match = re.fullmatch(r"(\d{1,6})\s*(?:-|to|до)\s*(\d{1,6})", pair.strip())
                if match and int(match[1]) <= int(match[2]):
                    damage[key] = damage.get(key, 0) + (int(match[1]) + int(match[2])) / 2
                else:
                    bad_damage = True
        elif slot == "Charm1":
            duration = re.search(
                rf"(?:over|за|lasts|длится|длительность:) ({_NUMBER}) (?:seconds?|сек\w*)", line
            )
            if duration:
                stats["seconds"] = _number(duration[1])
            charges = re.search(r"(?:consumes|расходует|использует) (\d{1,4}) (?:of|из) (\d{1,4})", line)
            if charges and int(charges[1]):
                stats["uses"] = int(charges[2]) // int(charges[1])
    speed = stats.get("aps", 0)
    parts = sum(damage.get(k, 0) for k in ("fire", "cold", "lightning"))
    if "elem" in damage and parts and damage["elem"] != parts:
        bad_damage = True
    if damage and speed > 0 and not bad_damage:
        elements = damage.get("elem", parts)
        stats["pdps"] = round(damage.get("phys", 0) * speed, 2)
        stats["edps"] = round(elements * speed, 2)
        stats["dps"] = round((damage.get("phys", 0) + elements + damage.get("chaos", 0)) * speed, 2)
    missing_damage = slot == "Weapon1" and ("aps" in stats and not damage or bool(damage and speed <= 0))
    if gaps is not None:
        if bad_header:
            gaps.append("header")
        if bad_damage or missing_damage:
            gaps.append("damage")
    return stats, bad_header or bad_damage or missing_damage


_FLAT = {
    "life": "maximum life|максимуму здоровья|максимуму жизни",
    "mana": "maximum mana|максимуму маны",
    "spirit": "spirit|духу",
    "accuracy": "accuracy rating|меткости",
    "stun_threshold": "stun threshold|порогу оглушения",
    "max_rage": "maximum rage|максимуму свирепости",
    "trap_limit": "trap limit",
    "trap_skills": "level of all trap skills",
    "str": "strength|силе",
    "dex": "dexterity|ловкости",
    "int": "intelligence|интеллекту",
    "all": "all attributes|всем характеристикам|всем атрибутам",
    "armour": "armour|armor|броне",
    "evasion": "evasion rating|уклонению",
    "es": "maximum energy shield|energy shield|максимуму энергетического щита|энергетическому щиту",
    "melee": "level of all melee skills|level of all melee skill gems|уровню всех умений ближнего боя|"
    "уровню всех камней умений ближнего боя",
    "skills": "level of all skills|level of all skill gems|уровню всех умений|уровню всех камней умений",
}
# Уровни узких групп нельзя подменять бонусом ко всем камням.
_SKILL_TYPES = {
    "spell": ("spell", "чар"),
    "projectile": ("projectile", "снарядов"),
    "minion": ("minion", "приспешников"),
    "fire": ("fire", "огня"),
    "cold": ("cold", "холода"),
    "lightning": ("lightning", "молнии"),
    "chaos": ("chaos", "хаоса"),
    "physical": ("physical", "физических"),
    "fire_spell": ("fire spell", "чар огня"),
    "cold_spell": ("cold spell", "чар холода"),
    "lightning_spell": ("lightning spell", "чар молнии"),
    "chaos_spell": ("chaos spell", "чар хаоса"),
    "physical_spell": ("physical spell", "физических чар"),
}
for _type, (_en, _ru) in _SKILL_TYPES.items():
    _FLAT[_type + "_skills"] = (
        f"level of all {_en} skills|level of all {_en} skill gems|"
        f"уровню всех умений {_ru}|уровню всех камней умений {_ru}"
    )
_FLAT["physical_skills"] += "|уровню всех физических умений|уровню всех камней физических умений"
_FLAT_KEYS = {alias: key for key, names in _FLAT.items() for alias in names.split("|")}
_RES = {
    "fire": "fire",
    "огню": "fire",
    "cold": "cold",
    "холоду": "cold",
    "lightning": "lightning",
    "молнии": "lightning",
    "chaos": "chaos",
    "хаосу": "chaos",
}
_PCT = {
    "move_speed": "movement speed|скорости передвижения|скорости перемещения",
    "attack_speed": "attack speed|скорости атаки|скорости атак",
    "flask_life": "life recovery from flasks|восстановления здоровья от флаконов|восстановления жизни от флаконов",
    "phys_pct": "physical damage|физического урона",
    "elem_pct": "elemental damage with attacks|урона от стихий от атак|урона от стихий атаками|"
    "elemental damage with attack skills|урона от стихий умениями атак|урона от стихий от умений атак",
    "life_pct": "maximum life|максимума здоровья|максимума жизни",
    "mana_pct": "maximum mana|максимума маны",
    "mana_regen_pct": "mana regeneration rate|скорости регенерации маны",
    "regen_pct": "life regeneration rate|скорости регенерации здоровья|скорости регенерации жизни",
    "flask_mana": "mana recovery from flasks|восстановления маны от флаконов",
    "flask_life_rate": "flask life recovery rate|скорости восстановления здоровья от флакона",
    "flask_mana_rate": "flask mana recovery rate|скорости восстановления маны от флакона",
    "stun_pct": "stun threshold|порога оглушения",
    "es_recharge": "energy shield recharge rate|скорости перезарядки энергетического щита",
    "cooldown_recovery": "cooldown recovery rate|скорости перезарядки умений",
    "light_radius_pct": "light radius|радиуса обзора",
    "grenade_cooldown": "cooldown recovery rate for grenade skills|скорости перезарядки умений гранат",
    "trap_cooldown": "cooldown recovery rate for throwing traps",
    "armour_break_pct": "количества разрушаемой брони",
    "ailment_magnitude_pct": "magnitude of damaging ailments you inflict|силы накладываемых вами наносящих урон состояний",
    "armour_pct": "armour|armor|брони",
    "evasion_pct": "evasion rating|evasion|уклонения",
    "es_pct": "energy shield|maximum energy shield|энергетического щита|максимума энергетического щита",
    "accuracy_pct": "accuracy rating|меткости|глобальной меткости",
    "str_pct": "strength|силы",
    "dex_pct": "dexterity|ловкости",
    "int_pct": "intelligence|интеллекта",
    "cast_speed": "cast speed|скорости сотворения чар|скорости произнесения заклинаний",
    "projectile_speed": "projectile speed|скорости снарядов|скорости полета снарядов",
    "spell_pct": "spell damage|урона от чар|урона чар|урона от заклинаний",
    "spell_phys_pct": "spell physical damage|физического урона от чар",
    "fire_pct": "fire damage|урона от огня",
    "cold_pct": "cold damage|урона от холода",
    "lightning_pct": "lightning damage|урона от молнии",
    "chaos_pct": "chaos damage|урона хаосом|урона от хаоса",
    "elemental_pct": "elemental damage|урона от стихий|стихийного урона",
    "attack_pct": "attack damage|урона от атак|урона атаками",
    "projectile_pct": "projectile damage|урона снарядов|урона от снарядов",
    "melee_pct": "melee damage|урона в ближнем бою",
    "minion_pct": "minion damage|урона приспешников",
    "crit_pct": "critical hit chance|critical strike chance|шанса критического удара|шанса крит. попадания",
    "spell_crit_pct": "critical hit chance for spells|critical strike chance for spells|"
    "шанса критического удара для чар|шанса критического удара чарами",
    "attack_crit_pct": "critical hit chance for attacks|critical strike chance for attacks|"
    "шанса критического удара для атак|шанса критического удара атаками",
    "crit_bonus": "critical damage bonus|бонуса критического урона|дополнительного критического урона|"
    "бонуса к критическому урону",
    "spell_crit_bonus": "critical damage bonus for spells|critical spell damage bonus|"
    "бонуса критического урона от чар|бонуса к критическому урону от чар",
    "attack_crit_bonus": "critical damage bonus for attack damage",
    "rarity_pct": "rarity of items found|редкости найденных предметов|редкости находимых предметов",
}
_PCT_KEYS = {alias: key for key, names in _PCT.items() for alias in names.split("|")}
# Целая фраза с единственным числом. Обороты с условием или фиксированным
# вторым числом не превращаем в постоянный бонус.
_SPECIAL_PCT = {
    "stun_buildup_pct": "causes #% increased stun buildup",
    "armour_break_pct": "break #% increased armour",
    "es_delay": "#% faster start of energy shield recharge|#% ускорение начала перезарядки энергетического щита",
    "attack_crit_bonus": "#% к бонусу критического урона для урона атаками",
    "elemental_armour": "#% of armour also applies to elemental damage|"
    "#% брони также применяется к урону от стихий|#% брони также применяется к получаемому урону от стихий",
    "fire_pen": "damage penetrates #% fire resistance|урон пробивает #% сопротивления огню",
    "cold_pen": "damage penetrates #% cold resistance|урон пробивает #% сопротивления холоду",
    "lightning_pen": "damage penetrates #% lightning resistance|урон пробивает #% сопротивления молнии",
    "extra_fire": "gain #% of damage as extra fire damage|наносит #% урона в виде дополнительного урона от огня",
    "extra_cold": "gain #% of damage as extra cold damage|наносит #% урона в виде дополнительного урона от холода",
    "extra_lightning": "gain #% of damage as extra lightning damage|наносит #% урона в виде дополнительного урона от молнии",
    "extra_chaos": "gain #% of damage as extra chaos damage|наносит #% урона в виде дополнительного урона хаосом",
}
_SPECIAL_KEYS = {alias: key for key, names in _SPECIAL_PCT.items() for alias in names.split("|")}
_ADDED_KEYS = {
    "physical damage": "flat_phys",
    "физического урона": "flat_phys",
    "lightning damage": "flat_lightning",
    "урона от молнии": "flat_lightning",
    "cold damage": "flat_cold",
    "урона от холода": "flat_cold",
    "fire damage": "flat_fire",
    "урона от огня": "flat_fire",
    "chaos damage": "flat_chaos",
    "урона хаосом": "flat_chaos",
}
_LOCAL_DEFENCE = {"Helm1", "BodyArmour1", "Gloves1", "Boots1", "Offhand1"}


def _resistances(suffix):
    if suffix in {
        "all elemental resistances",
        "сопротивлению всем стихиям",
        "сопротивлениям всем стихиям",
        "всем сопротивлениям стихиям",
    }:
        return ["fire", "cold", "lightning"]
    if suffix in {
        "all maximum elemental resistances",
        "maximum all elemental resistances",
        "максимальному сопротивлению всем стихиям",
        "максимальным сопротивлениям всем стихиям",
        "максимуму сопротивления всем стихиям",
        "максимуму всех сопротивлений стихиям",
        "всем максимальным сопротивлениям стихиям",
    }:
        return ["max_fire", "max_cold", "max_lightning"]
    match = re.fullmatch(
        r"maximum (.+) resistances?|(?:максимальному сопротивлению|"
        r"максимальным сопротивлениям|максимуму сопротивления) (.+)",
        suffix,
    )
    prefix = "max_" if match else ""
    match = match or re.fullmatch(r"(.+) resistances?|сопротивлени(?:ю|ям) (.+)", suffix)
    if match:
        parts = re.split(r" and | и ", match[1] or match[2])
        if all(part in _RES for part in parts):
            return list(dict.fromkeys(prefix + _RES[part] for part in parts))
    return []


_DEFENCE_MODS = {"armour", "evasion", "es"}
_ATTRIBUTE_PAIRS = {
    "strength and dexterity": ("str", "dex"),
    "силе и ловкости": ("str", "dex"),
    "strength and intelligence": ("str", "int"),
    "силе и интеллекту": ("str", "int"),
    "dexterity and intelligence": ("dex", "int"),
    "ловкости и интеллекту": ("dex", "int"),
}
_LOCAL_WEAPON = {"attack_speed": "aps", "crit_pct": "crit", "phys_pct": "pdps"}
# Отдельные числовые свойства. Они не задают урон в секунду, постоянный
# запас здоровья/маны или частоту срабатывания эффекта.
_PER_EVENT = {
    "gain # life per enemy killed": "life_on_kill",
    "дарует # здоровья за каждого убитого врага": "life_on_kill",
    "gain # mana per enemy killed": "mana_on_kill",
    "дарует # маны за каждого убитого врага": "mana_on_kill",
    "grants # life per enemy hit": "life_on_hit",
    "дарует # здоровья за каждый удар по врагу": "life_on_hit",
    "generate # glory when you kill an enemy": "glory_on_kill",
    "grenade skills have # cooldown uses": "grenade_uses",
}
_LOCAL_LEECH = {
    "leeches #% of physical damage as life": "physical_life_leech",
    "leeches #% of physical damage as mana": "physical_mana_leech",
    "#% физического урона от атак похищается в виде здоровья": "physical_life_leech",
    "#% физического урона от атак похищается в виде маны": "physical_mana_leech",
}
_ATTACK_LEECH = {
    "leech #% of physical attack damage as life": "attack_life_leech",
    "leech #% of physical attack damage as mana": "attack_mana_leech",
}
_REQ_REDUCTION = re.compile(
    r"\d{1,3}% (?:reduced attribute requirements|снижение требований к характеристикам)"
)
_DUAL_DEFENCE = {
    "armour and evasion": ("armour", "evasion"),
    "armour and evasion rating": ("armour", "evasion"),
    "брони и уклонения": ("armour", "evasion"),
    "armour and energy shield": ("armour", "es"),
    "брони и энергетического щита": ("armour", "es"),
    "evasion and energy shield": ("evasion", "es"),
    "evasion rating and energy shield": ("evasion", "es"),
    "уклонения и энергетического щита": ("evasion", "es"),
}
# Отбор строк для локального показа. Никаких адресов, подписей чата, служебных заголовков
# или произвольного текстового хвоста. Видимость строки не даёт ей числового эффекта.
_EFFECT_START = re.compile(
    r"^(?:[+-]?\d|на \d|adds? |gain |grants? |you |your |cannot |enemies |attacks? |spells? |"
    r"minions? |regenerate |recover |leech(?:es)? |hits? |damage |skills? |allies |"
    r"добавляет |дарует |при |ваш\w* |вы |не мо\w+ |враг\w* |удар\w* |атаки |чары |"
    r"приспешники |регенерация |восстанавливает |урон |умения |союзники )"
)
_EFFECT_TERM = re.compile(
    r"life|mana|spirit|damage|armou?r|evasion|shield|resistance|accuracy|speed|critical|light radius|"
    r"skill|spell|attack|regenerat|recover|chance|block|stun|freeze|frozen|shock|ignit|poison|"
    r"bleed|leech|charge|duration|projectile|minion|flask|rage|attribute|rarity|cooldown|"
    r"здоров|жизн|ман[аыуе]|дух|урон|брон|уклон|щит|сопротивл|меткост|скорост|критич|"
    r"умени|чар[аы]?|атак|регенер|восстанов|шанс|блок|оглуш|замор|замерз|шок|поджог|яд|"
    r"кровотеч|похищ|заряд|длительност|снаряд|приспешник|флакон|свирепост|характеристик|редкост|радиус света"
)


def _effect_text(line):
    return (
        re.fullmatch(r"[a-zа-яё0-9+\-.,' %()]{1,240}", line)
        and _EFFECT_START.match(line)
        and (
            _EFFECT_TERM.search(line)
            or re.match(
                rf"^{_NUMBER}%? (?:increased|reduced|"
                r"повышение|увеличение|снижение|уменьшение|to|ко?) ",
                line,
            )
        )
    )


def _modifier(stats, line, slot):
    """Возвращает True только для учтённых свойств, в том числе уже отражённых в заголовке."""

    def add(key, value):
        stats[key] = round(stats.get(key, 0) + value, 4)

    match = re.fullmatch(r"([a-zа-я ]+) (\+?\d{1,6}) (.+)", line)
    if match and (key := _PER_EVENT.get(match[1] + " # " + match[3])):
        add(key, int(match[2]))
        return True

    match = re.fullmatch(rf"({_NUMBER})(%?) (?:to|ко?) (.+)", line)
    if match:
        value, percent, suffix = _number(match[1]), match[2], match[3]
        if percent:
            if suffix in {"critical damage bonus", "бонусу критического урона"}:
                add("crit_bonus_flat", value)
                return True
            if suffix == "бонусу критического урона для урона атаками":
                add("attack_crit_bonus", value)
                return True
            if slot == "Weapon1" and suffix in {"critical hit chance", "шансу критического удара"}:
                return "crit" in stats
            keys = _resistances(suffix)
            for key in keys:
                add(key, value)
            return bool(keys)
        if suffix in _ATTRIBUTE_PAIRS:
            for attr in _ATTRIBUTE_PAIRS[suffix]:
                add(attr, value)
            return True
        key = _FLAT_KEYS.get(suffix)
        if not key:
            return False
        if key == "all":
            for attr in _ATTRIBUTES:
                add(attr, value)
        elif (key in _DEFENCE_MODS and slot in _LOCAL_DEFENCE) or (key == "spirit" and slot == "Weapon1"):
            return key in stats
        else:
            add(key, value)
        return True

    match = re.fullmatch(
        rf"({_NUMBER})% (increased|reduced|повышение|увеличение|снижение|уменьшение) (.+)", line
    )
    if match:
        sign = -1 if match[2] in {"reduced", "снижение", "уменьшение"} else 1
        value = sign * _number(match[1])
        suffix = match[3]
        if suffix in {"spirit", "духа"} and slot == "Weapon1":
            return "spirit" in stats
        # Глобальный мод не входит в локальный заголовок.
        is_global = suffix.startswith(("global ", "общего ", "общей "))
        if is_global:
            suffix = suffix.split(" ", 1)[1]
        if suffix in {"attack and cast speed", "скорости атаки и сотворения чар"}:
            if slot == "Weapon1" and not is_global:
                return False
            add("attack_speed", value)
            add("cast_speed", value)
            return True
        if suffix in _DUAL_DEFENCE:
            keys = _DUAL_DEFENCE[suffix]
            if slot in _LOCAL_DEFENCE and not is_global:
                return all(key in stats for key in keys)
            for key in keys:
                add(key + "_pct", value)
            return True
        key = _PCT_KEYS.get(suffix)
        if not key:
            return False
        if not is_global:
            if slot == "Weapon1" and key in _LOCAL_WEAPON:
                return _LOCAL_WEAPON[key] in stats
            base = key.removesuffix("_pct")
            if slot in _LOCAL_DEFENCE and base in _DEFENCE_MODS:
                return base in stats
        add(key, value)
        return True

    match = re.fullmatch(rf"(?:на )?({_NUMBER})% (more|less|больше|меньше) (.+)", line)
    if match and _PCT_KEYS.get(match[3]) == "spell_pct" and "spell_more" not in stats:
        # Не складываем more с increased, а повторные множители оставляем на проверку.
        add("spell_more", _number(match[1]) * (-1 if match[2] in {"less", "меньше"} else 1))
        return True
    match = re.fullmatch(
        rf"minions deal ({_NUMBER})% increased damage|"
        rf"приспешники имеют ({_NUMBER})% увеличение урона",
        line,
    )
    if match:
        add("minion_pct", _number(match[1] or match[2]))
        return True
    match = re.fullmatch(
        r"(?:adds |добавляет (?:от )?)(\d{1,5})(?: to | до |-)(\d{1,5}) "
        r"(.+?)(?: (to attacks|к атакам|to spells|к чарам|к заклинаниям))?",
        line,
    )
    if match and match[3] in _ADDED_KEYS and int(match[1]) <= int(match[2]):
        key = _ADDED_KEYS[match[3]]
        if match[4] in {"to spells", "к чарам", "к заклинаниям"}:
            key = "spell_" + key
        elif slot == "Weapon1":
            return "dps" in stats and match[4] is None
        elif not match[4]:
            return False
        add(key, (int(match[1]) + int(match[2])) / 2)
        return True
    match = re.fullmatch(
        rf"(?:регенерация |regenerate )?({_NUMBER}) (life|mana|здоровья|жизни|маны) "
        r"(?:(?:regeneration )?per second|в секунду)",
        line,
    )
    if match:
        add("mana_regen" if match[2] in {"mana", "маны"} else "regen", _number(match[1]))
        return True
    match = re.fullmatch(rf"([a-zа-я ]*)({_NUMBER})(% .+)", line)
    if slot == "Weapon1" and match and (key := _LOCAL_LEECH.get(match[1] + "#" + match[3])):
        add(key, _number(match[2]))
        return True
    if slot in ("Ring1", "Gloves1") and match and (key := _ATTACK_LEECH.get(match[1] + "#" + match[3])):
        add(key, _number(match[2]))
        return True
    if match and (key := _SPECIAL_KEYS.get(match[1] + "#" + match[3])):
        add(key, _number(match[2]))
        return True
    return False


_STATUS = {
    "corrupted",
    "осквернено",
    "осквернен",
    "mirrored",
    "отражено",
    "отраженный",
    "unidentified",
    "неопознано",
}
_CONDITIONAL = re.compile(
    r"\b(?:while|if|when|during|unless|against|per socket|при|если|пока|во время|с полной маной)\b"
)


def _service(raw):
    return not raw.strip("-") or raw in _STATUS or (raw.startswith("{") and raw.endswith("}"))


def _modifiers(stats, lines, slot, flask_bonuses=None, requirements=None, *, gaps=None):
    unknown = []
    partial = False
    for original in lines:
        raw = _normal(original).translate(str.maketrans("–—−", "---"))
        if _service(raw):
            continue
        # Strip known game tags only. A parenthesised condition is part of the effect.
        line = affix_language.untag(_ROLL.sub("", raw), {})
        if slot == "Weapon1" and requirements and _REQ_REDUCTION.fullmatch(line):
            # Строка Requires уже сообщает итог. Не снижаем требования повторно.
            continue
        if slot in {"Flask1", "Charm1"}:
            # Эффекты во время действия не являются постоянными бонусами героя.
            if slot == "Flask1" and flasks.modifier(line, stats, flask_bonuses):
                continue
        elif _modifier(stats, affix_language.leech_line(line, slot).casefold(), slot):
            continue
        partial = True
        visible = bool(_effect_text(line) and len(original) <= 240)
        if visible:
            unknown.append(original)
        if gaps is not None:
            if line.startswith("bonded:"):
                gaps.append("bonded")
            elif condition := _CONDITIONAL.search(line):
                # Keep a known label only. Never apply the prefix to the item's stats.
                hint = {}
                prefix = line[: condition.start()].rstrip(" (")
                _modifier(hint, prefix, slot)
                if slot == "Weapon1" and not hint:
                    # A conditional local roll is not part of the measured weapon header.
                    _modifier(hint, prefix, "Ring1")
                key = next(iter(hint), "")
                gaps.append(f"conditional_{key}" if len(hint) == 1 and key in _LABEL else "conditional")
            else:
                gaps.append("effect" if visible else "unread")
    return partial, unknown


def gap_fields(gaps):
    """Keep only reason codes. The counter of displayable lines is independent."""
    return {"partial": True, "gaps": list(dict.fromkeys(gaps))} if gaps else {"partial": False}


def parse_item(text: str, *, include_mod_lines: bool = False) -> dict:
    """Возвращает только выбранные поля предмета, без полного текста, цен и примечаний."""
    if not isinstance(text, str) or not 1 <= len(text) <= 24000:
        raise ValueError(_FORMAT_ERROR)
    original = [line.strip() for line in text.splitlines() if line.strip()] if include_mod_lines else []
    text = unicodedata.normalize("NFKC", text).lstrip("\ufeff").replace("\u200b", "")
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    if not 5 <= len(lines) <= 180 or any(len(line) > 512 for line in lines):
        raise ValueError(_FORMAT_ERROR)
    item_class = _CLASS_HEADER.fullmatch(lines[0])
    rarity = _RARITY_HEADER.fullmatch(lines[1])
    if not item_class or not rarity or _normal(rarity[1]) not in _RARITY:
        raise ValueError(_FORMAT_ERROR)
    sep = next((i for i, line in enumerate(lines) if re.fullmatch(r"-{6,}", line)), None)
    names = lines[2:sep]
    if sep not in (3, 4) or any(
        not re.fullmatch(r"[\w '’‘.,\-–—&()«»!]{1,128}", name) or not any(c.isalpha() for c in name)
        for name in names
    ):
        raise ValueError(_FORMAT_ERROR)
    if any(_CLASS_HEADER.fullmatch(line) or _RARITY_HEADER.fullmatch(line) for line in lines[sep:]):
        raise ValueError("Скопируйте только один предмет для сравнения.")
    cls = _normal(item_class[1]).replace("-", " ")
    kind, slot = _CLASS_INDEX.get(cls, ("unknown", "Unknown"))
    dashes = str.maketrans("–—−", "---")
    body = [_normal(line).translate(dashes) for line in lines[sep + 1 :]]
    # Не читаем торговые примечания или любой их многострочный хвост.
    end = next((i for i, line in enumerate(body) if affix_language.STOP.match(line)), len(body))
    body = body[:end]
    levels = [(i, int(m[1])) for i, line in enumerate(body) if (m := _ITEM_LEVEL.fullmatch(line))]
    if len(levels) != 1 or levels[0][1] == 0:
        raise ValueError("В тексте нет одного уровня предмета. Скопируйте карточку целиком через Ctrl+C.")
    index, ilvl = levels[0]
    headers = body[:index]
    gaps = []
    level, requirements, unmet = _requirements(headers, gaps)
    identified = not any(
        re.fullmatch(r"unidentified|не ?опознан(?:о|а|ный|ная|ное)?|не ?опознаны", line) for line in body
    )
    flask_bonuses = {}
    stat_slot = "Weapon1" if kind == "trap" else slot
    stats, bad_header = _properties(headers, stat_slot, kind, flask_bonuses, gaps)
    if bad_header and slot == "Flask1":
        gaps.append("header")
    if any(h.startswith(("runic ward:", "руническая защита:")) for h in headers):
        gaps.append("ward")
    unknown = []
    if not identified:
        gaps.append("hidden")
    if identified and slot != "Unknown":
        _, unknown = _modifiers(
            stats, lines[sep + 2 + index : sep + 1 + end], stat_slot, flask_bonuses, requirements, gaps=gaps
        )
        if not stats:
            gaps.append("no_stats")
    extra = {}
    if include_mod_lines:
        # Если невидимые символы изменили разбиение строк, используем нормализованные позиции.
        source = original if len(original) == len(lines) else lines
        mods = source[sep + 2 + index : sep + 1 + end] if identified else []
        extra = affix_language.collect(mods)
        for header in headers:
            if quality := re.fullmatch(r"(?:quality|качество):\s*\+?(\d{1,2})%", _HEADER_TAG.sub("", header)):
                extra["quality"] = int(quality[1])
            if sockets := re.fullmatch(r"(?:sockets|гнезда):\s*([a-zа-я0-9 -]+)", header):
                extra["sockets"] = len(re.findall(r"[a-zа-я0-9]", sockets[1]))
        if any(line in {"mirrored", "отражено", "отраженный"} for line in body):
            extra["mirrored"] = True
        # The affix dictionary intentionally omits unfamiliar lines. Never send a
        # silently shortened item to the character calculator.
        omitted = sum(not _service(_normal(x)) for x in mods) - len(extra["mod_lines"])
        if omitted:
            extra["incomplete_mods"] = True
            extra["omitted_mods"] = omitted
    return {
        "name": names[0],
        "base": names[-1],
        "item_class": item_class[1],
        "slot": slot,
        "kind": kind,
        "rarity": _RARITY[_normal(rarity[1])],
        "level": level,
        "item_level": ilvl,
        "requirements": requirements,
        "unmet": unmet,
        "identified": identified,
        "corrupted": any(line in {"corrupted", "осквернено", "осквернен"} for line in body),
        "stats": stats,
        **({"flask_bonuses": flask_bonuses} if flask_bonuses else {}),
        **gap_fields(gaps),
        "unknown_count": len(unknown),
        "unknown_lines": unknown,  # Только для разбора находки. Не включать в сохранённый профиль.
        **extra,
    }


_WEAPON_LABELS = {
    "life_on_kill": "Здоровье за убийство",
    "mana_on_kill": "Мана за убийство",
    "life_on_hit": "Здоровье за удар",
    "physical_life_leech": "Похищение здоровья от физ. урона",
    "physical_mana_leech": "Похищение маны от физ. урона",
    "glory_on_kill": "Слава за убийство",
    "stun_buildup_pct": "Накопление оглушения",
    "armour_break_pct": "Разрушение брони",
    "max_rage": "Максимум свирепости",
    "light_radius_pct": "Радиус обзора",
    "ailment_magnitude_pct": "Сила наносящих урон состояний",
    "trap_skills": "Ур. умений ловушек",
    "trap_limit": "Лимит ловушек",
    "grenade_cooldown": "Перезарядка гранат",
    "trap_cooldown": "Перезарядка ловушек",
    "grenade_uses": "Применения гранат",
}
WEAPON_UTILITY = frozenset(_WEAPON_LABELS)
_LABEL = {
    "attack_life_leech": "Похищение здоровья от физ. урона атак",
    "attack_mana_leech": "Похищение маны от физ. урона атак",
    "pdps": "Физ. урон/с оружия",
    "edps": "Стих. урон/с оружия",
    "dps": "Весь урон/с оружия",
    "aps": "Атак в секунду",
    "crit": "Шанс крит. удара",
    "crit_pct": "Бонус шанса крита",
    "spell_crit_pct": "Шанс крита чарами",
    "attack_crit_pct": "Шанс крита атаками",
    "crit_bonus": "Бонус крит. урона",
    "crit_bonus_flat": "Прибавка к крит. урону",
    "attack_crit_bonus": "Бонус крит. урона атак",
    "spell_crit_bonus": "Бонус крит. урона чар",
    "melee": "Ур. умений ближнего боя",
    "skills": "Ур. всех умений",
    "spell_skills": "Ур. чар",
    "projectile_skills": "Ур. умений снарядов",
    "minion_skills": "Ур. умений приспешников",
    "fire_skills": "Ур. умений огня",
    "cold_skills": "Ур. умений холода",
    "lightning_skills": "Ур. умений молнии",
    "chaos_skills": "Ур. умений хаоса",
    "physical_skills": "Ур. физ. умений",
    "fire_spell_skills": "Ур. чар огня",
    "cold_spell_skills": "Ур. чар холода",
    "lightning_spell_skills": "Ур. чар молнии",
    "chaos_spell_skills": "Ур. чар хаоса",
    "physical_spell_skills": "Ур. физических чар",
    "attack_speed": "Скорость атаки",
    "cast_speed": "Скорость сотворения чар",
    "projectile_speed": "Скорость снарядов",
    "move_speed": "Скорость бега",
    "flat_phys": "Физ. к атаке, сред.",
    "flat_fire": "Огонь к атаке, сред.",
    "flat_cold": "Холод к атаке, сред.",
    "flat_lightning": "Молния к атаке, сред.",
    "flat_chaos": "Хаос к атаке, сред.",
    "spell_flat_phys": "Физ. к чарам, сред.",
    "spell_flat_fire": "Огонь к чарам, сред.",
    "spell_flat_cold": "Холод к чарам, сред.",
    "spell_flat_lightning": "Молния к чарам, сред.",
    "spell_flat_chaos": "Хаос к чарам, сред.",
    "elem_pct": "Урон стихий атаками",
    "phys_pct": "Физический урон",
    "fire_pct": "Урон от огня",
    "cold_pct": "Урон от холода",
    "lightning_pct": "Урон от молнии",
    "chaos_pct": "Урон хаосом",
    "elemental_pct": "Урон от стихий",
    "attack_pct": "Урон от атак",
    "melee_pct": "Урон в ближнем бою",
    "projectile_pct": "Урон снарядов",
    "minion_pct": "Урон приспешников",
    "spell_pct": "Увеличение урона чар",
    "spell_phys_pct": "Физический урон чар",
    "fire_pen": "Пробитие сопр. огню",
    "cold_pen": "Пробитие сопр. холоду",
    "lightning_pen": "Пробитие сопр. молнии",
    "extra_fire": "Доп. урон огнём",
    "extra_cold": "Доп. урон холодом",
    "extra_lightning": "Доп. урон молнией",
    "extra_chaos": "Доп. урон хаосом",
    "spell_more": "Множитель урона чар",
    "life": "Здоровье",
    "life_pct": "Бонус здоровья",
    "fire": "Сопр. огню",
    "cold": "Сопр. холоду",
    "lightning": "Сопр. молнии",
    "chaos": "Сопр. хаосу",
    "max_fire": "Макс. сопр. огню",
    "max_cold": "Макс. сопр. холоду",
    "max_lightning": "Макс. сопр. молнии",
    "max_chaos": "Макс. сопр. хаосу",
    "armour": "Броня",
    "armour_pct": "Бонус брони",
    "es": "Энерг. щит",
    "es_pct": "Бонус энерг. щита",
    "evasion": "Уклонение",
    "evasion_pct": "Бонус уклонения",
    "block": "Шанс блока",
    "elemental_armour": "Броня против стихий",
    "stun_threshold": "Порог оглушения",
    "stun_pct": "Бонус порога оглушения",
    "es_recharge": "Перезарядка энерг. щита",
    "es_delay": "Ускорение старта щита",
    "cooldown_recovery": "Перезарядка умений",
    "regen": "Здоровье/с",
    "regen_pct": "Бонус реген. здоровья",
    "mana": "Мана",
    "mana_pct": "Бонус маны",
    "mana_regen": "Мана/с",
    "mana_regen_pct": "Бонус реген. маны",
    **_WEAPON_LABELS,
    "str": "Сила",
    "str_pct": "Бонус силы",
    "dex": "Ловкость",
    "dex_pct": "Бонус ловкости",
    "int": "Интеллект",
    "int_pct": "Бонус интеллекта",
    "accuracy": "Меткость",
    "accuracy_pct": "Бонус меткости",
    "spirit": "Дух",
    "rarity_pct": "Редкость находок",
    "flask_life": "Здоровье от флаконов",
    "flask_mana": "Мана от флаконов",
    "flask_life_rate": "Темп восстановления здоровья от флакона",
    "flask_mana_rate": "Темп восстановления маны от флакона",
    "recovery": "За применение",
    "seconds": "Длительность, с",
    "uses": "Применений при полном заряде",
}
_RESISTS = ("fire", "cold", "lightning", "chaos")
_MAX_RESISTS = tuple("max_" + k for k in _RESISTS)
_PERCENT = {
    *_RESISTS,
    *_MAX_RESISTS,
    "block",
    "crit",
    "crit_bonus_flat",
    "spell_more",
    *_PCT,
    *_SPECIAL_PCT,
    *_LOCAL_LEECH.values(),
    *_ATTACK_LEECH.values(),
}
_ATTRIBUTES = ("str", "dex", "int")
_DEFENCE = (
    "life",
    "life_pct",
    *_RESISTS,
    *_MAX_RESISTS,
    "armour",
    "es",
    "evasion",
    "block",
    "elemental_armour",
    "regen",
    "armour_pct",
    "evasion_pct",
    "es_pct",
    "regen_pct",
)
_PERSONAL_GROUPS = {
    key: (key, key + "_pct")
    for key in ("life", "mana", "armour", "es", "evasion", "regen", "mana_regen", "accuracy", *_ATTRIBUTES)
}
_PERSONAL_GROUPS["attack_speed"] = ("attack_speed", "aps")
_PERSONAL_GROUPS["spell_pct"] = ("spell_pct", "spell_more")
_CHANCE_HEADERS = {"crit", "block"}
_PRIORITY = {
    "Weapon1": ("pdps", "melee", "skills", "aps", "edps", "dps"),
    "Ring1": ("flat_phys", "life", "flat_lightning", "flat_cold", *_RESISTS),
    "Amulet1": ("melee", "skills", *_ATTRIBUTES, "life", *_RESISTS),
    "Gloves1": ("flat_phys", "attack_speed", "life", *_RESISTS),
    "Boots1": ("move_speed", "life", *_RESISTS),
    "Belt1": ("flask_life", "life", *_RESISTS),
    "BodyArmour1": ("armour", "es", "life", *_RESISTS, "spirit"),
    "Helm1": ("life", *_RESISTS, "armour", "es"),
    "Offhand1": ("block", "evasion", "armour", "life", *_RESISTS),
}
_GUIDE = {
    "Weapon1": "Для основного набора ищи двуручный меч с высоким физическим уроном/с.",
    "Ring1": "У редкого кольца важны физический урон к атакам и здоровье.",
    "Amulet1": "Важны уровни умений ближнего боя, характеристики и здоровье.",
    "Gloves1": "Ищи физический урон к атакам и скорость атаки.",
    "Boots1": "У редких ботинок главное — скорость бега, затем здоровье и сопротивления.",
    "Belt1": "Полезны восстановление здоровья от флаконов, здоровье и сопротивления.",
    "BodyArmour1": "Ищи броню или броню с энергощитом, здоровье и сопротивления.",
    "Helm1": "При прокачке полезны здоровье, сопротивления и броня.",
}
_WAKE = {"wake of destruction", "зачинщики разрушений"}
_UNIQUES = {
    "the taming",
    "укрощение",
    "berek's grip",
    "уловка берека",
    "berek's pass",
    "прыть берека",
    "berek's respite",
    "передышка берека",
    "birth of fury",
    "рождение ярости",
    "blood price",
    "кровавая цена",
    "yoke of suffering",
    "бремя страданий",
    "hiltless",
    "сплошное лезвие",
    "beira's anguish",
    "боль бейры",
}


def _fmt(value, key, delta=False):
    if value is None:
        return "—"
    suffix = (" п.п." if delta else "%") if key in _PERCENT else ""
    sign = "+" if delta and value > 0 else ""
    return sign + f"{value:.4f}".rstrip("0").rstrip(".").replace(".", ",") + suffix


GAP_TEXT = {
    "conditional": "условный бонус",
    **{f"conditional_{key}": f"условный бонус «{label}»" for key, label in _LABEL.items()},
    **{f"missing_{key}": f"нет строки «{_LABEL[key]}»" for key in _CHANCE_HEADERS},
    "bonded": "эффект руны с условием Bonded",
    "effect": "неразобранный эффект",
    "unread": "неизвестная строка",
    "hidden": "предмет не опознан",
    "damage": "не хватает урона или скорости атак",
    "header": "не разобраны показатели в заголовке",
    "requirements": "не все требования прочитаны",
    "level": "неизвестен уровень",
    "kind": "неизвестен тип предмета",
    "no_stats": "нет распознанных показателей",
    "special": "особый эффект",
    "pob_range": "в PoB2 заданы диапазоны свойств",
    "pob_local": "в экспорте PoB2 не подтверждены итоговые показатели и требования",
    "variant": "не определён вариант свойства",
    "ward": "не учтена руническая защита",
    "legacy": "причина неполноты не сохранена",
}


def card_gaps(item):
    """Only an explicit clean parse is evidence for a missing bonus being zero."""
    raw = item.get("gaps", [])
    codes = [key for key in raw if isinstance(key, str) and key in GAP_TEXT] if isinstance(raw, list) else []
    count = item.get("unknown_count")
    if item.get("identified") is not True:
        codes.append("hidden")
    if not item.get("stats"):
        codes.append("no_stats")
    elif any(key not in _LABEL for key in item["stats"]):
        codes.append("effect")
    if not codes:
        if type(count) is int and count > 0:
            codes.append("effect")
        elif item.get("partial") is not False or type(count) is not int or count != 0 or raw:
            codes.append("legacy")
    return list(dict.fromkeys(codes))


def _partial(item):
    return bool(card_gaps(item))


def same_roll(previous, card):
    """A refinement may add measurements but cannot replace known numbers."""
    if previous.get("rarity") != card["rarity"] or bool(previous.get("corrupted")) != card["corrupted"]:
        return False
    if previous.get("item_level") and previous["item_level"] != card.get("item_level"):
        return False
    if previous.get("kind") not in ("unknown", card["kind"]):
        return False
    if previous.get("level") and previous["level"] != card["level"]:
        return False
    if _normal(previous["name"]) != _normal(card["name"]):
        return False
    if _normal(previous["base"]) != _normal(card["base"]) and (
        affix_language.base_name(previous["base"]) != affix_language.base_name(card["base"])
    ):
        return False
    return all(
        card[field].get(key) == value
        for field in ("requirements", "stats")
        for key, value in previous.get(field, {}).items()
    )


_HEADERS = {"aps", "pdps", "edps", "dps", "recovery", "seconds", "uses", *_CHANCE_HEADERS}


_KILL_GROUPS = {
    "LifeGainedFromEnemyDeath": "life_on_kill",
    "ManaGainedFromEnemyDeath": "mana_on_kill",
}


def _complete_weapon_rolls(item, report, stats):
    """Проверяем, что два бонуса объясняют весь пробел на старой редкой вещи."""
    saved = item["affix_refs"]
    rows = report["rows"]
    if not (
        item.get("rarity") == "rare"
        and item.get("partial") is True
        and type(item.get("unknown_count")) is int
        and item["unknown_count"] == 2
        and not item.get("gaps")
        and not item.get("unknown_lines")
        and type(saved.get("missing")) is int
        and saved["missing"] == 0
        and report["missing"] == report["unresolved"] == report["estimated"] == report["named"] == 0
        and len(rows) == report["matched"] == len(saved["rows"]) == 6
    ):
        return False
    if not all(
        type(stats.get(k)) in (float, int) and 0 <= stats[k] < 1e10 for k in ("dps", "pdps", "edps", "aps")
    ):
        return False
    if stats["aps"] <= 0 or stats["dps"] <= 0 or stats["dps"] + 0.02 < stats["pdps"] + stats["edps"]:
        return False

    # Повторно проверяем все шесть строк на отдельной копии, начиная только
    # с заголовков. Локальные проценты и диапазоны уже входят в урон/с.
    replay = {k: v for k, v in stats.items() if k in _HEADERS}
    groups = set()
    types = []
    for row in rows:
        mod = row["mod"]
        if mod["pool"] != "item" or len(mod["lines"]) != 1 or not mod.get("group"):
            return False
        if (
            mod["group"] in {"LocalColdDamage", "LocalFireDamage", "LocalLightningDamage"}
            and stats["edps"] <= 0
        ):
            return False
        if mod["group"] == "LocalPhysicalDamagePercent" and stats["pdps"] <= 0:
            return False
        if not _modifier(replay, _normal(row["line"]), "Weapon1"):
            return False
        groups.add(mod["group"])
        types.append(mod["type"])
    return len(groups) == 6 and types.count("Prefix") == types.count("Suffix") == 3 and replay == stats


def restore_weapon(item, catalog):
    """Восстановить на копии только подтверждённые числовые бонусы за убийство.

    Catalog.report заново проверяет версию, базу, группу, доступность и диапазон.
    Старые ранги, название вещи и оценки по суммам для этого не подходят.
    """
    if not item:
        return item
    stats = dict(item["stats"])
    result = {**item, "stats": stats}
    info = item.get("affix_refs")
    if (
        catalog is None
        or _family(item.get("slot", "")) != "Weapon1"
        or not item.get("identified", True)
        or item.get("mod_lines")
        or not isinstance(info, dict)
        or not isinstance(info.get("rows"), list)
        or all(key in stats for key in _KILL_GROUPS.values())
    ):
        return result
    report = catalog.report(item)
    if not report or report.get("source") != "stored" or report.get("base") != info.get("base"):
        return result
    # Сверяем полный тип, включая число рук. Общего тега sword недостаточно.
    variants = getattr(getattr(catalog, "index", None), "variants", {}).get(report["base"], [])
    aliases = _CLASSES.get(item.get("kind"), ("", ""))[1].split("|")
    if not variants or any(_normal(v["type"]) not in aliases for v in variants):
        return result
    gains = {}
    for row in report["rows"]:
        if row.get("source") != "stored" or row.get("status") != "matched":
            continue
        mod = row["mod"]
        key = _KILL_GROUPS.get(mod.get("group"))
        if not key or mod["pool"] != "item" or mod["type"] != "Suffix" or len(mod["lines"]) != 1:
            continue
        values = row["values"]
        if len(values) != 1 or values[0] <= 0 or values[0] != int(values[0]):
            continue
        value = int(values[0])
        if row["line"] != f"Gain {value} {'Life' if key == 'life_on_kill' else 'Mana'} per enemy killed":
            continue
        gains[key] = value
    added = [key for key in gains if key not in stats]
    for key in added:
        stats[key] = gains[key]
    if len(added) == 2:
        result["recovered_effects"] = True
        # Corrupted — статус карточки. Отдельное свойство осквернения,
        # неразобранная строка или свойство базы требуют самостоятельной проверки.
        no_implicit = all(v.get("implicit") == [] for v in variants)
        complete = no_implicit and _complete_weapon_rolls(item, report, stats)
        old_count = item.get("unknown_count")
        if type(old_count) is int and old_count >= 2:
            result["unknown_count"] = max(
                old_count - 2, report["unresolved"], len(item.get("unknown_lines") or [])
            )
        result["partial"] = not complete
    return result


def changes(
    item: dict,
    current: dict | None,
) -> dict[str, tuple[float | None, float | None, float | None]]:
    """Все известные строки карточек в порядке _LABEL: надето, найдено, разница.

    Ноль обозначает отсутствие обычного бонуса на разобранной карточке.
    Скрытые свойства, отсутствующие измерения и эффекты уникальных вещей не угадываем.
    """

    def values(card):
        if not card or not card.get("identified", True):
            return {}, None
        fallback = None if _partial(card) or card.get("rarity") == "unique" else 0
        return card["stats"], fallback

    old, old_default = values(current)
    new, new_default = values(item)
    rows = {}
    for key in _LABEL:
        if key not in old and key not in new:
            continue
        before = old.get(key, None if key in _HEADERS else old_default)
        after = new.get(key, None if key in _HEADERS else new_default)
        delta = round(after - before, 4) if before is not None and after is not None else None
        rows[key] = (before, after, delta)
    return rows


def _table(item, current, priority, personal=False):
    new = item["stats"]
    old = current["stats"] if current else {}
    numeric = changes(item, current)
    rows, deltas = [], {}
    for key in dict.fromkeys((*priority, *numeric)):
        if key not in numeric:
            continue
        before, after, delta = numeric[key]
        if delta:
            deltas[key] = delta
        if key == "edps" and not before and not after:
            continue
        if key in {"dps", "pdps"} and all(s.get("dps") == s.get("pdps") for s in (old, new)):
            # Для чисто физического оружия оставляем выбранную игроком строку.
            if personal and "dps" in priority:
                if key == "pdps" and "pdps" not in priority:
                    continue
            elif key == "dps":
                continue
        rows.append([_LABEL[key], _fmt(before, key), _fmt(after, key), _fmt(delta, key, True)])
    return rows, deltas


def _family(slot):
    return re.sub(r"^(Ring|Weapon|Offhand|Charm|Flask)\d+$", r"\g<1>1", slot)


def _fits(item, slot):
    origin = _family(item["slot"])
    return origin == slot or (slot == "Offhand1" and origin == "Weapon1" and item.get("kind") in DUAL_WIELD)


def _short_changes(keys, changes):
    return ", ".join(f"{_LABEL[k].lower()} {_fmt(changes[k], k, True)}" for k in keys[:3])


def _unique_note(item, current, cyclone):
    if cyclone:
        if _normal((current or {}).get("name", "")) in _WAKE and _normal(item["name"]) not in _WAKE:
            return "Снимаешь Wake of Destruction. Для Cyclone проверь другой источник шокированной земли."
        if _normal(item["name"]) in _WAKE:
            return "Wake of Destruction есть в гайде для Cyclone. Проверь обе стойки и Ancestral Call."
        if _normal(item["name"]) in _UNIQUES:
            return "Этот уникальный предмет есть в гайде. Проверь его эффект и этап сборки."
    return "Проверь особые эффекты уникальной вещи. В числах они учтены лишь частично."


def compare(
    item: dict,
    current: dict | None,
    level: int,
    profile: str = "cyclone",
    priorities: list[str] | None = None,
    *,
    authored: bool = True,
) -> dict:
    """Сравнение одного слота. target_slot на входной копии выбирает, например, Ring2 или Weapon2."""
    custom = preferences.clean(priorities)
    cyclone = profile == "cyclone" and not custom
    slot = _family(item["slot"])
    selected = item.get("target_slot") or item["slot"]
    rows, changes, notes = [], {}, []

    def result(verdict, tone, *reasons):
        return {"verdict": verdict, "tone": tone, "reasons": [*reasons, *notes], "rows": rows}

    if slot == "Unknown":
        return result(
            "Неизвестный слот", "neutral", "Этот класс не поддерживается. Надетая вещь не сравнивалась."
        )
    target = _family(selected)
    if not _fits(item, target) or (current and not _fits(current, target)):
        return result("Разные слоты", "bad", "Выбери надетую вещь того же типа.")
    if not item.get("identified", True) or (current and not current.get("identified", True)):
        return result("Сначала опознай", "warn", "Свойства скрыты. Опознай вещь и скопируй ещё раз.")
    kind = item.get("kind")
    if slot == "Flask1" and current and kind != current.get("kind"):
        return result("Разные флаконы", "warn", "Сравнивай флаконы жизни и маны по отдельности.")
    # Сравниваем каждую величину отдельно, без сложения процентов и абсолютных значений.
    priority = (
        _PRIORITY.get(slot, ())
        if cyclone
        else tuple(key for choice in custom for key in _PERSONAL_GROUPS.get(choice, (choice,)))
    )
    incompatible = slot in {"Weapon1", "Offhand1"} and current and kind != current.get("kind")
    if not incompatible:
        rows, changes = _table(item, current, priority, personal=bool(custom))
    needs = item.get("requirements", {})
    unmet = item.get("unmet", [])
    if needs:
        need = ", ".join(f"{_LABEL[k].lower()} {needs[k]}" for k in _ATTRIBUTES if k in needs)
        notes.append(f"Требуется {need}. Проверь значения после замены.")
    if slot == "Weapon1" and "pdps" in item["stats"]:
        notes.append("Урон/с рассчитан по оружию без умений, критов и пассивок.")
    unique = item.get("rarity") == "unique" or (current and current.get("rarity") == "unique")
    if unique:
        notes.insert(0, _unique_note(item, current, cyclone and authored))
    if level and item["level"] > level:
        return result("Пока рано", "bad", f"Нужен уровень {item['level']}, сейчас {level}.")
    if unmet:
        missing = ", ".join("уровень" if k == "level" else _LABEL[k].lower() for k in unmet)
        return result(
            "Требования не выполнены", "bad", f"При копировании игра отметила нехватку — {missing}."
        )
    if not level and item["level"]:
        notes.insert(0, f"Нужен уровень {item['level']}. Уровень героя неизвестен.")
    if incompatible:
        return result("Разные типы предметов", "warn", "Проверь набор, вторую руку и требования умений.")
    losses = [key for key in (*_DEFENCE, *_ATTRIBUTES, "spirit") if changes.get(key, 0) < 0]
    if losses:
        notes.insert(
            1 if unique else 0, "Потери при замене — " + _short_changes(losses, changes).rstrip(".") + "."
        )
    if cyclone and selected == "Weapon1" and kind != "sword2":
        return result("Проверь тип оружия", "warn", _GUIDE[slot])
    if cyclone and selected in {"Weapon2", "Offhand2"}:
        return result(
            "Проверь второй набор",
            "warn",
            "Для Shroud проверь кинжал. При выборе баклера сверь его требования."
            if authored
            else "Сверь второй набор с требованиями текущих умений.",
        )
    if cyclone and selected in {"Weapon3", "Offhand3"}:
        return result(
            "Проверь парное оружие",
            "warn",
            "Для стоек в третьем наборе нужны два совместимых оружия."
            if authored
            else "Сверь обе руки с требованиями текущих умений.",
        )
    if selected.startswith("Offhand"):
        notes.insert(0, "Проверь совместимость с оружием в правой руке.")
        if cyclone:
            return result("Проверь левую руку", "warn", "Гайд предлагает двуручный меч в основном наборе.")
    if slot == "Flask1":
        return flasks.compare(item, current, level, notes)
    if unique:
        return result("Сравни особые эффекты", "warn")
    if slot == "Charm1":
        return result(
            "Проверь эффект", "neutral", "Сверь длительность, расход зарядов и условие срабатывания."
        )
    if not current:
        if cyclone and slot in _GUIDE:
            notes.append(_GUIDE[slot])
        return result("Нет надетой вещи", "neutral", "Сохрани надетую вещь в этом слоте для сравнения.")
    if (
        slot == "Weapon1"
        and not all("pdps" in it["stats"] for it in (item, current))
        and (
            kind not in {"wand", "staff", "sceptre"}
            or any("aps" in it["stats"] for it in (item, current))
            or any(key in priority for key in ("pdps", "edps", "dps", "aps"))
        )
    ):
        return result(
            "Не хватает данных", "warn", "Для расчёта нужны физический урон оружия и атаки в секунду."
        )
    missing_chance = _CHANCE_HEADERS & (item["stats"].keys() ^ current["stats"].keys())
    if _partial(item) or _partial(current) or (custom and missing_chance):
        return result(
            "Сверь свойства в игре",
            "warn",
            "Не все свойства удалось сравнить. Прочерк означает, что значение неизвестно.",
        )
    if custom:
        if not level and item["level"]:
            return result("Проверь уровень", "warn")
        if selected.startswith("Offhand"):
            return result("Проверь левую руку", "warn")
        if any(value > current.get("requirements", {}).get(key, 0) for key, value in needs.items()):
            return result("Проверь требования", "warn")
        gain = [key for key in priority if changes.get(key, 0) > 0]
        lost = [key for key in priority if changes.get(key, 0) < 0]
        if gain:
            notes.insert(0, "Получишь " + _short_changes(gain, changes).rstrip(".") + ".")
        other_losses = [key for key in lost if key not in losses]
        if other_losses:
            notes.insert(
                0, "Потери по приоритетам — " + _short_changes(other_losses, changes).rstrip(".") + "."
            )
        if gain and (lost or losses):
            return result("Есть плюсы и потери", "warn")
        if gain:
            return result("Выше по твоим приоритетам", "good")
        if lost:
            return result("Ниже по твоим приоритетам", "warn")
        if losses:
            return result("Есть потери при замене", "warn")
        if not any(key in it["stats"] for key in priority for it in (item, current)):
            return result("Нет выбранных свойств", "neutral", "Сверь остальные свойства в игре.")
        return result("По приоритетам без изменений", "neutral", "Сверь остальные свойства в игре.")
    if not changes:
        return result(
            "Нет разницы в числах" if rows else "Недостаточно данных",
            "neutral",
            "Сверь остальные свойства в игре. Условные эффекты не сравнивались.",
        )
    if not cyclone:
        return result(
            "Сравни характеристики", "neutral", "Показана разница по предметам. Приоритеты билда неизвестны."
        )
    # Не складываем несопоставимые единицы в баллы. Скорость уже вошла в урон/с.
    keys = tuple(
        k
        for k in dict.fromkeys((*priority, *_DEFENCE, *_ATTRIBUTES, "spirit"))
        if k in changes and k not in {"dps", "aps"}
    )
    gain = [k for k in keys if changes[k] > 0]
    lost = [k for k in keys if changes[k] < 0]
    if gain:
        notes.insert(0, "Получишь " + _short_changes(gain, changes).rstrip(".") + ".")
    other_losses = [k for k in lost if k not in losses]
    if other_losses:
        notes.insert(0, "Потери по гайду — " + _short_changes(other_losses, changes).rstrip(".") + ".")
    if gain and lost:
        return result("Есть плюсы и потери", "warn")
    if not level and item["level"]:
        return result("Проверь уровень", "warn")
    if gain and any(k in priority for k in gain):
        return result("Похоже на улучшение", "good")
    if lost:
        return result("Лучше оставить текущую", "bad")
    return result("Сравни свойства", "neutral", _GUIDE.get(slot, "Проверь остальные свойства в игре."))
