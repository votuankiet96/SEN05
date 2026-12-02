"""Test dashboard mini (src/dashboard/dashboard.py): danh sách acc từ thẻ Redis, nhận diện OE theo launcher (process_control.find_instances), trạng thái từ log + nhật ký, dừng/chạy/chạy lại,
giấu bí mật, và hàng rào Host/Origin/mã chống giả mạo của HTTP. Đường sửa config nằm ở test_dashboard_redis.py, logic form ở test_dashboard_form.py.
Hoàn toàn offline: Redis là bản giả (cfg_fakes), bảng tiến trình / kill / bật OE / bộ nạp config đều là bản giả; thư mục oe_module là một cây giả trong tmp_path.
"""

import http.client
import json
import os
import sqlite3
import sys
import threading
from datetime import datetime, timezone

import pytest

import oe_paths

sys.path.insert(0, os.path.join(oe_paths.SRC, "dashboard"))
import config_store as cs  # noqa: E402
import dashboard as dash_mod  # noqa: E402
import process_control as pc  # noqa: E402
from cfg_fakes import FakeClient  # noqa: E402

NOW = 1795000000.0  # 2026-11-18 ... giữ cố định cho mọi test
CREATED = 1794990000  # epoch giây: các OE giả đã chạy được 10000 giây
STAMP = "2026-11-18T10:26:{:02d}Z"
BAT = r"C:\x\oe_module\run\oe_run.bat"

CT_YAML = """platform: {client_id: CID-123, client_secret: SECRET-CLIENT, oauth_token_url: "https://example.test/token", environment: demo}
config_redis: {host: 127.0.0.1, port: 6380, password: SECRET-REDIS, db: 4}
de_redis: {host: 10.0.0.1, port: 6380, password: SECRET-REDIS, db: 0}
state_redis: {host: 10.0.0.1, port: 6380, password: SECRET-REDIS, db: 3}
strategies: {combo: STOP}
accounts: {}
"""
MT_YAML = """strategies: {combo: STOP}
accounts:
  MT-ONE:
    config_source: redis
    platform:
      password: "OLD-PW"
"""
CT_BLOCK = {"account_id": 111, "tag": "ONE", "platform": {"token_file": "./state/one.json"}, "state_backend": "redis", "risk": {"total_percent": 10.0, "risk_basis": "balance"},
            "protection": {"ksl": 2.618, "legs_ktp": [2.618, 3.33]},
            "channels": [{"strategy": "combo", "symbol": "US30", "timeframe": "M30", "broker_symbol": "US30", "source": "raw"},
                         {"strategy": "combo", "symbol": "US30", "timeframe": "M45", "broker_symbol": "US30", "source": "raw"}]}
MT_BLOCK = {"account_id": 222, "tag": "MT", "platform": {"host": ["1.2.3.4:443"], "server_timezone": "Europe/Athens"}, "state_backend": "redis", "risk": {"total_percent": 5.0, "risk_basis": "balance"},
            "protection": {"ksl": 2.618, "legs_ktp": [2.618, 3.33]}, "channels": [{"strategy": "combo", "symbol": "US30", "timeframe": "M30", "broker_symbol": "#US30", "source": "raw"}]}


def _proc(pid, ppid, name, cmd, created=CREATED):
    return {"pid": pid, "ppid": ppid, "name": name, "cmd": cmd, "created": created}


def _ct_chain(base=10):
    return [_proc(base, 1, "cmd.exe", f"cmd /c {BAT} ctrader CT-ONE"), _proc(base + 1, base, "python.exe", r'"C:\Python\python.exe" -B "C:\x\oe_module\src\core_engine\main.py"')]


def _mt_chain(base=20):
    main = r'"C:\venv\python.exe" -B "C:\x\oe_module\src\core_engine\main.py"'
    return [_proc(base, 1, "cmd.exe", f"cmd /c {BAT} metatrader MT-ONE"), _proc(base + 1, base, "python.exe", main), _proc(base + 2, base + 1, "python.exe", main)]


class FakeOS:
    """Bảng tiến trình giả: kill xoá tiến trình, spawn thêm chuỗi launcher + python của acc."""

    def __init__(self, procs=()):
        self.procs, self.killed, self.spawned = list(procs), [], []

    def processes(self):
        return [dict(p) for p in self.procs]

    def kill(self, pid):
        self.killed.append(pid)
        self.procs = [p for p in self.procs if p["pid"] != pid]

    def spawn(self, root, branch, account):
        self.spawned.append((branch, account))
        self.procs += _ct_chain(90) if account == "CT-ONE" else _mt_chain(95)


class TrackedOS(FakeOS):
    def __init__(self, events, procs=()):
        super().__init__(procs)
        self.events = events

    def kill(self, pid):
        self.events.append("kill")
        super().kill(pid)

    def spawn(self, root, branch, account):
        self.events.append("spawn")
        super().spawn(root, branch, account)


class Env:
    """Cây oe_module giả + Redis giả có hai thẻ (CT-ONE, MT-ONE) + Dashboard nối với chúng."""

    def __init__(self, tmp_path, *, supervisor=False, procs=()):
        self.root = str(tmp_path / "oe_module")
        for folder, name, text in (("ctrader", "ctrader_config.yaml", CT_YAML), ("metatrader", "mt5_config.yaml", MT_YAML)):
            os.makedirs(os.path.join(self.root, "src", folder))
            with open(os.path.join(self.root, "src", folder, name), "w", encoding="utf-8", newline="") as handle:
                handle.write(text)
        self.client = FakeClient()
        self.store = cs.ConfigStore(self.client)
        self.events, self.errors_for_validate, self.init_calls, self.validated = [], [], [], []
        self.os = TrackedOS(self.events, procs)
        self.dash = dash_mod.Dashboard(self.root, store=self.store, processes=self.os.processes, kill=self.os.kill, spawn=self.os.spawn, print_channels=lambda *a: (2, "TABLE"), clock=lambda: NOW,
                                       init_state=self._init, validate_staged=self._validate)
        self.publish("CT-ONE", "ctrader", CT_BLOCK)
        self.publish("MT-ONE", "metatrader", MT_BLOCK)
        self.set_supervisor(supervisor)

    def publish(self, name, branch, block):
        self.store.stage(name, branch, block, "seed")
        self.store.promote(name)

    def set_supervisor(self, alive):
        beat = datetime.now(timezone.utc).strftime(cs.STAMP) if alive else "2020-01-01T00:00:00Z"
        self.client.hset("OE_SUPERVISOR", mapping={"pid": 7, "beat_at": beat})

    def _validate(self, root, branch, name, count):
        self.validated.append((branch, name, count, self.client.hashes.get(f"OE_CFG_{name}:STAGED", {}).get("version")))
        return list(self.errors_for_validate)

    def _init(self, root, branch, name, suffix=""):
        self.init_calls.append((branch, name, suffix))
        return True, "META card created"

    def yaml(self, branch="ctrader"):
        with open(os.path.join(self.root, "src", branch, cs.BRANCH_FILES[branch]), "rb") as handle:
            return handle.read().decode("utf-8")


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def _write_log(root, branch, account, lines, age=5):
    folder = os.path.join(root, "run", branch, "logs", account)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "oe.log")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    os.utime(path, (NOW - age, NOW - age))
    return path


# ----------------------------------------------------------------------------------------------
# Acc và tiến trình
# ----------------------------------------------------------------------------------------------

def test_accounts_come_from_the_redis_cards(env):
    accounts = {a["name"]: a for a in dash_mod.load_accounts(env.store)}
    assert accounts["CT-ONE"] == {"name": "CT-ONE", "branch": "ctrader", "tag": "ONE", "account_id": 111, "channels": 2, "strategies": ["combo"], "total_percent": 10.0, "state_backend": "redis",
                                  "config_version": 1, "enabled": True}
    assert accounts["MT-ONE"]["branch"] == "metatrader" and accounts["MT-ONE"]["account_id"] == 222
    env.store._c.hset("OE_CFG_MT-ONE", mapping={"enabled": "0"})
    assert dash_mod.load_accounts(env.store)[1]["enabled"] is False


def test_instances_follow_the_launcher_chain_and_ignore_everything_else(env):
    stray = [_proc(30, 1, "cmd.exe", f"cmd /c {BAT} ctrader CT-ONE check"),          # chế độ check không phải OE chạy thật
             _proc(31, 1, "cmd.exe", f"cmd /c {BAT} metatrader CT-ONE"),             # sai nhánh cho acc này
             _proc(32, 1, "cmd.exe", f"cmd /c {BAT} ctrader NOBODY"),                # acc không có trong config
             _proc(40, 1, "python.exe", r'python -B "C:\x\oe_module\src\core_engine\main.py"'),  # python main.py không có launcher
             _proc(41, 1, "python.exe", "python some_other_script.py"),
             _proc(42, 1, "cmd.exe", None)]                                          # tiến trình hệ thống không có dòng lệnh
    instances, orphans = pc.find_instances(_ct_chain() + _mt_chain() + stray, dash_mod.load_accounts(env.store))
    assert set(instances) == {"CT-ONE", "MT-ONE"}
    assert instances["CT-ONE"]["launchers"] == [10] and instances["CT-ONE"]["mains"] == [11]
    assert instances["MT-ONE"]["pids"] == {20: 0, 21: 1, 22: 2}  # launcher -> stub -> python thật
    assert instances["MT-ONE"]["mains"] == [21, 22]
    assert instances["CT-ONE"]["started"] == CREATED
    assert orphans == [40]


def test_state_is_stopped_running_starting_stale_or_duplicate(env):
    ct_log = STAMP.format(1) + " INFO component=connection event=MESSAGE_SENT"
    _write_log(env.root, "ctrader", "CT-ONE", [ct_log], age=5)
    state = lambda name: {r["name"]: r for r in env.dash.status()["accounts"]}[name]["state"]  # noqa: E731
    assert state("CT-ONE") == "stopped" and state("MT-ONE") == "stopped"
    env.os.procs = _ct_chain()
    assert state("CT-ONE") == "running"
    _write_log(env.root, "ctrader", "CT-ONE", [ct_log], age=dash_mod.STALE_SECONDS["ctrader"] + 30)
    assert state("CT-ONE") == "stale"
    env.os.procs = _ct_chain()[:1]  # launcher đã có, python chưa lên
    assert state("CT-ONE") == "starting"
    env.os.procs = _ct_chain(10) + _ct_chain(50)
    assert state("CT-ONE") == "duplicate"


def test_an_mt5_oe_is_not_called_stale_between_its_hourly_log_lines(env):
    """MT5 không có nhịp tim: giữa hai tín hiệu log chỉ có SESSION_SUMMARY mỗi giờ, nên 10 phút im lặng là bình thường (cTrader im 10 phút thì treo)."""
    line = STAMP.format(1) + " INFO component=runtime event=SESSION_SUMMARY"
    env.os.procs = _mt_chain()
    row = lambda: {r["name"]: r for r in env.dash.status()["accounts"]}["MT-ONE"]  # noqa: E731
    _write_log(env.root, "metatrader", "MT-ONE", [line], age=600)
    assert row()["state"] == "running" and row()["log"]["conn"] == "ok"
    _write_log(env.root, "metatrader", "MT-ONE", [line], age=dash_mod.STALE_SECONDS["metatrader"] + 30)
    assert row()["state"] == "stale" and row()["log"]["conn"] == "unknown"
    env.os.procs = _ct_chain()
    _write_log(env.root, "ctrader", "CT-ONE", [line], age=600)  # cùng 10 phút im lặng ở cTrader thì là treo
    assert {r["name"]: r for r in env.dash.status()["accounts"]}["CT-ONE"]["state"] == "stale"


def test_status_reports_pids_uptime_the_run_card_and_the_supervisor_heartbeat(tmp_path):
    env = Env(tmp_path, supervisor=True, procs=_ct_chain())
    env.client.hset("OE_RUN_CT-ONE", mapping={"state": "running", "last_error": ""})
    status = env.dash.status()
    row = {r["name"]: r for r in status["accounts"]}["CT-ONE"]
    assert row["pids"] == [10, 11] and row["uptime_s"] == NOW - CREATED and row["run"]["state"] == "running" and row["config_version"] == 1
    assert status["supervisor"]["alive"] is True and status["orphans"] == [] and status["now"].endswith("Z")
    env.set_supervisor(False)
    assert env.dash.status()["supervisor"]["alive"] is False


# ----------------------------------------------------------------------------------------------
# Log và nhật ký
# ----------------------------------------------------------------------------------------------

def test_login_failures_in_the_last_ten_minutes_are_counted_with_the_last_error(env):
    stamp = lambda offset: datetime.fromtimestamp(NOW - offset, timezone.utc).strftime(cs.STAMP)  # noqa: E731
    lines = [f'{stamp(900)} WARNING component=connection event=BROKER_CONNECT_FAILED error="ServerError: OLD_VERSION"',   # quá 10 phút: không tính
             f'{stamp(60)} WARNING component=connection event=BROKER_CONNECT_FAILED error="ServerError: OLD_VERSION"',
             f'{stamp(10)} WARNING component=connection event=BROKER_CONNECT_FAILED error="ConnectError: timeout"']
    path = _write_log(env.root, "metatrader", "MT-ONE", lines, age=3)
    info = dash_mod.read_log(path, NOW, 120)
    assert info["failures_10m"] == 2 and info["last_error"] == "ConnectError: timeout" and info["conn"] == "login_failed" and info["age_s"] == 3


def test_a_startup_after_the_last_failure_means_connection_ok(env):
    stamp = lambda offset: datetime.fromtimestamp(NOW - offset, timezone.utc).strftime(cs.STAMP)  # noqa: E731
    lines = [f'{stamp(120)} WARNING component=connection event=BROKER_CONNECT_FAILED error="x"', f"{stamp(100)} INFO component=runtime event=STARTUP_COMPLETE"]
    info = dash_mod.read_log(_write_log(env.root, "metatrader", "MT-ONE", lines, age=3), NOW, 120)
    assert info["conn"] == "ok" and info["failures_10m"] == 1  # lỗi cũ trong 10 phút nhưng OE đã lên lại sau đó và log đang chạy
    assert dash_mod.read_log(os.path.join(env.root, "nope.log"), NOW, 120) == {"age_s": None, "failures_10m": 0, "last_error": None, "conn": "unknown"}


def test_journal_summary_reads_the_latest_snapshot_signal_and_open_legs(env):
    folder = os.path.join(env.root, "run", "ctrader", "state", "CT-ONE")
    os.makedirs(folder)
    path = os.path.join(folder, "journal.sqlite")
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE snapshots (at TEXT, balance REAL, equity REAL);
        CREATE TABLE signals (signal_id TEXT, received_at TEXT, strategy TEXT, symbol TEXT, timeframe TEXT, side TEXT);
        CREATE TABLE orders (signal_id TEXT, status TEXT);
        INSERT INTO snapshots VALUES ('2026-11-18T09:03:00Z', 100, 101), ('2026-11-18T10:03:00Z', 110, 112.5);
        INSERT INTO signals VALUES ('S1', '2026-11-18T08:00:00Z', 'combo', 'US30', 'M30', 'BUY'), ('S2', '2026-11-18T10:10:05Z', 'ma_cross', 'BTCUSD', 'M10', 'SELL');
        INSERT INTO orders VALUES ('S2', 'FILLED'), ('S2', 'FILLED'), ('S2', 'CLOSED'), ('S1', 'FILLED'), ('S1', 'FILLED'), ('S1', 'FILLED'), (NULL, 'FILLED');
    """)
    conn.commit()
    conn.close()
    summary = dash_mod.read_journal(path, ["ma_cross"])
    assert summary["snapshot"] == {"at": "2026-11-18T10:03:00Z", "equity": 112.5} and summary["last_signal"]["symbol"] == "BTCUSD"
    assert summary["open_legs"] == 2  # 3 chân FILLED của combo (chiến lược đã bỏ khỏi config) và 1 chân không rõ tín hiệu không tính
    assert dash_mod.read_journal(path, ["ma_cross", "combo"])["open_legs"] == 5 and dash_mod.read_journal(path, ["nothing"])["open_legs"] == 0
    assert dash_mod.read_journal(os.path.join(env.root, "missing.sqlite"), ["ma_cross"]) is None
    assert dash_mod.read_journal(str(_empty_db(env)), ["ma_cross"]) is None  # file có nhưng chưa có bảng


def _empty_db(env):
    path = os.path.join(env.root, "empty.sqlite")
    sqlite3.connect(path).close()
    return path


def test_log_endpoint_caps_the_number_of_lines(env):
    _write_log(env.root, "ctrader", "CT-ONE", [f"line {n}" for n in range(700)])
    assert len(env.dash.log("CT-ONE", 10_000)) == dash_mod.MAX_LOG_LINES and env.dash.log("CT-ONE", 3) == ["line 697", "line 698", "line 699"]
    assert env.dash.log("MT-ONE", 5) == []  # chưa có log: danh sách rỗng, không lỗi


# ----------------------------------------------------------------------------------------------
# Thao tác
# ----------------------------------------------------------------------------------------------

def test_stop_kills_the_launcher_first_then_children_from_the_deepest_up(env):
    env.os.procs = _mt_chain() + _ct_chain()
    result = env.dash.act("MT-ONE", "stop")
    assert result["ok"] and env.os.killed == [20, 22, 21]
    assert {p["pid"] for p in env.os.procs} == {10, 11}  # acc kia không bị đụng


def test_stop_on_a_stopped_account_is_a_no_op(env):
    assert env.dash.act("CT-ONE", "stop") == {"ok": True, "message": "account was already stopped"} and env.os.killed == []


def test_start_refuses_a_running_account_and_starts_a_stopped_one(env):
    env.os.procs = _ct_chain()
    refused = env.dash.act("CT-ONE", "start")
    assert not refused["ok"] and env.os.spawned == []
    started = env.dash.act("MT-ONE", "start")
    assert started["ok"] and env.os.spawned == [("metatrader", "MT-ONE")]
    assert not env.dash.act("MT-ONE", "start")["ok"] and len(env.os.spawned) == 1  # bấm hai lần không bật hai OE


def test_restart_stops_then_starts_exactly_once(env):
    env.os.procs = _ct_chain()
    assert env.dash.act("CT-ONE", "restart")["ok"]
    assert env.os.killed == [10, 11] and env.os.spawned == [("ctrader", "CT-ONE")]


def test_unknown_account_or_action_is_rejected_before_anything_runs(env):
    env.os.procs = _ct_chain()
    for bad in ("CT-ONE; calc", "CT-ONE:STAGED", "NOBODY"):
        with pytest.raises(KeyError):
            env.dash.act(bad, "stop")
    with pytest.raises(ValueError):
        env.dash.act("CT-ONE", "format")
    assert env.os.killed == [] and env.os.spawned == []


def test_every_action_is_written_to_the_actions_log(env):
    env.os.procs = _ct_chain()
    env.dash.act("CT-ONE", "stop")
    with open(os.path.join(env.root, "run", "dashboard", "actions.log"), encoding="utf-8") as handle:
        assert "stop CT-ONE ok=True" in handle.read()


# ----------------------------------------------------------------------------------------------
# Config và bí mật
# ----------------------------------------------------------------------------------------------

def test_the_config_view_never_contains_a_secret(env):
    for account in ("CT-ONE", "MT-ONE"):
        text = json.dumps(env.dash.config(account), ensure_ascii=False)
        for secret in ("SECRET-CLIENT", "SECRET-REDIS", "OLD-PW"):
            assert secret not in text
    view = env.dash.config("CT-ONE")
    assert view["channel_count"] == 2 and view["account"]["account_id"] == 111 and view["print_channels"] == "TABLE" and "channels" not in view["account"]
    assert view["shared"]["de_redis"] == {"host": "10.0.0.1", "port": 6380, "password": "***", "db": 0}


# ----------------------------------------------------------------------------------------------
# HTTP: Host / Origin / mã chống giả mạo
# ----------------------------------------------------------------------------------------------

@pytest.fixture
def server(env):
    httpd = dash_mod.make_server(env.dash, "127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield env, httpd.server_port
    httpd.shutdown()
    httpd.server_close()


def _call(port, method, path, *, host=None, headers=None, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.putrequest(method, path, skip_host=True)
    conn.putheader("Host", host or f"127.0.0.1:{port}")
    for key, value in (headers or {}).items():
        conn.putheader(key, value)
    data = json.dumps(body).encode("utf-8") if body is not None else b""
    conn.putheader("Content-Length", str(len(data)))
    conn.endheaders(data)
    response = conn.getresponse()
    payload = response.read()
    conn.close()
    return response.status, payload


def test_the_page_carries_the_token_and_the_status_endpoint_answers(server):
    env, port = server
    status, page = _call(port, "GET", "/")
    assert status == 200 and env.dash.token.encode() in page and b"__TOKEN__" not in page
    status, payload = _call(port, "GET", "/api/status")
    assert status == 200 and {a["name"] for a in json.loads(payload)["accounts"]} == {"CT-ONE", "MT-ONE"}


def test_a_request_with_the_wrong_host_or_origin_is_refused(server):
    _, port = server
    assert _call(port, "GET", "/api/status", host="evil.example:80")[0] == 403  # DNS rebinding
    assert _call(port, "GET", "/api/status", headers={"Origin": "http://evil.example"})[0] == 403


def test_posting_needs_the_token_and_a_known_account(server):
    env, port = server
    body = {"account": "MT-ONE", "action": "start"}
    assert _call(port, "POST", "/api/action", body=body)[0] == 403
    assert _call(port, "POST", "/api/action", body=body, headers={"X-OE-Token": "wrong"})[0] == 403
    assert _call(port, "POST", "/api/action", body=body, headers={"X-OE-Token": env.dash.token, "Origin": "http://evil.example"})[0] == 403
    assert env.os.spawned == []
    status, payload = _call(port, "POST", "/api/action", body=body, headers={"X-OE-Token": env.dash.token})
    assert status == 200 and json.loads(payload)["ok"] and env.os.spawned == [("metatrader", "MT-ONE")]
    assert _call(port, "POST", "/api/action", body={"account": "NOBODY", "action": "stop"}, headers={"X-OE-Token": env.dash.token})[0] == 404
    assert _call(port, "POST", "/api/action", body={"account": "CT-ONE", "action": "format"}, headers={"X-OE-Token": env.dash.token})[0] == 400
    assert _call(port, "POST", "/api/restore", body={}, headers={"X-OE-Token": env.dash.token})[0] == 404  # đường khôi phục file YAML đã bỏ


def test_a_redis_outage_is_reported_not_hidden_behind_a_stale_list(server):
    env, port = server
    env.client.scan_iter = lambda **kwargs: (_ for _ in ()).throw(cs.RedisError("connection refused"))
    status, payload = _call(port, "GET", "/api/status")
    assert status == 500 and "connection refused" in json.loads(payload)["message"]


# ----------------------------------------------------------------------------------------------
# OAuth
# ----------------------------------------------------------------------------------------------

def test_the_oauth_result_marks_accounts_that_are_already_in_use(env):
    class FakeOAuth:
        @staticmethod
        def exchange_and_list(root_, code, token_file, *, platform):
            assert code == "CODE" and token_file == "./state/t.json" and platform["client_id"] == "CID-123"  # mục platform do dashboard đọc từ YAML rồi đưa vào
            return {"token_file": token_file, "expires_in_days": 30.4, "accounts": [{"ctid": 111, "login": 1, "live": False, "broker": "X"}, {"ctid": 999, "login": 2, "live": True, "broker": "Y"}]}

    env.dash._oauth = FakeOAuth
    result = env.dash.oauth_exchange("CODE", "./state/t.json")
    assert [a["used_by"] for a in result["accounts"]] == ["CT-ONE", None]
