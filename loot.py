"""Choose what to do with a find, independently of the stored vote or a call to F6."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import gear

if TYPE_CHECKING:
    from loot_market import Quote


@dataclass(frozen=True)
class Plan:
    kind: str
    title: str
    reason: str = ""


def _protected(item, result):
    # These are reasons to check the market, never a price estimate.
    if item["rarity"] == "unique":
        return "Уникальная вещь"
    if item.get("mirrored") or item.get("corrupted"):
        return "Особая версия вещи"
    if item.get("partial") or item.get("incomplete_mods") or item.get("unknown_count"):
        return "Не все свойства находки учтены"
    if any(
        h.get("fractured") or h.get("desecrated") or h.get("kind") in ("enchant", "rune")
        for h in item.get("mod_hints", [])
    ):
        return "Особое свойство"
    report = result.get("affixes") or {}
    if any(
        row.get("tier") in (1, 2) or (row.get("mod") or {}).get("tier") in (1, 2)
        for row in report.get("rows", [])
    ):
        return "Свойство высокого тира"
    stats = item["stats"]
    resist = sum(stats.get(k, 0) for k in ("cold", "fire", "lightning"))
    if resist >= 50 or stats.get("chaos", 0) >= 15:
        return "Сильные сопротивления"
    if stats.get("life", 0) >= 80 and resist >= 20:
        return "Здоровье и сопротивления"
    if any(
        v > 0 and (k.endswith("_skills") or k in ("skills", "melee", "rarity_pct", "spirit", "cast_speed"))
        for k, v in stats.items()
    ):
        return "Ценный для других сборок бонус"
    if any(
        stats.get(k, 0) >= v
        for k, v in (
            ("life", 100),
            ("mana", 100),
            ("move_speed", 25),
            ("flat_phys", 10),
            ("str", 28),
            ("dex", 28),
            ("int", 28),
            ("dps", 250),
            ("spell_pct", 55),
            ("es", 150),
            ("armour", 600),
            ("evasion", 600),
        )
    ):
        return "Высокие базовые показатели или бонусы"
    if item["item_level"] >= 80:
        return "Высокий уровень базы"
    if (
        len(item.get("mod_lines", [])) >= 4
        or len([k for k, v in stats.items() if v and k not in {"aps", "crit", "dps", "pdps", "edps"}]) >= 3
    ):
        return "Сочетание нескольких свойств"
    return ""


def plan(item, result, *, quote: Quote | None = None, worn=False, alternative=False):
    """Never infer that an item is disposable from an error, a vote or missing market data."""
    d = result["decision"]
    if not item.get("identified"):
        return Plan("identify", "Сначала опознай вещь")
    if worn:
        return Plan("worn", "Оставь на герое", "Совпадает с записанной вещью")
    if d["action"] == "take" and not result.get("equip_error") and not result.get("model_risk"):
        return Plan("equip", "Надень находку" if d.get("recorded") else d["title"])
    if alternative:
        return Plan("other", "Сравни с другим кольцом", "Для второго слота есть улучшение")
    if d.get("source") == "Вещь из гайда":
        return Plan("guide", "Сохрани для гайда", "Пока не выполнены требования")
    if quote and item["rarity"] == "unique" and not item.get("mirrored"):
        return Plan("sell", f"Выставь за {quote.price}", f"poe.ninja · объявлений {quote.count}")
    reason = _protected(item, result)
    if reason:
        return Plan("market", "Сверь цену на рынке", reason)
    # The gear verdict alone is insufficient for discarding a drop. Restrict
    # this branch to simple, completely read, low-value cards with no gains.
    verified = result.get("model", {}).get("complete_pair", False)
    if (
        d["action"] != "keep"
        or (not verified and (result.get("incomplete") or result.get("limited") or result.get("thresholds")))
        or result.get("equip_error")
        or result.get("check_requirements")
        or result.get("plus_keys")
        or result.get("model_risk")
        or result.get("guide_guard")
        or d.get("recorded")
        or d.get("personalized")
        or item["kind"] in ("charm", "life_flask", "mana_flask")
    ):
        return Plan("market", "Сверь цену на рынке", "Нет уверенного улучшения")
    if item.get("sockets") or (item.get("quality") and item["kind"] not in ("belt", "ring", "amulet")):
        reason = "Есть гнёзда" if item.get("sockets") else "Есть качество"
        return Plan("salvage", "Разбери на верстаке", reason + " · Salvage Bench")
    if item["rarity"] == "rare":
        return Plan("disenchant", "Распыли у торговца", "Disenchant · за осколки")
    return Plan("vendor", "Продай торговцу", "За золото · без ценных свойств")


def matches_worn(item, items):
    # An incomplete export can omit a property, but a different measured roll
    # on either card rules out a duplicate even when both names match.
    for old in items.values():
        if (
            gear._normal(old.get("name", "")) != gear._normal(item["name"])
            or old.get("kind") != item["kind"]
            or old.get("item_level") != item["item_level"]
            or old.get("base") != item["base"]
        ):
            continue
        a, b = old.get("stats", {}), item["stats"]
        if a == b or (
            (old.get("partial") or item.get("partial")) and not any(a[k] != b[k] for k in a.keys() & b.keys())
        ):
            return True
    return False
