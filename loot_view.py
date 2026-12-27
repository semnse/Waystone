"""Opt-in loot collection and a short, local list for one map."""

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QPlainTextEdit,
    QVBoxLayout,
)

import ee2_prices
import journey
import loot
import loot_batch as batch
import loot_market
from design import GOLD, MINT, MUTED, btn, check, frame, line, row, txt
from wardrobe import ManualCopy

PAGE = 7


class Collector(ManualCopy):
    """Reuse the kit's guarded, time-limited Ctrl+C listener, not its slot map."""

    def __init__(self, main):
        super().__init__(main)
        self.book = batch.Batch()
        self.selected = None
        self.focus = False
        self.priced = None
        self.expiry = QTimer(main)
        self.expiry.setInterval(30_000)
        self.expiry.timeout.connect(self.expire_quotes)

    def expire_quotes(self):
        league = self.main.prices.league
        refresh = False
        remaining = False
        for entry in self.book.rows + [self.priced]:
            if entry and entry.offer:
                if entry.quote(league):
                    remaining = True
                else:
                    entry.offer = None
                    refresh = True
        if not remaining:
            self.expiry.stop()
        if refresh:
            self.last = "Обнови цены. Выборка устарела или сменилась лига."
            self.main.refresh_screen()

    def discard(self):
        super().discard()
        self.priced = None
        self.expiry.stop()
        self.book = batch.Batch()
        self.selected = None
        self.focus = False

    def start(self):
        if self.main.kit.active or self.main.s.awaiting_hero:
            return
        self.main.point.cancel()
        super().start()

    def expire(self):
        self.stop()
        self.main.refresh_screen(False)
        self.main.overlay.notice(
            f"Сбор завершён\nВ «Добыче» карточек — {len(self.book.rows)}.", "neutral", kind="batch"
        )

    def add(self, text, second=False):
        if not self.active or self.main.s.awaiting_hero or self.main.s.context != self.context:
            return
        self.receive(text)

    def receive(self, text):
        w = self.main
        if w.overlay.kind == "batch":
            w.overlay.dismiss()
        if self.context != w.s.context:
            self.discard()
            self.context = w.s.context
        try:
            added = self.book.append(text)
        except ValueError as exc:
            self.last = str(exc)
            self.selected = None
        else:
            self.selected = added[-1] if len(added) == 1 else None
            self.focus = False
            self.last = (
                added[-1].item["name"] if self.selected and added[-1].item else f"Добавлено   {len(added)}"
            )
            if any(not r.item for r in added):
                self.last += "   ·   Проверь неполные карточки"
        if w.page == PAGE or not self.active:
            w.refresh_screen()
        else:
            w.overlay.refresh()

    def plan(self, entry):
        w = self.main
        plan = entry.plan(w.s.items, w.prices.league, w.s.data.get("loot_t15", False))
        state = w.exchange.status(entry.item)
        price = entry.quote(w.prices.league)
        if plan.kind == "worn" and price and price.automatic:
            return loot.Plan(
                "worn", plan.title, f"Ориентир рынка · {price.start:f} {price.currency} · {price.count} цен"
            )
        if plan.kind == "worn" and state:
            return loot.Plan("worn", plan.title, state)
        if not state or plan.kind in ("worn", "sell"):
            return plan
        if state == ee2_prices.LOOKING:
            return loot.Plan("market", state, "Сравниваю объявления по свойствам")
        return loot.Plan("market", "Нет надёжной цены", state)

    def quick(self, text, *, check_trade=False):
        self.stop()
        w = self.main
        w.s.clear_candidate()
        w.page = PAGE
        count = len(self.book.rows)
        self.receive(text)
        if len(self.book.rows) == count:
            w.overlay.notice("Сбор приостановлен\n" + self.last, "warn", kind="batch")
        elif self.selected:
            p = self.plan(self.selected)
            label = self.selected.item["name"] if self.selected.item else "Карточка"
            w.overlay.notice(f"{p.title}\n{label}  ·  {p.reason}", "neutral", kind="batch")
            if check_trade and self.selected.item:
                w.exchange.check(self.selected)
        else:
            w.overlay.notice(f"Добыча  ·  {len(self.book.rows)}\n" + self.last, "neutral", kind="batch")

    def review(self):
        self.stop()
        self.main.overlay.dismiss()
        self.main.restore_window(PAGE)

    def show(self, col):
        col.addWidget(txt(f"Добыча   ·   {len(self.book.rows)} / {batch.MAX_ITEMS}", "title", True, MINT))
        if self.last:
            col.addWidget(txt(self.last, "caption", True))
        col.addWidget(row(btn("Разобрать", self.review, "hudAction"), None, btn("Стоп", self.finish, "mini")))

    def finish(self):
        self.stop()
        self.main.refresh_screen()

    def paste(self, entry=None):
        w = self.main
        old = w.s.context
        w.poll()
        if old != w.s.context or w.s.awaiting_hero:
            return
        self.stop()
        raw = QApplication.clipboard().text()
        if entry is None:
            self.receive(raw)
            return
        try:
            self.selected = self.book.replace(entry, raw)
            self.focus = False
            self.last = "После крафта   ·   " + self.selected.change
        except ValueError as e:
            self.last = str(e)
        w.refresh_screen()

    def choose(self, entry):
        self.selected = entry
        self.last = ""
        self.main.refresh_screen(False)

    def change(self, undo=False):
        self.stop()
        if self.main.overlay.kind == "batch":
            self.main.overlay.dismiss()
        if undo:
            self.book.revert()
        else:
            self.book.clear()
        self.selected = None
        self.focus = False
        self.last = ""
        self.main.refresh_screen(False)

    def compare(self, entry):
        if self.live(entry):
            self.stop()
            self.priced = None
            self.main.inspect(entry.text, full=True)
            candidate = self.main.s.candidate
            if candidate and candidate == entry.item and entry.quote(self.main.prices.league):
                self.priced = batch.Entry(0, "", candidate, offer=entry.offer)
                self.expiry.start()
                self.main.refresh_screen()

    def live(self, entry):
        w = self.main
        return (
            w.player_ready()
            and self.context == w.s.context
            and self.selected is entry
            and any(r is entry for r in self.book.rows)
        )

    def open_market(self, entry, wide=False):
        if not self.live(entry):
            return
        url = loot_market.trade_url(entry.item, self.main.prices.league, wide=wide)
        if not url or not QDesktopServices.openUrl(QUrl.fromEncoded(url.encode("ascii"))):
            self.last = "Нет торговой лиги или браузер не открылся."
            self.main.refresh_screen()

    def set_price(self, entry):
        if not self.live(entry):
            return
        self.main.exchange.clear()
        self.stop()
        league = self.main.prices.league
        d = PriceDialog(self.main, entry, league)
        if d.exec() and self.live(entry) and league == self.main.prices.league:
            entry.offer = d.offer
            self.expiry.start()
            self.last = "Пробная цена по выбранным объявлениям. Сохраняется на час в этой сессии."
        d.deleteLater()
        self.main.refresh_screen()

    def request_price(self, entry):
        if not self.live(entry):
            return
        self.stop()
        self.main.exchange.check(entry)

    def price_current(self, shown):
        """Price a regular comparison without reading the item again or touching gear."""
        w = self.main
        if not w.player_ready() or not w.s.candidate or w.s.comparison() is not shown:
            return
        w.exchange.clear()
        self.stop()
        w.kit.stop()
        entry = batch.Entry(0, "", w.s.candidate)
        league = w.prices.league
        d = PriceDialog(w, entry, league)
        if (
            d.exec()
            and w.player_ready()
            and w.s.candidate is entry.item
            and w.s.comparison() is shown
            and league == w.prices.league
        ):
            entry.offer = d.offer
            self.priced = entry
            self.expiry.start()
            w.overlay.compare()
        d.deleteLater()
        w.refresh_screen()

    def copy(self, only_selected=False):
        w = self.main
        if not w.player_ready() or w.s.context != self.context:
            return
        self.stop()
        rows = [self.selected] if only_selected and self.selected else self.visible()
        valid = [r for r in rows if r.item and r.text]
        if not valid:
            return
        prefix = "Лига " + w.prices.league + ". " if w.prices.league else ""
        prompt = (
            prefix
            + "По каждой вещи дай одно действие и причину. Для продажи — стартовая цена, валюта и снижение через сутки. "
            "Отличай объявления от сделок. Для крафта назови цель, цену попытки и условие остановки.\n\n"
        )
        QApplication.clipboard().setText(prompt + "\n\n".join(r.text for r in valid))
        self.last = f"Скопировано карточек — {len(valid)}. Вставь в игровой чат с помощником."
        w.refresh_screen()

    def visible(self):
        priority = {"invalid": 0, "sell": 1, "craft": 2, "market": 3}
        group = sorted(self.book.rows, key=lambda r: priority.get(self.plan(r).kind, 4))
        if not self.focus:
            return group
        return [r for r in group if self.plan(r).kind in priority]

    def toggle(self, value):
        self.focus = value
        self.choose(None)


class PriceDialog(QDialog):
    def __init__(self, window, entry, league):
        super().__init__(window)
        self.resize(530, 387)
        self.setWindowTitle("Waystone · Цена выставления")
        self.offer = None
        self.league = league
        lay = QVBoxLayout(self)
        lay.setContentsMargins(19, 18, 19, 18)
        lay.setSpacing(10)
        lay.addWidget(txt(entry.item["name"], "section", True))
        lay.addWidget(
            txt(
                (league or "Лига не определена")
                + "  ·  Проверь базу, свойства и валюту аналогов. Скопируй только сопоставимые объявления или введи 2–100 цен через пробел.",
                "caption",
                True,
            )
        )
        self.currency = QComboBox()
        self.currency.addItems(list(batch.CURRENCIES))
        self.prices = QPlainTextEdit()
        self.prices.setPlaceholderText("Например, 5 8 40. Для дробей используй точку.")
        self.prices.setAccessibleName("Цены выбранных аналогов")
        lay.addWidget(self.prices, 1)
        self.hint = txt(
            "Возьму первую пару близких цен по возрастанию. В чате и игре ничего не публикуется.",
            "caption",
            True,
            GOLD,
        )
        lay.addWidget(self.hint)
        apply = btn("Применить", self.save, "primary")
        apply.setAutoDefault(False)
        lay.addWidget(row(self.currency, None, btn("Отмена", self.reject, "ghost"), apply))
        self.prices.textChanged.connect(self.preview)
        self.currency.currentTextChanged.connect(self.preview)

    def preview(self):
        try:
            self.offer = batch.price_sample(
                self.prices.toPlainText(), self.currency.currentText(), self.league
            )
        except ValueError as exc:
            self.offer = None
            self.hint.setText(str(exc))
        else:
            self.hint.setText(self.offer.line() + f"  ·  цен в выборке {self.offer.count}")

    def save(self):
        self.preview()
        if self.offer:
            self.accept()


def details(c, entry, lay):
    w = c.main
    item = entry.item
    if not item:
        return
    plan = c.plan(entry)
    box, col = frame("hero", (17, 13, 17, 13), 8)
    col.addWidget(
        row(
            (txt(item["name"], "section", True), 1),
            txt("ур. " + str(item["item_level"]), "gold"),
            btn("Закрыть", lambda: c.choose(None), "mini"),
        )
    )
    col.addWidget(txt(plan.title, "strong", True, MINT))
    col.addWidget(txt(plan.reason, "body", True))
    if entry.change:
        col.addWidget(txt("После крафта   " + entry.change, "caption", True, GOLD))
    a = batch.affixes(item)
    if a:
        col.addWidget(
            txt(f"Префиксы {a.prefixes}   ·   Суффиксы {a.suffixes}   ·   {a.free}", "caption", True)
        )
        if a.strong and a.strong != plan.reason:
            col.addWidget(txt(a.strong, "caption", True, GOLD))
    if (weapon := batch.weapon_text(item)) and weapon != plan.reason:
        col.addWidget(txt(weapon, "caption", True))
    actions = []
    if journey.slots_for(item):
        actions.append(btn("Примерить", lambda: c.compare(entry), "go"))
    actions.append(
        btn(
            "После крафта",
            lambda: c.paste(entry),
            "ghost",
            "Скопируй эту вещь заново. Заменится только выбранная строка.",
        )
    )
    actions.append(btn("Для чата", lambda: c.copy(True), "ghost", "Скопировать карточку без отправки"))
    col.addWidget(row(*actions, None))
    if item["identified"] and item["kind"] != "unknown" and plan.kind != "worn":
        league = w.prices.league
        buttons = []
        if league:
            buttons = [
                btn("Аналоги", lambda: c.open_market(entry), "go"),
                btn("Шире", lambda: c.open_market(entry, True), "mini"),
            ]
        if w.s.data.get(ee2_prices.SETTING) and league:
            ask = btn("Цена в Exchange", lambda: c.request_price(entry), "go")
            ask.setEnabled(w.exchange.status(item) != ee2_prices.LOOKING)
            buttons.append(ask)
        col.addWidget(
            row(
                (txt(league or "Для поиска подключи снимок PoB2 с торговой лигой", "caption", True), 1),
                *buttons,
                btn(
                    "Уточнить вручную" if w.s.data.get(ee2_prices.SETTING) else "Ввести цены",
                    lambda: c.set_price(entry),
                    "mini" if w.s.data.get(ee2_prices.SETTING) else "primary",
                ),
            )
        )
        if entry.offer and not entry.quote(league):
            col.addWidget(txt("Обнови цены — выборка устарела или сменилась лига.", "caption", True, GOLD))
    lay.addWidget(box)


def page(w, lay):
    c = w.drops
    book = c.book
    count = len(book.rows)
    label = "Остановить" if c.active else "Собрать в игре"
    collect = btn(label, c.finish if c.active else c.start, "primary")
    collect.setEnabled(not w.kit.active and not w.s.awaiting_hero)
    paste = w.player_control(btn("Из буфера", c.paste, "go", "Добавить одну карточку или сразу несколько"))
    lay.addWidget(row((txt("Добыча за карту", "heading", True), 1), collect, paste))
    if w.s.awaiting_hero:
        lay.addWidget(txt("Подтверди героя, чтобы начать новую партию.", "body", True))
        return
    if w.kit.active:
        lay.addWidget(txt("Сначала заверши сбор надетого комплекта.", "caption", True, GOLD))
        paste.setEnabled(False)
    hot = w.hot[0]
    lay.addWidget(
        row(
            check("Кратко на " + hot, w.s.data.get("quick_loot"), lambda on: w.setting("quick_loot", on)),
            check("Отбор T15", w.s.data.get("loot_t15"), lambda on: w.setting("loot_t15", on)),
            check(
                "Цены через Exchange",
                w.s.data.get(ee2_prices.SETTING, False),
                lambda on: w.setting(ee2_prices.SETTING, on),
            ),
            None,
            txt(f"{count} / {batch.MAX_ITEMS}", "gold"),
        )
    )
    if c.active:
        lay.addWidget(
            txt(
                "Сбор включён до 90 секунд. В игре нажимай Ctrl+C над находками. Для тиров используй Ctrl+Alt+C.",
                "strong",
                True,
                MINT,
            )
        )
    if c.last and (not c.selected or not c.selected.item or c.last != c.selected.item["name"]):
        lay.addWidget(txt(c.last, "caption", True, GOLD))
    if not count:
        box, col = frame("hero", 20, 10)
        col.addWidget(txt("Одна вставка — вся партия", "section", True))
        col.addWidget(
            txt(
                "Скопируй текст вещей из игры и нажми «Из буфера». Для серии без переключения окон нажми «Собрать в игре». Два кольца или три шлема останутся отдельными строками.",
                "body",
                True,
            )
        )
        col.addWidget(line())
        col.addWidget(
            txt(
                f"Кратко на {hot}   ·   добавляет находку сразу в список. Полное сравнение доступно по кнопке «Примерить».",
                "caption",
                True,
            )
        )
        col.addWidget(
            txt(
                "Отбор T15   ·   отмечает слабое оружие для разбора. Рынок и замену проверяй до продажи.",
                "caption",
                True,
            )
        )
        col.addWidget(
            txt("Список живёт до смены героя или выхода. Экипировка не меняется.", "caption", True, MINT)
        )
        lay.addWidget(box)
    else:
        rows = c.visible()
        if c.selected and not c.active:
            details(c, c.selected, lay)
        copy = btn(
            "Скопировать для чата", c.copy, "go", "Только показанные карточки. Проверь текст перед отправкой."
        )
        copy.setEnabled(any(r.item for r in rows))
        lay.addWidget(
            row(
                check(
                    f"Оценка и крафт   ·   {len(rows)}" if c.focus else "Только оценка и крафт",
                    c.focus,
                    c.toggle,
                ),
                None,
                copy,
                btn("Очистить", c.change, "ghost"),
            )
        )
        listing, body = frame("panel", (14, 10, 14, 10), 8)
        if not rows:
            body.addWidget(
                txt("Нет находок для оценки. Сними фильтр, чтобы увидеть все вещи.", "caption", True)
            )
        for i, entry in enumerate(rows):
            if i:
                body.addWidget(line())
            plan = c.plan(entry)
            name = entry.item["name"] if entry.item else "Неполная карточка"
            card, lines = frame(gap=2)
            lines.addWidget(txt(f"{entry.number:02}    {name}", "strong", True))
            lines.addWidget(txt(plan.reason, "caption", True, MUTED))
            tone = (
                MINT
                if plan.kind in ("sell", "craft", "worn")
                else GOLD
                if plan.kind in ("invalid", "market")
                else MUTED
            )
            action = btn("Открыть", lambda r=entry: c.choose(r), "mini") if entry.item else None
            body.addWidget(row((card, 3), (txt(plan.title, "strong", True, tone), 2), action))
        lay.addWidget(listing)
    if book.undo is not None:
        lay.addWidget(row(btn("Отменить последнее изменение", lambda: c.change(True), "ghost"), None))
