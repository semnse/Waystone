"""Вымышленные пары. Ни профиля, ни карточек игрока, ни интерфейса."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gear
from local_choice import MAX_HISTORY, MIN_PAIRS, learn, predict, sample, supported_keys


def pair(slot="Ring1", start=100, **changes):
    return sample(slot, {key: (start, start + d, d) for key, d in changes.items()})


def trained(slot="Ring1", invert=False):
    # Игрок предпочитает здоровье. Направление потери маны чередуется независимо.
    history = []
    for n in range(1, 13):
        life = (7 + n) * (-1 if n % 2 else 1)
        mana = n if n % 4 < 2 else -n
        history = learn(history, pair(slot, life=life, mana=mana), (life > 0) != invert)
    return history


class Features(unittest.TestCase):
    def test_only_measured_deltas_and_clipped_effects(self):
        changes = {
            "fire": (10, 40, 30),
            "cold": (0, 15, 15),
            "life": (50, 54, 4),
            "life_pct": (2, 1, -1),
            "spirit": (None, 8, 8),
            "mana": (4, 5, -1),
            "name": "Текст вымышленной вещи",
            "unknown": (0, 9, 9),
        }
        item = sample("Ring1", changes, {"fire": 2, "cold": 0, "chaos": 7, "spirit": 8})
        self.assertEqual(item["x"], {"fire": 2, "life": 4, "life_pct": -1})
        self.assertEqual(set(item), {"family", "id", "x"})
        self.assertNotIn("Текст", json.dumps(item, ensure_ascii=False))
        self.assertEqual(item, json.loads(json.dumps(item, allow_nan=False)))

    def test_weapon_damage_is_not_counted_repeatedly(self):
        item = pair("Weapon1", dps=15, pdps=12, edps=3, aps=0.1, flat_phys=3, crit=1)
        self.assertEqual(item["x"], {"dps": 15, "crit": 1})
        self.assertEqual(pair("Weapon1", pdps=8, edps=-8, aps=1)["x"], {"pdps": 8, "edps": -8})
        self.assertEqual(pair("Ring1", attack_speed=4, flat_phys=6)["x"], {"attack_speed": 4, "flat_phys": 6})
        self.assertEqual(pair("Weapon1", aps=2), {})

    def test_global_modifiers_survive_but_local_modifiers_are_in_the_header(self):
        stats = {"armour": 8, "regen": 0.0055}
        self.assertTrue(gear._modifier(stats, "15% increased armour", "Boots1"))
        self.assertTrue(gear._modifier(stats, "4% increased global armour", "Boots1"))
        complete = {"identified": True, "partial": False, "unknown_count": 0}
        changes = gear.changes(complete | {"stats": stats}, complete | {"stats": {"armour": 3}})
        self.assertEqual(sample("Boots1", changes)["x"], {"armour": 5, "armour_pct": 4, "regen": 0.0055})
        legacy = gear.changes({"stats": stats}, {"stats": {"armour": 3}})
        self.assertEqual(legacy["armour_pct"], (None, 4, None))
        self.assertEqual(legacy["regen"], (None, 0.0055, None))

    def test_capped_resistance_has_a_single_effect(self):
        changes = {"fire": (10, 20, 10), "max_fire": (0, 2, 2)}
        self.assertEqual(sample("Ring1", changes, {"fire": 2})["x"], {"fire": 2})
        self.assertEqual(sample("Ring1", changes, {"fire": 0}), {})
        only_limit = {"max_fire": (0, 2, 2)}
        self.assertEqual(sample("Ring1", only_limit, {"fire": 1})["x"], {"max_fire": 1})
        self.assertEqual(sample("Ring1", only_limit, {"fire": 0}), {})

    def test_spell_minion_and_regeneration_fields_are_independent(self):
        values = {
            "cast_speed": 2,
            "spell_pct": 5,
            "spell_more": -3,
            "spell_skills": 1,
            "minion_pct": 10,
            "mana_regen_pct": -2,
        }
        for slot in ("Weapon1", "Amulet1"):
            self.assertLessEqual(values.keys(), supported_keys(slot))
            self.assertLessEqual(supported_keys(slot), gear._LABEL.keys())
            self.assertEqual(pair(slot, **values)["x"], values)
        for slot in ("Unknown", "Flask1", "Charm1", "Выдуманный слот"):
            self.assertEqual(pair(slot, life=10), {})

    def test_invalid_numbers_are_ignored(self):
        for invalid in (True, None, "3", float("nan"), float("inf"), 10**500):
            self.assertEqual(sample("Ring1", {"life": (0, invalid, invalid)}), {})
            untrusted: dict = {"life": invalid}
            self.assertEqual(sample("Ring1", {"life": (0, 1, 1)}, untrusted), {})
        self.assertEqual(sample("Ring1", {"life": (10, 10, 0), "mana": (2,)}), {})
        self.assertEqual(sample("Ring1", {"life": (1, 2, 1)}, {"life": 0.00001}), {})
        self.assertEqual(sample("Ring1", json.loads("null")), {})


class Ballots(unittest.TestCase):
    def test_change_and_remove_exact_pair_without_mutation(self):
        a, b = pair(life=2), pair(start=102, life=2)
        old = learn(learn([], a, True), b, False)
        self.assertEqual(len(old), 2)
        self.assertEqual(len(learn(old, a, True)), 2)
        changed = learn(old, a, False)
        self.assertIs(predict(changed, a)["vote"], False)
        self.assertIs(predict(old, a)["vote"], True)
        self.assertEqual(learn(changed, a, None), learn([], b, False))
        self.assertEqual(learn([], a, None), [])

    def test_swap_is_the_same_pair_and_the_opposite_vote(self):
        a = sample("Ring1", {"life": (10, 24, 14), "fire": (7, 3, -4)})
        b = sample("Ring1", {"fire": (3, 7, 4), "life": (24, 10, -14)})
        self.assertEqual(a["id"], b["id"])
        history = learn([], a, True)
        result = predict(history, b)
        self.assertIs(result["vote"], False)
        self.assertEqual(result["direction"], 0)
        self.assertEqual(result["count"], 1)
        history = learn(history, b, True)
        self.assertIs(predict(history, a)["vote"], False)
        self.assertEqual(learn(history, a, None), [])

    def test_invalid_history_does_not_leak_text_or_create_votes(self):
        a = pair(life=4)
        row = learn([], a, True)[0]
        bad = [
            None,
            "текст",
            [],
            {},
            row | {"take": 1},
            row | {"id": "кто-то"},
            row | {"x": {"life": float("nan")}},
            row | {"x": {"name": 1}},
            row | {"family": []},
            row | {"x": {"life": False}},
            row | {"x": {"dps": 3, "edps": 2}, "family": "Weapon1"},
        ]
        self.assertEqual(predict(bad, a)["count"], 0)
        self.assertEqual(predict(json.loads("{}"), a)["count"], 0)
        self.assertEqual(learn(bad + [row, row | {"notes": "лишнее"}], {}, None), [row])
        self.assertEqual(predict(bad, {})["direction"], 0)
        self.assertIsNone(predict([row | {"x": {"life": 2}}], a)["vote"])

    def test_history_limit_and_slot_isolation(self):
        history = [learn([], pair(life=i), True)[0] for i in range(1, MAX_HISTORY + 2)]
        last = pair("Boots1", life=30)
        capped = learn(history, last, False)
        self.assertEqual(len(capped), MAX_HISTORY)
        self.assertEqual(capped[0]["id"], pair(life=3)["id"])
        self.assertEqual(predict(capped, last)["count"], 1)
        self.assertEqual(predict(capped, pair("Gloves1", life=30))["count"], 0)
        self.assertEqual(predict(capped, pair(life=30))["count"], MAX_HISTORY - 1)

    def test_returned_ballots_do_not_share_writable_state(self):
        original = pair(life=12)
        history = learn([], original, True)
        original["x"]["life"] = 15
        revised = learn(history, pair(life=8), False)
        revised[0]["x"]["life"] = 22
        self.assertEqual(history[0]["x"], {"life": 12})


class Ranking(unittest.TestCase):
    def test_third_distinct_neighbour_must_reach_similarity_075_in_both_orders(self):
        history = []
        for i, size in enumerate([10] * 8 + [11, 12]):
            change = size if i % 2 else -size
            history = learn(history, pair(start=60 + i, life=change), change > 0)
        # With median 10, similarity to the third shape (+12) is 0.74924 and 0.75039.
        for sign in (1, -1):
            below = predict(history, pair(life=sign * 3.26))
            self.assertEqual(below["direction"], 0)
            self.assertIn("мало похожих", below["reason"])
            self.assertEqual(predict(history, pair(life=sign * 3.27))["direction"], sign)

    def test_cold_start_and_one_sided_votes(self):
        candidate = pair(life=13, mana=-7)
        for history in ([], trained()[: MIN_PAIRS - 1], [r | {"take": True} for r in trained()]):
            result = predict(history + trained("Boots1"), candidate)
            self.assertEqual(result["count"], len(history))
            self.assertIn(str(len(history)), result["status"])
            self.assertEqual((result["direction"], result["factors"], result["vote"]), (0, [], None))
        self.assertEqual(predict(trained() * 2, candidate)["count"], 12)

    def test_disagreement_unknown_features_and_distant_examples(self):
        history = [learn([], pair(life=n), n % 2 == 0)[0] for n in range(5, 17)]
        self.assertIn("по-разному", predict(history, pair(life=10.5))["status"])
        self.assertEqual(predict(history, pair(life=10.5, mana=7))["direction"], 0)
        self.assertEqual(predict(trained(), pair(life=0.1, mana=-0.1))["direction"], 0)
        self.assertEqual(predict(trained(), pair(life=1000, mana=-5))["direction"], 0)
        same = [learn([], pair(start=n, life=5), n > 1)[0] for n in range(12)]
        self.assertEqual(predict(same, pair(life=6))["direction"], 0)

    def test_unseen_pairs_and_inverted_preferences(self):
        for invert in (False, True):
            history = json.loads(json.dumps(trained(invert=invert)))
            before = json.dumps(history)
            for life, mana in ((11, 6), (14, -5), (-12, 6), (-15, -8)):
                candidate = pair(start=55, life=life, mana=mana)
                result = predict(history, candidate)
                self.assertIsNone(result["vote"])
                expected = 1 if (life > 0) != invert else -1
                self.assertEqual(result["direction"], expected, result)
                self.assertEqual(result["factors"][0], ("life", expected))
                self.assertNotIn("%", result["status"])
                self.assertTrue(all(k in gear._LABEL and s in (-1, 1) for k, s in result["factors"]))
                reversed_pair = pair(start=120, life=-life, mana=-mana)
                opposite = predict(history, reversed_pair)
                self.assertEqual(opposite["direction"], -expected)
                self.assertEqual(opposite["factors"], [(k, -s) for k, s in result["factors"]])
            self.assertEqual(json.dumps(history), before)

    def test_similar_votes_are_insufficient_when_the_overall_signal_is_weak(self):
        nearest = [learn([], pair(life=i), True)[0] for i in (5, 6, 7)]
        mixed = [learn([], pair(life=i, mana=10), False)[0] for i in range(1, 8)]
        result = predict(nearest + mixed, pair(life=6.5))
        self.assertEqual(result["direction"], 0)
        self.assertIn("Нет явного предпочтения", result["status"])

    def test_saved_vote_is_not_presented_as_a_prediction(self):
        history = trained()
        known = pair(life=9, mana=-2)
        result = predict(history, known)
        self.assertIs(result["vote"], True)
        self.assertEqual((result["direction"], result["factors"]), (0, []))
        self.assertIn("Твой выбор", result["status"])


if __name__ == "__main__":
    unittest.main()
