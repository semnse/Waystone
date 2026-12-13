"""Сборка каталога PoB 2 из проверенных таблиц данных. Lua не выполняется.

Источник: PathOfBuildingCommunity/PathOfBuilding-PoE2, src/Data. Item data
(c) Grinding Gear Games. Правила: src/Modules/Data.lua, src/Classes/Item.lua.
"""

import gzip
import hashlib
import io
import json
import re
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from pathlib import Path
from urllib.request import Request, urlopen

COMMIT = "868135ae474ee4014a32e3bd6a4a1d7a6e1ad4e9"
VERSION = "0.25.0"
CATALOG_NAME = "catalog.json.gz"
MANIFEST_PATH = Path(__file__).with_name("mod_manifest.json")
_MANIFEST_SHA = "41bd84fc4566c0b1dc8c7a546929f35107ad44b85e83fdd7cf774b4d6f001ace"
_ORIGIN = f"https://raw.githubusercontent.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/{COMMIT}/src/Data/"
_POOLS = {
    "ModItem.lua": "item",
    "ModFlask.lua": "flask",
    "ModCharm.lua": "charm",
    "ModJewel.lua": "jewel",
    "ModRunes.lua": "rune",
    "ModCorrupted.lua": "corrupted",
    "ModVeiled.lua": "veiled",
    "ModItemExclusive.lua": "exclusive",
    "ModAssassinCoin.lua": "coin",
    "ModIncursionLimb.lua": "incursion",
}
_TOKEN = re.compile(r'--[^\n]*|"(?:[^"\\\n\r]|\\["\\ntbrf/])*"|[A-Za-z_]\w*|-?\d+(?:\.\d+)?|\S')


class _Tables:
    """Только константы и таблицы внутри двух известных оболочек генератора PoB."""

    def __init__(self, raw):
        if len(raw) > 3_000_000:
            raise ValueError("Слишком большая таблица.")
        self.tokens = (m[0] for m in _TOKEN.finditer(raw.decode("utf-8")) if not m[0].startswith("--"))
        self.token = next(self.tokens, "")
        self.left = 800_000

    def pop(self, expected=None):
        value = self.token
        self.left -= 1
        if not value or self.left < 0 or (expected and expected != value):
            raise ValueError("Неизвестная структура таблицы PoB.")
        self.token = next(self.tokens, "")
        return value

    def atom(self):
        value = self.pop()
        if value.startswith('"') and len(value) >= 2:
            return json.loads(value) if "\\" in value else value[1:-1]
        if value in ("true", "false"):
            return value == "true"
        if value[0] in "-0123456789" and len(value) <= 24:
            return float(value) if "." in value else int(value)
        raise ValueError("Ожидалось строковое, числовое или логическое значение.")

    def table(self, depth=0, parent=None):
        if depth > 8:
            raise ValueError("Слишком сложная вложенность таблиц.")
        self.pop("{")
        entries = {}
        position = 0
        while self.token != "}":
            if self.token == "[":
                self.pop()
                key = self.atom()
                self.pop("]")
                self.pop("=")
            elif self.token.isidentifier() and self.token not in ("true", "false"):
                key = self.pop()
                self.pop("=")
            else:
                position += 1
                key = position
            # Bases/crossbow.lua:250 повторяет LightningMax. Урон баз в каталог
            # не переносим. Сохраняем семантику последней записи только здесь.
            if key in entries and (parent, key) != ("weapon", "LightningMax"):
                raise ValueError("Повтор ключа в таблице данных.")
            entries[key] = self.table(depth + 1, key) if self.token == "{" else self.atom()
            if self.token != "}":
                self.pop(",")
        self.pop("}")
        return entries

    def parse(self, bases=False):
        self.pop("return")
        if bases:
            for token in ("function", "(", "itemBases", ")"):
                self.pop(token)
            data = {}
            while self.token == "itemBases":
                self.pop()
                self.pop("[")
                key = self.atom()
                if not isinstance(key, str) or key in data:
                    raise ValueError("Неизвестный или повторный ключ базы.")
                self.pop("]")
                self.pop("=")
                data[key] = self.table()
            self.pop("end")
        else:
            data = self.table()
        if self.token:
            raise ValueError("Лишние данные после таблицы.")
        return data


def _array(row):
    return [v for k, v in row.items() if type(k) is int]


def _mod(key, pool, row):
    result = {
        "id": key,
        "pool": pool,
        "type": row.get("type", ""),
        "affix": row["affix"],
        "lines": _array(row),
        "group": row["group"],
        "level": row["level"],
    }
    for field in ("statOrder", "weightKey", "weightVal", "modTags"):
        result[field] = _array(row[field])
    for field in ("weightMultiplierKey", "weightMultiplierVal", "tags"):
        if field in row:
            result[field] = _array(row[field])
    for field in ("nodeType", "unscalable"):
        if field in row:
            result[field] = row[field]
    if len(result["weightKey"]) != len(result["weightVal"]):
        raise ValueError("Число ключей и весов не совпадает.")
    # Modules/Data.lua:753. Не заменять исходные строки исправленным отображением.
    if pool in {"jewel", "veiled"} and ("JewelRadius" in key or "AbyssModRadiusJewel" in key):
        prefix = {1: "Small", 2: "Notable"}.get(row.get("nodeType"))
        if prefix and result["lines"]:
            display = result["lines"].copy()
            display[0] = prefix + " Passive Skills in Radius also grant " + display[0]
            result["displayLines"] = display
    return result


def _rune(name, slot, row):
    bonded = row.get("bonded", {})
    result = {
        "id": f"{name}::{slot}",
        "pool": "rune",
        "slot": slot,
        "group": name,
        "affix": "",
        "type": row["type"],
        "level": row["levelReq"],
        "lines": _array(row),
        "statOrder": _array(row.get("statOrder", {})),
        "bondedLines": _array(bonded),
        "bondedStatOrder": _array(bonded.get("statOrder", {})),
        "weightKey": [],
        "weightVal": [],
        "modTags": [],
    }
    for key, value in row.items():
        if isinstance(key, str) and not isinstance(value, dict):
            result[key] = value
    return result


def _base(key, row):
    tags = [tag for tag, applies in row["tags"].items() if applies]
    kind = row["type"]
    sub = row.get("subType", "")
    # Item.lua:GetSocketedAugmentTypes. Это типы слотов рун, не веса аффиксов.
    broad = ""
    if "weapon" in row:
        broad = "weapon"
    elif "armour" in row:
        broad = "armour"
    elif {"wand", "staff", "sceptre"}.intersection(tags):
        broad = "caster"
    specific = kind.lower()
    if sub.lower() == "warstaff":
        specific = "quarterstaff"
    elif specific == "shield":
        specific = {
            "armour": "tower shield",
            "evasion": "buckler",
            "armour/evasion": "targe",
            "armour/energy shield": "crest shield",
        }.get(sub.lower(), specific)
    return {
        "id": key,
        "type": kind,
        "subType": sub,
        "tags": tags,
        "level": row["req"].get("level", 1),
        "hidden": row.get("hidden", False),
        "implicit": row.get("implicit", "").splitlines(),
        "implicitModTypes": [_array(group) for group in _array(row["implicitModTypes"])],
        "runeSlots": [s for s in (broad, specific) if s],
    }


def _compile(sources):
    mods = []
    for filename, pool in _POOLS.items():
        rows = _Tables(sources[filename]).parse()
        for key, row in rows.items():
            if pool == "rune":
                mods.extend(_rune(key, slot, val) for slot, val in row.items())
            else:
                mods.append(_mod(key, pool, row))
    variants = {}
    for filename in sorted(sources):
        if filename.startswith("Bases/"):
            for key, row in _Tables(sources[filename]).parse(bases=True).items():
                variants.setdefault(row["name"], []).append(_base(key, row))
    bases, implicits = {}, {}
    for name, matches in variants.items():
        # Modules/Data.lua:1184. Не объединять теги одноимённых баз.
        matches.sort(key=lambda b: (b["hidden"], b["level"], b["id"]))
        bases[name] = matches[0]["tags"]
        implicits[name] = list(dict.fromkeys(line for b in matches for line in b["implicit"]))
    return {
        "version": VERSION,
        "commit": COMMIT,
        "mods": mods,
        "bases": bases,
        "baseVariants": variants,
        "baseImplicits": implicits,
        "renamedBases": _Tables(sources["RenamedBases_1_0.lua"]).parse(),
        "essences": _Tables(sources["Essence.lua"]).parse(),
    }


def _encode(data):
    raw = json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, compresslevel=6) as stream:
        stream.write(raw)
    return raw, buf.getvalue()


def spawn_weight(mod: dict, tags, include_tags=(), exclude_tags=()) -> float:
    """Только сопоставление тегов Item.lua:GetModSpawnWeight. Не вероятность выпадения."""
    weight = 0
    for key, value in zip(mod["weightKey"], mod["weightVal"], strict=True):
        if key in tags or (key in include_tags and key not in exclude_tags):
            weight = value
            break
    for key, value in zip(
        mod.get("weightMultiplierKey", ()), mod.get("weightMultiplierVal", ()), strict=True
    ):
        if key not in exclude_tags and (key in tags or key in include_tags):
            weight *= value / 100
            break
    return weight


def eligible_bases(catalog: dict, mod: dict, item_level: int | None = None) -> list[str]:
    """Совместимые по пулу и тегам основы для обычных аффиксов, без условий крафта.

    Если имени соответствуют разные базы, требуем совпадения для всех.
    Пустой список у специальных пулов не означает запрет особого способа получения.
    """
    pools = {"Flask": "flask", "Charm": "charm", "Jewel": "jewel", "Prospero's Coin": "coin"}
    if mod["pool"] not in {"item", "flask", "charm", "jewel", "coin"}:
        return []
    if item_level is not None and item_level < mod["level"]:
        return []
    return [
        name
        for name, variants in catalog["baseVariants"].items()
        if variants
        and all(
            pools.get(v["type"], "item") == mod["pool"] and spawn_weight(mod, v["tags"]) > 0 for v in variants
        )
    ]


def _manifest():
    try:
        with MANIFEST_PATH.open("rb") as file:
            raw = file.read(32769).replace(b"\r\n", b"\n")
    except OSError:
        raise ValueError("Не найден список контрольных сумм свойств. Проверь установку Waystone.") from None
    if hashlib.sha256(raw).hexdigest() != _MANIFEST_SHA:
        raise ValueError("Список контрольных сумм свойств повреждён. Проверь установку Waystone.")
    return json.loads(raw)


def _checked(raw, spec, name):
    if len(raw) != spec["size"] or hashlib.sha256(raw).hexdigest() != spec["sha256"]:
        raise ValueError(f"Размер или контрольная сумма не совпали для {name}.")
    return raw


def _read(path, spec):
    try:
        with path.open("rb") as file:
            data = file.read(spec["size"] + 1)
    except OSError:
        raise ValueError(f"Не удалось прочитать файл {path.name}.") from None
    return _checked(data, spec, path.name)


def load_catalog(path: Path) -> dict:
    """Прочитать закреплённую версию без доступа к сети и без исполнения содержимого."""
    specs = _manifest()
    compressed = _read(Path(path), specs["gzip"])
    with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
        raw = stream.read(specs["catalog"]["size"] + 1)
    return json.loads(_checked(raw, specs["catalog"], CATALOG_NAME))


def _publish(sources, destination, specs):
    data = _compile(sources)
    raw, compressed = _encode(data)
    _checked(raw, specs["catalog"], CATALOG_NAME)
    _checked(compressed, specs["gzip"], CATALOG_NAME)
    # Публикуем только полностью проверенный файл. На ошибке остаётся предыдущий.
    path = Path(destination)
    temp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".catalog-", delete=False) as file:
            temp = Path(file.name)
            file.write(compressed)
        _read(temp, specs["gzip"])
        temp.replace(path)
    except OSError:
        raise ValueError("Не удалось сохранить каталог свойств. Проверь доступ к папке Waystone.") from None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return data


def build_catalog(source_dir: Path, destination: Path) -> dict:
    """Повторная сборка из локальной копии src/Data с подкаталогом Bases."""
    specs = _manifest()
    sources = {key: _read(Path(source_dir) / key, spec) for key, spec in specs["files"].items()}
    return _publish(sources, destination, specs)


def _download(entry):
    key, spec = entry
    url = _ORIGIN + key
    request = Request(url, headers={"User-Agent": "Waystone/2.0", "Accept-Encoding": "identity"})
    try:
        with urlopen(request, timeout=20) as response:
            if response.status != 200 or response.geturl() != url:
                raise ValueError(f"Неожиданный ответ при загрузке {key}.")
            data = response.read(spec["size"] + 1)
    except (OSError, HTTPException):
        raise ValueError(f"Не удалось получить {key} с GitHub. Проверь подключение.") from None
    return key, _checked(data, spec, key)


def download_catalog(destination: Path, progress: Callable[[int, int], None] | None = None) -> dict:
    """По запросу игрока скачать проверяемые файлы в память и собрать каталог.

    Блокирующая операция. Вызовы progress(готово, всего) идут в вызывающем потоке.
    """
    specs = _manifest()
    files = specs["files"]
    sources = {}
    with ThreadPoolExecutor(max_workers=5) as workers:
        for key, data in workers.map(_download, files.items()):
            sources[key] = data
            if progress:
                progress(len(sources), len(files))
    return _publish(sources, destination, specs)
