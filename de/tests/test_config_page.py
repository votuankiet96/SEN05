"""TASK-DE-20261225-002: trang cấu hình (B1-B5a, P1-P4). Chỉ Redis TẠM; không chạm Redis, unit hay yaml của de8."""

from __future__ import annotations

import re
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import pandas as pd
import pytest
import yaml
from test_config_store import PREFIX, doc, local_for, put
from test_e2e_loops import (
    CANDLE_DB,
    OUTPUT_DB,
    Harness,
    crafted_candles,
    e2e_documents,
    rows_of,
    wait_for,
    write_bars,
)
from test_run_de import Setup

from de.src import configuration
from de.src import redis_connector as rc
from de.src.admin import catalog, changes, config_server
from de.src.de_module import combo_strategy, mac_strategy, trend

BASE = "http://127.0.0.1:8519"
SECTIONS = ("triggers", "modules", "deploys")
MA = "DEPLOY:MACROSS_US30_M10"


class Page:
    def __init__(self, local: dict, tmp: Path, state: dict | None = None) -> None:
        self.state = state if state is not None else {}
        self.history = tmp / "history"
        self.client = config_server.create_app(local, state_of=lambda name: self.state.get(name, changes.RUNNING), history_dir=self.history).test_client()
        self.token = re.search(r'const TOKEN = "([^"]+)"', self.client.get("/", base_url=BASE).get_data(as_text=True)).group(1)

    def get(self, path: str, **kwargs):
        return self.client.get(path, base_url=BASE, **kwargs)

    def post(self, path: str, body: dict, **headers):
        sent = {"Origin": BASE, "X-DE-Token": self.token, **headers}
        return self.client.post(path, base_url=BASE, json=body, headers=sent)

    def preview(self, **body) -> dict:
        response = self.post("/api/preview", body)
        assert response.status_code == 200, response.get_json()
        return response.get_json()

    def write(self, **body) -> tuple[dict, dict]:
        shown = self.preview(**body)
        done = self.post("/api/apply", {"preview_id": shown["preview_id"]})
        assert done.status_code == 200, done.get_json()
        return shown, done.get_json()


def add_request(symbol: str = "US30", frame: str = "M10", trends: list | None = None, strategy: str = "ma_cross", **changed) -> dict:
    spec = catalog.strategies()[strategy]
    return {
        "action": "add", "strategy": strategy, "symbol": symbol, "timeframe": frame, "params": {item["name"]: str(item["default"]) for item in spec["params"]},
        "trends": trends or [{"type": "macd", "timeframe": "M30", "params": {"fast": "5", "slow": "25", "signal": "5"}}], "deploy": dict(spec["deploy"]), **changed,
    }


def sma(period: int, frame: str = "M30") -> dict:
    return {"type": "sma", "timeframe": frame, "params": {"period": str(period)}}


def clusters_of(client) -> dict:
    return rc.read_clusters(client, PREFIX)[1]


@pytest.fixture
def empty(temp_redis, tmp_path: Path):
    put(temp_redis, {"global": doc()["global"]})
    return temp_redis, Page(local_for(temp_redis), tmp_path)


def test_P2_P4_danh_sach_chon_dung_bang_ma_va_GLOBAL_CANDLES(empty) -> None:
    client, page = empty
    found = page.get("/api/state").get_json()["choices"]
    candles = configuration.decode_value
    assert found["symbols"] == candles(clusters_of(client)["GLOBAL:CANDLES"]["symbols"]) and found["timeframes"] == candles(clusters_of(client)["GLOBAL:CANDLES"]["timeframes"])
    assert set(found["strategies"]) == {"ma_cross", "combo"}
    assert set(found["trend_types"]) == {name.removeprefix("bias_") for name in vars(trend) if name.startswith("bias_")} == {"macd", "sma", "break"}
    assert found["trend_types"]["break"] == [{"name": "lookback", "default": None}]  # không khai thì để trống
    assert found["trend_types"]["sma"] == [{"name": "period", "default": 20}]
    # Giá trị của hai ô MACROSS_US30_M5 và COMBO_US30_M30 trong mẫu 80 chiến lược đã xoá (TASK-DE-20261225-004); viết thẳng, không lấy từ mã.
    assert mac_strategy.DEFAULTS == {"fast_ma": 13, "slow_ma": 34, "macd_fast": 5, "macd_slow": 25, "macd_signal": 5}
    assert mac_strategy.DEPLOY_DEFAULTS == {"order_type": "MARKET", "atr_period": 5, "max_shift_bars": 3, "trend_wait_seconds": 30, "validity_seconds": 300}
    assert combo_strategy.DEFAULTS == {"ma_period": 20, "macd_fast": 5, "macd_slow": 25, "macd_signal": 5}
    assert combo_strategy.DEPLOY_DEFAULTS == {"order_type": "STOP", "atr_period": 5, "max_shift_bars": 0, "trend_wait_seconds": 30, "validity_bars": 3}
    refused = page.post("/api/preview", add_request(trends=[{"type": "break", "timeframe": "M30", "params": {"lookback": ""}}]))
    assert refused.status_code == 400 and "lookback" in refused.get_json()["error"]


def test_B1_them_sua_tat_bat_xoa_chi_doi_dung_cum_da_xem_truoc(empty) -> None:
    client, page = empty

    def check(**body) -> dict:
        before = clusters_of(client)
        shown, _ = page.write(**body)
        after = clusters_of(client)
        touched = {label for label in {*before, *after} if before.get(label) != after.get(label)}
        assert touched == {row["label"] for row in shown["clusters"]}
        return shown

    shown = check(**add_request())
    assert {row["label"] for row in shown["clusters"]} == {MA, "TRIGGER:MACROSS_US30_M10", "MODULE:MACD_US30_M30"}
    edit = add_request(trends=[sma(50)])
    shown = check(**{**edit, "action": "edit", "deploy_label": MA})
    assert {row["label"]: row["status"] for row in shown["clusters"]} == {MA: "changed", "MODULE:SMA50_US30_M30": "created", "MODULE:MACD_US30_M30": "removed"}
    check(action="disable", deploy_label=MA)
    assert clusters_of(client)[MA]["enabled"] == configuration.encode_value(False)
    check(action="enable", deploy_label=MA)
    check(action="remove", deploy_label=MA)
    assert not [label for label in clusters_of(client) if not label.startswith("GLOBAL:")]
    nothing = page.post("/api/preview", {"action": "remove", "deploy_label": MA})
    assert nothing.status_code == 400


def test_P1_runner_chua_chay_hay_khong_ro_thi_ban_xem_truoc_noi_ro(empty) -> None:
    _, page = empty
    page.write(**add_request())
    edit = {**add_request(trends=[sma(50)]), "action": "edit", "deploy_label": MA}
    assert not any("runner" in note for note in page.preview(**edit)["notes"])  # đang chạy hết
    page.state["sma50"] = changes.NOT_RUNNING
    notes = " ".join(page.preview(**edit)["notes"])
    assert "runner 'sma50' is NOT running" in notes and "NO signals" in notes
    page.state["sma50"] = changes.UNKNOWN
    notes = " ".join(page.preview(**edit)["notes"])
    assert "UNKNOWN" in notes and "is NOT running" not in notes
    assert page.get("/api/state").get_json()["runners"]["ma_cross"] == "running"
    page.state["sma50"] = changes.NOT_RUNNING
    _, done = page.write(**edit)
    assert any("NOT running" in note for note in done["notes"])  # lặp lại sau khi xác nhận


@pytest.mark.parametrize(("output", "expected"), [("active", "running"), ("inactive", "not running"), ("failed", "not running"), ("activating", "not running"), ("", "unknown"), ("weird", "unknown")])
def test_P1_trang_thai_runner_doc_tu_systemd_chi_doc(monkeypatch: pytest.MonkeyPatch, output: str, expected: str) -> None:
    calls: list = []
    monkeypatch.setattr(config_server.subprocess, "run", lambda command, **_: calls.append(command) or subprocess.CompletedProcess(command, 0, output + "\n", ""))
    assert config_server.runner_state("sma50") == expected
    assert calls == [["systemctl", "--user", "is-active", "de-runner@sma50.service"]]


def test_P1_khong_doc_duoc_systemd_thi_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_args, **_kwargs):
        raise FileNotFoundError("systemctl")

    monkeypatch.setattr(config_server.subprocess, "run", broken)
    assert config_server.runner_state("macd") == "unknown" and config_server.runner_state("x;rm") == "unknown"


def test_P3_B5a_module_dung_chung_liet_ke_moi_deploy_bi_anh_huong(empty) -> None:
    _, page = empty
    page.write(**add_request())
    page.write(**add_request(strategy="combo", frame="M10"))
    changed = add_request(trends=[{"type": "macd", "timeframe": "M30", "params": {"fast": "6", "slow": "25", "signal": "5"}}])
    shown = page.preview(**{**changed, "action": "edit", "deploy_label": MA})
    assert shown["affected"] == ["DEPLOY:COMBO_US30_M10", MA]
    assert any("skips signals of bars that closed before you confirm" in note and "DEPLOY:COMBO_US30_M10" in note for note in shown["notes"])


@pytest.mark.parametrize("action", ["disable", "remove"])
def test_P4_canh_bao_lenh_dang_mo_truoc_va_sau_khi_xac_nhan(empty, action: str) -> None:
    _, page = empty
    page.write(**add_request())
    shown, done = page.write(action=action, deploy_label=MA)
    for notes in (shown["notes"], done["notes"]):
        assert configuration.OPEN_POSITION_WARNING in notes


def test_B2_ngoai_danh_sach_gui_thang_vao_api_bi_tu_choi_khong_ghi_gi(empty) -> None:
    client, page = empty
    page.write(**add_request())
    before = rc.read_version(client, PREFIX), clusters_of(client)
    good = add_request("BTCUSD")
    bad = [
        {**good, "symbol": "NOPE"}, {**good, "timeframe": "M11"}, {**good, "strategy": "nope"}, {**good, "params": {**good["params"], "extra": "1"}}, {**good, "params": {**good["params"], "fast_ma": "abc"}},
        {**good, "trends": [{"type": "nope", "timeframe": "M30", "params": {}}]}, {**good, "trends": []}, {**good, "trends": [sma(20), sma(20)]},
        {**good, "deploy": {**good["deploy"], "order_type": "LIMIT"}}, {**good, "deploy": {**good["deploy"], "validity_bars": "3"}}, {**good, "deploy": {**good["deploy"], "enabled": True}},
        add_request("US30"), {"action": "remove", "deploy_label": "GLOBAL:TRADING_HOURS"}, {"action": "disable", "deploy_label": "GLOBAL:CANDLES"},
        {"action": "edit", "deploy_label": "DEPLOY:NOPE_US30_M10"}, {"action": "load", "file": "/etc/passwd"}, {"action": "add"},
    ]
    for body in bad:
        response = page.post("/api/preview", body)
        assert response.status_code == 400, (body, response.get_json())
    assert page.post("/api/apply", {"preview_id": "forged"}).status_code == 409
    assert (rc.read_version(client, PREFIX), clusters_of(client)) == before


def test_B3_token_host_origin_va_phien_ban_cu(empty) -> None:
    client, page = empty
    shown = page.preview(**add_request())
    body = {"preview_id": shown["preview_id"]}
    for headers in ({"X-DE-Token": "wrong"}, {"X-DE-Token": ""}, {"Origin": "http://evil.example"}):
        assert page.post("/api/apply", body, **headers).status_code == 403
    for path in ("/", "/api/state", "/health"):  # MỌI yêu cầu, kể cả trang phát mã
        response = page.client.get(path, base_url="http://evil.example:8519")
        assert response.status_code == 403 and "TOKEN" not in response.get_data(as_text=True)
    assert page.client.post("/api/apply", base_url=BASE, data="x", headers={"Origin": BASE, "X-DE-Token": page.token}).status_code == 415
    assert rc.read_version(client, PREFIX) == 1
    rc.edit_clusters(client, PREFIX, {"GLOBAL:LIVE": {"log_level": "DEBUG"}})  # người khác đổi config
    stale = page.post("/api/apply", body)
    assert stale.status_code == 409 and "changed since the preview" in stale.get_json()["error"]
    assert not [label for label in clusters_of(client) if label.startswith("DEPLOY:")]


@pytest.mark.parametrize("host", ["0.0.0.0", "10.0.0.5", "::"])
def test_B3_host_khac_loopback_bi_tu_choi(host: str) -> None:
    with pytest.raises(SystemExit):
        config_server.main(["--host", host])


def test_B4_khong_tra_loi_nao_co_mat_khau_hay_dia_chi(temp_redis, tmp_path: Path) -> None:
    put(temp_redis, {"global": doc()["global"]})
    local = local_for(temp_redis)
    for server in local["servers"].values():
        server.update(host="10.9.8.7", password="s3cret-pw")
    page = Page(local, tmp_path)
    texts = [page.get("/").get_data(as_text=True), page.get("/api/state").get_data(as_text=True), page.post("/api/preview", add_request()).get_data(as_text=True)]
    temp_redis.shutdown(nosave=True)
    down = page.get("/api/state")
    assert down.status_code == 503 and str(temp_redis.port) not in down.get_data(as_text=True)
    assert not any("s3cret-pw" in text or "10.9.8.7" in text for text in texts)


def test_B5_hoan_tac_chi_dong_cum_da_doi_va_ban_xuat_nap_lai_duoc(empty, monkeypatch: pytest.MonkeyPatch) -> None:
    client, page = empty
    page.write(**add_request())
    page.write(**add_request("BTCUSD"))
    before = clusters_of(client)
    untouched = before["DEPLOY:MACROSS_BTCUSD_M10"]["_changed_at"]
    page.write(**{**add_request(trends=[sma(50)]), "action": "edit", "deploy_label": MA})
    page.write(action="undo")
    after = clusters_of(client)

    def fields(clusters: dict) -> dict:
        return {label: {key: value for key, value in each.items() if key != "_changed_at"} for label, each in clusters.items()}

    assert fields(after) == fields(before) and after["DEPLOY:MACROSS_BTCUSD_M10"]["_changed_at"] == untouched
    assert page.get("/api/state").get_json()["undo"] is False
    exports = sorted(page.history.iterdir())
    assert len(exports) == 4  # mỗi lần ghi một bản
    local = local_for(client)
    monkeypatch.setattr(configuration, "load_bootstrap", lambda *_: local)
    configuration.load_config(exports[2], replace=True, client=client)  # bản trước lần sửa
    assert fields(clusters_of(client)) == fields(before)
    fresh = Page(local, page.history.parent)  # trang khởi động lại: không còn gì để hoàn tác, và trang nói rõ
    refused = fresh.post("/api/preview", {"action": "undo"})
    assert refused.status_code == 409 and "only while this page process runs" in refused.get_json()["error"]
    assert "only while this page process runs" in fresh.get("/").get_data(as_text=True)


def test_B5_khong_xuat_duoc_config_cu_thi_khong_ghi(temp_redis, tmp_path: Path) -> None:
    put(temp_redis, {"global": doc()["global"]})
    (tmp_path / "history").write_text("a file, not a folder", encoding="utf-8")
    page = Page(local_for(temp_redis), tmp_path)
    shown = page.preview(**add_request())
    response = page.post("/api/apply", {"preview_id": shown["preview_id"]})
    assert response.status_code == 500 and "nothing written" in response.get_json()["error"] and rc.read_version(temp_redis, PREFIX) == 1


def test_B1_tien_trinh_that_theo_thay_doi_tu_trang(temp_redis, tmp_path: Path) -> None:
    harness = Harness(temp_redis, tmp_path)
    document = e2e_documents(temp_redis.port)
    harness.yaml.write_text(yaml.safe_dump({k: v for k, v in document.items() if k not in SECTIONS}, sort_keys=False), encoding="utf-8")
    local = configuration._bootstrap(document)
    try:
        assert harness.cli("--load-config", str(harness.yaml)).returncode == 0
        harness.start("macd", "--runner", "--lane", "macd")
        harness.start("ma", "--runner", "--lane", "ma_cross")
        harness.start("pub", "--publisher")
        names = ("runner_macd", "runner_ma_cross", "publisher")
        wait_for(lambda: all("event=idle_no_work" in harness.log(name) for name in names), 60, "idle")
        data = crafted_candles(pd.Timestamp.now(tz="UTC").tz_localize(None) + pd.Timedelta(seconds=40))
        for frame, (bars, length) in data["frames"].items():
            write_bars(harness.db[CANDLE_DB], "US30", frame, bars.iloc[:-1], length)
        page = Page(local, tmp_path)
        deploy = {**mac_strategy.DEPLOY_DEFAULTS, "validity_seconds": 3600}
        page.write(**add_request(deploy=deploy))
        wait_for(lambda: all("event=subscribed" in harness.log(name) for name in names), 60, "processes follow the page")
        for frame in ("M30", "M10"):
            bars, length = data["frames"][frame]
            write_bars(harness.db[CANDLE_DB], "US30", frame, bars.iloc[-1:], length)
            key = "L_MODULE_TREND_MACD_US30_M30" if frame == "M30" else "L_DE_MACROSS_US30_M10"
            wait_for(lambda key=key: len(rows_of(harness.db[OUTPUT_DB], key)) > 0, 60, key)
        wait_for(lambda: harness.db[OUTPUT_DB].llen("L_CHANNEL_MACROSS_US30_M10") == 1, 60, "final signal")

        def reached(name: str, event: str, times: int) -> None:
            wait_for(lambda: harness.log(name).count(f"event={event}") >= times, 60, f"{name} {event} x{times}")

        page.write(action="disable", deploy_label=MA)
        for name in names:
            reached(name, "idle_no_work", 2)
        page.write(action="enable", deploy_label=MA)
        for name in names:
            reached(name, "subscribed", 2)
        harness.start("sma", "--runner", "--lane", "sma20")
        reached("runner_sma20", "idle_no_work", 1)
        page.write(**{**add_request(trends=[sma(20)], deploy=deploy), "action": "edit", "deploy_label": MA})
        reached("runner_sma20", "subscribed", 1)  # sửa trend: runner mới nhận việc, runner cũ nghỉ
        reached("runner_macd", "idle_no_work", 3)
        page.write(action="remove", deploy_label=MA)
        reached("runner_sma20", "idle_no_work", 2)
        reached("runner_ma_cross", "idle_no_work", 3)
        reached("publisher", "idle_no_work", 3)
    finally:
        harness.stop_all()


def test_menu_6_7_chi_bat_tat_trang_cau_hinh_khong_cham_DE(temp_redis, tmp_path: Path) -> None:
    setup = Setup(tmp_path, temp_redis.port)
    stubs = {
        "systemd-run": 'echo "$*" >> "$STUB_STATE/run.log"\necho active > "$STUB_STATE/unit.de-config.service"',
        "ss": "exit 0", "curl": "exit 0", "google-chrome-stable": 'echo "$*" >> "$STUB_STATE/browser.log"',
    }
    for name, text in stubs.items():
        (setup.bin / name).write_text(f"#!/usr/bin/env bash\n{text}\n", encoding="utf-8")
        (setup.bin / name).chmod(0o755)
    result = setup.menu("6\n\n7\n\n0\n", DISPLAY=":99")
    assert result.returncode == 0, result.stderr
    assert "The configuration page is running: http://127.0.0.1:8519/" in result.stdout and "7. Stop Configuration" in result.stdout and "The configuration page is stopped." in result.stdout
    started = (setup.state / "run.log").read_text(encoding="utf-8")
    assert "--unit=de-config " in started and "-m de.src.admin.config_server --port 8519" in started and "--host" not in started
    wait_for(lambda: (setup.state / "browser.log").exists() and "http://127.0.0.1:8519/" in (setup.state / "browser.log").read_text(encoding="utf-8"), 10, "browser")
    assert not [line for line in setup.calls() if ("de-runner" in line or "de-publisher" in line) and any(f" {verb} " in line for verb in ("start", "stop", "enable", "disable", "restart"))]


def test_R1_trang_noi_ro_trend_dung_chung_va_nap_lai_bang_replace(empty) -> None:
    _, page = empty
    text = page.get("/").get_data(as_text=True)
    assert "Two strategies cannot hold different parameters of one trend on the same symbol and time frame" in text
    assert "makes every cell skip signals of bars that closed before the load" in text and "--replace" in text
    assert '$("replaceWarning").textContent' in text  # câu báo sau khi ghi, cạnh tên bản xuất, lặp lại cảnh báo
    assert "runner not running: press Start in run_de.sh" in text


@pytest.fixture
def served(temp_redis, tmp_path: Path):
    """Máy chủ thật của trang (đúng hàm ``main`` dùng) trên cổng loopback trống."""
    put(temp_redis, {"global": doc()["global"]})
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    app = config_server.create_app(local_for(temp_redis), port=port, state_of=lambda _: changes.RUNNING, history_dir=tmp_path / "history")
    server = config_server.serve(app, "127.0.0.1", port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield port
    server.shutdown()
    server.server_close()


def test_R2_ket_noi_nam_im_khong_chan_trang(served: int) -> None:
    with socket.create_connection(("127.0.0.1", served)):
        time.sleep(0.3)
        assert b"ok" in urllib.request.urlopen(f"http://127.0.0.1:{served}/health", timeout=4).read()


def test_R2_ket_noi_nam_im_bi_dong_sau_han_cho(monkeypatch: pytest.MonkeyPatch, served: int) -> None:
    assert config_server._Handler.timeout == config_server.READ_TIMEOUT
    monkeypatch.setattr(config_server._Handler, "timeout", 1)
    with socket.create_connection(("127.0.0.1", served), timeout=10) as idle:
        assert idle.recv(1) == b""  # máy chủ đóng


def test_R2_ghi_van_tung_lan_mot(empty, monkeypatch: pytest.MonkeyPatch) -> None:
    client, page = empty
    first, second = page.preview(**add_request()), page.preview(**add_request("BTCUSD"))
    real, inside, most = configuration.apply_change_set, [], []

    def slow(*args, **kwargs):
        inside.append(1)
        most.append(len(inside))
        time.sleep(0.5)
        try:
            return real(*args, **kwargs)
        finally:
            inside.pop()

    monkeypatch.setattr(configuration, "apply_change_set", slow)
    app = page.client.application
    codes: list[int] = []

    def confirm(shown: dict) -> None:
        sent = {"Origin": BASE, "X-DE-Token": page.token}
        codes.append(app.test_client().post("/api/apply", base_url=BASE, json={"preview_id": shown["preview_id"]}, headers=sent).status_code)

    threads = [threading.Thread(target=confirm, args=(shown,)) for shown in (first, second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(codes) == [200, 409] and most == [1] and rc.read_version(client, PREFIX) == 2  # lần sau thấy phiên bản đã đổi


def test_giao_dien_dung_khung_chung_va_khong_dung_tai_nguyen_ngoai(empty) -> None:
    """TASK-DE-20261226-001: hành vi trong trình duyệt kiểm bằng script ở evidence; đây chỉ là phần máy chủ và chữ."""
    _, page = empty
    text = page.get("/").get_data(as_text=True)
    frame = (Path(config_server.__file__).parents[1] / "chart" / "frame.css").read_text(encoding="utf-8")
    assert frame in text and "/*de-frame*/" not in text and "__TOKEN__" not in text
    assert set(re.findall(r'(?:href|src)="(https?://[^/"]+)', text)) == {"http://127.0.0.1:8518"} and "<script src" not in text and "@import" not in text and "url(" not in text
    assert "innerHTML" not in text and "insertAdjacentHTML" not in text
    assert "undo restores it turned off" in text and "it is NOT KNOWN whether this change was written" in text
    assert "Remove: turn it off first" in text and "The copy will be created ON" in text
