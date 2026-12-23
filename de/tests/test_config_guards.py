"""Test configuration.py phần CONFIG: đọc và kiểm de_config.yaml (``parse_plan``), tách phần nạp lên Redis, nạp và đọc config có phiên bản, dựng việc của từng tiến trình — hermetic, Redis giả.

Nguyên tắc: không có giá trị ngầm; thiếu khoá thì KeyError nêu đúng đường dẫn; config sai thì không được nạp lên Redis. Chiến lược và yếu tố trend chỉ được đăng ký bằng config (không tên nào viết cứng trong mã).
"""

from __future__ import annotations

import copy
import json
from datetime import timedelta

import pandas as pd
import pytest
import yaml
from engine_support import (
    SERVERS,
    STORE,
    FakeConfigRedis,
    local_config,
    plan,
    shared_config,
    with_break20,
    with_combo,
)

from de.src import configuration
from de.src.data_engine import Pair
from de.src.de_module import combo_strategy, mac_strategy
from de.src.de_module import trend as trend_module

# =============================================================================
# 1. parse_plan: đọc đúng và từ chối config sai.
# =============================================================================


def test_parse_plan_doc_dung_gia_tri_va_mo_rong_symbols_all_thanh_moi_symbol_cua_nguon() -> None:
    result = plan()
    assert result.log_level == "INFO" and (result.snapshot_bars, result.process_on_startup) == (500, True)
    ma_cross = result.strategies["ma_cross"]
    (profile,) = ma_cross.profiles  # một profile tên default, mọi trường kế thừa phần chung của chiến lược
    assert profile.name == "default" and profile.trigger == "M10" and profile.symbols == ("US30", "BTCUSD") and profile.order_type == "MARKET"
    assert ma_cross.params == {"fast_ma": 13, "slow_ma": 34, "macd_fast": 5, "macd_slow": 25, "macd_signal": 5} and ma_cross.detect is mac_strategy.detect
    assert (profile.atr_period, profile.max_shift_bars, profile.validity_seconds) == (5, 3, 600) and profile.trends == (("macd", "M30"), ("sma20", "M30"))
    assert set(result.strategies) == {"ma_cross"} and set(result.trends) == {"macd", "sma20"}
    assert result.trends["macd"].function is trend_module.bias_macd and result.trends["macd"].params == {"fast": 5, "slow": 25, "signal": 5}
    assert result.trends["sma20"].function is trend_module.bias_sma and result.trends["sma20"].params == {"period": 20}
    assert result.output["strategy_prefix"] == "L_DE" and result.output["trend_prefix"] == "L_MODULE_TREND" and result.output["signal_prefix"] == "L_CHANNEL" and result.output["host"] == "127.0.0.1" and result.output["db"] == 0
    assert result.price_decimals == {} and result.timeouts == {"socket_timeout": 5.0, "connect_timeout": 5.0, "healthcheck_interval": 30} and result.reconnect_delay == 3.0


def test_parse_plan_symbols_la_danh_sach_rieng_thi_dung_danh_sach_do() -> None:
    config = shared_config()
    config["strategies"]["ma_cross"]["symbols"] = ["btcusd"]
    assert configuration.parse_plan(config, SERVERS).strategies["ma_cross"].profiles[0].symbols == ("BTCUSD",)


def test_dang_ky_them_combo_chi_bang_config() -> None:
    result = configuration.parse_plan(with_combo(shared_config()), SERVERS)
    combo, combo_profile = result.strategies["combo"], result.strategies["combo"].profiles[0]
    assert combo.detect is combo_strategy.detect and combo_profile.trigger == "M30" and combo_profile.order_type == "STOP" and combo_profile.validity_seconds == 5400
    assert combo.params == {"ma_period": 20, "macd_fast": 5, "macd_slow": 25, "macd_signal": 5} and combo_profile.trends == (("macd", "H1"),)
    assert set(result.trends) == {"macd", "sma20"}  # Combo dùng lại yếu tố macd ở khung H1, không có yếu tố riêng
    ma_profile = result.strategies["ma_cross"].profiles[0]
    assert ma_profile.trends == (("macd", "M30"), ("sma20", "M30"))
    assert combo_profile.max_shift_bars == 0 and ma_profile.max_shift_bars == 3  # chỉ MA Cross được dời tín hiệu, Combo không dời


def test_dang_ky_them_yeu_to_break20_chi_bang_config() -> None:
    result = configuration.parse_plan(with_break20(with_combo(shared_config())), SERVERS)
    assert result.strategies["combo"].profiles[0].trends == (("break20", "M45"),)
    assert result.trends["break20"].function is trend_module.bias_break and result.trends["break20"].params == {"lookback": 20}


@pytest.mark.parametrize(
    ("path", "missing"),
    [
        (("redis", "candles", "snapshot_bars"), "redis.candles.snapshot_bars"),
        (("redis", "candles", "process_on_startup"), "redis.candles.process_on_startup"),
        (("redis", "output", "keys"), "redis.output.keys"),
        (("redis", "output", "side_codes"), "redis.output.side_codes"),
        (("redis", "output", "order_types"), "redis.output.order_types"),
        (("redis", "output", "default_price_decimals"), "redis.output.default_price_decimals"),
        (("redis", "output", "retention_seconds"), "redis.output.retention_seconds"),
        (("strategies", "ma_cross", "file"), "strategies.ma_cross.file"),
        (("strategies", "ma_cross", "trigger"), "strategies.ma_cross.profiles.default.trigger"),
        (("strategies", "ma_cross", "symbols"), "strategies.ma_cross.profiles.default.symbols"),
        (("strategies", "ma_cross", "params"), "strategies.ma_cross.params"),
        (("strategies", "ma_cross", "max_shift_bars"), "strategies.ma_cross.profiles.default.max_shift_bars"),
        (("strategies", "ma_cross", "atr_period"), "strategies.ma_cross.profiles.default.atr_period"),
        (("strategies", "ma_cross", "validity_seconds"), "strategies.ma_cross.profiles.default.validity_seconds"),
        (("strategies", "ma_cross", "trend_wait_seconds"), "strategies.ma_cross.profiles.default.trend_wait_seconds"),
        (("strategies", "ma_cross", "order_type"), "strategies.ma_cross.profiles.default.order_type"),
        (("strategies", "ma_cross", "trend"), "strategies.ma_cross.profiles.default.trend"),
        (("strategies", "ma_cross", "profiles"), "strategies.ma_cross.profiles"),  # profiles: là bắt buộc
        (("trends", "macd", "type"), "trends.macd.type"),
        (("live", "log_level"), "live.log_level"),
        (("trends",), "trends"),
        (("strategies",), "strategies"),
        (("trading_hours",), "trading_hours"),
        (("trading_hours", "server"), "trading_hours.server"),
        (("trading_hours", "db"), "trading_hours.db"),
        (("trading_hours", "key_prefix"), "trading_hours.key_prefix"),
        (("trading_hours", "open_margin_seconds"), "trading_hours.open_margin_seconds"),
        (("trading_hours", "close_margin_seconds"), "trading_hours.close_margin_seconds"),
        (("trading_hours", "max_age_seconds"), "trading_hours.max_age_seconds"),
        (("trading_hours", "enforce"), "trading_hours.enforce"),
    ],
)
def test_thieu_khoa_nao_thi_keyerror_neu_dung_duong_dan(path: tuple[str, ...], missing: str) -> None:
    config = shared_config()
    node = config
    for key in path[:-1]:
        node = node[key]
    del node[path[-1]]
    with pytest.raises(KeyError, match=missing.replace(".", r"\.")):
        configuration.parse_plan(config, SERVERS)


def _edit(config: dict, path: tuple[str, ...], value: object) -> dict:
    node = config
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return config


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("strategies", "ma_cross", "params", "fast_ma"), 34, "fast_ma.*smaller than.*slow_ma"),
        (("strategies", "ma_cross", "params", "macd_fast"), 25, "macd_fast.*smaller than.*macd_slow"),
        (("strategies", "ma_cross", "params", "slow_ma"), 0, r"slow_ma.*integer >= 1"),
        (("strategies", "ma_cross", "params", "fast_ma"), True, "integer"),
        (("strategies", "ma_cross", "params", "extra"), 5, r"does not match detect\(\).*extra"),
        (("strategies", "ma_cross", "params"), {"fast_ma": 13}, r"does not match detect\(\).*missing"),
        (("strategies", "ma_cross", "params"), [13, 34], "mapping of parameters"),
        (("strategies", "ma_cross", "max_shift_bars"), 500, "max_shift_bars.*smaller than redis.candles.snapshot_bars"),
        (("strategies", "ma_cross", "max_shift_bars"), -1, "max_shift_bars"),
        (("strategies", "ma_cross", "trigger"), "M5", "M5.*not in redis.candles.timeframes"),
        (("strategies", "ma_cross", "trigger"), "X7", "Unsupported timeframe"),
        (("strategies", "ma_cross", "symbols"), ["DOGE"], "no candle source feeds: DOGE"),
        (("strategies", "ma_cross", "symbols"), "some", "list of symbols or the word 'all'"),
        (("strategies", "ma_cross", "symbols"), ["US30", "US30"], "twice"),
        (("strategies", "ma_cross", "order_type"), "LIMIT", "order_type.*MARKET, STOP"),
        (("strategies", "ma_cross", "file"), "khong_co", "no de_module/khong_co.py"),
        (("strategies", "ma_cross", "file"), "Khong Co!", "file name in de_module"),
        (("strategies", "ma_cross", "file"), "trend", "has no function detect"),
        (("strategies", "ma_cross", "trend"), {}, "at least one"),
        (("strategies", "ma_cross", "trend"), {"khong_co": "M30"}, "references 'khong_co'.*not declared"),
        (("strategies", "ma_cross", "trend"), {"macd": "M5", "sma20": "M30"}, "M5.*not in redis.candles.timeframes"),
        (("strategies", "ma_cross", "trend"), {"macd": "X7", "sma20": "M30"}, "is X7, which is not in redis.candles.timeframes"),
        (("trends", "macd", "fast"), 25, "fast.*smaller than.*slow"),
        (("trends", "sma20", "period"), 0, "period.*integer >= 1"),
        (("trends", "macd", "extra"), 1, r"does not match bias_macd\(\).*extra"),
        (("trends", "macd", "signal"), 1.5, "signal.*integer >= 1"),
        (("trends", "sma20", "type"), "khong_co", "no function bias_khong_co"),
        (("trends", "sma20"), "sma", "mapping of type and parameters"),
        (("live", "log_level"), "LOUD", "not a logging level"),
        (("live", "price_decimals"), {"DOGE": 2}, "not an operating symbol"),
        (("live", "price_decimals"), {"BTCUSD": 9}, "between 0 and 8"),
        (("redis", "candles", "process_on_startup"), "yes", "true or false"),
        (("redis", "candles", "snapshot_bars"), 0, "snapshot_bars"),
        (("redis", "candles", "timeframes"), ["M10", "Q9"], "Unsupported timeframe"),
        (("redis", "output", "retention_seconds"), 604801, "7-day maximum"),
        (("redis", "output", "strategy_prefix"), "L_X", r"'redis.output.strategy_prefix' is no longer accepted; use redis.output.keys.strategy_signal"),  # khoá cũ: từ chối, không ánh xạ ngầm
        (("redis", "output", "trend_prefix"), "L_X", r"trend_prefix' is no longer accepted; use redis.output.keys.trend_result"),
        (("redis", "output", "signal_prefix"), "L_X", r"signal_prefix' is no longer accepted; use redis.output.keys.final_signal"),
        (("redis", "output", "channel_prefix"), "L_X", r"channel_prefix' is no longer accepted.*no Pub/Sub channel"),
        (("redis", "output", "keys"), {"trend_result": "A", "strategy_signal": "B"}, "must map exactly"),
        (("redis", "output", "keys"), {"trend_result": "A", "strategy_signal": "B", "final_signal": "C", "extra": "D"}, "must map exactly"),
        (("redis", "output", "keys", "trend_result"), " ", "keys.trend_result.*letters, digits"),
        (("redis", "output", "keys", "trend_result"), "L__X", "keys.trend_result.*letters, digits"),
        (("redis", "output", "keys", "final_signal"), "L_DE", "must differ"),  # trùng tên thì hai loại key lẫn vào nhau
        (("redis", "output", "keys", "final_signal"), "L_DE_X", "neither may be the other followed"),  # mẫu của L_DE_* khớp luôn key của L_DE_X_*
        (("redis", "output", "keys", "strategy_signal"), "L_MODULE", "neither may be the other followed"),
        (("redis", "output", "side_codes"), {"BUY": 1}, "must map exactly BUY and SELL"),
        (("redis", "output", "side_codes"), {"BUY": 1, "SELL": 2, "FLAT": 3}, "must map exactly BUY and SELL"),
        (("redis", "output", "side_codes"), {"BUY": 1, "SELL": 1}, "different numbers"),
        (("redis", "output", "side_codes"), {"BUY": 0, "SELL": 2}, "BUY.*positive integer"),
        (("redis", "output", "side_codes"), {"BUY": -1, "SELL": 2}, "BUY.*positive integer"),
        (("redis", "output", "side_codes"), {"BUY": "1", "SELL": 2}, "BUY.*positive integer"),
        (("redis", "output", "side_codes"), {"BUY": True, "SELL": 2}, "BUY.*positive integer"),
        (("redis", "output", "order_types"), ["LIMIT"], "may list each of MARKET, STOP once"),  # chỉ chọn trong những loại mà mã làm được
        (("redis", "output", "order_types"), ["MARKET", "MARKET"], "may list each of MARKET, STOP once"),
        (("redis", "output", "order_types"), [], "list of order types"),
        (("redis", "output", "default_price_decimals"), 9, "default_price_decimals.*between 0 and 8"),
        (("redis", "output", "default_price_decimals"), True, "default_price_decimals.*between 0 and 8"),
        (("redis", "output", "server"), "khong-co", "redis.output.server.*not declared"),
        (("trading_hours", "server"), "khong-co", "trading_hours.server.*not declared"),
        (("trading_hours", "db"), -1, "trading_hours.db.*integer >= 0"),
        (("trading_hours", "key_prefix"), " ", "trading_hours.key_prefix.*must be configured"),
        (("trading_hours", "open_margin_seconds"), -1, "open_margin_seconds.*integer >= 0"),
        (("trading_hours", "close_margin_seconds"), 1.5, "close_margin_seconds.*integer >= 0"),
        (("trading_hours", "max_age_seconds"), 0, "max_age_seconds.*integer >= 1"),
        (("trading_hours", "enforce"), "yes", "enforce.*true or false"),
        (("trading_hours",), "bat", "'trading_hours' must be a mapping"),
    ],
)
def test_config_sai_thi_tu_choi_voi_thong_bao_dung_cho(path: tuple[str, ...], value: object, message: str) -> None:
    with pytest.raises((ValueError, TypeError), match=message):
        configuration.parse_plan(_edit(shared_config(), path, value), SERVERS)


def test_khung_yeu_to_nho_hon_khung_trigger_thi_tu_choi_va_bang_hoac_lon_hon_thi_nhan() -> None:
    config = with_combo(shared_config())
    config["strategies"]["combo"]["trend"] = {"macd": "M20"}  # combo trigger M30, yếu tố ở M20 nhỏ hơn
    with pytest.raises(ValueError, match="macd on M20 is smaller than trigger timeframe M30"):
        configuration.parse_plan(config, SERVERS)
    for frame in ("M30", "M45", "H4"):
        config["strategies"]["combo"]["trend"] = {"macd": frame}
        assert configuration.parse_plan(config, SERVERS).strategies["combo"].profiles[0].trends == (("macd", frame),)


def test_nhieu_chien_luoc_chay_chung_symbol_va_khung_trigger_duoc_vi_key_tin_hieu_cuoi_co_ten_chien_luoc() -> None:
    config = with_combo(shared_config())
    config["strategies"]["combo"]["trigger"] = "M10"  # MA Cross và Combo cùng chạy US30 trên M10: key tín hiệu cuối của hai chiến lược khác nhau (tên chiến lược nằm trong key)
    config["strategies"]["combo"]["trend"] = {"macd": "M45"}
    result = configuration.parse_plan(config, SERVERS)
    assert result.strategies["ma_cross"].profile_for("US30", "M10").trigger == "M10" and result.strategies["combo"].profile_for("US30", "M10").trigger == "M10"
    config["strategies"]["combo"]["symbols"] = []  # danh sách rỗng bị từ chối trước
    with pytest.raises(TypeError, match="non-empty list"):
        configuration.parse_plan(config, SERVERS)


def test_yeu_to_khai_ma_khong_chien_luoc_nao_tham_chieu_thi_tu_choi() -> None:
    config = shared_config()
    config["trends"]["break20"] = {"type": "break", "lookback": 20}
    with pytest.raises(ValueError, match="referenced by no strategy: break20"):
        configuration.parse_plan(config, SERVERS)


def test_ten_chien_luoc_va_yeu_to_khong_duoc_trung_ten_key_ket_qua() -> None:
    config = shared_config()
    config["trends"]["macross"] = {"type": "sma", "period": 5}  # MACROSS: cùng tên key với chiến lược ma_cross (bỏ gạch dưới, viết hoa)
    config["strategies"]["ma_cross"]["trend"]["macross"] = "M30"
    with pytest.raises(ValueError, match="same result name MACROSS"):
        configuration.parse_plan(config, SERVERS)
    config = shared_config()
    config["trends"]["MACD"] = config["trends"].pop("macd")
    with pytest.raises(ValueError, match="lowercase letters, digits and underscores"):
        configuration.parse_plan(config, SERVERS)


def test_tinh_chinh_ky_thuat_cua_redis_dat_trong_code_va_de_duoc_bang_config() -> None:
    config = shared_config()
    config["redis"]["reconnect_delay_seconds"] = 7
    assert configuration.parse_plan(config, SERVERS).reconnect_delay == 7.0
    config["redis"]["candles"]["source_max_bars"] = 600  # MA Cross cần 500 nến cửa sổ ghi + 150 nến warm-up = 650
    with pytest.raises(ValueError, match="a candle source keeps only 600"):
        configuration.parse_plan(config, SERVERS)


def test_timeframe_duration_la_noi_duy_nhat_doc_ma_khung() -> None:
    assert configuration.timeframe_duration("m10") == pd.Timedelta(minutes=10)
    assert configuration.timeframe_duration("H4") == pd.Timedelta(hours=4) and configuration.timeframe_duration("d1") == pd.Timedelta(days=1)
    for bad in ("", None, "X5", "M0", "Mx", "D"):  # mã khung luôn kèm số
        with pytest.raises(ValueError, match="Unsupported timeframe"):
            configuration.timeframe_duration(bad)


# =============================================================================
# 2. Bootstrap và phần nạp lên Redis.
# =============================================================================


def _file_config(**changes: object) -> dict:
    config = shared_config(**changes)
    config["redis"] = {**config["redis"], "servers": copy.deepcopy(SERVERS), "store": dict(STORE)}
    return config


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
    assert "servers" not in shared["redis"] and "store" not in shared["redis"] and set(shared) == {"redis", "warmup", "trends", "strategies", "live", "trading_hours"}
    text = json.dumps(shared)
    assert "mat-khau" not in text and "10.11.12.8" not in text  # địa chỉ và mật khẩu Redis chỉ ở file yaml


def _write_yaml(tmp_path, config: dict):
    path = tmp_path / "de_config.yaml"
    path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    return path


def test_upload_config_phien_ban_dau_la_1_noi_dung_khong_doi_thi_khong_tao_phien_ban_moi(tmp_path) -> None:
    client, path = FakeConfigRedis(), _write_yaml(tmp_path, _file_config())
    assert configuration.upload_config(path, client=client) == (1, True)
    assert configuration.upload_config(path, client=client) == (1, False)  # khởi động lại mà config không đổi
    stored = json.loads(client.hashes["L_CONFIG:1"]["config"])
    assert stored == configuration.shared_config(_file_config())
    changed = _file_config()
    changed["trends"]["sma20"]["period"] = 25
    assert configuration.upload_config(_write_yaml(tmp_path, changed), client=client) == (2, True)  # chỉnh config: phiên bản mới
    assert client.lists["L_CONFIG"] == ["1", "2"]


def test_config_sai_thi_khong_duoc_nap_len_redis(tmp_path) -> None:
    broken = _file_config()
    broken["strategies"]["ma_cross"]["params"]["fast_ma"] = 99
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
    changed["strategies"]["ma_cross"]["max_shift_bars"] = 5
    configuration.upload_config(_write_yaml(tmp_path, changed), client=client)
    version, fetched = configuration.fetch_plan(local, client=client)
    assert version == 2 and fetched.strategies["ma_cross"].profiles[0].max_shift_bars == 5  # tiến trình đọc lại là dùng ngay phiên bản mới


# =============================================================================
# 3. Dựng việc của từng tiến trình.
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
    assert job.warmup_bars == 150 and job.process_on_startup and job.params["fast_ma"] == 13 and job.store["key_prefix"] == "L_CONFIG"


def test_build_module_job_yeu_to_chay_o_khung_cua_cac_chien_luoc_tham_chieu_no() -> None:
    job = configuration.build_module_job(plan(), local_config(), "macd")
    assert job.kind == "trend" and job.function is trend_module.bias_macd and job.params == {"fast": 5, "slow": 25, "signal": 5} and job.sink["key_prefix"] == "L_MODULE_TREND"
    assert job.pairs == (Pair("US30", "M30"), Pair("BTCUSD", "M30")) and job.source["host"] == "127.0.0.1" and job.retention == {"M30": 1_800_000 + 3 * 86400}
    two_frames = configuration.build_module_job(configuration.parse_plan(with_combo(shared_config()), SERVERS), local_config(), "macd")  # macd còn được combo tham chiếu ở khung H1
    assert two_frames.pairs == (Pair("US30", "M30"), Pair("BTCUSD", "M30"), Pair("US30", "H1"), Pair("BTCUSD", "H1")) and set(two_frames.lengths) == {"M30", "H1"}
    break20 = configuration.build_module_job(configuration.parse_plan(with_break20(with_combo(shared_config())), SERVERS), local_config(), "break20")
    assert break20.pairs == (Pair("US30", "M45"), Pair("BTCUSD", "M45")) and break20.function is trend_module.bias_break and break20.params == {"lookback": 20}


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
    assert job.strategies["ma_cross"].profiles[0].max_shift_bars == 3 and job.strategies["ma_cross"].profiles[0].validity_seconds == 600


def test_build_decision_job_nhieu_chien_luoc_moi_chien_luoc_mot_khung_trigger_va_yeu_to_rieng() -> None:
    job = configuration.build_decision_job(configuration.parse_plan(with_combo(shared_config()), SERVERS), local_config())
    assert [(r.strategy, r.symbol, r.trigger_tf) for r in job.registrations] == [
        ("ma_cross", "US30", "M10"), ("ma_cross", "BTCUSD", "M10"), ("combo", "US30", "M30"), ("combo", "BTCUSD", "M30"),
    ]
    combo = job.registrations[3]
    assert [(ref.name, ref.timeframe) for ref in combo.refs] == [("macd", "H1")]
    assert job.routes[Pair("BTCUSD", "H1", "MACD")] == (combo,) and job.routes[Pair("BTCUSD", "M30", "COMBO")] == (combo,) and job.routes[Pair("BTCUSD", "M30")] == (combo,)
    assert job.strategies["combo"].profiles[0].order_type == "STOP" and job.strategies["ma_cross"].profiles[0].order_type == "MARKET"


def test_ten_tien_trinh_trong_log() -> None:
    assert configuration._lane_name("runner", "ma_cross") == "runner_ma_cross" and configuration._lane_name("publisher") == "publisher"


def test_hieu_luc_khai_bang_so_nen_thi_theo_do_dai_khung_trigger_con_khai_bang_giay_thi_giu_nguyen() -> None:
    plan = configuration.parse_plan(with_combo(shared_config()), SERVERS)
    assert plan.strategies["combo"].profiles[0].trigger == "M30" and plan.strategies["combo"].profiles[0].validity_seconds == 3 * 1800  # 3 nến M30 = 90 phút
    assert plan.strategies["ma_cross"].profiles[0].validity_seconds == 600  # khai bằng giây: giữ nguyên
    for trigger, seconds in (("M45", 3 * 2700), ("H1", 3 * 3600), ("H2", 3 * 7200)):
        config = with_combo(shared_config())
        config["strategies"]["combo"]["trigger"] = trigger
        config["strategies"]["combo"]["trend"] = {"macd": trigger}
        assert configuration.parse_plan(config, SERVERS).strategies["combo"].profiles[0].validity_seconds == seconds  # 3 nến của chính khung trigger


def test_hieu_luc_phai_khai_dung_mot_trong_hai_cach_va_la_so_nguyen_duong() -> None:
    both = with_combo(shared_config())
    both["strategies"]["combo"]["validity_seconds"] = 1800
    with pytest.raises(ValueError, match="both validity_seconds and validity_bars"):
        configuration.parse_plan(both, SERVERS)
    neither = with_combo(shared_config())
    del neither["strategies"]["combo"]["validity_bars"]
    with pytest.raises(KeyError, match=r"validity_seconds' hoặc"):
        configuration.parse_plan(neither, SERVERS)
    for bad in (0, -1, 1.5, True):
        config = with_combo(shared_config())
        config["strategies"]["combo"]["validity_bars"] = bad
        with pytest.raises(ValueError, match=r"validity_bars.*integer >= 1"):
            configuration.parse_plan(config, SERVERS)


# =============================================================================
# 6. Cụm ``warmup``: hằng số từng chỉ báo, mức cần của từng module (đo bằng cách chạy thử), cửa sổ đọc nến của runner và publisher.
# =============================================================================


def _need(**overrides: dict) -> configuration.Warmup:
    """``Warmup`` đọc từ cụm ``warmup`` của config thử (snapshot 500, nguồn giữ 1200), có thể đè từng chỉ báo."""
    config = shared_config()
    config["warmup"].update(overrides)
    return configuration._warmup(config, 500, 1200)


def test_need_tinh_theo_he_so_nhan_chu_ky_cong_extra() -> None:
    warmup = _need()
    assert warmup.need("sma", 34) == 34 and warmup.need("ema", 34) == 170 and warmup.need("atr", 5) == 100
    assert warmup.need("macd_hist", 25 + 5) == 150 and warmup.need("prior_high", 100) == 101 and warmup.need("prior_low", 100) == 101
    assert warmup.need("last_break") == 150 and warmup.need("alternating") == 150  # khối trạng thái: số nến cố định, không có chu kỳ
    with pytest.raises(ValueError, match="not an indicator of the warmup cluster"):
        warmup.need("khong_co", 3)


@pytest.mark.parametrize(
    ("bad", "error", "message"),
    [
        ({"sma": {"factor": 1}}, ValueError, "exactly the keys factor and extra"),
        ({"sma": {"factor": 1, "extra": 0, "window": 800}}, ValueError, "exactly the keys factor and extra"),
        ({"sma": {"factor": -1, "extra": 0}}, ValueError, r"warmup\.sma\.factor.*integer >= 0"),
        ({"sma": {"factor": 1.5, "extra": 0}}, ValueError, r"warmup\.sma\.factor.*integer >= 0"),
        ({"sma": {"factor": True, "extra": 0}}, ValueError, r"warmup\.sma\.factor.*integer >= 0"),
        ({"sma": {"window": 900}}, ValueError, "exactly the keys factor and extra"),  # dạng window đã bỏ (26/11)
        ({"sma": 5}, TypeError, "must be a mapping"),
    ],
)
def test_cum_warmup_sai_thi_tu_choi(bad: dict, error: type[Exception], message: str) -> None:
    config = shared_config()
    config["warmup"].update(bad)
    with pytest.raises(error, match=message):
        configuration.parse_plan(config, SERVERS)


def test_cum_warmup_thieu_hoac_thua_chi_bao_thi_tu_choi() -> None:
    missing = shared_config()
    del missing["warmup"]["last_break"]
    with pytest.raises(KeyError, match=r"warmup\.last_break"):
        configuration.parse_plan(missing, SERVERS)
    no_cluster = shared_config()
    del no_cluster["warmup"]
    with pytest.raises(KeyError, match="thiếu 'warmup'"):
        configuration.parse_plan(no_cluster, SERVERS)
    extra = shared_config()
    extra["warmup"]["rsi"] = {"factor": 10, "extra": 0}
    with pytest.raises(ValueError, match="unknown indicators: rsi"):
        configuration.parse_plan(extra, SERVERS)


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
    result = configuration.parse_plan(with_break20(with_combo(shared_config())), SERVERS)
    assert {name: factor.warmup_bars for name, factor in result.trends.items()} == {"macd": 150, "sma20": 20, "break20": 171}
    assert {name: strategy.warmup_bars for name, strategy in result.strategies.items()} == {"ma_cross": 150, "combo": 300}
    assert all(profile.atr_warmup_bars == 100 for strategy in result.strategies.values() for profile in strategy.profiles)  # ATR(5): 20 x 5, vì atr được làm tròn rồi OE dùng tính volume
    local = local_config()
    windows = {name: configuration.build_module_job(result, local, name).source["snapshot_bars"] for name in ("ma_cross", "combo", "macd", "sma20", "break20")}
    assert windows == {"ma_cross": 650, "combo": 800, "macd": 650, "sma20": 520, "break20": 671}  # mỗi runner đọc đúng cửa sổ ghi 500 cộng warm-up của CHÍNH module
    assert configuration.build_decision_job(result, local).candle_source["snapshot_bars"] == 600  # publisher: nến khung trigger cho ATR


def test_module_can_nhieu_nen_hon_nguon_giu_thi_config_bi_tu_choi_va_chi_ra_module_do() -> None:
    config = shared_config()
    config["warmup"]["macd_hist"] = {"factor": 40, "extra": 0}  # 40 x (25 + 5) = 1200 nến warm-up + 500 cửa sổ ghi > 1200
    with pytest.raises(ValueError, match=r"'trends\.macd' needs 1200 warm-up candles, so 1700 candles"):
        configuration.parse_plan(config, SERVERS)
    config = shared_config()
    config["warmup"]["atr"] = {"factor": 200, "extra": 0}  # ATR(5): 1000 nến warm-up
    with pytest.raises(ValueError, match=r"strategies\.ma_cross\.profiles\.default\.atr_period' needs 1000 warm-up candles"):
        configuration.parse_plan(config, SERVERS)
    config = with_combo(shared_config())
    config["warmup"]["alternating"] = {"factor": 0, "extra": 800}  # combo: 150 + 800 nến warm-up
    with pytest.raises(ValueError, match=r"strategies\.combo\.params' needs 950 warm-up candles"):
        configuration.parse_plan(config, SERVERS)


def test_lookback_bars_la_so_nen_doi_cong_so_nen_con_hieu_luc_sau_nen_phat() -> None:
    result = configuration.parse_plan(with_combo(shared_config()), SERVERS)
    ma_cross, combo = result.strategies["ma_cross"].profiles[0], result.strategies["combo"].profiles[0]
    assert configuration._lookback_bars(ma_cross, configuration.timeframe_duration("M10")) == 3  # dời 3, hiệu lực 600 giây = đúng 1 nến M10: không xét lại thêm
    assert configuration._lookback_bars(combo, configuration.timeframe_duration("M30")) == 2  # không dời, hiệu lực 3 nến M30 (5400 giây): xét lại thêm 2 nến sau nến phát


# =============================================================================
# 7. Profile: MỘT chiến lược, nhiều cách chạy (khung trigger, symbol, dời, hiệu lực, yếu tố trend riêng từng profile).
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


def test_chien_luoc_co_profiles_moi_profile_ke_thua_phan_chung_va_chi_khai_phan_khac() -> None:
    ma_cross = configuration.parse_plan(_profiles_config(), SERVERS).strategies["ma_cross"]
    assert [(profile.name, profile.trigger, profile.trends) for profile in ma_cross.profiles] == [
        ("m10", "M10", (("macd", "M30"), ("sma20", "M30"))), ("m20", "M20", (("macd", "M45"), ("sma20", "M45"))),
    ]
    assert all(profile.symbols == ("US30", "BTCUSD") and (profile.atr_period, profile.max_shift_bars, profile.validity_seconds, profile.order_type) == (5, 3, 300, "MARKET") for profile in ma_cross.profiles)
    assert ma_cross.params == {"fast_ma": 13, "slow_ma": 34, "macd_fast": 5, "macd_slow": 25, "macd_signal": 5} and ma_cross.warmup_bars == 150  # hàm, tham số và warm-up dùng chung
    assert ma_cross.profile_for("US30", "M20").name == "m20" and ma_cross.profile_for("BTCUSD", "M10").name == "m10"
    for symbol, trigger in (("US30", "M30"), ("EURUSD", "M10")):
        with pytest.raises(KeyError, match="no profile runs"):
            ma_cross.profile_for(symbol, trigger)


def test_profile_ghi_de_tung_truong_cua_phan_chung_va_hieu_luc_khai_bang_cach_nao_thi_bo_cach_kia_cua_phan_chung() -> None:
    config = _profiles_config()
    config["strategies"]["ma_cross"]["profiles"]["m20"].update({"symbols": ["btcusd"], "max_shift_bars": 2, "atr_period": 7, "order_type": "stop", "validity_bars": 1})
    m10, m20 = configuration.parse_plan(config, SERVERS).strategies["ma_cross"].profiles
    assert (m10.symbols, m10.max_shift_bars, m10.atr_period, m10.order_type, m10.validity_seconds) == (("US30", "BTCUSD"), 3, 5, "MARKET", 300)
    assert (m20.symbols, m20.max_shift_bars, m20.atr_period, m20.order_type, m20.validity_seconds) == (("BTCUSD",), 2, 7, "STOP", 1200)  # 1 nến M20; validity_seconds chung bị bỏ, không báo khai cả hai
    config = _profiles_config()
    block = config["strategies"]["ma_cross"]
    del block["validity_seconds"]
    block["validity_bars"] = 2
    block["profiles"]["m10"]["validity_seconds"] = 450
    m10, m20 = configuration.parse_plan(config, SERVERS).strategies["ma_cross"].profiles
    assert (m10.validity_seconds, m20.validity_seconds) == (450, 2400)  # m10 khai bằng giây, m20 kế thừa 2 nến M20


@pytest.mark.parametrize(
    ("change", "error", "match"),
    [
        (lambda profiles, block: profiles["m10"].update(file="combo_strategy"), ValueError, r"strategies\.ma_cross\.profiles\.m10\.file': 'file' is shared by every profile"),
        (lambda profiles, block: profiles["m20"].update(params={"fast_ma": 21}), ValueError, r"strategies\.ma_cross\.profiles\.m20\.params': 'params' is shared"),
        (lambda profiles, block: profiles["m20"].update(validty_seconds=60), ValueError, r"strategies\.ma_cross\.profiles\.m20' has unknown keys: validty_seconds"),
        (lambda profiles, block: block.update(max_shift_bar=2), ValueError, r"'strategies\.ma_cross' has unknown keys: max_shift_bar"),
        (lambda profiles, block: block.update(profiles={}), TypeError, r"strategies\.ma_cross\.profiles' must map profile name"),
        (lambda profiles, block: profiles.update(m10=5), TypeError, r"strategies\.ma_cross\.profiles\.m10' must be a mapping"),
        (lambda profiles, block: profiles["m20"].pop("trigger"), KeyError, r"thiếu 'strategies\.ma_cross\.profiles\.m20\.trigger'"),
        (lambda profiles, block: profiles["m20"].update(trigger="M7"), ValueError, r"profiles\.m20\.trigger' is M7, which is not in redis\.candles\.timeframes"),
        (lambda profiles, block: profiles.update({"M30": {"trigger": "M30", "trend": {"macd": "H1"}}}), ValueError, "a name uses lowercase letters"),
        (lambda profiles, block: profiles["m20"].update(trend={"macd": "M10"}), ValueError, "strategy ma_cross.m20: trend macd on M10 is smaller than trigger timeframe M20"),
        (lambda profiles, block: profiles["m20"].update(trigger="M10", trend={"macd": "M30"}), ValueError, r"profiles 'ma_cross.m10' and 'ma_cross.m20' both run US30 on M10: each \(strategy, symbol, trigger timeframe\) needs exactly one profile.*L_CHANNEL_MACROSS_US30_M10"),
        (lambda profiles, block: profiles["m20"].update(validity_seconds=300, validity_bars=1), ValueError, "declares both validity_seconds and validity_bars"),  # profile khai cả hai cách (chỉ khai một cách thì đè phần chung)
    ],
)
def test_profile_sai_thi_config_bi_tu_choi_va_nen_dung_duong_dan(change, error, match) -> None:
    config = _profiles_config()
    block = config["strategies"]["ma_cross"]
    change(block["profiles"], block)
    with pytest.raises(error, match=match):
        configuration.parse_plan(config, SERVERS)


def test_hai_profile_cung_khung_trigger_duoc_neu_symbol_tach_roi_va_chien_luoc_khac_chay_chung_duoc() -> None:
    config = _profiles_config()
    config["strategies"]["ma_cross"]["profiles"] = {
        "us": {"trigger": "M10", "symbols": ["US30"], "trend": {"macd": "M30", "sma20": "M30"}},
        "btc": {"trigger": "M10", "symbols": ["BTCUSD"], "trend": {"macd": "M45", "sma20": "M45"}},
    }
    ma_cross = configuration.parse_plan(config, SERVERS).strategies["ma_cross"]
    assert ma_cross.profile_for("US30", "M10").name == "us" and ma_cross.profile_for("BTCUSD", "M10").name == "btc"
    config = with_combo(_profiles_config())
    config["strategies"]["ma_cross"]["profiles"]["m30"] = {"trigger": "M30", "trend": {"macd": "H1", "sma20": "H1"}}  # Combo đã chạy mọi symbol ở M30: chiến lược khác nhau nên key tín hiệu cuối khác nhau, được chạy chung
    both = configuration.parse_plan(config, SERVERS)
    assert both.strategies["ma_cross"].profile_for("US30", "M30").name == "m30" and both.strategies["combo"].profile_for("US30", "M30").name == "default"


def test_yeu_to_chi_duoc_mot_profile_tham_chieu_van_la_yeu_to_dang_dung() -> None:
    config = _profiles_config()
    config["trends"]["break20"] = {"type": "break", "lookback": 20}
    config["strategies"]["ma_cross"]["profiles"]["m20"]["trend"] = {"macd": "M45", "break20": "M45"}  # sma20 vẫn còn m10 dùng; break20 chỉ m20 dùng
    result = configuration.parse_plan(config, SERVERS)
    assert {pair.timeframe for pair in configuration.build_module_job(result, local_config(), "break20").pairs} == {"M45"}
    config["strategies"]["ma_cross"]["profiles"]["m20"]["trend"] = {"macd": "M45"}
    config["strategies"]["ma_cross"]["profiles"]["m10"]["trend"] = {"macd": "M30"}  # không profile nào còn dùng sma20
    with pytest.raises(ValueError, match="trends declared but referenced by no strategy: sma20, break20"):
        configuration.parse_plan(config, SERVERS)


def test_runner_cua_chien_luoc_chay_moi_khung_trigger_cua_cac_profile_va_runner_trend_chay_moi_khung_duoc_tham_chieu() -> None:
    result = configuration.parse_plan(_profiles_config(), SERVERS)
    local = local_config()
    job = configuration.build_module_job(result, local, "ma_cross")
    assert set(job.pairs) == {Pair(symbol, frame) for symbol in ("US30", "BTCUSD") for frame in ("M10", "M20")}
    assert job.lengths == {"M10": pd.Timedelta(minutes=10), "M20": pd.Timedelta(minutes=20)} and job.retention == {"M10": 2 * 500 * 600 + 3 * 86400, "M20": 2 * 500 * 1200 + 3 * 86400}
    assert job.warmup_bars == 150 and job.source["snapshot_bars"] == 650  # một cửa sổ đọc nến cho mọi khung của runner
    for module in ("macd", "sma20"):
        trend_job = configuration.build_module_job(result, local, module)
        assert set(trend_job.pairs) == {Pair(symbol, frame) for symbol in ("US30", "BTCUSD") for frame in ("M30", "M45")}


def test_publisher_dang_ky_mot_o_cho_moi_symbol_moi_profile_va_cung_ten_ket_qua_cho_ca_hai_khung() -> None:
    job = configuration.build_decision_job(configuration.parse_plan(_profiles_config(), SERVERS), local_config())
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


def test_lookback_cua_moi_profile_tinh_theo_khung_trigger_va_hieu_luc_cua_chinh_profile_do() -> None:
    config = _profiles_config()
    config["strategies"]["ma_cross"]["profiles"]["m20"]["validity_bars"] = 3  # 3 nến M20 = 3600 giây
    m10, m20 = configuration.parse_plan(config, SERVERS).strategies["ma_cross"].profiles
    assert configuration._lookback_bars(m10, configuration.timeframe_duration("M10")) == 3  # dời 3, hiệu lực 300 giây chưa tới 1 nến M10: không xét lại thêm
    assert configuration._lookback_bars(m20, configuration.timeframe_duration("M20")) == 5  # dời 3 + 2 nến còn hiệu lực sau nến phát


# =============================================================================
# 8. ``trend_wait_seconds``: hạn chờ nến trend của một tín hiệu thô (khoá bắt buộc, khai ở mức chiến lược hoặc từng profile, phải ngắn hơn hiệu lực).
# =============================================================================


def test_trend_wait_seconds_vao_profile_va_profile_ghi_de_duoc_phan_chung() -> None:
    result = configuration.parse_plan(with_combo(shared_config()), SERVERS)
    assert result.strategies["ma_cross"].profiles[0].trend_wait_seconds == 30 and result.strategies["combo"].profiles[0].trend_wait_seconds == 30
    config = _profiles_config()
    config["strategies"]["ma_cross"]["profiles"]["m20"]["trend_wait_seconds"] = 45
    m10, m20 = configuration.parse_plan(config, SERVERS).strategies["ma_cross"].profiles
    assert (m10.trend_wait_seconds, m20.trend_wait_seconds) == (30, 45)  # m10 kế thừa phần chung, m20 ghi đè


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (0, r"strategies\.ma_cross\.profiles\.default\.trend_wait_seconds' must be an integer >= 1"),
        (-30, r"must be an integer >= 1"),
        (True, r"must be an integer >= 1"),
        (30.5, r"must be an integer >= 1"),
        ("30", r"must be an integer >= 1"),
        (600, r"trend_wait_seconds' \(600\) must be shorter than the signal validity \(600 s\)"),
        (900, r"must be shorter than the signal validity"),
    ],
)
def test_trend_wait_seconds_sai_thi_tu_choi(value: object, message: str) -> None:
    config = shared_config()
    config["strategies"]["ma_cross"]["trend_wait_seconds"] = value
    with pytest.raises(ValueError, match=message):
        configuration.parse_plan(config, SERVERS)
    config["strategies"]["ma_cross"]["trend_wait_seconds"] = 599  # sát hiệu lực 600 giây: ngắn hơn một giây vẫn nhận
    assert configuration.parse_plan(config, SERVERS).strategies["ma_cross"].profiles[0].trend_wait_seconds == 599


def test_trend_wait_seconds_so_voi_hieu_luc_cua_chinh_profile_do_ke_ca_khi_hieu_luc_khai_bang_so_nen() -> None:
    config = with_combo(shared_config())
    config["strategies"]["combo"]["trend_wait_seconds"] = 5400  # đúng bằng 3 nến M30
    with pytest.raises(ValueError, match=r"strategies\.combo\.profiles\.default\.trend_wait_seconds' \(5400\) must be shorter than the signal validity \(5400 s\)"):
        configuration.parse_plan(config, SERVERS)
    config = _profiles_config()
    config["strategies"]["ma_cross"]["profiles"]["m20"]["validity_seconds"] = 20  # hiệu lực riêng của m20 ngắn hơn hạn chờ chung 30 giây
    with pytest.raises(ValueError, match=r"profiles\.m20\.trend_wait_seconds' \(30\) must be shorter than the signal validity \(20 s\)"):
        configuration.parse_plan(config, SERVERS)


def test_trend_wait_seconds_go_sai_ten_o_profile_hoac_o_phan_chung_thi_bi_tu_choi() -> None:
    config = _profiles_config()
    config["strategies"]["ma_cross"]["profiles"]["m20"]["trend_wait_second"] = 60
    with pytest.raises(ValueError, match=r"strategies\.ma_cross\.profiles\.m20' has unknown keys: trend_wait_second"):
        configuration.parse_plan(config, SERVERS)
    config = _profiles_config()
    config["strategies"]["ma_cross"]["trend_wait_second"] = 60
    with pytest.raises(ValueError, match=r"'strategies\.ma_cross' has unknown keys: trend_wait_second"):
        configuration.parse_plan(config, SERVERS)


def test_trading_hours_dung_thi_thanh_nguon_lich_va_quy_chuan_cua_publisher() -> None:
    result = configuration.parse_plan(shared_config(), SERVERS)
    assert result.trading_hours.source == {"host": "127.0.0.1", "port": 6380, "password": "mat-khau-de", "db": 3, "key_prefix": "L_SCHEDULE"}
    rule = result.trading_hours.rule
    assert (rule.open_margin, rule.close_margin, rule.max_age, rule.enforce) == (timedelta(hours=1), timedelta(hours=1), timedelta(days=7), False)
    job = configuration.build_decision_job(result, configuration._bootstrap({"redis": {"servers": SERVERS, "store": STORE}}))
    assert job.hour_rule is rule and job.schedule_source["db"] == 3 and job.schedule_source["key_prefix"] == "L_SCHEDULE" and "socket_timeout" in job.schedule_source



def test_order_type_cua_chien_luoc_phai_nam_trong_order_types_cua_output() -> None:
    config = shared_config()
    config["redis"]["output"]["order_types"] = ["MARKET"]
    config["strategies"]["ma_cross"]["order_type"] = "STOP"
    with pytest.raises(ValueError, match=r"order_type' must be one of redis.output.order_types \(MARKET\), got 'STOP'"):
        configuration.parse_plan(config, SERVERS)
    config["strategies"]["ma_cross"]["order_type"] = "MARKET"
    assert configuration.parse_plan(config, SERVERS).output["order_types"] == ("MARKET",)


def test_bang_ma_chieu_lenh_va_ten_key_doi_o_config_la_doi_o_ket_qua_khong_sua_ma() -> None:
    config = shared_config()
    config["redis"]["output"]["side_codes"] = {"BUY": 7, "SELL": 9}
    config["redis"]["output"]["keys"] = {"trend_result": "T_RES", "strategy_signal": "S_RAW", "final_signal": "F_SIG"}
    output = configuration.parse_plan(config, SERVERS).output
    assert output["side_codes"] == {"BUY": 7, "SELL": 9} and (output["trend_prefix"], output["strategy_prefix"], output["signal_prefix"]) == ("T_RES", "S_RAW", "F_SIG")
