"""Mọi thứ trang tổng quan đọc từ MÁY chạy DE (``systemctl --user show`` và file log), tách riêng khỏi phần đọc Redis: chạy DE kiểu khác (vd Docker) thì chỉ thay file này.

CHỈ ĐỌC: lệnh con duy nhất là ``systemctl --user show``; log chỉ mở để đọc. Không trả nguyên văn dòng log nào (dòng lỗi Redis có thể chứa địa chỉ): chỉ giờ, mức, tên ``event`` và vài trường đã lọc.
Không đọc được thì trả None: người gọi ghi "không rõ", không đoán.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

LOG_DIR = Path(__file__).resolve().parents[2] / "logs"
UNIT_FIELDS = "Id,ActiveState,NRestarts,MainPID,ActiveEnterTimestamp"
_LINE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ (\w+)\s+[a-z0-9_]+\[(\d+)\] \S+: (.*)$")
_EVENT = re.compile(r"event=([A-Za-z0-9_]+)")
_VERSION = re.compile(r"(?:config_version|version)=(\d+)")
_PAIR = re.compile(r"symbol=([A-Z0-9]+) timeframe=([A-Z0-9]+)")
_CONFIG_OK = ("startup", "config_reload_skipped")
_LEVELS = ("WARNING", "ERROR", "CRITICAL")


class Unit(NamedTuple):
    active: str  # ActiveState của systemd: active, inactive, failed, activating...
    pid: int
    restarts: int
    since: float | None  # giờ vào active gần nhất, Unix giây


class Record(NamedTuple):
    time: float  # Unix giây (log ghi giờ máy)
    level: str
    pid: int
    event: str
    version: int | None
    pair: tuple[str, str] | None  # (symbol, khung), chỉ ở warmup_incomplete


def read_units(units: Sequence[str], *, run: Callable[..., Any] = subprocess.run) -> dict[str, Unit] | None:
    """MỘT lệnh ``systemctl --user show`` cho mọi unit. Lệnh hỏng thì None; unit mà kết quả không đọc được thì không có trong bảng trả về."""
    try:
        result = run(["systemctl", "--user", "show", "--timestamp=unix", "-p", UNIT_FIELDS, *units], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    found: dict[str, Unit] = {}
    for block in result.stdout.split("\n\n"):
        fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        try:
            stamp = fields.get("ActiveEnterTimestamp", "").removeprefix("@")
            found[fields["Id"]] = Unit(fields["ActiveState"], int(fields["MainPID"]), int(fields["NRestarts"]), float(stamp) if stamp else None)
        except (KeyError, ValueError):
            continue
    return found


def _record(line: str) -> Record | None:
    """Một dòng log thành ``Record``, chỉ với các dòng trang cần (đổi config, warm-up thiếu, cảnh báo, lỗi); dòng khác là None."""
    match = _LINE.match(line)
    if match is None:
        return None
    when, level, pid, text = match.groups()
    found = _EVENT.search(text)
    event = found.group(1) if found else "-"
    if level not in _LEVELS and event not in _CONFIG_OK:
        return None
    version = _VERSION.search(text) if event in _CONFIG_OK else None
    pair = _PAIR.search(text) if event == "warmup_incomplete" else None
    try:
        moment = datetime.strptime(when, "%Y-%m-%d %H:%M:%S").astimezone().timestamp()  # giờ máy
    except ValueError:
        return None
    return Record(moment, level, int(pid), event, int(version.group(1)) if version else None, (pair.group(1), pair.group(2)) if pair else None)


class LogReader:
    """Đọc log của một tiến trình, kể cả các bản đã xoay vòng, và chỉ đọc PHẦN MỚI ở lần sau (nhớ theo inode nên đổi tên khi xoay vòng không làm đọc lại). Byte NUL (RISK-DE-027) bị bỏ trước khi đọc dòng."""

    def __init__(self, log_dir: Path = LOG_DIR) -> None:
        self.log_dir = log_dir
        self._seen: dict[str, dict[int, tuple[int, list[Record], set[int]]]] = {}  # lane -> inode -> (đã đọc tới byte nào, record, pid đã thấy)

    def read(self, lane: str) -> tuple[list[Record], set[int]] | None:
        """(record theo thứ tự thời gian, mọi pid có dòng trong log). Không có file hiện hành hoặc không đọc được thì None."""
        current = self.log_dir / f"de_run_{lane}.log"
        try:
            paths = sorted(self.log_dir.glob(f"{current.name}.*"), reverse=True) + [current]  # .3, .2, .1 rồi bản hiện hành: cũ trước
            old, new = self._seen.get(lane, {}), {}
            records: list[Record] = []
            pids: set[int] = set()
            for path in paths:
                info = path.stat()
                offset, kept, seen = old.get(info.st_ino, (0, [], set()))
                if info.st_size < offset:
                    offset, kept, seen = 0, [], set()
                if info.st_size > offset:
                    with path.open("rb") as handle:
                        handle.seek(offset)
                        data = handle.read()
                    end = data.rfind(b"\n") + 1  # dòng đang ghi dở để lần sau
                    offset += end
                    kept, seen = list(kept), set(seen)
                    for line in data[:end].replace(b"\0", b"").decode("utf-8", errors="replace").splitlines():
                        match = _LINE.match(line)
                        if match:
                            seen.add(int(match.group(3)))
                        record = _record(line)
                        if record:
                            kept.append(record)
                new[info.st_ino] = (offset, kept, seen)
                records.extend(kept)
                pids |= seen
        except OSError:
            return None
        self._seen[lane] = new
        return records, pids
