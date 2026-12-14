"""Package a fresh build.ps1 output for Windows x64.

python distribution/package_windows.py BUILD_DIRECTORY NEW.zip [--exclude-marker TEXT]...
"""

import argparse
import hashlib
import io
import json
import marshal
import zipfile
from pathlib import Path, PureWindowsPath

from PyInstaller.archive.readers import CArchiveReader

HERE = Path(__file__).resolve().parent
LOCAL_DATA = {"_internal/" + name for name in ("nodes.json.gz", "catalog.json.gz", "affix_ru.json.gz")}
APP_FILES = {
    "Waystone.exe",
    "_internal/base_library.zip",
    "_internal/campaign.json",
    "_internal/GolosText.ttf",
    "_internal/mod_manifest.json",
}
NOTICES = {
    "NOTICES/README.txt",
    "NOTICES/ExiledExchange2/LICENSE.txt",
    "NOTICES/PathOfBuilding/LICENSE.txt",
    "NOTICES/GolosText/OFL.txt",
    "NOTICES/Python/LICENSE.txt",
    "NOTICES/Python/THIRD-PARTY-NOTICES.txt",
    "NOTICES/PyInstaller/COPYING.txt",
    "NOTICES/OpenSSL/LICENSE.txt",
    "NOTICES/Qt/LGPL-3.0-only.txt",
    "NOTICES/Qt/GPL-3.0-only.txt",
    "NOTICES/Qt/THIRD-PARTY-NOTICES.txt",
    "NOTICES/Qt/LLVM/LICENSE.TXT",
    "NOTICES/Qt/LLVM/THIRD-PARTY-NOTICES.txt",
    "NOTICES/Qt/Mesa/LICENSE.txt",
}
OPTIONAL_POB = {"PoB2/AutoSnapshot.lua", "PoB2/README.md"}
REQUIRED = {
    *APP_FILES,
    *NOTICES,
    *OPTIONAL_POB,
    "_internal/_queue.pyd",
    "_internal/_ssl.pyd",
    "_internal/libssl-3.dll",
    "_internal/libcrypto-3.dll",
    "_internal/python313.dll",
    "_internal/PySide6/plugins/platforms/qwindows.dll",
    "НАЧНИ ЗДЕСЬ.txt",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def ensure(condition, message):
    if not condition:
        raise ValueError(message)


def check_bytes(item, data, tokens):
    for token in tokens:
        if token in data:
            raise ValueError(f"Local marker in {item}")


def marker_bytes(markers):
    blocked = {str(Path.home()), str(HERE.parent), *markers}
    ensure(all(isinstance(m, str) and m.strip() for m in blocked), "Empty exclusion marker")
    variants = {m.replace("\\", sep).replace("/", sep) for m in blocked for sep in ("/", "\\")}
    return {m.encode(enc) for m in variants for enc in ("utf-8", "utf-16le")}


def check_name(name, tokens):
    path = PureWindowsPath(name)
    ensure(not path.drive and not path.root and ".." not in path.parts, "Invalid archive member")
    ensure(not name.lower().endswith(".gz"), "Local data inside embedded archive")
    check_bytes("member name", name.encode("utf-8"), tokens)


def packed_code(exe, tokens):
    reader = CArchiveReader(str(exe))
    seen = 0
    for name, entry in reader.toc.items():
        check_name(name, tokens)
        if entry[-1] == "z":
            pyz = reader.open_embedded_archive(name)
            for module in pyz.toc:
                check_name(module, tokens)
                code = pyz.extract(module)
                check_bytes(module, marshal.dumps(code), tokens)
                seen += 1
        else:
            check_bytes(name, reader.extract(name), tokens)
            seen += 1
    return seen


def _checked_files(root, verified):
    ensure(root.is_dir() and not root.is_symlink() and not root.is_junction(), "Expected onedir build")
    files: dict[str, Path] = {}
    ignored = []
    for path in root.rglob("*"):
        ensure(
            not path.is_symlink() and not path.is_junction() and path.resolve().is_relative_to(root),
            "Link in distribution",
        )
        if not path.is_file():
            continue
        name = path.relative_to(root).as_posix()
        ensure(name in verified, "Unexpected file added to verified build")
        if (
            name in LOCAL_DATA
            or name.startswith("_internal/api-ms-win-")
            and name.endswith(".dll")
            or name == "_internal/ucrtbase.dll"
        ):
            ignored.append(name)
            continue
        native = (
            path.parent == root / "_internal"
            or name.startswith(("_internal/PySide6/", "_internal/shiboken6/"))
        ) and path.suffix.lower() in {".dll", ".pyd"}
        translation = name.startswith("_internal/PySide6/translations/") and name.endswith(".qm")
        ensure(
            name in APP_FILES or name in OPTIONAL_POB or native or translation,
            "Unexpected file type in distribution",
        )
        files[name] = path
    ensure(set(files) | set(ignored) == set(verified), "Files missing from verified build")
    ensure(LOCAL_DATA <= set(ignored), "Expected a full local build with all three data files")
    files["НАЧНИ ЗДЕСЬ.txt"] = HERE / "START.md"
    for name in NOTICES:
        files[name] = HERE / name
    for path in [files["НАЧНИ ЗДЕСЬ.txt"], *(files[name] for name in NOTICES)]:
        ensure(
            path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(HERE),
            "Missing or linked instruction or third-party notice",
        )
    ensure(REQUIRED <= files.keys(), f"Missing files: {REQUIRED - files.keys()}")
    return files, ignored


def make_zip(build: Path, output: Path, markers=()):
    build = build.resolve()
    root = build / "dist" / "Waystone"
    for proof in ("test/result.json", "friends/friends.json"):
        result = json.loads((build / proof).read_text(encoding="utf-8-sig"))
        ensure(result.get("verified") is True, "Missing build checks")
    ensure(output.suffix.lower() == ".zip" and not output.exists(), "Use a fresh .zip path")
    ensure(not output.resolve().is_relative_to(root), "Place the ZIP outside the onedir build")
    verified = json.loads((build / "verified-files.json").read_text(encoding="utf-8-sig"))
    files, ignored = _checked_files(root, verified)
    tokens = marker_bytes(markers)
    embedded = 0
    contents = {}
    # The ZIP always contains the bytes we scanned. Normalise timestamps, names and permissions.
    staged = io.BytesIO()
    with zipfile.ZipFile(staged, "w") as archive:
        for name, path in sorted(files.items()):
            check_name(name, tokens)
            data = path.read_bytes()
            ensure(data, "Empty member in distribution")
            contents[name] = digest(data)
            if name in verified:
                ensure(verified[name] == contents[name], f"File changed after testing: {name}")
            check_bytes(name, data, tokens)
            if name == "Waystone.exe":
                embedded += packed_code(path, tokens)
                ensure(digest(path.read_bytes()) == contents[name], "Executable changed during scan")
            elif name == "_internal/base_library.zip":
                with zipfile.ZipFile(io.BytesIO(data)) as lib:
                    for member in lib.namelist():
                        check_name(member, tokens)
                        ensure(member.endswith(".pyc"), "Unexpected file in Python library")
                        check_bytes(member, lib.read(member), tokens)
                        embedded += 1
            info = zipfile.ZipInfo("Waystone/" + name)
            info.create_system = 0
            info.external_attr = 0x20
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    with zipfile.ZipFile(staged) as archive:
        ensure(len(archive.namelist()) == len(contents), "Invalid ZIP member count")
        for name, expected in contents.items():
            ensure(digest(archive.read("Waystone/" + name)) == expected, "Bad ZIP member: " + name)
    output.parent.mkdir(exist_ok=True, parents=True)
    expected_hash = digest(staged.getvalue())
    with output.open("xb") as stream:
        stream.write(staged.getbuffer())
    ensure(digest(output.read_bytes()) == expected_hash, "Written ZIP checksum mismatch")
    summary = {
        "filename": output.name,
        "sha256": expected_hash,
        "size": output.stat().st_size,
        "files": len(contents),
        "embedded_modules_checked": embedded,
        "excluded_count": len(ignored),
        "bundled_tree": "_internal/nodes.json.gz" in contents,
        "bundled_catalog": "_internal/catalog.json.gz" in contents,
        "bundled_translation": "_internal/affix_ru.json.gz" in contents,
        "members": contents,
    }
    (build / "portable-manifest.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return {k: v for k, v in summary.items() if k != "members"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("build", type=Path)
    parser.add_argument("zip", type=Path)
    parser.add_argument("--exclude-marker", action="append", default=[])
    options = parser.parse_args()
    print(json.dumps(make_zip(options.build, options.zip, options.exclude_marker)))
