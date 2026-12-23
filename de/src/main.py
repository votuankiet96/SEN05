"""Lối vào mỏng của một tiến trình DE: ``python -m de.src.main --runner --lane <module>`` (chạy MỘT chiến lược hoặc MỘT yếu tố trend đã đăng ký ở config trên nến của nguồn, ghi kết quả
vào db0), ``--publisher`` (đọc kết quả module và nến, ra tín hiệu cuối vào db0 và báo kênh) hoặc ``--load-config [FILE]`` (nạp các cụm của de_config.yaml hoặc một file ``--config-export`` lên Redis rồi thoát).

Chỉ đọc tham số dòng lệnh, bắt SIGTERM rồi giao cho ``configuration.run_runner`` / ``run_publisher`` / ``run_load_config``: mọi điều phối nằm ở configuration.py. Redis là nguồn config: tiến trình khởi động mà
Redis chưa có config thì ghi ``config_error`` và dừng (không bao giờ tự nạp yaml); nạp lần đầu và nạp lại từ file là ``--load-config`` (cần ``--replace`` khi Redis đã có cụm).
``--lane`` của runner là tên module (khoá ở ``strategies:`` hoặc ``trends:`` của config, vd ``ma_cross``, ``macd``); publisher và ``--load-config`` không nhận ``--lane``.
"""

from __future__ import annotations

import argparse
import logging
import re
import signal
import sys
from collections.abc import Sequence
from pathlib import Path

LOGGER = logging.getLogger("de.src.main")


def _handle_shutdown_signal(signum: int, frame: object) -> None:
    """SIGTERM (systemctl stop gửi SIGTERM, không phải Ctrl+C): raise SystemExit để chạy các khối `finally` đóng kết nối, rồi configuration.run_* ghi dòng event=stopped."""
    LOGGER.info("event=shutdown_signal signal=%s", signal.Signals(signum).name)
    raise SystemExit(0)


def _lane_text(value: str) -> str:
    """Kiểu của tham số --lane: chữ thường, bỏ khoảng trắng hai đầu; hình dạng đúng (``<tên>.<nguồn>`` ở runner, ``<nguồn>`` ở publisher) do ``parse_args`` kiểm vì nó phụ thuộc vai trò."""
    return value.strip().lower()


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """Đọc tham số dòng lệnh. Sau khi đọc: ``lane`` là tên chiến lược hoặc yếu tố (runner), rỗng với vai trò khác."""
    parser = argparse.ArgumentParser(
        prog="de.src.main",
        description="DE: candles -> module results in Redis db0 (--runner), module results -> final signals in Redis db0 (--publisher), de_config.yaml -> Redis (--load-config).",
    )
    role = parser.add_mutually_exclusive_group(required=True)
    role.add_argument("--runner", action="store_true", help="chạy MỘT chiến lược hoặc MỘT yếu tố trend (khoá ở strategies: hoặc trends: của config) và ghi kết quả vào db0 của DE")
    role.add_argument("--publisher", action="store_true", help="đọc kết quả module và nến, ra tín hiệu cuối vào db0 của DE và báo kênh")
    role.add_argument("--load-config", nargs="?", const="", default=None, metavar="FILE", help="nạp các cụm của de_config.yaml (mặc định) hoặc của FILE (yaml hoặc --config-export) lên Redis rồi thoát")
    parser.add_argument("--replace", action="store_true", help="--load-config: cho phép ghi đè khi Redis đã có cụm")
    parser.add_argument("--lane", type=_lane_text, default="", help="runner: tên module (vd ma_cross, macd)")
    args = parser.parse_args(list(argv))
    if args.runner:
        if not re.fullmatch(r"[a-z0-9_]+", args.lane):
            parser.error(f"--runner needs --lane <name> (e.g. ma_cross, macd), got '{args.lane}'")
    elif args.lane:
        parser.error("--lane is for --runner only")
    if args.replace and args.load_config is None:
        parser.error("--replace is for --load-config only")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    signal.signal(signal.SIGTERM, _handle_shutdown_signal)
    from de.src import configuration

    if args.load_config is not None:
        return configuration.run_load_config(Path(args.load_config) if args.load_config else configuration.CONFIG_PATH, replace=args.replace)
    if args.publisher:
        return configuration.run_publisher()
    return configuration.run_runner(lane=args.lane)


if __name__ == "__main__":
    raise SystemExit(main())
