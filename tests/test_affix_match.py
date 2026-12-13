"""Synthetic PoB2-style catalogs. No game, network or downloaded data needed."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from affix_match import Index


def mod(code, level, *lines, **options):
    return {
        "pool": "item",
        "id": code,
        "group": "life",
        "type": "Prefix",
        "affix": code,
        "statOrder": [1048],
        "level": level,
        "lines": list(lines),
        "weightKey": ["default"],
        "weightVal": [1],
        **options,
    }


def make(*mods, **opts):
    return Index(
        {
            "bases": {
                "Ring": ["ring"],
                "Ruby Ring": ["ring", "ruby"],
                "Rugged Boots": ["armour", "boots", "str_armour"],
                "Steel Plate": ["armour", "body_armour", "str_armour"],
                "Life Flask": ["flask", "life_flask"],
                "Fire Charm": ["flask", "utility_flask"],
                "Ruby": ["jewel"],
            },
            "mods": mods,
            **opts,
        }
    )


def card(base="Rugged Boots", level=38, **kwargs):
    return {"base": base, "item_level": level, "rarity": "rare", **kwargs}


def life():
    return [
        mod("Faint", 1, "+(10-19) to maximum Life"),
        mod("Strong", 38, "+(80-99) to maximum Life"),
        mod("Great", 46, "+(100-119) to maximum Life"),
        mod(
            "Grand",
            55,
            "+(120-149) to maximum Life",
            weightKey=["boots", "str_armour", "default"],
            weightVal=[0, 1, 0],
        ),
    ]


class IndexTests(unittest.TestCase):
    def test_full_family_defines_rank_not_item_level(self):
        index = make(*life())
        (row,) = index.match(card(), ["+85 to maximum Life"])
        self.assertEqual((row["status"], row["tier"], row["values"]), ("matched", 2, [85]))
        self.assertEqual((row["low"], row["high"], row["room"]), ([80], [99], [14]))
        self.assertEqual((row["next"]["level"], row["next_allowed"]), (46, False))
        self.assertEqual((row["top"]["id"], row["best"]["id"]), ("Great", "Strong"))
        (later,) = index.match(card(level=46), ["+85 to maximum Life"])
        self.assertEqual((later["tier"], later["next_allowed"], later["best"]["tier"]), (2, True, 1))
        (top,) = index.match(card(level=46), ["+119 to maximum Life"])
        self.assertEqual((top["tier"], top["room"], top["next"], top["next_allowed"]), (1, [0], None, None))

    def test_first_matching_zero_excludes_mod_and_changes_the_top_for_boots(self):
        index = make(*life())
        boots = index.available("Rugged Boots")
        plate = index.available("Steel Plate")
        self.assertEqual([m["id"] for m in boots], ["Great", "Strong", "Faint"])
        self.assertEqual([m["id"] for m in plate], ["Grand", "Great", "Strong", "Faint"])
        self.assertEqual(index.family("Rugged Boots", plate[0]), [])
        self.assertEqual(index.family("Steel Plate", boots[0]), plate)
        self.assertEqual(index.match(card("Steel Plate"), ["+85 to maximum Life"])[0]["tier"], 3)

    def test_minimum_item_level_uses_item_level_not_character_requirement(self):
        index = make(*life())
        for ilvl in (0, None, True, 37):
            (row,) = index.match(card() | {"item_level": ilvl, "level": 90}, ["+85 to maximum Life"])
            self.assertEqual(row["status"], "unknown")
            self.assertIsNone(row["tier"])
        self.assertEqual(index.match(card(level=38) | {"level": 5}, ["+85 to maximum Life"])[0]["tier"], 2)

    def test_eligibility_never_guesses_missing_weights_or_ignores_multiplier(self):
        index = make(
            mod("No tags", 1, "1 Life", weightKey=[], weightVal=[]),
            mod("Blocked", 1, "2 Life", weightMultiplierKey=["boots"], weightMultiplierVal=[0]),
        )
        self.assertFalse(index.available("Rugged Boots"))
        self.assertEqual(len(index.available("Steel Plate")), 1)

    def test_duplicates_and_unknown_or_mismatched_bases(self):
        index = make(*life(), baseVariants={"Rugged Boots": [{"tags": ["boots"]}, {"tags": ["str_armour"]}]})
        for item in (card(), card("Unlisted"), card("Steel Plate", kind="ring")):
            self.assertIsNone(index.match(item, ["+85 to maximum Life"])[0]["tier"])
        self.assertEqual(index.resolve_base("Swift Ruby Ring of Light"), "Ruby Ring")
        self.assertEqual(index.resolve_base("Ruby Ring and Life Flask"), "")
        self.assertEqual(index.resolve_base("Brightest"), "")
        self.assertFalse(index.available("Missing"))
        self.assertFalse(index.family("Missing", life()[0]))

    def test_stat_order_not_shared_exclusion_group_defines_the_ladder(self):
        index = make(
            mod("A", 1, "+(1-3) to Life", group="same", statOrder=[3.1]),
            mod("B", 20, "+(4-8) to Life", group="other", statOrder=[3.1]),
            mod("C", 30, "+(10-20) to Mana", group="same", statOrder=[3.2]),
        )
        self.assertEqual(index.match(card(), ["+2 to Life"])[0]["tier"], 2)
        (single,) = index.match(card(), ["+13 to Mana"])
        self.assertEqual(single["status"], "matched")
        self.assertIsNone(single["tier"])
        self.assertIsNone(single["next"])

    def test_hidden_base_variant_cannot_make_an_ambiguous_roll_look_unique(self):
        index = make(
            *life(),
            mod(
                "extra", 20, "+(80-89) to maximum Life", statOrder=[777], weightKey=["hidden"], weightVal=[1]
            ),
            baseVariants={"Ring": [{"tags": ["ring"]}, {"tags": ["ring", "hidden"]}]},
        )
        (row,) = index.match(card("Ring"), ["+85 to maximum Life"])
        self.assertEqual(row["status"], "ambiguous")
        self.assertIsNone(row["tier"])
        self.assertEqual(index.match(card("Ring"), ["+90 to maximum Life"])[0]["status"], "matched")

    def test_overlaps_need_affix_tier_or_exact_roll_range(self):
        index = make(mod("Faint", 1, "+(5-10) to Life"), mod("Strong", 20, "+(9-15) to Life"))
        (row,) = index.match(card(), ["+9 to Life"])
        self.assertEqual((row["status"], len(row["candidates"])), ("ambiguous", 2))
        for line, hint in (
            ("+9(9-15) to Life", {}),
            ("+9 to Life", {"name": "Strong", "kind": "prefix"}),
            ("+9 to Life", {"tier": 1}),
        ):
            (row,) = index.match(card(), [line], [hint])
            self.assertEqual(row["tier"], 1)
        for line, hint in (
            ("+9(4-10) to Life", {}),
            ("+9 to Life", {"type": "Suffix"}),
            ("+9 to Life", {"name": "Strong", "tier": 2}),
        ):
            self.assertIsNone(index.match(card(), [line], [hint])[0]["tier"])
        magic = card("Strong Rugged Boots", rarity="magic")
        self.assertEqual(index.match(magic, ["+9 to Life"])[0]["tier"], 1)

    def test_flasks_charms_and_jewels_do_not_borrow_default_weights_or_ids(self):
        index = make(
            mod("a", 1, "(10-15)% more Charges", pool="flask"),
            mod("b", 10, "(16-20)% more Charges", pool="flask"),
            mod("a", 1, "(10-15)% more Charges", pool="charm"),
            mod("b", 10, "(16-20)% more Charges", pool="charm"),
            mod("c", 20, "(21-25)% more Charges", pool="charm"),
            mod("a", 1, "(10-15)% more Charges", pool="jewel"),
            mod("b", 10, "(16-20)% more Charges", pool="jewel"),
        )
        for base, pool, rank in (
            ("Prudent Life Flask", "flask", 2),
            ("Bright Fire Charm", "charm", 3),
            ("Ruby", "jewel", None),
        ):
            (row,) = index.match(card(base, rarity="magic"), ["14% more Charges"])
            self.assertEqual((row["mod"]["pool"], row["tier"]), (pool, rank))
        self.assertFalse(index.available("Ring"))

    def test_hybrid_requires_all_lines_and_keeps_component_indexes(self):
        index = make(
            mod("a", 1, "(5-10)% increased Armour", "+(6-8) to Life", statOrder=[1, 2]),
            mod("b", 20, "(11-15)% increased Armour", "+(9-14) to Life", statOrder=[1, 2]),
        )
        lines = ["+10 to Life", "13% increased Armour"]
        rows = index.match(card(), lines)
        self.assertEqual([(r["tier"], r["line_index"]) for r in rows], [(1, 1), (1, 0)])
        self.assertEqual([r["room"] for r in rows], [[4], [2]])
        for forms in (lines[:1], [lines[0], "7% increased Armour"], [lines[0], lines[0], lines[1]]):
            self.assertTrue(all(r["status"] != "matched" for r in index.match(card(), forms)))
        missing = index.match(card(), lines, [{"block": 1}, {"block": 2}])
        self.assertTrue(all(r["status"] == "ambiguous" for r in missing))

    def test_explicit_blocks_resolve_hybrid_overlapping_a_single_modifier(self):
        index = make(
            mod("hybrid", 1, "(5-10)% increased Armour", "+(6-8) to Life", statOrder=[1, 2]),
            mod("flat", 1, "+(6-8) to Life", statOrder=[2]),
        )
        lines = ["+8 to Life", "7% increased Armour"]
        self.assertEqual([r["status"] for r in index.match(card(), lines)], ["ambiguous", "ambiguous"])
        rows = index.match(card(), lines, [{"block": 1}, {"block": 1}])
        self.assertTrue(all(r["mod"]["id"] == "hybrid" for r in rows))

    def test_same_group_cannot_be_ranked_twice(self):
        rows = make(*life()).match(card(), ["+13 to maximum Life", "+83 to maximum Life"])
        self.assertTrue(all(r["status"] == "ambiguous" and not r["tier"] for r in rows))

    def test_merged_life_and_armour_totals_need_explicit_blocks(self):
        index = make(
            mod("flat", 16, "+(30-39) to maximum Life"),
            mod("flat2", 24, "+(40-59) to maximum Life"),
            mod("armour", 1, "(20-30)% increased Armour", group="armour", statOrder=[847]),
            mod(
                "hybrid",
                33,
                "(21-26)% increased Armour",
                "+(20-25) to maximum Life",
                group="hybrid",
                statOrder=[847, 1048],
            ),
        )
        lines = ["+52 to maximum Life", "23% increased Armour"]
        raw = index.match(card(level=36), lines)
        self.assertTrue(all(row["status"] == "ambiguous" for row in raw))
        full = index.match(card(level=36), lines, [{"block": 1}, {"block": 2}])
        self.assertEqual([row["mod"]["id"] for row in full], ["flat2", "armour"])
        early = index.match(card(level=30), lines)
        self.assertTrue(all(row["status"] == "matched" for row in early))
        separate = index.match(card(level=36), ["+52(40-59) to maximum Life", lines[1]])
        self.assertEqual(separate[0]["status"], "matched")

    def test_missing_stat_order_keeps_unrelated_shapes_apart(self):
        index = make(
            mod("a", 1, "+10 Life", statOrder=[]),
            mod("b", 8, "+20 Life", statOrder=[]),
            mod("c", 9, "+20 Mana", statOrder=[]),
        )
        self.assertEqual(index.match(card(), ["+10 Life"])[0]["tier"], 2)
        self.assertIsNone(index.match(card(), ["+20 Mana"])[0]["tier"])

    def test_base_level_rechecked_when_restoring_a_saved_component(self):
        index = make(*life(), baseVariants={"Ring": [{"level": 45, "tags": ["ring"]}]})
        self.assertEqual(index.match(card("Ring", 38), ["+85 to maximum Life"])[0]["status"], "unknown")
        self.assertIsNone(index.restore("Ring", "item", "Strong", 0, [85], 38))
        self.assertIsNotNone(index.restore("Ring", "item", "Strong", 0, [85], 45))

    def test_multi_number_damage_negative_ranges_decimals_and_fixed_values(self):
        index = make(
            mod("roll", 1, "Adds (4-7) to (10-18) Fire Damage"),
            mod(
                "timed",
                1,
                "(-10--5)% for (1.2-2.5) seconds every 4 seconds",
                group="duration",
                statOrder=[99],
            ),
        )
        hit, timed = index.match(
            card(), ["Adds 5(4-7) to 12(10-18) Fire Damage", "-6% for 2,1 seconds every 4 seconds"]
        )
        self.assertEqual((hit["values"], hit["room"]), ([5, 12], [2, 6]))
        self.assertEqual((timed["values"], timed["room"]), ([-6, 2.1, 4], [1, 0.4, 0]))
        for text in (
            "Adds 5 to 19 Fire Damage",
            "Adds 4 to 10 Fire Damage while moving",
            "Adds (4-7) to (10-18) Fire Damage",
            "-6% for 2.1 seconds every 5 seconds",
        ):
            self.assertEqual(index.match(card(), [text])[0]["status"], "unknown")

    def test_special_markers_and_base_implicits_never_inherit_ordinary_tiers(self):
        index = make(
            *life(),
            mod("stone", 1, "+85 to maximum Life", pool="rune", slot="boots"),
            baseImplicits={"Ruby Ring": ["+(70-100) to maximum Life"]},
        )
        ordinary = "+85 to maximum Life"
        for kind in ("rune", "implicit", "enchant", "corrupted", "desecrated", "fractured"):
            (row,) = index.match(card(), [ordinary + " (" + kind + ")"])
            self.assertEqual(row["status"], "special")
            self.assertIsNone(row["tier"])
        (special,) = index.match(card(), [ordinary], [{"kind": "rune"}])
        self.assertEqual(special["mod"]["id"], "stone")
        self.assertFalse(any(m["pool"] == "rune" for m in index.available("Steel Plate", True)))
        self.assertEqual(index.match(card("Ruby Ring"), [ordinary])[0]["status"], "ambiguous")
        (explicit,) = index.match(card("Ruby Ring"), [ordinary], [{"kind": "explicit"}])
        self.assertEqual(explicit["status"], "matched")
        for extra in ({"rarity": "unique"}, {"identified": False}, {"corrupted": True}):
            self.assertEqual(index.match(card() | extra, [ordinary])[0]["status"], "special")
        self.assertEqual(
            index.match(card(), [ordinary], [{"kind": "prefix", "desecrated": True}])[0]["status"], "special"
        )

    def test_no_arbitrary_tier_for_equal_levels(self):
        index = make(mod("a", 1, "+10 Life"), mod("b", 1, "+20 Life"))
        (row,) = index.match(card(), ["+10 Life"])
        self.assertIsNone(row["tier"])
        self.assertIsNone(row["top"])
        self.assertIsNone(row["next"])

    def test_restore_rechecks_identity_level_range_index_and_shape(self):
        index = make(*life())
        (row,) = index.match(card(), ["+85 to maximum Life"])
        values = ["Rugged Boots", "item", "Strong", 0, [85], 38]
        self.assertEqual(index.restore(*values), row)
        for i, invalid in (
            (0, "Unknown"),
            (1, "flask"),
            (2, "Missing"),
            (3, -1),
            (3, True),
            (3, 1),
            (4, [100]),
            (4, [True]),
            (4, [float("nan")]),
            (4, [10**500]),
            (4, [85, 85]),
            (5, 37),
            (5, False),
        ):
            args = values.copy()
            args[i] = invalid
            self.assertIsNone(index.restore(*args))
        self.assertIsNone(index.restore("Rugged Boots", "item", "Grand", 0, [132], 82))

    def test_inputs_are_unchanged_and_bad_hint_alignment_is_rejected(self):
        catalog = {"mods": life(), "bases": {"Ring": ["ring"]}}
        item = card("Ring")
        lines = ["+85 to maximum Life"]
        hints = [{"type": "Prefix", "name": "Strong"}]
        original = deepcopy((catalog, item, lines, hints))
        index = Index(catalog)
        index.match(item, lines, hints)
        self.assertEqual((catalog, item, lines, hints), original)
        with self.assertRaises(ValueError):
            index.match(item, lines, [])


if __name__ == "__main__":
    unittest.main()
