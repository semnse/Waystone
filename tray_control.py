"""Закрытие окна, настоящий выход и повторное открытие Waystone через локальный канал."""

import hashlib
import os
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Slot
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

_CLICK = {QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick}


def _channel(home: Path) -> str:
    # Не раскрывать путь и имя пользователя в имени канала Windows.
    path = os.path.normcase(os.path.abspath(home))
    return "Waystone-open-" + hashlib.sha256(os.fsencode(path)).hexdigest()[:32]


class TrayControl(QObject):
    """Создаётся владельцем QLockFile. Крестик оставляет таймеры и отдельную панель в покое."""

    def __init__(self, window, toggle_panel: Callable[[], None], *, tray_factory=None, application=None):
        super().__init__(window)
        self.window = window
        self._toggle_panel = toggle_panel
        self._factory = tray_factory or QSystemTrayIcon
        if application is None:
            active = QApplication.instance()
            if not isinstance(active, QApplication):
                raise RuntimeError("Для значка Waystone необходимо приложение Qt.")
            application = active
        self._app = application
        self.icon = None
        self.menu: QMenu | None = None
        self.panel_action = None
        self._server: QLocalServer | None = None
        self._disposed = False
        self.exiting = False
        self._maximized = False
        self._watch = QTimer(self)
        self._watch.setInterval(2500)
        self._watch.timeout.connect(self._check_tray)
        self._previous_quit = self._app.quitOnLastWindowClosed()
        self._app.setQuitOnLastWindowClosed(False)
        self._app.aboutToQuit.connect(self._shutdown)
        self._install()

    @property
    def available(self) -> bool:
        return bool(self.icon and self._factory.isSystemTrayAvailable() and self.icon.isVisible())

    def _install(self):
        if not self._factory.isSystemTrayAvailable() or self.window.windowIcon().isNull():
            return
        if self.icon is None:
            # QSystemTrayIcon не владеет меню. Оба объекта имеют родителя.
            self.menu = QMenu(self.window)
            self.menu.addAction("Открыть Waystone").triggered.connect(self.restore)
            self.panel_action = self.menu.addAction("Панель поверх игры")
            self.panel_action.setCheckable(True)
            self.panel_action.setChecked(True)
            self.panel_action.triggered.connect(self._toggle)
            self.menu.addSeparator()
            self.menu.addAction("Выйти из Waystone").triggered.connect(self.request_exit)
            self.icon = self._factory(self.window.windowIcon(), self)
            self.icon.setToolTip("Waystone")
            self.icon.setContextMenu(self.menu)
            self.icon.activated.connect(self._activate)
        if not self.icon.isVisible():
            self.icon.show()

    def _activate(self, reason):
        if reason in _CLICK:
            self.restore()

    def panel_state(self, enabled):
        if self.panel_action is not None and not self._disposed and self.panel_action.isChecked() != enabled:
            self.panel_action.setChecked(enabled)

    @Slot()
    def _toggle(self):
        if not self.exiting:
            self._toggle_panel()

    @Slot()
    def restore(self):
        if self.exiting:
            return
        self._watch.stop()
        maximized = self._maximized or self.window.isMaximized()
        self._maximized = False
        self.window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.window.restore_window()
        if maximized:
            self.window.showMaximized()

    def handle_close(self, event) -> bool:
        """True означает, что обычная очистка Window.closeEvent в этот раз не нужна."""
        if self.exiting or self._app.isSavingSession() or self._app.closingDown():
            self.exiting = True
            return False
        event.ignore()
        self._maximized = self.window.isMaximized()
        self._install()
        if self.available:
            self.window.hide()
            self._watch.start()
        else:
            self.window.showMinimized()
        return True

    @Slot()
    def _check_tray(self):
        # Не оставлять скрытое окно без способа открыть его после перезапуска Explorer.
        if self.exiting or not self.window.isHidden():
            self._watch.stop()
            self._maximized = False
        elif not self.available:
            self._watch.stop()
            self.window.showMinimized()

    @Slot()
    def request_exit(self):
        """Общий обработчик для меню и кнопки в настройках, в том числе без трея."""
        if self.exiting:
            return
        self._shutdown()
        self._app.quit()

    @Slot()
    def _shutdown(self):
        # aboutToQuit может прийти при скрытом главном окне, в том числе при выходе из Windows.
        if self._disposed:
            return
        self.exiting = True
        self.window.close()
        self.dispose()

    def dispose(self):
        """Идемпотентная очистка. Вызывать и из принятого Window.closeEvent."""
        if self._disposed:
            return
        self._disposed = self.exiting = True
        self._watch.stop()
        self._close_server()
        if self.icon is not None:
            self.icon.hide()
            self.icon.deleteLater()
            self.icon = None
        if self.menu is not None:
            self.menu.hide()
            self.menu.deleteLater()
            self.menu = None
        self._app.aboutToQuit.disconnect(self._shutdown)
        self._app.setQuitOnLastWindowClosed(self._previous_quit)

    def _close_server(self):
        # В Windows removeServer ничего не делает. Не удаляем чужие сокеты на других платформах.
        if self._server is not None:
            self._server.close()
            self._server.deleteLater()
            self._server = None

    def listen(self, home: Path) -> bool:
        """Вызвать только после успешного захвата блокировки основным процессом."""
        if self.exiting:
            return False
        name = _channel(home)
        if self._server and self._server.serverName() == name and self._server.isListening():
            return True
        self._close_server()
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._open_requested)
        if not self._server.listen(name):
            self._close_server()
            return False
        return True

    @Slot()
    def _open_requested(self):
        # Подключение само означает «открыть». Команд и данных от клиента нет.
        server = self._server
        while server and server.hasPendingConnections():
            peer = server.nextPendingConnection()
            if peer is None:
                break
            if peer.state() == QLocalSocket.LocalSocketState.UnconnectedState:
                peer.deleteLater()
                continue
            peer.disconnected.connect(peer.deleteLater)
            if not self.exiting:
                self.restore()
                peer.write(b"1")
            peer.disconnectFromServer()

    @staticmethod
    def restore_existing(home: Path) -> bool:
        """Второй процесс ждёт подтверждения от работающего окна ограниченное время."""
        client = QLocalSocket()
        try:
            client.connectToServer(_channel(home))
            if client.state() != QLocalSocket.LocalSocketState.ConnectedState and not client.waitForConnected(
                600
            ):
                return False
            if not client.bytesAvailable() and not client.waitForReadyRead(900):
                return False
            return client.read(1) == b"1"
        finally:
            client.abort()
