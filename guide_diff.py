"""Сравнение двух наборов этапов Build Planner после проверки источника вызывающей стороной."""

import hashlib
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, fields

import guides


def _plain(value):
    return " ".join(guides._plain(value).split())


def _short(value):
    return value if len(value) <= 48 else value[:47] + "…"


def _gem(row):
    # У отдельных экспортёров уровень и качество камня указаны отдельно от
    # диапазона уровней героя. Не включаем служебные ключи редактора.
    gem_values = tuple(
        (key, str(row[key]))
        for key in ("level", "gem_level", "quality", "weapon_set")
        if type(row.get(key)) in (str, int, float)
    )
    return row["id"], guides._interval(row), _plain(row.get("additional_text", "")), gem_values


@dataclass(frozen=True)
class _Stage:
    # Пути нужны для переноса ручного выбора. Их нет в сравнении содержимого.
    path: str = field(compare=False)
    variant: str = field(compare=False)
    name: str
    title: str
    span: tuple[int, int] | None
    ascendancy: str
    description: str
    skills: tuple
    links: tuple
    passives: tuple
    equipment: tuple

    def label(self):
        return f"«{_short(self.title or self.name)}»"

    def identity(self):
        return self.span if self.span else self.title.casefold()

    def content(self):
        # Дополнительная опора для переименования ручного варианта.
        # Пустые наборы игровых объектов различаем по инструкции автора.
        parts = (self.skills, self.links, self.passives, self.equipment)
        return self.span is None, self.ascendancy, parts, self.description if not any(parts) else ""


def _stage(build: dict) -> _Stage:
    skills, links, passives, equipment = [], [], [], []
    for raw in build.get("skills", []):
        row = guides._row(raw)
        key = _gem(row)
        skills.append(key)
        supports = tuple(sorted(_gem(guides._row(g)) for g in row.get("support_skills", [])))
        if supports:
            # Сравниваем целую связку, сохраняя умение и период её использования.
            links.append((key[0], key[1], supports))
    for raw in build.get("passives", []):
        row = guides._row(raw)
        passives.append(_gem(row))
    for row in build.get("inventory_slots", []):
        item = guides._gear(row, 1)
        equipment.append(
            (
                (item["slot"], item["slot_x"], item["slot_y"]),
                guides._interval(row),
                _plain(item["name"]),
                tuple(map(_plain, item["stats"])),
            )
        )
    # Только явный ID вкладки из исходной ссылки. source_url бывает рассчитан Waystone.
    variant = re.search(
        r"(?:[?&](?:activeVariantId|variantId)=|=activeVariantId(?:%2[Cc]|,))"
        r"([a-zA-Z0-9_-]+)(?:[&#]|$)",
        build.get("link", ""),
    )
    name = _plain(build["name"])
    return _Stage(
        str(build["path"]),
        variant[1] if variant else "",
        name,
        _plain(build.get("title", name)),
        None if build["manual"] else (build["start"], build["end"]),
        build.get("ascendancy", "").strip(),
        _plain(build.get("description", build.get("description_text", ""))),
        tuple(sorted(skills)),
        tuple(sorted(links)),
        tuple(sorted(passives)),
        tuple(sorted(equipment)),
    )


def revision(builds):
    """Short content label only. Copies and player history are keyed separately."""
    compared = [f.name for f in fields(_Stage) if f.compare]
    rows = [tuple(getattr(s, name) for name in compared) for s in map(_stage, builds)]
    return hashlib.sha256(repr(sorted(rows, key=repr)).encode()).hexdigest()[:8].upper()


def _key(stage):
    return (stage.span is None, stage.span or (0, 0), stage.name.casefold(), stage.path)


def _by(stages, key):
    result = defaultdict(list)
    for stage in stages:
        value = key(stage)
        if value:
            result[value].append(stage)
    return result


def _collisions(stages):
    """Не выбирать из нескольких одноимённых файлов по порядку путей."""
    blocked = set()
    for key in (
        lambda stage: stage.path.replace("\\", "/").casefold(),
        lambda stage: stage.name.casefold(),
        lambda stage: stage.span,
    ):
        for entries in _by(stages, key).values():
            if len(entries) > 1:
                blocked.update(s.path for s in entries)
    return blocked


def _match(old, new, blocked_old, blocked_new):
    pairs = {}
    used = set()
    # Уникальность проверяем на полном наборе, иначе после сопоставления соседей
    # одинаковая начинка двух этапов внезапно стала бы «доказательством» тождества.
    for key in (
        lambda s: s.name.casefold(),
        lambda s: s.variant,
        _Stage.identity,
        _Stage.content,
    ):
        before = _by(old, key)
        after = _by(new, key)
        for identity in before.keys() & after.keys():
            if len(before[identity]) != 1 or len(after[identity]) != 1:
                continue
            a, b = before[identity][0], after[identity][0]
            if a.path in blocked_old or b.path in blocked_new or a.path in pairs or b.path in used:
                continue
            if (
                key is _Stage.content
                and a.span
                and b.span
                and min(a.span[1], b.span[1]) <= max(a.span[0], b.span[0])
            ):
                continue
            pairs[a.path] = b
            used.add(b.path)
    # Перенос границы уровней обычно затрагивает сразу двух соседей.
    # Оба этапа должны указывать друг на друга однозначно, даже если автор
    # сохранил одинаковые умения в нескольких этапах или разделил один на два.
    possible = []
    for a in old:
        if not a.span or a.path in blocked_old or a.path in pairs:
            continue
        for b in new:
            if not b.span or b.path in blocked_new or b.path in used:
                continue
            low, high = a.span
            start, end = b.span
            length = min(high, end) - max(low, start) + 1
            if low == start or high == end or 2 * length > max(high - low + 1, end - start + 1):
                possible.append((a.path, b))
    sources = Counter(path for path, _ in possible)
    destinations = Counter(stage.path for _, stage in possible)
    for path, b in possible:
        if sources[path] == destinations[b.path] == 1:
            pairs[path] = b
    return pairs


def _levels(stages):
    """Включённая общая граница двух соседних этапов в Waystone допустима."""
    covered, overlap = set(), set()
    for stage in stages:
        if stage.span:
            low, high = stage.span
            levels = set(range(low, high + 1))
            overlap.update((levels & covered) - {low})
            covered.update(levels)
    gaps = set(range(min(covered), max(covered) + 1)) - covered if covered else set()
    return covered, gaps, overlap


def _ranges(levels):
    segments = []
    for n in sorted(levels):
        if segments and n == segments[-1][1] + 1:
            segments[-1][1] = n
        else:
            segments.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in segments)


def _section(label, old, new):
    before, after = Counter(old), Counter(new)
    removed = Counter(row[0] for row in (before - after).elements())
    added = Counter(row[0] for row in (after - before).elements())
    modified = removed & added
    counts = []
    for word, items in (
        ("добавлено", added - modified),
        ("убрано", removed - modified),
        ("изменено", modified),
    ):
        if items:
            names = ""
            if label in ("умения", "связки"):
                examples = sorted({_short(guides._gem_name(key)) for key in items})
                names = " (" + ", ".join(examples[:2]) + (", …" if len(examples) > 2 else "") + ")"
            counts.append(f"{word} {items.total()}{names}")
    return f"{label} — {', '.join(counts)}"


_PARTS = {"skills": "умения", "links": "связки", "passives": "пассивные узлы", "equipment": "снаряжение"}


def _support_changes(before, after):
    def pairs(rows):
        return Counter(
            (guides._gem_name(skill), guides._gem_name(gem[0]))
            for skill, _, supports in rows
            for gem in supports
        )

    old, new = pairs(before), pairs(after)
    details = []
    for sign, number in (("−", old - new), ("+", new - old)):
        for skill, gem in sorted(number)[:3]:
            details.append(f"{_short(skill)} {sign} {_short(gem)}")
    return "   ·   ".join(details)


def _changes(a, b, summary, risks):
    if a.name != b.name or a.span != b.span or a.title != b.title:
        summary.append(f"Этап «{_short(a.name)}» → «{_short(b.name)}»")
    if a.ascendancy != b.ascendancy:
        summary.append(
            f"{b.label()} · Восхождение {_short(a.ascendancy) or '—'} → {_short(b.ascendancy) or '—'}"
        )
        if a.ascendancy:
            risks.append(f"{b.label()} · Проверь смену восхождения.")
    lost = []
    for key, label in _PARTS.items():
        before, after = getattr(a, key), getattr(b, key)
        if before != after:
            line = f"{b.label()} · " + _section(label, before, after)
            if key == "links" and (extra := _support_changes(before, after)):
                line += "\n    " + extra
            summary.append(line)
            if before and not after:
                lost.append(label)
            elif key == "equipment" and _has_gear(before) and not _has_gear(after):
                lost.append("рекомендации по снаряжению")
    if a.description != b.description:
        if not b.description:
            lost.append("описание")
        else:
            summary.append(
                f"{b.label()} · " + ("Обновлено описание." if a.description else "Добавлено описание.")
            )
    if lost:
        risks.append(f"{b.label()} · Пропущено при обновлении — {', '.join(lost)}.")


def _has_gear(rows):
    # Слот без названия вещи и без характеристик — только пустая ячейка.
    return any(name != position[0] or stats for position, _, name, stats in rows)


def _labels(stages):
    text = ", ".join(s.label() for s in stages[:3])
    return text + (f" и ещё {len(stages) - 3}" if len(stages) > 3 else "")


def diff(old: list[dict], new: list[dict]) -> dict:
    """Сопоставить этапы без ввода-вывода. complete не означает доверия к автору или источнику."""
    previous = sorted(map(_stage, old), key=_key)
    incoming = sorted(map(_stage, new), key=_key)
    summary, risks = [], []
    if not previous or not incoming:
        risks.append("Для сравнения нужен хотя бы один этап в каждой версии.")
    left, right = _collisions(previous), _collisions(incoming)
    if left or right:
        risks.append("Повторяются этапы, пути файлов или диапазоны уровней. Проверь версии вручную.")
    pairs = _match(previous, incoming, left, right)
    mapping = {a.path: pairs[a.path].path for a in previous if a.path in pairs}
    matched = set(mapping.values())
    lost = [a for a in previous if a.path not in mapping and a.path not in left]
    added = [b for b in incoming if b.path not in matched and b.path not in right]
    if lost:
        reason = "Не удалось сопоставить" if added or right else "Нет в новой версии"
        risks.append(f"{reason} ({len(lost)}) — " + _labels(lost))
    if added:
        summary.append(f"Новые этапы ({len(added)}) — " + _labels(added))
    before, old_gaps, old_overlap = _levels(previous)
    after, new_gaps, new_overlap = _levels(incoming)
    missing = (before - after) | (new_gaps - old_gaps)
    if missing:
        risks.append("Нет этапа для уровней " + _ranges(missing) + ".")
    if new_overlap - old_overlap:
        risks.append("Пересекаются этапы на уровнях " + _ranges(new_overlap - old_overlap) + ".")
    for a in previous:
        if a.path in pairs:
            _changes(a, pairs[a.path], summary, risks)
    return {
        "changed": Counter(previous) != Counter(incoming),
        "complete": not risks,
        "mapping": mapping,
        "summary": risks + summary,
        "risks": risks,
    }
