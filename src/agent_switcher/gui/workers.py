from __future__ import annotations

import threading

from PySide6.QtCore import QThread, Signal

from agent_switcher.core.login import DeviceLogin, DeviceLoginManager, LoginError
from agent_switcher.core.dependencies import CodexInstaller, DependencyInstallError
from agent_switcher.core.chatgpt import ChatGPTError, ChatGPTLogin, test_connection
from agent_switcher.core.providers.base import AccountLoginMode
from agent_switcher.core.store import Store, StoreError
from agent_switcher.core.store import Profile
from agent_switcher.core.vscode_bridge import ensure_vscode_bridge
from agent_switcher.core.usage import Usage
from agent_switcher.core.updater import check_for_update, download_update
from agent_switcher.core.chatgpt_desktop import DesktopRefreshResult, restart_chatgpt_desktop
from agent_switcher.core.client_sync import ClientSyncRequest, record_chatgpt_refresh
from agent_switcher import __version__

from .i18n import tr


class LoginWorker(QThread):
    url_ready = Signal(str)
    code_ready = Signal(str)
    line_ready = Signal(str)
    succeeded = Signal(object, object)
    failed = Signal(str)
    egress_attention = Signal(object)

    def __init__(self, store: Store, name: str, mode: AccountLoginMode, *, reconnect: bool = False) -> None:
        super().__init__()
        self.store = store
        self.name = name
        self.runner = (
            ChatGPTLogin(store) if mode == "chatgpt"
            else DeviceLogin(store.provider, mode=mode, proxy_config=store.proxy_config)
        )
        self.reconnect = reconnect
        self._egress_decision = threading.Event()
        self._egress_allowed = False

    def cancel(self) -> None:
        self.requestInterruption()
        self._egress_allowed = False
        self._egress_decision.set()
        self.runner.cancel()

    def resolve_egress(self, allowed: bool) -> None:
        self._egress_allowed = allowed
        self._egress_decision.set()

    def run(self) -> None:
        check = self.store.check_egress(self.name, "login")
        if self.isInterruptionRequested():
            return
        if check.needs_confirmation:
            self._egress_decision.clear()
            self.egress_attention.emit(check)
            while not self._egress_decision.wait(0.1):
                if self.isInterruptionRequested():
                    return
            if not self._egress_allowed:
                self.failed.emit(tr("Sign-in was cancelled by IP Guard."))
                return
        try:
            if isinstance(self.runner, ChatGPTLogin):
                profile = self.runner.sign_in(self.name, self.url_ready.emit, reconnect=self.reconnect)
                result = None
            else:
                profile, result = DeviceLoginManager(self.store, runner=self.runner).add_profile(
                    self.name,
                    on_url=self.url_ready.emit,
                    on_code=self.code_ready.emit,
                    on_line=self.line_ready.emit,
                )
        except (ChatGPTError, LoginError, StoreError) as exc:
            self.failed.emit(str(exc))
            return
        except Exception:
            self.failed.emit(tr("Sign-in failed."))
            return
        self.succeeded.emit(profile, result)


class ChatGPTTestWorker(QThread):
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, store: Store, name: str) -> None:
        super().__init__()
        self.store = store
        self.name = name

    def run(self) -> None:
        try:
            model = test_connection(self.store, self.name)
        except ChatGPTError as exc:
            self.failed.emit(str(exc))
        else:
            self.succeeded.emit(model)


class CodexInstallWorker(QThread):
    status_changed = Signal(str)
    line_ready = Signal(str)
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, store: Store) -> None:
        super().__init__()
        self.installer = CodexInstaller(
            proxy_config=store.proxy_config,
            activity_log=store.activity_log,
        )

    def cancel(self) -> None:
        self.requestInterruption()
        self.installer.cancel()

    def run(self) -> None:
        try:
            executable = self.installer.install(
                on_status=self.status_changed.emit,
                on_line=self.line_ready.emit,
            )
        except DependencyInstallError as exc:
            self.failed.emit(str(exc))
            return
        except Exception as exc:
            self.failed.emit(tr("Codex CLI installation failed: {error}", error=exc))
            return
        self.succeeded.emit(str(executable))


class UsageRefreshWorker(QThread):
    profile_started = Signal(str)
    usage_ready = Signal(str, object)
    egress_attention = Signal(object)

    def __init__(self, store: Store, profiles: list[Profile], delay_ms: int) -> None:
        super().__init__()
        self.store = store
        self.profiles = profiles
        self.delay_ms = delay_ms
        self._egress_decision = threading.Event()
        self._egress_allowed = False

    def resolve_egress(self, allowed: bool) -> None:
        self._egress_allowed = allowed
        self._egress_decision.set()

    def run(self) -> None:
        for index, profile in enumerate(self.profiles):
            if self.isInterruptionRequested():
                return
            self.profile_started.emit(profile.name)
            check = self.store.check_egress(profile.name, "usage_check")
            if check.needs_confirmation:
                self._egress_decision.clear()
                self.egress_attention.emit(check)
                while not self._egress_decision.wait(0.1):
                    if self.isInterruptionRequested():
                        return
                if not self._egress_allowed:
                    reason = (
                        tr("Usage check blocked because the public IP changed.")
                        if check.status == "changed"
                        else tr("Usage check blocked because the public IP could not be verified.")
                    )
                    self.usage_ready.emit(profile.name, Usage.unavailable(reason))
                    continue
            usage = self.store.fetch_usage(profile)
            self.usage_ready.emit(profile.name, usage)
            if index < len(self.profiles) - 1 and self.delay_ms > 0:
                self.msleep(self.delay_ms)


class EgressCheckWorker(QThread):
    checked = Signal(object)

    def __init__(self, store: Store, profile: str, purpose: str) -> None:
        super().__init__()
        self.store = store
        self.profile = profile
        self.purpose = purpose

    def run(self) -> None:
        self.checked.emit(self.store.check_egress(self.profile, self.purpose))


class BridgeInstallWorker(QThread):
    completed = Signal(object)

    def run(self) -> None:
        self.completed.emit(ensure_vscode_bridge())


class ChatGPTRestartWorker(QThread):
    completed = Signal(object)

    def __init__(self, request: ClientSyncRequest | None) -> None:
        super().__init__()
        self.request = request

    def run(self) -> None:
        try:
            result = restart_chatgpt_desktop()
            if self.request is not None:
                record_chatgpt_refresh(self.request, result)
        except Exception as exc:
            result = DesktopRefreshResult("failed", str(exc) or type(exc).__name__)
        self.completed.emit(result)


class UpdateCheckWorker(QThread):
    checked = Signal(object)
    failed = Signal(str)

    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store

    def run(self) -> None:
        try:
            info = check_for_update(
                __version__,
                proxy_config=self.store.proxy_config,
                activity_log=self.store.activity_log,
            )
        except Exception as exc:
            self.failed.emit(str(exc) or type(exc).__name__)
            return
        self.checked.emit(info)


class UpdateDownloadWorker(QThread):
    progress_changed = Signal(int)
    prepared = Signal(object)
    failed = Signal(str)

    def __init__(self, store: Store, info: object) -> None:
        super().__init__()
        self.store = store
        self.info = info

    def run(self) -> None:
        try:
            prepared = download_update(
                self.info,
                proxy_config=self.store.proxy_config,
                activity_log=self.store.activity_log,
                progress=self.progress_changed.emit,
            )
        except Exception as exc:
            self.failed.emit(str(exc) or type(exc).__name__)
            return
        self.prepared.emit(prepared)
