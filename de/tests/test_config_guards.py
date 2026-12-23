"""Test configuration.py phần CONFIG: đọc và kiểm tài liệu config theo CỤM (``parse_plan``), tách phần nạp lên Redis, nạp và đọc config có phiên bản, dựng việc của từng tiến trình — hermetic, Redis giả.

Nguyên tắc: không có giá trị ngầm; thiếu trường thì KeyError nêu đúng ``CỤM.trường``; config sai thì không được nạp lên Redis. Chiến lược và yếu tố trend chỉ được đăng ký bằng config (không tên nào viết cứng trong mã).
Fixture dựng config lồng kiểu cũ rồi đổi sang cụm (``engine_support.to_clusters``); test về LỖI sửa thẳng tài liệu cụm.
"""

from __future__ import annotations

import copy
import json
from datetime import timedelta
from pathlib import Path

import pandas as pd
import pytest
import yaml
from engine_support import (
    SERVERS,
    STORE,
    FakeConfigRedis,
    local_config,
    parse_legacy,
    plan,
    shared_config,
    to_clusters,
    with_break20,
    with_combo,
)

from de.src import configuration
from de.src.data_engine import Pair
from de.src.de_module import combo_strategy, mac_strategy
from de.src.de_module import trend as trend_module

MA_US = "MACROSS_US30_M10"  # id của cụm TRIGGER / DEPLOY của MA Cross trên US30
MACD_US = "MACD_US30_M30"  # id của cụm MODULE macd trên US30
SMA_US = "SMA20_US30_M30"


def clusters(**changes: object) -> dict:
    """Tài liệu cụm của config mẫu (hai symbol US30 và BTCUSD, MA Cross, hai yếu tố macd và sma20)."""
    return to_clusters(shared_config(**changes))


def parse(doc: dict):
    return configuration.parse_plan(doc, SERVERS)


def _set(doc: dict, path: tuple[str, ...], value: object) -> dict:
    node = doc
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return doc


# =============================================================================
# 1. parse_plan: đọc đúng.
# =============================================================================


def test_parse_plan_doc_dung_gia_tri_moi_cap_symbol_khung_co_cum_va_tham_so_rieng() -> None:
    result = plan()
    assert result.log_level == "INFO" and (result.snapshot_bars, result.process_on_startup) == (500, True)
    ma_cross = result.strategies["ma_cross"]
    assert ma_cross.detect is mac_strategy.detect and [profile.symbols for profile in ma_cross.profiles] == [("US30",), ("BTCUSD",)]  # mỗi (symbol, khung) một lần triển khai
    profile = ma_cross.profile_for("US30", "M10")
    assert profile.name == "macross_us30_m10" and profile.trigger == "M10" and profile.order_type == "MARKET"
    assert profile.params == {"fast_ma": 13, "slow_ma": 34, "macd_fast": 5, "macd_slow": 25, "macd_signal": 5} and profile.warmup_bars == 150
    assert (profile.atr_period, profile.max_shift_bars, profile.validity_seconds) == (5, 3, 600) and profile.trends == (("macd", "M30"), ("sma20", "M30"))
    assert set(result.strategies) == {"ma_cross"} and result.trend_names() == ("macd", "sma20") and len(result.modules) == 4  # 2 yếu tố x 2 symbol
    macd = result.trend("macd", "US30", "M30")
    assert macd.function is trend_module.bias_macd and macd.params == {"fast": 5, "slow": 25, "signal": 5} and macd.warmup_bars == 150
    sma = result.trend("sma20", "BTCUSD", "M30")
    assert sma.function is trend_module.bias_sma and sma.params == {"period": 20}
    assert result.output["strategy_prefix"] == "L_DE" and result.output["trend_prefix"] == "L_MODULE_TREND" and result.output["signal_prefix"] == "L_CHANNEL" and result.output["host"] == "127.0.0.1" and result.output["db"] == 0
    assert result.price_decimals == {} and result.timeouts == {"socket_timeout": 5.0, "connect_timeout": 5.0, "healthcheck_interval": 30} and result.reconnect_delay == 3.0


def test_tham_so_cua_mot_cap_doi_rieng_cap_do_khong_keo_cap_khac() -> None:
    doc = clusters()
    doc["triggers"]["MACROSS_BTCUSD_M10"]["fast_ma"] = 21
    doc["modules"]["MACD_BTCUSD_M30"]["fast"] = 8
    result = parse(doc)
    strategy = result.strategies["ma_cross"]
    assert strategy.profile_for("BTCUSD", "M10").params["fast_ma"] == 21 and strategy.profile_for("US30", "M10").params["fast_ma"] == 13
    assert result.trend("macd", "BTCUSD", "M30").params["fast"] == 8 and result.trend("macd", "US30", "M30").params["fast"] == 5


def test_parse_plan_symbols_la_danh_sach_rieng_thi_chi_co_symbol_do() -> None:
    config = shared_config()
    config["strategies"]["ma_cross"]["symbols"] = ["btcusd"]
    result = parse_legacy(config, SERVERS)
    assert [profile.symbols for profile in result.strategies["ma_cross"].profiles] == [("BTCUSD",)] and {symbol for _, symbol, _ in result.modules} == {"BTCUSD"}


def test_dang_ky_them_combo_chi_bang_config() -> None:
    result = parse_legacy(with_combo(shared_config()), SERVERS)
    combo, combo_profile = result.strategies["combo"], result.strategies["combo"].profile_for("US30", "M30")
    assert combo.detect is combo_strategy.detect and combo_profile.trigger == "M30" and combo_profile.order_type == "STOP" and combo_profile.validity_seconds == 5400
    assert combo_profile.params == {"ma_period": 20, "macd_fast": 5, "macd_slow": 25, "macd_signal": 5} and combo_profile.trends == (("macd", "H1"),)
    assert result.trend_names() == ("macd", "sma20")  # Combo dùng lại yếu tố macd ở khung H1, không có yếu tố riêng
    ma_profile = result.strategies["ma_cross"].profile_for("US30", "M10")
    assert ma_profile.trends == (("macd", "M30"), ("sma20", "M30"))
    assert combo_profile.max_shift_bars == 0 and ma_profile.max_shift_bars == 3  # chỉ MA Cross được dời tín hiệu, Combo không dời


def test_dang_ky_them_yeu_to_break20_chi_bang_config() -> None:
    result = parse_legacy(with_break20(with_combo(shared_config())), SERVERS)
    assert result.strategies["combo"].profile_for("US30", "M30").trends == (("break20", "M45"),)
    factor = result.trend("break20", "US30", "M45")
    assert factor.function is trend_module.bias_break and factor.params == {"lookback": 20}


def test_cum_deploy_enabled_false_thi_khong_chay_va_yeu_to_chi_no_dung_khong_vao_plan() -> None:
    doc = clusters()
    doc["deploys"]["MACROSS_BTCUSD_M10"]["enabled"] = False
    result = parse(doc)
    assert [profile.symbols for profile in result.strategies["ma_cross"].profiles] == [("US30",)]
    assert {symbol for _, symbol, _ in result.modules} == {"US30"}  # các cụm MODULE của BTCUSD vẫn hợp lệ nhưng không chạy
    for cluster_id in doc["deploys"]:
        doc["deploys"][cluster_id]["enabled"] = False
    assert parse(doc).strategies == {} and parse(doc).modules == {}


# =============================================================================
# 1b. B1: cụm cho CÙNG nghĩa với config lồng cũ (bản vàng lấy từ mã de-main @ 3c4ac74 trước khi đổi mô hình).
# =============================================================================


def _summary(result) -> dict:
    triggers, modules = {}, {}
    for name, strategy in result.strategies.items():
        for profile in strategy.profiles:
            for symbol in profile.symbols:
                triggers[f"{name}|{symbol}|{profile.trigger}"] = {
                    "function": strategy.detect.__module__.rsplit(".", 1)[-1], "params": profile.params, "warmup_bars": profile.warmup_bars,
                    "atr_period": profile.atr_period, "atr_warmup_bars": profile.atr_warmup_bars, "max_shift_bars": profile.max_shift_bars,
                    "validity_seconds": profile.validity_seconds, "trend_wait_seconds": profile.trend_wait_seconds, "order_type": profile.order_type,
                    "trends": [list(ref) for ref in profile.trends],
                }
    for (name, symbol, frame), factor in result.modules.items():
        modules[f"{name}|{symbol}|{frame}"] = {"function": factor.function.__name__, "params": factor.params, "warmup_bars": factor.warmup_bars}
    hours = result.trading_hours
    return {
        "log_level": result.log_level, "reconnect_delay": result.reconnect_delay, "timeouts": result.timeouts, "snapshot_bars": result.snapshot_bars,
        "process_on_startup": result.process_on_startup, "warmup_rules": result.warmup.rules,
        "source": {**result.source.endpoint, "db": result.source.db, "key_prefix": result.source.key_prefix, "symbols": list(result.source.symbols)},
        "output": {key: (list(value) if isinstance(value, tuple) else value) for key, value in result.output.items()}, "price_decimals": result.price_decimals,
        "trading_hours": {"source": hours.source, "open_margin": hours.rule.open_margin.total_seconds(), "close_margin": hours.rule.close_margin.total_seconds(), "max_age": hours.rule.max_age.total_seconds(), "enforce": hours.rule.enforce},
        "triggers": triggers, "modules": modules,
    }


def _golden_configs() -> dict[str, dict]:
    profiles = shared_config()
    profiles["strategies"]["ma_cross"]["profiles"] = {"m10": {"trigger": "M10", "symbols": ["US30"]}, "m20": {"trigger": "M20", "symbols": ["BTCUSD"], "validity_seconds": 1200}}
    profiles["live"]["price_decimals"] = {"US30": 1}
    return {"base": shared_config(), "combo": with_combo(shared_config()), "break20": with_break20(with_combo(shared_config())), "profiles": profiles}


@pytest.mark.parametrize("name", ["base", "combo", "break20", "profiles"])
def test_B1_cum_cho_cung_nghia_voi_plan_cu_tren_bon_cau_hinh(name: str) -> None:
    golden = json.loads((Path(__file__).parent / "data" / "golden_plan_legacy.json").read_text(encoding="utf-8"))[name]
    for trigger in golden["triggers"].values():
        trigger.pop("profile")  # tên profile cũ không còn: mỗi cặp (symbol, khung) là một lần triển khai tên theo id cụm
    got = json.loads(json.dumps(_summary(parse_legacy(_golden_configs()[name], SERVERS)), sort_keys=True))
    assert got == golden


# =============================================================================
# 2. Từ chối config sai, nêu đúng CỤM và TRƯỜNG.
# =============================================================================

_REQUIRED = {
    "GLOBAL:CANDLES": (("global", "candles"), ("server", "db", "key_prefix", "symbols", "timeframes", "snapshot_bars", "process_on_startup")),
    "GLOBAL:OUTPUT": (("global", "output"), ("server", "db", "key_trend", "key_raw", "key_final", "side_BUY", "side_SELL", "order_types", "default_price_decimals", "retention_seconds", "retention_max_entries")),
    "GLOBAL:LIVE": (("global", "live"), ("log_level",)),
    "GLOBAL:TRADING_HOURS": (("global", "trading_hours"), ("server", "db", "key_prefix", "open_margin_seconds", "close_margin_seconds", "max_age_seconds", "enforce")),
    "GLOBAL:WARMUP": (("global", "warmup"), ("sma_factor", "sma_extra", "last_break_factor", "alternating_extra")),
    f"TRIGGER:{MA_US}": (("triggers", MA_US), ("type", "file", "rev", "fast_ma", "slow_ma", "macd_fast", "macd_slow", "macd_signal")),
    f"MODULE:{MACD_US}": (("modules", MACD_US), ("name", "type", "rev", "fast", "slow", "signal")),
    f"DEPLOY:{MA_US}": (("deploys", MA_US), ("enabled", "trigger", "trends", "order_type", "atr_period", "max_shift_bars", "trend_wait_seconds")),
}


@pytest.mark.parametrize(
    ("label", "field"),
    [(label, field) for label, (_, fields) in _REQUIRED.items() for field in fields],
)
def test_thieu_truong_nao_thi_loi_neu_dung_cum_va_truong(label: str, field: str) -> None:
    doc = clusters()
    path, _ = _REQUIRED[label]
    node = doc
    for key in path:
        node = node[key]
    del node[field]
    # thiếu một tham số của hàm (fast_ma...) là lỗi của chữ ký hàm, nêu đúng cụm; các trường khác là KeyError nêu CỤM.trường
    with pytest.raises((KeyError, ValueError), match=rf"{label.replace('.', r'.')}.*{field}|{field}.*{label}|{label}\.{field}|'{label}'"):
        parse(doc)


@pytest.mark.parametrize("section", ["global", "triggers", "modules", "deploys"])
def test_thieu_phan_cap_dau_thi_keyerror(section: str) -> None:
    doc = clusters()
    del doc[section]
    with pytest.raises(KeyError, match=f"thiếu '{section}'"):
        parse(doc)


@pytest.mark.parametrize("cluster", ["candles", "output", "warmup", "live", "trading_hours"])
def test_thieu_cum_global_thi_keyerror(cluster: str) -> None:
    doc = clusters()
    del doc["global"][cluster]
    with pytest.raises(KeyError, match=f"thiếu 'global.{cluster}'"):
        parse(doc)


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        # GLOBAL:CANDLES
        (("global", "candles", "snapshot_bars"), 0, r"GLOBAL:CANDLES\.snapshot_bars.*integer >= 1"),
        (("global", "candles", "process_on_startup"), "yes", r"GLOBAL:CANDLES\.process_on_startup.*true or false"),
        (("global", "candles", "timeframes"), ["M10", "Q9"], "Unsupported timeframe"),
        (("global", "candles", "server"), "khong-co", r"GLOBAL:CANDLES\.server.*not declared"),
        (("global", "candles", "extra"), 1, r"GLOBAL:CANDLES' has unknown fields: extra"),
        (("global", "candles", "snapshot_bars"), 5000, "exceeds the candles a source keeps"),
        # GLOBAL:LIVE
        (("global", "live", "log_level"), "LOUD", "not a logging level"),
        (("global", "live", "price_decimals_DOGE"), 2, r"GLOBAL:LIVE\.price_decimals_DOGE.*not an operating symbol"),
        (("global", "live", "price_decimals_BTCUSD"), 9, r"GLOBAL:LIVE\.price_decimals_BTCUSD.*between 0 and 8"),
        (("global", "live", "colour"), "red", r"GLOBAL:LIVE' has unknown fields: colour"),
        # GLOBAL:WARMUP
        (("global", "warmup", "sma_factor"), -1, r"GLOBAL:WARMUP\.sma_factor.*integer >= 0"),
        (("global", "warmup", "sma_factor"), 1.5, r"GLOBAL:WARMUP\.sma_factor.*integer >= 0"),
        (("global", "warmup", "sma_factor"), True, r"GLOBAL:WARMUP\.sma_factor.*integer >= 0"),
        (("global", "warmup", "rsi_factor"), 10, r"GLOBAL:WARMUP' has unknown fields: rsi_factor"),
        (("global", "warmup", "sma_window"), 900, r"GLOBAL:WARMUP' has unknown fields: sma_window"),  # dạng window đã bỏ (26/11)
        (("global", "warmup"), 5, r"cluster 'GLOBAL:WARMUP' must be a mapping"),
        # GLOBAL:OUTPUT
        (("global", "output", "retention_seconds"), 604801, "7-day maximum"),
        (("global", "output", "key_trend"), " ", r"key_trend.*letters, digits"),
        (("global", "output", "key_trend"), "L__X", r"key_trend.*letters, digits"),
        (("global", "output", "key_final"), "L_DE", "must differ"),  # trùng tên thì hai loại key lẫn vào nhau
        (("global", "output", "key_final"), "L_DE_X", "neither may be the other followed"),  # mẫu của L_DE_* khớp luôn key của L_DE_X_*
        (("global", "output", "key_raw"), "L_MODULE", "neither may be the other followed"),
        (("global", "output", "side_BUY"), 0, r"GLOBAL:OUTPUT\.side_BUY.*positive integer"),
        (("global", "output", "side_BUY"), -1, r"side_BUY.*positive integer"),
        (("global", "output", "side_BUY"), "1", r"side_BUY.*positive integer"),
        (("global", "output", "side_BUY"), True, r"side_BUY.*positive integer"),
        (("global", "output", "side_SELL"), 1, "must be different numbers"),
        (("global", "output", "side_FLAT"), 3, r"GLOBAL:OUTPUT' has unknown fields: side_FLAT"),
        (("global", "output", "order_types"), ["LIMIT"], "may list each of MARKET, STOP once"),  # chỉ chọn trong những loại mà mã làm được
        (("global", "output", "order_types"), ["MARKET", "MARKET"], "may list each of MARKET, STOP once"),
        (("global", "output", "order_types"), [], r"GLOBAL:OUTPUT\.order_types.*list of order types"),
        (("global", "output", "default_price_decimals"), 9, r"default_price_decimals.*between 0 and 8"),
        (("global", "output", "default_price_decimals"), True, r"default_price_decimals.*between 0 and 8"),
        (("global", "output", "server"), "khong-co", r"GLOBAL:OUTPUT\.server.*not declared"),
        (("global", "output", "strategy_prefix"), "L_X", r"GLOBAL:OUTPUT' has unknown fields: strategy_prefix"),  # tên cũ không được ánh xạ ngầm
        # GLOBAL:TRADING_HOURS
        (("global", "trading_hours", "server"), "khong-co", r"GLOBAL:TRADING_HOURS\.server.*not declared"),
        (("global", "trading_hours", "db"), -1, r"GLOBAL:TRADING_HOURS\.db.*integer >= 0"),
        (("global", "trading_hours", "key_prefix"), " ", r"GLOBAL:TRADING_HOURS\.key_prefix.*must be configured"),
        (("global", "trading_hours", "open_margin_seconds"), -1, r"open_margin_seconds.*integer >= 0"),
        (("global", "trading_hours", "close_margin_seconds"), 1.5, r"close_margin_seconds.*integer >= 0"),
        (("global", "trading_hours", "max_age_seconds"), 0, r"max_age_seconds.*integer >= 1"),
        (("global", "trading_hours", "enforce"), "yes", r"GLOBAL:TRADING_HOURS\.enforce.*true or false"),
        (("global", "trading_hours"), "bat", r"cluster 'GLOBAL:TRADING_HOURS' must be a mapping"),
        # TRIGGER
        (("triggers", MA_US, "fast_ma"), 34, "fast_ma.*smaller than.*slow_ma"),
        (("triggers", MA_US, "macd_fast"), 25, "macd_fast.*smaller than.*macd_slow"),
        (("triggers", MA_US, "slow_ma"), 0, r"slow_ma.*integer >= 1"),
        (("triggers", MA_US, "fast_ma"), True, "integer"),
        (("triggers", MA_US, "extra"), 5, r"TRIGGER:MACROSS_US30_M10' does not match detect\(\).*extra"),
        (("triggers", MA_US, "rev"), 0, rf"TRIGGER:{MA_US}\.rev.*integer >= 1"),
        (("triggers", MA_US, "file"), "khong_co", "no de_module/khong_co.py"),
        (("triggers", MA_US, "file"), "Khong Co!", "file name in de_module"),
        (("triggers", MA_US, "file"), "trend", "has no function detect"),
        (("triggers", MA_US, "type"), "combo", r"TRIGGER:MACROSS_US30_M10\.type' is 'combo', whose id token is COMBO, not MACROSS"),
        (("triggers", MA_US, "type"), "Ma Cross", "lowercase letters, digits and underscores"),
        (("triggers", MA_US), "x", r"cluster 'TRIGGER:MACROSS_US30_M10' must be a mapping"),
        # MODULE
        (("modules", MACD_US, "fast"), 25, "fast.*smaller than.*slow"),
        (("modules", SMA_US, "period"), 0, "period.*integer >= 1"),
        (("modules", MACD_US, "extra"), 1, r"does not match bias_macd\(\).*extra"),
        (("modules", MACD_US, "signal"), 1.5, "signal.*integer >= 1"),
        (("modules", SMA_US, "type"), "khong_co", "no function bias_khong_co"),
        (("modules", MACD_US, "name"), "sma20", r"MODULE:MACD_US30_M30\.name' is 'sma20', whose id token is SMA20, not MACD"),
        (("modules", MACD_US, "name"), "MACD", "lowercase letters, digits and underscores"),
        (("modules", SMA_US), "sma", r"cluster 'MODULE:SMA20_US30_M30' must be a mapping"),
        # DEPLOY
        (("deploys", MA_US, "max_shift_bars"), 500, r"DEPLOY:MACROSS_US30_M10\.max_shift_bars' \(500\) must be smaller than GLOBAL:CANDLES\.snapshot_bars"),
        (("deploys", MA_US, "max_shift_bars"), -1, "max_shift_bars"),
        (("deploys", MA_US, "order_type"), "LIMIT", r"order_type.*MARKET, STOP"),
        (("deploys", MA_US, "enabled"), "yes", r"DEPLOY:MACROSS_US30_M10\.enabled.*true or false"),
        (("deploys", MA_US, "atr_period"), 0, r"atr_period.*integer >= 1"),
        (("deploys", MA_US, "trends"), [], "at least one"),
        (("deploys", MA_US, "trends"), "MODULE:MACD_US30_M30", "list of MODULE:<id> references"),
        (("deploys", MA_US, "trends"), ["MODULE:KHONGCO_US30_M30"], "not a declared MODULE cluster"),
        (("deploys", MA_US, "trends"), ["TRIGGER:MACROSS_US30_M10"], "not a declared MODULE cluster"),
        (("deploys", MA_US, "trends"), ["MODULE:MACD_BTCUSD_M30"], r"references 'MODULE:MACD_BTCUSD_M30' of symbol BTCUSD, but the deploy runs US30"),
        (("deploys", MA_US, "trigger"), "TRIGGER:MACROSS_BTCUSD_M10", r"must be TRIGGER:MACROSS_US30_M10"),
        (("deploys", MA_US, "extra"), 1, r"DEPLOY:MACROSS_US30_M10' has unknown fields: extra"),
        # id của cụm
        (("global", "candles", "symbols"), ["US30"], r"TRIGGER:MACROSS_BTCUSD_M10.*symbol BTCUSD is not fed"),
        (("global", "candles", "timeframes"), ["M20", "M30"], r"time frame M10 is not in GLOBAL:CANDLES\.timeframes"),
    ],
)
def test_config_sai_thi_tu_choi_voi_cum_va_truong_dung_cho(path: tuple[str, ...], value: object, message: str) -> None:
    with pytest.raises((ValueError, TypeError), match=message):
        parse(_set(clusters(), path, value))


def test_id_cum_sai_hinh_dang_thi_tu_choi() -> None:
    for bad in ("macross_us30_m10", "MACROSS_US30", "MACROSS-US30-M10", "MACROSS__M10"):
        doc = clusters()
        doc["triggers"][bad] = doc["triggers"].pop(MA_US)
        with pytest.raises(ValueError, match="must look like"):
            parse(doc)


def test_cum_thua_hoac_thieu_cap_doi_thi_tu_choi() -> None:
    doc = clusters()
    del doc["deploys"]["MACROSS_BTCUSD_M10"]
    with pytest.raises(ValueError, match=r"cluster 'TRIGGER:MACROSS_BTCUSD_M10' has no DEPLOY:MACROSS_BTCUSD_M10"):
        parse(doc)
    doc = clusters()
    del doc["triggers"]["MACROSS_BTCUSD_M10"]
    with pytest.raises(ValueError, match=r"cluster 'DEPLOY:MACROSS_BTCUSD_M10' has no TRIGGER:MACROSS_BTCUSD_M10"):
        parse(doc)
    doc = clusters()
    doc["modules"]["BREAK20_US30_M30"] = {"name": "break20", "type": "break", "rev": 1, "lookback": 20}
    with pytest.raises(ValueError, match="MODULE clusters declared but referenced by no DEPLOY: BREAK20_US30_M30"):
        parse(doc)


def test_phan_cap_dau_la_thi_tu_choi() -> None:
    doc = clusters()
    doc["strategies"] = {}
    with pytest.raises(ValueError, match="unknown top-level sections: strategies"):
        parse(doc)
    doc = clusters()
    doc["global"]["colours"] = {}
    with pytest.raises(ValueError, match="'global' has unknown clusters: colours"):
        parse(doc)
    doc = clusters()
    doc["triggers"] = {}
    with pytest.raises(TypeError, match="'triggers' must map cluster id"):
        parse(doc)


def test_khung_yeu_to_nho_hon_khung_trigger_thi_tu_choi_va_bang_hoac_lon_hon_thi_nhan() -> None:
    config = with_combo(shared_config())
    config["strategies"]["combo"]["trend"] = {"macd": "M20"}  # combo trigger M30, yếu tố ở M20 nhỏ hơn
    with pytest.raises(ValueError, match="macd on M20 is smaller than trigger timeframe M30"):
        parse_legacy(config, SERVERS)
    for frame in ("M30", "M45", "H4"):
        config["strategies"]["combo"]["trend"] = {"macd": frame}
        assert parse_legacy(config, SERVERS).strategies["combo"].profile_for("US30", "M30").trends == (("macd", frame),)


def test_nhieu_chien_luoc_chay_chung_symbol_va_khung_trigger_duoc_vi_key_tin_hieu_cuoi_co_ten_chien_luoc() -> None:
    config = with_combo(shared_config())
    config["strategies"]["combo"]["trigger"] = "M10"  # MA Cross và Combo cùng chạy US30 trên M10: key tín hiệu cuối của hai chiến lược khác nhau (tên chiến lược nằm trong key)
    config["strategies"]["combo"]["trend"] = {"macd": "M45"}
    result = parse_legacy(config, SERVERS)
    assert result.strategies["ma_cross"].profile_for("US30", "M10").trigger == "M10" and result.strategies["combo"].profile_for("US30", "M10").trigger == "M10"


def test_ten_chien_luoc_va_yeu_to_khong_duoc_trung_ten_key_ket_qua() -> None:
    config = shared_config()
    config["trends"]["macross"] = {"type": "sma", "period": 5}  # MACROSS: cùng tên key với chiến lược ma_cross (bỏ gạch dưới, viết hoa)
    config["strategies"]["ma_cross"]["trend"]["macross"] = "M30"
    with pytest.raises(ValueError, match="same result name MACROSS|both a strategy"):
        parse_legacy(config, SERVERS)


def test_tinh_chinh_ky_thuat_cua_redis_dat_trong_code_va_de_duoc_bang_config() -> None:
    doc = clusters()
    doc["global"]["live"]["reconnect_delay_seconds"] = 7
    assert parse(doc).reconnect_delay == 7.0
    doc["global"]["candles"]["source_max_bars"] = 600  # MA Cross cần 500 nến cửa sổ ghi + 150 nến warm-up = 650
    with pytest.raises(ValueError, match="a candle source keeps only 600"):
        parse(doc)


def test_timeframe_duration_la_noi_duy_nhat_doc_ma_khung() -> None:
    assert configuration.timeframe_duration("m10") == pd.Timedelta(minutes=10)
    assert configuration.timeframe_duration("H4") == pd.Timedelta(hours=4) and configuration.timeframe_duration("d1") == pd.Timedelta(days=1)
    for bad in ("", None, "X5", "M0", "Mx", "D"):  # mã khung luôn kèm số
        with pytest.raises(ValueError, match="Unsupported timeframe"):
            configuration.timeframe_duration(bad)


# =============================================================================
# 3. Bootstrap và phần nạp lên Redis.
# =============================================================================


def _file_config(**changes: object) -> dict:
    """Nội dung de_config.yaml: các cụm cộng ``redis`` (servers và store, CHỈ ở file yaml)."""
    return {**clusters(**changes), "redis": {"servers": copy.deepcopy(SERVERS), "store": dict(STORE)}}


def test_bootstrap_doc_servers_va_noi_cat_config_voi_dia_chi_that() -> None:
    local = local_config()
    assert local["servers"] == SERVERS
    assert local["store"] == {"host": "127.0.0.1", "port": 6380, "password": "mat-khau-de", "db": 0, "key_prefix": "L_CONFIG", "keep_versions": 20}


def test_bootstrap_thieu_khoa_hoac_server_la_thi_loi() -> None:
    with pytest.raises(KeyError, match=r"redis\.store\.keep_versions"):
        configuration._bootstrap({"redis": {"servers": SERVERS, "store": {k: v for k, v in STORE.items() if k != "keep_versions"}}})
    with pytest.raises(ValueError, match=r"redis\.store\.server.*not declared"):
        configuration._bootstrap({"redis": {"servers": SERVERS, "store": {**STORE, "server": "khong-co"}}})
    with pytest.raises(ValueError, match="key_prefix.*must be configured"):
        configuration._bootstrap({"redis": {"servers": SERVERS, "store": {**STORE, "key_prefix": " "}}})
    with pytest.raises(KeyError, match=r"redis\.servers"):
        configuration._bootstrap({"redis": {"store": STORE}})
    with pytest.raises(TypeError, match="host, port, password"):
        configuration._bootstrap({"redis": {"servers": {"de": "x"}, "store": STORE}})


def test_phan_nap_len_redis_khong_co_servers_va_store_nen_khong_co_mat_khau() -> None:
    shared = configuration.shared_config(_file_config())
    assert "redis" not in shared and set(shared) == {"global", "triggers", "modules", "deploys"}
    text = json.dumps(shared)
    assert "mat-khau" not in text and "10.11.12.8" not in text  # địa chỉ và mật khẩu Redis chỉ ở file yaml


def _write_yaml(tmp_path, config: dict):
    path = tmp_path / "de_config.yaml"
    path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def test_upload_config_phien_ban_dau_la_1_noi_dung_khong_doi_thi_khong_tao_phien_ban_moi(tmp_path) -> None:
    client, path = FakeConfigRedis(), _write_yaml(tmp_path, _file_config())
    assert configuration.upload_config(path, client=client) == (1, True)
    assert configuration.upload_config(path, client=client) == (1, False)  # khởi động lại mà config không đổi
    stored = json.loads(client.hashes["L_CONFIG:1"]["config"])
    assert stored == configuration.shared_config(_file_config())
    changed = _file_config()
    changed["modules"][SMA_US]["period"] = 25
    assert configuration.upload_config(_write_yaml(tmp_path, changed), client=client) == (2, True)  # chỉnh config: phiên bản mới
    assert client.lists["L_CONFIG"] == ["1", "2"]


def test_config_sai_thi_khong_duoc_nap_len_redis(tmp_path) -> None:
    broken = _file_config()
    broken["triggers"][MA_US]["fast_ma"] = 99
    client = FakeConfigRedis()
    with pytest.raises(ValueError, match="fast_ma"):
        configuration.upload_config(_write_yaml(tmp_path, broken), client=client)
    assert client.lists == {} and client.hashes == {} and client.evals == 0


def test_fetch_plan_doc_phien_ban_moi_nhat_va_chua_co_config_thi_bao_chay_load_config(tmp_path) -> None:
    client, local = FakeConfigRedis(), local_config()
    with pytest.raises(RuntimeError, match="--load-config"):
        configuration.fetch_plan(local, client=client)
    configuration.upload_config(_write_yaml(tmp_path, _file_config()), client=client)
    version, fetched = configuration.fetch_plan(local, client=client)
    assert version == 1 and fetched == plan()
    changed = _file_config()
    changed["deploys"][MA_US]["max_shift_bars"] = 5
    configuration.upload_config(_write_yaml(tmp_path, changed), client=client)
    version, fetched = configuration.fetch_plan(local, client=client)
    assert version == 2 and fetched.strategies["ma_cross"].profile_for("US30", "M10").max_shift_bars == 5  # tiến trình đọc lại là dùng ngay phiên bản mới


# =============================================================================
# 4. Dựng việc của từng tiến trình.
# =============================================================================


def test_build_module_job_chien_luoc_chay_o_khung_trigger_va_do_nguon_nuoi() -> None:
    job = configuration.build_module_job(plan(og8=True), local_config(), "ma_cross")
    assert job.module == "ma_cross" and job.kind == "strategy" and job.function is mac_strategy.detect
    assert job.pairs == (Pair("US30", "M10"), Pair("BTCUSD", "M10"))  # EURUSD, FR40 thuộc nguồn og8
    assert job.source == {
        "host": "127.0.0.1", "port": 6379, "password": "", "db": 0, "key_prefix": "L_CANDLE", "snapshot_bars": 650,  # 500 nến cửa sổ ghi + 150 nến warm-up của MA Cross
        "socket_timeout": 5.0, "connect_timeout": 5.0, "healthcheck_interval": 30,
    }
    assert job.sink["key_prefix"] == "L_DE" and job.sink["retention_max_entries"] == 500 and job.sink["db"] == 0 and job.sink["password"] == "mat-khau-de"
    assert job.retention == {"M10": 600_000 + 3 * 86400}  # 2 x 500 nến x 600 giây + 3 ngày: HASH sống lâu hơn cửa sổ giữ kể cả khi cửa sổ vắt qua cuối tuần
    assert job.warmup_bars == 150 and job.process_on_startup and job.params[Pair("US30", "M10")]["fast_ma"] == 13 and job.store["key_prefix"] == "L_CONFIG"
    assert job.warmups == {Pair("US30", "M10"): 150, Pair("BTCUSD", "M10"): 150} and job.snapshot_bars == 500


def test_build_module_job_yeu_to_chay_o_khung_cua_cac_chien_luoc_tham_chieu_no() -> None:
    job = configuration.build_module_job(plan(), local_config(), "macd")
    assert job.kind == "trend" and job.function is trend_module.bias_macd and job.params == {Pair("US30", "M30"): {"fast": 5, "slow": 25, "signal": 5}, Pair("BTCUSD", "M30"): {"fast": 5, "slow": 25, "signal": 5}}
    assert job.sink["key_prefix"] == "L_MODULE_TREND"
    assert job.pairs == (Pair("US30", "M30"), Pair("BTCUSD", "M30")) and job.source["host"] == "127.0.0.1" and job.retention == {"M30": 1_800_000 + 3 * 86400}
    two_frames = configuration.build_module_job(parse_legacy(with_combo(shared_config()), SERVERS), local_config(), "macd")  # macd còn được combo tham chiếu ở khung H1
    assert two_frames.pairs == (Pair("US30", "M30"), Pair("BTCUSD", "M30"), Pair("US30", "H1"), Pair("BTCUSD", "H1")) and set(two_frames.lengths) == {"M30", "H1"}
    break20 = configuration.build_module_job(parse_legacy(with_break20(with_combo(shared_config())), SERVERS), local_config(), "break20")
    assert break20.pairs == (Pair("US30", "M45"), Pair("BTCUSD", "M45")) and break20.function is trend_module.bias_break and break20.params[Pair("US30", "M45")] == {"lookback": 20}


def test_runner_chay_tham_so_rieng_cua_tung_cap_va_cua_so_theo_warmup_cua_cap_do() -> None:
    from engine_support import FakeSnapshots, make_bars

    doc = clusters()
    doc["triggers"]["MACROSS_BTCUSD_M10"].update(fast_ma=50, slow_ma=300)  # warm-up của cặp này là 300 (SMA chậm trội hơn MACD), cặp US30 là 150
    result = parse(doc)
    job = configuration.build_module_job(result, local_config(), "ma_cross")
    assert job.warmups == {Pair("US30", "M10"): 150, Pair("BTCUSD", "M10"): 300} and job.warmup_bars == 300 and job.source["snapshot_bars"] == 800  # nguồn đọc theo warm-up lớn nhất
    assert job.params[Pair("US30", "M10")]["fast_ma"] == 13 and job.params[Pair("BTCUSD", "M10")]["fast_ma"] == 50
    written: dict = {}

    class Writer:
        def write(self, **kwargs):
            written[kwargs["symbol"]] = kwargs["keep_from"], len(kwargs["rows"])
            return 0

    bars = make_bars(800, freq="10min")
    configuration.process_module(job, FakeSnapshots({Pair("US30", "M10"): bars, Pair("BTCUSD", "M10"): bars}), Writer(), Pair("US30", "M10"))
    configuration.process_module(job, FakeSnapshots({Pair("US30", "M10"): bars, Pair("BTCUSD", "M10"): bars}), Writer(), Pair("BTCUSD", "M10"))
    assert written["US30"][0] == bars["bartime"].iloc[800 - 500].strftime("%Y-%m-%d %H:%M:%S")  # US30: cửa sổ ghi 500 nến, bỏ 150 warm-up trong 650 nến cuối
    assert written["BTCUSD"][0] == bars["bartime"].iloc[800 - 500].strftime("%Y-%m-%d %H:%M:%S")  # BTCUSD: cửa sổ ghi vẫn 500 nến, warm-up 300


def test_build_module_job_tu_choi_viec_khong_hop_le() -> None:
    with pytest.raises(ValueError, match="not a registered strategy or trend"):
        configuration.build_module_job(plan(), local_config(), "combo")


def test_build_decision_job_dang_ky_o_tham_chieu_moi_yeu_to_va_dinh_tuyen_cac_su_kien_ve_o() -> None:
    job = configuration.build_decision_job(plan(), local_config())
    assert [(r.strategy, r.symbol, r.trigger_tf) for r in job.registrations] == [("ma_cross", "US30", "M10"), ("ma_cross", "BTCUSD", "M10")]
    registration = job.registrations[1]
    assert [(ref.name, ref.timeframe) for ref in registration.refs] == [("macd", "M30"), ("sma20", "M30")]
    for pair in (Pair("BTCUSD", "M10", "MACROSS"), Pair("BTCUSD", "M30", "MACD"), Pair("BTCUSD", "M30", "SMA20"), Pair("BTCUSD", "M10")):  # tín hiệu MA Cross, từng yếu tố trend, nến khung trigger
        assert job.routes[pair] == (registration,)
    assert job.candle_pairs == (Pair("BTCUSD", "M10"), Pair("US30", "M10"))
    assert job.strategy_pairs == (Pair("BTCUSD", "M10", "MACROSS"), Pair("US30", "M10", "MACROSS"))
    assert job.trend_pairs == (Pair("BTCUSD", "M30", "MACD"), Pair("BTCUSD", "M30", "SMA20"), Pair("US30", "M30", "MACD"), Pair("US30", "M30", "SMA20"))
    assert job.candle_source["snapshot_bars"] == 600 and job.strategy_source["snapshot_bars"] == 500 and job.strategy_source["modules"] is True and job.strategy_source["key_prefix"] == "L_DE"
    assert job.trend_source["snapshot_bars"] == 500 and job.trend_source["modules"] is True and job.trend_source["key_prefix"] == "L_MODULE_TREND"
    assert job.sink["key_prefix"] == "L_CHANNEL" and "channel_prefix" not in job.sink and job.sink["retention_seconds"] == 604800 and job.sink["price_decimals"] == {}
    assert job.sink["side_codes"] == {"BUY": 1, "SELL": 2} and job.sink["order_types"] == ("MARKET", "STOP") and job.sink["default_price_decimals"] == 2
    profile = job.strategies["ma_cross"].profile_for("US30", "M10")
    assert profile.max_shift_bars == 3 and profile.validity_seconds == 600


def test_build_decision_job_nhieu_chien_luoc_moi_chien_luoc_mot_khung_trigger_va_yeu_to_rieng() -> None:
    job = configuration.build_decision_job(parse_legacy(with_combo(shared_config()), SERVERS), local_config())
    assert [(r.strategy, r.symbol, r.trigger_tf) for r in job.registrations] == [
        ("combo", "US30", "M30"), ("combo", "BTCUSD", "M30"), ("ma_cross", "US30", "M10"), ("ma_cross", "BTCUSD", "M10"),  # chiến lược sắp theo tên: thứ tự không phụ thuộc thứ tự khoá của tài liệu
    ]
    combo = job.registrations[1]
    assert [(ref.name, ref.timeframe) for ref in combo.refs] == [("macd", "H1")]
    assert job.routes[Pair("BTCUSD", "H1", "MACD")] == (combo,) and job.routes[Pair("BTCUSD", "M30", "COMBO")] == (combo,) and job.routes[Pair("BTCUSD", "M30")] == (combo,)
    assert job.strategies["combo"].profile_for("US30", "M30").order_type == "STOP" and job.strategies["ma_cross"].profile_for("US30", "M10").order_type == "MARKET"


def test_ten_tien_trinh_trong_log() -> None:
    assert configuration._lane_name("runner", "ma_cross") == "runner_ma_cross" and configuration._lane_name("publisher") == "publisher"


def test_hieu_luc_khai_bang_so_nen_thi_theo_do_dai_khung_trigger_con_khai_bang_giay_thi_giu_nguyen() -> None:
    result = parse_legacy(with_combo(shared_config()), SERVERS)
    assert result.strategies["combo"].profile_for("US30", "M30").validity_seconds == 3 * 1800  # 3 nến M30 = 90 phút
    assert result.strategies["ma_cross"].profile_for("US30", "M10").validity_seconds == 600  # khai bằng giây: giữ nguyên
    for trigger, seconds in (("M45", 3 * 2700), ("H1", 3 * 3600), ("H2", 3 * 7200)):
        config = with_combo(shared_config())
        config["strategies"]["combo"]["trigger"] = trigger
        config["strategies"]["combo"]["trend"] = {"macd": trigger}
        assert parse_legacy(config, SERVERS).strategies["combo"].profile_for("US30", trigger).validity_seconds == seconds  # 3 nến của chính khung trigger


def test_hieu_luc_phai_khai_dung_mot_trong_hai_cach_va_la_so_nguyen_duong() -> None:
    both = to_clusters(with_combo(shared_config()))
    both["deploys"]["COMBO_US30_M30"]["validity_seconds"] = 1800
    with pytest.raises(ValueError, match="both validity_seconds and validity_bars"):
        parse(both)
    neither = to_clusters(with_combo(shared_config()))
    del neither["deploys"]["COMBO_US30_M30"]["validity_bars"]
    with pytest.raises(KeyError, match=r"validity_seconds' hoặc"):
        parse(neither)
    for bad in (0, -1, 1.5, True):
        doc = to_clusters(with_combo(shared_config()))
        doc["deploys"]["COMBO_US30_M30"]["validity_bars"] = bad
        with pytest.raises(ValueError, match=r"validity_bars.*integer >= 1"):
            parse(doc)


# =============================================================================
# 5. Cụm GLOBAL:WARMUP: hằng số từng chỉ báo, mức cần của từng module (đo bằng cách chạy thử), cửa sổ đọc nến của runner và publisher.
# =============================================================================


def _need(**overrides: dict) -> configuration.Warmup:
    """``Warmup`` đọc từ cụm ``GLOBAL:WARMUP`` của config thử (snapshot 500, nguồn giữ 1200), có thể đè từng chỉ báo bằng ``{"factor": .., "extra": ..}``."""
    block = dict(clusters()["global"]["warmup"])
    for name, rule in overrides.items():
        block[f"{name}_factor"], block[f"{name}_extra"] = rule["factor"], rule["extra"]
    return configuration._warmup(block, 500, 1200)


def test_need_tinh_theo_he_so_nhan_chu_ky_cong_extra() -> None:
    warmup = _need()
    assert warmup.need("sma", 34) == 34 and warmup.need("ema", 34) == 170 and warmup.need("atr", 5) == 100
    assert warmup.need("macd_hist", 25 + 5) == 150 and warmup.need("prior_high", 100) == 101 and warmup.need("prior_low", 100) == 101
    assert warmup.need("last_break") == 150 and warmup.need("alternating") == 150  # khối trạng thái: số nến cố định, không có chu kỳ
    with pytest.raises(ValueError, match="not an indicator of the warmup cluster"):
        warmup.need("khong_co", 3)


_M = {"macd_fast": 5, "macd_slow": 25, "macd_signal": 5}


@pytest.mark.parametrize(
    ("function", "params", "expected"),
    [
        (mac_strategy.detect, {"fast_ma": 13, "slow_ma": 34, **_M}, 150),  # sự kiện cắt, không có bộ nhớ: max(SMA34, 5 x 30)
        (mac_strategy.detect, {"fast_ma": 50, "slow_ma": 300, **_M}, 300),  # SMA chậm (không phải nhanh) trội hơn MACD
        (combo_strategy.detect, {"ma_period": 20, **_M}, 300),  # max(SMA20, MACD 150) + bộ nhớ xen kẽ 150
        (combo_strategy.detect, {"ma_period": 400, **_M}, 550),  # SMA 400 trội hơn MACD, vẫn cộng bộ nhớ xen kẽ
        (trend_module.bias_macd, {"fast": 5, "slow": 25, "signal": 5}, 150),
        (trend_module.bias_sma, {"period": 20}, 20),
        (trend_module.bias_break, {"lookback": 20}, 171),  # đỉnh/đáy 21 + bộ nhớ lần phá 150
    ],
)
def test_muc_can_cua_module_do_bang_cach_chay_thu_va_chi_bao_tu_khai(function, params: dict, expected: int) -> None:
    """Module KHÔNG khai số nến nào: mọi chỉ báo nó gọi tự ghi lại mức cần (công thức ở indicator.py); mức của module là chỉ báo cửa sổ lớn nhất cộng bộ nhớ của khối trạng thái."""
    assert configuration._module_warmup(function, "x", _need(), params) == expected


def test_muc_can_theo_hang_so_trong_cum_warmup_khong_theo_so_viet_cung_trong_module() -> None:
    assert configuration._module_warmup(mac_strategy.detect, "x", _need(macd_hist={"factor": 8, "extra": 0}), {"fast_ma": 13, "slow_ma": 34, **_M}) == 240  # 8 x 30
    assert configuration._module_warmup(combo_strategy.detect, "x", _need(alternating={"factor": 0, "extra": 40}), {"ma_period": 20, **_M}) == 190  # 150 + 40


def test_plan_gan_muc_can_vao_tung_yeu_to_chien_luoc_va_atr_roi_ra_cua_so_doc_nen_rieng() -> None:
    result = parse_legacy(with_break20(with_combo(shared_config())), SERVERS)
    assert {name: factor.warmup_bars for (name, _, _), factor in result.modules.items()} == {"macd": 150, "sma20": 20, "break20": 171}
    assert {name: {profile.warmup_bars for profile in strategy.profiles} for name, strategy in result.strategies.items()} == {"ma_cross": {150}, "combo": {300}}
    assert all(profile.atr_warmup_bars == 100 for strategy in result.strategies.values() for profile in strategy.profiles)  # ATR(5): 20 x 5, vì atr được làm tròn rồi OE dùng tính volume
    local = local_config()
    windows = {name: configuration.build_module_job(result, local, name).source["snapshot_bars"] for name in ("ma_cross", "combo", "macd", "sma20", "break20")}
    assert windows == {"ma_cross": 650, "combo": 800, "macd": 650, "sma20": 520, "break20": 671}  # mỗi runner đọc đúng cửa sổ ghi 500 cộng warm-up của CHÍNH module
    assert configuration.build_decision_job(result, local).candle_source["snapshot_bars"] == 600  # publisher: nến khung trigger cho ATR


def test_module_can_nhieu_nen_hon_nguon_giu_thi_config_bi_tu_choi_va_chi_ra_cum_do() -> None:
    config = shared_config()
    config["warmup"]["macd_hist"] = {"factor": 40, "extra": 0}  # 40 x (25 + 5) = 1200 nến warm-up + 500 cửa sổ ghi > 1200
    with pytest.raises(ValueError, match=r"'TRIGGER:MACROSS_US30_M10' needs 1200 warm-up candles, so 1700 candles"):
        parse_legacy(config, SERVERS)
    config = shared_config()
    config["warmup"]["atr"] = {"factor": 200, "extra": 0}  # ATR(5): 1000 nến warm-up
    with pytest.raises(ValueError, match=r"DEPLOY:MACROSS_US30_M10\.atr_period' needs 1000 warm-up candles"):
        parse_legacy(config, SERVERS)
    config = with_combo(shared_config())
    config["warmup"]["alternating"] = {"factor": 0, "extra": 800}  # combo: 150 + 800 nến warm-up
    with pytest.raises(ValueError, match=r"'TRIGGER:COMBO_US30_M30' needs 950 warm-up candles"):
        parse_legacy(config, SERVERS)


def test_lookback_bars_la_so_nen_doi_cong_so_nen_con_hieu_luc_sau_nen_phat() -> None:
    result = parse_legacy(with_combo(shared_config()), SERVERS)
    ma_cross, combo = result.strategies["ma_cross"].profile_for("US30", "M10"), result.strategies["combo"].profile_for("US30", "M30")
    assert configuration._lookback_bars(ma_cross, configuration.timeframe_duration("M10")) == 3  # dời 3, hiệu lực 600 giây = đúng 1 nến M10: không xét lại thêm
    assert configuration._lookback_bars(combo, configuration.timeframe_duration("M30")) == 2  # không dời, hiệu lực 3 nến M30 (5400 giây): xét lại thêm 2 nến sau nến phát


# =============================================================================
# 6. Nhiều khung trigger cho một chiến lược (trước đây: profile): mỗi (symbol, khung) một lần triển khai riêng.
# =============================================================================


def _profiles_config() -> dict:
    """``ma_cross`` khai theo ``profiles``: phần chung (file, params, symbol, atr, dời, hiệu lực, hạn chờ nến trend, loại lệnh) ở mức chiến lược; ``m10`` (M10, yếu tố @M30) và ``m20`` (M20, yếu tố @M45) chỉ khai phần khác nhau."""
    config = shared_config()
    config["strategies"]["ma_cross"] = {
        "file": "mac_strategy",
        "params": {"fast_ma": 13, "slow_ma": 34, "macd_fast": 5, "macd_slow": 25, "macd_signal": 5},
        "symbols": "all", "atr_period": 5, "max_shift_bars": 3, "validity_seconds": 300, "trend_wait_seconds": 30, "order_type": "MARKET",
        "profiles": {
            "m10": {"trigger": "M10", "trend": {"macd": "M30", "sma20": "M30"}},
            "m20": {"trigger": "M20", "trend": {"macd": "M45", "sma20": "M45"}},
        },
    }
    return config


def test_chien_luoc_nhieu_khung_moi_cap_mot_lan_trien_khai_voi_trend_rieng() -> None:
    ma_cross = parse_legacy(_profiles_config(), SERVERS).strategies["ma_cross"]
    assert [(profile.symbols, profile.trigger, profile.trends) for profile in ma_cross.profiles] == [
        (("US30",), "M10", (("macd", "M30"), ("sma20", "M30"))), (("BTCUSD",), "M10", (("macd", "M30"), ("sma20", "M30"))),
        (("US30",), "M20", (("macd", "M45"), ("sma20", "M45"))), (("BTCUSD",), "M20", (("macd", "M45"), ("sma20", "M45"))),
    ]
    assert all((profile.atr_period, profile.max_shift_bars, profile.validity_seconds, profile.order_type) == (5, 3, 300, "MARKET") for profile in ma_cross.profiles)
    assert all(profile.params == {"fast_ma": 13, "slow_ma": 34, "macd_fast": 5, "macd_slow": 25, "macd_signal": 5} and profile.warmup_bars == 150 for profile in ma_cross.profiles)
    assert ma_cross.profile_for("US30", "M20").trigger == "M20" and ma_cross.profile_for("BTCUSD", "M10").trigger == "M10"
    for symbol, trigger in (("US30", "M30"), ("EURUSD", "M10")):
        with pytest.raises(KeyError, match="no deploy runs"):
            ma_cross.profile_for(symbol, trigger)


def test_bien_the_cua_tung_khung_ghi_de_phan_chung_va_hieu_luc_khai_bang_cach_nao_thi_bo_cach_kia() -> None:
    config = _profiles_config()
    config["strategies"]["ma_cross"]["profiles"]["m20"].update({"symbols": ["btcusd"], "max_shift_bars": 2, "atr_period": 7, "order_type": "stop", "validity_bars": 1})
    result = parse_legacy(config, SERVERS).strategies["ma_cross"]
    m10, m20 = result.profile_for("US30", "M10"), result.profile_for("BTCUSD", "M20")
    assert (m10.max_shift_bars, m10.atr_period, m10.order_type, m10.validity_seconds) == (3, 5, "MARKET", 300)
    assert (m20.max_shift_bars, m20.atr_period, m20.order_type, m20.validity_seconds) == (2, 7, "STOP", 1200)  # 1 nến M20
    assert [profile.symbols for profile in result.profiles if profile.trigger == "M20"] == [("BTCUSD",)]


def test_hai_khung_cung_symbol_khac_chien_luoc_chay_chung_duoc() -> None:
    config = with_combo(_profiles_config())
    config["strategies"]["ma_cross"]["profiles"]["m30"] = {"trigger": "M30", "trend": {"macd": "H1", "sma20": "H1"}}  # Combo đã chạy mọi symbol ở M30: chiến lược khác nhau nên key tín hiệu cuối khác nhau, được chạy chung
    both = parse_legacy(config, SERVERS)
    assert both.strategies["ma_cross"].profile_for("US30", "M30").trends == (("macd", "H1"), ("sma20", "H1")) and both.strategies["combo"].profile_for("US30", "M30").trends == (("macd", "H1"),)


def test_yeu_to_chi_mot_khung_dung_van_la_yeu_to_dang_dung_va_yeu_to_khong_ai_dung_thi_tu_choi() -> None:
    config = _profiles_config()
    config["trends"]["break20"] = {"type": "break", "lookback": 20}
    config["strategies"]["ma_cross"]["profiles"]["m20"]["trend"] = {"macd": "M45", "break20": "M45"}  # sma20 vẫn còn m10 dùng; break20 chỉ m20 dùng
    result = parse_legacy(config, SERVERS)
    assert {pair.timeframe for pair in configuration.build_module_job(result, local_config(), "break20").pairs} == {"M45"}
    doc = to_clusters(config)
    doc["deploys"]["MACROSS_US30_M20"]["trends"] = ["MODULE:MACD_US30_M45"]
    doc["deploys"]["MACROSS_BTCUSD_M20"]["trends"] = ["MODULE:MACD_BTCUSD_M45"]  # không lần triển khai nào còn dùng break20 ở M45
    with pytest.raises(ValueError, match=r"MODULE clusters declared but referenced by no DEPLOY: .*BREAK20_US30_M45"):
        parse(doc)


def test_runner_cua_chien_luoc_chay_moi_khung_trigger_va_runner_trend_chay_moi_khung_duoc_tham_chieu() -> None:
    result = parse_legacy(_profiles_config(), SERVERS)
    local = local_config()
    job = configuration.build_module_job(result, local, "ma_cross")
    assert set(job.pairs) == {Pair(symbol, frame) for symbol in ("US30", "BTCUSD") for frame in ("M10", "M20")}
    assert job.lengths == {"M10": pd.Timedelta(minutes=10), "M20": pd.Timedelta(minutes=20)} and job.retention == {"M10": 2 * 500 * 600 + 3 * 86400, "M20": 2 * 500 * 1200 + 3 * 86400}
    assert job.warmup_bars == 150 and job.source["snapshot_bars"] == 650  # một cửa sổ đọc nến cho mọi khung của runner
    for module in ("macd", "sma20"):
        trend_job = configuration.build_module_job(result, local, module)
        assert set(trend_job.pairs) == {Pair(symbol, frame) for symbol in ("US30", "BTCUSD") for frame in ("M30", "M45")}


def test_publisher_dang_ky_mot_o_cho_moi_symbol_moi_khung_va_cung_ten_ket_qua_cho_ca_hai_khung() -> None:
    job = configuration.build_decision_job(parse_legacy(_profiles_config(), SERVERS), local_config())
    assert [(r.strategy, r.symbol, r.trigger_tf, tuple((ref.name, ref.timeframe) for ref in r.refs)) for r in job.registrations] == [
        ("ma_cross", "US30", "M10", (("macd", "M30"), ("sma20", "M30"))), ("ma_cross", "BTCUSD", "M10", (("macd", "M30"), ("sma20", "M30"))),
        ("ma_cross", "US30", "M20", (("macd", "M45"), ("sma20", "M45"))), ("ma_cross", "BTCUSD", "M20", (("macd", "M45"), ("sma20", "M45"))),
    ]
    btc_m20 = job.registrations[3]
    for pair in (Pair("BTCUSD", "M20", "MACROSS"), Pair("BTCUSD", "M45", "MACD"), Pair("BTCUSD", "M45", "SMA20"), Pair("BTCUSD", "M20")):  # cùng tên kết quả MACROSS cho cả hai khung
        assert job.routes[pair] == (btc_m20,)
    assert job.routes[Pair("BTCUSD", "M30", "MACD")] == (job.registrations[1],)
    assert job.candle_pairs == (Pair("BTCUSD", "M10"), Pair("BTCUSD", "M20"), Pair("US30", "M10"), Pair("US30", "M20"))
    assert job.strategy_pairs == (Pair("BTCUSD", "M10", "MACROSS"), Pair("BTCUSD", "M20", "MACROSS"), Pair("US30", "M10", "MACROSS"), Pair("US30", "M20", "MACROSS"))


def test_lookback_cua_moi_khung_tinh_theo_khung_trigger_va_hieu_luc_cua_chinh_lan_trien_khai_do() -> None:
    config = _profiles_config()
    config["strategies"]["ma_cross"]["profiles"]["m20"]["validity_bars"] = 3  # 3 nến M20 = 3600 giây
    result = parse_legacy(config, SERVERS).strategies["ma_cross"]
    m10, m20 = result.profile_for("US30", "M10"), result.profile_for("US30", "M20")
    assert configuration._lookback_bars(m10, configuration.timeframe_duration("M10")) == 3  # dời 3, hiệu lực 300 giây chưa tới 1 nến M10: không xét lại thêm
    assert configuration._lookback_bars(m20, configuration.timeframe_duration("M20")) == 5  # dời 3 + 2 nến còn hiệu lực sau nến phát


# =============================================================================
# 7. ``trend_wait_seconds``: hạn chờ nến trend của một tín hiệu thô (trường bắt buộc của cụm DEPLOY, phải ngắn hơn hiệu lực).
# =============================================================================


def test_trend_wait_seconds_vao_lan_trien_khai_va_moi_khung_ghi_de_duoc_phan_chung() -> None:
    result = parse_legacy(with_combo(shared_config()), SERVERS)
    assert result.strategies["ma_cross"].profile_for("US30", "M10").trend_wait_seconds == 30 and result.strategies["combo"].profile_for("US30", "M30").trend_wait_seconds == 30
    config = _profiles_config()
    config["strategies"]["ma_cross"]["profiles"]["m20"]["trend_wait_seconds"] = 45
    ma_cross = parse_legacy(config, SERVERS).strategies["ma_cross"]
    assert (ma_cross.profile_for("US30", "M10").trend_wait_seconds, ma_cross.profile_for("US30", "M20").trend_wait_seconds) == (30, 45)


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (0, r"DEPLOY:MACROSS_US30_M10\.trend_wait_seconds' must be an integer >= 1"),
        (-30, r"must be an integer >= 1"),
        (True, r"must be an integer >= 1"),
        (30.5, r"must be an integer >= 1"),
        ("30", r"must be an integer >= 1"),
        (600, r"trend_wait_seconds' \(600\) must be shorter than the signal validity \(600 s\)"),
        (900, r"must be shorter than the signal validity"),
    ],
)
def test_trend_wait_seconds_sai_thi_tu_choi(value: object, message: str) -> None:
    doc = clusters()
    doc["deploys"][MA_US]["trend_wait_seconds"] = value
    with pytest.raises(ValueError, match=message):
        parse(doc)
    doc["deploys"][MA_US]["trend_wait_seconds"] = 599  # sát hiệu lực 600 giây: ngắn hơn một giây vẫn nhận
    assert parse(doc).strategies["ma_cross"].profile_for("US30", "M10").trend_wait_seconds == 599


def test_trend_wait_seconds_so_voi_hieu_luc_cua_chinh_lan_trien_khai_do_ke_ca_khi_hieu_luc_khai_bang_so_nen() -> None:
    config = with_combo(shared_config())
    config["strategies"]["combo"]["trend_wait_seconds"] = 5400  # đúng bằng 3 nến M30
    with pytest.raises(ValueError, match=r"DEPLOY:COMBO_US30_M30\.trend_wait_seconds' \(5400\) must be shorter than the signal validity \(5400 s\)"):
        parse_legacy(config, SERVERS)
    config = _profiles_config()
    config["strategies"]["ma_cross"]["profiles"]["m20"]["validity_seconds"] = 20  # hiệu lực riêng của m20 ngắn hơn hạn chờ chung 30 giây
    with pytest.raises(ValueError, match=r"DEPLOY:MACROSS_US30_M20\.trend_wait_seconds' \(30\) must be shorter than the signal validity \(20 s\)"):
        parse_legacy(config, SERVERS)


def test_trading_hours_dung_thi_thanh_nguon_lich_va_quy_chuan_cua_publisher() -> None:
    result = parse_legacy(shared_config(), SERVERS)
    assert result.trading_hours.source == {"host": "127.0.0.1", "port": 6380, "password": "mat-khau-de", "db": 3, "key_prefix": "L_SCHEDULE"}
    rule = result.trading_hours.rule
    assert (rule.open_margin, rule.close_margin, rule.max_age, rule.enforce) == (timedelta(hours=1), timedelta(hours=1), timedelta(days=7), False)
    job = configuration.build_decision_job(result, configuration._bootstrap({"redis": {"servers": SERVERS, "store": STORE}}))
    assert job.hour_rule is rule and job.schedule_source["db"] == 3 and job.schedule_source["key_prefix"] == "L_SCHEDULE" and "socket_timeout" in job.schedule_source


def test_order_type_cua_lan_trien_khai_phai_nam_trong_order_types_cua_output() -> None:
    doc = clusters()
    doc["global"]["output"]["order_types"] = ["MARKET"]
    doc["deploys"][MA_US]["order_type"] = "STOP"
    with pytest.raises(ValueError, match=r"order_type' must be one of GLOBAL:OUTPUT.order_types \(MARKET\), got 'STOP'"):
        parse(doc)
    doc["deploys"][MA_US]["order_type"] = "MARKET"
    assert parse(doc).output["order_types"] == ("MARKET",)


def test_bang_ma_chieu_lenh_va_ten_key_doi_o_config_la_doi_o_ket_qua_khong_sua_ma() -> None:
    doc = clusters()
    doc["global"]["output"].update(side_BUY=7, side_SELL=9, key_trend="T_RES", key_raw="S_RAW", key_final="F_SIG")
    output = parse(doc).output
    assert output["side_codes"] == {"BUY": 7, "SELL": 9} and (output["trend_prefix"], output["strategy_prefix"], output["signal_prefix"]) == ("T_RES", "S_RAW", "F_SIG")
