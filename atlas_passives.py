"""Offline priorities for the 1.0 Core Atlas tree. See docs/campaign.md for sources.

These are suggestions, independent of the character tree and of the game.
Names and parent IDs are for finding the suggested route, not an import code.
"""

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Node:
    skill: int
    parent: int
    gate: str
    name: str
    why: str
    pick: str = ""

    @property
    def key(self):
        return f"atlas_node.{self.skill}"

    @property
    def via(self):
        return BY_ID[self.parent].name if self.parent else "Центр"

    @property
    def path_hint(self):
        path = "От " + self.via if self.parent else "От центра"
        return path + ("  ·  Выбери " + self.pick if self.pick else "")

    @property
    def requirement(self):
        if not self.gate:
            return ""
        minimum = 70 if self.gate in ("gateway", "west", "east", "chamber") else 75
        return f"{GATES[self.gate]}  ·  область {minimum}+"


# The first two spokes each start at the centre. Prefer Shrines and magic packs
# on Cyclone. Delay the second rare-modifier branch and tougher desert areas.
CYCLONE = (
    Node(
        43159,
        0,
        "",
        "Scattered Relics",
        "Шанс встретить Shrines выше на 300%. Бери усиление перед большой группой.",
    ),
    Node(
        56321,
        43159,
        "",
        "Seasonal Blessing",
        "Усиления Shrines на 50% сильнее и действуют на 50% дольше. Успеешь зачистить больше групп.",
    ),
    Node(
        23851,
        56321,
        "",
        "Eons of Contamination",
        "На 110% больше Magic Monsters и +10% к количеству Waystones с Map Bosses.",
    ),
    Node(
        1963,
        0,
        "",
        "Fellow Outcasts",
        "Вторая ветка от центра. У Rogue Exiles есть шанс 10% дать дополнительный Waystone.",
    ),
    Node(
        8064,
        1963,
        "",
        "Dressed in Fineries",
        "Улучшает добычу с Rogue Exiles и открывает путь к Eons of Domination.",
    ),
    Node(
        1621,
        8064,
        "",
        "Eons of Domination",
        "Ещё +10% к количеству Waystones с Map Bosses. У Powerful Map Bosses могут выпасть Overseer Precursor Tablets.",
    ),
    Node(
        17096,
        23851,
        "",
        "Mountain Adept",
        "В Mountain Areas усиления Shrines сильнее. Там же Strongboxes дают случайное усиление Shrine.",
    ),
    Node(
        59620,
        17096,
        "gateway",
        "Adaptive Biology",
        "+10% к количеству Waystones с боссов и Tablets на картах. У Rare Monsters больше свойств. Если они опасны, отложи этот узел.",
    ),
    Node(
        52474,
        59620,
        "gateway",
        "Evolving Throngs",
        "Больше целей для урона по площади без добавления новых свойств монстрам.",
        "Magic Pack Size",
    ),
    Node(
        41094,
        52474,
        "gateway",
        "Curious Spirits",
        "У Shrines появляется шанс дать ещё один эффект. Используй его перед плотными группами.",
    ),
    Node(
        14472,
        41094,
        "gateway",
        "Fabled Showdown",
        "Выбери шанс вернуть свои усиления при входе к боссу. Второй вариант может усилить самого босса.",
        "Shrine Buffs are reapplied",
    ),
    Node(
        36527,
        41094,
        "east",
        "Overlord's Influence",
        "Ещё один Shrine на картах с Powerful Map Boss. Подходит для захода на арену с усилением.",
        "Shrines",
    ),
    Node(
        55675,
        36527,
        "chamber",
        "The Chosen Path",
        "Чаще получай усиления по пути. Работает вместе с Seasonal Blessing и Curious Spirits.",
        "Shrines",
    ),
    Node(
        52081,
        36527,
        "monolith",
        "Healing the Land",
        "В Cleansed Areas появляются дополнительные группы и шанс на Fracturing Orbs.",
    ),
    Node(
        58273,
        52081,
        "monolith",
        "Environment of the Exceptional",
        "+15% к количеству Waystones с Map Bosses. Могут выпадать вещи качества Exceptional.",
    ),
    Node(
        62781,
        59620,
        "",
        "Grass Adept",
        "Больше противников в группах на Grass Areas. Короткий переход к Eons of Escalation.",
    ),
    Node(
        46509,
        62781,
        "",
        "Eons of Escalation",
        "Ещё +10% к количеству Waystones с Map Bosses. Редких врагов больше, один дублируется. Бери, если уверенно их убиваешь.",
    ),
    Node(
        35272,
        52081,
        "monolith",
        "Gift of the Cleansed",
        "В Cleansed Areas чаще встречаются Shrines, их усиления становятся сильнее.",
        "Shrines",
    ),
    Node(
        39795,
        52081,
        "monolith",
        "Mountain Mastery",
        "Пополняй запас Tablets для следующих карт в Mountain Areas.",
        "Quantity of Tablets",
    ),
    Node(
        39067,
        39795,
        "monolith",
        "Civil Turmoil",
        "В City Areas больше врагов в группах, но чаще появляются дополнительные Rare Monsters.",
    ),
    Node(
        33910,
        39067,
        "monolith",
        "Spires of the Precursors",
        "Precursor Towers открывают больший радиус. Завершение башен добавляет Ancient Modifiers на соседние карты.",
    ),
    Node(
        50672,
        39067,
        "monolith",
        "Adversary's Hoard",
        "Улучшает Strongboxes, но их чаще охраняют редкие враги. Открывай их на свободной площадке.",
    ),
    Node(
        56668,
        50672,
        "matriarch",
        "Matriarch's Power",
        "Больше предметов с Map Bosses и выше редкость находок. Учти усиление свойств Tablets.",
    ),
    Node(
        23554,
        56668,
        "pinnacle",
        "Divine Power",
        "Усиливает Tablets и даёт шанс сохранить их заряды при открытии карт.",
    ),
    Node(
        35678,
        56321,
        "",
        "Divined Blessing",
        "Для набора опыта выбирай Enlightening Shrines. Выбранный Shrine также усиливает охрану.",
        "Enlightening Shrines",
    ),
    Node(
        9153,
        0,
        "",
        "Treasured Caches",
        "Чаще появляются Strongboxes. Сначала освободи место для боя с охраной.",
    ),
    Node(
        58856,
        9153,
        "",
        "Bardiyan Craftsmanship",
        "Больше свойств на редких Strongboxes. Их чаще охраняют Magic Monsters.",
    ),
    Node(
        8652,
        58856,
        "",
        "Craftsman's Creed",
        "Если ищешь броню на Strength, выбирай этот вариант. Для других баз смени требуемый атрибут.",
        "Strength",
    ),
    Node(
        1242,
        8064,
        "",
        "Well-equipped Opponents",
        "Для баз на Strength выбирай этот атрибут и у Rogue Exiles. Меняй под требования нужной вещи.",
        "Strength",
    ),
    Node(
        16895,
        23851,
        "",
        "Water Adept",
        "Больше Shrines и Magic Monsters на Water Areas. У групп может появиться ещё одно свойство.",
    ),
    Node(
        64838,
        59620,
        "gateway",
        "Nemesis Rising",
        "Повышай редкость добычи с Rare Monsters, пока дополнительных опасных свойств хватает.",
        "Rarity",
    ),
    Node(
        14747,
        1621,
        "",
        "Forest Adept",
        "Больше Rogue Exiles и Rare Monsters в Forest Areas. Бери после стабилизации боёв с ними.",
    ),
    Node(
        21512,
        14747,
        "gateway",
        "Mutating Monsters",
        "Ещё один бонус к Waystones и Tablets ценой дополнительных свойств у Rare Monsters. Не спеши брать вместе с Adaptive Biology.",
    ),
    Node(
        16758,
        21512,
        "gateway",
        "The Journey Ahead",
        "Начни с редкости предметов. Если легко убиваешь плотные группы, попробуй Pack Size.",
        "Rarity",
    ),
    Node(
        25768,
        16758,
        "gateway",
        "Uncommon Alliances",
        "Rogue Exiles иногда оставляют дополнительную Tablet. Могут появиться парами.",
    ),
    Node(
        64253,
        25768,
        "gateway",
        "Legendary Duels",
        "Для поиска уникального оружия выбирай Weapons. Конкретный меч не гарантирован.",
        "Weapons",
    ),
    Node(
        32649,
        25768,
        "west",
        "Overlord's Domain",
        "Добавляет Rogue Exile на карты с Powerful Map Boss. Полезно вместе с Fellow Outcasts.",
        "Rogue Exiles",
    ),
    Node(
        13897,
        32649,
        "monolith",
        "Cataclysm's Wake",
        "Больше Corruption на картах с Powerful Map Boss. В этих областях редкие враги опаснее.",
    ),
    Node(
        5401,
        13897,
        "monolith",
        "Forest Mastery",
        "Ищи Lineage Supports без увеличения числа редких врагов.",
        "Lineage Supports",
    ),
    Node(
        28472,
        5401,
        "monolith",
        "Civil Contentment",
        "В City Areas ищи Exceptional снаряжение. Возможен второй босс во время вторжения.",
    ),
    Node(
        33009,
        28472,
        "monolith",
        "Precursor Influence",
        "После карты с Ancient Modifier есть шанс добавить такое свойство соседней карте.",
    ),
    Node(
        16378,
        28472,
        "monolith",
        "Famous Locals",
        "В City Areas Rogue Exiles чаще дают Exceptional снаряжение и иногда приходят парами.",
    ),
    Node(
        29194,
        16378,
        "patriarch",
        "Patriarch's Power",
        "Повышает редкость находок, но каждая Tablet усиливает явные свойства Waystone. Перечитай их до запуска.",
    ),
    Node(
        717,
        52081,
        "monolith",
        "Grass Mastery",
        "Начни с более частого улучшения базовой валюты до Greater. Это не усиливает монстров.",
        "Basic Currencies",
    ),
    Node(
        2427,
        52081,
        "monolith",
        "Water Mastery",
        "Больше валюты из сундуков на Water Areas. Если нужны кольца или амулет, смени на Jewellery.",
        "Currency",
    ),
    Node(
        49430,
        13897,
        "monolith",
        "Swamp Mastery",
        "Для быстрой зачистки групп увеличь их размер. Валюту этот выбор не преобразует.",
        "Pack Size",
    ),
    Node(
        45829,
        39067,
        "monolith",
        "History of the Precursors",
        "Дополнительная Tablet помогает сочетать механики. Учитывай снижение эффекта свойств Tablets.",
        "additional Tablet",
    ),
    Node(
        30270,
        45829,
        "monolith",
        "History of the Faridun",
        "Распространи бонусы Mountain Adept на Faridun Cities.",
        "Mountain",
    ),
    Node(
        54245,
        45829,
        "monolith",
        "History of the Ezomytes",
        "Подключи Grass Adept и Grass Mastery для Ezomyte Cities.",
        "Grass",
    ),
    Node(
        64675,
        45829,
        "monolith",
        "History of the Vaal",
        "Бонусы Water Areas добавят Shrines в Vaal Cities.",
        "Water",
    ),
    Node(
        40290,
        52474,
        "gateway",
        "Symbiotic Strongboxes",
        "Strongboxes иногда можно открыть дважды. Следи за усилением от Azmeri Spirits.",
    ),
    Node(
        20023,
        39067,
        "monolith",
        "Gathered Masses",
        "Больше Shrines в Faridun Cities. У святынь появится охрана из редких врагов.",
    ),
    Node(
        9735,
        1621,
        "",
        "Swamp Adept",
        "Улучшает добычу с уникальных врагов в Swamp Areas. Вместо редкого может появиться Map Boss.",
    ),
    Node(
        9447,
        0,
        "",
        "Delwyn's Tracking",
        "Чаще встречаются Azmeri Spirits. Бери, когда можешь быстро убивать усиленных врагов.",
    ),
    Node(
        47296,
        9447,
        "",
        "Light of the Draíocht",
        "Больше редких находок с одержимых монстров. Azmeri Spirits теперь могут усиливать Map Bosses.",
    ),
    Node(
        39487,
        47296,
        "",
        "Unseen Rivers",
        "Начни с Primal Spirits, если нет цели по конкретному типу. Приоритет можно сменить под охоту.",
        "Primal Spirits",
    ),
    Node(
        47897,
        64838,
        "gateway",
        "Viridi's Sacrifice",
        "Azmeri Spirits влияют на большую область и сильнее растут после убийств.",
    ),
    Node(
        45795,
        47897,
        "gateway",
        "On the Wind",
        "Не спеши за духом и сначала разбери опасную группу. Выбирай сохранение духа вне радиуса игрока.",
        "no longer dematerialise",
    ),
    Node(
        38378,
        39067,
        "monolith",
        "Spirit-Touched Spoils",
        "Больше шансов на Idols и Rites of Passage. Базовое усиление одержимых врагов выше.",
    ),
    Node(
        26531,
        38378,
        "monolith",
        "Sacred Sap",
        "Повысь частоту Sacred Spirits, не добавляя второго духа тому же врагу.",
        "to be Sacred Spirits",
    ),
    Node(
        10745,
        0,
        "",
        "Edict's Aftermath",
        "Чаще встречаются Essences. Замороженных врагов можно оставить, если набор свойств слишком опасен.",
    ),
    Node(
        53033,
        10745,
        "",
        "Multi-Dimensional Lattice",
        "Для целевого сбора Essences. У редких врагов в кристаллах может стать больше свойств.",
    ),
    Node(
        63810,
        53033,
        "",
        "Essence Dowsing",
        "Для меча с физическим уроном ищи Greater Essence of Abrasion. Сменить цель можно под нужную базу.",
        "Abrasion",
    ),
    Node(
        35292,
        64838,
        "gateway",
        "Crystalline Overgrowth",
        "Чаще встречаются Perfect Essences. Сначала убедись, что справляешься с усиленной охраной.",
    ),
    Node(
        26988,
        35292,
        "gateway",
        "Crystalline Patterns",
        "Greater Essence of Haste пригодится для скорости атак на мече.",
        "Haste",
    ),
    Node(
        17073,
        28472,
        "monolith",
        "Intensifying Energies",
        "Больше Essences в Vaal Cities. Бери, если готов к сложным сочетаниям свойств.",
    ),
    Node(
        45387,
        17073,
        "monolith",
        "Corrupted Lattices",
        "Для осторожной игры выбери мгновенную гибель редкого врага при его освобождении от Corruption.",
        "immediately killed",
    ),
    Node(
        62587,
        13897,
        "monolith",
        "Heart of Corruption",
        "В Corruption Areas выбирай Strongboxes. Учитывай опасные свойства перед открытием.",
        "Strongboxes",
    ),
    Node(
        26077,
        0,
        "",
        "Serle's Legacy",
        "Больше Summoning Circles. Их завершение иногда усиливает босса на соседней карте.",
    ),
    Node(
        47355,
        26077,
        "",
        "Energised Runes",
        "В кругах могут появиться дополнительный босс и дополнительные свойства.",
    ),
    Node(
        54341,
        47355,
        "",
        "Blood on the Stones",
        "Выбирай две группы у рун. Для зачистки по площади это удобнее усиленного босса.",
        "2 Packs",
    ),
    Node(
        53343,
        16758,
        "gateway",
        "Irregular Stones",
        "В кругах возможны Essences и Deadly Map Boss. Оставь до уверенных побед над боссами.",
    ),
    Node(
        20254,
        28472,
        "monolith",
        "Lord of the Runes",
        "В городах будет больше кругов. Возможна встреча с Citadel Boss.",
    ),
    Node(
        54111,
        13897,
        "monolith",
        "Desert Mastery",
        "Для расходной валюты выбери шанс превращать Regal Orbs в Alchemy Orbs. Не добавляй сложности врагам.",
        "Regal Orbs drop as Alchemy Orbs",
    ),
    Node(
        53605,
        46509,
        "",
        "Desert Adept",
        "Оставь напоследок. В Desert Areas монстры становятся крепче, а у Rare Monsters удваивается Effectiveness.",
    ),
)
BY_ID = {n.skill: n for n in CYCLONE}
# A general alternative for an unrecognised build. Both spokes reach the
# same notable. Marks belong to the node, not its ordinal in a suggestion.
GENERAL = (
    BY_ID[9153],
    BY_ID[58856],
    replace(BY_ID[23851], parent=58856),
    *CYCLONE[3:6],
    *CYCLONE[:2],
    *(n for n in CYCLONE[6:] if n.skill not in (9153, 58856)),
)

GATES = {
    "gateway": "Eastern Gateway / Western Gateway",
    "east": "Eastern Enigma Chamber",
    "west": "Western Enigma Chamber",
    "chamber": "Eastern / Western Enigma Chamber",
    "monolith": "Burning Monolith",
    "matriarch": "Matriarch Halls",
    "patriarch": "Patriarch Halls",
    "pinnacle": "Precursor Fortress Pinnacle Boss",
}
# The Ancient Gateway and first visit to the Monolith are earlier quest steps.
# A check for a fragment is explicit progress. Scene visits are never used.
MILESTONES = {
    "gateway": "",
    "east": "atlas.east",
    "west": "atlas.west",
    "monolith": "atlas.ash",
    "matriarch": "atlas.cradle",
    "patriarch": "atlas.spark",
    "pinnacle": "atlas.divinity",
}


def unlocked(checks):
    gates = {
        k
        for k, milestone in MILESTONES.items()
        if checks.get("atlas_gate." + k) or (milestone and checks.get(milestone))
    }
    if "pinnacle" in gates:
        gates.update(("matriarch", "patriarch"))
    if gates & {"matriarch", "patriarch"}:
        gates.add("monolith")
    if "monolith" in gates:
        gates.update(("east", "west"))
    if gates & {"east", "west"}:
        gates.update(("gateway", "chamber"))
    return gates


# A post-Monolith route for mapping. Only change precedence and the preferred
# incoming edge. The same checked nodes belong to all routes.
EXPLORATION = (
    39067,
    33910,
    17096,
    9153,
    58856,
    50672,
    2427,
    62781,
    35678,
    35272,
    45829,
    30270,
    54245,
    64675,
    28472,
    33009,
    5401,
    49430,
    17073,
    45387,
)


def exploration_order(order):
    by_id = {n.skill: n for n in order}
    by_id[45829] = replace(
        by_id[45829],
        pick="Every second map completed",
        why="Каждая вторая карта добавляет фрагмент силы для цитадели. Без штрафа к свойствам Tablets.",
    )
    for key, parent in ((28472, 45829), (5401, 28472), (49430, 28472)):
        by_id[key] = replace(by_id[key], parent=parent)
    return tuple(by_id[k] for k in EXPLORATION) + tuple(n for n in order if n.skill not in EXPLORATION)


def journal_changes(s):
    events = s.snap.get("atlas_log", {})
    return {
        key: record
        for key, record in events.items()
        if key in BY_ID and bool(s.checks.get(BY_ID[key].key)) != record[0]
    }


@dataclass(frozen=True)
class Advice:
    title: str
    source: str
    order: tuple[Node, ...]
    marked: frozenset[int]
    gates: set[str]
    next_node: Node | None
    waiting: Node | None

    def upcoming(self, limit=5):
        """Preview subsequent choices without awarding points or unlocking gates."""
        have = set(self.marked)
        chain = []
        for _ in range(limit):
            node = next(
                (
                    n
                    for n in self.order
                    if n.skill not in have
                    and (not n.parent or n.parent in have)
                    and (not n.gate or n.gate in self.gates)
                ),
                None,
            )
            if not node:
                break
            chain.append(node)
            have.add(node.skill)
        return chain

    @property
    def summary(self):
        if self.next_node:
            return self.next_node.name
        return "Проверь доступ" if self.waiting else "Все узлы отмечены"

    @property
    def strategy(self):
        if self.title == "Исследование":
            return "После Mountain Mastery открываем города и башни, затем усиливаем горы и сундуки. Выбор мастерства проверь в игре."
        if self.title == "Cyclone":
            return (
                "Cyclone наносит урон по площади на ходу. Сначала усиливаем Shrines и добавляем "
                "Magic Monsters. Усложнение боёв с Rare Monsters откладываем."
            )
        return "Начни со Strongboxes и запаса Waystones. Перед сложными боями проверь свойства карты."


def recommend(checks, cyclone=False, source=""):
    order = CYCLONE if cyclone else GENERAL
    explore = bool(checks.get("atlas_explore"))
    if explore:
        order = exploration_order(order)
    marked = frozenset(n.skill for n in order if checks.get(n.key))
    gates = unlocked(checks)
    waiting = candidate = None
    for node in order:
        if node.skill in marked:
            continue
        if node.parent and node.parent not in marked:
            continue
        if node.gate and node.gate not in gates:
            waiting = waiting or node
            continue
        candidate = node
        break
    title = "Исследование" if explore else "Cyclone" if cyclone else "Общий маршрут"
    return Advice(title, source, order, marked, gates, candidate, waiting)


def for_session(s):
    if s.awaiting_hero:
        return recommend({}, source="Подтверди героя для своих отметок")
    if s.build_model:
        if s.model_changes() is not None:
            source = "PoB2 · " + s.focus_skill
            if s.focus_skill == "Cyclone":
                weapon = s.items.get(f"Weapon{s.build_model.get('set', 1)}", {})
                if weapon.get("kind") == "sword2":
                    source += " · Two Hand Sword"
            return recommend(s.checks, s.focus_skill == "Cyclone", source)
        return recommend(s.checks, source="Проверь актуальность PoB2")
    if s.focus_skill:
        return recommend(s.checks, s.focus_skill == "Cyclone", "Гайд · " + s.focus_skill)
    return recommend(s.checks, source="Основное умение неизвестно")
