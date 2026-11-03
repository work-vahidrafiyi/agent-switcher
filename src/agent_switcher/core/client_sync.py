"""Non-secret switch notifications for clients that opt in to account sync.

The credential file is still the source of truth. A notification is only a
request: an unconnected client must never be reported as refreshed.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .files import atomic_write
from .chatgpt_desktop import DesktopRefreshResult


@dataclass(frozen=True)
class ClientSyncRequest:
    generation: str
    profile: str
    signal_path: Path


def request_client_sync(codex_home: Path, profile: str) -> ClientSyncRequest:
    """Notify cooperating clients after a completed credential switch.

    This writes no tokens or account IDs. Clients decide whether they
    need to refresh, and acknowledge the generation they actually applied.
    """
    path = Path(codex_home) / ".agent-switcher" / "switch.json"
    generation = uuid.uuid4().hex
    payload = {
        "generation": generation,
        "profile": profile,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    atomic_write(path, (json.dumps(payload, sort_keys=True) + "\n").encode("utf-8"))
    return ClientSyncRequest(generation, profile, path)


def vscode_acknowledgements(request: ClientSyncRequest) -> list[dict[str, str]]:
    """Read only acknowledgements matching this exact switch request."""
    directory = request.signal_path.parent / "vscode"
    if not directory.is_dir():
        return []
    results = []
    for path in directory.glob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(payload, dict) or payload.get("generation") != request.generation:
            continue
        if payload.get("status") not in {"restarting", "applied", "not_running", "failed"}:
            continue
        results.append({"client": path.stem, "status": payload["status"]})
    return sorted(results, key=lambda result: result["client"])


def record_chatgpt_refresh(request: ClientSyncRequest, result: DesktopRefreshResult) -> None:
    path = request.signal_path.parent / "chatgpt.json"
    payload = {"generation": request.generation, "status": result.status}
    atomic_write(path, (json.dumps(payload, sort_keys=True) + "\n").encode("utf-8"))


def chatgpt_refresh_status(request: ClientSyncRequest) -> str:
    path = request.signal_path.parent / "chatgpt.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "pending"
    if not isinstance(payload, dict) or payload.get("generation") != request.generation:
        return "pending"
    status = payload.get("status")
    return status if status in {"restarted", "not_running", "failed", "unsupported"} else "pending"


def latest_client_sync(codex_home: Path) -> Optional[ClientSyncRequest]:
    path = Path(codex_home) / ".agent-switcher" / "switch.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    generation = payload.get("generation")
    profile = payload.get("profile")
    if not isinstance(generation, str) or not isinstance(profile, str):
        return None
    return ClientSyncRequest(generation, profile, path)
