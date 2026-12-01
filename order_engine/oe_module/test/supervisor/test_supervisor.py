"""Test supervisor (src/dashboard/supervisor.py): bật/nhận lại OE lúc khởi động, chạy lại đúng acc khi thẻ đổi (gom sự kiện, kiểm bản mới, giữ OE cũ nếu bản mới hỏng), tự chạy lại khi sập,
dừng khi lỗi cấu hình hoặc sập liên tục, lệnh từ dashboard, và phần đọc log. (Sự kiện Redis, YAML và thẻ cấu hình nằm ở test_config_store.py.) Offline: Redis, bảng tiến trình, kill, spawn và đồng hồ đều là bản giả.
"""

import os
import sys
from collections import deque
from datetime import datetime, timezone

import pytest

import oe_paths

sys.path.insert(0, os.path.join(oe_paths.SRC, "dashboard"))
import supervisor as sv  # noqa: E402

BASE = 1_800_000_000.0


class Clock:
    def __init__(self):
        self.now = BASE

    def sleep(self, seconds):
        self.now += seconds


class FakeStore:
    def __init__(self):
        self.cards, self.runs, self.commands, self.events, self.beats = {}, {}, {}, deque(), []

    def next_event(self, timeout):
        return self.events.popleft() if self.events else None

    def names(self):
        return sorted(self.cards)

    def card(self, name):
        return dict(self.cards.get(name, {}))

    def run_card(self, name):
        return dict(self.runs.get(name, {}))

    def pop_command(self, name):
        return self.commands.pop(name, None)

    def write_run(self, name, mapping):
        self.runs.setdefault(name, {}).update({k: ("" if v is None else str(v)) for k, v in mapping.items()})

    def heartbeat(self, mapping):
        self.beats.append(dict(mapping))


class FakeOS:
    def __init__(self, clock):
        self.clock, self.procs, self.pid, self.killed, self.spawned = clock, [], 100, [], []

    def processes(self):
        return [dict(p) for p in self.procs]

    def kill(self, pid):
        self.killed.append(pid)
        self.procs = [p for p in self.procs if p["pid"] != pid]

    def add(self, name, branch="ctrader", created=None):
        created = int(self.clock.now if created is None else created)  # epoch giây, như process_control.list_processes
        launcher = self.pid
        self.procs += [{"pid": launcher, "ppid": 1, "name": "cmd.exe", "cmd": f"cmd /c C:\\x\\oe_module\\run\\oe_run.bat {branch} {name}", "created": created},
                       {"pid": launcher + 1, "ppid": launcher, "name": "python.exe", "cmd": r'"C:\Python\python.exe" -B "C:\x\oe_module\src\core_engine\main.py"', "created": created}]
        self.pid += 2

    def spawn(self, root, branch, name):
        self.spawned.append((name, self.clock.now))
        self.add(name, branch)

    def die(self, name):
        launcher = [p["pid"] for p in self.procs if p["name"] == "cmd.exe" and p["cmd"].endswith(" " + name)]
        self.procs = [p for p in self.procs if p["pid"] not in launcher and p["ppid"] not in launcher]


class Env:
    def __init__(self, **options):
        self.clock, self.store = Clock(), FakeStore()
        self.os = FakeOS(self.clock)
        self.versions, self.errors, self.valid, self.validated, self.logs = {}, {}, (True, "channels=2"), [], []
        self.sup = sv.Supervisor("C:\\x\\oe_module", self.store, processes=self.os.processes, kill=self.os.kill, spawn=self.os.spawn, validate=self._validate,
                                 log_scan=lambda root, branch, name, since: (self.versions.get(name), self.errors.get(name)),
                                 clock=lambda: self.clock.now, sleep=self.clock.sleep, log=self.logs.append, **options)

    def _validate(self, root, branch, name):
        self.validated.append(name)
        return self.valid

    def card(self, name, version=1, branch="ctrader", enabled="1"):
        self.store.cards[name] = {"version": str(version), "enabled": enabled, "branch": branch, "block": "{}"}

    def tick(self, seconds=0.0, steps=1):
        self.clock.now += seconds
        for _ in range(steps):
            self.sup.step(0)

    def event(self, kind, name):
        self.store.events.append((kind, name))

    def state(self, name):
        return self.store.runs[name]["state"]


@pytest.fixture
def env():
    return Env()


# ----------------------------------------------------------------------------------------------
# Khởi động / nhận lại
# ----------------------------------------------------------------------------------------------

def test_at_startup_every_enabled_account_without_an_oe_is_started_one_gap_apart(env):
    env.card("A"), env.card("B", branch="metatrader")
    env.sup.reconcile_all()
    env.tick()
    assert [n for n, _ in env.os.spawned] == ["A"]  # B chờ đủ khoảng cách để không dồn mọi OE vào một lúc
    env.tick(sv.START_GAP_SECONDS + 0.1)
    assert [n for n, _ in env.os.spawned] == ["A", "B"]
    assert env.state("A") == "running" and env.store.runs["A"]["card_version"] == "1"  # thấy tiến trình ngay khi bật (bảng tiến trình được nhìn lại trước mỗi lần bật) and env.store.runs["A"]["branch"] == "ctrader"


def test_a_running_oe_with_the_current_version_is_adopted_not_restarted(env):
    env.card("A", version=5)
    env.os.add("A", created=BASE - 1000)
    env.versions["A"] = "5"
    env.sup.reconcile_all()
    env.tick(5, steps=2)
    assert env.os.spawned == [] and env.os.killed == [] and env.state("A") == "running" and env.store.runs["A"]["running_version"] == "5"


def test_a_running_oe_on_an_older_version_is_restarted_after_validation(env):
    env.card("A", version=6)
    env.os.add("A", created=BASE - 1000)
    env.versions["A"] = "5"
    env.sup.reconcile_all()
    env.tick(sv.DEBOUNCE_SECONDS + 0.1)
    assert env.validated == ["A"] and len(env.os.killed) == 2 and [n for n, _ in env.os.spawned] == ["A"]


# ----------------------------------------------------------------------------------------------
# Thẻ đổi
# ----------------------------------------------------------------------------------------------

def _running(env, name="A", version=1):
    env.card(name, version=version)
    env.os.add(name, created=BASE - 1000)
    env.versions[name] = str(version)
    env.sup.reconcile_all()
    env.tick(1)


def test_a_new_card_version_restarts_only_that_account_after_the_debounce(env):
    _running(env, "A")
    _running(env, "B")
    env.card("A", version=2)
    env.event("cfg", "A")
    env.tick(1)
    assert env.os.killed == [] and env.os.spawned == []  # chưa đủ 3 giây im lặng
    env.tick(sv.DEBOUNCE_SECONDS)
    killed_names = {p for p in env.os.killed}
    assert env.validated == ["A"] and [n for n, _ in env.os.spawned] == ["A"] and len(killed_names) == 2
    assert env.os.killed[0] % 2 == 0 and env.os.killed[1] == env.os.killed[0] + 1  # launcher (pid chẵn) trước, python con sau
    assert {p["pid"] for p in env.os.procs if p["cmd"].endswith(" B")} and env.state("B") != "starting"  # B không bị đụng


def test_many_events_within_the_debounce_window_cause_one_restart(env):
    _running(env, "A")
    for version in (2, 3, 4):
        env.card("A", version=version)
        env.event("cfg", "A")
        env.tick(1)
    env.tick(sv.DEBOUNCE_SECONDS)
    assert len(env.os.spawned) == 1 and env.validated == ["A"]


def test_an_invalid_new_card_keeps_the_running_oe_and_records_why(env):
    _running(env, "A")
    env.valid = (False, "Configuration error: risk.total_percent must be > 0")
    env.card("A", version=2)
    env.event("cfg", "A")
    env.tick(0)
    env.tick(sv.DEBOUNCE_SECONDS + 0.1)
    assert env.os.killed == [] and env.os.spawned == []
    assert env.state("A") == "invalid_config" and "risk.total_percent" in env.store.runs["A"]["last_error"]


def test_the_version_the_oe_really_loaded_comes_from_its_log(env):
    _running(env, "A", version=1)
    env.card("A", version=2)
    env.event("cfg", "A")
    env.tick(0)
    env.tick(sv.DEBOUNCE_SECONDS + 0.1)
    env.versions["A"] = "2"
    env.tick(sv.OBSERVE_SECONDS + 1)
    assert env.store.runs["A"]["running_version"] == "2" and env.state("A") == "running"


def test_a_card_that_disappears_stops_the_management_but_not_the_oe(env):
    _running(env, "A")
    del env.store.cards["A"]
    env.event("cfg", "A")
    env.tick(sv.DEBOUNCE_SECONDS + 1)
    assert "A" not in env.sup.accounts and env.os.killed == []


def test_disabling_stops_the_oe_and_enabling_starts_it_again_without_resurrecting_a_user_stop(env):
    _running(env, "A")
    env.card("A", version=2, enabled="0")
    env.event("cfg", "A")
    env.tick(1)
    assert len(env.os.killed) == 2 and env.state("A") == "stopped"
    env.card("A", version=3, enabled="1")
    env.event("cfg", "A")
    env.tick(sv.DEBOUNCE_SECONDS + 1, steps=2)
    assert [n for n, _ in env.os.spawned] == ["A"]
    env.store.commands["A"] = "stop"
    env.event("run", "A")
    env.tick(1)
    env.card("A", version=4)
    env.event("cfg", "A")
    env.tick(sv.DEBOUNCE_SECONDS + 1, steps=2)
    assert len(env.os.spawned) == 1  # acc bị người dùng dừng thì thẻ mới KHÔNG tự bật lại nó


# ----------------------------------------------------------------------------------------------
# Sập
# ----------------------------------------------------------------------------------------------

def test_a_crashed_oe_is_started_again_after_the_backoff(env):
    _running(env, "A")
    env.os.die("A")
    env.tick(sv.OBSERVE_SECONDS + 1)
    assert [n for n, _ in env.os.spawned] == ["A"]


def test_three_quick_crashes_mark_the_account_failed_and_a_new_card_gives_it_another_chance(env):
    env.card("A")
    env.sup.reconcile_all()
    for _ in range(40):
        env.tick(11)
        env.os.die("A")
    assert len(env.os.spawned) == sv.CRASH_LIMIT and env.state("A") == "failed" and "without staying up" in env.store.runs["A"]["last_error"]
    env.card("A", version=2)
    env.event("cfg", "A")
    env.tick(sv.DEBOUNCE_SECONDS + 1, steps=2)
    assert len(env.os.spawned) == sv.CRASH_LIMIT + 1


def test_a_configuration_error_in_the_log_stops_the_restart_loop_at_once(env):
    env.card("A")
    env.sup.reconcile_all()
    env.tick()
    env.errors["A"] = "ValueError: accounts.A.risk must be a mapping"
    env.os.die("A")  # OE thoát mã 0 khi lỗi cấu hình ở chế độ chạy thật
    for _ in range(10):
        env.tick(11)
    assert len(env.os.spawned) == 1 and env.state("A") == "failed" and "CONFIGURATION_ERROR" in env.store.runs["A"]["last_error"]


def test_planned_restarts_are_not_counted_as_crashes(env):
    _running(env, "A")
    for version in range(2, 7):
        env.card("A", version=version)
        env.event("cfg", "A")
        env.tick(0)
        env.tick(sv.DEBOUNCE_SECONDS + 1)
        env.versions["A"] = str(version)
        env.tick(sv.OBSERVE_SECONDS + 1)
    assert env.state("A") == "running" and len(env.os.spawned) == 5


# ----------------------------------------------------------------------------------------------
# Lệnh từ dashboard, nhịp tim
# ----------------------------------------------------------------------------------------------

def test_dashboard_commands_stop_start_and_restart(env):
    _running(env, "A")
    env.store.commands["A"] = "stop"
    env.event("run", "A")
    env.tick(1)
    assert len(env.os.killed) == 2 and env.state("A") == "stopped" and env.store.runs["A"]["desired"] == "stop"
    env.tick(60, steps=2)
    assert env.os.spawned == []  # stop không bị "chữa" thành sập
    env.store.commands["A"] = "start"
    env.event("run", "A")
    env.tick(1, steps=2)
    assert [n for n, _ in env.os.spawned] == ["A"]
    env.os.spawned.clear()
    env.store.commands["A"] = "restart"
    env.event("run", "A")
    env.tick(1)
    assert [n for n, _ in env.os.spawned] == ["A"] and env.validated == []  # restart theo lệnh không kiểm lại thẻ


def test_the_supervisor_writes_a_heartbeat(env):
    env.card("A")
    env.sup.reconcile_all()
    env.tick(0)
    env.tick(sv.HEARTBEAT_SECONDS + 1)
    assert len(env.store.beats) == 2 and env.store.beats[-1]["accounts"] == 1 and env.store.beats[-1]["pid"] == os.getpid()


# ----------------------------------------------------------------------------------------------
# Phần đọc log
# ----------------------------------------------------------------------------------------------

def test_scan_log_finds_the_loaded_version_and_the_first_configuration_error(tmp_path):
    folder = tmp_path / "run" / "ctrader" / "logs" / "ACC1"
    folder.mkdir(parents=True)
    (folder / "oe.log").write_text("\n".join([
        "2026-11-20T09:00:00Z INFO component=runtime event=ACCOUNT_STARTUP risk=NONE pid=1 account=ACC1 account_id=1 config_source=yaml config_version=None",
        "2026-11-20T10:00:00Z INFO component=runtime event=ACCOUNT_STARTUP risk=NONE pid=2 account=ACC1 account_id=1 config_source=redis config_version=7",
        "2026-11-20T10:00:05Z CRITICAL component=runtime event=CONFIGURATION_ERROR risk=CRITICAL pid=2 error=ValueError: boom",
        "garbage line"]) + "\n", encoding="utf-8")
    since = datetime(2026, 11, 20, 9, 30, tzinfo=timezone.utc).timestamp()
    assert sv.scan_log(str(tmp_path), "ctrader", "ACC1", since) == ("7", "ValueError: boom")
    assert sv.scan_log(str(tmp_path), "ctrader", "ACC1", since + 7200) == (None, None)
    assert sv.scan_log(str(tmp_path), "ctrader", "NOPE", since) == (None, None)


def test_a_corrected_card_clears_the_invalid_state_without_a_restart(env):
    _running(env, "A", version=1)
    env.valid = (False, "boom")
    env.card("A", version=2)
    env.event("cfg", "A")
    env.tick(0)
    env.tick(sv.DEBOUNCE_SECONDS + 0.1)
    assert env.state("A") == "invalid_config"
    env.card("A", version=1)  # sửa lại đúng bản OE đang chạy
    env.event("cfg", "A")
    env.tick(0)
    env.tick(sv.DEBOUNCE_SECONDS + 0.1)
    assert env.state("A") == "running" and env.store.runs["A"]["last_error"] == "" and env.os.killed == []


def test_an_account_that_joins_through_a_card_event_never_gets_a_second_oe_next_to_the_one_already_running(env):
    """Sự cố thật 2026-11-20 10:41Z: thẻ của acc xuất hiện khi OE (do dashboard bật) đang chạy; supervisor chưa quản acc này, bảng tiến trình còn mới (<10 s) nên thấy "chưa có OE" và bật thêm một bản."""
    env.sup.reconcile_all()
    env.tick(1)  # lượt quan sát gần nhất đã qua, lượt kế còn xa
    env.os.add("Y", created=BASE - 7000)  # OE cũ, chạy từ lúc chưa có thẻ: log không có phiên bản cấu hình
    env.card("Y", version=1)
    env.event("cfg", "Y")
    env.tick(0)
    assert env.os.spawned == [] and env.os.killed == []  # chưa bật thêm, chưa đủ 3 giây im lặng để chạy lại
    env.tick(sv.DEBOUNCE_SECONDS + 0.1)
    assert len(env.os.killed) == 2 and [n for n, _ in env.os.spawned] == ["Y"]  # chạy lại ĐÚNG MỘT lần: dừng bản cũ rồi bật bản mới
    assert len([p for p in env.os.procs if p["name"] == "cmd.exe" and p["cmd"].endswith(" Y")]) == 1  # không lúc nào có hai launcher cùng acc


def test_the_oe_is_never_spawned_when_a_stale_process_table_misses_one_that_is_already_running(env):
    env.card("A")
    env.sup.reconcile_all()
    env.os.spawned.clear()
    env.os.procs.clear()
    env.tick(0)  # một lượt để quan sát: không có OE -> bật
    assert [n for n, _ in env.os.spawned] == ["A"]
    stale_table = env.os.processes()
    env.os.die("A")
    env.sup.next_observe = BASE + 10_000  # lượt quan sát kế tiếp còn rất xa: chỉ phép kiểm ngay trước khi bật mới thấy OE
    env.os.add("A")  # có người (dashboard) bật một OE trong lúc supervisor tưởng chưa có
    env.sup.accounts["A"].instance = None
    env.sup.accounts["A"].next_try = 0.0
    env.tick(0)
    assert [n for n, _ in env.os.spawned] == ["A"] and len([p for p in env.os.procs if p["name"] == "cmd.exe"]) == 1 and stale_table
