"""Opt-in, per-character PoB2 snapshots. No network, game input or account credentials."""

import hashlib
import json
import multiprocessing as mp
import re
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import character_file
import equipment_link
import gear
import journey
import pob_runtime
import pob_setup
import wardrobe_import
from tracking import character_node

KEY = "auto_build"
WAIT = "Пассивки изменились. Жду свежее дерево от PoB2."
NEED_LINK = "Дерево изменилось. Подключи снимки PoB2."
INVALID = "Не удалось сверить снимок. Сохранён предыдущий комплект."
FLOOR = "Spirit floor for 3 active skills (estimate)"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _read(path, stamp, *, original_name=False):
    if path.name.casefold() != "poe_api_response.json":
        raise ValueError("Нужен локальный poe_api_response.json из папки PoB2.")
    raw = equipment_link.read_stable(path, stamp)
    char, name, league, level = character_file.read_character(raw)
    if not league or not char.get("id") or char.get("realm") != "poe2":
        raise ValueError
    identity = digest([name.casefold(), char["id"], league, char["realm"]])
    # Only fields used by PoB's character importer. Discard inventory and account metadata.
    hero = {key: char[key] for key in ("class", "level", "passives", "equipment", "skills", "jewels")}
    tree = hero["passives"]
    if (
        not isinstance(tree, dict)
        or not isinstance(tree.get("hashes"), list)
        or (not tree["hashes"] and level > 2)
        or len(tree["hashes"]) > 1024
        or not isinstance(tree.get("specialisations"), dict)
        or not isinstance(tree.get("quest_stats"), list)
        or not isinstance(hero["skills"], list)
        or not 1 <= len(hero["skills"]) <= 64
        or not isinstance(hero["jewels"], list)
        or len(hero["jewels"]) > 64
    ):
        raise ValueError
    slots = {}
    for item in hero["equipment"]:
        slot = character_file._slot(item)
        if not slot or slot in slots:
            raise ValueError
        slots[slot] = digest(item)
    hero["name"] = "Hero"
    for index, item in enumerate(hero["equipment"] + hero["skills"] + hero["jewels"], 1):
        item["id"] = str(index)
        children = item.get("socketedItems", [])
        if not isinstance(children, list) or len(children) > 32:
            raise ValueError
        for j, sub in enumerate(children):
            sub["id"] = str(1000 + index * 100 + j)
    # Item order and character experience do not change combat.
    hero["equipment"].sort(key=lambda item: (item["inventoryId"], item.get("x", 0)))
    version = digest([level, hero["class"], slots, hero["skills"], hero["jewels"], tree])
    return name if original_name else name.casefold(), identity, hero, slots, version


def _first_request(s, path, stamp):
    if stamp[3] <= s.data.get("pob_after", 0):
        return None
    try:
        display, identity, hero, slots, version = _read(path, stamp, original_name=True)
    except (ValueError, TypeError, KeyError, AttributeError):
        raw = json.loads(equipment_link.read_stable(path, stamp).decode("utf-8-sig"))
        if isinstance(raw, dict) and isinstance(raw.get("characters"), list):
            s.sync_notice = (
                "Выбери героя в PoB2 и нажми Use selected character."
                if raw["characters"]
                else "На аккаунте нет героев PoE 2."
            )
            return None
        raise
    name = display.casefold()
    known = s.snap.get("name", "").casefold()
    if s.snap.get("character_confirmed") and known != name:
        s.sync_notice = "В игре и PoB2 разные герои. Проверь выбор в PoB2."
        return None
    if known == name and s.snap.get("level") and hero["level"] != s.snap["level"]:
        s.sync_notice = "Жду снимок текущего уровня из PoB2."
        return None
    if not re.fullmatch(r"\w{1,64}", name) or s.data.get("pob_target") not in ("", name):
        raise ValueError
    if s.data.get("pob_start_items") != digest(s.items):
        s.sync_notice = "Комплект изменился. Отключи и повтори подключение."
        return None
    # The child's first import starts with no template and no account fields.
    message = {
        "first": True,
        "hero": hero,
        "skill": s.focus_skill,
        "set": s.sheet.get("weapon_set", 1) if not s.stale else 1,
    }
    if s.snap.get("area_id") and isinstance(s.act, int) and 1 <= s.act <= 7:
        message["penalty"] = -10 * (s.act - 1)
    return message, slots, version, (display, identity, hero["level"])


def _cache(s, token):
    if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{64}", token):
        raise ValueError
    return s.home / "hero-builds" / (token + ".xml")


def _store(s, xml):
    token = digest([_owner(s), xml])
    path = _cache(s, token)
    path.parent.mkdir(exist_ok=True, parents=True)
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            part = Path(out.name)
            out.write(xml.encode())
        try:
            part.replace(path)
        finally:
            part.unlink(missing_ok=True)
    if path.read_bytes() != xml.encode():
        raise ValueError
    return token


def _forget(s, old):
    try:
        if old and old != s.player.get(KEY, {}).get("cache"):
            path = _cache(s, old)
            if digest([_owner(s), path.read_bytes().decode()]) == old:
                path.unlink()
    except (OSError, ValueError):
        pass


def _owner(s):
    return digest([s.context[0].casefold(), s.context[1]])


def _fingerprints(items):
    return {k: digest(v) for k, v in items.items()}


def _source_cards(link, slots, exported, *, stamp=None):
    """Prefer the actual character rolls over PoB's editor ranges only with matching evidence."""
    if not link.get("path") or not slots:
        return {}
    try:
        path = Path(link["path"])
        current = equipment_link._snapshot(path)
        if stamp is not None and current != stamp:
            return {}
        _, identity, hero, hashes, _ = _read(path, current)
        if identity != link["identity"] or hashes != slots:
            return {}
    except (OSError, KeyError, TypeError, ValueError, AttributeError, RecursionError):
        return {}
    verified = {}
    for source in hero["equipment"]:
        slot = character_file._slot(source)
        xml = exported.get(slot)
        if not slot or not xml or slot.startswith(("Flask", "Charm")):
            continue
        try:
            card = character_file._card(source, slot, include_mod_lines=True)
        except (TypeError, ValueError):
            continue
        if (
            card["unmet"]
            or not card["item_level"]
            or card["item_level"] != xml["item_level"]
            or not gear.same_roll(xml, card)
            or not card["mod_lines"]
            or sorted(card["mod_lines"]) != sorted(xml["mod_lines"])
            or any(line not in card["mod_lines"] for line in xml.get("unknown_lines", ()))
            or set(xml.get("gaps", ()))
            - {"pob_range", "pob_local", "effect", "no_stats", "kind"}
            - set(card.get("gaps", ()))
        ):
            continue
        verified[slot] = card
    return verified


def _relevel(model, level):
    if model["level"] == level:
        return model
    root = ET.fromstring(model["xml"])
    build = root.find("Build")
    assert build is not None
    build.set("level", str(level))
    build.set("characterLevelAutoMode", "false")
    return dict(model, level=level, xml=ET.tostring(root, encoding="unicode"))


def _binding(s, m, weapon_set, items, path=None):
    if not s.context[0]:
        raise ValueError("Для автозагрузки сначала выбери героя.")
    link = {
        "owner": _owner(s),
        "nodes": sorted(s.known),
        "items": _fingerprints(items),
        "skill": m["skills"][m["main"]],
        "goal": s.fit_goal,
        "set": weapon_set,
        "edits": {},
    }
    if path:
        try:
            name, owner, hero, slots, _ = _read(path, equipment_link._snapshot(path))
            if name != s.context[0].casefold() or hero["level"] != s.level or set(slots) != set(items):
                raise ValueError
        except (
            ValueError,
            TypeError,
            OSError,
            KeyError,
            AttributeError,
            RecursionError,
            IndexError,
        ):
            raise ValueError("Проверь файл PoB2, героя, уровень и слоты.") from None
        link.update(path=str(path), identity=owner, remote=slots)
    link["cache"] = _store(s, m["xml"])
    return link


def enable(s, path=None):
    """Bind the already confirmed build. Never search for characters on the PC."""
    s.require_hero()
    m = s.build_model
    if not m or s.model_changes() != {}:
        raise ValueError("Сначала подтверди свой полный билд PoB2.")
    link = _binding(s, m, m["set"], s.items, path)
    old = s.player.get(KEY)
    s.player[KEY] = link
    if not s.save():
        _revert(s, old)
        _forget(s, link["cache"])
        raise ValueError(s.warning)
    _forget(s, old.get("cache") if isinstance(old, dict) else None)
    s.sync_notice = ""


def _revert(s, old):
    if old is None:
        s.player.pop(KEY, None)
    else:
        s.player[KEY] = old


def stop_managed(s, *, unlink=False):
    previous = dict(s.data)
    old = s.player.get(KEY)
    if unlink:
        s.player.pop(KEY, None)
    for key in (pob_setup.MODE, "pob_owner", "pob_after", "pob_target", "pob_start_items"):
        s.data.pop(key, None)
    s.data["start_pob"] = False
    s.data["pob_later"] = True
    if not s.save():
        s.data = previous
        _revert(s, old)
        return False
    if unlink and old:
        _forget(s, old["cache"])
    s.sync_notice = ""
    try:
        pob_setup.command(s.home, "off")
    except (ValueError, OSError):
        s.warning = "Билд отключён. Проверь паузу Auto snapshot в PoB2."
    return True


def disable(s):
    if s.player.get(KEY, {}).get("managed"):
        return stop_managed(s, unlink=True)
    old = s.player.pop(KEY, None)
    if old is not None and not s.save():
        s.player[KEY] = old
        return False
    if isinstance(old, dict):
        _forget(s, old.get("cache"))
    s.sync_notice = ""
    return True


def restore(s):
    """Restore only in the right profile and never change inventory during startup."""
    s.sync_notice = ""
    link = s.player.get(KEY)
    if not link or s.awaiting_hero or not s.context[0]:
        return
    try:
        if not isinstance(link, dict) or link.get("owner") != _owner(s):
            raise ValueError
        token = link["cache"]
        with _cache(s, token).open("rb") as src:
            raw = src.read(wardrobe_import.MAX_BYTES + 1)
        if digest([_owner(s), raw.decode()]) != token:
            raise ValueError
        model = wardrobe_import.combat_model(raw)
        if not model or model["level"] > s.level or link["set"] not in (1, 2, 3):
            raise ValueError
        if not isinstance(link["edits"], dict) or not isinstance(link["nodes"], list):
            raise TypeError
        if model["skills"].get(model["main"]) != link["skill"]:
            model["main"] = next(k for k, v in model["skills"].items() if v == link["skill"])
        s.attach_build(_relevel(model, s.level), link["set"])
        s.fit_goal = "defence" if link["goal"] == "defence" else "damage"
        m = s.build_model
        # Older caches mixed Atlas events with the hero's own passive IDs.
        m["passives"] = frozenset(filter(character_node, link["nodes"]))
        # A changed slot must be replayed, never silently declared part of the saved XML.
        m["items"] = {
            k: s.items.get(k) if digest(s.items.get(k)) == sig else None for k, sig in link["items"].items()
        }
        # Pre-diagnostic profiles have only the XML interpretation. Refine a copy,
        # never rewrite the inventory on startup or revive a superseded F6 edit.
        legacy = {
            k: v
            for k, v in m["items"].items()
            if v and v.get("partial") and "gaps" not in v and k not in link["edits"]
        }
        if legacy and link.get("version") and link.get("path"):
            exported = wardrobe_import.preview(raw, include_mod_lines=True)["items"]
            resolved = _source_cards(link, link.get("remote"), exported)
            m["verified_cards"] = {
                k: s.catalog.store(card)
                for k, card in resolved.items()
                if k in legacy and gear.same_roll(legacy[k], card)
            }
        for k, v in s.items.items():
            edit = link["edits"].get(k, {})
            if edit.get("item") == digest(v) and isinstance(edit.get("card"), str):
                s._model_cards[id(v)] = (edit["card"], v["stats"])
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        StopIteration,
        RecursionError,
        ET.ParseError,
    ):
        s.attach_build(None, 1)
        s.sync_notice = "Проверь сохранённый билд PoB2. Вещи остались в профиле."


def advance(s):
    m = s.build_model
    if not m or not s.player.get(KEY) or s.awaiting_hero:
        return
    if s.level > m["level"]:
        s.build_model = _relevel(m, s.level)
        s.reset_fit()
    if m["passives"] != frozenset(s.known):
        s._fit_reply = None
        s.sync_notice = WAIT if s.player[KEY].get("path") else NEED_LINK
    elif s.sync_notice in (WAIT, NEED_LINK):
        s.sync_notice = ""


def pending_edit(s, item, stored):
    """Prepare the F6 override in the same profile transaction as the item."""
    link = s.player.get(KEY)
    if not link or not s.build_model:
        return None
    from fitting import model_card

    edits = dict(link["edits"])
    edits[s.slot] = {"item": digest(stored), "card": model_card(item)}
    s.player[KEY] = dict(link, edits=edits)
    return link


def request(s, path, stamp):
    link = s.player[KEY]
    name, identity, hero, slots, version = _read(path, stamp)
    if identity != link["identity"] or name != s.context[0].casefold() or link["owner"] != _owner(s):
        raise ValueError
    if hero["level"] != s.level and (
        s.snap.get("level") or hero["level"] < s.level or not link.get("managed")
    ):
        s.sync_notice = "Уровень в PoB2 и журнале различается. Жду обновление."
        return None
    old = set(filter(character_node, link["nodes"]))
    added, removed = set(s.known) - old, old - set(s.known)
    if stamp[3] < link.get("accepted", 0) or not s.build_model:
        raise ValueError
    m = s.build_model
    auto_floor = FLOOR in m["xml"]
    campaign = auto_floor or (link.get("managed") and s.snap.get("area_id"))
    if campaign and isinstance(s.act, int) and 1 <= s.act <= 7:
        version = digest([version, s.act])
    if version == link.get("version"):
        s.sync_notice = WAIT if added or removed else ""
        return None
    # Never transfer the custom reservation estimate from a different character.
    reward = any("spirit" in str(v).lower() for v in hero["passives"]["quest_stats"])
    q = {
        "hero": hero,
        "template": m["xml"],
        "skill": s.focus_skill,
        "group": m["main"],
        "set": m["set"],
        "added": sorted(added),
        "removed": sorted(removed),
        "reserveFloor": auto_floor,
        "spiritReward": reward,
    }
    if campaign and isinstance(s.act, int) and 1 <= s.act <= 7:
        q["penalty"] = -10 * (s.act - 1)
    return q, slots, version


def apply(s, reply, slots, version, stamp, first=None):
    """Commit a complete, verified server snapshot once. No training or implicit slot guessing."""
    if reply.get("error") == "tree":
        s.sync_notice = WAIT
        return
    if reply.get("error") == "skill":
        s.sync_notice = "PoB2 не нашёл умение с уроном. Проверь камни и активный набор."
        return
    data = wardrobe_import.preview(reply["xml"], include_mod_lines=True, include_model=True)
    model = data["model"]
    if not model:
        raise ValueError
    level = first[2] if first else s.level
    if not first and s.player[KEY].get("managed") and not s.snap.get("level"):
        level = max(s.level, model["level"])
    weapon_set = data["weapon_set"] if first else s.player[KEY]["set"]
    skill = model["skills"][model["main"]] if first else s.focus_skill
    if (
        data["skipped"]
        or set(data["items"]) != set(slots)
        or model["level"] != level
        or data["weapon_set"] != weapon_set
        or model["skills"][model["main"]] != skill
        or any(
            k not in journey.slots_for(v) or not v["identified"] or v["unmet"] or v["level"] > level
            for k, v in data["items"].items()
        )
    ):
        raise ValueError
    if first:
        display, identity, _ = first
        name = display.casefold()
        if s.data.get(pob_setup.MODE) != pob_setup.WAITING:
            raise ValueError
        if not s.snap.get("character_confirmed"):
            if s.data["players"].get(name, {}).get("items") and name != s.context[0].casefold():
                s.sync_notice = "Подтверди сохранённого героя в Waystone."
                return
            s.track.confirm_character(display)
            s.tick()
        if s.context[0].casefold() != name or s.awaiting_hero or (s.snap["level"] and s.level != level):
            raise ValueError
        if s.player.get(KEY) or s.data.get("pob_start_items") != digest(s.items):
            raise ValueError
        link = {
            "path": str(pob_setup.response(s.home)),
            "owner": _owner(s),
            "identity": identity,
            "set": weapon_set,
            "items": {},
            "remote": {},
            "cache": None,
            "managed": True,
        }
        if s.snap.get("area_id") and isinstance(s.act, int) and 1 <= s.act <= 7:
            version = digest([version, s.act])
    else:
        link = s.player[KEY]
    cards = data["items"]
    cards.update(_source_cards(link, slots, cards, stamp=stamp))
    reported = {k: s.catalog.store(v) for k, v in cards.items()}
    merged = dict(reported)
    edits = {}
    # Preserve a newer local F6/undo while PoB2 still reports the previous item.
    for k in () if first else set(s.items) | set(link["items"]):
        if slots.get(k) != link["remote"].get(k):
            continue
        local = s.items.get(k)
        if local is None:
            merged.pop(k, None)
        elif digest(local) != link["items"].get(k) and local != reported.get(k):
            merged[k] = local
            if k in link["edits"]:
                edits[k] = link["edits"][k]
        elif local == reported.get(k):
            merged[k] = local
    changed = merged != s.items
    token = _store(s, model["xml"])
    new = dict(
        link,
        cache=token,
        version=version,
        accepted=stamp[3],
        nodes=sorted(s.known),
        remote=slots,
        items=_fingerprints(reported),
        edits=edits,
        skill=skill,
        goal=s.fit_goal,
    )
    old_level = s.player.get("level")
    old_options = dict(s.data) if first else {}
    if first:
        s.data.update(pob_setup=pob_setup.LINKED, pob_owner=s.context[0])
        for k in ("pob_target", "pob_after", "pob_start_items"):
            s.data.pop(k, None)
    if link.get("managed"):
        s.player["level"] = level
    s.player[KEY] = new
    if not s._save_gear(merged, None):
        if first:
            s.player.pop(KEY, None)
            s.data = old_options
        else:
            s.player[KEY] = link
        if old_level is None:
            s.player.pop("level", None)
        else:
            s.player["level"] = old_level
        _forget(s, token)
        raise ValueError
    _forget(s, link["cache"])
    if changed:
        s.undo = s._learned = s._last_equipped = None
        s._unknown.clear()
    s.refresh()
    restore(s)
    s.reset_fit()


def _current(s):
    return (
        s.data.get(pob_setup.MODE),
        s.context,
        s.level,
        frozenset(s.known),
        id(s.player.get(KEY)),
        id(s.build_model),
        s.focus_skill,
        tuple((k, id(v)) for k, v in s.items.items()),
    )


class Watcher:
    """Debounce the PoB file and run expensive conversion outside Qt, one job at a time."""

    def __init__(self):
        self.observed = self.processed = self.job = None
        self.process = self.pipe = None
        self.deadline = 0
        self.status = ""
        self.last = None

    def close(self):
        if self.pipe:
            self.pipe.close()
        if self.process and self.process.pid:
            if self.process.is_alive():
                self.process.terminate()
            self.process.join(0.3)
            if not self.process.is_alive():
                self.process.close()
        self.pipe = self.process = self.job = None

    def _start(self, s, payload, key):
        raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
        if len(raw) > pob_runtime.MAX_MESSAGE:
            raise ValueError
        ctx = mp.get_context("spawn")
        self.pipe, child = ctx.Pipe()
        self.process = ctx.Process(
            target=pob_runtime.worker,
            args=(child, pob_runtime.directory(s.home)),
            daemon=True,
        )
        try:
            self.process.start()
        finally:
            child.close()
        self.job = (key, raw)
        self.deadline = time.monotonic() + 30

    def _poll(self, s, path):
        stamp = equipment_link._snapshot(path)
        connecting = s.data.get(pob_setup.MODE) == pob_setup.WAITING
        mark = (s.context, s.level, frozenset(s.known), s.act, str(path), stamp)
        if self.job:
            (prior, owner, slots, version, first), raw = self.job
            if prior != mark or owner != _current(s):
                self.close()
                self.processed = None
                return
            assert self.pipe is not None and self.process is not None
            if time.monotonic() > self.deadline:
                raise TimeoutError
            if not self.pipe.poll():
                if not self.process.is_alive():
                    raise EOFError
                return
            reply = json.loads(self.pipe.recv_bytes(pob_runtime.MAX_MESSAGE))
            if raw and reply.get("ready"):
                self.pipe.send_bytes(raw)
                self.job = (self.job[0], None)
                return
            self.close()
            if equipment_link._snapshot(path) != stamp or _current(s) != owner:
                self.processed = None
                return
            apply(s, reply, slots, version, stamp, first)
            self.last = stamp[3]
            return
        if mark == self.processed:
            return
        if mark != self.observed:
            self.observed = mark
            self.processed = None
            return
        self.processed = mark
        pending = _first_request(s, path, stamp) if connecting else request(s, path, stamp)
        if not pending:
            self.last = stamp[3]
            return
        message, slots, version, *initial = pending
        self._start(s, message, (mark, _current(s), slots, version, initial[0] if initial else None))

    def poll(self, s):
        old = (self.status, id(s.build_model))
        link = s.player.get(KEY)
        connecting = s.data.get(pob_setup.MODE) == pob_setup.WAITING
        if not connecting and (
            not isinstance(link, dict) or s.awaiting_hero or not link.get("path") or not s.build_model
        ):
            self.close()
            self.observed = self.processed = self.last = None
            self.status = ""
        else:
            try:
                self._poll(s, pob_setup.response(s.home) if connecting else Path(link["path"]))
            except OSError:
                self.close()
                self.observed = self.processed = None
                s.sync_notice = "" if connecting else "Снимок недоступен. Проверь PoB2 и путь к файлу."
            except (
                ValueError,
                KeyError,
                TypeError,
                IndexError,
                AttributeError,
                RecursionError,
                EOFError,
                RuntimeError,
                ET.ParseError,
            ):
                self.close()
                s.sync_notice = (
                    "Жду полный снимок героя, экипировки и умений из PoB2." if connecting else INVALID
                )
            if self.job:
                self.status = "Обновляю билд из PoB2…"
            elif s.sync_notice:
                self.status = s.sync_notice
            elif s.data.get(pob_setup.MODE) == pob_setup.WAITING:
                self.status = "В PoB2 нажми Authorize with Path of Exile и подтверди вход в браузере."
            elif self.last is None or time.time() - self.last / 1e9 > 300:
                self.status = "Сохранённый билд · для обновлений открой PoB2"
            else:
                self.status = "Снимок PoB2 · " + time.strftime("%H:%M", time.localtime(self.last / 1e9))
        return old != (self.status, id(s.build_model))
