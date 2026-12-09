from __future__ import annotations

from collections.abc import Callable
from typing import Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QRadioButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from agent_switcher.core.store import Store, StoreError
from agent_switcher.core.providers.base import AccountLoginMode
from agent_switcher.core.dependencies import find_codex_executable

from .workers import CodexInstallWorker, LoginWorker
from .icons import set_action_icon
from .window_surface import create_shadowed_surface
from .i18n import tr
from .help import add_context_help
from .egress_prompt import confirm_egress
from .message_box import show_message


class AddAccountDialog(QDialog):
    def __init__(
        self,
        store: Store,
        parent: Optional[QWidget] = None,
        *,
        on_suppress_ip_guard: Optional[Callable[[], None]] = None,
        reconnect_name: Optional[str] = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.on_suppress_ip_guard = on_suppress_ip_guard
        self.worker: Optional[LoginWorker] = None
        self.install_worker: Optional[CodexInstallWorker] = None
        self.result_name: Optional[str] = None
        self.reconnect_name = reconnect_name
        self._closing = False

        self.setWindowTitle(tr("Reconnect ChatGPT") if reconnect_name else tr("Add account"))
        self.setModal(True)
        self.setMinimumWidth(500)

        _surface, root = create_shadowed_surface(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)
        self.help_button = add_context_help(root, "add_account", self)

        intro = QLabel(tr(
            "Sign in again to renew this ChatGPT connection." if reconnect_name
            else "Give the account a name, then choose how to sign in."
        ))
        intro.setWordWrap(True)
        root.addWidget(intro)

        name_row = QHBoxLayout()
        name_row.addWidget(QLabel(tr("Name")))
        self.name_edit = QLineEdit(reconnect_name or self._default_profile_name())
        self.name_edit.setReadOnly(reconnect_name is not None)
        self.name_edit.setPlaceholderText(tr("work"))
        name_row.addWidget(self.name_edit, 1)
        root.addLayout(name_row)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel(tr("Sign-in method")))
        self.browser_radio = QRadioButton(tr("Browser"))
        self.browser_radio.setChecked(True)
        self.browser_radio.setToolTip(tr("Open browser OAuth sign-in on this computer"))
        mode_row.addWidget(self.browser_radio)
        self.device_radio = QRadioButton(tr("Device code"))
        self.device_radio.setToolTip(tr("Show a link and one-time code"))
        mode_row.addWidget(self.device_radio)
        self.chatgpt_radio = QRadioButton(tr("ChatGPT"))
        self.chatgpt_radio.setToolTip(tr("Connect Agent Switcher to your ChatGPT account"))
        mode_row.addWidget(self.chatgpt_radio)
        mode_row.addStretch(1)
        mode_widget = QWidget()
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_widget.setLayout(mode_row)
        mode_widget.setVisible(reconnect_name is None)
        root.addWidget(mode_widget)

        self.start_button = QPushButton(tr("Start sign-in"))
        set_action_icon(self.start_button, "fa5s.sign-in-alt")
        self.start_button.clicked.connect(self.start_login)
        root.addWidget(self.start_button)

        self.steps_widget = QWidget()
        steps = QVBoxLayout(self.steps_widget)
        steps.setContentsMargins(0, 0, 0, 0)
        steps.setSpacing(8)

        self.url_widget = QWidget()
        url_layout = QVBoxLayout(self.url_widget)
        url_layout.setContentsMargins(0, 0, 0, 0)
        self.url_heading = QLabel(tr("Manual fallback link"))
        url_layout.addWidget(self.url_heading)
        url_row = QHBoxLayout()
        self.url_edit = QLineEdit()
        self.url_edit.setReadOnly(True)
        url_row.addWidget(self.url_edit, 1)
        self.copy_url_button = QPushButton(tr("Copy"))
        set_action_icon(self.copy_url_button, "fa5s.copy")
        self.copy_url_button.clicked.connect(lambda: self.copy_text(self.url_edit.text()))
        url_row.addWidget(self.copy_url_button)
        self.open_url_button = QPushButton(tr("Open"))
        set_action_icon(self.open_url_button, "fa5s.external-link-alt")
        self.open_url_button.clicked.connect(self.open_url)
        url_row.addWidget(self.open_url_button)
        url_layout.addLayout(url_row)
        steps.addWidget(self.url_widget)

        self.code_widget = QWidget()
        code_layout = QVBoxLayout(self.code_widget)
        code_layout.setContentsMargins(0, 0, 0, 0)
        self.code_heading = QLabel(tr("2. Enter this code"))
        code_layout.addWidget(self.code_heading)
        code_frame = QFrame()
        code_frame.setFrameShape(QFrame.Shape.StyledPanel)
        code_row = QHBoxLayout(code_frame)
        self.code_label = QLabel("------")
        self.code_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        font = self.code_label.font()
        font.setFamily("monospace")
        font.setPointSize(24)
        font.setBold(True)
        self.code_label.setFont(font)
        code_row.addWidget(self.code_label, 1, Qt.AlignmentFlag.AlignCenter)
        self.copy_code_button = QPushButton(tr("Copy"))
        set_action_icon(self.copy_code_button, "fa5s.copy")
        self.copy_code_button.clicked.connect(lambda: self.copy_text(self.code_label.text()))
        code_row.addWidget(self.copy_code_button)
        code_layout.addWidget(code_frame)
        steps.addWidget(self.code_widget)
        self.steps_widget.hide()
        root.addWidget(self.steps_widget)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName(tr("Installation progress"))
        self.progress.hide()
        root.addWidget(self.progress)

        self.raw_toggle = QPushButton(tr("Show raw output"))
        set_action_icon(self.raw_toggle, "fa5s.terminal")
        self.raw_toggle.clicked.connect(self.toggle_raw_output)
        root.addWidget(self.raw_toggle)
        self.raw_output = QTextEdit()
        self.raw_output.setReadOnly(True)
        self.raw_output.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.raw_output.hide()
        root.addWidget(self.raw_output)

        self.close_button = QPushButton(tr("Close"))
        set_action_icon(self.close_button, "fa5s.times")
        self.close_button.clicked.connect(self.reject)
        root.addWidget(self.close_button)
        self.chatgpt_radio.toggled.connect(self._update_login_method)
        if reconnect_name:
            self.chatgpt_radio.setChecked(True)

    def _update_login_method(self, chatgpt: bool) -> None:
        self.start_button.setText(tr("Continue with ChatGPT" if chatgpt else "Start sign-in"))
        self.raw_toggle.setVisible(not chatgpt)
        self.raw_output.hide()
        self.steps_widget.hide()
        self.status_label.clear()

    def _default_profile_name(self) -> str:
        existing = set(self.store.profiles())
        index = 1
        while f"account{index}" in existing:
            index += 1
        return f"account{index}"

    def start_login(self) -> None:
        name = self.name_edit.text().strip()
        try:
            self.store.validate_name(name)
        except StoreError as exc:
            self.status_label.setText(tr(str(exc)))
            return
        if not self.reconnect_name and name in self.store.profiles():
            self.status_label.setText(tr("{name} already exists. Pick another name.", name=name))
            return

        self.result_name = name
        if self.chatgpt_radio.isChecked():
            self._start_login(name, "chatgpt")
            return
        mode: AccountLoginMode = "browser" if self.browser_radio.isChecked() else "device"
        if find_codex_executable() is None:
            answer = show_message(
                self,
                QMessageBox.Icon.Question,
                tr("Codex CLI is required"),
                tr(
                    "Agent Switcher needs Codex CLI to sign in. It can download and install the official OpenAI CLI for this user. No administrator access or Node.js is required.\n\nContinue?"
                ),
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Ok,
                {
                    QMessageBox.StandardButton.Ok: "Install Codex",
                    QMessageBox.StandardButton.Cancel: "Cancel",
                },
            )
            if answer != QMessageBox.StandardButton.Ok:
                self.status_label.setText(tr("Codex CLI installation was cancelled."))
                return
            self._start_codex_install(name, mode)
            return
        self._start_login(name, mode)

    def _set_form_enabled(self, enabled: bool) -> None:
        self.name_edit.setEnabled(enabled)
        self.browser_radio.setEnabled(enabled)
        self.device_radio.setEnabled(enabled)
        self.chatgpt_radio.setEnabled(enabled)
        self.start_button.setEnabled(enabled)

    def _start_codex_install(self, name: str, mode: AccountLoginMode) -> None:
        self._set_form_enabled(False)
        self.start_button.setText(tr("Installing Codex..."))
        self.status_label.setText(tr("Downloading the official Codex CLI installer from OpenAI..."))
        self.progress.show()
        self.install_worker = CodexInstallWorker(self.store)
        self.install_worker.status_changed.connect(lambda value: self.status_label.setText(tr(value)))
        self.install_worker.line_ready.connect(self.on_line)
        self.install_worker.succeeded.connect(lambda _path: self._on_codex_installed(name, mode))
        self.install_worker.failed.connect(self._on_codex_install_failed)
        self.install_worker.finished.connect(self.install_worker.deleteLater)
        self.install_worker.start()

    def _on_codex_installed(self, name: str, mode: AccountLoginMode) -> None:
        self.install_worker = None
        self.progress.hide()
        self._start_login(name, mode)

    def _on_codex_install_failed(self, error: str) -> None:
        self.install_worker = None
        self.progress.hide()
        self.status_label.setText(tr(error or "Codex CLI installation failed."))
        self.start_button.setText(tr("Try again"))
        self._set_form_enabled(True)

    def _start_login(self, name: str, mode: AccountLoginMode) -> None:
        self._set_form_enabled(False)
        self.url_edit.clear()
        self.code_label.setText("------")
        if mode != "device":
            self.start_button.setText(tr("Waiting for browser..."))
            self.steps_widget.hide()
            self.status_label.setText(tr("Waiting for browser sign-in to complete..."))
        else:
            self.start_button.setText(tr("Waiting for device sign-in..."))
            self.url_heading.setText(tr("1. Open this link"))
            self.url_widget.show()
            self.code_widget.show()
            self.steps_widget.show()
            self.status_label.setText(tr("Starting device sign-in..."))

        self.worker = LoginWorker(self.store, name, mode, reconnect=self.reconnect_name is not None)
        self.worker.url_ready.connect(self.on_url)
        self.worker.code_ready.connect(self.on_code)
        self.worker.line_ready.connect(self.on_line)
        self.worker.egress_attention.connect(self.on_egress_attention)
        self.worker.succeeded.connect(self.on_success)
        self.worker.failed.connect(self.on_failure)
        self.worker.finished.connect(self._on_login_finished)
        self.worker.finished.connect(self.worker.deleteLater)
        self.worker.start()

    def on_egress_attention(self, result: object) -> None:
        if self.worker is not None and not self._closing:
            self.worker.resolve_egress(
                confirm_egress(self.store, result, self, self.on_suppress_ip_guard)
            )

    def on_url(self, url: str) -> None:
        if self._closing:
            return
        if self.chatgpt_radio.isChecked():
            self.open_url_for_chatgpt(url)
            return
        self.url_edit.setText(url)
        self.url_widget.show()
        self.steps_widget.show()
        if self.browser_radio.isChecked():
            self.url_heading.setText(tr("Browser did not open? Use this link"))
            self.code_widget.hide()
            self.status_label.setText(
                tr("Waiting for browser sign-in. The link is available as a manual fallback.")
            )
        else:
            self.status_label.setText(tr("Open the link and enter the code."))

    def on_code(self, code: str) -> None:
        self.code_label.setText(code)

    def on_line(self, line: str) -> None:
        self.raw_output.append(line)

    def on_success(self, _profile: object, _result: object) -> None:
        if not self._closing:
            self.accept()

    def on_failure(self, error: str) -> None:
        if self._closing:
            return
        if self.chatgpt_radio.isChecked():
            self.url_edit.clear()
            self.steps_widget.hide()
        self.status_label.setText(tr(error or "Sign-in failed."))
        self.start_button.setText(tr("Try again"))
        self._set_form_enabled(True)

    def _on_login_finished(self) -> None:
        self.worker = None
        if self._closing:
            super().reject()

    def toggle_raw_output(self) -> None:
        visible = not self.raw_output.isVisible()
        self.raw_output.setVisible(visible)
        self.raw_toggle.setText(tr("Hide raw output" if visible else "Show raw output"))

    def copy_text(self, text: str) -> None:
        if not text or text.startswith("-"):
            return
        QApplication.clipboard().setText(text)
        self.status_label.setText(tr("Copied."))

    def open_url(self) -> None:
        url = self.url_edit.text()
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def open_url_for_chatgpt(self, url: str) -> None:
        self.url_edit.setText(url)
        self.url_heading.setText(tr("Browser did not open? Use this link"))
        self.url_widget.show()
        self.code_widget.hide()
        self.steps_widget.show()
        QDesktopServices.openUrl(QUrl(url))

    def reject(self) -> None:
        if self.install_worker is not None and self.install_worker.isRunning():
            self.install_worker.cancel()
            self.install_worker.wait(3000)
        if self.worker is not None and self.worker.isRunning():
            self._closing = True
            self.worker.cancel()
            self.close_button.setEnabled(False)
            self.url_edit.clear()
            self.steps_widget.hide()
            self.status_label.setText(tr("Cancelling sign-in..."))
            return
        super().reject()

    def closeEvent(self, event) -> None:
        self.reject()
        if self.worker is not None and self.worker.isRunning():
            event.ignore()
        else:
            event.accept()
