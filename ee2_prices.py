"""One explicit price-check gesture -> a quote via the user's running EE2 app."""

import math
from queue import SimpleQueue
from threading import Event, Thread
from time import monotonic

from PySide6.QtCore import QTimer

import ee2_client
import loot
import loot_batch
import loot_prices
import pob_sync

SETTING = "trade_exchange"
LOOKING = "Ищу цену в Exchange…"
INTERVAL = 5
DEADLINE = 15
REUSE = 120


def _worker(queue, query, cancelled):
    # Never pass response bodies, raw seller names or server errors to the UI.
    try:
        offer, delay = ee2_client.lookup(query, cancelled)
        result = offer, "", delay
    except ee2_client.ExchangeError as error:
        result = None, str(error), error.delay
    except (
        OSError,
        TypeError,
        KeyError,
        ValueError,
        OverflowError,
        AttributeError,
        RuntimeError,
        RecursionError,
    ):
        result = None, ee2_client.UNAVAILABLE, 10
    queue.put((cancelled, result))


class Exchange:
    def __init__(self, window):
        self.window = window
        self.timer = QTimer(window)
        self.timer.setInterval(80)
        self.timer.timeout.connect(self.poll)
        self.queue = SimpleQueue()
        self.busy: Event | None = None
        self.queued: ee2_client.Search | None = None
        self.until = 0.0
        self.deadline = 0.0
        self.allowed = 0.0
        self.last = None
        self.target = None
        self.selected = None
        self.context = None
        self.league = ""
        self.message = ""
        self.load = None if window.testing else self._run

    def _run(self, query, stop):
        Thread(target=_worker, args=(self.queue, query, stop), daemon=True).start()

    def clear(self):
        self.queued = None
        if self.busy:
            self.busy.set()
        else:
            self.timer.stop()
        self.target = None
        self.selected = None
        self.message = ""
        self.context = None
        self.league = ""

    def reset(self):
        self.clear()
        self.last = None
        drops = self.window.drops
        for entry in [*drops.book.rows, *(drops.book.undo or []), drops.priced]:
            if entry and entry.offer and entry.offer.automatic:
                entry.offer = None

    def close(self):
        self.clear()
        self.timer.stop()

    def _valid(self):
        w = self.window
        if (
            not self.target
            or self.context != w.s.context
            or w.s.awaiting_hero
            or not w.s.data.get(SETTING)
            or w.prices.league != self.league
        ):
            return False
        if self.selected:
            return (
                self.selected.item is self.target
                and w.drops.selected is self.selected
                and any(row is self.selected for row in w.drops.book.rows)
            )
        return self.target is w.s.candidate

    def status(self, item):
        if self.message and item is self.target and self._valid():
            return self.message
        return ""

    def check(self, entry=None):
        """Only called directly by the comparison key, never by a repaint or timer."""
        self.clear()
        w = self.window
        if not w.s.data.get(SETTING) or w.s.awaiting_hero or self.load is None:
            return
        item = entry.item if entry else w.s.candidate
        if not item or item["rarity"] not in ("rare", "unique") or not item["identified"]:
            return
        self.target = item
        self.context = w.s.context
        self.selected = entry
        self.league = w.prices.league
        if not self._valid():
            return
        try:
            search = ee2_client.prepare(item, self.league)
        except ee2_client.ExchangeError as error:
            self._display(None, str(error))
            return
        now = monotonic()
        self.fingerprint = pob_sync.digest(item)
        if self.last:
            context, previous, card, old = self.last
            if (
                context == self.context
                and previous == search
                and card == self.fingerprint
                and 0 <= now - old.at < REUSE
            ):
                self._display(old, "")
                return
        if self.busy or now < self.allowed <= now + INTERVAL:
            # A brief rate-limit wait for the latest explicit gesture. Never
            # replay a query, accumulate a batch, or retry a rejected request.
            self.queued = search
            self.until = now + INTERVAL + 1
            self._display(None, LOOKING)
            self.timer.start()
            return
        self._dispatch(search)

    def _dispatch(self, search):
        now = monotonic()
        if self.load is None or not self._valid():
            return
        if now < self.allowed:
            seconds = max(1, math.ceil(self.allowed - now))
            self._display(None, f"Повтори проверку через {seconds} с.")
            return
        stop = Event()
        self.busy = stop
        self.deadline = now + DEADLINE
        self.allowed = now + INTERVAL
        self.pending = search
        self._display(None, LOOKING)
        self.timer.start()
        try:
            self.load(search, stop)
        except (OSError, RuntimeError):
            self.queue.put((stop, (None, ee2_client.UNAVAILABLE, 10)))

    def _display(self, offer, message):
        if not self._valid():
            return
        w = self.window
        self.message = message
        row = self.selected
        if offer:
            if row is None:
                row = loot_batch.Entry(0, "", self.target)
                w.drops.priced = row
            row.offer = offer
            w.drops.expiry.start()
        if self.selected and self.target and w.overlay.kind == "batch":
            plan = w.drops.plan(self.selected)
            w.overlay.notice(
                f"{plan.title}\n{self.target['name']}  ·  {plan.reason}", "neutral", kind="batch"
            )
        if not self.selected and w.overlay.kind == "comparison":
            w.overlay.compare()
        w.refresh_screen()

    def poll(self):
        if self.queued is not None and not self.busy:
            now = monotonic()
            if now < self.allowed <= self.until:
                return
            search, self.queued = self.queued, None
            self.timer.stop()
            w = self.window
            if (
                not self._valid()
                or not w.player_ready()
                or not self._valid()
                or loot_prices.league_for(w.s) != self.league
            ):
                self.clear()
                w.refresh_screen()
                return
            if now > self.until:
                self._display(None, "Проверка устарела. Повтори по клавише.")
                return
            self._dispatch(search)
            return
        if self.queue.empty():
            if self.busy is None or monotonic() < self.deadline:
                return
            if not self.busy.is_set():
                self._display(None, "Exchange не ответил вовремя.")
            self.busy.set()
            self.busy = None
            if self.queued is None:
                self.timer.stop()
            return
        stop, (offer, error, delay) = self.queue.get()
        self.allowed = max(self.allowed, monotonic() + delay)
        if self.busy is not stop:
            return
        if self.queued is None:
            self.timer.stop()
        self.busy = None
        if stop.is_set() or not self._valid():
            return
        if monotonic() >= self.deadline:
            self._display(None, "Exchange не ответил вовремя.")
            return
        w = self.window
        if not w.player_ready() or not self._valid() or loot_prices.league_for(w.s) != self.league:
            self.clear()
            w.refresh_screen()
            return
        if offer is not None:
            self.last = self.context, self.pending, self.fingerprint, offer
        self._display(offer, error)

    def decorate(self, item, plan):
        """Show the market beside a build upgrade; never tell the user to sell a worn item."""
        w = self.window
        current = w.drops.priced
        price = current.quote(w.prices.league) if current and current.item is item else None
        if plan.kind == "identify":
            return plan
        if price and (price.automatic or plan.kind == "market"):
            if plan.kind in ("equip", "other", "guide", "worn") or loot_batch.possible_worn(item, w.s.items):
                return loot.Plan(
                    plan.kind,
                    plan.title,
                    f"Ориентир рынка · {price.start:f} {price.currency} · {price.count} цен",
                )
            return loot.Plan("asking", price.line(), price.evidence())
        status = self.status(item)
        if not status or plan.kind == "sell":
            return plan
        if plan.kind in ("equip", "other", "guide", "worn"):
            return loot.Plan(plan.kind, plan.title, status)
        if status == LOOKING:
            return loot.Plan("loading", LOOKING, "Сравниваю объявления по свойствам")
        return loot.Plan("unpriced", "Нет надёжной цены", status)
