"""In-memory weapon comparisons. No profiles, UI, game files or network."""

import json
import sys
import unittest
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gear
from local_choice import MIN_PAIRS, learn, predict, sample


def row(a, b):
    return a, b, round(b - a, 4)


def damage(physical, elemental, total, speed=(1.5, 1.5)):
    return {"pdps": row(*physical), "edps": row(*elemental), "dps": row(*total), "aps": row(*speed)}


def weapon(changes, context="sword2:1"):
    return sample("Weapon1", changes, weapon_context=context)


def physical(delta, context="sword2:1", start=45):
    pair = (start, start + delta)
    return weapon(damage(pair, (0, 0), pair), context)


def trained(context, count=MIN_PAIRS):
    history = []
    for i in range(count):
        delta = (5 + i) * (-1 if i % 2 else 1)
        history = learn(history, physical(delta, context), delta > 0)
    return history


class WeaponFeatures(unittest.TestCase):
    def test_equal_total_deltas_cannot_replay_an_incompatible_vote(self):
        pure = physical(30)
        mixed = weapon(damage((45, 30), (0, 45), (45, 75)))
        self.assertEqual(pure["x"], {"pdps": 30})
        self.assertEqual(mixed["x"], {"pdps": -15, "edps": 45})
        self.assertNotEqual(pure["id"], mixed["id"])
        saved = learn([], pure, True)
        self.assertIsNone(predict(saved, mixed)["vote"])
        self.assertEqual(predict(saved, mixed)["count"], 1)

    def test_unchanged_composition_is_part_of_identity_not_an_extra_feature(self):
        low = weapon(damage((40, 50), (10, 10), (50, 60)))
        high = weapon(damage((40, 50), (20, 20), (60, 70)))
        other_speed = weapon(damage((40, 50), (10, 10), (50, 60), (1, 2)))
        chaos = weapon(damage((40, 50), (10, 10), (60, 70)))
        for sample_row in (low, high, other_speed, chaos):
            self.assertEqual(sample_row["x"], {"pdps": 10})
        self.assertEqual(len({p["id"] for p in (low, high, other_speed, chaos)}), 4)

    def test_attack_rate_only_when_damage_is_known_and_unchanged(self):
        steady = weapon(damage((30, 30), (0, 0), (30, 30), (1, 2)))
        self.assertEqual(steady["x"], {"aps": 1})
        self.assertIs(predict(learn([], steady, True), steady)["vote"], True)
        self.assertEqual(weapon(damage((30, 40), (0, 0), (30, 40), (1, 2)))["x"], {"pdps": 10})
        self.assertEqual(weapon(damage((30, 20), (0, 10), (30, 30), (1, 2)))["x"], {"pdps": -10, "edps": 10})
        self.assertEqual(weapon(damage((30, 30), (0, 0), (30, 44), (1, 2)))["x"], {"dps": 14})
        self.assertEqual(weapon({"aps": row(1, 2)}), {})
        self.assertEqual(weapon({"aps": row(1, 2), "dps": (None, 30, None)}), {})

    def test_missing_component_does_not_become_zero_or_duplicate_total(self):
        incomplete = {"pdps": row(35, 42), "edps": (None, 15, None), "dps": row(45, 57)}
        self.assertEqual(weapon(incomplete)["x"], {"dps": 12})
        self.assertEqual(weapon(incomplete | {"dps": (None, 57, None)})["x"], {"pdps": 7})
        self.assertEqual(weapon({"pdps": (35, 42, 50), "edps": (0, None, 1)}), {})
        known = physical(7)
        unknown = weapon({"pdps": row(45, 52), "edps": (None, None, None)})
        self.assertEqual(known["x"], unknown["x"])
        self.assertNotEqual(known["id"], unknown["id"])

    def test_parsed_recovery_per_kill_has_separate_features(self):
        template = """Item Class: Two Hand Swords
Rarity: Rare
Example
Steel Greatsword
--------
Physical Damage: 20-40
Attacks per Second: 1.50
--------
Requires: Level 15
--------
Item Level: 40
--------
Gain {life} Life per enemy killed
Gain {mana} Mana per enemy killed"""
        old = gear.parse_item(template.format(life=4, mana=2))
        new = gear.parse_item(template.format(life=6, mana=1))
        pair = weapon(gear.changes(new, old))
        self.assertEqual(pair["x"], {"life_on_kill": 2, "mana_on_kill": -1})
        self.assertIs(predict(learn([], pair, True), pair)["vote"], True)

    def test_context_does_not_change_legacy_or_non_weapon_format(self):
        changes = damage((45, 30), (0, 45), (45, 75))
        legacy = sample("Weapon1", changes)
        self.assertEqual(legacy["x"], {"dps": 30})
        self.assertEqual(set(legacy), {"x", "family", "id"})
        self.assertEqual(sample("Weapon1", {"aps": row(1, 2)}), {})
        normal = {"life": row(4, 12)}
        self.assertEqual(sample("Ring1", normal), sample("Ring1", normal, weapon_context="sword2:3"))


class WeaponHistory(unittest.TestCase):
    def test_context_isolated_even_after_json_round_trip_and_in_reverse(self):
        direct = weapon(damage((45, 30), (0, 45), (45, 75), (1, 1.5)))
        reverse = weapon(damage((30, 45), (45, 0), (75, 45), (1.5, 1)))
        self.assertEqual(direct["id"], reverse["id"])
        votes = learn([], direct, True)
        votes = json.loads(json.dumps(votes))
        self.assertEqual(votes[0]["weapon_context"], "sword2:1")
        self.assertIs(predict(votes, reverse)["vote"], False)
        changed = learn(votes, reverse, True)
        self.assertEqual(len(changed), 1)
        self.assertIs(predict(changed, direct)["vote"], False)
        self.assertEqual(learn(changed, direct, None), [])

    def test_kind_set_hand_and_limited_votes_never_share_history(self):
        rows = [physical(10, context) for context in ("sword2:1", "sword2:2", "bow:1", "sword2:1:limited")]
        self.assertEqual(len({p["id"] for p in rows}), 4)
        history = []
        for i, p in enumerate(rows):
            history = learn(history, p, i % 2 == 0)
        for i, p in enumerate(rows):
            result = predict(history, p)
            self.assertEqual(result["count"], 1)
            self.assertIs(result["vote"], i % 2 == 0)
        pair = damage((40, 50), (0, 0), (40, 50))
        main = weapon(pair, "dagger:2")
        left = sample("Offhand1", pair, weapon_context="dagger:2")
        self.assertEqual(left["x"], {"pdps": 10})
        self.assertEqual(predict(learn([], main, True), left)["count"], 0)
        self.assertFalse(sample("Offhand1", pair, weapon_context="shield:2"))
        self.assertFalse(sample("Offhand1", pair, weapon_context="sword2:2"))
        self.assertFalse(weapon(pair, "unknown:2"))
        self.assertEqual(len(learn(history, rows[0], None)), 3)

    def test_old_and_malformed_rows_cannot_count_or_replay_in_new_context(self):
        candidate = physical(10)
        old = sample("Weapon1", damage((45, 55), (0, 0), (45, 55)))
        self.assertNotEqual(candidate["id"], old["id"])
        stale = learn([], old, True)[0]
        legacy_copy = {**candidate, "take": True}
        del legacy_copy["weapon_context"]
        invalid = [
            candidate | {"weapon_context": bad, "take": True}
            for bad in ("bad", "sword2:7", "sword2:1:other", [], None)
        ]
        invalid.extend(
            [
                candidate | {"take": True, "x": {"pdps": 5, "dps": 5}},
                candidate | {"take": True, "x": {"aps": 1, "edps": 5}},
            ]
        )
        history = [stale, stale, legacy_copy, *invalid]
        before = deepcopy(history)
        self.assertEqual(predict(history, candidate)["count"], 0)
        self.assertIsNone(predict(history, candidate)["vote"])
        compact = learn(history, candidate, False)
        self.assertEqual(predict(compact, candidate)["count"], 1)
        self.assertIs(predict(compact, candidate)["vote"], False)
        self.assertEqual(history, before)
        self.assertEqual(weapon({"life": row(1, 3)}, "sword2:1:arbitrary"), {})

    def test_known_vote_but_no_prediction_from_limited_comparisons(self):
        context = "sword2:1:limited"
        history = trained(context)
        known = predict(history, physical(5, context))
        self.assertIs(known["vote"], True)
        fresh = predict(history, physical(10.5, context))
        self.assertEqual((fresh["count"], fresh["direction"], fresh["factors"]), (MIN_PAIRS, 0, []))
        self.assertIsNone(fresh["vote"])
        self.assertEqual(predict(history, physical(10.5))["count"], 0)

    def test_only_enough_similar_in_context_votes_can_predict(self):
        self.assertEqual(MIN_PAIRS, 10)
        context = "sword2:1"
        other = trained("bow:1") + trained("sword2:2") + trained("sword2:1:limited")
        candidate = physical(6.75)
        few = predict(other + trained(context, MIN_PAIRS - 1), candidate)
        self.assertEqual((few["count"], few["direction"]), (MIN_PAIRS - 1, 0))
        enough = trained(context)
        result = predict(other + enough, candidate)
        self.assertEqual((result["count"], result["direction"]), (MIN_PAIRS, 1))
        self.assertIsNone(result["vote"])
        self.assertEqual(result["factors"][0], ("pdps", 1))
        mixed = weapon(damage((45, 30), (0, 21.75), (45, 51.75)))
        self.assertEqual(predict(enough, mixed)["direction"], 0)
        self.assertEqual(predict(enough, physical(6.75, "bow:1"))["direction"], 0)
        self.assertEqual(predict(enough, physical(6.75, "sword2:2"))["direction"], 0)
        self.assertEqual(predict([r | {"take": True} for r in enough], candidate)["direction"], 0)


if __name__ == "__main__":
    unittest.main()
