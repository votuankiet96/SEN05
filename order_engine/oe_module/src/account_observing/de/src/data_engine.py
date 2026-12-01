"""Rút gọn của `de/src/data_engine.py` (DE): cách đặt tên key và ĐỌC nến, chép nguyên logic từ DE (2026-11-25). Không có runner, không nghe keyspace, không ghi."""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as pd
import redis

LOGGER = logging.getLogger(__name__)
OHLCV_COLUMNS = ["bartime", "open", "high", "low", "close", "volume"]
_REQUIRED_FINITE_COLUMNS = ("open", "high", "low", "close")
_HASH_FIELDS = ("open", "high", "low", "close", "volume")
STAMP_FORMAT = "%Y-%m-%d %H:%M:%S"


def pair_list_key(key_prefix: str, symbol: str, timeframe: str, module: str = "") -> str:
    """LIST các mốc của một cặp: ``{key_prefix}_{MODULE}_{SYMBOL}_{TIMEFRAME}``, phần nào rỗng (tiền tố, module) thì bỏ. Nến: ``L_CANDLE_US30_M10``; tín hiệu DE: ``L_DE_MACROSS_US30_M10``."""
    return "_".join(part for part in (key_prefix, module.upper(), symbol.upper(), timeframe.upper()) if part)


def candle_key(list_key: str, stamp: str) -> str:
    """HASH giữ một mốc: key LIST của cặp cộng ``":" + stamp``."""
    return f"{list_key}:{stamp}"


def _fetch_rows(client: redis.Redis, list_key: str, stamps: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """Một pipeline HMGET tới HASH của từng mốc nến. Trả (các dòng có dữ liệu, mốc mà HASH chưa có)."""
    pipe = client.pipeline(transaction=False)
    for stamp in stamps:
        pipe.hmget(candle_key(list_key, stamp), *_HASH_FIELDS)
    values = pipe.execute()
    rows: list[dict[str, Any]] = []
    missing: list[str] = []
    for stamp, fields in zip(stamps, values, strict=True):
        if fields is None or all(field is None for field in fields):
            missing.append(str(stamp))
            continue
        row = dict(zip(_HASH_FIELDS, fields, strict=True))
        row["bartime"] = stamp
        rows.append(row)
    return rows, missing


def _frame_from_rows(rows: list[dict[str, Any]], *, symbol: str, timeframe: str) -> pd.DataFrame:
    """Dựng, kiểm và sắp tăng dần bảng OHLCV từ các dòng (thứ tự mới nhất trước như LIST). Giá trị sai thì raise ValueError sau khi ghi log chính các dòng thô."""
    frame = pd.DataFrame(rows, columns=OHLCV_COLUMNS)
    frame["bartime"] = pd.to_datetime(frame["bartime"], format=STAMP_FORMAT, errors="coerce").astype("datetime64[us]")
    for column in _HASH_FIELDS:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    invalid_bartime = frame["bartime"].isna()
    invalid_ohlc = ~np.isfinite(frame[list(_REQUIRED_FINITE_COLUMNS)].to_numpy(dtype="float64")).all(axis=1)
    invalid_mask = invalid_bartime | invalid_ohlc
    if invalid_mask.any():
        LOGGER.error(
            "event=candle_snapshot_invalid symbol=%s timeframe=%s invalid_rows=%d total_rows=%d rows=%s",
            symbol, timeframe, int(invalid_mask.sum()), len(frame), [rows[i] for i in frame.index[invalid_mask]],
        )
        raise ValueError(f"Candle snapshot {symbol}/{timeframe} contains invalid values")
    duplicated_mask = frame["bartime"].duplicated()
    if duplicated_mask.any():
        # Core thỉnh thoảng LPUSH cùng mốc của nến vừa đóng hai lần liền: bỏ bản thừa.
        LOGGER.warning(
            "event=candle_stamp_duplicate symbol=%s timeframe=%s count=%d stamps=%s",
            symbol, timeframe, int(duplicated_mask.sum()), frame.loc[duplicated_mask, "bartime"].dt.strftime(STAMP_FORMAT).tolist(),
        )
        frame = frame.drop_duplicates(subset="bartime", keep="first")
    return frame.sort_values("bartime").reset_index(drop=True)


def read_candles(client: redis.Redis, *, symbol: str, timeframe: str, key_prefix: str, snapshot_bars: int) -> pd.DataFrame:
    """Đọc các nến mới nhất của một cặp thành bảng OHLCV tăng dần, giờ UTC không múi giờ (hai lượt gọi Redis: LRANGE rồi pipeline HMGET). LIST ngắn hơn thì trả ít nến hơn; HASH chưa có của một mốc thì bỏ mốc đó."""
    list_key = pair_list_key(key_prefix, symbol, timeframe)
    stamps = client.lrange(list_key, 0, int(snapshot_bars) - 1)
    if not stamps:
        return pd.DataFrame(columns=OHLCV_COLUMNS)
    rows, missing = _fetch_rows(client, list_key, stamps)
    if missing:
        LOGGER.warning("event=candle_stamp_missing symbol=%s timeframe=%s count=%d sample=%s", symbol, timeframe, len(missing), missing[:5])
    if not rows:
        return pd.DataFrame(columns=OHLCV_COLUMNS)
    return _frame_from_rows(rows, symbol=symbol, timeframe=timeframe)
