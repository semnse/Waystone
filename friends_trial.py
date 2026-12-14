"""Smoke test for the actual distributable, running with a new isolated profile."""

import json
import tempfile
import time
import zipfile
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel, QWidget

import journey as j
from library import GuideSearch, NotesDialog, PrioritiesDialog, save_notes
from rehearsal import ring
from session import Session
from visual_check import text_size, unreachable


def guide(name, description):
    return {
        "name": name,
        "author": "Пример",
        "description": description,
        "skills": [
            {
                "id": "Metadata/Items/Gems/SkillGemSpark",
                "support_skills": [
                    {"id": "Metadata/Items/Gems/SupportGemArcaneTempo", "level_interval": [15, 100]}
                ],
            }
        ],
        "passives": ["rage3", "rage2", "rage1", {"id": "rage6", "level_interval": [15, 100]}],
        "inventory_slots": [
            {"inventory_id": "Ring1", "additional_text": "Sapphire Ring\n1. Maximum Life\n2. Cold Resistance"}
        ],
    }


def run(app, cls, output, download=False, catalog_download=False):
    out = Path(output)
    out.mkdir(parents=True, exist_ok=True)
    events = []

    def snap(widget, tag):
        for _ in range(3):
            app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert widget.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        assert widget.grab().save(str(out / (tag + ".png")))
        for q in widget.findChildren(QWidget):
            if (
                not q.isVisible()
                or q.window() != widget
                or not isinstance(q, (QLabel, QAbstractButton, QComboBox))
            ):
                continue
            word = q.currentText() if isinstance(q, QComboBox) else q.text()
            if problem := unreachable(q, widget) or (word and text_size(q, word)):
                events.append((tag, word[:45], problem))

    def hidden(widget):
        widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        widget.show()

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        profile = root / "Профиль друга"
        planner = root / "Empty Planner"
        log = root / "Client.txt"

        def emit(line):
            with log.open("ab") as f:
                f.write(f"2026/12/13 08:00:10 101 3ef23181 [INFO Client 7] {line}\r\n".encode())
            w.poll()

        s = Session(profile, planner, log)
        assert not s.groups and not s.items and not s.checks and not s.snap["name"]
        bundled = bool(j.NODES)
        bundled_catalog = bool(s.catalog.index)
        w = cls(s, testing=True)
        w.timer.stop()
        w.overlay.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        w.resize(925, 635)
        hidden(w)
        snap(w, "01-first")
        w.tabs[6].click()
        snap(w, "02-empty-library")
        pack = root / "Этапы с пробелом.zip"
        with zipfile.ZipFile(pack, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(
                "Акт 1/1.build",
                json.dumps(guide("Уровни 1–14 · Искра", "Проверь первый этап."), ensure_ascii=False),
            )
            z.writestr(
                "Акт 2/2.build",
                json.dumps(
                    guide("Уровни 15–50 · Искра", "Проверь связку Spark на втором этапе."), ensure_ascii=False
                ),
            )
        assert w.load_paths([pack]) and len(s.groups) == 1 and len(s.builds) == 2
        assert s.profile == "generic" and s.group
        first = s.group
        emit(": Mira (Sorceress) is now level 14")
        emit("Successfully allocated passive skill id: rage2, name: Maximum Rage")
        assert s.stage is not None
        assert (
            s.group == first
            and s.stage["start"] == 1
            and not s.skills[0]["active_supports"]
            and "rage6" not in s.targets
        )
        emit(": Mira (Sorceress) is now level 15")
        assert s.stage is not None
        assert s.stage["start"] == 15 and s.skills[0]["active_supports"] and "rage6" in s.targets
        assert "Spark" in s.tip and "Cyclone" not in s.tip
        w.overlay.clear()
        w.go(0)
        snap(w, "03-import")
        if catalog_download:
            from rehearsal import TIER_BOOTS
            from tier_view import NOW, TierDialog

            assert not bundled_catalog
            w.inspect(TIER_BOOTS)
            modal = TierDialog(w, NOW)
            hidden(modal)
            snap(modal, "14-install")
            modal.download.click()
            # The optional online run fetches 41 tables and three language files.
            # Keep validating both the catalog and its translations on slow links.
            end = time.monotonic() + 480
            while modal.job and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.025)
            if not s.catalog.index or not s.catalog.localized:
                raise ValueError(modal.status.text() or modal.footer.text())
            snap(modal, "15-tiers")
            details = s.catalog.report(s.candidate)
            assert details and details["rows"][0]["tier"] == 4
            modal.library_mode("Lizardscale Boots", details["rows"][0]["mod"], 38)
            snap(modal, "16-search")
            modal.reject()
            modal.deleteLater()
            again = Session(profile, planner, log)
            assert again.catalog.index and again.catalog.localized
            reopened = again.catalog.report(s.candidate)
            assert reopened and reopened["rows"][0]["room"] == [14]
            w.go(0)
        w.go(1)
        snap(w, "04-tree")
        if download:
            assert not bundled
            w.download_tree()
            end = time.monotonic() + 240
            while w.loading_tree and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.04)
            if w.loading_tree or not j.NODES:
                raise RuntimeError(w.tree_message or "Download failed")
            assert len(j.NODES) == 5422 and s.path_nodes[-1] == "rage6"
            snap(w, "05-online-once")
            j.NODES.clear()
            cold = Session(profile, planner, log)
            assert len(j.NODES) == 5422 and cold.path_nodes[-1] == "rage6"
        w.go(2)
        snap(w, "06-gems")
        w.go(3)
        dialog = PrioritiesDialog(w)
        hidden(dialog)
        dialog.suggest_button.click()
        assert dialog.chosen == ["life", "cold"]
        snap(dialog, "07-priorities")
        assert s.set_priorities(dialog.chosen)
        dialog.close()
        pinned = s.stage["path"]
        w.change_stage(pinned)
        if j.NODES:
            w.goal("rage1")
            assert s.path_nodes[-1] == "rage1"
        w.inspect(ring("Old Ring", 10), True)
        w.inspect(ring("Azure Band", 30))
        result = s.comparison()
        assert result and result["tone"] == "good" and "+20" in w.overlay.message
        snap(w, "08-items")
        w.go(6)
        notes = NotesDialog(w)
        hidden(notes)
        notes.title_edit.setText("Личный маршрут")
        notes.editor.setPlainText(
            "1–14\nПроверь предметы в первом акте.\n\n15–50\nНайди кольцо и проверь сопротивление холоду."
        )
        snap(notes, "09-notes")
        notes.finish()
        assert notes.result()
        group = save_notes(notes.title_edit.text(), notes.editor.toPlainText(), profile / "guides")
        w.edited_pack(group)
        assert s.group == group and "Найди кольцо" in s.tip and not s.priorities and not s.targets
        w.go(0)
        snap(w, "10-plan")
        w.go(6)
        snap(w, "11-library")
        search = w.view.findChild(GuideSearch)
        assert search is not None
        search.setText("искРА")
        snap(w, "19-library-search")
        assert search.counter.text() == "Найдено   1 из 2" and s.group == group
        search.setText("неизвестный гайд")
        snap(w, "20-library-empty")
        assert search.empty.isVisible() and s.group == group
        search.clear()
        assert not search.empty.isVisible() and s.group == group
        w.resize(1150, 865)
        snap(w, "12-library-wide")
        w.change_guide(first)
        assert s.priorities == ["life", "cold"] and s.fixed and s.fixed["path"] == pinned
        if j.NODES:
            assert s.path_nodes[-1] == "rage1"
        emit("Connected to test.login.pathofexile2.com in 21ms.")
        emit(": Flint (Warrior) is now level 17")
        assert not s.stage and not s.items and not s.checks
        w.go(0)
        snap(w, "13-new-hero")
        w.change_guide(first)
        assert not s.priorities and not s.fixed and not s.player.get("goal")
        assert s.set_priorities(["mana"])
        if not w.overlay.isVisible():
            w.pin_panel()
        w.overlay.select(3)
        snap(w.overlay, "17-same-guide")
        assert "Flint" in [q.text() for q in w.overlay.findChildren(QLabel) if q.isVisible()]
        w.change_guide(group)
        assert not s.priorities
        emit("Connected to test.login.pathofexile2.com in 21ms.")
        emit(": Mira (Sorceress) is now level 18")
        w.overlay.select(3)
        snap(w.overlay, "18-return")
        assert "Mira" in [q.text() for q in w.overlay.findChildren(QLabel) if q.isVisible()]
        w.close()
        again = Session(profile, planner, log)
        assert (
            again.group == first
            and again.priorities == ["life", "cold"]
            and again.fixed
            and again.fixed["path"] == pinned
            and again.items["Ring1"]["name"] == "Old Ring"
        )
        assert again.data["players"]["flint"]["group"] == group
        assert again.data["players"]["flint"]["priorities"][first] == ["mana"]
        assert not list(planner.glob("*"))
    evidence = {
        "fresh": True,
        "bundled_tree": bundled,
        "tree_downloaded_and_reopened": download,
        "catalog_bundled": bundled_catalog,
        "catalog_downloaded_and_reopened": catalog_download,
        "groups": 2,
        "stage_before": 14,
        "stage_after": 15,
        "selection_restored": True,
        "separate_players": True,
        "same_guide_separate_priorities": True,
        "pin_restored": True,
        "library_search": True,
        "goal_restored": bool(j.NODES),
        "personal_comparison": result["verdict"],
        "geometry": events,
        "verified": not events,
    }
    (out / "friends.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf8")
    return int(bool(events))
