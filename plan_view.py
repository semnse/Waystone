"""One quiet in-game cue and the longer, editable plan in the main window."""

from PySide6.QtWidgets import QDialog, QPlainTextEdit, QVBoxLayout

import endgame as plan
from design import GOLD, MINT, Badge, btn, frame, line, row, txt

PAGES = ("Обзор", "Герой", "Атлас", "Связки")
EXAMPLE = """Билд | Название
Цель | К чему иду
Шаг | Что сделать | Условие завершения
Проверка | Что проверить | Вопрос | Да | Нет | Что делать при «Да» | Что делать при «Нет»
Герой | 90 | Название узла | Откуда идти и зачем
Связка | Умение | Камни поддержки и комплект
Позже | Отложенная цель | Когда к ней вернуться"""


def title(s, route):
    return route.title or s.focus_skill or "Мой план"


def _apply(w, token, step=None, choice="", *, focus=None):
    if not w.player_ready() or token != plan.token(w.s):
        return
    if not plan.update(w.s, token, step=step, choice=choice, focus=focus):
        w.overlay.notice(w.s.warning or "План изменился. Открой его заново.", "warn")
        return
    w.overlay.plan_detail = ""
    w.refresh_screen(focus is None)


def _choices(w, task, hud=False):
    token = plan.token(w.s)
    values = task.options if not plan.answer(w.s, task) else ("",)
    buttons = []
    for answer in values:
        label = answer or "Отменить"
        if task.kind == "Герой" and answer:
            label = "Уже взято"
        action = btn(
            label.replace("&", "&&"),
            lambda a=answer: _apply(w, token, task, a),
            "mini" if hud else "go",
        )
        action.setToolTip("Изменить только отметку в личном плане")
        buttons.append(action)
    if hud and sum(map(len, values)) > 21:
        stack, col = frame(gap=5)
        for button in buttons:
            col.addWidget(button)
        return stack
    return row(*buttons, None, gap=6)


def _goal(s, route):
    return route.goal or ("Исследовать Атлас" if s.nav.atlas else "Следовать выбранному гайду")


def _atlas_step(atlas):
    node = atlas.preview
    if not node and atlas.logged:
        return "Сверь последнее очко"
    if not node:
        return "Маршрут пройден" if atlas.count == len(atlas.nodes) else "Открой порядок узлов"
    return node.name


def _hero_label(hero):
    return f"Ур. {hero.level}" if hero and hero.level else "Герой"


def _hud_step(hud, col, label, name, key, caption):
    expanded = hud.plan_detail == key
    tag = txt(label, "caption")
    tag.setFixedWidth(66)
    arrow = btn("−" if expanded else "+", lambda: hud.expand_plan(key), "hudCycle", caption)
    arrow.setAccessibleName(caption)
    arrow.setFixedWidth(30)
    col.addWidget(row(tag, (txt(name, "strong", True, MINT), 1), arrow, gap=6))
    return expanded


def compact(hud, col):
    w, s = hud.main, hud.main.s
    route = plan.read(s)
    task = plan.next_step(s, route, "Шаг")
    hero = plan.hero_step(s, route)
    atlas = plan.route(s)
    header = row(
        Badge(32, s.level or None),
        (txt(title(s, route), "strong", True), 1),
        btn("Весь план", w.open_plan, "hudAction", "Открыть план в Waystone"),
        btn("×", w.close_hud, "hudClose", "Скрыть до новой зоны"),
        gap=7,
    )
    col.addWidget(header)
    col.addWidget(line())
    if task:
        col.addWidget(txt(task.title, "title", True, GOLD))
        col.addWidget(txt(task.note, "caption", True))
        col.addWidget(_choices(w, task, True))
    else:
        results = [t for t in route.section("Шаг") if plan.answer(s, t)]
        action = plan.followup(s, results[-1]) if results else ""
        col.addWidget(txt(action or _goal(s, route), "strong", True, GOLD))
        if results:
            last = results[-1]
            col.addWidget(row((txt(plan.answer(s, last), "caption", True, MINT), 1), _choices(w, last, True)))
    col.addWidget(line())
    if hero and _hud_step(hud, col, _hero_label(hero), hero.title, "hero", "Путь к узлу героя"):
        col.addWidget(txt(hero.note, "caption", True))
        if hero.kind == "Герой":
            col.addWidget(_choices(w, hero, True))
    if atlas.logged and atlas.next:
        col.addWidget(
            row(
                (txt("В журнале  ·  " + atlas.next.name, "caption", True, GOLD), 1),
                btn("Сверить", w.review_plan_atlas, "mini"),
            )
        )
    node = atlas.preview
    if _hud_step(
        hud,
        col,
        "Атлас",
        _atlas_step(atlas),
        "atlas",
        "Путь к узлу Атласа",
    ):
        if node:
            col.addWidget(txt(node.path_hint, "caption", True, GOLD))
            col.addWidget(txt(node.why, "caption", True))
        col.addWidget(row(btn("Маршрут Атласа", lambda: w.open_plan("Атлас"), "mini"), None))


def edit(w):
    if not w.player_ready():
        return
    token = plan.token(w.s)
    dialog = QDialog(w)
    dialog.setWindowTitle("Личный план · текущий герой и гайд")
    dialog.resize(690, 570)
    col = QVBoxLayout(dialog)
    col.addWidget(txt("Изменить план", "heading"))
    col.addWidget(
        txt("Вставь строки из чата или отредактируй их здесь. Все разделы необязательны.", "body", True)
    )
    col.addWidget(txt(EXAMPLE, "caption", True))
    box = QPlainTextEdit()
    box.setAccessibleName("Текст личного плана")
    box.setPlainText(str(plan.record(w.s).get("text", "")))
    box.setPlaceholderText(EXAMPLE)
    col.addWidget(box, 1)
    col.addWidget(
        txt(
            "Порядок строк задаёт очерёдность. После изменения строки её отметка сбросится. "
            "Последнее поле с кодом узла героя необязательно. Атлас обновляется в своём дереве.",
            "caption",
            True,
        )
    )
    warning = txt("", "caption", True, GOLD)
    col.addWidget(warning)

    def save():
        if not w.player_ready() or token != plan.token(w.s):
            warning.setText("Герой или план изменился. Закрой редактор и открой его снова.")
            return
        try:
            if not plan.update(w.s, token, text=box.toPlainText().strip()):
                warning.setText(w.s.warning or "Не удалось сохранить план.")
                return
        except ValueError as error:
            warning.setText(str(error))
            return
        dialog.accept()
        w.refresh_screen(False)

    col.addWidget(row(None, btn("Отмена", dialog.reject), btn("Сохранить", save, "primary")))
    dialog.exec()
    dialog.deleteLater()


def _panel(label):
    box, col = frame("panel", (17, 13, 17, 15), 7)
    col.addWidget(txt(label, "eyebrow", True))
    return box, col


def _task(w, col, task, current=False):
    result = plan.answer(w.s, task)
    col.addWidget(
        row(
            (txt(task.title, "strong", True), 1),
            txt(result, "caption", color=MINT),
            gap=5,
        )
        if result
        else txt(task.title, "strong", True)
    )
    col.addWidget(txt(plan.followup(w.s, task) or task.note, "body", True))
    token = plan.token(w.s)
    if not current and not result:
        col.addWidget(
            row(
                btn("Сделать текущей", lambda: _apply(w, token, focus=task.key), "go"),
                _choices(w, task),
                None,
            )
        )
    elif current and plan.record(w.s).get("focus") == task.key:
        col.addWidget(
            row(_choices(w, task), None, btn("Вернуть порядок", lambda: _apply(w, token, focus=""), "ghost"))
        )
    else:
        col.addWidget(_choices(w, task))


def _overview(w, lay, route):
    s = w.s
    box, col = _panel("СЕЙЧАС")
    task = plan.next_step(s, route, "Шаг")
    if task:
        _task(w, col, task, True)
    else:
        col.addWidget(txt("Ближайшие очки", "strong"))
        col.addWidget(txt("Когда получишь очко, выбери нужное дерево ниже.", "caption", True))
    lay.addWidget(box)
    hero = plan.hero_step(s, route)
    atlas = plan.route(s)
    left, a = _panel("ГЕРОЙ")
    right, b = _panel("АТЛАС   ·   " + atlas.progress)
    if hero:
        a.addWidget(txt(f"{_hero_label(hero)}   ·   {hero.title}", "strong", True, GOLD))
        a.addWidget(txt(hero.note, "body", True))
    else:
        a.addWidget(txt("В плане больше нет узлов героя.", "body", True))
    a.addStretch()
    a.addWidget(row(btn("Путь героя", lambda: w.show_plan("Герой"), "go"), None))
    if atlas.logged and atlas.next:
        b.addWidget(txt(f"Если {atlas.next.name} уже взят", "caption", True))
    b.addWidget(txt(_atlas_step(atlas), "strong", True, GOLD))
    if atlas.preview:
        b.addWidget(txt(atlas.preview.path_hint, "body", True))
    b.addStretch()
    b.addWidget(
        row(
            btn("Сверить журнал", w.review_plan_atlas, "go")
            if atlas.pending
            else btn("Путь Атласа", lambda: w.show_plan("Атлас"), "go"),
            None,
        )
    )
    lay.addWidget(row((left, 1), (right, 1), gap=12))
    remaining = [t for t in route.section("Шаг") + route.section("Позже") if t != task]
    if remaining:
        box, col = _panel("ЭТАПЫ И РЕЗУЛЬТАТЫ")
        for i, other in enumerate(remaining):
            if i:
                col.addWidget(line())
            _task(w, col, other)
        lay.addWidget(box)


def _hero(w, lay, route):
    s = w.s
    steps = route.section("Герой")
    current = plan.hero_step(s, route)
    box, col = _panel("ПАССИВКИ   ·   " + f"УРОВЕНЬ {s.level or '—'}")
    if not steps and current:
        steps = [current]
    if not steps:
        col.addWidget(txt("Запиши следующие узлы в «Изменить план» или выбери цель в дереве.", "body", True))
    for i, step in enumerate(steps):
        if i:
            col.addWidget(line())
        result = plan.answer(s, step)
        label = "Следующее очко" if current == step else result
        col.addWidget(
            row(
                txt(_hero_label(step), "caption"),
                (txt(step.title, "strong", True, GOLD if current == step else MINT if result else None), 1),
                txt(label, "caption", color=GOLD if current == step else MINT),
            )
        )
        if not result:
            col.addWidget(txt(step.note, "body", True))
        if step.kind == "Герой" and not (step.node and s.known.get(step.node) == step.title):
            col.addWidget(_choices(w, step))
    col.addWidget(
        txt(
            "Уровни взяты из плана. Свободные очки игра не сообщает. Ручные отметки действуют только в плане.",
            "caption",
            True,
        )
    )
    col.addWidget(row(btn("Дерево гайда", lambda: w.go(1), "go"), None))
    lay.addWidget(box)


def _atlas(w, lay):
    atlas = plan.route(w.s)
    box, col = _panel("АТЛАС   ·   " + atlas.advice.title.upper() + "   ·   " + atlas.progress)
    if atlas.pending:
        col.addWidget(
            row(
                (
                    txt(
                        "В журнале есть изменения. Герой и лига в этих записях не указаны.",
                        "caption",
                        True,
                        GOLD,
                    ),
                    1,
                ),
                btn(f"Сверить  ·  {len(atlas.pending)}", w.review_plan_atlas, "go"),
            )
        )
    strategy = atlas.advice.strategy
    if atlas.advice.title == "Исследование":
        strategy = (
            "Первые 10 очков   ·   Башни, сундуки и святыни\nСледующие 10   ·   Города и путь к цитаделям"
        )
    col.addWidget(txt(strategy, "body", True))
    col.addWidget(row(btn("Отметки и доступ", w.open_atlas_tree, "go"), None))
    if atlas.count == len(atlas.nodes):
        col.addWidget(txt("Маршрут пройден", "strong", True, MINT))
    if atlas.preview:
        heading = "После сверки" if atlas.logged else "Следующее очко"
        col.addWidget(txt(heading + "   ·   " + atlas.preview.name, "strong", True, GOLD))
        col.addWidget(txt(atlas.preview.path_hint + "   ·   " + atlas.preview.why, "body", True))
    elif atlas.logged:
        col.addWidget(txt("Сверь последнее очко маршрута.", "body", True, GOLD))
    elif atlas.count < len(atlas.nodes):
        col.addWidget(txt("Уточни доступ к веткам в дереве Атласа.", "body", True, GOLD))
    for index, node in enumerate(atlas.nodes):
        if node.skill in atlas.advice.marked or node == atlas.preview:
            continue
        col.addWidget(line())
        col.addWidget(
            row(
                txt(str(index + 1), "keycap"),
                (txt(node.name, "strong", True), 1),
                (
                    txt(
                        "В журнале  ·  проверь" if node.skill in atlas.pending else node.path_hint,
                        "caption",
                        True,
                    ),
                    1,
                ),
            )
        )
        if node.gate and node.gate not in atlas.advice.gates:
            col.addWidget(txt(node.requirement, "caption", True, GOLD))
    lay.addWidget(box)


def _links(w, lay, route):
    box, col = _panel("УМЕНИЯ И КОМПЛЕКТЫ   ·   ПО ПЛАНУ")
    for step in route.section("Связка"):
        col.addWidget(txt(step.title, "strong", True, GOLD))
        col.addWidget(txt(step.note, "body", True))
        col.addWidget(line())
    if not route.section("Связка"):
        col.addWidget(txt("Добавь свои связки в «Изменить план» или открой камни гайда.", "body", True))
    col.addWidget(row(btn("Камни гайда", lambda: w.go(2), "go"), None))
    lay.addWidget(box)


def page(w, lay):
    s = w.s
    route = plan.read(s)
    box, col = frame("hero", (17, 12, 17, 13), 6)
    col.addWidget(
        row(
            Badge(36, s.level or None),
            (txt(title(s, route), "heading", True), 1),
            btn("Изменить план", lambda: edit(w), "go"),
            btn("Обычный обзор", lambda: w.show_plan(""), "ghost"),
        )
    )
    col.addWidget(txt(_goal(s, route), "body", True, GOLD))
    lay.addWidget(box)
    buttons = []
    for name in PAGES:
        button = btn(name, lambda n=name: w.show_plan(n), "primary" if w.plan_page == name else "go")
        buttons.append((button, 1))
    lay.addWidget(row(*buttons))
    if w.plan_page == "Атлас":
        _atlas(w, lay)
    elif w.plan_page == "Герой":
        _hero(w, lay, route)
    elif w.plan_page == "Связки":
        _links(w, lay, route)
    else:
        _overview(w, lay, route)
