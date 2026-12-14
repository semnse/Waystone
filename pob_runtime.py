"""Isolated Windows host for a pinned, separately installed copy of PoB2.

The desktop process never loads a DLL. No scripts are accepted over the pipe.
The data package is local-only, like the tier and passive-tree catalogues.
"""

import ctypes as c
import hashlib
import json
import os
from pathlib import Path

REVISION = "868135ae474ee4014a32e3bd6a4a1d7a6e1ad4e9"
DIGEST = "61f4ff09be9634804bf8098e9f85c31bc4554d330aee6cc802efeeedd8594e07"
MAX_MESSAGE = 10 * 1024 * 1024


def directory(home):
    return Path(home) / "engines" / REVISION


def verify(root):
    root = Path(root)
    paths = []
    for folder in ("src", "runtime"):
        for base, dirs, files in os.walk(root / folder):
            if Path(base).is_symlink() or Path(base).is_junction():
                raise ValueError("Unexpected engine directory")
            if len(files) > 300 or len(dirs) > 100:
                raise ValueError("Unexpected engine files")
            for name in files:
                file = Path(base) / name
                if file.is_symlink() or file.stat().st_size > 24 * 1024 * 1024:
                    raise ValueError("Unexpected engine file")
                paths.append((file.relative_to(root).as_posix(), file))
    if len(paths) != 247:
        raise ValueError("Incomplete engine")
    h = hashlib.sha256()
    for name, file in sorted(paths):
        h.update(name.encode() + b"\0" + hashlib.sha256(file.read_bytes()).digest())
    if h.hexdigest() != DIGEST:
        raise ValueError("Engine content changed")


class Runtime:
    """Call one fixed Lua function. Both requests and responses are data."""

    def __init__(self, root):
        from pob_script import SCRIPT

        verify(root)
        os.chdir(Path(root) / "src")
        lib = c.CDLL(str(Path(root) / "runtime" / "lua51.dll"))
        self.lib = lib
        # The frozen Windows loader does not search relative to src. Load the
        # pinned UTF-8 module by absolute Unicode path before opening the state.
        self.utf8 = c.CDLL(str(Path(root) / "runtime" / "lua-utf8.dll"))

        def bind(name, result, *types):
            fn = getattr(lib, name)
            fn.argtypes = types
            fn.restype = result
            return fn

        ptr, string, integer, size = c.c_void_p, c.c_char_p, c.c_int, c.c_size_t
        self.state = bind("luaL_newstate", ptr)()
        if not self.state:
            raise MemoryError
        self.pcall = bind("lua_pcall", integer, ptr, integer, integer, integer)
        self.push = bind("lua_pushlstring", None, ptr, string, size)
        self.duplicate = bind("lua_pushvalue", None, ptr, integer)
        self.top = bind("lua_settop", None, ptr, integer)
        self.get = bind("lua_tolstring", ptr, ptr, integer, c.POINTER(size))
        self.close = bind("lua_close", None, ptr)
        bind("luaL_openlibs", None, ptr)(self.state)
        bind("lua_pushcclosure", None, ptr, ptr, integer)(self.state, c.cast(self.utf8.luaopen_utf8, ptr), 0)
        # LUA_GLOBALSINDEX in the pinned LuaJIT 5.1 ABI
        bind("lua_setfield", None, ptr, integer, string)(self.state, -10002, b"open_utf8")
        load = bind("luaL_loadbuffer", integer, ptr, string, size, string)
        script = SCRIPT.encode()
        if load(self.state, script, len(script), b"Waystone") or self.pcall(self.state, 0, 1, 0):
            self.close(self.state)
            raise ValueError("Unable to start calculator")

    def calculate(self, raw):
        state = self.state
        self.duplicate(state, 1)
        self.push(state, raw, len(raw))
        try:
            if self.pcall(state, 1, 1, 0):
                raise ValueError("Calculation failed")
            n = c.c_size_t()
            p = self.get(state, -1, c.byref(n))
            if not p or n.value > 1024 * 1024:
                raise ValueError("Invalid response")
            return c.string_at(p, n.value)
        finally:
            self.top(state, 1)


def worker(pipe, root):
    """Run only in a disposable child. Never log the XML, item or Lua errors."""
    try:
        try:
            runtime = Runtime(root)
        except (OSError, ValueError, AttributeError, MemoryError):
            pipe.send_bytes(b'{"error":"startup"}')
            return
        try:
            pipe.send_bytes(b'{"ready":true}')
            while True:
                raw = pipe.recv_bytes(MAX_MESSAGE)
                if not raw:
                    break
                try:
                    reply = runtime.calculate(raw)
                    json.loads(reply)
                except (ValueError, TypeError, RecursionError):
                    reply = b'{"error":"calculation"}'
                pipe.send_bytes(reply)
        finally:
            runtime.close(runtime.state)
    except (EOFError, BrokenPipeError, OSError):
        pass
    finally:
        pipe.close()
