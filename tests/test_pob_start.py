"""Startup is opt-in. No process or window is created by these tests."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pob_start as start


@unittest.skipUnless(sys.platform == "win32", "Windows launch options")
class PoBStartup(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(root)))
        self.exe = root / "Programs" / "Path of Building 2" / start.EXE
        self.exe.parent.mkdir(parents=True)
        self.exe.touch()
        self.running = self.enterContext(patch.object(start, "_running", return_value=False))
        self.child = self.enterContext(patch.object(start.subprocess, "Popen"))
        self.worker = self.enterContext(patch.object(start, "Thread"))
        self.enabled = {start.SETTING: True}

    def test_disabled_by_default_and_no_launch_for_truthy_strings(self):
        for data in ({}, {start.SETTING: False}, {start.SETTING: "true"}):
            self.assertEqual(start.start(data), "")
        self.running.assert_not_called()
        self.child.assert_not_called()

    def test_existing_instance_is_left_as_is(self):
        self.running.return_value = True
        self.assertEqual(start.start(self.enabled), "")
        self.running.assert_called_once_with(self.exe)
        self.child.assert_not_called()
        self.worker.assert_not_called()

    def test_only_the_fixed_executable_and_its_own_directory(self):
        self.assertEqual(start.start({**self.enabled, "path": "other.exe"}), "")
        self.child.assert_called_once()
        args, options = self.child.call_args
        self.assertEqual(args, ([str(self.exe)],))
        self.assertEqual(options["cwd"], self.exe.parent)
        self.assertFalse(options.get("shell"))
        self.assertEqual(options["startupinfo"].wShowWindow, 7)
        self.assertTrue(options["startupinfo"].dwFlags & start.subprocess.STARTF_USESHOWWINDOW)
        self.worker.return_value.start.assert_called_once()
        self.assertIs(self.worker.call_args.kwargs["args"][0], self.child.return_value)

    def test_absent_install_does_not_fall_back_to_a_different_copy(self):
        self.exe.unlink()
        other = self.exe.parent.with_name("Path of Building 2 - Cyclone") / start.EXE
        other.parent.mkdir()
        other.touch()
        self.assertEqual(start.start(self.enabled), start.MISSING)
        self.child.assert_not_called()

    def test_error_does_not_abort_waystone_or_attempt_to_open_another_copy(self):
        self.running.side_effect = OSError()
        self.assertEqual(start.start(self.enabled), start.UNAVAILABLE)
        self.child.assert_not_called()
        self.running.side_effect = None
        self.child.side_effect = PermissionError
        self.assertEqual(start.start(self.enabled), start.UNAVAILABLE)
        self.worker.assert_not_called()

    def test_bundle_library_directory_restored_even_if_launch_fails(self):
        kernel = Mock()
        self.child.side_effect = PermissionError
        with patch.object(sys, "_MEIPASS", "example", create=True), self.assertRaises(PermissionError):
            start._launch(self.exe, kernel)
        self.assertEqual(kernel.SetDllDirectoryW.call_args_list, [call(None), call("example")])

    def test_only_the_new_render_window_is_minimized_once(self):
        api = Mock()
        proc = Mock(pid=7)
        proc.poll.return_value = None
        api.IsIconic.return_value = False

        def pid(hwnd, result):
            result._obj.value = 42 if hwnd == 1 else 7
            return 1

        def name(hwnd, target, _):
            target.value = "SimpleGraphic Console Class" if hwnd == 2 else "GLFW30"
            return len(target.value)

        def windows(callback, _):
            for hwnd in (1, 2, 3, 4):
                if not callback(hwnd, 0):
                    break

        api.EnumWindows.side_effect = windows
        api.GetWindowThreadProcessId.side_effect = pid
        api.GetClassNameW.side_effect = name
        start._minimize_main(proc, api, start.time.monotonic() + 2)
        api.ShowWindow.assert_called_once_with(3, 7)
        api.ShowWindow.reset_mock()
        api.IsIconic.return_value = True
        start._minimize_main(proc, api, start.time.monotonic() + 2)
        api.ShowWindow.assert_not_called()
        api.EnumWindows.reset_mock()
        proc.poll.return_value = 0
        start._minimize_main(proc, api, start.time.monotonic() + 2)
        api.EnumWindows.assert_not_called()
