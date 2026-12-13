"""Campaign objectives are keyed by permanent IDs, independently of display order."""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

_DATA = json.loads((Path(__file__).parent / "campaign.json").read_text(encoding="utf-8"))
# Keep legacy four-column rows for saves and existing filters. The order in
# each chapter expresses the suggested itinerary, not a completion condition.
DETAIL = {f"quest{act}.{r['i']}": r for act, group in _DATA.items() for r in group}
ACTS = {
    a: [[r[k] for k in ("zone", "action", "reward", "kind")] for r in sorted(group, key=lambda r: r["i"])]
    for a, group in _DATA.items()
}


def _clean(text):
    text = " ".join(text.casefold().replace("ё", "е").replace("’", "'").split())
    return re.sub(r"^(?:the |a )", "", text)


def _names(label):
    return label.split(" · ")[0].split(" → ")


_ALIASES = {}
for _r in DETAIL.values():
    _original = _names(_r["zone"])
    for _src, _dst in zip(_names(_r.get("ru", "")), _original):
        if _src:
            _ALIASES[_clean(_src)] = _clean(_dst)
    for _alias in _r.get("aliases", []):
        # Additional English aliases that are other named zones are interpreted
        # per task. They must never rename a hub globally.
        if _alias and not any(_clean(_alias) in map(_clean, _names(x["zone"])) for x in DETAIL.values()):
            _ALIASES.setdefault(_clean(_alias), _clean(_original[0]))


def norm(zone):
    name = _clean(zone)
    return _ALIASES.get(name, name)


def zone_parts(row):
    return {norm(t) for t in _names(row[0])}


def matches(row, zone):
    return bool(zone and norm(zone) in zone_parts(row))


def _for_profile(key, profile):
    data = DETAIL[key]
    zone, action, reward, kind = (data[k] for k in ("zone", "action", "reward", "kind"))
    if key == "quest4.6" and profile == "cyclone":
        action = "Отдай Shark Fin лекарю Kaimana и используй Kaom's Lesson для общей защиты."
        reward = "+30% к глобальной защите с Kaom's Lesson"
    elif key == "quest4.6":
        action = "Если есть Shark Fin, отдай его Kaimana. Выбери один урок под свой билд и используй его."
        reward = "Постоянный бонус к защите на выбор"
    if key == "quest2.6" and profile == "cyclone":
        action = "Вставь Balbala’s Barya и пройди испытание. Для Trinity Cyclone выбери Master at Arms."
    if key == "quest3.2" and profile == "cyclone":
        reward = "Для Trinity Cyclone подойдёт +25% к порогу оглушения"
    return [zone, action, reward, kind]


def tasks(act, profile="generic"):
    keys = (f"quest{act}.{r['i']}" for r in _DATA[str(act)])
    return [(k, _for_profile(k, profile)) for k in keys]


def direction(key):
    return DETAIL.get(key, {}).get("go", "")


def important(key):
    return DETAIL.get(key, {}).get("important", False)


def campaign_rows(rows, checks, selection, zone=""):
    def visible(key, row):
        if selection == "route":
            return row[3] == "route"
        if selection == "league":
            return row[3] == "league"
        if selection == "important":
            return important(key)
        if selection == "optional":
            return row[3] == "bonus" and not important(key)
        if selection == "zone":
            return matches(row, zone)
        if selection == "rewards":
            return bool(row[2]) and row[3] != "league"
        if selection == "todo":
            return not checks.get(key)
        return True

    return [(key, row) for key, row in rows if visible(key, row)]


def _junction(key, zone):
    near = DETAIL[key].get("near", "")
    if key == "quest5.12" and zone == "undercroft":
        return True
    return bool(near and zone in {norm(t) for t in (near if isinstance(near, list) else [near])})


def campaign_preview(rows, key, checks):
    """A general preview for the full list. Only show detours at the current junction."""
    index = next((i for i, entry in enumerate(rows) if entry[0] == key), None)
    if index is None or checks.get(key):
        return None, []
    zones = zone_parts(rows[index][1])
    optional = []
    for other, row in rows[index + 1 :]:
        if checks.get(other):
            continue
        if row[3] == "route":
            return row, optional
        if row[3] == "bonus" and (zone_parts(row) & zones or any(_junction(other, z) for z in zones)):
            optional.append(row)
    return None, optional


@dataclass
class Plan:
    act: int = 0
    key: str = ""
    row: list | None = None
    go: str = ""
    next_row: list | None = None
    nearby: list = field(default_factory=list)
    progress: str = ""
    # Keep the same objective editable in the zone list after collection.
    return_task: tuple[str, list] | None = None

    @property
    def arrival(self):
        return self.return_task is not None and self.return_task[0] == self.key

    @property
    def short(self):
        if not self.row:
            return ""
        if self.return_task and matches(self.row, self.return_task[1][0]):
            return self.row[1]
        return DETAIL[self.key].get("hud") or self.row[1]


def _bonus(key, row, local):
    data = DETAIL[key]
    short = data.get("hud") or row[1]
    if not local:
        short = data.get("hint") or row[0] + " · " + short
    return {
        "key": key,
        "label": "Лига"
        if row[3] == "league"
        else "Важная награда"
        if important(key)
        else "Затем"
        if row[3] == "route"
        else "По желанию",
        "zone": row[0],
        "action": row[1] if local else short,
        "short": short,
        "quick": data.get("quick"),
        "reward": row[2],
        "important": important(key),
        "kind": row[3],
        "local": local,
    }


def _act(snap):
    match = re.match(r"G([1-6])(?:_|$)", snap.get("area_id", ""))
    return int(match[1]) if match else 0


def _lookup(zone, fixed, profile):
    for act in [fixed] if fixed else range(1, 7):
        rows = tasks(act, profile)
        if any(matches(r, zone) for _, r in rows):
            return act, rows
    return fixed, []


def _num(key):
    return int(key.split(".")[1])


def _passed(checks, act, i):
    return bool(checks.get(f"quest{act}.{i}"))


# Repeated hubs have several distinct stops. Select the relevant visit
# from the most recent approach or a confirmed milestone. Never mark it.
def _phase(act, zone, previous, visits, checks):
    def done(*ids):
        return any(_passed(checks, act, i) for i in ids)

    if act == 1:
        if zone == "clearfell":
            return [31, 2]
        if zone == "clearfell encampment":
            if previous == "ogham manor" or done(23):
                return [45]
            if previous in ("ogham village", "manor ramparts") or done(20):
                return [43]
            if previous in ("cemetery of the eternals", "hunting grounds") or done(14):
                return [36]
            if previous == "red vale" or done(7):
                return [33]
            return [1]
        if zone == "grelwood":
            return [8] if done(33, 7) or "red vale" in visits else [5]
        if zone == "cemetery of the eternals":
            both = all(done(i) for i in (11, 12))
            return [14] if both or done(14) else [35]
    if act == 2:
        if zone == "ardura caravan":
            if previous in ("dreadnought", "dreadnought vanguard") or done(21):
                return [48]
            if previous == "spires of deshar" or done(45):
                return [49]
            if all(done(k) for k in (8, 12, 15)) or done(16):
                return [16]
            if (
                done(5, 33, 8, 12, 15)
                or (previous == "halani gates" and "traitor's passage" in visits)
                or previous
                in (
                    "trial of the sekhemas",
                    "bone pits",
                    "buried shrines",
                    "titan grotto",
                    "valley of the titans",
                    "keth",
                    "mastodon badlands",
                )
            ):
                return [33]
            if previous == "halani gates" or done(29):
                return [30]
            if previous == "mawdun mine" or done(3):
                return [28]
            return [1]
        if zone == "halani gates":
            return [5] if "traitor's passage" in visits or done(4, 30) else [29]
    if act == 3:
        if zone == "jungle ruins":
            return [8] if "jiquani's sanctum" in visits or done(7, 8) else [39]
        if zone == "ziggurat encampment":
            if "black chambers" in visits or done(21, 22):
                return [22, 23]
            if previous == "temple of kopec" or done(16):
                return [43]
            if previous == "apex of filth" or done(13):
                return [14]
            if previous in (
                "matlan waterways",
                "azak bog",
                "mystic refuge",
                "drowned city",
                "molten vault",
            ) or done(9):
                return [42]
            if previous in ("jungle ruins", "venom crypts") or done(39, 2):
                return [40]
            return [38]
    if act == 4:
        if zone == "journey's end":
            # The proof of a later step changes the hint, never the old checkmarks.
            if done(22, 23):
                return [23]
            if done(47):
                return [22, 23]
        if zone == "ngakanu":
            return [29] if done(28, 45, 29, 30, 46) or "excavation" in visits else [6]
        if zone == "kingsmarch":
            if previous == "heart of the tribe" or done(30, 46):
                return [46]
            if previous == "excavation" or done(28, 45):
                return [45]
            if previous == "plunder's point" and not done(26):
                return [26]
            if previous == "journey's end" and not done(22, 23):
                return [47]
            if done(43) or all(done(i) for i in (5, 8, 10, 15)):
                return [43]
            if previous == "trial of the ancestors" or previous in _SEA or done(2, 5, 8, 10, 15):
                return [2]
            return [0, 2]
    if act == 6 and zone == "corrupted expanse":
        return [10] if all(done(i) for i in (2, 3, 4)) or done(10) or "oriana's dream" in visits else [1]
    return None


# The four story branches can be explored in any order. The route suggests
# an unvisited destination first. Only explicit checks count towards progress.
_SEA = {
    "whakapanu island": 5,
    "singing caverns": 5,
    "shrike island": 8,
    "abandoned prison": 10,
    "solitary confinement": 10,
    "isle of kin": 15,
    "volcanic warrens": 15,
    "ngakanu": 6,
    "eye of hinekora": 19,
    "halls of the dead": 19,
    "trial of the ancestors": 19,
    "kedge bay": 23,
    "journey's end": 23,
    "plunder's point": 25,
}
_ISLANDS = [(5, 4), (8, 8), (10, 38), (15, 13)]
_DREAMS = [(2, 2), (3, 3), (4, 4)]
_HORN = [(8, 34), (12, 36), (15, 14)]
_TOMBS = [(11, 11), (12, 12)]
_MAP_PIECES = (3, 37, 11, 20)


def _island_count(visits, checks):
    """A shore and its interior belong to one branch of The Search."""
    seen = {_SEA[z] for z in visits if z in _SEA}
    return sum(end in seen or _passed(checks, 4, end) for end, _ in _ISLANDS)


def _pick(act, paths, checks, visits, exclude=None):
    pending = [(end, start) for end, start in paths if end != exclude and not _passed(checks, act, end)]
    if not pending:
        return None

    def seen(branch):
        end, start = branch
        if act == 4:
            return any(_SEA.get(z) == end for z in visits)
        return any(norm(ACTS[str(act)][n][0]) in visits for n in (end, start))

    return min(pending, key=seen)[1]


def _next_branch(act, zone, previous, visits, checks, anchor, group):
    """Return a live direction and the matching next objective, or keep the authored exit."""

    def done(i):
        return _passed(checks, act, i)

    def target(i):
        return group[f"quest{act}.{i}"]

    def follow(i, text):
        return text, target(i)

    n = _num(anchor)
    if act == 1 and n in (11, 12, 35):
        if n == 35 and all(norm(target(i)[0]) in visits for i in (11, 12)):
            return follow(14, "Есть обе части ключа? К Lachlann у Memorial Gate.")
        other = _pick(1, _TOMBS, checks, visits, n)
        if other is not None:
            via = "Через кладбище → " if n != 35 else "Первая цель → "
            return follow(other, via + target(other)[0])
        return follow(14, "К Lachlann на кладбище → Memorial Gate")
    if act == 2:
        if n == 28 and "halani gates" in visits:
            return follow(31, "На карте каравана → Traitor's Passage")
        if n in (8, 12, 15, 33):
            if n == 33 and all(norm(target(i)[0]) in visits for i in (8, 12, 15)):
                return follow(16, "Бивни, вода и рубин собраны? К Zarka за рогом.")
            start = _pick(2, _HORN, checks, visits, n)
            if start is None:
                return follow(16, "В караван к Zarka за Horn of the Vastiri")
            path = {34: (34, 8), 36: (36, 39, 12), 14: (14, 15)}[start]
            goal = next(i for i in path if not done(i))
            via = "Карта каравана → " if n == 33 else "К Zarka → на карте "
            return follow(goal, via + target(start)[0])
    if act == 4:
        if n == 0:
            return follow(2, "К Makoru на причал → выбери остров")
        if n in (3, 4, 35):
            return follow(5, "В Singing Caverns → босс Diamora")
        if n == 47:
            return follow(22, "С шипами в Journey’s End → к Freya")
        if n == 24:
            return follow(25, direction(anchor))
        if n == 43:
            return follow(27, direction(anchor))
        if n == 45:
            return follow(29, direction(anchor))
        if n in (2, 5, 6, 8, 10, 15, 19, 23, 26):
            at_port = zone == "kingsmarch"
            origin = previous if at_port else zone
            # Once the player has visited Kaimana, keep the unconfirmed fin as a
            # reminder but let the main route suggest the next island.
            fin_trip = origin == "singing caverns" or (
                done(4) and ("ngakanu" not in visits or origin == "whakapanu island")
            )
            if not done(6) and n != 6 and fin_trip and origin != "ngakanu":
                return follow(6, "С плавником → Ngakanu к Kaimana")
            if origin == "volcanic warrens" and not done(19) and "eye of hinekora" not in visits:
                return follow(16, "Освободи Matiki → с корабля к Eye of Hinekora")
            if all(done(k) for k in _MAP_PIECES) and not done(24):
                return follow(24, "С четырьмя частями карты → Dannig в Kingsmarch")
            start = _pick(4, _ISLANDS, checks, visits, _SEA.get(origin) if not at_port else None)
            if start is not None:
                if start == 4 and (done(4) or done(6)):
                    start = 5
                destination = "Whakapanu Island" if start in (4, 5) else target(start)[0]
                if all(any(_SEA.get(z) == i for z in visits) for i, _ in _ISLANDS):
                    return follow(43, "Все части у тебя? В Kingsmarch к Hooded One. Иначе сверь The Search.")
                via = "У Makoru → " if at_port else "На корабль к Makoru → "
                goal = {38: 10, 13: 15}.get(start, start) if done(start) else start
                return follow(goal, via + destination)
            return follow(43, "В Kingsmarch к Hooded One и Makoru → Arastas")
    if act == 5 and n == 12 and (previous == "undercroft" or done(11)):
        return follow(14 if done(13) else 13, "Через The Undercroft → Cradle of the Nine")
    if act == 6 and n in (1, 2, 3, 4):
        if n == 1 and all(norm(target(i)[0]) in visits for i, _ in _DREAMS):
            return follow(10, "Три кокона открыты? К Hooded One у входа в Oriana’s Dream.")
        start = _pick(6, _DREAMS, checks, visits, n)
        if start is None:
            return follow(10, "В Corrupted Expanse к Hooded One у прохода")
        via = "Следующий сон → " if n == 1 else "Через Corrupted Expanse → "
        return follow(start, via + target(start)[0])
    return None


def _port_reward(key, row, action, quick):
    # A turned-in quest has one ID even when the boss was on another island.
    item = _bonus(key, row, True)
    item.update(zone="Kingsmarch", action=action, short=action, quick=quick, turn_in=True)
    return item


def _extras(act, rows, zone, checks, current, local_keys, previous, visits):
    result = []

    def done(i):
        return _passed(checks, act, i)

    for key, row in rows:
        if key == current or checks.get(key):
            continue
        local = key in local_keys
        side = _junction(key, zone)
        if zone == "halani gates" and "quest2.29" in local_keys and key in ("quest2.6", "quest2.46"):
            continue
        if (
            zone == "hideaway"
            and previous
            and previous != "oriath harbour"
            and key == "quest5.3"
            and not local
        ):
            continue
        if act == 4:
            i = _num(key)
            if zone == "kingsmarch":
                final = previous == "heart of the tribe" or done(30) or done(46)
                if i == 6 and final:
                    result.append(
                        _port_reward(
                            key,
                            row,
                            "Если остался Shark Fin, отдай его Kaimana в конце причала и используй урок.",
                            "Плавник → Kaimana на причале · защита",
                        )
                    )
                    continue
                if i == 23 and done(22):
                    result.append(
                        _port_reward(
                            key,
                            row,
                            "Если победил Omniphobia, забери у Tujen книгу и прочитай её.",
                            "После Omniphobia → Tujen · +2 очка",
                        )
                    )
                    continue
                if i == 1 and any(done(k) for k in (24, 25, 26)):
                    continue
                if i == 7 and not any(z in _SEA for z in visits):
                    continue
                if i == 24 and not all(done(k) for k in _MAP_PIECES):
                    continue
                if i == 26 and previous != "plunder's point" and not done(25):
                    continue
                if i == 23 and _island_count(visits, checks) >= 2 and not final:
                    side = True
                if i == 6 and (done(4) or previous in ("whakapanu island", "singing caverns")):
                    side = True
            if i == 4 and done(6):
                continue
            if i == 4 and zone == "singing caverns" and not done(4):
                side = True
            if i == 6 and zone == "ngakanu" and "quest4.29" in local_keys:
                local, side = False, done(4)
        if not local and not side:
            continue
        item = _bonus(key, row, local)
        if key == "quest4.23" and not local:
            item["action"] = item["short"] = "Kedge Bay → Journey’s End. Спаси Freya и вернись к Tujen."
            item["quick"] = "Kedge Bay → Freya → Tujen · +2 очка"
        if key == "quest4.4" and not local:
            item["action"] = item["short"] = "На Whakapanu Island проверь Shark Pit → Great White One."
        if key == "quest4.6" and not local:
            if zone == "ngakanu":
                item["action"] = item["short"] = (
                    "Если Kaimana ушла, сохрани плавник до возвращения в Kingsmarch."
                )
            else:
                item["quick"] = "Плавник → Kaimana на Ngakanu · защита"
        if key == "quest4.24":
            item["quick"] = "Четыре обрывка → Dannig → Plunder’s Point"
        if key == "quest4.26":
            item["quick"] = "Farrow → веризий и наковальня"
        result.append(item)
    return sorted(
        result,
        key=lambda x: (not x["important"], not x.get("turn_in"), x["kind"] == "league", x["kind"] != "route"),
    )


# A turn-in is the same objective. Marking it in town must also mark
# the original row without creating a second copy of the reward.
_TURN_INS = {
    ("clearfell encampment", "mud burrow"): (
        4,
        "После Devourer забери награду у Renly.",
        5,
        "Через Clearfell → The Grelwood",
    ),
    ("clearfell encampment", "freythorn"): (
        16,
        "Если победил King in the Mists, проверь череп и поговори с Finn.",
        40,
        "Через Hunting Grounds → Ogham Farmlands",
    ),
    ("clearfell encampment", "ogham farmlands"): (
        17,
        "Если нашёл лютню, верни её Una и прочитай книгу.",
        40,
        "Портал на фермы → Ogham Village",
    ),
    ("clearfell encampment", "lost catacombs"): (
        42,
        "Проверь награду у Farrow за руны и катакомбы.",
        40,
        "Портал на фермы → Ogham Village",
    ),
    ("clearfell encampment", "ogham village"): (
        18,
        "Если нашёл Smithing Tools, отдай инструменты Renly в лагере.",
        20,
        "Если Leitis в плену, вернись к эшафоту в Ogham Village.",
    ),
    ("ardura caravan", "deshar"): (
        17,
        "С Final Letter обратись к Shambrin и прочитай книгу.",
        19,
        "Портал в Deshar → Path of Mourning",
    ),
    ("ardura caravan", "skull of the titan"): (
        43,
        "Проверь награду у Farrow. Письмо Lailuma отдай Shambrin.",
        19,
        "Портал в Deshar → Path of Mourning",
    ),
    ("ziggurat encampment", "venom crypts"): (
        2,
        "Если принёс яд из крипт, отдай его Servi. Выбери зелье и выпей.",
        40,
        "Спроси Servi про ядро → через Jungle Ruins в Infested Barrens.",
    ),
    ("ziggurat encampment", "molten vault"): (
        12,
        "Если забрал Hammer of Kamasa у Mektul, отдай молот Освальду.",
        11,
        "Через The Drowned City → Apex of Filth",
    ),
    ("hideaway", "grand arena"): (
        5,
        "Если нашёл Veronica, отдай её Cedrus или Elwynian и прочитай книгу.",
        6,
        "Через Plaza of Patrons → Eternal Pantheon",
    ),
    ("hideaway", "blighted crypt"): (
        8,
        "Используй Gemcrust Skull и забери камень у Elwynian.",
        9,
        "Через The Hallowed Tombs → Gardens of Cecilia",
    ),
    ("hideaway", "cisterns"): (
        3,
        "После очистки Waterwheel забери зелье у Elwynian и выпей.",
        22,
        "Порталом в The Cisterns → затем в Plaza of Patrons",
    ),
}


def _on_return(act, hub, group, checks, task, action, onward, go, progress=""):
    """Keep the physical return and the next story objective independent."""
    key = f"quest{act}.{task}"
    row = [hub, action, *group[key][2:]]
    goal = group.get(onward)
    # These two story rows normally include the side objective as a reminder.
    # On this visit it has its own check, and should be mentioned only once.
    if goal and onward == "quest1.43" and task == 18:
        goal = [hub, "Поговори с Leitis о замке.", *goal[2:]]
        go = "В лагере к Leitis → The Manor Ramparts"
    if goal and onward == "quest3.40" and task == 2:
        goal = [hub, "Спроси Servi, где искать большое ядро.", *goal[2:]]
    if checks.get(key):
        if goal and act != 6 and matches(goal, hub):
            go = direction(onward)
        return Plan(act, onward, goal, go, progress=progress, return_task=(key, row))
    return Plan(act, key, row, go, goal, progress=progress, return_task=(key, row))


def _town_return(act, hub, group, checks, turn):
    task, action, to, go = turn
    onward = f"quest{act}.{to}"
    # Use itinerary order, never the numerical quest IDs. A story check moves
    # the destination forward without dismissing a separate reward.
    story = [key for key, row in group.items() if row[3] == "route"]
    start = story.index(onward)
    reached = [i for i in range(start, len(story)) if checks.get(story[i])]
    if reached:
        last = reached[-1]
        onward = story[last + 1] if last + 1 < len(story) else ""
        if act == 1 and _num(story[last]) in (11, 12, 35) and (tomb := _pick(1, _TOMBS, checks, set())):
            onward = f"quest1.{tomb}"
            go = "Через кладбище → " + group[onward][0]
        elif not onward or matches(group[story[last]], hub):
            go = direction(story[last])
        elif matches(group[onward], hub):
            go = group[onward][1]
        else:
            go = f"{group[story[last]][0]} → {group[onward][0]}"
    return _on_return(act, hub, group, checks, task, action, onward, go)


def _dream_return(previous, hub, group, visits, checks, progress):
    if "oriana's dream" in visits or _passed(checks, 6, 10):
        return None
    for n, _ in _DREAMS:
        if not matches(group[f"quest6.{n}"], previous):
            continue
        ally = {2: "Asala", 3: "Doryani", 4: "Tavakai"}[n]
        pronoun = "ней" if n == 2 else "ним"
        action = f"После победы над {ally} открой кокон и поговори с {pronoun}. Затем отметь спасение."
        other = _pick(6, _DREAMS, checks, visits, n)
        if other is None:
            onward = "quest6.10"
            go = (
                direction(onward)
                if _passed(checks, 6, n)
                else "После третьего спасения → к Hooded One у прохода"
            )
        elif all(norm(group[f"quest6.{i}"][0]) in visits for i, _ in _DREAMS):
            onward, go = "quest6.10", "Все три кокона открыты? К Hooded One у входа в Oriana’s Dream."
        else:
            onward = f"quest6.{other}"
            go = "Следующий сон → " + group[onward][0]
        return _on_return(6, hub, group, checks, n, action, onward, go, progress)
    return None


def plan(snap, checks, profile="generic"):
    zone = norm(snap.get("zone", ""))
    fixed = _act(snap)
    if not zone:
        return Plan(fixed)
    act, rows = _lookup(zone, fixed, profile)
    if not rows:
        return Plan(act)
    visits = [norm(z) for z in snap.get("visited", []) if norm(z) != zone]
    previous = visits[-1] if visits else ""
    visits = set(visits)
    phase = _phase(act, zone, previous, visits, checks)
    group = dict(rows)
    local = [(k, r) for k, r in rows if matches(r, zone)]
    turn = _TURN_INS.get((zone, previous))
    if turn:
        return _town_return(act, local[0][1][0], group, checks, turn)
    if act == 2 and _clean(snap["zone"]) == "sandstorm barrier":
        phase = [16]
    if act == 5 and zone == "hideaway" and previous and previous != "oriath harbour":
        return _hideaway(group, previous, checks)
    if phase is not None:
        # Avoid offering a later visit to the same hub as an immediate objective.
        here = [k for n in phase if (k := f"quest{act}.{n}") in group]
        local_keys = {k for k, r in local if r[3] != "route" or k in here}
        local_keys.update(here)
    else:
        local_keys = {k for k, _ in local}
        here = [k for k, r in local if r[3] == "route"]
        if not here:
            bonuses = [k for k, r in local if r[3] == "bonus"]
            here = [k for k in bonuses if important(k)] or bonuses or [k for k, _ in local]
    if zone == "whakapanu island":
        here = [k for k in ("quest4.4", "quest4.3") if k != "quest4.4" or not checks.get("quest4.6")]
    if zone == "ngakanu" and (checks.get("quest4.30") or checks.get("quest4.46")):
        # The return journey may cross the village after Tavakai. Never send the
        # player back into the boss arena just because the gate wasn't checked.
        key = "" if checks.get("quest4.46") else "quest4.46"
        return Plan(
            act,
            key,
            group.get(key),
            "Вернись в Kingsmarch → корабль в Oriath Harbour",
            nearby=_extras(act, rows, zone, checks, key, set(), previous, visits),
        )
    if not here:
        return Plan(act)
    focus = next((k for k in here if not checks.get(k)), "")
    anchor = focus or here[-1]
    progress = ""
    if act == 6 and zone == "corrupted expanse":
        progress = f"Спасено по отметкам   {sum(_passed(checks, 6, i) for i, _ in _DREAMS)}/3"
        if returned := _dream_return(previous, local[0][1][0], group, visits, checks, progress):
            return returned
    if act == 4 and zone == "kingsmarch" and anchor == "quest4.2":
        progress = f"Островов по отметкам   {sum(_passed(checks, 4, i) for i, _ in _ISLANDS)}/4"
    go = direction(anchor)
    next_key = ""
    special = _next_branch(act, zone, previous, visits, checks, anchor, group)
    if special:
        go, upcoming = special
        if upcoming:
            next_key = next(k for k, r in rows if r is upcoming)
    else:
        index = next(i for i, (k, _) in enumerate(rows) if k == anchor)
        next_key = next((k for k, r in rows[index + 1 :] if r[3] == "route" and not checks.get(k)), "")
        upcoming = group.get(next_key)
    if not focus:
        if next_key and not checks.get(next_key):
            focus = next_key
        elif next_key:
            upcoming = None
    if focus and focus == next_key:
        # The hero has finished the local step but has not changed zones yet.
        # The physical exit still belongs to the zone the player is standing in.
        upcoming = None
    extras = _extras(act, rows, zone, checks, focus, local_keys, previous, visits)
    return Plan(act, focus, group.get(focus), go, upcoming, extras, progress)


def zone_sidequests(snap, checks, profile="generic", current=""):
    nav = plan(snap, checks, profile)
    return [
        item
        for item in nav.nearby
        if item["key"] != current and (item["kind"] == "bonus" or item["important"])
    ]


def area_hint(snap, checks, profile="generic"):
    nav = plan(snap, checks, profile)
    return nav.act, nav.key, nav.row


def _hideaway(group, previous, checks):
    story = [(key, row) for key, row in group.items() if row[3] == "route"]
    last = max(
        (i for i, (key, row) in enumerate(story) if matches(row, previous) or checks.get(key)), default=1
    )
    if previous == "grand arena":
        last = max(last, next(i for i, (k, _) in enumerate(story) if k == "quest5.4"))
    if previous == "blighted crypt":
        last = max(last, next(i for i, (k, _) in enumerate(story) if k == "quest5.7"))
    key, row = story[last]
    if checks.get(key):
        if last + 1 >= len(story):
            return Plan(5, go=direction(key))
        key, row = story[last + 1]
    return Plan(5, key, row, "Через портал или точку перехода → " + row[0])
