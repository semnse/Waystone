"""Waystone pages. All imported strings go into plain-text widgets."""

import re
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QSizePolicy

import atlas_guide
import atlas_passives
import endgame
import guide_check
import journey as j
import plan_view
import pob_start
from artwork import Landscape, with_icon
from design import (
    GOLD,
    MINT,
    MUTED,
    TEXT,
    Atlas,
    ElidedLabel,
    btn,
    check,
    combo,
    frame,
    line,
    row,
    txt,
)
from gearpage import equipment as build_equipment
from overlay import COMPARE_KEYS, SCALE, TRANSPARENCY, compare_key

if TYPE_CHECKING:
    from waystone import Window

TABS = ["Сейчас", "Дерево", "Камни", "Вещи", "Кампания", "Настройки", "Мои гайды", "Добыча"]


def section(head, *actions):
    return row(txt(head, "heading"), None, *actions)


def columns(*values):
    w = row(*values, gap=16)
    for value in values:
        inner = value[0] if isinstance(value, tuple) else value
        inner.setMinimumWidth(0)
        inner.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return w


def panel(label, action=None, role="panel", pad: int | tuple[int, int, int, int] = 18, gap=9):
    f, col = frame(role, pad, gap)
    if label:
        col.addWidget(row(txt(label, "eyebrow"), None, action) if action else txt(label, "eyebrow"))
    return f, col


def pack_title(key, builds, i):
    b = builds[0]
    name = j.short_build(b)
    return f"{name}  ·  {b['author'] or 'без автора'}  ·  {len(builds)} эт." + (
        f"  ·  импорт {i}"
        if not key.startswith(("https://", "http://")) and re.match("[a-f0-9]{32}/", key)
        else ""
    )


def wrap_name(v, length=30):
    return v if len(v) <= length else v[: length - 1] + "…"


def inactive_supports(skill):
    parts = []
    for piece in skill["support_details"]:
        if piece["active"]:
            continue
        tail = ""
        if piece["has_interval"]:
            tail = f" ({piece['start']}–{piece['end']})"
        parts.append(piece["name"] + tail)
    return "   ·   ".join(parts)


def badge_link(text, fn, mark):
    return with_icon(btn(text, fn, "ghost"), mark, MINT, 17)


def dashboard(self: "Window", lay):
    s = self.s
    if not s.awaiting_hero and endgame.active(s):
        if self.plan_page:
            plan_view.page(self, lay)
            return
        lay.addWidget(row(btn("Вернуться к плану", self.show_plan, "primary"), None))
    self.pob_connection.panel(lay)
    lay.addWidget(Landscape(s))
    if not s.awaiting_hero and (s.nav.atlas or s.snap.get("atlas_log")) and s.stage:
        pending_nodes = len(atlas_passives.journal_changes(s))
        caption = f"Атлас  ·  сверить {pending_nodes}" if pending_nodes else "Атлас  ·  план"
        lay.addWidget(
            row(
                btn("Добыча за карту", lambda: self.go(7), "primary"),
                btn(caption, self.open_atlas_tree, "go"),
                btn("Сверить гайд", lambda: guide_check.show(self), "go")
                if not s.stage_gap and s.skills
                else None,
                None,
            )
        )
    if not s.stage:
        box, body = panel("НАЧАЛО РАБОТЫ", gap=13)
        body.addWidget(
            txt("Выбери гайд для своего героя" if s.groups else "Начни со своего гайда", "heading", True)
        )
        body.addWidget(
            txt(
                f"Найдено гайдов — {len(s.groups)}. Открой библиотеку и выбери сборку. Выбор сохранится для этого героя."
                if s.groups
                else "Перетащи сюда .build или ZIP с этапами. Для статьи или видео можно записать подсказки по уровням.",
                "body",
                True,
            )
        )
        body.addWidget(
            row(
                btn("Мои гайды", lambda: self.go(6), "primary")
                if s.groups
                else btn("Добавить .build или ZIP", self.import_files, "primary"),
                btn("Из текста", self.create_notes),
                btn("Как загрузить", lambda: self.go(6), "ghost")
                if not s.groups
                else btn("Добавить .build или ZIP", self.import_files),
                None,
            )
        )
        body.addWidget(line())
        status = (
            "Укажи Client.txt из папки logs установленной игры."
            if s.snap["error"]
            else "Журнал подключён. Выбери гайд, чтобы сравнить цели с прогрессом."
        )
        body.addWidget(
            row(
                (txt(status, "caption", True), 1),
                btn("Указать героя", self.confirm_dialog, "mini")
                if not s.snap["name"]
                else btn("Настройки", lambda: self.go(5), "mini"),
            )
        )
        lay.addWidget(box)
        return
    path = s.path_nodes
    is_notes = not s.stage_gap and not s.stage.get("passives") and bool(s.description)
    left, a = panel(
        "ЭТАП ГАЙДА" if s.stage_gap else "ПОДСКАЗКА ЭТАПА" if is_notes else "СЛЕДУЮЩЕЕ ОЧКО",
        badge_link("Мои гайды", lambda: self.go(6), "book")
        if is_notes or s.stage_gap
        else badge_link("Дерево", lambda: self.go(1), "tree"),
        gap=8,
    )
    if s.stage_gap:
        if s.transition:
            at, stage = s.transition
            a.addWidget(txt("Следующий этап", "display", True))
            a.addWidget(txt(j.upcoming(s), "body", True))
            a.addWidget(
                txt(
                    "Переключится автоматически. Чтобы изучить этап заранее, открой предпросмотр.",
                    "caption",
                    True,
                )
            )
            a.addWidget(row(btn("Посмотреть этап", lambda: self.preview_stage(stage, at), "go"), None))
        else:
            a.addWidget(txt("Диапазоны закончились", "display", True))
            a.addWidget(
                txt(
                    "Выбери вариант наверху или проверь обновления в «Моих гайдах». Для просмотра последнего этапа закрепи его вручную.",
                    "body",
                    True,
                )
            )
            a.addWidget(
                row(
                    btn(
                        "Закрепить " + j.readable_stage(s.stage),
                        lambda: self.change_stage(s.stage["path"]),
                        "go",
                    ),
                    None,
                )
            )
        a.addStretch()
    elif path:
        a.addWidget(txt(j.title(path[1]), "heading", True))
        a.addWidget(txt(j.describe(path[1]) or "Сверь свойство в дереве", "strong", True, MINT))
        atlas = Atlas(s)
        if not s.awaiting_hero:
            atlas.picked.connect(self.goal)
        atlas.setFixedHeight(171)
        a.addWidget(atlas)
        a.addWidget(
            row((txt(j.title(path[-1]), "title", True), 1), txt(f"{len(path) - 1} очк. до цели", "gold"))
        )
        a.addWidget(
            txt(
                f"Взято по гайду   {len(s.hit)} / {len(s.targets)}     ·     Вне этапа   {len(s.known) - len(s.hit)}",
                "caption",
                True,
            )
        )
    elif is_notes:
        a.addWidget(txt(j.readable_stage(s.stage), "heading", True))
        a.addWidget(txt(s.description[:490] + ("…" if len(s.description) > 490 else ""), "body", True))
        a.addStretch()
        a.addWidget(btn("Открыть весь текст", lambda: self.go(2), "go"))
    elif not j.NODES and s.targets:
        a.addWidget(txt("Подключи карту пассивок", "display", True))
        a.addWidget(
            txt(
                "Для расчёта пути нужен справочник GGG. Загрузи его один раз во вкладке «Дерево». Камни и сравнение вещей уже доступны.",
                "body",
                True,
            )
        )
        a.addWidget(btn("Подключить дерево", lambda: self.go(1), "primary"))
        a.addStretch()
    else:
        a.addWidget(txt("Сверь дерево в игре", "display", True))
        a.addWidget(txt(self.no_path(), "body", True))
        a.addStretch()
    right, side = frame(gap=14)
    here = s.snap["zone"] or s.snap["area_id"] or "Неизвестная зона"
    route_label = "ATLAS" if s.nav.atlas else f"АКТ {s.act}" if s.act else "МАРШРУТ"
    zone_label = route_label + (f"   /   ЗОНА УР. {s.snap['area_level']}" if s.snap["area_level"] else "")
    place, q = panel(
        zone_label, badge_link("Atlas" if s.nav.atlas else "Кампания", self.open_route, "map"), gap=7
    )
    q.addWidget(txt(here, "section", True))
    if s.nav.go:
        q.addWidget(txt("Дальше  →  " + s.nav.go, "strong", True, GOLD))
    if s.nav.progress:
        q.addWidget(txt(s.nav.progress, "caption", True, MINT))
    if s.nav.travel:
        q.addWidget(txt(s.nav.travel, "body", True))
        q.addStretch()
    elif s.quest:
        target = ("" if j.matches(s.quest, here) else s.quest[0] + "   ·   ") + s.quest[1]
        q.addWidget(txt(target, "body", True))
        q.addStretch()
        q.addWidget(
            row(
                (
                    txt(
                        s.quest[2] or "Отметь после выполнения",
                        "caption",
                        True,
                        MINT if s.quest[2] else MUTED,
                    ),
                    1,
                ),
                self.player_control(btn("Отметить шаг", lambda: self.mark(s.qkey, True), "go")),
            )
        )
        pending = s.nav.nearby
        if pending:
            sidequest = pending[0]
            q.addWidget(line())
            q.addWidget(
                row(
                    (txt(sidequest["label"], "gold"), 1),
                    btn("Подробнее", lambda: self.sidequest(sidequest["key"]), "ghost"),
                )
            )
            q.addWidget(txt(sidequest["action"], "", True))
            if sidequest["reward"]:
                q.addWidget(txt(sidequest["reward"], "caption", True, MINT))
    elif not s.nav.go:
        q.addWidget(txt("Нет шага для текущей зоны. Открой маршрут и выбери акт.", "body", True))
        q.addStretch()
    skills, k = panel(
        "СВЯЗКА УМЕНИЙ" if s.skills else "ВАЖНЫЕ СВОЙСТВА",
        badge_link("Камни", lambda: self.go(2), "gem")
        if s.skills
        else badge_link("Вещи", lambda: self.go(3), "gear"),
        gap=7,
    )
    choice = next((x for x in s.skills if x["active"] and not s.checks.get(j.gem_key(x))), None)
    if choice:
        k.addWidget(txt(choice["name"], "section", True))
        if change := choice.get("support_change"):
            k.addWidget(txt(change, "body", True, MINT))
        if active := choice.get("active_supports", choice["supports"]):
            k.addWidget(txt("   ·   ".join(active), "caption", True, GOLD))
    if not s.skills and s.profile == "generic":
        k.addWidget(txt(s.gear_summary, "body", True))
        k.addWidget(self.player_control(btn("Приоритеты вещей", self.edit_priorities, "go")))
    else:
        k.addWidget(txt(s.tip, "body", True))
    if s.next_level:
        k.addWidget(txt(f"Следующее изменение по файлу   ·   ур. {s.next_level}", "caption", True, MINT))
    k.addStretch()
    side.addWidget(place)
    side.addWidget(skills)
    lay.addWidget(columns((left, 11), (right, 10)))
    inv, v = panel("", pad=(17, 14, 17, 14), gap=10)
    v.addWidget(
        row(
            (txt("Сравнить находку" if s.items else "С чего начать сравнение", "title", True), 1),
            badge_link(f"Вещи  ·  {len(s.items)}", lambda: self.go(3), "gear"),
        )
    )
    if s.data.get("keys", True):

        def step(hot, description):
            if self.quick_f5 and hot == self.hot[0]:
                return row(txt(hot, "keycap"), (txt("Сравнить под курсором в игре", "", True), 1), gap=8)
            return row(
                txt("Ctrl+C", "keycap"),
                txt("→", "caption"),
                txt(hot, "keycap"),
                (txt(description, "", True), 1),
                gap=8,
            )

        v.addWidget(
            columns(
                (
                    step(self.hot[1], "Запомнить одну вещь")
                    if s.items
                    else row(
                        self.player_control(btn("Мой комплект", self.open_kit, "go")),
                        (txt("Все вещи без F6", "caption", True), 1),
                    ),
                    1,
                ),
                (step(self.hot[0], "Сравнить находку"), 1),
            )
        )
    else:
        v.addWidget(
            txt("Открой «Вещи» и вставь скопированный предмет. Горячие клавиши выключены.", "caption", True)
        )
    lay.addWidget(inv)
    if not s.stage_gap and s.transition and (preview := j.upcoming(s)):
        at, following = s.transition
        lay.addWidget(
            row(
                (txt(preview, "caption", True), 1),
                btn("Посмотреть этап", lambda: self.preview_stage(following, at), "ghost"),
            )
        )


def no_path(self: "Window"):
    s = self.s
    if s.stage_gap:
        return "Выбери диапазон вручную, чтобы посмотреть пассивные умения."
    return (
        "Выбери гайд во вкладке «Мои гайды»."
        if not s.stage
        else "В файле нет узлов для этого уровня. Проверь заметки и этап гайда."
        if not s.targets
        else "Подключи справочник GGG во вкладке «Дерево»."
        if not j.NODES
        else "Не вижу взятых узлов в журнале. Открой в игре P → Build Planner и возьми первый узел по подсветке."
        if not s.known
        else "Все узлы файла найдены в журнале. Проверь следующий этап."
        if len(s.hit) == len(s.targets)
        else "От известных узлов нет прямого маршрута по этому этапу. Проверь класс, пропуски в журнале и очки восхождения."
    )


def tree(self: "Window", lay):
    s = self.s
    if not j.NODES:
        lay.addWidget(section("Дерево пассивок"))
        box, body = panel("СПРАВОЧНИК GGG", role="hero", gap=12)
        body.addWidget(txt("Один раз загрузи карту", "display", True))
        body.addWidget(
            txt(
                "Карта нужна для названий узлов и маршрута. Кнопка получит общедоступный файл с GitHub Grinding Gear Games. Профиль и журнал игры не отправляются.",
                "body",
                True,
            )
        )
        body.addWidget(
            txt(
                "Можно также выбрать файл data.json из этой же выгрузки. Программа проверит содержимое и сохранит его на этом компьютере.",
                "caption",
                True,
            )
        )
        fetch = btn("Получить с GitHub", self.download_tree, "primary")
        local = btn("Выбрать data.json", self.pick_tree)
        for action in (fetch, local):
            action.setEnabled(not self.loading_tree)
        body.addWidget(row(fetch, local, btn("Источник  ↗", self.tree_source_link, "ghost"), None))
        if self.tree_message:
            body.addWidget(txt(self.tree_message, "strong", True, GOLD))
        lay.addWidget(box)
        if s.targets:
            lay.addWidget(
                txt(
                    f"Из журнала совпало {len(s.hit)} из {len(s.targets)} идентификаторов этапа.",
                    "caption",
                    True,
                )
            )
        return
    if self.tree_message:
        lay.addWidget(txt(self.tree_message, "caption", True, MINT))
    path = s.path_nodes
    atlas = Atlas(s, True)
    if not s.awaiting_hero:
        atlas.picked.connect(self.goal)
    lay.addWidget(
        section(
            "Дерево пассивок",
            btn("Вся ветка", lambda: atlas.fit(True)),
            btn("К цели", lambda: atlas.fit(False)),
        )
    )
    left, col = panel("", pad=12)
    col.addWidget(atlas, 1)
    col.addWidget(
        row(
            txt("●  Взято", "caption", color=MINT),
            txt("◉  Путь", "caption", color=GOLD),
            txt("○  В гайде", "caption"),
            txt("●  Вне этапа", "caption", color="#c3ace2"),
            None,
        )
    )
    col.addWidget(
        txt(
            "Колесо меняет масштаб. Перетаскивай карту мышью. Чтобы выбрать цель, нажми на узел гайда или его название.",
            "caption",
            True,
        )
    )
    right, r = panel("БЛИЖАЙШАЯ ЦЕЛЬ")
    if path:
        vals = [("Авто · ближайшая ветка", "")]
        vals.extend(
            (f"{j.title(p[-1])}   ·   {len(p) - 1} очк.", p[-1])
            for p in s.routes
            if j.NODES[p[-1]]["big"] or p[-1] == s.player.get("goal")
        )
        goal_combo = combo(vals, s.player.get("goal", ""), self.goal, 245)
        goal_combo.setMinimumWidth(0)
        goal_combo.setMaximumWidth(420)
        goal_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        r.addWidget(self.player_control(goal_combo))
        r.addWidget(txt(j.title(path[-1]), "heading", True))
        r.addWidget(txt(j.describe(path[-1]), "", True, GOLD))
        r.addWidget(line())
        r.addWidget(txt(f"От узла {j.title(path[0])}   ·   {path[0]}", "caption", True))
        for i, k in enumerate(path[1:7], 1):
            r.addWidget(txt(f"{i}   {j.title(k)}", "strong", True, MINT if i == 1 else TEXT))
            if i == 1:
                r.addWidget(txt(f"{j.describe(k)}   ·   {k}", "caption", True))
        if len(path) > 7:
            r.addWidget(txt(f"Дальше ещё {len(path) - 7} очк.", "caption"))
    else:
        atlas.fit(True)
        r.addWidget(txt(self.no_path(), "body", True))
    r.addStretch()
    r.addWidget(line())
    r.addWidget(
        txt(
            "Путь предлагает Waystone. Порядок автора, свободные очки и набор оружия в журнале не указаны. Сверь с P → Build Planner.",
            "caption",
            True,
        )
    )
    lay.addWidget(columns((left, 16), (right, 10)))
    extra = [k for k in s.known if k not in s.targets]
    unknown = [k for k in s.targets if k not in j.NODES]
    lay.addWidget(
        txt(
            f"В журнале {len(s.known)} узлов   ·   В этапе {len(s.targets)}   ·   Совпало {len(s.hit)}   ·   Вне этапа {len(extra)}",
            "strong",
            True,
        )
    )
    if extra:
        later = {
            k
            for build in s.builds
            if not build["manual"] and build["start"] > s.level
            for k in stage_passives(build)
        }
        lay.addWidget(
            txt(
                "Вне этапа   ·   "
                + ", ".join(s.known[k] + (" (есть дальше)" if k in later else "") for k in extra)
                + ". Перед сбросом проверь в игре.",
                "",
                True,
                GOLD,
            )
        )
    if unknown:
        lay.addWidget(txt("Нет в справочнике GGG 1.0   ·   " + ", ".join(unknown), "caption", True))
    lay.addWidget(
        row(
            txt("Узлы этапа", "display"),
            None,
            combo(
                [("Все узлы", 0), ("Только взятые", 1), ("Пока не видны", 2), ("Восхождение", 3)],
                self.treefilter,
                self.filter_nodes,
            ),
        )
    )
    for key in s.targets:
        taken = key in s.known
        if (
            (self.treefilter == 1 and not taken)
            or (self.treefilter == 2 and taken)
            or (self.treefilter == 3 and not j.NODES.get(key, {}).get("special"))
        ):
            continue
        name = j.title(key)
        actions = (
            [self.player_control(btn("Цель", lambda t=key: self.goal(t), "mini"))]
            if any(p[-1] == key for p in s.routes)
            else []
        )
        lay.addWidget(
            row(
                txt("●" if taken else "○", "strong", color=MINT if taken else MUTED),
                (txt(name, "strong", True), 4),
                (txt(j.describe(key) or key, "caption", True), 7),
                *actions,
            )
        )
        for piece in s.passive_details:
            if piece["id"] == key and piece["active"] and piece["note"]:
                lay.addWidget(txt(piece["note"], "caption", True, GOLD))
        lay.addWidget(line())


def stage_passives(build):
    return (x if isinstance(x, str) else x["id"] for x in build.get("passives", []))


def skills_page(self: "Window", lay):
    s = self.s
    if s.stage_gap:
        lay.addWidget(section("Камни и ротация"))
        lay.addWidget(txt("Выбери этап в списке наверху, чтобы увидеть его камни и заметки.", "body", True))
        if s.transition:
            at, following = s.transition
            lay.addWidget(row(btn("Посмотреть этап", lambda: self.preview_stage(following, at), "go"), None))
        return
    pending, verified = j.link_progress(s.skills, s.checks)
    active = len(pending) + len(verified)
    controls = []
    if active and s.stage:
        controls.append(self.player_control(btn("Сверить гайд", lambda: guide_check.show(self), "go")))
    if pending:
        controls.append(btn("К связке", self.show_pending_link, "go", "Открыть первую непроверенную связку"))
    controls.append(
        txt(
            f"Проверено на уровне   {len(verified)} / {active}" if active else j.readable_stage(s.stage),
            "gold",
        )
    )
    lay.addWidget(
        section(
            "Камни и ротация" if s.skills else "Заметки этапа",
            *controls,
        )
    )
    if s.description:
        notes, body = panel("ОПИСАНИЕ ИЗ ГАЙДА")
        body.addWidget(txt(s.description, "body", True))
        lay.addWidget(notes)
    if not s.skills and s.description:
        return
    box, r = panel("ПОСЛЕДОВАТЕЛЬНОСТЬ И УСЛОВИЯ", role="hero", pad=16, gap=7)
    for x in s.tips or [s.tip]:
        r.addWidget(txt(x, "", True))
    lay.addWidget(box)
    if active:
        lay.addWidget(
            txt(
                "Отметь связку после сверки в игре. Стрелка показывает замену поддержки. Изменённую связку проверь заново.",
                "caption",
                True,
            )
        )
    context = s.link_context
    current = [skill for skill in s.skills if skill["active"]]
    inactive = [skill for skill in s.skills if not skill["active"]]
    preview = sorted((skill for skill in inactive if skill["end"] >= s.level), key=lambda x: x["start"])
    earlier = [skill for skill in inactive if skill["end"] < s.level]
    for skill in current + preview + earlier:
        if preview and skill is preview[0]:
            lay.addWidget(txt("Предпросмотр", "section"))
            lay.addWidget(
                txt("Эти умения пока не входят в проверку. Уровни указаны в гайде.", "caption", True)
            )
        elif earlier and skill is earlier[0]:
            lay.addWidget(txt("На прошлых уровнях", "section"))
        key = j.gem_key(skill)
        card, layout = frame("panel", pad=(16, 12, 16, 12), gap=10, horiz=True)
        details, c = frame(gap=5)
        name = skill["name"]
        when = f"с ур. {skill['start']}" if skill["has_interval"] else "без порога в файле"
        if skill["end"] < 100:
            when = f"ур. {skill['start']}–{skill['end']}"
        if s.stage and s.level and s.level < s.stage["start"] and not skill["has_interval"]:
            when = j.readable_stage(s.stage)
        checked = skill["active"] and s.checks.get(key)
        first_pending = pending and skill is pending[0]
        if skill["active"]:
            label = check("", checked, lambda flag, k=key: self.mark(k, flag, context))
            self.player_control(label)
            label.setAccessibleName(name)
            label.setObjectName(key)
            layout.addWidget(label, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(details, 1)
        c.addWidget(
            row(
                (txt(name, "title", True, MINT if checked else GOLD if first_pending else TEXT), 1),
                txt(when, "caption", color=MUTED if skill["active"] else GOLD),
            )
        )
        if change := skill.get("support_change"):
            c.addWidget(txt(change, "body", True, MINT))
        if skill["active_supports"]:
            c.addWidget(txt("   ·   ".join(skill["active_supports"]), "", True, GOLD))
        elif skill["active"]:
            c.addWidget(txt("Без поддержек на этом уровне", "caption", True))
        if other := inactive_supports(skill):
            prefix = "На других уровнях   ·   " if skill["active"] else ""
            c.addWidget(txt(prefix + other, "caption", True))
        if skill["note"]:
            c.addWidget(txt(skill["note"], "caption", True))
        for support in skill["support_details"]:
            if support["active"] and support["note"]:
                c.addWidget(txt(support["name"] + "   ·   " + support["note"], "caption", True, MINT))
        lay.addWidget(card)


def _campaign_focus(self: "Window", rows):
    s = self.s
    current = s.quest
    key = s.qkey
    following = s.nav.next_row
    if s.nav.travel or not any(k == key for k, _ in rows):
        # The filter applies to the list. Keep orientation without offering
        # a completion action for a step outside the selected category.
        block, body = panel("ТЕКУЩИЙ ШАГ", role="hero", gap=6)
        body.addWidget(txt(s.nav.travel or current[0] + "  ·  " + current[1], "body", True))
        if s.nav.progress:
            body.addWidget(txt(s.nav.progress, "caption", True, MINT))
        body.addWidget(txt(s.nav.go, "strong", True, GOLD))
        return block
    label = {
        "route": "ТЕКУЩИЙ ШАГ",
        "bonus": "ВАЖНЫЙ БОНУС" if j.important(key) else "ДОПОЛНИТЕЛЬНО",
        "league": "ЗАДАНИЕ ЛИГИ",
    }[current[3]]
    block, body = panel("", role="hero", pad=(17, 15, 17, 15), gap=12)
    now, col = frame(gap=6)
    col.addWidget(txt(label, "eyebrow"))
    col.addWidget(txt(current[0], "section", True))
    col.addWidget(txt(current[1], "body", True))
    if s.nav.progress:
        col.addWidget(txt(s.nav.progress, "caption", True, MINT))
    if current[2]:
        col.addWidget(txt(current[2], "caption", True, GOLD))
    col.addStretch()
    col.addWidget(
        row(
            self.player_control(btn("Отметить шаг", lambda: self.mark(key, True), "primary")),
            btn(
                "Показать в списке",
                lambda: self.show_quest(key),
                "ghost",
                "Перейти к текущему шагу в списке акта",
            ),
            None,
        )
    )
    if following and key != "quest4.43":
        after, future = frame("nextQuest", (15, 12, 15, 12), gap=6)
        future.addWidget(txt("КУДА ДАЛЬШЕ", "eyebrow", color=GOLD))
        future.addWidget(txt(following[0], "display", True))
        future.addWidget(txt(s.nav.go, "caption", True, GOLD))
        future.addWidget(txt(following[1], "", True))
        if following[2]:
            future.addWidget(txt(following[2], "caption", True, GOLD))
        future.addStretch()
        body.addWidget(columns((now, 11), (after, 10)))
    else:
        body.addWidget(now)
        body.addWidget(txt("Дальше  →  " + s.nav.go, "strong", True, GOLD))
    if self.quest_filter not in ("all", "todo", "zone"):
        return block
    for extra in s.nav.nearby:
        body.addWidget(line())
        body.addWidget(
            row(
                txt(extra["label"], "gold"),
                (txt(extra["short"], "", True), 1),
                btn("К заданию", lambda k=extra["key"]: self.sidequest(k), "go"),
            )
        )
        if extra["reward"]:
            body.addWidget(txt(extra["reward"], "caption", True, MINT))
    return block


def _atlas_route(self: "Window", lay, acts):
    s = self.s
    checks = {} if s.awaiting_hero else s.checks
    snap = {} if s.awaiting_hero else s.snap
    step, go, basis = atlas_guide.suggest(snap, checks)
    lay.addWidget(section("Atlas", btn("Atlas Passive Tree", self.atlas_tree_page, "go"), acts))
    focus, body = panel("LEGACY OF THE PRECURSORS", role="hero", gap=8)
    if step:
        body.addWidget(txt(step.title, "section", True))
        body.addWidget(txt(step.action, "body", True))
    body.addWidget(txt("Дальше  →  " + go, "strong", True, GOLD))
    body.addWidget(txt(basis, "caption", True, MINT))
    if step:
        action = self.player_control(btn("Отметить шаг", lambda: self.mark(step.key, True), "primary"))
        body.addWidget(row(action, None, btn("К наградам акта 6", lambda: self.set_act(6), "ghost")))
    lay.addWidget(focus)

    advice = atlas_passives.for_session(s)
    lay.addWidget(
        row(
            txt(advice.title, "gold"),
            (txt(advice.summary, "strong", True), 1),
            btn("Порядок прокачки", self.atlas_tree_page, "go"),
        )
    )

    tips, body = panel("КАК ВЫБИРАТЬ КАРТЫ   /   1.0", gap=8)
    for heading, advice in atlas_guide.TIPS:
        label = txt(heading, "gold")
        label.setFixedWidth(139)
        body.addWidget(row(label, (txt(advice, "body", True), 1)))
    lay.addWidget(tips)

    steps, body = panel("МОИ ОТМЕТКИ", gap=9)
    body.addWidget(
        txt(
            "Отметь последний выполненный шаг. Предыдущие флажки останутся без изменений. В парных ветках отметь каждую находку отдельно.",
            "caption",
            True,
        )
    )
    for item in atlas_guide.STEPS.values():
        key = item.key
        flag = self.player_control(check("", checks.get(key), lambda value, k=key: self.mark(k, value)))
        flag.setAccessibleName(item.title)
        flag.setObjectName(key)
        summary, details = frame(gap=3)
        details.addWidget(txt(item.title, "strong", True, MINT if step and item.key == step.key else TEXT))
        details.addWidget(txt(item.action, "caption", True))
        body.addWidget(line())
        body.addWidget(row(flag, (summary, 1)))
    lay.addWidget(steps)
    lay.addWidget(
        row(
            btn(
                "Этапы задания  ↗",
                lambda: QDesktopServices.openUrl(QUrl("https://poe2db.tw/us/Legacy_of_the_Precursors")),
                "ghost",
            ),
            btn(
                "Путевые камни  ↗",
                lambda: QDesktopServices.openUrl(QUrl("https://poe2db.tw/us/Waystones")),
                "ghost",
            ),
            None,
        )
    )


def _atlas_access(self: "Window", lay, advice):
    box, body = panel("ДОСТУП К УЗЛАМ")
    body.addWidget(
        txt(
            "Отметь то, что уже завершил в игре. Учтены и твои отметки в Legacy of the Precursors. "
            "Для бонусов важен уровень области, а не уровень героя.",
            "body",
            True,
        )
    )
    for code in atlas_passives.MILESTONES:
        key = "atlas_gate." + code
        marked = bool(self.s.checks.get(key)) and not self.s.awaiting_hero
        flag = self.player_control(check("", marked, lambda value, k=key: self.mark(k, value)))
        title = atlas_passives.GATES[code]
        flag.setAccessibleName(title)
        flag.setObjectName(key)
        if code == "gateway":
            title += "  ·  достаточно одних ворот"
        state = "Отмечено" if marked else "Учтено по этапу" if code in advice.gates else "Нет отметки"
        body.addWidget(line())
        body.addWidget(
            row(
                flag,
                (txt(title, "strong", True), 1),
                txt(state, "caption", color=MINT if code in advice.gates else MUTED),
            )
        )
    body.addWidget(
        txt(
            "Ancient Gateway не открывает вторую часть дерева. Для Burning Monolith нужна победа над Arbiter of Ash.",
            "caption",
            True,
            GOLD,
        )
    )
    lay.addWidget(box)


def _atlas_tree(self: "Window", lay):
    advice = atlas_passives.for_session(self.s)
    current = advice.next_node
    pages = [
        ("Следующий узел", -1),
        *((f"Приоритет {i * 15 + 1}–{i * 15 + 15}", i) for i in range(5)),
        ("Доступ к узлам", 5),
    ]
    select = combo(pages, self.atlas_page, self.atlas_tree_page, 186)
    select.setAccessibleName("Раздел Atlas Passive Tree")
    lay.addWidget(
        section(
            "Atlas Passive Tree",
            self.player_control(btn("Открыть снимок", self.atlas_from_file, "go")),
            btn("К маршруту", lambda: self.set_act(-1), "ghost"),
            select,
        )
    )
    changes = atlas_passives.journal_changes(self.s)
    if changes:
        import_button = btn(f"Сверить с журналом   ·   {len(changes)}", self.atlas_from_log, "primary")
        import_button.setEnabled(bool(self.s.snap.get("character_confirmed")))
        note = (
            "Новые отметки и снятые узлы. Перед записью проверь лигу и героя."
            if import_button.isEnabled()
            else "Сначала подтверди героя."
        )
        lay.addWidget(row(import_button, (txt(note, "caption", True), 1)))
    elif self.s.data.get("keys", True):
        lay.addWidget(
            txt(
                f"{self.atlas_hotkey} в игре — один снимок окна PoE 2. Открой основное дерево и убери курсор с узлов. Перед сохранением проверь список.",
                "caption",
                True,
            )
        )
    count = len(advice.marked)
    box, body = panel(
        "СЛЕДУЮЩИЙ УЗЕЛ", txt(f"Отмечено   {count} / {len(advice.order)}", "gold"), role="hero", gap=6
    )
    title = current.name if current else advice.summary
    body.addWidget(txt(title, "section", True))
    if current:
        body.addWidget(txt(current.path_hint, "strong", True, GOLD))
        body.addWidget(txt(current.why, "body", True))
        if current.gate:
            body.addWidget(txt(current.requirement, "caption", True, MINT))
    if advice.waiting:
        body.addWidget(
            txt(
                f"{advice.waiting.name} ждёт отметки в «Доступ»   ·   {atlas_passives.GATES[advice.waiting.gate]}",
                "caption",
                True,
                GOLD,
            )
        )
    action = (
        self.player_control(btn("Уже взял", lambda: self.mark(current.key, True), "primary"))
        if current
        else None
    )
    body.addWidget(
        row(
            action,
            btn("К списку", self.atlas_tree_page, "go")
            if self.atlas_page == 5
            else btn("Доступ", lambda: self.atlas_tree_page(5), "go"),
            (txt(advice.source, "caption", True), 1),
        )
    )
    lay.addWidget(box)
    if self.atlas_page == 5:
        _atlas_access(self, lay, advice)
        return

    page = self.atlas_page
    if page < 0:
        page = advice.order.index(current or advice.waiting or advice.order[0]) // 15
    start = page * 15
    upcoming = advice.upcoming()
    if len(upcoming) > 1:
        lay.addWidget(txt("Затем   " + "  →  ".join(n.name for n in upcoming[1:]), "strong", True, MINT))
    exploring = advice.title == "Исследование"
    heading = (
        "Исследование   ·   после Mountain Mastery"
        if exploring
        else (
            "Cyclone  ·  сначала Shrines и Waystones"
            if advice.title == "Cyclone"
            else "Общий маршрут  ·  Strongboxes и Waystones"
        )
    )
    lay.addWidget(
        row(
            (txt(heading, "display", True), 1),
            self.player_control(
                btn(
                    "Обычный план" if exploring else "После Mountain Mastery",
                    lambda: self.mark("atlas_explore", not exploring),
                    "go",
                )
            ),
        )
    )
    lay.addWidget(txt(advice.strategy, "body", True))
    lay.addWidget(
        txt(
            "Номера задают приоритет. Закрытые ветки пропускаются. Проверь отметки по снимку или поставь их вручную.",
            "caption",
            True,
        )
    )
    listing, body = panel("", gap=8)
    for i, item in enumerate(advice.order[start : start + 15], start + 1):
        marked = item.skill in advice.marked
        flag = self.player_control(check("", marked, lambda value, k=item.key: self.mark(k, value)))
        flag.setAccessibleName(item.name)
        flag.setObjectName(item.key)
        if i != start + 1:
            body.addWidget(line())
        block, details = frame(gap=4)
        tone = MINT if item == current else MUTED if marked else TEXT
        details.addWidget(txt(f"{i}.  {item.name}", "strong", True, tone))
        details.addWidget(txt(item.path_hint, "caption", True, GOLD if not marked else MUTED))
        details.addWidget(txt(item.why, "caption", True))
        if item.gate:
            ready = item.gate in advice.gates
            details.addWidget(
                txt(
                    ("Условие отмечено" if ready else "Нужно пройти") + "  ·  " + item.requirement,
                    "small",
                    True,
                    MINT if ready else GOLD,
                )
            )
        body.addWidget(row(flag, (block, 1)))
    lay.addWidget(listing)
    lay.addWidget(
        row(
            btn(
                "Дерево в PoE2DB  ↗",
                lambda: QDesktopServices.openUrl(QUrl("https://poe2db.tw/us/atlas-skill-tree/")),
                "ghost",
            ),
            None,
            btn("Следующие 15", lambda: self.atlas_tree_page(page + 1), "go") if page < 4 else None,
        )
    )


def campaign(self: "Window", lay):
    s = self.s
    act = self.act_choice or (-1 if s.nav.atlas else s.act or 1)
    if act == -2:
        _atlas_tree(self, lay)
        return
    auto = "Авто   ·   Atlas" if s.nav.atlas else f"Авто   ·   Акт {s.act}" if s.act else "Авто"
    values = [(auto, 0), *((f"Акт {i}", i) for i in range(1, 7)), ("Atlas", -1)]
    acts = combo(values, self.act_choice, self.set_act, 155)
    acts.setAccessibleName("Акт кампании")
    if act == -1:
        _atlas_route(self, lay, acts)
        return
    options = [
        ("Все задачи", "all"),
        ("Маршрут", "route"),
        ("В текущей зоне", "zone"),
        ("Важные бонусы", "important"),
        ("По желанию", "optional"),
        ("С наградами", "rewards"),
        ("Лига", "league"),
        ("Не сделано", "todo"),
    ]
    if act == 4:
        options[2:2] = [("The Runeseeker", "The Runeseeker"), ("Tribal Medicine", "Tribal Medicine")]
    selection = self.quest_filter if any(key == self.quest_filter for _, key in options) else "all"
    kinds = combo(options, selection, self.filter_tasks, 189)
    kinds.setAccessibleName("Задачи кампании")
    lay.addWidget(section("Кампания", btn("Atlas", lambda: self.set_act(-1), "go"), acts, kinds))
    checks = {} if s.awaiting_hero else s.checks
    rows = j.tasks(act, s.profile)
    turn_ins = {
        x["key"]: x for x in s.nav.nearby if act == s.act and selection == "zone" and x.get("turn_in")
    }
    if turn_ins:
        rows = [
            (key, [item["zone"], item["action"], item["reward"], item["kind"]])
            if (item := turn_ins.get(key))
            else (key, data)
            for key, data in rows
        ]
    filtered = j.campaign_rows(rows, checks, selection, s.snap.get("zone", ""))
    active = s.qkey if act == s.act and s.quest else ""
    if act == s.act and selection == "zone" and s.nav.return_task:
        task, _ = s.nav.return_task
        filtered = [s.nav.return_task, *((k, r) for k, r in filtered if k != task)]
    if active:
        lay.addWidget(_campaign_focus(self, filtered))
    elif act == s.act and s.nav.go:
        focus, body = panel("ТЕКУЩИЙ ШАГ", role="hero")
        if s.nav.travel:
            body.addWidget(txt(s.nav.travel, "body", True))
        body.addWidget(txt("Дальше  →  " + s.nav.go, "strong", True, GOLD))
        lay.addWidget(focus)
    if filtered:
        count = sum(bool(checks.get(k)) for k, _ in filtered)
        section_name = next(name for name, choice in options if choice == selection)
        summary = (
            f"Осталось   {len(filtered)} из {len(rows)}"
            if selection == "todo"
            else f"Отмечено   {count} из {len(filtered)}"
        )
        lay.addWidget(row(txt(section_name, "display"), None, txt(summary, "gold")))
        lay.addWidget(
            txt(
                "Зона считается посещённой по журналу. Галочку ставь после выполнения задания.",
                "caption",
                True,
            )
        )
    else:
        empty, info = panel("", pad=18)
        title = {
            "league": "В этом акте нет заданий лиги в путеводителе",
            "rewards": "Для этого акта в путеводителе не указаны награды",
            "todo": "Ты отметил все задачи этого акта",
            "zone": "Для текущей зоны в выбранном акте нет заданий",
            "important": "Для этого акта нет отдельных важных бонусов",
            "optional": "В этом акте нет дополнительных задач в списке",
        }.get(selection, "Задачи не найдены")
        info.addWidget(txt(title, "display", True))
        info.addWidget(row(btn("Показать все задачи", lambda: self.filter_tasks("all"), "go"), None))
        lay.addWidget(empty)
    visited = [] if s.awaiting_hero else s.snap.get("visited", [])
    if filtered:
        list_box, stack = panel("", pad=(16, 11, 16, 11), gap=10)
        for i, (key, data) in enumerate(filtered):
            z, a, reward, kind = data
            if i:
                stack.addWidget(line())
            seen = any(j.matches(data, v) for v in visited)
            done = bool(checks.get(key))
            state = "Выполнено" if done else "Посещено" if seen else "Нет визита в журнале"
            tag = check("", done, lambda flag, k=key: self.mark(k, flag))
            self.player_control(tag)
            tag.setObjectName(key)
            tag.setAccessibleName(z)
            info, details = frame(gap=3)
            name = txt(z, "strong", True, MINT if key == active else MUTED if done else TEXT)
            marks = []
            if key == active:
                marks.append(txt("Сейчас", "gold"))
            if j.important(key):
                marks.append(txt("Важно", "caption", color=GOLD))
            elif kind != "route" and selection != "league":
                marks.append(txt("Лига" if kind == "league" else "Дополнительно", "caption", color=GOLD))
            details.addWidget(row((name, 1), *marks, txt(state, "small", color=MINT if done else MUTED)))
            details.addWidget(txt(a, "caption" if done else "", True))
            if reward:
                details.addWidget(txt(reward, "caption", True, MUTED if done else GOLD))
            if not done:
                details.addWidget(
                    txt(
                        "Дальше  →  "
                        + (
                            s.nav.go
                            if key in turn_ins or (key == active and j.matches(data, s.snap["zone"]))
                            else j.direction(key)
                        ),
                        "caption",
                        True,
                        MINT,
                    )
                )
            stack.addWidget(row(tag, (info, 1)))
        lay.addWidget(list_box)
    if not s.awaiting_hero and s.snap["rewards"] and selection == "all":
        lay.addWidget(txt("Выдача очков по журналу за все акты", "display"))
        for msg in s.snap["rewards"]:
            lay.addWidget(txt(msg, "caption", True))
    lay.addWidget(
        btn(
            "Открыть прохождение акта  ↗",
            lambda: QDesktopServices.openUrl(
                QUrl(f"https://pathofexile.gg/path-of-exile-2-act-{act}-walkthrough/")
            ),
            "ghost",
        )
    )


def equipment(self: "Window", lay):
    return build_equipment(self, lay)


def settings(self: "Window", lay):
    s = self.s
    self.pob_connection.panel(lay, settings=True)
    lay.addWidget(
        section(
            "Настройки",
            btn("Перечитать папки", self.rescan),
            btn("Добавить .build или ZIP", self.import_files, "primary"),
        )
    )
    box, b = panel("ГАЙД И ПЕРСОНАЖ")
    if s.builds and s.stage:
        b.addWidget(
            row(
                (txt("Гайд", "strong", True), 1),
                self.player_control(
                    combo(
                        [(pack_title(k, v, i), k) for i, (k, v) in enumerate(s.groups.items())],
                        s.group,
                        self.change_guide,
                        425,
                    )
                ),
            )
        )
        b.addWidget(ElidedLabel(s.stage["path"], "caption", path=True))
        b.addWidget(
            txt(
                "Выбор этапа находится вверху окна. В режиме «Авто» этапы меняются по уровню. Варианты эндгейма выбирай вручную.",
                "",
                True,
            )
        )
        if s.stage.get("source_url"):
            b.addWidget(
                row(
                    btn("Открыть гайд автора  ↗", self.source, "ghost"),
                    (
                        txt(
                            "Откроется внешний сайт. Содержимое файлов .build само не изменится.",
                            "caption",
                            True,
                        ),
                        1,
                    ),
                )
            )
    else:
        b.addWidget(
            txt(
                "Скачай этапы из Build Planner. Добавь .build или ZIP с файлами .build. Ссылки на страницы сами по себе не содержат данных для программы.",
                "",
                True,
            )
        )
    b.addWidget(ElidedLabel(f"Папка игры для гайдов   ·   {s.planner}", "caption", path=True))
    if s.bad:
        b.addWidget(txt("Не прочитано   ·   " + " | ".join(s.bad)[:800], "caption", True, GOLD))
    b.addWidget(line())
    b.addWidget(ElidedLabel(f"Журнал   ·   {s.track.path or 'не найден'}", "", path=True))
    b.addWidget(
        row(
            btn("Выбрать Client.txt", self.pick_log),
            btn("Автопоиск", lambda: self.set_log(None)),
            None,
            btn("Подтвердить персонажа", self.confirm_dialog),
        )
    )
    b.addWidget(
        txt(
            "При новом входе игра может сообщить имя только на следующем уровне. До этого подтверди, за кого играешь. При смене героя и при обрезанном журнале список пассивок может быть неполным.",
            "caption",
            True,
        )
    )
    b.addWidget(
        check(
            "Запускать PoB2 свёрнутым вместе с Waystone",
            s.data.get(pob_start.SETTING) is True,
            lambda v: self.setting(pob_start.SETTING, v),
        )
    )
    lay.addWidget(box)
    box, b = panel("ПАНЕЛЬ И КЛАВИШИ")
    b.addWidget(
        check(
            "Эндгейм · показывать план только в убежище и по запросу",
            s.data.get(endgame.SETTING) is True,
            lambda v: self.setting(endgame.SETTING, v),
        )
    )
    b.addWidget(
        txt(
            f"На картах {self.hot[3]} открывает и скрывает план. При переходе в другую зону панель закроется. "
            "В убежище она появится сама. Личные цели редактируются в «Сейчас». В актах сохраняется обычная панель.",
            "caption",
            True,
        )
    )
    alpha = combo(
        [(f"{p}%" if p else "Непрозрачный", p) for p in TRANSPARENCY],
        s.data.get("hud_transparency", 28),
        lambda v: self.setting("hud_transparency", v),
        172,
    )
    alpha.setAccessibleName("Прозрачность фона")
    size = combo(SCALE, s.data.get("hud_scale", "normal"), lambda v: self.setting("hud_scale", v), 158)
    size.setAccessibleName("Размер текста панели")
    b.addWidget(row(txt("Прозрачность фона", "strong"), alpha, None, txt("Текст", "strong"), size))
    b.addWidget(
        txt(
            "Круг рядом с крестиком меняет прозрачность прямо в игре. Буквы остаются непрозрачными.",
            "caption",
            True,
        )
    )
    b.addWidget(
        check(
            "Показывать панель поверх Path of Exile 2",
            self.panel_enabled,
            lambda v: self.setting("auto_hud", v),
        )
    )
    b.addWidget(
        check(
            "Перемещать панель к центру в городах и убежищах",
            s.data.get("hud_auto_dock", True),
            lambda v: self.setting("hud_auto_dock", v),
        )
    )
    b.addWidget(
        txt(
            "По названию зоны Waystone освобождает края экрана для тайника и инвентаря. "
            + ("«Тайник» или " + self.dock_hotkey if s.data.get("keys", True) else "Кнопка «Тайник»")
            + " меняет положение до следующей зоны. Обе позиции можно настроить перетаскиванием.",
            "caption",
            True,
        )
    )
    b.addWidget(
        check(
            "Включать горячие клавиши в игре и в Waystone",
            s.data.get("keys", True),
            lambda v: self.setting("keys", v),
        )
    )
    selected = compare_key(s.data)
    key_box = combo(
        [(k, k) for k in COMPARE_KEYS], selected, lambda key: self.setting("compare_key", key), 104
    )
    key_box.setAccessibleName("Клавиша сравнения")
    key_box.setEnabled(not s.data.get("alt", False))
    b.addWidget(row(txt("Клавиша сравнения", "strong"), key_box, None))
    if not s.data.get("alt") and s.data.get("keys", True):
        b.addWidget(
            txt(
                "В Exiled Exchange 2 по умолчанию F5 отправляет /hideout, а F9 — /exit. Для переключения панели без F9 используй кнопку «Поверх игры».",
                "caption",
                True,
                GOLD,
            )
        )
    fast = check(
        f"{selected} копирует предмет под курсором в PoE 2 и сразу сравнивает",
        s.data.get("quick_f5", True),
        lambda v: self.setting("quick_f5", v),
    )
    fast.setEnabled(s.data.get("keys", True) and not s.data.get("alt", False))
    b.addWidget(fast)
    if self.quick_f5 and s.data.get("keys", True):
        b.addWidget(
            txt(
                f"Одно нажатие {selected} отправляет Ctrl+C в активную игру и заменяет содержимое буфера. Если карточки нет, прежняя вещь не используется.",
                "caption",
                True,
            )
        )
    b.addWidget(
        check(
            f"Использовать Alt+Q, Alt+E, Alt+W и Alt+T вместо {selected}, F6, F9 и F7",
            s.data.get("alt", False),
            lambda v: self.setting("alt", v),
        )
    )
    b.addWidget(
        check(
            "Разрешить сочетания во всех окнах, пока панель закреплена вручную",
            s.data.get("global", False),
            lambda v: self.setting("global", v),
        )
    )
    b.addWidget(
        row(
            btn("Сбросить обе позиции", self.reset_panel, "mini"),
            (
                txt(
                    "Обычная позиция слева, у тайника по центру. Для настройки нажми значок панели вверху окна.",
                    "caption",
                    True,
                ),
                1,
            ),
        )
    )
    inspect, save, toggle, cycle = self.hot
    b.addWidget(
        txt(
            f"{toggle}   скрыть или показать    ·    {cycle}   сменить подсказку    ·    {inspect}   сравнить    ·    {save}   запомнить",
            "",
            True,
        )
    )
    b.addWidget(
        txt(
            (
                f"Сравнение — {inspect} в игре. На каждой надетой вещи нажми Ctrl+C, отпусти и нажми F6. Два разных кольца займут свободные слоты. Shift+F6 указывает второй слот."
                if self.quick_f5
                else f"Нажми Ctrl+C на вещи и отпусти клавиши перед {inspect} или {save}. Для второго кольца добавь Shift."
            ),
            "caption",
            True,
        )
    )
    if self.keys and self.keys.busy:
        b.addWidget(txt("Не удалось назначить " + ", ".join(self.keys.busy), "strong", True, GOLD))
    lay.addWidget(box)
    box, b = panel("ЦЕНЫ НАХОДОК")
    b.addWidget(
        check(
            f"Искать цену через Exiled Exchange 2 по {self.hot[0]}",
            s.data.get("trade_exchange", False),
            lambda v: self.setting("trade_exchange", v),
        )
    )
    b.addWidget(
        txt(
            "Запусти Exchange. При проверке одной вещи Waystone передаст ему лигу и фильтры. Поиск идёт через локальный сервер Exchange, с его сеансом и лимитами. GGG не подтверждала это подключение. Сбор партии не запускает поиск.",
            "caption",
            True,
        )
    )
    b.addWidget(
        check(
            "Получать ориентиры цен уникальных вещей с poe.ninja",
            s.data.get("loot_prices", True),
            lambda v: self.setting("loot_prices", v),
        )
    )
    b.addWidget(
        txt(
            "На poe.ninja передаются только лига и категория. Нужен связанный снимок PoB2. Кнопка «Аналоги» открывает сайт торговли с выбранными свойствами.",
            "caption",
            True,
        )
    )
    lay.addWidget(box)
    box, b = panel("ЛИЧНАЯ МОДЕЛЬ")
    b.addWidget(
        check(
            "Учиться на подтверждённых заменах вещей",
            s.auto_learn,
            lambda v: self.setting("auto_learn", v),
        )
    )
    b.addWidget(
        txt(
            "После сравнения подтверди замену в том же слоте через «Уже надето» или F6 в течение 10 минут. Отмена уберёт пример. Пропуски и фоновые снимки PoB2 не считаются выбором.",
            "caption",
            True,
        )
    )
    examples = s.history if isinstance(s.history, list) else []
    automatic = sum(isinstance(r, dict) and r.get("auto") is True for r in examples)
    clear = self.player_control(btn("Очистить историю", self.clear_feedback, "ghost"))
    if not examples:
        clear.setEnabled(False)
    b.addWidget(
        row(
            (
                txt(
                    f"Для этого героя и гайда   ·   Из замен {automatic}   ·   Вручную {len(examples) - automatic}",
                    "caption",
                    True,
                ),
                1,
            ),
            clear,
        )
    )
    b.addWidget(
        txt(
            "История хранится на этом компьютере. Отключение обучения сохраняет прежние примеры.",
            "caption",
            True,
        )
    )
    lay.addWidget(box)
    box, b = panel("ИСТОРИЯ И ДАННЫЕ")
    for msg in s.snap["history"]:
        b.addWidget(txt(msg, "caption", True))
    b.addWidget(
        txt(
            "Waystone читает события Client.txt и выбранные файлы. Буфер читается по твоей команде, при сборе — один раз на Ctrl+C в игре в течение 90 секунд. При автозагрузке расчётная копия билда хранится на этом компьютере. Подключённые снимки PoB2 обновляют вещи и дерево героя. Отключить их можно во вкладке «Вещи».",
            "",
            True,
        )
    )
    b.addWidget(txt(f"Профиль   ·   {s.path}", "caption", True))
    b.addWidget(line())
    b.addWidget(
        row(
            (
                txt(
                    "Крестик прячет окно в трей. Клик по значку или повторный запуск возвращает окно. Крестик панели временно скрывает только подсказки.",
                    "caption",
                    True,
                ),
                1,
            ),
            btn("Выйти из Waystone", self.quit_waystone, "go"),
        )
    )
    b.addWidget(
        txt(
            "Waystone 2.7.0   ·   Справочник пассивок GGG от 13.12.2026. This product isn't affiliated with or endorsed by Grinding Gear Games in any way.",
            "caption",
            True,
        )
    )
    lay.addWidget(box)
