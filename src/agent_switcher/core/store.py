from __future__ import annotations

import os
import re
import inspect
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from filelock import FileLock, Timeout

from .chatgpt import USAGE_MESSAGE, connection_identity, read_connection, write_connection
from .identity import Identity
from .files import atomic_write
from .activity_log import ActivityLog
from .egress_guard import EgressCheck, EgressGuard
from .providers.base import Provider
from .providers.codex import CodexProvider
from .proxy import ProxyConfig
from .usage import Usage, read_profile_account_id

NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
PROFILE_RE = re.compile(r"^auth\.([A-Za-z0-9._-]+)\.json$")


class StoreError(Exception):
    pass


@dataclass(frozen=True)
class Profile:
    name: str
    active: bool
    path: Path
    identity: Identity
    chatgpt_connected: bool = False

    def as_dict(self) -> dict[str, object]:
        data = {
            "name": self.name,
            "active": self.active,
            "path": str(self.path),
            "identity": self.identity.as_dict(),
        }
        if self.chatgpt_connected:
            data["sign_in_method"] = "chatgpt"
        return data


@dataclass(frozen=True)
class ProfileDebugInfo:
    account_id: Optional[str]
    path: Path


@dataclass
class LoginTransaction:
    name: str
    previous_active: Optional[str]
    had_active_file: bool
    active_file_bytes: bytes
    had_auth_file: bool
    auth_file_bytes: bytes
    closed: bool = False


class Store:
    def __init__(
        self,
        provider: Optional[Provider] = None,
        activity_log: Optional[ActivityLog] = None,
        proxy_config: Optional[ProxyConfig] = None,
        egress_guard: Optional[EgressGuard] = None,
    ) -> None:
        self.provider = provider or CodexProvider()
        self.home = self.provider.home()
        self.auth_file = self.provider.auth_file()
        self.active_file = self.home / ".active"
        self.chatgpt_directory = self.home / ".agent-switcher" / "chatgpt"
        self.chatgpt_active_file = self.chatgpt_directory / ".active"
        self.chatgpt_lock = FileLock(self.chatgpt_directory / ".lock", timeout=10, mode=0o600)
        self.activity_log = activity_log or ActivityLog.for_provider_home(self.home)
        self.proxy_config = proxy_config or ProxyConfig()
        self.egress_guard = egress_guard or EgressGuard(
            self.activity_log.path.parent / "egress.json",
            activity_log=self.activity_log,
            enabled=False,
        )

    def set_proxy_config(self, proxy_config: ProxyConfig) -> None:
        proxy_config.validate()
        self.proxy_config = proxy_config

    def set_egress_guard_enabled(self, enabled: bool) -> None:
        self.egress_guard.set_enabled(enabled)

    def check_egress(self, profile: str, purpose: str) -> EgressCheck:
        return self.egress_guard.check(profile, purpose, self.proxy_config)

    def approve_egress(self, result: EgressCheck) -> None:
        self.egress_guard.approve(result)

    def profile_path(self, name: str) -> Path:
        self.validate_name(name)
        return self.home / f"auth.{name}.json"

    def chatgpt_path(self, name: str) -> Path:
        self.validate_name(name)
        return self.chatgpt_directory / f"auth.{name}.json"

    def validate_name(self, name: str) -> None:
        if not NAME_RE.fullmatch(name):
            raise StoreError("Profile names may contain only letters, digits, dot, dash, or underscore.")

    def profiles(self) -> list[str]:
        if not self.home.is_dir():
            return []
        names = set()
        for directory in (self.home, self.chatgpt_directory):
            if directory.is_dir():
                for entry in directory.iterdir():
                    match = PROFILE_RE.fullmatch(entry.name)
                    if match and entry.is_file():
                        names.add(match.group(1))
        return sorted(names)

    def active(self) -> Optional[str]:
        name = self._read_active(self.chatgpt_active_file)
        if name and NAME_RE.fullmatch(name) and self.chatgpt_path(name).is_file():
            return name
        return self.codex_active()

    def codex_active(self) -> Optional[str]:
        return self._read_active(self.active_file)

    @staticmethod
    def _read_active(path: Path) -> Optional[str]:
        try:
            value = path.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return value or None

    def set_active(self, name: Optional[str]) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        if name is None:
            self._unlink(self.active_file)
            return
        self.validate_name(name)
        self._atomic_write(self.active_file, (name + "\n").encode("utf-8"))
        self._unlink(self.chatgpt_active_file)

    def profile(self, name: str) -> Profile:
        path = self.profile_path(name)
        active = self.active() == name
        if not path.is_file():
            path = self.chatgpt_path(name)
            if not path.is_file():
                raise StoreError(f"{name} has no saved credentials.")
            return Profile(name, active, path, connection_identity(path), chatgpt_connected=True)
        source = self.auth_file if self.codex_active() == name and self.auth_file.is_file() else path
        return Profile(name=name, active=active, path=path, identity=self.provider.parse_identity(source))

    def save_chatgpt_profile(self, name: str, data: dict, *, reconnect: bool) -> Profile:
        with self.chatgpt_lock:
            path = self.chatgpt_path(name)
            if reconnect:
                if read_connection(path).get("client_id") != data["client_id"]:
                    raise StoreError("This ChatGPT registration changed during sign-in. Try again.")
            elif path.exists() or self.profile_path(name).exists():
                raise StoreError(f"{name} already exists.")
            write_connection(path, data)
            if not reconnect:
                try:
                    self._atomic_write(self.chatgpt_active_file, (name + "\n").encode("utf-8"))
                except OSError:
                    self._unlink(path)
                    raise
        return self.profile(name)

    def profile_list(self) -> list[Profile]:
        return [self.profile(name) for name in self.profiles()]

    def current_profile(self) -> Optional[Profile]:
        name = self.active()
        if not name:
            return None
        try:
            return self.profile(name)
        except StoreError:
            return None

    def running_processes(self) -> list[str]:
        return self.provider.running_processes()

    def fetch_usage(self, profile: Profile) -> Usage:
        if profile.chatgpt_connected:
            return Usage.unavailable(USAGE_MESSAGE)
        fetcher = getattr(self.provider, "fetch_usage", None)
        if not callable(fetcher):
            return Usage.unavailable("Usage is not supported by this provider.")
        try:
            current = self.codex_active()
            active = current == profile.name
            credential_path = self.auth_file if active and self.auth_file.is_file() else profile.path
            usage_profile = Profile(
                name=profile.name,
                active=active,
                path=credential_path,
                identity=profile.identity,
            )
            parameters = inspect.signature(fetcher).parameters
            kwargs = {}
            if "activity_log" in parameters:
                kwargs["activity_log"] = self.activity_log
            if "proxy_config" in parameters:
                kwargs["proxy_config"] = self.proxy_config
            return fetcher(usage_profile, **kwargs)
        except Exception as exc:
            return Usage.unavailable(f"Usage is unavailable: {type(exc).__name__}.")

    def profile_debug_info(self, profile: Profile) -> ProfileDebugInfo:
        if profile.chatgpt_connected:
            return ProfileDebugInfo(account_id=read_connection(profile.path).get("subject"), path=profile.path)
        return ProfileDebugInfo(account_id=read_profile_account_id(profile), path=profile.path)

    def sync_live(self) -> Optional[str]:
        """Save live auth.json into the active profile before switching away."""
        current = self.codex_active()
        if current and self.auth_file.is_file():
            self._atomic_copy(self.auth_file, self.profile_path(current))
            return current
        return None

    def switch(self, name: str) -> Optional[str]:
        try:
            with self.chatgpt_lock:
                target = self.profile(name)
                previous = self.active()
                if target.chatgpt_connected:
                    self._atomic_write(self.chatgpt_active_file, (name + "\n").encode("utf-8"))
                else:
                    self._prepare_file_credentials()
                    self.sync_live()
                    self._atomic_copy(target.path, self.auth_file)
                    self.set_active(name)
                self.activity_log.append("switch", {"from": previous, "to": name})
                return previous
        except Timeout as exc:
            raise StoreError("Another Agent Switcher process is updating accounts. Try again.") from exc

    def rename(self, old: str, new: str) -> None:
        try:
            with self.chatgpt_lock:
                profile = self.profile(old)
                native_path, connected_path = self.profile_path(new), self.chatgpt_path(new)
                if native_path.exists() or connected_path.exists():
                    raise StoreError(f"{new} already exists.")
                profile.path.replace(connected_path if profile.chatgpt_connected else native_path)
                if profile.chatgpt_connected and profile.active:
                    self._atomic_write(self.chatgpt_active_file, (new + "\n").encode("utf-8"))
                elif not profile.chatgpt_connected and self.codex_active() == old:
                    self._atomic_write(self.active_file, (new + "\n").encode("utf-8"))
                self.egress_guard.rename_profile(old, new)
        except Timeout as exc:
            raise StoreError("Another Agent Switcher process is updating accounts. Try again.") from exc

    def delete(self, name: str) -> None:
        try:
            with self.chatgpt_lock:
                profile = self.profile(name)
                profile.path.unlink()
                if profile.chatgpt_connected and profile.active:
                    self._unlink(self.chatgpt_active_file)
                elif not profile.chatgpt_connected and self.codex_active() == name:
                    self.set_active(None)
                self.egress_guard.delete_profile(name)
        except Timeout as exc:
            raise StoreError("Another Agent Switcher process is updating accounts. Try again.") from exc

    def begin_login(self, name: str) -> LoginTransaction:
        self.validate_name(name)
        if self.profile_path(name).exists() or self.chatgpt_path(name).exists():
            raise StoreError(f"{name} already exists.")

        self._prepare_file_credentials()
        had_active_file, active_bytes = self._read_snapshot(self.active_file)
        had_auth_file, auth_bytes = self._read_snapshot(self.auth_file)
        previous = self.sync_live()
        self._unlink(self.auth_file)
        return LoginTransaction(
            name=name,
            previous_active=previous,
            had_active_file=had_active_file,
            active_file_bytes=active_bytes,
            had_auth_file=had_auth_file,
            auth_file_bytes=auth_bytes,
        )

    def commit_login(self, transaction: LoginTransaction) -> Profile:
        self._ensure_open(transaction)
        if not self.auth_file.is_file():
            raise StoreError("Login did not create auth.json.")
        try:
            with self.chatgpt_lock:
                target = self.profile_path(transaction.name)
                if target.exists() or self.chatgpt_path(transaction.name).exists():
                    raise StoreError(f"{transaction.name} already exists.")
                self._atomic_copy(self.auth_file, target)
                self.set_active(transaction.name)
                transaction.closed = True
        except Timeout as exc:
            raise StoreError("Another Agent Switcher process is updating accounts. Try again.") from exc
        return self.profile(transaction.name)

    def rollback_login(self, transaction: LoginTransaction) -> None:
        if transaction.closed:
            return
        if transaction.had_auth_file:
            self._atomic_write(self.auth_file, transaction.auth_file_bytes)
        else:
            self._unlink(self.auth_file)

        if transaction.had_active_file:
            self._atomic_write(self.active_file, transaction.active_file_bytes)
        else:
            self._unlink(self.active_file)
        transaction.closed = True

    def _ensure_open(self, transaction: LoginTransaction) -> None:
        if transaction.closed:
            raise StoreError("Login transaction is already closed.")

    def _prepare_file_credentials(self) -> None:
        prepare = getattr(self.provider, "prepare_file_credentials", None)
        if not callable(prepare):
            return
        try:
            prepare()
        except OSError as exc:
            raise StoreError(f"Could not configure file-based credentials: {exc}") from exc

    def _read_snapshot(self, path: Path) -> tuple[bool, bytes]:
        try:
            return True, path.read_bytes()
        except OSError:
            return False, b""

    def _atomic_copy(self, source: Path, target: Path) -> None:
        data = source.read_bytes()
        self._atomic_write(target, data)
        try:
            os.utime(target, ns=(source.stat().st_atime_ns, source.stat().st_mtime_ns))
        except OSError:
            pass

    def _atomic_write(self, target: Path, data: bytes) -> None:
        atomic_write(target, data)

    def _unlink(self, path: Path) -> None:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
