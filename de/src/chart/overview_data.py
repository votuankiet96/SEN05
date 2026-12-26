"""Số liệu của trang tổng quan ``/overview``: tiến trình DE đang chạy ra sao, nến mới nhất của từng symbol, và mỗi lần triển khai chiến lược (kể cả đang tắt).

CHỈ ĐỌC Redis: ``read_clusters`` (script đọc config), ``lindex``, ``hmget``, ``hgetall``; mỗi lần làm mới sáu pipeline. Trạng thái máy (systemd, log) là việc của ``host_state``.
Nguyên tắc: chỉ nói điều đọc được. Nguồn nào hỏng thì ô của nó là ``unknown``. Runner yếu tố trend ghi một hàng cho MỌI nến nên kiểm được là nó đang xử lý (``OK``); runner chiến lược và publisher chỉ ghi khi
có tín hiệu nên chỉ nói được unit đang chạy (``RUNNING``). DE không có lịch thị trường: nến đứng được ghi là "không có nến mới từ ...", không suy ra thị trường đóng.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from de.src import configuration
from de.src.chart import audit_data, chart_data, host_state
from de.src.data_engine import closing_times, pair_list_key
from de.src.redis_connector import make_client, read_clusters
from de.src.util import module_token, side_name

GRACE_SECONDS = 120  # lớn hơn độ trễ Core ghi nến đã đo (tối đa 47 s) và lệch đồng hồ
WARNING_WINDOW_SECONDS = 3600
VERSION_LAG_SECONDS = 60
CACHE_SECONDS = 10
REDIS_TIMEOUT_SECONDS = 3  # Redis treo: mỗi lượt đọc bỏ sau chừng này, không thử lại; xấu nhất ba lượt (config hoặc nến, hàng trend, tín hiệu) cộng 5 s của systemctl vẫn dưới 15 s
QUIET_EVENTS = frozenset({"notify_flags_unverified"})  # lần khởi động nào cũng có (Redis nến cấm CONFIG GET): hiện nhưng không tính
ERROR, CHECK, UNKNOWN, IDLE, OK, RUNNING = "ERROR", "CHECK", "UNKNOWN", "IDLE (turned off)", "OK", "RUNNING"
PUBLISHER = "publisher"

Clock = Callable[[], float]


def _clock_text(moment: float | None) -> str | None:
    return None if moment is None else datetime.fromtimestamp(moment, tz=UTC).strftime("%d/%m %H:%M:%S")


def _stamp_text(stamp: pd.Timestamp) -> str:
    return stamp.strftime("%d/%m %H:%M")


def _decoded(fields: Mapping[str, str]) -> dict[str, Any]:
    return {key: configuration.decode_value(value) for key, value in fields.items() if not key.startswith("_")}


def deployments(clusters: Mapping[str, Mapping[str, str]]) -> list[dict[str, Any]]:
    """Mọi cụm ``DEPLOY:*``, BẬT hay TẮT (``Plan`` bỏ cụm tắt): symbol, khung, chiến lược, các (yếu tố trend, khung)."""
    found = []
    for label in sorted(label for label in clusters if label.startswith("DEPLOY:")):
        cluster_id = label.partition(":")[2]
        deploy = _decoded(clusters[label])
        _, symbol, frame = cluster_id.split("_")
        trends = [(str(configuration.decode_value(clusters[ref]["name"])), ref.rsplit("_", 1)[1]) for ref in deploy["trends"]]
        found.append({"symbol": symbol, "frame": frame, "strategy": str(configuration.decode_value(clusters[f"TRIGGER:{cluster_id}"]["type"])), "on": deploy["enabled"] is True, "trends": trends})
    return found


class Overview:
    """Trạng thái của MỘT máy chủ: kết nối đọc, config đã kiểm theo phiên bản, log đã đọc, lúc thấy phiên bản config hiện tại lần đầu, và bản trả lời gần nhất (nhớ ``CACHE_SECONDS`` giây)."""

    def __init__(
        self,
        local: dict[str, Any],
        *,
        connect: Callable[[dict[str, Any], int], redis.Redis] | None = None,
        units: Callable[[list[str]], dict[str, host_state.Unit] | None] = host_state.read_units,
        log_dir: Path = host_state.LOG_DIR,
        clock: Clock = time.time,
    ) -> None:
        self.local, self.units, self.clock = local, units, clock
        self.logs = host_state.LogReader(log_dir)
        self._connect = connect or self._cached_connect
        self._clients: dict[tuple[Any, ...], redis.Redis] = {}
        self._plan: tuple[dict[str, Any], configuration.Plan] | None = None  # (tài liệu config đã đọc, Plan của nó)
        self._version_seen: tuple[int, float] | None = None
        self._answer: tuple[float, dict[str, Any]] | None = None
        self._lock = threading.Lock()

    def _cached_connect(self, endpoint: dict[str, Any], db: int) -> redis.Redis:
        key = (endpoint["host"], endpoint["port"], db)
        if key not in self._clients:
            client = make_client(host=endpoint["host"], port=endpoint["port"], password=endpoint["password"], db=db, socket_timeout=REDIS_TIMEOUT_SECONDS, connect_timeout=REDIS_TIMEOUT_SECONDS)
            client.set_retry(Retry(NoBackoff(), 0))  # mặc định redis-py thử lại 10 lần: một Redis treo giữ cả trang gần một phút
            self._clients[key] = client
        return self._clients[key]

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            now = self.clock()
            if self._answer is None or not 0 <= now - self._answer[0] < CACHE_SECONDS:
                built = self._build(now)
                self._answer = (self.clock(), built)  # tuổi tính từ lúc ĐỌC XONG: lần đọc chậm không làm kết quả quá hạn ngay
            return self._answer[1]

    # -- đọc ------------------------------------------------------------------------------------------------------------------------------------------

    def _config(self) -> tuple[int, dict[str, dict[str, str]], configuration.Plan] | None:
        store = self.local["store"]
        try:
            found = read_clusters(self._connect(store, store["db"]), store["key_prefix"])
            if found is None:
                return None
            version, clusters = found
            document = configuration.clusters_to_doc(clusters)
            if self._plan is None or self._plan[0] != document:
                self._plan = (document, configuration.parse_plan(document, self.local["servers"]))
        except (redis.RedisError, KeyError, TypeError, ValueError):
            return None
        return version, clusters, self._plan[1]

    def _pipelined(self, endpoint: dict[str, Any], db: int, command: str, calls: list[tuple[Any, ...]]) -> list[Any] | None:
        """Một pipeline gồm cùng một lệnh đọc; Redis hỏng thì None (cả nhóm ``unknown``)."""
        if not calls:
            return []
        try:
            pipe = self._connect(endpoint, db).pipeline(transaction=False)
            for arguments in calls:
                getattr(pipe, command)(*arguments)
            return pipe.execute()
        except redis.RedisError:
            return None

    def _heads(self, plan: configuration.Plan, pairs: list[tuple[str, str]]) -> dict[tuple[str, str], tuple[str, float | None, float]]:
        """(symbol, khung) -> (mốc nến mới nhất, ``tmu``, giờ đóng Unix giây). Cặp không có nến hoặc không đọc được thì không có trong bảng."""
        source = plan.source
        keys = [pair_list_key(source.key_prefix, symbol, frame) for symbol, frame in pairs]
        stamps = self._pipelined(source.endpoint, source.db, "lindex", [(key, 0) for key in keys])
        if stamps is None:
            return {}
        listed = [(pair, key, stamp) for pair, key, stamp in zip(pairs, keys, stamps, strict=True) if stamp]
        rows = self._pipelined(source.endpoint, source.db, "hmget", [(f"{key}:{stamp}", "tmu", "closingtime") for _, key, stamp in listed])
        if rows is None:
            return {}
        frames = pd.DataFrame(
            {
                "symbol": [pair[0] for pair, _, _ in listed],
                "frame": [pair[1] for pair, _, _ in listed],
                "stamp": [stamp for _, _, stamp in listed],
                "tmu": [row[0] for row in rows],
                "bartime": pd.to_datetime([stamp for _, _, stamp in listed], errors="coerce"),
                "closingtime": pd.to_datetime([row[1] for row in rows], format=chart_data.STAMP_FORMAT, errors="coerce"),
            }
        )
        found: dict[tuple[str, str], tuple[str, float | None, float]] = {}
        for frame, group in frames.dropna(subset=["bartime"]).groupby("frame"):
            closes = closing_times(group, configuration.timeframe_duration(frame))
            for row, close in zip(group.itertuples(), closes, strict=True):
                found[(row.symbol, frame)] = (row.stamp, audit_data._tmu(row.tmu), close.tz_localize("UTC").timestamp())
        return found

    def _last_rows(self, plan: configuration.Plan, keys: list[str]) -> list[tuple[str | None, dict[str, str]]] | None:
        """Mốc cuối và HASH của nó cho từng LIST ở Redis đầu ra (mốc None: LIST rỗng; HASH rỗng: đã hết hạn)."""
        stamps = self._pipelined(plan.output, plan.output["db"], "lindex", [(key, -1) for key in keys])
        if stamps is None:
            return None
        rows = self._pipelined(plan.output, plan.output["db"], "hgetall", [(f"{key}:{stamp}",) for key, stamp in zip(keys, stamps, strict=True) if stamp])
        if rows is None:
            return None
        found = iter(rows)
        return [(stamp, dict(next(found)) if stamp else {}) for stamp in stamps]

    # -- dựng trang -----------------------------------------------------------------------------------------------------------------------------------

    def _build(self, now: float) -> dict[str, Any]:
        config = self._config()
        if config is None:
            self._version_seen = None
            processes = self._processes(now, None, None, {}, {})
            return self._answered(now, None, processes, None, None, "cannot read the config from Redis")
        version, clusters, plan = config
        if self._version_seen is None or self._version_seen[0] != version:
            self._version_seen = (version, now)
        deploys = deployments(clusters)
        symbols = list(plan.source.symbols)
        smallest = min(configuration.decode_value(clusters["GLOBAL:CANDLES"]["timeframes"]), key=configuration.timeframe_duration)
        trend_pairs = list(plan.modules)  # (yếu tố, symbol, khung) của các lần triển khai đang BẬT
        wanted = list(dict.fromkeys([*((symbol, frame) for _, symbol, frame in trend_pairs), *((symbol, smallest) for symbol in symbols)]))
        heads = self._heads(plan, wanted)
        keys = [pair_list_key(plan.output["trend_prefix"], symbol, frame, module_token(name)) for name, symbol, frame in trend_pairs]
        rows = self._last_rows(plan, keys)
        trends: dict[tuple[str, str, str], tuple[str, dict[str, str]] | None] | None = None
        if rows is not None:  # hàng của cấu hình khác (cfg khác) coi như không có
            trends = {pair: (stamp, row) if stamp and row.get("cfg") == plan.cfg_of(pair[1], pair[2], pair[0]) else None for pair, (stamp, row) in zip(trend_pairs, rows, strict=True)}
        processes = self._processes(now, version, plan, heads, trends if trends is not None else {}, trends_read=trends is not None, deploys=deploys)
        market = [self._market(now, symbol, smallest, heads.get((symbol, smallest))) for symbol in symbols]
        return self._answered(now, (version, plan), processes, market, self._strategies(now, plan, deploys, heads, trends), None)

    def _answered(self, now: float, config: tuple[int, configuration.Plan] | None, processes: list[dict[str, Any]], market: list[dict[str, Any]] | None, strategies: list[dict[str, Any]] | None, error: str | None) -> dict[str, Any]:
        counts = {status: sum(1 for row in processes if row["status"] == status) for status in (ERROR, CHECK, UNKNOWN)}
        notes = []
        if market and not any(row["state"] == "current" for row in market):
            counts[CHECK] += 1
            notes.append("CHECK: no symbol has a new candle")
        hours = None if config is None else ("ON" if config[1].trading_hours.enabled else "OFF")
        return {
            "now": _clock_text(now), "version": None if config is None else config[0], "tradingHours": hours, "error": error,
            "summary": counts, "notes": notes, "processes": processes, "market": market, "strategies": strategies,
        }

    def _processes(
        self,
        now: float,
        version: int | None,
        plan: configuration.Plan | None,
        heads: Mapping[tuple[str, str], tuple[str, float | None, float]],
        trends: Mapping[tuple[str, str, str], tuple[str, dict[str, str]] | None],
        *,
        trends_read: bool = False,
        deploys: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        modules = list(plan.configured) if plan else []
        names = [*modules, PUBLISHER]
        units = {name: "de-publisher.service" if name == PUBLISHER else f"de-runner@{name}.service" for name in names}
        states = self.units(list(units.values()))
        trend_names = {name for deploy in deploys or [] for name, _ in deploy["trends"]}
        enabled = set() if plan is None else {*plan.strategies, *plan.trend_names(), *([PUBLISHER] if plan.strategies else [])}
        found = []
        for name in names:
            unit = None if states is None else states.get(units[name])
            lane = PUBLISHER if name == PUBLISHER else f"runner_{name}"
            found.append(self._process(now, version, plan, name, lane, unit, name in trend_names, name in enabled, heads, trends, trends_read))
        return found

    def _process(
        self,
        now: float,
        version: int | None,
        plan: configuration.Plan | None,
        name: str,
        lane: str,
        unit: host_state.Unit | None,
        is_trend: bool,
        enabled: bool,
        heads: Mapping[tuple[str, str], tuple[str, float | None, float]],
        trends: Mapping[tuple[str, str, str], tuple[str, dict[str, str]] | None],
        trends_read: bool,
    ) -> dict[str, Any]:
        read = self.logs.read(lane)
        records: list[host_state.Record] = []
        covered = False  # log có dòng của đúng tiến trình đang chạy
        if read is not None and unit is not None and unit.pid:
            start = (unit.since or 0) - 5
            records = [record for record in read[0] if record.pid == unit.pid and record.time >= start]
            covered = unit.pid in read[1]
        running = next((record.version for record in reversed(records) if record.event in ("startup", "config_reload_skipped") and record.version is not None), None)
        last_ok = max((index for index, record in enumerate(records) if record.event in ("startup", "config_reload_skipped")), default=-1)
        config_error = any(record.event == "config_error" for record in records[last_ok + 1 :])
        critical = any(record.level == "CRITICAL" for record in records)
        problems = [record for record in records if record.level in ("WARNING", "ERROR", "CRITICAL")]
        counted = [record for record in problems if record.event not in QUIET_EVENTS and now - record.time <= WARNING_WINDOW_SECONDS]
        last = problems[-1] if problems else None
        row = {
            "name": PUBLISHER if name == PUBLISHER else f"runner {name}",
            "state": "unknown" if unit is None else unit.active,
            "since": None if unit is None or unit.active != "active" else _clock_text(unit.since),
            "restarts": None if unit is None else unit.restarts,
            "config": running,
            "processing": "not verifiable",
            "last": None if last is None else f"{last.level} {last.event} {_clock_text(last.time)}",
            "reasons": [],
        }
        late: list[str] = []
        waiting: list[str] = []
        warming: list[str] = []
        unread: list[str] = []
        if plan is not None and not enabled:
            row["processing"] = "no work"
        elif is_trend and plan is not None:
            pairs = [(symbol, frame) for module, symbol, frame in plan.modules if module == name]
            warmup = {record.pair for record in records if record.event == "warmup_incomplete"}
            seen = self._version_seen[1] if self._version_seen else 0.0
            for symbol, frame in pairs:
                label = f"{symbol} {frame}"
                head = heads.get((symbol, frame))
                if head is None or not trends_read:
                    unread.append(label)
                    continue
                result = trends.get((name, symbol, frame))
                if result is not None and result[0] >= head[0]:
                    continue
                if result is None and (symbol, frame) in warmup:
                    warming.append(label)
                elif head[1] is None:
                    unread.append(label)
                elif now - max(head[1], (unit.since or 0) if unit else 0, seen) > GRACE_SECONDS:
                    late.append(label)
                else:
                    waiting.append(label)
            behind = [*late, *waiting, *warming, *unread]
            row["processing"] = f"{len(pairs) - len(behind)}/{len(pairs)} pairs current" + (f"; not current: {', '.join(behind[:3])}{' ...' if len(behind) > 3 else ''}" if behind else "")
        reasons: list[str] = row["reasons"]
        if unit is None or plan is None:
            row["status"] = UNKNOWN
            reasons.append("cannot read systemctl" if unit is None else "cannot read the config")
            return row
        broken = (["CRITICAL in the log"] if critical else []) + (["config_error not resolved"] if config_error else [])
        if not enabled and not broken:
            row["status"] = IDLE
            return row
        if unit.active != "active":
            broken.append(f"unit is {unit.active}")
        if late:
            broken.append(f"{len(late)} pair(s) behind the candles by more than {GRACE_SECONDS} s")
        check = []
        if unit.restarts > 0:
            check.append(f"restarted {unit.restarts} time(s)")
        if counted:
            check.append(f"{len(counted)} warning/error line(s) in the last hour")
        if running is not None and running != version and self._version_seen and now - self._version_seen[1] > VERSION_LAG_SECONDS:
            check.append(f"uses config v{running}, Redis has v{version}")
        if warming:
            check.append(f"{len(warming)} pair(s) without enough candles to warm up")
        unsure = []
        if read is None or not covered:
            unsure.append("the log of this process cannot be read")
        if unread:
            unsure.append(f"candle or trend row cannot be read for {len(unread)} pair(s)")
        if waiting:
            unsure.append(f"waiting for {len(waiting)} pair(s), less than {GRACE_SECONDS} s")
        for status, why in ((ERROR, broken), (CHECK, check), (UNKNOWN, unsure)):
            if why:
                row["status"] = status
                reasons.extend(why)
                return row
        row["status"] = OK if is_trend else RUNNING
        return row

    def _market(self, now: float, symbol: str, frame: str, head: tuple[str, float | None, float] | None) -> dict[str, Any]:
        row: dict[str, Any] = {"symbol": symbol, "frame": frame, "close": None, "state": UNKNOWN.lower()}
        if head is None:
            return row
        close = head[2]
        row["close"] = _clock_text(close)
        length = configuration.timeframe_duration(frame).total_seconds()
        row["state"] = "current" if now - close <= length + GRACE_SECONDS else f"no new candle since {_clock_text(close)}"
        return row

    def _strategies(
        self,
        now: float,
        plan: configuration.Plan,
        deploys: list[dict[str, Any]],
        heads: Mapping[tuple[str, str], tuple[str, float | None, float]],
        trends: Mapping[tuple[str, str, str], tuple[str, dict[str, str]] | None] | None,
    ) -> list[dict[str, Any]]:
        keys = [pair_list_key(plan.output["signal_prefix"], each["symbol"], each["frame"], module_token(each["strategy"])) for each in deploys]
        signals = self._last_rows(plan, keys)
        views = {
            (name, symbol, chart_data.profile_of(strategy, group, symbol).trigger): label
            for label, (name, strategy, group) in chart_data.views(plan).items()
            for symbol in group.symbols
        }
        found = []
        for index, each in enumerate(deploys):
            symbol, frame, name = each["symbol"], each["frame"], each["strategy"]
            cells = []
            flag = False
            for trend, trend_frame in each["trends"]:
                cell = {"name": f"{trend}@{trend_frame}", "bias": None, "stale": None}
                if each["on"]:
                    result = None if trends is None else trends.get((trend, symbol, trend_frame))
                    head = heads.get((symbol, trend_frame))
                    bias = None if result is None or head is None else {"1": "up", "-1": "down", "0": "flat"}.get(result[1].get("trend_bias", ""))
                    cell["bias"] = bias or "?"
                    if bias and result is not None and head is not None and result[0] < head[0]:
                        cell["stale"] = _stamp_text(pd.Timestamp(result[0]))
                    flag = flag or cell["bias"] == "?" or cell["stale"] is not None
                cells.append(cell)
            signal, last = ("unknown", None) if signals is None else self._signal(now, plan, *signals[index])
            found.append(
                {"symbol": symbol, "frame": frame, "strategy": name, "on": each["on"], "trends": cells, "signal": signal, "last": last, "flag": flag or "unknown" in signal, "view": views.get((name, symbol, frame))}
            )
        return found

    def _signal(self, now: float, plan: configuration.Plan, stamp: str | None, row: Mapping[str, str]) -> tuple[str, dict[str, Any] | None]:
        """Chữ hiện trên trang và, khi đọc được tín hiệu, ``{side, time, valid}`` với ``time`` là ISO UTC CÓ NĂM để trang xếp thứ tự."""
        if not stamp or not row:
            return "none kept (last 7 days)", None
        side = side_name(row.get("tradeSide", ""), plan.output["side_codes"])
        try:
            valid_from = pd.Timestamp(row["valid_from"])
            expires = float(row["expirationTimestamp"])
            moment = valid_from if valid_from.tzinfo else valid_from.tz_localize("UTC")
        except (KeyError, ValueError):
            return "unknown", None
        if side is None or pd.isna(moment):
            return "unknown", None
        moment, valid = moment.tz_convert("UTC"), expires > now
        return f"{side} {_stamp_text(moment)} - {'still valid' if valid else 'expired'}", {"side": side, "time": moment.strftime("%Y-%m-%dT%H:%M:%SZ"), "valid": valid}
