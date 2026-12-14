"""Select comparison and confirmation slots without changing the player's equipment."""

import unicodedata

import journey as j


def confirmation(
    item: dict,
    compared: dict | None,
    selected: str,
    second: bool,
    *,
    baseline=False,
    explicit=False,
    items=None,
) -> str:
    """Honour a deliberate slot choice. Standalone ring copies fill the vacant hand."""
    options = j.slots_for(item)
    if second and len(options) > 1:
        return options[1]
    if options[0] == "Ring1":
        # An active comparison can also refresh the worn ring. Only standalone
        # copies fill a free slot. The previous receipt alone is not a selection.
        if compared is not None and selected in options:
            reviewed_pair = compared == item and items and all(k in items for k in ("Ring1", "Ring2"))
            return selected if explicit or reviewed_pair else "Ring1"
        return "Ring2" if items and "Ring1" in items and "Ring2" not in items else "Ring1"
    if selected in options and (compared == item or baseline):
        return selected
    return options[0]


def _base(item: dict) -> str:
    text = unicodedata.normalize("NFKC", item.get("base") or "")
    return " ".join(text.casefold().replace("ё", "е").replace("’", "'").split())


def _charm(item: dict, items: dict, worn: list[str]) -> str:
    base = _base(item)
    if base:
        bases = {slot: _base(items[slot]) for slot in worn}
        for slot, old in bases.items():
            if old == base:
                return slot
        # A magic tooltip may show the base between its prefix and suffix.
        # Require the entire shorter name, never just the word "Charm".
        for slot, old in bases.items():
            short, long = sorted((base, old), key=len)
            if " " in short and f" {short} " in f" {long} ":
                return slot
        # Both English names can have affixes, e.g. "... Ruby Charm of ...".
        # Keep the distinguishing word, not a substring like "iron" in "darkiron".
        stem, marker, _ = f"{base} ".partition(" charm ")
        if stem and marker:
            phrase = f" {stem.split()[-1]} charm "
            for slot, old in bases.items():
                if phrase in f" {old} ":
                    return slot
    return worn[0]


def choose(item: dict, items: dict, sheet: dict, second: bool = False) -> str:
    """Select an allowed comparison slot using the actual saved slot keys.

    An item's own slot describes its class. For example a saved Ring2 still
    has slot=Ring1, and a dagger in the left hand still has slot=Weapon1.
    """
    options = j.slots_for(item)
    if not options:
        raise ValueError("Не знаю этот тип предмета. Сравни экипировку, например меч, кольцо или сапоги.")
    default = options[0]
    if len(options) == 1:
        return default
    if default.startswith("Ring"):
        if second:
            return "Ring2"
        return next((slot for slot in options if items.get(slot)), default)

    kind = item.get("kind")
    same = [
        slot for slot in options if kind and kind != "unknown" and items.get(slot, {}).get("kind") == kind
    ]
    if default.startswith("Flask"):
        if same:
            return same[0]
        # If both are the other kind, gear.compare reports "Разные флаконы".
        return next((slot for slot in options if slot not in items), default)
    if default.startswith("Charm"):
        return _charm(item, items, same) if same else default

    # The option order depends on the kind. For daggers and bucklers slot II
    # is first, so the second list element does not mean weapon set II.
    active = sheet.get("weapon_set")
    if type(active) is not int or active not in (1, 2, 3):
        active = int(default[-1])
    preferred = "2" if second else str(active)
    exact = next((slot for slot in same if slot.endswith(preferred)), None)
    if exact:
        return exact
    if same and not second:
        return same[0]
    # No compatible saved item. Stay in the requested set and natural hand,
    # leaving the mismatch or empty-slot explanation to the comparison UI.
    return next(slot for slot in options if slot.endswith(preferred))
