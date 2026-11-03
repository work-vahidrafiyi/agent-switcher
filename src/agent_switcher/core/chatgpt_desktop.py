"""Restart the running ChatGPT desktop app after a Codex account switch."""

from __future__ import annotations

import os
import platform
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional


@dataclass(frozen=True)
class DesktopRefreshResult:
    status: str  # restarted, not_running, failed, unsupported
    detail: str = ""


def restart_chatgpt_desktop(*, system_name: Optional[str] = None) -> DesktopRefreshResult:
    system = system_name or platform.system()
    if system == "Linux":
        return _restart_linux()
    if system == "Windows":
        return _restart_windows()
    return DesktopRefreshResult("unsupported", f"ChatGPT desktop restart is unavailable on {system}.")


def _linux_main_processes(proc_root: Path = Path("/proc")) -> list[tuple[int, Path]]:
    found = []
    for process in proc_root.iterdir():
        if not process.name.isdecimal():
            continue
        try:
            if process.stat().st_uid != os.getuid():
                continue
            executable = (process / "exe").resolve(strict=True)
            arguments = (process / "cmdline").read_bytes().split(b"\0")
        except (OSError, RuntimeError):
            continue
        if executable.name != "ChatGPT" or any(arg.startswith(b"--type=") for arg in arguments[1:]):
            continue
        found.append((int(process.name), executable))
    return found


def _restart_linux(
    *,
    find_processes: Callable[[], list[tuple[int, Path]]] = _linux_main_processes,
    launcher: Callable[..., subprocess.Popen] = subprocess.Popen,
    wait_seconds: float = 8.0,
) -> DesktopRefreshResult:
    processes = find_processes()
    if not processes:
        return DesktopRefreshResult("not_running")
    command = shutil.which("chatgpt") or str(processes[0][1])
    if not Path(command).is_file():
        return DesktopRefreshResult("failed", "The ChatGPT launcher could not be found.")
    for pid, _executable in processes:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except OSError as exc:
            return DesktopRefreshResult("failed", f"Could not close ChatGPT: {exc}")
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if all(not _linux_process_exists(pid) for pid, _ in processes):
            break
        time.sleep(0.1)
    else:
        return DesktopRefreshResult("failed", "ChatGPT did not close in time.")
    try:
        launcher(
            [command],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,
            env=_external_app_environment(),
        )
    except OSError as exc:
        return DesktopRefreshResult("failed", f"Could not reopen ChatGPT: {exc}")
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if any(pid not in {old_pid for old_pid, _ in processes} for pid, _ in find_processes()):
            return DesktopRefreshResult("restarted")
        time.sleep(0.1)
    return DesktopRefreshResult("failed", "ChatGPT did not reopen in time.")


def _linux_process_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _external_app_environment() -> dict[str, str]:
    environment = {key: value for key, value in os.environ.items() if not key.startswith("_PYI_")}
    original_library_path = environment.pop("LD_LIBRARY_PATH_ORIG", None)
    if original_library_path is None:
        environment.pop("LD_LIBRARY_PATH", None)
    else:
        environment["LD_LIBRARY_PATH"] = original_library_path
    return environment


_WINDOWS_RESTART_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$session = (Get-Process -Id $PID).SessionId
$running = @(Get-Process -Name ChatGPT -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $session })
if ($running.Count -eq 0) { Write-Output 'not_running'; exit 0 }
$startApp = Get-StartApps | Where-Object { $_.Name -eq 'ChatGPT' } | Select-Object -First 1
$path = $running | Where-Object { $_.Path -and (Test-Path -LiteralPath $_.Path) } | Select-Object -First 1 -ExpandProperty Path
if (-not $startApp -and -not $path) { Write-Output 'failed:ChatGPT launcher unavailable'; exit 0 }
foreach ($process in $running) { try { [void]$process.CloseMainWindow() } catch {} }
Start-Sleep -Seconds 2
foreach ($process in $running) {
    if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force -ErrorAction Stop }
}
if ($startApp) {
    Start-Process explorer.exe -ArgumentList ("shell:AppsFolder\" + $startApp.AppID)
} else {
    Start-Process -FilePath $path
}
for ($attempt = 0; $attempt -lt 20; $attempt++) {
    Start-Sleep -Milliseconds 500
    $reopened = @(Get-Process -Name ChatGPT -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $session })
    if ($reopened.Count -gt 0) { Write-Output 'restarted'; exit 0 }
}
Write-Output 'failed:ChatGPT did not reopen in time'
"""


def _restart_windows(
    *, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run
) -> DesktopRefreshResult:
    try:
        completed = runner(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_RESTART_SCRIPT],
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return DesktopRefreshResult("failed", f"ChatGPT restart failed: {exc}")
    output = completed.stdout.strip().splitlines()
    status = output[-1] if output else ""
    if completed.returncode != 0:
        return DesktopRefreshResult("failed", completed.stderr.strip() or "Windows could not restart ChatGPT.")
    if status.startswith("failed:"):
        return DesktopRefreshResult("failed", status.removeprefix("failed:"))
    if status in {"restarted", "not_running"}:
        return DesktopRefreshResult(status)
    return DesktopRefreshResult("failed", "Windows did not confirm the ChatGPT restart.")
