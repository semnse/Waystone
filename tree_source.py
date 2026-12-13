"""Проверенное дерево GGG. К сети обращается только явный вызов fetch_tree()."""

import gzip
import hashlib
import json
import re
import zlib
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, build_opener

_BASE = "https://raw.githubusercontent.com/grindinggear/poe2-skilltree-export"
SOURCE_URL = f"{_BASE}/73854d1d3484e99dac5a4f82f3b6e0ab9ee45c18/data.json"
_FALLBACK_URL = f"{_BASE}/main/data.json"
# Git blob 6f16e7be770d4de3afacd0962a3177099e817019. Проверяем исходные байты до разбора JSON.
MAX_SOURCE_BYTES = 5_332_408
_SOURCE_SHA256 = "765bcfa6f95d7361d8f0dbd820a38b32fe0a02ecf616bfbac75eba4b8e0f5966"
# Проверяем распакованные данные, чтобы не зависеть от версии gzip и метки времени.
_MAX_PACKED_BYTES = 2 * 1024 * 1024
_COMPACT_BYTES = 1_190_749
_COMPACT_SHA256 = "3d86a7178c555262944a44b6b87a8cd5aa65c876eaf91bf9ee930d8d09a7cf92"
_BAD_SOURCE = "Нужен исходный data.json из поддерживаемой версии дерева GGG."
_BAD_CACHE = "Файл дерева повреждён или относится к другой версии. Загрузи дерево заново."


def _check_compact(data: bytes) -> None:
    # Точное совпадение проверяет и схему, и все связи, и подписи узлов.
    if len(data) != _COMPACT_BYTES or hashlib.sha256(data).hexdigest() != _COMPACT_SHA256:
        raise ValueError(_BAD_CACHE)


def encode_tree(raw: bytes) -> bytes:
    """Преобразовать поддерживаемый data.json в локальный формат Waystone."""
    if len(raw) != MAX_SOURCE_BYTES or hashlib.sha256(raw).hexdigest() != _SOURCE_SHA256:
        raise ValueError(_BAD_SOURCE)
    src = json.loads(raw)["nodes"]
    nodes = {}
    for node in src.values():
        if not node.get("id") or "x" not in node:
            continue
        links = [
            src[k]["id"] for k in (*node.get("in", []), *node.get("out", [])) if k in src and "id" in src[k]
        ]
        stats = [re.sub(r"\[(?:[^\]|]*\|)?([^\]]+)\]", r"\1", s) for s in node.get("stats", [])]
        nodes[node["id"]] = {
            "name": node.get("name", node["id"]),
            "stats": stats,
            "links": links,
            "x": round(node["x"]),
            "y": round(node["y"]),
            "big": bool(node.get("isNotable") or node.get("isKeystone")),
            "special": bool(node.get("ascendancyId") or node.get("isAscendancyStart")),
            "start": "classStartIndex" in node,
        }
    compact = json.dumps(nodes, separators=(",", ":")).encode()
    _check_compact(compact)
    return gzip.compress(compact, compresslevel=9, mtime=0)


def decode_tree(data: bytes) -> dict:
    """Прочитать одну gzip-запись, ограничив размер и проверив её до разбора."""
    if not 0 < len(data) <= _MAX_PACKED_BYTES:
        raise ValueError(_BAD_CACHE)
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        compact = decoder.decompress(data, _COMPACT_BYTES + 1)
    except zlib.error as exc:
        raise ValueError(_BAD_CACHE) from exc
    if not decoder.eof or decoder.unused_data:
        raise ValueError(_BAD_CACHE)
    _check_compact(compact)
    nodes = json.loads(compact)
    if not isinstance(nodes, dict) or len(nodes) != 5422 or "rage1" not in nodes["rage2"]["links"]:
        raise ValueError(_BAD_CACHE)
    return nodes


def read_tree(path: Path) -> dict:
    """Прочитать встроенный или локально сохранённый файл без сетевых запросов."""
    with path.open("rb") as stream:
        return decode_tree(stream.read(_MAX_PACKED_BYTES + 1))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_tree() -> bytes:
    """Запросить только фиксированную публичную выгрузку с обычной проверкой TLS."""
    opener = build_opener(_NoRedirect)
    for url in (SOURCE_URL, _FALLBACK_URL):
        try:
            with opener.open(url, timeout=15) as response:
                if response.status != 200 or response.geturl() != url:
                    raise ValueError(_BAD_SOURCE)
                raw = response.read(MAX_SOURCE_BYTES + 1)
        except HTTPError as exc:
            exc.close()
            # Запасной путь на том же хосте полезен только при недоступности файла.
            if url == SOURCE_URL and exc.code in {404, 410, 502, 503, 504}:
                continue
            raise OSError(f"GitHub не отдал дерево GGG (HTTP {exc.code}).") from exc
        except (OSError, HTTPException) as exc:
            raise OSError("Не удалось получить дерево GGG с GitHub. Проверь подключение к сети.") from exc
        return encode_tree(raw)
    raise OSError("Дерево GGG недоступно на GitHub.")
