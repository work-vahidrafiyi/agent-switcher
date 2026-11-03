import os
import signal
import subprocess
from pathlib import Path

import pytest

from agent_switcher.core import chatgpt_desktop
from agent_switcher.core.chatgpt_desktop import DesktopRefreshResult


@pytest.mark.skipif(os.name == "nt", reason="Linux /proc fixture uses symlinks")
def test_linux_detection_finds_only_main_chatgpt_process(tmp_path):
    executable = tmp_path / "ChatGPT"
    executable.write_bytes(b"app")
    root = tmp_path / "proc"
    for pid, arguments in (("101", b"ChatGPT\0"), ("102", b"ChatGPT\0--type=renderer\0")):
        process = root / pid
        process.mkdir(parents=True)
        (process / "exe").symlink_to(executable)
        (process / "cmdline").write_bytes(arguments)

    assert chatgpt_desktop._linux_main_processes(root) == [(101, executable)]


def test_linux_restart_targets_chatgpt_and_relaunches_it(monkeypatch, tmp_path):
    launcher = tmp_path / "chatgpt"
    launcher.write_bytes(b"app")
    target = tmp_path / "ChatGPT"
    target.write_bytes(b"app")
    calls = []
    reopened = []
    monkeypatch.setattr(chatgpt_desktop.shutil, "which", lambda _name: str(launcher))
    monkeypatch.setattr(chatgpt_desktop.os, "kill", lambda pid, sig: calls.append(("kill", pid, sig)))
    monkeypatch.setattr(chatgpt_desktop, "_linux_process_exists", lambda _pid: False)

    result = chatgpt_desktop._restart_linux(
        find_processes=lambda: [(321, target), *reopened],
        launcher=lambda args, **kwargs: (calls.append(("launch", args, kwargs)), reopened.append((654, target))),
    )

    assert result == DesktopRefreshResult("restarted")
    assert calls[0] == ("kill", 321, signal.SIGTERM)
    assert calls[1][0] == "launch"
    assert calls[1][1] == [str(launcher)]
    assert calls[1][2]["start_new_session"] is True


def test_linux_restart_skips_when_chatgpt_is_closed():
    result = chatgpt_desktop._restart_linux(
        find_processes=lambda: [],
        launcher=lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("unexpected launch")),
    )
    assert result.status == "not_running"


def test_external_app_environment_restores_original_library_path(monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH", "/pyinstaller")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/system")
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", "/temporary")

    environment = chatgpt_desktop._external_app_environment()

    assert environment["LD_LIBRARY_PATH"] == "/system"
    assert "_PYI_APPLICATION_HOME_DIR" not in environment


def test_windows_restart_reports_actual_powershell_result():
    calls = []

    def runner(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, "restarted\n", "")

    assert chatgpt_desktop._restart_windows(runner=runner).status == "restarted"
    assert calls[0][0][:4] == ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command"]
    assert "Get-StartApps" in calls[0][0][4]
    assert "Get-Process -Name ChatGPT" in calls[0][0][4]
