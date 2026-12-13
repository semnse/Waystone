"""The tree is custom-painted: QLabel clipping checks cannot see its text."""

import sys
import unittest
from itertools import combinations, pairwise
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtWidgets import QApplication

from design import QSS, Atlas
from journey import NODES, routes

CASES = (
    ("default", "rage3 rage2", "rage1 rage6", "rage6"),
    ("campaign", "attributes18 attributes17_ rage3 rage2", "rage1 rage6", "rage6"),
    ("spent", "attributes18 attributes17_ rage3 rage2 rage1", "rage6", "rage6"),
    ("backtrack", "rage2", "rage1 rage6 rage3 attributes17_", "rage6"),
    ("alternative", "attributes18 attributes17_ rage3 rage2", "rage1 rage4 rage5 rage6", "rage5"),
    ("sword", "attributes7 sword1 sword7_", "sword8 sword11_ sword14 sword13 sword18", "sword14"),
    (
        "duelist",
        "attributes17_ attributes18 duelist97",
        "duelist111 duelist39 duelist98 duelist41",
        "duelist41",
    ),
)
SIZES = ((330, 164, False), (374, 171, False), (442, 171, False), (458, 340, True), (532, 340, True))


class PassiveMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["hidden-map-check"])
        assert isinstance(cls.app, QApplication)
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(QSS)

    def chart(self, case, size):
        _, allocated, unallocated, goal = case
        w, h, detail = size
        known = allocated.split()
        targets = known + unallocated.split()
        path = routes(targets, known, goal)[0]
        self.assertEqual(path[-1], goal)
        atlas = Atlas(SimpleNamespace(known=known, targets=targets, path_nodes=path), detail)
        atlas.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        atlas.resize(w, h)
        self.addCleanup(atlas.deleteLater)
        self.assertFalse(atlas.grab().isNull())
        return atlas

    def test_labels_do_not_hide_allocated_guide_or_clickable_nodes(self):
        for case in CASES:
            for size in SIZES:
                with self.subTest(case=case[0], size=size):
                    a = self.chart(case, size)
                    self.assertEqual(set(a.label_rects), {a.path[0], a.path[1], a.path[-1]})
                    for r1, r2 in combinations(a.label_rects.values(), 2):
                        self.assertFalse(r1.intersects(r2))
                    for key, box in a.label_rects.items():
                        self.assertTrue(QRectF(a.rect()).contains(box))
                        self.assertEqual(a.hit(box.center()), key)
                        for other in a.tracked & a.centres.keys():
                            marker = 10 if NODES[other]["big"] else 6
                            marker += 3 if other in a.path else 0
                            marker += 5 if other == a.path[1] else 0
                            self.assertFalse(
                                box.adjusted(-marker, -marker, marker, marker).contains(a.centres[other]),
                                (key, other),
                            )
                        for u, v in pairwise(a.path):
                            start, end = a.centres[u], a.centres[v]
                            for step in range(1, 20):
                                self.assertFalse(box.contains(start + (end - start) * (step / 20)))

    def test_label_click_selects_its_own_node_and_not_the_marker_under_it(self):
        atlas = self.chart(CASES[3], SIZES[2])
        picked = []
        atlas.picked.connect(picked.append)
        for key in ("rage6", "rage1", "rage2", "attributes17_"):
            event = Mock()
            event.position.return_value = (
                atlas.label_rects[key].center() if key in atlas.label_rects else atlas.centres[key]
            )
            atlas.mousePressEvent(event)
            atlas.mouseReleaseEvent(event)
        self.assertEqual(picked, ["rage6", "rage1", "attributes17_"])

    def test_hover_pan_and_overview_do_not_leave_stale_click_regions(self):
        a = self.chart(CASES[1], SIZES[-1])
        before = dict(a.label_rects)
        a.hover = "rage3"
        a.grab()
        self.assertEqual(a.label_rects, before)
        a.shift = QPointF(1600, 0)
        a.grab()
        self.assertEqual(a.label_rects, {})
        a.fit(True)
        a.grab()
        self.assertEqual(a.label_rects, {})
        a.fit(False)
        a.grab()
        self.assertEqual(a.label_rects, before)
