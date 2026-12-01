"""Test engine/platform_interaction/connector.py (đường truyền `Connection`): giữ nhịp heartbeat khi chờ, nhận ra tin "server cắt phiên", đổi token an
toàn khi nhiều process dùng chung 1 file. Không cần cTrader thật: socket giả + 1 HTTP server cục bộ giả
lập endpoint /apps/token. Định dạng lỗi của endpoint lấy từ lần thử thật 2026-10-01 (refresh token giả
-> HTTP 200 + {"errorCode": "ACCESS_DENIED", ...}), định dạng thành công lấy từ tài liệu Spotware."""

import json
import logging
import os
import oe_paths
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
_PROTO_DIR = os.path.join(_SRC_DIR, "engine", "proto", "generated")
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, _PROTO_DIR)
import OpenApiCommonMessages_pb2 as common_messages  # noqa: E402
import OpenApiMessages_pb2 as messages  # noqa: E402

from engine.platform_interaction import connector as connection_module  # noqa: E402
from engine.platform_interaction.connector import AuthError, ConnectRefused, Connection, Conversation, IncomingMessage, RequestRejected, TokenRefreshError, TokenRefreshRejected  # noqa: E402

_ACCESS_DENIED = {"errorCode": "ACCESS_DENIED", "description": "Access denied. Make sure the credentials are valid."}
_SUCCESS = {"accessToken": "A2", "tokenType": "bearer", "expiresIn": 2_628_000, "refreshToken": "R2",
            "errorCode": None, "description": None}


def _connection(token_file, oauth_url="http://127.0.0.1:9/apps/token", heartbeat_seconds=10):
    return Connection(
        host="demo.invalid", port=5035, heartbeat_seconds=heartbeat_seconds, token_file=str(token_file),
        oauth_token_url=oauth_url, client_id="test-client-id", client_secret="test-client-secret",
    )


def _write_tokens(path, access="A1", refresh="R1", expires_at=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"access_token": access, "refresh_token": refresh}
    if expires_at is not None:
        data["expires_at"] = expires_at
    path.write_text(json.dumps(data), encoding="utf-8")


def _read_tokens(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _framed(message) -> bytes:
    envelope = common_messages.ProtoMessage()
    envelope.payloadType = int(message.payloadType)
    envelope.payload = message.SerializeToString()
    data = envelope.SerializeToString()
    return struct.pack(">I", len(data)) + data


class _TokenServer:
    """HTTP server cục bộ giả endpoint token của cTrader; ghi lại mọi request để test kiểm tra."""

    def __init__(self, status=200, body=None, delay=0.0):
        self.status, self.body, self.delay = status, body, delay
        self.requests = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def _respond(self):
                owner.requests.append((self.command, self.path))
                if owner.delay:
                    time.sleep(owner.delay)
                raw = owner.body if isinstance(owner.body, bytes) else json.dumps(owner.body).encode("utf-8")
                self.send_response(owner.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = _respond

            def log_message(self, *args):
                pass

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}/apps/token"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc_info):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


# --- Đổi token ---

def test_refresh_posts_to_the_token_endpoint_and_saves_the_new_tokens(tmp_path):
    token_file = tmp_path / "state" / "tokens.json"
    _write_tokens(token_file)
    with _TokenServer(body=_SUCCESS) as server:
        assert _connection(token_file, server.url).refresh_access_token() is True
    method, path = server.requests[0]
    assert method == "POST"  # đúng ví dụ chính thức; đổi token vô hiệu token cũ nên không dùng GET
    assert "grant_type=refresh_token" in path and "refresh_token=R1" in path
    saved = _read_tokens(token_file)
    assert saved["access_token"] == "A2" and saved["refresh_token"] == "R2"
    assert abs(saved["expires_at"] - (time.time() + 2_628_000)) < 60
    assert not [p for p in token_file.parent.iterdir() if p.name.endswith(".tmp")]


def test_refresh_rejected_inside_an_http_200_body_raises_and_keeps_the_file(tmp_path):
    # Định dạng THẬT: lỗi đổi token về dưới dạng HTTP 200 + errorCode, KHÔNG phải mã lỗi HTTP.
    token_file = tmp_path / "state" / "tokens.json"
    _write_tokens(token_file)
    before = token_file.read_bytes()
    with _TokenServer(body=_ACCESS_DENIED) as server:
        with pytest.raises(TokenRefreshRejected, match="ACCESS_DENIED") as info:
            _connection(token_file, server.url).refresh_access_token()
    # Bị TỪ CHỐI thật = AuthError (FATAL_ERRORS: lõi dừng hẳn, báo 1 lần). KHÔNG được là ConnectionError: main.run bắt ConnectionError trong vòng nối lại và sẽ gửi lại refresh token chết mãi.
    assert isinstance(info.value, AuthError) and not isinstance(info.value, ConnectionError)
    assert token_file.read_bytes() == before


@pytest.mark.parametrize("body", [
    b"<html>captive portal</html>", b"", {"tokenType": "bearer"}, {"accessToken": "A2"}, {"refreshToken": "R2"},
])
def test_refresh_with_an_unusable_response_raises_and_keeps_the_file(tmp_path, body):
    token_file = tmp_path / "state" / "tokens.json"
    _write_tokens(token_file)
    before = token_file.read_bytes()
    with _TokenServer(body=body) as server:
        with pytest.raises(TokenRefreshError):
            _connection(token_file, server.url).refresh_access_token()
    assert token_file.read_bytes() == before


@pytest.mark.parametrize("status, expected", [
    (400, TokenRefreshRejected), (401, TokenRefreshRejected), (503, urllib.error.HTTPError), (429, urllib.error.HTTPError),
])
def test_refresh_http_error_status_is_a_rejection_or_transient(tmp_path, status, expected):
    # 4xx (trừ 408/429) = server từ chối thật (dừng hẳn); 5xx/408/429 = tạm thời, để main.run thử lại có backoff như lỗi mạng.
    token_file = tmp_path / "state" / "tokens.json"
    _write_tokens(token_file)
    before = token_file.read_bytes()
    with _TokenServer(status=status, body=_ACCESS_DENIED) as server:
        with pytest.raises(expected):
            _connection(token_file, server.url).refresh_access_token()
    assert token_file.read_bytes() == before


def test_refresh_without_expires_in_still_saves_the_new_tokens(tmp_path):
    # Token mới là thứ KHÔNG tạo lại được (refresh token cũ đã chết) — thiếu 1 field phụ không được làm mất chúng.
    token_file = tmp_path / "state" / "tokens.json"
    _write_tokens(token_file)
    with _TokenServer(body={"accessToken": "A2", "refreshToken": "R2"}) as server:
        _connection(token_file, server.url).refresh_access_token()
    saved = _read_tokens(token_file)
    assert saved == {"access_token": "A2", "refresh_token": "R2"}


def test_refresh_never_leaks_secrets_into_logs_or_errors(tmp_path, caplog):
    token_file = tmp_path / "state" / "tokens.json"
    _write_tokens(token_file, refresh="REFRESH-TOKEN-VALUE-XYZ")
    with _TokenServer(body=_ACCESS_DENIED) as server, caplog.at_level(logging.INFO):
        with pytest.raises(TokenRefreshRejected) as info:
            _connection(token_file, server.url).refresh_access_token()
    assert "event=TOKEN_REFRESH_FAILED" in caplog.text and "ACCESS_DENIED" in caplog.text
    for secret in ("REFRESH-TOKEN-VALUE-XYZ", "test-client-secret", "test-client-id"):
        assert secret not in caplog.text and secret not in str(info.value)


def test_refresh_is_skipped_when_another_process_already_refreshed(tmp_path):
    token_file = tmp_path / "state" / "tokens.json"
    _write_tokens(token_file, access="A1")
    with _TokenServer(body=_SUCCESS) as server:
        connection = _connection(token_file, server.url)
        connection._last_auth_access_token = "A1"  # token vừa bị server từ chối lúc auth
        _write_tokens(token_file, access="A9", refresh="R9")  # process khác vừa đổi xong
        assert connection.refresh_access_token() is False
    assert server.requests == []
    assert _read_tokens(token_file)["access_token"] == "A9"


def test_proactive_refresh_only_runs_inside_the_margin_and_not_twice(tmp_path):
    token_file = tmp_path / "state" / "tokens.json"
    now = time.time()
    _write_tokens(token_file, expires_at=now + 8 * 24 * 3600)  # còn 8 ngày: ngoài mốc 7 ngày
    with _TokenServer(body=_SUCCESS) as server:
        connection = _connection(token_file, server.url)
        assert connection.refresh_access_token_if_expiring() is False
        assert server.requests == []
        _write_tokens(token_file, expires_at=now + 6 * 24 * 3600)  # còn 6 ngày: trong mốc
        assert connection.refresh_access_token_if_expiring() is True
        assert len(server.requests) == 1
        assert connection.refresh_access_token_if_expiring() is False  # file đã mới (+30 ngày)
        assert len(server.requests) == 1


def test_token_without_expires_at_never_triggers_a_proactive_refresh(tmp_path):
    token_file = tmp_path / "state" / "tokens.json"
    _write_tokens(token_file)  # token lấy tay lần đầu, chưa có expires_at
    with _TokenServer(body=_SUCCESS) as server:
        assert _connection(token_file, server.url).refresh_access_token_if_expiring() is False
    assert server.requests == []


def test_concurrent_proactive_refreshes_send_exactly_one_request(tmp_path):
    # Điểm cốt lõi của khoá file: 3 process cùng thấy token sắp hết hạn, chỉ 1 được gọi server —
    # refresh token dùng 1 lần, 2 bên còn lại sẽ gửi token đã chết và bị từ chối.
    token_file = tmp_path / "state" / "tokens.json"
    _write_tokens(token_file, expires_at=time.time() + 3600)
    results = []
    with _TokenServer(body=_SUCCESS, delay=0.4) as server:
        def refresh():
            results.append(_connection(token_file, server.url).refresh_access_token_if_expiring())

        threads = [threading.Thread(target=refresh) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
    assert sorted(results) == [False, False, True]
    assert len(server.requests) == 1
    assert _read_tokens(token_file)["access_token"] == "A2"


def test_concurrent_reactive_refreshes_send_exactly_one_request(tmp_path):
    token_file = tmp_path / "state" / "tokens.json"
    _write_tokens(token_file, access="A1")
    results = []
    with _TokenServer(body=_SUCCESS, delay=0.4) as server:
        def refresh():
            connection = _connection(token_file, server.url)
            connection._last_auth_access_token = "A1"  # cả 3 cùng bị từ chối khi auth bằng A1
            results.append(connection.refresh_access_token())

        threads = [threading.Thread(target=refresh) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
    assert sorted(results) == [False, False, True]
    assert len(server.requests) == 1


def test_token_save_falls_back_to_in_place_write_when_replace_is_blocked(tmp_path, monkeypatch):
    token_file = tmp_path / "state" / "tokens.json"
    _write_tokens(token_file)
    connection = _connection(token_file)

    def blocked(*args, **kwargs):
        raise PermissionError("file is in use")

    monkeypatch.setattr(connection_module.os, "replace", blocked)
    monkeypatch.setattr(connection_module.time, "sleep", lambda seconds: None)
    connection._write_tokens_unlocked({"access_token": "A2", "refresh_token": "R2"})
    assert _read_tokens(token_file)["access_token"] == "A2"
    assert not list(tmp_path.rglob("*.tmp"))


def test_token_save_keeps_the_recovery_file_when_everything_fails(tmp_path, monkeypatch, caplog):
    token_file = tmp_path / "state" / "tokens.json"
    _write_tokens(token_file)
    connection = _connection(token_file)
    real_open = open

    def refuse_final_file(path, *args, **kwargs):
        if str(path) == str(token_file) and args and args[0] == "w":
            raise PermissionError("cannot write")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(connection_module.os, "replace", lambda *a, **k: (_ for _ in ()).throw(PermissionError("busy")))
    monkeypatch.setattr(connection_module.time, "sleep", lambda seconds: None)
    monkeypatch.setattr("builtins.open", refuse_final_file)
    with caplog.at_level(logging.INFO), pytest.raises(PermissionError):
        connection._write_tokens_unlocked({"access_token": "A2", "refresh_token": "R2"})
    monkeypatch.undo()
    recovery = list(tmp_path.rglob("*.tmp"))
    assert len(recovery) == 1 and _read_tokens(recovery[0])["access_token"] == "A2"
    assert "event=TOKEN_SAVE_FAILED" in caplog.text


# --- Khoá file token ---

def test_token_lock_makes_a_second_holder_wait(tmp_path):
    token_file = tmp_path / "tokens.json"
    first, second = _connection(token_file), _connection(token_file)
    entered, release = threading.Event(), threading.Event()

    def hold():
        with first._token_lock():
            entered.set()
            release.wait(10)

    holder = threading.Thread(target=hold)
    holder.start()
    assert entered.wait(10)
    threading.Timer(0.6, release.set).start()
    start = time.monotonic()
    with second._token_lock():
        waited = time.monotonic() - start
    holder.join(10)
    assert waited >= 0.4


def test_token_lock_times_out_instead_of_hanging_forever(tmp_path, monkeypatch):
    monkeypatch.setattr(connection_module, "_TOKEN_LOCK_TIMEOUT_SECONDS", 0.3)
    token_file = tmp_path / "tokens.json"
    first, second = _connection(token_file), _connection(token_file)
    entered, release = threading.Event(), threading.Event()

    def hold():
        with first._token_lock():
            entered.set()
            release.wait(10)

    holder = threading.Thread(target=hold)
    holder.start()
    assert entered.wait(10)
    try:
        with pytest.raises(TimeoutError):
            with second._token_lock():
                pass
    finally:
        release.set()
        holder.join(10)


def test_token_lock_excludes_another_process(tmp_path):
    # Production dùng nhiều PROCESS (mỗi account 1 process) nên phải kiểm chéo process chứ không chỉ luồng.
    token_file = tmp_path / "tokens.json"
    child_code = (
        "import sys, time\n"
        "sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2])\n"
        "from engine.platform_interaction.connector import Connection\n"
        "c = Connection('h', 1, 10, sys.argv[3], 'http://x', 'c', 's')\n"
        "with c._token_lock():\n"
        "    print('LOCKED', flush=True)\n"
        "    time.sleep(1.5)\n"
    )
    child = subprocess.Popen(
        [sys.executable, "-B", "-c", child_code, _SRC_DIR, _PROTO_DIR, str(token_file)],
        stdout=subprocess.PIPE, text=True,
    )
    try:
        assert child.stdout.readline().strip() == "LOCKED"
        start = time.monotonic()
        with _connection(token_file)._token_lock():
            waited = time.monotonic() - start
        assert waited >= 0.8
    finally:
        child.kill()
        child.wait(timeout=10)


# --- Tin "server cắt phiên" ---

def _invalidated(ids, reason=""):
    event = messages.ProtoOAAccountsTokenInvalidatedEvent()
    event.ctidTraderAccountIds.extend(ids)
    if reason:
        event.reason = reason
    return event


def _account_disconnect(ctid):
    event = messages.ProtoOAAccountDisconnectEvent()
    event.ctidTraderAccountId = ctid
    return event


def _client_disconnect(reason):
    event = messages.ProtoOAClientDisconnectEvent()
    event.reason = reason
    return event


def _receiving(tmp_path, *events, ctid=111):
    connection = _connection(tmp_path / "tokens.json")
    connection._ctid_trader_account_id = ctid
    connection._recv_buffer = b"".join(_framed(event) for event in events)
    return connection


def test_token_invalidated_for_our_account_forces_a_reconnect(tmp_path):
    connection = _receiving(tmp_path, _invalidated([111, 222], "Access Token is expired or recalled"))
    with pytest.raises(ConnectionError, match="expired or recalled"):
        connection.receive()


def test_token_invalidated_for_another_account_is_ignored(tmp_path):
    incoming = _receiving(tmp_path, _invalidated([222])).receive()
    assert isinstance(incoming.message, messages.ProtoOAAccountsTokenInvalidatedEvent)


def test_account_disconnect_only_matters_for_our_account(tmp_path):
    with pytest.raises(ConnectionError, match="ProtoOAAccountDisconnectEvent"):
        _receiving(tmp_path, _account_disconnect(111)).receive()
    incoming = _receiving(tmp_path, _account_disconnect(222)).receive()
    assert isinstance(incoming.message, messages.ProtoOAAccountDisconnectEvent)


def test_client_disconnect_always_forces_a_reconnect(tmp_path):
    with pytest.raises(ConnectionError, match="blocked by cTrader Administrator"):
        _receiving(tmp_path, _client_disconnect("The application access was blocked by cTrader Administrator")).receive()


def test_termination_event_before_authentication_counts_as_ours(tmp_path):
    with pytest.raises(ConnectionError):
        _receiving(tmp_path, _invalidated([999]), ctid=None).receive()


def test_termination_event_is_logged_before_raising(tmp_path, caplog):
    connection = _receiving(tmp_path, _invalidated([111], "token was refreshed"))
    with caplog.at_level(logging.INFO), pytest.raises(ConnectionError):
        connection.receive()
    assert "event=SESSION_TERMINATED" in caplog.text and "token was refreshed" in caplog.text


def test_messages_before_a_termination_event_are_still_delivered(tmp_path):
    connection = _receiving(tmp_path, common_messages.ProtoHeartbeatEvent(), _invalidated([111]))
    assert isinstance(connection.receive().message, common_messages.ProtoHeartbeatEvent)
    with pytest.raises(ConnectionError):
        connection.receive()


# --- authenticate() ghi nhớ account và token vừa dùng ---

def test_authenticate_remembers_the_account_and_the_token_it_used(tmp_path, monkeypatch):
    token_file = tmp_path / "state" / "tokens.json"
    _write_tokens(token_file, access="A1")
    connection = _connection(token_file)
    sent = []
    monkeypatch.setattr(connection, "send", lambda message, client_msg_id=None: sent.append(type(message).__name__) or "id")
    replies = iter([messages.ProtoOAApplicationAuthRes(), messages.ProtoOAAccountAuthRes()])
    monkeypatch.setattr(connection, "wait_for", lambda *args, **kwargs: next(replies))
    connection.authenticate(111)
    assert sent == ["ProtoOAApplicationAuthReq", "ProtoOAAccountAuthReq"]
    assert connection._ctid_trader_account_id == 111
    assert connection._last_auth_access_token == "A1"


def test_failed_authentication_remembers_the_rejected_token_but_not_the_account(tmp_path, monkeypatch):
    token_file = tmp_path / "state" / "tokens.json"
    _write_tokens(token_file, access="A1")
    connection = _connection(token_file)
    monkeypatch.setattr(connection, "send", lambda message, client_msg_id=None: "id")
    error = common_messages.ProtoErrorRes()
    error.errorCode = "CH_ACCESS_TOKEN_INVALID"
    monkeypatch.setattr(connection, "wait_for", lambda *args, **kwargs: error)
    with pytest.raises(AuthError):
        connection.authenticate(111)
    assert connection._ctid_trader_account_id is None
    assert connection._last_auth_access_token == "A1"


@pytest.mark.parametrize("failing_step, error_class, code, description, expected", [
    (1, common_messages.ProtoErrorRes, "CH_CLIENT_AUTH_FAILURE", "bad secret", "App auth failed: CH_CLIENT_AUTH_FAILURE bad secret"),
    (2, messages.ProtoOAErrorRes, "CH_ACCESS_TOKEN_INVALID", "bad token", "Account auth failed: CH_ACCESS_TOKEN_INVALID bad token"),
])
def test_an_authentication_error_names_the_step_then_the_code_then_the_description(tmp_path, monkeypatch, failing_step, error_class, code, description, expected):
    _write_tokens(tmp_path / "tokens.json", access="A1")
    connection = _connection(tmp_path / "tokens.json")
    monkeypatch.setattr(connection, "send", lambda message, client_msg_id=None: "id")
    error = error_class()
    error.errorCode, error.description = code, description
    replies = iter([error] if failing_step == 1 else [messages.ProtoOAApplicationAuthRes(), error])
    monkeypatch.setattr(connection, "wait_for", lambda *args, **kwargs: next(replies))
    with pytest.raises(AuthError) as info:
        connection.authenticate(111)
    assert str(info.value) == expected


# --- Xác thực bị từ chối: vĩnh viễn thì dừng, tạm thời thì chờ theo lời dặn của server ---

def _oa_error(code, description="", **fields):
    error = messages.ProtoOAErrorRes()
    error.errorCode, error.description = code, description
    for name, value in fields.items():
        setattr(error, name, value)
    return error


def _auth_attempt(tmp_path, monkeypatch, *replies):
    _write_tokens(tmp_path / "tokens.json", access="A1")
    connection = _connection(tmp_path / "tokens.json")
    monkeypatch.setattr(connection, "send", lambda message, client_msg_id=None: "id")
    queue = iter(replies)
    seen = []
    monkeypatch.setattr(connection, "wait_for", lambda *classes, **kwargs: (seen.append(classes), next(queue))[1])
    return connection, seen


def test_app_auth_also_waits_for_the_proto_oa_error_reply_the_server_really_sent_on_2026_11_21(tmp_path, monkeypatch):
    connection, seen = _auth_attempt(tmp_path, monkeypatch, _oa_error("CH_CLIENT_AUTH_FAILURE", "bad client"))
    with pytest.raises(AuthError, match="App auth failed: CH_CLIENT_AUTH_FAILURE bad client"):
        connection.authenticate(111)
    assert messages.ProtoOAErrorRes in seen[0] and common_messages.ProtoErrorRes in seen[0]


@pytest.mark.parametrize("code", ["CH_CLIENT_AUTH_FAILURE", "CH_OA_CLIENT_NOT_FOUND", "CH_ACCESS_TOKEN_INVALID", "OA_AUTH_TOKEN_EXPIRED", "CH_CTID_TRADER_ACCOUNT_NOT_FOUND",
                                  "RET_NO_SUCH_LOGIN", "RET_ACCOUNT_DISABLED", "ACCOUNT_NOT_AUTHORIZED", "CHANNEL_IS_BLOCKED"])
def test_a_refused_credential_is_a_fatal_auth_error_never_a_reconnect(tmp_path, monkeypatch, code):
    connection, _ = _auth_attempt(tmp_path, monkeypatch, messages.ProtoOAApplicationAuthRes(), _oa_error(code, "no"))
    with pytest.raises(AuthError) as info:
        connection.authenticate(111)
    assert not isinstance(info.value, ConnectionError) and code in str(info.value)


@pytest.mark.parametrize("code", ["CONNECTIONS_LIMIT_EXCEEDED", "REQUEST_FREQUENCY_EXCEEDED", "SERVER_IS_UNDER_MAINTENANCE", "CH_SERVER_NOT_REACHABLE", "BLOCKED_PAYLOAD_TYPE", "SOMETHING_NEW"])
def test_a_temporary_refusal_is_a_connection_error_the_reconnect_loop_retries_with_backoff(tmp_path, monkeypatch, code):
    connection, _ = _auth_attempt(tmp_path, monkeypatch, _oa_error(code, "later"))
    with pytest.raises(ConnectRefused) as info:
        connection.authenticate(111)
    assert isinstance(info.value, ConnectionError) and not isinstance(info.value, AuthError)
    assert info.value.retry_after_seconds is None and f"App auth refused: {code} later" == str(info.value)


def test_the_server_retry_after_and_maintenance_end_become_the_minimum_wait(tmp_path, monkeypatch):
    connection, _ = _auth_attempt(tmp_path, monkeypatch, _oa_error("BLOCKED_PAYLOAD_TYPE", "slow down", retryAfter=45))
    with pytest.raises(ConnectRefused) as info:
        connection.authenticate(111)
    assert info.value.retry_after_seconds == 45.0
    end_seconds = int(time.time()) + 600  # ProtoOAErrorRes: Unix GIÂY
    connection, _ = _auth_attempt(tmp_path, monkeypatch, _oa_error("SERVER_IS_UNDER_MAINTENANCE", "", maintenanceEndTimestamp=end_seconds))
    with pytest.raises(ConnectRefused) as info:
        connection.authenticate(111)
    assert 590 <= info.value.retry_after_seconds <= 601
    common_error = common_messages.ProtoErrorRes()  # ProtoErrorRes: Unix MILI GIÂY
    common_error.errorCode, common_error.maintenanceEndTimestamp = "SERVER_IS_UNDER_MAINTENANCE", (int(time.time()) + 300) * 1000
    connection, _ = _auth_attempt(tmp_path, monkeypatch, common_error)
    with pytest.raises(ConnectRefused) as info:
        connection.authenticate(111)
    assert 290 <= info.value.retry_after_seconds <= 301
    connection, _ = _auth_attempt(tmp_path, monkeypatch, _oa_error("SERVER_IS_UNDER_MAINTENANCE", "", maintenanceEndTimestamp=int(time.time()) - 5))
    with pytest.raises(ConnectRefused) as info:
        connection.authenticate(111)
    assert info.value.retry_after_seconds is None  # giờ hết bảo trì đã qua: không có gì để chờ thêm


def test_account_auth_refusals_are_classified_the_same_way(tmp_path, monkeypatch):
    connection, _ = _auth_attempt(tmp_path, monkeypatch, messages.ProtoOAApplicationAuthRes(), _oa_error("CONNECTIONS_LIMIT_EXCEEDED", "full", retryAfter=30))
    with pytest.raises(ConnectRefused, match="Account auth refused: CONNECTIONS_LIMIT_EXCEEDED full") as info:
        connection.authenticate(111)
    assert info.value.retry_after_seconds == 30.0 and connection._ctid_trader_account_id is None


def test_a_client_disconnect_from_the_server_means_wait_and_a_blocked_application_means_wait_much_longer(tmp_path):
    with pytest.raises(ConnectRefused) as info:
        _receiving(tmp_path, _client_disconnect("maintenance restart")).receive()
    assert info.value.retry_after_seconds == 60.0
    with pytest.raises(ConnectRefused) as info:
        _receiving(tmp_path, _client_disconnect("The application access was blocked by cTrader Administrator")).receive()
    assert info.value.retry_after_seconds == 900.0
    with pytest.raises(ConnectRefused) as info:
        _receiving(tmp_path, _invalidated([111], "token was refreshed")).receive()
    assert info.value.retry_after_seconds is None  # token bị đổi: nối lại ngay như trước (đọc token mới từ file)


# --- Phát hiện server im lặng (kết nối chết nửa vời) ---

def test_check_alive_passes_while_bytes_arrive_and_raises_after_two_minutes_of_silence(tmp_path, monkeypatch):
    connection = _connection(tmp_path / "tokens.json")
    clock = [1000.0]
    monkeypatch.setattr(connection_module.time, "monotonic", lambda: clock[0])
    connection._last_received_at = 1000.0
    clock[0] = 1119.0
    connection.check_alive()  # 119 s: chưa quá hạn
    clock[0] = 1121.0
    with pytest.raises(ConnectionError, match="sent nothing for 121s"):
        connection.check_alive()


def test_any_received_byte_resets_the_silence_clock_even_a_partial_message(tmp_path, monkeypatch):
    connection = _connection(tmp_path / "tokens.json")
    clock = [1000.0]
    monkeypatch.setattr(connection_module.time, "monotonic", lambda: clock[0])

    class _OneChunk:
        def recv(self, size):
            return b"\x00\x00"  # chưa đủ 4 byte độ dài: chưa thành message, nhưng server rõ ràng còn sống

    connection._sock = _OneChunk()
    connection._last_received_at = 1000.0
    clock[0] = 1110.0
    connection._pump_socket()
    clock[0] = 1200.0
    connection.check_alive()  # 90 s kể từ byte cuối, không phải 200 s
    assert connection._last_received_at == 1110.0


# --- Heartbeat trong lúc chờ ---

class _SilentSocket:
    """Socket giả: không bao giờ có dữ liệu đến (recv hết giờ như timeout 1s thật), ghi lại mọi byte gửi đi."""

    def __init__(self):
        self.sent = bytearray()

    def sendall(self, data):
        self.sent += data

    def recv(self, size):
        time.sleep(0.02)
        raise socket.timeout()

    def close(self):
        pass


def _sent_payload_types(raw: bytes):
    types, offset = [], 0
    while offset < len(raw):
        (length,) = struct.unpack(">I", raw[offset:offset + 4])
        envelope = common_messages.ProtoMessage()
        envelope.ParseFromString(raw[offset + 4:offset + 4 + length])
        types.append(envelope.payloadType)
        offset += 4 + length
    return types


def test_wait_for_keeps_sending_heartbeats_while_it_waits(tmp_path):
    # Log live trước khi sửa: khoảng trống heartbeat lên tới 22s đúng lúc chờ số dư/đặt lệnh (chuẩn 10s).
    connection = _connection(tmp_path / "tokens.json", heartbeat_seconds=0.1)
    connection._sock = _SilentSocket()
    connection._last_sent_at = time.monotonic()
    with pytest.raises(TimeoutError):
        connection.wait_for(messages.ProtoOAAccountAuthRes, timeout_seconds=0.6)
    heartbeat = int(common_messages.ProtoHeartbeatEvent().payloadType)
    assert _sent_payload_types(bytes(connection._sock.sent)).count(heartbeat) >= 3


def test_wait_for_does_not_send_heartbeats_faster_than_the_interval(tmp_path):
    connection = _connection(tmp_path / "tokens.json", heartbeat_seconds=60)
    connection._sock = _SilentSocket()
    connection._last_sent_at = time.monotonic()
    with pytest.raises(TimeoutError):
        connection.wait_for(messages.ProtoOAAccountAuthRes, timeout_seconds=0.3)
    assert bytes(connection._sock.sent) == b""


def test_wait_for_still_returns_the_awaited_message_and_defers_the_rest(tmp_path):
    connection = _connection(tmp_path / "tokens.json")
    connection._sock = _SilentSocket()
    connection._last_sent_at = time.monotonic()
    awaited = messages.ProtoOAAccountAuthRes()
    awaited.ctidTraderAccountId = 111
    connection._recv_buffer = _framed(common_messages.ProtoHeartbeatEvent()) + _framed(awaited)
    result = connection.wait_for(messages.ProtoOAAccountAuthRes)
    assert result.ctidTraderAccountId == 111
    assert [type(m.message) for m in connection._deferred] == [common_messages.ProtoHeartbeatEvent]


# --- TLS: kho chứng chỉ của VM thiếu CA (Let's Encrypt YR2 của *.ctraderapi.com) ---

class _FakeRawSocket:
    def close(self):
        pass


class _FakeTlsSocket:
    def settimeout(self, value):
        pass

    def close(self):
        pass


class _FakeHttpResponse:
    def __init__(self, body):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _certifi_ca_count():
    import certifi

    return len(ssl.create_default_context(cafile=certifi.where()).get_ca_certs())


def test_connect_trusts_everything_certifi_trusts(tmp_path, monkeypatch):
    # Thật 2026-10-01 trên VM OE12: kho chứng chỉ Windows chỉ có 16 CA nên không dựng được chuỗi Let's Encrypt (intermediate
    # YR2) của *.ctraderapi.com -> CERTIFICATE_VERIFY_FAILED và vòng thử kết nối lại khi đó lặp vô hạn. Phải tin cả bộ CA của certifi
    # (cùng cách engine/record/discord.py đã xử lý). Kiểm HÀNH VI: context dùng để bắt tay tin được ít nhất mọi CA mà certifi tin.
    seen = {}
    monkeypatch.setattr(connection_module.socket, "create_connection", lambda address, timeout=None: _FakeRawSocket())

    def fake_wrap_socket(self, sock, **kwargs):
        seen["context"], seen["server_hostname"] = self, kwargs.get("server_hostname")
        return _FakeTlsSocket()

    monkeypatch.setattr(ssl.SSLContext, "wrap_socket", fake_wrap_socket)
    _connection(tmp_path / "tokens.json").connect()
    assert seen["server_hostname"] == "demo.invalid"  # vẫn kiểm tên máy chủ
    assert seen["context"].verify_mode == ssl.CERT_REQUIRED and seen["context"].check_hostname is True
    assert len(seen["context"].get_ca_certs()) >= _certifi_ca_count()


def test_token_refresh_trusts_everything_certifi_trusts_too(tmp_path, monkeypatch):
    # Cùng lý do với connect(): nếu openapi.ctrader.com đổi sang chuỗi chứng chỉ mà kho Windows của VM không có thì lần refresh
    # tự động (~23 ngày sau khi cấp token) sẽ lỗi lặp đúng lúc không ai trông.
    token_file = tmp_path / "state" / "tokens.json"
    _write_tokens(token_file)
    seen = {}

    def fake_urlopen(request, timeout=None, context=None):
        seen["context"] = context
        return _FakeHttpResponse(json.dumps(_SUCCESS).encode("utf-8"))

    monkeypatch.setattr(connection_module.urllib.request, "urlopen", fake_urlopen)
    assert _connection(token_file).refresh_access_token() is True
    assert isinstance(seen["context"], ssl.SSLContext)
    assert len(seen["context"].get_ca_certs()) >= _certifi_ca_count()
    assert _read_tokens(token_file)["access_token"] == "A2"


# --- Hàng đợi chờ, bộ đệm giá (chuyển từ bộ test cũ test_engine_smoke) ---

def test_wait_for_does_not_lose_unmatched_messages():
    # Loi that truoc day: wait_for() vut bo moi message khong dung kieu dang cho -> 1 ORDER_FILLED
    # bay ve dung luc position_sizing.py dang cho ProtoOATraderRes se mat vinh vien, state/exposure khong
    # bao gio biet lenh da khop. Gio chung phai duoc day lai hang doi va receive() tra ra sau.
    from engine.platform_interaction.connector import Connection, IncomingMessage

    class _Msg:
        pass

    class _Wanted:
        pass

    connection = Connection.__new__(Connection)
    connection._deferred = []
    connection.maybe_send_heartbeat = lambda: None  # wait_for() giu nhip heartbeat; test nay chi kiem hang doi
    unrelated = IncomingMessage(payload_type=2126, message=_Msg(), raw_payload=b"", client_msg_id=None)
    wanted = IncomingMessage(payload_type=2122, message=_Wanted(), raw_payload=b"", client_msg_id="abc")
    inbox = [unrelated, wanted]

    connection.receive = lambda: inbox.pop(0) if inbox else None

    result = connection.wait_for(_Wanted, timeout_seconds=5.0)
    assert isinstance(result, _Wanted)
    # message khong khop PHAI con nguyen trong hang doi, khong bi vut
    assert len(connection._deferred) == 1
    assert connection._deferred[0] is unrelated


def test_wait_for_predicate_rejects_same_type_from_another_request():
    # Loi that truoc day: chi khop theo KIEU message -> 1 ExecutionEvent cua lenh CU bay ve bi nham
    # la phan hoi cua lenh vua gui, khien lenh vua gui bi ghi nham thanh "rejected".
    from engine.platform_interaction.connector import Connection, IncomingMessage

    class _Event:
        def __init__(self, tag):
            self.tag = tag

    connection = Connection.__new__(Connection)
    connection._deferred = []
    connection.maybe_send_heartbeat = lambda: None  # wait_for() giu nhip heartbeat; test nay chi kiem loc predicate
    other = IncomingMessage(payload_type=2126, message=_Event("cua-lenh-cu"), raw_payload=b"", client_msg_id="other")
    mine = IncomingMessage(payload_type=2126, message=_Event("cua-toi"), raw_payload=b"", client_msg_id="mine")
    inbox = [other, mine]
    connection.receive = lambda: inbox.pop(0) if inbox else None

    result = connection.wait_for(
        _Event, predicate=lambda incoming: incoming.client_msg_id == "mine", timeout_seconds=5.0
    )
    assert result.tag == "cua-toi"
    assert connection._deferred[0] is other


def test_wait_for_can_leave_the_matched_message_for_the_main_loop_too():
    # `keep`: nơi gọi chỉ cần BIẾT lệnh đóng đã khớp; ghi lãi/lỗ vẫn là của event_listener nên tin khớp phải còn trong hàng đợi. Tin khớp mà `keep` từ chối thì được lấy hẳn.
    from engine.platform_interaction.connector import Connection, IncomingMessage

    class _Event:
        def __init__(self, tag):
            self.tag = tag

    connection = Connection.__new__(Connection)
    connection._deferred = []
    connection.maybe_send_heartbeat = lambda: None
    fill = IncomingMessage(payload_type=2126, message=_Event("fill"), raw_payload=b"", client_msg_id=None)
    cancel = IncomingMessage(payload_type=2126, message=_Event("cancel"), raw_payload=b"", client_msg_id=None)
    inbox = [fill, cancel]
    connection.receive = lambda: inbox.pop(0) if inbox else None

    assert connection.wait_for(_Event, keep=lambda incoming: incoming.message.tag == "fill", timeout_seconds=5.0).tag == "fill"
    assert connection._deferred == [fill]  # đã trả cho nơi gọi VÀ còn lại cho vòng chính
    assert connection.wait_for(_Event, keep=lambda incoming: incoming.message.tag == "fill", timeout_seconds=5.0).tag == "cancel"
    assert connection._deferred == [fill]  # tin thứ hai `keep` từ chối nên không được đẩy lại: hàng đợi không thêm gì


def test_a_tls_read_that_is_not_ready_yet_is_the_same_as_a_quiet_second_not_a_lost_connection():
    # 2026-12-01 14:46:19Z (MC3): SSLWantReadError ("chưa đủ byte của bản ghi TLS") lọt ra khỏi _pump_socket; nếu nó tới vòng chính thì OE nối lại toàn bộ chỉ vì một lần chờ chưa xong.
    connection = _bare_connection()
    connection._recv_buffer = b"partial"

    class _Sock:
        def recv(self, size):
            raise ssl.SSLWantReadError("The operation did not complete (read) (_ssl.c:2570)")

    connection._sock = _Sock()
    before = time.monotonic()
    connection._last_received_at = before
    connection._pump_socket()  # không ném gì
    assert connection._recv_buffer == b"partial" and connection._last_received_at == before  # chưa nhận byte nào: đồng hồ im lặng KHÔNG bị đặt lại


def _bare_connection():
    from engine.platform_interaction.connector import Connection
    connection = Connection.__new__(Connection)
    connection._recv_buffer = b""
    connection._deferred = []
    connection._latest_spot_raw = {}
    return connection


def _spot(symbol_id, bid=None, ask=None):
    event = messages.ProtoOASpotEvent()
    event.ctidTraderAccountId = 1
    event.symbolId = symbol_id
    if bid is not None:
        event.bid = bid
    if ask is not None:
        event.ask = ask
    return event


def test_spot_event_missing_a_side_keeps_previous_value():
    # Tai lieu chinh thuc: "As the bid and ask fields are optional, you may not necessarily see
    # ProtoOASpotEvent messages where both are specified" (help.ctrader.com/open-api/symbol-data/).
    # Ban cu ghi thang (bid, ask) -> field vang thanh 0 -> ty gia tinh lot = 0 / chia 0.
    connection = _bare_connection()
    connection._recv_buffer = (
        _framed(_spot(7, bid=15_000_000, ask=15_002_000))
        + _framed(_spot(7, ask=15_003_000))  # chi co ask
        + _framed(_spot(7, bid=14_999_000))  # chi co bid
    )
    connection._extract_one_message()
    assert connection.get_latest_spot(7) == (15_000_000, 15_002_000)
    connection._extract_one_message()
    assert connection.get_latest_spot(7) == (15_000_000, 15_003_000)  # bid GIU NGUYEN, khong ve 0
    connection._extract_one_message()
    assert connection.get_latest_spot(7) == (14_999_000, 15_003_000)


def test_spot_events_are_not_logged_per_tick(caplog):
    connection = _bare_connection()
    connection._recv_buffer = b"".join(_framed(_spot(7, bid=1, ask=2)) for _ in range(50))
    with caplog.at_level(logging.INFO):
        for _ in range(50):
            connection._extract_one_message()
    assert connection.get_latest_spot(7) == (1, 2)
    assert "event=MESSAGE_RECEIVED" not in caplog.text  # khong 1 dong log/tick


def test_non_spot_messages_are_still_logged(caplog):
    import OpenApiCommonMessages_pb2 as common_messages
    connection = _bare_connection()
    connection._recv_buffer = _framed(common_messages.ProtoHeartbeatEvent())
    with caplog.at_level(logging.INFO):
        connection._extract_one_message()
    assert "event=MESSAGE_RECEIVED" in caplog.text
    assert "ProtoHeartbeatEvent" in caplog.text


# --- Giới hạn 50 request/giây ---

def test_the_fifty_first_request_within_one_second_waits_for_the_window_to_pass(tmp_path, monkeypatch):
    import types

    clock = {"now": 100.0}
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        clock["now"] += seconds

    monkeypatch.setattr(connection_module, "time", types.SimpleNamespace(monotonic=lambda: clock["now"], sleep=sleep))
    connection = _connection(tmp_path / "tokens.json")
    request = messages.ProtoOATraderReq()
    for _ in range(50):
        connection._throttle(request)
    assert slept == []  # 50 request đầu trong cùng 1 giây: chưa phải chờ
    connection._throttle(request)
    assert slept == [1.0]  # request thứ 51 chờ hết cửa sổ 1 giây của request đầu tiên
    clock["now"] += 5.0
    connection._throttle(request)
    assert slept == [1.0]  # sang cửa sổ mới thì không chờ nữa


# --- Giới hạn 5 request lịch sử/giây ---

def _fake_clock(monkeypatch, tmp_path):
    import types

    clock = {"now": 100.0}
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        clock["now"] += seconds

    monkeypatch.setattr(connection_module, "time", types.SimpleNamespace(monotonic=lambda: clock["now"], sleep=sleep))
    return _connection(tmp_path / "tokens.json"), clock, slept


def test_history_requests_are_spaced_a_quarter_second_apart(tmp_path, monkeypatch):
    connection, clock, slept = _fake_clock(monkeypatch, tmp_path)
    connection._throttle(messages.ProtoOAOrderDetailsReq())
    assert slept == []  # request lịch sử đầu tiên: không có gì để chờ
    clock["now"] += 0.1
    connection._throttle(messages.ProtoOADealListByPositionIdReq())  # loại lịch sử khác nhưng cùng một trần: tính chung
    assert slept == [pytest.approx(0.15)]  # còn thiếu 0,25 - 0,1
    clock["now"] += 0.25
    connection._throttle(messages.ProtoOAOrderDetailsReq())
    assert slept == [pytest.approx(0.15)]  # đã cách đủ 0,25 giây: không chờ thêm


def test_other_requests_are_not_held_back_by_the_history_limit(tmp_path, monkeypatch):
    connection, clock, slept = _fake_clock(monkeypatch, tmp_path)
    connection._throttle(messages.ProtoOAOrderDetailsReq())
    connection._throttle(messages.ProtoOATraderReq())
    connection._throttle(messages.ProtoOANewOrderReq())
    assert slept == []  # đặt lệnh không bao giờ phải xếp sau một câu hỏi lịch sử
    connection._throttle(messages.ProtoOAOrderDetailsReq())
    assert slept == [0.25]  # request lịch sử kế tiếp vẫn bị giãn cách tính từ lần lịch sử trước


# --- Hỏi-đáp: ask / ask_order (kế thừa từ Conversation) ---

def _talking_connection(replies):
    """Connection thật nhưng không có socket: `send` ghi lại và trả mã "mine", `receive` lấy từ hàng `replies`."""
    connection = Connection.__new__(Connection)
    connection._deferred = []
    connection.maybe_send_heartbeat = lambda: None
    connection.sent = []
    connection.send = lambda message: connection.sent.append(message) or "mine"
    inbox = list(replies)
    connection.receive = lambda: inbox.pop(0) if inbox else None
    return connection


def _reply(message, client_msg_id):
    return IncomingMessage(payload_type=0, message=message, raw_payload=b"", client_msg_id=client_msg_id)


def test_the_connection_gets_ask_and_ask_order_from_conversation():
    assert issubclass(Connection, Conversation)
    assert Connection.ask is Conversation.ask and Connection.ask_order is Conversation.ask_order


def test_ask_returns_the_reply_of_the_requested_kind_and_keeps_other_messages_for_the_main_loop():
    fill = messages.ProtoOAExecutionEvent()
    trader = messages.ProtoOATraderRes()
    connection = _talking_connection([_reply(fill, None), _reply(trader, "mine")])
    request = messages.ProtoOATraderReq()
    assert connection.ask(request, messages.ProtoOATraderRes) is trader
    assert connection.sent == [request]
    assert [item.message for item in connection._deferred] == [fill]  # tin khớp lệnh bay về giữa chừng không bị vứt


def test_ask_turns_the_error_of_this_very_request_into_request_rejected():
    error = messages.ProtoOAErrorRes()
    error.errorCode, error.description = "CH_ORDER_NOT_FOUND", "no such order"
    connection = _talking_connection([_reply(error, "mine")])
    with pytest.raises(RequestRejected, match="ProtoOAOrderDetailsReq failed: CH_ORDER_NOT_FOUND no such order") as info:
        connection.ask(messages.ProtoOAOrderDetailsReq(), messages.ProtoOAOrderDetailsRes)
    assert (info.value.request_name, info.value.error_code, info.value.error_description) == ("ProtoOAOrderDetailsReq", "CH_ORDER_NOT_FOUND", "no such order")
    assert isinstance(info.value, RuntimeError)


def test_ask_does_not_mistake_the_error_of_another_request_for_its_own():
    other_error = messages.ProtoOAErrorRes()
    other_error.errorCode = "SOMETHING_ELSE"
    trader = messages.ProtoOATraderRes()
    connection = _talking_connection([_reply(other_error, "another-request"), _reply(trader, "mine")])
    assert connection.ask(messages.ProtoOATraderReq(), messages.ProtoOATraderRes) is trader
    assert [item.message for item in connection._deferred] == [other_error]


def test_ask_skips_replies_of_the_right_kind_that_do_not_belong_to_it():
    mine, other = messages.ProtoOAOrderDetailsRes(), messages.ProtoOAOrderDetailsRes()
    mine.order.orderId, other.order.orderId = 5, 6
    connection = _talking_connection([_reply(other, "x"), _reply(mine, "x")])
    got = connection.ask(messages.ProtoOAOrderDetailsReq(), messages.ProtoOAOrderDetailsRes, belongs=lambda res: res.order.orderId == 5)
    assert got is mine and [item.message for item in connection._deferred] == [other]


def test_ask_gives_up_with_a_timeout_when_nothing_answers(monkeypatch):
    connection = _talking_connection([])
    monkeypatch.setattr(Connection, "wait_for", lambda self, *classes, predicate=None, timeout_seconds=15.0: (_ for _ in ()).throw(TimeoutError("no reply")))
    with pytest.raises(TimeoutError):
        connection.ask(messages.ProtoOATraderReq(), messages.ProtoOATraderRes)


def test_ask_order_hands_the_gateways_message_id_to_the_matcher_and_returns_the_raw_reply():
    error = messages.ProtoOAErrorRes()
    error.errorCode = "TRADING_BAD_VOLUME"
    event = messages.ProtoOAExecutionEvent()
    event.order.clientOrderId = "mine:L1"
    seen = []

    def matcher_for(sent_msg_id):
        seen.append(sent_msg_id)
        return lambda incoming: incoming.client_msg_id == sent_msg_id

    connection = _talking_connection([_reply(event, "not-mine"), _reply(error, "mine")])
    assert connection.ask_order(messages.ProtoOACancelOrderReq(), matcher_for) is error  # lỗi là kết quả bình thường: trả về thô, KHÔNG ném
    assert seen == ["mine"] and [item.message for item in connection._deferred] == [event]


def test_ask_order_only_waits_for_order_replies(monkeypatch):
    seen = {}
    connection = _talking_connection([])
    monkeypatch.setattr(Connection, "wait_for", lambda self, *classes, predicate=None, timeout_seconds=15.0: seen.update(classes=classes) or "reply")
    assert connection.ask_order(messages.ProtoOACancelOrderReq(), lambda sent_msg_id: (lambda incoming: True)) == "reply"
    assert set(seen["classes"]) == {messages.ProtoOAExecutionEvent, messages.ProtoOAOrderErrorEvent, messages.ProtoOAErrorRes}
