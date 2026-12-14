"""Наблюдение за одним выбранным ответом PoB 2 до конца сессии героя.

Ни привязка, ни обновление предпросмотра не изменяют снаряжение или профиль.
"""

import ctypes
import os
import stat
from pathlib import Path

import character_file

_CHANGED = "Файл изменился. Открой новый предпросмотр и проверь вещи ещё раз."
_LOCAL = "Выбери обычный локальный файл .json без ссылок и сетевых папок."


class _UnsafePath(ValueError):
    pass


def _stamp(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise _UnsafePath(_LOCAL)
    # On Windows 3.13 lstat() exposes creation time as ctime, while fstat()
    # can expose the last metadata change. Compare explicit birth times.
    identity_time = (
        getattr(info, "st_birthtime_ns", info.st_ctime_ns) if os.name == "nt" else info.st_ctime_ns
    )
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, identity_time


def _checked_stat(path: Path):
    info = path.lstat()
    if (
        stat.S_ISLNK(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise _UnsafePath(_LOCAL)
    return info


def _snapshot(path: Path):
    # Проверять компоненты от корня, чтобы не перейти через ссылку в родительской папке.
    if (
        not isinstance(path, Path)
        or not path.is_absolute()
        or str(path).startswith(("//", "\\\\"))
        or path.suffix.casefold() != ".json"
        or any(part == ".." or ":" in part for part in path.parts[1:])
    ):
        raise _UnsafePath(_LOCAL)
    # У сетевого диска тоже может быть буква. Разрешены локальные, съёмные и RAM-диски.
    if os.name == "nt" and (
        os.path.isreserved(path) or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6)
    ):
        raise _UnsafePath(_LOCAL)
    for part in reversed(path.parents):
        _checked_stat(part)
    return _stamp(_checked_stat(path))


def read_stable(path, expected):
    if not 0 < expected[2] <= character_file.MAX_BYTES:
        raise ValueError("Выбранный файл пуст или слишком велик.")
    with path.open("rb") as stream:
        if _stamp(os.fstat(stream.fileno())) != expected:
            raise ValueError(_CHANGED)
        raw = stream.read(character_file.MAX_BYTES + 1)
        if len(raw) != expected[2] or _stamp(os.fstat(stream.fileno())) != expected:
            raise ValueError(_CHANGED)
    if _snapshot(path) != expected:
        raise ValueError(_CHANGED)
    return raw


def _read(path, expected, rich=False):
    return character_file.preview(read_stable(path, expected), include_mod_lines=rich)


class EquipmentLink:
    """GUI вызывает bind при подтверждении, poll по таймеру и clear при отключении."""

    def __init__(self):
        self.path: Path | None = None
        self.pending: dict | None = None
        self._context: tuple = ()
        self._league = ""
        self._level = 0
        self._accepted: dict = {}
        self._rich = False
        self._observed: tuple | None = None
        self._processed: tuple | None = None

    def clear(self) -> None:
        self.path = self.pending = None
        self._context = ()
        self._league = ""
        self._level = 0
        self._accepted = {}
        self._rich = False
        self._processed = self._observed = None

    def _matches(self, data, context):
        return (
            isinstance(context, tuple)
            and bool(context)
            and isinstance(context[0], str)
            and data["name"].casefold() == context[0].casefold()
            and bool(data["league"])
            and (
                context != self._context or (data["league"] == self._league and data["level"] >= self._level)
            )
        )

    def bind(self, path: Path, data: dict, context: tuple) -> None:
        """Перед применением повторно сверить именно тот комплект, который видел игрок."""
        if self._context != context:
            self.clear()
        try:
            stamp = _snapshot(path)
            rich = (
                isinstance(data, dict)
                and isinstance(data.get("items"), dict)
                and any(isinstance(card, dict) and "mod_lines" in card for card in data["items"].values())
            )
            current = _read(path, stamp, rich)
        except OSError:
            raise ValueError("Не удалось проверить файл. Открой его ещё раз.") from None
        if current != data:
            raise ValueError(_CHANGED)
        if not self._matches(current, context):
            raise ValueError("Проверь героя, лигу и уровень. Для привязки нужен свежий ответ того же героя.")
        self.path = path
        self.pending = None
        self._context = context
        self._league = current["league"]
        self._level = current["level"]
        self._accepted = current["items"]
        self._rich = rich
        self._observed = self._processed = stamp

    def poll(self, context: tuple) -> bool:
        """True только при появлении или снятии предложения. Ошибки экспорта не мешают игре."""
        had_pending = self.pending is not None
        if self.path is None or context != self._context:
            self.clear()
            return had_pending
        try:
            stamp = _snapshot(self.path)
            if stamp == self._processed:
                return False
            if stamp != self._observed:
                # PoB открывает файл на запись с усечением. Сначала дождаться
                # двух последовательных наблюдений одинаковой версии файла.
                self._observed = stamp
                self._processed = None
                self.pending = None
                return had_pending
            self._processed = stamp
            candidate = _read(self.path, stamp, self._rich)
        except _UnsafePath:
            self.clear()
            return had_pending
        except OSError:
            # Короткое отсутствие файла допустимо при атомарной замене.
            self._observed = self._processed = self.pending = None
            return had_pending
        except ValueError:
            # Список героев, ошибка API или неполный JSON. Не читать ту же версию снова.
            self.pending = None
            return had_pending
        if not self._matches(candidate, context):
            return False
        self._level = candidate["level"]
        if candidate["items"] == self._accepted:
            return False
        self.pending = candidate
        return True
