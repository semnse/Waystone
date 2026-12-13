"""Link a confirmed replacement to the last comparison. Never treat silence as rejection."""

from dataclasses import dataclass
from time import monotonic

import local_choice

MAX_AGE = 600


def identity(item):
    """Compare the actual roll, not the name or the parser's default slot."""
    if not item:
        return None
    needs = item.get("requirements")
    return (
        item.get("name"),
        item.get("base"),
        item.get("kind"),
        item.get("rarity"),
        item.get("item_level"),
        item.get("level"),
        bool(item.get("corrupted")),
        tuple(sorted(needs.items())) if isinstance(needs, dict) else (),
        tuple(sorted(item["stats"].items())),
    )


def complete(item):
    return bool(
        item
        and item.get("identified")
        and not item.get("partial")
        and item.get("unknown_count") == 0
        and not item.get("unmet")
    )


@dataclass(frozen=True)
class Viewed:
    scope: tuple
    slot: str
    item: tuple
    pair: dict
    expires: float

    @classmethod
    def capture(cls, scope, slot, item, result, *, expires=None):
        # A different ring may still be eligible when the first slot was unsafe.
        pair = result.get("sample") or {}
        if result.get("limited") or result.get("incomplete") or result.get("equip_error"):
            pair = {}
        roll = identity(item)
        assert roll is not None
        return cls(scope, slot, roll, pair, monotonic() + MAX_AGE if expires is None else expires)

    def matches(self, scope, slot, item):
        return (
            self.expires >= monotonic()
            and self.scope == scope
            and self.slot == slot
            and complete(item)
            and self.item == identity(item)
        )

    def change(self, scope, items, selected, key, history):
        if not self.pair or self.slot not in selected or self.slot not in items:
            return None
        if not self.matches(scope, self.slot, selected[self.slot]):
            return None
        if any(identity(old) == self.item for old in items.values()):
            return None  # A rearrangement or a re-save is not a new preference.
        if any(identity(items.get(k)) != identity(v) for k, v in selected.items() if k != self.slot):
            return None  # A kit with several changes cannot identify the deciding trade-off.
        updated = local_choice.learn_auto(history, self.pair)
        if not updated or updated == history:
            return None
        added = updated[-1]
        if not added.get("auto") or added["id"] != self.pair["id"]:
            return None
        return Learned(key, history, updated)


@dataclass(frozen=True)
class Learned:
    """A one-step undo scoped to the original guide. Never unwind later manual votes."""

    key: str
    before: list
    after: list

    def revert(self, current):
        if current == self.after:
            return self.before
        entry = self.after[-1]
        if entry not in current:
            return current
        kept = [row for row in current if row != entry]
        # A reversed automatic choice may have superseded a previous choice for the pair.
        previous = next(
            (row for row in self.before if isinstance(row, dict) and row.get("id") == entry["id"]), None
        )
        if previous and previous.get("auto"):
            kept.insert(0, previous)
        return kept
