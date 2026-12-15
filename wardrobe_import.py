"""Предпросмотр локального XML или кода Path of Building 2. Без сети и записи.

Формат из https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/tree/dev/src/Classes
ItemsTab.lua:Save — активный набор и его слоты. Item.lua:BuildRaw — строки вещи.
ImportTab.lua:ImportItem — названия слотов. Build Sharing — zlib и URL-safe Base64.
"""

import base64
import binascii
import re
import unicodedata
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

import affix_language
import gear

MAX_BYTES = 4 * 1024 * 1024
_TOO_LARGE = "Экспорт PoB2 слишком большой. Нужен файл до 4 МБ, в том числе после распаковки."
_BAD_INPUT = "Нужен XML или код из Build Sharing в Path of Building 2. Ссылки не загружаются."
_BAD_SET = "Не удалось определить активный комплект PoB2. Выбери его в PoB2 и сохрани заново."
_SLOTS = {
    "Helmet": "Helm1",
    "Body Armour": "BodyArmour1",
    "Gloves": "Gloves1",
    "Boots": "Boots1",
    "Amulet": "Amulet1",
    "Belt": "Belt1",
    "Ring 1": "Ring1",
    "Ring 2": "Ring2",
    "Flask 1": "Flask1",
    "Flask 2": "Flask2",
    **{f"Charm {n}": f"Charm{n}" for n in range(1, 4)},
    **{
        f"Weapon {hand}{suffix}": f"{family}{n}"
        for n, suffix in enumerate(("", " Swap", " Set 3"), 1)
        for hand, family in ((1, "Weapon"), (2, "Offhand"))
    },
}
_FIXED = {
    "Helm1": "helm",
    "BodyArmour1": "body",
    "Ring1": "ring",
    "Belt1": "belt",
    "Boots1": "boots",
    "Gloves1": "gloves",
    "Amulet1": "amulet",
    "Charm1": "charm",
}
# В отличие от названия редкой вещи, последняя часть базового типа часто однозначна.
# Общие Sword и Blade намеренно отсутствуют. Сверено с src/Data/Bases в PoB2.
_BASE_ENDINGS = {
    "bow": "bow shortbow greatbow warbow",
    "crossbow": "crossbow",
    "sword1": "shortsword broadsword scimitar cutlass falchion sabre",
    "sword2": "longsword greatsword claymore",
    "mace1": "club hammer mace",
    "mace2": "greatclub greathammer maul greatmace",
    "dagger": "dagger knife kris dirk",
    "spear": "spear",
    "sceptre": "sceptre scepter",
    "staff": "staff",
    "quarterstaff": "quarterstaff",
    "wand": "wand",
    "talisman": "talisman",
    "shield": "shield targe",
    "buckler": "buckler",
    "focus": "focus",
    "quiver": "quiver",
}
_ENDINGS = {word: kind for kind, names in _BASE_ENDINGS.items() for word in names.split()}
_TAG = re.compile(
    r"^\{(?:rune|crafted|enchant|fractured|desecrated|mutated|prefix|suffix|unscalable|"
    r"tags:[a-zA-Z0-9_, -]+)\}"
)


class _BoundedTree(ET.TreeBuilder):
    def __init__(self):
        super().__init__()
        self.depth = 0
        self.count = 0

    def doctype(self, name, pubid, system):
        raise ValueError("Экспорт с DTD не поддерживается.")

    def start(self, tag, attrs):
        self.depth += 1
        self.count += 1
        if self.depth > 40 or self.count > 30000 or len(attrs) > 128:
            raise ValueError(_TOO_LARGE)
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def _root(raw: bytes | str) -> ET.Element:
    if not isinstance(raw, (str, bytes)) or not raw:
        raise ValueError(_BAD_INPUT)
    if len(raw) > MAX_BYTES:
        raise ValueError(_TOO_LARGE)
    try:
        if isinstance(raw, str):
            raw = raw.encode("utf-8")
            if len(raw) > MAX_BYTES:
                raise ValueError(_TOO_LARGE)
        data = raw.removeprefix(b"\xef\xbb\xbf").strip()
        if not data.startswith(b"<"):
            code = b"".join(data.split())
            encoded = base64.b64decode(code + b"=" * (-len(code) % 4), altchars=b"-_", validate=True)
            stream = zlib.decompressobj()
            data = stream.decompress(encoded, MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError(_TOO_LARGE)
            if not stream.eof or stream.unused_data:
                raise ValueError(_BAD_INPUT)
        parser = ET.XMLParser(target=_BoundedTree())
        root = ET.fromstring(data.decode("utf-8-sig").strip(), parser=parser)
    except (UnicodeError, ET.ParseError, binascii.Error, zlib.error) as exc:
        raise ValueError(_BAD_INPUT) from exc
    if root.tag != "PathOfBuilding2" or len(root.findall("Items")) != 1:
        raise ValueError(_BAD_INPUT)
    return root


def _document(raw: bytes | str) -> ET.Element:
    return _root(raw).findall("Items")[0]


def combat_model(raw: bytes | str) -> dict | None:
    """A bounded, in-memory build for a separately confirmed personal import."""
    root = _root(raw)
    for key in ("Build", "Items", "Skills", "Tree"):
        if len(root.findall(key)) != 1:
            return None
    build = root.findall("Build")[0]
    level = build.get("level", "")
    tree = root.findall("Tree")[0]
    if not re.fullmatch(r"[1-9]\d?|100", level) or not tree.findall("Spec"):
        return None
    if not all(re.fullmatch(r"\d+_\d+", node.get("treeVersion", "")) for node in tree.findall("Spec")):
        return None
    skills = root.findall("Skills")[0]
    sets = skills.findall("SkillSet")
    active = [v for v in sets if v.get("id") == skills.get("activeSkillSet", "1")] if sets else [skills]
    if len(active) != 1:
        return None
    choices = {}
    for i, group in enumerate(active[0].findall("Skill"), 1):
        if group.get("enabled") == "false":
            continue
        gem = next(
            (
                g
                for g in group.findall("Gem")
                if g.get("enabled") != "false" and "Support" not in g.get("gemId", "") and g.get("nameSpec")
            ),
            None,
        )
        if gem is not None:
            choices[i] = gem.get("nameSpec", "")[:90]
    if not choices:
        return None
    for child in list(root):
        if child.tag not in ("Build", "Tree", "Config", "Items", "Skills", "Calcs"):
            root.remove(child)
    for node in root.iter():
        for attr in ("note", "itemPbURL", "accountName", "characterName", "lastAccountHash"):
            node.attrib.pop(attr, None)
        if node.tag == "Item" and node.text:
            node.text = re.sub(r"(?im)^[ \t]*(?:Unique ID|League|Note):[^\n]*\n?", "", node.text)
    main = build.get("mainSocketGroup", "1")
    return {
        "level": int(level),
        "skills": choices,
        "main": int(main)
        if main.isdigit() and len(main) < 5 and int(main) in choices
        else next(iter(choices)),
        "xml": ET.tostring(root, encoding="unicode"),
    }


def _active_set(items: ET.Element) -> tuple[ET.Element, int]:
    sets = items.findall("ItemSet")
    if not sets:
        selected = items  # Старый вариант PoB2 с Slot прямо внутри Items.
    else:
        selected_id = items.get("activeItemSet")
        matches = [s for s in sets if selected_id is None or s.get("id") == selected_id]
        if len(matches) != 1:
            raise ValueError(_BAD_SET)
        selected = matches[0]
    number = selected.get("weaponSet", items.get("weaponSet"))
    if number is None:
        number = "2" if selected.get("useSecondWeaponSet") == "true" else "1"
    if number not in ("1", "2", "3"):
        raise ValueError(_BAD_SET)
    return selected, int(number)


def _kind(slot: str, base: str, metadata: str) -> str:
    family = gear._family(slot)
    if family in _FIXED:
        return _FIXED[family]
    if family == "Flask1":
        if re.search(r"\blife flask\b", base):
            return "life_flask"
        if re.search(r"\bmana flask\b", base):
            return "mana_flask"
        return "unknown"
    if metadata:
        category = metadata.split("/")[-2] if "/" in metadata else ""
        for kind in _BASE_ENDINGS:
            if category in {s.replace(" ", "") for s in gear._CLASSES[kind][1].split("|")}:
                return kind
    return _ENDINGS.get(base.split()[-1], "unknown")


def _details(raw: str):
    if not 1 <= len(raw) <= 24000:
        raise ValueError
    raw = unicodedata.normalize("NFKC", raw)
    lines = [" ".join(s.split()) for s in raw.splitlines() if s.strip()]
    if not 3 <= len(lines) <= 180 or any(len(s) > 512 for s in lines):
        raise ValueError
    rarity = re.fullmatch(r"Rarity: (Normal|Magic|Rare|Unique)", lines[0], re.IGNORECASE)
    if not rarity:
        raise ValueError
    # Исключаем заметки, торговые ссылки, ID предмета и прочие поля экспорта.
    end = next(
        (
            i
            for i, s in enumerate(lines)
            if re.match(r"(?i)(?:note|заметка|примечание)\s*:|[@#$]|https?://", s)
        ),
        len(lines),
    )
    lines = lines[:end]
    split = next((i for i, s in enumerate(lines) if re.fullmatch(r"Implicits: \d{1,3}", s)), None)
    if split is None or int(lines[split].partition(":")[2]) > len(lines) - split - 1:
        raise ValueError
    names = []
    headers = {}
    for line in lines[1:split]:
        name, colon, value = line.partition(":")
        if not colon and not headers:
            if not re.fullmatch(r"[\w '’‘.,\-–—&()«»!]{1,128}", line) or not any(c.isalpha() for c in line):
                raise ValueError
            names.append(line)
        elif colon:
            key = gear._normal(name)
            if key in {"item level", "levelreq", "base type id", *gear._PROP_KEYS} and key in headers:
                raise ValueError
            headers[key] = value.strip()
    if len(names) not in (1, 2):
        raise ValueError
    if any(s.lower() in ("unidentified", "неопознано", "не опознано") for s in lines):
        raise ValueError
    return rarity[1].lower(), names, headers, lines[split + 1 :], int(lines[split].partition(":")[2])


def _card(node: ET.Element, slot: str, *, include_mod_lines=False) -> dict:
    rarity, names, headers, mods, implicit_count = _details(node.text or "")
    kind = _kind(slot, gear._normal(names[-1]), headers.get("base type id", "").lower())
    family = gear._family(slot)
    if kind == "unknown":
        if family == "Flask1":
            raise ValueError
        origin, item_class = family, "Тип не указан"
    else:
        origin, aliases = gear._CLASSES[kind]
        item_class = aliases.split("|")[0].title()
        if origin != family and not (family == "Offhand1" and kind in gear.DUAL_WIELD):
            raise ValueError
    level, ilvl = headers.get("levelreq", "0"), headers.get("item level", "0")
    if not re.fullmatch(r"\d{1,3}", level) or not re.fullmatch(r"\d{1,3}", ilvl):
        raise ValueError
    display = [f"{key}: {gear._normal(value)}" for key, value in headers.items() if key in gear._PROP_KEYS]
    stats, bad_header = gear._properties(display, origin)
    gaps = []
    fixed = []
    skipped = 0
    capture = affix_language.Capture() if include_mod_lines else None
    for index, line in enumerate(mods):
        # Только готовые числа. Не выбираем вариант, не интерполируем диапазоны
        # и не считаем редакторские или отключённые строки характеристиками героя.
        kinds = set()
        while tag := _TAG.match(line):
            kinds.add(tag[0][1:-1])
            line = line[tag.end() :].strip()
        if line.startswith("{disabled}"):
            continue
        if "{" in line or "}" in line or re.search(r"\(-?\d+(?:\.\d+)?--?\d", line):
            skipped += 1
            continue
        fixed.append(line)
        if capture is not None:
            kind_hint = "implicit" if index < implicit_count else "explicit"
            for choice in ("prefix", "suffix", "desecrated", "enchant", "rune"):
                if choice in kinds:
                    kind_hint = choice
            capture.add(
                line,
                {
                    "kind": kind_hint,
                    **{k: True for k in kinds if k in ("fractured", "crafted", "desecrated")},
                },
            )
    _, unknown = gear._modifiers(stats, fixed, origin, gaps=gaps)
    if kind == "unknown":
        gaps.append("kind")
    if not stats:
        gaps.append("no_stats")
    if not int(ilvl) or not int(level):
        gaps.append("level")
    if skipped:
        gaps.append("variant")
    if bad_header:
        gaps.append("header")
    if origin in {*gear._LOCAL_DEFENCE, "Weapon1", "Charm1", "Flask1"}:
        gaps.append("pob_local")
    if "runic ward" in headers:
        gaps.append("ward")
    if node.find("ModRange") is not None:
        gaps.append("pob_range")
    return {
        "name": names[0],
        "base": names[-1],
        "kind": kind,
        "slot": origin,
        "item_class": item_class,
        "rarity": rarity,
        "level": int(level),
        "item_level": int(ilvl),
        "requirements": {},
        "unmet": [],
        "identified": True,
        "corrupted": any(s in {"Corrupted", "Twice Corrupted"} for s in mods),
        "stats": stats,
        **gear.gap_fields(gaps),
        "unknown_count": len(unknown) + skipped,
        "unknown_lines": unknown,
        **(capture.fields() if capture is not None else {}),
    }


def preview(raw: bytes | str, *, include_mod_lines=False, include_model=False) -> dict:
    """Только предложения. Выбранные слоты подтверждает игрок до изменения профиля."""
    items = _document(raw)
    selected, weapon_set = _active_set(items)
    entries = {}
    for node in items.findall("Item"):
        key = node.get("id", "")
        if not re.fullmatch(r"[1-9]\d{0,8}", key) or key in entries:
            raise ValueError(_BAD_SET)
        entries[key] = node
    cards = {}
    skipped = 0
    seen = set()
    for ref in selected.findall("Slot"):
        key = ref.get("itemId", "")
        if key == "0":
            continue
        slot = _SLOTS.get(ref.get("name", ""))
        if not slot or key not in entries:
            skipped += 1
            continue
        if slot in seen:
            raise ValueError(_BAD_SET)
        seen.add(slot)
        try:
            cards[slot] = _card(entries[key], slot, include_mod_lines=include_mod_lines)
        except ValueError:
            skipped += 1
    if not cards:
        raise ValueError("В активном комплекте PoB2 нет подходящих вещей. Проверь импорт Items and Skills.")
    warnings = [
        "В PoB2 могут быть плановые вещи. Подтверди только то, что сейчас надето на этом герое.",
        "PoB2 не передаёт все требования к характеристикам и итоговый урон оружия. Сверь их в игре.",
    ]
    if any(slot.startswith(("Weapon", "Offhand")) for slot in cards):
        warnings.append("Сверь оружие и левую руку. Если нет ID базы, тип определён по её названию.")
    if count := sum(card["partial"] for card in cards.values()):
        warnings.append(
            f"Неполных карточек — {count}. Если важны пропущенные свойства, обнови эти вещи из игры."
        )
    if skipped:
        warnings.append(f"Пропущено занятых слотов — {skipped}. Проверь их вручную.")
    model = combat_model(raw) if include_model else None
    return {
        **({"model": model} if model else {}),
        "source": "Path of Building 2",
        "items": cards,
        "weapon_set": weapon_set,
        "warnings": warnings,
        "skipped": skipped,
    }


def read_preview(path: Path, *, include_mod_lines=False, include_model=False) -> dict:
    """Прочитать один локальный файл по выбору игрока."""
    if str(path).startswith(("\\\\", "//")) or not path.is_file():
        raise ValueError("Выбери локальный XML или текстовый файл с кодом PoB2.")
    with path.open("rb") as source:
        return preview(
            source.read(MAX_BYTES + 1), include_mod_lines=include_mod_lines, include_model=include_model
        )
