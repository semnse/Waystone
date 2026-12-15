"""Local catalogue, per-item results and compact references. No raw clipboard in a profile."""

import math
import re
from functools import lru_cache
from pathlib import Path

import affix_language as language
import affix_match
import mod_source

POOLS = {
    "item": "Предметы",
    "flask": "Флаконы",
    "charm": "Обереги",
    "jewel": "Самоцветы",
    "rune": "Руны и ядра",
    "corrupted": "Осквернение",
    "veiled": "Скрытые",
    "exclusive": "Особые",
    "coin": "Монеты",
    "incursion": "Вторжение",
    "implicit": "Свойства базы",
}
TYPES = {"Prefix": "Префикс", "Suffix": "Суффикс", "Corrupted": "Осквернение"}
_TRANSIENT = {
    "unknown_lines",
    "mod_lines",
    "mod_hints",
    "affix_refs",
    "incomplete_mods",
    "omitted_mods",
    "sockets",
    "mirrored",
}
# Deliberately exclude local defence headers, damage averages, flask totals etc.
# Aggregates never prove that the original item had one particular modifier.
_AGGREGATES = {
    "life": "+{} to maximum Life",
    "mana": "+{} to maximum Mana",
    "fire": "+{}% to Fire Resistance",
    "cold": "+{}% to Cold Resistance",
    "lightning": "+{}% to Lightning Resistance",
    "chaos": "+{}% to Chaos Resistance",
    "str": "+{} to Strength",
    "dex": "+{} to Dexterity",
    "int": "+{} to Intelligence",
    "move_speed": "{}% increased Movement Speed",
    "attack_speed": "{}% increased Attack Speed",
    "cast_speed": "{}% increased Cast Speed",
    "mana_regen_pct": "{}% increased Mana Regeneration Rate",
    "spirit": "+{} to Spirit",
    "rarity_pct": "{}% increased Rarity of Items found",
    "accuracy": "+{} to Accuracy Rating",
    "melee": "+{} to Level of all Melee Skills",
    "spell_pct": "{}% increased Spell Damage",
}


def number(value):
    return f"{value:g}".replace(".", ",")


def tier(mod):
    value = mod.get("tier") if mod else None
    return f"T{value}" if value else "—"


def kind(mod):
    return TYPES.get(mod.get("type"), POOLS.get(mod["pool"], "Свойство"))


def lines_for(mod):
    return list(dict.fromkeys(language.display(x) for x in mod["lines"] if x))


def simple(line):
    return re.sub(r"\s+", " ", line.casefold().replace("ё", "е").replace("’", "'")).strip()


@lru_cache(maxsize=1)
def _load(path, stamp):
    return affix_match.Index(mod_source.load_catalog(path))


def _ordered(name):
    return simple(name).replace("–", "-")


def _legacy_base(item):
    return language.base_name(item.get("base", ""))


def _ladder(index, base, mod, level):
    family = index.family(base, mod)
    if not family:
        return {}
    pos = next((i for i, m in enumerate(family) if m["id"] == mod["id"] and m["pool"] == mod["pool"]), None)
    if pos is None:
        return {}
    next_row = family[pos - 1] if pos else None
    return {
        "mod": family[pos],
        "tier": family[pos].get("tier"),
        "next": next_row,
        "next_allowed": bool(level >= next_row["level"]) if next_row and level else None,
        "best": next((m for m in family if level and m["level"] <= level), None),
        "top": family[0],
    }


def _by_name(index, base, item):
    """A magic name can identify an affix but it cannot tell us the roll."""
    if item.get("rarity") != "magic" or not base:
        return []
    name = _ordered(item.get("name", ""))
    prefix, sep, suffix = name.partition(_ordered(base))
    if not sep:
        return []
    found = []
    available = index.available(base)
    level = item.get("item_level") or 0
    if not level or not index._valid_level(base, level) or not index.accepts_kind(base, item):
        return []
    for type_name, part in (("Prefix", prefix), ("Suffix", suffix)):
        if not part.strip():
            continue
        options = [
            m
            for m in available
            if m.get("type") == type_name
            and _ordered(m.get("affix", "")) == part.strip()
            and m["level"] <= level
        ]
        if len(options) != 1:
            continue
        mod = options[0]
        found.append(
            {
                "status": "named",
                "source": "name",
                "base": base,
                "mod": mod,
                "tier": mod.get("tier"),
                "line": " · ".join(lines_for(mod)),
                "line_index": 0,
                "reason": "По имени магической вещи. Точное число неизвестно.",
                **_ladder(index, base, mod, level),
            }
        )
    return found


def _legacy(index, base, item):
    named = _by_name(index, base, item)
    if named:
        return named
    if not base or item.get("rarity") != "rare" or not item.get("item_level"):
        return []
    entries = []
    for key, fmt in _AGGREGATES.items():
        v = item.get("stats", {}).get(key)
        if v and type(v) in (int, float):
            entries.append((key, fmt.format(f"{v:g}")))
    if not entries:
        return []
    data = {**item, "base": base}
    rows = index.match(data, [line for _, line in entries])
    results = []
    for (key, original), r in zip(entries, rows):
        if r["status"] != "matched" or not r.get("mod"):
            continue
        if len(r["mod"]["lines"]) > 1:
            continue
        results.append(
            {
                **r,
                "source": "total",
                "status": "estimate",
                "line": original,
                "key": key,
                "reason": "Если это одно свойство. Сохранённая сумма могла сложиться из нескольких источников.",
            }
        )
    return results


def _restore(index, base, item):
    info = item.get("affix_refs")
    if (
        not isinstance(info, dict)
        or info.get("rev") != mod_source.COMMIT
        or not base
        or info.get("base") != base
        or item.get("rarity") not in ("magic", "rare")
        or not index.accepts_kind(base, item)
    ):
        return []
    rows = info.get("rows")
    if not isinstance(rows, list) or len(rows) > 96:
        return []
    result = []
    for row in rows:
        if not isinstance(row, list) or len(row) != 4:
            continue
        pool, code, i, values = row
        if (
            not isinstance(pool, str)
            or not isinstance(code, str)
            or type(i) is not int
            or not 0 <= i < 64
            or not isinstance(values, list)
            or len(values) > 24
            or not all(type(n) in (int, float) and abs(n) < 1e10 and math.isfinite(n) for n in values)
        ):
            continue
        detail = index.restore(base, pool, code, i, values, item.get("item_level") or 0)
        if detail and detail.get("status") == "matched":
            result.append({**detail, "source": "stored"})
    # A hybrid must still have one copy of every component. Validate across
    # rows so a duplicated reference cannot invent a second property.
    groups = {}
    for row in result:
        m = row["mod"]
        groups.setdefault(m.get("group") or m["id"], []).append(row)
    valid = []
    for group in groups.values():
        code = group[0]["mod"]["id"]
        count = len(group[0]["mod"]["lines"])
        if (
            len(group) == count
            and {entry["line_index"] for entry in group} == set(range(count))
            and all(entry["mod"]["id"] == code for entry in group)
        ):
            valid.extend(group)
    return valid


def _stat_keys(r):
    if r.get("key"):
        return {r["key"]}
    original = r.get("line", "")
    t = simple(original)
    fields = set()
    for key, format_text in _AGGREGATES.items():
        a, b = simple(format_text).split("{}")
        if t.startswith(a) and t.endswith(b):
            fields.add(key)
    return fields


def _describe(index, item):
    base = index.resolve_base(_legacy_base(item))
    lines = item.get("mod_lines", [])
    source = "card" if lines else "old"
    rows = []
    missing = 0
    if lines:
        data, texts, hints = language.prepare(item)
        base = index.resolve_base(data.get("base", "")) or base
        matched = index.match(data, texts, hints)
        for i, r in enumerate(matched):
            row = {**r, "source": "card", "original": lines[i]}
            rows.append(row)
        # A magic prefix may have effects that cannot be recovered from a header.
        known = {(row["mod"]["pool"], row["mod"]["id"]) for row in rows if row.get("mod")}
        for entry in _by_name(index, base, item):
            if (entry["mod"]["pool"], entry["mod"]["id"]) not in known:
                rows.append(entry)
    elif item.get("identified", True):
        rows = _restore(index, base, item)
        if "affix_refs" in item:
            source = "stored"
            info = item["affix_refs"]
            if not isinstance(info, dict):
                info = {}
            n = info.get("missing")
            missing = n if type(n) is int and 0 <= n < 200 else 0
            links = info.get("rows")
            missing += max(0, len(links) - len(rows)) if isinstance(links, list) else 1
            known = {(r["mod"]["pool"], r["mod"]["id"]) for r in rows}
            if info.get("rev") == mod_source.COMMIT and info.get("base") == base:
                rows.extend(
                    r for r in _by_name(index, base, item) if (r["mod"]["pool"], r["mod"]["id"]) not in known
                )
        else:
            rows = _legacy(index, base, item)
    for r in rows:
        r["stat_keys"] = sorted(_stat_keys(r))
    return {
        "base": base,
        "rows": rows,
        "source": source,
        "missing": missing,
        "matched": sum(r["status"] == "matched" for r in rows),
        "named": sum(r["status"] == "named" for r in rows),
        "estimated": sum(r["status"] == "estimate" for r in rows),
        "unresolved": missing + sum(r["status"] in ("unknown", "ambiguous") for r in rows),
    }


class Catalog:
    """The application keeps one read-only index; per-session results have a short lifetime."""

    def __init__(self, home):
        self.home = Path(home)
        self.index = None
        self.message = ""
        self.path = None
        self.reload()

    def reload(self):
        self.index = None
        self.path = None
        self.message = ""
        self.localized = False
        local = self.home / language.FILENAME
        bundled = Path(__file__).with_name(language.FILENAME)
        language.use_file(None)
        for loc in (local, bundled):
            try:
                if loc.is_file():
                    language.use_file(loc)
                    self.localized = True
                    break
            except (ValueError, OSError):
                continue
        for path in (self.home / mod_source.CATALOG_NAME, Path(__file__).with_name(mod_source.CATALOG_NAME)):
            try:
                if not path.is_file():
                    continue
                stat = path.stat()
                self.index = _load(path, (stat.st_size, stat.st_mtime_ns))
                self.path = path
                self.message = ""
                return True
            except (OSError, ValueError, KeyError, TypeError, EOFError):
                self.message = "Не удалось проверить локальную базу. Загрузи проверенную копию."
        return False

    def report(self, item):
        if self.index is None or not item or not item.get("identified", True):
            return None
        try:
            return _describe(self.index, item)
        except (ValueError, KeyError, TypeError, IndexError, OverflowError, AttributeError):
            return {
                "base": "",
                "rows": [],
                "source": "error",
                "matched": 0,
                "named": 0,
                "estimated": 0,
                "unresolved": 0,
                "missing": 0,
            }

    def store(self, item):
        saved = {k: v for k, v in item.items() if k not in _TRANSIENT}
        # A line rejected before matching cannot be recovered from the tier index.
        omitted = item.get("omitted_mods", 0)
        if not item.get("mod_lines") and not omitted:
            if item.get("affix_refs"):
                saved["affix_refs"] = item["affix_refs"]
            return saved
        report = self.report(item) if item.get("mod_lines") else None
        if report and report.get("base"):
            refs = []
            for row in report["rows"]:
                if row.get("status") != "matched" or not row.get("mod"):
                    continue
                m = row["mod"]
                refs.append([m["pool"], m["id"], row.get("line_index", 0), list(row.get("values", ()))])
            saved["affix_refs"] = {
                "rev": mod_source.COMMIT,
                "base": report["base"],
                "rows": refs,
                "missing": omitted
                + sum(row.get("status") not in ("matched", "named") for row in report["rows"]),
            }
        else:
            saved["affix_refs"] = {
                "rev": "",
                "base": "",
                "rows": [],
                "missing": omitted + len(item["mod_lines"]),
            }
        return saved


def highlight(report, order=()):
    """Prefer a guide priority, with scope separate from the equipment decision."""
    if not report:
        return None
    exact = [r for r in report["rows"] if r.get("tier") and r.get("status") == "matched"]

    def score(row):
        rank = min((i for i, k in enumerate(order) if k in row["stat_keys"]), default=1000)
        return (rank, not bool(row.get("values")), row["tier"])

    return min(exact, key=score, default=None)
