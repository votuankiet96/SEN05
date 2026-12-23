"""Bước 2d: lệnh quản trị config (xem, liệt kê, sửa, chép, xuất, dọn hàng cũ) và công cụ chuyển yaml (F4). B7.

Chạy trên ``redis-server`` TẠM của ``temp_redis``; không chạm Redis của de8 và không đọc yaml thật.
"""

from __future__ import annotations

import copy
import stat
from pathlib import Path

import pandas as pd
import pytest
import yaml
from engine_support import SERVERS, STORE, shared_config, with_combo
from test_config_store import PREFIX, doc, local_for, put

from de.src import configuration, main, migrate_config
from de.src import redis_connector as rc
from de.src.data_engine import Pair
from de.src.util import ModuleWriter, bias_rows

TRIGGER = "TRIGGER:MACROSS_US30_M10"


def seeded(client):
    put(client, doc())
    return local_for(client)


def snapshot_of(client) -> dict:
    return {key: (client.hgetall(key) if client.type(key) == "hash" else client.lrange(key, 0, -1)) for key in client.keys("*")}


def test_B7_list_va_show_khong_lo_bi_mat(temp_redis, capsys: pytest.CaptureFixture[str]) -> None:
    seeded(temp_redis)
    lines = configuration.config_list(temp_redis, PREFIX)
    assert lines[0].startswith("version=1 ") and any(line.startswith(f"{TRIGGER}  changed_at=") for line in lines)
    shown = configuration.config_show(temp_redis, PREFIX, TRIGGER)
    assert "type=ma_cross" in shown and any(line.startswith("_changed_at=") for line in shown)
    assert configuration.config_show(temp_redis, PREFIX, TRIGGER, "type") == ["type=ma_cross"]
    for bad in (("TRIGGER:NOPE_US30_M10", None), (TRIGGER, "no_such_field")):
        with pytest.raises(configuration.ConfigRefused):
            configuration.config_show(temp_redis, PREFIX, *bad)
    text = "\n".join(lines + shown + configuration.config_show(temp_redis, PREFIX, "GLOBAL:OUTPUT"))
    assert "password" not in text.lower()


def test_B7_set_hai_field_mot_lan_mot_thay_doi_trong_changed_va_log_giu_gia_tri_cu(temp_redis) -> None:
    local = seeded(temp_redis)
    old = {name: temp_redis.hget(f"{PREFIX}:{TRIGGER}", name) for name in ("fast_ma", "slow_ma")}
    result = configuration.config_set(temp_redis, local, TRIGGER, ["slow_ma=60", "fast_ma=12"])
    assert result[0].startswith(f"version=2 {TRIGGER}")
    changed = temp_redis.hgetall(rc.changed_key(PREFIX))
    assert changed["_version"] == "2" and changed[TRIGGER] == "2"
    assert {label for label, value in changed.items() if value == "2"} == {"_version", TRIGGER}  # đúng MỘT cụm đổi
    log = [line for line in temp_redis.lrange(f"{PREFIX}:LOG", 0, -1) if line.startswith("2|")]
    assert len(log) == 2 and {line.split("|")[3]: line.split("|")[4:] for line in log} == {"slow_ma": [old["slow_ma"], "60"], "fast_ma": [old["fast_ma"], "12"]}
    assert temp_redis.hget(f"{PREFIX}:{TRIGGER}", "slow_ma") == "60"


def test_B7_set_sai_thi_khong_ghi_gi(temp_redis) -> None:
    local = seeded(temp_redis)
    before = snapshot_of(temp_redis)
    for label, items in ((TRIGGER, ["fast_ma=99"]), (TRIGGER, ["slow_ma"]), (TRIGGER, ["_changed_at=1"]), ("TRIGGER:NOPE_US30_M10", ["fast_ma=1"]), (TRIGGER, ["fast_ma=5", "slow_ma=banana"])):
        with pytest.raises((configuration.ConfigRefused, ValueError, TypeError, KeyError)):
            configuration.config_set(temp_redis, local, label, items)
    assert snapshot_of(temp_redis) == before


def test_B7_set_gia_tri_khong_doi_thi_khong_ghi(temp_redis) -> None:
    local = seeded(temp_redis)
    before = snapshot_of(temp_redis)
    current = temp_redis.hget(f"{PREFIX}:{TRIGGER}", "fast_ma")
    assert "no change" in configuration.config_set(temp_redis, local, TRIGGER, [f"fast_ma={current}"])[0]
    assert snapshot_of(temp_redis) == before


@pytest.mark.parametrize("yes", [False, True])
def test_B7_truong_lanh_bi_tu_choi_ke_ca_co_yes(temp_redis, yes: bool) -> None:
    local = seeded(temp_redis)
    before = snapshot_of(temp_redis)
    with pytest.raises(configuration.ConfigRefused, match=r"GLOBAL:OUTPUT\.key_raw.*--load-config .*--replace"):
        configuration.config_set(temp_redis, local, "GLOBAL:OUTPUT", ["key_raw=L_X"], yes=yes)
    with pytest.raises(configuration.ConfigRefused, match=r"GLOBAL:CANDLES\.symbols"):
        configuration.config_set(temp_redis, local, "GLOBAL:CANDLES", ["symbols=[\"US30\"]"], yes=yes)
    with pytest.raises(configuration.ConfigRefused, match=r"GLOBAL:TRADING_HOURS\.key_prefix"):
        configuration.config_set(temp_redis, local, "GLOBAL:TRADING_HOURS", ["key_prefix=L_OTHER"], yes=yes)
    assert snapshot_of(temp_redis) == before


def test_B7_sua_rong_can_yes_va_noi_ro_hau_qua(temp_redis) -> None:
    local = seeded(temp_redis)
    field = next(name for name in sorted(temp_redis.hkeys(f"{PREFIX}:GLOBAL:WARMUP")) if not name.startswith("_") and name.endswith("_extra"))
    value = int(temp_redis.hget(f"{PREFIX}:GLOBAL:WARMUP", field)) + 1
    before = snapshot_of(temp_redis)
    with pytest.raises(configuration.ConfigRefused, match=r"wide edit.*pairs.*--yes"):
        configuration.config_set(temp_redis, local, "GLOBAL:WARMUP", [f"{field}={value}"])
    assert snapshot_of(temp_redis) == before
    result = configuration.config_set(temp_redis, local, "GLOBAL:WARMUP", [f"{field}={value}"], yes=True)
    assert result[0].startswith("version=2 GLOBAL:WARMUP") and temp_redis.hget(f"{PREFIX}:GLOBAL:WARMUP", field) == str(value)


def test_B7_chep_cum_deploy_doi_theo_id_moi_va_kiem_tra_ket_qua(temp_redis) -> None:
    local = seeded(temp_redis)
    new_id = "MACROSS_US30_M30"
    before = snapshot_of(temp_redis)
    for source, target in ((TRIGGER, f"TRIGGER:{new_id}"), ("DEPLOY:MACROSS_US30_M10", "DEPLOY:MACROSS_US30_M10"), ("DEPLOY:MACROSS_US30_M10", f"MODULE:{new_id}"), ("GLOBAL:LIVE", "GLOBAL:LIVE2"), ("TRIGGER:NOPE_US30_M10", f"TRIGGER:{new_id}"), (TRIGGER, "TRIGGER:bad id")):
        with pytest.raises(configuration.ConfigRefused):
            configuration.config_copy(temp_redis, local, source, target)
    assert snapshot_of(temp_redis) == before
    result = configuration.config_copy(temp_redis, local, "DEPLOY:MACROSS_US30_M10", f"DEPLOY:{new_id}")
    assert f"TRIGGER:{new_id}" in result[0] and temp_redis.hget(f"{PREFIX}:DEPLOY:{new_id}", "trigger") == f"TRIGGER:{new_id}"
    assert temp_redis.hget(f"{PREFIX}:TRIGGER:{new_id}", "type") == "ma_cross" and rc.read_version(temp_redis, PREFIX) == 2  # trigger + deploy cùng MỘT lần ghi
    assert "_changed_at" in temp_redis.hgetall(f"{PREFIX}:DEPLOY:{new_id}")
    assert Pair("US30", "M30", "MACROSS") in configuration.fetch_plan(local, client=temp_redis)[1].cfgs


def test_B7_export_nap_lai_duoc_va_khong_co_bi_mat(temp_redis, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    local = seeded(temp_redis)
    path = tmp_path / "export.yaml"
    assert configuration.config_export(temp_redis, PREFIX, path)[0].startswith("exported version=1")
    with pytest.raises(configuration.ConfigRefused, match="already exists"):
        configuration.config_export(temp_redis, PREFIX, path)
    text = path.read_text(encoding="utf-8")
    assert "redis" not in yaml.safe_load(text) and "password" not in text.lower() and "_changed_at" not in text
    before = configuration.fetch_plan(local, client=temp_redis)[1].cfgs
    assert yaml.safe_load(text) == doc()
    assert configuration.parse_plan(yaml.safe_load(text), SERVERS).cfgs == before
    monkeypatch.setattr(configuration, "load_bootstrap", lambda: local)  # file xuất không có phần redis: servers lấy từ bootstrap (ở đây là của test, không phải yaml thật)
    assert configuration.load_config(path, replace=True, client=temp_redis) == 2  # nạp lại THẬT lên Redis
    version, again = configuration.fetch_plan(local, client=temp_redis)
    assert version == 2 and again.cfgs == before  # cùng cấu hình thì cùng dấu vân tay
    stored = rc.read_clusters(temp_redis, PREFIX)[1]
    assert {label: {key: value for key, value in fields.items() if not key.startswith("_")} for label, fields in stored.items()} == configuration.doc_to_clusters(doc())


def _stale_rows(client, plan, cfg: str, count: int) -> None:
    writer = ModuleWriter(host="x", port=1, password="", db=0, key_prefix=plan.output["trend_prefix"], retention_max_entries=1000, client=client)
    table = pd.DataFrame({"bartime": pd.date_range("2026-11-03 00:00", periods=count, freq="30min").astype("datetime64[us]"), "trend_bias": [1] * count})
    rows = bias_rows(table, pd.Timedelta(minutes=30))
    writer.write(module="macd", symbol="US30", timeframe="M30", rows=rows, retention_seconds=10**6, keep_from="2000-01-01 00:00:00", cfg=cfg)


def test_B7_purge_stale_dry_run_khong_xoa_roi_xoa_that_va_chay_lai_la_khong(temp_redis) -> None:
    local = seeded(temp_redis)
    plan = configuration.fetch_plan(local, client=temp_redis)[1]
    _stale_rows(temp_redis, plan, "deadbeefdeadbeef", 4)
    before = snapshot_of(temp_redis)
    dry = configuration.purge_stale_rows(temp_redis, plan, temp_redis, dry_run=True)
    assert dry[0].endswith("stale=4") and dry[-1] == "would delete 4 stale rows in 1 keys"
    assert snapshot_of(temp_redis) == before  # đếm, không xoá
    assert configuration.purge_stale_rows(temp_redis, plan, temp_redis, dry_run=False)[-1] == "deleted 4 stale rows in 1 keys"
    assert configuration.purge_stale_rows(temp_redis, plan, temp_redis, dry_run=False) == ["deleted 0 stale rows in 0 keys"]
    assert not [key for key in temp_redis.keys("*") if key.startswith(f"{plan.output['trend_prefix']}_MACD_US30_M30:")]


def test_B7_lenh_qua_main_in_ra_stdout_ma_thoat_dung_va_khong_lo_mat_khau(temp_redis, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    local = seeded(temp_redis)
    secret_local = {**local, "servers": {name: {**block, "password": "SECRET-PW"} for name, block in local["servers"].items()}}
    monkeypatch.setattr(configuration, "load_bootstrap", lambda: secret_local)
    monkeypatch.setattr(configuration, "_store_client", lambda store: temp_redis)
    monkeypatch.setattr(temp_redis, "close", lambda: None)
    assert main.main(["--config-list"]) == 0
    assert main.main(["--config-show", "GLOBAL:OUTPUT"]) == 0
    assert main.main(["--config-set", TRIGGER, "fast_ma=11"]) == 0
    assert main.main(["--config-set", "GLOBAL:OUTPUT", "key_raw=L_X"]) == 1
    assert main.main(["--config-set", "GLOBAL:WARMUP", "sma_extra=1"]) == 1
    captured = capsys.readouterr()
    assert "SECRET-PW" not in captured.out + captured.err and "cold field" in captured.err and "wide edit" in captured.err
    assert "fast_ma=11" in captured.out


@pytest.mark.parametrize(
    "argv",
    [["--config-set", TRIGGER], ["--config-show", "a", "b", "c"], ["--yes", "--config-list"], ["--dry-run", "--config-list"], ["--to", "X", "--config-list"], ["--config-copy", TRIGGER], ["--config-list", "--purge-stale"]],
)
def test_B7_tham_so_sai_bi_tu_choi(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        main.parse_args(argv)


# -- F4: công cụ chuyển yaml ----------------------------------------------------------------------------------------------------------------------------


def test_F4_migrate_cho_ra_yaml_cum_hop_le_giu_redis_va_bo_keep_versions() -> None:
    legacy = with_combo(shared_config())
    legacy["redis"] = {**legacy["redis"], "servers": copy.deepcopy(SERVERS), "store": {**STORE, "keep_versions": 5}}
    migrated = migrate_config.migrate(legacy)
    assert set(migrated["redis"]["store"]) == {"server", "db", "key_prefix"} and migrated["redis"]["servers"] == legacy["redis"]["servers"]
    shared = configuration.shared_config(migrated)
    assert set(shared) == {"global", "triggers", "modules", "deploys"} and set(shared["triggers"]) >= {"MACROSS_US30_M10"}
    assert configuration.parse_plan(shared, migrated["redis"]["servers"]).strategies.keys() == {"combo", "ma_cross"}


def test_F4_cli_ghi_file_quyen_600_khong_in_noi_dung_va_khong_ghi_de(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    legacy = shared_config()
    legacy["redis"] = {**legacy["redis"], "servers": {name: {**block, "password": "SECRET-PW"} for name, block in SERVERS.items()}, "store": dict(STORE)}
    source, target = tmp_path / "old.yaml", tmp_path / "new.yaml"
    source.write_text(yaml.safe_dump(legacy, sort_keys=False), encoding="utf-8")
    assert migrate_config.main([str(source), str(target)]) == 0
    assert stat.S_IMODE(target.stat().st_mode) == 0o600 and "SECRET-PW" in target.read_text(encoding="utf-8")
    assert "SECRET-PW" not in capsys.readouterr().out
    assert migrate_config.main([str(source), str(target)]) == 1  # không ghi đè
    bad = copy.deepcopy(legacy)
    del bad["redis"]["output"]["keys"]
    source.write_text(yaml.safe_dump(bad, sort_keys=False), encoding="utf-8")
    assert migrate_config.main([str(source), str(tmp_path / "other.yaml")]) == 1
    assert not (tmp_path / "other.yaml").exists() and "SECRET-PW" not in capsys.readouterr().err
