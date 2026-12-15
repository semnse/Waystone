"""Local, base-specific PoE2 affix lookup. No item text or profile is persisted here.

PoB2 868135ae, src/Classes/Item.lua:1936 and ItemsTab.lua:2296,1045.
The first matching spawn tag wins, even for zero weight. The full applicable
series defines the tier; the item's level gates rolls, never renumbers them.
"""

import math
import re
import unicodedata
from collections import defaultdict
from functools import lru_cache

_REGULAR = frozenset({"item", "flask", "charm", "jewel"})
_TYPES = {"prefix", "suffix"}
_KIND_TAG = {
    "body": "body_armour",
    "helm": "helmet",
    "boots": "boots",
    "gloves": "gloves",
    "ring": "ring",
    "belt": "belt",
    "amulet": "amulet",
    "life_flask": "life_flask",
    "mana_flask": "mana_flask",
    "charm": "utility_flask",
    "buckler": "shield",
    "quarterstaff": "warstaff",
    **{
        key: key
        for key in (
            "shield",
            "quiver",
            "focus",
            "spear",
            "bow",
            "crossbow",
            "wand",
            "sceptre",
            "talisman",
            "dagger",
            "claw",
            "flail",
            "sword",
        )
    },
}
_NUM = r"\d+(?:\.\d+)?"
_TOKEN = re.compile(
    rf"(?<![\w.])(?P<sign>[+-]?)(?:(?P<roll>{_NUM})?\((?P<lo>[+-]?{_NUM})-(?P<hi>[+-]?{_NUM})\)"
    rf"|(?P<fixed>{_NUM}))"
)
_MARK = re.compile(
    r"\s+\((implicit|rune|enchant|crafted|corrupted|desecrated|veiled|fractured|bonded|mutated|scourge)\)$",
    re.IGNORECASE,
)
_TRANSLATE = str.maketrans("–—−’", "---'")


def _norm(value):
    return " ".join(unicodedata.normalize("NFKC", value or "").translate(_TRANSLATE).casefold().split())


def _num(value):
    return float(value) if "." in value else int(value)


def _parse(line):
    """One token per number, including fixed constants and Ctrl+Alt+C's actual(min-max)."""
    values, limits = [], []
    text = re.sub(r"(?<=\d),(?=\d)", ".", _norm(line))

    def replace(m):
        sign = -1 if m["sign"] == "-" else 1
        shown = m["fixed"] or m["roll"]
        values.append(sign * _num(shown) if shown else None)
        bounds = None
        if m["lo"] is not None:
            a, b = _num(m["lo"]), _num(m["hi"])
            if sign < 0 and a >= 0 and b >= 0:
                a, b = -a, -b
            bounds = min(a, b), max(a, b)
        limits.append(bounds)
        return "#"

    shape = _TOKEN.sub(replace, text)
    return shape, values, limits


@lru_cache(maxsize=16384)
def _template(line):
    shape, values, limits = _parse(line)
    return shape, tuple(bounds or (n, n) for n, bounds in zip(values, limits))


def _fits(bounds, values, shown=()):
    return len(bounds) == len(values) and all(
        type(value) in (int, float)
        and abs(value) < 1e10
        and math.isfinite(value)
        and low <= value <= high
        and (not shown or shown[i] is None or shown[i] == (low, high))
        for i, ((low, high), value) in enumerate(zip(bounds, values))
    )


def _pool(tags):
    if "utility_flask" in tags or "charm" in tags:
        return "charm"
    if {"life_flask", "mana_flask", "flask"} & tags:
        return "flask"
    if "jewel" in tags:
        return "jewel"
    return "item"


def _weighted(mod, tags):
    for key, value in zip(mod.get("weightKey", ()), mod.get("weightVal", ())):
        if key in tags:
            # The exclusive file mixes many source domains. Its default-only
            # Jewel upgrades are not eligible on every non-jewel base.
            if mod["pool"] == "exclusive" and key == "default" and "jewel" not in tags:
                return False
            if value <= 0:
                return False
            for extra, factor in zip(mod.get("weightMultiplierKey", ()), mod.get("weightMultiplierVal", ())):
                if extra in tags:
                    return factor > 0
            return True
    return False


def _identity(mod):
    return mod["pool"], mod["id"]


def _series(mod):
    # PoB does not combine ordinary jewel affixes into numbered series.
    if mod["pool"] == "jewel":
        return _identity(mod)
    order = tuple(mod.get("statOrder", ()))
    if not order:
        order = (mod.get("group") or mod["id"], tuple(_template(s)[0] for s in mod["lines"]))
    return mod["pool"], mod["type"], order


def _tiered(mods):
    mods.sort(key=lambda m: (-m["level"], m["id"]))
    # PoB does not define a tie breaker for multiple entries at the same level.
    numbered = len(mods) > 1 and len({m["level"] for m in mods}) == len(mods)
    return [{**mod, "tier": i if numbered else None} for i, mod in enumerate(mods, 1)]


def _empty(base, line, status, reason, candidates=()):
    return {
        "status": status,
        "reason": reason,
        "base": base,
        "line": line,
        "mod": None,
        "line_index": None,
        "tier": None,
        "values": [],
        "low": [],
        "high": [],
        "room": [],
        "next": None,
        "best": None,
        "top": None,
        "next_allowed": None,
        "candidates": list(candidates),
    }


class Index:
    """Build once per catalog. Families and text lookups are lazy and shared by equal tag sets."""

    def __init__(self, catalog: dict):
        self.mods = catalog["mods"]
        self.bases = catalog["bases"]
        self.version = catalog.get("version", "")
        self.commit = catalog.get("commit", "")
        self._variants = catalog.get("baseVariants", {})
        self.variants = self._variants
        self._implicits = catalog.get("baseImplicits", {})
        self._names = {_norm(name): name for name in self.bases}
        self._by_word = defaultdict(list)
        for name in self._names:
            if name:
                self._by_word[name.split()[0]].append(name)
        self._regular = defaultdict(list)
        self._special = []
        for mod in self.mods:
            if mod["pool"] not in _REGULAR:
                self._special.append(mod)
            elif _norm(mod.get("type")) in _TYPES and mod.get("lines"):
                self._regular[mod["pool"]].append(mod)
        self._pools = {}
        self._indexes = {}
        self._extras = {}

    def resolve_base(self, name: str) -> str:
        """Match whole words. Prefer a containing base over a shorter nested name."""
        text = _norm(name)
        if text in self._names:
            return self._names[text]
        padded = f" {text} "
        hits = {s for word in text.split() for s in self._by_word.get(word, ()) if f" {s} " in padded}
        if hits:
            longest = max(hits, key=len)
            if all(f" {s} " in f" {longest} " for s in hits):
                return self._names[longest]
        return ""

    def _tags(self, base):
        variants = self._variants.get(base) or ()
        sets = {frozenset(v["tags"]) | {"default"} for v in variants}
        return frozenset(sets or {frozenset(self.bases[base]) | {"default"}})

    def _valid_level(self, base, level):
        variants = self._variants.get(base) or ()
        return not variants or any((v.get("level") or 0) <= level for v in variants)

    def accepts_kind(self, base, item):
        kind = item.get("kind")
        if kind in {"sword1", "sword2", "axe1", "axe2", "mace1", "mace2"}:
            hand = "one_hand_weapon" if kind.endswith("1") else "two_hand_weapon"
            return bool(base) and all({kind[:-1], hand} <= tags for tags in self._tags(base))
        tag = _KIND_TAG.get(kind)
        return bool(base) and (
            not tag or all(tag in tags or item["kind"] in tags for tags in self._tags(base))
        )

    def _groups(self, tags):
        if tags not in self._pools:
            groups = defaultdict(list)
            for mod in self._regular[_pool(tags)]:
                if _weighted(mod, tags):
                    groups[_series(mod)].append(mod)
            self._pools[tags] = {k: _tiered(v) for k, v in groups.items()}
        return self._pools[tags]

    def _lookup(self, base):
        tags = self._tags(base)
        if tags not in self._indexes:
            first, *other = [self._groups(tag) for tag in tags]
            by_id, by_shape, available = {}, defaultdict(list), []
            for key, family in first.items():
                # A repeated display name can hide bases with different affix pools.
                # Only an identical complete series has an unambiguous rank.
                if any(group.get(key) != family for group in other):
                    continue
                for mod in family:
                    by_id[_identity(mod)] = family
                    available.append(mod)
                    for i, line in enumerate(mod["lines"]):
                        shape, limits = _template(line)
                        by_shape[shape].append((mod, i, limits))
            # A second series can exist on only one variant yet share a line
            # with a common one. Dropping it silently would create false matches.
            disputed = defaultdict(list)
            if other:
                for groups in (first, *other):
                    for family in groups.values():
                        for mod in family:
                            if _identity(mod) not in by_id:
                                for line in mod["lines"]:
                                    shape, limits = _template(line)
                                    disputed[shape].append((mod, limits))
            self._indexes[tags] = by_id, by_shape, available, disputed
        return self._indexes[tags]

    def available(self, base: str, include_special: bool = False) -> list[dict]:
        """Applicable ordinary mods at all levels, optionally with tag-confirmed special mods."""
        base = self.resolve_base(base)
        if not base:
            return []
        rows = list(self._lookup(base)[2])
        if include_special:
            tags = self._tags(base)
            variants = self._variants.get(base) or ()
            slots = [set(v.get("runeSlots", v["tags"])) for v in variants]
            rune_slots = frozenset(set.intersection(*slots) if slots else self.bases[base])
            coin = any(v.get("type") == "Prospero's Coin" for v in variants)
            cache_key = tags, rune_slots, coin
            if cache_key not in self._extras:
                self._extras[cache_key] = [
                    {**m, "tier": None}
                    for m in self._special
                    if (
                        m.get("slot") in rune_slots
                        if m["pool"] == "rune"
                        else m["pool"] in ({"coin"} if coin else {"veiled", "exclusive", "corrupted"})
                        and all(_weighted(m, t) for t in tags)
                    )
                ]
            rows.extend(self._extras[cache_key])
        return rows

    def family(self, base: str, mod: dict) -> list[dict]:
        """Strongest first. Unavailable mods cannot supply a tier for a different base."""
        base = self.resolve_base(base)
        if not base:
            return []
        return list(self._lookup(base)[0].get(_identity(mod), ()))

    def _result(self, base, mod, i, values, level, line):
        family = self.family(base, mod)
        _, limits = _template(mod["lines"][i])
        tier = mod["tier"]
        stronger = family[tier - 2] if tier and tier > 1 else None
        ordered = tier is not None or len(family) == 1
        reason = ""
        if len(family) == 1:
            reason = "В этой серии один вариант без номера тира."
        elif not ordered:
            reason = "У нескольких вариантов один уровень. Точный порядок тиров не определён."
        return {
            **_empty(base, line, "matched", reason),
            "mod": mod,
            "line_index": i,
            "tier": tier,
            "values": list(values),
            "low": [lo for lo, _ in limits],
            "high": [hi for _, hi in limits],
            "room": [round(hi - n, 6) for n, (_, hi) in zip(values, limits)],
            "next": stronger,
            "next_allowed": stronger["level"] <= level if stronger else None,
            "best": next((m for m in family if m["level"] <= level), None) if ordered else None,
            "top": family[0] if ordered else None,
        }

    def restore(self, base, pool, mod_id, line_index, values, item_level) -> dict | None:
        """Recheck a previously matched component, never trust saved ranks or ranges."""
        if (
            not isinstance(base, str)
            or not isinstance(pool, str)
            or not isinstance(mod_id, str)
            or type(line_index) is not int
            or line_index < 0
            or type(item_level) is not int
            or item_level <= 0
            or not isinstance(values, (tuple, list))
        ):
            return None
        base = self.resolve_base(base)
        if not base or not self._valid_level(base, item_level):
            return None
        family = self._lookup(base)[0].get((pool, mod_id), ())
        mod = next((m for m in family if m["id"] == mod_id), None)
        if not mod or mod["level"] > item_level or line_index >= len(mod["lines"]):
            return None
        text = mod["lines"][line_index]
        if not _fits(_template(text)[1], values):
            return None
        numbers = iter(values)

        def render(token):
            n = next(numbers)
            return ("+" if token["sign"] == "+" and n >= 0 else "") + f"{n:g}"

        return self._result(base, mod, line_index, values, item_level, _TOKEN.sub(render, text))

    def _magic_names(self, base, item):
        if _norm(item.get("rarity")) != "magic":
            return {}
        text = _norm(item.get("name") or item.get("base"))
        left, _, right = f" {text} ".partition(f" {_norm(base)} ")
        names = {"prefix": left.strip(), "suffix": right.strip()}
        # Only apply a name constraint if the English affix actually exists
        # on this base. Names in other client languages may be untranslated.
        return {
            kind: name
            for kind, name in names.items()
            if name
            and any(_norm(m["affix"]) == name and _norm(m["type"]) == kind for m in self.available(base))
        }

    def _special_result(self, base, line, kind, text):
        kind = {"desecrated": "veiled"}.get(kind, kind)
        row = _empty(base, line, "special", "Особое свойство вне обычной серии тиров.")
        if kind == "implicit":
            row["reason"] = "Встроенное свойство базы, без обычного тира."
        if not base or kind not in {"rune", "corrupted", "veiled", "exclusive"}:
            return row
        shape, values, limits = _parse(text)
        matches = []
        for mod in self.available(base, include_special=True):
            if mod["pool"] != kind:
                continue
            for i, variant in enumerate(mod["lines"]):
                key, bounds = _template(variant)
                if key == shape and _fits(bounds, values, limits):
                    matches.append((mod, i))
        if len(matches) == 1:
            row["mod"], row["line_index"] = matches[0]
            row["values"] = values
        row["candidates"] = [m for m, _ in matches]
        return row

    def _scan(self, base, item, line, hint, names):
        """Collect candidates for one component. Do not assign any tier at this stage."""
        text = line.strip()
        kind = _norm(hint.get("kind"))
        pool = _norm(hint.get("pool"))
        marker = _MARK.search(text)
        if marker:
            kind = _norm(marker[1])
            text = text[: marker.start()]
        if pool and pool not in _REGULAR:
            kind = pool
        for tag in ("desecrated", "corrupted", "fractured", "crafted", "implicit", "rune", "enchant"):
            if hint.get(tag) is True:
                kind = tag
                break
        if kind not in {"", "explicit", "prefix", "suffix"}:
            return self._special_result(base, line, kind, text), []
        if _norm(item.get("rarity")) in {"normal", "unique"} or item.get("identified") is False:
            return _empty(base, line, "special", "Обычный тир для этой карточки не подтверждён."), []
        if not base:
            return _empty(base, line, "unknown", "База вещи не определена однозначно."), []
        if not self.accepts_kind(base, item):
            return _empty(base, line, "unknown", "Класс предмета не соответствует базе."), []
        if item.get("corrupted") and not kind and not pool:
            return _empty(base, line, "special", "Неясно, относится ли строка к осквернению."), []
        shape, values, shown = _parse(text)
        if (
            not kind
            and not pool
            and not hint.get("type")
            and any(_template(s)[0] == shape for s in self._implicits.get(base, ()))
        ):
            return _empty(
                base, line, "ambiguous", "У базы есть такое же встроенное свойство. Нужна метка строки."
            ), []
        if None in values:
            return _empty(base, line, "unknown", "Вместо выпавшего значения указан диапазон."), []
        level = item.get("item_level")
        if type(level) is not int or level <= 0:
            return _empty(base, line, "unknown", "Не указан уровень предмета."), []
        if not self._valid_level(base, level):
            return _empty(base, line, "unknown", "Уровень предмета ниже уровня этой базы."), []
        affix_type = _norm(hint.get("type")) or (kind if kind in _TYPES else "")
        affix = _norm(hint.get("affix") or hint.get("name"))
        if re.search("[а-яё]", affix):
            affix = ""
        _, known, _, disputed = self._lookup(base)
        for variant, bounds in disputed.get(shape, ()):
            if variant["level"] <= level and _fits(bounds, values, shown):
                return _empty(
                    base, line, "ambiguous", "У одноимённых баз различаются доступные варианты свойства."
                ), []
        matches = []
        too_high = False
        for mod, i, bounds in known.get(shape, ()):
            t = _norm(mod["type"])
            if (pool and pool != mod["pool"]) or (affix_type and affix_type != t):
                continue
            if any(expected and _norm(mod["affix"]) != expected for expected in (affix, names.get(t))):
                continue
            if hint.get("tier") is not None and (
                type(hint["tier"]) is not int or hint["tier"] != mod["tier"]
            ):
                continue
            if not _fits(bounds, values, shown):
                continue
            if mod["level"] > level:
                too_high = True
                continue
            matches.append((mod, i))
        reason = (
            "Уровень предмета ниже требуемого для этого варианта."
            if too_high
            else "Не найдено точное совпадение по базе, строке и диапазону."
        )
        row = _empty(base, line, "unknown", reason, [m for m, _ in matches])
        row["values"] = values
        return row, matches

    def _merged(self, base, item, rows, hints):
        """An ungrouped tooltip can add a hybrid component to a stand-alone modifier.

        For instance '+52 Life' next to '23% increased Armour' may consist of
        flat Life plus a hybrid Armour/Life prefix, not a 52-point Life prefix.
        Do not pick either explanation without separate rolls or named blocks.
        """
        if not base or _norm(item.get("rarity")) != "rare" or len(rows) < 2:
            return
        by_shape = self._lookup(base)[1]
        unmarked, hybrids = {}, {}
        for pos, (row, hint) in enumerate(zip(rows, hints)):
            if (
                row["status"] != "matched"
                or hint.get("block") is not None
                or hint.get("tier")
                or hint.get("name")
            ):
                continue
            shape, values, shown = _parse(row["line"])
            if len(values) != 1 or shown[0] or len(row["mod"]["lines"]) != 1:
                continue
            unmarked[shape] = (pos, values[0])
            for mod, _, _ in by_shape[shape]:
                if len(mod["lines"]) == 2 and mod["level"] <= item["item_level"]:
                    hybrids[_identity(mod)] = mod
        conflicts = set()
        for hybrid in hybrids.values():
            positions = set()
            combined = False
            for line in hybrid["lines"]:
                shape, limits = _template(line)
                if shape not in unmarked or len(limits) != 1:
                    break
                pos, value = unmarked[shape]
                low, high = limits[0]
                if not low <= value <= high:
                    if not any(
                        len(mod["lines"]) == 1
                        and mod["level"] <= item["item_level"]
                        and mod["type"] == hybrid["type"]
                        and mod["group"] != hybrid["group"]
                        and low + bounds[0][0] <= value <= high + bounds[0][1]
                        for mod, _, bounds in by_shape[shape]
                    ):
                        break
                    combined = True
                positions.add(pos)
            if combined and len(positions) == 2:
                conflicts.update(positions)
        for pos in conflicts:
            rows[pos] = _empty(
                base,
                rows[pos]["line"],
                "ambiguous",
                "Число может быть суммой двух свойств. Нужны отдельные диапазоны.",
            )

    def match(self, item: dict, lines: list[str], hints: list[dict] | None = None) -> list[dict]:
        """Return one record per input line. A block is one declared multi-line modifier."""
        if hints is None:
            hints = [{} for _ in lines]
        if len(hints) != len(lines):
            raise ValueError("Число меток не совпадает с числом строк модификаторов.")
        base = self.resolve_base(item.get("base") or item.get("name", ""))
        names = self._magic_names(base, item) if base else {}
        rows, hits = [], []
        blocks = defaultdict(list)
        for pos, (line, hint) in enumerate(zip(lines, hints, strict=True)):
            block = hint.get("block")
            blocks[block].append(pos)
            row, possible = self._scan(base, item, line, hint, names)
            rows.append(row)
            hits.append(possible)

        # A flat matching value alone cannot establish a hybrid. Check each
        # component against the same mod id, with no repeated or missing part.
        for block, positions in blocks.items():
            parts = defaultdict(lambda: defaultdict(list))
            for pos in positions:
                for mod, i in hits[pos]:
                    parts[_identity(mod)][i].append(pos)
            for pos in positions:
                valid = []
                for mod, i in hits[pos]:
                    sources = parts[_identity(mod)]
                    count = len(mod["lines"])
                    if block is not None and count != len(positions):
                        continue
                    if len(sources) != count or any(len(indices) != 1 for indices in sources.values()):
                        continue
                    if len({indices[0] for indices in sources.values()}) == count:
                        valid.append((mod, i))
                if hits[pos] and len(valid) != 1:
                    rows[pos].update(
                        status="ambiguous",
                        reason="Есть пересечение вариантов или неполное составное свойство.",
                    )
                hits[pos] = valid
            for pos in positions:
                if len(hits[pos]) != 1:
                    continue
                mod, i = hits[pos][0]
                sources = parts[_identity(mod)]
                if any(len(hits[v[0]]) != 1 for v in sources.values()):
                    rows[pos].update(
                        status="ambiguous", reason="Часть составного свойства допускает другое толкование."
                    )
                    continue
                rows[pos] = self._result(base, mod, i, rows[pos]["values"], item["item_level"], lines[pos])

        # Two independent affixes from one mutually exclusive group are
        # usually a merged line or a missing source marker. Never rank both.
        seen = defaultdict(list)
        for pos, row in enumerate(rows):
            if row["status"] == "matched" and row["mod"].get("group"):
                seen[row["mod"]["group"]].append(pos)
        for positions in seen.values():
            if len({_identity(rows[p]["mod"]) for p in positions}) > 1 or len(
                {rows[p]["line_index"] for p in positions}
            ) < len(positions):
                for p in positions:
                    rows[p] = _empty(base, lines[p], "ambiguous", "Одна группа встречается несколько раз.")
        self._merged(base, item, rows, hints)
        return rows
