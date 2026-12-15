"""Version local Waystone guides without writing to the game, downloads or imported files."""

import hashlib
import json
import os
import re
import stat
import tempfile
import time
from copy import deepcopy
from pathlib import Path

import guide_diff
import guide_fetch
import guides

FILE_LIMIT = 1 << 20
PACK_LIMIT = 16 << 20
STATE_LIMIT = 40 << 20
FIELDS = ("name", "author", "ascendancy", "link", "description", "skills", "inventory_slots", "passives")
NUMBERED = re.compile(r" \(\d{1,6}\)$")
LOCAL_SECONDS = 15
REMOTE_SECONDS = 6 * 3600


def _path(value):
    if not isinstance(value, (str, Path)) or str(value).startswith(("\\\\", "//")):
        raise ValueError("Выбери локальный файл на этом компьютере.")
    path = Path(value)
    if (
        not path.is_absolute()
        or ".." in path.parts
        or (os.name == "nt" and any(":" in p for p in path.parts[1:]))
    ):
        raise ValueError("Нужен полный путь к локальному файлу.")
    if os.name == "nt":
        import ctypes

        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6):
            raise ValueError("Выбери локальный диск.")
    return path


def _stat(path):
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError("Для обновлений выбери обычную папку без перенаправлений.")
        if part == path:
            return info
    raise ValueError("Некорректный путь.")


def local_file(path):
    p = _path(path)
    info = _stat(p)
    if not stat.S_ISREG(info.st_mode) or p.suffix.casefold() not in (".zip", ".build"):
        raise ValueError("Выбери .build или ZIP своего гайда.")
    return {"kind": "file", "path": str(p)}


def directory(path):
    p = _path(path)
    if not stat.S_ISDIR(_stat(p).st_mode):
        raise ValueError("Выбери папку с этапами .build.")
    return {"kind": "folder", "path": str(p)}


def remote(url):
    return {"kind": "url", "url": guide_fetch.validate(url.strip())}


def _stamp(info):
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


def _read(p, limit):
    initial = _stat(p)
    if not stat.S_ISREG(initial.st_mode) or not 0 < initial.st_size <= limit:
        raise ValueError("Файл пуст или слишком велик. Проверь экспорт.")
    with p.open("rb") as stream:
        if _stamp(os.fstat(stream.fileno())) != _stamp(initial):
            raise ValueError("Файл ещё записывается.")
        blob = stream.read(limit + 1)
    if len(blob) != initial.st_size or _stamp(_stat(p)) != _stamp(initial):
        raise ValueError("Дождись завершения загрузки файла.")
    return blob


def _siblings(p):
    # The browser may create Guide (1).zip instead of replacing Guide.zip.
    if not stat.S_ISDIR(_stat(p.parent).st_mode):
        raise ValueError("Папка экспорта недоступна.")
    stem = NUMBERED.sub("", p.stem).casefold()
    files = []
    for child in p.parent.iterdir():
        if child.suffix.casefold() != p.suffix.casefold() or NUMBERED.sub("", child.stem).casefold() != stem:
            continue
        info = _stat(child)
        if stat.S_ISREG(info.st_mode):
            files.append((info.st_mtime_ns, child.name, child, _stamp(info)))
    if not files:
        raise ValueError("Нет файла экспорта. Последняя рабочая версия сохранена.")
    return max(files)


def _folder_files(p):
    directory(p)
    entries = []
    for path in sorted(p.glob("*.build")):
        info = _stat(path)
        if not stat.S_ISREG(info.st_mode):
            continue
        entries.append((path, _stamp(info)))
        if len(entries) > 240:
            raise ValueError("Выбери папку, где не больше 240 файлов .build.")
    if not entries:
        raise ValueError("В выбранной папке нет файлов .build.")
    return entries


def _folder_id(entries):
    return hashlib.sha256(repr([(p.name, s) for p, s in entries]).encode()).hexdigest()


def identity(stages):
    if not stages:
        raise ValueError("В пакете нет подходящих этапов.")
    names = {(s["group"], s["author"].strip().casefold()) for s in stages}
    if len(names) != 1:
        raise ValueError("В файле несколько авторов или гайдов. Выбери один гайд.")
    return next(iter(names))


def _payload(stage):
    return {k: stage[k] for k in FIELDS if k in stage}


def _copy_stage(stage, path, dynamic=False):
    # Re-derive equipment rules even for old version-1 snapshots. Only the
    # walkthrough and its source point to an obsolete set of skills.
    clean = guides.parse_build(_payload(stage), path)
    if dynamic:
        clean.update(profile="generic", source_url=clean["link"], source_date="", updated_export=True)
    return clean


def _pack(stages):
    return [{"data": _payload(b), "key": b["path"], "dynamic": bool(b.get("updated_export"))} for b in stages]


def _unpack(records):
    if not isinstance(records, list):
        raise TypeError("Неверный формат списка этапов.")
    if not 1 <= len(records) <= 80:
        raise ValueError("Неверный состав версии.")
    stages = []
    for r in records:
        if (
            not isinstance(r, dict)
            or not isinstance(r.get("key"), str)
            or not isinstance(r.get("data"), dict)
        ):
            raise TypeError("Повреждена локальная версия.")
        stages.append(_copy_stage(r["data"], _path(r["key"]), r.get("dynamic") is True))
    if len({s["path"] for s in stages}) != len(stages):
        raise ValueError("Повторяющиеся идентификаторы этапов.")
    return sorted(stages, key=guides.order_key)


def _decode_pack(blob, suffix):
    # Reuse import limits and validations. Nothing extracted under archive paths.
    from session import import_pack

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        path = work / ("guide" + suffix)
        path.write_bytes(blob)
        target = work / "checked"
        key = import_pack([path], target)
        stages = [guides.load_build(f) for f in (target / key[:32]).glob("*.build")]
        groups = guides.group_builds(stages)
        if len(groups) != 1:
            raise ValueError("Нужен архив с одним гайдом одного автора.")
        return next(iter(groups.values()))


def _read_source(source, old, cache, force):
    kind = source["kind"]
    if kind == "url":
        url = guide_fetch.validate(source["url"])
        result = guide_fetch.fetch(url, cache.get("validators"))
        meta = {"validators": result["validators"]}
        if result["status"] == "unchanged":
            return None, meta
        suffix = Path(result["filename"]).suffix.casefold()
        if suffix not in (".build", ".zip"):
            raise ValueError("Нужен файл .build или ZIP.")
        stages = _decode_pack(result["data"], suffix)
    elif kind == "file":
        p = _path(source["path"])
        suffix = p.suffix.casefold()
        if suffix not in (".zip", ".build"):
            raise ValueError("Нужен файл .build или ZIP.")
        mtime, name, chosen, stamp = _siblings(p)
        meta = {"file": name, "mtime": mtime, "stamp": list(stamp)}
        if mtime < cache.get("mtime", 0):
            raise ValueError("В папке осталась более старая выгрузка. Гайд не менялся.")
        if not force and meta == cache:
            return None, meta
        stages = _decode_pack(_read(chosen, PACK_LIMIT if suffix == ".zip" else FILE_LIMIT), suffix)
    elif kind == "folder":
        root = _path(source["path"])
        entries = _folder_files(root)
        meta = {"folder": _folder_id(entries)}
        if not force and meta["folder"] == cache.get("folder"):
            return None, cache
        match = identity(old)
        stages = []
        total = 0
        for path, _ in entries:
            raw = _read(path, FILE_LIMIT)
            total += len(raw)
            if total > 32 * FILE_LIMIT:
                raise ValueError("Слишком много данных в папке. Выбери папку одного гайда.")
            stage = guides.parse_build(json.loads(raw.decode("utf-8-sig")), path)
            if identity([stage]) == match:
                stages.append(stage)
        stamps = {str(p.resolve()): stamp[2] for p, stamp in entries}
        recent = {stage["title"].casefold(): stamps.get(stage["path"], 0) for stage in stages}
        prior = cache.get("recent", {})
        if any(stamp < prior.get(key, 0) for key, stamp in recent.items()):
            raise ValueError("Один из этапов старше уже проверенной версии. Оставил прежний гайд.")
        meta["recent"] = prior | recent
        if _folder_id(_folder_files(root)) != meta["folder"]:
            raise ValueError("Состав папки изменился во время проверки.")
        if (
            len(stages) > 80
            or sum(len(json.dumps(_payload(s), ensure_ascii=False).encode()) for s in stages) > 8 * FILE_LIMIT
        ):
            raise ValueError("Слишком большой гайд.")
        stages = sorted(stages, key=guides.order_key)
        suffix = "folder"
    else:
        raise ValueError("Укажи новый источник обновлений.")
    if identity(stages) != identity(old):
        raise ValueError("Не совпадают автор или страница гайда. Оставил текущую версию.")
    if suffix == ".build" and len(old) > 1:
        # An explicitly selected single variant cannot erase the other variants.
        same = [n for n, v in enumerate(old) if v["title"].casefold() == stages[0]["title"].casefold()]
        if len(same) != 1:
            raise ValueError("Не удалось выбрать этап. Подключи ZIP со всеми этапами.")
        stages = [stages[0] if n == same[0] else v for n, v in enumerate(old)]
    return stages, meta


def _new_version(old, new, delta, directory):
    previous = {row["path"]: row for row in old}
    mapped = {v: k for k, v in delta["mapping"].items()}
    results = []
    for i, row in enumerate(new):
        old_key = mapped.get(row["path"])
        prior = previous.get(old_key)
        if prior:
            changed = bool(prior.get("updated_export")) or guide_diff.diff([prior], [row])["changed"]
            path = prior["path"]
        else:
            changed = True
            token = hashlib.sha256(json.dumps(_payload(row), sort_keys=True).encode()).hexdigest()[:18]
            path = str(directory / f"added-{token}-{i}.build")
        results.append(_copy_stage(row, path, changed))
    return _pack(sorted(results, key=guides.order_key))


def _apply(draft):
    draft["previous"] = draft["active"]
    draft["active"] = draft.pop("candidate")
    draft["applied"] = int(time.time())
    draft["status"] = "Обновлено"
    draft["summary"] = draft.pop("changes", [])
    draft.pop("risks", None)


def check_source(root, old, state, source=None, auto=False, force=True):
    """Read in a worker, return an isolated proposal. Only the host can commit."""
    draft = deepcopy(state)
    if source is None and draft.get("paused") and not force:
        return draft
    if source is not None:
        draft.update(source=source, auto=bool(auto), cache={}, paused=False)
        for k in ("candidate", "changes", "risks"):
            draft.pop(k, None)
    incoming, cache = _read_source(draft["source"], old, draft.get("cache", {}), force)
    draft["cache"] = cache
    draft["checked"] = int(time.time())
    draft["error"] = ""
    draft["status"] = "Изменений нет"
    if incoming is None:
        if draft.get("candidate"):
            draft["status"] = "Есть изменения"
        return draft
    delta = guide_diff.diff(old, incoming)
    if not delta["changed"]:
        for k in ("candidate", "changes", "risks"):
            draft.pop(k, None)
        return draft
    pending = _new_version(old, incoming, delta, root)
    _unpack(pending)
    draft.update(candidate=pending, changes=delta["summary"], risks=delta["risks"], status="Есть изменения")
    if draft["auto"] and delta["complete"] and not delta["risks"]:
        _apply(draft)
    return draft


class GuideUpdates:
    def __init__(self, home):
        self.root = Path(home) / "guide-updates"
        self.states = {}
        self.errors = {}
        self.previous = {}

    def _file(self, group):
        return self.root / (hashlib.sha256(group.encode()).hexdigest() + ".json")

    def pending(self, group):
        candidate = self.states.get(group, {}).get("candidate")
        return _unpack(candidate) if candidate else []

    def restore(self, groups):
        self.states = {}
        self.errors = {}
        self.previous = {}
        if not self.root.is_dir():
            return
        for path in self.root.glob("*.json"):
            try:
                data = json.loads(_read(path, STATE_LIMIT).decode("utf8"))
                g = data["group"]
                if not g or path != self._file(g) or data["version"] != 1:
                    raise ValueError
                stages = _unpack(data["active"])
                if identity(stages) != tuple(data["identity"]):
                    raise ValueError
                src = data.get("source")
                if src is not None:
                    if not isinstance(src, dict) or src.get("kind") not in ("file", "folder", "url"):
                        raise ValueError
                    if src["kind"] == "url":
                        guide_fetch.validate(src["url"])
                    else:
                        _path(src["path"])
                if not isinstance(data.get("checked"), int) or not isinstance(data.get("cache", {}), dict):
                    raise TypeError
                if not all(type(data.get(field)) is bool for field in ("paused", "auto")):
                    raise ValueError
                if data.get("candidate") and identity(_unpack(data["candidate"])) != identity(stages):
                    raise ValueError
                previous = self._previous_stages(data, stages)
                if not all(
                    isinstance(data.get(k, []), list) and all(isinstance(v, str) for v in data.get(k, []))
                    for k in ("summary", "changes", "risks")
                ):
                    raise ValueError
                if g in groups and identity(groups[g]) != identity(stages):
                    # Someone changed the external file's identity. Do not replace
                    # our last verified guide with an unrelated author.
                    self.errors[path.name] = "У исходного файла изменился автор. Использую сохранённую копию."
                self.states[g] = data
                self.previous[g] = previous
                groups[g] = stages
            except (KeyError, TypeError, OSError, ValueError, OverflowError, RecursionError, AttributeError):
                self.errors[path.name] = (
                    "Не удалось проверить сохранённую версию. Исходные файлы не изменены."
                )

    @staticmethod
    def _previous_stages(state, stages):
        """Index only the applied revision's predecessor, using the stable stage keys."""
        if not state.get("previous"):
            return {}
        previous = _unpack(state["previous"])
        if identity(previous) != identity(stages):
            raise ValueError("В прошлой версии другой автор или адрес гайда.")
        return {stage["path"]: stage for stage in previous}

    def initial(self, group, stages):
        if group in self.states:
            return self.states[group]
        ident = identity(stages)
        if not ident[1] or not all(s.get("link") for s in stages):
            raise ValueError("Для подписки нужны автор и ссылка в экспортированном гайде.")
        return {
            "version": 1,
            "group": group,
            "identity": list(ident),
            "active": _pack(stages),
            "auto": False,
            "paused": True,
            "checked": 0,
            "applied": 0,
            "summary": [],
        }

    def save(self, state):
        group = state["group"]
        stages = _unpack(state["active"])
        if identity(stages) != tuple(state["identity"]):
            raise ValueError("Изменился автор или адрес гайда.")
        previous = self._previous_stages(state, stages)
        blob = json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode()
        if len(blob) > STATE_LIMIT:
            raise ValueError("Не удалось сохранить слишком большой гайд.")
        self.root.mkdir(exist_ok=True, parents=True)
        file = self._file(group)
        with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as tmp:
            temp = Path(tmp.name)
        try:
            with temp.open("wb") as stream:
                stream.write(blob)
                stream.flush()
                os.fsync(stream.fileno())
            temp.replace(file)
        finally:
            temp.unlink(missing_ok=True)
        self.states[group] = state
        self.previous[group] = previous
        return stages

    def action(self, group, what):
        state = deepcopy(self.states[group])
        if what == "apply":
            if not state.get("candidate"):
                raise ValueError("Нет подготовленной версии.")
            _apply(state)
        elif what == "undo":
            if not state.get("previous"):
                raise ValueError("Нет прежней версии.")
            state["active"], state["previous"] = state["previous"], state["active"]
            state.update(paused=True, status="Вернул предыдущую версию", summary=[], cache={}, checked=0)
            for k in ("candidate", "changes", "risks"):
                state.pop(k, None)
        elif what == "pause":
            state["paused"] = True
        elif what == "resume":
            state.update(paused=False, checked=0)
        elif what == "mode":
            state["auto"] = not state["auto"]
        elif what == "forget":
            state.update(paused=True, status="Источник отключён", checked=0, cache={})
            for k in ("source", "candidate", "changes", "risks"):
                state.pop(k, None)
        else:
            raise ValueError("Неизвестное действие.")
        return self.save(state)
