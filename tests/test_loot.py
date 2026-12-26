"""One recommendation for the find. No game, personal profiles, network or clipboard."""

import base64
import gzip
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from test_fitting import EN, RU

import gear
import loot
import loot_market as market
import loot_prices
from rehearsal import BLADE, fixture, ring
from visual_check import hidden, settle

LEAGUE = "Test League"


def shared_query(url):
    token = urlsplit(url).path.rsplit("/", 1)[1]
    return json.loads(gzip.decompress(base64.urlsafe_b64decode(token + "===")))


UNIQUE = ring("Example", 30).replace("Rarity: Rare", "Rarity: Unique")
RICH = ring("Rare", 110) + "\n+34% to Fire Resistance\n+37% to Cold Resistance\n+28 to Strength"


def card(text):
    return gear.parse_item(text, include_mod_lines=True)


def response(**changes):
    line = {
        "name": "Example",
        "baseType": "Iron Ring",
        "corrupted": False,
        "primaryValue": 0.25,
        "listingCount": 18,
    }
    line.update(changes)
    return {"core": {"primary": "divine", "rates": {"exalted": 140}}, "lines": [line]}


def review(action="keep", **flags):
    return dict(decision={"action": action, "title": "Оставь надетое", "source": "По свойствам"}, **flags)


class PriceEvidence(unittest.TestCase):
    def test_no_unverified_or_personal_league_leaves_the_machine(self):
        public = loot_prices.Snapshot([{"id": LEAGUE}], time.time())
        with patch("loot_prices.read") as reader:
            self.assertIsNone(loot_prices.fetch("Other", "UniqueAccessories", public)[1])
            reader.assert_not_called()
            reader.return_value = loot_prices.Snapshot(response(), time.time())
            loot_prices.fetch(LEAGUE, "UniqueAccessories", public)
            self.assertEqual(reader.call_count, 1)
            self.assertEqual(
                parse_qs(urlsplit(reader.call_args.args[0]).query),
                {"league": [LEAGUE], "type": ["UniqueAccessories"]},
            )

    def test_refuse_stale_quotes_and_failed_revalidation(self):
        with patch("loot_prices.time.time", return_value=5000):
            self.assertFalse(loot_prices.Snapshot(response(), 1400).fresh())
            self.assertFalse(loot_prices.Snapshot(response(), 6000).fresh())
            self.assertTrue(loot_prices.Snapshot(response(), 1401).fresh())

    def test_exact_match_only_and_round_to_currency(self):
        item = card(UNIQUE)
        q = market.quote(item, response())
        assert q
        self.assertEqual((q.price, q.count), ("35 Exalted", 18))
        for change in (
            {"name": "Other"},
            {"listingCount": 4},
            {"variant": "perfect"},
            {"primaryValue": 0},
            {"corrupted": True},
            {"baseType": "Ruby Ring"},
            {"primaryValue": float("nan")},
        ):
            self.assertIsNone(market.quote(item, response(**change)))
        ambiguous = response()
        ambiguous["lines"] *= 2
        self.assertIsNone(market.quote(item, ambiguous))
        self.assertIsNone(market.quote(card(EN), response()))
        self.assertIsNone(market.quote(item, {"lines": response()["lines"]}))

    def test_ready_trade_query_never_includes_rare_name_notes_or_raw_text(self):
        url = market.trade_url(card(RICH + "\nNote: PRIVATE"), LEAGUE)
        self.assertTrue(url.startswith("https://www.pathofexile.com/trade2/search/poe2/Test%20League/"))
        data = shared_query(url)
        self.assertNotIn("PRIVATE", str(data))
        self.assertNotIn("name", data)
        self.assertNotIn("query", data)
        self.assertEqual(data["status"]["option"], "securable")
        self.assertEqual(data["filters"]["type_filters"]["filters"]["category"]["option"], "accessory.ring")
        stats = {x["id"]: x["value"]["min"] for group in data["stats"] for x in group["filters"]}
        self.assertGreater(stats["pseudo.pseudo_total_elemental_resistance"], 50)
        self.assertIn("pseudo.pseudo_total_life", stats)
        self.assertEqual(market.trade_url(card(EN), LEAGUE), market.trade_url(card(RU), LEAGUE))
        for invalid in ("", "../other", "SSF Test", "x?league=foo"):
            self.assertFalse(market.trade_url(card(EN), invalid))

    def test_weapon_uses_attack_properties_not_only_a_name(self):
        url = market.trade_url(card(BLADE), LEAGUE)
        data = shared_query(url)
        filters = data["filters"]
        self.assertEqual(filters["type_filters"]["filters"]["category"]["option"], "weapon.twosword")
        self.assertGreater(filters["equipment_filters"]["filters"]["pdps"]["min"], 40)
        self.assertNotIn("Oak", url)

    def test_smart_search_requires_the_leading_stat_and_one_supporting_roll(self):
        def query(text, wide):
            url = market.trade_url(card(text), LEAGUE, wide=wide)
            return shared_query(url)

        close = query(RICH, False)
        wide = query(RICH, True)
        required, alternatives = close["stats"]
        self.assertEqual(required["type"], "and")
        self.assertEqual(len(required["filters"]), 1)
        self.assertEqual(alternatives["type"], "count")
        self.assertEqual(alternatives["value"]["min"], 1)
        self.assertEqual(len(alternatives["filters"]), 2)
        self.assertEqual(wide["stats"][0]["type"], "count")
        self.assertEqual(wide["stats"][0]["value"]["min"], 2)
        self.assertEqual(len(wide["stats"][0]["filters"]), 3)
        self.assertLess(
            wide["stats"][0]["filters"][0]["value"]["min"], required["filters"][0]["value"]["min"]
        )
        self.assertEqual(close["filters"], wide["filters"])
        sword = query(BLADE, True)["filters"]["equipment_filters"]["filters"]
        self.assertEqual(set(sword), {"pdps"})
        self.assertEqual(sword["pdps"]["min"], 42)
        self.assertEqual(query(UNIQUE, True)["name"], query(UNIQUE, False)["name"])


class FindWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Loot tests"])
        assert isinstance(cls.app, QApplication)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("loot_prices.league_for", return_value=LEAGUE))
        self.enterContext(patch("loot_prices.fetch", side_effect=AssertionError("network")))
        self.opener = self.enterContext(patch("waystone.QDesktopServices.openUrl", return_value=True))
        self.w = self.enterContext(hidden(root, *fixture(root)))
        self.w.pin_panel()
        self.w.resize(925, 635)
        self.w.inspect(ring("Existing", 150), True)
        self.prices = self.w.prices
        self.key = (LEAGUE, "UniqueAccessories")

    def labels(self):
        settle()
        for root in (self.w.overlay, self.w.view):
            yield [q.text() for q in root.findChildren(QLabel) if q.isVisible()]

    def test_quote_and_manual_search_on_both_surfaces_without_writes(self):
        self.prices.cache[self.key] = loot_prices.Snapshot(response(), time.time())
        before = self.w.s.path.read_bytes()
        self.w.inspect(UNIQUE)
        for labels in self.labels():
            self.assertIn("Выставь за 35 Exalted", labels)
        self.opener.assert_not_called()
        previous = self.w.s.comparison()
        self.w.inspect(RICH)
        self.w.open_trade(previous)
        self.opener.assert_not_called()
        for labels in self.labels():
            self.assertIn("Сверь цену на рынке", labels)
            self.assertNotIn("Выставь за 35 Exalted", labels)
        for root in (self.w.overlay, self.w.view):
            choices = [b for b in root.findChildren(QPushButton) if b.isVisible() and b.text() == "Аналоги"]
            self.assertEqual(len(choices), 1)
            choices[0].click()
            url = bytes(self.opener.call_args.args[0].toEncoded()).decode()
            self.assertIn("pseudo.pseudo_total_life", str(shared_query(url)))
        self.assertEqual(self.opener.call_count, 2)
        wide = next(
            b for b in self.w.overlay.findChildren(QPushButton) if b.isVisible() and b.text() == "Шире"
        )
        wide.click()
        url = bytes(self.opener.call_args.args[0].toEncoded()).decode()
        self.assertEqual(shared_query(url)["stats"][0]["value"]["min"], 2)
        self.assertEqual(before, self.w.s.path.read_bytes())
        self.assertFalse(self.w.s.history)

    def test_late_price_cannot_cross_items_leagues_or_settings(self):
        self.w.inspect(UNIQUE)
        self.w.inspect(UNIQUE.replace("Example", "Another"))
        self.prices.queue.put((self.key, None, loot_prices.Snapshot(response(), time.time())))
        self.prices.poll()
        for labels in self.labels():
            self.assertNotIn("Выставь за 35 Exalted", labels)
        self.prices.league = "Hardcore"
        self.assertIsNone(self.prices.lookup(card(UNIQUE)))
        self.prices.league = LEAGUE
        self.assertIsNotNone(self.prices.lookup(card(UNIQUE)))
        self.prices.cache[self.key] = loot_prices.Snapshot(response(), time.time() - 3700)
        self.assertIsNone(self.prices.lookup(card(UNIQUE)))
        self.prices.cache[self.key] = loot_prices.Snapshot(response(), time.time())
        self.w.setting("loot_prices", False)
        self.assertIsNone(self.prices.lookup(card(UNIQUE)))

    def test_other_ring_upgrade_prevents_sale_or_recycling(self):
        self.w.inspect(ring("Second", 10), True, True)
        self.w.inspect(ring("Better", 50))
        for labels in self.labels():
            self.assertIn("Надень вместо кольца II", labels)
        self.w.change_slot("Ring1")
        for labels in self.labels():
            self.assertIn("Сравни с другим кольцом", labels)
            self.assertNotIn("Распыли у торговца", labels)

    def test_stale_cache_and_service_failure_use_ready_search_with_no_price(self):
        self.prices.cache[self.key] = loot_prices.Snapshot(response(), time.time() - 4000)
        self.w.inspect(UNIQUE)
        self.prices.queue.put((self.key, None, None))
        self.prices.poll()
        for labels in self.labels():
            self.assertIn("Сверь цену на рынке", labels)
            self.assertFalse(any("Exalted" in label for label in labels))
        self.assertTrue(
            any(b.isVisible() and b.text() == "Аналоги" for b in self.w.overlay.findChildren(QPushButton))
        )


class Disposition(unittest.TestCase):
    def test_same_name_and_level_do_not_hide_a_different_roll(self):
        worn = card(ring("Same", 30))
        worn["partial"] = True
        self.assertTrue(loot.matches_worn(card(ring("Same", 30)), {"Ring1": worn}))
        self.assertFalse(loot.matches_worn(card(ring("Same", 40)), {"Ring1": worn}))

    def test_price_requires_evidence_and_never_changes_gear_decision(self):
        item = card(UNIQUE)
        q = market.quote(item, response())
        for action in ("wait", "block", "keep"):
            result = review(action)
            self.assertEqual(loot.plan(item, result, quote=q).title, "Выставь за 35 Exalted")
            self.assertEqual(result, review(action))
        self.assertEqual(loot.plan(item, review(), quote=None).kind, "market")
        self.assertEqual(loot.plan(item, review("take"), quote=q).kind, "equip")
        self.assertEqual(loot.plan(item, review("take"), quote=q, worn=True).kind, "worn")

    def test_only_low_value_certain_rejections_are_disposable(self):
        poor = ring("Old", 15)
        self.assertEqual(loot.plan(card(poor), review()).kind, "disenchant")
        verified = review(incomplete=True, model={"complete_pair": True})
        self.assertEqual(loot.plan(card(poor), verified).kind, "disenchant")
        self.assertEqual(
            loot.plan(card(poor + "\n10% increased Attack Speed while on Full Life"), verified).kind, "market"
        )
        self.assertEqual(
            loot.plan(card(poor.replace("Rarity: Rare", "Rarity: Magic")), review()).kind, "vendor"
        )
        self.assertEqual(
            loot.plan(card(BLADE.replace("Item Level:", "Sockets: S S\nItem Level:")), review()).kind,
            "salvage",
        )
        self.assertEqual(
            loot.plan(
                card(BLADE.replace("Physical Damage:", "Quality: +10%\nPhysical Damage:")), review()
            ).kind,
            "salvage",
        )
        for text in (
            RICH,
            UNIQUE,
            poor + "\n10% increased Attack Speed while on Full Life",
            poor + "\nCorrupted",
        ):
            self.assertEqual(loot.plan(card(text), review()).kind, "market")
        for unsafe in (review("trade"), review("wait"), review("block"), review(incomplete=True)):
            self.assertNotIn(loot.plan(card(poor), unsafe).kind, ("disenchant", "salvage", "vendor"))
        self.assertNotIn(
            loot.plan(card(poor), review(), alternative=True).kind, ("disenchant", "salvage", "vendor")
        )
