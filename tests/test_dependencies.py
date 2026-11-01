from __future__ import annotations

from pathlib import Path

import pytest

from agent_switcher.core import dependencies
from agent_switcher.core.dependencies import CodexInstaller, DependencyInstallError


class Response:
    status = 200

    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.closed = False

    def read(self, _size: int) -> bytes:
        return self.payload

    def close(self) -> None:
        self.closed = True


class Transport:
    def __init__(self, payload: bytes) -> None:
        self.response = Response(payload)
        self.requests = []

    def open(self, request, timeout: float):
        self.requests.append((request, timeout))
        return self.response

    @staticmethod
    def subprocess_environment(**updates):
        return dict(updates)


def test_windows_official_standalone_codex_path_is_discovered(tmp_path, monkeypatch):
    local_app_data = tmp_path / "Local"
    codex = local_app_data / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe"
    codex.parent.mkdir(parents=True)
    codex.write_bytes(b"exe")

    monkeypatch.setattr(dependencies.platform, "system", lambda: "Windows")
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.delenv("ProgramFiles", raising=False)

    assert dependencies.find_desktop_executable("codex") == str(codex)


def test_codex_installer_uses_official_script_and_continues_with_installed_cli(tmp_path, monkeypatch):
    transport = Transport(b"#!/bin/sh\necho installing\n")
    installer = CodexInstaller(proxy_config=transport, system_name="Linux")
    installed = tmp_path / "codex"
    commands = []
    statuses = []

    monkeypatch.setattr(installer, "_run", lambda command, on_line: commands.append(command))
    monkeypatch.setattr(dependencies, "find_codex_executable", lambda: str(installed))
    monkeypatch.setattr(dependencies.shutil, "which", lambda name: "/bin/sh" if name == "sh" else None)

    result = installer.install(on_status=statuses.append)

    request, timeout = transport.requests[0]
    assert request.full_url == "https://chatgpt.com/codex/install.sh"
    assert timeout == dependencies.INSTALL_TIMEOUT_SECONDS
    assert commands[0][0] == "/bin/sh"
    assert commands[0][1].endswith("install.sh")
    assert result == installed
    assert statuses[-1] == "Codex CLI is ready. Starting sign-in..."
    assert transport.response.closed is True


def test_codex_installer_rejects_oversized_script():
    transport = Transport(b"x" * (dependencies.MAX_INSTALLER_BYTES + 1))
    installer = CodexInstaller(proxy_config=transport, system_name="Linux")

    with pytest.raises(DependencyInstallError, match="safety limit"):
        installer.install()


def test_windows_install_command_is_noninteractive_and_process_scoped(tmp_path, monkeypatch):
    installer = CodexInstaller(system_name="Windows")
    monkeypatch.setattr(dependencies.shutil, "which", lambda name: "powershell.exe" if name == "powershell.exe" else None)

    command = installer._install_command(tmp_path / "install.ps1")

    assert command[:3] == ["powershell.exe", "-NoLogo", "-NoProfile"]
    assert "-NonInteractive" in command
    assert command[command.index("-ExecutionPolicy") + 1] == "Bypass"
    assert command[-2:] == ["-File", str(tmp_path / "install.ps1")]
