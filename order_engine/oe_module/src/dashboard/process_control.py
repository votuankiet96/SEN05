"""Chạm vào OE đang chạy trên MÁY NÀY (dashboard và supervisor dùng chung): liệt kê / nhận diện / bật / dừng tiến trình, chạy MỘT lần các lệnh con của `oe_run.bat` (print-channels, init-state)
và đọc log OE. Không import engine, không đọc config, không nối Redis.
Một acc "đang chạy" khi có tiến trình `cmd /c ...\\oe_run.bat <nhánh> <ACC>`; mọi tiến trình con của nó thuộc acc đó; python main.py không thuộc launcher nào là "lạ".
Dừng = kill launcher trước (để batch không đọc tiếp), rồi con cháu từ sâu lên nông.
"""

import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DETACHED = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | NO_WINDOW
STAMP = "%Y-%m-%dT%H:%M:%SZ"  # mốc giờ đầu mỗi dòng log của OE
LAUNCHER = re.compile(r"oe_run\.bat\"?\s+(ctrader|metatrader)\s+(\S+?)\"?\s*$", re.I)  # KHÔNG khớp khi có thêm chế độ phía sau (check, print-channels...)
MAIN = re.compile(r"core_engine\\main\.py", re.I)
_CHANNELS = re.compile(r"channels=(\d+)")
_PS_LIST = ("$r = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -in 'cmd.exe','python.exe' } | ForEach-Object { "
            "[pscustomobject]@{pid=[int]$_.ProcessId; ppid=[int]$_.ParentProcessId; name=$_.Name; cmd=$_.CommandLine; "
            "created=$(if ($_.CreationDate) { [int64]([DateTimeOffset]$_.CreationDate).ToUnixTimeSeconds() } else { 0 })} }); ConvertTo-Json -InputObject $r -Compress")  # luôn ra mảng; created = epoch giây


# --------------------------------------------------------------------------------------------------
# Tiến trình
# --------------------------------------------------------------------------------------------------

def list_processes():
    """[{pid, ppid, name, cmd, created (epoch giây)}] của mọi cmd.exe và python.exe (PowerShell Get-CimInstance; máy này chưa có psutil)."""
    done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_LIST], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=30, creationflags=NO_WINDOW)
    if done.returncode != 0:
        raise RuntimeError("could not list the processes: " + (done.stderr or "").strip()[:200])
    return json.loads(done.stdout)


def kill_pid(pid):
    subprocess.run(["taskkill", "/PID", str(int(pid)), "/F"], capture_output=True, creationflags=NO_WINDOW)


def clean_env():
    """Môi trường cho OE do dashboard/supervisor bật: bỏ OE_CONFIG và OE_CFG_SUFFIX nếu có (oe_run.bat tôn trọng OE_CONFIG đã đặt sẵn, và OE_CFG_SUFFIX đổi thẻ cấu hình đọc — chỉ bước kiểm
    tra trên bản chờ mới được đặt nó, qua `run_oe(suffix=...)`)."""
    return {key: value for key, value in os.environ.items() if key not in ("OE_CONFIG", "OE_CFG_SUFFIX")}


def spawn_oe(root, branch, account):
    """Bật `oe_run.bat <nhánh> <ACC>` ẩn và tách rời, cwd = thư mục cha của oe_module để không giữ thư mục nào của OE (file .bat tự cd vào run/<nhánh>)."""
    subprocess.Popen(["cmd.exe", "/c", os.path.join(root, "run", "oe_run.bat"), branch, account], cwd=os.path.dirname(root), env=clean_env(), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=DETACHED, close_fds=True)


def find_instances(procs, accounts):
    """({acc: {launchers, pids {pid: độ sâu}, mains, started (epoch giây)}}, [pid python main.py không thuộc launcher nào]). `accounts`: [{name, branch}] — chỉ acc có trong danh sách mới được nhận diện."""
    known = {account["name"]: account["branch"] for account in accounts}
    by_pid = {proc["pid"]: proc for proc in procs}
    children = {}
    for proc in procs:
        children.setdefault(proc["ppid"], []).append(proc["pid"])
    instances, owned = {}, set()
    for proc in procs:
        match = LAUNCHER.search(proc["cmd"] or "") if proc["name"].lower() == "cmd.exe" else None
        if not match or known.get(match.group(2)) != match.group(1).lower():
            continue
        instance = instances.setdefault(match.group(2), {"launchers": [], "pids": {}, "mains": [], "started": None})
        instance["launchers"].append(proc["pid"])
        stack = [(proc["pid"], 0)]
        while stack:
            pid, depth = stack.pop()
            if pid not in instance["pids"]:
                instance["pids"][pid] = depth
                owned.add(pid)
                stack.extend((child, depth + 1) for child in children.get(pid, []))
    for instance in instances.values():
        instance["mains"] = [pid for pid in instance["pids"] if MAIN.search(by_pid[pid]["cmd"] or "")]
        created = [by_pid[pid]["created"] for pid in (instance["mains"] or instance["launchers"]) if by_pid[pid]["created"]]
        instance["started"] = min(created) if created else None
    orphans = [proc["pid"] for proc in procs if proc["name"].lower() == "python.exe" and MAIN.search(proc["cmd"] or "") and proc["pid"] not in owned]
    return instances, orphans


def stop_instance(instance, kill, gone, *, wait, clock=time.monotonic, sleep=time.sleep, poll=0.3):
    """Dừng một OE (`instance` của find_instances): kill launcher trước, rồi con cháu từ sâu lên nông, rồi chờ tối đa `wait` giây tới khi `gone()` báo hết tiến trình.
    `kill`, `gone`, `clock`, `sleep` truyền vào để test thay bằng bản giả. Trả True nếu OE đã hết."""
    for pid in instance["launchers"]:
        kill(pid)
    for pid in sorted((p for p in instance["pids"] if p not in instance["launchers"]), key=lambda p: -instance["pids"][p]):
        kill(pid)
    deadline = clock() + wait
    while clock() < deadline:
        if gone():
            return True
        sleep(poll)
    return gone()


# --------------------------------------------------------------------------------------------------
# Lệnh con của oe_run.bat chạy MỘT lần
# --------------------------------------------------------------------------------------------------

def run_oe(root, branch, name, mode, *, suffix="", timeout=90):
    """`oe_run.bat <nhánh> <ACC> <mode>` chạy một lần (mode: print-channels | init-state) trong môi trường sạch; `suffix` (":STAGED") đặt OE_CFG_SUFFIX để bộ nạp đọc thẻ CHỜ.
    Trả (mã thoát, stdout + stderr đã cắt khoảng trắng); quá hạn thì (-1, lời giải thích) — để vòng của supervisor không chết vì một lệnh treo."""
    env = clean_env()
    if suffix:
        env["OE_CFG_SUFFIX"] = suffix
    try:
        done = subprocess.run([os.path.join(root, "run", "oe_run.bat"), branch, name, mode], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, cwd=os.path.dirname(root), env=env, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        return -1, f"the OE config loader did not answer within {timeout} seconds"
    return done.returncode, ((done.stdout or "") + (done.stderr or "")).strip()


def print_channels(root, branch, name, suffix="", timeout=90):
    """Chạy `print-channels`: chính bộ nạp config của OE (offline, không tạo gì). Trả (số kênh nạp được | None nếu bộ nạp từ chối, output)."""
    code, text = run_oe(root, branch, name, "print-channels", suffix=suffix, timeout=timeout)
    match = _CHANNELS.search(text)
    return (int(match.group(1)) if code == 0 and match else None), text


def init_state(root, branch, name, suffix=""):
    """`init-state`: tạo thẻ META của sổ lệnh trên Redis (chạy lại nhiều lần vô hại). Trả (ok, phần cuối của output)."""
    code, text = run_oe(root, branch, name, "init-state", suffix=suffix)
    return code == 0, text[-400:]


# --------------------------------------------------------------------------------------------------
# Log của OE
# --------------------------------------------------------------------------------------------------

def log_path(root, branch, name):
    return os.path.join(root, "run", branch, "logs", name, "oe.log")


def tail_lines(path, max_bytes=300_000):
    """Các dòng cuối của file (tối đa `max_bytes` byte cuối); dòng đầu của đoạn cắt có thể dở dang nên bị bỏ. OSError nếu không mở được."""
    with open(path, "rb") as handle:
        size = handle.seek(0, os.SEEK_END)
        handle.seek(max(0, size - max_bytes))
        lines = handle.read().decode("utf-8", "replace").splitlines()
    return lines[1:] if size > max_bytes else lines


def parse_stamp(line):
    """Mốc giờ (epoch giây, UTC) ở đầu một dòng log; None nếu dòng không bắt đầu bằng mốc giờ (vd dòng traceback)."""
    try:
        return datetime.strptime(line[:20], STAMP).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def stamp(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime(STAMP)
