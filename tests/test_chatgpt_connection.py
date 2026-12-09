import hashlib
import io
import json
import threading
import time
from base64 import urlsafe_b64encode
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import ProxyHandler, build_opener

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from agent_switcher import cli
from agent_switcher.core import chatgpt
from agent_switcher.core.activity_log import ActivityLog
from agent_switcher.core.providers.codex import CodexProvider
from agent_switcher.core.store import Store


@pytest.fixture
def store(tmp_path):
    return Store(CodexProvider(tmp_path / "codex"), activity_log=ActivityLog(tmp_path / "events.jsonl"))


def make_connection(store, name="connected", expires_at=None):
    return store.save_chatgpt_profile(name, {
        "client_id": "oaiapp_fixture", "subject": "user-fixture", "email": "owner@example.com",
        "scopes": chatgpt.SCOPES.split(), "expires_at": expires_at or int(time.time()) + 200,
        "access_token": "initial-access", "refresh_token": "initial-refresh",
    }, reconnect=False)


def test_dynamic_registration_preserves_codex_auth_and_reuses_issued_client(store, monkeypatch):
    store.home.mkdir()
    store.auth_file.write_bytes(b"native-auth")
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    public_key["kid"] = "fixture"
    calls = []
    exchanges = []
    thread_errors = []
    issued = "oaiapp_fixture"
    nonce_for_response = None

    def browser(url):
        nonlocal nonce_for_response
        parsed = urlsplit(url)
        assert parsed.scheme == "https" and parsed.netloc == "auth.openai.com"
        query = {name: values[0] for name, values in parse_qs(parsed.query).items()}
        calls.append(query)
        nonce_for_response = query["nonce"]

        def callback():
            try:
                opener = build_opener(ProxyHandler({}))
                with pytest.raises(HTTPError) as rejected:
                    opener.open(query["redirect_uri"] + "?" + urlencode({"state": "wrong", "code": "wrong"}))
                assert rejected.value.code == 400
                rejected.value.close()
                params = {"state": query["state"], "code": "fixture-code"}
                if query["client_id"] == chatgpt.DYNAMIC_CLIENT:
                    params["client_id"] = issued
                with opener.open(query["redirect_uri"] + "?" + urlencode(params)) as response:
                    assert response.status == 200
            except Exception as exc:
                thread_errors.append(exc)

        thread = threading.Thread(target=callback)
        threads.append(thread)
        thread.start()

    def open_fixture(_proxy, request):
        if request.full_url == chatgpt.JWKS_URL:
            return {"keys": [public_key]}
        assert request.full_url == chatgpt.TOKEN_URL
        form = {name: values[0] for name, values in parse_qs(request.data.decode()).items()}
        exchanges.append(form)
        token = jwt.encode({
            "sub": "user", "exp": int(time.time()) + 240, "iss": chatgpt.ISSUER,
            "aud": issued, "nonce": nonce_for_response, "email": "owner@example.com",
        }, private_key, algorithm="RS256", headers={"kid": "fixture"})
        return {
            "access_token": "fixture-access", "refresh_token": "fixture-refresh",
            "scope": chatgpt.SCOPES, "expires_in": 3600, "id_token": token,
        }

    threads = []
    monkeypatch.setattr(chatgpt, "_json_request", open_fixture)
    profile = chatgpt.ChatGPTLogin(store).sign_in("new", browser)
    chatgpt.ChatGPTLogin(store).sign_in("new", browser, reconnect=True)
    for thread in threads:
        thread.join(timeout=2)
    assert not thread_errors
    assert profile.chatgpt_connected and profile.active
    assert profile.identity.email == "owner@example.com"
    assert store.auth_file.read_bytes() == b"native-auth"
    assert calls[0]["agent_name_hint"] == "Agent Switcher"
    assert calls[0]["client_id"] == chatgpt.DYNAMIC_CLIENT
    assert calls[1]["client_id"] == issued
    assert "agent_name_hint" not in calls[1]
    assert calls[0]["ext_agent_host_id"] == calls[1]["ext_agent_host_id"]
    for authorization, exchange in zip(calls, exchanges):
        assert exchange["client_id"] == issued
        assert exchange["redirect_uri"] == authorization["redirect_uri"]
        assert exchange["resource"] == chatgpt.RESOURCE
        challenge = urlsafe_b64encode(hashlib.sha256(exchange["code_verifier"].encode()).digest())
        assert authorization["code_challenge"] == challenge.decode().rstrip("=")
    with pytest.raises(chatgpt.ChatGPTError, match="identity"):
        chatgpt._verify_identity(store, "new", chatgpt.read_connection(profile.path)["id_token"], issued, "bad-nonce")
    assert "fixture-access" not in store.activity_log.path.read_text()
    assert "fixture-code" not in store.activity_log.path.read_text()


def test_profile_selection_keeps_native_credentials_and_usage_is_separate(store):
    store.home.mkdir()
    store.profile_path("native").write_bytes(b"{}")
    store.switch("native")
    store.auth_file.write_bytes(b'{"live": true}')
    make_connection(store)
    assert store.active() == "connected"
    assert store.codex_active() == "native"
    assert store.auth_file.read_bytes() == b'{"live": true}'
    assert not store.fetch_usage(store.profile("connected")).available
    assert store.profile_debug_info(store.profile("connected")).account_id == "user-fixture"

    store.rename("native", "native-renamed")
    assert store.active() == "connected"
    assert store.codex_active() == "native-renamed"
    store.rename("connected", "connected-renamed")
    assert store.active() == "connected-renamed"
    assert store.switch("native-renamed") == "connected-renamed"
    assert store.profile_path("native-renamed").read_bytes() == b'{"live": true}'
    assert store.auth_file.read_bytes() == b'{"live": true}'

    store.switch("connected-renamed")
    store.delete("connected-renamed")
    assert store.active() == "native-renamed"
    assert store.profiles() == ["native-renamed"]


def test_refresh_serializes_rotating_credentials_and_preserves_scope(store, monkeypatch):
    profile = make_connection(store, expires_at=1)
    refreshes = []

    def refresh(_store, _name, _purpose, fields):
        refreshes.append(fields)
        return {"access_token": "next-access", "refresh_token": "next-refresh", "expires_in": 3600}

    monkeypatch.setattr(chatgpt, "_token_request", refresh)
    results = []
    threads = [threading.Thread(target=lambda: results.append(chatgpt.access_token(store, profile.name))) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=3)
    assert results == ["next-access", "next-access"]
    assert refreshes == [{
        "grant_type": "refresh_token", "client_id": "oaiapp_fixture",
        "resource": chatgpt.RESOURCE, "refresh_token": "initial-refresh",
    }]
    assert chatgpt.read_connection(profile.path)["refresh_token"] == "next-refresh"


def test_inference_test_requires_completed_response(store, monkeypatch):
    profile = make_connection(store)
    response_event = b'{"type":"response.completed"}'

    def fake_open(_proxy, request, timeout=8):
        assert request.get_header("Authorization") == "Bearer initial-access"
        if request.full_url.endswith("/models"):
            return io.BytesIO(b'{"models":[{"visibility":"list","slug":"fixture-model"}]}')
        assert request.full_url.endswith("/responses")
        body = json.loads(request.data)
        assert body["stream"] is True and body["store"] is False and body["model"] == "fixture-model"
        return io.BytesIO(b"data: " + response_event + b"\n\n")

    monkeypatch.setattr(chatgpt, "_open", fake_open)
    assert chatgpt.test_connection(store, profile.name) == "fixture-model"
    response_event = b'{"type":"response.incomplete"}'
    with pytest.raises(chatgpt.ChatGPTError, match="did not complete"):
        chatgpt.test_connection(store, profile.name)


def test_cli_switch_connected_profile_does_not_refresh_native_clients(store, monkeypatch, capsys):
    make_connection(store)
    monkeypatch.setattr(cli, "Store", lambda _provider: store)

    def unexpected(*_args):
        pytest.fail("Selecting a connected profile must not touch native clients")

    monkeypatch.setattr(cli, "restart_chatgpt_desktop", unexpected)
    monkeypatch.setattr(cli, "request_client_sync", unexpected)
    assert cli.main(["switch", "connected", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["profile"]["sign_in_method"] == "chatgpt"
