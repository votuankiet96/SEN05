"""Lối vào mỏng của một tiến trình DE: ``python -m de.src.main --runner --lane <module>`` (chạy MỘT chiến lược hoặc MỘT yếu tố trend đã đăng ký ở config trên nến của nguồn, ghi kết quả
vào db0), ``--publisher`` (đọc kết quả module và nến, ra tín hiệu cuối vào db0 và báo kênh) hoặc ``--load-config [FILE]`` (nạp các cụm của de_config.yaml hoặc một file ``--config-export`` lên Redis rồi thoát), hoặc ``--list-processes`` / ``--status`` (chỉ đọc), hoặc một lệnh quản trị config: ``--config-list``, ``--config-show CỤM [FIELD]``, ``--config-set CỤM field=giá_trị...
[--yes]``, ``--config-copy CỤM --to CỤM_MỚI``, ``--config-export FILE``, ``--purge-stale [--dry-run]``.

Chỉ đọc tham số dòng lệnh, bắt SIGTERM rồi giao cho ``configuration.run_runner`` / ``run_publisher`` / ``run_load_config``: mọi điều phối nằm ở configuration.py. Redis là nguồn config: tiến trình khởi động mà
Redis chưa có config thì ghi ``config_error`` và dừng (không bao giờ tự nạp yaml); nạp lần đầu và nạp lại từ file là ``--load-config`` (cần ``--replace`` khi Redis đã có cụm).
``--lane`` của runner là tên module (một chiến lược hoặc một yếu tố trend của config TRÊN REDIS, xem ``--list-processes``, vd ``ma_cross``, ``macd``); publisher và ``--load-config`` không nhận ``--lane``.
``--list-processes`` và ``--status`` chỉ đọc Redis (cho run_de.sh).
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
    role.add_argument("--runner", action="store_true", help="chạy MỘT chiến lược hoặc MỘT yếu tố trend (tên trong config trên Redis, xem --list-processes) và ghi kết quả vào db0 của DE")
    role.add_argument("--publisher", action="store_true", help="đọc kết quả module và nến, ra tín hiệu cuối vào db0 của DE và báo kênh")
    role.add_argument("--load-config", nargs="?", const="", default=None, metavar="FILE", help="nạp các cụm của de_config.yaml (mặc định) hoặc của FILE (yaml hoặc --config-export) lên Redis rồi thoát")
    role.add_argument("--list-processes", action="store_true", help="in tên các runner (mỗi dòng một module) theo config trên Redis, chỉ đọc (cho run_de.sh); mã thoát 3 nếu Redis chưa có config, 4 nếu không đọc được")
    role.add_argument("--status", action="store_true", help="in phiên bản config trên Redis và công tắc giờ giao dịch, chỉ đọc (cho run_de.sh); cùng mã thoát như --list-processes")
    role.add_argument("--config-list", action="store_true", help="liệt kê các cụm config trên Redis và phiên bản của lần đổi cuối")
    role.add_argument("--config-show", nargs="+", metavar=("CỤM", "FIELD"), help="in các field của một cụm (hoặc một field)")
    role.add_argument("--config-set", nargs="+", metavar=("CỤM", "field=giá_trị"), help="đổi field của một cụm đang có (kiểm trọn kết quả rồi ghi nguyên tử)")
    role.add_argument("--config-copy", metavar="CỤM", help="chép một DEPLOY (kèm TRIGGER cùng id và các MODULE nó tham chiếu) hoặc một MODULE sang id mới (kèm --to); không chép TRIGGER riêng được")
    role.add_argument("--config-add", metavar="FILE", help="thêm các cụm MỚI (triggers, modules, deploys) của một file yaml")
    role.add_argument("--config-remove", nargs="+", metavar="CỤM", help="xoá DEPLOY:<id> (kèm TRIGGER cùng id và MODULE không còn ai dùng)")
    role.add_argument("--config-export", metavar="FILE", help="xuất mọi cụm ra file yaml (không có bí mật)")
    role.add_argument("--purge-stale", action="store_true", help="dọn hàng kết quả module có cfg khác cfg đang chạy (kèm --dry-run để chỉ đếm)")
    parser.add_argument("--replace", action="store_true", help="--load-config: cho phép ghi đè khi Redis đã có cụm")
    parser.add_argument("--yes", action="store_true", help="xác nhận: --config-set sửa RỘNG (warmup, snapshot_bars) hoặc bật GLOBAL:TRADING_HOURS enabled=true; --load-config file có enabled=true khi Redis đang tắt")
    parser.add_argument("--to", default="", metavar="CỤM_MỚI", help="--config-copy: nhãn của cụm mới")
    parser.add_argument("--dry-run", action="store_true", help="--purge-stale: chỉ đếm, không xoá")
    parser.add_argument("--lane", type=_lane_text, default="", help="runner: tên module (vd ma_cross, macd)")
    args = parser.parse_args(list(argv))
    if args.runner:
        if not re.fullmatch(r"[a-z0-9_]+", args.lane):
            parser.error(f"--runner needs --lane <name> (e.g. ma_cross, macd), got '{args.lane}'")
    elif args.lane:
        parser.error("--lane is for --runner only")
    if args.replace and args.load_config is None:
        parser.error("--replace is for --load-config only")
    if args.yes and not args.config_set and args.load_config is None:
        parser.error("--yes is for --config-set and --load-config only")
    if args.dry_run and not args.purge_stale:
        parser.error("--dry-run is for --purge-stale only")
    if bool(args.to) != bool(args.config_copy):
        parser.error("--to goes with --config-copy (and only with it)")
    if args.config_set and len(args.config_set) < 2:
        parser.error("--config-set needs a cluster and at least one field=value")
    if args.config_show and len(args.config_show) > 2:
        parser.error("--config-show takes a cluster and optionally one field")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    signal.signal(signal.SIGTERM, _handle_shutdown_signal)
    from de.src import configuration

    if args.load_config is not None:
        return configuration.run_load_config(Path(args.load_config) if args.load_config else configuration.CONFIG_PATH, replace=args.replace, yes=args.yes)
    if args.list_processes:
        return configuration.run_inspect("list")
    if args.status:
        return configuration.run_inspect("status")
    if args.config_list:
        return configuration.run_config_command("list", ())
    if args.config_show:
        return configuration.run_config_command("show", args.config_show)
    if args.config_set:
        return configuration.run_config_command("set", args.config_set, yes=args.yes)
    if args.config_copy:
        return configuration.run_config_command("copy", (args.config_copy,), target=args.to)
    if args.config_add:
        return configuration.run_config_command("add", (args.config_add,))
    if args.config_remove:
        return configuration.run_config_command("remove", args.config_remove)
    if args.config_export:
        return configuration.run_config_command("export", (args.config_export,))
    if args.purge_stale:
        return configuration.run_config_command("purge", (), dry_run=args.dry_run)
    if args.publisher:
        return configuration.run_publisher()
    return configuration.run_runner(lane=args.lane)


if __name__ == "__main__":
    raise SystemExit(main())
