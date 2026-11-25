"""
Chỉ báo kỹ thuật thuần của DE: nhận Series/DataFrame giá, trả Series chỉ báo.

File này CHỈ tính chỉ báo. Logic tín hiệu nằm ở de_module/ (MA Cross, Combo, trend), logic quyết định ở decision_engine.py.
    Chỉ báo thuần: sma, ema, macd_hist, atr, prior_high, prior_low.
    Khối trạng thái (nhớ lần xảy ra trước): last_break (chiều của lần phá gần nhất), alternating (bộ lọc xen kẽ: chỉ setup đổi chiều so với setup gần nhất trước nó mới là tín hiệu).

Đầu vào là Series/DataFrame giá hoặc OHLCV (cột lowercase) do data_engine.py đọc từ Redis. Các hàm không có side effect và không sửa input tại chỗ.
File này không import gì trong src/: mọi file khác import nó, không có chiều ngược lại.

SỐ NẾN WARM-UP là kiến thức của CHÍNH chỉ báo nên khai ngay trên hàm tính, bằng ``@warmup(công thức)``: công thức nhận ``need`` và đúng các tham số của hàm mà nó cần, trả số nến chỉ báo đó cần để giá trị đúng.
``need(tên, chu kỳ)`` do cấu hình cấp từ cụm ``warmup`` của de_config.yaml (hằng số, ``WARMUP_NAMES`` là các tên hợp lệ), nên file này không đọc config. Module (chiến lược, yếu tố trend) KHÔNG khai số nến nào: khi nạp config
hệ thống chạy thử module bên trong ``measure_warmup(need)`` và mọi chỉ báo được gọi tự ghi lại mức cần của lời gọi; mức của module = lớn nhất các chỉ báo CỬA SỔ + bộ nhớ của khối trạng thái (``memory=True``: nhớ lần xảy ra
trước, bắt đầu tính từ lúc các chỉ báo kia đã có giá trị). Ngoài ``measure_warmup`` các hàm chạy y hệt không có decorator (chỉ thêm một lần đọc biến ngữ cảnh).
"""

from __future__ import annotations

import contextvars
import functools
import inspect
from collections.abc import Callable
from contextlib import contextmanager
from typing import Any

import numpy as np
import pandas as pd

# Tên các chỉ báo có số nến warm-up khai ở cụm ``warmup`` của de_config.yaml: ĐÚNG các tên này (mỗi công thức ``@warmup`` bên dưới chỉ được gọi ``need`` với tên trong danh sách; test khoá cả hai chiều).
WARMUP_NAMES = ("sma", "ema", "atr", "macd_hist", "prior_high", "prior_low", "last_break", "alternating")
WARMUP_FORMULAS: dict[str, tuple[Callable[..., int], bool]] = {}  # tên hàm chỉ báo -> (công thức, là bộ nhớ của khối trạng thái)
_MEASURE: contextvars.ContextVar[_Measure | None] = contextvars.ContextVar("warmup_measure", default=None)


class _Measure:
    """Bộ ghi mức warm-up đang chạy: ``window`` là lớn nhất các chỉ báo cửa sổ, ``memory`` là lớn nhất các khối trạng thái; ``depth`` > 0 khi đang ở BÊN TRONG một chỉ báo (lời gọi lồng nhau không tính riêng)."""

    def __init__(self, need: Callable[..., int]) -> None:
        self.need = need
        self.window = 0
        self.memory = 0
        self.depth = 0

    @property
    def bars(self) -> int:
        """Số nến warm-up của những gì đã chạy: chỉ báo cửa sổ lớn nhất cộng bộ nhớ của khối trạng thái (nó chỉ bắt đầu nhớ khi các chỉ báo kia đã có giá trị)."""
        return self.window + self.memory


@contextmanager
def measure_warmup(need: Callable[..., int]):
    """Trong khối ``with``, mọi chỉ báo được gọi ở ngoài cùng ghi lại số nến warm-up nó cần (theo ``need``); kết quả ở ``.bars`` của đối tượng trả về. Không ảnh hưởng giá trị chỉ báo trả ra."""
    measure = _Measure(need)
    token = _MEASURE.set(measure)
    try:
        yield measure
    finally:
        _MEASURE.reset(token)


def warmup(formula: Callable[..., int], *, memory: bool = False) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Khai số nến warm-up của một chỉ báo, đặt ngay trên hàm tính. ``formula(need, <tham số của hàm>)`` chỉ liệt kê các tham số nó cần (đúng tên tham số của hàm chỉ báo, sai tên là TypeError lúc import) và trả số nến;
    ``memory=True`` cho khối trạng thái (xem docstring đầu file)."""

    def decorate(function: Callable[..., Any]) -> Callable[..., Any]:
        parameters = list(inspect.signature(function).parameters)
        wanted = list(inspect.signature(formula).parameters)[1:]
        unknown = [name for name in wanted if name not in parameters]
        if unknown:
            raise TypeError(f"warmup formula of {function.__name__} uses parameters the function does not have: {', '.join(unknown)}")
        WARMUP_FORMULAS[function.__name__] = (formula, memory)
        signature = inspect.signature(function)

        @functools.wraps(function)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            measure = _MEASURE.get()
            if measure is None or measure.depth:
                return function(*args, **kwargs)
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            bars = int(formula(measure.need, **{name: bound.arguments[name] for name in wanted}))
            if memory:
                measure.memory = max(measure.memory, bars)
            else:
                measure.window = max(measure.window, bars)
            measure.depth += 1
            try:
                return function(*args, **kwargs)
            finally:
                measure.depth -= 1

        return wrapper

    return decorate


@warmup(lambda need, period: need("sma", period))
def sma(series: pd.Series, period: int) -> pd.Series:
    """Trung bình động đơn giản: rolling window cố định, cần đủ ``period`` điểm mới có giá trị đầu tiên (các vị trí đầu là NaN)."""
    return series.astype(float).rolling(int(period)).mean()


@warmup(lambda need, period: need("ema", period))
def ema(series: pd.Series, period: int) -> pd.Series:
    """Trung bình động hàm mũ: pandas ewm với adjust=False (alpha = 2 / (period + 1)), không hiệu chỉnh bias ở đầu chuỗi."""
    return series.astype(float).ewm(span=int(period), adjust=False).mean()


def _wilder_smooth(series: pd.Series, period: int) -> pd.Series:
    """
    Làm mượt Wilder đúng seed của TradingView (`ta.rma`): bar hợp lệ đầu tiên = SMA(period) của input, các bar sau mới chạy đệ quy alpha*x + (1-alpha)*prev với alpha = 1/period.

    Khác với `series.ewm(alpha=1/period, adjust=False)` thuần: cách đó seed bằng đúng 1 điểm dữ liệu đầu tiên nên lệch tới vài % so với TradingView ở các bar đầu và hội tụ chậm
    (đo thật: period=5 lệch 2,5% tại bar đầu, cần +24 bar mới về dưới 0,01%; period=14 lệch 4,2%, cần +81 bar). `min_periods=period` của cách đó chỉ CHE NaN, không seed lại bằng SMA.
    """
    period = max(1, int(period))
    values = series.astype(float)
    out = pd.Series(np.nan, index=values.index, dtype=float)
    if len(values) < period:
        return out
    tail = values.iloc[period - 1 :].copy()
    tail.iloc[0] = values.iloc[:period].mean()
    out.iloc[period - 1 :] = tail.ewm(alpha=1 / period, adjust=False).mean().to_numpy()
    return out


@warmup(lambda need, slow, signal: need("macd_hist", slow + signal))
def macd_hist(series: pd.Series, *, fast: int, slow: int, signal: int) -> pd.Series:
    """MACD Histogram = đường MACD - đường signal, với MACD = EMA(fast) - EMA(slow) và signal = EMA(MACD, signal). Dương khi động lực tăng, âm khi giảm."""
    close = series.astype(float)
    macd_line = ema(close, int(fast)) - ema(close, int(slow))
    return macd_line - ema(macd_line, int(signal))


@warmup(lambda need, period: need("atr", period))
def atr(df: pd.DataFrame, period: int) -> pd.Series:
    """Average True Range theo làm mượt Wilder. ``df`` cần các cột high, low, close; các bar đầu (chưa đủ ``period``) là NaN."""
    prev_close = df["close"].shift(1)
    true_range = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    return _wilder_smooth(true_range, int(period))


@warmup(lambda need, period: need("prior_high", period))
def prior_high(series: pd.Series, period: int) -> pd.Series:
    """Giá trị cao nhất của ``period`` nến TRƯỚC nến hiện tại (không gồm nến hiện tại nên không nhìn trước); ``period`` nến đầu là NaN."""
    return series.astype(float).shift(1).rolling(int(period)).max()


@warmup(lambda need, period: need("prior_low", period))
def prior_low(series: pd.Series, period: int) -> pd.Series:
    """Giá trị thấp nhất của ``period`` nến TRƯỚC nến hiện tại (không gồm nến hiện tại nên không nhìn trước); ``period`` nến đầu là NaN."""
    return series.astype(float).shift(1).rolling(int(period)).min()


@warmup(lambda need: need("last_break"), memory=True)
def last_break(up: Any, down: Any) -> np.ndarray:
    """Chiều của lần PHÁ gần nhất, giữ nguyên cho tới khi có lần phá ngược: +1 nếu lần phá gần nhất là phá lên (``up`` đúng, ``down`` sai), -1 nếu phá xuống, 0 trước lần phá đầu tiên. ``up`` và ``down`` là hai mảng
    bool cùng độ dài (nến phá lên / phá xuống); nến phá cả hai phía cùng lúc (hoặc không phá phía nào) giữ nguyên chiều cũ. Trả mảng int64."""
    up, down = np.asarray(up, dtype=bool), np.asarray(down, dtype=bool)
    changes = np.where(up & ~down, 1.0, np.where(down & ~up, -1.0, np.nan))
    return pd.Series(changes).ffill().fillna(0).to_numpy().astype(np.int64)


@warmup(lambda need: need("alternating"), memory=True)
def alternating(setup: Any) -> np.ndarray:
    """Điều kiện xen kẽ: setup (+1 BUY, -1 SELL, 0 không có) chỉ thành tín hiệu khi chiều của setup gần nhất TRƯỚC nến này (kể cả setup đã không thành tín hiệu vì cùng chiều) khác chiều của nó; nến không có setup không đổi
    trạng thái. Chưa có setup nào trước đó thì setup đầu tiên luôn là tín hiệu. Trả mảng cùng kiểu số với ``setup`` (0 ở nến không phải tín hiệu)."""
    setup = np.asarray(setup)
    previous = pd.Series(setup).replace(0, np.nan).ffill().shift(1).to_numpy()  # NaN khi chưa có setup nào trước đó
    return np.where(setup == previous, 0, setup)
