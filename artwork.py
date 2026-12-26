"""Original Waystone vector artwork — draw at screen resolution, no web requests."""

import math
import random
from itertools import pairwise

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QFrame, QHBoxLayout, QSizePolicy, QWidget

from design import GOLD, MUTED, Badge, frame, txt


def poly(points):
    return QPolygonF([QPointF(x, y) for x, y in points])


def _draw(p, name, color):
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(
        QPen(QColor(color), 1.65, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    )
    p.setBrush(Qt.BrushStyle.NoBrush)

    def stroke(*pts):
        p.drawPolyline(poly(pts))

    def dot(x, y, r):
        p.drawEllipse(QPointF(x, y), r, r)

    if name == "home":
        dot(12, 12, 9.1)
        stroke((16, 7), (13.5, 13.5), (7.5, 17), (10.2, 10.2), (16, 7))
        stroke((10.2, 10.2), (13.5, 13.5))
    elif name == "tree":
        stroke((6, 8), (10, 12), (6, 16))
        stroke((14, 12), (18, 8))
        stroke((14, 12), (18, 16))
        dot(12, 12, 2.9)
        for x in (4.5, 19.5):
            for y in (6, 18):
                dot(x, y, 2)
    elif name == "gem":
        stroke((3, 9), (7, 4), (17, 4), (21, 9), (12, 20), (3, 9), (21, 9))
        stroke((12, 4), (8, 9), (12, 20), (16, 9), (12, 4))
    elif name == "gear":
        stroke((4, 6), (12, 2.5), (20, 6), (19, 14), (16, 18), (12, 21), (8, 18), (5, 14), (4, 6))
        stroke((8, 9), (12, 7), (16, 9), (12, 15), (8, 9))
    elif name == "drops":
        stroke((3, 10), (4, 6), (7, 4), (17, 4), (20, 6), (21, 10), (20, 20), (4, 20), (3, 10), (21, 10))
        stroke((10, 10), (10, 14), (14, 14), (14, 10))
        stroke((7, 5), (7, 10))
        stroke((17, 5), (17, 10))
    elif name == "map":
        stroke((3, 6), (9, 3), (15, 6), (21, 3), (21, 18), (15, 21), (9, 18), (3, 21), (3, 6))
        stroke((9, 3), (9, 18))
        stroke((15, 6), (15, 21))
    elif name == "book":
        stroke(
            (12, 6),
            (7, 4),
            (2, 4),
            (2, 18),
            (7, 18),
            (12, 20),
            (17, 18),
            (22, 18),
            (22, 4),
            (17, 4),
            (12, 6),
            (12, 20),
        )
        stroke((5, 8), (8, 8.5))
        stroke((16, 8.5), (19, 8))
    elif name == "settings":
        for x, y in ((3.5, 7), (3.5, 17)):
            knob = 9 if y == 7 else 15
            stroke((x, y), (knob - 2.5, y))
            stroke((knob + 2.5, y), (20.5, y))
            dot(knob, y, 2.5)
    elif name == "external":
        stroke((10, 5), (4, 5), (4, 20), (19, 20), (19, 14))
        stroke((13, 3.5), (20, 3.5), (20, 10.5))
        stroke((20, 3.5), (10, 13.5))
    elif name in ("eye", "eye-off"):
        dot(12, 12, 3)
        stroke(
            (2, 12),
            (5, 8),
            (9, 6),
            (12, 5.5),
            (15, 6),
            (19, 8),
            (22, 12),
            (19, 16),
            (15, 18),
            (12, 18.5),
            (9, 18),
            (5, 16),
            (2, 12),
        )
        if name == "eye-off":
            stroke((4, 3), (20, 21))
    elif name == "hud":
        p.drawRoundedRect(QRectF(2.5, 4, 19, 15), 2, 2)
        stroke((6, 8), (11, 8))
        stroke((6, 11), (9, 11))
        p.drawRoundedRect(QRectF(13, 12, 5, 4), 0.5, 0.5)
    elif name == "chevron":
        stroke((9, 5), (16, 12), (9, 19))
    elif name == "pin":
        p.drawArc(QRectF(5, 2, 14, 14), -37 * 16, 254 * 16)
        stroke((6.4, 13.2), (12, 21), (17.6, 13.2))
        dot(12, 9, 2.4)
    else:
        dot(12, 12, 9)


def glyph(name, color=MUTED, size=19):
    icon = QIcon()
    for state, tint in [(QIcon.State.Off, color), (QIcon.State.On, GOLD)]:
        surface = QPixmap(size * 3, size * 3)
        surface.fill(Qt.GlobalColor.transparent)
        surface.setDevicePixelRatio(3.0)
        p = QPainter(surface)
        p.scale(size / 24, size / 24)
        _draw(p, name, tint)
        p.end()
        icon.addPixmap(surface, QIcon.Mode.Normal, state)
    return icon


def with_icon(button, name, color=MUTED, size=19):
    button.setIcon(glyph(name, color, size))
    button.setIconSize(QSize(size, size))
    return button


def font(size, family="Segoe UI", bold=False):
    f = QFont(family)
    f.setPixelSize(size)
    if bold:
        f.setWeight(QFont.Weight.DemiBold)
    return f


class Rail(QWidget):
    """Current level within the selected guide range. No fictitious XP fractions."""

    def __init__(self, s):
        super().__init__()
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(27)
        self.stage, self.level = s.stage, s.level

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(font(12, bold=True))
        y = self.height() / 2
        st = self.stage
        if (
            not st
            or st.get("manual")
            or not self.level
            or not st["start"] <= self.level <= st["end"]
            or st["end"] == st["start"]
        ):
            if not self.level:
                state = "Жду уровень из журнала"
            elif not st:
                state = "Выбери гайд"
            elif st.get("manual"):
                state = "Этап вручную"
            elif st["start"] == self.level == st["end"]:
                state = f"Этап для уровня {self.level}"
            else:
                state = f"Вне диапазона {st['start']}–{st['end']}"
            p.setPen(QColor(GOLD))
            p.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                state,
            )
            p.end()
            return
        start, end = st["start"], st["end"]
        pos = max(0, min(1, (self.level - start) / (end - start)))
        x0, x1 = 29.0, self.width() - 32.0
        x = x0 + (x1 - x0) * pos
        p.setPen(QColor("#c3cfdc"))
        p.drawText(
            QRectF(0, 0, 24, 26), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, str(start)
        )
        p.drawText(
            QRectF(x1 + 9, 0, 23, 26), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, str(end)
        )
        p.setPen(QPen(QColor("#485569"), 2))
        p.drawLine(QPointF(x0, y), QPointF(x1, y))
        p.setPen(QPen(QColor(GOLD), 2))
        p.drawLine(QPointF(x0, y), QPointF(x, y))
        for i in range(1, end - start):
            at = x0 + (x1 - x0) * i / (end - start)
            if i % 5 and end - start > 35:
                continue
            p.setPen(QPen(QColor("#e2bf89" if at < x else "#738395"), 1))
            p.drawLine(QPointF(at, y - 2.5), QPointF(at, y + 2.5))
        p.setPen(QPen(QColor("#654c31"), 1))
        p.setBrush(QColor("#ffe0a3"))
        p.drawPolygon(poly([(x - 5, y), (x, y - 6), (x + 5, y), (x, y + 6)]))
        p.end()


def paint_panorama(p, w, h):
    """An eclipse above a ruined coastal observatory, layered like an engraving."""
    p.save()
    rng = random.Random(707)
    p.translate(w, 0)
    p.scale(h / 148, h / 148)
    left = -w * 148 / h
    far = -min(730, -left)
    base = QLinearGradient(far, 0, 0, 120)
    for t, c in [(0, "#1d2b3c"), (0.36, "#25374b"), (0.78, "#395160"), (1, "#293f55")]:
        base.setColorAt(t, QColor(c))
    p.fillRect(QRectF(left, 0, -left, 148), base)
    p.setPen(Qt.PenStyle.NoPen)
    sx, sy = -197, 54
    for radius, stops in [
        (248, ((0, "#e1a568"), (0.31, "#ae7958"), (0.66, "#694e51"), (1, "#00555e73"))),
        (83, ((0, "#fff1b7"), (0.4, "#f6c477"), (1, "#00d89d6e"))),
    ]:
        light = QRadialGradient(sx, sy, radius)
        for k, c in stops:
            light.setColorAt(k, QColor(c))
        p.setBrush(light)
        p.drawEllipse(QPointF(sx, sy), radius, radius)
    for _ in range(138):
        x, y = rng.uniform(far, 0), rng.uniform(0, 105)
        radius = rng.choice([0.35, 0.6, 0.8])
        p.setBrush(QColor(255, 226, 173, rng.randint(55, 170)))
        p.drawEllipse(QPointF(x, y), radius, radius)
    for r in (46, 50, 81):
        p.setPen(QPen(QColor(255, 225, 163, 92 if r == 46 else 50), 0.65))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(sx, sy), r, r)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#ffe2a6"))
    p.drawEllipse(QPointF(sx, sy), 28, 28)
    p.setBrush(QColor("#553f44"))
    p.drawEllipse(QPointF(sx - 1, sy - 3), 26, 26)
    for _ in range(32):
        x, y = rng.uniform(far, -10), rng.uniform(36, 103)
        ln = rng.uniform(6, 125)
        p.setBrush(QColor(255, 214, 168, rng.randint(10, 40)))
        p.drawPolygon(poly([(x - ln, y + 1), (x - 8, y - 2), (x + 22, y), (x + ln, y + 1)]))
    for anchor, xend, level, mag, tint in [
        (far, 0, 77, 14, "#455162"),
        (far, 0, 87, 17, "#323e51"),
        (far, 0, 97, 13, "#283747"),
    ]:
        pts: list[tuple[float, float]] = [(anchor, 148)]
        x = anchor
        phase = rng.uniform(0, 4)
        while x < xend + 15:
            y = (
                level
                + mag * math.sin(x * 0.027 + phase)
                + 6 * math.sin(x * 0.08 + phase)
                + rng.uniform(-4, 4)
            )
            if -370 < x < -140:
                y += (1 - abs(x + 255) / 115) * 22
            pts.append((x, y))
            x += rng.uniform(3, 10)
        pts.extend([(xend + 20, 148)])
        p.setBrush(QColor(tint))
        p.drawPolygon(poly(pts))
    # Background rock shelf with staggered spires and lit window slits.
    for x, base_y, height, span in [
        (-470, 102, 37, 12),
        (-481, 99, 27, 6),
        (-451, 104, 23, 8),
        (-119, 102, 48, 14),
        (-149, 98, 52, 10),
        (-130, 99, 78, 10),
        (-103, 100, 68, 12),
        (-93, 98, 43, 13),
        (-77, 98, 50, 7),
        (-68, 105, 61, 9),
        (-59, 103, 28, 18),
        (-165, 103, 28, 6),
    ]:
        cap = base_y - height
        color = QColor("#202c3c")
        p.setBrush(color)
        p.drawPolygon(
            poly(
                [
                    (x - span, base_y),
                    (x - span * 0.75, cap + 22),
                    (x - span * 0.43, cap + 18),
                    (x - span * 0.43, cap + 13),
                    (x, cap - 5),
                    (x + span * 0.43, cap + 13),
                    (x + span * 0.43, cap + 19),
                    (x + span * 0.77, cap + 23),
                    (x + span, base_y),
                ]
            )
        )
        p.setBrush(QColor(239, 183, 112, 96))
        p.drawPolygon(poly([(x - span * 0.65, cap + 22), (x, cap - 3), (x - span * 0.45, cap + 24)]))
        for j in range(3):
            if cap + 28 + j * 8 < base_y:
                p.fillRect(
                    QRectF(x - span * 0.26, cap + 24 + j * 8, 1.2, 4),
                    QColor(250, 199, 117, rng.randint(80, 220)),
                )
    # Arch bridge over the gorge, then the near ridges.
    p.setBrush(QColor("#1c2938"))
    bridge = QPainterPath()
    bridge.addRect(-340, 102, 315, 6)
    for x in range(-333, -105, 30):
        bridge.moveTo(x, 136)
        bridge.lineTo(x, 108)
        bridge.lineTo(x + 30, 108)
        bridge.lineTo(x + 30, 136)
        bridge.cubicTo(x + 29, 103, x + 7, 103, x + 6, 136)
        bridge.closeSubpath()
        bridge.addRect(x + 1, 99, 4, 3)
    p.drawPath(bridge)
    for ridge in [
        [
            (far, 65),
            (-565, 52),
            (-484, 96),
            (-433, 84),
            (-386, 110),
            (-322, 113),
            (-274, 143),
            (-232, 148),
            (-183, 126),
            (-162, 118),
            (-142, 88),
            (-116, 79),
            (-85, 94),
            (-52, 85),
            (1, 70),
        ],
        [
            (far, 68),
            (-535, 91),
            (-452, 101),
            (-408, 118),
            (-314, 129),
            (-272, 148),
            (-162, 144),
            (-133, 124),
            (-85, 115),
            (-48, 90),
            (-22, 56),
            (2, 55),
        ],
    ]:
        first = ridge[1][1] == 52
        pts = []
        for (x, y), (nx, ny) in pairwise(ridge):
            for i in range(11):
                pts.append((x + (nx - x) * i / 11, y + (ny - y) * i / 11 + rng.uniform(-3, 3)))
        p.setBrush(QColor("#1a2837" if first else "#111d2a"))
        p.drawPolygon(poly(pts + [ridge[-1], (2, 150), (far, 150)]))
    for i in range(60):
        x = rng.uniform(-610, -290) if i < 40 else rng.uniform(-89, 0)
        y = 141 + min(0, (x + 319) * 0.17) if i < 40 else 120 - (x + 90) * 0.53
        size = rng.uniform(5, 28)
        p.setBrush(QColor("#111c27"))
        for f in (0.45, 0.68, 0.9, 1.1):
            p.drawPolygon(
                poly(
                    [
                        (x, y - size * f),
                        (x - size * 0.19, y - size * (f - 0.55)),
                        (x + size * 0.19, y - size * (f - 0.55)),
                    ]
                )
            )
    for x, y, sz in [(-260, 42, 5), (-282, 55, 3.5), (-270, 49, 3), (-310, 47, 2.5)]:
        p.setBrush(QColor("#2b2c38"))
        p.drawPolygon(poly([(x - sz, y - 2), (x, y), (x + sz, y - 3), (x, y + 2)]))
    p.restore()
    shade = QLinearGradient(0, 0, w, 0)
    shade.setColorAt(0, QColor("#182535"))
    shade.setColorAt(0.29, QColor("#f7182535"))
    shade.setColorAt(0.43, QColor("#d3182535"))
    shade.setColorAt(0.72, QColor("#00182535"))
    p.fillRect(QRectF(0, 0, w, h), shade)


class Landscape(QFrame):
    def __init__(self, s):
        super().__init__()
        self.setFixedHeight(143)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setObjectName("landscape")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(21, 12, 24, 12)
        lay.setSpacing(18)
        lay.addWidget(Badge(83, s.level or "–"))
        block, c = frame(gap=2)
        self.block = block
        self.name = s.snap["name"] or "Укажи персонажа"
        self.head = txt(self.name, "character")
        self.head.setToolTip(self.name)
        self.head.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        mode = s.snap["character_class"] or "Класс неизвестен"
        title = txt(mode, "eyebrow")
        c.addWidget(title)
        c.addWidget(self.head)
        self.rail = Rail(s)
        c.addWidget(self.rail)
        lay.addWidget(block)
        lay.addStretch(1)
        self.cache = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        size = min(364, max(245, int(self.width() * 0.46) - 110))
        self.block.setFixedWidth(size)
        self.head.setText(
            QFontMetrics(self.head.font()).elidedText(self.name, Qt.TextElideMode.ElideRight, size - 3)
        )

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 11, 11)
        p.setClipPath(path)
        dpr = self.devicePixelRatioF()
        if (
            self.cache is None
            or self.cache.deviceIndependentSize() != self.size()
            or self.cache.devicePixelRatioF() != dpr
        ):
            pm = QPixmap(round(self.width() * dpr), round(self.height() * dpr))
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.GlobalColor.transparent)
            buf = QPainter(pm)
            buf.setRenderHint(QPainter.RenderHint.Antialiasing)
            paint_panorama(buf, self.width(), self.height())
            buf.end()
            self.cache = pm
        p.drawPixmap(0, 0, self.cache)
        p.setClipping(False)
        p.setPen(QPen(QColor("#405063"), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()
