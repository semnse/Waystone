"""Install the optional, pinned calculator from a local PoB2 tree. No network access."""

import argparse
import os
import shutil
import tempfile
from pathlib import Path

import pob_runtime


def install(source, home):
    target = pob_runtime.directory(home)
    if target.exists():
        pob_runtime.verify(target)
        return target
    if not (source / "src").is_dir() or not (source / "runtime/lua").is_dir():
        raise ValueError("Choose the PoB2 source root")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        stage = Path(folder) / "checked"
        count = 0
        for top in ("src", "runtime/lua"):
            for path in (source / top).rglob("*.lua"):
                name = path.relative_to(source).as_posix()
                if name.startswith(
                    ("src/Export/", "src/Data/StatDescriptions/", "src/TreeData/0_", "src/Assets/")
                ):
                    continue
                count += 1
                if count > 245 or path.is_symlink() or path.stat().st_size > 24 * 1024 * 1024:
                    raise ValueError("Unexpected engine content")
                dest = stage / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
        for dll in ("lua51.dll", "lua-utf8.dll"):
            path = source / "runtime" / dll
            if path.is_symlink() or path.stat().st_size > 24 * 1024 * 1024:
                raise ValueError("Unexpected engine library")
            shutil.copyfile(path, stage / "runtime" / dll)
        pob_runtime.verify(stage)
        if (source / "LICENSE.md").is_file():
            shutil.copyfile(source / "LICENSE.md", stage / "LICENSE.md")
        stage.rename(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Path of Building 2 source at " + pob_runtime.REVISION)
    parser.add_argument("--home", type=Path, default=Path(os.environ.get("LOCALAPPDATA", ".")) / "Waystone")
    args = parser.parse_args()
    print(install(args.source, args.home))
