"""Автономные проверки дерева. В тестах не запрашиваются GitHub и профиль игрока."""

import gzip
import hashlib
import json
import runpy
import sys
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import tree_source as tree


class StoredTree(unittest.TestCase):
    def test_import_and_local_reads_are_offline(self):
        with (
            patch("urllib.request.build_opener") as opener,
            patch("socket.getaddrinfo") as dns,
            patch("socket.socket.connect") as connect,
        ):
            runpy.run_path(str(ROOT / "tree_source.py"))
            runpy.run_path(str(ROOT / "prepare.py"))
            nodes = tree.read_tree(ROOT / "nodes.json.gz")
            opener.assert_not_called()
            dns.assert_not_called()
            connect.assert_not_called()
        self.assertEqual(len(nodes), 5422)
        self.assertIn("rage1", nodes["rage2"]["links"])
        self.assertIn("rage6", nodes["rage1"]["links"])

    def test_compression_level_and_timestamp_may_differ(self):
        raw = gzip.decompress((ROOT / "nodes.json.gz").read_bytes())
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "nodes.json.gz"
            cache.write_bytes(gzip.compress(raw, compresslevel=1, mtime=123))
            self.assertEqual(tree.read_tree(cache), json.loads(raw))

    def test_rejects_corruption_trailing_members_and_expansion_before_json(self):
        good = (ROOT / "nodes.json.gz").read_bytes()
        raw = gzip.decompress(good)
        changed = raw.replace(b"Maximum Rage", b"Maximum RAGE", 1)
        self.assertNotEqual(changed, raw)
        bad = [
            b"",
            b"{}",
            good[:-1],
            good + b"extra",
            good + gzip.compress(b""),
            gzip.compress(changed),
            gzip.compress(b"x" * 8_000_000),
            b"x" * (tree._MAX_PACKED_BYTES + 1),
        ]
        with patch("tree_source.json.loads") as loads:
            for index, data in enumerate(bad):
                with self.subTest(index=index), self.assertRaises(ValueError):
                    tree.decode_tree(data)
            loads.assert_not_called()

    def test_wrong_source_fails_before_parsing(self):
        with patch("tree_source.json.loads") as loads:
            for size in (0, tree.MAX_SOURCE_BYTES - 1, tree.MAX_SOURCE_BYTES, tree.MAX_SOURCE_BYTES + 1):
                with self.subTest(size=size), self.assertRaisesRegex(ValueError, "data.json"):
                    tree.encode_tree(b"x" * size)
            loads.assert_not_called()

    def test_compacts_only_nodes_with_coordinates_and_cleans_markup(self):
        source = {
            "nodes": {
                "10": {
                    "id": "a",
                    "name": "A",
                    "x": 1.1,
                    "y": 3.7,
                    "isNotable": True,
                    "out": ["20"],
                    "stats": ["+2 to [Rage|Maximum Rage]"],
                },
                "20": {"id": "b", "x": 0, "y": 0, "in": ["10"], "classStartIndex": 0},
                "30": {"id": "no_coordinates"},
            }
        }
        expected = {
            "a": {
                "name": "A",
                "stats": ["+2 to Maximum Rage"],
                "links": ["b"],
                "x": 1,
                "y": 4,
                "big": True,
                "special": False,
                "start": False,
            },
            "b": {
                "name": "b",
                "stats": [],
                "links": ["a"],
                "x": 0,
                "y": 0,
                "big": False,
                "special": False,
                "start": True,
            },
        }
        raw = json.dumps(source).encode()
        compact = json.dumps(expected, separators=(",", ":")).encode()
        with patch.multiple(
            tree,
            MAX_SOURCE_BYTES=len(raw),
            _SOURCE_SHA256=hashlib.sha256(raw).hexdigest(),
            _COMPACT_BYTES=len(compact),
            _COMPACT_SHA256=hashlib.sha256(compact).hexdigest(),
        ):
            self.assertEqual(gzip.decompress(tree.encode_tree(raw)), compact)


class RequestedDownload(unittest.TestCase):
    def setUp(self):
        self.opener = MagicMock()
        self.build = self.enterContext(patch("tree_source.build_opener", return_value=self.opener))

    def response(self, url, data):
        response = MagicMock()
        response.__enter__.return_value = response
        response.geturl.return_value = url
        response.status = 200
        response.read.return_value = data
        return response

    def test_single_bounded_https_request_and_no_redirects(self):
        response = self.response(tree.SOURCE_URL, b"export")
        self.opener.open.return_value = response
        with patch("tree_source.encode_tree", return_value=b"packed") as encode:
            self.assertEqual(tree.fetch_tree(), b"packed")
            encode.assert_called_once_with(b"export")
        self.opener.open.assert_called_once_with(tree.SOURCE_URL, timeout=15)
        response.read.assert_called_once_with(tree.MAX_SOURCE_BYTES + 1)
        self.assertEqual(
            tree.SOURCE_URL,
            "https://raw.githubusercontent.com/grindinggear/poe2-skilltree-export/"
            "73854d1d3484e99dac5a4f82f3b6e0ab9ee45c18/data.json",
        )
        handler = self.build.call_args.args[0]()
        self.assertIsNone(handler.redirect_request(None, None, 302, "", {}, "http://example.org/"))

    def test_main_also_requires_the_pinned_digest(self):
        fallback = "https://raw.githubusercontent.com/grindinggear/poe2-skilltree-export/main/data.json"
        error = HTTPError(tree.SOURCE_URL, 404, "missing", Message(), None)
        self.opener.open.side_effect = [error, self.response(fallback, b"x" * tree.MAX_SOURCE_BYTES)]
        with self.assertRaisesRegex(ValueError, "data.json"):
            tree.fetch_tree()
        self.assertEqual(
            [call.args[0] for call in self.opener.open.call_args_list], [tree.SOURCE_URL, fallback]
        )

    def test_rejects_changed_origin_or_invalid_data_without_retry(self):
        for url in (tree.SOURCE_URL, "https://example.org/"):
            self.opener.open.reset_mock()
            response = self.response(url, b"{}")
            self.opener.open.return_value = response
            with self.assertRaises(ValueError):
                tree.fetch_tree()
            self.opener.open.assert_called_once()
            if url != tree.SOURCE_URL:
                response.read.assert_not_called()

    def test_network_failure_and_redirect_do_not_trigger_more_requests(self):
        for error in (TimeoutError(), HTTPError(tree.SOURCE_URL, 302, "moved", Message(), None)):
            self.opener.open.reset_mock()
            self.opener.open.side_effect = error
            with self.assertRaisesRegex(OSError, "GitHub"):
                tree.fetch_tree()
            self.opener.open.assert_called_once()


if __name__ == "__main__":
    unittest.main()
