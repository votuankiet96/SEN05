"""
Dữ liệu cho chart của DE: dựng JSON mà trang ``chart_page.html`` vẽ. File này CHỈ ĐỌC Redis và KHÔNG làm việc của engine.

Một khung nhìn = (chiến lược, profile) x symbol. Trang gồm:
    * pane giá (khung trigger): nến, dấu tín hiệu THÔ của chiến lược (chấm nhỏ, ở ``{strategy_signal}_*``) và dấu tín hiệu CUỐI sau khi lọc trend (mũi tên BUY/SELL, ở ``{final_signal}_*``); tín hiệu thô mà không có mũi tên
      cuối là bị trend chặn (hoặc hết số nến dời, hoặc nến trend về trễ);
    * mỗi yếu tố trend của profile một pane ở KHUNG RIÊNG của nó: nến (trừ macd), đường chỉ báo của yếu tố (sma: SMA; break: đỉnh/đáy của N nến trước; macd: histogram) tính từ nến Redis bằng chính hàm của
      ``de/src/indicator.py`` và tô màu theo bias đã lưu ở ``{trend_result}_*`` (xanh +1, đỏ -1, xám 0 hoặc chưa có kết quả);
    * khi bấm vào một dấu: từng nến mà engine đã xét: yếu tố nào nhìn nến trend nào, bias bao nhiêu, có cùng chiều không.
Trang thứ hai là trang AUDIT (``audit_data.py``, ``audit_rules.py``): kiểm DE có chạy đúng cơ chế keyspace và luật epoch không; bảng tín hiệu thô và cuối nằm trong ngăn chi tiết của trang đó. Phần đọc tín hiệu
(``load_signals``) dùng chung cho hai trang.
Ở khung trigger còn vẽ các đường TẠO RA tín hiệu thô của chiến lược theo tham số nó khai ở config (``strategy_series``): SMA nhanh/chậm (``fast_ma``/``slow_ma``) hoặc SMA (``ma_period``) trên pane giá, và MACD Histogram
(``macd_fast``/``macd_slow``/``macd_signal``) ở một pane riêng ngay dưới pane giá (histogram tô theo dấu: dương xác nhận BUY, âm xác nhận SELL). ATR không vẽ.

Nguồn dữ liệu (đều là lệnh ĐỌC): nến bằng ``data_engine.read_candles`` (Redis nguồn), kết quả chiến lược/yếu tố bằng ``data_engine.read_module``, tín hiệu cuối (List-Hash ``{final_signal}_*``) bằng ``read_signals``
ở đây. Nến trend mà engine tham chiếu cho từng nến trigger được chọn bằng CHÍNH ``decision_engine.merge_closed_reference`` (không chép lại luật epoch). Gốc và số nến dời của một tín hiệu cuối đọc thẳng
từ ``comment`` mà engine ghi (``signal bar <giờ>, fired +N bar(s)``), không phỏng đoán; comment kiểu cũ (không có ``trend:``) thì không biết gốc.

File này KHÔNG làm các việc sau:
    - Không ghi, xoá hay đặt hạn gì ở Redis; không import hay sửa mã nào của engine ngoài việc GỌI các hàm đọc/tính có sẵn.
    - Không chạy chiến lược và không quyết định tín hiệu: đường chỉ báo chỉ để NHÌN, tính từ nến theo tham số trong config; "kỳ vọng so với đã ghi" là việc của trang đối chiếu (làm sau).
    - Không giữ tham số nào: khung, symbol, chu kỳ, tiền tố key, db đều lấy từ config đang chạy (``Plan``).
"""

from __future__ import annotations

import dataclasses
import logging
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
import redis

from de.src import configuration
from de.src.data_engine import STAMP_FORMAT, pair_list_key, read_candles, read_module
from de.src.decision_engine import merge_closed_reference
from de.src.indicator import macd_hist, prior_high, prior_low, sma
from de.src.util import module_token, side_name

LOGGER = logging.getLogger(__name__)

# Sức chứa LIST nến của nguồn (Core giữ 1200): đọc nhiều hơn cũng không có. 300 nến ĐẦU chỉ để chỉ báo kịp ấm, không hiển thị.
READ_BARS = 1200
WARMUP_BARS = 300
BARS_MIN = 50
BARS_MAX = READ_BARS - WARMUP_BARS
DEFAULT_BARS = 300
SIGNAL_ROWS_MAX = 300

BUY_COLOR = "#22c55e"
SELL_COLOR = "#ef4444"
NEUTRAL_COLOR = "#94a3b8"
LINE_COLORS = ("#38bdf8", "#f59e0b", "#a855f7", "#22c55e", "#ef4444", "#eab308")
_EPOCH = pd.Timestamp("1970-01-01")
_ONE_SECOND = pd.Timedelta(seconds=1)
_MACD_PARAMS = ("macd_fast", "macd_slow", "macd_signal")
_PRICE_LINE_PARAMS = ("fast_ma", "slow_ma", "ma_period")  # tham số chiến lược khai chu kỳ của một đường SMA trên giá (các đường tạo ra tín hiệu thô)
_PRICE_LINE_LABELS = {"fast_ma": "SMA {n} (fast)", "slow_ma": "SMA {n} (slow)", "ma_period": "SMA {n}"}
_ACRONYMS = {"ma", "ema", "sma", "macd", "atr", "rsi", "knn"}  # chữ viết tắt giữ in hoa khi đổi tên khai ở config thành tên hiển thị
_EMPTY_RESULTS = pd.DataFrame(
    {"bartime": pd.Series(dtype="datetime64[us]"), "close_time": pd.Series(dtype="datetime64[us]"), "trend_bias": pd.Series(dtype="float64")}
)
# Hai mẫu trong comment của tín hiệu cuối (``decision_engine._reference_comment``): phần ``trend: ...`` luôn có ở kiểu hiện hành, phần ``signal bar ...`` chỉ có khi tín hiệu bị dời.
_COMMENT_HAS_TREND = re.compile(r"(^|; )trend: ")
_COMMENT_SIGNAL_BAR = re.compile(r"signal bar (\d{4}-\d{2}-\d{2} \d{2}:\d{2}), fired \+(\d+) bar\(s\)")


# -- ngữ cảnh: config đang chạy + kết nối ------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Context:
    """Config đang dùng (số phiên bản và ``Plan`` đã kiểm) và cách mở kết nối chỉ-đọc tới một db của một Redis (``connect(endpoint, db)``)."""

    version: int
    plan: configuration.Plan
    connect: Callable[[dict[str, Any], int], redis.Redis]


# -- danh mục (đọc từ config) --------------------------------------------------------------------------------------------------------------------


def display_name(name: str) -> str:
    """Tên hiển thị của một chiến lược hoặc yếu tố khai ở config: bỏ gạch dưới, viết hoa chữ đầu, giữ chữ viết tắt in hoa (``ma_cross`` thành ``MA Cross``, ``combo`` thành ``Combo``)."""
    return " ".join(part.upper() if part.lower() in _ACRONYMS else part.capitalize() for part in name.split("_"))


def trend_label(name: str, kind: str, params: Mapping[str, Any]) -> str:
    """Tên hiển thị của một yếu tố trend theo loại và tham số (``MACD Histogram 5/25/5``, ``SMA 20``, ``Breakout 20 (High/Low)``); loại chưa biết thì dùng tên khai ở config."""
    if kind == "macd" and all(key in params for key in ("fast", "slow", "signal")):
        return f"MACD Histogram {int(params['fast'])}/{int(params['slow'])}/{int(params['signal'])}"
    if kind == "sma" and "period" in params:
        return f"SMA {int(params['period'])}"
    if kind == "break" and "lookback" in params:
        return f"Breakout {int(params['lookback'])} (High/Low)"
    return display_name(name)


def trend_kind(factor: configuration.TrendFactor) -> str:
    """Loại của một yếu tố trend: phần sau ``bias_`` của tên hàm đăng ký (``bias_macd`` thành ``macd``)."""
    return factor.function.__name__.removeprefix("bias_")


def views(plan: configuration.Plan) -> dict[str, tuple[str, configuration.Strategy, configuration.Profile]]:
    """Các khung nhìn chọn được: mỗi (chiến lược, khung trigger) một khung nhìn. Khoá là tên chiến lược nếu nó chỉ chạy một khung trigger (``combo``), ngược lại ``<chiến lược>.<khung>`` (``ma_cross.m20``). Profile trả về là lần triển khai đầu
    của nhóm với ``symbols`` là MỌI symbol của nhóm (để chọn và kiểm symbol); tham số và trend của từng symbol lấy bằng ``Strategy.profile_for`` (xem ``profile_of``)."""
    found: dict[str, tuple[str, configuration.Strategy, configuration.Profile]] = {}
    for name, strategy in plan.strategies.items():
        groups: dict[str, list[configuration.Profile]] = {}
        for profile in strategy.profiles:
            groups.setdefault(profile.trigger, []).append(profile)
        for trigger, group in groups.items():
            merged = dataclasses.replace(group[0], symbols=tuple(symbol for each in group for symbol in each.symbols))
            found[name if len(groups) == 1 else f"{name}.{trigger.lower()}"] = (name, strategy, merged)
    return found


def profile_of(strategy: configuration.Strategy, group: configuration.Profile, symbol: str) -> configuration.Profile:
    """Lần triển khai của MỘT symbol trong một khung nhìn (tham số, trend, atr... riêng của cặp đó)."""
    return strategy.profile_for(symbol, group.trigger)


def view_label(name: str, strategy: configuration.Strategy, profile: configuration.Profile) -> str:
    """Tên hiển thị của một khung nhìn: tên chiến lược, kèm khung trigger nếu chiến lược chạy nhiều khung (``MA Cross (m20)``)."""
    return display_name(name) if len({each.trigger for each in strategy.profiles}) == 1 else f"{display_name(name)} ({profile.trigger.lower()})"


def _catalog_trend(plan: configuration.Plan, profile: configuration.Profile, name: str, frame: str) -> dict[str, Any]:
    """Một yếu tố trend của một lần triển khai trong danh mục: tên, khung, loại, tham số và nhãn, lấy từ cụm MODULE của (symbol của lần triển khai, khung)."""
    factor = plan.trend(name, profile.symbols[0], frame)
    kind = trend_kind(factor)
    return {"name": name, "frame": frame, "type": kind, "params": factor.params, "label": trend_label(name, kind, factor.params)}


def build_catalog(ctx: Context) -> dict[str, Any]:
    """Những gì người xem được chọn: mỗi (chiến lược, profile) đã đăng ký với tên hiển thị, khung trigger, symbol, loại lệnh và các yếu tố trend tham chiếu (tên, tên hiển thị, khung, loại, tham số)."""
    plan = ctx.plan
    strategies = {
        key: {
            "label": view_label(name, strategy, profile),
            "trigger": profile.trigger,
            "symbols": list(profile.symbols),
            "orderType": profile.order_type,
            "trends": [
                _catalog_trend(plan, profile, factor, frame)
                for factor, frame in profile.trends
            ],
        }
        for key, (name, strategy, profile) in views(plan).items()
    }
    return {"configVersion": ctx.version, "strategies": strategies, "defaultBars": DEFAULT_BARS, "barsMin": BARS_MIN, "barsMax": BARS_MAX}


@dataclass(frozen=True)
class ViewRequest:
    """Một yêu cầu xem: khung nhìn (chiến lược hoặc chiến lược.profile) x symbol x số nến trigger hiển thị."""

    strategy: str
    symbol: str
    bars: int


def parse_request(args: Mapping[str, str], plan: configuration.Plan) -> ViewRequest:
    """Kiểm khung nhìn và symbol nằm trong config, đưa số nến về khoảng cho phép; sai thì ValueError nêu lựa chọn hợp lệ."""
    strategy = str(args.get("strategy", "")).strip().lower()
    found = views(plan)
    if strategy not in found:
        raise ValueError(f"strategy '{strategy}' is not one of {sorted(found)}")
    symbol = str(args.get("symbol", "")).strip().upper()
    profile = found[strategy][2]
    if symbol not in profile.symbols:
        raise ValueError(f"symbol '{symbol}' is not one of {list(profile.symbols)} for {strategy}")
    raw = args.get("bars")
    try:
        bars = DEFAULT_BARS if raw in (None, "") else int(str(raw))
    except ValueError as exc:
        raise ValueError(f"bars must be an integer, got '{raw}'") from exc
    return ViewRequest(strategy, symbol, min(BARS_MAX, max(BARS_MIN, bars)))


def _source_of(plan: configuration.Plan, symbol: str) -> configuration.Source:
    """Nguồn nến (duy nhất) nếu nó nuôi ``symbol``."""
    if symbol in plan.source.symbols:
        return plan.source
    raise ValueError(f"symbol '{symbol}' is fed by no candle source")


# -- đọc Redis (chỉ lệnh đọc) --------------------------------------------------------------------------------------------------------------------


def read_signals(client: redis.Redis, *, key_prefix: str, symbol: str, timeframe: str, strategy: str, side_codes: Mapping[str, int]) -> list[tuple[str, dict[str, str]]]:
    """Tín hiệu cuối DE đã ghi cho (chiến lược, symbol, khung trigger): [(mốc, field HASH)] tăng dần, key ``{final_signal}_{CHIẾN LƯỢC}_{SYMBOL}_{KHUNG}``; ``tradeSide`` (số) được đổi thành BUY hoặc SELL theo ``side_codes``, dòng có số lạ bị bỏ; chỉ giữ dòng có field ``strategy`` là ``strategy``. HASH đã hết hạn thì bỏ."""
    list_key = pair_list_key(key_prefix, symbol, timeframe, module_token(strategy))
    stamps = client.lrange(list_key, 0, -1)
    if not stamps:
        return []
    pipe = client.pipeline(transaction=False)
    for stamp in stamps:
        pipe.hgetall(f"{list_key}:{stamp}")
    rows: list[tuple[str, dict[str, str]]] = []
    for stamp, fields in zip(stamps, pipe.execute(), strict=True):
        if not fields or str(fields.get("strategy", "")).lower() != strategy:
            continue
        side = side_name(fields.get("tradeSide", ""), side_codes)
        if side is None:
            LOGGER.warning("event=signal_side_unknown key=%s:%s tradeSide=%s", list_key, stamp, fields.get("tradeSide", ""))
            continue
        rows.append((stamp, {**fields, "tradeSide": side}))
    return sorted(rows, key=lambda row: row[0])


def fingerprint(ctx: Context, req: ViewRequest) -> str:
    """"Dấu vân tay" của khung nhìn: phiên bản config, số nến hiển thị, mốc nến mới nhất của từng khung, mốc kết quả mới nhất của chiến lược và từng yếu tố, mốc và số tín hiệu cuối. Đổi một trong số đó là khung nhìn đổi."""
    plan = ctx.plan
    name, strategy, group = views(plan)[req.strategy]
    profile = profile_of(strategy, group, req.symbol)
    source = _source_of(plan, req.symbol)
    candles, output = ctx.connect(source.endpoint, source.db), ctx.connect(plan.output, plan.output["db"])
    frames = sorted({profile.trigger, *(frame for _, frame in profile.trends)})
    pipe = candles.pipeline(transaction=False)
    for frame in frames:
        pipe.lindex(pair_list_key(source.key_prefix, req.symbol, frame), 0)
    heads = pipe.execute()
    signal_key = pair_list_key(plan.output["signal_prefix"], req.symbol, profile.trigger, module_token(name))
    pipe = output.pipeline(transaction=False)
    pipe.lindex(pair_list_key(plan.output["strategy_prefix"], req.symbol, profile.trigger, module_token(name)), -1)
    for factor, frame in profile.trends:
        pipe.lindex(pair_list_key(plan.output["trend_prefix"], req.symbol, frame, module_token(factor)), -1)
    pipe.lindex(signal_key, -1)
    pipe.llen(signal_key)
    return "|".join(str(item) for item in (ctx.version, req.bars, *heads, *pipe.execute()))


# -- dựng dữ liệu vẽ (hàm thuần) -----------------------------------------------------------------------------------------------------------------


def unix_times(times: pd.Series) -> list[int]:
    """Cột giờ UTC không múi giờ thành Unix giây (định dạng Lightweight Charts)."""
    return [int(value) for value in (pd.to_datetime(times) - _EPOCH) // _ONE_SECOND]


def _unix(stamp: pd.Timestamp) -> int:
    return int((stamp - _EPOCH) // _ONE_SECOND)


def _stamp(value: Any) -> str:
    return pd.Timestamp(value).strftime(STAMP_FORMAT)


def _number(value: Any) -> float | None:
    """Số thực làm tròn 8 chữ số; thiếu hoặc không hữu hạn thì None."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number, 8) if np.isfinite(number) else None


def candle_points(frame: pd.DataFrame) -> list[dict[str, Any]]:
    """[{time, open, high, low, close}] cho series nến."""
    return [
        {"time": at, "open": _number(o), "high": _number(h), "low": _number(low), "close": _number(c)}
        for at, o, h, low, c in zip(unix_times(frame["bartime"]), frame["open"], frame["high"], frame["low"], frame["close"], strict=True)
    ]


def line_points(times: pd.Series, values: Any) -> list[dict[str, Any]]:
    """Điểm của một đường: mỗi nến một điểm; chưa đủ dữ liệu (NaN) thì chỉ có ``time`` (điểm trống) để mọi đường có đúng số điểm như nến."""
    points: list[dict[str, Any]] = []
    for at, value in zip(unix_times(times), np.asarray(values, dtype=float), strict=True):
        number = _number(value)
        points.append({"time": at} if number is None else {"time": at, "value": number})
    return points


def _bias_color(value: int | None) -> str:
    """Màu của một hướng đã lưu: xanh +1, đỏ -1, xám 0 hoặc chưa có kết quả."""
    return BUY_COLOR if value is not None and value > 0 else SELL_COLOR if value is not None and value < 0 else NEUTRAL_COLOR


def colored_points(times: pd.Series, values: Any, bias: Mapping[pd.Timestamp, int]) -> list[dict[str, Any]]:
    """Điểm của một đường hoặc histogram mà MÀU từng điểm là hướng (bias) đã lưu của nến đó (nến chưa có kết quả thì xám); giá trị NaN là điểm trống."""
    points: list[dict[str, Any]] = []
    for at, stamp, value in zip(unix_times(times), times, np.asarray(values, dtype=float), strict=True):
        number = _number(value)
        points.append({"time": at} if number is None else {"time": at, "value": number, "color": _bias_color(bias.get(pd.Timestamp(stamp)))})
    return points


def _series(key: str, label: str, kind: str, color: str, data: list[dict[str, Any]]) -> dict[str, Any]:
    return {"key": key, "label": label, "kind": kind, "color": color, "data": data}


def factor_series(name: str, kind: str, params: Mapping[str, Any], frame: pd.DataFrame, window: pd.Series, bias: Mapping[pd.Timestamp, int]) -> list[dict[str, Any]]:
    """Đường của một yếu tố trend theo loại, tính bằng hàm của ``indicator.py``: sma thành SMA(period); break thành đỉnh (High cao nhất) và đáy (Low thấp nhất) của ``lookback`` nến TRƯỚC; macd thành histogram.
    ``bias`` (hướng đã lưu theo giờ mở nến) tô màu từng điểm của đường SMA và của histogram: xanh +1, đỏ -1, xám 0 hoặc chưa có kết quả. ``frame`` là mọi nến đã đọc (để chỉ báo kịp ấm), ``window`` là mặt nạ phần hiển thị."""
    times = frame.loc[window, "bartime"]
    if kind == "sma":
        period = int(params["period"])
        average = sma(pd.to_numeric(frame["close"], errors="coerce"), period)[window]
        return [_series(f"{name}.sma", f"SMA {period}", "line", LINE_COLORS[0], colored_points(times, average, bias))]
    if kind == "break":
        lookback = int(params["lookback"])
        top = prior_high(pd.to_numeric(frame["high"], errors="coerce"), lookback)[window]
        bottom = prior_low(pd.to_numeric(frame["low"], errors="coerce"), lookback)[window]
        return [
            _series(f"{name}.high", f"Breakout {lookback} high", "line", BUY_COLOR, line_points(times, top)),
            _series(f"{name}.low", f"Breakout {lookback} low", "line", SELL_COLOR, line_points(times, bottom)),
        ]
    if kind == "macd":
        fast, slow, signal = int(params["fast"]), int(params["slow"]), int(params["signal"])
        hist = macd_hist(pd.to_numeric(frame["close"], errors="coerce"), fast=fast, slow=slow, signal=signal)[window]
        return [_series(f"{name}.hist", f"MACD Histogram {fast}/{slow}/{signal}", "histogram", NEUTRAL_COLOR, colored_points(times, hist, bias))]
    return []


def histogram_points(times: pd.Series, values: Any) -> list[dict[str, Any]]:
    """Điểm của một histogram tô theo DẤU của giá trị: xanh khi dương, đỏ khi âm, xám khi bằng 0; NaN là điểm trống."""
    points: list[dict[str, Any]] = []
    for at, value in zip(unix_times(times), np.asarray(values, dtype=float), strict=True):
        number = _number(value)
        points.append({"time": at} if number is None else {"time": at, "value": number, "color": BUY_COLOR if number > 0 else SELL_COLOR if number < 0 else NEUTRAL_COLOR})
    return points


def strategy_series(params: Mapping[str, Any], frame: pd.DataFrame, window: pd.Series) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Các đường TẠO RA tín hiệu thô ở khung trigger, theo tham số chiến lược khai ở config: (các đường SMA trên giá, các series ở pane MACD Histogram), tính bằng hàm của ``indicator.py``. Tham số nào chiến lược không
    khai thì không có đường đó. ``frame`` là mọi nến đã đọc (để chỉ báo kịp ấm), ``window`` là mặt nạ phần hiển thị."""
    close = pd.to_numeric(frame["close"], errors="coerce")
    times = frame.loc[window, "bartime"]
    periods = [(name, int(params[name])) for name in _PRICE_LINE_PARAMS if name in params]
    lines = [
        _series(name, _PRICE_LINE_LABELS[name].format(n=period), "line", LINE_COLORS[index % len(LINE_COLORS)], line_points(times, sma(close, period)[window]))
        for index, (name, period) in enumerate(periods)
    ]
    panel: list[dict[str, Any]] = []
    if all(name in params for name in _MACD_PARAMS):
        fast, slow, signal = (int(params[name]) for name in _MACD_PARAMS)
        panel.append(_series("macd_hist", f"MACD Histogram {fast}/{slow}/{signal}", "histogram", NEUTRAL_COLOR, histogram_points(times, macd_hist(close, fast=fast, slow=slow, signal=signal)[window])))
    return lines, panel


def stored_bias(results: pd.DataFrame) -> dict[pd.Timestamp, int]:
    """Bias đã lưu (+1/-1/0) theo giờ mở nến, lấy từ kết quả của yếu tố (rỗng nếu chưa có kết quả)."""
    if results.empty or "trend_bias" not in results.columns:
        return {}
    return {pd.Timestamp(stamp): int(value) for stamp, value in zip(results["bartime"], results["trend_bias"], strict=True) if np.isfinite(value)}


def bias_points(window_frame: pd.DataFrame, results: pd.DataFrame) -> list[dict[str, Any]]:
    """Bias đã lưu (+1/-1/0) của từng nến trong cửa sổ; nến chưa có kết quả thì bỏ qua."""
    stored = stored_bias(results)
    return [{"time": at, "value": stored[pd.Timestamp(stamp)]} for at, stamp in zip(unix_times(window_frame["bartime"]), window_frame["bartime"], strict=True) if pd.Timestamp(stamp) in stored]


# -- tín hiệu thô và tín hiệu cuối ---------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Origin:
    """Gốc của một tín hiệu cuối: giờ mở nến của tín hiệu thô sinh ra nó và số nến đã dời (0 nếu phát ngay ở nến tín hiệu thô)."""

    bar: pd.Timestamp
    shift: int


def origin_from_comment(comment: str, opened: pd.Timestamp) -> Origin | None:
    """Gốc của tín hiệu cuối đọc từ ``comment`` do engine ghi. Kiểu hiện hành (có đoạn ``trend: ...``): có ``signal bar <giờ>, fired +N bar(s)`` thì tín hiệu bị dời N nến kể từ nến đó, không có thì phát ngay
    ở nến ``opened``. Kiểu cũ (không có ``trend:``) thì không biết gốc: trả None, không phỏng đoán."""
    if not _COMMENT_HAS_TREND.search(comment):
        return None
    found = _COMMENT_SIGNAL_BAR.search(comment)
    if found is None:
        return Origin(opened, 0)
    return Origin(pd.Timestamp(found.group(1)), int(found.group(2)))


def _raw_events(raw: pd.DataFrame, position: Mapping[pd.Timestamp, int]) -> list[tuple[int, pd.Timestamp, int]]:
    """Tín hiệu thô nằm trong bảng nến trigger đang đọc, tăng dần theo vị trí nến: ``(vị trí, giờ mở nến, hướng +1/-1)``. Vị trí là chỉ số của nến liên tiếp trong bảng (không phải giờ), đúng cách
    engine đếm số nến dời nên nghỉ phiên không làm sai số nến."""
    events = []
    for opened, value in zip(raw.get("bartime", []), raw.get("signal", []), strict=False):
        stamp = pd.Timestamp(opened)
        if np.isfinite(value) and value != 0 and stamp in position:
            events.append((position[stamp], stamp, 1 if value > 0 else -1))
    return sorted(events)


def final_rows(
    signals: list[tuple[str, dict[str, str]]],
    first: pd.Timestamp,
    length: pd.Timedelta,
    position: Mapping[pd.Timestamp, int],
    raw_keys: set[tuple[pd.Timestamp, int]],
    stored_from: pd.Timestamp,
) -> list[dict[str, Any]]:
    """Tín hiệu cuối (DE đã quyết định) từ ``first`` trở đi thành dòng bảng/dấu: giờ mở nến phát, giờ đóng, hướng, loại lệnh, giá chờ, atr, hạn chót, comment, và GỐC (``origin``, ``shift``) đọc từ comment.
    DE chỉ giữ kết quả thô từ nến ``stored_from`` trở đi (``snapshot_bars`` nến cuối): ``beyond`` = gốc cũ hơn mốc đó nên kết quả thô của nó đã bị DE xoá theo thiết kế (không phải lỗi); ``orphan`` = gốc nằm trong
    phần còn giữ mà ``raw_keys`` (các cặp giờ mở nến, hướng của tín hiệu thô đang lưu) không có tín hiệu thô đó."""
    rows: list[dict[str, Any]] = []
    for stamp, fields in signals:
        opened = pd.Timestamp(stamp)
        if opened < first:
            continue
        side = str(fields["tradeSide"])  # read_signals already turned the stored number into BUY or SELL
        origin = origin_from_comment(str(fields.get("comment", "")), opened)
        expires = _number(fields.get("expirationTimestamp"))
        rows.append(
            {
                "time": _unix(opened),
                "bar": _stamp(opened),
                "close": _stamp(opened + length),
                "side": side,
                "kind": "final",
                "orderType": fields.get("orderType", ""),
                "stop": _number(fields.get("stopPrice")),
                "atr": _number(fields.get("atr")),
                "until": None if expires is None else _stamp(_EPOCH + pd.Timedelta(seconds=expires)),
                "reason": fields.get("comment", ""),
                "origin": None if origin is None else _stamp(origin.bar),
                "shift": None if origin is None else origin.shift,
                "beyond": origin is not None and origin.bar < stored_from,
                "orphan": origin is not None and stored_from <= origin.bar and origin.bar in position and (origin.bar, 1 if side == "BUY" else -1) not in raw_keys,
            }
        )
    return rows


def raw_rows(
    results: pd.DataFrame, first: pd.Timestamp, length: pd.Timedelta, finals: list[dict[str, Any]], last_bar: pd.Timestamp, max_shift_bars: int, position: Mapping[pd.Timestamp, int]
) -> list[dict[str, Any]]:
    """Tín hiệu thô của chiến lược (``{strategy_signal}_*``) từ ``first`` trở đi thành dòng bảng/dấu. ``decidedAt`` = nến phát của tín hiệu cuối lấy nó làm gốc (None nếu chưa có); ``pending`` = nến mới nhất
    còn cách nến tín hiệu không quá ``max_shift_bars`` nến (đếm theo ``position``) nên DE có thể còn đang chờ trend."""
    rows: list[dict[str, Any]] = []
    if results.empty or "signal" not in results.columns:
        return rows
    decided = {row["origin"]: row["bar"] for row in finals if row["origin"] is not None}
    last = position.get(last_bar)
    for opened, signal, reason in zip(results["bartime"], results["signal"], results.get("reason", pd.Series("", index=results.index)), strict=True):
        if pd.Timestamp(opened) < first or not np.isfinite(signal) or signal == 0:
            continue
        opened = pd.Timestamp(opened)
        index = position.get(opened)
        rows.append(
            {
                "time": _unix(opened),
                "bar": _stamp(opened),
                "close": _stamp(opened + length),
                "side": "BUY" if float(signal) > 0 else "SELL",
                "kind": "raw",
                "orderType": "",
                "stop": None,
                "atr": None,
                "until": None,
                "reason": "" if pd.isna(reason) else str(reason),
                "origin": None,
                "shift": None,
                "orphan": False,
                "decidedAt": decided.get(_stamp(opened)),
                "pending": last is not None and index is not None and last - index <= max_shift_bars,
            }
        )
    return rows


# -- nến trend mà engine tham chiếu ----------------------------------------------------------------------------------------------------------------


def trend_table(bars: pd.DataFrame, trigger_length: pd.Timedelta, results: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    """Bảng nến trigger kèm, cho từng yếu tố trend, nến trend mà engine tham chiếu (luật reality epoch, chọn bằng CHÍNH ``decision_engine.merge_closed_reference``): cột ``bar_<yếu tố>`` (giờ MỞ nến trend),
    ``close_time_<yếu tố>`` (giờ đóng) và ``bias_<yếu tố>`` (hướng đã lưu; NaN nếu chưa có nến trend nào). ``results`` là kết quả đã lưu của từng yếu tố (rỗng nếu chưa có). Thứ tự dòng = thứ tự ``bars``."""
    table = bars.assign(close_time=bars["bartime"] + trigger_length)
    for name, frame in results.items():
        reference = (_EMPTY_RESULTS if frame.empty else frame).rename(columns={"trend_bias": f"bias_{name}", "bartime": f"bar_{name}"})
        table = merge_closed_reference(table, reference, [f"bar_{name}", f"bias_{name}"], ref_close_name=f"close_time_{name}")
    return table


def evaluate_bar(table: pd.DataFrame, index: int, factors: Sequence[str], direction: int) -> dict[str, Any]:
    """Việc engine làm ở MỘT nến trigger (dòng ``index`` của ``trend_table``): với từng yếu tố trend, nến trend nó nhìn và hướng của nến đó có cùng chiều ``direction`` không. ``ok`` = MỌI yếu tố cùng chiều."""
    items = []
    for name in factors:
        bar, close, bias = table.at[index, f"bar_{name}"], table.at[index, f"close_time_{name}"], table.at[index, f"bias_{name}"]
        found = not pd.isna(bar)
        value = None if pd.isna(bias) else int(bias)
        items.append(
            {
                "name": name,
                "time": _unix(pd.Timestamp(bar)) if found else None,
                "bar": _stamp(bar) if found else None,
                "close": _stamp(close) if found else None,
                "bias": value,
                "agree": value == direction,
            }
        )
    opened = table.at[index, "bartime"]
    return {"time": _unix(opened), "bar": _stamp(opened), "close": _stamp(table.at[index, "close_time"]), "ok": all(item["agree"] for item in items), "refs": items}


def attach_chains(
    finals: list[dict[str, Any]],
    raws: list[dict[str, Any]],
    events: list[tuple[int, pd.Timestamp, int]],
    table: pd.DataFrame,
    factors: Sequence[str],
    position: Mapping[pd.Timestamp, int],
    max_shift_bars: int,
) -> list[dict[str, Any]]:
    """Gom các dòng thành CHUỖI kiểm trend và ghi ``chain`` (chỉ số trong danh sách trả về) vào từng dòng. Một chuỗi = một tín hiệu thô cùng tín hiệu cuối sinh ra từ nó (nếu có) và các nến trigger engine đã xét,
    từ nến gốc tới nến phát: ``raw`` và ``fired`` (giờ mở nến, None nếu không có), ``evals`` (``evaluate_bar`` cho từng nến). Tín hiệu thô không được phát thì các nến xét là từ nến gốc tới tối đa
    ``max_shift_bars`` nến sau, dừng trước nến có tín hiệu thô NGƯỢC chiều (hủy), đúng như ``decision_engine.evaluate``. Tín hiệu cuối không biết gốc chỉ có nến phát của nó."""
    chains: list[dict[str, Any]] = []
    index_of: dict[tuple[str | None, str | None], int] = {}
    last = len(table) - 1

    def chain(raw_bar: str | None, fired_bar: str | None, side: str, start: int, end: int) -> int:
        key = (raw_bar, fired_bar)
        if key not in index_of:
            direction = 1 if side == "BUY" else -1
            index_of[key] = len(chains)
            chains.append({"raw": raw_bar, "fired": fired_bar, "side": side, "evals": [evaluate_bar(table, at, factors, direction) for at in range(start, end + 1)]})
        return index_of[key]

    for row in finals:
        fire = position.get(pd.Timestamp(row["bar"]))
        if fire is None:
            row["chain"] = None
            continue
        origin_at = None if row["origin"] is None else position.get(pd.Timestamp(row["origin"]))
        if origin_at is None or origin_at > fire:
            row["chain"] = chain(None, row["bar"], row["side"], fire, fire)
        else:
            row["chain"] = chain(row["origin"], row["bar"], row["side"], origin_at, fire)
    for row in raws:
        start = position.get(pd.Timestamp(row["bar"]))
        if start is None:
            row["chain"] = None
        elif row["decidedAt"] is not None and (row["bar"], row["decidedAt"]) in index_of:
            row["chain"] = index_of[(row["bar"], row["decidedAt"])]
        else:
            direction = 1 if row["side"] == "BUY" else -1
            end = min(start + max_shift_bars, last)
            cancelled = next((index for index, _, other in events if index > start and other != direction), None)
            row["chain"] = chain(row["bar"], None, row["side"], start, end if cancelled is None else min(end, cancelled - 1))
    return chains


# -- khung nhìn ----------------------------------------------------------------------------------------------------------------------------------


def _duration_label(seconds: int) -> str:
    if seconds % 3600 == 0:
        return f"{seconds // 3600} h"
    if seconds % 60 == 0:
        return f"{seconds // 60} min"
    return f"{seconds} s"


def _params_label(strategy: configuration.Strategy, profile: configuration.Profile) -> str:
    """Dòng tham số ở đầu trang bằng chữ chuẩn: SMA, MACD Histogram theo tham số chiến lược khai ở config (tham số lạ in nguyên ``tên giá trị``) + các số quyết định (ATR, số nến dời, hiệu lực, hạn chờ nến trend, loại lệnh)."""
    params, used, parts = profile.params, set(), []
    if "fast_ma" in params and "slow_ma" in params:
        parts.append(f"SMA {int(params['fast_ma'])}/{int(params['slow_ma'])}")
        used |= {"fast_ma", "slow_ma"}
    elif "ma_period" in params:
        parts.append(f"SMA {int(params['ma_period'])}")
        used.add("ma_period")
    if all(name in params for name in _MACD_PARAMS):
        parts.append("MACD Histogram " + "/".join(str(int(params[name])) for name in _MACD_PARAMS))
        used |= set(_MACD_PARAMS)
    parts += [f"{key} {value}" for key, value in params.items() if key not in used]
    shift = f"shift up to {profile.max_shift_bars} bars" if profile.max_shift_bars else "no shift"
    parts += [f"ATR {profile.atr_period}", shift, f"valid {_duration_label(profile.validity_seconds)}", f"trend wait {profile.trend_wait_seconds} s", f"{profile.order_type} order"]
    return " · ".join(parts)


def _read_window(frame: pd.DataFrame, bars: int) -> pd.Series:
    """Mặt nạ ``bars`` nến cuối của bảng (bảng ngắn hơn thì lấy cả bảng)."""
    mask = pd.Series(False, index=frame.index)
    mask.iloc[max(0, len(frame) - bars) :] = True
    return mask


def _factor_pane(
    ctx: Context, factor: configuration.TrendFactor, name: str, frame_name: str, req: ViewRequest, source: configuration.Source, candle_client: redis.Redis, output: redis.Redis, first: pd.Timestamp, warnings: list[str]
) -> tuple[dict[str, Any], pd.DataFrame]:
    """Pane của MỘT yếu tố trend ở khung của nó, chỉ chứa những gì yếu tố đó dùng: macd chỉ có histogram (không nến), mỗi cột tô theo bias đã lưu; sma có nến và đường SMA tô theo bias đã lưu; break có nến,
    đường đỉnh/đáy và một dải bias; loại chưa biết có nến và dải bias. Nến lấy từ ``first`` lùi hai độ dài khung (nến trend engine tham chiếu cho nến trigger đầu tiên có thể mở sớm gần hai khung trước nó).
    Trả thêm kết quả đã lưu của yếu tố (rỗng nếu chưa có) để kiểm nến trend mà từng tín hiệu đã dùng."""
    plan = ctx.plan
    kind = trend_kind(factor)
    label = trend_label(name, kind, factor.params)
    length = configuration.timeframe_duration(frame_name)
    frame = read_candles(candle_client, symbol=req.symbol, timeframe=frame_name, key_prefix=source.key_prefix, snapshot_bars=READ_BARS)
    pane: dict[str, Any] = {
        "id": f"trend.{name}", "title": f"Trend reference · {label} · {frame_name}", "group": f"Trend · {frame_name}", "factorLabel": label, "frame": frame_name, "frameSeconds": int(length.total_seconds()),
        "height": 170 if kind == "macd" else 230, "hasCandles": kind != "macd", "candles": [], "series": [], "bias": [], "biasStrip": False, "markers": [],
    }
    if frame.empty:
        warnings.append(f"No {frame_name} candles for {req.symbol} yet, so the {label} pane is empty.")
        return pane, _EMPTY_RESULTS
    window = frame["bartime"] >= first - 2 * length
    shown = frame.loc[window].reset_index(drop=True)
    results = read_module(output, symbol=req.symbol, timeframe=frame_name, module=module_token(name), key_prefix=plan.output["trend_prefix"], snapshot_bars=plan.snapshot_bars, cfg=plan.cfg_of(req.symbol, frame_name, name))
    if kind != "macd":
        pane["candles"] = candle_points(shown)
    pane["series"] = factor_series(name, kind, factor.params, frame, window, stored_bias(results))
    pane["bias"] = bias_points(shown, results)
    pane["biasStrip"] = kind not in ("macd", "sma")
    if results.empty:
        warnings.append(f"No stored results for {label} on {req.symbol} {frame_name} yet.")
    return pane, results


@dataclass(frozen=True)
class Target:
    """Khung nhìn đã chọn: chiến lược, profile, nguồn nến của nó, hai kết nối đọc (nến, kết quả của DE) và ``meta`` đang dựng (cả hai trang trả meta này)."""

    name: str
    strategy: configuration.Strategy
    profile: configuration.Profile
    source: configuration.Source
    candles: redis.Redis
    output: redis.Redis
    meta: dict[str, Any]


def target_of(ctx: Context, req: ViewRequest) -> Target:
    plan = ctx.plan
    name, strategy, group = views(plan)[req.strategy]
    profile = profile_of(strategy, group, req.symbol)
    source = _source_of(plan, req.symbol)
    meta: dict[str, Any] = {"configVersion": ctx.version, "strategy": req.strategy, "strategyLabel": view_label(name, strategy, profile), "symbol": req.symbol, "trigger": profile.trigger, "warnings": []}
    return Target(name, strategy, profile, source, ctx.connect(source.endpoint, source.db), ctx.connect(plan.output, plan.output["db"]), meta)


@dataclass(frozen=True)
class Loaded:
    """Phần DÙNG CHUNG của hai trang: nến trigger đã đọc (``trigger``), phần hiển thị (``shown``), độ dài khung, vị trí từng nến (``position``), vị trí các tín hiệu thô (``events``), các dòng tín hiệu
    cuối (``finals``) và thô (``raws``) đã nối với nhau, cùng dữ liệu gốc: kết quả thô đã lưu (``raw``) và các tín hiệu cuối chưa xử lý ``(mốc, field HASH)`` (``final_signals``)."""

    trigger: pd.DataFrame
    shown: pd.DataFrame
    length: pd.Timedelta
    position: dict[pd.Timestamp, int]
    events: list[tuple[int, pd.Timestamp, int]]
    finals: list[dict[str, Any]]
    raws: list[dict[str, Any]]
    raw: pd.DataFrame
    final_signals: list[tuple[str, dict[str, str]]]


def load_signals(ctx: Context, req: ViewRequest, target: Target) -> Loaded | None:
    """Đọc nến trigger, tín hiệu thô (``{strategy_signal}_*``) và tín hiệu cuối (``{final_signal}_*``) rồi nối chúng; ghi tham số, số đếm và cảnh báo vào ``target.meta``. Chưa có nến trigger nào thì None (meta có cảnh báo)."""
    plan, profile, meta = ctx.plan, target.profile, target.meta
    length = configuration.timeframe_duration(profile.trigger)
    trigger = read_candles(target.candles, symbol=req.symbol, timeframe=profile.trigger, key_prefix=target.source.key_prefix, snapshot_bars=READ_BARS)
    meta.update({"paramsLabel": _params_label(target.strategy, profile), "orderType": profile.order_type, "keyPrefix": target.source.key_prefix, "maxShiftBars": profile.max_shift_bars, "triggerSeconds": int(length.total_seconds())})
    if trigger.empty:
        meta["warnings"].append(f"No {profile.trigger} candles for {req.symbol} in db{target.source.db} yet.")
        meta.update({"lastCandle": "", "lastSignal": "-"})
        return None
    window = _read_window(trigger, req.bars)
    shown = trigger.loc[window].reset_index(drop=True)
    first, last_bar = pd.Timestamp(shown["bartime"].iloc[0]), pd.Timestamp(shown["bartime"].iloc[-1])
    position = {pd.Timestamp(stamp): index for index, stamp in enumerate(trigger["bartime"])}
    final = read_signals(target.output, key_prefix=plan.output["signal_prefix"], symbol=req.symbol, timeframe=profile.trigger, strategy=target.name, side_codes=plan.output["side_codes"])
    raw = read_module(target.output, symbol=req.symbol, timeframe=profile.trigger, module=module_token(target.name), key_prefix=plan.output["strategy_prefix"], snapshot_bars=plan.snapshot_bars, cfg=plan.cfg_of(req.symbol, profile.trigger, target.name))
    events = _raw_events(raw, position)
    stored_from = pd.Timestamp(trigger["bartime"].iloc[max(0, len(trigger) - plan.snapshot_bars)])
    if req.bars > plan.snapshot_bars:
        meta["warnings"].append(f"DE keeps raw signals and trend results for the last {plan.snapshot_bars} bars of each pair only: decided signals older than {_stamp(stored_from)} are shown without their raw signal and trend check.")
    finals = final_rows(final, first, length, position, {(stamp, direction) for _, stamp, direction in events}, stored_from)
    raws = raw_rows(raw, first, length, finals, last_bar, profile.max_shift_bars, position)
    orphans, shifted, unknown = sum(1 for row in finals if row["orphan"]), sum(1 for row in finals if row["shift"]), sum(1 for row in finals if row["origin"] is None)
    if orphans:
        meta["warnings"].append(f"{orphans} decided signal(s) in view have no matching raw signal stored (the raw result may have left the stored window).")
    if unknown:
        meta["warnings"].append(f"{unknown} decided signal(s) in view were written with the old comment format, so their raw signal is not known.")
    meta.update(
        {"lastCandle": _stamp(last_bar), "lastSignal": finals[-1]["bar"] if finals else "-", "finalCount": len(finals), "rawCount": len(raws), "orphanCount": orphans, "shiftedCount": shifted, "unknownOriginCount": unknown}
    )
    return Loaded(trigger, shown, length, position, events, finals, raws, raw, final)


def table_rows(loaded: Loaded) -> list[dict[str, Any]]:
    """Dòng của bảng tín hiệu: thô và cuối, mới nhất trước (cùng nến thì tín hiệu cuối đứng trước), tối đa ``SIGNAL_ROWS_MAX`` dòng."""
    return sorted(loaded.finals + loaded.raws, key=lambda row: (row["time"], row["kind"] != "final"), reverse=True)[:SIGNAL_ROWS_MAX]


def build_view(ctx: Context, req: ViewRequest, token: str | None) -> dict[str, Any]:
    """Khung nhìn của TRANG CHART: pane giá (nến, dấu thô, dấu cuối), một pane cho mỗi yếu tố trend tham chiếu, các dòng tín hiệu (cho khung chi tiết khi bấm vào một dấu) và các chuỗi kiểm trend. Dấu vân tay không đổi so
    với ``token`` thì chỉ trả ``changed: false``."""
    plan = ctx.plan
    target = target_of(ctx, req)
    current = fingerprint(ctx, req)
    if token is not None and token == current:
        return {"changed": False, "meta": target.meta}
    loaded = load_signals(ctx, req, target)
    if loaded is None:
        return {"changed": True, "token": current, "meta": target.meta, "panes": [], "signals": [], "chains": []}
    profile, meta = target.profile, target.meta
    first = pd.Timestamp(loaded.shown["bartime"].iloc[0])
    lines, macd_panel = strategy_series(profile.params, loaded.trigger, loaded.trigger["bartime"] >= first)
    markers = [
        {"time": row["time"], "side": row["side"], "kind": row["kind"], "shift": row["shift"]}
        for row in sorted(loaded.raws + loaded.finals, key=lambda row: (row["time"], row["kind"] == "final"))
    ]
    panes: list[dict[str, Any]] = [
        {
            "id": "price", "title": f"{meta['strategyLabel']} · {req.symbol} · {profile.trigger}", "group": "Price", "factorLabel": "", "frame": profile.trigger, "frameSeconds": int(loaded.length.total_seconds()), "height": 420,
            "hasCandles": True, "candles": candle_points(loaded.shown), "series": lines, "bias": [], "biasStrip": False, "markers": markers,
        }
    ]
    if macd_panel:
        panes.append(
            {
                "id": "trigger.macd", "title": f"Trigger · {macd_panel[0]['label']} · {profile.trigger}", "group": f"Trigger · {profile.trigger}", "factorLabel": "", "frame": profile.trigger,
                "frameSeconds": int(loaded.length.total_seconds()), "height": 150, "hasCandles": False, "candles": [], "series": macd_panel, "bias": [], "biasStrip": False, "markers": [],
            }
        )
    results: dict[str, pd.DataFrame] = {}
    for factor, frame_name in profile.trends:
        pane, results[factor] = _factor_pane(ctx, plan.trend(factor, req.symbol, frame_name), factor, frame_name, req, target.source, target.candles, target.output, first, meta["warnings"])
        panes.append(pane)
    chains = attach_chains(loaded.finals, loaded.raws, loaded.events, trend_table(loaded.trigger, loaded.length, results), list(results), loaded.position, profile.max_shift_bars)
    return {"changed": True, "token": current, "meta": meta, "panes": panes, "signals": table_rows(loaded), "chains": chains}
