"""No real requests, accounts, game input or price source required."""

import json
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from threading import Event
from time import monotonic
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication, QLabel
from test_loot import LEAGUE, RICH, UNIQUE, card
from test_loot_batch import TRAP
from test_tracking import LOGIN, level

import ee2_client as ee
import impact_view
import loot_batch
import loot_market
from rehearsal import fixture, ring
from visual_check import hidden, settle


def offer(index, amount, currency="exalted", *, seller=None, base="Arsonist's Trap"):
    return {
        "id": str(index),
        "listing": {
            "account": {"name": seller or "merchant" + str(index)},
            "price": {"amount": amount, "currency": currency},
            "indexed": datetime.now(UTC).isoformat(),
        },
        "item": {"league": LEAGUE, "baseType": base, "rarity": "Rare"},
    }


def sample():
    return [
        offer(1, 2),
        offer(2, 1, "chaos"),
        offer(3, 1, "chaos"),
        offer(4, 42),
        offer(5, 4, "chaos"),
        offer(6, 5, "chaos"),
        offer(7, 2, "divine"),
        offer(8, 3, "divine"),
    ]


class Quotes(unittest.TestCase):
    def test_exact_secondary_stats_and_conditions(self):
        item = card("""Item Class: Sceptres
Rarity: Rare
Example Recall
Rattling Sceptre
--------
Spirit: 100
--------
Item Level: 80
--------
Allies in your Presence have 14(14-16)% increased Attack Speed
Allies in your Presence deal 7(7-8) to 12(12-14) added Attack Cold Damage
+28 to maximum Mana""")
        body = json.loads(ee.prepare(item, LEAGUE).body)
        self.assertEqual(
            body["query"]["stats"][0]["filters"],
            [
                {"id": "explicit.stat_1998951374", "value": {"min": 12}},
                {"id": "explicit.stat_2347036682", "value": {"min": 8}},
            ],
        )
        jewel = card("""Item Class: Jewels
Rarity: Rare
Example Curio
Emerald
--------
Item Level: 81
--------
12(8-12)% increased Projectile Damage
12(12-18)% increased chance to Shock""")
        self.assertEqual(len(loot_market.secondary_filters(jewel, False)), 2)
        changed = dict(jewel, mod_lines=["12% increased Projectile Damage while moving"], mod_hints=[{}])
        self.assertFalse(loot_market.secondary_filters(changed, False))

    def test_flat_physical_prefix_with_roll_ranges_is_the_required_filter(self):
        item = card("""Item Class: Rings
Rarity: Rare
Example Grasp
Lazuli Ring
--------
Item Level: 79
--------
{ Implicit Modifier — Mana }
+30(20-30) to maximum Mana
--------
{ Prefix Modifier "Flaring" (Tier: 1) — Damage, Physical, Attack }
Adds 19(12-19) to 27(22-32) Physical Damage to Attacks
{ Suffix Modifier "of the Walrus" (Tier: 4) — Elemental, Cold, Resistance }
+26(26-30)% to Cold Resistance
{ Suffix Modifier "of the Augur" (Tier: 5) — Attribute }
+17(17-20) to Intelligence""")
        filters = json.loads(ee.prepare(item, LEAGUE).body)["query"]["stats"]
        self.assertEqual(
            filters[0], {"type": "and", "filters": [{"id": "explicit.stat_3032590688", "value": {"min": 20}}]}
        )

    def setUp(self):
        self.search = ee.prepare(card(TRAP + "\nNote: not-for-the-market"), LEAGUE)

    def test_waystone_decides_the_actual_filters(self):
        body = json.loads(self.search.body)
        self.assertEqual(body["sort"], {"price": "asc"})
        self.assertEqual(body["query"], loot_market.trade_query(card(TRAP)))
        self.assertNotIn("Example Tool", str(body))
        self.assertNotIn("not-for-the-market", str(body))
        for value in ["", "SSF Test", "/else", "League?other", "Trade\nInvalid", "A&B"]:
            with self.assertRaises(ee.ExchangeError):
                ee.prepare(card(TRAP), value)
        for change in [{"kind": "unknown"}, {"identified": False}, {"mirrored": True}, {"rarity": "normal"}]:
            with self.assertRaises(ee.ExchangeError):
                ee.prepare(dict(card(TRAP), **change), LEAGUE)

    def test_two_sellers_in_one_currency_beat_a_low_outlier(self):
        quote = ee.estimate(self.search, sample())
        self.assertEqual((quote.currency, quote.start, quote.count), ("Chaos Orb", 1, 2))
        self.assertTrue(quote.automatic)
        self.assertIn("Exiled Exchange", quote.evidence())
        fractional = ee.estimate(self.search, [offer(1, 0.2, "divine"), offer(2, 0.3, "divine")])
        self.assertEqual(fractional.start, Decimal("0.3"))
        self.assertEqual(fractional.lower, Decimal("0.2"))
        self.assertIn("0.2", fractional.evidence())
        row = loot_batch.Entry(1, "", card(TRAP), offer=quote)
        self.assertTrue(row.quote(LEAGUE, quote.at + 299))
        self.assertFalse(row.quote(LEAGUE, quote.at + 300))
        self.assertFalse(row.quote("Unknown", quote.at))

    def test_malformed_outdated_other_league_and_duplicate_sellers_are_not_evidence(self):
        ref = offer(1, 6)
        invalid = [
            None,
            {},
            dict(offer(2, 6), gone=True),
            offer(2, 6, seller="MERCHANT1"),
            offer(3, 6, base="Other"),
            offer(4, 1, "divine"),
            offer(5, 7, "unknown"),
            offer(6, float("nan")),
            offer(7, float("inf")),
            offer(8, False),
            offer(9, -3),
            offer(10, 0),
            offer(11, 40),
        ]
        for change in ({"corrupted": True}, {"mirrored": True}, {"league": "Other"}, {"rarity": "Magic"}):
            invalid.append(dict(offer(12, 6), item=dict(ref["item"], **change)))
        for value in (None, "2020-01-01T15:03:04Z", "2080-01-01T15:03:04Z", "now"):
            r = offer(13, 6)
            r["listing"]["indexed"] = value
            invalid.append(r)
        for row in invalid:
            with self.subTest(row=row), self.assertRaises(ee.ExchangeError):
                ee.estimate(self.search, [ref, row])

    def test_unique_name_and_base_must_match(self):
        u = card(UNIQUE)
        search = ee.prepare(u, LEAGUE)
        rows = [offer(i, 10) for i in range(3)]
        for r in rows:
            r["item"].update(rarity="Unique", baseType=u["base"], name=u["name"])
        self.assertEqual(ee.estimate(search, rows).count, 3)
        rows[0]["item"]["name"] = "Other"
        rows[1]["item"]["rarity"] = "Rare"
        with self.assertRaises(ee.ExchangeError):
            ee.estimate(search, rows)

    def test_one_page_only_order_is_restored_and_ids_validated(self):
        ids = list(map(str, range(34)))
        local = ee.Local(111, 20000)
        found = {"id": "abc", "result": ids}
        details = {"result": [offer(1, 10), None, offer(0, 8), offer(33, 1)]}
        with (
            patch.object(ee, "running", return_value=local),
            patch.object(ee, "_call", side_effect=[(found, 0), (details, 7)]) as send,
        ):
            price, delay = ee.lookup(self.search, Event())
            self.assertEqual(send.call_count, 2)
            self.assertEqual(send.call_args_list[0].args, (local, "search/Test%20League", self.search.body))
            self.assertEqual(send.call_args_list[1].args, (local, "fetch/0,1,2,3,4,5,6,7,8,9?query=abc"))
            self.assertEqual((price.start, price.lower, delay), (10, 8, 7))
        for bad in ({"id": "url?", "result": ["123"]}, {"id": "ok", "result": ["../else"]}, {"result": []}):
            with (
                patch.object(ee, "running", return_value=local),
                patch.object(ee, "_call", return_value=(bad, 0)) as send,
                self.assertRaises(ee.ExchangeError),
            ):
                ee.lookup(self.search, Event())
            send.assert_called_once()

    def test_no_unattended_fetch_after_cancellation(self):
        stop = Event()

        def search(*args):
            stop.set()
            return {"id": "a", "result": ["one"]}, 5

        with (
            patch.object(ee, "running", return_value=ee.Local(10, 10100)),
            patch.object(ee, "_call", side_effect=search) as send,
            self.assertRaises(ee.ExchangeError),
        ):
            ee.listings(self.search, stop)
        send.assert_called_once()

    def test_only_pinned_loopback_ee2_connection_and_no_redirects(self):
        local = ee.Local(100, 5555)
        with patch.object(ee, "HTTPConnection") as factory, patch.object(ee, "running", return_value=local):
            conn = factory.return_value
            reply = conn.getresponse.return_value.__enter__.return_value
            reply.headers = {"Retry-After": "90"}
            for status in (302, 403, 429, 503):
                reply.status = status
                with self.assertRaises(ee.ExchangeError) as ctx:
                    ee._call(local, "search/Test", b"{}")
                self.assertGreaterEqual(ctx.exception.delay, 90)
                factory.assert_called_with("127.0.0.1", 5555, timeout=6)
                self.assertEqual(conn.request.call_args.args[0], "POST")
                self.assertEqual(
                    conn.request.call_args.args[1], "/proxy/www.pathofexile.com/api/trade2/search/Test"
                )
                self.assertEqual(set(conn.request.call_args.kwargs["headers"]), {"Accept", "Content-Type"})
                conn.close.assert_called()
            reply.status = 200
            reply.read.return_value = b'{"result":[]}'
            self.assertEqual(ee._call(local, "fetch/example")[0], {"result": []})
            for value in [b"{}", b'{"result":[],"error":true}', b"bad", b"a" * (ee.MAX_BYTES + 1)]:
                reply.read.return_value = value
                with self.assertRaises(ee.ExchangeError):
                    ee._call(local, "fetch/example")
            conn.reset_mock()
            with (
                patch.object(ee, "running", return_value=ee.Local(102, 5555)),
                self.assertRaises(ee.ExchangeError),
            ):
                ee._call(local, "search/Test", b"{}")
            conn.request.assert_not_called()
        self.assertEqual(
            ee.cooldown(
                {"X-Rate-Limit-Rules": "Ip", "X-Rate-Limit-Ip": "3:8:60", "X-Rate-Limit-Ip-State": "3:8:0"}
            ),
            8,
        )


class Actions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["EE2 integration tests"])

    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        planner, self.log = fixture(home)
        self.league = self.enterContext(patch("loot_prices.league_for", return_value=LEAGUE))
        self.enterContext(patch("ee2_client.running", side_effect=AssertionError("not a live check")))
        self.enterContext(
            patch("waystone.QDesktopServices.openUrl", side_effect=AssertionError("no browser"))
        )
        self.w = self.enterContext(hidden(home, planner, self.log))
        self.w.pin_panel()
        self.w.s.data["trade_exchange"] = True
        self.ee = self.w.exchange
        self.send = Mock()
        self.ee.load = self.send

    def press(self, raw):
        self.w.inspect(raw, expected_context=self.w.s.context)
        self.ee.timer.stop()
        settle()

    def respond(self, rows=None, message="", delay=0):
        req, event = self.send.call_args.args
        quote = None if message else ee.estimate(req, rows or sample())
        self.ee.queue.put((event, (quote, message, delay)))
        self.ee.poll()
        settle()

    def hud(self):
        return " ".join(l.text() for l in self.w.overlay.findChildren(QLabel) if l.isVisible())

    def test_regular_price_and_repeat_same_card_uses_cache(self):
        self.press(RICH)
        self.assertIn("Ищу цену", self.hud())
        self.respond()
        self.assertIn("1 Chaos Orb", self.hud())
        shown = impact_view.loot_header(self.w, self.w.s.comparison())
        assert shown is not None
        self.assertIn("1 Chaos Orb", shown.title)
        self.w.refresh_screen()
        self.press(RICH)
        self.assertIn("1 Chaos Orb", self.hud())
        self.send.assert_called_once()
        self.w.setting("trade_exchange", False)
        self.assertNotIn("1 Chaos Orb", self.hud())
        self.assertFalse(self.w.s.items)

    def test_quick_and_loot_only_keep_the_correct_entry(self):
        for quick, text in ((False, TRAP), (True, RICH)):
            self.ee.allowed = 0
            self.w.s.data["quick_loot"] = quick
            self.press(text)
            row = self.w.drops.selected
            assert row is not None
            self.assertIn("Ищу цену", self.hud())
            self.respond()
            self.assertIn("1 Chaos Orb", self.hud())
            self.assertEqual(self.w.drops.plan(row).kind, "sell")
            self.assertIsNone(self.w.s.candidate)

    def test_manual_paste_kit_and_multi_never_start_search(self):
        self.w.inspect(RICH)
        self.w.inspect(ring("Test", 40), True)
        self.w.drops.receive(TRAP)
        self.press(RICH + "\n" + TRAP)
        self.w.setting("trade_exchange", False)
        self.press(TRAP)
        self.send.assert_not_called()

    def test_late_response_does_not_replace_newer_item(self):
        self.press(RICH)
        self.press(TRAP)
        self.respond()
        self.assertNotIn("1 Chaos Orb", self.hud())
        self.assertIsNone(self.w.drops.priced)
        self.send.assert_called_once()

    def test_only_last_explicit_request_waits_and_no_repeat_on_repaint(self):
        self.press(RICH)
        self.press(TRAP)
        self.respond()
        self.assertIsNotNone(self.ee.queued)
        self.ee.poll()
        self.send.assert_called_once()
        self.ee.allowed = 0
        self.ee.poll()
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(self.send.call_args.args[0].body, ee.prepare(card(TRAP), LEAGUE).body)
        self.respond()
        self.assertIn("1 Chaos Orb", self.hud())
        self.w.refresh_screen()
        self.assertEqual(self.send.call_count, 2)

    def test_no_deferred_search_after_disable_or_while_throttled(self):
        self.ee.allowed = monotonic() + 3
        self.press(TRAP)
        self.assertIsNotNone(self.ee.queued)
        self.w.setting("trade_exchange", False)
        self.ee.allowed = 0
        self.ee.poll()
        self.send.assert_not_called()
        self.assertIsNone(self.ee.queued)
        self.assertFalse(self.ee.timer.isActive())

    def test_rate_limit_message_no_retry_and_clear_on_login(self):
        self.press(TRAP)
        self.respond(message=ee.LIMIT, delay=60)
        self.assertIn("ограничил", self.hud())
        self.assertGreater(self.ee.allowed, monotonic() + 59)
        self.press(RICH)
        self.assertIn("Повтори", self.hud())
        self.send.assert_called_once()
        self.ee.allowed = 0
        self.press(TRAP)
        with self.log.open("ab") as f:
            f.write(LOGIN + level("Other", 32))
        self.w.poll()
        self.respond()
        self.assertFalse(self.w.drops.book.rows)
        self.assertIsNone(self.ee.last)

    def test_timeout_and_other_league(self):
        self.press(TRAP)
        self.ee.deadline = monotonic() - 1
        self.ee.poll()
        self.assertIn("вовремя", self.hud())
        self.respond()
        self.assertNotIn("Chaos Orb", self.hud())
        self.ee.allowed = 0
        self.press(RICH)
        self.league.return_value = "Another League"
        self.respond()
        self.assertIsNone(self.w.drops.priced)
