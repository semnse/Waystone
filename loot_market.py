"""Public category snapshots and user-opened trade links. No account data or raw item uploads."""

import json
import math
import re
from dataclasses import dataclass
from typing import TypeGuard
from urllib.parse import quote as encode
from urllib.parse import urlencode

import affix_language
import gear

# Search conventions and trade identifiers from Exiled Exchange 2 v1.0.101.
# See distribution/NOTICES/ExiledExchange2/LICENSE.txt. Only user-opened trade links.
_CATEGORIES = {
    "ring": "accessory.ring",
    "amulet": "accessory.amulet",
    "belt": "accessory.belt",
    "sword1": "weapon.onesword",
    "sword2": "weapon.twosword",
    "bow": "weapon.bow",
    "crossbow": "weapon.crossbow",
    "dagger": "weapon.dagger",
    "spear": "weapon.spear",
    "mace1": "weapon.onemace",
    "mace2": "weapon.twomace",
    "staff": "weapon.staff",
    "wand": "weapon.wand",
    "sceptre": "weapon.sceptre",
    "quarterstaff": "weapon.warstaff",
    "axe1": "weapon.oneaxe",
    "axe2": "weapon.twoaxe",
    "flail": "weapon.flail",
    "claw": "weapon.claw",
    "talisman": "weapon.talisman",
    "helm": "armour.helmet",
    "body": "armour.chest",
    "boots": "armour.boots",
    "gloves": "armour.gloves",
    "shield": "armour.shield",
    "buckler": "armour.buckler",
    "quiver": "armour.quiver",
    "focus": "armour.focus",
    "life_flask": "flask",
    "mana_flask": "flask",
    "charm": "flask.charm",
}
# Scale only selects filters, not a score or a currency value.
_STATS = {
    "life": ("pseudo.pseudo_total_life", 90),
    "mana": ("pseudo.pseudo_total_mana", 100),
    "resists": ("pseudo.pseudo_total_elemental_resistance", 60),
    "chaos": ("pseudo.pseudo_total_chaos_resistance", 20),
    "str": ("pseudo.pseudo_total_strength", 30),
    "dex": ("pseudo.pseudo_total_dexterity", 30),
    "int": ("pseudo.pseudo_total_intelligence", 30),
    "move_speed": ("pseudo.pseudo_increased_movement_speed", 25),
    "flat_phys": ("explicit.stat_3032590688", 12),
    "flat_cold": ("explicit.stat_4067062424", 20),
    "flat_fire": ("explicit.stat_1573130764", 20),
    "flat_lightning": ("explicit.stat_1754445556", 20),
    "melee": ("explicit.stat_9187492", 2),
    "spell_skills": ("explicit.stat_124131830", 2),
    "cast_speed": ("explicit.stat_2891184298", 18),
    "spell_pct": ("explicit.stat_2974417149", 65),
}
MIN_LISTINGS = 5


def trade_league(value):
    if not isinstance(value, str) or not re.fullmatch(r"[\w][\w '’-]{0,63}", value):
        return ""
    return "" if "ssf" in value.casefold() or "solo self" in value.casefold() else value


def category(item):
    if item["rarity"] != "unique":
        return ""
    kind = item["kind"]
    if kind in ("amulet", "ring", "belt"):
        return "UniqueAccessories"
    if kind == "charm":
        return "UniqueCharms"
    if kind.endswith("_flask"):
        return "UniqueFlasks"
    if kind == "quiver" or item["slot"].startswith("Weapon"):
        return "UniqueWeapons"
    return "UniqueArmours"


def _minimum(value, wide=False):
    return max(1, math.floor(value * (0.75 if wide else 0.9)))


def _filters(item, wide):
    stats = dict(item["stats"])
    stats["resists"] = sum(stats.get(k, 0) for k in ("fire", "cold", "lightning"))
    equipment = {}
    if stats.get("dps", 0) > 0:
        key = "pdps" if stats.get("pdps", 0) >= stats["dps"] * 0.8 else "dps"
        equipment[key] = {"min": _minimum(stats[key], wide)}
        if not wide and stats.get("aps", 0) > 0:
            equipment["aps"] = {"min": math.floor(stats["aps"] * 90) / 100}
        if wide:
            return equipment, []
    for key, field in (("es", "es"), ("armour", "ar"), ("evasion", "ev"), ("spirit", "spirit")):
        if stats.get(key, 0) > 0 and len(equipment) < 2:
            equipment[field] = {"min": _minimum(stats[key], wide)}
            if wide:
                break
    # Avoid filtering explicit mods by a combined implicit + explicit total.
    if any(hint.get("kind") == "implicit" for hint in item.get("mod_hints", [])):
        _, lines, hints = affix_language.prepare(item)
        explicit = {}
        for line, hint in zip(lines, hints):
            if hint.get("kind") == "implicit":
                continue
            gear._modifier(explicit, gear._normal(line), item["slot"])
        for key, (identifier, _) in _STATS.items():
            if identifier.startswith("explicit."):
                stats[key] = explicit.get(key, 0)
    options = sorted(
        (k for k in _STATS if stats.get(k, 0) > 0),
        key=lambda k: stats[k] / _STATS[k][1],
        reverse=True,
    )
    filters = [
        {"id": _STATS[k][0], "value": {"min": _minimum(stats[k], wide)}}
        for k in options[: 3 - len(equipment)]
    ]
    return equipment, filters


def _groups(stats, wide):
    # A different secondary roll must not exclude an otherwise useful analogue.
    if len(stats) == 3 and not wide:
        return [
            {"type": "and", "filters": stats[:1]},
            {"type": "count", "value": {"min": 1}, "filters": stats[1:]},
        ]
    if wide and len(stats) > 1:
        return [{"type": "count", "value": {"min": len(stats) - 1}, "filters": stats}]
    return [{"type": "and", "filters": stats}]


def trade_url(item, league, *, wide=False):
    if not trade_league(league) or not item.get("identified"):
        return ""
    rarity = item["rarity"]
    types = {"rarity": {"option": rarity}}
    filters = {
        "type_filters": {"filters": types},
        "trade_filters": {"filters": {"indexed": {"option": "1day"}, "collapse": {"option": "true"}}},
        "misc_filters": {"filters": {"corrupted": {"option": str(item["corrupted"]).lower()}}},
    }
    query = {"status": {"option": "securable"}, "filters": filters}
    stats = []
    base = affix_language.base_name(item["base"])
    if rarity == "unique":
        query.update(name=item["name"], type=base)
    else:
        equipment, stats = _filters(item, wide)
        if equipment:
            filters["equipment_filters"] = {"filters": equipment}
        category_id = _CATEGORIES.get(item["kind"])
        if category_id:
            types["category"] = {"option": category_id}
        if not category_id or not (equipment or stats):
            query["type"] = base
            if not wide:
                types["ilvl"] = {"min": item["item_level"]}
    query["stats"] = _groups(stats, wide)
    payload = json.dumps(
        {"query": query, "sort": {"price": "asc"}}, ensure_ascii=False, separators=(",", ":")
    )
    return (
        "https://www.pathofexile.com/trade2/search/poe2/"
        + encode(league, safe="")
        + "?"
        + urlencode({"q": payload}, quote_via=encode)
    )


@dataclass(frozen=True)
class Quote:
    price: str
    count: int


def _positive(value: object) -> TypeGuard[float | int]:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < 10**8


def quote(item, data):
    """A category overview is never a quote for a rare, variant or ambiguous name."""
    if not category(item) or not item.get("identified") or not isinstance(data, dict):
        return None
    if item.get("mirrored") or item["corrupted"] or item.get("sockets", 0) > 1:
        return None
    core = data.get("core")
    rows = data.get("lines")
    if not isinstance(core, dict) or not isinstance(rows, list):
        return None
    name = gear._normal(item["name"])
    base = gear._normal(affix_language.base_name(item["base"]))
    matches = [
        r
        for r in rows
        if isinstance(r, dict)
        and isinstance(r.get("name"), str)
        and isinstance(r.get("baseType"), str)
        and gear._normal(r["name"]) == name
        and gear._normal(r["baseType"]) == base
        and r.get("corrupted") is item["corrupted"]
    ]
    if len(matches) != 1 or matches[0].get("variant"):
        return None
    line = matches[0]
    count = line.get("listingCount")
    value = line.get("primaryValue")
    if type(count) is not int or count < MIN_LISTINGS or not _positive(value):
        return None
    unit = core.get("primary")
    if unit not in ("exalted", "divine", "chaos"):
        return None
    if value < 1 and unit != "exalted":
        rates = core.get("rates")
        rate = rates.get("exalted") if isinstance(rates, dict) else None
        if not _positive(rate):
            return None
        value, unit = value * rate, "exalted"
    if value < 1:
        return None
    price = f"{value:.1f}".removesuffix(".0").replace(".", ",") if unit == "divine" else str(round(value))
    return Quote(price + " " + unit.capitalize(), count)
