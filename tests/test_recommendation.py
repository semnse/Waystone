"""Prove the user-facing answer, the votes and the window lifecycle on generated data only."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QSystemTrayIcon
from test_swap import COAT
from test_tray_control import FakeApp, FakeTray

from rehearsal import BLADE, ring
from session import Session
from tray_control import TrayControl
from visual_check import fixture, hidden, icon, settle


def sword(low=47, high=86, speed="1.39", life=9, mana=5):
    return (
        BLADE.replace("28-52", f"{low}-{high}")
        .replace("1.40", speed)
        .replace(
            "Attacks per Second:",
            "Elemental Damage: 3-6, 10-21\nCritical Hit Chance: 5%\nAttacks per Second:",
        )
        .replace(
            "+18% to Cold Resistance", f"Gain {life} Life per enemy killed\nGain {mana} Mana per enemy killed"
        )
    )


class RecommendationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Advice QA"])
        assert isinstance(cls.app, QApplication)
        cls.app.setWindowIcon(icon())
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.d = d
        self.plan, self.log = fixture(d)
        self.w = self.enterContext(hidden(d, self.plan, self.log))
        self.w.pin_panel()
        self.w.go(3)
        self.w.inspect(sword(), True)
        self.s = self.w.s
        self.p = self.w.overlay
        self.enterContext(patch("waystone.QApplication.clipboard", side_effect=AssertionError("clipboard")))

    def inspect(self, text):
        self.w.inspect(text.replace("Oak Edge", "Sun Crest"))
        settle()
        r = self.s.comparison()
        assert r
        for root in (self.w.view, self.p):
            words = [q.text() for q in root.findChildren(QLabel) if q.isVisible()]
            self.assertIn(r["decision"]["title"], words)
        return r

    def test_compare_weapon_known_damage_and_hard_loss(self):
        better = self.inspect(sword(66, 106, "1.50"))
        self.assertEqual(better["decision"]["action"], "take")
        self.assertIn("39,6%", better["decision"]["why"])
        self.assertIn("32,2%", better["decision"]["why"])
        self.assertEqual(better["personal"]["count"], 0)
        self.assertEqual(better["sample"]["weapon_context"], "sword2:1")
        bad = self.inspect(sword(19, 39, "1.70"))
        self.assertEqual(bad["decision"]["action"], "keep")
        self.assertIn("Оставь", bad["decision"]["title"])
        mixed = self.inspect(sword(20, 40).replace("3-6, 10-21", "50-90, 30-50"))
        self.assertEqual(mixed["decision"]["action"], "keep")
        self.assertIn("весь +", mixed["decision"]["why"])

    def test_mixed_and_unparsed_are_actionable_not_a_green_light(self):
        minor = self.inspect(sword(49, 88, life=7))
        self.assertEqual(minor["decision"]["action"], "keep")
        self.assertIn("10%", minor["decision"]["detail"])
        big = self.inspect(sword(66, 106, life=7))
        self.assertEqual(big["decision"]["action"], "trade")
        self.assertEqual(big["decision"]["title"], "Есть обмен")
        self.assertIn("убийство", big["decision"]["detail"])
        unknown = self.inspect(sword(66, 106) + "\n10% increased Attack Speed while on Full Life")
        self.assertTrue(unknown["incomplete"] and unknown["limited"])
        self.assertEqual(unknown["decision"]["action"], "wait")
        self.assertEqual(unknown["decision"]["title"], "Не могу сравнить")
        self.assertTrue(self.s.vote(True))
        self.assertTrue(self.s.history[0]["weapon_context"].endswith(":limited"))
        seen = self.inspect(sword(66, 106))
        self.assertEqual(seen["personal"]["count"], 0)
        self.assertIsNone(seen["personal"]["vote"])

    def test_each_selected_damage_type_matters_in_either_order(self):
        for keys, card, stat in (
            (["pdps", "edps"], sword(66, 106, "1.50").replace("3-6, 10-21", "1-2"), "Стих."),
            (["dps", "pdps"], sword(25, 45, "1.50").replace("3-6, 10-21", "60-120"), "Физ."),
        ):
            for order in (keys, keys[::-1]):
                with self.subTest(order=order):
                    self.s.set_priorities(order)
                    r = self.inspect(card)
                    self.assertIn("dps", r["plus_keys"])
                    self.assertEqual(r["decision"]["action"], "keep")
                    self.assertIn(stat, r["decision"]["why"])
                    self.assertIn(r["decision"]["why"], self.hud_labels())
        self.s.set_priorities([])
        less_total = self.inspect(sword(50, 90).replace("3-6, 10-21", "1-2"))
        self.assertIn("pdps", less_total["plus_keys"])
        self.assertIn("dps", less_total["minus_keys"])
        self.assertEqual(less_total["decision"]["action"], "keep")
        self.assertIn("Суммарный", less_total["decision"]["detail"])

    def hud_labels(self):
        return [q.text() for q in self.p.findChildren(QLabel) if q.isVisible()]

    def test_only_selected_crit_or_speed_needs_an_actual_gain(self):
        for key in ("crit", "attack_speed"):
            with self.subTest(key=key):
                self.s.set_priorities([key])
                flat = self.inspect(sword(66, 106))
                self.assertEqual(flat["decision"]["action"], "keep")
                self.assertIn("прироста нет", flat["decision"]["why"])
        self.s.set_priorities(["crit"])
        crit = self.inspect(sword().replace("5%", "7%"))
        self.assertEqual(crit["plus_keys"], ["crit"])
        self.assertEqual(crit["decision"]["action"], "take")
        self.assertIn("Шанс крит. удара +2", crit["decision"]["why"])
        self.assertNotIn("п.п..", crit["decision"]["why"])
        self.s.set_priorities(["attack_speed"])
        faster = self.inspect(sword(speed="1.50"))
        self.assertEqual(faster["decision"]["action"], "take")
        self.assertIn("Атак в секунду", faster["decision"]["why"])
        slower = self.inspect(sword(80, 120, "1.20"))
        self.assertEqual(slower["decision"]["action"], "keep")
        self.assertIn("Атак в секунду", slower["decision"]["why"])

    def test_mixed_trade_cannot_bypass_first_damage_threshold_when_unchanged(self):
        self.s.set_priorities(["edps", "dps"])
        r = self.inspect(sword(55, 94, life=6))
        self.assertIn("dps", r["plus_keys"])
        self.assertEqual(r["decision"]["action"], "keep")
        self.assertIn("Стих. урон/с тот же", r["decision"]["why"])
        self.assertIn("10%", r["decision"]["detail"])
        card = sword(35, 74, life=6).replace("3-6, 10-21", "10-15, 20-35")
        elemental = self.inspect(card)
        self.assertEqual(elemental["decision"]["action"], "trade")
        self.assertIn("Стих. урон/с +100%", elemental["decision"]["why"])
        self.s.set_priorities(["dps", "edps"])
        self.assertEqual(self.inspect(card)["decision"]["action"], "keep")

    def test_show_new_requirements_and_break_even_resistance_together(self):
        self.w.inspect(sword() + "\n+18% to Cold Resistance", True)
        card = sword(66, 106, "1.50").replace("Str: 24", "Str: 110").replace("Dex: 12", "Dex: 95")
        r = self.inspect(card + "\n+7% to Cold Resistance")
        self.assertEqual(r["decision"]["action"], "wait")
        self.assertIn("110", r["decision"]["why"])
        self.assertIn("95", r["decision"]["why"])
        self.assertIn("86%", r["thresholds"][0])
        for text in (r["decision"]["why"], r["thresholds"][0]):
            self.assertEqual(self.hud_labels().count(text), 1)
        self.assertFalse(self.s.vote(True))

    def test_level_and_sheet_outweigh_weapon_dps(self):
        blocked = self.inspect(sword(88, 166).replace("Level: 1", "Level: 76"))
        self.assertEqual(blocked["decision"]["action"], "block")
        self.assertFalse(self.s.vote(True))
        self.s.set_priorities(["pdps"])
        required = sword(88, 166).replace("Str: 24", "Str: 65")
        before = self.inspect(required)
        self.assertEqual(before["decision"]["action"], "wait")
        self.assertIn("65", before["decision"]["why"])
        self.s.set_sheet({"str": 60, "dex": 80})
        self.assertEqual(self.inspect(required)["decision"]["action"], "block")
        self.s.set_sheet({"str": 68, "dex": 80})
        after = self.inspect(required)
        self.assertEqual(after["decision"]["action"], "take")
        self.assertTrue(after["sample"] and not after["limited"])
        self.s.set_sheet({"str": 68, "dex": 80, "weapon_set": 2})
        self.assertEqual(self.inspect(required)["decision"]["action"], "wait")
        self.assertFalse(self.s.vote(True))

    def test_body_armour_separates_unknown_requirement_gear_totals_and_fire_damage(self):
        old = COAT.replace("88 Str", "45 Str").replace("240", "424").replace("+22", "+52")
        old += (
            "\n+10 to Stun Threshold\n+18% to Fire Resistance"
            "\n26% of Armour also applies to Elemental Damage\n+5 to maximum Mana while moving"
        )
        found = COAT.replace("88 Str", "72 Str").replace("240", "385").replace("+22", "+29")
        found += "\n+18 to Stun Threshold\n+17% to Lightning Resistance\n+21 to Strength"
        helm = COAT.replace("Body Armours", "Helmets").replace("240", "280").replace("+22", "+281")
        self.w.inspect(helm, True)
        self.w.inspect(old, True)
        r = self.inspect(found)
        self.assertEqual(r["decision"]["action"], "wait")
        self.assertEqual(r["decision"]["title"], "Проверь требования")
        self.assertTrue(r["incomplete"])
        self.assertFalse(r["personal"] or r["sample"])
        for root in (self.w.view, self.p):
            words = "\n".join(q.text() for q in root.findChildren(QLabel) if q.isVisible())
            for expected in ("72", "без", "Бонусы вещей", "здоровье −6,9%", "броня −5,5%", "93%"):
                self.assertIn(expected, words)
            self.assertNotIn("огнём +72%", words)
        self.s.set_sheet({"fire": 75, "fire_cap": 75})
        measured = self.inspect(found)
        self.assertEqual(measured["decision"]["action"], "block")
        self.assertIn("огнём +72%", "\n".join(self.hud_labels()))

    def test_vote_from_overlay_is_reversible_and_does_not_equip(self):
        self.assertTrue(self.s.set_auto_learn(False))

        def press(name):
            next(
                b for b in self.p.findChildren(QPushButton) if b.isVisible() and b.accessibleName() == name
            ).click()
            settle()

        self.inspect(sword(66, 106))
        self.assertTrue(self.p.isVisible())
        press("Взял бы")
        self.assertEqual(len(self.s.history), 1)
        self.assertEqual(self.s.items["Weapon1"]["name"], "Oak Edge")
        self.assertTrue(self.s.history[0]["take"])
        press("Оставил бы")
        self.assertEqual(len(self.s.history), 1)
        self.assertFalse(self.s.history[0]["take"])
        again = Session(self.d, self.plan, self.log)
        self.assertEqual(again.history, self.s.history)
        press("Оставил бы")
        self.assertEqual(self.s.history, [])
        self.assertEqual(self.s.slot, "Weapon1")
        self.assertIsNotNone(self.s.candidate)

    def test_failed_vote_write_restores_history(self):
        self.inspect(sword(66, 106))
        with patch("session.save_json", side_effect=OSError("write")):
            self.assertFalse(self.s.vote(True))
        self.assertFalse(self.s.history)
        self.assertTrue(self.s.vote(False))
        with patch("session.save_json", side_effect=OSError("write")):
            self.assertFalse(self.s.clear_choices())
        self.assertFalse(self.s.history[0]["take"])

    def test_personal_model_breaks_noncritical_tie_and_never_hides_a_risk(self):
        self.w.inspect(ring("Seed", 50) + "\n+20% to Cold Resistance", True)
        self.s.set_sheet({"cold": 78})
        result = self.inspect(ring("More", 80) + "\n+10% to Cold Resistance")
        self.assertEqual(result["decision"]["action"], "block")
        self.assertFalse(result["personal"])
        self.assertIn("28%", result["decision"]["why"])
        self.assertFalse(self.s.vote(True))
        self.s.set_sheet({})
        for i in range(1, 13):
            d = i + 5
            gain = 1 if i % 2 == 0 else -1
            new = sword(47 + gain * d, 86 + gain * d, life=9 - gain * 3)
            self.s.examine(new)
            self.assertTrue(self.s.vote(gain > 0))
        r = self.inspect(sword(56, 97, life=6))
        self.assertEqual(r["personal"]["direction"], 1)
        self.assertEqual(r["decision"]["source"], "Личная модель")
        self.assertEqual(r["decision"]["action"], "take")
        self.s.set_sheet({"dex": 83, "str": 35})
        safety = self.inspect(sword(56, 97, life=6).replace("Str: 24", "Str: 77"))
        self.assertEqual(safety["decision"]["action"], "block")
        self.assertFalse(safety["personal"])

    def test_close_to_tray_and_explicit_exit_differ(self):
        w = self.w
        backend = FakeApp()
        FakeTray.available = True
        w.tray = TrayControl(w, w.toggle_panel, tray_factory=FakeTray, application=backend)
        w.timer.start(950)
        self.inspect(sword(66, 106))
        previous = self.s.path.read_bytes()
        w.close()
        settle()
        self.assertTrue(w.isHidden() and w.tray.available)
        self.assertTrue(w.timer.isActive() and self.p.isVisible())
        self.assertIsNotNone(self.s.candidate)
        assert w.tray.icon is not None
        with patch.object(w, "activateWindow"), patch.object(w, "raise_"):
            w.tray.icon.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
        self.assertTrue(w.isVisible())
        w.game = True
        w.close_hud()
        self.assertFalse(self.p.isVisible())
        self.assertEqual(self.s.path.read_bytes(), previous)
        w.shortcut("toggle")
        self.assertTrue(self.p.isVisible())
        w.quit_waystone()
        self.assertEqual(backend.quit_count, 1)
        self.assertFalse(w.timer.isActive() or self.p.isVisible() or w.tray.available)
