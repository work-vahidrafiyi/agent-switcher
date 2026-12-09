from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
import uuid
from contextlib import suppress
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Callable, Optional, TYPE_CHECKING
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import jwt
from filelock import Timeout

from .files import atomic_write
from .identity import Identity
from .proxy import ProxyConfig

if TYPE_CHECKING:
    from .store import Profile, Store

APP_NAME = "Agent Switcher"
ISSUER = "https://auth.openai.com"
AUTHORIZE_URL = ISSUER + "/api/accounts/authorize"
TOKEN_URL = ISSUER + "/api/accounts/oauth/token"
JWKS_URL = ISSUER + "/.well-known/jwks.json"
RESOURCE = "https://api.openai.com/v1"
MANAGE_USAGE_URL = "https://chatgpt.com/settings/usage"
DYNAMIC_CLIENT = "dynamic_agent_client"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
SCOPES = "openid profile email offline_access resource.invoke " + PLAN_SCOPE
CALLBACK_PATH = "/auth/callback"
USAGE_MESSAGE = "View usage for this account in ChatGPT."
NETWORK_TIMEOUT = 8.0


class ChatGPTError(Exception):
    pass


class _InvalidGrant(ChatGPTError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _CallbackServer(HTTPServer):
    def __init__(self, state: str) -> None:
        self.state = state.encode("ascii")
        self.result: Optional[dict[str, str]] = None
        super().__init__(("127.0.0.1", 0), _CallbackHandler)
        self.timeout = 0.2

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(0.5)
        return connection, address


class _CallbackHandler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        # The request path contains the authorization code.
        pass

    def do_GET(self) -> None:
        try:
            url = urlsplit(self.path)
            params = parse_qs(url.query, keep_blank_values=True, max_num_fields=30)
        except ValueError:
            self._reply(400, "This sign-in request is invalid.")
            return
        state = params.get("state", [])
        if (url.path != CALLBACK_PATH or len(state) != 1
                or not hmac.compare_digest(state[0].encode(), self.server.state)):
            self._reply(400, "This sign-in request is invalid.")
            return
        if any(len(values) != 1 for values in params.values()):
            self._reply(400, "This sign-in response is invalid.")
            return
        self.server.result = {key: values[0] for key, values in params.items()}
        self._reply(200, "Return to Agent Switcher to finish signing in.")

    def _reply(self, status: int, message: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(message.encode("utf-8"))


def read_connection(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def connection_identity(path: Path) -> Identity:
    data = read_connection(path)
    saved = data.get("saved_at")
    timestamp = None
    if isinstance(saved, int):
        with suppress(OverflowError, OSError, ValueError):
            timestamp = datetime.fromtimestamp(saved, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    email = data.get("email")
    return Identity(email=email if isinstance(email, str) else None, refreshed=timestamp)


def write_connection(path: Path, data: dict) -> None:
    atomic_write(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def plan_enabled(data: dict) -> bool:
    scopes = data.get("scopes")
    return isinstance(scopes, list) and "resource.invoke" in scopes and PLAN_SCOPE in scopes


class ChatGPTLogin:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.cancelled = threading.Event()

    def cancel(self) -> None:
        self.cancelled.set()

    def sign_in(
        self, name: str, on_url: Callable[[str], None], *, reconnect: bool = False,
    ) -> Profile:
        self.store.validate_name(name)
        path = self.store.chatgpt_path(name)
        existing = read_connection(path) if reconnect else {}
        if reconnect and not existing.get("client_id"):
            raise ChatGPTError("This account has no saved ChatGPT registration.")
        if not reconnect and name in self.store.profiles():
            raise ChatGPTError("This account name is already in use.")

        host_id = self._host_id()
        issued_client = existing.get("client_id")
        request_consent = reconnect and not plan_enabled(existing)
        try:
            for attempt in range(2):
                callback, redirect_uri, verifier, nonce = self._authorize(
                    host_id, issued_client, on_url, request_consent=request_consent,
                )
                callback_client = callback.get("client_id")
                if issued_client and callback_client and issued_client != callback_client:
                    raise ChatGPTError("ChatGPT returned a different app registration.")
                issued_client = issued_client or callback_client
                if not issued_client or issued_client == DYNAMIC_CLIENT:
                    raise ChatGPTError("ChatGPT did not return an app registration.")
                try:
                    token = _token_request(self.store, name, "login", {
                        "grant_type": "authorization_code",
                        "client_id": issued_client,
                        "code": callback["code"],
                        "code_verifier": verifier,
                        "redirect_uri": redirect_uri,
                        "resource": RESOURCE,
                    })
                    break
                except _InvalidGrant:
                    if attempt:
                        raise
            self._check_cancelled()
            claims = _verify_identity(self.store, name, token.get("id_token"), issued_client, nonce)
            self._check_cancelled()
            if existing and claims["sub"] != existing.get("subject"):
                raise ChatGPTError("ChatGPT returned a different account. Choose the original account and try again.")
            credentials = _credentials(token, {
                "subject": claims["sub"],
                "email": claims.get("email"),
                "client_id": issued_client,
                "id_token": token.get("id_token"),
            })
            return self.store.save_chatgpt_profile(name, credentials, reconnect=reconnect)
        except Timeout as exc:
            raise ChatGPTError("Another Agent Switcher process is updating ChatGPT accounts. Try again.") from exc

    def _host_id(self) -> str:
        path = self.store.chatgpt_directory / "host-id"
        try:
            with self.store.chatgpt_lock:
                if path.is_file():
                    return path.read_text(encoding="ascii").strip()
                value = f"urn:uuid:{uuid.uuid4()}"
                atomic_write(path, value.encode("ascii"))
                return value
        except (OSError, Timeout) as exc:
            raise ChatGPTError("Could not save this installation's ChatGPT identifier.") from exc

    def _authorize(
        self, host_id: str, client_id: Optional[str], on_url: Callable[[str], None],
        *, request_consent: bool,
    ):
        self._check_cancelled()
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=")
        try:
            server = _CallbackServer(state)
        except OSError as exc:
            raise ChatGPTError("Could not open the local ChatGPT sign-in callback.") from exc
        with server:
            redirect_uri = f"http://127.0.0.1:{server.server_port}{CALLBACK_PATH}"
            query = {
                "client_id": client_id or DYNAMIC_CLIENT,
                "ext_agent_host_id": host_id,
                "response_type": "code",
                "redirect_uri": redirect_uri,
                "scope": SCOPES,
                "resource": RESOURCE,
                "state": state,
                "nonce": nonce,
                "code_challenge_method": "S256",
                "code_challenge": challenge.decode("ascii"),
            }
            if client_id is None:
                query["agent_name_hint"] = APP_NAME
            elif request_consent:
                query["prompt"] = "consent"
            on_url(f"{AUTHORIZE_URL}?{urlencode(query)}")
            deadline = time.monotonic() + 300
            while server.result is None and time.monotonic() < deadline:
                self._check_cancelled()
                server.handle_request()
            self._check_cancelled()
            result = server.result
        if result is None:
            raise ChatGPTError("ChatGPT sign-in timed out. Try again.")
        if result.get("error") == "access_denied":
            raise ChatGPTError("ChatGPT sign-in was declined.")
        if result.get("error") or not result.get("code"):
            raise ChatGPTError("ChatGPT did not complete sign-in. Try again.")
        return result, redirect_uri, verifier, nonce

    def _check_cancelled(self) -> None:
        if self.cancelled.is_set():
            raise ChatGPTError("ChatGPT sign-in was cancelled.")


def _open(proxy: ProxyConfig, request: Request, timeout: float = NETWORK_TIMEOUT):
    # Authorization codes and refresh tokens are one-time credentials. A lost
    # response must not trigger a blind retry with the same credential.
    return build_opener(ProxyHandler(proxy.proxies()), _NoRedirect()).open(request, timeout=timeout)


def _logged_request(store: Store, name: str, purpose: str, request: Request, perform: Callable):
    started = time.monotonic()
    success = False
    try:
        value = perform()
        success = True
        return value
    finally:
        with suppress(OSError):
            store.activity_log.append("network_call", {
                "endpoint": request.full_url, "purpose": purpose, "profile": name,
                "success": success, "duration_ms": round((time.monotonic() - started) * 1000),
            })


def _json_request(proxy: ProxyConfig, request: Request) -> dict:
    try:
        with _open(proxy, request) as response:
            data = json.load(response)
        if not isinstance(data, dict):
            raise ValueError("Expected an object")
        return data
    except HTTPError as exc:
        try:
            body = json.loads(exc.read(16384))
            error = body.get("error") if isinstance(body, dict) else None
        except (OSError, ValueError):
            error = None
        finally:
            exc.close()
        if error == "invalid_grant" or exc.code == 401:
            raise _InvalidGrant("ChatGPT session expired. Reconnect this account and try again.") from None
        raise ChatGPTError(f"ChatGPT returned HTTP {exc.code}.") from None
    except (OSError, URLError, ValueError) as exc:
        raise ChatGPTError("Could not complete the request to OpenAI. Check your connection and try again.") from exc


def _token_request(store: Store, name: str, purpose: str, fields: dict[str, str]) -> dict:
    request = Request(
        TOKEN_URL, data=urlencode(fields).encode("ascii"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    return _logged_request(store, name, purpose, request, lambda: _json_request(store.proxy_config, request))


def _verify_identity(store: Store, name: str, id_token: object, client_id: str, nonce: str) -> dict:
    if not isinstance(id_token, str):
        raise ChatGPTError("OpenAI did not return a verifiable identity.")
    try:
        header = jwt.get_unverified_header(id_token)
        if header.get("alg") != "RS256" or not header.get("kid"):
            raise ValueError("Missing signing key")
        request = Request(JWKS_URL)
        keys = _logged_request(
            store, name, "login", request, lambda: _json_request(store.proxy_config, request),
        )["keys"]
        key = next(item for item in keys if item["kid"] == header["kid"])
        claims = jwt.decode(
            id_token, jwt.PyJWK.from_dict(key, algorithm="RS256").key,
            algorithms=["RS256"], issuer=ISSUER, audience=client_id,
            options={"require": ["exp", "iss", "aud", "sub", "nonce"]},
        )
        actual_nonce = claims["nonce"]
        if (not isinstance(actual_nonce, str) or not hmac.compare_digest(actual_nonce.encode(), nonce.encode())
                or not isinstance(claims["sub"], str) or not claims["sub"]):
            raise ValueError("Unexpected identity")
        return claims
    except (jwt.PyJWTError, ValueError, TypeError, KeyError, StopIteration) as exc:
        raise ChatGPTError("Could not verify the ChatGPT account identity.") from exc


def _credentials(token: dict, previous: dict) -> dict:
    access = token.get("access_token")
    refresh = token.get("refresh_token")
    expires_in = token.get("expires_in")
    scopes = token.get("scope")
    if not isinstance(access, str) or not access or not isinstance(expires_in, int) or expires_in <= 0:
        raise ChatGPTError("OpenAI did not return a usable ChatGPT access token.")
    if scopes is not None and not isinstance(scopes, str):
        raise ChatGPTError("OpenAI returned invalid ChatGPT permissions.")
    if scopes is None and "scopes" not in previous:
        raise ChatGPTError("OpenAI did not return the granted ChatGPT permissions.")
    now = int(time.time())
    data = {
        **previous, "access_token": access,
        "scopes": scopes.split() if scopes is not None else previous["scopes"],
        "saved_at": now, "expires_at": now + expires_in,
    }
    if isinstance(refresh, str) and refresh:
        data["refresh_token"] = refresh
    elif plan_enabled(data):
        raise ChatGPTError("ChatGPT did not grant a renewable session. Reconnect this account.")
    else:
        data.pop("refresh_token", None)
    return data


def access_token(store: Store, name: str) -> str:
    path = store.chatgpt_path(name)
    try:
        with store.chatgpt_lock:
            data = read_connection(path)
            if not plan_enabled(data):
                raise ChatGPTError("ChatGPT plan usage is disabled. Reconnect and approve plan usage.")
            if data["expires_at"] <= time.time() + 60:
                token = _token_request(store, name, "token_refresh", {
                    "grant_type": "refresh_token", "refresh_token": data["refresh_token"],
                    "client_id": data["client_id"], "resource": RESOURCE,
                })
                data = _credentials(token, data)
                write_connection(path, data)
                if not plan_enabled(data):
                    raise ChatGPTError("ChatGPT plan usage is disabled. Reconnect and approve plan usage.")
            return data["access_token"]
    except Timeout as exc:
        raise ChatGPTError("Another Agent Switcher process is updating ChatGPT accounts. Try again.") from exc
    except (OSError, KeyError, TypeError) as exc:
        raise ChatGPTError("Could not read or update this ChatGPT session. Reconnect this account.") from exc


def choose_model(store: Store, name: str, token: str) -> str:
    request = Request(RESOURCE + "/models", headers={"Authorization": f"Bearer {token}"})
    catalog = _logged_request(store, name, "model_list", request, lambda: _json_request(store.proxy_config, request))
    for model in catalog.get("models", []):
        if (isinstance(model, dict) and model.get("visibility") == "list"
                and isinstance(model.get("slug"), str) and model["slug"]):
            return model["slug"]
    raise ChatGPTError("ChatGPT returned no models for this account.")


def test_connection(store: Store, name: str) -> str:
    token = access_token(store, name)
    model = choose_model(store, name, token)
    request = Request(
        RESOURCE + "/responses",
        data=json.dumps({
            "model": model, "input": [{"role": "user", "content": "Reply with OK."}],
            "store": False, "stream": True,
        }).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    _logged_request(store, name, "chatgpt_test", request, lambda: _complete_test(store.proxy_config, request))
    return model


def _complete_test(proxy: ProxyConfig, request: Request) -> None:
    deadline = time.monotonic() + 45
    try:
        with _open(proxy, request, timeout=20.0) as response:
            for line in response:
                if time.monotonic() > deadline:
                    raise ChatGPTError("The ChatGPT test request timed out.")
                if not line.startswith(b"data: "):
                    continue
                event = json.loads(line[6:])
                if event.get("type") == "response.completed":
                    return
                if event.get("type") in {"error", "response.failed", "response.incomplete"}:
                    raise ChatGPTError("The test request did not complete. Check plan access and usage in ChatGPT.")
    except HTTPError as exc:
        exc.close()
        if exc.code == 401:
            raise ChatGPTError("ChatGPT session expired. Reconnect this account and try again.") from None
        raise ChatGPTError(f"ChatGPT returned HTTP {exc.code}.") from None
    except (OSError, ValueError) as exc:
        raise ChatGPTError("Could not complete the test request to OpenAI.") from exc
    raise ChatGPTError("The ChatGPT test response ended before completion.")
