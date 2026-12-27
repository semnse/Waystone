"""Public category snapshots and user-opened trade links. No account data or raw item uploads."""

import base64
import gzip
import json
import math
import re
from dataclasses import dataclass
from typing import TypeGuard
from urllib.parse import quote as encode

import affix_language
import gear
import loot_batch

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
    "elemental_armour": ("explicit.stat_3362812763", 12),
}
MIN_LISTINGS = 5

# Exact EE2 v1.0.101 templates for market-only effects which are not
# estimates of the hero's damage. Never strip the conditions off a roll.
_SECONDARY = {
    "allies in your presence have #% increased attack speed": "1998951374",
    "allies in your presence deal # to # added attack cold damage": "2347036682",
    "gain #% of damage as extra cold damage": "2505884597",
    "gain #% of damage as extra fire damage": "3015669065",
    "gain #% of damage as extra lightning damage": "3278136794",
    "#% increased critical spell damage bonus": "274716455",
    "#% increased projectile damage": "1839076647",
    "#% increased chance to shock": "293638271",
    "#% increased magnitude of shock you inflict": "2527686725",
    "#% increased cooldown recovery rate for throwing traps": "3417757416",
    "#% increased damage against enemies with fully broken armour": "2301718443",
    "#% increased magnitude of damaging ailments you inflict with critical hits": "440490623",
    "#% increased warcry speed": "1316278494",
    "#% increased elemental ailment threshold": "3544800472",
    "#% increased blind effect": "1585769763",
    "# life regeneration per second": "3325883026",
    "# to # physical thorns damage": "2881298780",
    "# to stun threshold": "915769802",
    "#% increased mana regeneration rate": "789117908",
}


def secondary_filters(item, wide):
    _, lines, hints = affix_language.prepare(item)
    values = {}
    for raw, hint in zip(lines, hints):
        if hint.get("kind") not in ("prefix", "suffix", "explicit", None):
            continue
        line = gear._ROLL.sub("", raw).lstrip("+")
        key = affix_language.shape(line)
        if key not in _SECONDARY:
            continue
        parts = affix_language.tokens(line)
        if len(parts) != key.count("#") or not all(
            re.fullmatch(r"\d{1,6}(?:[.,]\d{1,4})?", v) for v in parts
        ):
            continue
        mean = sum(float(v.replace(",", ".")) for v in parts) / len(parts)
        if mean >= 1:
            values[key] = max(mean, values.get(key, 0))
    return [
        {"id": "explicit.stat_" + ident, "value": {"min": _minimum(values[key], wide)}}
        for key, ident in _SECONDARY.items()
        if key in values
    ]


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


def physical_pair(item, wide):
    """Keep the two local physical rolls that make an attack base interesting."""
    if item["kind"] not in ("trap", "crossbow", "sword2", "bow", "mace2", "quarterstaff", "spear", "axe2"):
        return []
    flat = pct = 0
    _, lines, hints = affix_language.prepare(item)
    for raw, hint in zip(lines, hints):
        if hint.get("kind") != "prefix":
            continue
        text = gear._ROLL.sub("", raw)
        if m := re.fullmatch(r"Adds (\d+) to (\d+) Physical Damage", text, re.IGNORECASE):
            flat = max(flat, (int(m[1]) + int(m[2])) / 2)
        if m := re.fullmatch(r"(\d+)% increased Physical Damage", text, re.IGNORECASE):
            pct = max(pct, int(m[1]))
    if flat < 15 or pct < 65:
        return []
    pair = [
        {"id": "explicit.stat_1509134228", "value": {"min": _minimum(pct, wide)}},
        {"id": "explicit.stat_1940865751", "value": {"min": _minimum(flat, wide)}},
    ]
    detail = loot_batch.affixes(item)
    if (
        not wide
        and detail
        and detail.suffixes < 3
        and detail.free.startswith("Свободно")
        and item["rarity"] == "rare"
    ):
        pair.append({"id": "pseudo.pseudo_number_of_empty_suffix_mods", "value": {"min": 1}})
    return pair


def _filters(item, wide):
    stats = dict(item["stats"])
    stats["resists"] = sum(stats.get(k, 0) for k in ("fire", "cold", "lightning"))
    equipment = {}
    if stats.get("dps", 0) > 0:
        if pair := physical_pair(item, wide):
            equipment["pdps"] = {"min": _minimum(stats["pdps"], wide)}
            return equipment, pair
        key = "pdps" if stats.get("pdps", 0) >= stats["dps"] * 0.8 else "dps"
        equipment[key] = {"min": _minimum(stats[key], wide)}
        if not wide and stats.get("aps", 0) > 0:
            equipment["aps"] = {"min": math.floor(stats["aps"] * 90) / 100}
        if wide:
            return equipment, []
    # A high elemental-armour roll is more discriminating than the defence
    # numbers on this base. Preserve it together with the best secondary mod.
    elemental = stats.get("elemental_armour", 0) >= 30
    for key, field in (("es", "es"), ("armour", "ar"), ("evasion", "ev"), ("spirit", "spirit")):
        if elemental:
            break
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
            # Advanced Ctrl+Alt+C carries roll ranges. Parse the displayed roll
            # exactly as in gear._modifiers, without adding the implicit twice.
            gear._modifier(explicit, gear._ROLL.sub("", gear._normal(line)), item["slot"])
        for key, (identifier, _) in _STATS.items():
            if identifier.startswith("explicit."):
                stats[key] = explicit.get(key, 0)
    options = sorted(
        (k for k in _STATS if stats.get(k, 0) > 0),
        key=lambda k: stats[k] / _STATS[k][1],
        reverse=True,
    )
    if "elemental_armour" in options and elemental:
        options.remove("elemental_armour")
        options.insert(0, "elemental_armour")
    filters = [
        {"id": _STATS[k][0], "value": {"min": _minimum(stats[k], wide)}}
        for k in options[: 3 - len(equipment)]
    ]
    if not stats.get("dps") and (not filters or item["kind"] in ("sceptre", "wand", "jewel")):
        extra = secondary_filters(item, wide)
        # A small Mana roll should not hide a pair of ally bonuses.
        if item["kind"] == "sceptre" and extra and extra[0]["id"] == "explicit.stat_1998951374":
            filters = (extra + filters)[: 3 - len(equipment)]
        else:
            filters = (filters + extra)[: 3 - len(equipment)]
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


def trade_query(item, *, wide=False):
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
            if not wide and not (equipment or stats):
                types["ilvl"] = {"min": item["item_level"]}
    if any(row["id"] == "explicit.stat_1509134228" for row in stats):
        query["stats"] = [{"type": "and", "filters": stats}]
    elif stats and stats[0]["id"] == "explicit.stat_3362812763" and wide:
        query["stats"] = [{"type": "and", "filters": stats[:1]}]
    else:
        query["stats"] = _groups(stats, wide)
    return query


def trade_url(item, league, *, wide=False):
    if not trade_league(league) or not item.get("identified") or item.get("kind") == "unknown":
        return ""
    # The December 1.0 trade UI drops filters in ?q={query:...,sort:...}.
    # Use the same stateless share path as the site's Search button. Only
    # include search fields, never a private note, account or copied card.
    query = trade_query(item, wide=wide)
    payload = json.dumps(query, ensure_ascii=False, separators=(",", ":")).encode()
    share = base64.urlsafe_b64encode(gzip.compress(payload, mtime=0)).rstrip(b"=").decode("ascii")
    return "https://www.pathofexile.com/trade2/search/poe2/" + encode(league, safe="") + "/" + share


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
