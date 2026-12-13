"""Прямой публичный файл гайда. Только вызов fetch обращается к сети.

В ответе нет временного адреса хранилища. Содержимое перед установкой
проверяет обычный импорт Waystone, как для выбранного вручную файла.
"""

import io
import json
import re
import unicodedata
import zipfile
from contextlib import ExitStack, closing
from email.utils import format_datetime, parsedate_to_datetime
from http.client import HTTPException, HTTPSConnection
from ipaddress import ip_address
from time import monotonic
from urllib.parse import quote, unquote, urlsplit

MAX_BUILD = 1024 * 1024
MAX_ZIP = 16 * MAX_BUILD
_TIMEOUT = 12
_DEADLINE = 40
_RAW = "raw.githubusercontent.com"
_GIST = "gist.githubusercontent.com"
_RELEASE = "github.com"
_ASSETS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}
_BAD_LINK = "Нужна прямая публичная HTTPS-ссылка GitHub на .build или ZIP без параметров и данных доступа."
_BAD_REDIRECT = "GitHub перенаправил запрос за пределы разрешённого маршрута."
_BAD_FILE = "Вместо гайда получен неподходящий файл. Проверь прямую ссылку на .build или ZIP."
_NETWORK = "Не удалось скачать гайд с GitHub. Проверь подключение и повтори позже."
_TOO_LARGE = "Превышен размер гайда. Допустимо до 1 МБ для .build и до 16 МБ для ZIP."


def _split(url, maximum):
    if (
        not isinstance(url, str)
        or not 0 < len(url) <= maximum
        or any(ch == "\\" or unicodedata.category(ch).startswith("C") for ch in url)
    ):
        raise ValueError(_BAD_LINK)
    try:
        parsed = urlsplit(url)
    except ValueError:
        raise ValueError(_BAD_LINK) from None
    # Проверяем весь netloc. Так не пройдут ни user:password, ни порт, ни поддомены.
    if parsed.scheme != "https" or not parsed.netloc.isascii() or "#" in url:
        raise ValueError(_BAD_LINK)
    return parsed


def _segment(raw):
    try:
        value = unquote(raw, errors="strict")
    except UnicodeError:
        raise ValueError(_BAD_LINK) from None
    if (
        not value
        or value != value.strip()
        or value.endswith(".")
        or len(value.encode()) > 240
        or any(ch in '/\\%?#:*"<>|' or unicodedata.category(ch).startswith("C") for ch in value)
    ):
        raise ValueError(_BAD_LINK)
    return value


def validate(url: str) -> str:
    """Вернуть канонический постоянный URL без запроса к GitHub."""
    parsed = _split(url, 2048)
    host = parsed.netloc.lower()
    if host not in {_RAW, _GIST, _RELEASE} or "?" in url:
        raise ValueError(_BAD_LINK)
    parts = [_segment(raw) for raw in parsed.path.split("/")[1:]]
    if len(parts) < 4 or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", parts[0]):
        raise ValueError(_BAD_LINK)
    if host == _GIST:
        if (
            not re.fullmatch(r"[0-9a-fA-F]{5,64}", parts[1])
            or parts[2] != "raw"
            or not (len(parts) == 4 or len(parts) == 5 and re.fullmatch(r"[a-fA-F0-9]{40}", parts[3]))
        ):
            raise ValueError(_BAD_LINK)
    elif not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", parts[1]):
        raise ValueError(_BAD_LINK)
    if host == _RELEASE and not (
        len(parts) == 6
        and parts[2] == "releases"
        and (parts[3:5] == ["latest", "download"] or parts[3] == "download")
    ):
        raise ValueError(_BAD_LINK)
    filename = parts[-1]
    if not re.fullmatch(r".+\.(?:build|zip)", filename, re.ASCII | re.IGNORECASE) or re.match(
        r"(?i)^(?:con|conin\$|conout\$|aux|prn|nul|com[1-9¹²³]|lpt[1-9¹²³]) *\.", filename
    ):
        raise ValueError(_BAD_LINK)
    canonical = f"https://{host}/" + "/".join(quote(part, safe="~-._+@") for part in parts)
    if len(canonical) > 2048:
        raise ValueError(_BAD_LINK)
    return canonical


def _redirect(current, location):
    """Только latest → тот же файл в релизе с тегом → временное хранилище GitHub."""
    origin = urlsplit(current)
    if origin.netloc != _RELEASE or not isinstance(location, str):
        raise ValueError(_BAD_REDIRECT)
    if location.startswith("/") and not location.startswith("//"):
        location = "https://github.com" + location
    try:
        target = _split(location, 8192)
        if target.netloc == _RELEASE:
            original = origin.path.split("/")
            normalized = validate(location)
            path = urlsplit(normalized).path.split("/")
            if (
                original[4:6] == ["latest", "download"]
                and path[:4] == original[:4]
                and path[4] == "download"
                and path[-1] == original[-1]
            ):
                return normalized
        elif (
            target.netloc in _ASSETS
            and re.fullmatch(r"/github-production-release-asset/[0-9]+/[A-Za-z0-9_-]{1,160}", target.path)
            and location.isascii()
            and " " not in location
        ):
            return location
    except ValueError:
        pass
    raise ValueError(_BAD_REDIRECT)


def _validators(headers):
    """Пропускаем только два HTTP-валидатора. Не пересылаем произвольные поля профиля."""
    result = {}
    if headers is None:
        return result
    tag = headers.get("ETag") or headers.get("etag")
    if isinstance(tag, str) and re.fullmatch(r'(?:W/)?"[A-Za-z0-9:=+_./-]{1,240}"', tag):
        result["etag"] = tag
    date = headers.get("Last-Modified") or headers.get("last_modified") or headers.get("last-modified")
    if isinstance(date, str) and len(date) == 29 and date.isascii() and date.endswith(" GMT"):
        try:
            if format_datetime(parsedate_to_datetime(date), usegmt=True) == date:
                result["last_modified"] = date
        except (ValueError, TypeError, OverflowError):
            pass
    return result


def _read(response, filename, deadline):
    limit = MAX_ZIP if filename.lower().endswith(".zip") else MAX_BUILD
    headers = response.headers
    media = headers.get("Content-Type", "").partition(";")[0].strip().lower()
    if (
        media in {"text/html", "application/xhtml+xml"}
        or headers.get("Content-Encoding", "identity").lower() != "identity"
    ):
        raise ValueError(_BAD_FILE)
    size = headers.get("Content-Length")
    if size is not None:
        if not re.fullmatch(r"[0-9]{1,12}", size):
            raise ValueError(_BAD_FILE)
        if int(size) > limit:
            raise ValueError(_TOO_LARGE)
    data = bytearray()
    while True:
        if monotonic() >= deadline:
            raise TimeoutError
        chunk = response.read1(min(65536, limit + 1 - len(data)))
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > limit:
            raise ValueError(_TOO_LARGE)
    if not data or (size is not None and int(size) != len(data)):
        raise ValueError(_BAD_FILE)
    if limit == MAX_ZIP:
        if not data.startswith(b"PK\x03\x04"):
            raise ValueError(_BAD_FILE)
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                members = [m for m in archive.infolist() if m.filename.lower().endswith(".build")]
        except (zipfile.BadZipFile, ValueError, NotImplementedError):
            raise ValueError(_BAD_FILE) from None
        if not members or any(m.flag_bits & 1 for m in members):
            raise ValueError("Нужен ZIP с файлами .build без пароля.")
        if (
            len(members) > 80
            or sum(m.file_size for m in members) > 8 * MAX_BUILD
            or any(m.file_size > MAX_BUILD for m in members)
        ):
            raise ValueError("Допустимо до 80 файлов .build, по 1 МБ, всего до 8 МБ.")
    else:
        try:
            build = json.loads(data.decode("utf-8-sig"))
        except (ValueError, RecursionError):
            raise ValueError(_BAD_FILE) from None
        if not isinstance(build, dict) or not isinstance(build.get("name"), str) or not build["name"].strip():
            raise ValueError(_BAD_FILE)
    return bytes(data)


def fetch(url: str, validators: dict[str, str] | None = None) -> dict:
    """Получить файл или 304. Только вызывающая сторона решает, когда установить изменения."""
    current = validate(url)
    filename = unquote(current.rsplit("/", 1)[1])
    previous = _validators(validators if isinstance(validators, dict) else None)
    headers = {"User-Agent": "Waystone/2", "Accept-Encoding": "identity"}
    if "etag" in previous:
        headers["If-None-Match"] = previous["etag"]
    if "last_modified" in previous:
        headers["If-Modified-Since"] = previous["last_modified"]
    deadline = monotonic() + _DEADLINE
    for _ in range(3):
        target = urlsplit(current)
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise ValueError(_NETWORK)
        try:
            with ExitStack() as stack:
                connection = stack.enter_context(
                    closing(HTTPSConnection(target.netloc, timeout=min(remaining, _TIMEOUT)))
                )
                connection.connect()
                if connection.sock is None:
                    raise ValueError(_NETWORK)
                peer = ip_address(connection.sock.getpeername()[0])
                if not peer.is_global or peer.is_multicast:
                    raise ValueError("Локальные и служебные адреса для загрузки гайда запрещены.")
                path = target.path + ("?" + target.query if target.query else "")
                connection.request("GET", path, headers=headers)
                response = stack.enter_context(connection.getresponse())
                status = response.status
                # Нельзя выбирать первое из нескольких противоречивых направлений или размеров.
                fields = ("Location", "Content-Length", "Content-Encoding", "Transfer-Encoding")
                if any(len(response.headers.get_all(key, [])) > 1 for key in fields):
                    raise ValueError(_NETWORK)
                if "Content-Length" in response.headers and "Transfer-Encoding" in response.headers:
                    raise ValueError(_NETWORK)
                if status in {301, 302, 303, 307, 308}:
                    current = _redirect(current, response.headers.get("Location"))
                    continue
                if status == 304 and previous:
                    return {
                        "status": "unchanged",
                        "data": None,
                        "filename": filename,
                        "validators": previous | _validators(response.headers),
                    }
                if status != 200:
                    if status in (403, 404):
                        raise ValueError("Гайд недоступен. Проверь ссылку и открытый доступ к файлу.")
                    if status == 429:
                        raise ValueError("GitHub ограничил частоту запросов. Попробуй позже.")
                    raise ValueError(_NETWORK)
                data = _read(response, filename, deadline)
                return {
                    "status": "changed",
                    "data": data,
                    "filename": filename,
                    "validators": _validators(response.headers),
                }
        except (OSError, HTTPException):
            raise ValueError(_NETWORK) from None
    raise ValueError(_BAD_REDIRECT)
