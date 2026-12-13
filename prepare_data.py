"""Prepare the optional reference files on explicit request, never on app startup."""

import argparse
import os
import tempfile
from pathlib import Path

import affix_language
import mod_source
import tree_source
from distribution import build_affix_language


def save_verified(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def install_catalog(folder, progress=None):
    """Only contact the pinned public sources. Never transmit gear or account data."""
    path = Path(folder) / mod_source.CATALOG_NAME
    try:
        mod_source.load_catalog(path)
    except (OSError, ValueError, EOFError):
        mod_source.download_catalog(path, progress)
    if progress:
        progress(0, 0)
    local = path.with_name(affix_language.FILENAME)
    try:
        with local.open("rb") as stream:
            affix_language.verify(stream.read(512 * 1024 + 1))
    except (OSError, ValueError):
        raw = build_affix_language.fetch(path)
        affix_language.verify(raw)
        save_verified(local, raw)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--catalog-only", action="store_true")
    args = parser.parse_args()
    destination = args.directory
    path = install_catalog(destination)
    data = mod_source.load_catalog(path)
    print(f"PoB 2 {mod_source.VERSION} · {len(data['mods'])} mods · {len(data['bases'])} bases")
    if not args.catalog_only:
        tree = destination / "nodes.json.gz"
        if not tree.exists():
            raw = tree_source.fetch_tree()
            tree_source.decode_tree(raw)
            save_verified(tree, raw)
        print(f"GGG · {len(tree_source.read_tree(tree))} nodes")


if __name__ == "__main__":
    main()
