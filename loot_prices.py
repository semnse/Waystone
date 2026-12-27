"""Bounded, on-demand category fetches. No item, player name or account sent to the service."""

import json
import time
from dataclasses import dataclass
from datetime import UTC
from email.utils import parsedate_to_datetime
from functools import lru_cache
from http.client import HTTPException
from pathlib import Path
from queue import SimpleQueue
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from PySide6.QtCore import QTimer

import character_file
import equipment_link
import loot_market
import pob_sync

ROOT = "https://poe.ninja/poe2/api/economy/"
CONTACT = "Waystone/2.7 (+https://github.com/semnse/Waystone/issues)"
FRESH = 3600
COOLDOWN = 300


@lru_cache(maxsize=8)
def _bound_league(path, identity, name, stamp):
    file = Path(path)
    if file.name.casefold() != "poe_api_response.json":
        return ""
    data = equipment_link.read_stable(file, stamp)
    char, player, league, _ = character_file.read_character(data)
    if (
        not char.get("id")
        or char.get("realm") != "poe2"
        or player.casefold() != name
        or pob_sync.digest([name, char["id"], league, "poe2"]) != identity
    ):
        return ""
    return loot_market.trade_league(league)


def league_for(s):
    link = s.player.get(pob_sync.KEY)
    if not isinstance(link, dict) or not link.get("path") or s.awaiting_hero or not s.context[0]:
        return ""
    try:
        if link.get("owner") != pob_sync._owner(s):
            return ""
        return _bound_league(
            link["path"],
            link["identity"],
            s.context[0].casefold(),
            equipment_link._snapshot(Path(link["path"])),
        )
    except (OSError, TypeError, ValueError, KeyError, AttributeError, RecursionError):
        return ""


class _Direct(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class Snapshot:
    data: object
    checked: float
    etag: str = ""

    def fresh(self):
        return 0 <= time.time() - self.checked < FRESH


def read(url, old=None):
    headers = {"User-Agent": CONTACT, "Accept": "application/json"}
    if old and old.etag:
        headers["If-None-Match"] = old.etag
    try:
        with build_opener(_Direct).open(Request(url, headers=headers), timeout=5) as reply:
            if reply.status != 200:
                raise ValueError("Unexpected status")
            body = reply.read(4 * 1024 * 1024 + 1)
            if len(body) > 4 * 1024 * 1024:
                raise ValueError("Overview too large")
            data = json.loads(body)
            response = reply.headers
    except HTTPError as exc:
        with exc:
            if exc.code != 304 or not old or not old.etag:
                raise
            data, response = old.data, exc.headers
    now = time.time()
    date = parsedate_to_datetime(response["Date"])
    if date.tzinfo is None:
        date = date.replace(tzinfo=UTC)
    checked = min(now - max(0, int(response.get("Age", "0"))), date.timestamp())
    snapshot = Snapshot(data, checked, response.get("ETag", ""))
    if not snapshot.fresh():
        raise ValueError("Old response")
    return snapshot


def fetch(league, category, leagues=None, old=None):
    if not leagues or not leagues.fresh():
        leagues = read(ROOT + "leagues", leagues)
    if not isinstance(leagues.data, list) or not any(
        isinstance(l, dict) and l.get("id") == league for l in leagues.data
    ):
        return leagues, None
    url = ROOT + "stash/current/item/overview?" + urlencode({"league": league, "type": category})
    result = read(url, old)
    if not isinstance(result.data, dict) or not isinstance(result.data.get("lines"), list):
        raise TypeError("No prices")
    return leagues, result


def _worker(queue, key, leagues, old):
    try:
        leagues, snapshot = fetch(key[0], key[1], leagues, old)
    except (HTTPException, OSError, ValueError, TypeError, OverflowError, RecursionError, IndexError):
        # A failed, malformed or late public estimate cannot block local comparisons.
        snapshot = None
    queue.put((key, leagues, snapshot))


class Prices:
    def __init__(self, window):
        self.window = window
        self.timer = QTimer(window)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.poll)
        self.queue = SimpleQueue()
        self.league = ""
        self.leagues = None
        self.cache = {}
        self.retry = {}
        self.pending = None

    def sync(self):
        s = self.window.s
        self.league = league_for(s) if s.candidate or self.window.drops.book.rows else ""
        if (
            not s.candidate
            or not self.league
            or self.pending
            or self.window.testing
            or not s.data.get("loot_prices", True)
            or not s.candidate["identified"]
        ):
            return
        group = loot_market.category(s.candidate)
        if not group:
            return
        key = (self.league, group)
        old = self.cache.get(key)
        if old and old.fresh() or self.retry.get(key, 0) > time.monotonic():
            return
        self.pending = key
        Thread(target=_worker, args=(self.queue, key, self.leagues, old), daemon=True).start()
        self.timer.start()

    def poll(self):
        if self.queue.empty():
            return
        key, self.leagues, snapshot = self.queue.get()
        self.timer.stop()
        self.pending = None
        if snapshot:
            self.cache[key] = snapshot
        else:
            self.retry[key] = time.monotonic() + COOLDOWN
        # Re-evaluate the current card by name, version and league. Never publish a
        # reply as the price of the item that happens to be selected now.
        if self.window.s.candidate:
            self.window.refresh_screen()

    def lookup(self, item):
        if not self.window.s.data.get("loot_prices", True):
            return None
        snapshot = self.cache.get((self.league, loot_market.category(item)))
        if not snapshot or not snapshot.fresh():
            return None
        return loot_market.quote(item, snapshot.data)
