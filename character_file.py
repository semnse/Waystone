"""Предпросмотр локального ответа GGG Get Character для PoE 2, без доступа к аккаунту.

https://www.pathofexile.com/developer/docs/reference#characters-get
Слоты сверены с PathOfBuildingCommunity/PathOfBuilding-PoE2 v0.25.0,
src/Classes/ImportTab.lua, ImportItem. Файл PoB может содержать и другой ответ.
"""

import json
import re
import unicodedata
from pathlib import Path

import affix_language
import gear

MAX_BYTES = 2 * 1024 * 1024
_ERROR = "Нужен JSON с экипировкой одного героя PoE 2. В PoB 2 выбери героя и нажми Items and Skills."
_KINDS = {
    "Helm": "helm",
    "BodyArmour": "body",
    "Boots": "boots",
    "Gloves": "gloves",
    "Amulet": "amulet",
    "Belt": "belt",
    "Ring": "ring",
    "Ring2": "ring",
}
_SLOTS = {key: gear._CLASSES[kind][0] for key, kind in _KINDS.items()}
_SLOTS["Ring2"] = "Ring2"
for _side in ("Weapon", "Offhand"):
    _SLOTS.update({_side: _side + "1", _side + "2": _side + "2", _side + "3": _side + "3"})
_FLASKS = ("Flask1", "Flask2", "Charm1", "Charm2", "Charm3")
_MODS = ("enchantMods", "runeMods", "implicitMods", "explicitMods")
_FRAMES = {
    0: "normal",
    1: "magic",
    2: "rare",
    3: "unique",
    9: "unique",
    10: "unique",
    11: "normal",
    12: "magic",
    13: "rare",
    14: "unique",
}
_TAGS = re.compile(r"\[(?:[^\[\]|]+\|)?([^\[\]|]+)\]")


def _text(value, limit=512):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError
    return _TAGS.sub(r"\1", unicodedata.normalize("NFKC", value)).strip()


def _title(value):
    name = _text(value, 128)
    if not re.fullmatch(r"[\w '’‘.,\-–—&()«»!]+", name) or not any(c.isalpha() for c in name):
        raise ValueError
    return name


def _list(obj, key, limit=48):
    values = obj.get(key, [])
    if not isinstance(values, list) or len(values) > limit:
        raise ValueError
    return values


def _slot(item):
    key = item.get("inventoryId")
    if key == "Flask":
        x = item.get("x")
        return _FLASKS[x] if type(x) is int and 0 <= x < len(_FLASKS) else None
    return _SLOTS.get(key) if isinstance(key, str) else None


def _kind(item, slot, base, props):
    """Не определять тип оружия по урону, размеру иконки или названию редкой вещи."""
    fixed = _KINDS.get(item["inventoryId"])
    if slot.startswith("Charm"):
        fixed = "charm"
    names = [item.get("itemClass", ""), *(p.get("name", "") for p in props if not p.get("values"))]
    for name in names:
        alias = gear._normal(_text(name)).replace("-", " ")
        if alias in gear._CLASS_INDEX:
            kind, family = gear._CLASS_INDEX[alias]
            if (fixed and kind != fixed) or not gear._fits(
                {"slot": family, "kind": kind}, gear._family(slot)
            ):
                raise ValueError
            return kind
    if fixed:
        return fixed
    # Основа может подтвердить однозначный класс, но «Sword» не определяет число рук.
    normalized = gear._normal(base).replace("-", " ")
    for alias, (kind, family) in gear._CLASS_INDEX.items():
        if family == gear._family(slot) and (normalized == alias or normalized.endswith(" " + alias)):
            return kind
    return "unknown"


def _property(prop):
    name = gear._normal(_text(prop.get("name"))).rstrip(":")
    values = []
    for pair in _list(prop, "values", 12):
        if not isinstance(pair, list) or not pair:
            raise ValueError
        values.append(gear._normal(_text(pair[0], 100)).translate(str.maketrans("–—−", "---")))
    return name, values


def _headers(props, family, gaps):
    lines = []
    missed = 0
    for prop in props:
        name, values = _property(prop)
        if name in gear._PROP_KEYS:
            lines.append(name + ": " + ", ".join(values))
        elif family in {"Flask1", "Charm1"}:
            # Режим отображения 3. Вставлять только значения с числовым индексом.
            # Однократная подстановка без повторной обработки самих значений.
            substitutions = {f"{{{i}}}": value for i, value in enumerate(values)}
            lines.append(re.sub(r"\{\d{1,2}\}", lambda m, subs=substitutions: subs.get(m[0], m[0]), name))
        elif name not in {"quality", "качество", "weapon range", "дальность оружия"} and values:
            gaps.append("ward" if name in ("runic ward", "руническая защита") else "header")
            missed += 1
    stats, bad = gear._properties(lines, family, gaps=gaps)
    if bad and family == "Flask1":
        gaps.append("header")
    return stats, missed + int(bad)


def _requirements(item):
    lines = []
    missed = 0
    for prop in _list(item, "requirements"):
        if not isinstance(prop, dict):
            raise TypeError
        name, values = _property(prop)
        if (
            len(values) == 1
            and re.fullmatch(r"\d{1,4}", values[0])
            and any(name in aliases.split("|") for aliases in gear._REQ_LABELS.values())
        ):
            lines.append(f"{name}: {values[0]}")
        else:
            missed += 1
    level, attrs, unmet = gear._requirements(lines)
    return level, attrs, unmet, missed


def _card(item, slot, *, include_mod_lines=False):
    if item.get("identified") is not True or item.get("realm") not in {None, "poe2"}:
        raise ValueError
    base = _title(item.get("baseType") or item.get("typeLine"))
    name = _title(item.get("name") or item.get("typeLine") or base)
    rarity = gear._RARITY.get(_text(item.get("rarity") or item.get("frameTypeId") or "").casefold())
    frame = item.get("frameType")
    if not rarity and type(frame) is int:
        rarity = _FRAMES.get(frame)
    ilvl = item.get("ilvl", item.get("itemLevel", 0))
    if not rarity or type(ilvl) is not int or not 0 <= ilvl <= 999:
        raise ValueError
    props = _list(item, "properties")
    if not all(isinstance(p, dict) for p in props):
        raise ValueError
    kind = _kind(item, slot, base, props)
    family, classes = gear._CLASSES.get(kind, (gear._family(slot), ""))
    gaps = []
    stats, missed = _headers(props, family, gaps)
    level, requirements, unmet, unknown_reqs = _requirements(item)
    missed += unknown_reqs + int(kind in {"unknown", "sword"})
    if unknown_reqs:
        gaps.append("requirements")
    if kind in {"unknown", "sword"}:
        gaps.append("kind")
    # Бонусы вставленных рун представлены в runeMods. Не добавляем содержимое
    # socketedItems второй раз. Условные эффекты не считаем постоянными.
    for field, code in (
        ("bondedMods", "bonded"),
        ("grantedSkills", "special"),
        ("weaponRequirements", "requirements"),
        ("utilityMods", "special"),
    ):
        if item.get(field):
            gaps.append(code)
            missed += 1
    capture = affix_language.Capture() if include_mod_lines else None
    block = 0
    for field in _MODS:
        for mod in _list(item, field):
            block += 1
            text = _text(mod.get("description") if isinstance(mod, dict) else mod, 1024)
            lines = text.splitlines()
            if not lines or len(lines) > 12:
                raise ValueError
            for line in lines:
                partial, _ = gear._modifiers(
                    stats, [line.strip()], family, requirements=requirements, gaps=gaps
                )
                missed += int(partial)
                if capture is not None:
                    hint = {"kind": field.removesuffix("Mods"), "block": block}
                    flags = mod.get("flags") if isinstance(mod, dict) else None
                    if isinstance(flags, dict):
                        for flag in ("desecrated", "fractured", "crafted"):
                            if flags.get(flag) is True:
                                hint[flag] = True
                    capture.add(line.strip(), hint)
    if any(abs(v) >= 1e10 for v in stats.values()):
        raise ValueError
    if not stats:
        gaps.append("no_stats")
    return {
        "name": name,
        "base": base,
        "item_class": classes.split("|")[0],
        "slot": family,
        "kind": kind,
        "rarity": rarity,
        "item_level": ilvl,
        "level": level,
        "requirements": requirements,
        "unmet": unmet,
        "identified": True,
        "corrupted": item.get("corrupted") is True or item.get("doubleCorrupted") is True,
        "stats": stats,
        **gear.gap_fields(gaps),
        "unknown_count": missed,
        **(capture.fields() if capture is not None else {}),
    }


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def _reject_constant(_):
    raise ValueError


def read_character(raw):
    if not isinstance(raw, (str, bytes)) or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if len(raw) > MAX_BYTES:
        raise ValueError
    result = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique, parse_constant=_reject_constant)
    if not isinstance(result, dict) or not isinstance(result.get("character"), dict):
        raise TypeError
    char = result["character"]
    equipped = _list(char, "equipment", 64)
    # Character.realm может быть pc, xbox или sony и для второй игры.
    # Item.realm, skills и passives.specialisations — признаки именно PoE 2.
    passives = char.get("passives")
    poe2 = (
        char.get("realm") == "poe2"
        or any(isinstance(it, dict) and it.get("realm") == "poe2" for it in equipped)
        or isinstance(char.get("skills"), list)
        or (isinstance(passives, dict) and isinstance(passives.get("specialisations"), dict))
    )
    if (
        not poe2
        or char.get("deleted")
        or not equipped
        or char.get("realm") not in (None, "pc", "xbox", "sony", "poe2")
    ):
        raise ValueError
    level = char.get("level")
    if type(level) is not int or not 1 <= level <= 100:
        raise ValueError
    name = _title(char.get("name"))
    league = _title(char["league"]) if char.get("league") else ""
    return char, name, league, level


def _character(raw):
    char, name, league, level = read_character(raw)
    return char["equipment"], name, league, level


def preview(raw: bytes | str, *, include_mod_lines=False) -> dict:
    """Прочитать только character.equipment. Не сохранять исходный JSON и пропущенные строки."""
    try:
        equipped, name, league, level = _character(raw)
    except (ValueError, TypeError, RecursionError):
        raise ValueError(_ERROR) from None
    items = {}
    seen = set()
    duplicates = False
    for item in equipped:
        if not isinstance(item, dict) or not (slot := _slot(item)):
            continue
        if slot in seen:
            duplicates = True
            items.pop(slot, None)
            continue
        seen.add(slot)
        try:
            items[slot] = _card(item, slot, include_mod_lines=include_mod_lines)
        except (ValueError, TypeError):
            continue
    if not items:
        raise ValueError("В ответе нет опознанных вещей, которые удалось привязать к слотам PoE 2.")
    warnings = ["Активный набор оружия в ответе не указан. Проверь выбранный набор."]
    if duplicates:
        warnings.append("Для одного слота нашлось несколько вещей. Спорные слоты пропущены.")
    if len(items) < len(equipped):
        warnings.append("Часть вещей пропущена. Проверь слоты перед сохранением.")
    if any(it["partial"] for it in items.values()):
        warnings.append("Часть характеристик не удалось сравнить. Проверь их в игре.")
    return {
        "items": items,
        "warnings": warnings,
        "skipped": len(equipped) - len(items),
        "weapon_set": 1,
        "source": "PoE 2 · ответ GGG",
        "name": name,
        "league": league,
        "level": level,
    }


def read_preview(path: Path, *, include_mod_lines=False) -> dict:
    """Только явно выбранный локальный файл, без поиска каталогов и сетевых запросов."""
    if str(path).startswith(("\\\\", "//")):
        raise ValueError("Выбери локальную копию JSON на компьютере.")
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
    except OSError:
        raise ValueError("Не удалось прочитать выбранный файл. Проверь его доступность.") from None
    return preview(raw, include_mod_lines=include_mod_lines)
