"""Static data, graph navigation and campaign cues. Never drives game input."""

from collections import deque
from pathlib import Path

import guides
import itinerary
import tree_source

# Public campaign helpers retained for the desktop and existing callers.
ACTS = itinerary.ACTS
area_hint = itinerary.area_hint
campaign_preview = itinerary.campaign_preview
campaign_rows = itinerary.campaign_rows
direction = itinerary.direction
important = itinerary.important
matches = itinerary.matches
norm = itinerary.norm
plan = itinerary.plan
tasks = itinerary.tasks
zone_parts = itinerary.zone_parts
zone_sidequests = itinerary.zone_sidequests

HERE = Path(__file__).resolve().parent
TREE_CACHE = "tree-1.0-765bcfa6.json.gz"
NODES: dict = {}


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
    if b.get("gear_profile", b.get("profile")) == "cyclone":
        return "Trinity Cyclone"
    if b.get("family"):
        return b["family"]
    parts = b["name"].split(" - ", 1)
    return parts[-1] if len(parts) > 1 and parts[0] == b["title"] else b["name"]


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


def priorities(profile, slot, *, authored=True):
    if profile != "cyclone":
        return ""
    return {
        "Weapon1": "Сравни физический урон в секунду у двуручных мечей, уровни ближнего боя и скорость атак.",
        "Weapon2": "Второй набор для перемещения с Shroud. Проверь кинжал и требования."
        if authored
        else "Сверь второй набор с текущими умениями.",
        "Ring": "Добавленный физический урон к атакам, здоровье и недостающие сопротивления.",
        "Gloves": "Физический урон к атакам, скорость атаки и здоровье.",
        "Boots": "Скорость бега, здоровье и сопротивления."
        + (" Для ветки Cyclone проверь Wake of Destruction." if authored else ""),
        "Flask": "Проверь восстановление и требования по уровню.",
        "Amulet": "Уровни умений ближнего боя, недостающие характеристики и здоровье.",
    }.get(slot, "") or (
        priorities(profile, slot[:-1], authored=authored)
        if slot.endswith(("1", "2", "3"))
        else "Проверь здоровье, защиту и недостающие сопротивления."
    )


gem_key = guides.gem_key
link_progress = guides.link_progress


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
    if s.priorities or s.gear_profile != "cyclone":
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
    if s.profile == "cyclone" and not wake(items) and 23 <= s.level <= 65 and not s.stage["manual"]:
        out.append(("Wake of Destruction", "Для перехода на Cyclone. Нужны ур. 38, сила 29 и интеллект 29."))
    else:
        speed = items.get("Boots1", {}).get("stats", {}).get("move_speed")
        out.append(
            (
                "Сапоги",
                (
                    "Проверь источник заряженной земли до замены."
                    if s.profile == "cyclone" and wake(items)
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
    if not s.stage or not s.transition:
        return ""
    at, nxt = s.transition
    future = guides.advice(nxt, at)
    old = {a["id"] for a in s.skills if a["active"]}
    skills = [a for a in future["skills"] if a["active"]]
    names = list(dict.fromkeys(a["name"] for a in skills if a["id"] not in old))
    if names:
        return (
            f"С ур. {at}   ·   Новые умения   ·   " + ", ".join(names[:3]) + ("…" if len(names) > 3 else "")
        )
    previous = {gem_key(a) for a in s.skills if a["active"]}
    changed = next((a for a in skills if gem_key(a) not in previous), None)
    if changed:
        links = ", ".join(changed["active_supports"]) or "без поддержек"
        return f"С ур. {at}   ·   {changed['name']}   ·   {links[:112]}" + ("…" if len(links) > 112 else "")
    if future.get("description"):
        summary = " ".join(future["description"].split())
        return f"С ур. {at}   ·   " + (summary if len(summary) < 130 else summary[:128] + "…")
    return f"Этап с ур. {at}   ·   Сверь изменения в камнях и экипировке."
