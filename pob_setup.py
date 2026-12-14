"""Install a pinned, separate portable PoB2 after an explicit first-run request."""

import hashlib
import os
import shutil
import stat
import sys
import tempfile
import zipfile
from pathlib import Path, PureWindowsPath
from urllib.request import HTTPRedirectHandler, Request, build_opener

import mod_source
import pob_runtime
import prepare_pob

REV = pob_runtime.REVISION
PREFIX = f"PathOfBuilding-PoE2-{REV}/"
URL = "https://codeload.github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/zip/" + REV
SIZE = 429_185_165
# Pin decompressed names and bytes, not the transport's compression settings.
CONTENT = "73a47c1fab4731ca68f7a78ca0c15591f3beadaa193556cb94aa1ccbed54a571"
EXE_HASH = "ae3a82b69815c2dbe4517faca1cb7a3474b556a1b63546fb23a909dd302cd2ad"
EXE = "Path of Building-PoE2.exe"
MODE = "pob_setup"
WAITING = "connecting"
LINKED = "linked"
MODULE_HASH = "7b6425b3aeaf17cb1577eefafc6b2f60bccf29a47992da7073a02b43aaa1cd77"
MAIN_HASH = "2a596e65374645817b6de7a6ea892a6d724317eb30997d067cf31889caf496b5"
MAIN_HOOK = b"""local snapshots = LoadModule("Modules/AutoSnapshot")
function main:OnFrame()
    if snapshots and not pcall(snapshots.tick, self) then
        snapshots = nil
        ConPrintf("Local auto snapshot paused. Check the optional module.")
    end"""


def editor(home: Path) -> Path:
    return home.parent / "Programs" / ("Waystone PoB2 " + REV[:7])


def response(home: Path) -> Path:
    return editor(home) / "poe_api_response.json"


def module_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "PoB2" / "AutoSnapshot.lua"
    return Path(__file__).parent / "distribution" / "PoB2" / "AutoSnapshot.lua"


class _DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Cancelled(Exception):
    pass


def _check(stop):
    if stop.is_set():
        raise Cancelled


def download(archive, report, stop):
    req = Request(URL, headers={"User-Agent": "Waystone/2.7", "Accept-Encoding": "identity"})
    with build_opener(_DirectOnly).open(req, timeout=45) as stream, archive.open("xb") as out:
        if stream.status != 200 or stream.geturl() != URL:
            raise ValueError
        count = 0
        while block := stream.read(512 * 1024):
            _check(stop)
            count += len(block)
            if count > 465_000_000:
                raise ValueError
            out.write(block)
            report(f"Загрузка PoB2 · {count // 1_000_000} из {SIZE // 1_000_000} МБ")


def _files(z):
    files = {}
    for entry in z.infolist():
        if entry.is_dir():
            continue
        if not entry.filename.startswith(PREFIX):
            raise ValueError
        name = entry.filename[len(PREFIX) :]
        if not (
            name.startswith(("src/", "runtime/"))
            or name in ("manifest.xml", "LICENSE.md", "changelog.txt", "help.txt")
        ):
            continue
        if (
            len(name) > 180
            or any(p in ("", ".", "..") or p.endswith((" ", ".")) for p in name.split("/"))
            or "\\" in name
            or ":" in name
            or PureWindowsPath(name).drive
            or os.path.isreserved(name)
            or stat.S_ISLNK(entry.external_attr >> 16)
            or entry.file_size > 48 * 1024 * 1024
            or name in files
        ):
            raise ValueError
        files[name] = entry
    if len(files) != 2211 or sum(e.file_size for e in files.values()) != 492_506_817:
        raise ValueError
    return files


def unpack(archive, stage, report, stop):
    h = hashlib.sha256()
    with zipfile.ZipFile(archive) as z:
        files = _files(z)
        for i, name in enumerate(sorted(files)):
            _check(stop)
            dest = stage / name
            dest.parent.mkdir(exist_ok=True, parents=True)
            part = hashlib.sha256()
            with z.open(files[name]) as stream, dest.open("xb") as out:
                while block := stream.read(1024 * 1024):
                    part.update(block)
                    out.write(block)
            h.update(name.encode() + b"\0" + part.digest())
            if i % 100 == 0:
                report(f"Проверка PoB2 · {i} из {len(files)} файлов")
    if h.hexdigest() != CONTENT:
        raise ValueError("Invalid source digest")


def _file_sha(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
        raise ValueError
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _module():
    raw = module_path().read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != MODULE_HASH:
        raise ValueError("Invalid companion module")
    return raw


def ready(folder):
    try:
        return (
            not folder.is_junction()
            and not folder.is_symlink()
            and (folder / "Waystone.version").read_bytes() == REV.encode()
            and _file_sha(folder / EXE) == EXE_HASH
            and _file_sha(folder / "Modules/Main.lua") == MAIN_HASH
            and _file_sha(folder / "Modules/AutoSnapshot.lua") == MODULE_HASH
            and _file_sha(folder / "Launch.lua")
            == "0a1d12a562cc1371eb881d941503962e19128a69d73839c604a0c3a97f816611"
        )
    except (OSError, ValueError):
        return False


def _portable(stage):
    # PoB2 portable runs the contents of src and runtime from one working directory.
    for directory in (stage / "src", stage / "runtime"):
        for item in directory.iterdir():
            dst = stage / item.name.replace("{space}", " ")
            if dst.exists():
                raise ValueError
            item.rename(dst)
        directory.rmdir()
    main = stage / "Modules/Main.lua"
    content = main.read_bytes()
    anchor = b"function main:OnFrame()"
    if content.count(anchor) != 1:
        raise ValueError
    main.write_bytes(content.replace(anchor, MAIN_HOOK))
    (stage / "Modules/AutoSnapshot.lua").write_bytes(_module())
    (stage / "Waystone.version").write_bytes(REV.encode())
    if not ready(stage):
        raise ValueError


def install(home, report, stop):
    dest = editor(home)
    if dest.exists() and not ready(dest):
        raise ValueError("Unrecognized installation")
    if ready(dest) and pob_runtime.directory(home).exists():
        pob_runtime.verify(pob_runtime.directory(home))
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(dest.parent).free < 1_100_000_000:
        raise OSError("Not enough space")
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix="waystone-setup-") as tmp:
        stage = Path(tmp) / "portable"
        archive = Path(tmp) / "pob.zip"
        download(archive, report, stop)
        _check(stop)
        unpack(archive, stage, report, stop)
        _check(stop)
        report("Подключаю движок PoB2…")
        prepare_pob.install(stage, home)
        _check(stop)
        if not dest.exists():
            _portable(stage)
            _check(stop)
            stage.rename(dest)
        if not ready(dest):
            raise ValueError


def command(home, action, hero=""):
    if action not in {"connect", "off"} or not hero.isprintable() or len(hero) > 64:
        raise ValueError
    folder = editor(home)
    if not ready(folder):
        raise ValueError
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
        f.write((action + "\n" + hero + "\n").encode())
        path = Path(f.name)
    try:
        path.replace(folder / "WaystoneLink.txt")
    finally:
        path.unlink(missing_ok=True)


def catalog(home):
    destination = home / mod_source.CATALOG_NAME
    if not destination.is_file():
        mod_source.build_catalog(editor(home) / "Data", destination)
