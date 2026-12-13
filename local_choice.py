"""Парные предпочтения игрока. Историю одного героя и гайда передаёт вызывающая сторона.

Без ввода-вывода. Единственный источник меток — явный выбор игрока. Модель не
оценивает пригодность вещи, выполнение требований и безопасность замены.
"""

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


def sample(family: str, changes: dict, effective: dict[str, float] | None = None) -> dict:
    """Оставить сопоставимые разницы. Значения до/после нужны лишь для отпечатка пары."""
    if not isinstance(changes, dict) or (effective is not None and not isinstance(effective, dict)):
        return {}
    adjusted = effective or {}
    pairs = {}
    for key in supported_keys(family):
        row = changes.get(key)
        if not isinstance(row, (tuple, list)) or len(row) != 3 or not all(map(_number, row)):
            continue
        old, new, raw = row
        base = key.removeprefix("max_") if key in gear._MAX_RESISTS else key
        delta = adjusted.get(base, raw)
        if not _number(delta) or round(new - old, 4) != round(raw, 4) or raw * delta <= 0:
            continue
        delta = round(float(delta), 4)
        if delta:
            pairs[key] = (float(old) or 0.0, float(new) or 0.0, delta)
    # Расчёт героя уже объединяет сопротивление с изменением его предела.
    for key in gear._RESISTS:
        if key in adjusted and key in pairs:
            pairs.pop("max_" + key, None)
    # Скорость и локальные модификаторы уже в уроне/с. Используем либо итог,
    # либо отдельные физическую и стихийную части, если сравнимого итога нет.
    if "dps" in pairs:
        pairs.pop("pdps", None)
        pairs.pop("edps", None)
    if not pairs:
        return {}
    x = {key: pairs[key][2] for key in sorted(pairs)}
    reverse = next(iter(x.values())) < 0
    ordered = [(k, b, a, -d) if reverse else (k, a, b, d) for k, (a, b, d) in sorted(pairs.items())]
    return {"family": family, "id": sha256(repr(ordered).encode()).hexdigest()[:24], "x": x}


def _valid(row):
    if not isinstance(row, dict):
        return False
    digest, x = row.get("id"), row.get("x")
    if not isinstance(digest, str) or len(digest) != 24 or any(c not in "0123456789abcdef" for c in digest):
        return False
    if not isinstance(x, dict) or not x or not x.keys() <= supported_keys(row.get("family", "")):
        return False
    if "dps" in x and ("edps" in x or "pdps" in x):
        return False
    return all(_number(d) and d != 0 and d == round(d, 4) for d in x.values())


def _history(history):
    """Оставить только проверенные поля и последний голос за каждую пару."""
    rows = {}
    if isinstance(history, list):
        for row in history[-MAX_HISTORY:]:
            if _valid(row) and isinstance(row.get("take"), bool):
                key = (row["family"], row["id"])
                rows.pop(key, None)
                rows[key] = {"family": key[0], "id": key[1], "x": row["x"].copy(), "take": row["take"]}
    return rows


def learn(history: list, sample: dict, take: bool | None) -> list:
    """Новый список. Повторный выбор заменяет прежний, None отменяет только эту пару."""
    rows = _history(history)
    if _valid(sample) and (take is None or isinstance(take, bool)):
        key = (sample["family"], sample["id"])
        rows.pop(key, None)
        if take is not None:
            rows[key] = {"family": key[0], "id": key[1], "x": sample["x"].copy(), "take": take}
    return list(rows.values())[-MAX_HISTORY:]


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
    examples = [r for r in rows.values() if r["family"] == family]
    count = len(examples)

    def result(reason, direction=0, vote=None, factors=None):
        return {
            "status": f"{reason} Сравнений для этого слота — {count}.",
            "direction": direction,
            "count": count,
            "vote": vote,
            "factors": factors or [],
        }

    if not _valid(sample):
        return result("Нет сопоставимых изменений.")
    x = sample["x"]
    known = rows.get((family, sample["id"]))
    if known:
        if known["x"] == x:
            vote = known["take"]
        elif known["x"] == {k: -v for k, v in x.items()}:
            vote = not known["take"]
        else:
            return result("Не удалось сверить сохранённую пару.")
        return result(
            "Твой выбор — взять новую вещь." if vote else "Твой выбор — оставить текущую.", vote=vote
        )
    if count < MIN_PAIRS:
        return result(f"Для подсказки нужно хотя бы {MIN_PAIRS} разных пар.")
    if len({r["take"] for r in examples}) < 2:
        return result("Нужны примеры обоих решений.")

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
    for row in winners:
        similarity = 2 * _dot(target, row) / (size + _dot(row, row))
        if abs(similarity) >= _MIN_SIMILARITY:
            similar.append(similarity)
            orientation = 1 if row[min(row)] > 0 else -1
            distinct.add(tuple(sorted((k, orientation * v) for k, v in row.items())))
    if len(distinct) < _MIN_SIMILAR:
        return result("Пока мало похожих сравнений.")
    balance = sum(1 if s > 0 else -1 for s in similar)
    # Как минимум три четверти похожих решений должны указывать в одну сторону.
    if abs(balance) < len(similar) / 2:
        return result("В похожих случаях ты выбирал по-разному.")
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
