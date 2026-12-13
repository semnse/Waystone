"""Офлайн-подготовка встроенной карты из проверенного экспорта GGG."""

import sys
from pathlib import Path

from tree_source import MAX_SOURCE_BYTES, decode_tree, encode_tree


def make_nodes(path):
    with path.open("rb") as stream:
        packed = encode_tree(stream.read(MAX_SOURCE_BYTES + 1))
    nodes = decode_tree(packed)
    Path("nodes.json.gz").write_bytes(packed)
    print(len(nodes), "узлов")


if __name__ == "__main__":
    make_nodes(Path(sys.argv[1]))
