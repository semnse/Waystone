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
            "Первая карта",
            "В Убежище в зиккурате возьми у Дориани путевой камень. Открой карту T1 в Машине картоходца и победи босса.",
            "После зачёта карты поговори с Дориани → башня Предтеч",
        ),
    ),
    (
        Step(
            "atlas.beacon",
            "Маяк башни Предтеч",
            "Дойди по связанным картам до Precursor Tower. После босса поговори с Дориани и зажги маяк.",
            "После активации → Древние ворота (Ancient Gateway)",
            ("Precursor Tower", "Башня Предтеч"),
        ),
    ),
    (
        Step(
            "atlas.gateway",
            "Древние ворота",
            "В Ancient Gateway включи четыре рычага. На центральной платформе позови Дориани и активируй маяк.",
            "К Горящему монолиту (Burning Monolith)",
            ("Ancient Gateway", "Древние ворота"),
        ),
    ),
    (
        Step(
            "atlas.monolith",
            "Горящий монолит",
            "Исследуй Burning Monolith и поговори с Дориани. К двум залам можно идти в любом порядке.",
            "Выбери ближайшие боковые ворота",
            ("Burning Monolith", "Горящий монолит"),
        ),
    ),
    (
        Step(
            "atlas.west",
            "Запад · Древний фрагмент",
            "В Western Gateway включи рычаги. После босса поднимись к маяку и зажги его. В Западном зале загадок после Жеонора забери Древний переломный фрагмент.",
            "С фрагментом → Восточные ворота",
            ("Western Gateway", "Западные ворота", "Western Enigma Chamber", "Западный зал загадок"),
        ),
        Step(
            "atlas.east",
            "Восток · Выцветший фрагмент",
            "В Eastern Gateway включи рычаги. После босса поднимись к маяку и зажги его. В Восточном зале загадок после Дориани забери Выцветший переломный фрагмент.",
            "С фрагментом → Западные ворота",
            ("Eastern Gateway", "Восточные ворота", "Eastern Enigma Chamber", "Восточный зал загадок"),
        ),
    ),
    (
        Step(
            "atlas.ash",
            "Арбитр пепла",
            "С обоими фрагментами вернись к Горящему монолиту. Открой запечатанный коридор, победи Арбитра пепла и осмотри Четвёртый эдикт.",
            "Подъёмник → Дориани → Башня Истока (Origin Tower)",
        ),
    ),
    (
        Step(
            "atlas.spark",
            "Залы патриарха · Искра Истока",
            "Из Башни Истока иди в Patriarch Halls. Победи Фикса, активируй древнюю диковинку и подбери Искру Истока.",
            "С Искрой → Залы матриарха",
            ("Patriarch Halls", "Залы патриарха"),
        ),
        Step(
            "atlas.cradle",
            "Залы матриарха · Колыбель Истока",
            "Из Башни Истока иди в Matriarch Halls. Победи Файю, активируй древнюю диковинку и забери Колыбель Истока.",
            "С Колыбелью → Залы патриарха",
            ("Matriarch Halls", "Залы матриарха"),
        ),
    ),
    (
        Step(
            "atlas.divinity",
            "Божественный Арбитр",
            "В Башне Истока помести Искру и Колыбель в реактор. Забери ядро и установи на вершине. Победи Божественного Арбитра.",
            "Вернись к Дориани и заверши «Наследие Предтеч»",
        ),
    ),
)
STEPS = {step.key: step for stage in STAGES for step in stage}
TIPS = (
    (
        "Очки Атласа",
        "На пути к цели выбирай карты крепости со значками. Они и задания дают очки основного дерева. Для всех узлов нужно 75 очков. Зачищать каждую карту не нужно.",
    ),
    (
        "Мало камней",
        "Если уверенно бьёшь боссов, ищи значок «Могучий босс карты». Есть шанс получить камень на уровень выше. Доступный узел «Века господства» увеличивает количество камней с боссов на 10%.",
    ),
    (
        "Новый уровень",
        "Когда стабильно проходишь карты без смертей, попробуй камень на один уровень выше с простыми свойствами. Для первого прохода оставь запасной камень.",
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
            return None, "Выбери карту крепости со значком, если ещё нужны очки Атласа", "Финал отмечен"
        pending = list(STAGES[index + 1])
    # In a fork, honour the actual branch even when it is second in the guide.
    step = next((t for t in pending if t.key == _BY_AREA.get(current)), None)
    step = step or next((t for t in pending if t.key in seen), pending[0])
    go = step.go
    if step.key in {"atlas.east", "atlas.west"} and len(pending) == 1:
        go = "С обоими фрагментами → Горящий монолит"
    if step.key in {"atlas.spark", "atlas.cradle"} and len(pending) == 1:
        go = "С Искрой и Колыбелью → реактор в Башне Истока"
    if step.key == "atlas.beacon" and step.key in seen:
        step = replace(
            step,
            action="Проверь маяк в Precursor Tower. Если он не горит, после победы над боссом поговори с Дориани и включи маяк.",
        )
        basis = "В журнале есть башня. Отметь шаг, когда маяк горит."
    elif step.key in seen:
        basis = "В журнале есть визит. Сверь задание перед отметкой."
    elif step.key == "atlas.map" and _map_visit(snap):
        step = replace(
            step,
            action="Сверь «Наследие Предтеч». Если первая карта ещё не зачтена, победи босса на карте T1.",
        )
        basis = "В журнале есть вход на карту. Отметь шаг после зачёта."
    elif any(checks.get(k) for k in STEPS):
        basis = "По твоим отметкам в «Наследии Предтеч»"
    else:
        basis = "Сверь «Наследие Предтеч». Можно сразу отметить свой этап."
    return step, go, basis
