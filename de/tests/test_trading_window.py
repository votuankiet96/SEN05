"""Pha 3, bước 3a-1 (TASK-DE-20261223-003): cửa sổ giờ giao dịch UTC cố định và công tắc ``GLOBAL:TRADING_HOURS``. A3, A4, A5, A7, A8, A9.

Công tắc BẬT chỉ xuất hiện trong test này và trong ``test_golden_hours.py`` (đối chứng): mỗi chỗ dùng ``# ON``. Không Redis thật nào ngoài ``temp_redis`` (cổng riêng)."""

from __future__ import annotations

import datetime
import logging
import re
import subprocess
from pathlib import Path

import pandas as pd
import pytest
import yaml
from engine_support import SERVERS, STORE, local_config, parse_legacy, shared_config
from test_config_store import PREFIX, doc, gate_for, local_for, put, set_field
from test_lane import NOW, _decision

from de.src import configuration, main, migrate_config
from de.src.decision_engine import TrendWaits
from de.src.util import SignalWriter

T = pd.Timestamp
LABEL = "GLOBAL:TRADING_HOURS"


def _hours(*, enabled: bool = True, start: str = "00:00", end: str = "21:00", exempt: tuple[str, ...] = ("BTCUSD",)) -> configuration.TradingHours:
    return configuration.TradingHours(enabled, datetime.time.fromisoformat(start), datetime.time.fromisoformat(end), exempt)


# -- A3. Các biên, trên hàm thuần --------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("close", "inside"),
    [
        ("2026-11-16 00:00:00", True),   # đúng start: TRONG
        ("2026-11-16 00:10:00", True),
        ("2026-11-16 20:49:59", True),
        ("2026-11-16 20:50:00", True),   # nến M10 mở 20:40
        ("2026-11-16 20:59:59", True),   # giây cuối của cửa sổ
        ("2026-11-16 21:00:00", False),  # đúng end: NGOÀI (nến M10 mở 20:50)
        ("2026-11-16 21:00:01", False),
        ("2026-11-16 23:50:00", False),
        ("2026-11-17 00:00:00", True),   # nến mở 23:50 đóng nửa đêm: ngày kế, TRONG
        ("2026-11-17 05:00:00", True),
    ],
)
def test_A3_cac_bien_cua_so_mac_dinh(close: str, inside: bool) -> None:
    assert configuration.inside_window(_hours(), "US30", T(close, tz="UTC")) is inside  # ON
    assert configuration.inside_window(_hours(), "US30", T(close)) is inside  # naive được hiểu là UTC


def test_A3_gio_o_mui_gio_khac_duoc_doi_sang_utc_truoc_khi_so() -> None:
    assert configuration.inside_window(_hours(), "US30", T("2026-11-16 21:30:00", tz="Asia/Ho_Chi_Minh")) is True  # 14:30 UTC  # ON
    assert configuration.inside_window(_hours(), "US30", T("2026-11-17 04:00:00", tz="Asia/Ho_Chi_Minh")) is False  # 21:00 UTC  # ON


@pytest.mark.parametrize(("close", "inside"), [("2026-11-16 05:59:59", False), ("2026-11-16 06:00:00", True), ("2026-11-16 12:29:59", True), ("2026-11-16 12:30:00", False)])
def test_A3_start_end_doi_sang_gia_tri_khac(close: str, inside: bool) -> None:
    assert configuration.inside_window(_hours(start="06:00", end="12:30"), "US30", T(close)) is inside  # ON


def test_A3_cong_tac_tat_thi_moi_gio_deu_trong_va_danh_sach_mien_rong_thi_btcusd_bi_chan() -> None:
    assert configuration.inside_window(_hours(enabled=False), "US30", T("2026-11-16 23:00")) is True
    assert configuration.inside_window(_hours(), "BTCUSD", T("2026-11-16 23:00")) is True  # ON, miễn
    assert configuration.inside_window(_hours(exempt=()), "BTCUSD", T("2026-11-16 23:00")) is False  # ON, danh sách rỗng
    assert configuration.inside_window(_hours(), "btcusd", T("2026-11-16 23:00")) is True  # tên symbol không phân biệt hoa thường


# -- A4. process_decision với công tắc BẬT -----------------------------------------------------------------------------------------------------


def _decide(symbol: str, hours: configuration.TradingHours, *, bar: str = "2026-11-16 20:50", now_after: int = 14) -> tuple[int, dict]:
    """Một lần quyết định cho ma_cross M10 ở ``symbol`` với nến phát mở ``bar`` (đóng +10 phút); trả (số tín hiệu ghi, các LIST)."""
    from engine_support import FakeClock
    from golden_hours import (  # tái dùng dữ liệu tất định của golden
        _bars,
        _signal,
        _trend,
    )

    job = configuration.build_decision_job(parse_legacy(shared_config(), SERVERS), local_config())
    job = configuration.replace_hours(job, hours) if hasattr(configuration, "replace_hours") else _with_hours(job, hours)
    registration = next(r for r in job.registrations if r.symbol == symbol and r.strategy == "ma_cross")
    from engine_support import FakeSnapshots, RecordingRedis

    from de.src.data_engine import Pair

    opened, frame = T(bar), configuration.timeframe_duration("M10")
    strategies = FakeSnapshots({Pair(symbol, "M10", "MACROSS"): _signal(opened, frame, 1)})
    trends = FakeSnapshots({Pair(symbol, "M30", configuration.module_token(ref.name)): _trend(opened + frame, configuration.timeframe_duration("M30"), 1) for ref in registration.refs})
    candles = FakeSnapshots({Pair(symbol, "M10"): _bars(opened, frame)})
    client = RecordingRedis(emulate=True)
    writer = SignalWriter(**job.sink, client=client)
    now, clock, waits = (opened + frame + pd.Timedelta(seconds=now_after)).tz_localize("UTC"), FakeClock(), None
    waits = TrendWaits(clock)
    total = configuration.process_decision(job, strategies, trends, candles, writer, registration, now, waits)
    clock.now += 3600.0
    total += configuration.process_decision(job, strategies, trends, candles, writer, registration, now, waits)
    return total, client.lists


def _with_hours(job: configuration.DecisionJob, hours: configuration.TradingHours) -> configuration.DecisionJob:
    from dataclasses import replace

    return replace(job, hours=hours)


def test_A4_btcusd_mien_thi_van_phat_ngoai_cua_so_con_symbol_khac_bi_bo_va_ghi_log(caplog: pytest.LogCaptureFixture) -> None:
    on = _hours()  # ON
    with caplog.at_level(logging.INFO):
        btc, lists = _decide("BTCUSD", on)
        us30, none = _decide("US30", on)
    assert btc == 1 and lists == {"L_CHANNEL_MACROSS_BTCUSD_M10": ["2026-11-16 20:50:00"]}  # nến đóng 21:00:00, NGOÀI cửa sổ nhưng BTCUSD được miễn
    assert us30 == 0 and none == {}
    blocked = [r.getMessage() for r in caplog.records if "event=signal_blocked_trading_hour" in r.getMessage()]
    assert blocked and all("symbol=US30" in line and "close=2026-11-16 21:00:00" in line and "window=00:00-21:00" in line for line in blocked)


def test_A4_nen_dong_20_50_thi_phat_va_nen_dong_21_00_thi_khong() -> None:
    on = _hours(exempt=())  # ON
    assert _decide("US30", on, bar="2026-11-16 20:40")[0] == 1  # đóng 20:50:00
    assert _decide("US30", on, bar="2026-11-16 20:50")[0] == 0  # đóng 21:00:00
    assert _decide("US30", on, bar="2026-11-16 23:50")[0] == 1  # đóng 00:00:00 ngày kế


def test_A4_cong_tac_tat_thi_nen_dong_ngoai_cua_so_van_phat() -> None:
    assert _decide("US30", _hours(enabled=False), bar="2026-11-16 20:50")[0] == 1


def test_A4_tin_hieu_qua_han_khong_bi_ghi_la_bi_chan(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        total, lists = _decide("US30", _hours(exempt=()), bar="2026-11-16 20:50", now_after=5000)  # ON
    assert total == 0 and lists == {} and "signal_blocked_trading_hour" not in caplog.text  # SignalWriter xử lý quá hạn như cũ


# -- A7. Nạp, từ chối bảy trường cũ, trường nóng, runner không đổi -----------------------------------------------------------------------------


def test_A7_cum_moi_nap_duoc_va_khong_truong_nao_lanh() -> None:
    assert LABEL not in configuration.COLD_FIELDS
    plan = parse_legacy(shared_config(trading_hours={"enabled": False, "start": "06:00", "end": "18:30", "exempt_symbols": []}), SERVERS)
    hours = plan.trading_hours
    assert (hours.enabled, hours.start, hours.end, hours.exempt) == (False, datetime.time(6), datetime.time(18, 30), ()) and not any(key.startswith(LABEL) for key in plan.cold)


def test_A7_bay_truong_cu_bi_tu_choi_voi_chi_dan_thay_the() -> None:
    old = {"server": "de", "db": 3, "key_prefix": "L_SCHEDULE", "open_margin_seconds": 3600, "close_margin_seconds": 3600, "max_age_seconds": 604800, "enforce": False}
    document = doc()
    document["global"]["trading_hours"] = old
    with pytest.raises(ValueError, match=r"old field\(s\) server, db, key_prefix, open_margin_seconds, close_margin_seconds, max_age_seconds, enforce.*use enabled, start, end, exempt_symbols"):
        configuration.parse_plan(document, SERVERS)


def test_A7_ten_btcusd_khong_nam_trong_nguon_nen_van_hop_le_va_dong_khoi_dong_ghi_exempt_not_fed(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    config = shared_config(redis={**shared_config()["redis"], "candles": {**shared_config()["redis"]["candles"], "symbols": ["US30"]}})
    plan = parse_legacy(config, SERVERS)
    assert plan.trading_hours.exempt == ("BTCUSD",) and "BTCUSD" not in plan.source.symbols  # mặc định hợp lệ cho config không có BTCUSD
    job = configuration.build_decision_job(plan, local_config())

    class _Gate:
        pass

    gate = _Gate()
    gate.plan = plan
    monkeypatch.setattr(configuration, "keep_connected", lambda connect, run, retry_delay_seconds: None)
    with caplog.at_level(logging.INFO):
        configuration._run_decision_forever(job, gate, None)
    assert "event=trading_hours enabled=false start=00:00 end=21:00 exempt=BTCUSD exempt_not_fed=BTCUSD" in caplog.text


def test_A7_doi_cum_thi_runner_bo_qua_va_chi_publisher_nhan_luat_moi(temp_redis, caplog: pytest.LogCaptureFixture) -> None:
    """P4: sau khi đổi ``GLOBAL:TRADING_HOURS`` mọi runner ghi ``config_reload_skipped`` và không chạy lại gì (``cfg`` của mọi cặp giữ nguyên); chỉ publisher dựng job mới."""
    put(temp_redis, doc())
    ma, macd, publisher = gate_for(temp_redis, "ma_cross"), gate_for(temp_redis, "macd"), gate_for(temp_redis, "publisher")
    for gate in (ma, macd, publisher):
        assert gate.take()[3] is None
    cfgs_before = dict(ma.plan.cfgs)
    set_field(temp_redis, LABEL, "end", "20:00")
    set_field(temp_redis, LABEL, "enabled", True)  # ON
    with caplog.at_level(logging.INFO):
        assert (ma.check(), macd.check(), publisher.check()) == (False, False, True)
    assert caplog.text.count("event=config_reload_skipped") == 2 and "event=config_changed" in caplog.text
    assert ma.plan.cfgs == cfgs_before == macd.plan.cfgs  # không hàng nào bị tính lại
    _, _plan, job, rerun = publisher.take()
    assert rerun == frozenset() and job.hours.enabled is True and job.hours.end == datetime.time(20, 0)


# -- A8. Chặn bật nhầm ---------------------------------------------------------------------------------------------------------------------------


def _snapshot(client) -> dict:
    return {key: (client.hgetall(key) if client.type(key) == "hash" else client.lrange(key, 0, -1)) for key in client.keys("*")}


def test_A8_config_set_bat_cong_tac_thieu_yes_bi_tu_choi_va_khong_ghi_gi(temp_redis) -> None:
    put(temp_redis, doc())
    local, before = local_for(temp_redis), _snapshot(temp_redis)
    with pytest.raises(configuration.ConfigRefused, match=r"GLOBAL:TRADING_HOURS\.enabled=true.*drops every signal.*Owner's D3.*repeat with --yes"):
        configuration.config_set(temp_redis, local, LABEL, ["enabled=true"])  # ON
    assert _snapshot(temp_redis) == before
    lines = configuration.config_set(temp_redis, local, LABEL, ["enabled=true"], yes=True)  # ON
    assert temp_redis.hget(f"{PREFIX}:{LABEL}", "enabled") == "true" and lines[0].startswith("version=")


def test_A8_start_end_exempt_khong_can_yes_khi_cong_tac_tat_va_canh_bao_khi_bat(temp_redis) -> None:
    put(temp_redis, doc())
    local = local_for(temp_redis)
    off = configuration.config_set(temp_redis, local, LABEL, ["start=01:00", "end=20:00", 'exempt_symbols=["BTCUSD","XAUUSD"]'])
    assert not any(line.startswith("warning") for line in off) and temp_redis.hget(f"{PREFIX}:{LABEL}", "exempt_symbols") == '["BTCUSD","XAUUSD"]'
    configuration.config_set(temp_redis, local, LABEL, ["enabled=true"], yes=True)  # ON
    on = configuration.config_set(temp_redis, local, LABEL, ["end=19:00"])
    assert any(line.startswith("warning") and "is ON" in line for line in on)
    with pytest.raises(ValueError, match=r"end.*must be after.*start"):
        configuration.config_set(temp_redis, local, LABEL, ["end=00:30", "start=05:00"])
    configuration.config_set(temp_redis, local, LABEL, ["enabled=false"])  # tắt lại không cần --yes
    assert temp_redis.hget(f"{PREFIX}:{LABEL}", "enabled") == "false"


def _file_with(tmp_path: Path, *, enabled: bool) -> Path:
    legacy = shared_config(trading_hours={"enabled": enabled, "start": "00:00", "end": "21:00", "exempt_symbols": ["BTCUSD"]})
    legacy["redis"] = {**legacy["redis"], "servers": {name: dict(block) for name, block in SERVERS.items()}, "store": dict(STORE)}
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(migrate_config.migrate(legacy)[0], sort_keys=False), encoding="utf-8")
    return path


def test_A8_load_config_file_co_enabled_true_thi_bi_tu_choi_khi_redis_tat_hoac_chua_co(temp_redis, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _file_with(tmp_path, enabled=True)  # ON
    monkeypatch.setattr(configuration, "load_bootstrap", lambda: local_for(temp_redis))
    with pytest.raises(configuration.ConfigRefused, match=r"file sets GLOBAL:TRADING_HOURS enabled=true while Redis has it off or unset.*nothing loaded"):
        configuration.load_config(path, client=temp_redis)
    assert temp_redis.keys("*") == []  # không có gì lên Redis
    put(temp_redis, doc())
    with pytest.raises(configuration.ConfigRefused):
        configuration.load_config(path, replace=True, client=temp_redis)
    assert temp_redis.hget(f"{PREFIX}:{LABEL}", "enabled") == "false"
    configuration.load_config(path, replace=True, yes=True, client=temp_redis)  # ON
    assert temp_redis.hget(f"{PREFIX}:{LABEL}", "enabled") == "true"
    configuration.load_config(path, replace=True, client=temp_redis)  # Redis đã bật sẵn: nạp lại file bật không phải "bật mới"  # ON
    configuration.load_config(_file_with(tmp_path / ".." / tmp_path.name, enabled=False), replace=True, client=temp_redis)  # file tắt: luôn nạp được
    assert temp_redis.hget(f"{PREFIX}:{LABEL}", "enabled") == "false"


def test_A8_main_nhan_yes_cho_load_config_va_tu_choi_o_lenh_khac() -> None:
    with pytest.raises(SystemExit):
        main.main(["--publisher", "--yes"])
    with pytest.raises(SystemExit):
        main.main(["--config-list", "--yes"])


def test_A8_migrate_luon_ghi_false_va_canh_bao_khi_enforce_true(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    legacy = shared_config(trading_hours={"server": "de", "db": 3, "key_prefix": "L_SCHEDULE", "open_margin_seconds": 3600, "close_margin_seconds": 3600, "max_age_seconds": 604800, "enforce": True})
    legacy["redis"] = {**legacy["redis"], "servers": {name: dict(block) for name, block in SERVERS.items()}, "store": dict(STORE)}
    source, target = tmp_path / "old.yaml", tmp_path / "new.yaml"
    source.write_text(yaml.safe_dump(legacy, sort_keys=False), encoding="utf-8")
    assert migrate_config.main([str(source), str(target)]) == 0
    written = yaml.safe_load(target.read_text(encoding="utf-8"))
    assert written["global"]["trading_hours"] == {"enabled": False, "start": "00:00", "end": "21:00", "exempt_symbols": ["BTCUSD"]}
    assert "enforce: true" in capsys.readouterr().err
    source.write_text(yaml.safe_dump({**legacy, "trading_hours": {**legacy["trading_hours"], "enforce": False}}, sort_keys=False), encoding="utf-8")
    assert migrate_config.main([str(source), str(tmp_path / "again.yaml")]) == 0 and "enforce" not in capsys.readouterr().err


def test_A8_migrate_viet_lai_ca_dang_cum_cua_pha_2_chi_o_trading_hours(tmp_path: Path) -> None:
    export = migrate_config.migrate({**shared_config(), "redis": {**shared_config()["redis"], "servers": SERVERS, "store": STORE}})[0]
    export["global"]["trading_hours"] = {"server": "de", "db": 3, "key_prefix": "L_SCHEDULE", "open_margin_seconds": 1, "close_margin_seconds": 1, "max_age_seconds": 1, "enforce": True}
    migrated, warnings = migrate_config.migrate(export)
    assert migrated["global"]["trading_hours"] == migrate_config.DEFAULT_HOURS and len(warnings) == 1
    assert {key: value for key, value in migrated.items() if key != "global"} == {key: value for key, value in export.items() if key != "global"}
    assert {key: value for key, value in migrated["global"].items() if key != "trading_hours"} == {key: value for key, value in export["global"].items() if key != "trading_hours"}


def _tracked(*roots: str) -> list[Path]:
    top = Path(__file__).resolve().parents[2]
    try:
        out = subprocess.run(["git", "ls-files", *roots], cwd=top, capture_output=True, text=True, check=True).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git is not available: the scan reads only git-tracked files and never the working tree")
    return [top / name for name in out]


_ENABLES = re.compile(r"""(enabled:\s*true|"enabled":\s*(true|True)|enabled=True)""")


def _enables_trading_hours(text: str) -> list[int]:
    """Số dòng (từ 1) nơi một khối nhắc ``trading_hours`` / ``TRADING_HOURS`` đặt ``enabled`` thành true trong vòng tám dòng kế; dòng có ``# ON`` (bật có chủ ý trong test) được bỏ qua."""
    lines = text.splitlines()
    found: list[int] = []
    for index, line in enumerate(lines):
        if "trading_hours" in line.lower():
            for offset, nearby in enumerate(lines[index : index + 9]):
                if _ENABLES.search(nearby) and "# ON" not in nearby:
                    found.append(index + offset + 1)
    return sorted(set(found))


def test_A8_bo_quet_co_rang_phat_hien_va_bo_qua_dung_cho() -> None:
    assert _enables_trading_hours("global:\n  trading_hours:\n    enabled: true\n    start: '00:00'\n") == [3]
    assert _enables_trading_hours('{"trading_hours": {"enabled": true}}') == [1]
    assert _enables_trading_hours("config['trading_hours'] = dict(enabled=True)") == [1]
    assert _enables_trading_hours("trading_hours:\n  enabled: false\n") == [] and _enables_trading_hours("enabled: true\n") == []  # không nhắc cụm này
    assert _enables_trading_hours("trading_hours:\n  enabled: true  # ON\n") == []


def test_A8_khong_file_nao_duoc_git_theo_doi_dat_enabled_true_cho_cum_nay() -> None:
    """Chỉ quét file ĐƯỢC GIT THEO DÕI dưới de/ và docs/, không bao giờ mở file bị bỏ qua (nhất là de/src/de_config.yaml, file host có bí mật). Chỗ bật có chủ ý (``# ON``) nằm ở các file test."""
    offenders = []
    for path in _tracked("de", "docs"):
        if path.name != Path(__file__).name and path.suffix in {".py", ".yaml", ".yml", ".json", ".md", ".html"}:  # chính file này chứa các dòng mẫu của bộ quét (T1)
            offenders += [f"{path.name}:{number}" for number in _enables_trading_hours(path.read_text(encoding="utf-8", errors="replace"))]
    assert offenders == []


def test_A8_dong_log_khoi_dong_hien_trang_thai_cong_tac(caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    job = configuration.build_decision_job(parse_legacy(shared_config(), SERVERS), local_config())
    monkeypatch.setattr(configuration, "keep_connected", lambda connect, run, retry_delay_seconds: None)
    with caplog.at_level(logging.INFO):
        configuration._run_decision_forever(job, None, None)
    assert "event=trading_hours enabled=false start=00:00 end=21:00 exempt=BTCUSD exempt_not_fed=-" in caplog.text


# -- A9. D1(a): chỉ phát nến đóng sau lần đổi cụm -----------------------------------------------------------------------------------------------


def test_A9_cum_trading_hours_nam_trong_tap_phu_thuoc_cua_moi_o() -> None:
    job, registration, *_ = _decision()
    assert LABEL in configuration.cluster_ids(registration) and LABEL in {key for r in job.registrations for key in configuration.cluster_ids(r)}


def test_A9_doi_cum_thi_chi_phat_nen_dong_tai_hoac_sau_luc_doi(caplog: pytest.LogCaptureFixture) -> None:
    job, registration, strategies, trends, candles, writer, client = _decision()  # nến phát mở 10:20, đóng 10:30
    waits = TrendWaits(lambda: 1000.0)
    after = {LABEL: T("2026-11-16 10:30:01", tz="UTC")}
    with caplog.at_level(logging.INFO):
        assert configuration.process_decision(job, strategies, trends, candles, writer, registration, NOW, waits, changed_at=after) == 0
    assert "reason=before_change" in caplog.text and client.lists == {}
    before = {LABEL: T("2026-11-16 10:30:00", tz="UTC")}  # đổi đúng lúc nến đóng: vẫn phát (đóng tại hoặc sau mốc)
    for _ in range(2):
        configuration.process_decision(job, strategies, trends, candles, writer, registration, NOW, waits, changed_at=before)
    assert client.lists == {"L_CHANNEL_MACROSS_BTCUSD_M10": ["2026-11-16 10:20:00"]}


def test_A9_doi_cum_that_tren_redis_dua_moc_changed_at_vao_job_cua_publisher_ma_khong_doi_cfg(temp_redis) -> None:
    put(temp_redis, doc())
    publisher = gate_for(temp_redis, "publisher")
    publisher.take()
    cfgs = dict(publisher.plan.cfgs)
    assert LABEL in publisher.job.changed_at
    first = publisher.job.changed_at[LABEL]
    set_field(temp_redis, LABEL, "end", "20:00")
    assert publisher.check() is True
    _, plan, job, _ = publisher.take()
    assert job.changed_at[LABEL] > first and plan.cfgs == cfgs


# -- A5, A6. Một hàm duy nhất, không còn tham chiếu tới lịch OE ----------------------------------------------------------------------------------

_SCHEDULE_WORDS = re.compile(r"trading_hour\.py|trading_hour import|HourGate|ScheduleReader|read_schedule|read_calendars|schedule_source|hour_rule|L_SCHEDULE|Calendars|open_margin|close_margin|max_age_seconds")


def _history_cut(path: Path, text: str) -> str:
    """DE_DESIGN.md: Phụ lục A là lịch sử nên được giữ nguyên văn (A6); phần còn lại của tài liệu phải sạch."""
    if path.name != "DE_DESIGN.md":
        return text
    start, end = text.index("## Phụ lục A."), text.index("## Phụ lục B.")
    return text[:start] + text[end:]


def test_A6_khong_con_tham_chieu_toi_lich_oe_ngoai_dung_mot_dong_tu_choi_truong_cu() -> None:
    top = Path(__file__).resolve().parents[2]
    assert not (top / "de/src/trading_hour.py").exists() and not (top / "de/tests/test_trading_hour.py").exists()
    hits = []
    for path in _tracked("de", "docs"):
        if path.name == Path(__file__).name or path.suffix not in {".py", ".yaml", ".yml", ".json", ".md", ".html", ".sh"}:
            continue  # file này chứa mẫu tìm kiếm và các ca từ chối của chính nó
        for number, line in enumerate(_history_cut(path, path.read_text(encoding="utf-8", errors="replace")).splitlines(), 1):
            if _SCHEDULE_WORDS.search(line):
                hits.append((str(path.relative_to(top)), line.strip()))
    assert len(hits) == 1 and hits[0][0] == "de/src/configuration.py" and hits[0][1].startswith("OLD_HOUR_FIELDS = ("), hits  # bảy tên trường cũ để TỪ CHỐI chúng, một danh sách duy nhất


def test_A5_chi_mot_cho_so_sanh_cua_so_gio_la_inside_window() -> None:
    comparing = re.compile(r"hours\.(start|end)\s*[<>]|[<>]=?\s*hours\.(start|end)")
    found = []
    for path in _tracked("de/src"):
        if path.suffix == ".py":
            found += [f"{path.name}:{number}" for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1) if comparing.search(line)]
    assert [name.split(":")[0] for name in found] == ["configuration.py"] and len(found) == 1, found
