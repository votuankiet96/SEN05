"""Phần XUẤT BẢN của DE (bộ phận phục vụ các module và decision_engine): dựng tên kênh, nội dung và hạn hiệu lực rồi ghi ra db0 của Redis đầu ra. Mọi đầu ra của DE nằm ở MỘT db (db0), ba loại key:

  1. KẾT QUẢ MODULE: LIST ``{strategy_signal}_{CHIẾN LƯỢC}_{SYMBOL}_{KHUNG}`` (tín hiệu thô của chiến lược) hoặc ``{trend_result}_{YẾU TỐ}_{SYMBOL}_{KHUNG}`` (kết quả yếu tố trend); tên lấy từ ``redis.output.keys`` + HASH ``<LIST>:{mốc}`` (``ModuleWriter``; nội dung ``signal_rows`` / ``bias_rows``). MODULE là tên chiến lược (chỉ có dòng ở nến ỨNG VIÊN có tín hiệu) hoặc tên yếu tố trend (có dòng ở mọi nến của khung của nó);
  2. TÍN HIỆU CUỐI: LIST ``{final_signal}_{CHIẾN LƯỢC}_{SYMBOL}_{KHUNG}`` (``redis.output.keys.final_signal``) + HASH ``<LIST>:{mốc}`` theo hợp đồng OE (``SignalWriter``; ``build_signal`` rồi ``to_hash_fields``). Key có tên chiến lược (viết hoa, bỏ gạch dưới, như kênh) nên nhiều chiến lược chạy được cùng một (symbol, khung trigger); mỗi (chiến lược, symbol, khung trigger) chỉ có một profile (config kiểm);
  3. KHÔNG CÒN KÊNH PUB/SUB VÀ SỔ GHI NHẬN (từ TASK-DE-20261223-001): OE đọc tín hiệu cuối bằng keyspace event ``hset`` trên HASH ``<LIST>:{mốc}``; HASH đó là dấu vết của lần phát (ghi nguyên tử cùng LIST).
Tên key (``redis.output.keys``), bảng mã chiều lệnh (``redis.output.side_codes``), loại lệnh và số lẻ mặc định đều đến từ config, không viết cứng ở đây.
Tên LIST dùng chung với bên đọc (``data_engine.pair_list_key``), HASH của một mốc do ``redis_connector.write_list_hash`` đặt tên (``{LIST}:{mốc}``). Mốc luôn là giờ MỞ nến, ``YYYY-MM-DD HH:MM:SS`` (UTC).

Hạn hiệu lực: tín hiệu chỉ được phát trong cửa sổ [giờ nến đóng, hạn chót) (``signal_window``); quá hạn thì ``SignalWriter.publish`` bỏ.

File này không giữ tên chiến lược nào và không tự gọi lệnh Redis (nối và ghi do redis_connector làm). Tên chiến lược, loại lệnh, hạn hiệu lực và số lẻ làm tròn do người gọi truyền vào.
Hợp đồng dòng tín hiệu (``build_signal`` đọc từ dòng do decision_engine.decide trả về): ``bartime``, ``signal`` (±1), ``entry_price`` (giá chờ ở lệnh STOP, không ghi ra HASH ở lệnh MARKET), ``atr`` (hữu hạn, làm tròn theo số lẻ của symbol, mặc định 2), tuỳ chọn ``signal_reason``.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping, Sequence
from typing import Any, NamedTuple

import pandas as pd
import redis

from de.src.data_engine import STAMP_FORMAT, candle_key, closing_times, pair_list_key
from de.src.redis_connector import (
    Link,
    hash_exists,
    purge_list_hash,
    trim_lists_before,
    write_list_hash,
    write_list_hash_many,
)

LOGGER = logging.getLogger(__name__)

# Loại lệnh mà mã này biết dựng HASH cho (MARKET: khớp ngay, HASH không có field giá; STOP: lệnh chờ ở giá ``stopPrice`` = đỉnh nến phát với BUY, đáy nến phát với SELL). ĐÂY LÀ KHẢ NĂNG CỦA MÃ, không phải lựa chọn vận hành:
# config ``redis.output.order_types`` chỉ được chọn trong tập này (tập con), không thêm loại mới.
SUPPORTED_ORDER_TYPES = ("MARKET", "STOP")
# Hai chiều lệnh của hợp đồng; bảng mã (số) của từng chiều khai ở ``redis.output.side_codes``.
SIDES = ("BUY", "SELL")


def as_utc(value: Any) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        return timestamp.tz_localize("UTC")
    return timestamp.tz_convert("UTC")


def _iso_utc(value: Any) -> str:
    return as_utc(value).isoformat().replace("+00:00", "Z")


def _required_number(row: Any, column: str, decimals: int) -> float:
    value = float(row[column])
    if not math.isfinite(value):
        raise ValueError(f"Signal field '{column}' must be a finite number")
    return round(value, decimals)


# -- hạn hiệu lực --------------------------------------------------------------------------------------------------------------------------------------


def signal_window(length: pd.Timedelta, bartime: Any, validity_seconds: int) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Hiệu lực của tín hiệu ở nến mở lúc ``bartime``: [giờ nến đóng, hạn chót), hạn chót = giờ nến đóng + ``validity_seconds``. ``length`` là độ dài khung của nến (configuration.timeframe_duration)."""
    valid_from = as_utc(bartime) + length
    return valid_from, valid_from + pd.Timedelta(seconds=int(validity_seconds))


# -- tên, nội dung -------------------------------------------------------------------------------------------------------------------------------------


def module_token(name: str) -> str:
    """Token MODULE hoặc chiến lược trong tên key và kênh Redis: viết hoa, bỏ dấu gạch dưới (``ma_cross`` thành ``MACROSS``), nên không token nào chứa ký tự phân cách ``_``.
    Chỉ là TÊN: field ``strategy`` và ``clientOrderId`` trong HASH vẫn giữ tên thật của chiến lược."""
    return name.upper().replace("_", "")


def _stamp(value: Any) -> str:
    return pd.Timestamp(value).strftime(STAMP_FORMAT)


def signal_rows(frame: pd.DataFrame, length: pd.Timedelta) -> list[tuple[str, dict[str, str]]]:
    """Các nến CÓ tín hiệu của bảng đã qua hàm ``detect`` của một file chiến lược thành dòng ghi ``(mốc, field)``: ``close_time`` (giờ đóng thật của nến, ``data_engine.closing_times``), ``signal`` (1 hoặc -1) và ``reason``. Nến không có tín hiệu thì không có dòng."""
    marked = frame["signal"] != 0
    return [
        (_stamp(row.bartime), {"close_time": _stamp(close), "signal": str(int(row.signal)), "reason": str(row.signal_reason)})
        for row, close in zip(frame.loc[marked].itertuples(), closing_times(frame, length).loc[marked], strict=True)
    ]


def bias_rows(frame: pd.DataFrame, length: pd.Timedelta) -> list[tuple[str, dict[str, str]]]:
    """MỌI nến của bảng đã qua một hàm ``bias_<tên>`` của de_module.trend (cột ``trend_bias``) thành dòng ghi ``(mốc, field)``: ``close_time`` (giờ đóng thật của nến, ``data_engine.closing_times``) và ``trend_bias`` (1, -1 hoặc 0)."""
    return [
        (_stamp(row.bartime), {"close_time": _stamp(close), "trend_bias": str(int(row.trend_bias))})
        for row, close in zip(frame.itertuples(), closing_times(frame, length), strict=True)
    ]


def build_signal(
    *,
    strategy: str,
    timeframe: str,
    symbol: str,
    row: Any,
    valid_from: pd.Timestamp,
    valid_until: pd.Timestamp,
    order_type: str,
    order_types: Sequence[str],
    decimals: int,
) -> tuple[str, str, dict[str, Any]]:
    """Dựng payload nội bộ (chưa phải tên field Redis); ``to_hash_fields`` là nơi DUY NHẤT dịch nó thành thứ được ghi vào HASH.

    Trả về ``(signal_id, stamp, payload)``. `signal_id` thành ``clientOrderId`` trên dây; `stamp` là bartime theo đúng định dạng mốc của Core, dùng đặt tên HASH.
    ``order_types`` là các loại lệnh config cho phép (``redis.output.order_types``); ``decimals`` là số lẻ làm tròn entry và atr (do người gọi tra theo symbol từ live.price_decimals, mặc định ``redis.output.default_price_decimals``).
    """
    strategy = strategy.lower()
    timeframe = timeframe.upper()
    symbol = symbol.upper()
    bartime = as_utc(row["bartime"])
    bartime_key = bartime.strftime("%Y%m%dT%H%M%SZ")
    signal_id = f"{strategy}:{timeframe}:{symbol}:{bartime_key}"
    stamp = bartime.strftime(STAMP_FORMAT)

    side_value = int(row["signal"])
    if side_value not in (-1, 1):
        raise ValueError("Only BUY/SELL rows can be published")
    order_type = order_type.upper()
    if order_type not in order_types:
        raise ValueError(f"order_type must be one of {tuple(order_types)}, got '{order_type}'")

    payload = {
        "strategy": strategy,
        "timeframe": timeframe,
        "symbol": symbol,
        "side": "BUY" if side_value == 1 else "SELL",
        "order_type": order_type,
        "bartime": _iso_utc(bartime),
        "signal_id": signal_id,
        "entry": _required_number(row, "entry_price", decimals),
        "atr": _required_number(row, "atr", decimals),
        "valid_from": _iso_utc(valid_from),
        "valid_until": _iso_utc(valid_until),
        "reason": str(row.get("signal_reason", "")),
    }
    return signal_id, stamp, payload


def side_name(code: object, side_codes: Mapping[str, int]) -> str | None:
    """Chiều lệnh (``BUY`` hoặc ``SELL``) của số ``code`` đọc từ field ``tradeSide`` theo bảng ``side_codes`` của config; số lạ (không phải mã của BUY hay SELL) thì None, để người đọc bỏ dòng thay vì đoán chiều."""
    text = str(code).strip()
    for side, number in side_codes.items():
        if text == str(number):
            return side
    return None


def to_hash_fields(payload: dict[str, Any], side_codes: Mapping[str, int]) -> dict[str, str]:
    """Dịch payload nội bộ thành các field HASH cho OE: định danh (symbol, timeframe, strategy, bartime), dữ liệu đặt lệnh theo tên field của ``ProtoOANewOrderReq``
    (tradeSide là SỐ theo ``side_codes`` (``redis.output.side_codes``), orderType, stopPrice, expirationTimestamp là epoch giây, clientOrderId, comment) và hỗ trợ OE (atr, valid_from). ``stopPrice`` chỉ có ở lệnh STOP (giá chờ = entry); lệnh MARKET khớp ngay nên không có field giá."""
    fields = {
        "symbol": str(payload["symbol"]),
        "timeframe": str(payload["timeframe"]),
        "strategy": str(payload["strategy"]).lower(),
        "bartime": str(payload["bartime"]),
        "tradeSide": str(side_codes[str(payload["side"])]),
        "orderType": str(payload["order_type"]),
        "expirationTimestamp": str(int(as_utc(payload["valid_until"]).timestamp())),
        "clientOrderId": str(payload["signal_id"]),
        "comment": str(payload.get("reason", "")),
        "atr": str(payload["atr"]),
        "valid_from": str(payload["valid_from"]),
    }
    if payload["order_type"] == "STOP":
        fields["stopPrice"] = str(payload["entry"])
    return fields


# -- ghi -----------------------------------------------------------------------------------------------------------------------------------------------


class Outcome(NamedTuple):
    """Kết quả xử lý một tín hiệu cuối: ``state`` là một trong expired (chưa phát và đã quá hạn: bỏ) / published (ghi mới và báo kênh) / already_published (đã có từ trước: không làm gì); ``published`` là số mốc ghi mới (0 hoặc 1)."""

    state: str
    published: int


class ModuleWriter:
    """Đầu ra của các module: ghi kết quả của chiến lược và của các yếu tố trend theo List–Hash vào db0 (tiền tố do người gọi truyền vào, lấy từ ``redis.output.keys``).

    Việc nối Redis (tạo kết nối, ping, đóng) và ghi nguyên tử do redis_connector làm. ``client`` cho test thay bằng bản giả; không truyền thì redis_connector tự nối.
    """

    def __init__(
        self,
        *,
        host: str,
        port: int,
        password: str,
        db: int,
        key_prefix: str,
        retention_max_entries: int,
        socket_timeout: float = 5.0,
        connect_timeout: float = 5.0,
        healthcheck_interval: int = 30,
        client: redis.Redis | None = None,
    ) -> None:
        self._key_prefix = key_prefix
        self._retention_max_entries = int(retention_max_entries)
        self._link = Link(
            host=host, port=port, password=password, db=db,
            socket_timeout=socket_timeout, connect_timeout=connect_timeout, healthcheck_interval=healthcheck_interval, client=client,
        )
        self._client = self._link.client

    def ping(self) -> None:
        self._link.ping()

    def close(self) -> None:
        self._link.close()

    def write(
        self, *, module: str, symbol: str, timeframe: str, rows: Sequence[tuple[str, dict[str, str]]], retention_seconds: int, keep_from: str, cfg: str
    ) -> int:
        """Ghi các dòng ``(mốc, field)`` của một cặp (mỗi mốc đúng một lần, mốc đã có thì bỏ qua) rồi bỏ khỏi LIST các mốc cũ hơn ``keep_from`` (đầu cửa sổ nến đang tính), để LIST chỉ giữ đúng cửa sổ.
        ``retention_seconds`` là hạn lưu của mỗi HASH. ``cfg`` (bắt buộc) là dấu vân tay của cụm, ghi vào MỌI hàng để bộ đọc bỏ hàng của cấu hình khác. Trả về số mốc thật sự được ghi mới."""
        list_key = pair_list_key(self._key_prefix, symbol, timeframe, module_token(module))
        written = write_list_hash_many(
            self._client,
            [
                {"list_key": list_key, "stamp": stamp, "fields": {**fields, "cfg": cfg}, "retention_seconds": retention_seconds, "max_entries": self._retention_max_entries}
                for stamp, fields in rows
            ],
        )
        trim_lists_before(self._client, [(list_key, keep_from)])
        return written


    def purge_stale(self, *, module: str, symbol: str, timeframe: str, cfg: str, dry_run: bool = False) -> int:
        """Dọn các mốc của LIST (symbol, khung, module) mà HASH có ``cfg`` khác ``cfg`` mong đợi hoặc không có ``cfg`` (kèm HASH của chúng), bằng MỘT script Lua idempotent trên đúng key của cặp này. ``dry_run`` chỉ đếm, không xoá.
        Trả về số mốc (đã) bị xoá; chạy lần hai, hoặc khi mọi hàng đã đúng cfg, trả 0. KHÔNG chạm tín hiệu cuối (``SignalWriter``): chúng ở key khác và không bao giờ bị dọn tự động."""
        return purge_list_hash(self._client, pair_list_key(self._key_prefix, symbol, timeframe, module_token(module)), cfg, dry_run=dry_run)


class SignalWriter:
    """Đầu ra của decision_engine: nhận dòng tín hiệu cuối, kiểm hạn hiệu lực rồi ghi tín hiệu theo List–Hash vào db0 (một lệnh nguyên tử, không PUBLISH, không sổ: OE đọc bằng keyspace event ``hset`` của HASH).

    ``price_decimals`` (live.price_decimals) là số lẻ làm tròn entry/atr của từng symbol; symbol không khai dùng ``default_price_decimals`` (``redis.output.default_price_decimals``).
    ``side_codes`` (BUY, SELL -> số) và ``order_types`` là bảng mã và loại lệnh của config (``redis.output``). Việc nối Redis và ghi nguyên tử do redis_connector làm.
    ``client`` cho test thay bằng bản giả; không truyền thì redis_connector tự nối.
    """

    def __init__(
        self,
        *,
        host: str,
        port: int,
        password: str,
        db: int,
        key_prefix: str,
        side_codes: Mapping[str, int],
        order_types: Sequence[str],
        default_price_decimals: int,
        retention_seconds: int,
        retention_max_entries: int,
        price_decimals: Mapping[str, int] | None = None,
        socket_timeout: float = 5.0,
        connect_timeout: float = 5.0,
        healthcheck_interval: int = 30,
        client: redis.Redis | None = None,
    ) -> None:
        self._price_decimals = dict(price_decimals or {})  # symbol -> số lẻ làm tròn entry/atr; symbol không có dùng default_price_decimals
        self._key_prefix = key_prefix
        self._side_codes = {str(side): int(code) for side, code in side_codes.items()}
        self._order_types = tuple(order_types)
        self._default_price_decimals = int(default_price_decimals)
        self._retention_seconds = int(retention_seconds)
        self._retention_max_entries = int(retention_max_entries)
        self._link = Link(
            host=host, port=port, password=password, db=db,
            socket_timeout=socket_timeout, connect_timeout=connect_timeout, healthcheck_interval=healthcheck_interval, client=client,
        )
        self._client = self._link.client

    def ping(self) -> None:
        self._link.ping()

    def close(self) -> None:
        self._link.close()

    def publish(
        self, *, strategy: str, timeframe: str, symbol: str, row: pd.Series, length: pd.Timedelta, validity_seconds: int, order_type: str, now: pd.Timestamp
    ) -> Outcome:
        """Xử lý một dòng tín hiệu cuối. Mốc đó đã có trong db (phát từ trước) thì không ghi lại, còn hạn hay hết hạn đều vậy: ``already_published``. Chưa có và ``now`` đã tới hạn chót
        (giờ nến đóng cộng hiệu lực) thì bỏ: ``expired``. Chưa có và còn hạn thì ghi: ``published``. Chỉ ``expired`` là tín hiệu bị bỏ thật.
        ``length`` là độ dài khung vào lệnh (configuration.timeframe_duration), ``timeframe`` chỉ dùng đặt tên."""
        valid_from, valid_until = signal_window(length, row["bartime"], validity_seconds)
        list_key = pair_list_key(self._key_prefix, symbol, timeframe, module_token(strategy))
        if as_utc(now) >= valid_until:
            if hash_exists(self._client, candle_key(list_key, _stamp(row["bartime"]))):
                LOGGER.info("event=signal_already_published strategy=%s symbol=%s timeframe=%s bartime=%s", strategy, symbol, timeframe, _stamp(row["bartime"]))
                return Outcome("already_published", 0)
            LOGGER.info("event=signal_expired strategy=%s symbol=%s timeframe=%s bartime=%s", strategy, symbol, timeframe, _stamp(row["bartime"]))
            return Outcome("expired", 0)

        signal_id, stamp, payload = build_signal(
            strategy=strategy, timeframe=timeframe, symbol=symbol, row=row, valid_from=valid_from, valid_until=valid_until, order_type=order_type,
            order_types=self._order_types, decimals=self._price_decimals.get(symbol.upper(), self._default_price_decimals),
        )
        created = write_list_hash(
            self._client,
            list_key=list_key,
            stamp=stamp,
            fields=to_hash_fields(payload, self._side_codes),
            retention_seconds=self._retention_seconds,
            max_entries=self._retention_max_entries,
        )
        if not created:
            LOGGER.info("event=signal_already_published strategy=%s symbol=%s timeframe=%s bartime=%s", strategy, symbol, timeframe, _stamp(row["bartime"]))
            return Outcome("already_published", 0)
        LOGGER.info("event=signal_published strategy=%s symbol=%s timeframe=%s side=%s signal_id=%s", strategy, symbol, timeframe, payload["side"], signal_id)
        return Outcome("published", 1)
