"""Парные предпочтения игрока. Историю одного героя и гайда передаёт вызывающая сторона.

Источники — ручные голоса и подтверждённые игроком замены. Проверка
требований и рисков остаётся за расчётом вещей. Здесь нет ввода-вывода.
"""

import re
from functools import cache
from hashlib import sha256
from math import exp, fsum
from statistics import median
from typing import TypeGuard

import gear

MIN_PAIRS = 10
MAX_HISTORY = 160
_MIN_SIMILAR = 3
_MIN_SIMILARITY = 0.75
_SLOTS = {"Ring1", "Amulet1", "Belt1", "Helm1", "BodyArmour1", "Gloves1", "Boots1", "Weapon1", "Offhand1"}
_HANDS = ("Weapon1", "Offhand1")
_DAMAGE = {"pdps", "edps", "dps"}
_CONTEXT = re.compile(r"([a-z][a-z0-9_]{0,23}):[123](?::limited)?")
_L2 = 0.1


def _number(value: object) -> TypeGuard[int | float]:
    # Проверка диапазона отсекает также NaN, бесконечности и слишком большие целые.
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) <= 10**9


@cache
def _slot_keys(family):
    skip = {"aps", "seconds", "uses", "recovery"}
    if family == "Weapon1":
        # gear уже убрал местные проценты из модификаторов. Если поле осталось,
        # оно глобальное и в числах заголовка оружия или брони не учтено.
        skip.update(k for k in gear._LABEL if k.startswith("flat_"))
    else:
        skip.update({"dps", "pdps", "edps", "crit"})
    return frozenset(gear._LABEL) - skip


def supported_keys(family: str) -> frozenset[str]:
    """Свойства слота без повторного учёта модификаторов, уже вошедших в заголовки."""
    if not isinstance(family, str) or family not in _SLOTS:
        return frozenset()
    return _slot_keys(family)


def _keys_for(family, context):
    if not isinstance(family, str):
        return frozenset()
    if context == "":
        return supported_keys(family)
    if family not in _HANDS or not isinstance(context, str) or not (match := _CONTEXT.fullmatch(context)):
        return frozenset()
    kind = match[1]
    origin = gear._CLASSES.get(kind, (None,))[0]
    if origin != family and not (family == "Offhand1" and kind in gear.DUAL_WIELD):
        return frozenset()
    # A one-handed weapon can be in the offhand. A shield is still a shield.
    if origin == "Weapon1":
        return supported_keys("Weapon1") | {"aps"}
    return supported_keys(family)


def sample(
    family: str,
    changes: dict,
    effective: dict[str, float] | None = None,
    *,
    weapon_context: str | None = None,
) -> dict:
    """Оставить сопоставимые разницы. Значения до/после нужны лишь для отпечатка пары."""
    if not isinstance(changes, dict) or (effective is not None and not isinstance(effective, dict)):
        return {}
    context = weapon_context if family in _HANDS and weapon_context is not None else ""
    adjusted = effective or {}
    pairs = {}
    damage = {}
    for key in _keys_for(family, context):
        row = changes.get(key)
        if not isinstance(row, (tuple, list)) or len(row) != 3 or not all(map(_number, row)):
            continue
        old, new, raw = row
        if round(new - old, 4) != round(raw, 4):
            continue
        if context and (key in _DAMAGE or key == "aps"):
            # An unchanged, measured component still identifies the pair. An
            # unknown component is absent, never turned into a measured zero.
            damage[key] = (float(old) or 0.0, float(new) or 0.0)
        base = key.removeprefix("max_") if key in gear._MAX_RESISTS else key
        delta = adjusted.get(base, raw)
        if not _number(delta) or raw * delta <= 0:
            continue
        delta = round(float(delta), 4)
        if delta:
            pairs[key] = (float(old) or 0.0, float(new) or 0.0, delta)
    # Расчёт героя уже объединяет сопротивление с изменением его предела.
    for key in gear._RESISTS:
        if key in adjusted and key in pairs:
            pairs.pop("max_" + key, None)
    # Не подменяем потерю физического урона приростом стихийного.
    # Если обе части не менялись, отдельно может измениться итог за счёт хаоса.
    split = {"pdps", "edps"} <= damage.keys()
    if split and ("pdps" in pairs or "edps" in pairs):
        pairs.pop("dps", None)
    elif "dps" in pairs:
        pairs.pop("pdps", None)
        pairs.pop("edps", None)
    # Скорость уже учтена в меняющемся уроне/с. Её самостоятельное изменение
    # сравниваем только при подтверждённом равенстве урона.
    if _DAMAGE.intersection(pairs) or ("dps" not in damage and not split):
        pairs.pop("aps", None)
    if not pairs:
        return {}
    x = {key: pairs[key][2] for key in sorted(pairs)}
    reverse = next(iter(x.values())) < 0
    ordered = [(k, b, a, -d) if reverse else (k, a, b, d) for k, (a, b, d) in sorted(pairs.items())]
    fingerprint = repr(ordered)
    if context:
        components = [(k, b, a) if reverse else (k, a, b) for k, (a, b) in sorted(damage.items())]
        fingerprint = repr((family, context, components, ordered))
    result = {"family": family, "id": sha256(fingerprint.encode()).hexdigest()[:24], "x": x}
    if context:
        result["weapon_context"] = context
    return result


def _valid(row):
    if not isinstance(row, dict):
        return False
    digest, x = row.get("id"), row.get("x")
    if not isinstance(digest, str) or len(digest) != 24 or any(c not in "0123456789abcdef" for c in digest):
        return False
    allowed = _keys_for(row.get("family", ""), row.get("weapon_context", ""))
    if not isinstance(x, dict) or not x or not x.keys() <= allowed:
        return False
    if "dps" in x and ("edps" in x or "pdps" in x):
        return False
    if "aps" in x and _DAMAGE.intersection(x):
        return False
    return all(_number(d) and d != 0 and d == round(d, 4) for d in x.values())


def _key(row):
    return row["family"], row.get("weapon_context", ""), row["id"]


def _ballot(row, take, *, auto=False):
    entry = {"family": row["family"], "id": row["id"], "x": row["x"].copy(), "take": take}
    if context := row.get("weapon_context"):
        entry["weapon_context"] = context
    if auto:
        entry["auto"] = True
    return entry


def _confirmed(row):
    return (
        row.get("take", True) is True
        and row.get("auto", True) is True
        and not row.get("weapon_context", "").endswith(":limited")
    )


def _history(history):
    """Прошлые голоса без поля auto считаются ручными. Ручной выбор приоритетнее."""
    rows = {}
    if isinstance(history, list):
        for row in history[-MAX_HISTORY:]:
            if not _valid(row) or not isinstance(row.get("take"), bool):
                continue
            auto = row.get("auto", False)
            if not isinstance(auto, bool) or (auto and not _confirmed(row)):
                continue
            key = _key(row)
            if auto and key in rows and not rows[key].get("auto"):
                continue
            rows.pop(key, None)
            rows[key] = _ballot(row, row["take"], auto=auto)
    return rows


def learn(history: list, sample: dict, take: bool | None) -> list:
    """Новый список. Повторный выбор заменяет прежний, None отменяет только эту пару."""
    rows = _history(history)
    if _valid(sample) and (take is None or isinstance(take, bool)):
        key = _key(sample)
        rows.pop(key, None)
        if take is not None:
            rows[key] = _ballot(sample, take)
    return list(rows.values())[-MAX_HISTORY:]


def learn_auto(history: list, sample: dict) -> list:
    """Учесть одну подтверждённую замену. Просмотр или пропуск вещи сюда не передают."""
    rows = _history(history)
    if not _valid(sample) or not _confirmed(sample):
        return list(rows.values())
    key = _key(sample)
    previous = rows.get(key)
    if previous:
        # Только обратная замена меняет исход уже известной автопары.
        if not previous.get("auto") or previous["x"] != {k: -v for k, v in sample["x"].items()}:
            return list(rows.values())
        del rows[key]
    if len(rows) == MAX_HISTORY:
        oldest = next((k for k, r in rows.items() if r.get("auto")), None)
        if oldest is None:
            return list(rows.values())
        del rows[oldest]
    rows[key] = _ballot(sample, True, auto=True)
    return list(rows.values())


def _tradeoff(x):
    return min(x.values()) < 0 < max(x.values())


def transferable(row):
    """Чистую автозамену помним для самой пары, но не учим на ней предпочтения."""
    return not row.get("weapon_context", "").endswith(":limited") and (
        not row.get("auto") or _tradeoff(row["x"])
    )


def _examples(rows, family, context):
    return [r for r in rows if r["family"] == family and r.get("weapon_context", "") == context]


def usable_count(history, family, context=""):
    """Сколько примеров доступно для полного сравнения, даже если текущая пара заблокирована."""
    return sum(transferable(r) for r in _examples(_history(history).values(), family, context))


def history_counts(history):
    """Library totals across slots, not the prediction threshold for any single slot."""
    rows = _history(history).values()
    return {
        "total": len(rows),
        "manual": sum(not row.get("auto") for row in rows),
        "limited": sum(row.get("weapon_context", "").endswith(":limited") for row in rows),
        "usable": sum(transferable(row) for row in rows),
    }


def _agreement(votes):
    """Порог согласия — три четверти похожих решений в одну сторону."""
    balance = sum(votes)
    return balance if abs(balance) >= len(votes) / 2 else 0


def _dot(x, y):
    return fsum(v * y.get(k, 0.0) for k, v in x.items())


def _fit(winners):
    """Логистическая регрессия на разницах победитель − проигравший, без свободного члена.

    Шаг из верхней границы кривизны логистической потери. Регуляризация
    одинакова для всех признаков, априорных весов свойств нет.
    """
    n = len(winners)
    step = 1.0 / (_L2 + sum(_dot(x, x) for x in winners) / (4 * n))
    weights = {k: 0.0 for x in winners for k in x}
    for _ in range(24):
        gradient = {k: -_L2 * w for k, w in weights.items()}
        for x in winners:
            residual = 1.0 / (n * (1.0 + exp(_dot(x, weights))))
            for k, v in x.items():
                gradient[k] += v * residual
        for k, value in gradient.items():
            weights[k] += step * value
    return weights


def predict(history: list, sample: dict) -> dict:
    """Направление предпочтения, знак вклада свойств и причина воздержания."""
    rows = _history(history)
    family = sample.get("family") if isinstance(sample, dict) else None
    context = sample.get("weapon_context", "") if isinstance(sample, dict) else ""
    saved = _examples(rows.values(), family, context)
    count = len(saved)
    auto_count = sum(1 for r in saved if r.get("auto"))
    examples = [r for r in saved if transferable(r)]
    usable = len(examples)
    usable_auto = sum(1 for r in examples if r.get("auto"))

    def result(reason, direction=0, vote=None, factors=None, *, automatic=False):
        return {
            "status": f"{reason} Подходящих пар для прогноза — {usable} из {count}.",
            "reason": reason,
            "direction": direction,
            "count": count,
            "auto_count": auto_count,
            "usable": usable,
            "usable_auto": usable_auto,
            "automatic": automatic,
            "vote": vote,
            "factors": factors or [],
        }

    if not _valid(sample):
        return result("Нет сопоставимых изменений.")
    x = sample["x"]
    known = rows.get(_key(sample))
    if known:
        if known["x"] == x:
            vote = known["take"]
        elif known["x"] == {k: -v for k, v in x.items()}:
            vote = not known["take"]
        else:
            return result("Не удалось сверить сохранённую пару.")
        if known.get("auto"):
            which = "новую" if vote else "текущую"
            return result(f"По прошлой замене ты выбрал {which} вещь.", vote=vote, automatic=True)
        return result(
            "Твой выбор — взять новую вещь." if vote else "Твой выбор — оставить текущую.", vote=vote
        )
    if context.endswith(":limited"):
        return result("Выбор по неполным данным не переносится на другие пары.")
    if usable < MIN_PAIRS:
        return result(f"Для прогноза нужно хотя бы {MIN_PAIRS} разных пар.")
    # Когда игрок только подтверждает замены, каждая из них уже указывает
    # победителя в паре. Одни улучшения без потерь не выявляют предпочтения.
    manual = {r["take"] for r in examples if not r.get("auto")}
    need_swaps = len(manual) < 2
    if need_swaps and (not _tradeoff(x) or usable_auto < _MIN_SIMILAR):
        return result("Нужны похожие замены с плюсами и потерями или оба варианта ручного выбора.")

    # Масштаб каждого свойства определяет только история слота. Ограниченное
    # преобразование сохраняет знак и не даёт одному выбросу задать весь прогноз.
    magnitudes: dict[str, list[float]] = {}
    for r in examples:
        for k, v in r["x"].items():
            magnitudes.setdefault(k, []).append(abs(v))
    # После нормировки далёкие значения сближаются. Проверяем порядок величин
    # до неё, чтобы не переносить выбор при +1 на находку с +100.
    if any(sum(m / 4 <= abs(v) <= 4 * m for m in magnitudes.get(k, [])) < _MIN_SIMILAR for k, v in x.items()):
        return result("Мало примеров с такими свойствами.")
    scales = {k: median(values) for k, values in magnitudes.items()}

    def scaled(values, sign):
        return {k: sign * v / (scales[k] + abs(v)) for k, v in values.items()}

    target = scaled(x, 1)
    winners = [scaled(r["x"], 1 if r["take"] else -1) for r in examples]
    # Сходство учитывает и величину, и направление. Смена мест в паре
    # меняет знак сходства. Трижды повторённая разница не даёт трёх соседей.
    size = _dot(target, target)
    similar = []
    distinct = set()
    swaps = set()
    swap_votes = []
    bounds = {1: {}, -1: {}}
    for example, row in zip(examples, winners):
        similarity = 2 * _dot(target, row) / (size + _dot(row, row))
        if abs(similarity) >= _MIN_SIMILARITY:
            sign = 1 if similarity > 0 else -1
            similar.append(sign)
            orientation = 1 if row[min(row)] > 0 else -1
            shape = tuple(sorted((k, orientation * v) for k, v in row.items()))
            distinct.add(shape)
            if need_swaps and example.get("auto"):
                # Должны совпасть и выигрыш, и то, чем игрок пожертвовал.
                aligned = {k: v for k, v in target.items() if v * row.get(k, 0) * similarity > 0}
                if aligned and _tradeoff(aligned):
                    swaps.add(shape)
                    swap_votes.append(sign)
                    # По принятым заменам известны только наблюдавшиеся уступки.
                    # Знак относится к порядку показа пары, значения — к победителю.
                    floor = bounds[sign]
                    for k in aligned:
                        value = example["x"][k]
                        floor[k] = min(floor.get(k, value), value)
    if need_swaps and len(swaps) < _MIN_SIMILAR:
        return result("Пока мало похожих замен с такими плюсами и потерями.")
    if len(distinct) < _MIN_SIMILAR:
        return result("Пока мало похожих сравнений.")
    balance = _agreement(similar)
    # Однотипные ручные клики не должны скрыть противоречие между заменами.
    if not balance or (need_swaps and _agreement(swap_votes) * balance <= 0):
        return result("В похожих случаях ты выбирал по-разному.")
    if need_swaps:
        sign = 1 if balance > 0 else -1
        floor = bounds[sign]
        for k, value in x.items():
            if k not in floor:
                return result("Нет похожих замен со всеми такими свойствами.")
            if value * sign < floor[k]:
                reason = "Выигрыш меньше" if value * sign > 0 else "Потеря больше"
                return result(f"{reason}, чем в похожих заменах. Проверь «{gear._LABEL[k]}».")
    weights = _fit(winners)
    contributions = {k: v * weights[k] for k, v in target.items()}
    score = fsum(contributions.values())
    # Воздержаться при расхождении с близкими примерами, слабом сигнале
    # или почти полной взаимной компенсации вкладов.
    if score * balance <= 0 or abs(score) < max(0.3, 0.2 * sum(map(abs, contributions.values()))):
        return result("Нет явного предпочтения.")
    direction = 1 if score > 0 else -1
    factors = [
        (k, 1 if v > 0 else -1)
        for k, v in sorted(contributions.items(), key=lambda pair: (-abs(pair[1]), pair[0]))
        if abs(v) > 1e-6
    ][:3]
    choice = "новой вещи" if direction > 0 else "текущей вещи"
    return result(f"Твои прошлые решения скорее в пользу {choice}.", direction, factors=factors)
