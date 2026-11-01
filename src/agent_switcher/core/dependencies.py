from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Callable, Optional
from urllib.request import Request

from .activity_log import ActivityLog, run_network_call
from .proxy import ProxyConfig


CODEX_INSTALLER_URLS = {
    "Windows": "https://chatgpt.com/codex/install.ps1",
    "Linux": "https://chatgpt.com/codex/install.sh",
    "Darwin": "https://chatgpt.com/codex/install.sh",
}
INSTALL_TIMEOUT_SECONDS = 30.0
MAX_INSTALLER_BYTES = 4 * 1024 * 1024

LineCallback = Optional[Callable[[str], None]]
StatusCallback = Optional[Callable[[str], None]]


class DependencyInstallError(RuntimeError):
    pass


def find_codex_executable() -> Optional[str]:
    return shutil.which("codex") or find_desktop_executable("codex")


def find_desktop_executable(name: str) -> Optional[str]:
    """Find CLIs omitted from the PATH inherited by desktop launchers."""
    home = Path.home()
    candidates: list[Path] = []
    is_windows = platform.system() == "Windows"
    if is_windows:
        suffixes = (".exe", ".cmd", ".bat", "")
        roots: list[Path] = []
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            local_root = Path(local_app_data)
            roots.extend(
                [
                    local_root / "Programs" / "OpenAI" / "Codex" / "bin",
                    local_root / "Programs" / "nodejs",
                ]
            )
        if os.environ.get("APPDATA"):
            roots.append(Path(os.environ["APPDATA"]) / "npm")
        if os.environ.get("ProgramFiles"):
            roots.append(Path(os.environ["ProgramFiles"]) / "nodejs")
        for root in roots:
            candidates.extend(root / f"{name}{suffix}" for suffix in suffixes)
    else:
        candidates.extend(
            [
                home / ".local" / "bin" / name,
                home / ".npm-global" / "bin" / name,
                home / ".npm" / "bin" / name,
                Path("/usr/local/bin") / name,
                Path("/opt/homebrew/bin") / name,
                Path("/snap/bin") / name,
            ]
        )
        nvm_root = Path(os.environ.get("NVM_DIR", str(home / ".nvm"))) / "versions" / "node"
        if nvm_root.is_dir():
            candidates.extend(
                sorted(nvm_root.glob(f"*/bin/{name}"), key=_node_version, reverse=True)
            )
    for candidate in candidates:
        if candidate.is_file() and (is_windows or os.access(candidate, os.X_OK)):
            return str(candidate)
    return None


class CodexInstaller:
    """Install the official standalone Codex CLI for the current user."""

    def __init__(
        self,
        *,
        proxy_config: Optional[ProxyConfig] = None,
        activity_log: Optional[ActivityLog] = None,
        system_name: Optional[str] = None,
    ) -> None:
        self.proxy_config = proxy_config or ProxyConfig()
        self.activity_log = activity_log
        self.system_name = system_name or platform.system()
        self.proc: Optional[subprocess.Popen[str]] = None
        self._stop = threading.Event()

    def cancel(self) -> None:
        self._stop.set()
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except OSError:
                pass

    def install(
        self,
        *,
        on_status: StatusCallback = None,
        on_line: LineCallback = None,
    ) -> Path:
        url = CODEX_INSTALLER_URLS.get(self.system_name)
        if url is None:
            raise DependencyInstallError(
                f"Automatic Codex CLI installation is not supported on {self.system_name or 'this system'}."
            )
        if on_status:
            on_status("Downloading the official Codex CLI installer from OpenAI...")
        script = run_network_call(
            self.activity_log,
            url,
            "dependency_install",
            lambda: self._download(url),
            describe=lambda value: {"success": True, "bytes": len(value)},
        )
        if self._stop.is_set():
            raise DependencyInstallError("Codex CLI installation was cancelled.")

        suffix = ".ps1" if self.system_name == "Windows" else ".sh"
        with tempfile.TemporaryDirectory(prefix="agent-switcher-codex-") as directory:
            script_path = Path(directory) / f"install{suffix}"
            script_path.write_bytes(script)
            command = self._install_command(script_path)
            if on_status:
                on_status("Installing Codex CLI for this user...")
            self._run(command, on_line=on_line)

        if self._stop.is_set():
            raise DependencyInstallError("Codex CLI installation was cancelled.")
        executable = find_codex_executable()
        if executable is None:
            raise DependencyInstallError(
                "Codex CLI installation finished, but the codex command could not be found."
            )
        if on_status:
            on_status("Codex CLI is ready. Starting sign-in...")
        return Path(executable)

    def _download(self, url: str) -> bytes:
        request = Request(
            url,
            headers={"Accept": "text/plain", "User-Agent": "agent-switcher-dependency-installer"},
            method="GET",
        )
        response = self.proxy_config.open(request, timeout=INSTALL_TIMEOUT_SECONDS)
        try:
            status = getattr(response, "status", 200)
            if status < 200 or status >= 300:
                raise DependencyInstallError(f"OpenAI installer download failed with HTTP {status}.")
            payload = response.read(MAX_INSTALLER_BYTES + 1)
        finally:
            close = getattr(response, "close", None)
            if close:
                close()
        if not payload:
            raise DependencyInstallError("OpenAI returned an empty Codex CLI installer.")
        if len(payload) > MAX_INSTALLER_BYTES:
            raise DependencyInstallError("The Codex CLI installer is larger than the safety limit.")
        return payload

    def _install_command(self, script_path: Path) -> list[str]:
        if self.system_name == "Windows":
            powershell = shutil.which("powershell.exe") or shutil.which("pwsh.exe") or shutil.which("pwsh")
            if powershell is None:
                raise DependencyInstallError("Windows PowerShell is required to install Codex CLI.")
            return [
                powershell,
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script_path),
            ]
        shell = shutil.which("sh") or "/bin/sh"
        return [shell, str(script_path)]

    def _run(self, command: list[str], *, on_line: LineCallback) -> None:
        environment = self.proxy_config.subprocess_environment(CODEX_NON_INTERACTIVE="1")
        no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0) if self.system_name == "Windows" else 0
        try:
            self.proc = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=environment,
                creationflags=no_window,
            )
        except OSError as exc:
            raise DependencyInstallError(f"Codex CLI installer could not start: {exc}") from exc
        assert self.proc.stdout is not None
        for raw_line in self.proc.stdout:
            line = raw_line.strip()
            if line and on_line:
                on_line(line)
            if self._stop.is_set():
                self.cancel()
                break
        returncode = self.proc.wait()
        if self._stop.is_set():
            raise DependencyInstallError("Codex CLI installation was cancelled.")
        if returncode != 0:
            raise DependencyInstallError(f"Codex CLI installer exited with code {returncode}.")


def _node_version(path: Path) -> tuple[int, ...]:
    values = re.findall(r"\d+", path.parent.parent.name)
    return tuple(int(value) for value in values)
