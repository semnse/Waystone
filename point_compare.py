"""One manual comparison requests one Ctrl+C in PoE 2 and consumes one fresh card.

The timer can only observe completion or cancel. It never sends input. See
https://www.pathofexile.com/developer/docs#policy and the Win32 SendInput docs.
"""

import ctypes as c
from ctypes import wintypes as wt
from pathlib import PureWindowsPath
from time import monotonic

from PySide6.QtCore import QTimer

_WAIT_SECONDS = 0.9
_GAME_EXES = {
    "pathofexile.exe",
    "pathofexile_x64.exe",
    "pathofexilesteam.exe",
    "pathofexile_x64steam.exe",
    "pathofexileegs.exe",
    "pathofexile_x64egs.exe",
}
_UNICODE = 13
_KEYBOARD = 1
_KEYUP = 2
_CTRL = 0x11
_C = 0x43
NO_CARD = "Игра не передала новую карточку. Наведи на опознанный предмет в инвентаре и повтори сравнение."
NO_FOCUS = "Наведи курсор на предмет в активном окне Path of Exile 2."
MANUAL = "Скопируй вещь через Ctrl+C и нажми «Сравнить из буфера» во вкладке «Вещи»."


class _Key(c.Structure):
    _fields_ = [
        ("vk", wt.WORD),
        ("scan", wt.WORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("extra", c.c_size_t),
    ]


class _Mouse(c.Structure):
    # INPUT's size is determined by the larger mouse member of the native union.
    _fields_ = [
        ("x", wt.LONG),
        ("y", wt.LONG),
        ("data", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("extra", c.c_size_t),
    ]


class _Payload(c.Union):
    _fields_ = [("key", _Key), ("mouse", _Mouse)]


class _Input(c.Structure):
    _fields_ = [("type", wt.DWORD), ("data", _Payload)]


def _copy_keys():
    strokes = (_Input * 4)()
    for event, (key, flags) in zip(
        strokes, ((_CTRL, 0), (_C, 0), (_C, _KEYUP), (_CTRL, _KEYUP)), strict=True
    ):
        event.type = _KEYBOARD
        event.data.key = _Key(key, 0, flags, 0, 0)
    return strokes


class GameCopy:
    def __init__(self, window_handle):
        self.window_handle = window_handle
        self.user = u = c.WinDLL("user32", use_last_error=True)
        self.kernel = k = c.WinDLL("kernel32", use_last_error=True)
        u.GetForegroundWindow.restype = u.GetClipboardOwner.restype = wt.HWND
        u.WindowFromPoint.argtypes = [wt.POINT]
        u.WindowFromPoint.restype = wt.HWND
        u.GetWindowThreadProcessId.argtypes = [wt.HWND, c.POINTER(wt.DWORD)]
        u.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, c.c_int]
        u.GetClipboardSequenceNumber.restype = wt.DWORD
        u.OpenClipboard.argtypes = [wt.HWND]
        u.GetClipboardData.argtypes = [wt.UINT]
        u.GetClipboardData.restype = wt.HANDLE
        u.SendInput.argtypes = [wt.UINT, c.POINTER(_Input), c.c_int]
        u.SendInput.restype = wt.UINT
        k.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k.OpenProcess.restype = wt.HANDLE
        k.CloseHandle.argtypes = [wt.HANDLE]
        k.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, c.POINTER(wt.DWORD)]
        k.GlobalSize.argtypes = k.GlobalLock.argtypes = k.GlobalUnlock.argtypes = [wt.HANDLE]
        k.GlobalSize.restype = c.c_size_t
        k.GlobalLock.restype = c.c_void_p

    def _pid(self, hwnd):
        pid = wt.DWORD()
        if hwnd:
            self.user.GetWindowThreadProcessId(hwnd, c.byref(pid))
        return pid.value

    def _game_exe(self, pid):
        # Limited path query only. Never open the game for memory access or control.
        proc = self.kernel.OpenProcess(0x1000, False, pid)
        if not proc:
            return False
        try:
            name = c.create_unicode_buffer(4096)
            size = wt.DWORD(len(name))
            if not self.kernel.QueryFullProcessImageNameW(proc, 0, name, c.byref(size)):
                return False
            return PureWindowsPath(name.value).name.casefold() in _GAME_EXES
        finally:
            self.kernel.CloseHandle(proc)

    def active(self, target):
        hwnd, pid = target
        return self.user.GetForegroundWindow() == hwnd and self._pid(hwnd) == pid

    def foreground_game(self):
        """Verify the foreground window and its executable without sending input."""
        u = self.user
        hwnd = u.GetForegroundWindow()
        title = c.create_unicode_buffer(256)
        if (
            not hwnd
            or not u.GetWindowTextW(hwnd, title, len(title))
            or title.value.strip().casefold() != "path of exile 2"
        ):
            raise ValueError(NO_FOCUS)
        pid = self._pid(hwnd)
        if not pid or not self._game_exe(pid):
            raise ValueError(NO_FOCUS)
        return hwnd, pid

    def request(self):
        """Called directly by the manual hotkey handler, never from a delayed callback."""
        u = self.user
        hwnd, pid = self.foreground_game()
        point = wt.POINT()
        if not u.GetCursorPos(c.byref(point)) or self._pid(u.WindowFromPoint(point)) != pid:
            raise ValueError(NO_FOCUS)
        # Never change keys the user is already holding.
        if any(u.GetAsyncKeyState(k) & 0x8000 for k in (_CTRL, 0x10, 0x12, 0x5B, 0x5C, _C)):
            raise ValueError("Отпусти остальные клавиши и нажми только клавишу сравнения.")
        keys = _copy_keys()
        serial = u.GetClipboardSequenceNumber()
        if not serial or not self.active((hwnd, pid)):
            raise ValueError(NO_FOCUS)
        if u.SendInput(len(keys), keys, c.sizeof(_Input)) != len(keys):
            raise ValueError("Windows не передала Ctrl+C. " + MANUAL)
        return (hwnd, pid), serial

    def read_new(self, target, previous):
        """Only metadata is checked while waiting. Lock before validating origin and reading."""
        u, k = self.user, self.kernel
        if not self.active(target):
            raise ValueError(NO_FOCUS)
        seq = u.GetClipboardSequenceNumber()
        if not seq or seq == previous or not u.IsClipboardFormatAvailable(_UNICODE):
            return None
        if not u.OpenClipboard(self.window_handle):
            return None
        try:
            if seq != u.GetClipboardSequenceNumber() or not self.active(target):
                raise ValueError(NO_CARD)
            owner = u.GetClipboardOwner()
            if owner and self._pid(owner) != target[1]:
                raise ValueError("Буфер обновило другое приложение. Повтори сравнение в игре.")
            handle = u.GetClipboardData(_UNICODE)
            if not handle:
                raise ValueError(NO_CARD)
            size = k.GlobalSize(handle)
            if not 2 <= size <= 98304:
                raise ValueError(NO_CARD)
            data = k.GlobalLock(handle)
            if not data:
                raise ValueError(NO_CARD)
            try:
                return (
                    c.string_at(data, size - size % 2)
                    .decode("utf-16-le", errors="replace")
                    .partition("\0")[0]
                )
            finally:
                k.GlobalUnlock(handle)
        finally:
            u.CloseClipboard()


class PointCompare:
    """Own a single pending comparison, scoped to one foreground window and hero."""

    def __init__(self, main, backend):
        self.main = main
        self.backend = backend
        self.pending = None
        self.timer = QTimer(main)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.observe)

    def cancel(self):
        self.timer.stop()
        self.pending = None

    def fail(self, explanation):
        self.cancel()
        w = self.main
        w.s.clear_candidate()
        w.notice_text, w.notice_tone = explanation, "warn"
        w.overlay.notice("Нет новой вещи\n" + explanation, "warn", 5500)
        w.go(3)

    def start(self):
        if self.pending:
            return
        w = self.main
        w.kit.stop()
        w.s.clear_candidate()
        w.overlay.dismiss()
        if self.backend is None:
            self.fail(NO_FOCUS)
            return
        try:
            window, seq = self.backend.request()
        except (ValueError, OSError) as exc:
            self.fail(str(exc) if isinstance(exc, ValueError) else MANUAL)
            return
        self.pending = (window, seq, w.s.context, monotonic() + _WAIT_SECONDS)
        w.notice_text = ""
        self.timer.start()
        # Do not leave any previous verdict or equip button actionable while waiting.
        w.overlay.notice("Читаю карточку…", "neutral", 1200)
        if w.page == 3:
            w.refresh_screen()

    def observe(self):
        if not self.pending:
            return
        window, seq, hero, deadline = self.pending
        if self.main.s.context != hero:
            self.cancel()
            return
        if monotonic() >= deadline:
            self.fail(NO_CARD)
            return
        try:
            text = self.backend.read_new(window, seq)
        except (ValueError, OSError) as exc:
            self.fail(str(exc) if isinstance(exc, ValueError) else MANUAL)
            return
        if text is None:
            return
        self.cancel()
        self.main.poll()
        if self.main.s.context != hero:
            return
        self.main.inspect(text, expected_context=hero)
