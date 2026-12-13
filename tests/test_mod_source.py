"""Малые вымышленные таблицы PoB. Без сети, профиля и игровых файлов."""

import hashlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import mod_source as source


def signature(raw):
    return {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def sources():
    result = dict.fromkeys(source._POOLS, b"return {}")
    result["ModItem.lua"] = b"""-- ignored
        return { ["Life1"] = {
            type="Prefix", affix="Test", "+(3-5) to maximum Life", "10% increased Mana",
            statOrder={100, 100.1}, level=8, group="Life", weightKey={"disabled","ring","default"},
            weightVal={0,1,0}, modTags={"life","mana"}, tags={"blocked"}, unscalable=true,
            tradeHashes={ [123] = { "DO NOT DUPLICATE" }, },
        } }"""
    result["ModItemExclusive.lua"] = b"""return { ["Unique1"] = {
        affix="", "Only on a specific item", statOrder={20}, level=1, group="Unique",
        weightKey={}, weightVal={}, modTags={},
    } }"""
    result["ModJewel.lua"] = b"""return { ["JewelRadiusStrike"] = {
        affix="", "+1 to Strength", statOrder={15}, nodeType=2, level=4, group="Example",
        weightKey={"jewel"}, weightVal={1}, modTags={"attribute"},
    } }"""
    result["ModRunes.lua"] = b"""return { ["Special Rune"] = {
        ["wand"] = { type="Rune", localMod=true, levelReq=0, limit=1, bonded={ "Conditional", statOrder={7} } },
        ["weapon"] = { type="Rune", localMod=false, levelReq=4, "Ordinary", statOrder={2} },
    } }"""
    result["Bases/a.lua"] = b"""return function (itemBases)
        itemBases["id3"] = {
            name="Twins", type="Ring", tags={default=true, ring=true, disabled=true},
            hidden=true, implicit="First\\nSecond", implicitModTypes={{"fire"},{}}, req={level=3},
        }
        itemBases["id2"] = {
            name="Twins", type="Ring", tags={default=true, ring=true}, implicit="Second",
            implicitModTypes={}, req={level=5},
        }
        itemBases["id1"] = {
            name="Single", type="Ring", tags={default=true, ring=true}, implicitModTypes={}, req={},
        }
        itemBases["id4"] = {
            name="Tool", type="Staff", subType="Warstaff", weapon={ Min=10, Speed=1.25 },
            tags={default=true, staff=true}, implicitModTypes={}, req={},
        }
    end"""
    result["RenamedBases_1_0.lua"] = b'return { ["Earlier"] = "Single" }'
    result["Essence.lua"] = b'return { ["Essence1"] = { name="Special", mods={ ["Ring"]="Unique1" } } }'
    return result


class Tables(unittest.TestCase):
    def test_pinned_manifest_records_all_source_sizes_and_hashes(self):
        info = source._manifest()
        self.assertEqual((info["commit"], info["version"]), (source.COMMIT, source.VERSION))
        self.assertEqual(len(info["files"]), 41)
        self.assertEqual(sum(v["size"] for v in info["files"].values()), 5_120_984)
        self.assertEqual(info["counts"]["mods"], 11201)
        self.assertEqual(info["counts"]["variants"], 1910)
        for name, spec in info["files"].items():
            self.assertRegex(name, r"^(Bases/)?[A-Za-z0-9_]+\.lua$")
            self.assertRegex(spec["sha256"], r"^[0-9a-f]{64}$")
            self.assertRegex(spec["git_blob"], r"^[0-9a-f]{40}$")

    def test_parser_does_not_accept_expressions_untrusted_fields_or_loops(self):
        for unsafe in (
            b"return { a = call() }",
            b'return { ["x"] = 3 * 5 }',
            b"return {a=1,a=2}",
            b"return { [1] = 2, 3 }",
            b"return {} extra",
            b'return { "unterminated }',
            b"return " + b"{" * 20 + b"}" * 20,
            b"return {a=true",
            b"return " + b" " * 3_000_000,
        ):
            with self.subTest(example=unsafe[:60]), self.assertRaises(ValueError):
                source._Tables(unsafe).parse()
        with self.assertRaises(ValueError):
            source._Tables(b'return function(itemBases) itemBases["x"]={} itemBases["x"]={} end').parse(True)

    def test_group_order_and_ranges_are_preserved_separately_from_trade_metadata(self):
        data = source._compile(sources())
        mod = data["mods"][0]
        self.assertEqual(mod["lines"], ["+(3-5) to maximum Life", "10% increased Mana"])
        self.assertEqual(mod["statOrder"], [100, 100.1])
        self.assertEqual(mod["weightKey"], ["disabled", "ring", "default"])
        self.assertEqual(mod["weightVal"], [0, 1, 0])
        self.assertEqual(mod["tags"], ["blocked"])
        self.assertEqual(mod["modTags"], ["life", "mana"])
        self.assertEqual(
            (mod["type"], mod["affix"], mod["group"], mod["level"]), ("Prefix", "Test", "Life", 8)
        )
        self.assertNotIn("DO NOT DUPLICATE", str(data))
        bad = sources()
        bad["ModItem.lua"] = bad["ModItem.lua"].replace(b"{0,1,0}", b"{1}")
        with self.assertRaisesRegex(ValueError, "весов"):
            source._compile(bad)

    def test_ambiguous_base_tags_do_not_guarantee_a_tier(self):
        data = source._compile(sources())
        self.assertEqual(data["bases"]["Twins"], ["default", "ring"])
        self.assertEqual([x["id"] for x in data["baseVariants"]["Twins"]], ["id2", "id3"])
        self.assertEqual(data["baseImplicits"]["Twins"], ["Second", "First"])
        self.assertEqual(data["baseVariants"]["Tool"][0]["runeSlots"], ["weapon", "quarterstaff"])
        self.assertEqual(data["renamedBases"]["Earlier"], "Single")
        mod = data["mods"][0]
        self.assertEqual(source.eligible_bases(data, mod), ["Single"])
        self.assertEqual(source.eligible_bases(data, mod, 7), [])
        self.assertEqual(source.eligible_bases(data, mod, 8), ["Single"])

    def test_first_weight_wins_including_zero_then_first_multiplier(self):
        mod = {
            "weightKey": ["block", "ring"],
            "weightVal": [0, 3],
            "weightMultiplierKey": ["extra", "ring"],
            "weightMultiplierVal": [25, 50],
        }
        self.assertEqual(source.spawn_weight(mod, ["block", "ring"]), 0)
        self.assertEqual(source.spawn_weight(mod, ["ring"]), 1.5)
        self.assertEqual(source.spawn_weight(mod, ["ring"], ["extra"]), 0.75)
        self.assertEqual(source.spawn_weight(mod, ["ring"], ["extra"], ["extra"]), 1.5)
        self.assertEqual(source.spawn_weight(mod, ["unrelated"]), 0)

    def test_exclusives_runes_and_radius_jewels_are_not_ordinary_rolls(self):
        data = source._compile(sources())
        mods = {m["id"]: m for m in data["mods"]}
        self.assertEqual(source.eligible_bases(data, mods["Unique1"]), [])
        self.assertEqual(mods["Unique1"]["type"], "")
        self.assertEqual(data["essences"]["Essence1"]["mods"]["Ring"], "Unique1")
        wand = mods["Special Rune::wand"]
        self.assertEqual((wand["lines"], wand["bondedLines"]), ([], ["Conditional"]))
        self.assertEqual(wand["bondedStatOrder"], [7])
        self.assertEqual(mods["Special Rune::weapon"]["lines"], ["Ordinary"])
        jewel = mods["JewelRadiusStrike"]
        self.assertEqual(jewel["lines"], ["+1 to Strength"])
        self.assertEqual(
            jewel["displayLines"], ["Notable Passive Skills in Radius also grant +1 to Strength"]
        )


class Reply(io.BytesIO):
    status = 200

    def __init__(self, data, url):
        super().__init__(data)
        self.url = url

    def geturl(self):
        return self.url


class Publication(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / source.CATALOG_NAME
        self.inputs = sources()
        self.catalog = source._compile(self.inputs)
        raw, self.gz = source._encode(self.catalog)
        self.specs = {
            "files": {name: signature(data) for name, data in self.inputs.items()},
            "catalog": signature(raw),
            "gzip": signature(self.gz),
        }

    def test_local_rebuild_rejects_modified_input_and_archive(self):
        for name, raw in self.inputs.items():
            f = self.path.parent / name
            f.parent.mkdir(exist_ok=True)
            f.write_bytes(raw)
        with patch.object(source, "_manifest", return_value=self.specs):
            self.assertEqual(source.build_catalog(self.path.parent, self.path), self.catalog)
            self.assertEqual(source.load_catalog(self.path), self.catalog)
            (self.path.parent / "ModItem.lua").write_bytes(b"return {}")
            with self.assertRaises(ValueError):
                source.build_catalog(self.path.parent, self.path)
            self.assertEqual(self.path.read_bytes(), self.gz)
            self.path.write_bytes(self.gz[:-1] + b"!")
            with self.assertRaises(ValueError):
                source.load_catalog(self.path)

    def test_manual_download_uses_only_pinned_host_and_writes_only_gzip(self):
        def fetch(request, timeout):
            url = request.full_url
            self.assertTrue(url.startswith(source._ORIGIN))
            self.assertIn(source.COMMIT, url)
            self.assertGreater(timeout, 0)
            return Reply(self.inputs[url.removeprefix(source._ORIGIN)], url)

        updates = []
        with (
            patch.object(source, "_manifest", return_value=self.specs),
            patch.object(source, "urlopen", fetch),
        ):
            result = source.download_catalog(self.path, lambda done, total: updates.append((done, total)))
        self.assertEqual(result, self.catalog)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.assertEqual(self.path.read_bytes(), self.gz)
        n = len(self.inputs)
        self.assertEqual(updates, [(i, n) for i in range(1, n + 1)])

    def test_network_error_unexpected_redirect_and_bad_hash_leave_previous_file_alone(self):
        self.path.write_bytes(b"previous")
        for error in (OSError(), Reply(b"bad", "other"), Reply(b"bad", source._ORIGIN + "ModItem.lua")):

            def fetch(_request, timeout, err=error):
                if isinstance(err, OSError):
                    raise err
                return Reply(err.getvalue(), err.url)

            with (
                patch.object(source, "_manifest", return_value=self.specs),
                patch.object(source, "urlopen", fetch),
                self.assertRaises(ValueError),
            ):
                source.download_catalog(self.path)
            self.assertEqual(self.path.read_bytes(), b"previous")

    def test_missing_or_modified_manifest_is_rejected(self):
        with patch.object(source, "MANIFEST_PATH", self.path):
            with self.assertRaises(ValueError):
                source.load_catalog(self.path)
            self.path.write_bytes(b"{}")
            with self.assertRaises(ValueError):
                source.load_catalog(self.path)

    def test_failed_publish_cleans_only_its_own_temp_file(self):
        target = self.path.parent / "existing-folder"
        target.mkdir()
        with self.assertRaises(ValueError):
            source._publish(self.inputs, target, self.specs)
        self.assertEqual(list(self.path.parent.iterdir()), [target])
