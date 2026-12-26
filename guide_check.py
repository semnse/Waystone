"""Read-only comparison of an active guide stage, the linked hero and a copied PoB2 code."""

import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit, QVBoxLayout

import equipment_link
import pob_sync
import wardrobe_import
from design import GOLD, MINT, btn, row, txt


def _name(value):
    return " ".join(value.split())[:96] if isinstance(value, str) else ""


def _unique(groups):
    # Ambiguous links must never be matched just because they share a name.
    links = {}
    for name, supports in groups:
        if name and name in links:
            links[name] = None
        elif name:
            links[name] = tuple(x for x in supports if x)
    return links


def exported_links(raw):
    root = wardrobe_import._root(raw)
    skills = root.findall("Skills")
    if len(skills) != 1:
        raise ValueError("В коде нет одного списка камней.")
    section = skills[0]
    sets = section.findall("SkillSet")
    active = [g for g in sets if g.get("id") == section.get("activeSkillSet", "1")] if sets else [section]
    if len(active) != 1:
        raise ValueError("В коде не определён активный набор камней.")
    groups = []
    for group in active[0].findall("Skill"):
        if group.get("enabled") == "false":
            continue
        mains = []
        gems = []
        for g in group.findall("Gem"):
            if g.get("enabled") == "false":
                continue
            name = _name(g.get("nameSpec"))
            if not name:
                continue
            if "Support" in g.get("gemId", "") or g.get("skillId", "").startswith("Support"):
                gems.append(name)
            else:
                mains.append(name)
        if len(mains) == 1:
            groups.append((mains[0], gems))
    if not groups:
        raise ValueError("Нет однозначных связок. Проверь выбранный вариант на сайте.")
    return _unique(groups)


def hero_links(s):
    """No automatic import or fallback to another character, league or weapon set."""
    link = s.player.get(pob_sync.KEY)
    if s.awaiting_hero or not s.context[0]:
        return {}, "Сначала подтверди героя"
    if isinstance(link, dict) and link.get("path"):
        try:
            path = Path(link["path"])
            stamp = equipment_link._snapshot(path)
            name, identity, hero, _, _ = pob_sync._read(path, stamp)
            if (
                s.context[0].casefold() != name
                or identity != link["identity"]
                or link.get("owner") != pob_sync._owner(s)
            ):
                return {}, "У снимка PoB2 другой герой или лига"
            groups = []
            for skill in hero["skills"]:
                if skill.get("support"):
                    continue
                groups.append(
                    (
                        _name(skill.get("typeLine")),
                        [
                            _name(g.get("typeLine"))
                            for g in skill.get("socketedItems", [])
                            if g.get("support")
                        ],
                    )
                )
            date = datetime.fromtimestamp(stamp[3] / 1e9).strftime("%d.%m %H:%M")
            level = hero["level"]
            note = f"PoB2 от {date} · ур. {level}"
            if level != s.level:
                note += f" · журнал {s.level}. Обнови героя перед заменой"
            return _unique(groups), note
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError, RecursionError):
            return {}, "Не удалось проверить снимок героя"
    if s.build_model and s.model_changes() is not None:
        try:
            return exported_links(s.build_model["xml"]), "Сохранённый билд PoB2 · проверь актуальность в игре"
        except (ValueError, KeyError, ET.ParseError):
            pass
    return {}, "Для сверки с героем нужен снимок PoB2"


def local_links(s):
    return _unique((row["name"], row["active_supports"]) for row in s.skills if row["active"])


def diff(original, sample, hero, focus):
    shared = original.keys() & sample.keys()
    if not shared or (focus and focus in original and focus not in sample):
        raise ValueError("Умения не совпадают. Проверь этап и вариант билда у автора.")
    rows = []
    same = 0
    for key in sorted(shared, key=lambda k: (k != focus, k)):
        before, current = original[key], sample[key]
        if before is None or current is None:
            rows.append(key + "   ·   несколько связок, сверь вручную")
            continue
        added = Counter(current) - Counter(before)
        removed = Counter(before) - Counter(current)
        if not added and not removed:
            same += 1
            continue
        lines = [key]
        if added:
            lines.append("+  " + ", ".join(added.elements()))
        if removed:
            lines.append("−  " + ", ".join(removed.elements()))
        if hero.get(key) is not None:
            missing = Counter(current) - Counter(hero[key])
            lines.append(
                "В снимке нет   " + ", ".join(missing.elements())
                if missing
                else "Все указанные поддержки уже есть в снимке героя"
            )
        rows.append("\n".join(lines))
    for label, only in (
        ("Только в коде", sample.keys() - original.keys()),
        ("Только в файле", original.keys() - sample.keys()),
    ):
        if only:
            rows.append(label + "   ·   " + ", ".join(sorted(only)))
    return f"Общих умений {len(shared)}   ·   без изменений {same}\n\n" + (
        "\n\n".join(rows) or "Поддержки совпадают с файлом гайда."
    )


def _show(links, focus):
    if not links:
        return "Нет подтверждённых связок."
    return "\n".join(
        key
        + "   →   "
        + ("несколько вариантов" if links[key] is None else ", ".join(links[key]) or "без поддержек")
        for key in sorted(links, key=lambda k: (k != focus, k))
    )


def reference_url(value):
    try:
        parts = urlsplit(value)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or not re.fullmatch(r"(?:www\.)?mobalytics\.gg", parts.hostname)
            or not parts.path.startswith("/poe-2/builds/")
        ):
            return ""
        return "https://" + parts.hostname + parts.path
    except (ValueError, TypeError):
        return ""


class GuideCheck(QDialog):
    def __init__(self, w):
        super().__init__(w)
        s = w.s
        self.owner = w
        self.snapshot = s.link_context
        self.focus = s.focus_skill
        self.local = local_links(s)
        self.hero, self.note = hero_links(s)
        self.setWindowTitle("Waystone · Сверка гайда")
        self.resize(720, 558)
        self.source = reference_url(s.stage.get("source_url", ""))
        self.stage = _name(s.stage["title"])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(9)
        lay.addWidget(row((txt(self.stage, "section", True), 1), btn("Гайд автора", self.open_source, "go")))
        lay.addWidget(txt(self.note, "caption", True, GOLD))
        lay.addWidget(
            txt(
                "У автора выбери нужный этап и скопируй Path of Building Code. Сравнение не меняет файл гайда или героя.",
                "caption",
                True,
            )
        )
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setAccessibleName("Различия в связках")
        self.baseline = (
            "ФАЙЛ ГАЙДА   /   "
            + self.stage
            + "\n"
            + _show(self.local, self.focus)
            + "\n\nСНИМОК ГЕРОЯ\n"
            + _show(self.hero, self.focus)
        )
        self.report.setPlainText(self.baseline)
        lay.addWidget(self.report, 1)
        self.status = txt(
            "Сайт не опрашивается. Для разбора изменений в тексте гайда скопируй вопрос для чата.",
            "caption",
            True,
            MINT,
        )
        lay.addWidget(self.status)
        lay.addWidget(
            row(
                btn("Сверить код из буфера", self.compare, "primary"),
                btn("Для чата", self.copy, "go", "Скопировать вопрос и названия камней без отправки"),
                None,
                btn("Закрыть", self.reject, "ghost"),
            )
        )

    def current(self):
        if not self.owner.player_ready() or self.owner.s.link_context != self.snapshot:
            self.reject()
            return False
        return True

    def open_source(self):
        if self.current():
            self.owner.source()

    def compare(self):
        if not self.current():
            return
        try:
            sample = exported_links(QApplication.clipboard().text())
            report = diff(self.local, sample, self.hero, self.focus)
        except (ValueError, ET.ParseError, RecursionError):
            self.report.setPlainText(self.baseline)
            self.status.setText(
                "Не удалось сопоставить код. Скопируй код PoB2 того же билда с нужным умением."
            )
            return
        self.report.setPlainText(report)
        self.status.setText(
            "Показаны отличия от файла, а не дата обновления. Автор и этап вставленного кода не проверяются."
        )

    def copy(self):
        if not self.current():
            return
        prompt = (
            "Сверь актуальный гайд автора "
            + (self.source or "(добавь ссылку автора)")
            + " с указанным этапом. "
            "Что изменилось для моего героя? Укажи первое действие, не предлагай уже установленные камни. "
            "Отдели новые варианты билда от обновления этой связки, проверь противоречия с текстом.\n"
            + self.note
            + "\n\n"
            + self.baseline
        )
        QApplication.clipboard().setText(prompt)
        self.status.setText(
            "Вопрос и названия камней скопированы. Вставь их в чат PoE 2. Ничего не отправлено."
        )


def show(w):
    if not w.player_ready() or not w.s.stage:
        return
    w.drops.stop()
    w.kit.stop()
    dialog = GuideCheck(w)
    dialog.exec()
    dialog.deleteLater()
    w.refresh_screen()
