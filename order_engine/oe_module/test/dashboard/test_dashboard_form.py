"""Test logic form của dashboard (phần "Form <-> khối acc" trong src/dashboard/dashboard.py): khối acc -> form, form -> khối KHÔNG bí mật, so sánh trước/sau, kiểm từng trường của form.
Hoàn toàn thuần: không file, không Redis, không tiến trình.
"""

import json
import os
import sys

import oe_paths

sys.path.insert(0, os.path.join(oe_paths.SRC, "dashboard"))
import dashboard as dm  # noqa: E402

BLOCK = {"account_id": 111, "tag": "ONE", "platform": {"environment": "demo", "token_file": "./state/a.json"}, "state_backend": "redis",
         "risk": {"total_percent": 10.0, "risk_basis": "balance"}, "protection": {"ksl": 2.618, "legs_ktp": [2.618, 3.33]},
         "channels": [{"strategy": "combo", "symbol": "US30", "timeframe": "M30", "broker_symbol": "US30", "source": "raw"}]}
STRATEGIES = ["combo", "ma_cross"]
OTHERS = [{"name": "CT-ONE", "account_id": 111, "branch": "ctrader"}, {"name": "MT-ONE", "account_id": 222, "branch": "metatrader"}]


def _mt5_form(**extra):
    form = {"branch": "metatrader", "name": "MT1", "account_id": 222, "tag": "MT", "state_backend": "redis", "total_percent": 5, "risk_basis": "balance", "ksl": 2.618,
            "legs_ktp": [2.618, 3.33], "password": "TOP-SECRET", "host": ["1.2.3.4:443"], "server_timezone": "Europe/Athens",
            "channels": [{"strategy": "combo", "symbol": "US30", "timeframe": "M30", "broker_symbol": "#US30"}]}
    form.update(extra)
    return form


def _new_ct_form(**extra):
    form = {"branch": "ctrader", "name": "CT-NEW", "account_id": 333, "tag": "NEW", "state_backend": "redis", "total_percent": 10.0, "risk_basis": "balance", "ksl": 2.618,
            "legs_ktp": [2.618, 3.33, 4.236], "environment": "live", "token_file": "./state/tokens_ct_new.json",
            "channels": [{"strategy": "combo", "symbol": "US30", "timeframe": "M30", "broker_symbol": "US30.cash", "source": "raw"},
                         {"strategy": "ma_cross", "symbol": "BTCUSD", "timeframe": "M45", "broker_symbol": "BTCUSD", "source": "raw"}]}
    form.update(extra)
    return form


# ----------------------------------------------------------------------------------------------
# Khối <-> form
# ----------------------------------------------------------------------------------------------

def test_the_redis_block_never_contains_a_secret_and_keeps_unknown_keys():
    old = {"discord_thread_id": "9", "platform": {"server_timezone": "Old/Zone", "extra": 1}, "de_redis": {"host": "h", "password": "LEAK"}}
    block = dm.block_from_form("metatrader", _mt5_form(), old)
    assert "TOP-SECRET" not in json.dumps(block) and "LEAK" not in json.dumps(block) and block["de_redis"] == {"host": "h"}
    assert block["platform"] == {"host": ["1.2.3.4:443"], "server_timezone": "Europe/Athens", "extra": 1} and block["discord_thread_id"] == "9"
    assert block["risk"] == {"total_percent": 5.0, "risk_basis": "balance"} and block["channels"][0]["source"] == "raw" and block["account_id"] == 222
    ct = dm.block_from_form("ctrader", {"branch": "ctrader", "name": "C", "account_id": 1, "tag": "", "state_backend": "redis", "total_percent": 10, "risk_basis": "balance", "ksl": 2.618,
                                        "legs_ktp": [2.618], "environment": "live", "token_file": "./state/t.json", "channels": BLOCK["channels"]})
    assert ct["platform"] == {"environment": "live", "token_file": "./state/t.json"}


def test_form_from_dict_is_the_inverse_and_hides_the_password():
    form = dm.form_from_dict("ctrader", "ACC1", BLOCK)
    assert form["environment"] == "demo" and form["token_file"] == "./state/a.json" and form["channels"][0]["source"] == "raw" and form["total_percent"] == 10.0
    mt_block = dm.block_from_form("metatrader", _mt5_form())
    mt = dm.form_from_dict("metatrader", "MT1", mt_block)
    assert mt["password"] == "" and mt["host"] == ["1.2.3.4:443"] and mt["server_timezone"] == "Europe/Athens"
    assert dm.block_from_form("ctrader", form, BLOCK) == BLOCK  # form nguyên trạng không đổi khối
    assert dm.block_from_form("metatrader", mt, mt_block) == mt_block
    assert "OLDPASS" not in repr(dm.form_from_dict("metatrader", "MT-ONE", dict(mt_block, platform={"password": "OLDPASS", "host": ["1.2.3.4:443"], "server_timezone": "UTC"})))
    cleared = dm.block_from_form("ctrader", dict(form, environment=""), BLOCK)
    assert "environment" not in cleared["platform"] and cleared["platform"]["token_file"] == "./state/a.json"  # bỏ trống = dùng mặc định của mục platform chung


def test_changed_sections_and_the_json_diff():
    new = dict(BLOCK, tag="TWO", channels=BLOCK["channels"] + [{"strategy": "combo", "symbol": "US500", "timeframe": "M30", "broker_symbol": "US500", "source": "raw"}])
    assert dm.changed_sections(BLOCK, new) == ["tag", "channels"] and dm.changed_sections(BLOCK, dict(BLOCK)) == [] and dm.changed_sections(None, BLOCK) == list(dm.SECTIONS)
    diff = dm.block_json_diff(BLOCK, new)
    assert '- "tag": "ONE"' in diff and '+ "tag": "TWO"' in diff and "US500" in diff


def test_the_template_copies_risk_and_channels_from_the_base_account_or_uses_the_standard_values():
    form = dm.template_form("ctrader", dm.form_from_dict("ctrader", "ACC1", BLOCK))
    assert form["name"] == "" and form["account_id"] is None and form["total_percent"] == 10.0 and len(form["channels"]) == 1 and form["token_file"] == ""
    assert dm.template_form("metatrader", dm.form_from_dict("metatrader", "M", dm.block_from_form("metatrader", _mt5_form())))["server_timezone"] == "Europe/Athens"
    empty = dm.template_form("metatrader")
    assert empty["host"] == [] and empty["channels"] == [] and empty["ksl"] == 2.618 and empty["legs_ktp"] == [2.618, 3.33, 4.236]


# ----------------------------------------------------------------------------------------------
# Kiểm tra form
# ----------------------------------------------------------------------------------------------

def test_a_good_new_ctrader_form_has_no_errors():
    assert dm.form_errors(_new_ct_form(), "ctrader", "new", OTHERS, STRATEGIES) == []


def test_form_errors_name_every_problem_in_plain_words():
    bad = _new_ct_form(name="CT ONE;", account_id="abc", total_percent=0, ksl=-1, legs_ktp=[],
                       channels=[{"strategy": "nope", "symbol": "US 30", "timeframe": "30M", "broker_symbol": ""},
                                 {"strategy": "combo", "symbol": "US30", "timeframe": "M30", "broker_symbol": "a"}, {"strategy": "combo", "symbol": "us30", "timeframe": "m30", "broker_symbol": "a"}])
    text = "\n".join(dm.form_errors(bad, "ctrader", "new", OTHERS, STRATEGIES))
    for fragment in ("Account name", "account_id must be a positive integer", "T (total_percent)", "kSL", "legs_ktp", "strategy 'nope'", "invalid symbol",
                     "timeframe", "missing broker_symbol", "duplicate channel"):
        assert fragment in text, fragment


def test_duplicate_names_and_account_ids_are_refused():
    assert any("already used by another account" in e for e in dm.form_errors(_new_ct_form(name="MT-ONE"), "ctrader", "new", OTHERS, STRATEGIES))
    assert any("already used by another account" in e for e in dm.form_errors(_new_ct_form(name="CT-ONE"), "ctrader", "new", OTHERS, STRATEGIES))
    assert any("two OEs would trade" in e for e in dm.form_errors(_new_ct_form(account_id=111), "ctrader", "new", OTHERS, STRATEGIES))
    assert not any("two OEs" in e for e in dm.form_errors(_new_ct_form(account_id=111), "metatrader", "new", OTHERS[:1], STRATEGIES))  # cùng số ở nhánh khác không phải cùng tài khoản


def test_mt5_form_needs_hosts_timezone_and_a_password_when_new():
    form = {"branch": "metatrader", "name": "MT-NEW", "account_id": 444, "tag": "", "state_backend": "redis", "total_percent": 10, "risk_basis": "balance", "ksl": 2.6, "legs_ktp": [2.6],
            "password": "", "host": [], "server_timezone": " ", "channels": [{"strategy": "combo", "symbol": "US30", "timeframe": "M30", "broker_symbol": "x"}]}
    text = "\n".join(dm.form_errors(form, "metatrader", "new", OTHERS, STRATEGIES))
    assert "host:port" in text and "needs a password" in text and "server_timezone" in text
    assert "needs a password" not in "\n".join(dm.form_errors(dict(form, host=["1.2.3.4:443"], server_timezone="UTC"), "metatrader", "edit", OTHERS, STRATEGIES))


def test_per_channel_risk_must_be_all_or_nothing():
    form = _new_ct_form()
    form["channels"][0]["risk_percent"] = 0.5
    assert any("Per-channel risk_percent" in e for e in dm.form_errors(form, "ctrader", "edit", OTHERS, STRATEGIES))
