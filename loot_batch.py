"""Local, per-session loot decisions. No access to the clipboard, profile or network."""

import itertools
import re
from dataclasses import dataclass
from decimal import Decimal
from time import monotonic

import affix_language
import gear
import loot

MAX_ITEMS = 64
MAX_TEXT = 512_000
START = re.compile(r"(?im)^[ \t\ufeff]*(?:item class|класс предмета|класс предметов):")
CURRENCIES = ("Exalted Orb", "Chaos Orb", "Divine Orb")


@dataclass(frozen=True)
class Affixes:
    prefixes: int
    suffixes: int
    top: int
    free: str
    strong: str


def affixes(item):
    """An advanced copy may describe a hybrid modifier on several lines."""
    if item["rarity"] not in ("rare", "magic") or not item["identified"]:
        return None
    blocks = {}
    lines = item.get("mod_lines", [])
    hints = item.get("mod_hints", [])
    if len(lines) != len(hints):
        return None
    for line, hint in zip(lines, hints):
        kind = hint.get("affix_side", hint.get("kind"))
        if line.lower().startswith(("grants skill", "дарует умение")):
            continue
        if kind in ("implicit", "rune", "enchant"):
            continue
        if kind not in ("prefix", "suffix") or not hint.get("block"):
            return None
        blocks.setdefault(hint["block"], (kind, hint.get("tier", 0), line))
    if not blocks:
        return None
    cap = 3 if item["rarity"] == "rare" else 1
    p = sum(k == "prefix" for k, _, _ in blocks.values())
    s = len(blocks) - p
    if max(p, s) > cap:
        return None
    free = " · ".join(
        t for t in (f"преф. {cap - p}" if p < cap else "", f"суф. {cap - s}" if s < cap else "") if t
    )
    # These are counts of visible affixes, never a guarantee of a craft.
    free = "Свободно  " + free if free else "Нет места под новое свойство"
    if (
        item.get("incomplete_mods")
        or item.get("corrupted")
        or item.get("mirrored")
        or item["kind"] == "jewel"
    ):
        free = "Проверь ограничения на крафт"
    tiers = sorted((tier, line) for _, tier, line in blocks.values() if tier in (1, 2))
    strong = f"T{tiers[0][0]} · {tiers[0][1]}" if tiers else ""
    return Affixes(p, s, len(tiers), free, strong)


def weapon_text(item):
    stats = item["stats"]
    if not stats.get("dps"):
        return ""
    return f"{stats.get('pdps', 0):g} физ. DPS  ·  {stats['dps']:g} всего"


def selling_point(item):
    st = item["stats"]
    res = sum(st.get(k, 0) for k in ("fire", "cold", "lightning"))
    if (value := st.get("elemental_armour", 0)) >= 30:
        return f"{value:g}% брони против стихийного урона"
    if item["kind"] == "boots" and st.get("move_speed", 0) >= 25:
        return f"Скорость +{st['move_speed']:g}%  ·  сопротивления стихиям +{res:g}%"
    if st.get("flat_phys", 0) >= 12 and not item["slot"].startswith("Weapon"):
        return f"Физический урон к атакам  ·  в среднем +{st['flat_phys']:g}"
    if st.get("life", 0) >= 80 and res >= 20:
        return f"Здоровье +{st['life']:g}  ·  сопротивления стихиям +{res:g}%"
    if st.get("mana", 0) >= 140 and (res >= 20 or st.get("cast_speed", 0) >= 8):
        return f"Мана +{st['mana']:g}  ·  сопротивления стихиям +{res:g}%"
    if st.get("rarity_pct", 0) >= 12 and res >= 35:
        return f"Редкость +{st['rarity_pct']:g}%  ·  сопротивления стихиям +{res:g}%"
    if st.get("attack_mana_leech", 0) >= 5 and st.get("life", 0) >= 65 and res >= 25:
        return f"Похищение маны {st['attack_mana_leech']:g}%  ·  здоровье +{st['life']:g}"
    if st.get("life", 0) >= 150 or st.get("es", 0) >= 220:
        return f"Здоровье +{st.get('life', 0):g}  ·  энерг. щит {st.get('es', 0):g}"
    if st.get("chaos", 0) >= 10 and res >= 30:
        return f"Хаос +{st['chaos']:g}%  ·  стихии +{res:g}%"
    if res >= 50:
        return f"Сопротивления стихиям +{res:g}% в сумме"
    if st.get("chaos", 0) >= 15:
        return f"Сопротивление хаосу +{st['chaos']:g}%"
    if st.get("dps", 0) >= 350:
        return weapon_text(item)
    for key, title in (
        ("melee", "к уровню ближнего боя"),
        ("spell_skills", "к уровню чар"),
        ("skills", "к уровню умений"),
    ):
        if st.get(key, 0) > 0:
            return f"+{st[key]:g} {title}"
    return ""


def _low_return(item, a):
    """Optional high-tier filter: only ordinary, fully understood attack weapons.

    High accessory rolls, special mods, open physical bases and secondary
    use cases (casters, +skills, minions, etc.) stay in review.
    """
    st = item["stats"]
    gaps = gear.card_gaps(item)
    # A known local piercing implicit is not a hidden damage multiplier.
    if gaps == ["unread"] and item["kind"] == "crossbow":
        rest = [x for x in item.get("mod_lines", []) if x != "Bolts Pierce 1 additional target"]
        remaining = []
        gear._modifiers(st.copy(), rest, "Weapon1", gaps=remaining)
        if not remaining and len(rest) + 1 == len(item["mod_lines"]):
            gaps = []
    if (
        not a
        or item["rarity"] != "rare"
        or item["item_level"] < 70
        or item["item_level"] >= 82
        or item["kind"]
        not in ("crossbow", "bow", "sword2", "sword1", "mace2", "mace1", "axe1", "axe2", "spear", "dagger")
        or not 0 < st.get("dps", 0) < 270
        or st.get("pdps", 0) >= 250
        or a.prefixes < 2
        or a.prefixes + a.suffixes < 4
        or gaps
        or item.get("incomplete_mods")
        or st.get("attack_speed", 0) >= 15
        or st.get("crit_bonus_flat", 0) >= 25
        or any(
            k.endswith("skills") or k in ("spirit", "rarity_pct", "melee", "spell_pct", "cast_speed")
            for k in st
        )
        or any(
            h.get("tier") == 1
            or h.get("fractured")
            or h.get("desecrated")
            or h.get("kind") in ("rune", "enchant")
            for h in item.get("mod_hints", [])
        )
    ):
        return None
    if a.prefixes < 3 and st.get("crit", 0) >= 10 and a.top:
        return loot.Plan(
            "craft", "Оцени до крафта", "Критический шанс от 10%. Цель — физический урон в свободный префикс"
        )
    why = f"{st['dps']:g} DPS · низкий урон для T15. Рынок не проверен"
    if a.prefixes == 3:
        why = f"{st['dps']:g} DPS · все префиксы заняты. Рынок не проверен"
    if item.get("sockets") or item.get("quality"):
        return loot.Plan("salvage", "К разбору", why)
    return loot.Plan("vendor", "К торговцу", why)


def assess(item, items, strict=False):
    """Screen the batch, without claiming an upgrade or a market price."""
    plan = loot.Plan
    if not item["identified"]:
        return plan("inspect", "Опознай", "До опознания свойства неизвестны")
    if item["kind"] == "unknown":
        return plan("inspect", "Проверь тип", "Этот класс пока не поддерживается")
    if loot.matches_worn(item, items):
        return plan("worn", "Оставь на герое", "Совпадает с сохранённой вещью")
    if item["rarity"] == "unique" or item.get("mirrored") or item.get("corrupted"):
        return plan("market", "Отложи для оценки", "Сравни такую же версию вещи, валюту пока не трать")
    a = affixes(item)
    st = item["stats"]
    if strict and not possible_worn(item, items) and (low := _low_return(item, a)):
        return low
    if item["kind"] == "boots" and a and a.prefixes == 3 and not st.get("move_speed"):
        return plan(
            "hold", "Не крафти скорость", "Три префикса заняты. Обычным добавлением скорость не получить"
        )
    if item["rarity"] == "normal":
        return plan(
            "hold", "Проверь основу", f"Уровень {item['item_level']}  ·  сначала выбери желаемое свойство"
        )
    if point := selling_point(item):
        if a and "Свободно" in a.free and a.top:
            return plan("craft", "Оцени до крафта", point)
        return plan("market", "Сравни цены", point)
    if a and a.prefixes == 3 and a.suffixes == 3:
        return plan("hold", "Останови крафт", "Все шесть свойств заняты. Сначала сравни с надетым")
    if a and a.top:
        if a.top >= 2 and a.prefixes >= 1 and item["kind"] in ("ring", "amulet", "belt", "jewel"):
            return plan("market", "Проверь сочетание", f"Свойств T1–T2 — {a.top}. " + a.strong)
        if strict and 0 < st.get("dps", 0) < 270 and item["slot"] == "Weapon1":
            return plan(
                "hold",
                "Не улучшай вслепую",
                f"{st['dps']:g} DPS. Высокий тир сам по себе не оправдывает крафт",
            )
        if a.top == 1 and not gear.card_gaps(item):
            return plan("hold", "Не трать валюту", "Один высокий тир  ·  " + a.strong)
        return plan("hold", "Отложи до сверки", a.strong)
    if item.get("incomplete_mods") or gear.card_gaps(item) or not a:
        return plan("inspect", "Проверь свойства", "Нет полной оценки. Сохрани до сверки")
    return plan("hold", "Не трать валюту", "Сильной комбинации в распознанных свойствах не видно")


@dataclass(frozen=True)
class Offer:
    start: Decimal
    lower: Decimal
    currency: str
    count: int
    at: float
    league: str
    automatic: bool = False

    def evidence(self):
        if self.automatic:
            later = f"через сутки → {self.lower:f}" if self.lower < self.start else "повтори через сутки"
            return f"Exiled Exchange 2 · близких цен {self.count} · {later}"
        return f"Объявлений в выборке — {self.count}. Без крафта"

    def line(self):
        first = f"Выставь за {self.start:f} {self.currency}"
        if self.automatic:
            return first
        if self.lower == self.start:
            return first + "  ·  через сутки проверь рынок"
        return first + f"  ·  через сутки без продажи → {self.lower:f}"


def price_sample(text, currency, league, now=None):
    """Only selected, comparable asking prices. Never convert currencies or extrapolate a sale."""
    if currency not in CURRENCIES or len(text) > 160_000 or not text.strip():
        raise ValueError("Нужны цены аналогов в одной валюте.")
    normalized = text.replace("\xa0", " ").replace("\u202f", " ").strip()
    if re.fullmatch(r"[\d.,\s;]+", normalized):
        fields = re.split(r"[\s;]+", normalized)
    else:
        if any(
            line.strip().startswith("PoE2 - ") and line.strip() != "PoE2 - " + league
            for line in normalized.splitlines()
        ):
            raise ValueError("В выдаче другая лига.")
        # Never extract unrelated stats, stack sizes, account IDs or fees.
        fields = re.findall(
            r"(?im)^[ \t]*(\d+(?:[.,]\d+)?)\s*[×x]\s*" + re.escape(currency) + r"s?[ \t]*$", normalized
        )
    if not 2 <= len(fields) <= 100 or not all(re.fullmatch(r"\d{1,6}(?:[.,]\d{1,2})?", v) for v in fields):
        raise ValueError("Укажи 2–100 цен через пробел или вставь выдачу с ценами в выбранной валюте.")
    values = sorted(Decimal(v.replace(",", ".")) for v in fields)
    if not values[0]:
        raise ValueError("Цена должна быть больше нуля.")
    # Use the first neighbouring pair within a factor of two, skipping isolated outliers.
    for low, high in itertools.pairwise(values):
        if high <= 2 * low:
            return Offer(high, low, currency, len(values), monotonic() if now is None else now, league)
    raise ValueError("Цены слишком разные. Выбери более близкие аналоги.")


@dataclass
class Entry:
    number: int
    text: str
    item: dict | None
    error: str = ""
    offer: Offer | None = None
    change: str = ""

    def quote(self, league, now=None):
        offer = self.offer
        if (
            offer
            and offer.league == league
            and 0 <= (monotonic() if now is None else now) - offer.at < (300 if offer.automatic else 3600)
        ):
            return offer
        return None

    def plan(self, items, league, strict=False):
        if not self.item:
            return loot.Plan("invalid", "Повтори копирование", self.error)
        plan = assess(self.item, items, strict)
        offer = self.quote(league)
        if (
            offer
            and plan.kind != "worn"
            and self.item["identified"]
            and self.item["kind"] != "unknown"
            and not possible_worn(self.item, items)
        ):
            return loot.Plan("sell", offer.line(), offer.evidence())
        if possible_worn(self.item, items) and plan.kind != "worn":
            return loot.Plan("worn", "Сверь с надетым", "Совпали название и основа сохранённой вещи")
        return plan


def possible_worn(item, items):
    return any(item["name"] == old.get("name") and item["base"] == old.get("base") for old in items.values())


def split_cards(text):
    if not isinstance(text, str) or len(text) > MAX_TEXT:
        raise ValueError("Слишком много текста. Раздели находки на несколько партий.")
    text = text.strip().replace("\r\n", "\n").replace("\r", "\n")
    starts = [m.start() for m in START.finditer(text)]
    if not starts or starts[0] != 0:
        raise ValueError("Скопируй одну или несколько карточек из игры.")
    if len(starts) > MAX_ITEMS:
        raise ValueError(f"За один раз можно разобрать до {MAX_ITEMS} карточек.")
    starts.append(len(text))
    return [text[i:j].strip() for i, j in itertools.pairwise(starts)]


def read_entry(text, number):
    try:
        item = gear.parse_item(text, include_mod_lines=True)
    except ValueError as exc:
        return Entry(number, "", None, str(exc))
    # Retain the card only in this session. Omit player notes from the clipboard export.
    lines = []
    for row in text.splitlines():
        if affix_language.STOP.match(row.strip()):
            break
        lines.append(row)
    return Entry(number, "\n".join(lines), item)


def upgrade(old, text):
    """An explicit after-craft copy, never an inferred merge by slot."""
    chunks = split_cards(text)
    if len(chunks) != 1 or not old.item:
        raise ValueError("Для обновления скопируй одну вещь.")
    new = read_entry(chunks[0], old.number)
    a, b = old.item, new.item
    if (
        not b
        or any(a[k] != b[k] for k in ("kind", "base", "item_level"))
        or (a["rarity"] in ("rare", "unique") and (a["name"], a["rarity"]) != (b["name"], b["rarity"]))
    ):
        raise ValueError("Не совпадают вещь, основа или уровень предмета. Добавь отдельной строкой.")
    if new.text == old.text:
        raise ValueError("Скопирована та же карточка. Старая оценка сохранена.")
    added = list(b.get("mod_lines", []))
    for line in a.get("mod_lines", []):
        if line in added:
            added.remove(line)
    delta = []
    for k, key in (("pdps", "физ. DPS"), ("life", "здоровье"), ("mana", "мана"), ("move_speed", "скорость")):
        x = a["stats"].get(k, 0)
        y = b["stats"].get(k, 0)
        if x != y and k in b["stats"]:
            delta.append(f"{key} {x:g} → {y:g}")
    new.change = "  ·  ".join((delta + added)[:3]) or "Карточка обновлена"
    return new


class Batch:
    def __init__(self):
        self.rows: list[Entry] = []
        self.undo: list[Entry] | None = None

    def append(self, text):
        chunks = split_cards(text)
        count = len(self.rows)
        if count + len(chunks) > MAX_ITEMS:
            raise ValueError(f"В партии максимум {MAX_ITEMS} карточки. Начни новую партию.")
        group = [read_entry(c, count + i) for i, c in enumerate(chunks, 1)]
        self.undo = self.rows.copy()
        self.rows.extend(group)
        return group

    def replace(self, row, text):
        updated = upgrade(row, text)
        if not 1 <= row.number <= len(self.rows) or self.rows[row.number - 1] is not row:
            raise ValueError("Партия изменилась.")
        self.undo = self.rows.copy()
        self.rows[row.number - 1] = updated
        return updated

    def clear(self):
        if self.rows:
            self.undo, self.rows = self.rows, []

    def revert(self):
        if self.undo is not None:
            self.rows, self.undo = self.undo, None
