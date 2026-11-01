"""Install the bundled VS Code bridge without Node.js or network access."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from importlib.resources import as_file, files
from pathlib import Path
from typing import Optional


EXTENSION_ID = "agent-switcher.agent-switcher-bridge"


@dataclass(frozen=True)
class BridgeInstallResult:
    status: str  # ready, missing, installed, unavailable, failed
    detail: str = ""


def find_vscode_cli() -> Optional[str]:
    executable = shutil.which("code") or shutil.which("code.cmd")
    if executable:
        return executable
    if os.name == "nt":
        for root_name, suffix in (
            ("LOCALAPPDATA", ("Programs", "Microsoft VS Code", "bin", "code.cmd")),
            ("PROGRAMFILES", ("Microsoft VS Code", "bin", "code.cmd")),
            ("PROGRAMFILES(X86)", ("Microsoft VS Code", "bin", "code.cmd")),
        ):
            root = os.environ.get(root_name)
            if root:
                candidate = Path(root).joinpath(*suffix)
                if candidate.is_file():
                    return str(candidate)
    return None


def vscode_bridge_status(executable: Optional[str] = None) -> BridgeInstallResult:
    code = executable or find_vscode_cli()
    if code is None:
        return BridgeInstallResult("unavailable", "VS Code command-line tool was not found.")
    resources = files("agent_switcher.vscode_bridge")
    version = json.loads(resources.joinpath("package.json").read_text(encoding="utf-8"))["version"]
    expected = f"{EXTENSION_ID}@{version}".lower()
    try:
        listed = subprocess.run(
            [code, "--list-extensions", "--show-versions"],
            capture_output=True,
            text=True,
            timeout=12,
            check=False,
        )
        if listed.returncode != 0:
            return BridgeInstallResult("failed", "Could not list VS Code extensions.")
        if expected in {line.strip().lower() for line in listed.stdout.splitlines()}:
            return BridgeInstallResult("ready")
        return BridgeInstallResult("missing")
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return BridgeInstallResult("failed", f"Bridge setup failed: {type(exc).__name__}.")


def ensure_vscode_bridge(executable: Optional[str] = None) -> BridgeInstallResult:
    status = vscode_bridge_status(executable)
    if status.status != "missing":
        return status
    code = executable or find_vscode_cli()
    if code is None:
        return BridgeInstallResult("unavailable", "VS Code command-line tool was not found.")
    resources = files("agent_switcher.vscode_bridge")
    try:
        with as_file(resources.joinpath("agent-switcher-bridge.vsix")) as vsix:
            installed = subprocess.run(
                [code, "--install-extension", str(vsix), "--force"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        if installed.returncode != 0:
            return BridgeInstallResult("failed", "VS Code rejected the bridge installation.")
        return BridgeInstallResult("installed", "VS Code may need one extension-host reload to activate the bridge.")
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return BridgeInstallResult("failed", f"Bridge setup failed: {type(exc).__name__}.")
