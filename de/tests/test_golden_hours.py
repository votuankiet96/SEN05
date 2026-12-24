"""Golden "giờ giao dịch tắt" (TASK-DE-20261223-003): đầu ra của ``process_decision`` không đổi khi công tắc tắt (A1).
Golden sinh MỘT lần ở ec52eca (cổng giờ cũ ở ``enforce=false``) và nằm ở ``de/tests/data/golden_hours.json``; từ bước 0 nó không được đổi byte nào (điều kiện S1 của PA).
Bản mới KHÔNG có bộ đọc lịch; công tắc ``enabled=false`` phải cho đúng golden, kể cả khi cửa sổ và danh sách miễn đổi (công tắc tắt thì chúng vô nghĩa)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from engine_support import SERVERS, local_config, parse_legacy, shared_config
from golden_hours import run_scenario

from de.src import configuration

GOLDEN = Path(__file__).parent / "data" / "golden_hours.json"


def _golden() -> dict:
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def test_golden_khi_tat_dau_ra_giong_het_golden() -> None:
    assert run_scenario() == _golden()


@pytest.mark.parametrize(
    "hours",
    [
        {"enabled": False, "start": "09:00", "end": "10:00", "exempt_symbols": []},
        {"enabled": False, "start": "00:00", "end": "00:01", "exempt_symbols": ["US30"]},
    ],
)
def test_golden_van_giong_khi_tat_du_cua_so_va_danh_sach_mien_doi(hours: dict) -> None:
    assert run_scenario(hours) == _golden()


def test_kich_ban_du_manh_bat_cong_tac_thi_khac_golden() -> None:
    """Đối chứng: cùng kịch bản mà bật công tắc thì đầu ra ĐỔI (US30 ngoài cửa sổ không còn được phát; BTCUSD miễn thì vẫn ra), nên golden ở trên có sức phân biệt."""
    golden, blocked = _golden(), run_scenario({"enabled": True, "start": "00:00", "end": "21:00", "exempt_symbols": ["BTCUSD"]})
    assert blocked != golden
    assert all(blocked[key] == golden[key] for key in golden if "|BTCUSD|" in key)  # BTCUSD không bao giờ bị chặn
    dropped = sorted(key for key in golden if golden[key]["published"] and not blocked[key]["published"])
    assert dropped == [  # đúng các ô mà nến phát ĐÓNG ở 21:00 trở đi (đóng 21:00:00 là NGOÀI; đóng 00:00:00 hôm sau cũng nằm ở ngày kế nên là TRONG)
        "combo|US30|2026-11-16 20:30|14", "ma_cross|US30|2026-11-16 20:50|14", "ma_cross|US30|2026-11-16 22:10|14",
    ]


def test_cong_tac_dai_dien_cua_publisher_khong_con_bo_doc_lich(monkeypatch: pytest.MonkeyPatch) -> None:
    """E5 sau 3a: publisher nối Redis mà KHÔNG có bộ đọc lịch nào, nên Redis lịch chết không còn làm nó dừng; dòng ``event=trading_hours`` ghi trạng thái công tắc."""
    steps: list[str] = []

    class _Part:
        def __init__(self, *_a: object, **_k: object) -> None:
            pass

        def ping(self) -> None:
            steps.append("ping")

        def close(self) -> None:
            pass

        def check_keyspace_flags(self, *, allow_denied: bool = False) -> str:
            return "Kh"

        def subscribe(self) -> int:
            return 0

    monkeypatch.setattr(configuration, "DataEngine", _Part)
    monkeypatch.setattr(configuration, "SignalWriter", _Part)
    monkeypatch.setattr(configuration, "_watcher_parts", lambda *_a, **_k: None)
    monkeypatch.setattr(configuration, "run_decision_lane", lambda *_a, **_k: steps.append("lane_started"))
    monkeypatch.setattr(configuration, "keep_connected", lambda connect, run, retry_delay_seconds: run(connect(lambda part: part)))
    assert not [name for name in dir(configuration) if name.endswith(("Reader", "Gate")) and name != "ConfigGate"]  # không còn bộ đọc lịch hay cổng giờ
    job = configuration.build_decision_job(parse_legacy(shared_config(), SERVERS), local_config())
    configuration._run_decision_forever(job, None, None)
    assert steps[-1] == "lane_started" and steps.count("ping") == 4  # candle, strategy, trend, writer; không có ping thứ năm của lịch
