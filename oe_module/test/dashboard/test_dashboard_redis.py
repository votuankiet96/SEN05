"""Test đường sửa config của dashboard (cấu hình nằm trên Redis): form / template, ghi qua bản chờ -> bộ nạp config thật -> thẻ chính, mật khẩu MT5 đi đường YAML (và được trả lại khi lỗi), acc mới,
khôi phục phiên bản trước, lệnh gửi supervisor khi nó sống / tự bật-dừng khi nó không chạy. Offline: môi trường giả dùng chung ở test_dashboard.py (Redis giả, bảng tiến trình, bộ nạp config giả).
"""

import http.client
import json
import os
import sys
import threading

import pytest
import yaml

import oe_paths

sys.path.insert(0, os.path.join(oe_paths.SRC, "dashboard"))
import dashboard as dash_mod  # noqa: E402
from test_dashboard import CT_BLOCK, CT_YAML, MT_BLOCK, Env, _ct_chain  # noqa: E402


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path, supervisor=True, procs=_ct_chain())  # supervisor đang sống, CT-ONE đang chạy


def _edit(env, **changes):
    form = env.dash.form("CT-ONE")
    form.update(changes)
    return form


def _token_file(env, name="tokens_new.json"):
    os.makedirs(os.path.join(env.root, "run", "ctrader", "state"), exist_ok=True)
    open(os.path.join(env.root, "run", "ctrader", "state", name), "w").write("{}")
    return "./state/" + name


def _new_ct_form(env, **changes):
    return dict(env.dash.template("ctrader"), name="CT-NEW", account_id=333, tag="NEW", token_file=_token_file(env), **changes)


def _mt_new_form():
    return {"branch": "metatrader", "name": "MT-NEW", "account_id": 444, "tag": "N", "state_backend": "redis", "total_percent": 5, "risk_basis": "balance", "ksl": 2.618,
            "legs_ktp": [2.618], "password": "SECRET-NEW", "host": ["9.9.9.9:443"], "server_timezone": "Europe/Athens", "channels": MT_BLOCK["channels"]}


# ----------------------------------------------------------------------------------------------
# Đọc
# ----------------------------------------------------------------------------------------------

def test_the_form_comes_from_the_redis_card_and_never_carries_the_password(env):
    form = env.dash.form("CT-ONE")
    assert form["tag"] == "ONE" and len(form["channels"]) == 2 and form["strategies"] == ["combo"] and form["token_file"] == "./state/one.json"
    mt = env.dash.form("MT-ONE")
    assert mt["password"] == "" and mt["host"] == ["1.2.3.4:443"] and "OLD-PW" not in json.dumps(mt)
    with pytest.raises(KeyError):
        env.dash.form("NOBODY")


def test_the_template_copies_the_first_account_of_the_branch_from_its_redis_card(env):
    template = env.dash.template("ctrader")
    assert template["name"] == "" and template["account_id"] is None and len(template["channels"]) == 2 and template["strategies"] == ["combo"]
    env.publish("CT-AAA", "ctrader", dict(CT_BLOCK, account_id=5, channels=CT_BLOCK["channels"][:1]))  # thẻ đầu theo thứ tự tên là mẫu
    assert len(env.dash.template("ctrader")["channels"]) == 1
    with pytest.raises(ValueError, match="branch must be one of"):
        env.dash.template("nope")


# ----------------------------------------------------------------------------------------------
# Ghi
# ----------------------------------------------------------------------------------------------

def test_a_dry_run_validates_the_staged_card_shows_a_json_diff_and_leaves_nothing_behind(env):
    result = env.dash.apply(_edit(env, tag="NEW-TAG"), dry_run=True)
    assert result["ok"] and result["dry_run"] and result["changed"] == ["tag"] and '+ "tag": "NEW-TAG"' in result["diff"] and result["password_changes"] is False
    assert env.validated == [("ctrader", "CT-ONE", 2, "2")]  # bộ nạp config thật đọc bản chờ v2
    assert env.store.card("CT-ONE")["version"] == "1" and env.store.card("CT-ONE", ":STAGED") == {} and env.os.killed == [] and env.os.spawned == []


def test_a_real_edit_promotes_the_card_and_leaves_the_restart_to_a_live_supervisor(env):
    result = env.dash.apply(_edit(env, tag="NEW-TAG"))
    assert result["ok"] and result["version"] == 2 and result["action"] == "supervisor" and "supervisor will restart" in result["message"]
    assert env.store.card("CT-ONE")["version"] == "2" and env.store.block("CT-ONE")["tag"] == "NEW-TAG"
    assert json.loads(env.store._c.lindex("OE_CFG_CT-ONE:HIST", 0))["block"]["tag"] == "ONE"
    assert env.os.killed == [] and env.os.spawned == []  # dashboard không tự dừng/bật khi supervisor còn sống
    assert env.yaml() == CT_YAML  # file YAML không bị đụng (acc ctrader không có bí mật)


def test_without_a_live_supervisor_the_dashboard_restarts_the_account_itself(tmp_path):
    env = Env(tmp_path, supervisor=False, procs=_ct_chain())
    result = env.dash.apply(_edit(env, tag="NEW-TAG"))
    assert result["ok"] and result["action"] == "restart" and "supervisor is NOT running" in result["message"]
    assert len(env.os.killed) == 2 and env.os.spawned == [("ctrader", "CT-ONE")]


def test_a_card_the_loader_refuses_is_never_promoted(env):
    env.errors_for_validate = ["The OE config loader refused the staged card: risk.total_percent"]
    result = env.dash.apply(_edit(env, total_percent=5))
    assert result["ok"] is False and "refused" in result["errors"][0]
    assert env.store.card("CT-ONE")["version"] == "1" and env.store.card("CT-ONE", ":STAGED") == {} and env.os.killed == []


def test_a_form_with_errors_is_refused_before_anything_is_staged(env):
    result = env.dash.apply(_edit(env, total_percent=0))
    assert result["ok"] is False and any("T (total_percent)" in e for e in result["errors"]) and env.validated == [] and env.client.hashes.get("OE_CFG_CT-ONE:STAGED") is None
    with pytest.raises(ValueError, match="branch must be one of"):
        env.dash.apply(dict(_edit(env), branch="nope"))


def test_an_unchanged_form_says_so_and_changes_nothing(env):
    result = env.dash.apply(env.dash.form("CT-ONE"))
    assert result["ok"] and result["changed"] == [] and "no configuration change" in result["message"] and env.store.card("CT-ONE")["version"] == "1" and env.validated == []


def test_an_mt5_password_goes_to_yaml_only_and_a_failure_puts_the_yaml_back(env):
    form = env.dash.form("MT-ONE")
    form["password"] = "NEW-SECRET"
    form["server_timezone"] = "Europe/Moscow"
    result = env.dash.apply(form)
    assert result["ok"] and result["version"] == 2
    assert yaml.safe_load(env.yaml("metatrader"))["accounts"]["MT-ONE"]["platform"]["password"] == "NEW-SECRET"
    assert "NEW-SECRET" not in json.dumps(env.client.hashes) and env.store.block("MT-ONE")["platform"]["server_timezone"] == "Europe/Moscow"
    before = env.yaml("metatrader")
    env.store.promote = lambda name: (_ for _ in ()).throw(ValueError("the card changed after the staged copy was prepared"))  # lỗi ở bước cuối
    form["password"] = "ANOTHER"
    failed = env.dash.apply(form)
    assert failed["ok"] is False and failed["rolled_back"] and env.yaml("metatrader") == before and env.store.card("MT-ONE", ":STAGED") == {}


def test_a_new_mt5_account_creates_a_minimal_yaml_block_with_its_password(env):
    result = env.dash.apply(_mt_new_form())
    assert result["ok"] and env.init_calls == [("metatrader", "MT-NEW", ":STAGED")]
    assert yaml.safe_load(env.yaml("metatrader"))["accounts"]["MT-NEW"] == {"config_source": "redis", "platform": {"password": "SECRET-NEW"}} and "SECRET-NEW" not in json.dumps(env.client.hashes)


def test_a_new_ctrader_account_lives_only_on_redis_and_gets_init_state_on_the_staged_card(env):
    form = _new_ct_form(env)
    before = env.yaml()
    result = env.dash.apply(form)
    assert result["ok"] and result["kind"] == "new" and result["version"] == 1 and env.init_calls == [("ctrader", "CT-NEW", ":STAGED")]
    assert env.yaml() == before and env.store.block("CT-NEW")["account_id"] == 333 and "CT-NEW" in {a["name"] for a in dash_mod.load_accounts(env.store)}
    dup = env.dash.apply(dict(form, name="CT-NEW2"))  # cùng account_id với CT-NEW
    assert dup["ok"] is False and any("two OEs would trade" in e for e in dup["errors"])


def test_a_new_ctrader_account_needs_its_token_file_and_a_name_unused_in_both_branches(env):
    form = dict(env.dash.template("ctrader"), name="CT-NEW", account_id=333, token_file="./state/tokens_new.json")
    assert any("does not exist yet" in e for e in env.dash.apply(form)["errors"]) and env.init_calls == [] and env.store.card("CT-NEW") == {}
    assert any("already used by another account" in e for e in env.dash.apply(dict(form, name="MT-ONE"))["errors"])
    assert any("Token file must look like" in e for e in env.dash.apply(dict(form, token_file="../x.json"))["errors"])


def test_a_failed_init_state_drops_the_staged_card_and_creates_nothing(env):
    env.dash._init_state = lambda root, branch, name, suffix="": (False, "Redis down")
    result = env.dash.apply(_new_ct_form(env))
    assert result["ok"] is False and result["rolled_back"] and "Redis down" in result["errors"][0] and env.store.card("CT-NEW") == {} and env.store.card("CT-NEW", ":STAGED") == {}


# ----------------------------------------------------------------------------------------------
# Lệnh, khôi phục
# ----------------------------------------------------------------------------------------------

def test_start_stop_restart_become_supervisor_commands_while_it_is_alive(env):
    result = env.dash.act("CT-ONE", "stop")
    assert result["ok"] and "supervisor" in result["message"] and env.store.run_card("CT-ONE") == {"command": "stop"} and env.os.killed == []


def test_without_a_supervisor_the_buttons_act_directly(tmp_path):
    env = Env(tmp_path, supervisor=False, procs=_ct_chain())
    assert env.dash.act("CT-ONE", "stop")["ok"] and len(env.os.killed) == 2 and env.store.run_card("CT-ONE") == {}


def test_rollback_restores_the_previous_block_and_a_card_without_history_is_refused(env):
    with pytest.raises(ValueError, match="no previous version"):
        env.dash.rollback("CT-ONE")
    env.dash.apply(_edit(env, tag="V2"))
    result = env.dash.rollback("CT-ONE")
    assert result["ok"] and "version 1" in result["message"] and env.store.block("CT-ONE")["tag"] == "ONE" and env.store.card("CT-ONE")["version"] == "3"
    assert result["action"] == "supervisor" and "supervisor will restart" in result["message"] and env.os.killed == [] and env.os.spawned == []  # supervisor sống: dashboard không đụng tiến trình
    with pytest.raises(KeyError):
        env.dash.rollback("NOBODY")


def test_without_a_live_supervisor_a_rollback_restarts_the_account_itself_like_an_edit_does(tmp_path):
    env = Env(tmp_path, supervisor=False, procs=_ct_chain())
    env.dash.apply(_edit(env, tag="V2"))
    assert len(env.os.killed) == 2 and env.os.spawned == [("ctrader", "CT-ONE")]  # apply đã chạy lại acc
    result = env.dash.rollback("CT-ONE")
    assert result["ok"] and result["action"] == "restart" and "supervisor is NOT running" in result["message"] and env.store.block("CT-ONE")["tag"] == "ONE"
    assert len(env.os.killed) == 4 and env.os.spawned == [("ctrader", "CT-ONE")] * 2  # bản cũ được nạp lại ngay, không chờ ai
    env.os.procs = []  # acc đang dừng: rollback chạy nó (như apply)
    assert env.dash.rollback("CT-ONE")["action"] == "start" and len(env.os.spawned) == 3


# ----------------------------------------------------------------------------------------------
# HTTP
# ----------------------------------------------------------------------------------------------

@pytest.fixture
def call(env):
    httpd = dash_mod.make_server(env.dash, "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def do(method, path, body=None, token=None):
        conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=10)
        headers = {"Host": f"127.0.0.1:{httpd.server_port}", "Content-Type": "application/json"}
        if token:
            headers["X-OE-Token"] = token
        conn.request(method, path, json.dumps(body) if body is not None else None, headers)
        response = conn.getresponse()
        return response.status, response.read()

    yield do
    httpd.shutdown()
    httpd.server_close()


def test_the_http_layer_exposes_rollback_behind_the_token(env, call):
    assert call("POST", "/api/rollback", {"account": "CT-ONE"})[0] == 403
    env.dash.apply(_edit(env, tag="V2"))
    status, payload = call("POST", "/api/rollback", {"account": "CT-ONE"}, env.dash.token)
    assert status == 200 and json.loads(payload)["ok"] is True
    assert call("POST", "/api/rollback", {"account": "CT-ONE"}, env.dash.token)[0] == 200 and call("POST", "/api/rollback", {"account": "NOBODY"}, env.dash.token)[0] == 404


def test_the_edit_endpoints_hand_out_the_form_without_secrets_and_need_the_token_to_apply(env, call):
    status, payload = call("GET", "/api/form?account=MT-ONE")
    form = json.loads(payload)
    assert status == 200 and form["password"] == "" and "OLD-PW" not in payload.decode("utf-8")
    assert json.loads(call("GET", "/api/template?branch=ctrader")[1])["name"] == ""
    assert call("GET", "/api/form?account=NOBODY")[0] == 404 and call("GET", "/api/template?branch=x")[0] == 400
    body = {"form": json.loads(call("GET", "/api/form?account=CT-ONE")[1]), "dry_run": True}
    assert call("POST", "/api/apply", body)[0] == 403
    status, payload = call("POST", "/api/apply", body, env.dash.token)
    assert status == 200 and json.loads(payload)["ok"] is True and env.os.killed == []
    assert call("POST", "/api/oauth", {"code": "x", "token_file": "./state/t.json"})[0] == 403
    assert call("POST", "/api/oauth", {"code": "short", "token_file": "./state/t.json"}, env.dash.token)[0] == 400  # mã sai dạng bị từ chối trước khi gọi cTrader
