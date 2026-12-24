"""Kịch bản tất định cho golden "giờ giao dịch tắt" (TASK-DE-20261223-003, bước 0): chạy ``configuration.process_decision`` cho ma_cross (M10) và combo (M30)
trên BTCUSD và US30, tín hiệu đóng nến ở trong và ngoài [00:00, 21:00) UTC, kể cả mốc 20:50, 21:00, 00:00 và một tín hiệu quá hạn. ``now`` cố định theo từng ca, ``changed_at=None``.
Kết quả mỗi ca = số tín hiệu ghi, các LIST, các HASH và số lệnh ghi vào db đầu ra; KHÔNG gồm dòng log. Golden sinh ở ec52eca với cổng giờ cũ và một bộ đọc lịch giả; từ 3a-1 không còn cổng nào nên kịch bản chạy chỉ với cụm cấu hình."""

from __future__ import annotations

import json

import pandas as pd
from engine_support import (
    FakeClock,
    FakeSnapshots,
    RecordingRedis,
    local_config,
    make_bars,
    parse_legacy,
    shared_config,
    with_combo,
)
from test_signal_publisher import M10, M30

from de.src import configuration
from de.src.data_engine import Pair
from de.src.decision_engine import TrendWaits
from de.src.util import SignalWriter

T = pd.Timestamp
FRAME = {"ma_cross": M10, "combo": M30}
TOKEN = {"ma_cross": "MACROSS", "combo": "COMBO"}
SYMBOLS = ("BTCUSD", "US30")
# (chiến lược, giờ MỞ nến tín hiệu, giây từ lúc nến đóng tới ``now``): 600 giây là còn hạn; 5000 giây là quá hạn
CASES = (
    ("ma_cross", "2026-11-16 00:00", 14), ("ma_cross", "2026-11-16 12:00", 14), ("ma_cross", "2026-11-16 20:40", 14), ("ma_cross", "2026-11-16 20:50", 14),
    ("ma_cross", "2026-11-16 22:10", 14), ("ma_cross", "2026-11-16 23:50", 14), ("ma_cross", "2026-11-16 20:50", 5000), ("ma_cross", "2026-11-16 12:00", 5000),
    ("combo", "2026-11-16 00:00", 14), ("combo", "2026-11-16 20:00", 14), ("combo", "2026-11-16 20:30", 14), ("combo", "2026-11-16 23:30", 14), ("combo", "2026-11-16 20:30", 9000),
)


def _bars(open_time: pd.Timestamp, frame: pd.Timedelta) -> pd.DataFrame:
    index = pd.date_range(end=open_time, periods=60, freq=frame).astype("datetime64[us]")
    bars = make_bars(len(index))
    bars["bartime"] = index
    return bars


def _signal(open_time: pd.Timestamp, frame: pd.Timedelta, side: int) -> pd.DataFrame:
    opens = pd.DatetimeIndex([open_time]).astype("datetime64[us]")
    return pd.DataFrame({"bartime": opens, "close_time": opens + frame, "signal": [float(side)], "reason": ["fast SMA crossed above slow SMA" if side > 0 else "fast SMA crossed below slow SMA"]})


def _trend(close: pd.Timestamp, frame: pd.Timedelta, side: int) -> pd.DataFrame:
    """Hai nến trend đã đóng gần nhất tới ``close`` (cùng chiều tín hiệu: quyết ngay)."""
    opens = pd.DatetimeIndex([close - 2 * frame, close - frame]).astype("datetime64[us]")
    return pd.DataFrame({"bartime": opens, "close_time": opens + frame, "trend_bias": [float(side)] * 2})


def _run_case(strategy: str, symbol: str, opened: str, after: int, trading_hours: dict | None = None) -> dict:
    config = with_combo(shared_config())
    if trading_hours is not None:
        config["trading_hours"] = trading_hours
    plan = parse_legacy(config, configuration_servers())
    job = configuration.build_decision_job(plan, local_config())
    registration = next(r for r in job.registrations if r.symbol == symbol and r.strategy == strategy)
    frame = FRAME[strategy]
    open_time = T(opened)
    close = open_time + frame
    side = 1 if open_time.hour % 2 == 0 else -1
    token = TOKEN[strategy]
    strategies = FakeSnapshots({Pair(symbol, registration.trigger_tf, token): _signal(open_time, frame, side)})
    trend_frames = {ref.name: ref.timeframe for ref in registration.refs}
    trends = FakeSnapshots({Pair(symbol, tf, configuration.module_token(name)): _trend(close, configuration.timeframe_duration(tf), side) for name, tf in trend_frames.items()})
    candles = FakeSnapshots({Pair(symbol, registration.trigger_tf): _bars(open_time, frame)})
    client = RecordingRedis(emulate=True)
    writer = SignalWriter(**job.sink, client=client)
    now = (close + pd.Timedelta(seconds=after)).tz_localize("UTC")
    clock = FakeClock()
    waits = TrendWaits(clock)
    published = configuration.process_decision(job, strategies, trends, candles, writer, registration, now, waits, changed_at=None)
    clock.now += 3600.0
    published += configuration.process_decision(job, strategies, trends, candles, writer, registration, now, waits, changed_at=None)
    return {"published": published, "lists": client.lists, "hashes": client.hashes, "writes": len(client.calls)}


def configuration_servers() -> dict:
    from engine_support import SERVERS

    return SERVERS


def run_scenario(trading_hours: dict | None = None) -> dict:
    """Toàn bộ kịch bản với khối ``trading_hours`` của config (None: mặc định, công tắc TẮT). Trả về dict khoá ``strategy|symbol|mở|giây`` đã sắp xếp, nối được JSON."""
    out = {}
    for strategy, opened, after in CASES:
        for symbol in SYMBOLS:
            out[f"{strategy}|{symbol}|{opened}|{after}"] = _run_case(strategy, symbol, opened, after, trading_hours)
    return json.loads(json.dumps(out, sort_keys=True))
