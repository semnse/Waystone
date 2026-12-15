"""Legacy of the Precursors, PoE 2 1.0. Scene names suggest a step, never a reward."""

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    action: str
    go: str
    areas: tuple[str, ...] = ()


# Parallel objectives share a stage. A later flag lets a returning player
# resume there without marking unrelated earlier objectives as completed.
STAGES = (
    (
        Step(
            "atlas.map",
            "Map Device",
            "В The Ziggurat Refuge возьми Waystone у Doryani. Открой карту T1 через Map Device и победи босса.",
            "После зачёта карты поговори с Doryani → Precursor Tower",
        ),
    ),
    (
        Step(
            "atlas.beacon",
            "Precursor Tower",
            "Дойди по связанным картам до Precursor Tower. После босса поговори с Doryani и активируй Precursor Beacon.",
            "После активации → Ancient Gateway",
            ("Precursor Tower", "Башня Предтеч"),
        ),
    ),
    (
        Step(
            "atlas.gateway",
            "Ancient Gateway",
            "В Ancient Gateway включи четыре рычага. На центральной платформе позови Doryani и активируй Precursor Beacon.",
            "К Burning Monolith",
            ("Ancient Gateway", "Древние ворота"),
        ),
    ),
    (
        Step(
            "atlas.monolith",
            "Burning Monolith",
            "Исследуй Burning Monolith и поговори с Doryani. Оба зала можно пройти в любом порядке.",
            "Выбери ближайшие ворота — Western Gateway или Eastern Gateway",
            ("Burning Monolith", "Горящий монолит"),
        ),
    ),
    (
        Step(
            "atlas.west",
            "Western Enigma Chamber",
            "В Western Gateway включи рычаги. После босса поднимись к Precursor Beacon и зажги его. В Western Enigma Chamber победи Count Geonor и забери Ancient Crisis Fragment.",
            "С фрагментом → Eastern Gateway",
            ("Western Gateway", "Западные ворота", "Western Enigma Chamber", "Западный зал загадок"),
        ),
        Step(
            "atlas.east",
            "Eastern Enigma Chamber",
            "В Eastern Gateway включи рычаги. После босса поднимись к Precursor Beacon и зажги его. В Eastern Enigma Chamber победи Doryani и забери Weathered Crisis Fragment.",
            "С фрагментом → Western Gateway",
            ("Eastern Gateway", "Восточные ворота", "Eastern Enigma Chamber", "Восточный зал загадок"),
        ),
    ),
    (
        Step(
            "atlas.ash",
            "Arbiter of Ash",
            "С обоими фрагментами вернись к Burning Monolith. Открой Sealed Passageway, победи Arbiter of Ash и осмотри Fourth Edict.",
            "Подъёмник → Doryani → Origin Tower",
        ),
    ),
    (
        Step(
            "atlas.spark",
            "Patriarch Halls",
            "Из Origin Tower иди в Patriarch Halls. Победи Phyx, активируй Ancient Curiosity и подбери Origin Spark.",
            "С Origin Spark → Matriarch Halls",
            ("Patriarch Halls", "Залы патриарха"),
        ),
        Step(
            "atlas.cradle",
            "Matriarch Halls",
            "Из Origin Tower иди в Matriarch Halls. Победи Phya, активируй Ancient Curiosity и забери Origin Cradle.",
            "С Origin Cradle → Patriarch Halls",
            ("Matriarch Halls", "Залы матриарха"),
        ),
    ),
    (
        Step(
            "atlas.divinity",
            "Arbiter of Divinity",
            "В Origin Tower помести Origin Spark и Origin Cradle в Precursor Reactor. Установи Origin Core на вершине. Победи Arbiter of Divinity.",
            "Вернись к Doryani и заверши Legacy of the Precursors",
        ),
    ),
)
STEPS = {step.key: step for stage in STAGES for step in stage}
TIPS = (
    (
        "Очки Атласа",
        "По пути выбирай карты со значками внутри Precursor Fortress. Они и задания дают очки Atlas Passive Tree. На основное дерево нужно 75 очков.",
    ),
    (
        "Мало камней",
        "Если уверенно побеждаешь боссов, ищи Powerful Map Boss. Есть шанс получить Waystone на уровень выше. Eons of Domination даёт +10% к количеству Waystones с боссов.",
    ),
    (
        "Новый уровень",
        "Когда стабильно проходишь карты без смертей, попробуй Waystone на один уровень выше с простыми свойствами. Для первого прохода оставь запасной Waystone.",
    ),
    (
        "Часто погибаешь",
        "Снизь уровень карты. Разбери причину смерти и проверь сопротивления. Пока привыкаешь к боссу, избегай сочетания свойств на дополнительный урон и скорость врагов.",
    ),
)


def _name(zone):
    return zone.strip().casefold().removeprefix("the ").replace("ё", "е")


_BY_AREA = {_name(area): step.key for step in STEPS.values() for area in step.areas}
_BY_AREA.update({"origin tower": "atlas.spark", "башня истока": "atlas.spark"})


def _map_visit(snap):
    return snap.get("area_id", "").startswith("Map") or any(
        code.startswith("Map") for code in snap.get("area_ids", ())
    )


def active(snap, checks):
    """A hideout can be visited in Act IV. Hero level alone is not evidence either."""
    code = snap.get("area_id", "")
    place = _name(snap.get("zone", ""))
    if code.startswith("Map") or place in _BY_AREA or (code.startswith("Conquerors_") and "_Endgame" in code):
        return True
    refuge = code == "G_Endgame_Town" or place in {"ziggurat refuge", "убежище в зиккурате"}
    hideout = code.startswith("Hideout") or place.endswith(" hideout") or place.startswith("убежище ")
    if not (refuge or hideout):
        return False
    return bool(
        checks.get("quest6.8")
        or _map_visit(snap)
        or any(checks.get(key) for key in STEPS)
        or any(_name(z) in _BY_AREA for z in snap.get("visited", ()))
        or (not refuge and "G_Endgame_Town" in snap.get("area_ids", ()))
    )


def suggest(snap, checks):
    """Return the next unchecked milestone, an exit, and the basis of the hint."""
    current = _name(snap.get("zone", ""))
    zones = {_name(z) for z in snap.get("visited", ())} | {current}
    seen = {_BY_AREA[z] for z in zones if z in _BY_AREA}
    if "MapUniqueInitialTower" in snap.get("area_ids", ()) or snap.get("area_id") == "MapUniqueInitialTower":
        seen.add("atlas.beacon")
    index = max(
        (i for i, stage in enumerate(STAGES) if any(t.key in seen or checks.get(t.key) for t in stage)),
        default=0,
    )
    stage = STAGES[index]
    pending = [t for t in stage if not checks.get(t.key)]
    if not pending:
        if index + 1 == len(STAGES):
            return None, "За очками выбери карту со значком в Precursor Fortress", "Финал отмечен"
        pending = list(STAGES[index + 1])
    # In a fork, honour the actual branch even when it is second in the guide.
    step = next((t for t in pending if t.key == _BY_AREA.get(current)), None)
    step = step or next((t for t in pending if t.key in seen), pending[0])
    go = step.go
    if step.key in {"atlas.east", "atlas.west"} and len(pending) == 1:
        go = "С обоими фрагментами → Burning Monolith"
    if step.key in {"atlas.spark", "atlas.cradle"} and len(pending) == 1:
        go = "С Origin Spark и Origin Cradle → Precursor Reactor в Origin Tower"
    if step.key == "atlas.beacon" and step.key in seen:
        step = replace(
            step,
            action="Проверь Precursor Beacon в Precursor Tower. Если маяк не горит, после победы над боссом поговори с Doryani и включи его.",
        )
        basis = "В журнале есть башня. Отметь шаг, когда маяк горит."
    elif step.key in seen:
        basis = "В журнале есть визит. Сверь задание перед отметкой."
    elif step.key == "atlas.map" and _map_visit(snap):
        step = replace(
            step,
            action="Сверь Legacy of the Precursors. Если первая карта ещё не зачтена, победи босса на карте T1.",
        )
        basis = "В журнале есть вход на карту. Отметь шаг после зачёта."
    elif any(checks.get(k) for k in STEPS):
        basis = "По твоим отметкам в Legacy of the Precursors"
    else:
        basis = "Сверь Legacy of the Precursors. Можно сразу отметить свой этап."
    return step, go, basis
