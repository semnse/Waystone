"""Local, character-specific state plus explicitly imported build packs."""

import json
import math
import os
import tempfile
import uuid
import zipfile
import zlib
from pathlib import Path

import affix_store
import atlas_passives
import auto_learning
import fitting
import gear
import guide_updates
import guides
import journey as j
import local_choice
import pob_setup
import pob_sync
import preferences
import recommendation
import slot_match
import swap
import tracking

MAX_FILE = 1024 * 1024
SAVE_ERROR = "Не удалось записать настройки. Проверь место на диске и доступ к папке профиля."


class InvalidProfile(ValueError):
    """A stored profile failed validation and should remain untouched."""


def read_profile(path):
    cfg = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict) or cfg.get("version") != 1 or not isinstance(cfg.get("players"), dict):
        raise ValueError
    if not isinstance(cfg.get("pos", []), list) or not isinstance(cfg.get("log") or "", str):
        raise InvalidProfile("Invalid position or log path")
    if not isinstance(cfg.get("priorities", {}), dict) or not isinstance(cfg.get("next_guide", ""), str):
        raise InvalidProfile("Invalid guide preferences")
    for pl in cfg["players"].values():
        if (
            not isinstance(pl, dict)
            or not isinstance(pl.get("items", {}), dict)
            or not isinstance(pl.get("checks", {}), dict)
        ):
            raise InvalidProfile("Invalid player data")
        if not isinstance(pl.get("decisions", {}), dict) or not isinstance(pl.get("sheet", {}), dict):
            raise InvalidProfile("Invalid player preferences")
        if not isinstance(pl.get("priorities", {}), dict) or not isinstance(
            pl.get("guide_positions", {}), dict
        ):
            raise InvalidProfile("Invalid per-guide preferences")
        if pl.get("sheet"):
            pl["sheet"] = swap.valid_sheet(pl["sheet"])
        if type(pl.get("level", 0)) is not int or not 0 <= pl.get("level", 0) <= 100:
            raise ValueError
        if not all(isinstance(pl.get(k, ""), str) for k in ("group", "fixed", "goal")):
            raise ValueError
        for slot, item in pl.get("items", {}).items():
            if (
                slot not in j.SLOTS
                or not isinstance(item, dict)
                or not all(isinstance(item.get(k), str) for k in ("name", "base", "slot", "kind", "rarity"))
                or not isinstance(item.get("stats"), dict)
                or type(item.get("level")) is not int
                or not all(
                    type(v) in (int, float) and abs(v) < 1e10 and math.isfinite(v)
                    for v in item["stats"].values()
                )
            ):
                raise ValueError
    return cfg


def save_json(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_name(path.name + ".new")
    with tmp.open("w", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, indent=1)
        out.flush()
        os.fsync(out.fileno())
    tmp.replace(path)


def import_pack(files, base):
    """Validate the entire batch in a fresh folder, never extract user paths."""
    base = Path(base)
    base.mkdir(parents=True, exist_ok=True)
    pack = uuid.uuid4().hex
    builds = []
    with tempfile.TemporaryDirectory(dir=base) as sandbox:
        dest = Path(sandbox) / pack
        dest.mkdir()
        count = 0
        total = 0

        def ingest(stream):
            nonlocal count, total
            count += 1
            data = stream.read(MAX_FILE + 1)
            total += len(data)
            if len(data) > MAX_FILE or total > 8 * MAX_FILE or count > 80:
                raise ValueError(
                    "Слишком большой гайд. Выберите до 80 файлов .build, по 1 МБ, до 8 МБ суммарно."
                )
            p = dest / f"stage-{count:02}.build"
            p.write_bytes(data)
            builds.append(guides.load_build(p))

        for f in files:
            f = Path(f)
            if f.suffix.lower() == ".zip":
                if f.stat().st_size > 16 * MAX_FILE:
                    raise ValueError("Максимальный размер архива 16 МБ.")
                try:
                    with zipfile.ZipFile(f) as archive:
                        for member in archive.infolist():
                            if member.is_dir() or not member.filename.lower().endswith(".build"):
                                continue
                            with archive.open(member) as stream:
                                ingest(stream)
                except (RuntimeError, zipfile.BadZipFile, EOFError, zlib.error) as exc:
                    raise ValueError(
                        "Архив повреждён, закрыт паролем или его формат не поддерживается."
                    ) from exc
            elif f.suffix.lower() == ".build":
                with f.open("rb") as stream:
                    ingest(stream)
            else:
                raise ValueError("Выберите .build или ZIP с этапами.")
        if not count:
            raise ValueError("В архиве нет файлов .build.")
        group = next(iter(guides.group_builds(builds)))
        dest.rename(base / pack)
    return pack + "/" + group


class Session:
    @property
    def awaiting_hero(self) -> bool:
        # Without an earlier named character, a standalone @local profile is still usable.
        return bool(self.snap.get("name") and not self.snap.get("character_confirmed"))

    @property
    def context(self):
        return (self.snap.get("name"), self.snap.get("incarnation"), self.snap.get("session_start"))

    @property
    def link_context(self):
        return self.context, self.group, self.stage, self.level

    def require_hero(self):
        if self.awaiting_hero:
            raise ValueError("Подтверди героя кнопкой «Это я» или выбери другого персонажа.")

    def __init__(self, home, planner, log=None):
        self.home = Path(home)
        self.updates = guide_updates.GuideUpdates(self.home)
        self.catalog = affix_store.Catalog(self.home)
        if not j.NODES:
            j.load_tree(self.home / j.TREE_CACHE)
        self.planner = Path(planner)
        self.path = self.home / "profile.json"
        self.warning = ""
        self._lost_goal = None
        self.data = {}
        if self.path.is_file():
            try:
                self.data = read_profile(self.path)
            except (ValueError, OSError, RecursionError):
                # Keep the original bytes. A corrupt profile must never be overwritten.
                self.path = self.path.with_name("recovery.json")
                self.warning = "Ошибка чтения профиля. Исходник сохранён, новые отметки в recovery.json."
                if self.path.exists():
                    try:
                        self.data = read_profile(self.path)
                    except (OSError, ValueError, RecursionError):
                        self.path = self.path.with_name("recovery-" + uuid.uuid4().hex + ".json")
        self.recovery_warning = self.warning
        self.data.setdefault("version", 1)
        self.data.setdefault("players", {})
        self.track = tracking.Tracker(log or self.data.get("log") or tracking.discover_log())
        self.snap = {}
        self.candidate = self.undo = None
        self._held_find = None
        self._last_equipped = None
        self._viewed = None
        self._learned = None
        self.last_task = None
        self._comparison_cache = {}
        self._unknown = {}
        self.slot = ""
        self._slot_explicit = False
        self._find_id = 0
        self._fit_reply = None
        self.fit_goal = "damage"
        self.build_model = None
        self._model_cards = {}
        self.sync_notice = ""
        self.scan()
        self.tick()
        # Without a game log, restore the identity already chosen in the editor.
        # Never carry this confirmation into a different game login.
        owner = self.data.get("pob_owner")
        if (
            self.data.get(pob_setup.MODE) == pob_setup.LINKED
            and isinstance(owner, str)
            and owner
            and not self.snap.get("name")
            and not self.snap.get("session_start")
            and self.data["players"].get(owner.casefold(), {}).get(pob_sync.KEY)
        ):
            try:
                self.track.confirm_character(owner)
                self.tick()
            except ValueError:
                pass

    def save(self):
        try:
            save_json(self.path, self.data)
        except OSError:
            self.warning = SAVE_ERROR
            return False
        if self.warning == SAVE_ERROR:
            self.warning = self.recovery_warning
        return True

    def scan(self):
        self.groups, self.bad = {}, []
        packs = self.home / "guides"
        roots = [("", self.planner)]
        if packs.is_dir():
            roots.extend(
                (p.name + "/", p) for p in sorted(packs.iterdir()) if p.is_dir() and len(p.name) == 32
            )
        for prefix, root in roots:
            found = []
            for p in sorted(root.glob("*.build")):
                try:
                    if p.stat().st_size > MAX_FILE:
                        raise ValueError("больше 1 МБ")
                    found.append(guides.load_build(p))
                except (OSError, ValueError) as e:
                    self.bad.append(f"{p.name} · {e}")
            for group, stages in guides.group_builds(found).items():
                self.groups[prefix + group] = stages
        self.updates.restore(self.groups)
        self.bad.extend(self.updates.errors.values())

    def tick(self):
        # Set before poll so replay on startup agrees with live tracking.
        self.track.linked_heroes = {
            name
            for name, profile in self.data["players"].items()
            if isinstance(profile.get(pob_sync.KEY), dict) and profile[pob_sync.KEY].get("path")
        }
        s = self.track.poll()
        if s == self.snap:
            return False
        before = self.context
        was_ready = not self.awaiting_hero
        if s["level"] != self.snap.get("level") or s["zone"] != self.snap.get("zone"):
            self._lost_goal = None
        self.snap = s
        if before != self.context:
            self.clear_candidate()
            self._lost_goal = None
            self.build_model = None
            self._model_cards.clear()
            self.fit_goal = "damage"
            self.undo = self._learned = self._last_equipped = None
            self._unknown.clear()
        identifier = s["name"].casefold() or "@local"
        if s.get("incarnation"):
            identifier += "#" + s["incarnation"]
        self.player = self.data["players"].setdefault(identifier, {})
        self.checks = self.player.setdefault("checks", {})
        self.items = self.player.setdefault("items", {})
        if s["name"] and s["character_confirmed"] and "next_guide" in self.data:
            # A guide chosen before login and its preferences can follow one hero.
            # Never transfer the anonymous inventory, marks or other heroes' selections.
            first = self.data.pop("next_guide")
            if first in self.groups and not self.player.get("group"):
                self.player["group"] = first
                pending = self.data["players"].get("@local", {}).get("priorities", {})
                if first in pending:
                    self.player.setdefault("priorities", {}).setdefault(
                        first, preferences.clean(pending[first])
                    )
            self.save()
        self.refresh()
        if before != self.context or (not was_ready and not self.awaiting_hero):
            pob_sync.restore(self)
        pob_sync.advance(self)
        return True

    def refresh(self):
        self._comparison_cache.clear()
        self.level = self.snap["level"] or self.player.get("level", 0)
        self.sheet = self.player.get("sheet", {})
        self.stale = bool(self.sheet and self.sheet_signature() != self.player.get("snapshot_id"))
        chosen = self.player.get("group", "")
        self.missing_group = bool(chosen and chosen not in self.groups)
        self.group = chosen if chosen in self.groups else ""
        if not chosen and len(self.groups) == 1:
            self.group = next(iter(self.groups))
        self.builds = self.groups.get(self.group, [])
        self.auto = guides.choose_stage(self.builds, self.level) if self.builds else None
        fixed = self.player.get("fixed")
        self.fixed = next((b for b in self.builds if b["path"] == fixed), None)
        self.stage = self.fixed or self.auto
        self.transition = None if self.fixed else guides.next_stage(self.builds, self.level)
        self.stage_gap = bool(self.stage and not self.fixed and not guides.covers(self.stage, self.level))
        self.stage_notice = ""
        if self.fixed and not guides.covers(self.fixed, self.level):
            self.stage_notice = f"Закреплён {self.fixed['start']}–{self.fixed['end']} · ур. {self.level}"
        elif self.stage_gap and self.stage:
            if self.transition:
                self.stage_notice = f"Для ур. {self.level} нет этапа. Следующий с ур. {self.transition[0]}."
            else:
                self.stage_notice = (
                    f"Этапы по уровням закончились на ур. {self.stage['end']}. Выбери этап вручную."
                )
        # The stage walkthrough may be superseded while the gear rules still apply.
        active = self.stage if not self.stage_gap else None
        self.profile = active["profile"] if active else "generic"
        self.gear_profile = active["gear_profile"] if active else "generic"
        self.priorities = self.priorities_for(self.group)
        inherited = self.group not in self.player.get("priorities", {})
        self.gear_mode = preferences.mode(self.gear_profile, self.priorities, inherited)
        self.gear_summary = preferences.describe(self.gear_profile, self.priorities, inherited)
        previous_stages = self.updates.previous.get(self.group, {})
        self.gear_change = self.rules_transition(list(previous_stages.values()), self.builds)
        if self._viewed and self._viewed.scope != self._learning_scope():
            self._viewed = None
        # A reference returned by choose_stage in a hole is still selectable.
        # Do not advertise its unbounded skills, gear or passives as current.
        if active and self.transition and self.transition[0] <= active["end"]:
            active = {**active, "end": self.transition[0] - 1}
        a: dict = (
            guides.advice(active, self.level, checks=self.checks)
            if active
            else {"tips": [], "skills": [], "gear": [], "passives": []}
        )
        self.skills = j.skill_order(a["skills"], self.profile, self.items)
        if active and self.checks and guides.covers(active, self.level) and not self.awaiting_hero:
            previous = self.updates.previous.get(self.group, {}).get(active["path"])
            guides.describe_support_changes(self.skills, previous, self.level, self.checks)
        self.tips, self.targets, self.planned = a["tips"], a["passives"], a["gear"]
        # Preserve the selected file's description on reload, even if the file
        # is a reference outside the current level. The UI gates it on stage_gap.
        self.description = self.stage.get("description_text", "") if self.stage else ""
        self.passive_details = a.get("passive_details", [])
        self.next_level = a.get("next_level")
        self.known = self.snap["passives"]
        self.hit = set(self.targets).intersection(self.known)
        goal = self.player.get("goal", "")
        # Level-ups, rescans and applied guide versions can change the plan without select().
        if goal and self.stage and self._can_check_goal(self.group, fixed, self.level):
            reason = guides.goal_problem(active, goal, self.level, self.known)
            if reason:
                self.player["goal"] = ""
                if self.save():
                    self._lost_goal = self.stage, goal, reason
                else:
                    self.player["goal"] = goal
                goal = ""
        paths = j.routes(self.targets, self.known, goal)
        self.routes = paths
        self.path_nodes = paths[0] if paths else []
        self.nav = j.plan(self.snap, self.checks, self.profile)
        self.act, self.qkey, self.quest = self.nav.act, self.nav.key, self.nav.row
        if self.last_task and self.last_task[:2] != (self.context, self.snap["zone"]):
            self.last_task = None
        self.tip = self.stage_notice or j.stage_advice(self.stage, self.level, self.items, self.tips)
        if self.groups and not self.stage:
            self.tip = "Открой «Мои гайды» и выбери сборку для этого героя."

    def sheet_signature(self):
        return swap.fingerprint(self.items, self.snap, self.level, self.sheet.get("weapon_set", 1))

    def set_sheet(self, values):
        self.require_hero()
        self.sheet = swap.valid_sheet(values)
        self.player["sheet"] = self.sheet
        self.player["snapshot_id"] = self.sheet_signature()
        self.refresh()
        if self.candidate and not self._slot_explicit:
            self.slot = slot_match.choose(self.candidate, self.items, self.sheet)
            self._choose_ring()
        return self.save()

    @property
    def choice_key(self):
        return self.group or "@no-guide"

    @property
    def history(self):
        return self.player.get("decisions", {}).get(self.choice_key, [])

    @property
    def auto_learn(self):
        return self.data.get("auto_learn", True) is True

    def set_auto_learn(self, enabled):
        previous = self.auto_learn
        self.data["auto_learn"] = bool(enabled)
        if not self.save():
            self.data["auto_learn"] = previous
            return False
        self._viewed = None
        return True

    def _learning_scope(self):
        return (
            self.context,
            self.choice_key,
            self.stage["path"] if self.stage else "",
            self.gear_profile,
            tuple(self.priorities),
            self.sheet_signature(),
            tuple(sorted(self.sheet.items())),
            self.stale,
        )

    def learning_pause(self, result):
        if not self.auto_learn:
            return "Автообучение выключено"
        if not self._viewed:
            return "Для автообучения сравни заново"
        if self._viewed.expired():
            return "Прошло 10 минут. Сравни заново"
        if any(auto_learning.identity(old) == self._viewed.item for old in self.items.values()):
            return "Вещь уже записана. Перестановки не учитываются"
        if not self._viewed.pair or self._viewed.pair != result.get("sample"):
            return "Для автообучения сравни заново"
        return ""

    def select_slot(self, slot):
        if not self.candidate or slot not in j.slots_for(self.candidate):
            return
        self.slot = slot
        self._slot_explicit = True
        # Reading an alternative comparison during rendering is not a selection.
        if self._viewed:
            self._viewed = auto_learning.Viewed.capture(
                self._viewed.scope, slot, self.candidate, self.comparison(), expires=self._viewed.expires
            )

    def vote(self, take):
        self.require_hero()
        pair = (self.comparison() or {}).get("sample")
        if not pair:
            return False
        updated = dict(self.player.get("decisions", {}))
        updated[self.choice_key] = local_choice.learn(self.history, pair, take)
        if not self._save_choices(updated):
            return False
        self._viewed = None
        return True

    def _save_choices(self, updated):
        previous = self.player.get("decisions")
        self.player["decisions"] = updated
        if not self.save():
            if previous is None:
                self.player.pop("decisions", None)
            else:
                self.player["decisions"] = previous
            return False
        self._comparison_cache.clear()
        return True

    def clear_choices(self):
        self.require_hero()
        updated = dict(self.player.get("decisions", {}))
        updated.pop(self.choice_key, None)
        if not self._save_choices(updated):
            return False
        self._viewed = None
        if self._learned and self._learned.key == self.choice_key:
            self._learned = None
        return True

    def _save_settings(self, changes, pending=""):
        """Commit the selections together, retaining the current comparison on failure."""
        previous = dict(self.player)
        queued = self.data.get("next_guide")
        if pending and not self.snap["name"]:
            self.data["next_guide"] = pending
        self.player.update(changes)
        if not self.save():
            self.player.clear()
            self.player.update(previous)
            if queued is None:
                self.data.pop("next_guide", None)
            else:
                self.data["next_guide"] = queued
            return False
        self.refresh()
        return True

    def priorities_for(self, group):
        # Old guide-wide preferences remain read-only defaults. An explicit
        # empty override clears them for only the current character.
        defaults = self.data.get("priorities", {}).get(group, [])
        personal = self.player.get("priorities", {}).get(group, defaults)
        return preferences.clean(personal) if group else []

    def rules_transition(self, before, after):
        """Compare the two versions for this hero, including pins and level gaps."""
        if not before or not after or self.awaiting_hero:
            return ""

        def active(stages):
            fixed = self.player.get("fixed")
            pinned = next((b for b in stages if b["path"] == fixed), None)
            if pinned:
                return pinned
            automatic = guides.choose_stage(stages, self.level)
            return automatic if guides.covers(automatic, self.level) else None

        old, new = active(before), active(after)
        first = old["gear_profile"] if old else "generic"
        last = new["gear_profile"] if new else "generic"
        if first == last:
            return ""
        change = f"{preferences.mode(first, [])} → {preferences.mode(last, [])}"
        if new:
            stage = "этого варианта" if new["manual"] else f"ур. {new['start']}–{new['end']}"
            why = "есть встроенные правила" if last == "cyclone" else "нет встроенных правил"
            reason = f"Для {stage} {why}."
        else:
            reason = f"Нет этапа для ур. {self.level}."
        if self.priorities:
            return f"{change}. {reason} Действуют твои настройки."
        return f"{change}. {reason}"

    @property
    def goal_notice(self):
        if self.awaiting_hero:
            return ""
        if self._lost_goal and self._lost_goal[0] is self.stage:
            _, goal, reason = self._lost_goal
            return f"Цель «{j.title(goal)}» снята — {reason}. Включён автовыбор цели."
        goal = self.player.get("goal")
        if (
            goal
            and goal in self.targets
            and goal not in self.known
            and not any(p[-1] == goal for p in self.routes)
        ):
            return f"До «{j.title(goal)}» пока нет пути по известным узлам. Цель сохранена."
        return ""

    def _can_check_goal(self, group, path, level):
        return (
            not self.awaiting_hero
            and group in self.groups
            and group not in self.updates.errors
            and (bool(level) or any(b["path"] == path for b in self.groups[group]))
        )

    def _stored_position(self, group):
        saved = self.player if group == self.group else self.player.get("guide_positions", {}).get(group, {})
        if not isinstance(saved, dict) or not all(
            isinstance(saved.get(k, ""), str) for k in ("fixed", "goal")
        ):
            return None, ""
        path = saved.get("fixed")
        stage = next((b for b in self.groups.get(group, []) if b["path"] == path), None)
        return stage, saved.get("goal", "")

    def _goal_problem(self, group, path, goal, level):
        if not goal or not self._can_check_goal(group, path, level):
            return ""
        builds = self.groups[group]
        stage = next((b for b in builds if b["path"] == path), None)
        if not stage:
            stage = guides.choose_stage(builds, level)
            if not guides.covers(stage, level):
                stage = None
        return guides.goal_problem(stage, goal, level, self.snap["passives"])

    def guide_position(self, group):
        """Preview the same target that selecting this guide would restore."""
        stage, goal = self._stored_position(group)
        if self._goal_problem(group, stage and stage["path"], goal, self.level):
            goal = ""
        return stage, goal

    def set_priorities(self, keys):
        self.require_hero()
        if not self.group:
            raise ValueError("Сначала выбери гайд.")
        by_guide = dict(self.player.get("priorities", {}))
        by_guide[self.group] = preferences.clean(keys)
        return self._save_settings({"priorities": by_guide}, self.group)

    def select(self, **kwargs):
        self.require_hero()
        if "group" in kwargs:
            if kwargs["group"] not in self.groups:
                raise ValueError("Этот гайд больше недоступен. Перечитай папки.")
            target = kwargs["group"]
            current = self.group or self.player.get("group", "")
            if target != current:
                # Active settings keep their original fields for existing profiles.
                # Only inactive guides need a bookmark.
                positions = dict(self.player.get("guide_positions", {}))
                if current and (self.player.get("fixed") or self.player.get("goal")):
                    positions[current] = {k: self.player.get(k, "") for k in ("fixed", "goal")}
                stage, goal = self._stored_position(target)
                positions.pop(target, None)
                kwargs.setdefault("fixed", stage["path"] if stage else "")
                kwargs.setdefault("goal", goal)
                if positions or "guide_positions" in self.player:
                    kwargs["guide_positions"] = positions
        # Save a pin and any necessary reset together. A failed write keeps both old choices.
        goal = kwargs.get("goal", self.player.get("goal", ""))
        reason = self._goal_problem(
            kwargs.get("group", self.group),
            kwargs.get("fixed", self.player.get("fixed")),
            goal,
            self.snap["level"] or kwargs.get("level", self.level),
        )
        if reason:
            kwargs["goal"] = ""
        if not self._save_settings(kwargs, kwargs.get("group", "")):
            return False
        if reason:
            self._lost_goal = self.stage, goal, reason
        elif kwargs.keys() & {"fixed", "goal", "group", "level"}:
            self._lost_goal = None
        return True

    def add_atlas_nodes(self, context, skills):
        """One confirmed, additive edit. A cropped screenshot cannot undo earlier checks."""
        if context != self.context or self.awaiting_hero or not self.snap.get("character_confirmed"):
            return False
        if not skills or any(k not in atlas_passives.BY_ID for k in skills):
            return False
        additions = {atlas_passives.BY_ID[k].key: True for k in skills}
        merged = self.checks | additions
        if merged == self.checks:
            return True
        return self._store_checks(merged)

    def review_atlas_log(self, context, events, selected, *, explore, monolith):
        """Commit only reviewed differences. A missing log line is never a refund."""
        if self.awaiting_hero or not self.snap.get("character_confirmed") or self.context != context:
            return False
        if events != atlas_passives.journal_changes(self) or not set(selected) <= events.keys():
            return False
        merged = self.checks.copy()
        for skill in selected:
            key = atlas_passives.BY_ID[skill].key
            if events[skill][0]:
                merged[key] = True
            else:
                merged.pop(key, None)
        if explore:
            merged["atlas_explore"] = True
        if monolith:
            merged["atlas_gate.monolith"] = True
        return merged == self.checks or self._store_checks(merged)

    def _store_checks(self, merged):
        old = self.checks
        self.player["checks"] = self.checks = merged
        if not self.save():
            self.player["checks"] = self.checks = old
            return False
        self.refresh()
        return True

    def mark(self, key, checked):
        self.require_hero()
        if (
            checked
            and key.startswith("gem/")
            and not any(skill["active"] and guides.gem_key(skill) == key for skill in self.skills)
        ):
            return False
        previous = self.checks.get(key)
        if checked:
            self.checks[key] = True
        else:
            self.checks.pop(key, None)
        if not self.save():
            if previous is None:
                self.checks.pop(key, None)
            else:
                self.checks[key] = previous
            return False
        if key.startswith(("quest", "atlas.")):
            self.last_task = (self.context, self.snap["zone"], key) if checked and not previous else None
        self.refresh()
        return True

    def clear_candidate(self):
        self._find_id += 1
        self._fit_reply = None
        self.candidate = None
        self._held_find = None
        self._viewed = None
        self._comparison_cache.clear()
        self.slot = ""
        self._slot_explicit = False

    def _repeat(self, item, slot, explicit):
        # Keep the receipt with the undo step, independent of the HUD timer and
        # auto-learning. Comparing again is not a request to copy into another set.
        return (
            self.undo is not None and item == self._last_equipped and (slot == self.undo[0] or not explicit)
        )

    def examine(self, text, second=False, *, saving=False):
        """Prepare a comparison or a save. An empty result means F6 repeated the last save."""
        waiting = self.candidate if saving and self.slot not in self.items else None
        try:
            item = gear.parse_item(text, include_mod_lines=True)
            if not j.slots_for(item):
                raise ValueError(
                    "Не знаю этот тип предмета. Сравни экипировку, например меч, кольцо или сапоги."
                )
        except ValueError:
            if waiting is None:
                self.clear_candidate()
            raise
        held = None
        if saving:
            baseline = waiting is not None and waiting != item and waiting["kind"] == item["kind"]
            target = slot_match.confirmation(
                item,
                self.candidate,
                self.slot,
                second,
                baseline=baseline,
                explicit=self._slot_explicit,
                items=None if self.awaiting_hero else self.items,
            )
            explicit = second or (
                self._slot_explicit
                and self.slot == target
                and self.candidate is not None
                and (item["kind"] == "ring" or self.candidate == item or baseline)
            )
            if self._repeat(item, target, explicit):
                return {}
            if item["kind"] == "ring" and not explicit and not self.awaiting_hero:
                # The same worn ring may be copied again after another save or a restart.
                # Compare the persisted roll, never just the name or the item's class slot.
                stored = self.catalog.store(item)
                if any(self.items.get(key) == stored for key in ("Ring1", "Ring2")):
                    return {}
            if baseline and target == self.slot:
                held = (self.candidate, self._slot_explicit)
        else:
            sheet = {} if self.stale else self.sheet
            if self.build_model and self.model_changes() is not None:
                sheet = {"weapon_set": self.build_model["set"]}
            target = slot_match.choose(item, self.items, sheet, second)
        viewed = self._viewed if saving else None
        self.clear_candidate()
        self._held_find = held
        self.slot = target
        self.candidate = item
        self._slot_explicit = second or saving
        return self._review(saving, viewed)

    def _review(self, saving=False, viewed=None):
        if not saving and not self._slot_explicit:
            self._choose_ring()
        result = self.comparison()
        assert result is not None
        if self.auto_learn and not self.awaiting_hero and not self.stale:
            if not saving:
                self._viewed = auto_learning.Viewed.capture(
                    self._learning_scope(), self.slot, self.candidate, result
                )
            elif viewed and viewed.matches(self._learning_scope(), self.slot, self.candidate):
                self._viewed = viewed
        return result

    def _choose_ring(self):
        if (
            self.slot in fitting.RINGS
            and not self.awaiting_hero
            and all(k in self.items for k in fitting.RINGS)
        ):
            results = {k: self._one_slot(k) for k in fitting.RINGS}
            self.slot = (
                fitting.best_ring(results, self.candidate, self.comparison_items(), self.fit_goal) or "Ring1"
            )

    def comparison_items(self):
        model = self.build_model
        if not model or not model.get("verified_cards"):
            return self.items
        return {
            key: model["verified_cards"].get(key, item) if model["items"].get(key) is item else item
            for key, item in self.items.items()
        }

    @property
    def focus_skill(self):
        if self.build_model:
            return self.build_model["skills"][self.build_model["main"]]
        active = [entry["name"] for entry in self.skills if entry["active"]]
        saved = self.player.get("fit_skills", {})
        choice = saved.get(self.choice_key) if isinstance(saved, dict) else None
        if choice in active:
            return choice
        if self.stage and self.stage.get("group") == guides.SOURCE and "Cyclone" in active:
            return "Cyclone"
        return ""

    def fit_token(self):
        return (
            self._find_id,
            self._learning_scope(),
            self.fit_goal,
            self.focus_skill,
            tuple((k, id(v)) for k, v in self.items.items()),
            self.build_model and (id(self.build_model), self.build_model["main"]),
        )

    def reset_fit(self):
        self._fit_reply = None
        self._comparison_cache.clear()
        self._find_id += 1
        if self.candidate and not self._slot_explicit:
            self._choose_ring()
        self._viewed = None

    def attach_build(self, model, weapon_set):
        self._fit_reply = None
        self._comparison_cache.clear()
        self._model_cards.clear()
        self.build_model = None
        if model:
            self.build_model = {
                **model,
                "items": dict(self.items),
                "set": weapon_set,
                "passives": frozenset(self.known),
                "context": self.context,
            }

    def model_changes(self):
        model = self.build_model
        if (
            not model
            or model["context"] != self.context
            or model["level"] != self.level
            or model["passives"] != frozenset(self.known)
            or (not self.stale and self.sheet and self.sheet.get("weapon_set") != model["set"])
        ):
            return None
        changes = {}
        if set(self.items) != set(model["items"]):
            return None
        for slot, item in self.items.items():
            if model["items"][slot] is item:
                continue
            card, stats = self._model_cards.get(id(item), ("", {}))
            if not card:
                return None
            changes[slot] = {"card": card, "stats": stats}
        return changes

    def accept_fit(self, token, reply):
        if not self.candidate or self.awaiting_hero or token != self.fit_token():
            return False
        self._fit_reply = (token, reply)
        self._comparison_cache.clear()
        if not self._slot_explicit:
            self._choose_ring()
        if self._viewed:
            self._viewed = auto_learning.Viewed.capture(
                self._viewed.scope, self.slot, self.candidate, self.comparison(), expires=self._viewed.expires
            )
        return True

    def comparison(self, other_slot=None):
        slot = other_slot or self.slot
        result = self._one_slot(slot)
        if (
            result
            and not self.awaiting_hero
            and slot in fitting.RINGS
            and all(k in self.items for k in fitting.RINGS)
        ):
            fitting.describe_ring(slot, {k: self._one_slot(k) for k in fitting.RINGS})
        return result

    def _one_slot(self, slot):
        if self.candidate is None:
            return None
        if self.awaiting_hero:
            return {
                "verdict": "Сначала выбери героя",
                "tone": "warn",
                "rows": [],
                "reasons": ["После подтверждения сравню находку с надетой вещью."],
            }
        if slot not in j.slots_for(self.candidate):
            return None
        if slot not in self._comparison_cache:
            items = self.comparison_items()
            verified = items.get(slot) is not self.items.get(slot)
            if slot.startswith(("Weapon", "Offhand")) and slot in items:
                items = {**items, slot: gear.restore_weapon(items[slot], self.catalog)}
            result = swap.review(
                self.candidate,
                items,
                slot,
                self.level,
                self.gear_profile,
                self.priorities,
                self.sheet,
                self.stale,
                self.history,
                authored=self.profile == "cyclone",
            )
            result["unparsed"] = {
                "Надето": self._unknown.get(id(self.items.get(slot)), []),
                "Находка": self.candidate.get("unknown_lines", []),
            }
            result["equip_error"] = self.equip_error(slot)
            result["decision"] = recommendation.decide(
                result, self.candidate, items.get(slot), slot, self.gear_profile, self.priorities, self.stale
            )
            info = result.get("personal") or {}
            if info.get("vote") is not None:
                result["previous_choice"] = info["reason"]
            if info and not result.get("limited"):
                result["usable"] = info["usable"]
            else:
                context = f"{self.candidate['kind']}:{slot[-1]}" if slot.startswith("Weapon") else ""
                result["usable"] = local_choice.usable_count(self.history, gear._family(slot), context)
            fitting.guide_check(result, self.candidate, items.get(slot), slot, self.planned, self.focus_skill)
            if self._fit_reply and self._fit_reply[0] == self.fit_token():
                fitting.apply_model(result, self.candidate, slot, self._fit_reply[1], self.fit_goal)
            recommendation.resolve(
                result,
                sword=slot.startswith("Weapon") and self.candidate["kind"] in ("sword", "sword1", "sword2"),
            )
            result["recovered_effects"] = bool(items.get(slot, {}).get("recovered_effects"))
            result["verified_source"] = verified
            report = self.catalog.report(self.candidate)
            if report:
                result["affixes"] = report
                order = self.priorities or (
                    gear._PRIORITY.get(gear._family(slot), ()) if self.gear_profile == "cyclone" else ()
                )
                result["highlight"] = affix_store.highlight(report, order)
            self._comparison_cache[slot] = result
        return self._comparison_cache[slot]

    def equip_error(self, slot):
        """Use the same eligibility check for F6 and both comparison views."""
        item = self.candidate
        if not item or slot not in j.slots_for(item) or not item["identified"]:
            return "Сначала скопируй опознанную вещь из нужного слота."
        if self.level and item["level"] > self.level:
            return f"Нужен уровень {item['level']}, сейчас {self.level}."
        if item.get("unmet"):
            return "Требования не выполнены. Проверь характеристики."
        return ""

    def _save_gear(self, items, choices):
        """Commit inventory and its training example in the same atomic profile write."""
        old, decisions = dict(self.items), self.player.get("decisions")
        self.items.clear()
        self.items.update(items)
        if choices is not None:
            self.player["decisions"] = choices
        if self.save():
            self._viewed = None
            return True
        self.items.clear()
        self.items.update(old)
        if decisions is None:
            self.player.pop("decisions", None)
        else:
            self.player["decisions"] = decisions
        return False

    def _replace(self, replacements, confirmed):
        learned = None
        if (
            self.auto_learn
            and confirmed
            and self._viewed
            and not self.stale
            and isinstance(self.history, list)
        ):
            learned = self._viewed.change(
                self._learning_scope(), self.items, replacements, self.choice_key, self.history
            )
        choices = None
        if learned:
            choices = {**self.player.get("decisions", {}), learned.key: learned.after}
        if not self._save_gear({**self.items, **replacements}, choices):
            raise ValueError(self.warning)
        self._learned = learned
        return bool(learned)

    def equip(self):
        if not self._held_find:
            return self._equip()
        # The copy filled the empty slot. Keep the find even if the write fails,
        # and evaluate the actual pair only after the baseline has been saved.
        find, explicit = self._held_find
        try:
            return self._equip()
        finally:
            self._held_find = None
            self.candidate, self._slot_explicit = find, explicit
            self._comparison_cache.clear()
            self._review()

    def _equip(self):
        self.require_hero()
        error = self.equip_error(self.slot)
        if error:
            raise ValueError(error)
        item = self.candidate
        assert item is not None
        if self._repeat(item, self.slot, self._slot_explicit):
            return None
        learned = self._write_one(item, self.catalog.store(item), confirmed=True)
        self.candidate = None
        self.refresh()
        return learned

    def _write_one(self, item, stored, *, confirmed):
        previous = self.items.get(self.slot)
        prior = pob_sync.pending_edit(self, item, stored)
        try:
            learned = self._replace({self.slot: stored}, confirmed)
        except ValueError:
            if prior is not None:
                self.player[pob_sync.KEY] = prior
            raise
        self.undo = (self.slot, previous)
        self._last_equipped = item
        if self.build_model:
            self._model_cards[id(stored)] = (fitting.model_card(item), item["stats"])
        # Only show skipped lines from items still in memory. Never store them on disk.
        self._unknown[id(stored)] = item.get("unknown_lines", [])
        self._trim_lines()
        return learned

    def refine(self, text, side):
        """Read the selected card again. Never infer an equip or switch the target slot."""
        self.require_hero()
        result = self.comparison()
        if self.candidate is None or not result or side not in result.get("gaps", {}):
            raise ValueError("Сравнение изменилось. Проверь предмет и слот.")
        worn = side == "worn"
        previous = self.comparison_items()[self.slot] if worn else self.candidate
        item = gear.parse_item(text, include_mod_lines=True)
        if (
            self.slot not in j.slots_for(item)
            or not item["identified"]
            or not item["stats"]
            or not gear.same_roll(previous, item)
        ):
            raise ValueError(f"Скопируй ту же вещь «{previous['name']}» целиком через Ctrl+C.")
        if worn:
            if item["unmet"] or (self.level and item["level"] > self.level):
                raise ValueError("Проверь уровень и требования надетой вещи.")
            stored = self.catalog.store(item)
            if stored != self.items[self.slot]:
                self._write_one(item, stored, confirmed=False)
                self.refresh()
            else:
                self._unknown[id(previous)] = item["unknown_lines"]
        else:
            self.candidate = item
        self._slot_explicit = True
        self.reset_fit()
        return self._review()

    def remove(self, slot):
        self.require_hero()
        self._viewed = self._learned = self._last_equipped = None
        self.undo = (slot, self.items.pop(slot))
        self._trim_lines()
        self.refresh()
        self.save()

    def equip_many(self, selected, context, *, confirmed=False, remember=None, weapon_set=1):
        """Commit only the reviewed slots, in one write with one undo operation."""
        self.require_hero()
        if not selected or self.context != context:
            raise ValueError("Проверь героя и выбери хотя бы одну вещь.")
        replacements = {}
        for slot, item in selected.items():
            if (
                slot not in j.SLOTS
                or slot not in j.slots_for(item)
                or not item.get("identified")
                or item.get("unmet")
                or self.level
                and item.get("level", 0) > self.level
            ):
                raise ValueError("Проверь слоты, уровень и требования выбранных вещей.")
            replacements[slot] = self.catalog.store(item)
        previous = dict(self.items)
        old = self.player.get(pob_sync.KEY)
        if remember:
            self.player[pob_sync.KEY] = pob_sync._binding(self, remember, weapon_set, replacements)
        else:
            self.player.pop(pob_sync.KEY, None)
        try:
            learned = self._replace(replacements, confirmed)
        except ValueError:
            failed = self.player.get(pob_sync.KEY, {})
            pob_sync._revert(self, old)
            pob_sync._forget(self, failed.get("cache"))
            raise
        self.sync_notice = ""
        if isinstance(old, dict):
            pob_sync._forget(self, old.get("cache"))
        self.undo = ("@kit", previous)
        self._last_equipped = None
        for key, stored in replacements.items():
            self._unknown[id(stored)] = selected[key].get("unknown_lines", [])
        self.clear_candidate()
        self._trim_lines()
        self.refresh()
        return learned

    def restore(self):
        self.require_hero()
        if self.undo:
            slot, item = self.undo
            restored = dict(self.items)
            if slot == "@kit":
                restored = item
            elif item is None:
                restored.pop(slot, None)
            else:
                restored[slot] = item
            choices = None
            if self._learned:
                choices = dict(self.player.get("decisions", {}))
                key = self._learned.key
                values = self._learned.revert(choices.get(key, []))
                if values:
                    choices[key] = values
                else:
                    choices.pop(key, None)
            if not self._save_gear(restored, choices):
                return False
            self.undo = self._learned = self._last_equipped = None
            self._trim_lines()
            self.refresh()
            return True
        return False

    def _trim_lines(self):
        live = {id(it) for it in self.items.values()}
        if self.undo and self.undo[0] == "@kit":
            live.update(id(it) for it in self.undo[1].values())
        elif self.undo:
            live.add(id(self.undo[1]))
        self._unknown = {k: v for k, v in self._unknown.items() if k in live}
        self._model_cards = {k: v for k, v in self._model_cards.items() if k in live}
