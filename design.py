"""Waystone's desktop palette, typography, and vector instruments."""

from functools import cache
from html import escape
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from journey import NODES, describe, title


@cache
def hud_font():
    """Load a Cyrillic family privately, after QApplication has started."""
    font_id = QFontDatabase.addApplicationFont(str(Path(__file__).with_name("GolosText.ttf")))
    families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
    return families[0] if families else "Segoe UI"


BG, SURFACE, LINE = "#0e141f", "#161f2d", "#334155"
TEXT, MUTED, GOLD, MINT = "#f1f2f5", "#a9bbcd", "#f2c887", "#77dfc9"
COLOR = {"good": MINT, "warn": GOLD, "bad": "#f29a93", "neutral": "#b7cfdf"}
QSS = """
QWidget {color:#f1f2f5; font-family:"Golos Text", "Segoe UI"; font-size:14px; background:transparent;}
QMainWindow, QDialog, #root, QScrollArea, QScrollArea>QWidget>QWidget {background:#0e141f;}
QToolTip {color:#f1f2f5; background:#243745; padding:6px; border:1px solid #577481;}
QFrame#panel {background:#161f2d; border:1px solid #2b394c; border-radius:10px;}
QFrame#nextQuest {background:#14202e; border:1px solid #36465a; border-radius:8px;}
QFrame#hero {background:#192936; border:1px solid #344c5a; border-radius:11px;}
QFrame#hud {background:#13212b; border:1px solid #61868c; border-radius:10px;}
QFrame#bar {background:#121a26; border-bottom:1px solid #263345;}
QFrame#line {background:#2e3b4c;}
QLabel#heading {font-family:"Georgia"; font-size:25px; color:#f2f0eb;}
QLabel#display {font-family:"Georgia"; font-size:21px; color:#f1e8db;}
QLabel#strong {font-size:15px; font-weight:600;}
QLabel#body {font-size:15px; color:#d6e1e4;}
QLabel#title {font-size:18px; font-weight:600;}
QLabel#caption {font-size:13px;color:#a9bbcd;}
QLabel#eyebrow {font-size:12px; font-weight:650; color:#81d3c4; letter-spacing:1.25px;}
QLabel#small {font-size:12px; color:#a9bbcd;}
QLabel#gold {font-size:14px; color:#f2c887; font-weight:600;}
QPushButton, QComboBox, QSpinBox, QLineEdit, QPlainTextEdit {
 background-color:#1b2a3a; border:1px solid #3c5163; border-radius:6px;
 padding:6px 11px; min-height:20px; color:#e4eef0;}
QPushButton {font-weight:600;}
QPushButton:hover, QComboBox:hover {background-color:#243849; border-color:#70929c;}
QPushButton:pressed {background-color:#375565;}
QPushButton#primary {color:#122022; background:#f2c887; border-color:#f2c887;}
QPushButton#primary:hover {background:#f7d6a3;}
QPushButton#gamePanel {background:#1b2a3a; color:#cedae5; border:1px solid #405467; padding:6px 11px;}
QPushButton#gamePanel:checked {background:#1b3939; color:#a2efdb; border-color:#44786f;}
QPushButton#gamePanel:hover, QPushButton#preview:hover {border-color:#8ec6cb; background:#273e50;}
QPushButton#preview {padding:6px 8px;}
QPushButton#preview:checked {background:#303032; border-color:#ba935c;}
QPushButton#ghost {color:#8addce; background:transparent; border:none; padding:4px 6px;}
QPushButton#ghost:hover {background:#203342;}
QPushButton#mini {padding:3px 8px; font-size:13px;}
QFrame#rail {background:#111925; border-right:1px solid #263343;}
QFrame#footer {background:#111925;border-top:1px solid #263343;}
QFrame#bar {background:#111925; border-bottom:1px solid #263343;}
QLabel#wordmark {font-family:"Georgia"; font-size:20px; color:#fae8c9;}
QLabel#character {font-family:"Georgia"; font-size:26px; color:#f6eee2;}
QLabel#brand {font-family:"Georgia"; font-size:21px; color:#f5eee0;}
QLabel#eyebrow {font-size:12px; font-weight:600; letter-spacing:1.05px;}
QLabel#keycap {font-size:12px; font-weight:600; padding:2px 7px; border-radius:5px; background:#202d3c; color:#f3dcb5; border:1px solid #3b495a; }
QPushButton#tab {padding:11px 10px; border:1px solid transparent; text-align:left; border-radius:7px;
 background:transparent; font-size:15px; font-weight:600; color:#b3c1d1;}
QPushButton#tab[compact="true"] {text-align:center; padding:10px 3px;}
QPushButton#go {color:#c2d7e6; border:1px solid #374655; padding:4px 11px; border-radius:6px; font-weight:600;}
QPushButton#go:hover {background:#203749; color:#e9fff4; border-color:#5e9d94;}
QLabel#step {font-size:15px; color:#ebf7ff; font-weight:600;}
QLabel#section {font-family:"Georgia"; font-size:23px; color:#fff5e8;}
QPushButton#guide {padding:9px; text-align:left; border:none; color:#98b4c6; background:transparent;}
QPushButton#guide:hover {color:#9ce3d8; background:#1c2a3c;}
QPushButton#tab:hover {color:#f2ead8; background:#1b2b3c;}
QPushButton#tab:checked {color:#f4d097; border:1px solid #534a40; background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #35312e,stop:1 #242a32);}
QPushButton:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {border-color:#82daca;}
QPushButton:disabled {color:#85959c; background:#1a2934; border-color:#344754;}
QPushButton#primary:disabled, QPushButton#go:disabled, QPushButton#mini:disabled,
QComboBox:disabled {color:#acb6c3; background:#233140; border-color:#354553;}
QCheckBox::indicator:disabled {border-color:#455464;}
QCheckBox::indicator:checked:disabled {background:#95aabc; border-color:#344655;}
QComboBox {combobox-popup:0; padding-right:18px;}
QComboBox::drop-down {border:0px; width:26px;}
QComboBox::down-arrow {image:none;width:0px;height:0px;}
QComboBox QAbstractItemView {background-color:#1f313f; selection-background-color:#34605e; outline:none; padding:4px;}
QComboBox QAbstractItemView::item {min-height:28px;}
QCheckBox {spacing:9px; padding:4px 1px;}
QCheckBox::indicator {width:17px; height:17px; border-radius:5px; background:#101c24; border:1px solid #71858d;}
QCheckBox::indicator:hover {border-color:#f2c887;}
QCheckBox::indicator:checked {background:#7ee0c8; border:4px solid #335650; width:11px; height:11px;}
QScrollBar:vertical {width:10px; background:#0e141f; margin:0;}
QScrollBar::handle:vertical {background:#405767;min-height:36px;border-radius:4px;}
QScrollBar::handle:vertical:hover {background:#668592;}
QScrollBar::sub-line:vertical, QScrollBar::add-line:vertical {height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
QMessageBox {background:#17242f;}
"""


class ElidedLabel(QLabel):
    """Fit one line after layout and keep the complete text accessible."""

    def __init__(self, value, role, *, path=False):
        super().__init__()
        self.full = str(value) if path else " ".join(value.split())
        self.elide_mode = Qt.TextElideMode.ElideMiddle if path else Qt.TextElideMode.ElideRight
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setObjectName(role)
        self.setText(self.full)
        self.setAccessibleName(self.full)
        self.setToolTip(f"<qt>{escape(self.full)}</qt>" if "<" in self.full else self.full)

    def sizeHint(self):
        # Keep the layout independent of the shorter text painted last time.
        size = super().sizeHint()
        size.setWidth(self.fontMetrics().horizontalAdvance(self.full) + 3)
        return size

    def minimumSizeHint(self):
        return QSize(0, self.sizeHint().height())

    def _fit(self):
        room = max(0, self.contentsRect().width() - 2)
        visible = self.fontMetrics().elidedText(self.full, self.elide_mode, room)
        if self.text() != visible:
            self.setText(visible)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and hasattr(self, "full"):
            self._fit()


def txt(value, role="", wrap=False, color=None):
    w = QLabel()
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setText(str(value))
    w.setObjectName(role)
    if wrap:
        w.setWordWrap(True)
        w.setMinimumWidth(0)
        w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    if color:
        w.setStyleSheet(f"color:{color};")
    return w


def btn(label, fn, role="", tip=""):
    w = QPushButton(label)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    w.setObjectName(role)
    w.clicked.connect(lambda checked=False: fn())
    w.setAutoDefault(False)
    if tip:
        w.setToolTip(tip)
    return w


def check(label, checked, fn):
    c = QCheckBox(label)
    c.setCursor(Qt.CursorShape.PointingHandCursor)
    c.setChecked(bool(checked))
    c.toggled.connect(fn)
    return c


class Combo(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#b1c6d8"), 1.6))
        x, y = self.width() - 16, self.height() / 2
        p.drawPolyline(QPolygonF([QPointF(x - 4, y - 2), QPointF(x, y + 2), QPointF(x + 4, y - 2)]))
        p.end()

    def wheelEvent(self, ev):
        ev.ignore()


def combo(values, choice, fn, width=220):
    box = Combo()
    box.setMaxVisibleItems(15)
    box.setFixedWidth(width)
    box.setCursor(Qt.CursorShape.PointingHandCursor)
    for label, data in values:
        box.addItem(label, data)
        box.setItemData(box.count() - 1, label, Qt.ItemDataRole.ToolTipRole)
        if data == choice:
            box.setCurrentIndex(box.count() - 1)
    box.activated.connect(lambda i: fn(box.itemData(i)))
    if box.count():
        box.setToolTip(box.currentText())
    return box


def frame(role="", pad: int | tuple[int, int, int, int] = 0, gap=8, horiz=False):
    box = QFrame()
    box.setObjectName(role)
    lay = QHBoxLayout(box) if horiz else QVBoxLayout(box)
    lay.setContentsMargins(*(pad if isinstance(pad, tuple) else (pad,) * 4))
    lay.setSpacing(gap)
    return box, lay


def line():
    w = QFrame()
    w.setObjectName("line")
    w.setFixedHeight(1)
    return w


def row(*widgets, gap=10):
    w, lay = frame(gap=gap, horiz=True)
    for widget in widgets:
        if widget is None:
            lay.addStretch()
        elif isinstance(widget, tuple):
            lay.addWidget(*widget)
        else:
            lay.addWidget(widget)
    return w


def paint_badge(p, pos, rad, level=None):
    p.save()
    p.translate(pos)
    p.scale(rad / 50, rad / 50)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor("#668e91"), 1.2))
    p.setBrush(QColor("#101b27"))
    p.drawEllipse(QPointF(0, 0), 41, 41)
    for i in range(8):
        p.save()
        p.rotate(45 * i)
        p.setPen(QPen(QColor(GOLD if i % 2 == 0 else "#679595"), 1.5))
        p.drawLine(QPointF(0, -33), QPointF(0, -50 if i % 2 == 0 else -45))
        p.setBrush(QColor(GOLD if i % 2 == 0 else MINT))
        p.drawPolygon(QPolygonF([QPointF(0, -48), QPointF(3, -40), QPointF(0, -37), QPointF(-3, -40)]))
        p.restore()
    p.setPen(QPen(QColor("#b99762"), 1.3))
    p.drawEllipse(QPointF(), 34, 34)
    if level is not None:
        font = QFont("Georgia")
        font.setPixelSize(31 if len(str(level)) < 3 else 25)
        p.setFont(font)
        p.setPen(QColor(GOLD))
        p.drawText(QRectF(-40, -22, 80, 44), Qt.AlignmentFlag.AlignCenter, str(level))
    else:
        for turn in (0, 180):
            p.save()
            p.rotate(turn)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(GOLD if turn else MINT))
            p.drawPolygon(QPolygonF([QPointF(0, -32), QPointF(17, 0), QPointF(0, -9), QPointF(-17, 0)]))
            p.restore()
        p.setBrush(QColor("#f6dfaf"))
        p.drawEllipse(QPointF(), 5, 5)
    p.restore()


def icon():
    ic = QIcon()
    for side in (24, 32, 48, 64, 128, 256):
        pm = QPixmap(side, side)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        paint_badge(p, QPointF(side / 2, side / 2), side * 0.49)
        p.end()
        ic.addPixmap(pm)
    return ic


class Badge(QWidget):
    def __init__(self, side, level=None):
        super().__init__()
        self.setFixedSize(side, side)
        self.level = level

    def paintEvent(self, ev):
        p = QPainter(self)
        r = self.width() / 2
        paint_badge(p, QPointF(r, r), r - 1, self.level)
        p.end()


class Atlas(QWidget):
    """Real coordinates of passive tree nodes. Position labels away from other nodes."""

    picked = Signal(str)

    def __init__(self, session, detail=False):
        super().__init__()
        self.detail = detail
        self.setMinimumHeight(340 if detail else 166)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.path = session.path_nodes
        self.tracked = set(session.targets) | set(session.known)
        self.known = set(session.known)
        self.targets = set(session.targets)
        self.focus = (self.path or [next(iter(session.known), "")])[-1]
        self.hover = ""
        self.centres = {}
        self.label_rects: dict[str, QRectF] = {}
        self.scale = 1.0
        self.shift = QPointF()
        self.down = None
        self.moved = False
        self.all = False

    def fit(self, entire):
        self.all = entire
        self.scale = 1.0
        self.shift = QPointF()
        self.update()

    def hit(self, pos):
        for key, rect in self.label_rects.items():
            if rect.contains(pos):
                return key
        d, k = min((((pos - c).manhattanLength(), k) for k, c in self.centres.items()), default=(999, ""))
        return k if d < 18 else ""

    def mouseMoveEvent(self, ev):
        if self.down is not None and self.detail:
            if (ev.position() - self.down).manhattanLength() > 3 or self.moved:
                self.shift += ev.position() - self.down
                self.down = ev.position()
                self.moved = True
                self.update()
            return
        hover = self.hit(ev.position())
        if hover != self.hover:
            self.hover = hover
            self.setCursor(
                Qt.CursorShape.PointingHandCursor
                if hover in self.targets and hover
                else Qt.CursorShape.OpenHandCursor
                if self.detail
                else Qt.CursorShape.ArrowCursor
            )
            if hover:
                state = "Взят" if hover in self.known else "В гайде" if hover in self.targets else "Вне гайда"
                QToolTip.showText(
                    ev.globalPosition().toPoint(),
                    f"{title(hover)}   ·   {state}\n{describe(hover)}\n{hover}",
                    self,
                )
            else:
                QToolTip.hideText()
            self.update()

    def mousePressEvent(self, ev):
        self.down = ev.position()
        self.moved = False

    def mouseReleaseEvent(self, ev):
        self.down = None
        node = self.hit(ev.position())
        if node and not self.moved and node in self.targets and node not in self.known:
            self.picked.emit(node)

    def wheelEvent(self, ev):
        if not self.detail:
            ev.ignore()
            return
        before = self.scale
        self.scale = max(0.12, min(22, before * (1.2 if ev.angleDelta().y() > 0 else 1 / 1.2)))
        offset = ev.position() - QPointF(self.width() / 2, self.height() / 2)
        self.shift = offset + (self.shift - offset) * (self.scale / before)
        self.update()
        ev.accept()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        try:
            self.render_map(p)
        finally:
            p.end()

    def render_map(self, p):
        w, h = self.width(), self.height()
        self.centres = {}
        self.label_rects.clear()
        if w <= 70 or h <= 62:
            return
        p.setPen(Qt.PenStyle.NoPen)
        fill = QRadialGradient(w * 0.5, h * 0.5, w * 0.7)
        fill.setColorAt(0, QColor("#1b3242"))
        fill.setColorAt(1, QColor("#0b111c"))
        p.setBrush(fill)
        region = QPainterPath()
        region.addRoundedRect(QRectF(0, 0, w, h), 8, 8)
        p.setClipPath(region)
        p.drawPath(region)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in (0.30, 0.34, 0.65, 0.66, 0.89):
            p.setPen(QPen(QColor(126, 162, 190, 23), 0.85))
            p.drawEllipse(QPointF(w * 0.5, h * 0.5), h * i, h * i)
        p.setPen(QPen(QColor(164, 187, 205, 65), 1))
        for i in range(48):
            t = (i + 33) * 0.754877666
            p.drawPoint(QPointF((2.63 * t % 1) * w, (1.205 * t % 1) * h))
        keys = list(self.tracked & NODES.keys()) if self.all or not self.path else self.path
        points = [NODES[k] for k in keys if not NODES[k]["special"]]
        if not points:
            return
        x0, x1 = min(n["x"] for n in points), max(n["x"] for n in points)
        y0, y1 = min(n["y"] for n in points), max(n["y"] for n in points)
        zoom = (
            min((w - 70) / max(x1 - x0, 1200), (h - 62) / max(y1 - y0, 740 if self.detail else 505))
            * self.scale
        )
        cx = (x0 + x1) / 2 - self.shift.x() / zoom
        cy = (y0 + y1) / 2 - self.shift.y() / zoom
        pts = {}
        for key, n in NODES.items():
            if n["special"] or (zoom < 0.067 and key not in self.tracked):
                continue
            x = w / 2 + (n["x"] - cx) * zoom
            y = h / 2 + (n["y"] - cy) * zoom
            if -75 < x < w + 75 and -75 < y < h + 75:
                pts[key] = QPointF(x, y)
        self.centres = pts
        focus = set(self.path)
        connectors = QPainterPath()
        for k, point in pts.items():
            for t in NODES[k]["links"]:
                if t not in pts or k >= t:
                    continue
                c, size = "#2d414b", 1
                if k in self.known and t in self.known:
                    c, size = "#57bca9", 2.3
                elif k in self.tracked and t in self.tracked:
                    c, size = "#69808d", 1.6
                if k in focus and t in focus:
                    c, size = GOLD, 3
                if k in self.tracked and t in self.tracked:
                    connectors.moveTo(point)
                    connectors.lineTo(pts[t])
                p.setPen(QPen(QColor(c), size))
                p.drawLine(point, pts[t])
        protected = {}
        for k in sorted(pts, key=lambda a: (a in self.tracked, a in focus)):
            pt = pts[k]
            big = NODES[k]["big"]
            known = k in self.known
            c = (
                (MINT if k in self.targets else "#bb9ce6")
                if known
                else GOLD
                if k in focus
                else "#98afc4"
                if k in self.tracked
                else "#3c535f"
            )
            r = (10 if big else 6) if zoom > 0.08 else (6 if big else 3)
            if k in focus:
                r += 3
                glow = QRadialGradient(pt, r * 3)
                glow.setColorAt(0, QColor(c))
                soft = QColor(c)
                soft.setAlpha(86)
                glow.setColorAt(0.42, soft)
                glow.setColorAt(1, QColor(0, 0, 0, 0))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(glow)
                p.drawEllipse(pt, r * 3, r * 3)
            if k in self.tracked:
                # Leave room for the outer ring and hover expansion without moving the labels.
                outer = r + 6 + (5 if k in self.path[1:2] else 0)
                protected[k] = QRectF(pt.x() - outer, pt.y() - outer, 2 * outer, 2 * outer)
            if k == self.hover:
                r += 3
                c = "#f5ede3"
            p.setBrush(QColor("#101d27"))
            p.setPen(QPen(QColor(c), 2 if k in self.tracked else 1))
            p.drawEllipse(pt, r, r)
            if k in focus or known:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(c))
                if big:
                    p.drawPolygon(
                        QPolygonF(
                            [
                                pt + QPointF(0, -0.68 * r),
                                pt + QPointF(0.53 * r, 0),
                                pt + QPointF(0, 0.68 * r),
                                pt + QPointF(-0.53 * r, 0),
                            ]
                        )
                    )
                else:
                    p.drawEllipse(pt, r * 0.51, r * 0.51)
            if k in self.path[1:2]:
                p.setPen(QPen(QColor(GOLD), 1.1))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(pt, r + 5, r + 5)
        if self.path and not self.all:
            self._draw_labels(p, protected, connectors)

    def _draw_labels(self, p, protected, connectors):
        font = QFont(hud_font())
        font.setPixelSize(14 if self.detail else 13)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        bounds = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        # Next point first. A busy branch may have room for only one or two labels.
        for key in dict.fromkeys((self.path[1], self.path[-1], self.path[0])):
            if key not in protected or not bounds.contains(self.centres[key]):
                continue
            anchor = self.centres[key]
            name = "Взято" if key == self.path[0] else title(key)
            width = p.fontMetrics().horizontalAdvance(name) + 16
            height = max(24, p.fontMetrics().height() + 6)
            gap = max(20, protected[key].width() / 2 + 1)
            sides = ((gap, -height / 2), (-width - gap, -height / 2))
            # Anchor long names above/below the node. Sliding the text along its
            # baseline frees space between close neighbours on short HUD maps.
            above_below = (
                (max(bounds.left(), min(anchor.x() - width * ratio, bounds.right() - width)) - anchor.x(), y)
                for space in (gap, gap + 12)
                for ratio in (0.5, 0.25, 0.75, 0.125, 0.875)
                for y in (-height - space, space)
            )
            offsets = (*sides, *above_below, *((dx, dy + shift) for shift in (-10, 10) for dx, dy in sides))
            for dx, dy in offsets:
                rect = QRectF(anchor.x() + dx, anchor.y() + dy, width, height)
                if not bounds.contains(rect) or any(rect.intersects(r) for r in protected.values()):
                    continue
                margin = rect.adjusted(-3, -3, 3, 3)
                if connectors.intersects(margin) or any(
                    margin.intersects(r) for r in self.label_rects.values()
                ):
                    continue
                self.label_rects[key] = rect
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#14202a"))
                p.drawRoundedRect(rect, 4, 4)
                p.setPen(QColor(MINT if key == self.path[0] else GOLD))
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, name)
                break
