"""Только подставные ответы в памяти. DNS и сетевые подключения запрещены даже в тестах ошибок."""

import io
import sys
import unittest
import zipfile
from email.message import Message
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import guide_fetch as gf

RAW = "https://raw.githubusercontent.com/author/test/main/pack/"
BUILD = RAW + "Guide.build"
LATEST = "https://github.com/author/test/releases/latest/download/pack.zip"
TAGGED = LATEST.replace("latest/download", "download/v2.1")
ASSET = "https://release-assets.githubusercontent.com/github-production-release-asset/42/ab-cd?sig=HIDDEN"
GIST = "https://gist.githubusercontent.com/author/0123456789abcdef/raw/"
FILE = b'{"name":"Example","description":"Test only"}'
DATE = "Sun, 06 Nov 1994 08:49:37 GMT"


def packet(name="First.build", content=FILE):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, content)
    return stream.getvalue()


class Response(io.BytesIO):
    def __init__(self, status=200, body=FILE, **headers):
        super().__init__(body)
        self.status = status
        self.headers = Message()
        self.reads = 0
        for k, v in headers.items():
            self.headers[k] = v

    def read1(self, size: int | None = -1):
        self.reads += 1
        return super().read1(size)


class Offline(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("DNS")))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.https = self.enterContext(patch.object(gf, "HTTPSConnection"))

    def serve(self, *replies):
        conns = []
        for response in replies:
            conn = MagicMock()
            conn.sock.getpeername.return_value = ("140.82.112.4", 443)
            conn.getresponse.return_value = response
            conns.append(conn)
        self.https.reset_mock()
        self.https.side_effect = conns
        return conns

    def test_canonical_direct_links_include_gist_and_encoded_names(self):
        for url in (BUILD, RAW + "v1/f.zip", TAGGED, LATEST, GIST + "r.build", GIST + "a" * 40 + "/v.build"):
            self.assertEqual(gf.validate(url), url)
        url = RAW + "Гайд 1.BUILD"
        encoded = RAW + "%D0%93%D0%B0%D0%B9%D0%B4%201.BUILD"
        self.assertEqual(gf.validate(url), encoded)
        self.assertEqual(gf.validate(encoded), encoded)
        self.https.assert_not_called()

    def test_invalid_input_never_reaches_transport(self):
        invalid = (
            "",
            "file:///guide.zip",
            "http://github.com/a/b/releases/latest/download/a.zip",
            "https://localhost/demo.build",
            "https://127.0.0.1/r/a/main/a.zip",
            "https://[::1]/r/a/main/a.zip",
            "https://[broken/pack.zip",
            "https://mobalytics.gg/poe-2/builds/something.build",
            "https://www.pathofexile.com/developer/docs/game",
            "https://api.github.com/repos/a/b/contents/b.zip",
            "https://github.com/author/test/blob/main/a.build",
            "https://raw.githubusercontent.com@localhost/author/test/main/a.zip",
            BUILD.replace("https://", "https://user:HIDDEN@"),
            BUILD.replace(".com/", ".com.invalid/"),
            BUILD.replace(".com/", ".com:443/"),
            ASSET,
            BUILD + "?token=HIDDEN",
            BUILD + "#section",
            BUILD + "\n",
            RAW + "foo%2Fbar.zip",
            RAW + "x%5Cfoo.build",
            RAW + "%2e%2e/foo.zip",
            RAW + "%252f.zip",
            RAW + "%FF.build",
            RAW + "foo%00.build",
            RAW + "file:stream.zip",
            RAW + "CON.zip",
            RAW + ".build",
            RAW + "LPT1.old.zip",
            RAW + "index.html",
            RAW + "x" * 256 + ".zip",
            RAW + "😀" * 165 + "/" + "a.zip",
            RAW + ("я" * 105 + "/") * 4 + "a.zip",
            GIST + "guide.html",
            GIST + "private/a.build",
            GIST.replace("/raw/", "/view/") + "a.zip",
            "https://raw.githubusercontent.com/a/b/file.zip",
            RAW.replace("test", "bad name") + "a.zip",
        )
        for value in invalid:
            with self.subTest(index=invalid.index(value)), self.assertRaises(ValueError) as caught:
                gf.fetch(value)
            self.assertNotIn("HIDDEN", str(caught.exception))
        self.https.assert_not_called()

    def test_changed_and_not_modified_preserve_only_safe_validators(self):
        first = Response(200, FILE, **{"ETag": 'W/"abc123"', "Last-Modified": DATE, "Set-Cookie": "HIDDEN"})
        second = Response(304, b"unused", ETag='"updated"')
        a, b = self.serve(first, second)
        result = gf.fetch(RAW + "Этап 1.build")
        self.assertEqual(result["status"], "changed")
        self.assertEqual(result["filename"], "Этап 1.build")
        self.assertEqual(result["data"], FILE)
        self.assertEqual(result["validators"], {"etag": 'W/"abc123"', "last_modified": DATE})
        self.assertNotIn("If-None-Match", a.request.call_args.kwargs["headers"])
        self.assertIn("%20", a.request.call_args.args[1])
        self.assertEqual(a.request.call_args.args[0], "GET")
        unchanged = gf.fetch(RAW + "Этап 1.build", result["validators"])
        self.assertEqual(unchanged["status"], "unchanged")
        self.assertIsNone(unchanged["data"])
        self.assertEqual(unchanged["validators"], {"etag": '"updated"', "last_modified": DATE})
        self.assertEqual(second.reads, 0)
        headers = b.request.call_args.kwargs["headers"]
        self.assertEqual(headers["If-None-Match"], 'W/"abc123"')
        self.assertEqual(headers["If-Modified-Since"], DATE)
        for conn in (a, b):
            conn.close.assert_called_once()
        self.assertTrue(first.closed and second.closed)

    def test_releases_follow_only_the_same_repo_asset_and_never_return_the_address(self):
        payload = packet()
        a, b, c = self.serve(
            Response(302, Location=TAGGED.removeprefix("https://github.com")),
            Response(302, Location=ASSET),
            Response(200, payload, **{"Content-Disposition": "attachment; filename=HIDDEN.exe"}),
        )
        result = gf.fetch(LATEST)
        self.assertEqual(result["data"], payload)
        self.assertEqual(result["filename"], "pack.zip")
        self.assertNotIn("HIDDEN", str(result))
        self.assertEqual(
            [call.args[0] for call in self.https.call_args_list],
            ["github.com", "github.com", "release-assets.githubusercontent.com"],
        )
        self.assertTrue(all(0 < call.kwargs["timeout"] <= 12 for call in self.https.call_args_list))
        for conn in (a, b, c):
            self.assertNotIn("Authorization", conn.request.call_args.kwargs["headers"])
            self.assertNotIn("Cookie", conn.request.call_args.kwargs["headers"])
            conn.close.assert_called_once()

    def test_redirects_never_escape_the_allowlist_or_change_the_requested_filename(self):
        for start, dest in (
            (BUILD, ASSET),
            (GIST + "g.build", TAGGED),
            (LATEST, TAGGED.replace("/test/", "/other/")),
            (LATEST, TAGGED.replace("pack.zip", "other.zip")),
            (TAGGED, TAGGED),
            (LATEST, LATEST),
            (LATEST, ASSET.replace("release-assets", "evil")),
            (LATEST, ASSET.replace("https:", "http:")),
            (LATEST, ASSET.replace("github-production-release-asset", "any")),
            (LATEST, ASSET.replace("https://", "https://user:HIDDEN@")),
            (TAGGED, "//127.0.0.1/secret.zip"),
            (TAGGED, "https://localhost/abc.zip"),
            (LATEST, "https://raw.githubusercontent.com/other/new/main/build.zip"),
        ):
            self.serve(Response(302, Location=dest))
            with self.assertRaises(ValueError) as caught:
                gf.fetch(start)
            self.assertNotIn("HIDDEN", str(caught.exception))
            self.assertEqual(self.https.call_count, 1)
        self.serve(Response(303, Location=ASSET), Response(301, Location=TAGGED))
        with self.assertRaises(ValueError):
            gf.fetch(TAGGED)
        self.assertEqual(self.https.call_count, 2)

    def test_control_characters_and_extra_headers_from_saved_state_are_dropped(self):
        (conn,) = self.serve(Response())
        result = gf.fetch(
            BUILD, {"etag": '"x"\r\nCookie: HIDDEN', "Cookie": "HIDDEN", "last_modified": "bad"}
        )
        headers = conn.request.call_args.kwargs["headers"]
        self.assertEqual(set(headers), {"User-Agent", "Accept-Encoding"})
        self.assertEqual(result["validators"], {})

    def test_conflicting_metadata_is_not_used(self):
        for first, second in (
            (("Location", TAGGED), ("Location", ASSET)),
            (("Content-Length", "1"), ("content-length", "2")),
            (("Transfer-Encoding", "chunked"), ("Content-Length", "1")),
        ):
            reply = Response(302 if first[0] == "Location" else 200)
            for key, val in (first, second):
                reply.headers[key] = val
            self.serve(reply)
            with self.assertRaises(ValueError):
                gf.fetch(LATEST)
            self.assertEqual(self.https.call_count, 1)
            self.assertEqual(reply.reads, 0)

    def test_bad_or_inconsistent_date_is_ignored(self):
        for date in (DATE.replace("Nov", "???"), DATE.replace("Sun", "Mon")):
            (conn,) = self.serve(Response())
            gf.fetch(BUILD, {"last_modified": date, "ETag": '"only-this"'})
            headers = conn.request.call_args.kwargs["headers"]
            self.assertNotIn("If-Modified-Since", headers)
            self.assertEqual(headers["If-None-Match"], '"only-this"')

    def test_limits_and_response_shapes(self):
        huge = Response(200, FILE, **{"Content-Length": str(gf.MAX_BUILD + 1)})
        self.serve(huge)
        with self.assertRaises(ValueError):
            gf.fetch(BUILD)
        self.assertEqual(huge.reads, 0)
        for url, reply in (
            (BUILD, Response(200, b" " * (gf.MAX_BUILD + 1))),
            (BUILD, Response(200, b"[]")),
            (BUILD, Response(200, b"<html></html>")),
            (BUILD, Response(200, FILE, **{"Content-Type": "text/html; charset=UTF-8"})),
            (BUILD, Response(200, FILE, **{"Content-Encoding": "gzip"})),
            (BUILD, Response(200, FILE, **{"Content-Length": "-1"})),
            (BUILD, Response(200, FILE, **{"Content-Length": "999"})),
            (TAGGED, Response(200, FILE)),
            (TAGGED, Response(200, b"PK\x03\x04not-zip")),
            (TAGGED, Response(200, packet("readme.txt"))),
            (TAGGED, Response(200, packet(content=b"a" * (gf.MAX_BUILD + 1)))),
            (TAGGED, Response(200, FILE, **{"Content-Length": str(gf.MAX_ZIP + 1)})),
        ):
            self.serve(reply)
            with self.assertRaises(ValueError):
                gf.fetch(url)
            self.assertTrue(reply.closed)
        exact = FILE.ljust(gf.MAX_BUILD)
        self.serve(Response(200, exact, **{"Content-Length": str(gf.MAX_BUILD)}))
        self.assertEqual(gf.fetch(BUILD)["data"], exact)

    def test_statuses_and_transport_failures_are_sanitized(self):
        for status in (204, 304, 403, 404, 429, 503):
            self.serve(Response(status, b"HIDDEN"))
            with self.assertRaises(ValueError) as caught:
                gf.fetch(BUILD)
            self.assertNotIn("HIDDEN", str(caught.exception))
        for failure in (TimeoutError(ASSET), IncompleteRead(b"HIDDEN"), OSError(ASSET)):
            _, final = self.serve(Response(302, Location=ASSET), Response())
            final.getresponse.side_effect = failure
            with self.assertRaises(ValueError) as caught:
                gf.fetch(TAGGED)
            self.assertNotIn("HIDDEN", str(caught.exception))
            final.close.assert_called_once()

    def test_private_address_peer_is_rejected_before_http_request(self):
        for peer in ("127.0.0.1", "::1", "192.168.0.3", "169.254.0.1", "224.1.2.3"):
            (conn,) = self.serve(Response())
            conn.sock.getpeername.return_value = (peer, 443)
            with self.assertRaises(ValueError):
                gf.fetch(BUILD)
            conn.request.assert_not_called()

    def test_total_read_deadline(self):
        self.serve(Response())
        with patch.object(gf, "monotonic", side_effect=[0, 1, 42]), self.assertRaises(ValueError):
            gf.fetch(BUILD)
        self.serve(Response(302, Location=TAGGED))
        with patch.object(gf, "monotonic", side_effect=[0, 1, 42]), self.assertRaises(ValueError):
            gf.fetch(LATEST)
        self.assertEqual(self.https.call_count, 1)
