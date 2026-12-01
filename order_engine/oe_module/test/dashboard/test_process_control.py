"""Test cửa vào hệ điều hành của nhóm dashboard (src/dashboard/process_control.py): dừng một OE đúng thứ tự, chạy một lần lệnh con của oe_run.bat (môi trường sạch, thẻ CHỜ, quá hạn),
đọc số kênh / init-state, đuôi log và mốc giờ. Offline: subprocess.run, kill và đồng hồ đều là bản giả. (Nhận diện OE theo launcher được test cùng bảng tiến trình giả ở test_dashboard.py.)
"""

import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

import oe_paths

sys.path.insert(0, os.path.join(oe_paths.SRC, "dashboard"))
import process_control as pc  # noqa: E402

ROOT = os.path.join("C:\\", "x", "oe_module")


def _fake_run(seen, *, code=0, out="", err="", timeout_error=False):
    def run(args, **kwargs):
        seen.update(args=args, **kwargs)
        if timeout_error:
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        return SimpleNamespace(returncode=code, stdout=out, stderr=err)
    return run


# ----------------------------------------------------------------------------------------------
# Bảng tiến trình
# ----------------------------------------------------------------------------------------------

def test_list_processes_reads_the_json_array_and_names_the_failure(monkeypatch):
    monkeypatch.setattr(pc.subprocess, "run", _fake_run({}, out='[{"pid":1,"ppid":0,"name":"cmd.exe","cmd":null,"created":1795000000}]'))
    assert pc.list_processes() == [{"pid": 1, "ppid": 0, "name": "cmd.exe", "cmd": None, "created": 1795000000}]
    monkeypatch.setattr(pc.subprocess, "run", _fake_run({}, code=1, err="Access denied"))
    with pytest.raises(RuntimeError, match="Access denied"):
        pc.list_processes()


def test_an_instance_starts_when_its_oldest_process_started_and_has_no_start_when_the_clock_is_unknown():
    chain = [{"pid": 1, "ppid": 0, "name": "cmd.exe", "cmd": r"cmd /c C:\x\oe_run.bat ctrader A", "created": 0}, {"pid": 2, "ppid": 1, "name": "python.exe", "cmd": r'python "C:\x\core_engine\main.py"', "created": 0}]
    accounts = [{"name": "A", "branch": "ctrader"}]
    assert pc.find_instances(chain, accounts)[0]["A"]["started"] is None
    chain[1]["created"] = 700
    assert pc.find_instances(chain, accounts)[0]["A"]["started"] == 700  # tính theo python main.py, không theo launcher


# ----------------------------------------------------------------------------------------------
# Dừng
# ----------------------------------------------------------------------------------------------

class Clock:
    def __init__(self):
        self.now = 0.0

    def sleep(self, seconds):
        self.now += seconds


def test_stop_kills_the_launcher_first_then_children_from_the_deepest_up():
    killed = []
    instance = {"launchers": [20], "pids": {20: 0, 21: 1, 22: 2}}
    assert pc.stop_instance(instance, killed.append, lambda: True, wait=8) is True
    assert killed == [20, 22, 21]


def test_stop_waits_until_the_processes_are_gone_and_reports_failure_after_the_deadline():
    clock, polls = Clock(), []
    instance = {"launchers": [1], "pids": {1: 0}}

    def gone_after_three_polls():
        polls.append(clock.now)
        return len(polls) > 3

    assert pc.stop_instance(instance, lambda pid: None, gone_after_three_polls, wait=10, clock=lambda: clock.now, sleep=clock.sleep, poll=0.5) is True
    stuck = Clock()
    assert pc.stop_instance(instance, lambda pid: None, lambda: False, wait=2, clock=lambda: stuck.now, sleep=stuck.sleep, poll=0.5) is False and stuck.now >= 2


# ----------------------------------------------------------------------------------------------
# Lệnh con của oe_run.bat
# ----------------------------------------------------------------------------------------------

def test_run_oe_uses_a_clean_environment_and_only_the_staged_suffix_is_set(monkeypatch):
    monkeypatch.setenv("OE_CONFIG", "C:\\leftover.yaml")
    monkeypatch.setenv("OE_CFG_SUFFIX", ":LEFTOVER")
    seen = {}
    monkeypatch.setattr(pc.subprocess, "run", _fake_run(seen, out="account=X\nchannels=2 sources=raw"))
    assert pc.run_oe(ROOT, "ctrader", "ACC1", "print-channels") == (0, "account=X\nchannels=2 sources=raw")
    assert seen["args"] == [os.path.join(ROOT, "run", "oe_run.bat"), "ctrader", "ACC1", "print-channels"] and seen["cwd"] == os.path.dirname(ROOT)
    assert "OE_CONFIG" not in seen["env"] and "OE_CFG_SUFFIX" not in seen["env"]
    pc.run_oe(ROOT, "ctrader", "ACC1", "print-channels", suffix=":STAGED")
    assert seen["env"]["OE_CFG_SUFFIX"] == ":STAGED" and "OE_CONFIG" not in seen["env"]


def test_print_channels_returns_the_count_or_none_when_the_loader_refuses(monkeypatch):
    seen = {}
    monkeypatch.setattr(pc.subprocess, "run", _fake_run(seen, out="channels=3"))
    assert pc.print_channels(ROOT, "ctrader", "A") == (3, "channels=3")
    monkeypatch.setattr(pc.subprocess, "run", _fake_run(seen, code=2, out="Configuration error: risk.total_percent must be > 0"))
    count, text = pc.print_channels(ROOT, "ctrader", "A")
    assert count is None and "risk.total_percent" in text
    monkeypatch.setattr(pc.subprocess, "run", _fake_run(seen, out="no table printed"))
    assert pc.print_channels(ROOT, "ctrader", "A")[0] is None


def test_a_loader_that_does_not_answer_is_reported_not_raised(monkeypatch):
    monkeypatch.setattr(pc.subprocess, "run", _fake_run({}, timeout_error=True))
    code, text = pc.run_oe(ROOT, "ctrader", "A", "print-channels", timeout=5)
    assert code == -1 and "did not answer within 5 seconds" in text
    assert pc.print_channels(ROOT, "ctrader", "A", timeout=5)[0] is None


def test_init_state_reports_ok_and_keeps_only_the_end_of_the_output(monkeypatch):
    seen = {}
    monkeypatch.setattr(pc.subprocess, "run", _fake_run(seen, out="x" * 1000 + "META card created"))
    ok, text = pc.init_state(ROOT, "metatrader", "MT1", suffix=":STAGED")
    assert ok and text.endswith("META card created") and len(text) == 400 and seen["args"][-1] == "init-state" and seen["env"]["OE_CFG_SUFFIX"] == ":STAGED"
    monkeypatch.setattr(pc.subprocess, "run", _fake_run(seen, code=1, out="Redis down"))
    assert pc.init_state(ROOT, "metatrader", "MT1") == (False, "Redis down")


# ----------------------------------------------------------------------------------------------
# Log
# ----------------------------------------------------------------------------------------------

def test_the_log_path_follows_the_run_folder_layout():
    assert pc.log_path(ROOT, "ctrader", "ACC1") == os.path.join(ROOT, "run", "ctrader", "logs", "ACC1", "oe.log")


def test_tail_lines_drops_the_cut_first_line_only_when_the_file_was_cut(tmp_path):
    path = tmp_path / "oe.log"
    path.write_text("aaaaaaaaaa\nbbbbbbbbbb\ncccccccccc\n", encoding="utf-8")
    assert pc.tail_lines(str(path), max_bytes=15) == ["cccccccccc"]
    assert pc.tail_lines(str(path)) == ["aaaaaaaaaa", "bbbbbbbbbb", "cccccccccc"]
    with pytest.raises(OSError):
        pc.tail_lines(str(tmp_path / "missing.log"))


def test_stamps_round_trip_and_non_stamp_lines_give_none():
    assert pc.parse_stamp("2026-11-20T10:00:00Z INFO component=runtime event=X") == 1795168800.0 and pc.stamp(1795168800.0) == "2026-11-20T10:00:00Z"
    assert pc.parse_stamp("garbage line") is None and pc.parse_stamp("") is None
