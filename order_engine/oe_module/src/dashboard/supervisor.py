"""Supervisor của OE: giữ cho mỗi acc có thẻ cấu hình trên Redis (OE_CFG_<ACC>) có đúng MỘT OE chạy theo cấu hình mới nhất.

  * Lúc khởi động (và lúc nối lại Redis hoặc sau một lỗi ngoài dự kiến): đối chiếu MỘT lần toàn bộ — acc chưa chạy thì bật (cách nhau vài giây), acc đang chạy thì nhận lại (không chạy lại) trừ khi phiên bản cấu hình đã đổi.
  * Sau đó nghe sự kiện keyspace của Redis (`__keyspace@<db>__:OE_CFG_*`): thẻ đổi -> chờ im 3 giây (gom nhiều lần ghi) -> kiểm bản mới bằng bộ nạp config thật (`print-channels`) ->
    hợp lệ thì dừng rồi bật lại ĐÚNG acc đó; không hợp lệ thì GIỮ NGUYÊN OE đang chạy và ghi lỗi vào OE_RUN_<ACC>.last_error.
  * OE sập: bật lại có giãn cách (10 s, 30 s, 120 s). 3 lần bật trong 5 phút mà không sống nổi 2 phút, hoặc log có CONFIGURATION_ERROR -> đánh dấu `failed`, KHÔNG bật nữa
    cho tới khi thẻ đổi hoặc có lệnh start/restart (OE thoát mã 0 khi lỗi cấu hình ở chế độ chạy thật, nên không thể phân biệt bằng mã thoát).
  * Lệnh từ dashboard qua OE_RUN_<ACC>.command (start | stop | restart): stop đặt desired=stop nên supervisor KHÔNG tự bật lại.
  * Ghi trạng thái ra OE_RUN_<ACC> (state, desired, card_version, running_version, pid, last_error) và nhịp tim OE_SUPERVISOR (pid, beat_at) để dashboard hiển thị.
  * Lỗi ngoài dự kiến (không phải Redis/OS, vd. PowerShell không trả bảng tiến trình): ghi cả traceback vào run/supervisor/supervisor.log, chờ 2 -> 60 giây rồi nối lại và đối chiếu một lần; KHÔNG thoát.
    (stderr của task Windows không đi đâu nên trước đây lỗi loại này làm supervisor biến mất mà không để lại dòng nào.)
Sự kiện keyspace chỉ giao một lần nên mất khi supervisor tắt — đối chiếu lúc khởi động bù cho việc đó; không quét Redis định kỳ. Việc định kỳ duy nhất là xem bảng tiến trình CỦA MÁY NÀY (10 giây một lần).
Không import engine. Bí mật không nằm trên Redis: supervisor chỉ đọc số phiên bản, enabled, branch của thẻ.
Chạy: run\\oe_supervisor.bat (hoặc `python supervisor.py`). Một supervisor duy nhất: bản thứ hai thấy nhịp tim còn mới của bản đầu thì thoát.
"""

import argparse
import os
import re
import sys
import time
import traceback
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import config_store  # noqa: E402
import process_control  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # oe_module/
DEBOUNCE_SECONDS = 3.0
OBSERVE_SECONDS = 10.0
HEARTBEAT_SECONDS = 10.0
STOP_WAIT_SECONDS = 10.0
START_GAP_SECONDS = 3.0  # giãn cách khi bật nhiều acc cùng lúc (khởi động VM)
BACKOFF_SECONDS = (10.0, 30.0, 120.0)
CRASH_WINDOW_SECONDS = 300.0
CRASH_LIMIT = 3
HEALTHY_SECONDS = 120.0  # sống đủ lâu thì coi lần bật là thành công, xoá đếm sập
STARTUP_CHECK_SECONDS = 25.0  # sau khi bật, từng này giây thì xem log có CONFIGURATION_ERROR không
_EVENT = re.compile(r"event=(\w+)")
_VERSION = re.compile(r"config_version=(\S+)")
_ERROR = re.compile(r"error=(.*)$")


# --------------------------------------------------------------------------------------------------
# Việc làm với máy này (tách riêng để test thay bằng bản giả)
# --------------------------------------------------------------------------------------------------

def validate_with_loader(root, branch, name):
    """(ok, thông báo) — bộ nạp config của OE nạp thẻ Redis HIỆN TẠI (`print-channels`; offline, không tạo gì)."""
    count, text = process_control.print_channels(root, branch, name)
    return (True, text.splitlines()[-1]) if count is not None else (False, text[-500:] or "the config loader gave no output")


def scan_log(root, branch, name, since_epoch):
    """(config_version của lần khởi động gần nhất sau `since_epoch` | "none" nếu OE đọc YAML | None nếu chưa thấy, dòng lỗi cấu hình đầu tiên sau đó | None)."""
    try:
        lines = process_control.tail_lines(process_control.log_path(root, branch, name), 2_000_000)
    except OSError:  # OE chưa kịp tạo log
        return None, None
    version, error = None, None
    for line in lines:
        stamp = process_control.parse_stamp(line)
        event = _EVENT.search(line)
        if stamp is None or stamp < since_epoch or not event:
            continue
        if event.group(1) == "ACCOUNT_STARTUP":
            found = _VERSION.search(line)
            version = found.group(1) if found else None
        elif event.group(1) == "CONFIGURATION_ERROR" and error is None:
            found = _ERROR.search(line)
            error = (found.group(1) if found else line)[:300]
    return version, error


# --------------------------------------------------------------------------------------------------
# Supervisor
# --------------------------------------------------------------------------------------------------

@dataclass
class Account:
    name: str
    branch: str
    enabled: bool = True
    card_version: int = 0
    desired: str = "run"  # run | stop
    state: str = "unknown"
    running_version: Optional[int] = None
    instance: Optional[dict] = None
    starts: List[float] = field(default_factory=list)
    next_try: float = 0.0
    dirty_since: Optional[float] = None
    failed: bool = False
    last_error: str = ""
    spawned_at: Optional[float] = None
    startup_checked: bool = True
    disabled_stop: bool = False  # desired=stop vì thẻ có enabled=0 (khác với lệnh stop của người dùng): bật lại enabled thì tự chạy lại
    version_source: Optional[int] = None  # thời điểm khởi động của OE mà running_version đã đọc được từ log
    written: Dict[str, str] = field(default_factory=dict)


class Supervisor:
    def __init__(self, root, store, *, processes=process_control.list_processes, kill=process_control.kill_pid, spawn=process_control.spawn_oe, validate=validate_with_loader,
                 log_scan=scan_log, clock=time.time, sleep=time.sleep, log=print):
        self.root, self.store = root, store
        self._processes, self._kill, self._spawn, self._validate = processes, kill, spawn, validate
        self._log_scan, self._clock, self._sleep, self._log = log_scan, clock, sleep, log
        self.accounts: Dict[str, Account] = {}
        self.next_observe = 0.0
        self.next_heartbeat = 0.0
        self.next_start_slot = 0.0
        self.started_at = clock()

    # ---- nhận biết acc cần quản ----
    def _load_card(self, name):
        """Cập nhật bộ nhớ từ thẻ trên Redis. Thẻ không còn -> thôi quản (OE đang chạy được để yên)."""
        card = self.store.card(name)
        account = self.accounts.get(name)
        if not card:
            if account is not None:
                self._log(f"{name}: the config card is gone — no longer managed; a running OE is left alone")
                del self.accounts[name]
            return None
        if account is None:
            account = self.accounts[name] = Account(name=name, branch=card["branch"])
            self.next_observe = 0.0  # acc mới vào sổ: lượt `step` này phải nhìn bảng tiến trình trước khi quyết định bật hay chạy lại
            previous = self.store.run_card(name)
            account.desired = previous.get("desired", "run")
            if previous.get("running_version", "").isdigit():
                account.running_version = int(previous["running_version"])
        account.branch, account.enabled, account.card_version = card["branch"], card.get("enabled", "1") != "0", int(card["version"])
        return account

    def reconcile_all(self):
        """Đối chiếu MỘT lần toàn bộ (lúc khởi động / nối lại Redis): đọc mọi thẻ, nhận lại OE đang chạy, đánh dấu acc cần chạy lại vì thẻ đã đổi lúc không ai nghe."""
        for name in self.store.names():
            account = self._load_card(name)
            account.dirty_since = self._clock()
            self._apply_enabled(account)
        self._observe(self._clock(), force=True)
        for account in self.accounts.values():
            if account.instance and account.running_version is not None and account.card_version != account.running_version:
                self._log(f"{account.name}: the OE runs configuration v{account.running_version}, the card is v{account.card_version} — will restart")
            elif account.instance:
                account.dirty_since = None  # nhận lại, không chạy lại
            self._publish(account)

    @staticmethod
    def _apply_enabled(account):
        if not account.enabled:
            account.desired, account.disabled_stop = "stop", True
        elif account.disabled_stop:
            account.desired, account.disabled_stop = "run", False

    # ---- sự kiện ----
    def _handle_event(self, kind, name, now):
        if kind == "cfg":
            account = self._load_card(name)
            if account is None:
                return
            self._apply_enabled(account)
            account.dirty_since = now
            account.failed, account.starts = False, []  # thẻ mới = cơ hội mới cho acc đang `failed` (lịch sử sập của cấu hình cũ không tính)
            self._publish(account)
        else:
            command = self.store.pop_command(name)
            account = self.accounts.get(name) or self._load_card(name)
            if command and account is not None:
                self._command(account, command, now)

    def _command(self, account, command, now):
        self._log(f"{account.name}: command {command} from the dashboard")
        self._observe(now, force=True)  # bảng tiến trình có thể cũ tới 10 giây: nhìn lại trước khi hành động
        if command == "stop":
            account.desired = "stop"
        else:  # start | restart
            account.desired, account.failed, account.starts, account.next_try = "run", False, [], 0.0
            if command == "restart" and account.instance:
                self._restart(account, now, force=True)
        self._publish(account)

    # ---- quan sát (bảng tiến trình của máy này) ----
    def _observe(self, now, force=False):
        if not force and now < self.next_observe:
            return
        self.next_observe = now + OBSERVE_SECONDS
        instances, _ = process_control.find_instances(self._processes(), [{"name": a.name, "branch": a.branch} for a in self.accounts.values()])
        for account in self.accounts.values():
            instance = account.instance = instances.get(account.name)
            if instance and instance["mains"]:
                started = instance["started"] or now
                if account.version_source != instance["started"]:  # OE mới (hoặc mới nhận lại): đọc phiên bản cấu hình nó đã nạp, đọc lại mỗi lượt cho tới khi thấy
                    version, _ = self._log_scan(self.root, account.branch, account.name, started - 5)
                    if version is not None:
                        account.running_version = int(version) if version.isdigit() else None
                        account.version_source = instance["started"]
                if now - started >= HEALTHY_SECONDS:
                    account.starts.clear()
                if account.state != "invalid_config":  # giữ cho tới khi có thẻ hợp lệ (xem _act)
                    account.state = "running"
            if not account.startup_checked and account.spawned_at is not None:  # OE vừa bật: có chết vì lỗi cấu hình không
                _, error = self._log_scan(self.root, account.branch, account.name, account.spawned_at - 2)
                if error:
                    account.failed, account.last_error, account.state, account.startup_checked = True, "CONFIGURATION_ERROR: " + error, "failed", True
                    self._log(f"{account.name}: the OE exited with a configuration error — not restarting ({error})")
                elif now - account.spawned_at >= STARTUP_CHECK_SECONDS:
                    account.startup_checked = True
            self._publish(account)

    # ---- hành động ----
    def _stop(self, account):
        if account.instance:
            gone = lambda: account.name not in process_control.find_instances(self._processes(), [{"name": account.name, "branch": account.branch}])[0]  # noqa: E731
            process_control.stop_instance(account.instance, self._kill, gone, wait=STOP_WAIT_SECONDS, clock=self._clock, sleep=self._sleep, poll=0.5)
            account.instance = None
        account.state = "stopped"

    def _start(self, account, now):
        account.starts = [t for t in account.starts if now - t < CRASH_WINDOW_SECONDS]
        if len(account.starts) >= CRASH_LIMIT:
            account.failed, account.state = True, "failed"
            account.last_error = f"{CRASH_LIMIT} starts within {int(CRASH_WINDOW_SECONDS // 60)} minutes without staying up — not restarting (fix the configuration or press Start)"
            self._log(f"{account.name}: {account.last_error}")
            return
        if now < self.next_start_slot:
            return
        self._spawn(self.root, account.branch, account.name)
        self._log(f"{account.name}: starting the OE (configuration v{account.card_version})")
        account.starts.append(now)
        account.dirty_since = None  # OE vừa bật nạp đúng thẻ mới nhất: không còn gì "chờ áp dụng" (sự kiện đến SAU lúc này sẽ đặt lại cờ)
        account.spawned_at, account.startup_checked, account.state = now, False, "starting"
        account.next_try = now + BACKOFF_SECONDS[min(len(account.starts), len(BACKOFF_SECONDS)) - 1]
        self.next_start_slot = now + START_GAP_SECONDS

    def _restart(self, account, now, force=False):
        if not force:
            ok, message = self._validate(self.root, account.branch, account.name)
            if not ok:
                account.state, account.last_error = "invalid_config", "the new card could not be loaded; keeping the running OE: " + message
                self._log(f"{account.name}: {account.last_error}")
                return
        account.last_error = ""
        self._log(f"{account.name}: configuration v{account.running_version} -> v{account.card_version}, restarting")
        self._stop(account)
        account.starts.clear()  # chạy lại có chủ ý không tính là sập
        account.next_try = 0.0
        self.next_start_slot = 0.0
        self._start(account, self._clock())

    def _act(self, account, now):
        if account.desired == "stop":
            if account.instance:
                self._log(f"{account.name}: desired=stop, stopping the OE")
                self._stop(account)
            account.state = "stopped" if not account.instance else account.state
            return
        if not account.instance and not account.failed and account.enabled and now >= account.next_try:
            self._observe(now, force=True)  # bảng tiến trình có thể cũ: nhìn lại ngay trước khi bật để KHÔNG bao giờ bật trùng một OE đang chạy (do dashboard hay tay bật)
        if account.instance:
            if account.dirty_since is not None and now - account.dirty_since >= DEBOUNCE_SECONDS:
                account.dirty_since = None
                if account.running_version is None or account.running_version != account.card_version:
                    self._restart(account, now)
                elif account.state == "invalid_config":  # thẻ đã được sửa về đúng phiên bản OE đang chạy: hết lỗi
                    account.state, account.last_error = "running", ""
            return
        if account.dirty_since is not None and now - account.dirty_since >= DEBOUNCE_SECONDS:
            account.dirty_since = None
        if not account.failed and account.enabled and now >= account.next_try:
            self._start(account, now)

    # ---- ghi trạng thái ----
    def _publish(self, account):
        main = (account.instance or {}).get("mains") or []
        mapping = {"state": account.state, "desired": account.desired, "card_version": account.card_version, "running_version": "" if account.running_version is None else account.running_version,
                   "pid": main[-1] if main else "", "last_error": account.last_error, "branch": account.branch}
        changed = {key: str(value) for key, value in mapping.items() if account.written.get(key) != str(value)}  # chỉ ghi cái đổi: ghi lặp sẽ tự bắn sự kiện keyspace của chính mình
        if changed:
            self.store.write_run(account.name, dict(changed, updated_at=process_control.stamp(self._clock())))
            account.written.update(changed)

    def step(self, timeout=1.0):
        """Một vòng: xử lý các sự kiện đang chờ (tối đa `timeout` giây cho sự kiện đầu), quan sát tiến trình, làm các việc đến hạn, ghi nhịp tim."""
        event = self.store.next_event(timeout)
        while event is not None:
            self._handle_event(event[0], event[1], self._clock())
            event = self.store.next_event(0)
        now = self._clock()
        self._observe(now)
        for account in list(self.accounts.values()):
            self._act(account, now)
            self._publish(account)
        if now >= self.next_heartbeat:
            self.next_heartbeat = now + HEARTBEAT_SECONDS
            self.store.heartbeat({"pid": os.getpid(), "started_at": process_control.stamp(self.started_at), "beat_at": process_control.stamp(now), "accounts": len(self.accounts), "mode": "auto"})


def main(argv=None):
    parser = argparse.ArgumentParser(description="OE supervisor (listens to the config cards on Redis and keeps one OE per account)")
    parser.add_argument("--root", default=ROOT)
    args = parser.parse_args(argv)
    settings = config_store.redis_settings(args.root)
    log_dir = os.path.join(args.root, "run", "supervisor")
    os.makedirs(log_dir, exist_ok=True)

    def log(text):
        line = f"{process_control.stamp(time.time())} {text}"
        print(line, flush=True)
        with open(os.path.join(log_dir, "supervisor.log"), "a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    delay = 2.0
    while True:
        store = config_store.ConfigStore.connect(*settings, timeout=15)
        try:
            other = store.supervisor()
            if other["alive"] and int(other["pid"]) != os.getpid():
                log(f"another supervisor is already running (pid {other['pid']}, heartbeat {other['age_s']} seconds ago) — exiting")
                return 1
            store.subscribe()
            supervisor = Supervisor(args.root, store, log=log)
            log(f"supervisor started (Redis {settings[0]}:{settings[1]}/db{settings[2]}, pid {os.getpid()})")
            supervisor.reconcile_all()
            delay = 2.0
            while True:
                supervisor.step()
        except (config_store.RedisError, OSError) as error:
            log(f"lost the Redis connection ({type(error).__name__}: {error}) — reconnecting in {delay:.0f} seconds, then reconciling once")
            time.sleep(delay)
            delay = min(delay * 2, 60.0)
        except Exception as error:  # lỗi ngoài dự kiến: ghi cả traceback rồi chạy lại như lúc mất Redis (trước đây supervisor thoát mà không để lại dòng nào)
            log(f"unexpected error ({type(error).__name__}: {error}) — reconnecting in {delay:.0f} seconds, then reconciling once\n{traceback.format_exc().rstrip()}")
            time.sleep(delay)
            delay = min(delay * 2, 60.0)
        except KeyboardInterrupt:
            log("supervisor stopped (running OEs are not affected)")
            return 0
        finally:
            store.close()


if __name__ == "__main__":
    sys.exit(main())
