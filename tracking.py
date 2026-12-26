"""Read-only PoE 2 Client.txt tracker. No chat, file contents or profiles are persisted."""

import os
import re
from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path

from atlas_ids import CLIENT_IDS


def _steam_roots():
    if os.name != "nt":
        return
    import winreg

    for hive, key, value in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
    ):
        try:
            with winreg.OpenKey(hive, key) as handle:
                path = winreg.QueryValueEx(handle, value)[0]
            if isinstance(path, str) and Path(path).is_absolute():
                yield Path(path)
        except OSError:
            continue


def _game_dirs():
    steam = set(_steam_roots())
    for env, default in (
        ("ProgramFiles(x86)", "C:/Program Files (x86)"),
        ("ProgramFiles", "C:/Program Files"),
    ):
        root = Path(os.environ.get(env) or default)
        steam.add(root / "Steam")
        yield root / "Grinding Gear Games" / "Path of Exile 2"
        yield root / "Path of Exile 2"

    libraries = set(steam)
    for root in steam:
        try:
            vdf = (root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            continue
        for entry in re.findall(r'^\s*"(?:path|\d+)"\s+"([^"\r\n]+)"', vdf, re.MULTILINE | re.IGNORECASE):
            folder = Path(entry.replace("\\\\", "\\"))
            if folder.is_absolute():
                libraries.add(folder)
    for library in libraries:
        yield library / "steamapps" / "common" / "Path of Exile 2"


def discover_log() -> Path | None:
    """Prefer the most recently written client log across local installations."""
    newest, best_time = None, -1
    for folder in _game_dirs():
        candidate = folder / "logs" / "Client.txt"
        try:
            if candidate.is_file() and (modified := candidate.stat().st_mtime_ns) > best_time:
                newest, best_time = candidate, modified
        except (OSError, ValueError):
            continue
    return newest


_DATE = r"(\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2})"
_OPEN = re.compile(_DATE + r" \*{5} LOG FILE OPENING \*{5}")
_HEADER = re.compile(_DATE + r" \d+ [0-9a-fA-F]+ \[(INFO|DEBUG) Client (\d+)\] (.+)")
_LOGIN = re.compile(r"Connected to [\w.-]+\.login\.pathofexile2\.com in \d+ms\.")
_LEVEL = re.compile(r": (\w{1,64}) \(([\w'’ -]{1,64})\) is now level ([1-9]\d?|100)\.?")
_SKILL = re.compile(r"Successfully (un)?allocated passive skill id: ([\w.+-]{1,160}), name: (.{1,160})")


def character_node(key):
    """Exclude core Atlas and Genesis crafting trees, including legacy caches."""
    return key not in CLIENT_IDS and not (isinstance(key, str) and key.startswith("BrequelTree"))


_AREA = re.compile(r'Generating level (\d{1,3}) area "([\w./-]{1,160})" with seed \d+')
_LOADED = re.compile(r"\[LOADING SCREEN\] \((.{1,160})\) Duration = [\d.]+ seconds?")
_SCENE = re.compile(r"\[SCENE\] Set Source \[([^\[\]]{1,160})\]")
_ENTER = re.compile(r": You have entered (.{1,160})\.")
_REWARD = re.compile(
    r": You have received [+-]?\d{1,3}%? (?:to )?(?:(?:Weapon Set )?Passive Skill Points?"
    r"|(?:Maximum )?(?:Spirit|Life|Mana)|(?:Fire|Cold|Lightning|Chaos|Elemental) Resistance)\."
)


@dataclass
class _Profile:
    name: str = ""
    level: int = 0
    character_class: str = ""
    incarnation: str = ""
    passives: dict[str, str] = field(default_factory=dict)
    visited: dict[str, None] = field(default_factory=dict)
    area_ids: dict[str, None] = field(default_factory=dict)
    rewards: list[str] = field(default_factory=list)

    def apply(self, kind, key, value):
        if kind == "visit":
            self.visited.pop(key, None)
            self.visited[key] = None
            if value:
                self.area_ids[value] = None
        elif kind == "reward":
            self.rewards.append(f"{key} · {value}")
        elif value is None:
            self.passives.pop(key, None)
        else:
            self.passives[key] = value

    def copy(self):
        return replace(
            self,
            passives=self.passives.copy(),
            visited=self.visited.copy(),
            area_ids=self.area_ids.copy(),
            rewards=self.rewards.copy(),
        )


class Tracker:
    """Call poll() once a second. History is newest first. A fresh process replays the log."""

    def __init__(self, path: str | Path | None):
        self.path = Path(path) if path else None
        self.linked_heroes: set[str] = set()
        self._reset()

    def _reset(self):
        self._identity = None
        self._offset = 0
        self._checkpoint = None
        self._mtime = 0
        self._profiles = {}
        # Account/league context is absent from these messages. Never assign
        # them to the last hero, or send them to PoB as character passives.
        self._atlas: dict[int, tuple[bool, str]] = {}
        self._profile = _Profile()
        self._pending = []
        self._confirmed = self._manual = False
        self._history = deque(maxlen=10)
        self._last = ""
        self._start_session("")

    def _start_session(self, pid):
        if self._manual:
            self._apply_pending(self._profile)
        self._pending.clear()
        self._manual = self._confirmed = False
        self._pid = pid
        # Distinguish successive logins, even in one client PID and the same second.
        self._session_start = self._offset
        self._online = None
        self._zone = self._area_id = ""
        self._area_level = 0
        self._await_zone = False

    def _apply_pending(self, profile):
        for event in self._pending:
            profile.apply(*event)

    def _change(self, kind, key, value=None):
        if self._confirmed:
            self._profile.apply(kind, key, value)
        else:
            self._pending.append((kind, key, value))

    def confirm_character(self, name: str) -> None:
        """Assign this session's pending changes in memory until a level-up or new login."""
        name = name.strip()
        if not re.fullmatch(r"\w{1,64}", name):
            raise ValueError("Укажи имя персонажа из игры.")
        key = name.casefold()
        if self._confirmed:
            if key != self._profile.name.casefold():
                raise ValueError("В этом сеансе журнал уже подтвердил другого персонажа.")
            return
        self._profile = self._profiles.setdefault(key, _Profile(name))
        # Preview pending changes. A later level event can correct a mistaken selection.
        self._manual = True

    def _record(self, stamp, message):
        self._last = stamp
        self._history.appendleft(f"{stamp[-8:]} · {message}")

    def _level_up(self, stamp, name, character_class, level):
        key = name.casefold()
        # A party member's level-up has exactly the same log format as our own.
        # Protect the linked character only after identification in this login.
        # A new login, log rotation or client PID resets both confirmation flags.
        current = self._profile.name.casefold()
        if (self._confirmed or self._manual) and current != key:
            incarnation = self._profile.incarnation
            linked = current + ("#" + incarnation if incarnation else "")
            if linked in self.linked_heroes:
                return
        profile = self._profiles.setdefault(key, _Profile(name))
        if level < profile.level:
            # Use the first lower level's log time so replay selects the same fresh profile.
            self._profiles[key] = profile = _Profile(name, incarnation=stamp)
        self._profile = profile
        profile.name, profile.level, profile.character_class = name, level, character_class
        self._apply_pending(profile)
        self._pending.clear()
        self._manual, self._confirmed = False, True
        self._record(stamp, f"Уровень {level} · {character_class}")

    def _consume(self, line):
        if match := _OPEN.fullmatch(line):
            self._start_session("")
            self._last = match[1]
            return
        match = _HEADER.fullmatch(line)
        if not match:
            return
        stamp, kind, pid, body = match.groups()
        # Chat shares the INFO channel with level notifications. Only match the entire
        # system message, never an embedded phrase or a player-prefixed message.
        if not body.isprintable() or not body.startswith(
            (
                ": ",
                "Successfully ",
                "Generating level ",
                "[LOADING SCREEN] ",
                "[SCENE] ",
                "Connected to ",
                "Closing game gracefully",
            )
        ):
            return
        if self._pid and self._pid != pid:
            self._start_session(pid)
        self._pid = pid
        if kind == "DEBUG":
            if match := _AREA.fullmatch(body):
                self._area_level, self._area_id = int(match[1]), match[2]
                self._zone, self._await_zone = "", True
                self._last, self._online = stamp, None
            return
        if _LOGIN.fullmatch(body):
            self._start_session(pid)
            self._last = stamp
        elif body == "Closing game gracefully":
            self._online = False
            self._record(stamp, "Игра закрыта")
        elif match := _LEVEL.fullmatch(body):
            self._online = None
            self._level_up(stamp, match[1], match[2], int(match[3]))
        elif match := _SKILL.fullmatch(body):
            refund, key, label = match.groups()
            if key in CLIENT_IDS:
                self._atlas[CLIENT_IDS[key]] = (not refund, stamp)
                self._record(stamp, ("Атлас · снят " if refund else "Атлас · взят ") + label)
                return
            if not character_node(key):
                return
            self._change("skill", key, None if refund else label)
            action = "Снят узел" if refund else "Взят узел"
            self._record(stamp, f"{action} «{label}»")
        elif _REWARD.fullmatch(body):
            self._change("reward", self._zone or self._area_id or "Зона неизвестна", body[2:])
            self._record(stamp, f"Награда · {body[2:]}")
        elif (match := _LOADED.fullmatch(body) or _ENTER.fullmatch(body)) or (
            (match := _SCENE.fullmatch(body))
            and match[1] not in ("(null)", "(unknown)", "Atlas", "Атлас")
            and not re.fullmatch(r"Act \d+", match[1])
        ):
            self._set_zone(stamp, match[1])

    def _set_zone(self, stamp, zone):
        if not self._await_zone:
            if self._zone == zone:
                return
            # The log may start at a loading screen, or lack the matching DEBUG line.
            self._area_level, self._area_id = 0, ""
        self._zone, self._await_zone = zone, False
        self._change("visit", zone, self._area_id)
        detail = f" · ур. {self._area_level}" if self._area_level else ""
        self._record(stamp, f"Зона · {zone}{detail}")

    def _snapshot(self, error=""):
        profile = self._profile.copy()
        if self._manual:
            self._apply_pending(profile)
        return {
            "name": profile.name,
            "incarnation": profile.incarnation,
            "session_start": self._session_start,
            "level": profile.level,
            "character_class": profile.character_class,
            "character_confirmed": self._confirmed or self._manual,
            "pending_count": 0 if self._manual else sum(e[0] == "skill" for e in self._pending),
            "zone": self._zone,
            "area_id": self._area_id,
            "area_level": self._area_level,
            "passives": profile.passives,
            "atlas_log": self._atlas.copy() if not error else {},
            "visited": list(profile.visited),
            "area_ids": list(profile.area_ids),
            "rewards": profile.rewards,
            "last_event": self._last,
            "online": None if error else self._online,
            "error": error,
            "history": list(self._history),
        }

    def _fingerprint(self, stream):
        # Check the boundary before the cursor for truncate-and-regrow. Keep no raw bytes.
        size = min(self._offset, 256)
        stream.seek(self._offset - size)
        return hash(stream.read(size))

    def _read(self, stream):
        info = os.fstat(stream.fileno())
        identity = (info.st_dev, info.st_ino)
        if (
            self._identity != identity
            or info.st_size < self._offset
            or (
                self._offset
                and (
                    self._fingerprint(stream) != self._checkpoint
                    or (info.st_size == self._offset and info.st_mtime_ns != self._mtime)
                )
            )
        ):
            self._reset()
        self._identity, self._mtime = identity, info.st_mtime_ns
        if self._offset == info.st_size:
            return
        stream.seek(self._offset)
        # Leave an incomplete line on disk, including a possible partial UTF-8 character.
        while self._offset < info.st_size:
            raw = stream.readline(info.st_size - self._offset)
            if not raw.endswith(b"\n"):
                break
            self._offset += len(raw)
            if len(raw) > 4096:
                continue
            try:
                line = raw.rstrip(b"\r\n").decode("utf-8-sig")
            except UnicodeDecodeError:
                continue
            self._consume(line)
        self._checkpoint = self._fingerprint(stream)

    def poll(self) -> dict:
        """Read completed lines only. Keep the last snapshot with an error when unavailable."""
        if self.path is None:
            self.path = discover_log()
        if self.path is None:
            return self._snapshot("Не найден Client.txt. Укажи журнал Path of Exile 2.")
        try:
            with self.path.open("rb") as stream:
                self._read(stream)
        except FileNotFoundError:
            return self._snapshot("Client.txt недоступен. Жду появления файла.")
        except (OSError, ValueError):
            return self._snapshot("Не удалось прочитать Client.txt. Проверь путь и доступ к файлу.")
        return self._snapshot()
