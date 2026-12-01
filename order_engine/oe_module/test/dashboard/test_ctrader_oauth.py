"""Test đổi mã OAuth cTrader (src/dashboard/ctrader_oauth.py): ghi đúng dạng file token, không ghi đè, không lộ token, lỗi nói rõ, kiểm tên file token. Offline: endpoint token và máy chủ cTrader đều là bản giả."""

import json
import os
import sys

import pytest

import oe_paths

sys.path.insert(0, os.path.join(oe_paths.SRC, "dashboard"))
import ctrader_oauth as oauth  # noqa: E402

CODE = "5ceefb684dc458ba6bf98b7ea20dbbba9a2a865af3647fb6aa480c0edfb6d53eb113f9f99a697d13a71535"
PLATFORM = {"client_id": "CID-123", "client_secret": "CSECRET-456", "oauth_token_url": "https://example.test/apps/token"}  # mục platform do dashboard đọc từ YAML rồi đưa vào


@pytest.fixture
def root(tmp_path):
    return str(tmp_path)


def _good_post(calls):
    def post(url):
        calls.append(url)
        return {"accessToken": "ACCESS-AAA", "refreshToken": "REFRESH-BBB", "expiresIn": 2628000, "errorCode": None}
    return post


def test_a_code_is_exchanged_into_a_token_file_in_the_format_the_engine_reads(root):
    calls = []
    info = oauth.exchange_code(root, CODE, "./state/tokens_new.json", platform=PLATFORM, post=_good_post(calls), clock=lambda: 1000.0)
    assert info == {"token_file": "./state/tokens_new.json", "expires_in_days": 30.4}
    tokens = json.load(open(os.path.join(root, "run", "ctrader", "state", "tokens_new.json"), encoding="utf-8"))
    assert tokens == {"access_token": "ACCESS-AAA", "refresh_token": "REFRESH-BBB", "expires_at": 1000.0 + 2628000}
    assert len(calls) == 1 and calls[0].startswith("https://example.test/apps/token?") and "grant_type=authorization_code" in calls[0] and "code=" + CODE in calls[0]
    assert "client_id=CID-123" in calls[0] and "redirect_uri=http%3A%2F%2Flocalhost%3A8080%2Fcallback" in calls[0]


def test_the_whole_callback_address_can_be_pasted(root):
    calls = []
    oauth.exchange_code(root, "http://localhost:8080/callback?code=" + CODE, "./state/t.json", platform=PLATFORM, post=_good_post(calls))
    assert "code=" + CODE in calls[0]


def test_an_existing_token_file_is_never_overwritten(root):
    oauth.exchange_code(root, CODE, "./state/t.json", platform=PLATFORM, post=_good_post([]))
    calls = []
    with pytest.raises(ValueError, match="not overwritten"):
        oauth.exchange_code(root, CODE, "./state/t.json", platform=PLATFORM, post=_good_post(calls))
    assert calls == []  # chưa gọi endpoint thì mã chưa bị tiêu


def test_bad_input_is_refused_before_any_network_call(root):
    calls = []
    for code, token_file in (("short", "./state/t.json"), (CODE, "../evil.json"), (CODE, "./state/sub/dir.json"), (CODE, "tokens.json"), ("", "./state/t.json")):
        with pytest.raises(ValueError):
            oauth.exchange_code(root, code, token_file, platform=PLATFORM, post=_good_post(calls))
    assert calls == []


def test_a_refused_code_writes_nothing_and_never_echoes_secrets(root):
    def refuse(url):
        return {"errorCode": "ACCESS_DENIED", "description": "Code expired"}

    with pytest.raises(RuntimeError) as error:
        oauth.exchange_code(root, CODE, "./state/t.json", platform=PLATFORM, post=refuse)
    assert "ACCESS_DENIED" in str(error.value) and "CSECRET" not in str(error.value) and CODE not in str(error.value)
    assert not os.path.exists(os.path.join(root, "run", "ctrader", "state", "t.json"))


def test_exchange_and_list_returns_the_accounts_but_never_a_token(root):
    seen = {}

    def probe(client_id, client_secret, access_token):
        seen.update(client_id=client_id, client_secret=client_secret, access_token=access_token)
        return [{"ctid": 49640910, "login": 17253952, "live": True, "broker": "FTMO Platform"}]

    info = oauth.exchange_and_list(root, CODE, "./state/t.json", platform=PLATFORM, post=_good_post([]), probe=probe)
    assert info["accounts"][0]["ctid"] == 49640910 and seen == {"client_id": "CID-123", "client_secret": "CSECRET-456", "access_token": "ACCESS-AAA"}
    assert "ACCESS-AAA" not in json.dumps(info) and "REFRESH-BBB" not in json.dumps(info)


def test_if_listing_fails_the_token_stays_and_a_warning_explains(root):
    def broken(client_id, client_secret, access_token):
        raise RuntimeError("could not query cTrader: timeout")

    info = oauth.exchange_and_list(root, CODE, "./state/t.json", platform=PLATFORM, post=_good_post([]), probe=broken)
    assert info["accounts"] == [] and "Token saved" in info["warning"]
    assert os.path.exists(os.path.join(root, "run", "ctrader", "state", "t.json"))
    with pytest.raises(ValueError, match="does not exist yet"):
        oauth.list_accounts(root, "./state/missing.json", platform=PLATFORM, probe=broken)


def test_a_token_file_name_is_checked_before_anything_is_written(root):
    assert oauth.token_file_error(root, "./state/tokens_ok.json") is None
    for bad in ("../x.json", "tokens.json", "./state/sub/dir.json", "", None):
        assert "must look like ./state/<name>.json" in oauth.token_file_error(root, bad)
    assert "does not exist yet" in oauth.token_file_error(root, "./state/tokens_new.json", must_exist=True)
    oauth.exchange_code(root, CODE, "./state/tokens_new.json", platform=PLATFORM, post=_good_post([]))
    assert oauth.token_file_error(root, "./state/tokens_new.json", must_exist=True) is None
