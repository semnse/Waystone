"""Synthetic loot, only explicit clipboard reads; no player files or trade requests."""

import base64
import gzip
import json
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication
from test_tracking import LOGIN, level

import impact_view
import loot_batch as b
import loot_market
import loot_view
from rehearsal import fixture, ring
from visual_check import hidden, settle

TRAP = """Item Class: Traps
Rarity: Rare
Example Tool
Arsonist's Trap
--------
Physical Damage: 160-265 (augmented)
Critical Hit Chance: 10.00%
Attacks per Second: 1.65
--------
Sockets: S S
--------
Item Level: 78
--------
{ Implicit Modifier }
Grants Skill: Shrapnel Trap
--------
{ Prefix Modifier "Tempered" (Tier: 2) — Damage, Physical, Attack }
Adds 28(27-41) to 46(46-69) Physical Damage
{ Prefix Modifier "Cruel" (Tier: 3) — Damage, Physical, Attack }
143(135-154)% increased Physical Damage
{ Suffix Modifier "of Nourishment" (Tier: 1) — Life, Attack }
Grants 5 Life per Enemy Hit"""
BOW = """Item Class: Crossbows
Rarity: Rare
Example Core
Elegant Crossbow
--------
Physical Damage: 48-223 (augmented)
Critical Hit Chance: 11.30% (augmented)
Attacks per Second: 1.55
Reload Time: 0.85
--------
Sockets: S S
--------
Item Level: 81
--------
{ Implicit Modifier }
Bolts Pierce 1 additional target
--------
{ Prefix Modifier "Vicious" (Tier: 5) — Damage, Physical, Attack }
101(85-109)% increased Physical Damage
{ Prefix Modifier "Amazon's" (Tier: 2) — Attack }
+521(451-550) to Accuracy Rating
{ Suffix Modifier "of Disaster" (Tier: 4) — Attack, Critical }
33(27-36)% increased Critical Hit Chance
{ Suffix Modifier "of the Goliath" (Tier: 3) — Attribute }
+25(25-27) to Strength
{ Suffix Modifier "of the Lamprey" (Tier: 2) — Life, Physical, Attack }
Leeches 8.09(8-8.9)% of Physical Damage as Life"""
FINAL = (
    BOW.replace("48-223", "56-258")
    + """
{ Prefix Modifier "Reaver's" (Tier: 6) — Damage, Physical, Attack }
31(25-34)% increased Physical Damage
+60(47-72) to Accuracy Rating"""
)
LEAGUE = "Test League"


class LootTest(unittest.TestCase):
    def test_same_slot_repeated_cards_bad_row_and_undo(self):
        book = b.Batch()
        first = ring("Example", 40)
        rows = book.append(f"{first}\r\nItem Class: Bad\r\n{first}\r\n{TRAP}")
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[1].plan({}, LEAGUE).kind, "invalid")
        self.assertEqual([e.number for e in rows], [1, 2, 3, 4])
        book.clear()
        book.revert()
        self.assertEqual(book.rows, rows)
        for value in ("other", "a" * 512001, (first + "\n") * 65, (first + "\n") * 61):
            with self.assertRaises(ValueError):
                book.append(value)
        self.assertEqual(book.rows, rows)

    def test_existing_crafted_and_other_items_disallow_disposal(self):
        card = b.read_entry(FINAL, 1)
        self.assertEqual(card.plan({}, LEAGUE, True).kind, "salvage")
        self.assertNotEqual(card.plan({}, LEAGUE, False).kind, "salvage")
        self.assertEqual(card.plan({"Weapon1": card.item}, LEAGUE, True).kind, "worn")
        for extra in ("\nCorrupted", "\nMirrored", "\nUnknown magic effect 666"):
            self.assertNotIn(
                b.read_entry(FINAL + extra, 1).plan({}, LEAGUE, True).kind, ("vendor", "salvage")
            )
        self.assertEqual(b.read_entry(BOW, 1).plan({}, LEAGUE, True).kind, "craft")

    def test_craft_uses_one_block_for_hybrid_and_never_reuses_old_price(self):
        book = b.Batch()
        old, spare = book.append(BOW + "\n" + BOW)
        old.offer = b.price_sample("5 8", "Exalted Orb", LEAGUE)
        for wrong in (
            BOW,
            TRAP,
            FINAL.replace("81", "79"),
            FINAL.replace("Example Core", "Other Core"),
            BOW + "\n" + TRAP,
        ):
            with self.assertRaises(ValueError):
                book.replace(old, wrong)
        after = book.replace(old, FINAL)
        self.assertIs(book.rows[1], spare)
        self.assertIn("243.35", after.change)
        self.assertIsNone(after.offer)
        detail = b.affixes(after.item)
        assert detail is not None
        self.assertEqual(detail.prefixes, 3)
        self.assertIn("Нет места", detail.free)
        alt = b.affixes(
            b.read_entry(
                FINAL.replace('Prefix Modifier "Reaver', 'Desecrated Prefix Modifier "Reaver'), 1
            ).item
        )
        assert alt is not None
        self.assertEqual(alt.prefixes, 3)
        with self.assertRaises(ValueError):
            book.replace(old, FINAL)
        book.revert()
        self.assertIs(book.rows[0], old)

    def test_public_link_replays_exact_market_filters_without_private_text(self):
        r = b.read_entry(TRAP + "\nNote: private", 1)
        self.assertNotIn("private", r.text)
        assert r.item is not None
        self.assertEqual(r.item["stats"]["pdps"], 350.62)
        query = loot_market.trade_url(r.item, LEAGUE)
        fields = json.loads(
            gzip.decompress(base64.urlsafe_b64decode(urlsplit(query).path.rsplit("/", 1)[1] + "==="))
        )
        self.assertEqual(fields["type"], "Arsonist's Trap")
        self.assertNotIn("Example", str(fields))
        self.assertNotIn("query", fields)
        self.assertEqual([x["value"]["min"] for x in fields["stats"][0]["filters"]], [128, 33, 1])
        self.assertEqual(fields["stats"][0]["type"], "and")
        self.assertEqual(len(loot_market.trade_query(r.item, wide=True)["stats"][0]["filters"]), 2)
        helmet = (
            ring("Demo", 52).replace("Rings", "Helmets")
            + "\n+41% of Armour also applies to Elemental Damage\n+122 to maximum Mana"
        )
        item = b.read_entry(helmet, 1).item
        for wide in (True, False):
            self.assertIn("explicit.stat_3362812763", str(loot_market.trade_query(item, wide=wide)))

    def test_prices_not_from_unrelated_numbers_or_mixed_currency(self):
        text = "PoE2 - Test League\nDPS415\n~b/o 5 exalted\n5×Exalted Orb\nFee: 4500\n2×Chaos Orb\n8 × Exalted Orb\n40×Exalted Orb"
        v = b.price_sample(text, "Exalted Orb", LEAGUE, 1)
        self.assertEqual((v.start, v.lower, v.count), (8, 5, 3))
        row = b.read_entry(TRAP, 1)
        row.offer = v
        self.assertEqual(row.quote(LEAGUE, 3600), v)
        for league, stamp in ((LEAGUE, 3601), (LEAGUE, -1), ("Other", 2)):
            self.assertIsNone(row.quote(league, stamp))
        self.assertIn("8 Exalted Orb", v.line())
        self.assertEqual(b.price_sample("0.1 1,1 1.2", "Divine Orb", LEAGUE).start, Decimal("1.2"))
        for value in ("0 9", "NaN 10", "9", "1 100", "DPS 8 9", "", text.replace(LEAGUE, "Other")):
            with self.assertRaises(ValueError):
                b.price_sample(value, "Exalted Orb", LEAGUE)


class LootWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Loot QA"])

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        planner, self.log = fixture(self.home)
        self.clip = Mock()
        self.enterContext(patch("waystone.QApplication.clipboard", return_value=self.clip))
        self.enterContext(patch("loot_prices.league_for", return_value=LEAGUE))
        self.w = self.enterContext(hidden(self.home, planner, self.log))
        self.w.pin_panel()
        self.w.resize(925, 635)
        self.w.go(loot_view.PAGE)
        self.c = self.w.drops

    def test_clipboard_compare_price_and_lifecycle(self):
        self.clip.text.assert_not_called()
        self.clip.text.return_value = TRAP + "\n" + BOW
        self.c.paste()
        self.assertEqual(len(self.c.book.rows), 2)
        self.c.toggle(True)
        self.c.toggle(False)
        trap, bow = self.c.book.rows
        self.c.choose(trap)
        with patch("loot_view.QDesktopServices.openUrl", return_value=True) as opener:
            self.c.open_market(trap)
            self.c.open_market(bow)
            opener.assert_called_once()
        d = loot_view.PriceDialog(self.w, trap, LEAGUE)
        d.prices.setPlainText("7 8 40")
        d.save()
        assert d.offer is not None
        self.assertEqual(d.offer.start, 8)
        trap.offer = d.offer
        self.assertIn("8 Exalted", self.c.plan(trap).title)
        self.c.copy()
        self.assertIn("Example Tool", self.clip.setText.call_args.args[0])
        self.c.choose(bow)
        self.clip.text.return_value = FINAL
        self.c.paste(bow)
        assert self.c.selected is not None
        self.assertIn("243.35", self.c.selected.change)
        self.c.compare(self.c.selected)
        self.assertEqual(self.w.page, 3)
        self.assertFalse(self.w.s.items)
        with self.log.open("ab") as log:
            log.write(LOGIN + level("Other", 35))
        self.w.poll()
        self.assertFalse(self.c.book.rows)
        self.assertIsNone(self.c.selected)

    def test_manual_offer_is_tied_to_one_current_item_and_expires(self):
        w = self.w
        w.inspect(ring("Existing", 150), True)
        card = ring("Example", 110) + "\n+34% to Fire Resistance\n+37% to Cold Resistance\n+28 to Strength"
        w.inspect(card)
        result = w.s.comparison()

        def current_plan():
            plan = impact_view.loot_header(w, result)
            assert plan is not None
            return plan

        self.assertEqual(current_plan().kind, "market")

        def accept(d):
            d.prices.setPlainText("5 8 40")
            d.save()
            return d.result()

        with patch.object(loot_view.PriceDialog, "exec", accept):
            self.c.price_current(result)
        self.assertEqual(current_plan().kind, "asking")
        self.assertIn("8 Exalted", current_plan().title)
        self.clip.text.assert_not_called()
        with patch("loot_batch.monotonic", return_value=1e12):
            self.c.expire_quotes()
        self.assertEqual(current_plan().kind, "market")
        w.inspect(card.replace("Example", "New"))
        with patch.object(loot_view.PriceDialog, "exec", side_effect=AssertionError("stale price")):
            self.c.price_current(result)
        self.assertIsNone(self.c.priced)

    def test_only_priority_rows_are_copied_in_original_numbering(self):
        self.c.receive("Item Class: Bad\n" + FINAL + "\n" + TRAP)
        self.w.s.data["loot_t15"] = True
        self.c.toggle(True)
        self.assertEqual([e.number for e in self.c.visible()], [1, 3])
        self.c.copy()
        text = self.clip.setText.call_args.args[0]
        self.assertIn("Example Tool", text)
        self.assertNotIn("Example Core", text)
        self.assertNotIn("Item Class: Bad", text)
        self.assertEqual([r.number for r in self.c.book.rows], [1, 2, 3])

    def test_short_f3_and_manual_series_never_save_the_kit(self):
        w = self.w
        w.inspect(TRAP)
        self.assertEqual(w.page, loot_view.PAGE)
        self.assertEqual(w.overlay.kind, "batch")
        self.c.start()
        self.c.add(BOW)
        self.assertTrue(self.c.active)
        self.assertEqual(len(self.c.book.rows), 2)
        w.shortcut("save")
        self.assertFalse(self.c.active)
        self.assertFalse(w.s.items)
        self.c.change()
        self.c.change(True)
        w.s.data["quick_loot"] = True
        w.inspect(FINAL, expected_context=w.s.context)
        settle()
        self.assertEqual(len(self.c.book.rows), 3)
        self.assertFalse(w.s.items)
        self.assertIsNone(w.s.candidate)
