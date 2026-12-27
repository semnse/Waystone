"""A player's plan, separate from guide updates, PoB snapshots and both passive trees."""

from dataclasses import dataclass

import atlas_passives
import hud_placement
import journey

SETTING = "quiet_atlas"
PLANS = "endgame_plans"


def active(s):
    if s.data.get(SETTING) is not True:
        return False
    # Never turn a visit to a hideout in the campaign into Atlas progress.
    if s.nav.atlas:
        return True
    if s.act:
        return False
    # Loading, trials and other side areas can have no route. Keep a quiet
    # screen there too. Identity is checked separately before showing any plan.
    return bool(
        s.snap.get("area_id", "").startswith("Map")
        or any(k.startswith(("atlas.", "atlas_node.")) for k in s.checks)
        or any(k.startswith("Map") for k in s.snap.get("area_ids", ()))
    )


def at_home(snap):
    if not snap.get("zone") or snap.get("error") or snap.get("online") is False:
        return False
    area = snap.get("area_id", "")
    if area:
        return area.startswith("Hideout")
    return hud_placement.is_hideout(snap["zone"])


@dataclass(frozen=True)
class Step:
    kind: str
    title: str
    note: str
    level: int = 0
    node: str = ""
    outcomes: tuple[str, ...] = ()
    followups: tuple[str, ...] = ()

    @property
    def key(self):
        # Do not carry an answer to a different question after an edit.
        return "|".join((self.kind, str(self.level), self.title, self.note, self.node, *self.outcomes))

    @property
    def options(self):
        return self.outcomes or ("Готово",)


@dataclass(frozen=True)
class Plan:
    title: str = ""
    goal: str = ""
    steps: tuple[Step, ...] = ()

    def section(self, kind):
        return [step for step in self.steps if step.kind == kind]


def parse(text):
    """Small plain-text format. No expressions, links or instructions are executed."""
    if not isinstance(text, str) or len(text) > 16000 or len(text.splitlines()) > 85:
        raise ValueError("План слишком длинный. Оставь до 85 строк и 16 000 символов.")
    headers = {}
    steps = []
    for number, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        parts = [p.strip() for p in raw.split("|")]
        kind, fields = parts[0], parts[1:]
        error = f"Строка {number}. "
        if not fields or not all(fields) or any(len(p) > 260 for p in fields):
            raise ValueError(error + "Заполни каждое поле между разделителями |. До 260 символов в поле.")
        if kind in ("Билд", "Цель") and len(fields) == 1:
            if kind in headers or len(fields[0]) > (44 if kind == "Билд" else 130):
                raise ValueError(error + "Оставь одно короткое название билда и одну цель.")
            headers[kind] = fields[0]
            continue
        if kind == "Герой" and len(fields) in (3, 4):
            level, title, note, *ids = fields
            if not level.isdecimal() or not 1 <= int(level) <= 100:
                raise ValueError(error + "Уровень от 1 до 100.")
            step = Step(kind, title, note, int(level), ids[0] if ids else "")
        elif kind in ("Шаг", "Связка", "Позже") and len(fields) == 2:
            step = Step(kind, fields[0], fields[1])
        elif kind == "Проверка" and len(fields) in (4, 6):
            if fields[2] == fields[3] or any(len(p) > 15 for p in fields[2:4]):
                raise ValueError(error + "Два разных ответа, до 15 символов каждый.")
            step = Step("Шаг", fields[0], fields[1], outcomes=tuple(fields[2:4]), followups=tuple(fields[4:]))
        else:
            raise ValueError(error + "Проверь название и число полей по образцу.")
        if len(step.title) > 74 or step in steps:
            raise ValueError(error + "Убери повтор или сократи название до 74 символов.")
        steps.append(step)
    return Plan(headers.get("Билд", ""), headers.get("Цель", ""), tuple(steps))


def record(s):
    plans = s.player.get(PLANS)
    if s.awaiting_hero or not isinstance(plans, dict):
        return {}
    value = plans.get(s.group)
    return value if isinstance(value, dict) else {}


def read(s):
    value = record(s)
    try:
        return parse(value.get("text", ""))
    except ValueError:
        return Plan()


def answer(s, step):
    # Repeated labels such as Physical Damage are never matched by name alone.
    if step.node and s.known.get(step.node) == step.title:
        return "В журнале"
    answers = record(s).get("answers")
    value = answers.get(step.key) if isinstance(answers, dict) else None
    return value if value in step.options else ""


def next_step(s, plan, kind):
    if kind == "Шаг":
        focus = record(s).get("focus")
        for step in plan.steps:
            if step.kind in ("Шаг", "Позже") and step.key == focus and not answer(s, step):
                return step
    return next((step for step in plan.section(kind) if not answer(s, step)), None)


def followup(s, step):
    value = answer(s, step)
    if step.followups and value in step.outcomes:
        return step.followups[step.outcomes.index(value)]
    return ""


def hero_step(s, plan):
    if plan.section("Герой"):
        return next_step(s, plan, "Герой")
    if len(s.path_nodes) > 1 and not s.stage_gap:
        first, node = s.path_nodes[:2]
        return Step("Гайд", journey.title(node), "От " + journey.title(first), node=node)
    return None


def update(s, context, *, text=None, step=None, choice="", focus=None):
    """Compare against the exact plan shown, including any earlier answer."""
    if context != token(s) or s.awaiting_hero:
        return False
    old = record(s)
    answers = old.get("answers")
    answers = dict(answers) if isinstance(answers, dict) else {}
    if text is None:
        text = old.get("text", "")
    plan = parse(text)
    if step is not None:
        if (
            step not in plan.steps
            or step.kind == "Связка"
            or (choice and choice not in step.options)
            or (step.node and s.known.get(step.node) == step.title and choice)
        ):
            return False
        if choice:
            answers[step.key] = choice
        else:
            answers.pop(step.key, None)
    valid = {p.key: answers[p.key] for p in plan.steps if answers.get(p.key) in p.options}
    plans = s.player.get(PLANS, {})
    if not isinstance(plans, dict):
        return False
    saved = {"text": text, "answers": valid}
    selected = old.get("focus") if focus is None else focus
    if any(p.kind in ("Шаг", "Позже") and p.key == selected and p.key not in valid for p in plan.steps):
        saved["focus"] = selected
    return s._save_settings({PLANS: {**plans, s.group: saved}})


def token(s):
    return s.context, s.group, record(s)


@dataclass(frozen=True)
class Route:
    advice: atlas_passives.Advice
    nodes: tuple[atlas_passives.Node, ...]
    pending: dict

    @property
    def count(self):
        return sum(node.skill in self.advice.marked for node in self.nodes)

    @property
    def next(self):
        node = self.advice.next_node
        return node if node in self.nodes else None

    @property
    def progress(self):
        return f"{self.count} из {len(self.nodes)}"

    @property
    def logged(self):
        return bool(self.next and self.next.skill in self.pending)

    @property
    def preview(self):
        if not self.logged:
            return self.next
        # Conditional, after the user accepts the highlighted additions.
        for node in self.advice.upcoming(len(self.nodes)):
            if node not in self.nodes:
                break
            if node.skill not in self.pending:
                return node
        return None


def route(s):
    # The journal doesn't identify the league. Report discrepancies without
    # silently modifying the confirmed route, even in a read-only preview.
    advice = atlas_passives.for_session(s)
    order = advice.order
    if advice.title == "Исследование":
        order = order[: len(atlas_passives.EXPLORATION)]
    return Route(advice, order, atlas_passives.journal_changes(s))
