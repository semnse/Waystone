"""Read-only PoE 2 Build Planner v1 files and offline guidance.

Format and markup: https://www.pathofexile.com/developer/docs/game
The guide text is a snapshot (2026-12-12), not a live build or a player scan.
The file is authoritative for item, gem and passive lists. See SOURCE and
_VARIANTS for the author's instructions and https://poe2db.tw/us/ for gem IDs.
"""

import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

SOURCE = "https://mobalytics.gg/poe-2/builds/cyclone-duelist-build-leveling-starter"
_VARIANT_URL = SOURCE + "?ws-ngf5-f7d82102-7e77-4a44-ad24-33b67e8ae7bf=activeVariantId%2C"
_VARIANTS = {"Lvl 1-23": "default-variant", "Lvl 23-46": "5"}
_CAMPAIGN = "MY Character (Campaign End)"
_MANUAL = (_CAMPAIGN, "Early Endgame", "Endgame", "Late Endgame")
_UNIT = r"(?:lvls?|lvs?|levels?|лвл?|ур(?:овень|овни|овня|овней|овнях|овням)?)\.?"
_LEVELS = re.compile(
    rf"(?<![\w.])(?P<prefix>(?:{_UNIT}|от|с|from)\s*)?"
    r"(?P<low>\d{1,3})\s*(?:[-–—−→~]|\bto\b|\bдо\b|\bпо\b)\s*"
    rf"(?:{_UNIT}\s*)?(?P<high>\d{{1,3}})(?:\s*(?P<suffix>{_UNIT}))?(?![\w.])",
    re.IGNORECASE,
)
_OPEN_LEVEL = re.compile(
    rf"(?<![\w.])(?P<prefix>(?:{_UNIT}|от|с|from)\s*)?(?P<low>\d{{1,3}})\s*"
    rf"\+(?:\s*(?P<suffix>{_UNIT}))?(?![\w.])",
    re.IGNORECASE,
)
_FROM_LEVEL = re.compile(
    rf"(?<![\w.])(?P<prefix>от|с|from)\s+(?P<low>\d{{1,3}})\s*(?P<suffix>{_UNIT})(?!\w)",
    re.IGNORECASE,
)
_NON_LEVEL = re.compile(r"\b(?:acts?|акты?|глав[аы]|tiers?|maps?|карты|тиры?|patch|патч)\s*$", re.IGNORECASE)
_NON_LEVEL_SUFFIX = re.compile(r"\s*(?:acts?|акты?|divs?|divine|chaos|exalts?|dps|урона)\b", re.IGNORECASE)
_NAMED_STAGE = re.compile(
    r"(?:acts?|акты?|глав[аы])\s*\d+(?:\s*[-–—]\s*\d+)?|"
    r"(?:early |late )?end\s?game|(?:ранний |поздний )?эндгейм|"
    r"campaign(?: end)?|кампания|конец кампании|level(?:l)?ing|прокачка|первые карты",
    re.IGNORECASE,
)
_SEPARATOR = re.compile(r" [-–—] | ?[|:•·] ?")
_TRIM = " \t\n-–—:|•·"
_MARKUP = re.compile(r"<(?:[a-z]+|rgb\([\d, ]+\))>\{([^{}]*)\}", re.IGNORECASE)


def _plain(value: str) -> str:
    """Strip Build Planner formatting, retaining line breaks and text."""
    for _ in range(5):
        result = _MARKUP.sub(r"\1", value)
        if result == value:
            break
        value = result
    return value.strip()


def _row(value, key="id") -> dict:
    # GGG permits both an id string and a record for a gem, support or node.
    if key == "id" and isinstance(value, str):
        value = {"id": value}
    if not isinstance(value, dict) or not isinstance(value.get(key), str) or not value[key].strip():
        raise ValueError(f"В записи сборки нужен строковый {key}.")
    return value


def _interval(row: dict) -> tuple[int, int]:
    limits = row.get("level_interval")
    if limits is None:
        return 1, 100
    if type(limits) is int:
        # Display convention for a single threshold in a third-party file.
        limits = [limits, 100]
    if (
        not isinstance(limits, list)
        or len(limits) != 2
        or any(type(n) is not int for n in limits)
        or not 0 <= limits[0] <= limits[1] <= 100
    ):
        raise ValueError("Некорректный диапазон level_interval в сборке.")
    return limits[0], limits[1]


class InvalidBuild(ValueError):
    """A decoded export is structurally invalid."""


def _validate_rows(data: dict, field: str) -> None:
    rows = data.get(field, [])
    if not isinstance(rows, list):
        raise InvalidBuild(f"Поле {field} должно содержать список.")
    if len(rows) > {"inventory_slots": 200, "passives": 750, "skills": 120, "support_skills": 32}[field]:
        raise ValueError(f"В файле слишком много записей {field}.")
    for entry in rows:
        row = _row(entry, "inventory_id" if field == "inventory_slots" else "id")
        _interval(row)
        for key in ("additional_text", "unique_name"):
            if not isinstance(row.get(key, ""), str):
                raise InvalidBuild(f"Поле {key} должно содержать текст.")
        if field == "passives":
            index = row.get("weapon_set", 0)
            if type(index) is not int or not 0 <= index <= 2:
                raise InvalidBuild("Поле weapon_set должно быть целым числом от 0 до 2.")
        if field == "inventory_slots":
            for key in ("slot_x", "slot_y"):
                index = row.get(key, 0)
                if type(index) is not int or index < 0:
                    raise InvalidBuild(f"Поле {key} должно быть неотрицательным целым числом.")
        if field == "skills":
            _validate_rows(row, "support_skills")


def _source(link: str) -> tuple[str, str]:
    """Only return navigable HTTP(S) links. Ignore Mobalytics tab parameters for grouping."""
    link = link.strip()
    try:
        url = urlsplit(link)
        if (
            url.scheme not in ("https", "http")
            or not url.hostname
            or url.username is not None
            or "\\" in link
            or any(c.isspace() or ord(c) < 32 for c in link)
        ):
            return "", ""
        port = url.port  # Also reject invalid ports on arbitrary guide links.
        if url.hostname in ("www.mobalytics.gg", "mobalytics.gg") and port is None:
            return link, "https://mobalytics.gg" + url.path.rstrip("/")
    except ValueError:
        return "", ""
    return link, link.rstrip("/")


def _stage(name: str, linked: bool) -> tuple[str, str, int, int, bool]:
    """Recognise author naming conventions. GGG itself specifies no stage syntax."""
    name = " ".join(name.split())
    for pattern in (_LEVELS, _OPEN_LEVEL, _FROM_LEVEL):
        for match in pattern.finditer(name):
            start = int(match["low"])
            end = int(match["high"]) if pattern is _LEVELS else 100
            if not 1 <= start <= end <= 100:
                continue
            left, right = name[: match.start()], name[match.end() :]
            if not match["prefix"] and not match["suffix"]:
                if _NON_LEVEL.search(left.rstrip(" ([")) or _NON_LEVEL_SUFFIX.match(right):
                    continue
                # Bare numbers in a sentence can be prices, damage or a patch.
                if left.strip(_TRIM + "([") and right.strip(_TRIM + ")]"):
                    continue
            if (left[-1:], right[:1]) in (("(", ")"), ("[", "]")):
                left, right = left[:-1], right[1:]
            left, right = left.strip(_TRIM), right.strip(_TRIM)
            if left and right and _NAMED_STAGE.fullmatch(left):
                left = ""
            family = " ".join(s for s in (left, right) if s)
            return match[0].strip(), family, start, end, False
    named = _NAMED_STAGE.match(name)
    if named and (delimiter := _SEPARATOR.match(name, named.end())):
        return named[0], name[delimiter.end() :], 1, 100, True
    parts = _SEPARATOR.split(name, maxsplit=1)
    if len(parts) == 2:
        prefix, suffix = parts
        if prefix in _MANUAL:
            return prefix, suffix, 1, 100, True
        if suffix in _MANUAL or _NAMED_STAGE.fullmatch(suffix):
            return suffix, prefix, 1, 100, True
        if linked:
            return prefix, name, 1, 100, True
    return name, name, 1, 100, True


def load_build(path: str | Path) -> dict:
    """Load a local .build without mutating its nested arrays or resolving external content."""
    path = Path(path)
    if path.suffix.casefold() != ".build":
        raise ValueError("Нужен файл Build Planner с расширением .build.")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError(f"Не удалось прочитать JSON в {path.name}.") from error
    return parse_build(data, path)


def parse_build(data, path):
    """Apply the same structural checks to file and versioned local copies."""
    path = Path(path)
    if not isinstance(data, dict) or not isinstance(data.get("name"), str) or not data["name"].strip():
        raise ValueError("В сборке отсутствует название name.")
    for field in ("author", "link", "ascendancy", "description"):
        if not isinstance(data.get(field, ""), str):
            raise InvalidBuild(f"Поле {field} должно содержать текст.")
    parts = ("passives", "skills", "inventory_slots")
    for field in parts:
        _validate_rows(data, field)
    if not any(data.get(field) for field in parts) and not data.get("description", "").strip():
        raise ValueError("В файле нет описания, умений, вещей или пассивных узлов.")

    name = data["name"].strip()
    author = data.get("author", "").strip()
    link, group = _source(data.get("link", ""))
    title, family, start, end, manual = _stage(name, bool(group))
    if not group:
        group = f"{author.casefold()} / {(family or name).casefold()}"
    cyclone = (
        group == SOURCE
        and author.casefold() == "ronarray"
        and title in ("Lvl 1-23", "Lvl 23-46", "Lvl 46-65", _CAMPAIGN, "Early Endgame", "Endgame")
    )
    source_url = _VARIANT_URL + _VARIANTS[title] if cyclone and title in _VARIANTS else link
    # Both defaults come from the recognised guide, never from fields in an export.
    # Versioned stages can retire the old walkthrough independently of equipment.
    profile = "cyclone" if cyclone else "generic"
    return {
        **data,
        "name": name,
        "family": family or name,
        "author": author,
        "ascendancy": data.get("ascendancy", "").strip(),
        "description": data.get("description", ""),
        "description_text": _plain(data.get("description", "")),
        "link": link,
        "group": group,
        "path": str(path.resolve()),
        "profile": profile,
        "gear_profile": profile,
        "updated_export": False,
        "title": title,
        "start": start,
        "end": end,
        "manual": manual,
        "source_url": source_url,
        "source_date": "2026-12-12" if cyclone else "",
    }


def order_key(build: dict) -> tuple:
    """Campaign first, followed by optional reference and endgame variants."""
    title = build["title"]
    rank = {
        _CAMPAIGN.casefold(): 1,
        "campaign end": 1,
        "конец кампании": 1,
        "early endgame": 2,
        "ранний эндгейм": 2,
        "первые карты": 2,
        "endgame": 3,
        "эндгейм": 3,
        "late endgame": 4,
        "поздний эндгейм": 4,
    }.get(title.casefold().replace("end game", "endgame"), 0)
    return (
        build["group"],
        build["manual"],
        build["start"],
        build["end"],
        rank,
        title.casefold(),
        build["path"],
    )


def group_builds(builds: list[dict]) -> dict[str, list[dict]]:
    """Split one folder/pack by guide and author while preserving unambiguous saved keys."""
    buckets: dict[str, dict[tuple[str, str], list[dict]]] = {}
    for build in builds:
        group = build["group"]
        family = build["family"]
        # A Mobalytics build page identifies one guide. Exported names may be truncated
        # differently on each tab. A generic website link alone is not a guide id.
        if group.startswith("https://mobalytics.gg/poe-2/builds/") or (
            build["link"]
            and build["title"] == build["name"]
            and (not build["manual"] or build["title"] in _MANUAL or _NAMED_STAGE.fullmatch(build["title"]))
        ):
            family = ""
        identity = build["author"].casefold(), " ".join(family.casefold().split())
        buckets.setdefault(group, {}).setdefault(identity, []).append(build)
    result = {}
    for group, variants in buckets.items():
        for identity, stages in variants.items():
            key = group
            if len(variants) > 1 and not any(b["profile"] == "cyclone" for b in stages):
                key = json.dumps([group, *identity], ensure_ascii=False, separators=(",", ":"))
            result[key] = sorted(stages, key=order_key)
    return result


def choose_stage(builds: list[dict], level: int) -> dict:
    """Prefer the later start on shared boundaries. Never assume campaign completion."""
    if not builds:
        raise ValueError("Нет доступных этапов сборки.")
    ranges = sorted((b for b in builds if not b["manual"]), key=order_key)
    eligible = [b for b in ranges if b["start"] <= level]
    for candidate in reversed(eligible):
        if level <= candidate["end"]:
            return candidate
    if eligible:
        return eligible[-1]
    return ranges[0] if ranges else builds[0]


def covers(stage: dict | None, level: int) -> bool:
    """An unknown level cannot prove that an author range was missed."""
    return bool(stage and (stage["manual"] or not level or stage["start"] <= level <= stage["end"]))


def next_stage(builds: list[dict], level: int) -> tuple[int, dict] | None:
    """Use the same selector as a level-up, including ties and resumed wider ranges."""
    if not builds or not level:
        return None
    current = choose_stage(builds, level)
    boundaries = {
        n for b in builds if not b["manual"] for n in (b["start"], b["end"] + 1) if level < n <= 100
    }
    for at in sorted(boundaries):
        stage = choose_stage(builds, at)
        if covers(stage, at) and (stage is not current or not covers(current, level)):
            return at, stage
    return None


def stage_preview(stage: dict, at: int, following: tuple[int, dict] | None = None) -> str:
    """Separate active links from unlocks that still lie ahead at the transition."""
    end_level = min(stage["end"], following[0] - 1) if following else stage["end"]
    info = advice({**stage, "end": end_level}, at)
    active, later = [], []
    for skill in info["skills"]:
        start = max(at, skill["start"])
        end = min(end_level, skill["end"])
        if start > end:
            continue
        if skill["active"]:
            active.append("  ·  ".join([skill["name"], *skill["active_supports"]]))
        else:
            later.append((start, skill["name"]))
        for link in skill["support_details"]:
            unlock = max(start, link["start"])
            if at < unlock <= min(end, link["end"]):
                later.append((unlock, skill["name"] + " + " + link["name"]))
    lines = [f"На уровне {at}", *active]
    if not active:
        lines.append("На этом уровне в файле нет активных умений.")
    if later:
        lines.append("Позже на этапе")
        lines.extend(f"Ур. {n}   ·   {name}" for n, name in sorted(set(later)))
    if info["description"]:
        lines.extend(["Заметки автора", info["description"]])
    elif info["tips"]:
        lines.extend(["Подсказки", *info["tips"]])
    return "\n\n".join(lines)


# Some internal ids retain older names, e.g. MartialTempo -> Rapid Attacks I.
# The first rank is not marked in these ids. Other guides may use unknown gems.
_NAMES = {
    "SkillGemParrySword": "Parry",
    "SkillGemParrySwordTwoHand": "Parry",
    "SkillGemPlayerDefault1HSword": "Sword Slash",
    "SkillGemPlayerDefault2HSword": "Sword Slash",
    "SkillGemGladiatorsProwess": "Gladiator's Prowess",
    "SkillGemHeraldOfAsh": "Herald of Ash",
    "SkillGemHeraldOfBlood": "Herald of Blood",
    "SupportGemChaosInfusion": "Chaos Attunement",
    "SupportGemLightningInfusion": "Lightning Attunement",
    "SupportGemConcentratedEffect": "Concentrated Area",
}
_RANKED = {
    "Rage": "Rage",
    "MartialTempo": "Rapid Attacks",
    "PrimalArmament": "Elemental Armament",
    "Burgeon": "Burgeon",
    "CloseCombat": "Close Combat",
    "AncestralCall": "Ancestral Call",
    "MagnifiedEffect": "Magnified Area",
    "Profusion": "Charge Profusion",
    "Clarity": "Clarity",
    "Execute": "Execute",
    "Brutality": "Brutality",
    "Aftershock": "Aftershock",
    "FastForward": "Compressed Duration",
}


def _gem_name(gem_id: str) -> str:
    code = gem_id.rsplit("/", 1)[-1]
    if code in _NAMES:
        return _NAMES[code]
    text = code.removeprefix("SkillGem").removeprefix("SupportGem")
    if code.startswith("SupportGem"):
        for suffix, rank in (("Three", "III"), ("Two", "II"), ("One", "I"), ("", "I")):
            if text.endswith(suffix) and (base := text.removesuffix(suffix)) in _RANKED:
                return f"{_RANKED[base]} {rank}"
    # Human-readable fallback for unrecognised identifiers, not an in-game lookup.
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text.replace("_", " ")).replace(" Of ", " of ") or code


def _bounds(row: dict, level: int) -> dict:
    start, end = _interval(row)
    return {
        "start": start,
        "end": end,
        # Zero is Waystone's sentinel for an unknown player level.
        "active": start <= level <= end if level else start <= 1 and end == 100,
        "has_interval": row.get("level_interval") is not None,
    }


def _passive(value, level: int) -> dict:
    row = _row(value)
    return {
        "id": row["id"],
        "weapon_set": row.get("weapon_set"),
        "note": _plain(row.get("additional_text", "")),
        **_bounds(row, level),
    }


def goal_problem(stage, key, level, taken):
    """Only a known exclusion can invalidate a saved node. Missing graph data cannot."""
    if key in taken:
        return "узел уже взят"
    if not stage:
        return f"для уровня {level} нет этапа"
    matches = [row for value in stage.get("passives", []) if (row := _row(value))["id"] == key]
    if not matches:
        return "узла нет на этом этапе"
    if level and not any(_bounds(row, level)["active"] for row in matches):
        return f"узел недоступен на уровне {level}"
    return ""


def _gear(row: dict, level: int) -> dict:
    note = _plain(row.get("additional_text", ""))
    lines = [line.strip() for line in note.splitlines() if line.strip()]
    name = row.get("unique_name", "").strip()
    if lines and (not name or name == lines[0]):
        name = lines.pop(0)
    stats = [
        re.sub(r"^\d+[.)]\s+", "", line)
        for line in lines
        if line.casefold() != "stat priority" and line.strip("-")
    ]
    return {
        "slot": row["inventory_id"],
        "slot_x": row.get("slot_x", 0),
        "slot_y": row.get("slot_y", 0),
        "name": name or row["inventory_id"],
        "note": note,
        "stats": stats,
        **_bounds(row, level),
    }


# Mechanical details checked in PoE2DB, e.g. /us/Cyclone, /us/Blade_Conduit,
# /us/Gladiators_Prowess, /us/Echoing_Strikes, /us/Trinity and /us/Worldcutter.
_NOTES = {
    "Bloodied Blade": "Зажми до Ready Stance и сразу нажми Charged Slash. По цели после Parry можно войти в Blood Stance.",
    "Charged Slash": "Из Ready Stance удар становится круговым. В начале кампании улучшай этот камень первым.",
    "Sword Slash": "Обычная атака мечом.",
    "Shroud": "Рывок с кинжалом. Для него в гайде выделен второй комплект оружия.",
    "Parry": "Парируй удар, затем порази ту же цель умением, которое расходует эффект Parried.",
    "Intimidate": "Используй крик рядом с врагами перед атакой, чтобы вызвать ударную волну.",
    "Herald of Ash": "Первый вариант для зачистки групп, если хватает духа.",
    "Cyclone": "Нужен двуручный меч или два меча. Пройди вихрем по заряженной земле, чтобы добавить урон молнией.",
    "Blade Conduit": "Оставляет заряженную землю на 4 секунды. Сразу пройди по ней с Cyclone.",
    "Herald of Blood": "Взрывает погибших врагов с кровопотерей. Проверь, что наносишь кровотечение.",
    "Attrition": "Усиливает удары в затяжных боях с редкими и уникальными врагами. Требует 30 духа.",
    "Worldcutter": "Нужен двуручный меч. В безопасное окно удерживай до полной зарядки и отпусти.",
    "Echoing Strikes": "Нужен хотя бы один заряд Frenzy. Расходует все такие заряды на следующий удар.",
    "Blood Rage": "Сначала накопи Rage. Умение тратит его на шанс получить заряды Frenzy.",
    "Gladiator's Prowess": "Нужны два меча. С зарядом Frenzy можно войти сразу в Blood Stance и Sand Stance.",
    "Engage": "После Parry ударь ту же цель, чтобы получить заряд Frenzy.",
    "Trinity": "Резервирует 100 духа. Следи, какая стихия наносит наибольший урон каждым ударом.",
}


def _skill(value, level: int, cyclone: bool, stage_start: int = 1) -> dict:
    row = _row(value)
    name = _gem_name(row["id"])
    bounds = _bounds(row, level)
    # Pinning a future stage is a preview, even for rows without their own threshold.
    if level and level < stage_start:
        bounds["active"] = False
    supports = []
    for raw in row.get("support_skills", []):
        support = _row(raw)
        support_bounds = _bounds(support, level)
        support_bounds["active"] = support_bounds["active"] and bounds["active"]
        supports.append(
            {
                "id": support["id"],
                "name": _gem_name(support["id"]),
                "note": _plain(support.get("additional_text", "")),
                **support_bounds,
            }
        )
    note = _plain(row.get("additional_text", ""))
    if not note and cyclone:
        note = _NOTES.get(name, "")
    return {
        "id": row["id"],
        "name": name,
        "supports": [s["name"] for s in supports],
        "active_supports": [s["name"] for s in supports if s["active"]],
        "support_details": supports,
        "note": note,
        **bounds,
    }


def _next_level(build: dict, level: int, skills: list, gear: list, passives: list) -> int | None:
    """Report the first change inside this stage, including removals after an inclusive end."""
    changes = set()

    def add(start, end):
        if start <= end:
            if level < start <= build["end"] and start > 1:
                changes.add(start)
            if level <= end < build["end"]:
                changes.add(end + 1)

    for row in (*skills, *gear, *passives):
        low, high = max(build["start"], row["start"]), min(build["end"], row["end"])
        add(low, high)
        for support in row.get("support_details", []):
            add(max(low, support["start"]), min(high, support["end"]))
    return min(changes, default=None)


def _cyclone_tips(title: str, level: int, skills: list[dict], gear: list[dict]) -> list[str]:
    if title == "Lvl 1-23":
        tips = [
            "Гайд · Зажми Bloodied Blade до Ready Stance и сразу нажми Charged Slash. Повторяй эту связку.",
            "Гайд · Первым улучшай Charged Slash. Поставь Rage I в Bloodied Blade для набора Rage.",
            "Гайд · Сравни двуручные мечи по физическому урону в секунду. На кольцах ищи добавочный физический урон.",
        ]
        if level >= 6:
            tips.append("Гайд · Перед сильной атакой вблизи врагов используй Intimidate.")
        if level >= 10:
            tips.append("Гайд · Если хватает духа, включи Herald of Ash для зачистки групп.")
        return tips
    if title == "Lvl 23-46":
        tips = [
            "Гайд · Пока нет Wake of Destruction, продолжай зажимать Bloodied Blade до Ready Stance и бей Charged Slash.",
            "PoE2DB · Для Wake of Destruction нужны 38-й уровень, 29 силы и 29 интеллекта.",
        ]
        if level >= 38:
            tips[1] = (
                "Гайд · Если ботинки уже надеты, пройди по их заряженному следу с Cyclone. При слабом уроне вернись к Charged Slash."
            )
        if level >= 31:
            tips.append(
                "Гайд · Для Cyclone можно создать заряженную землю через Blade Conduit. В файле порог 31, в описании автора 32+."
            )
        else:
            tips.append(
                "Гайд · Вблизи врага используй Intimidate перед ударом. Для долгого боя с боссом попробуй Attrition."
            )
        cyclone = next((s for s in skills if s["name"] == "Cyclone"), None)
        if cyclone and cyclone["supports"] == ["Rapid Attacks I", "Burgeon I", "Close Combat I"]:
            tips.append(
                "Файл · У Cyclone стоят Rapid Attacks I, Burgeon I и Close Combat I. В тексте этапа автор предлагает Rage I, Burgeon I и Ancestral Call I."
            )
        tips.append(
            "Гайд · Ищи двуручный меч с высоким физическим уроном в секунду. На броне нужны жизнь и сопротивления."
        )
        return tips
    if title == "Lvl 46-65":
        return [
            "Гайд · С Wake of Destruction попробуй Cyclone. Если урона мало, продолжай кампанию с Charged Slash.",
            "Гайд · Против групп используй Blade Conduit → Intimidate → Cyclone. Пройди по заряженной земле.",
            "Гайд · На боссе накопи Rage → Blood Rage. Получив заряд Frenzy, нажми Echoing Strikes и полностью заряди Worldcutter.",
            "Гайд · Для Gladiator's Prowess поставь два меча в третий комплект. Для Worldcutter оставь двуручный меч в первом.",
            "Совет · Сверь жизнь, сопротивления и флаконы с примером Campaign End. Обновляй стартовые вещи по мере прокачки.",
        ]
    if title == _CAMPAIGN:
        tips = [
            "Совет · Сравни свои вещи с персонажем автора в конце кампании. Начни с меча, запаса жизни и сопротивлений."
        ]
        if {g["name"] for g in gear} >= {"Dread Longsword", "Wake of Destruction"}:
            tips.append(
                "Файл · В примере стоят Dread Longsword и Wake of Destruction. Ботинки оставляют заряженную землю для Cyclone."
            )
        if not any(s["supports"] for s in skills):
            tips.append("Файл · Здесь нет списка поддержек. Для сверки связок открой этап Lvl 46-65.")
        tips.extend(
            [
                "Совет · Если не хватает маны, сравни восстановление маны на своём кольце с примером в Ring2.",
                "Совет · Для первых карт выбери Early Endgame вручную.",
            ]
        )
        return tips
    if title == "Early Endgame":
        return [
            "Гайд · Перед картами обнови двуручный меч по физическому урону в секунду, затем проверь флаконы, жизнь и сопротивления.",
            "Гайд · Для групп попробуй Blade Conduit → Intimidate → Cyclone. На боссе с зарядом Frenzy используй Echoing Strikes → Worldcutter.",
            "Гайд · Для двух стоек нужны два меча в третьем комплекте и Gladiator's Prowess с зарядом Frenzy.",
            "Совет · Оцени запас духа и урон разными стихиями до перехода на Trinity в варианте Endgame.",
        ]
    return [
        "Гайд · Перед переходом на Trinity проверь в бою, что заполняются хотя бы две шкалы стихий.",
        "PoE2DB · Сама Trinity резервирует 100 духа. Если добавляешь Herald of Blood, заложи ещё 30 до учёта поддержек.",
        "Гайд · Проверь физический урон двуручного меча. Пока нет уникальных колец, ищи на редких физический урон и жизнь.",
        "Совет · Сверь камни в игре перед заменой. Автор ещё проверяет поддержки Endgame.",
    ]


def _excerpt(value: str) -> str:
    """Keep the HUD short. The full plain-text description and notes remain available."""
    first = value.splitlines()[0].strip()
    return first if len(first) <= 180 else first[:179].rstrip() + "…"


def gem_key(skill):
    return "gem/" + skill["id"] + "|" + "|".join(skill.get("active_supports", skill["supports"]))


def link_progress(skills, checks):
    """Stable guide order within each group. Inactive links do not affect progress."""
    pending, verified = [], []
    for skill in skills:
        if skill["active"]:
            (verified if checks.get(gem_key(skill)) else pending).append(skill)
    return pending, verified


def describe_support_changes(skills, previous, level, checks):
    """Explain one change from a checked link in the same stage at the same level."""
    if not previous or not level or not covers(previous, level):
        return
    old = [_skill(row, level, False) for row in previous.get("skills", [])]
    unique = Counter(s["id"] for s in old if s["active"])
    current = Counter(s["id"] for s in skills if s["active"])
    checked = {
        s["id"]: s["active_supports"]
        for s in old
        if s["active"] and unique[s["id"]] == 1 and checks.get(gem_key(s))
    }
    for skill in link_progress(skills, checks)[0]:
        key = skill["id"]
        if key not in checked or current[key] != 1:
            continue
        before, after = Counter(checked[key]), Counter(skill["active_supports"])
        removed = list((before - after).elements())
        added = list((after - before).elements())
        # Never infer pairs for a rewritten link. Keep its entire current list.
        if max(len(removed), len(added)) != 1:
            continue
        if added and removed:
            change = f"{removed[0]} → {added[0]}"
        elif added:
            change = "Добавлено   ·   " + added[0]
        else:
            change = "Убрано   ·   " + removed[0]
        skill["support_change"] = change


def _generic_tips(
    description: str,
    skills: list[dict],
    gear: list[dict],
    passives: list[dict],
    level: int,
    end: int,
    checks: dict,
) -> list[str]:
    tips = []
    if description:
        tips.append("Файл · " + _excerpt(description))
    current = [s for s in skills if s["active"]]
    active = next((s for s in current if s["note"]), None)
    if active:
        names = " + ".join([active["name"], *active["active_supports"]])
        tips.append(f"Файл · {names} — {_excerpt(active['note'])}")
    for skill in current:
        support = next((p for p in skill["support_details"] if p["active"] and p["note"]), None)
        if support:
            tips.append(f"Файл · {skill['name']} + {support['name']} — {_excerpt(support['note'])}")
            break
    node = next((p for p in passives if p["active"] and p["note"]), None)
    if node:
        tips.append(f"Файл · {node['id']} — {_excerpt(node['note'])}")
    item_note = next((g for g in gear if g["active"] and g["note"]), None)
    if item_note:
        tips.append(f"Файл · {item_note['slot']} — {_excerpt(item_note['note'])}")
    pending, verified = link_progress(current, checks)
    if pending and not active:
        first = pending[0]
        if first["active_supports"]:
            tips.append(
                f"Файл · Сверь поддержки для {first['name']} — {', '.join(first['active_supports'])}."
            )
        else:
            tips.append(f"Файл · Сверь умение {first['name']} с выбранным этапом и проверь требования камня.")
    elif verified and not pending:
        tips.append("Все связки текущего уровня отмечены.")
    item = next((g for g in gear if g["active"]), None)
    if item and not item_note and item["name"] != item["slot"]:
        tips.append(f"Файл · Сравни предмет в слоте {item['slot']} с примером {item['name']}.")
    future = min(
        (s for s in skills if max(level, 1) < s["start"] <= end), key=lambda s: s["start"], default=None
    )
    if future:
        tips.append(f"Файл · Ближайшее новое умение по уровню — {future['name']} с {future['start']}-го.")
    if any(p["active"] for p in passives):
        tips.append("Совет · Отметь взятые узлы и проверь в игре, к каким узлам плана уже есть путь.")
    if not tips:
        tips.append("Совет · В файле нет подсказок для этого уровня. Проверь уровень героя и выбранный этап.")
    if current:
        tips.append("Совет · Порядок умений в файле не задаёт ротацию. Проверь её у автора.")
    return tips


def advice(build: dict, level: int, *, checks: dict | None = None) -> dict:
    """Preserve all source rows in details. Only active, distinct ids drive tree routes."""
    cyclone = build["profile"] == "cyclone"
    skills = [_skill(row, level, cyclone, build["start"]) for row in build.get("skills", [])]
    gear = [_gear(row, level) for row in build.get("inventory_slots", [])]
    details = [_passive(row, level) for row in build.get("passives", [])]
    passives = list(dict.fromkeys(p["id"] for p in details if p["active"]))
    description = build.get("description_text", "")
    if cyclone:
        tips = _cyclone_tips(build["title"], level, skills, gear)
    else:
        tips = _generic_tips(description, skills, gear, details, level, build["end"], checks or {})
    if level and not build["manual"] and not build["start"] <= level <= build["end"]:
        if cyclone and level > 65 and build["end"] == 65:
            tips.insert(
                0,
                "Совет · Этап закончился на 65-м уровне. Если кампания пройдена, выбери Early Endgame вручную.",
            )
        else:
            tips.insert(
                0,
                f"Совет · Уровень {level} вне диапазона {build['start']}–{build['end']}. Проверь выбранный этап.",
            )
    return {
        "tips": tips[:5],
        "description": description,
        "skills": skills,
        "gear": gear,
        "passives": passives,
        "passive_details": details,
        "next_level": _next_level(build, level, skills, gear, details),
    }
