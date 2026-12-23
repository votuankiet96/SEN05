"""Golden "giờ giao dịch tắt" (TASK-DE-20261223-003, bước 0): đầu ra của ``process_decision`` không đổi khi công tắc giờ giao dịch tắt.
Golden sinh một lần ở ec52eca (HourGate hiện tại) và nằm ở ``de/tests/data/golden_hours.json``; sinh lại: ``python de/tests/test_golden_hours.py``."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import redis
from engine_support import SERVERS, local_config, parse_legacy, shared_config
from golden_hours import SYMBOLS, run_scenario

from de.src import configuration

GOLDEN = Path(__file__).parent / "data" / "golden_hours.json"
CLOSES_MONDAY_11 = {"schema": 1, "broker_symbol": "X", "trading_mode": "ENABLED", "time_zone": "UTC", "schedule": [[0, 86400 + 11 * 3600]], "holidays": [], "updated_at": "2026-11-16 09:00:00"}


class _Reader:
    def __init__(self, records: dict | None = None, error: Exception | None = None) -> None:
        self.records = records or {}
        self.error = error
        self.asked: list[str] = []

    def read(self, symbol: str) -> dict:
        self.asked.append(symbol)
        if self.error is not None:
            raise self.error
        return self.records.get(symbol, {})


def _usable() -> _Reader:
    return _Reader({symbol: {"MC1": json.dumps(CLOSES_MONDAY_11 | {"broker_symbol": symbol})} for symbol in SYMBOLS})


def _factory(reader: _Reader, *, enforce: bool = False):
    config = shared_config()
    config["trading_hours"]["enforce"] = enforce
    rule = parse_legacy(config, SERVERS).trading_hours.rule

    def make(_symbol: str) -> configuration.HourGate:
        gate = configuration.HourGate(rule)
        gate.reader = reader
        return gate

    return make


def test_golden_khi_tat_dau_ra_giong_het_golden() -> None:
    assert run_scenario() == json.loads(GOLDEN.read_text(encoding="utf-8"))


@pytest.mark.parametrize("variant", ["lich_dung_duoc_co_tin_hieu_ngoai", "khong_co_lich", "bo_doc_raise"])
def test_golden_enforce_false_voi_ba_kieu_lich_giong_het_golden(variant: str) -> None:
    reader = {"lich_dung_duoc_co_tin_hieu_ngoai": _usable, "khong_co_lich": _Reader, "bo_doc_raise": lambda: _Reader(error=ConnectionError("down"))}[variant]()
    assert run_scenario(_factory(reader)) == json.loads(GOLDEN.read_text(encoding="utf-8"))
    if variant == "lich_dung_duoc_co_tin_hieu_ngoai":
        assert reader.asked  # cổng thật sự đọc lịch (rồi bỏ qua vì enforce=false)


def test_kich_ban_du_manh_enforce_true_voi_cung_lich_thi_khac_golden() -> None:
    """Đối chứng: cùng lịch mà bật chặn thì đầu ra ĐỔI, nên ba ca ở trên không đồng nhất vì kịch bản không chạm tới cổng."""
    blocked = run_scenario(_factory(_usable(), enforce=True))
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert blocked != golden and sum(v["published"] for v in blocked.values()) < sum(v["published"] for v in golden.values())


def _connect_publisher(monkeypatch: pytest.MonkeyPatch, schedule_ping_error: Exception | None) -> list[str]:
    """Chạy ``_run_decision_forever`` với mọi kết nối giả (không Redis thật); ``keep_connected`` thay bằng một lần ``run(connect(...))``. Trả về các bước đã chạy."""
    steps: list[str] = []

    class _Part:
        def __init__(self, *_a: object, **_k: object) -> None:
            pass

        def ping(self) -> None:
            steps.append("ping")

        def close(self) -> None:
            pass

        def check_keyspace_flags(self) -> str:
            return "Kh"

        def subscribe(self) -> int:
            return 0

    class _Schedule(_Part):
        def ping(self) -> None:
            steps.append("schedule_ping")
            if schedule_ping_error is not None:
                raise schedule_ping_error

    monkeypatch.setattr(configuration, "DataEngine", _Part)
    monkeypatch.setattr(configuration, "SignalWriter", _Part)
    monkeypatch.setattr(configuration, "ScheduleReader", _Schedule)
    monkeypatch.setattr(configuration, "_watcher_parts", lambda *_a, **_k: None)
    monkeypatch.setattr(configuration, "run_decision_lane", lambda *_a, **_k: steps.append("lane_started"))
    monkeypatch.setattr(configuration, "keep_connected", lambda connect, run, retry_delay_seconds: run(connect(lambda part: part)))
    job = configuration.build_decision_job(parse_legacy(shared_config(), SERVERS), local_config())
    configuration._run_decision_forever(job, None, None)
    return steps


def test_e5_redis_lich_chet_thi_publisher_khong_len_du_enforce_false(monkeypatch: pytest.MonkeyPatch) -> None:
    """Khác biệt tính sẵn sàng (A2/E5), ghi nhận ở ec52eca: ping Redis lịch lỗi thì publisher không vào vòng chạy dù ``enforce=false``. Sau 3a-2 test này đổi thành: không còn bộ đọc lịch."""
    ok = _connect_publisher(monkeypatch, None)
    assert "schedule_ping" in ok and ok[-1] == "lane_started"
    with pytest.raises(redis.ConnectionError):
        _connect_publisher(monkeypatch, redis.ConnectionError("down"))


if __name__ == "__main__":
    GOLDEN.parent.mkdir(exist_ok=True)
    GOLDEN.write_text(json.dumps(run_scenario(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
