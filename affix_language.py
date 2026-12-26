"""Локализация строк PoE 2 по полному шаблону. Без сетевых запросов.

Пары из affix_ru.json.gz готовит distribution/build_affix_language.py.
Справочник не определяет тир, диапазон и применимость мода.
"""

import hashlib
import json
import re
import zlib
from functools import cache
from pathlib import Path

FILENAME = "affix_ru.json.gz"
_RAW_BYTES = 404777
_RAW_SHA256 = "41969ed8e0a87326aa06bcc8c73a1c59e2b955d7a3429b6f9b382c26d9943760"
_MAX_PACKED = 512 * 1024
_INVALID = "Словарь переводов свойств повреждён или относится к другой версии."
_selected = None

_NUM = r"\d{1,10}(?:[.,]\d{1,6})?"
_RANGE = rf"\([+-]?{_NUM}(?:-[+-]?{_NUM})?\)"
_TOKEN = re.compile(rf"[+-]?(?:#|{_NUM}(?:{_RANGE})?|{_RANGE})")
_TYPOGRAPHY = str.maketrans("–—−’", "---'")
_MARKUP = re.compile(r"\[(?:[^\[\]|]*\|)?([^\[\]|]+)\]")
_ADDED_RANGE = re.compile(r"^(adds|добавляет)(?: от)? (\d{1,6}) *- *(\d{1,6}) ", re.IGNORECASE)


def normalized(line: str) -> str:
    line = _MARKUP.sub(r"\1", line).translate(_TYPOGRAPHY)
    line = " ".join(line.split())
    if match := _ADDED_RANGE.match(line):
        phrase = "Adds {} to {} " if match[1].lower() == "adds" else "Добавляет от {} до {} "
        return phrase.format(match[2], match[3]) + line[match.end() :]
    return line


def shape(line: str) -> str:
    """Ключ полного шаблона. Сохраняем слова условий и все знаки процентов."""
    return _TOKEN.sub("#", normalized(line)).casefold().replace("ё", "е")


def tokens(line: str) -> list[str]:
    return _TOKEN.findall(normalized(line))


def template(line: str) -> str:
    return _TOKEN.sub("#", normalized(line))


def _one_to_one(pairs):
    index = {}
    for source, target in pairs:
        if source not in index:
            index[source] = target
        elif index[source].casefold() != target.casefold():
            index[source] = ""
    return {k: v for k, v in index.items() if v}


def verify(packed: bytes) -> dict:
    """Проверять данные до разбора. Не зависеть от метки времени или версии gzip."""
    if not 0 < len(packed) <= _MAX_PACKED:
        raise ValueError(_INVALID)
    try:
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
        raw = decoder.decompress(packed, _RAW_BYTES + 1)
    except zlib.error:
        raise ValueError(_INVALID) from None
    if (
        not decoder.eof
        or decoder.unused_data
        or len(raw) != _RAW_BYTES
        or hashlib.sha256(raw).hexdigest() != _RAW_SHA256
    ):
        raise ValueError(_INVALID)
    return json.loads(raw)


def _read(path: Path) -> dict:
    if str(path).startswith(("\\\\", "//")):
        raise ValueError("Выбери локальный словарь Waystone.")
    with path.open("rb") as stream:
        return verify(stream.read(_MAX_PACKED + 1))


def use_file(path: Path | None) -> None:
    """Явно подключить проверенный словарь или вернуться к встроенному, если он есть."""
    global _selected
    data = _read(Path(path)) if path is not None else None
    _selected = data
    _tables.cache_clear()


@cache
def _tables():
    try:
        data = _selected if _selected is not None else _read(Path(__file__).with_name(FILENAME))
        lines = data["lines"]
        bases = data["bases"]
        russian = _one_to_one((shape(ru), en) for en, ru in lines)
        english = _one_to_one((shape(en), ru) for en, ru in lines)
        known = {shape(line) for pair in lines for line in pair}
        # Старые и новые локализации меняют эти слова местами. Синоним
        # допустим только для полной строки без конкурирующего перевода.
        for key, value in list(russian.items()):
            for left, right in (("повышение", "увеличение"), ("снижение", "уменьшение")):
                for a, b in ((left, right), (right, left)):
                    if key.startswith(f"#% {a} "):
                        alternate = key.replace(a, b, 1)
                        if alternate not in known:
                            russian[alternate] = value
            if key.startswith("# к уровню всех камней умений"):
                alternate = key.replace("камней умений", "умений", 1)
                if alternate not in known:
                    russian[alternate] = value
        return (
            russian,
            english,
            _one_to_one((ru.casefold().replace("ё", "е"), en) for en, ru in bases),
            _one_to_one((en.casefold(), ru) for en, ru in bases),
            frozenset(data.get("other", ()))
            | {signature(k) for k in known if k not in russian and k not in english},
        )
    except (OSError, ValueError):
        return {}, {}, {}, {}, frozenset()


def _translate(line: str, index: dict, *, english: bool) -> str:
    target = index.get(shape(line))
    if not target:
        return line
    values = tokens(line)
    if len(values) != target.count("#"):
        return line
    chunks = target.split("#")
    return chunks[0] + "".join(
        (value.replace(",", ".") if english else value.replace(".", ",")) + tail
        for value, tail in zip(values, chunks[1:], strict=True)
    )


def to_english(line: str) -> str:
    line = normalized(line)
    return _translate(line, _tables()[0], english=True)


def leech_line(line: str, slot: str) -> str:
    """Один русский шаблон соответствует разным локальному и общему эффектам."""
    if slot not in ("Weapon1", "Ring1", "Ring2", "Gloves1"):
        return line
    match = re.fullmatch(
        rf"({_NUM}(?:{_RANGE})?)% физического урона от атак похищается в виде (здоровья|маны)",
        line,
        re.IGNORECASE,
    )
    if not match:
        return line
    value = match[1].replace(",", ".")
    resource = "Life" if match[2].casefold() == "здоровья" else "Mana"
    if slot == "Weapon1":
        return f"Leeches {value}% of Physical Damage as {resource}"
    return f"Leech {value}% of Physical Attack Damage as {resource}"


def display(line: str) -> str:
    """Русская строка для карточки, исходный текст при неоднозначном переводе."""
    return _translate(line, _tables()[1], english=False)


def base_name(base: str) -> str:
    key = normalized(base).casefold().replace("ё", "е")
    names = _tables()[2]
    if key in names:
        return names[key]
    # У волшебной вещи модификаторы входят в строку имени. Не переводим
    # произвольные фрагменты или конкурирующие названия разных баз.
    words = key.split()
    if not re.search("[а-я]", key) or len(words) > 24:
        return base
    matches = [
        (a, b, names[word])
        for a in range(len(words))
        for b in range(a + 2, len(words) + 1)
        if (word := " ".join(words[a:b])) in names
    ]
    for a, b, name in matches:
        if all(a <= i and j <= b for i, j, _ in matches):
            return name
    return base


def display_base(base: str) -> str:
    return _tables()[3].get(normalized(base).casefold(), base)


_TAGS = {
    "implicit": "implicit",
    "собственное": "implicit",
    "собственное свойство": "implicit",
    "rune": "rune",
    "руна": "rune",
    "enchant": "enchant",
    "зачарование": "enchant",
    "explicit": "explicit",
    "prefix": "prefix",
    "префикс": "prefix",
    "suffix": "suffix",
    "суффикс": "suffix",
    "desecrated": "desecrated",
    "осквернено": "corrupted",
    "corrupted": "corrupted",
    "fractured": "fractured",
    "crafted": "crafted",
    "очернено": "desecrated",
}
_END_TAG = re.compile(r" *\(([a-zа-яё ]+)\)$", re.IGNORECASE)
_BLOCK_KIND = re.compile(
    r"^\{\s*(?:(?:crafted|fractured|desecrated) )?"
    r"(prefix|suffix|implicit|rune|enchant|explicit|префикс|суффикс|собственное свойство|руна|зачарование)\b",
    re.IGNORECASE,
)
_TIER = re.compile(r"\((?:tier|уровень):\s*(\d{1,3})\)", re.IGNORECASE)
_AFFIX = re.compile(r"""["«]([a-zA-Zа-яА-ЯёЁ '\-]{1,64})["»]""")
STOP = re.compile(r"^(?:(?:note|примечание|заметка|price|цена)\s*:|[@#$!~]|https?://)", re.IGNORECASE)
_SAFE = re.compile(r"[a-zA-Zа-яА-ЯёЁ0-9+%.,'’() /:–—−\-]{1,300}")
_CONDITION = re.compile(
    r" (?:while (?:moving|stationary|on (?:low|full) (?:life|mana))|"
    r"при (?:полном здоровье|полной мане|малом количестве здоровья)|во время движения|с полной маной)$"
)


def signature(form: str) -> str:
    """Отпечаток формы без чисел для допуска непереведённых строк PoB."""
    return hashlib.sha256(form.encode("utf-8")).hexdigest()[:16]


def _block(line, number):
    match = _BLOCK_KIND.match(line)
    if not match:
        return {}
    info = {"block": number, "kind": _TAGS[match[1].lower()]}
    if tier := _TIER.search(line):
        info["tier"] = int(tier[1])
    if name := _AFFIX.search(line):
        info["name"] = name[1]
    if "desecrated" in line.casefold():
        info["desecrated"] = True
    return info


def untag(raw, info):
    while match := _END_TAG.search(raw):
        kind = _TAGS.get(match[1].lower())
        if not kind:
            break
        if kind in ("desecrated", "fractured", "crafted", "corrupted"):
            info[kind] = True
            if kind == "desecrated":
                info["kind"] = kind
            else:
                info.setdefault("kind", kind)
        elif kind != "explicit" or "kind" not in info:
            info["kind"] = kind
        raw = raw[: match.start()]
    return raw.strip()


class Capture:
    """Одна строка эффекта и одна подсказка на позицию. Полный текст не сохраняется."""

    def __init__(self):
        self.lines = []
        self.hints = []

    def add(self, original: str, hint: dict | None = None):
        if not _SAFE.fullmatch(original) or "://" in original:
            return
        info = dict(hint or {})
        if info.get("desecrated"):
            if info.get("kind") in ("prefix", "suffix"):
                info["affix_side"] = info["kind"]
            info["kind"] = "desecrated"
        text = untag(original, info)
        form = shape(text)
        ru, en, _, _, other = _tables()
        # При условии оставляем исходную полную строку. Укороченная форма
        # используется только для допуска в список, не для оценки или перевода.
        known = _CONDITION.sub("", form)
        if not (ru or en or other):
            # До установки словаря оставляем только строки, похожие на свойства карточки.
            import gear

            if not gear._effect_text(gear._ROLL.sub("", gear._normal(text))):
                return
        elif not any(key in ru or key in en or signature(key) in other for key in {form, known}):
            return
        self.lines.append(original)
        self.hints.append(info)

    def fields(self):
        return {"mod_lines": self.lines, "mod_hints": self.hints}


def collect(lines: list[str]) -> dict:
    capture = Capture()
    block = {}
    for index, raw in enumerate(lines, 1):
        text = normalized(raw)
        if STOP.match(text):
            break
        if text.startswith("{"):
            block = _block(text, index)
        elif not text.strip("-"):
            block = {}
        else:
            capture.add(raw, block)
    return capture.fields()


def prepare(item: dict) -> tuple[dict, list[str], list[dict]]:
    """Передать результат как index.match(*prepare(item)), не меняя исходную карточку."""
    card = {k: v for k, v in item.items() if k not in {"unknown_lines", "mod_lines", "mod_hints"}}
    card["base"] = base_name(item.get("base", ""))
    lines = []
    hints = []
    raw_hints = item.get("mod_hints", [])
    for index, line in enumerate(item.get("mod_lines", [])):
        info = dict(raw_hints[index]) if index < len(raw_hints) else {}
        text = to_english(untag(line, info))
        lines.append(leech_line(text, card.get("slot", "")))
        hints.append(info)
    return card, lines, hints
