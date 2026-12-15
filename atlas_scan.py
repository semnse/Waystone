"""One-frame, offline registration of the PoE 2 1.0 core Atlas. No game input or profile I/O."""

from dataclasses import dataclass
from math import atan2, cos, hypot, sin, tau

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QImageReader

from atlas_passives import BY_ID

# Centres in 1.0 tree units relative to the six-way start. Rounded from
# https://poe2db.tw/data/atlas-skill-tree/1.0/data_us.json?25, no art or icons.
# 0 is the starting point, not an allocatable skill. Exclude league / unique trees.
CENTRES = {
    0: (0, 0),
    9153: (-817, -219),
    1963: (817, -219),
    43159: (-573, -331),
    26077: (573, -331),
    1242: (986, -427),
    8652: (-982, -431),
    9447: (-169, -463),
    10745: (169, -463),
    35678: (-396, -540),
    54341: (397, -542),
    58856: (-810, -602),
    8064: (810, -602),
    56321: (-569, -714),
    47355: (569, -714),
    47296: (-167, -827),
    53033: (167, -827),
    39487: (-340, -1001),
    63810: (340, -1001),
    23851: (-662, -1097),
    46509: (0, -1097),
    1621: (662, -1097),
    17096: (-823, -1485),
    16895: (-488, -1485),
    62781: (-153, -1485),
    53605: (153, -1485),
    9735: (488, -1485),
    14747: (823, -1485),
    59620: (-493, -1861),
    21512: (493, -1861),
    52474: (-662, -2250),
    64838: (0, -2250),
    16758: (662, -2250),
    14472: (-445, -2509),
    40290: (-992, -2632),
    41094: (-657, -2632),
    47897: (-167, -2632),
    35292: (167, -2632),
    53343: (657, -2632),
    25768: (992, -2632),
    45795: (-167, -2876),
    26988: (167, -2877),
    64253: (991, -2877),
    36527: (-657, -3014),
    32649: (657, -3014),
    55675: (0, -3165),
    35272: (-991, -3396),
    52081: (-657, -3396),
    58273: (0, -3396),
    13897: (657, -3396),
    62587: (991, -3396),
    39795: (-992, -3778),
    2427: (-657, -3778),
    717: (-322, -3778),
    54111: (322, -3778),
    49430: (657, -3778),
    5401: (992, -3778),
    30270: (4, -3901),
    33910: (-991, -4160),
    39067: (-657, -4160),
    45829: (0, -4160),
    28472: (657, -4160),
    33009: (991, -4160),
    54245: (-184, -4343),
    64675: (183, -4343),
    50672: (-994, -4542),
    20023: (-660, -4542),
    38378: (-324, -4542),
    17073: (322, -4542),
    20254: (657, -4542),
    16378: (992, -4542),
    26531: (-155, -4712),
    45387: (153, -4712),
    56668: (-660, -4924),
    29194: (657, -4924),
    23554: (0, -5053),
}
# Include alternative routes: the player's path need not follow our guide.
LINKS = tuple((n.parent, n.skill) for n in BY_ID.values()) + (
    (717, 39067),
    (1621, 47355),
    (2427, 39067),
    (9735, 21512),
    (13897, 58273),
    (16895, 59620),
    (17073, 29194),
    (20023, 56668),
    (20254, 29194),
    (21512, 53605),
    (21512, 64838),
    (23554, 29194),
    (23851, 58856),
    (28472, 45829),
    (28472, 49430),
    (28472, 54111),
    (32649, 35292),
    (32649, 53343),
    (32649, 55675),
    (36527, 40290),
    (36527, 47897),
    (38378, 56668),
    (46509, 47296),
    (46509, 53033),
)


@dataclass(frozen=True)
class Placement:
    x: float
    y: float
    scale: float

    def point(self, key):
        dx, dy = CENTRES[key]
        return round(self.x + self.scale * dx), round(self.y + self.scale * dy)


@dataclass(frozen=True)
class Reading:
    placement: Placement
    visible: dict[int, tuple[int, int]]
    suggested: frozenset[int]


def read_file(path):
    reader = QImageReader(str(path))
    if bytes(reader.format().data()).lower() not in (b"png", b"jpg", b"jpeg", b"webp"):
        raise ValueError("Выбери снимок PNG, JPEG или WebP.")
    size = reader.size()
    if not size.isValid() or size.width() * size.height() > 24_000_000:
        raise ValueError("Снимок повреждён или больше 24 мегапикселей.")
    return prepare(reader.read())


def prepare(image):
    if (
        image.isNull()
        or min(image.width(), image.height()) < 220
        or max(image.width(), image.height()) > 6 * min(image.width(), image.height())
    ):
        raise ValueError("Снимок слишком мал. Покажи старт дерева и несколько веток.")
    if image.width() > 2560 or image.height() > 1600:
        image = image.scaled(
            2560, 1600, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
    result = image.convertToFormat(QImage.Format.Format_RGBA8888)
    result.setDevicePixelRatio(1)
    return result


def _spokes(stride):
    # For a circular rim, its edge normals meet at the icon's centre.
    return [
        [round(cos(a * tau / 48) * r) + stride * round(sin(a * tau / 48) * r) for r in range(4, 38)]
        for a in range(48)
    ]


def _peaks(image):
    """Vote for centres at several radii, independently of icon colour."""
    gray = image.convertToFormat(QImage.Format.Format_Grayscale8)
    w, h, stride = gray.width(), gray.height(), gray.bytesPerLine()
    pixels = bytes(gray.constBits())
    offsets = _spokes(stride)
    margin = 40 * stride
    votes = [0] * (len(pixels) + 2 * margin)
    step = 48 / tau
    # Limit work on very detailed screenshots.
    edges = []
    for y in range(2, h - 2):
        base = y * stride
        for i in range(base + 2, base + w - 2):
            dx = pixels[i + 1] - pixels[i - 1]
            dy = pixels[i + stride] - pixels[i - stride]
            if abs(dx) + abs(dy) > 50:
                edges.append((i + margin, round(atan2(dy, dx) * step)))
    for i, angle in edges[:: 1 + len(edges) // 48000]:
        for d in offsets[angle]:
            votes[i + d] += 1
            votes[i - d] += 1
    best = []
    for y in range(5, h - 5):
        base = margin + y * stride
        for i in range(base + 5, base + w - 5):
            if votes[i] < 12:
                continue
            score = 2 * votes[i] + votes[i - 1] + votes[i + 1] + votes[i - stride] + votes[i + stride]
            if score >= 84:
                best.append((score, i - base, y))
    points = []
    occupied = set()
    for score, x, y in sorted(best, reverse=True)[:8000]:
        if (x, y) in occupied:
            continue
        points.append((x, y))
        if len(points) == 140:
            break
        occupied.update((x + u, y + v) for u in range(-7, 8) for v in range(-7, 8))
    return points


def _refine(points, place, w, h):
    # Fit one scale and two translations; do not stretch the template to
    # explain arbitrary images. Each peak can vote for only one node.
    s = place.scale
    for limit in (84, 52, 32):
        radius = max(3.0, limit * s)
        matched = []
        visible = 0
        for x, y in CENTRES.values():
            a, b = place.x + s * x, place.y + s * y
            if not (0 <= a < w and 0 <= b < h):
                continue
            visible += 1
            best = radius * radius
            near = None
            for u, v in points:
                if abs(u - a) > radius or abs(v - b) > radius:
                    continue
                error = (u - a) ** 2 + (v - b) ** 2
                if error < best:
                    best = error
                    near = (x, y, u, v)
            if near:
                matched.append(near)
        if len(matched) < 8:
            return None
        mx, my, mu, mv = (sum(c) / len(c) for c in zip(*matched))
        den = sum((x - mx) ** 2 + (y - my) ** 2 for x, y, u, v in matched)
        s = sum((x - mx) * (u - mu) + (y - my) * (v - mv) for x, y, u, v in matched) / den
        if s < 0.052 or s > 0.65:
            return None
        place = Placement(mu - s * mx, mv - s * my, s)
    # Reject repeated rows and isolated UI decorations.
    xs, ys, _, _ = zip(*matched)
    if max(xs) - min(xs) < 800 or max(ys) - min(ys) < 650 or len(matched) < visible * 0.42:
        return None
    return len(matched), place


def locate(image):
    """Search zoom and pan without assuming desktop resolution or HUD offsets."""
    small = image.scaled(
        900, 560, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
    )
    ratio = image.width() / small.width()
    peaks = _peaks(small)
    if len(peaks) < 8:
        return None
    proposals = []
    s = 0.053
    while s < 0.62:
        quantum = max(5, 85 * s)
        votes = {}
        for x, y in CENTRES.values():
            tx, ty = x * s, y * s
            for u, v in peaks:
                k = (round((u - tx) / quantum), round((v - ty) / quantum))
                votes[k] = votes.get(k, 0) + 1
        for (kx, ky), count in votes.items():
            if count >= 7:
                proposals.append((count, kx * quantum, ky * quantum, s))
        s *= 1.022
    fits = []
    for _, x, y, s in sorted(proposals, reverse=True)[:24]:
        fit = _refine(peaks, Placement(x, y, s), small.width(), small.height())
        if fit:
            fits.append(fit)
    if not fits:
        return None
    n, win = max(fits, key=lambda t: t[0])
    for cnt, alt in fits:
        if cnt >= n * 0.9 and (abs(alt.x - win.x) > 80 * win.scale or abs(alt.y - win.y) > 120 * win.scale):
            return None
    return Placement(win.x * ratio, win.y * ratio, win.scale * ratio)


def _lit(pixels, stride, start, end, scale):
    """A bright continuous line, not an isolated gold rim, links allocated nodes."""
    ax, ay = start
    vx, vy = end[0] - ax, end[1] - ay
    length = hypot(vx, vy)
    width = max(2, round(20 * scale))
    across = [4 * round(vy * d / length) - stride * round(vx * d / length) for d in range(-width, width + 1)]
    # A one-pixel diagonal can lie between the rounded samples along its
    # normal. Include the neighbouring column, keeping the contrast test.
    if min(abs(vx), abs(vy)) > 0.25 * length:
        across = sorted({offset + delta for offset in across for delta in (-4, 0, 4)})
    sides = [4 * round(vy * d / length) - stride * round(vx * d / length) for d in (-2 * width, 2 * width)]
    hits = 0
    for j in range(17):
        t = 0.32 + j * 0.36 / 16
        i = round(ay + t * vy) * stride + 4 * round(ax + t * vx)
        background = sum(pixels[i + d] + pixels[i + d + 1] for d in sides) / 4
        for d in across:
            r, g, b = pixels[i + d : i + d + 3]
            warm = r >= 138 and g >= 82 and r - b >= 25 and r >= g * 0.96
            if (warm or min(r, g, b) > 186) and (r + g) / 2 > background + 40:
                hits += 1
                break
    return hits >= 13


def _centre_on_icons(image, place):
    # The initial votes can hit one side of a thick rim. Refit to the centres
    # of illuminated discs on the original image before testing narrow links.
    gray = image.convertToFormat(QImage.Format.Format_Grayscale8)
    pixels = bytes(gray.constBits())
    stride = gray.bytesPerLine()
    r = max(5, round(place.scale * 92))
    step = max(1, r // 14)
    disc = [
        (x, y, x + y * stride)
        for x in range(-r, r + 1, step)
        for y in range(-r, r + 1, step)
        if x * x + y * y <= r * r
    ]
    pairs = []
    for k, (x, y) in CENTRES.items():
        a, b = place.point(k)
        if min(a, b, image.width() - 1 - a, image.height() - 1 - b) < r:
            continue
        i = a + b * stride
        mass = dx = dy = 0
        for u, v, offset in disc:
            weight = pixels[i + offset] - 55
            if weight > 0:
                mass += weight
                dx += u * weight
                dy += v * weight
        if mass > r * r / (step * step) * 6 and hypot(dx, dy) < mass * r * 0.55:
            pairs.append((x, y, a + dx / mass, b + dy / mass))
    if len(pairs) < 8:
        return place
    mx, my, mu, mv = (sum(c) / len(c) for c in zip(*pairs))
    s = sum((x - mx) * (u - mu) + (y - my) * (v - mv) for x, y, u, v in pairs) / sum(
        (x - mx) ** 2 + (y - my) ** 2 for x, y, u, v in pairs
    )
    if abs(s - place.scale) > place.scale * 0.045:
        return place
    return Placement(mu - s * mx, mv - s * my, s)


def _ring_nodes(image, points, scale):
    # A row of text or several rectangular buttons can produce peaks, too.
    # Require a rim on most rays relative to the local background.
    gray = image.convertToFormat(QImage.Format.Format_Grayscale8)
    stride = gray.bytesPerLine()
    pixels = bytes(gray.constBits())

    def ray(a):
        return [round(scale * r * cos(a)) + stride * round(scale * r * sin(a)) for r in range(26, 87, 4)]

    samples = [ray(t * tau / 24) for t in range(24)]
    outside = [
        round(scale * 103 * cos(t * tau / 24)) + stride * round(scale * 103 * sin(t * tau / 24))
        for t in range(24)
    ]
    hits = set()
    for k, (x, y) in points.items():
        if min(x, y, image.width() - 1 - x, image.height() - 1 - y) < scale * 105:
            continue
        pos = x + y * stride
        coverage = sum(
            max(pixels[pos + d] for d in offsets) > pixels[pos + outer] + 25
            for offsets, outer in zip(samples, outside)
        )
        if coverage >= 17:
            hits.add(k)
    return hits


def scan(image, place=None):
    manual = place is not None
    if place is None:
        place = locate(image)
    if place is None:
        return None
    if not manual:
        place = _centre_on_icons(image, place)
    pad = max(6, round(place.scale * 52))
    points = {i: place.point(i) for i in CENTRES}
    visible = {
        i: (x, y)
        for i, (x, y) in points.items()
        if pad <= x < image.width() - pad and pad <= y < image.height() - pad
    }
    if len(visible) < 3:
        return None
    rims = _ring_nodes(image, visible, place.scale)
    if len(rims) < 4 or (not manual and (len(rims) < 8 or len(rims) < 0.56 * len(visible))):
        return None
    pixels = bytes(image.constBits())
    found = set()
    for a, b in LINKS:
        if (
            a in visible
            and b in visible
            and (a == 0 or a in rims)
            and b in rims
            and _lit(pixels, image.bytesPerLine(), visible[a], visible[b], place.scale)
        ):
            found.update((a, b))
    visible = {k: v for k, v in visible.items() if k and k in rims}
    found.discard(0)
    return Reading(place, visible, frozenset(found))
