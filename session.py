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
import gear
import guides
import journey as j
import local_choice
import preferences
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

    def require_hero(self):
        if self.awaiting_hero:
            raise ValueError("Подтверди героя кнопкой «Это я» или выбери другого персонажа.")

    def __init__(self, home, planner, log=None):
        self.home = Path(home)
        self.catalog = affix_store.Catalog(self.home)
        if not j.NODES:
            j.load_tree(self.home / j.TREE_CACHE)
        self.planner = Path(planner)
        self.path = self.home / "profile.json"
        self.warning = ""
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
        self._comparison_cache = {}
        self._unknown = {}
        self.slot = ""
        self.scan()
        self.tick()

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

    def tick(self):
        s = self.track.poll()
        if s == self.snap:
            return False
        before = self.context
        self.snap = s
        if before != self.context:
            self.candidate = self.undo = None
            self._unknown.clear()
            self.slot = ""
        identifier = s["name"].casefold() or "@local"
        if s.get("incarnation"):
            identifier += "#" + s["incarnation"]
        self.player = self.data["players"].setdefault(identifier, {})
        self.checks = self.player.setdefault("checks", {})
        self.items = self.player.setdefault("items", {})
        if s["name"] and s["character_confirmed"] and "next_guide" in self.data:
            # A guide chosen before the first login can follow that one hero.
            # Never transfer the anonymous inventory, marks or other heroes' selections.
            first = self.data.pop("next_guide")
            if first in self.groups and not self.player.get("group"):
                self.player["group"] = first
            self.save()
        self.refresh()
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
        self.profile = self.stage["profile"] if self.stage else "generic"
        self.priorities = (
            preferences.clean(self.data.get("priorities", {}).get(self.group, [])) if self.group else []
        )
        a = (
            guides.advice(self.stage, self.level)
            if self.stage
            else {"tips": [], "skills": [], "gear": [], "passives": []}
        )
        self.skills = j.skill_order(a["skills"], self.profile, self.items)
        self.tips, self.targets, self.planned = a["tips"], a["passives"], a["gear"]
        self.description = a.get("description", "")
        self.passive_details = a.get("passive_details", [])
        self.next_level = a.get("next_level")
        self.known = self.snap["passives"]
        self.hit = set(self.targets).intersection(self.known)
        paths = j.routes(self.targets, self.known, self.player.get("goal", ""))
        self.routes = paths
        self.path_nodes = paths[0] if paths else []
        self.act, self.qkey, self.quest = j.area_hint(self.snap, self.checks, self.profile)
        self.tip = j.stage_advice(self.stage, self.level, self.items, self.tips)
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
        return self.save()

    @property
    def choice_key(self):
        return self.group or "@no-guide"

    @property
    def history(self):
        return self.player.get("decisions", {}).get(self.choice_key, [])

    def vote(self, take):
        self.require_hero()
        pair = (self.comparison() or {}).get("sample")
        if not pair:
            return False
        self.player.setdefault("decisions", {})[self.choice_key] = local_choice.learn(
            self.history, pair, take
        )
        self._comparison_cache.clear()
        return self.save()

    def clear_choices(self):
        self.require_hero()
        self.player.get("decisions", {}).pop(self.choice_key, None)
        self._comparison_cache.clear()
        return self.save()

    def set_priorities(self, keys):
        self.require_hero()
        if not self.group:
            raise ValueError("Сначала выбери гайд.")
        by_guide = self.data.setdefault("priorities", {})
        chosen = preferences.clean(keys)
        if chosen:
            by_guide[self.group] = chosen
        else:
            by_guide.pop(self.group, None)
        self.refresh()
        return self.save()

    def select(self, **kwargs):
        self.require_hero()
        if "group" in kwargs:
            if kwargs["group"] not in self.groups:
                raise ValueError("Этот гайд больше недоступен. Перечитай папки.")
            if kwargs["group"] != self.group:
                kwargs.setdefault("fixed", "")
                kwargs.setdefault("goal", "")
            if not self.snap["name"]:
                self.data["next_guide"] = kwargs["group"]
        self.player.update(kwargs)
        self.refresh()
        self.save()

    def mark(self, key, checked):
        self.require_hero()
        if checked:
            self.checks[key] = True
        else:
            self.checks.pop(key, None)
        self.refresh()
        self.save()

    def clear_candidate(self):
        self.candidate = None
        self._comparison_cache.clear()
        self.slot = ""

    def examine(self, text, second=False, *, saving=False):
        # F6 records an explicit target. Only comparison uses the current equipment to pick one.
        self.clear_candidate()
        item = gear.parse_item(text, include_mod_lines=True)
        options = j.slots_for(item)
        if not options:
            raise ValueError("Не знаю этот тип предмета. Сравни экипировку, например меч, кольцо или сапоги.")
        self.slot = (
            options[int(second and len(options) > 1)]
            if saving
            else slot_match.choose(item, self.items, {} if self.stale else self.sheet, second)
        )
        self.candidate = item
        result = self.comparison()
        assert result is not None
        return result

    def comparison(self, other_slot=None):
        if self.candidate is None:
            return None
        if self.awaiting_hero:
            return {
                "verdict": "Сначала выбери героя",
                "tone": "warn",
                "rows": [],
                "reasons": ["После подтверждения сравню находку с надетой вещью."],
            }
        slot = other_slot or self.slot
        if slot not in j.slots_for(self.candidate):
            return None
        if slot not in self._comparison_cache:
            result = swap.review(
                self.candidate,
                self.items,
                slot,
                self.level,
                self.profile,
                self.priorities,
                self.sheet,
                self.stale,
                self.history,
            )
            result["unparsed"] = {
                "Надето": self._unknown.get(id(self.items.get(slot)), []),
                "Находка": self.candidate.get("unknown_lines", []),
            }
            result["equip_error"] = self.equip_error(slot)
            report = self.catalog.report(self.candidate)
            if report:
                result["affixes"] = report
                order = self.priorities or (
                    gear._PRIORITY.get(gear._family(slot), ()) if self.profile == "cyclone" else ()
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

    def equip(self):
        self.require_hero()
        error = self.equip_error(self.slot)
        if error:
            raise ValueError(error)
        item = self.candidate
        assert item is not None
        self.undo = (self.slot, self.items.get(self.slot))
        stored = self.catalog.store(item)
        self.items[self.slot] = stored
        # Only show skipped lines from items still in memory. Never store them on disk.
        self._unknown[id(stored)] = item.get("unknown_lines", [])
        self._trim_lines()
        self.candidate = None
        self.refresh()
        self.save()

    def remove(self, slot):
        self.require_hero()
        self.undo = (slot, self.items.pop(slot))
        self._trim_lines()
        self.refresh()
        self.save()

    def equip_many(self, selected, context):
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
        self.items.update(replacements)
        if not self.save():
            self.items.clear()
            self.items.update(previous)
            raise ValueError(self.warning)
        self.undo = ("@kit", previous)
        for key, stored in replacements.items():
            self._unknown[id(stored)] = selected[key].get("unknown_lines", [])
        self.candidate, self.slot = None, ""
        self._trim_lines()
        self.refresh()

    def restore(self):
        self.require_hero()
        if self.undo:
            slot, item = self.undo
            before = dict(self.items)
            if slot == "@kit":
                self.items.clear()
                self.items.update(item)
            elif item is None:
                self.items.pop(slot, None)
            else:
                self.items[slot] = item
            if not self.save():
                self.items.clear()
                self.items.update(before)
                return False
            self.undo = None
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
