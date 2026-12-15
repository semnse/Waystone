"""Only synthetic changes and in-memory decisions. No user data or interface."""

import json
import sys
import unittest
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from local_choice import MAX_HISTORY, MIN_PAIRS, learn, learn_auto, predict, sample


def pair(gain, cost: float = 3, *, start=50, context="sword2:1", reverse=False):
    def row(delta):
        if reverse:
            return start + delta, start, -delta
        return start, start + delta, delta

    changes = {"pdps": row(gain), "edps": row(0), "dps": row(gain), "life_on_kill": row(-cost)}
    return sample("Weapon1", changes, weapon_context=context)


def confirmed(n=MIN_PAIRS):
    history = []
    for i in range(n):
        history = learn_auto(history, pair(8 + i, 2 + i % 3))
    return history


class AutomaticHistory(unittest.TestCase):
    def test_identity_reverse_and_manual_override_survive_reopening(self):
        forward = pair(12)
        backward = pair(12, reverse=True)
        history = learn_auto([], forward)
        self.assertEqual(history, [forward | {"take": True, "auto": True}])
        history = json.loads(json.dumps(history))
        self.assertEqual(learn_auto(history, forward), history)
        for sample_row, vote in ((forward, True), (backward, False)):
            known = predict(history, sample_row)
            self.assertEqual((known["auto_count"], known["count"]), (1, 1))
            self.assertIs(known["automatic"], True)
            self.assertIs(known["vote"], vote)
            self.assertEqual(known["direction"], 0)
        reversed_history = learn_auto(history, backward)
        self.assertEqual(len(reversed_history), 1)
        self.assertIs(predict(reversed_history, forward)["vote"], False)
        manual = learn(history, forward, False)
        self.assertEqual(manual, [forward | {"take": False}])
        self.assertEqual(learn_auto(manual, forward), manual)
        self.assertEqual(learn_auto(manual, backward), manual)
        self.assertEqual(learn_auto(manual + history, {}), manual)
        self.assertFalse(predict(manual, forward)["automatic"])
        self.assertEqual(predict(manual, backward)["auto_count"], 0)
        self.assertEqual(learn(history, backward, None), [])
        self.assertTrue(history[0]["auto"])

    def test_reject_incomplete_or_impossible_sources_and_strip_unrelated_text(self):
        limited = pair(12, context="sword2:1:limited")
        current = pair(12)
        self.assertEqual(learn_auto([], limited), [])
        self.assertEqual(learn_auto([], {}), [])
        self.assertEqual(learn_auto([], current | {"family": []}), [])
        self.assertEqual(learn_auto([], current | {"take": False}), [])
        self.assertEqual(learn_auto([], current | {"auto": "yes"}), [])
        bad = [
            None,
            current | {"take": True, "auto": 1},
            current | {"take": True, "auto": "true"},
            current | {"take": True, "auto": None},
            current | {"take": False, "auto": True},
            current | {"take": True, "auto": True, "family": []},
            limited | {"take": True, "auto": True},
        ]
        self.assertEqual(predict(bad, current)["count"], 0)
        self.assertEqual(predict(bad, limited)["count"], 0)
        original = deepcopy(current)
        history = learn_auto(bad, current | {"tooltip": "Discard me"})
        current["x"]["pdps"] = 1
        self.assertEqual(history, [original | {"take": True, "auto": True}])
        another = learn_auto(history, pair(13))
        another[0]["x"]["pdps"] = 15
        self.assertEqual(history[0]["x"], original["x"])

    def test_bound_does_not_let_automatic_choices_displace_manual_ones(self):
        manual = [learn([], pair(i), False)[0] for i in range(1, MAX_HISTORY + 1)]
        latest = pair(900)
        self.assertEqual(learn_auto(manual, latest), manual)
        full = manual[:-2] + learn_auto([], pair(800)) + learn_auto([], pair(850))
        revised = learn_auto(full, latest)
        self.assertEqual(len(revised), MAX_HISTORY)
        self.assertEqual(revised[:-1], manual[:-2] + full[-1:])
        self.assertEqual(predict(revised, latest)["auto_count"], 2)


class AutomaticPrediction(unittest.TestCase):
    def test_confirmed_swaps_teach_both_directions_without_making_up_a_rejection(self):
        history = confirmed(12)
        initial = deepcopy(history)
        self.assertTrue(all(x["take"] and x["auto"] for x in history))
        candidate = pair(11.25)
        result = predict(history, candidate)
        self.assertEqual(result["direction"], 1, result)
        self.assertEqual((result["count"], result["auto_count"]), (12, 12))
        self.assertIsNone(result["vote"])
        self.assertFalse(result["automatic"])
        self.assertTrue(result["factors"])
        reverse = predict(history, pair(11.25, reverse=True))
        self.assertEqual(reverse["direction"], -1)
        self.assertEqual(reverse["factors"], [(k, -v) for k, v in result["factors"]])
        self.assertEqual(history, initial)
        self.assertEqual(predict(confirmed(MIN_PAIRS - 1), candidate)["direction"], 0)
        self.assertEqual(predict(confirmed(), candidate)["direction"], 1)
        for context in ("sword2:2", "bow:1", "sword2:1:limited"):
            other = predict(history, pair(11.25, context=context))
            self.assertEqual((other["direction"], other["auto_count"]), (0, 0))

    def test_no_forecast_from_simple_upgrades_or_one_sided_clicks(self):
        candidate = pair(11.25)
        upgrades = [learn_auto([], pair(8 + i, cost=0))[0] for i in range(12)]
        clicks = [learn([], pair(8 + i), True)[0] for i in range(12)]
        for source in (upgrades, clicks, upgrades + clicks, clicks + confirmed(2)):
            self.assertEqual(predict(source, candidate)["direction"], 0)
        self.assertEqual(predict(confirmed(), pair(11.25, cost=0))["direction"], 0)
        self.assertEqual(predict(upgrades, pair(11.25, cost=0))["direction"], 0)

    def test_different_costs_must_actually_be_comparable(self):
        candidate = pair(11.25)
        repeated = [learn_auto([], pair(11, start=35 + i))[0] for i in range(12)]
        contradictory = [learn_auto([], pair(8 + i, reverse=bool(i % 2)))[0] for i in range(12)]
        for source in (repeated, contradictory):
            self.assertEqual(predict(source, candidate)["direction"], 0)
        self.assertEqual(predict(confirmed(), pair(11.25, cost=200))["direction"], 0)
        self.assertEqual(predict(confirmed(), pair(1000))["direction"], 0)

    def test_one_sided_clicks_cannot_hide_conflicts_between_real_swaps(self):
        clicks = [learn([], pair(8 + i % 10, start=90 + i), True)[0] for i in range(35)]
        mixed = [learn_auto([], pair(8 + i, reverse=bool(i % 2)))[0] for i in range(6)]
        inverse = [learn_auto([], pair(8 + i, reverse=True))[0] for i in range(6)]
        for swaps in (mixed, inverse):
            result = predict(clicks + swaps, pair(11.25))
            self.assertEqual(result["auto_count"], 6)
            self.assertEqual(result["direction"], 0)

    def test_automatic_support_requires_three_different_similar_trades(self):
        upgrades = [learn_auto([], pair(8 + i, cost=0))[0] for i in range(8)]
        candidate = pair(11.25)
        short = predict(upgrades + confirmed(3), candidate)
        self.assertEqual((short["count"], short["usable"], short["direction"]), (11, 3, 0))
        self.assertIs(predict(upgrades, pair(8, cost=0))["vote"], True)
        others = [learn_auto([], pair(8, start=90 + i, cost=2))[0] for i in range(8)]
        self.assertEqual(predict(others + confirmed(2), candidate)["direction"], 0)
        self.assertEqual(predict(others + confirmed(3), candidate)["direction"], 1)

    def test_confirmations_do_not_imply_acceptance_of_larger_losses_or_smaller_gains(self):
        history = confirmed(12)
        for reverse in (False, True):
            at_limit = predict(history, pair(8, 4, start=100, reverse=reverse))
            self.assertEqual(at_limit["direction"], -1 if reverse else 1)
            for gain, cost in ((7.99, 3), (12, 4.01)):
                result = predict(history, pair(gain, cost, reverse=reverse))
                self.assertIsNone(result["vote"])
                self.assertIn("похожих заменах", result["reason"])
                self.assertEqual(result["direction"], 0)
