"""Chuyển config LỒNG kiểu Pha 1 (``redis.candles``, ``redis.output``, ``strategies`` có ``profiles``, ``trends``...) sang tài liệu CỤM (``global`` / ``triggers`` / ``modules`` / ``deploys``) của Pha 2.

Chạy MỘT lần khi đổi yaml host: ``python -m de.src.migrate_config <yaml cũ> <yaml mới>``. Kết quả được ``parse_plan`` kiểm trước khi ghi; file mới giữ phần ``redis`` (servers có mật khẩu, store) nên ghi với quyền 600;
công cụ KHÔNG in nội dung file nào. Nó không bịa giá trị: file cũ thiếu khoá bắt buộc của dạng Pha 1 (ví dụ ``redis.output.keys``) thì dừng và nêu khoá thiếu."""

from __future__ import annotations

import copy
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from de.src import configuration
from de.src.util import module_token

DEFAULT_HOURS = {"enabled": False, "start": "00:00", "end": "21:00", "exempt_symbols": ["BTCUSD"]}


def hours_block(old: Any, warnings: list[str] | None = None) -> dict[str, Any]:
    """``GLOBAL:TRADING_HOURS`` của Pha 3 từ khối cũ (bảy trường) hoặc khối đã ở dạng mới. Dạng cũ: bỏ bảy trường, ghi bốn trường mới với giá trị mặc định và LUÔN ``enabled: false``; khối cũ có ``enforce: true`` thì thêm cảnh báo vào ``warnings`` (công tắc không tự bật). Dạng mới giữ nguyên."""
    if isinstance(old, dict) and not any(name in old for name in configuration.OLD_HOUR_FIELDS):
        return copy.deepcopy(old)
    if warnings is not None and isinstance(old, dict) and old.get("enforce") is True:
        warnings.append("the old trading_hours had enforce: true; the new cluster is written with enabled: false (turning it on is the Owner's D3 act: --config-set GLOBAL:TRADING_HOURS enabled=true --yes)")
    return copy.deepcopy(DEFAULT_HOURS)


def to_clusters(legacy: dict[str, Any]) -> dict[str, Any]:
    """Đổi config lồng kiểu cũ (``redis.candles``, ``strategies`` với ``profiles``...) sang tài liệu CỤM của 2a (``global``, ``triggers``, ``modules``, ``deploys``). Dùng cho test: các test dựng config cũ rồi đổi từng trường,
    nên giữ hình dạng cũ ở fixture và đổi sang cụm ngay trước ``parse_plan``. Mỗi (chiến lược, profile, symbol) thành một cặp cụm TRIGGER + DEPLOY, mỗi (yếu tố, symbol, khung) được tham chiếu thành một cụm MODULE. Hai profile cùng
    (chiến lược, symbol, khung trigger) là ValueError (như config cũ)."""
    legacy = copy.deepcopy(legacy)
    redis_cfg, candles, output = legacy["redis"], legacy["redis"]["candles"], legacy["redis"]["output"]
    symbols = [str(item).upper() for item in candles["symbols"]]
    live_block = {"log_level": legacy["live"]["log_level"]}
    for symbol, digits in legacy["live"].get("price_decimals", {}).items():
        live_block[f"price_decimals_{symbol}"] = digits
    for key in ("socket_timeout_seconds", "socket_connect_timeout_seconds", "healthcheck_interval_seconds", "reconnect_delay_seconds"):
        if key in redis_cfg:
            live_block[key] = redis_cfg[key]
    candles_block = {key: candles[key] for key in ("server", "db", "key_prefix", "symbols", "timeframes", "snapshot_bars", "process_on_startup")}
    if "source_max_bars" in candles:
        candles_block["source_max_bars"] = candles["source_max_bars"]
    output_block = {key: output[key] for key in ("server", "db", "order_types", "default_price_decimals", "retention_seconds", "retention_max_entries")}
    output_block.update(key_trend=output["keys"]["trend_result"], key_raw=output["keys"]["strategy_signal"], key_final=output["keys"]["final_signal"], side_BUY=output["side_codes"]["BUY"], side_SELL=output["side_codes"]["SELL"])
    warmup_block = {f"{name}_{part}": value for name, rule in legacy["warmup"].items() for part, value in rule.items()}
    triggers: dict[str, Any] = {}
    deploys: dict[str, Any] = {}
    modules: dict[str, Any] = {}
    validity_keys = ("validity_seconds", "validity_bars")
    for name, block in legacy["strategies"].items():
        shared = {key: value for key, value in block.items() if key not in ("file", "params", "profiles")}
        for profile in block.get("profiles", {"default": {}}).values():
            merged = {**shared, **profile}
            if any(key in profile for key in validity_keys):
                merged = {key: value for key, value in merged.items() if key not in validity_keys or key in profile}
            wanted = symbols if str(merged["symbols"]).lower() == "all" else [str(item).upper() for item in merged["symbols"]]
            for symbol in wanted:
                cluster_id = f"{module_token(name)}_{symbol}_{str(merged['trigger']).upper()}"
                if cluster_id in triggers:
                    raise ValueError(f"profiles of '{name}' both run {symbol} on {merged['trigger']}: each (strategy, symbol, trigger timeframe) needs exactly one profile")
                triggers[cluster_id] = {"type": name, "file": block["file"], "rev": 1, **block["params"]}
                refs = []
                for trend_name, frame in merged["trend"].items():
                    module_id = f"{module_token(trend_name)}_{symbol}_{str(frame).upper()}"
                    trend = legacy["trends"][trend_name]
                    modules[module_id] = {"name": trend_name, "type": trend["type"], "rev": 1, **{key: value for key, value in trend.items() if key != "type"}}
                    refs.append(f"MODULE:{module_id}")
                deploy = {"enabled": True, "trigger": f"TRIGGER:{cluster_id}", "trends": refs}
                deploy.update({key: merged[key] for key in ("order_type", "atr_period", "max_shift_bars", "trend_wait_seconds", *validity_keys) if key in merged})
                deploys[cluster_id] = deploy
    return {
        "global": {"candles": candles_block, "output": output_block, "warmup": warmup_block, "live": live_block, "trading_hours": hours_block(legacy["trading_hours"])},
        "triggers": triggers, "modules": modules, "deploys": deploys,
    }


def migrate(legacy: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Tài liệu yaml mới từ yaml cũ: phần ``redis`` (servers, store không còn ``keep_versions``) giữ nguyên, phần còn lại là các cụm (``to_clusters``). Đã kiểm bằng ``parse_plan``; sai thì raise, chưa ghi gì."""
    warnings: list[str] = []
    if "global" in legacy:  # đã ở dạng cụm (ví dụ ``--config-export`` của Pha 2): chỉ viết lại GLOBAL:TRADING_HOURS
        document = {key: copy.deepcopy(value) for key, value in legacy.items() if key != "redis"}
        document["global"]["trading_hours"] = hours_block(document["global"].get("trading_hours"), warnings)
        redis_cfg = legacy["redis"]
        configuration.parse_plan(document, configuration.load_servers(redis_cfg))
        return {"redis": copy.deepcopy(redis_cfg), **document}, warnings
    legacy = {**legacy, "trading_hours": hours_block(legacy.get("trading_hours"), warnings)}
    document = to_clusters(legacy)
    redis_cfg = legacy["redis"]
    store = {key: redis_cfg["store"][key] for key in ("server", "db", "key_prefix")}
    configuration.parse_plan(document, configuration.load_servers(redis_cfg))
    return {"redis": {"servers": copy.deepcopy(redis_cfg["servers"]), "store": store}, **document}, warnings


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if len(arguments) != 2:
        print("usage: python -m de.src.migrate_config <old yaml> <new yaml>", file=sys.stderr)
        return 2
    source, target = Path(arguments[0]), Path(arguments[1])
    if target.exists():
        print(f"refused: {target} already exists", file=sys.stderr)
        return 1
    try:
        document, warnings = migrate(configuration.load_yaml(source))
    except (KeyError, TypeError, ValueError) as exc:
        print(f"migration failed, nothing written: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        yaml.safe_dump(document, handle, sort_keys=False, allow_unicode=True)
    for warning in warnings:
        print(f"warning: {warning}", file=sys.stderr)
    print(f"written {target}: {len(document.get('triggers', {}))} triggers, {len(document.get('modules', {}))} modules, {len(document.get('deploys', {}))} deploys")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
