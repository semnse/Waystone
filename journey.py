"""Static data, graph navigation and campaign cues. Never drives game input."""

import json
import re
from collections import deque
from pathlib import Path

import tree_source

HERE = Path(__file__).resolve().parent
TREE_CACHE = "tree-1.0-765bcfa6.json.gz"
NODES: dict = {}
ACTS = json.loads((HERE / "campaign.json").read_text(encoding="utf-8"))

# Saved checkmarks use offsets in each act. Append new rows to campaign.json and
# place them next to a related objective only when displaying the route.
_AFTER = {3: {28: 13, 29: 0, 30: 1, 31: 3, 32: 4, 33: 7, 34: 17, 35: 17, 36: 19}, 6: {9: 8}}
_INLINE = {f"quest{act}.{i}": f"quest{act}.{owner}" for act, xs in _AFTER.items() for i, owner in xs.items()}
_IMPORTANT = {
    f"quest{act}.{i}"
    for act, indices in {
        1: (2, 15, 16, 17, 18, 22),
        2: (6, 9, 10, 13, 17, 20),
        3: (1, 2, 5, 6, 10, 12, 19),
        4: (6, 9, 12, 16, 17, 19, 23, 26),
        5: (3, 5, 8, 12),
        6: (5, 9),
    }.items()
    for i in indices
}
# A useful side area must be visible at the junction, before the player has
# already chosen the detour. Keys always refer to the destination's own task.
_DETOURS = {
    "quest1.16": "Hunting Grounds",
    "quest3.2": "Jungle Ruins",
    "quest3.5": "Chimeral Wetlands",
    "quest3.10": "The Matlan Waterways",
    "quest3.12": "The Drowned City",
    "quest3.19": "Utzaal",
    "quest5.5": "Plaza of Patrons",
    "quest5.8": "The Hallowed Tombs",
    "quest5.12": "Fallen Estates",
    "quest6.9": "Nexus of Nightmare",
}
_SHORT = {
    "quest1.16": "Freythorn · Победи King in the Mists и используй череп.",
    "quest3.2": "The Venom Crypts · Отнеси яд Servi и выпей выбранное зелье.",
    "quest3.5": "Temple of Chaos · Возьми ультиматум химеры и пройди испытание.",
    "quest3.10": "Azak Bog · Победи Ignagduk и используй череп.",
    "quest3.12": "The Molten Vault · Отнеси молот Mektul Освальду.",
    "quest3.19": "Сохрани Sacrificial Heart для алтаря в Aggorat.",
    "quest3.28": "Красный, зелёный и синий грибы положи в котёл у Cauldron Keeper.",
    "quest3.33": "Paquate's Mechanism меняет вещь непредсказуемо. Возьми запасную.",
    "quest5.5": "Grand Arena · Победи Thrax и верни Veronica в укрытие.",
    "quest5.8": "Blighted Crypt · Победи Heart of the Blight и используй череп.",
    "quest5.12": "Den of Pleasure · Победи Armando и прочитай книгу.",
    "quest6.9": "После Зверя проверь инвентарь и награды у Doryani.",
}
# Names as shown by the Russian client, https://poe2db.tw/ru/Act_3.
_ZONE_ALIASES = {
    "занесенное песком болото": "sandswept marsh",
    "лагерь на зиккурате": "ziggurat encampment",
    "зараженные земли": "infested barrens",
    "водотоки матлан": "matlan waterways",
    "развалины в джунглях": "jungle ruins",
    "ядовитые крипты": "venom crypts",
    "топи химеридов": "chimeral wetlands",
    "машинариум джиквани": "jiquani's machinarium",
    "святилище джиквани": "jiquani's sanctum",
    "болото азак": "azak bog",
    "затопленный город": "drowned city",
    "расплавленные залы": "molten vault",
    "храм хаоса": "temple of chaos",
    "вершина мерзости": "apex of filth",
    "храм копека": "temple of kopec",
    "утцааль": "utzaal",
    "аггорат": "aggorat",
    "черные залы": "black chambers",
}


def activate_tree(nodes: dict):
    for key, node in nodes.items():
        for other in node["links"]:
            if other in nodes and key not in nodes[other]["links"]:
                nodes[other]["links"].append(key)
    # The map keeps a reference to this dictionary.
    NODES.clear()
    NODES.update(nodes)


def load_tree(path: Path):
    try:
        activate_tree(tree_source.read_tree(path))
    except (OSError, ValueError):
        return False
    return True


load_tree(HERE / "nodes.json.gz")


def title(key):
    return NODES.get(key, {}).get("name", key)


def describe(key):
    return " · ".join(NODES.get(key, {}).get("stats", []))


def routes(targets, taken, goal=""):
    """Multi-source search from allocated nodes, constrained to a guide's induced graph.
    Don't mix ascendancy costs, class roots and normal points. Do not assume the
    .build array is an ordered walk. Offer nearest notables and a recent-branch bias.
    """
    order = {x: i for i, x in enumerate(targets)}
    wanted = {x for x in order if x in NODES and not NODES[x]["special"] and not NODES[x]["start"]}
    taken = list(taken)
    available = wanted.difference(taken)
    starts = [x for x in reversed(taken) if x in NODES and not NODES[x]["special"]]
    seen = set(starts)
    q = deque([[x] for x in starts])
    paths = []
    while q:
        path = q.popleft()
        for y in NODES[path[-1]]["links"]:
            if y in available and y not in seen:
                seen.add(y)
                new = path + [y]
                q.append(new)
                paths.append(new)

    def rank(p):
        steps = len(p) - 1
        return (
            0 if p[-1] == goal else 1,
            0 if NODES[p[-1]]["big"] else 1,
            steps - (2 if p[0] in starts[:2] else 0),
            order[p[-1]],
        )

    return sorted(paths, key=rank)


def readable_stage(b) -> str:
    if not b:
        return "Нет гайда"
    if not b.get("manual", False):
        return f"Ур. {b['start']}–{b['end']}"
    return {
        "MY Character (Campaign End)": "Финал кампании",
        "Early Endgame": "Первые карты",
        "Endgame": "Эндгейм",
    }.get(b["title"], str(b["title"]))


def short_build(b):
    if not b:
        return "Выберите гайд"
    if b.get("updated_export") and b.get("display_title") == "Trinity Cyclone":
        return "Trinity Cyclone"
    if b.get("profile") == "cyclone":
        return "Trinity Cyclone"
    if b.get("family"):
        return b["family"]
    parts = b["name"].split(" - ", 1)
    return parts[-1] if len(parts) > 1 and parts[0] == b["title"] else b["name"]


def norm(z):
    key = re.sub(r"^(the |a )", "", z.lower().replace("ё", "е").replace("’", "'").strip())
    return _ZONE_ALIASES.get(key, key)


def zone_parts(row):
    names = row[0].split(" · ")[0].split(" → ")
    return {norm(t) for t in names}


def matches(row, zone):
    z = norm(zone)
    if not z:
        return False
    return z in zone_parts(row)


def tasks(act, profile="generic"):
    rows = []
    after = _AFTER.get(int(act), {})
    raw = ACTS[str(act)]
    for i in sorted(range(len(raw)), key=lambda n: after.get(n, n)):
        original = raw[i]
        row = original.copy()
        if profile != "cyclone":
            if row[0] == "Trial of the Sekhemas":
                row[1] = (
                    "Используй Balbala's Barya и пройди испытание. Перед выбором восхождения сверь свой гайд."
                )
            elif row[0] == "The Venom Crypts":
                row[2] = (
                    "На выбор +25% к порогу оглушения, +30% к порогу стихийных состояний или +25% к регенерации маны"
                )
            elif row[0] == "Ngakanu" and i == 6:
                row[1] = "Если есть Shark Fin, отдай плавник Kaimana и сверь выбор награды со своим гайдом."
                row[2] = "Постоянный бонус к защите на выбор"
        rows.append((f"quest{act}.{i}", row))
    return rows


def campaign_rows(rows, checks, selection, zone=""):
    """Filter only the displayed tasks. Keep the original keys for checkmarks and navigation."""

    def visible(key, row):
        if selection == "league":
            return row[3] == "league"
        if selection == "important":
            return key in _IMPORTANT
        if selection == "optional":
            return row[3] == "bonus" and key not in _IMPORTANT
        if selection == "zone":
            return matches(row, zone)
        if selection == "rewards":
            return bool(row[2]) and row[3] != "league"
        if selection == "todo":
            return not checks.get(key)
        return True

    return [(key, row) for key, row in rows if visible(key, row)]


def campaign_preview(rows, key, checks):
    """Find the next story step and any optional detours between it and the current task."""
    index = next((i for i, entry in enumerate(rows) if entry[0] == key), None)
    if index is None or checks.get(key):
        return None, []
    optional = []
    for other, row in rows[index + 1 :]:
        if checks.get(other):
            continue
        if row[3] == "route":
            return row, optional
        if row[3] == "bonus" and (other not in _INLINE or _INLINE[other] == key):
            optional.append(row)
    return None, optional


def zone_sidequests(snap, checks, profile="generic", current=""):
    """Pending side objectives in the live zone, never inferred from visit history."""
    zone = norm(snap.get("zone", ""))
    if not zone:
        return []
    match = re.match(r"G([1-6])(?:_|$)", snap.get("area_id", ""))
    found = []
    for act in [int(match[1])] if match else range(1, 7):
        for key, row in tasks(act, profile):
            if key == current or checks.get(key) or row[3] == "league":
                continue
            important = key in _IMPORTANT
            if not important and row[3] != "bonus":
                continue
            local = matches(row, zone)
            if not local and norm(_DETOURS.get(key, "")) != zone:
                continue
            found.append(
                {
                    "key": key,
                    "zone": row[0],
                    "action": row[1] if local and key in _DETOURS else _SHORT.get(key, row[1]),
                    "reward": row[2],
                    "important": important,
                }
            )
    return sorted(found, key=lambda entry: not entry["important"])


def area_hint(snap, checks, profile="generic"):
    """Visits are for positioning only. Never assume a quest was done."""
    zone = snap.get("zone", "")
    match = re.match(r"G([1-6])(?:_|$)", snap.get("area_id", ""))
    visits = [zone] + list(reversed(snap.get("visited", [])))
    for z in visits:
        for act in [int(match[1])] if match else range(1, 7):
            items = tasks(act, profile)
            here = [(key, r) for key, r in items if matches(r, z) and key not in _INLINE]
            if here:
                # A skipped chest or a league encounter cannot hide the next
                # story objective. A detour-only zone still has its own target.
                main = [(key, row) for key, row in here if row[3] == "route"]
                focus = main or [(key, row) for key, row in here if row[3] == "bonus"] or here
                for key, row in focus:
                    if not checks.get(key):
                        return act, key, row
                i = items.index(focus[-1])
                for key, row in items[i + 1 :]:
                    if row[3] == "route" and not checks.get(key):
                        return act, key, row
                return act, "", None
    return (int(match[1]) if match else 0), "", None


SLOTS = {
    "Weapon1": "Оружие I",
    "Offhand1": "Левая рука I",
    "Weapon2": "Оружие II",
    "Offhand2": "Левая рука II",
    "Weapon3": "Оружие III",
    "Offhand3": "Левая рука III",
    "Helm1": "Шлем",
    "BodyArmour1": "Нагрудник",
    "Gloves1": "Перчатки",
    "Boots1": "Сапоги",
    "Belt1": "Пояс",
    "Ring1": "Кольцо I",
    "Ring2": "Кольцо II",
    "Amulet1": "Амулет",
    "Flask1": "Флакон I",
    "Flask2": "Флакон II",
    "Charm1": "Оберег I",
    "Charm2": "Оберег II",
    "Charm3": "Оберег III",
}


def slots_for(item):
    slot = item.get("slot", "Unknown").rstrip("123")
    valid = [s for s in SLOTS if s.rstrip("123") == slot]
    kind = item.get("kind", "")
    if kind in {"dagger", "buckler", "mana_flask"} and len(valid) > 1:
        valid[0], valid[1] = valid[1], valid[0]
    if kind in {"dagger", "sword1", "axe1", "mace1"}:
        valid.extend(["Offhand1", "Offhand2", "Offhand3"])
    return valid


def wake(gear):
    x = gear.get("Boots1", {})
    text = (x.get("name", "") + " " + x.get("base", "")).lower()
    return any(word in text for word in ("wake of destruction", "зачинщики разрушений"))


def priorities(profile, slot):
    if profile != "cyclone":
        return ""
    return {
        "Weapon1": "Сравни физический урон в секунду у двуручных мечей, уровни ближнего боя и скорость атак.",
        "Weapon2": "Второй набор для перемещения с Shroud. Проверь кинжал и требования.",
        "Ring": "Добавленный физический урон к атакам, здоровье и недостающие сопротивления.",
        "Gloves": "Физический урон к атакам, скорость атаки и здоровье.",
        "Boots": "Скорость бега, здоровье и сопротивления. Для ветки Cyclone проверь Wake of Destruction.",
        "Flask": "Проверь восстановление и требования по уровню.",
        "Amulet": "Уровни умений ближнего боя, недостающие характеристики и здоровье.",
    }.get(slot, "") or (
        priorities(profile, slot[:-1])
        if slot.endswith(("1", "2", "3"))
        else "Проверь здоровье, защиту и недостающие сопротивления."
    )


def gem_key(skill):
    return "gem/" + skill["id"] + "|" + "|".join(skill.get("active_supports", skill["supports"]))


def skill_order(skills, profile, items):
    if profile != "cyclone":
        return skills
    top = (
        ("Cyclone", "Bloodied Blade", "Charged Slash")
        if wake(items)
        else ("Charged Slash", "Bloodied Blade", "Cyclone")
    )
    return sorted(skills, key=lambda x: top.index(x["name"]) if x["name"] in top else 4)


def stage_advice(stage, level, gear, tips):
    if stage and stage["profile"] == "cyclone" and stage["title"] == "Lvl 23-46" and 23 <= level <= 46:
        if wake(gear):
            return "Wake of Destruction отмечены. Для Cyclone проверь поддержки и стойку из гайда."
        return "Если нет Wake of Destruction, зажми Bloodied Blade до Ready Stance, затем ударь Charged Slash. Сначала улучшай Charged Slash."
    return next(iter(tips), "Добавь файл .build или архив с этапами гайда в настройках.")


def loot(s):
    """What to pick up before names/affixes of actual drops are known."""
    if s.profile != "cyclone":
        from preferences import OPTIONS

        personal = [("Мои приоритеты", " · ".join(OPTIONS[k] for k in s.priorities))] if s.priorities else []
        targets = [
            (
                SLOTS.get(x["slot"], x["slot"]),
                x["name"] + ("  ·  " + " / ".join(x["stats"][:2]) if x["stats"] else ""),
            )
            for x in s.planned
            if x["active"]
        ]
        return (personal + targets)[:5] or [
            (
                "Свойства вещей",
                "В файле нет примеров для текущего уровня. Выбери приоритеты во вкладке «Вещи»."
                if s.stage
                else "Выбери гайд в основном окне.",
            )
        ]
    items = s.items
    weapon = items.get("Weapon1", {})
    phys = weapon.get("stats", {}).get("pdps")
    sword = (
        "Ориентир выше " + f"{phys:g}".replace(".", ",") + " физ. урона/с. Сверь уровни умений и скорость."
        if phys and weapon.get("kind") == "sword2"
        else "Смотри на физический урон в секунду, уровни умений ближнего боя и скорость атак."
    )
    out = [("Двуручные мечи", sword)]
    if not wake(items) and 23 <= s.level <= 65 and not s.stage["manual"]:
        out.append(("Wake of Destruction", "Для перехода на Cyclone. Нужны ур. 38, сила 29 и интеллект 29."))
    else:
        speed = items.get("Boots1", {}).get("stats", {}).get("move_speed")
        out.append(
            (
                "Сапоги",
                (
                    "Проверь источник заряженной земли до замены."
                    if wake(items)
                    else (f"Сейчас +{speed:g}% скорости. " if speed else "")
                    + "Ищи скорость бега, здоровье и сопротивления."
                ),
            )
        )
    out.append(
        (
            "Кольца и перчатки",
            "Добавленный физический урон к атакам, здоровье. На перчатках полезна скорость атаки.",
        )
    )
    pieces = [
        slot
        for slot in ("Helm1", "Gloves1", "BodyArmour1", "Boots1", "Belt1", "Ring1", "Ring2", "Amulet1")
        if slot in items and items[slot].get("rarity") != "unique"
    ]
    missing = [SLOTS[slot] for slot in pieces if not items[slot]["stats"].get("life")]
    if missing:
        out.append(
            ("Здоровье", "Нет прибавки к здоровью в распознанных свойствах — " + ", ".join(missing) + ".")
        )
    else:
        out.append(
            ("Броня и пояс", "Смотри на здоровье и недостающие сопротивления. Сверь их в окне персонажа.")
        )
    return out


def upcoming(s):
    if not s.stage or s.fixed:
        return ""
    from guides import advice

    nxt = next((b for b in s.builds if not b["manual"] and b["start"] > s.level), None)
    if not nxt:
        return ""
    future = advice(nxt, nxt["start"])
    if s.profile == "generic" and future.get("description"):
        summary = " ".join(future["description"].split())
        return f"С ур. {nxt['start']}   ·   " + (summary if len(summary) < 130 else summary[:128] + "…")
    old = {a["id"] for a in s.skills}
    names = [a["name"] for a in future["skills"] if a["id"] not in old]
    if names:
        return f"Этап с ур. {nxt['start']}   ·   В гайде появятся " + ", ".join(names[:3]) + "."
    return f"Этап с ур. {nxt['start']}   ·   Сверь изменения в камнях и экипировке."
