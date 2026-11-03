import json
import zipfile

from agent_switcher.core.client_sync import (
    chatgpt_refresh_status,
    latest_client_sync,
    record_chatgpt_refresh,
    request_client_sync,
    vscode_acknowledgements,
)
from agent_switcher.core.chatgpt_desktop import DesktopRefreshResult
from agent_switcher.core.vscode_bridge import BridgeInstallResult, ensure_vscode_bridge
from agent_switcher import __version__


def test_bundled_vsix_matches_bridge_source():
    from agent_switcher.core import vscode_bridge

    resources = vscode_bridge.files("agent_switcher.vscode_bridge")
    with zipfile.ZipFile(resources.joinpath("agent-switcher-bridge.vsix")) as package:
        assert package.read("extension/package.json").replace(b"\r\n", b"\n") == resources.joinpath("package.json").read_bytes().replace(b"\r\n", b"\n")
        assert package.read("extension/extension.js").replace(b"\r\n", b"\n") == resources.joinpath("extension.js").read_bytes().replace(b"\r\n", b"\n")
        version = json.loads(resources.joinpath("package.json").read_text(encoding="utf-8"))["version"]
        assert f'Version="{version}" Publisher='.encode() in package.read("extension.vsixmanifest")


def test_switch_signal_contains_no_credentials_and_ack_matches_generation(tmp_path):
    request = request_client_sync(tmp_path, "work")
    payload = json.loads(request.signal_path.read_text(encoding="utf-8"))
    assert payload["profile"] == "work"
    assert payload["generation"] == request.generation
    assert "token" not in request.signal_path.read_text(encoding="utf-8")
    assert latest_client_sync(tmp_path) == request

    acknowledgements = request.signal_path.parent / "vscode"
    acknowledgements.mkdir()
    (acknowledgements / "window-a.json").write_text(
        json.dumps({"generation": request.generation, "status": "applied"}), encoding="utf-8"
    )
    (acknowledgements / "window-b.json").write_text(
        json.dumps({"generation": "old", "status": "applied"}), encoding="utf-8"
    )
    assert vscode_acknowledgements(request) == [{"client": "window-a", "status": "applied"}]
    assert chatgpt_refresh_status(request) == "pending"
    record_chatgpt_refresh(request, DesktopRefreshResult("restarted"))
    assert chatgpt_refresh_status(request) == "restarted"


def test_bridge_installer_skips_matching_version(monkeypatch):
    from agent_switcher.core import vscode_bridge

    version = json.loads(
        vscode_bridge.files("agent_switcher.vscode_bridge")
        .joinpath("package.json")
        .read_text(encoding="utf-8")
    )["version"]
    assert version == __version__
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return type("Result", (), {"returncode": 0, "stdout": f"{vscode_bridge.EXTENSION_ID}@{version}\n"})()

    monkeypatch.setattr(vscode_bridge.subprocess, "run", run)
    result = ensure_vscode_bridge("code")
    assert result == BridgeInstallResult("ready")
    assert len(calls) == 1


def test_bridge_installer_uses_bundled_vsix(monkeypatch):
    from agent_switcher.core import vscode_bridge

    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return type("Result", (), {"returncode": 0, "stdout": ""})()

    monkeypatch.setattr(vscode_bridge.subprocess, "run", run)
    result = ensure_vscode_bridge("code")
    assert result.status == "installed"
    assert calls[1][:2] == ["code", "--install-extension"]
    assert calls[1][2].endswith("agent-switcher-bridge.vsix")
