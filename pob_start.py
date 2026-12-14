"""Start the local PoB2 installation once, without changing any existing window."""

import ctypes as c
import os
import subprocess
import sys
import time
from ctypes import wintypes as wt
from pathlib import Path
from threading import Thread

import pob_setup

EXE = "Path of Building-PoE2.exe"
SETTING = "start_pob"
MISSING = "Автозапуск PoB2 · проверь установку в Programs\\Path of Building 2."
UNAVAILABLE = "Не удалось проверить или запустить PoB2. Можно открыть его вручную."
_SW_SHOWMINNOACTIVE = 7
_ERROR_NO_MORE_FILES = 18
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class _Entry(c.Structure):
    """PROCESSENTRY32W used only to prefilter by executable name."""

    _fields_ = [
        ("size", wt.DWORD),
        ("usage", wt.DWORD),
        ("pid", wt.DWORD),
        ("heap", c.c_size_t),
        ("module", wt.DWORD),
        ("threads", wt.DWORD),
        ("parent", wt.DWORD),
        ("priority", wt.LONG),
        ("flags", wt.DWORD),
        ("name", wt.WCHAR * 260),
    ]


def _running(exe: Path) -> bool:
    # Include minimized, windowless and still-loading instances. A second installation
    # with the same exe name can have a different account and snapshot directory.
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wt.HANDLE
    kernel.Process32FirstW.argtypes = kernel.Process32NextW.argtypes = [wt.HANDLE, c.POINTER(_Entry)]
    kernel.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, c.POINTER(wt.DWORD)]
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if snapshot == wt.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        entry = _Entry()
        entry.size = c.sizeof(entry)
        read = kernel.Process32FirstW
        while read(snapshot, c.byref(entry)):
            read = kernel.Process32NextW
            if entry.name.casefold() != exe.name.casefold():
                continue
            proc = kernel.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, entry.pid)
            if not proc:
                raise c.WinError(c.get_last_error())
            try:
                path = c.create_unicode_buffer(32768)
                size = wt.DWORD(len(path))
                if not kernel.QueryFullProcessImageNameW(proc, 0, path, c.byref(size)):
                    raise c.WinError(c.get_last_error())
                if Path(path.value) == exe or exe.samefile(path.value):
                    return True
            finally:
                kernel.CloseHandle(proc)
        if c.get_last_error() != _ERROR_NO_MORE_FILES:
            raise c.WinError(c.get_last_error())
        return False
    finally:
        kernel.CloseHandle(snapshot)


def _launch(exe: Path, kernel, interactive=False):
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 1 if interactive else _SW_SHOWMINNOACTIVE
    # Frozen Waystone uses its bundled DLL directory. PoB must load its own libraries.
    # Do this at startup, before creating the calculator or any helper threads.
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle and not kernel.SetDllDirectoryW(None):
        raise OSError
    try:
        return subprocess.Popen(
            [str(exe)],
            cwd=exe.parent,
            startupinfo=startup,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    finally:
        if bundle:
            kernel.SetDllDirectoryW(bundle)


def _minimize_main(proc, user, deadline):
    # STARTUPINFO covers SimpleGraphic's console. The renderer creates a separate
    # main window shortly afterwards. Touch only that *new* process, at most once.
    callback_type = c.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    user.EnumWindows.argtypes = [callback_type, wt.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [wt.HWND, c.POINTER(wt.DWORD)]
    user.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, c.c_int]
    user.IsIconic.argtypes = [wt.HWND]
    user.ShowWindow.argtypes = [wt.HWND, c.c_int]
    pid = wt.DWORD()
    class_name = c.create_unicode_buffer(128)
    found = False

    @callback_type
    def visit(hwnd, _):
        nonlocal found
        if (
            user.GetWindowThreadProcessId(hwnd, c.byref(pid))
            and pid.value == proc.pid
            and user.GetClassNameW(hwnd, class_name, len(class_name))
            and class_name.value == "GLFW30"
            and proc.poll() is None
        ):
            found = True
            if not user.IsIconic(hwnd):
                user.ShowWindow(hwnd, _SW_SHOWMINNOACTIVE)
            return False
        return True

    while time.monotonic() < deadline and proc.poll() is None:
        user.EnumWindows(visit, 0)
        if found:
            return
        time.sleep(0.01)


def start(data: dict, *, interactive=False) -> str:
    """Called only by the primary interactive instance after acquiring active.lock."""
    if sys.platform != "win32" or data.get(SETTING) is not True:
        return ""
    root = os.environ.get("LOCALAPPDATA")
    if not root or not Path(root).is_absolute() or root.startswith(("\\\\", "//")):
        return MISSING
    # Never derive an executable path or command from a profile, imported build or JSON.
    exe = Path(root) / "Programs" / "Path of Building 2" / EXE
    try:
        if data.get(pob_setup.MODE) in (pob_setup.WAITING, pob_setup.LINKED):
            folder = pob_setup.editor(Path(root) / "Waystone")
            if not pob_setup.ready(folder):
                return "Проверь подключение PoB2 в настройках Waystone."
            exe = folder / EXE
            interactive = interactive or data[pob_setup.MODE] == pob_setup.WAITING
        if not exe.is_file() or exe.is_symlink() or exe.parent.is_junction() or exe.parent.is_symlink():
            return MISSING
        if _running(exe):
            return ""
        kernel = c.WinDLL("kernel32")
        kernel.SetDllDirectoryW.argtypes = [wt.LPCWSTR]
        if interactive:
            _launch(exe, kernel, interactive=True)
            return ""
        proc = _launch(exe, kernel)
        Thread(
            target=_minimize_main, args=(proc, c.WinDLL("user32"), time.monotonic() + 12), daemon=True
        ).start()
    except (OSError, ValueError, RuntimeError):
        return UNAVAILABLE
    return ""
