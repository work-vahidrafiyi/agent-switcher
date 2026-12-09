from __future__ import annotations

import argparse
import json
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any, Optional

from . import __version__
from .core.chatgpt import (
    RESOURCE, ChatGPTError, ChatGPTLogin, access_token, choose_model,
)
from .core.dependencies import find_codex_executable
from .core.login import DeviceLogin, DeviceLoginManager, LoginError
from .core.providers.codex import CodexProvider
from .core.store import Store, StoreError
from .core.proxy import load_proxy_config
from .core.client_sync import chatgpt_refresh_status, latest_client_sync, record_chatgpt_refresh, request_client_sync, vscode_acknowledgements
from .core.chatgpt_desktop import restart_chatgpt_desktop
from .core.vscode_bridge import ensure_vscode_bridge, vscode_bridge_status

EXIT_OK = 0
EXIT_USER = 1
EXIT_PROVIDER = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="asw")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--json", action="store_true", help="print a single JSON object to stdout")
    json_parent = argparse.ArgumentParser(add_help=False)
    json_parent.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser("list", parents=[json_parent], help="list saved profiles")
    list_parser.add_argument("--details", action="store_true", help="fetch usage details for each profile")
    list_parser.add_argument(
        "--allow-ip-change",
        action="store_true",
        help="continue once and trust a changed public IP",
    )
    switch = subparsers.add_parser("switch", parents=[json_parent], help="make a saved profile active")
    switch.add_argument("name")
    switch.add_argument("--allow-ip-change", action="store_true", help="continue once and trust a changed public IP")
    refresh = switch.add_mutually_exclusive_group()
    refresh.add_argument(
        "--refresh-vscode",
        dest="refresh_vscode",
        action="store_true",
        default=True,
        help="request VS Code extension refresh after switching (the default)",
    )
    refresh.add_argument(
        "--no-refresh-vscode",
        dest="refresh_vscode",
        action="store_false",
        help="leave running VS Code extensions unchanged",
    )
    switch.add_argument(
        "--no-restart-chatgpt",
        action="store_true",
        help="leave the running ChatGPT desktop app unchanged",
    )

    bridge = subparsers.add_parser("bridge", parents=[json_parent], help="set up or inspect the VS Code bridge")
    bridge.add_argument("action", choices=("install", "status"))

    subparsers.add_parser("clients", parents=[json_parent], help="show the last client refresh request")

    add = subparsers.add_parser("add", parents=[json_parent], help="sign in and save a new profile")
    add.add_argument("name")
    add.add_argument("--method", choices=("device", "browser", "chatgpt"), default="device")
    add.add_argument("--allow-ip-change", action="store_true", help="continue once and trust a changed public IP")

    reconnect = subparsers.add_parser("reconnect", parents=[json_parent], help="sign in again to a saved ChatGPT connection")
    reconnect.add_argument("name")
    reconnect.add_argument("--allow-ip-change", action="store_true")

    run = subparsers.add_parser("run", help="launch Codex with a saved ChatGPT connection")
    run.add_argument("name", nargs="?", help="profile name (defaults to the selected profile)")
    run.add_argument("--prompt", help="run one non-interactive, read-only Codex turn")
    run.add_argument("--allow-ip-change", action="store_true")

    subparsers.add_parser("current", parents=[json_parent], help="show the active profile")

    rename = subparsers.add_parser("rename", parents=[json_parent], help="rename a saved profile")
    rename.add_argument("old")
    rename.add_argument("new")

    remove = subparsers.add_parser("remove", parents=[json_parent], help="remove a saved profile")
    remove.add_argument("name")

    subparsers.add_parser("gui", help="open the graphical account switcher")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) == 3 and argv[0] == "_chatgpt-token":
        return _print_chatgpt_token(Path(argv[1]), argv[2])
    args = build_parser().parse_args(argv)
    store = Store(CodexProvider())
    settings_path = store.activity_log.path.parent / "settings.json"
    store.set_proxy_config(load_proxy_config(settings_path))
    store.set_egress_guard_enabled(_load_ip_guard_enabled(settings_path))

    try:
        if args.command == "list":
            profiles = []
            for profile in store.profile_list():
                item = profile.as_dict()
                if args.details:
                    if not profile.chatgpt_connected:
                        _check_egress_cli(store, profile.name, "usage_check", args.allow_ip_change)
                    item["usage"] = store.fetch_usage(profile).as_dict()
                profiles.append(item)
            return _success(args, {"profiles": profiles, "active": store.active()}, _print_list, profiles, store.active())

        if args.command == "current":
            profile = store.current_profile()
            payload = {"profile": profile.as_dict() if profile else None, "active": store.active()}
            return _success(args, payload, _print_current, profile)

        if args.command == "switch":
            target = store.profile(args.name)
            if target.chatgpt_connected:
                previous = store.switch(args.name)
                payload = {
                    "previous": previous, "profile": store.profile(args.name).as_dict(),
                    "vscode_refresh": "not_applicable", "chatgpt_desktop": "not_applicable",
                }
                return _success(args, payload, lambda: print(f"Selected {args.name}. Run Codex with asw run."))
            _check_egress_cli(store, args.name, "account_switch", args.allow_ip_change)
            running = store.running_processes()
            if running:
                print("Warning: a codex process appears to be running; it may write auth.json while switching.", file=sys.stderr)
                for line in running:
                    print(f"  {line}", file=sys.stderr)
            previous = store.switch(args.name)
            profile = store.profile(args.name)
            vscode_refresh = "disabled"
            chatgpt_refresh = "unchanged" if previous == args.name else "disabled"
            request = None
            if previous == args.name:
                vscode_refresh = "unchanged"
            elif args.refresh_vscode:
                try:
                    request = request_client_sync(store.home, args.name)
                    vscode_refresh = "requested"
                except OSError:
                    vscode_refresh = "failed"
            if previous != args.name and not args.no_restart_chatgpt:
                result = restart_chatgpt_desktop()
                chatgpt_refresh = result.status
                if request is not None:
                    try:
                        record_chatgpt_refresh(request, result)
                    except OSError:
                        pass
                if result.status == "failed":
                    print(f"Warning: ChatGPT desktop restart failed: {result.detail}", file=sys.stderr)
            payload = {"previous": previous, "profile": profile.as_dict(), "vscode_refresh": vscode_refresh, "chatgpt_desktop": chatgpt_refresh}
            return _success(args, payload, lambda: print(f"Switched {previous or 'none'} to {args.name}."))

        if args.command == "bridge":
            result = ensure_vscode_bridge() if args.action == "install" else vscode_bridge_status()
            if result.status in {"failed", "unavailable"}:
                return _error(args, EXIT_PROVIDER, result.detail)
            return _success(args, {"status": result.status, "detail": result.detail}, lambda: print(f"VS Code bridge: {result.status}. {result.detail}"))

        if args.command == "clients":
            result = latest_client_sync(store.home)
            if result is not None and result.profile != store.codex_active():
                result = None
            payload = {
                "active": store.active(),
                "last_switch": result.profile if result else None,
                "vscode": vscode_acknowledgements(result) if result else [],
                "chatgpt_desktop": chatgpt_refresh_status(result) if result else "unknown",
                "codex_cli": "existing sessions are not refreshed",
            }
            return _success(args, payload, lambda: print(json.dumps(payload, sort_keys=True)))

        if args.command == "add":
            _check_egress_cli(store, args.name, "login", args.allow_ip_change)
            if args.method == "chatgpt":
                profile = ChatGPTLogin(store).sign_in(args.name, _open_chatgpt_browser)
                return _success(args, {"profile": profile.as_dict()}, lambda: print(f"Connected {args.name} with ChatGPT."))
            manager = DeviceLoginManager(store) if args.method == "device" else DeviceLoginManager(
                store, runner=DeviceLogin(store.provider, mode="browser", proxy_config=store.proxy_config),
            )
            profile, result = manager.add_profile(
                args.name,
                on_url=lambda value: print(f"Verification URL: {value}", file=sys.stderr),
                on_code=lambda value: print(f"Code: {value}", file=sys.stderr),
                on_line=lambda value: print(value, file=sys.stderr),
            )
            try:
                request = request_client_sync(store.home, args.name)
                vscode_refresh = "requested"
            except OSError:
                request = None
                vscode_refresh = "failed"
            desktop_result = restart_chatgpt_desktop()
            if request is not None:
                try:
                    record_chatgpt_refresh(request, desktop_result)
                except OSError:
                    pass
            payload = {"profile": profile.as_dict(), "login": result.as_dict(), "vscode_refresh": vscode_refresh, "chatgpt_desktop": desktop_result.status}
            return _success(args, payload, lambda: print(f"Added {args.name} and made it active."))

        if args.command == "reconnect":
            _check_egress_cli(store, args.name, "login", args.allow_ip_change)
            profile = ChatGPTLogin(store).sign_in(args.name, _open_chatgpt_browser, reconnect=True)
            return _success(args, {"profile": profile.as_dict()}, lambda: print(f"Reconnected {args.name} with ChatGPT."))

        if args.command == "run":
            profile = store.profile(args.name) if args.name else store.current_profile()
            if profile is None or not profile.chatgpt_connected:
                raise StoreError("Choose a profile connected with ChatGPT. Native Codex profiles use the codex command.")
            _check_egress_cli(store, profile.name, "chatgpt_run", args.allow_ip_change)
            return _run_chatgpt_codex(store, profile.name, args.prompt)

        if args.command == "rename":
            store.rename(args.old, args.new)
            return _success(args, {"old": args.old, "new": args.new}, lambda: print(f"Renamed {args.old} to {args.new}."))

        if args.command == "remove":
            store.delete(args.name)
            return _success(args, {"removed": args.name}, lambda: print(f"Removed {args.name}."))

        if args.command == "gui":
            return _launch_gui()

    except StoreError as exc:
        return _error(args, EXIT_USER, str(exc))
    except (LoginError, ChatGPTError) as exc:
        return _error(args, EXIT_PROVIDER, str(exc))
    except KeyboardInterrupt:
        return _error(args, EXIT_PROVIDER, "Cancelled")

    return _error(args, EXIT_USER, "Unknown command.")


def _open_chatgpt_browser(url: str) -> None:
    if not webbrowser.open(url):
        print(f"Open this sign-in link in your browser: {url}", file=sys.stderr)


def _print_chatgpt_token(home: Path, name: str) -> int:
    try:
        store = Store(CodexProvider(home))
        settings = store.activity_log.path.parent / "settings.json"
        store.set_proxy_config(load_proxy_config(settings))
        store.set_egress_guard_enabled(_load_ip_guard_enabled(settings))
        _check_egress_cli(store, name, "chatgpt_run", False)
        print(access_token(store, name))
        return EXIT_OK
    except (ChatGPTError, StoreError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_PROVIDER


def _run_chatgpt_codex(store: Store, name: str, prompt: Optional[str]) -> int:
    executable = find_codex_executable()
    if not executable:
        raise ChatGPTError("Install the official Codex CLI before using asw run.")
    model = choose_model(store, name, access_token(store, name))
    helper = ["-m", "agent_switcher", "_chatgpt-token", str(store.home.resolve()), name]
    provider = "model_providers.openai_chatgpt_plan"
    overrides = {
        "model_provider": "openai_chatgpt_plan",
        f"{provider}.name": "ChatGPT plan",
        f"{provider}.base_url": RESOURCE,
        f"{provider}.wire_api": "responses",
        f"{provider}.supports_websockets": False,
        f"{provider}.auth.command": sys.executable,
        f"{provider}.auth.args": helper,
        f"{provider}.auth.timeout_ms": 25000,
    }
    command = [executable]
    if prompt is not None:
        command.extend(("exec", "--disable", "plugins", "-c", 'approval_policy="never"'))
    for key, value in overrides.items():
        command.extend(("-c", f"{key}={json.dumps(value, ensure_ascii=False)}"))
    command.extend(("--model", model))
    if prompt is not None:
        command.extend(("--skip-git-repo-check", "--ephemeral", "--sandbox", "read-only", "--", prompt))
    runtime = store.chatgpt_directory / "codex"
    try:
        runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        env = store.proxy_config.subprocess_environment(CODEX_HOME=str(runtime.resolve()))
        stdin = subprocess.DEVNULL if prompt is not None else None
        return subprocess.call(command, env=env, stdin=stdin)
    except OSError as exc:
        raise ChatGPTError("Could not start Codex.") from exc


def _check_egress_cli(store: Store, profile: str, purpose: str, allow_change: bool) -> None:
    result = store.check_egress(profile, purpose)
    if result.allowed:
        return
    if allow_change:
        if result.status == "changed":
            store.approve_egress(result)
        print(
            f"IP Guard warning: continuing {purpose} once for {profile} ({result.status}).",
            file=sys.stderr,
        )
        return
    if result.status == "changed":
        detail = (
            f"public IP fingerprint changed from {result.previous_fingerprint[:12]} "
            f"to {result.current_fingerprint[:12]}"
        )
    else:
        detail = f"public IP could not be verified: {result.error}"
    raise StoreError(
        f"IP Guard blocked {purpose} for {profile}: {detail}. "
        "Review the network or rerun with --allow-ip-change."
    )


def _load_ip_guard_enabled(path: Path) -> bool:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return True
    return not isinstance(payload, dict) or payload.get("ip_guard_enabled") is not False


def _success(args: argparse.Namespace, payload: dict[str, Any], printer, *printer_args) -> int:
    if args.json:
        print(json.dumps({"ok": True, **payload}, sort_keys=True))
    else:
        printer(*printer_args)
    return EXIT_OK


def _error(args: argparse.Namespace, code: int, message: str) -> int:
    if args.json:
        print(json.dumps({"ok": False, "error": message}, sort_keys=True))
    else:
        print(message, file=sys.stderr)
    return code


def _print_list(profiles: list[dict[str, Any]], active: Optional[str]) -> None:
    if not profiles:
        print(f"No profiles. Active: {active or 'none'}")
        return
    for profile in profiles:
        marker = "*" if profile["active"] else " "
        identity = profile["identity"]
        parts = [value for value in (identity["email"], identity["plan"]) if value]
        if profile.get("sign_in_method") == "chatgpt":
            parts.append("Sign in with ChatGPT")
        if identity["refreshed"]:
            parts.append(f"refreshed {identity['refreshed']}")
        suffix = f" - {'; '.join(parts)}" if parts else ""
        print(f"{marker} {profile['name']}{suffix}")
        usage = profile.get("usage")
        if isinstance(usage, dict):
            print(f"    {_format_usage(usage)}")


def _format_usage(usage: dict[str, Any]) -> str:
    if not usage.get("available"):
        reason = usage.get("unavailable_reason") or "Usage is unavailable."
        return f"usage unavailable: {reason}"
    return (
        f"{_format_usage_window('5-hour', usage.get('five_hour_used_pct'), usage.get('five_hour_reset_at'))}; "
        f"{_format_usage_window('weekly', usage.get('weekly_used_pct'), usage.get('weekly_reset_at'))}; "
        f"checked {usage.get('checked_at')}"
    )


def _format_usage_window(label: str, value: object, reset_at: object) -> str:
    if not isinstance(value, (int, float)):
        return f"{label}: unavailable"
    return f"{label}: {value:g}% (resets {reset_at})"


def _print_current(profile) -> None:
    if profile is None:
        print("No active profile.")
        return
    identity = profile.identity
    parts = [value for value in (identity.email, identity.plan) if value]
    if profile.chatgpt_connected:
        parts.append("Sign in with ChatGPT")
    if identity.refreshed:
        parts.append(f"refreshed {identity.refreshed}")
    suffix = f" - {'; '.join(parts)}" if parts else ""
    print(f"{profile.name}{suffix}")


def _launch_gui() -> int:
    from .gui.app import main as gui_main

    return gui_main([sys.argv[0]])

if __name__ == "__main__":
    raise SystemExit(main())
