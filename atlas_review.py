"""Review a single Atlas screenshot in memory. Never submit clicks to the game."""

from math import hypot

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QDialog, QFrame, QScrollArea, QVBoxLayout, QWidget

import atlas_scan
from atlas_passives import BY_ID, journal_changes, unlocked
from design import GOLD, MINT, MUTED, ElidedLabel, btn, check, frame, line, row, txt


class LogReview(QDialog):
    """Preview independent log observations, including events without hero attribution."""

    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle("Waystone · Атлас из журнала")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(640, 560)
        self.owner = window
        s = window.s
        self.context = s.context
        self.events = journal_changes(s)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 18, 20, 18)
        outer.setSpacing(10)
        outer.addWidget(txt("Атлас   /   " + str(self.context[0]), "section", True))
        outer.addWidget(
            txt(
                "В Client.txt могут быть другие герои и лиги. Сверь узлы. Варианты мастерств в журнале не видны. Снятые узлы исключаются только по твоей отметке.",
                "caption",
                True,
            )
        )
        self.status = txt("", "strong", True, MINT)
        self.boxes = {}
        outer.addWidget(
            row(
                (self.status, 1),
                btn("Выбрать новые", lambda: self.choose(True), "mini"),
                btn("Снять выбор", lambda: self.choose(False), "mini"),
            )
        )
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        panel, body = frame("panel", 12, 8)
        for key, (take, stamp) in sorted(self.events.items(), key=lambda pair: pair[1][1], reverse=True):
            box = check(("Добавить   " if take else "Убрать   ") + BY_ID[key].name, take, self.tally)
            self.boxes[key] = box
            body.addWidget(row((box, 1), txt(stamp[5:16], "small", color=MUTED)))
        body.addStretch()
        scroll.setWidget(panel)
        outer.addWidget(scroll, 1)
        self.gate = check("Подтверждаю победу в Burning Monolith", False, self.tally)
        self.gate.setVisible("monolith" not in unlocked(s.checks))
        self.route = check("План на 20 очков после Mountain Mastery", False, self.tally)
        self.route.setVisible(not s.checks.get("atlas_explore"))
        outer.addWidget(self.gate)
        outer.addWidget(self.route)
        self.save_btn = btn("Применить", self.apply, "primary")
        self.save_btn.setAutoDefault(False)
        cancel = btn("Отмена", self.reject, "ghost")
        cancel.setDefault(True)
        outer.addWidget(
            row(txt("Изменятся только отметки Waystone.", "caption"), None, cancel, self.save_btn)
        )
        self.tally()

    def choose(self, additions):
        for key, box in self.boxes.items():
            box.setChecked(additions and self.events[key][0])

    def tally(self):
        count = sum(box.isChecked() for box in self.boxes.values())
        self.status.setText(f"Выбрано   {count} из {len(self.events)}")
        self.save_btn.setEnabled(bool(count or self.route.isChecked() or self.gate.isChecked()))

    def apply(self):
        window = self.owner
        if not window.player_ready() or window.s.context != self.context:
            self.reject()
            return
        selected = {k for k, b in self.boxes.items() if b.isChecked()}
        if not window.s.review_atlas_log(
            self.context,
            self.events,
            selected,
            explore=self.route.isChecked(),
            monolith=self.gate.isChecked(),
        ):
            self.status.setText(window.s.warning or "Журнал изменился. Открой сверку заново.")
            return
        self.accept()
        window.atlas_tree_page()


class Preview(QWidget):
    def __init__(self, image, select):
        super().__init__()
        self.image = image
        self.select = select
        self.reading: atlas_scan.Reading | None = None
        self.anchor: QPointF | None = None
        self.saved = set()
        self.chosen = set()
        self.setMinimumSize(300, 210)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAccessibleName("Узлы на снимке Atlas Passive Tree")
        self.setMouseTracking(True)

    def bounds(self):
        factor = min(self.width() / self.image.width(), self.height() / self.image.height())
        w, h = self.image.width() * factor, self.image.height() * factor
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def mousePressEvent(self, event):
        box = self.bounds()
        if event.button() != Qt.MouseButton.LeftButton or not box.contains(event.position()):
            return
        point = (event.position() - box.topLeft()) * (self.image.width() / box.width())
        if self.reading is None:
            self.select(None, point)
        elif (key := self.hit(point)) is not None and key not in self.saved:
            self.select(key, point)

    def hit(self, point):
        reading = self.reading
        if not reading:
            return None
        radius = reading.placement.scale * 104
        dist, key = min((hypot(x - point.x(), y - point.y()), k) for k, (x, y) in reading.visible.items())
        return key if dist <= radius else None

    def mouseMoveEvent(self, event):
        box = self.bounds()
        key = self.hit((event.position() - box.topLeft()) * (self.image.width() / box.width()))
        self.setToolTip(BY_ID[key].name if key else "")

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#080d15"))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        box = self.bounds()
        p.drawImage(box, self.image)
        p.translate(box.topLeft())
        factor = box.width() / self.image.width()
        if self.reading:
            radius = max(4.0, self.reading.placement.scale * 82 * factor)
            for k, (x, y) in self.reading.visible.items():
                active = k in self.saved or k in self.chosen
                color = GOLD if k in self.saved else MINT if active else "#7ca1b0"
                p.setPen(QPen(QColor(color), 2 if active else 1))
                p.drawEllipse(QPointF(x * factor, y * factor), radius, radius)
        elif self.anchor is not None:
            p.setPen(QPen(QColor(MINT), 2))
            p.drawEllipse(self.anchor * factor, 8, 8)
        p.end()


class AtlasReview(QDialog):
    def __init__(self, window, image):
        super().__init__(window)
        self.setWindowTitle("Waystone · Atlas Passive Tree")
        self.resize(908, 557)
        self.window_owner = window
        self.context = window.s.context
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.preview = Preview(image, self.select)
        self.preview.saved = {k for k, n in BY_ID.items() if window.s.checks.get(n.key)}
        self.preview.setMinimumWidth(410)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(10)
        self.status = txt("", "body", True)
        outer.addWidget(
            row(
                (txt("Atlas Passive Tree  ·  Проверка снимка", "display", True), 2),
                (ElidedLabel("Герой  ·  " + str(self.context[0]), "gold"), 1),
            )
        )
        outer.addWidget(self.status)
        panel, col = frame("panel", (12, 10, 12, 10), gap=8)
        panel.setFixedWidth(308)
        self.tally = txt("", "strong", True, MINT)
        col.addWidget(self.tally)
        self.node_list = QScrollArea()
        self.node_list.setFrameShape(QFrame.Shape.NoFrame)
        self.node_list.setWidgetResizable(True)
        self.node_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        col.addWidget(self.node_list, 1)
        col.addWidget(
            txt("Бирюзовый — добавить. Золотой — уже отмечено. Старые отметки сохранятся.", "caption", True)
        )
        outer.addWidget(row((self.preview, 1), panel), 1)
        self.apply_btn = btn("Добавить", self.apply, "primary")
        self.apply_btn.setAutoDefault(False)
        self.align = btn("Уточнить положение", self.realign, "ghost")
        cancel = btn("Отмена", self.reject, "ghost")
        cancel.setDefault(True)
        outer.addWidget(row(self.align, None, cancel, self.apply_btn))
        self.boxes = {}
        self.read(atlas_scan.scan(image))

    def read(self, reading):
        preview = self.preview
        preview.reading = reading
        preview.anchor = None
        preview.chosen = set(reading.suggested) - preview.saved if reading else set()
        body, stack = frame(gap=7)
        self.boxes = {}
        self.labels = {}
        if reading:
            self.status.setText(
                "Сверь кольца с узлами. Исправь выбор на снимке или в списке. Варианты эффектов и доступ не меняются."
            )
            keys = sorted(
                reading.visible, key=lambda k: (k not in preview.chosen, k in preview.saved, BY_ID[k].name)
            )
            for k in keys:
                node = BY_ID[k]
                flag = check(
                    "", k in preview.saved or k in preview.chosen, lambda on, key=k: self.toggle(key, on)
                )
                flag.setObjectName(node.key)
                flag.setAccessibleName(node.name)
                flag.setEnabled(k not in preview.saved)
                self.boxes[k] = flag
                color = GOLD if k in preview.saved else MINT if k in reading.suggested else MUTED
                stack.addWidget(line())
                self.labels[k] = txt(node.name, "caption", True, color)
                stack.addWidget(row(flag, (self.labels[k], 1)))
        else:
            self.status.setText(
                "Не удалось совместить дерево. Нажми на снимке стартовую точку, от которой расходятся шесть веток."
            )
            stack.addWidget(
                txt(
                    "1. Старт внизу по центру.\n\n2. Eons of Escalation — средний из трёх Eons прямо над стартом.\n\nЕсли этих точек нет, отмени и сделай снимок с меньшим приближением.",
                    "body",
                    True,
                )
            )
        stack.addStretch()
        self.node_list.setWidget(body)
        self.align.setText("Уточнить положение" if reading else "Выбрать точки заново")
        self.refresh()

    def realign(self):
        self.read(None)

    def select(self, key, point):
        if key is not None:
            flag = self.boxes[key]
            flag.toggle()
            self.node_list.ensureWidgetVisible(flag)
            return
        origin = self.preview.anchor
        if origin is None:
            self.preview.anchor = point
            self.status.setText("Теперь нажми Eons of Escalation — средний из трёх Eons прямо над стартом.")
            self.preview.update()
            return
        dy = origin.y() - point.y()
        if dy >= 64 and abs(origin.x() - point.x()) < dy * 0.055:
            place = atlas_scan.Placement(
                (origin.x() + point.x()) / 2, origin.y(), dy / -atlas_scan.CENTRES[46509][1]
            )
            reading = atlas_scan.scan(self.preview.image, place)
            if reading:
                self.read(reading)
                return
        self.realign()
        self.status.setText(
            "Точки не совпали с деревом. Укажи старт ещё раз или отмени и открой более полный снимок."
        )

    def toggle(self, key, enabled):
        self.labels[key].setStyleSheet(f"color:{MINT if enabled else MUTED};")
        if enabled:
            self.preview.chosen.add(key)
        else:
            self.preview.chosen.discard(key)
        self.refresh()

    def refresh(self):
        count = len(self.preview.chosen)
        self.apply_btn.setEnabled(count > 0)
        self.apply_btn.setText(f"Добавить  ·  {count}")
        self.tally.setText(
            f"Выбрано новых узлов   {count}"
            if count
            else "Укажи две точки"
            if not self.preview.reading
            else "Новых узлов не выбрано"
        )
        self.preview.update()

    def apply(self):
        owner = self.window_owner
        if not owner.player_ready() or owner.s.context != self.context:
            self.reject()
            return
        if not self.preview.chosen:
            return
        if not owner.s.add_atlas_nodes(self.context, self.preview.chosen):
            self.status.setText(owner.s.warning or "Отметки не сохранены. Проверь профиль и повтори.")
            return
        self.accept()
        owner.atlas_tree_page()
