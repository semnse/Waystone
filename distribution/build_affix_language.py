"""Собрать affix_ru.json.gz из проверенных словарей и локального каталога PoB2.

python distribution/build_affix_language.py PATH_TO_CATALOG.JSON.GZ
--data DIR читает локальную копию renderer/public/data вместо загрузки с GitHub.
"""

import argparse
import gzip
import hashlib
import json
import sys
from collections import Counter, defaultdict
from http.client import HTTPException
from pathlib import Path
from urllib.request import HTTPRedirectHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
import affix_language as lang
import mod_source

EE2 = "ea5ef6ea9db83d4248b4e77a8c8f4f6b91f505b5"
POB2 = "868135ae474ee4014a32e3bd6a4a1d7a6e1ad4e9"
URL = f"https://raw.githubusercontent.com/Kvan7/Exiled-Exchange-2/{EE2}/renderer/public/data/"
EXPECTED = {
    "ru/stats.ndjson": "adf9e858dbdc6ca76b20427b39047f7f314dcfa098783e96ae1d18b3ca4d86ae",
    "en/stats.ndjson": "f2f26109a2e0657f8f30e15cd92c35d4106cb6e77f377017275cead3212737b3",
    "ru/items.ndjson": "988b6973ff8008bb905d6c58c80066e3faf18c10912ee998a6bbb910f9bf87a1",
}
# Отдельные новые или изменившиеся формулировки. По русским карточкам
# https://poe2db.tw/ru/Wands и https://poe2db.tw/ru/Gloves, по английским строкам PoB2.
_ADDITIONAL = (
    ("#% more Spell Damage", "На #% больше урона от чар"),
    ("Has # to Evasion Rating per # player levels", "# к уклонению за каждые # уровня игрока"),
    (
        "Has # to maximum Energy Shield per # player levels",
        "# к максимуму энергетического щита за каждые # уровня игрока",
    ),
    ("Adds # to # Fire Damage to Spells", "Добавляет от # до # урона от огня к чарам"),
    ("Adds # to # Cold Damage to Spells", "Добавляет от # до # урона от холода к чарам"),
    ("Adds # to # Lightning Damage to Spells", "Добавляет от # до # урона от молнии к чарам"),
    ("#% less Duration", "На #% меньше длительности"),
)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def source(filename, folder):
    if filename not in EXPECTED:
        raise ValueError("Неизвестный файл словаря.")
    if folder is None:
        url = URL + filename
        try:
            with build_opener(_NoRedirect).open(url, timeout=20) as stream:
                if stream.status != 200 or stream.geturl() != url:
                    raise ValueError("Неожиданный ответ GitHub при загрузке перевода.")
                raw = stream.read(2_000_001)
        except (OSError, HTTPException):
            raise ValueError(f"Не удалось загрузить перевод {filename} с GitHub.") from None
    else:
        with (folder / filename).open("rb") as stream:
            raw = stream.read(2_000_001)
    if hashlib.sha256(raw).hexdigest() != EXPECTED[filename]:
        raise ValueError(f"Не совпадает контрольная сумма {filename}")
    for line in raw.decode("utf-8").splitlines():
        if line.strip():
            yield json.loads(line)


def records(name, folder):
    result = defaultdict(set)
    for row in source(f"{name}/stats.ndjson", folder):
        for stat in row.get("stats", [row]):
            # У одного свойства бывают варианты знака и числа, иногда локали
            # содержат разное число синонимов. Не связываем их по номеру строки.
            for match in stat.get("matchers", []):
                value = match.get("string", "")
                if value and not match.get("oils"):
                    key = (
                        stat.get("id"),
                        stat["ref"],
                        match.get("negate", False),
                        str(match.get("value", "")),
                        tuple(lang.tokens(value)),
                    )
                    result[key].add(value)
    return result


def catalog_lines(data):
    for mod in data["mods"]:
        yield from mod["lines"]
        yield from mod.get("bondedLines", [])
    for values in data["baseImplicits"].values():
        yield from values


def build(data, folder):
    if data.get("commit") != POB2:
        raise ValueError("Требуется закреплённая версия каталога PoB2")
    forms = {lang.shape(line) for line in catalog_lines(data)}
    bases = {
        (row["refName"], row["name"])
        for row in source("ru/items.ndjson", folder)
        if row.get("namespace") == "ITEM" and row.get("refName") in data["bases"] and row.get("name")
    }
    en, ru = records("en", folder), records("ru", folder)
    pairs = {(a, b) for a, b in _ADDITIONAL if lang.shape(a) in forms}
    for key in en.keys() & ru.keys():
        if len(en[key]) != 1 or len(ru[key]) != 1:
            continue
        original = next(iter(en[key]))
        translated = next(iter(ru[key]))
        if lang.shape(original) not in forms:
            continue
        # Не меняем порядок цифр относительно фиксированных чисел в условии.
        if lang.tokens(original) != lang.tokens(translated):
            continue
        pairs.add((lang.template(original), lang.template(translated)))
    # Полная английская форма без перевода тоже допускается при разборе карточки.
    # Её отпечаток нужен только для проверки строки. Исходный текст не восстанавливаем.
    other = {lang.signature(k) for k in forms - {lang.shape(en) for en, _ in pairs}}
    return {
        "source": EE2,
        "pob": POB2,
        "bases": sorted(bases),
        "lines": sorted(pairs),
        "other": sorted(other),
    }


def coverage(data):
    rows = Counter()
    translated = Counter()
    complete = Counter()
    total_lines = 0
    for mod in data["mods"]:
        lines = mod["lines"]
        if not lines:
            continue
        total_lines += len(lines)
        pool = mod["pool"]
        rows[pool] += 1
        ru = [lang.display(line) for line in lines]
        back = [lang.to_english(line) for line in ru]
        for left, right in zip(lines, back, strict=True):
            if lang.tokens(left) != [n.replace(",", ".") for n in lang.tokens(right)]:
                raise ValueError(f"Изменились числа в {mod['id']}.")
        if all(a != b for a, b in zip(lines, ru, strict=True)):
            translated[pool] += 1
            if all(lang.shape(a) == lang.shape(b) for a, b in zip(lines, back, strict=True)):
                complete[pool] += 1
    print("pool: EN→RU / EN→RU→EN / nonempty")
    for pool, n in sorted(rows.items()):
        print(pool, translated[pool], "/", complete[pool], "/", n)
    print("total", sum(translated.values()), "/", sum(complete.values()), "/", sum(rows.values()))
    print("numeric lines checked", total_lines)
    print(
        "bases",
        sum(lang.base_name(lang.display_base(b)) == b and b != lang.display_base(b) for b in data["bases"]),
        "/",
        len(data["bases"]),
    )


def _encode(pairs):
    raw = json.dumps(pairs, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    packed = gzip.compress(raw, compresslevel=9, mtime=0)
    lang.verify(packed)
    return packed


def fetch(catalog_path: Path | bytes) -> bytes:
    """По запросу игрока собрать словарь из трёх закреплённых файлов GitHub, без записи."""
    if isinstance(catalog_path, bytes):
        manifest = mod_source._manifest()
        # До распаковки проверяем точное совпадение с загруженным каталогом PoB2.
        mod_source._checked(catalog_path, manifest["gzip"], "catalog.json.gz")
        data = json.loads(gzip.decompress(catalog_path))
    else:
        if str(catalog_path).startswith(("\\\\", "//")):
            raise ValueError("Нужна локальная копия каталога свойств.")
        data = mod_source.load_catalog(Path(catalog_path))
    return _encode(build(data, None))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("--data", type=Path)
    args = parser.parse_args()
    data = mod_source.load_catalog(args.catalog)
    pairs = build(data, args.data)
    packed = _encode(pairs)
    (ROOT / "affix_ru.json.gz").write_bytes(packed)
    print("sha256", hashlib.sha256(packed).hexdigest(), len(packed), "bytes")
    print(len(pairs["lines"]), "pairs")
    coverage(data)


if __name__ == "__main__":
    main()
