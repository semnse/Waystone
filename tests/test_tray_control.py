"""Невидимое окно, подставные значок и канал. Не обращаемся к системному трею."""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QByteArray, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QWidget

import tray_control as tc

HOME = Path("synthetic-profile-for-tray")


class FakeTray(QObject):
    activated = Signal(object)
    available = True

    @classmethod
    def isSystemTrayAvailable(cls):
        return cls.available

    def __init__(self, icon, parent):
        super().__init__(parent)
        self.image = icon
        self.visible = False
        self.menu = None

    def setToolTip(self, label):
        self.label = label

    def setContextMenu(self, menu):
        self.menu = menu

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def isVisible(self):
        return self.visible


class FakeApp(QObject):
    aboutToQuit = Signal()

    def __init__(self):
        super().__init__()
        self.auto_quit = True
        self.quit_count = 0
        self.saving = self.closing = False

    def setQuitOnLastWindowClosed(self, enabled):
        self.auto_quit = enabled

    def quitOnLastWindowClosed(self):
        return self.auto_quit

    def isSavingSession(self):
        return self.saving

    def closingDown(self):
        return self.closing

    def quit(self):
        self.quit_count += 1
        self.aboutToQuit.emit()


class HiddenWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        pic = QPixmap(16, 16)
        pic.fill(Qt.GlobalColor.blue)
        self.setWindowIcon(QIcon(pic))
        self.tracking = QTimer(self)
        self.tracking.start(2500)
        self.restored = self.cleaned = 0
        self.panel = True
        self.tray: tc.TrayControl | None = None

    def restore_window(self):
        self.restored += 1
        self.showNormal()

    def toggle_panel(self):
        self.panel = not self.panel

    def closeEvent(self, event):
        if self.tray and self.tray.handle_close(event):
            return
        self.cleaned += 1
        self.tracking.stop()
        if self.tray:
            self.tray.dispose()
        event.accept()


class TrayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication(["Synthetic tray tests"])

    def setUp(self):
        self.app = FakeApp()
        self.window = HiddenWindow()
        self.window.show()
        self.enterContext(patch.object(tc, "QSystemTrayIcon", FakeTray))
        self.enterContext(patch.object(FakeTray, "available", True))
        self.server = self.enterContext(patch.object(tc, "QLocalServer"))
        self.server.SocketOption = QLocalServer.SocketOption
        self.socket = self.enterContext(patch.object(tc, "QLocalSocket"))
        self.socket.LocalSocketState = QLocalSocket.LocalSocketState

    def start(self):
        self.tray = tc.TrayControl(self.window, self.window.toggle_panel, application=self.app)
        self.window.tray = self.tray
        return self.tray

    def tearDown(self):
        if self.window.tray:
            self.window.tray.dispose()
        self.window.hide()
        self.window.deleteLater()
        self.app.deleteLater()

    def test_close_hides_without_touching_panel_or_tracker(self):
        tray = self.start()
        self.assertTrue(tray.available)
        self.assertFalse(self.app.auto_quit)
        self.assertFalse(self.window.close())
        self.assertTrue(self.window.isHidden())
        self.assertTrue(self.window.tracking.isActive())
        self.assertTrue(self.window.panel)
        self.assertEqual(self.window.cleaned, 0)
        self.assertFalse(tray.exiting)
        self.assertTrue(tray._watch.isActive())
        self.assertEqual(self.app.quit_count, 0)

    def test_qt_application_policy_is_restored_without_quitting_the_test_runner(self):
        before = QApplication.quitOnLastWindowClosed()
        tray = tc.TrayControl(self.window, self.window.toggle_panel, tray_factory=FakeTray)
        self.window.tray = tray
        self.assertFalse(QApplication.quitOnLastWindowClosed())
        self.assertFalse(self.window.close())
        self.assertTrue(self.window.isHidden())
        tray.dispose()
        self.assertEqual(QApplication.quitOnLastWindowClosed(), before)

    def test_single_and_double_click_restore_but_context_click_does_not(self):
        tray = self.start()
        icon = tray.icon
        assert isinstance(icon, FakeTray)
        self.assertEqual(icon.label, "Waystone")
        self.window.close()
        icon.activated.emit(QSystemTrayIcon.ActivationReason.Context)
        self.assertTrue(self.window.isHidden())
        for index, reason in enumerate(("Trigger", "DoubleClick"), 1):
            icon.activated.emit(getattr(QSystemTrayIcon.ActivationReason, reason))
            self.assertTrue(self.window.isVisible())
            self.assertFalse(self.window.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
            self.assertEqual(self.window.restored, index)
            self.assertFalse(tray._watch.isActive())
            self.window.close()

    def test_menu_restores_toggles_and_performs_real_quit_only_once(self):
        tray = self.start()
        icon = tray.icon
        assert isinstance(icon, FakeTray) and tray.menu is not None
        self.assertIs(icon.menu, tray.menu)
        self.assertIs(tray.menu.parent(), self.window)
        actions = [a for a in tray.menu.actions() if not a.isSeparator()]
        self.assertEqual(
            [a.text() for a in actions],
            ["Открыть Waystone", "Панель поверх игры", "Выйти из Waystone"],
        )
        self.window.close()
        actions[1].trigger()
        self.assertFalse(self.window.panel)
        self.assertFalse(actions[1].isChecked())
        tray.panel_state(True)
        self.assertTrue(actions[1].isChecked())
        self.assertFalse(self.window.panel)
        self.assertTrue(self.window.isHidden())
        actions[0].trigger()
        self.assertEqual(self.window.restored, 1)
        self.window.close()
        actions[2].trigger()
        tray.request_exit()
        self.assertEqual((self.window.cleaned, self.app.quit_count), (1, 1))
        self.assertFalse(self.window.tracking.isActive())
        self.assertFalse(icon.visible)
        self.assertTrue(self.app.auto_quit)
        self.assertFalse(tray.available)

    def test_no_tray_minimizes_and_settings_can_exit(self):
        FakeTray.available = False
        tray = self.start()
        self.assertIsNone(tray.icon)
        self.assertFalse(self.window.close())
        self.assertTrue(self.window.isMinimized())
        self.assertFalse(self.window.isHidden())
        self.assertTrue(self.window.tracking.isActive())
        tray.request_exit()
        self.assertEqual((self.app.quit_count, self.window.cleaned), (1, 1))

    def test_tray_disappears_then_becomes_available_again(self):
        tray = self.start()
        self.window.close()
        FakeTray.available = False
        tray._check_tray()
        self.assertTrue(self.window.isMinimized())
        self.assertFalse(tray._watch.isActive())
        FakeTray.available = True
        tray.restore()
        self.window.close()
        self.assertTrue(self.window.isHidden())
        self.window.restore_window()
        tray._check_tray()
        self.assertFalse(tray._watch.isActive())

    def test_restore_maximized_state(self):
        tray = self.start()
        self.window.showMaximized()
        self.window.close()
        tray.restore()
        self.assertTrue(self.window.isMaximized())

    def test_system_session_close_is_accepted(self):
        tray = self.start()
        self.app.saving = True
        self.assertTrue(self.window.close())
        self.assertTrue(tray.exiting)
        self.assertEqual(self.window.cleaned, 1)
        self.assertEqual(self.app.quit_count, 0)
        self.app.aboutToQuit.emit()
        self.assertEqual(self.window.cleaned, 1)

    def test_about_to_quit_cleans_up_hidden_window_and_preserves_prior_policy(self):
        self.app.auto_quit = False
        tray = self.start()
        self.window.close()
        self.app.aboutToQuit.emit()
        self.assertEqual(self.window.cleaned, 1)
        self.assertFalse(self.app.auto_quit)
        self.assertFalse(tray._watch.isActive())
        tray.restore()
        self.assertTrue(self.window.isHidden())

    def test_same_user_server_opens_window_and_is_closed_before_exit(self):
        tray = self.start()
        server = self.server.return_value
        server.listen.return_value = True
        self.assertTrue(tray.listen(HOME))
        server.setSocketOptions.assert_called_once_with(QLocalServer.SocketOption.UserAccessOption)
        (channel,) = server.listen.call_args.args
        self.assertNotIn(HOME.name, channel)
        self.assertNotEqual(channel, tc._channel(HOME / "different"))
        server.serverName.return_value = channel
        server.isListening.return_value = True
        self.assertTrue(tray.listen(HOME))
        server.listen.assert_called_once()
        self.window.close()
        peer = MagicMock()
        server.hasPendingConnections.side_effect = [True, False]
        server.nextPendingConnection.return_value = peer
        server.newConnection.connect.call_args.args[0]()
        self.assertEqual(self.window.restored, 1)
        peer.write.assert_called_once_with(b"1")
        peer.disconnectFromServer.assert_called_once()
        peer.read.assert_not_called()
        tray.request_exit()
        server.close.assert_called_once()
        server.deleteLater.assert_called_once()
        self.assertFalse(tray.listen(HOME))
        self.server.removeServer.assert_not_called()

    def test_failed_listener_is_released_and_can_retry(self):
        tray = self.start()
        server = self.server.return_value
        server.listen.return_value = False
        self.assertFalse(tray.listen(HOME))
        server.close.assert_called_once()
        server.listen.return_value = True
        self.assertTrue(tray.listen(HOME))

    def test_aborted_relaunch_does_not_restore_window_or_leave_a_peer(self):
        tray = self.start()
        self.window.close()
        self.assertTrue(tray.listen(HOME))
        server = self.server.return_value
        peer = MagicMock()
        peer.state.return_value = QLocalSocket.LocalSocketState.UnconnectedState
        server.hasPendingConnections.side_effect = [True, True]
        server.nextPendingConnection.side_effect = [peer, None]
        server.newConnection.connect.call_args.args[0]()
        self.assertTrue(self.window.isHidden())
        peer.write.assert_not_called()
        peer.deleteLater.assert_called_once()

    def test_second_start_waits_for_acknowledgment_without_sending_profile_data(self):
        client = self.socket.return_value
        client.state.return_value = QLocalSocket.LocalSocketState.ConnectingState
        client.waitForConnected.return_value = True
        client.bytesAvailable.return_value = 0
        client.waitForReadyRead.return_value = True
        client.read.return_value = QByteArray(b"1")
        self.assertTrue(tc.TrayControl.restore_existing(HOME))
        client.connectToServer.assert_called_once_with(tc._channel(HOME))
        client.waitForConnected.assert_called_once_with(600)
        client.waitForReadyRead.assert_called_once_with(900)
        client.write.assert_not_called()
        client.abort.assert_called_once()
        client.read.return_value = QByteArray(b"?")
        self.assertFalse(tc.TrayControl.restore_existing(HOME))
        client.waitForReadyRead.return_value = False
        self.assertFalse(tc.TrayControl.restore_existing(HOME))
        client.waitForConnected.return_value = False
        self.assertFalse(tc.TrayControl.restore_existing(HOME))
        self.assertEqual(client.abort.call_count, 4)
