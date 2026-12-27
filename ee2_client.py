"""Read-only integration with the running Exiled Exchange 2 desktop client.

The HTTP calls mirror the EE2 v1.0.101 browser client (MIT; see distribution/NOTICES).
One user request, one search and at most one page. No direct web fallback.
"""

import ctypes as c
import json
import os
import re
import socket
import sys
import time
from ctypes import wintypes as wt
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from urllib.parse import quote

import loot_batch
import loot_market

APP = "Exiled Exchange 2"
HOST = "127.0.0.1"
ROUTE = "/proxy/www.pathofexile.com/api/trade2/"
MAX_BYTES = 2 * 1024 * 1024
MISSING = "Запусти Exiled Exchange 2 и повтори проверку."
NO_DATA = "Exchange не вернул подходящие объявления."
UNAVAILABLE = "Нет ответа от Exchange. Проверь его окно."
LIMIT = "Трейд ограничил частоту запросов."
LOGIN = "Трейд недоступен. Проверь вход и поиск в Exiled Exchange 2."


class ExchangeError(Exception):
    def __init__(self, message, delay=0):
        super().__init__(message)
        self.delay = delay


class _Row(c.Structure):
    _fields_ = [(k, wt.DWORD) for k in ("state", "local", "port", "remote", "remote_port", "owner")]


def _owner(pid):
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.ProcessIdToSessionId.argtypes = [wt.DWORD, c.POINTER(wt.DWORD)]
    kernel.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, c.POINTER(wt.DWORD)]
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    session, other = wt.DWORD(), wt.DWORD()
    if (
        not kernel.ProcessIdToSessionId(os.getpid(), c.byref(session))
        or not kernel.ProcessIdToSessionId(pid, c.byref(other))
        or session.value != other.value
    ):
        return False
    proc = kernel.OpenProcess(0x1000, False, pid)
    if not proc:
        return False
    try:
        size = wt.DWORD(32768)
        buf = c.create_unicode_buffer(size.value)
        if not kernel.QueryFullProcessImageNameW(proc, 0, buf, c.byref(size)):
            return False
        path = Path(buf.value)
        if path.name.casefold() != (APP + ".exe").casefold():
            return False
        roots = [Path(p) for var in ("ProgramFiles", "ProgramFiles(x86)") if (p := os.environ.get(var))]
        if root := os.environ.get("LOCALAPPDATA"):
            roots.append(Path(root) / "Programs")
        return any(path == folder / APP / (APP + ".exe") for folder in roots if folder.is_absolute())
    finally:
        kernel.CloseHandle(proc)


@dataclass(frozen=True)
class Local:
    pid: int
    port: int


def running():
    """Identify the app's random IPv4 localhost listener. No probing other ports."""
    if sys.platform != "win32":
        raise ExchangeError(MISSING)
    table = c.WinDLL("iphlpapi").GetExtendedTcpTable
    table.argtypes = [c.c_void_p, c.POINTER(wt.DWORD), wt.BOOL, wt.ULONG, c.c_int, wt.ULONG]
    table.restype = wt.DWORD
    size = wt.DWORD()
    for _ in range(3):
        if size.value > 16 * 1024 * 1024:
            break
        buf = c.create_string_buffer(size.value) if size.value else None
        rc = table(buf, c.byref(size), False, socket.AF_INET, 3, 0)
        if rc == 122:
            continue
        if rc or not buf:
            break
        count = wt.DWORD.from_buffer(buf).value
        offset = c.sizeof(wt.DWORD)
        if offset + c.sizeof(_Row) * count > len(buf):
            break
        ports = set()
        for row in (_Row * count).from_buffer(buf, offset):
            if row.local != int.from_bytes(socket.inet_aton(HOST), "little"):
                continue
            port = socket.ntohs(row.port & 0xFFFF)
            if port > 1023 and _owner(row.owner):
                ports.add(Local(row.owner, port))
        if len(ports) == 1:
            return ports.pop()
        if ports:
            raise ExchangeError("Найдено несколько серверов Exchange. Оставь один экземпляр.")
        break
    raise ExchangeError(MISSING)


def cooldown(headers):
    wait = 0
    value = headers.get("Retry-After", "")
    if value:
        try:
            wait = int(value)
        except ValueError:
            try:
                stamp = parsedate_to_datetime(value)
                wait = (
                    int((stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)).timestamp() - time.time()) + 1
                )
            except (ValueError, TypeError, OverflowError):
                wait = 60
    for rule in headers.get("X-Rate-Limit-Rules", "").split(",")[:8]:
        rule = rule.strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", rule):
            continue
        key = "X-Rate-Limit-" + rule
        for bound, used in zip(headers.get(key, "").split(","), headers.get(key + "-State", "").split(",")):
            try:
                cap, period, _ = map(int, bound.split(":"))
                hits, _, penalty = map(int, used.split(":"))
            except ValueError:
                continue
            wait = max(wait, penalty, period if hits >= cap > 0 else 0)
    return max(wait, 0)


def _call(local, route, payload=None):
    conn = HTTPConnection(HOST, local.port, timeout=6)
    try:
        conn.connect()
        if running() != local:
            raise ExchangeError(MISSING)
        headers = {"Accept": "application/json"}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        conn.request("POST" if payload is not None else "GET", ROUTE + route, body=payload, headers=headers)
        with conn.getresponse() as reply:
            wait = cooldown(reply.headers)
            if reply.status == 429:
                raise ExchangeError(LIMIT, max(60, wait))
            if reply.status in (401, 403):
                raise ExchangeError(LOGIN, max(30, wait))
            if reply.status != 200:
                raise ExchangeError(
                    f"Exchange · ошибка {reply.status}. Проверь поиск в приложении.", max(10, wait)
                )
            raw = reply.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ExchangeError(UNAVAILABLE, wait)
            data = json.loads(raw)
            if not isinstance(data, dict) or data.get("error") or not isinstance(data.get("result"), list):
                raise ExchangeError(NO_DATA, wait)
            return data, wait
    except (HTTPException, OSError, ValueError, RecursionError, OverflowError) as exc:
        raise ExchangeError(UNAVAILABLE, 10) from exc
    finally:
        conn.close()


@dataclass(frozen=True)
class Search:
    league: str
    body: bytes


def prepare(item, league):
    if not loot_market.trade_league(league):
        raise ExchangeError("Для цен нужна торговая лига героя из PoB2.")
    if not item.get("identified"):
        raise ExchangeError("Сначала опознай вещь.")
    if item.get("mirrored") or item["kind"] == "unknown" or item["rarity"] not in ("rare", "unique"):
        raise ExchangeError("Автооценка доступна для опознанных редких и уникальных вещей.")
    query = loot_market.trade_query(item)
    if item["rarity"] == "rare":
        equipment = query["filters"].get("equipment_filters", {}).get("filters", {})
        mods = [f for g in query["stats"] for f in g["filters"]]
        if not mods and not ({"dps", "pdps"} & set(equipment)):
            raise ExchangeError("Не хватает распознанных свойств для оценки.")
    body = json.dumps(
        {"query": query, "sort": {"price": "asc"}}, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()
    return Search(league, body)


def listings(search, stopped):
    """Read the first result page inside the worker. No response is written to disk."""
    if stopped.is_set():
        raise ExchangeError(NO_DATA)
    local = running()
    found, wait = _call(local, "search/" + quote(search.league, safe=""), search.body)
    if stopped.is_set():
        raise ExchangeError(NO_DATA, wait)
    ids = found["result"][:10]
    if not ids:
        raise ExchangeError("Не нашёл аналогов за сутки. Попробуй «Шире».", wait)
    query = found.get("id")
    if (
        not isinstance(query, str)
        or not re.fullmatch("[a-zA-Z0-9_-]{1,2048}", query)
        or not all(isinstance(key, str) and re.fullmatch("[a-zA-Z0-9_-]{1,128}", key) for key in ids)
    ):
        raise ExchangeError(NO_DATA, wait)
    try:
        offers, pause = _call(local, "fetch/" + ",".join(ids) + "?query=" + query)
    except ExchangeError as exc:
        raise ExchangeError(str(exc), max(wait, exc.delay)) from exc
    by_id = {
        row["id"]: row for row in offers["result"] if isinstance(row, dict) and isinstance(row.get("id"), str)
    }
    return [by_id[i] for i in ids if i in by_id], max(wait, pause)


CURRENCY = {
    "exalted": "Exalted Orb",
    "chaos": "Chaos Orb",
    "divine": "Divine Orb",
    "greater-exalted-orb": "Greater Exalted Orb",
    "perfect-exalted-orb": "Perfect Exalted Orb",
    "greater-chaos-orb": "Greater Chaos Orb",
    "perfect-chaos-orb": "Perfect Chaos Orb",
    "alchemy": "Orb of Alchemy",
    "regal": "Regal Orb",
    "annul": "Orb of Annulment",
}


def _valid_price(row, query, league, now):
    if not isinstance(row, dict) or row.get("gone"):
        return None
    item, listing = row.get("item"), row.get("listing")
    if not isinstance(item, dict) or not isinstance(listing, dict):
        return None
    account, price = listing.get("account"), listing.get("price")
    if not isinstance(account, dict) or not isinstance(price, dict):
        return None
    name = account.get("name")
    currency = price.get("currency")
    if (
        not isinstance(name, str)
        or not name.strip()
        or not isinstance(currency, str)
        or currency not in CURRENCY
    ):
        return None
    if item.get("league") != league or item.get("mirrored"):
        return None
    filters = query["filters"]
    kind = filters["type_filters"]["filters"]["rarity"]["option"]
    if str(item.get("rarity")).casefold() != kind:
        return None
    if str(bool(item.get("corrupted"))).lower() != filters["misc_filters"]["filters"]["corrupted"]["option"]:
        return None
    if query.get("type") and item.get("baseType") != query["type"]:
        return None
    if query.get("name") and item.get("name") != query["name"]:
        return None
    try:
        indexed = datetime.fromisoformat(listing["indexed"])
        if indexed.tzinfo is None or not -120 <= now - indexed.timestamp() <= 86400:
            return None
        amount = Decimal(str(price["amount"]))
        if (
            not amount.is_finite()
            or not Decimal("0.01") <= amount <= 999999
            or amount != amount.quantize(Decimal("0.01"))
        ):
            return None
    except (ValueError, KeyError, TypeError, InvalidOperation, OSError, OverflowError):
        return None
    return name.strip().casefold(), currency, amount.normalize()


def estimate(search, rows, now=None):
    """Prefer the first corroborated price near the cheap end of EE2's sorted page."""
    query = json.loads(search.body)["query"]
    wall = time.time() if now is None else now
    seen = set()
    amounts = []
    for row in rows[:10]:
        parsed = _valid_price(row, query, search.league, wall)
        if parsed is None:
            continue
        name, currency, value = parsed
        if name in seen:
            continue
        seen.add(name)
        amounts.append((currency, value))
    if len(amounts) < 2:
        raise ExchangeError("Мало аналогов от разных продавцов. Цену не ставлю.")
    # Don't turn two expensive tail listings into a quote. Amounts in
    # different currencies are never added, compared or implicitly converted.
    for i, (currency, value) in enumerate(amounts[:3]):
        nearby = sorted(v for c, v in amounts[i : i + 4] if c == currency and value <= v <= value * 2)
        if len(nearby) >= 2:
            count = sum(c == currency and nearby[0] <= v <= nearby[0] * 2 for c, v in amounts)
            return loot_batch.Offer(
                nearby[1], nearby[0], CURRENCY[currency], count, time.monotonic(), search.league, True
            )
    raise ExchangeError("Ближайшие цены расходятся. Надёжного ориентира нет.")


def lookup(search, stopped):
    rows, delay = listings(search, stopped)
    try:
        return estimate(search, rows), delay
    except ExchangeError as exc:
        raise ExchangeError(str(exc), max(exc.delay, delay)) from exc
