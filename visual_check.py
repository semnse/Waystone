"""Run with python visual_check.py OUTSIDE_PROJECT. No visible windows or real profile writes.

Exit 0 for a clean run, 1 for findings. Geometry is in Qt logical pixels from
the screenshot's top left. Vertical scrolling is permitted, including widgets
below the captured fold. Screenshots are for local review and may show an alias.
"""

import argparse
import json
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QLabel,
    QPushButton,
    QScrollArea,
    QStyle,
    QStyleOptionButton,
    QWidget,
)

from design import QSS, icon
from rehearsal import (
    BLADE,
    NEW,
    fixture,
    impact_check,
    login_check,
    ring,
    ring_check,
    sync_check,
)
from session import Session
from waystone import Window, game_builds

SIZES = ((1150, 865), (925, 635))
MODES = ("route", "skills", "zone", "loot", "tree")
HERO = "СтранствующийПутешественник"
ITEM = "ВестникНеослабевающейВеликойИРазрушительнойБури"
TOLERANCE = 2  # Font rounding and single-pixel styled frames.


def settle():
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    for _ in range(4):
        QApplication.processEvents()


@contextmanager
def hidden(profile, planner, log=None):
    state = Session(profile, planner, log)
    # As in rehearsal.py, confirm only in the temporary session. Never open a dialog.
    if state.snap["name"] and not state.snap["character_confirmed"]:
        state.track.confirm_character(state.snap["name"])
        state.tick()
    win = Window(state, testing=True)
    for form in (win, win.overlay):
        form.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    win.timer.stop()
    win.hudtimer.stop()
    try:
        win.resize(*SIZES[0])
        win.show()
        settle()
        yield win
    finally:
        win.close()
        win.overlay.deleteLater()
        win.deleteLater()
        settle()


def text_size(widget, text):
    """Compare actual text against the styled content area, never a button's sizeHint."""
    metrics = widget.fontMetrics()
    area = widget.contentsRect()
    flags = Qt.TextFlag.TextDontClip
    if isinstance(widget, QLabel):
        if widget.wordWrap():
            flags |= Qt.TextFlag.TextWordWrap
    elif isinstance(widget, (QCheckBox, QPushButton)):
        opt = QStyleOptionButton()
        widget.initStyleOption(opt)
        kind = (
            QStyle.SubElement.SE_CheckBoxContents
            if isinstance(widget, QCheckBox)
            else QStyle.SubElement.SE_PushButtonContents
        )
        area = widget.style().subElementRect(kind, opt, widget)
        flags |= Qt.TextFlag.TextShowMnemonic
    else:
        # Combos deliberately elide long selections and offer them in a popup.
        return None
    rect = metrics.boundingRect(QRect(0, 0, max(1, area.width()), 100000), flags, text)
    if rect.width() > area.width() + TOLERANCE or rect.height() > area.height() + TOLERANCE:
        return {"needed": [rect.width(), rect.height()], "available": [area.width(), area.height()]}
    return None


def unreachable(widget, root):
    """Test clipping by the entire parent chain, allowing a viewport to scroll."""
    parent = widget.parentWidget()
    while parent:
        pos = widget.mapTo(parent, QPoint())
        left, top = pos.x(), pos.y()
        width, height = parent.width(), parent.height()
        scroll = parent.parentWidget()
        viewport = isinstance(scroll, QScrollArea) and scroll.viewport() == parent
        if viewport:
            if scroll.horizontalScrollBarPolicy() != Qt.ScrollBarPolicy.ScrollBarAlwaysOff:
                left += scroll.horizontalScrollBar().value()
                width += scroll.horizontalScrollBar().maximum()
            if scroll.verticalScrollBarPolicy() != Qt.ScrollBarPolicy.ScrollBarAlwaysOff:
                top += scroll.verticalScrollBar().value()
                height += scroll.verticalScrollBar().maximum()
        if left < -TOLERANCE or left + widget.width() > width + TOLERANCE:
            return "outside_x"
        if top < -TOLERANCE or top + widget.height() > height + TOLERANCE:
            return "outside_y"
        if viewport or parent == root:
            break
        parent = parent.parentWidget()
    return None


class Review:
    def __init__(self, out):
        self.out = out
        self.screens = []
        self.issues = []

    def issue(self, name, kind, **details):
        self.issues.append({"screen": name, "kind": kind, **details})

    def capture(self, root, name, size=None):
        settle()
        start = len(self.issues)
        if not root.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen) or not root.isVisible():
            raise RuntimeError("Invalid offscreen window state")
        shot = root.grab()
        if shot.isNull() or not shot.save(str(self.out / (name + ".png"))):
            raise OSError(f"Cannot save {name}.png")
        w, h = root.width(), root.height()
        if size and size != (w, h):
            self.issue(name, "window_resized", requested=size, actual=[w, h])
        # A modal input form must fit the compact main window. The separate
        # always-on-top HUD has a narrower, independent size limit.
        if isinstance(root, QDialog):
            if not (320 <= w <= SIZES[1][0] and 160 <= h <= SIZES[1][1] - 32):
                self.issue(name, "dialog_size", actual=[w, h])
        elif not size and not (220 <= w <= 465 and 80 <= h <= 635):
            self.issue(name, "hud_size", actual=[w, h])
        labels = actions = 0
        for obj in root.findChildren(QWidget):
            if not isinstance(obj, (QLabel, QAbstractButton, QComboBox)):
                continue
            if not obj.isVisible() or obj.window() != root:
                continue
            text = obj.currentText() if isinstance(obj, QComboBox) else obj.text()
            if isinstance(obj, QLabel):
                if not text.strip():
                    continue
                labels += 1
            else:
                actions += 1
            p = obj.mapTo(root, QPoint())
            info = {"text": " ".join(text.split())[:85], "rect": [p.x(), p.y(), obj.width(), obj.height()]}
            if obj.width() < 1 or obj.height() < 1:
                self.issue(name, "collapsed", **info)
                continue
            if reason := unreachable(obj, root):
                self.issue(name, reason, **info)
            if text and (problem := text_size(obj, text)):
                self.issue(name, "text_clipped", **info, **problem)
        if not labels or not actions:
            self.issue(name, "empty_render", labels=labels, actions=actions)
        bar = root.view.verticalScrollBar() if isinstance(root, Window) else None
        self.screens.append(
            {
                "file": name + ".png",
                "size": [w, h],
                "scale": shot.devicePixelRatio(),
                "labels": labels,
                "actions": actions,
                "vertical_scroll": bar.maximum() if bar else 0,
                "geometry_ok": len(self.issues) == start,
            }
        )

    def inspect(self, win, prefix, size, name):
        win.inspect(BLADE, True)
        win.inspect(NEW.replace("Dusk Sever", name))
        win.overlay.timeout.stop()
        if (
            win.page != 3
            or not (win.s.comparison() or {}).get("rows")
            or win.s.items.get("Weapon1", {}).get("name") != "Oak Edge"
            or (win.s.candidate or {}).get("name") != name
        ):
            self.issue(prefix, "comparison_missing")
        self.capture(win, prefix + "-compare", size)
        self.capture(win.overlay, prefix + "-hud-compare")

    def run(self, tmp, synthetic=False):
        planner, log = fixture(tmp) if synthetic else (game_builds(), None)
        for size in SIZES:
            prefix = f"{size[0]}x{size[1]}"
            case_log = None
            if synthetic and log:
                (tmp / prefix).mkdir()
                case_log = tmp / prefix / "Client.txt"
                case_log.write_bytes(log.read_bytes())
            with hidden(tmp / prefix, planner, case_log) as win:
                win.resize(*size)
                if len(win.tabs) != 7:
                    self.issue(prefix, "tab_count", actual=len(win.tabs))
                for index, tab in enumerate(win.tabs):
                    tab.click()
                    name = f"{prefix}-tab-{index}"
                    if win.page != index:
                        self.issue(name, "navigation", actual=win.page)
                    self.capture(win, name, size)
                    if synthetic and index == 4:
                        next(
                            b
                            for b in win.view.findChildren(QPushButton)
                            if b.isVisible() and b.text() == "Показать в списке"
                        ).click()
                        self.capture(win, prefix + "-campaign-jump", size)
                        for selection in ("rewards", "todo", "league"):
                            win.filter_tasks(selection)
                            self.capture(win, prefix + "-campaign-" + selection, size)
                        win.set_act(6)
                        self.capture(win, prefix + "-campaign-empty", size)
                        win.filter_tasks("all")
                        win.set_act(0)
                win.go(0)
                win.pin_panel()
                for index, label in enumerate(MODES):
                    name = f"{prefix}-hud-{label}"
                    if win.overlay.mode != index:
                        self.issue(name, "hud_mode", actual=win.overlay.mode)
                    self.capture(win.overlay, name)
                    win.overlay.cycle()
                self.inspect(win, prefix, size, "Dusk Sever")
                if synthetic:

                    def shot(widget, tag, base=prefix, bounds=size, window=win):
                        self.capture(widget, base + "-" + tag, bounds if widget is window else None)

                    ring_check(win, shot)
                    win.setting("alt", True)
                    win.inspect(ring(ITEM, 35), second=True)
                    self.capture(win.overlay, prefix + "-ring-alt-long")
                    login_check(win, shot)
                    impact_check(win, shot)
                    sync_check(win, shot)

        # Deliberately missing log and planner. A concrete path prevents autodiscovery.
        with hidden(tmp / "empty", tmp / "no-builds", tmp / "missing.txt") as win:
            win.resize(*SIZES[1])
            win.go(0)
            self.capture(win, "empty", SIZES[1])
            win.go(5)
            self.capture(win, "empty-settings", SIZES[1])

        fake = tmp / "Client.txt"
        fake.write_text(
            f"2026/12/12 10:00:00 123456 abc [INFO Client 1] : {HERO} (Master at Arms) is now level 41\n",
            encoding="utf-8",
        )
        with hidden(tmp / "long", planner, fake) as win:
            if win.s.snap["name"] != HERO:
                self.issue("long-name", "fixture_not_loaded")
            win.resize(*SIZES[1])
            win.go(0)
            win.pin_panel()
            self.capture(win, "long-name", SIZES[1])
            self.inspect(win, "long", SIZES[1], ITEM)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("outdir", type=Path)
    parser.add_argument(
        "--fixture",
        action="store_true",
        help="Generate a temporary log and planner instead of reading the game",
    )
    args = parser.parse_args()
    out = args.outdir.resolve()
    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    app.setWindowIcon(icon())
    if out.is_relative_to(Path(__file__).resolve().parent) or out.is_relative_to(
        game_builds().parent.resolve()
    ):
        parser.error("Choose a report directory outside the application and game folders.")
    out.mkdir(parents=True, exist_ok=True)
    review = Review(out)
    # Qt can forward Python exceptions from clicked() to sys.excepthook
    # instead of propagating them out of click().
    original_hook = sys.excepthook

    def slot_error(kind, value, trace):
        review.issue("signal", "exception", error=kind.__name__, detail=str(value)[:150])
        original_hook(kind, value, trace)

    sys.excepthook = slot_error
    try:
        with tempfile.TemporaryDirectory() as temp:
            review.run(Path(temp), args.fixture)
    except (
        ArithmeticError,
        AttributeError,
        LookupError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
    ) as exc:
        review.issue("run", "exception", error=type(exc).__name__, detail=str(exc)[:150])
    finally:
        sys.excepthook = original_hook
    report = {
        "source": "fixture" if args.fixture else "local",
        "ok": not review.issues,
        "count": len(review.screens),
        "issues": review.issues,
        "screens": review.screens,
        "tolerance_px": TOLERANCE,
        "hud_bounds": {"width": [220, 465], "height": [80, 635]},
        "dialog_bounds": {"width": [320, SIZES[1][0]], "height": [160, SIZES[1][1] - 32]},
    }
    (out / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Captured {len(review.screens)} screens. Findings: {len(review.issues)}. {out}")
    return int(bool(review.issues))


if __name__ == "__main__":
    sys.exit(main())
