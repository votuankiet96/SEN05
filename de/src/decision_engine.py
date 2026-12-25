"""Phía QUYẾT ĐỊNH của DE: nơi ĐĂNG KÝ ô quyết định (chiến lược nào, symbol nào, khung trigger nào, tham chiếu những yếu tố trend nào ở khung nào), nơi chứa toàn bộ luật "reality epoch" và nơi đưa ra tín hiệu cuối.
Đọc kết quả của chiến lược (khung trigger), kết quả của từng yếu tố trend (mỗi yếu tố một khung) và nến khung trigger, rồi trả các tín hiệu cuối; việc ghi ra Redis là của util.py, việc đọc Redis là của data_engine.py,
file này thuần pandas.

  1. SỔ ĐĂNG KÝ:   ``Registration`` là một ô quyết định (chiến lược, symbol, khung trigger, các yếu tố trend tham chiếu ``TrendRef``); ``register`` dựng sổ cho một chiến lược: mỗi yếu tố tham chiếu phải có khung KHÔNG nhỏ
                    hơn khung trigger (khung nhỏ hơn thì nến trend nằm trọn trong nến trigger, bộ lọc vô hiệu); việc một chiến lược phải tham chiếu ít nhất một yếu tố do configuration kiểm lúc đọc config;
  2. REALITY EPOCH: nến trigger đóng lúc Ce chỉ được nhìn nến của một yếu tố trend ĐÃ ĐÓNG có giờ đóng không muộn hơn Ce (bằng nhau vẫn tính, vì lúc nến trigger đóng thì nến trend đóng cùng lúc đã biết kết quả).
                    ``merge_closed_reference`` CHỌN và GHÉP nến theo luật đó cho TỪNG yếu tố. ``reference_state`` nói nến trend của một yếu tố lúc Ce đang ở đâu: PRESENT (đã có nến đóng đúng Ce: dùng nó),
                    DUE (chưa có nến đóng đúng Ce nhưng nến trend mới nhất đã về cách Ce ĐÚNG MỘT độ dài khung, tức nến kế tiếp đáng lẽ vừa đóng: đây là ĐIỂM EPOCH của yếu tố đó, phải có nến) hoặc NONE (không phải
                    điểm epoch, kể cả sang tuần mới hay nghỉ giữa phiên: dùng nến đã đóng gần nhất). DE không có lịch giờ đóng/mở cửa và không nhờ Core: điểm epoch suy từ chính các nến trend đã về (cách xa hơn một độ dài
                    khung thì không suy, chỉ quan sát trong cửa sổ chờ). Nến trend có thể về trước, cùng lúc hay sau nến trigger; luật không phụ thuộc thứ tự về. HAI loại giờ đóng (2026-12-05): giờ đóng THẬT của nến trend
                    (``close_time`` của kết quả module: giờ Core ghi trên nến, ngắn hơn một độ dài khung với nến cuối ngày bị cắt lúc nghỉ phiên) quyết định nến nào đã đóng (chọn nến, PRESENT); giờ đóng THEO LƯỚI (giờ mở cộng độ dài
                    khung) chỉ dùng để suy DUE/NONE, vì sau nến bị cắt lưới vẫn đi tiếp từ giờ đóng danh định;
  3. QUYẾT ĐỊNH:   ``evaluate`` (``decide`` là vỏ bọc chỉ trả tín hiệu cuối): tín hiệu của chiến lược chỉ phát ở nến mà MỌI yếu tố trend tham chiếu (theo epoch) cùng chiều. Có yếu tố ngược chiều thì tín hiệu được DỜI sang nến kế tiếp,
                    tối đa ``max_shift_bars`` nến kể từ nến có tín hiệu; nến đầu tiên mọi yếu tố cùng chiều thì phát, hết số nến dời mà vẫn lệch thì bỏ. Có tín hiệu NGƯỢC chiều xuất hiện giữa chừng thì tín hiệu đang chờ bị hủy
                    (tín hiệu ngược là tín hiệu mới, tự chạy theo cùng quy tắc). Một nến chỉ được quyết khi đã HẾT CỬA SỔ CHỜ hoặc khi MỌI yếu tố của nó đã PRESENT (mục 4); lúc quyết, yếu tố nào ở trạng thái DUE mà nến đóng đúng Ce chưa về thì tín hiệu thô đó bị BỎ
                    (không phát, không dời). Giá vào lệnh là close của nến phát (lệnh MARKET), hoặc giá chờ ở đỉnh (BUY) / đáy (SELL) của nến phát (lệnh STOP); atr tính từ chính nến phát. ``signal_reason`` (thành field ``comment``
                    của tín hiệu cuối, dành cho NGƯỜI đọc, OE không đọc) là lý do của chiến lược cộng phần tham chiếu: yếu tố trend nào, ở khung nào, nến nào đã dùng và chiều của nó, và (nếu có dời) nến tín hiệu thô. Tín hiệu còn
                    được XÉT LẠI tới ``lookback_bars`` nến sau nến tín hiệu (số nến dời cộng số nến còn hiệu lực sau nến phát) để tín hiệu mà publisher bỏ lỡ lúc đáng phát (tắt, tồn đọng) vẫn được phát nếu còn hiệu lực; việc DỜI vẫn chỉ
                    tối đa ``max_shift_bars`` nến, nên xét lại không làm tín hiệu nào phát ở nến khác nến đáng phát;
  4. CỬA SỔ CHỜ:   (``TrendWaits``) epoch được xác định TRƯỚC (``reference_state`` lúc nến trigger vừa được đánh giá), rồi mới tính chuyện chờ: mọi nến cần quyết chờ TỐI ĐA ``trend_wait_seconds`` của profile kể từ LẦN ĐẦU DE đánh
                    giá nó, kể cả khi không phải điểm epoch. Nến được quyết SỚM ngay khi MỌI yếu tố của nó đã PRESENT (nến trend đóng đúng Ce đã về: nến phải dùng đã chắc chắn, chờ thêm không đổi kết quả). Nến còn yếu tố DUE (nến
                    đáng lẽ đóng đúng Ce chưa về) hoặc NONE (nến trend đóng cùng giờ mà DE không suy ra trước, vd đầu tuần, sau nghỉ phiên, nhịp nến đổi, có thể còn về: DE không biết thế nào là đủ) thì chờ tới hết cửa sổ rồi mới quyết,
                    nên nến trend về trong cửa sổ vẫn được dùng. Hết cửa sổ: yếu tố ở trạng thái DUE mà nến chưa về thì BỎ HẲN tín hiệu thô (nến về sau cũng không phát, không dời nến kế, chỉ ghi một lần ở
                    ``Decision.skipped``); yếu tố ở trạng thái NONE thì dùng nến đã đóng gần nhất, và nếu nến đóng đúng Ce về SAU khi đã quyết thì ghi nhận ở ``Decision.late`` (tín hiệu đã phát không rút lại được). Nến cũ hơn nến mới nhất
                    trong bảng nến coi như đã hết cửa sổ (khi độ dài khung trigger không ngắn hơn cửa sổ), nên khởi động lại không phải chờ lại cả chuỗi nến. Đồng hồ là đồng hồ THẬT đơn điệu do người gọi đưa vào ``TrendWaits(clock)``
                    (``time.monotonic``), KHÔNG phải ``now`` dùng kiểm hiệu lực tín hiệu: cửa sổ đo độ trễ dữ liệu về tới DE. ``due_cells`` cho vòng lặp biết ô nào vừa tới hạn
                    để đánh giá lại (không có sự kiện nào đánh thức ô lúc hết cửa sổ). Sổ chỉ nằm trong bộ nhớ của tiến trình, nên khởi động lại thì sổ mất (cửa sổ đếm lại). ``evaluate`` và ``decide`` vẫn là hàm thuần: nến nào đã hết cửa sổ
                    và tín hiệu thô nào đã bị bỏ là đầu vào ``settled`` và ``skipped`` của chúng, do ``TrendWaits`` giữ;
  5. ĐỐI CHIẾU:   (26/11) cạnh luật epoch tự suy ở trên, mỗi nến lần đầu được quyết ghi lại ``Claim`` cho từng yếu tố trend: engine kết luận gì (PRESENT, DUE hay NONE) và đã dùng nến trend nào (``Evaluation.claims``,
                    ``Decision.claims``, mỗi nến một lần). ``confirm_epoch`` đem kết luận đó so với hai trường Core ghi trên nến (``closing``: các khung đóng cùng lúc; ``closingtime``: giờ đóng) và trả ba phép kiểm: điểm epoch,
                    giờ đóng nến trigger, giờ đóng nến trend đã dùng (kể cả: Core có nói nến trend KẾ TIẾP đã đóng kịp không; Core ghi giờ khác mà vẫn đúng nến đã dùng thì chỉ là ``TIME_DIFFERS``, vd nến cắt ngắn
                    lúc nghỉ phiên). CHỈ để xác nhận và cảnh báo: không phép kiểm nào đổi một tín hiệu, một cửa sổ chờ hay một quyết định (``evaluate`` chọn nến, dời, hủy, bỏ y như cũ).

Giới hạn đã biết: điểm epoch suy từ nến trend đã về nên (a) ngày đổi giờ mùa hè/đông của symbol chạy 24/7, nhịp nến khung dài đổi giờ đóng, nến kế tiếp có thể bị coi là đến hạn một lần và bị bỏ oan; (b) nến trend đóng cùng giờ mà DE
không suy ra trước, về trễ hơn cửa sổ chờ, thì DE đã quyết bằng nến cũ (có cảnh báo, không rút được tín hiệu).
File này không giữ tên chiến lược hay yếu tố nào và không gọi Redis; tham số (số nến dời, chu kỳ atr, loại giá vào lệnh, độ dài khung, cửa sổ chờ) do người gọi truyền vào.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from typing import NamedTuple

import numpy as np
import pandas as pd

from de.src.indicator import atr

# Bảng trend rỗng (chưa có nến trend nào về): ``reference_state`` trả DUE nên mọi tín hiệu đều phải có nến trend mới được quyết (hết cửa sổ mà vẫn chưa có thì bỏ).
_EMPTY_TREND = pd.DataFrame(
    {"bartime": pd.Series(dtype="datetime64[us]"), "close_time": pd.Series(dtype="datetime64[us]"), "trend_bias": pd.Series(dtype="float64")}
)

Cell = tuple[str, str, str]  # (chiến lược, symbol, khung trigger): mỗi ô quyết định


# -- sổ đăng ký ----------------------------------------------------------------------------------------------------------------------------------------


class TrendRef(NamedTuple):
    """Một yếu tố trend mà chiến lược tham chiếu: tên đăng ký (khoá ở ``trends:`` của config, cũng là tên kết quả của nó), khung của nó và độ dài khung (configuration.timeframe_duration)."""

    name: str
    timeframe: str
    length: pd.Timedelta


class Registration(NamedTuple):
    """Một ô quyết định: tín hiệu của chiến lược ``strategy`` ở ``symbol``, khung ``trigger_tf``, được xét với MỌI yếu tố trong ``refs``. Độ dài khung do configuration.timeframe_duration đổi từ mã khung."""

    strategy: str
    symbol: str
    trigger_tf: str
    trigger_length: pd.Timedelta
    refs: tuple[TrendRef, ...]


def register(strategy: str, symbols: Sequence[str], trigger_tf: str, trigger_length: pd.Timedelta, refs: Sequence[TrendRef]) -> tuple[Registration, ...]:
    """Sổ đăng ký của một chiến lược cho một nhóm symbol (mỗi symbol một ô). Có yếu tố khung nhỏ hơn khung trigger thì ValueError nêu đúng chiến lược và yếu tố (danh sách yếu tố rỗng đã bị configuration từ chối trước)."""
    for ref in refs:
        if ref.length < trigger_length:
            raise ValueError(f"strategy {strategy}: trend {ref.name} on {ref.timeframe} is smaller than trigger timeframe {trigger_tf}; a trend timeframe must be >= the trigger timeframe")
    return tuple(Registration(strategy, symbol, trigger_tf, trigger_length, tuple(refs)) for symbol in symbols)


# -- reality epoch -------------------------------------------------------------------------------------------------------------------------------------


def merge_closed_reference(
    entry_df: pd.DataFrame, ref_df: pd.DataFrame, columns: Sequence[str], *, ref_close_name: str, ref_open_name: str | None = None
) -> pd.DataFrame:
    """
    Gắn vào từng nến trigger các cột ``columns`` của nến THAM CHIẾU (nến trend) ĐÃ ĐÓNG gần nhất, không nhìn trước.

    Luật "reality epoch": nến tham chiếu được dùng khi giờ đóng của nó KHÔNG MUỘN HƠN giờ đóng của nến trigger (``close_time`` của hai bảng); bằng nhau vẫn tính, vì lúc nến
    trigger đóng thì nến tham chiếu đóng cùng lúc đã biết kết quả. Điều kiện merge thực tế: ``ref.close_time <= entry.close_time``. Nến trigger chưa có nến tham chiếu nào
    thì các cột mang sang là NaN. Cột giờ đóng của nến tham chiếu được mang sang với tên ``ref_close_name`` (để kiểm và chẩn đoán); ``ref_open_name`` (không bắt buộc) là tên cột mang sang giờ MỞ (``bartime``)
    của nến tham chiếu đó: giờ mở không suy được từ giờ đóng trừ độ dài khung vì nến cuối ngày bị cắt ngắn.

    ``entry_df`` và ``ref_df`` đều phải có ``close_time`` (cùng kiểu datetime) và ``entry_df`` phải có ``bartime``; ``ref_df`` phải có ``bartime`` khi có ``ref_open_name``; kết quả sắp theo ``bartime`` tăng dần.
    """
    if entry_df.empty:
        return entry_df.copy()
    entry = entry_df.sort_values("close_time")
    if ref_df.empty:
        merged = entry.copy()
        merged[ref_close_name] = pd.NaT
        if ref_open_name is not None:
            merged[ref_open_name] = pd.NaT
        for column in columns:
            merged[column] = np.nan
    else:
        ref = ref_df[["close_time", *columns]].sort_values("close_time").rename(columns={"close_time": ref_close_name})
        if ref_open_name is not None:
            ref[ref_open_name] = ref_df["bartime"].reindex(ref.index)
        merged = pd.merge_asof(entry, ref, left_on="close_time", right_on=ref_close_name, direction="backward")
    return merged.sort_values("bartime").reset_index(drop=True)


PRESENT = "present"  # đã có nến trend đóng đúng giờ đóng nến trigger
DUE = "due"  # chưa có, mà nến trend kế tiếp đáng lẽ vừa đóng (điểm epoch của yếu tố): phải có nến
NONE = "none"  # không phải điểm epoch: dùng nến trend đã đóng gần nhất


def reference_state(reference: pd.DataFrame, entry_close: pd.Timestamp, reference_length: pd.Timedelta) -> str:
    """Nến trend của một yếu tố lúc nến trigger đóng ``entry_close`` đang ở trạng thái nào (``PRESENT``, ``DUE`` hoặc ``NONE``).

    PRESENT: có nến trend đóng ĐÚNG ``entry_close`` (giờ đóng thật, ``close_time``). DUE: chưa có, và nến trend mới nhất đã về đóng TRƯỚC ``entry_close`` đúng MỘT ``reference_length`` (nến kế tiếp của khung đáng lẽ vừa đóng); bảng trend rỗng
    cũng là DUE (chưa có nến trend nào để dùng). NONE: mọi trường hợp khác, kể cả khi nến trend mới nhất cách xa hơn một độ dài khung (sang tuần mới, nghỉ giữa phiên, nhịp nến đổi): không phỏng đoán, dùng nến đã
    đóng gần nhất (``merge_closed_reference``). Không giả định giờ neo nào của khung: chỉ nhìn các nến trend đã về. Với DUE/NONE, giờ đóng của nến mới nhất tính THEO LƯỚI (giờ mở cộng ``reference_length``), không theo giờ đóng thật:
    nến cuối ngày bị cắt ngắn đóng sớm hơn lưới, nhưng nến kế tiếp của khung vẫn mở theo lưới sau giờ nghỉ, nên dùng giờ đóng thật ở đây sẽ coi nhầm một nến đang đến là điểm epoch."""
    if reference.empty:
        return DUE
    if (reference["close_time"] == entry_close).any():
        return PRESENT
    latest = reference["bartime"].max() + reference_length
    return DUE if latest < entry_close and entry_close - latest == reference_length else NONE


# -- quyết định ----------------------------------------------------------------------------------------------------------------------------------------


def _reference_comment(reason: object, registration: Registration, table: pd.DataFrame, start: int, index: int, direction: int) -> str:
    """Nội dung ``signal_reason`` của một tín hiệu cuối, cho người đọc: lý do của chiến lược; nếu tín hiệu bị dời thì nến tín hiệu thô và số nến dời; rồi từng yếu tố trend đã dùng
    (tên@khung, giờ MỞ nến trend theo luật epoch, chiều). Mọi yếu tố đều cùng chiều tín hiệu mới được phát nên chiều của chúng là UP (BUY) hoặc DOWN (SELL). ``table`` là bảng nến đã ghép nến trend
    (cột ``open_time_<yếu tố>`` là giờ MỞ nến trend đã dùng), ``start`` là vị trí nến tín hiệu thô, ``index`` là vị trí nến phát."""
    parts = [] if pd.isna(reason) or not str(reason) else [str(reason)]
    if index != start:
        parts.append(f"signal bar {table.at[start, 'bartime']:%Y-%m-%d %H:%M}, fired +{index - start} bar(s)")
    side = "UP" if direction > 0 else "DOWN"
    used = ", ".join(f"{ref.name}@{ref.timeframe} bar {table.at[index, f'open_time_{ref.name}']:%Y-%m-%d %H:%M} {side}" for ref in registration.refs)
    parts.append(f"trend: {used}")
    return "; ".join(parts)


class Claim(NamedTuple):
    """Engine đã kết luận gì về MỘT yếu tố trend khi quyết MỘT nến trigger (để đối chiếu với Core, ``confirm_epoch``): ``bartime`` là giờ mở nến trigger, ``close_time`` là giờ đóng nó (``Ce``), ``trend`` và ``frame``
    là tên và khung của yếu tố, ``state`` là ``PRESENT``/``DUE``/``NONE`` lúc quyết, ``used_open`` và ``used_close`` là giờ mở và giờ đóng nến trend đã dùng theo luật epoch (None nếu chưa có nến trend nào),
    ``next_open`` là giờ mở nến trend KẾ TIẾP đã về (nến sớm nhất có giờ đóng engine tin muộn hơn ``used_close``; None nếu chưa có nến nào như vậy hoặc chưa dùng nến nào)."""

    bartime: pd.Timestamp
    close_time: pd.Timestamp
    trend: str
    frame: str
    state: str
    used_open: pd.Timestamp | None
    used_close: pd.Timestamp | None
    next_open: pd.Timestamp | None


class Evaluation(NamedTuple):
    """Kết quả một lần ``evaluate``: ``fires`` là các tín hiệu cuối đang đến lúc phát (các dòng theo hợp đồng util.build_signal); ``waiting`` là giờ mở những NẾN đang dừng vì chưa hết cửa sổ chờ (mỗi nến tối đa một lần);
    ``dropped`` là các (giờ mở nến tín hiệu thô, giờ mở nến đã quyết) của tín hiệu thô bị bỏ vì một yếu tố ở trạng thái DUE mà nến đóng đúng giờ đó chưa về. ``claims`` là kết luận của engine về từng yếu tố ở mỗi nến
    VỪA được quyết (nến thuộc ``claimed`` thì không lặp lại); chỉ để đối chiếu, không ảnh hưởng ba phần trên."""

    fires: list[pd.Series]
    waiting: list[pd.Timestamp]
    dropped: list[tuple[pd.Timestamp, pd.Timestamp]]
    claims: tuple[Claim, ...] = ()


def _claim(ref: TrendRef, candle: pd.Timestamp, close_time: pd.Timestamp, state: str, reference: pd.DataFrame, used_close: object) -> Claim:
    """``Claim`` của một yếu tố ở một nến đã quyết: ``used_close`` là giờ đóng nến trend theo luật epoch (NaT nếu chưa có), giờ MỞ của nó lấy từ chính dòng kết quả đó của yếu tố; nến kế tiếp là dòng
    sớm nhất có giờ đóng muộn hơn nó."""
    used = None if pd.isna(used_close) else pd.Timestamp(used_close)
    opened = following = None
    if used is not None:
        rows = reference.loc[reference["close_time"] == used, "bartime"]
        opened = pd.Timestamp(rows.iloc[-1]) if len(rows) else None
        later = reference.loc[reference["close_time"] > used, "bartime"]
        following = pd.Timestamp(later.min()) if len(later) else None
    return Claim(candle, close_time, ref.name, ref.timeframe, state, opened, used, following)


def evaluate(
    signals: pd.DataFrame | None,
    candles: pd.DataFrame,
    trends: Mapping[str, pd.DataFrame | None],
    registration: Registration,
    *,
    max_shift_bars: int,
    lookback_bars: int,
    atr_period: int,
    stop_entry: bool,
    skipped: Collection[pd.Timestamp],
    settled: Collection[pd.Timestamp],
    claimed: Collection[pd.Timestamp] = frozenset(),
) -> Evaluation:
    """Các tín hiệu cuối đang đến lúc phát của một ô, các nến đang chờ hết cửa sổ và các tín hiệu thô bị bỏ.

    ``signals``: kết quả của chiến lược (bartime, close_time, signal, reason), ``candles``: nến khung trigger tăng dần (OHLCV), ``trends``: kết quả của từng yếu tố trend theo tên (bartime, close_time, trend_bias);
    thiếu tên, None hoặc rỗng là chưa có. ``skipped``: giờ mở nến của các tín hiệu thô đã bị bỏ (mục 4 của docstring file, ``TrendWaits`` giữ): tín hiệu thô đó không được xét (không phát, không dời) nhưng vẫn
    đứng trong bảng nên vẫn hủy được tín hiệu ngược chiều đứng trước nó. ``settled``: giờ mở những nến trigger đã HẾT cửa sổ chờ nên được quyết (``TrendWaits`` giữ; ``decide`` coi mọi nến là đã hết). Với mỗi tín hiệu còn
    được xét (nến tín hiệu cách nến mới nhất không quá ``lookback_bars`` nến, ``lookback_bars`` >= ``max_shift_bars``: người gọi đặt bằng số nến dời cộng số nến còn hiệu lực sau nến phát), xét lần lượt nến tín hiệu rồi
    tối đa ``max_shift_bars`` nến kế tiếp, dừng khi:
      * nến chưa về, hoặc nến đó đã là nến của một tín hiệu NGƯỢC chiều (tín hiệu đang xét bị hủy): chưa/không phát;
      * nến chưa hết cửa sổ chờ (không thuộc ``settled``) mà còn một yếu tố chưa ở trạng thái PRESENT: chưa quyết, nến được ghi vào ``waiting``, người gọi đánh giá lại khi có nến trend mới về hoặc hết cửa sổ. Nến mà MỌI
        yếu tố đều đã PRESENT (nến trend đóng đúng Ce đã về nên nến phải dùng đã chắc chắn, chờ thêm không đổi kết quả) được quyết NGAY, không cần hết cửa sổ;
      * một yếu tố ở trạng thái DUE (``reference_state``) mà nến đóng đúng giờ đó chưa về: BỎ tín hiệu thô, ghi vào ``dropped``;
      * MỌI yếu tố (theo epoch) cùng chiều tín hiệu: PHÁT ở nến này; nến không có atr thì không phát.
    Giá vào lệnh (``entry_price``) là close của nến phát; ``stop_entry`` đúng thì là giá chờ: High của nến phát với BUY, Low của nến phát với SELL. atr tính từ chính nến phát.
    ``claimed``: giờ mở những nến trigger đã được ghi ``Claim`` ở các lần gọi trước (``TrendWaits`` giữ), để mỗi nến chỉ có ``claims`` một lần.
    Hàm thuần và xác định: gọi lại với cùng dữ liệu cho cùng kết quả, nên người gọi gọi lại mỗi khi có nến mới về; chống ghi trùng là việc của util.SignalWriter. ``fires`` là các dòng (bartime, signal, entry_price, atr,
    signal_reason) theo hợp đồng util.build_signal; ``signal_reason`` là lý do của chiến lược cộng phần tham chiếu do ``_reference_comment`` dựng.
    """
    if signals is None or signals.empty or candles.empty:
        return Evaluation([], [], [])
    bars = candles.reset_index(drop=True)
    last = len(bars) - 1
    position = {stamp: index for index, stamp in enumerate(bars["bartime"])}
    references = {ref.name: _EMPTY_TREND if trends.get(ref.name) is None else trends[ref.name] for ref in registration.refs}
    table = bars.assign(close_time=bars["bartime"] + registration.trigger_length)
    for ref in registration.refs:
        column = f"bias_{ref.name}"
        table = merge_closed_reference(
            table, references[ref.name].rename(columns={"trend_bias": column}), [column], ref_close_name=f"close_time_{ref.name}", ref_open_name=f"open_time_{ref.name}"
        )
    atr_values = atr(bars, atr_period)
    ordered = signals.sort_values("bartime").reset_index(drop=True)

    fires: list[pd.Series] = []
    waiting: list[pd.Timestamp] = []
    dropped: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    claims: dict[pd.Timestamp, tuple[Claim, ...]] = {}
    for number, signal in ordered.iterrows():
        start = position.get(signal["bartime"])
        if start is None or start < last - lookback_bars:
            continue  # nến tín hiệu không còn trong bảng nến, hoặc đã quá cửa sổ xét lại (hết hiệu lực): không còn gì để quyết định
        if signal["bartime"] in skipped:
            continue  # đã bị bỏ: bỏ hẳn tín hiệu thô này (vẫn nằm trong ``ordered`` nên vòng của các tín hiệu đứng trước nó vẫn thấy nó mà hủy)
        direction = int(signal["signal"])
        stop = last + 1
        for later in ordered.iloc[number + 1 :].itertuples():
            if int(later.signal) != direction:
                stop = position.get(later.bartime, last + 1)  # từ nến của tín hiệu ngược trở đi, tín hiệu này đã bị hủy
                break
        for index in range(start, min(start + max_shift_bars, last, stop - 1) + 1):
            candle = bars.at[index, "bartime"]
            close_time = table.at[index, "close_time"]
            states = {ref.name: reference_state(references[ref.name], close_time, ref.length) for ref in registration.refs}  # xác định epoch TRƯỚC, rồi mới tính chuyện chờ
            if candle not in settled and any(state != PRESENT for state in states.values()):
                if candle not in waiting:
                    waiting.append(candle)  # chưa hết cửa sổ chờ và còn yếu tố chưa PRESENT (DUE chưa về, hoặc NONE có thể còn nến đóng đúng giờ về): chưa quyết nến này
                break
            if candle not in claimed and candle not in claims:
                claims[candle] = tuple(_claim(ref, candle, close_time, states[ref.name], references[ref.name], table.at[index, f"close_time_{ref.name}"]) for ref in registration.refs)
            if any(state == DUE for state in states.values()):
                dropped.append((signal["bartime"], candle))  # điểm epoch của một yếu tố mà nến đóng đúng giờ đó không về kịp cửa sổ: bỏ tín hiệu
                break
            if all(table.at[index, f"bias_{ref.name}"] == direction for ref in registration.refs):
                value = atr_values.iloc[index]
                if pd.notna(value):
                    reason = signal.get("reason")
                    entry = (bars.at[index, "high"] if direction > 0 else bars.at[index, "low"]) if stop_entry else bars.at[index, "close"]
                    fires.append(
                        pd.Series(
                            {
                                "bartime": bars.at[index, "bartime"],
                                "signal": direction,
                                "entry_price": entry,
                                "atr": value,
                                "signal_reason": _reference_comment(reason, registration, table, start, index, direction),
                            }
                        )
                    )
                break
    return Evaluation(fires, waiting, dropped, tuple(claim for group in claims.values() for claim in group))


def decide(
    signals: pd.DataFrame | None,
    candles: pd.DataFrame,
    trends: Mapping[str, pd.DataFrame | None],
    registration: Registration,
    *,
    max_shift_bars: int,
    lookback_bars: int,
    atr_period: int,
    stop_entry: bool,
) -> list[pd.Series]:
    """Các tín hiệu cuối đang đến lúc phát của một ô theo luật của ``evaluate`` khi MỌI nến đã hết cửa sổ chờ và KHÔNG có tín hiệu thô nào bị bỏ từ trước: chỉ trả ``fires``. Hàm thuần và xác định."""
    settled = frozenset(candles["bartime"]) if not candles.empty else frozenset()
    return evaluate(
        signals, candles, trends, registration, max_shift_bars=max_shift_bars, lookback_bars=lookback_bars, atr_period=atr_period, stop_entry=stop_entry, skipped=frozenset(), settled=settled
    ).fires


# -- cửa sổ chờ nến trend ------------------------------------------------------------------------------------------------------------------------------


class Late(NamedTuple):
    """Một nến trend đóng đúng giờ đóng nến trigger ``bartime`` (giờ mở) về SAU khi nến trigger đã được quyết bằng nến trend cũ hơn: ``trend`` là tên yếu tố, ``used_close`` là giờ đóng nến trend đã dùng lúc quyết (None nếu
    lúc đó chưa có nến nào), ``late_seconds`` là số giây (đồng hồ thật) từ lúc bắt đầu chờ nến trigger tới lúc DE thấy nến trend. Chỉ để cảnh báo: tín hiệu đã phát không rút lại được."""

    bartime: pd.Timestamp
    trend: str
    used_close: pd.Timestamp | None
    late_seconds: float


class Decision(NamedTuple):
    """Kết quả một lần ``TrendWaits.decide``: ``fires`` là các tín hiệu cuối đang đến lúc phát; ``skipped`` là các tín hiệu thô VỪA bị bỏ vì một yếu tố ở trạng thái DUE mà nến chưa về khi hết cửa sổ, mỗi cái là
    (giờ mở nến tín hiệu thô, số giây đã chờ); mỗi tín hiệu thô chỉ xuất hiện ở ``skipped`` đúng MỘT lần (để người gọi ghi log một lần). ``late`` là các nến trend về sau khi đã quyết (cảnh báo, mỗi nến một lần).
    ``claims`` là kết luận của engine về từng yếu tố ở các nến VỪA được quyết lần đầu (mỗi nến đúng một lần), để người gọi đối chiếu với Core bằng ``confirm_epoch``."""

    fires: list[pd.Series]
    skipped: list[tuple[pd.Timestamp, float]]
    late: list[Late]
    claims: tuple[Claim, ...] = ()


class _Window(NamedTuple):
    """Cửa sổ chờ của một nến trigger: ``began`` là lúc (đồng hồ thật) DE đánh giá nến này lần đầu, ``deadline`` là lúc hết cửa sổ (``began`` cộng hạn của lần đó)."""

    began: float
    deadline: float


class TrendWaits:
    """Sổ cửa sổ chờ nến trend của một publisher (mục 4 của docstring file). Với từng ô (chiến lược, symbol, khung trigger) sổ nhớ: nến trigger nào đang chờ và từ lúc nào (``_seen``), tín hiệu thô nào đã bị bỏ (``_skipped``)
    và nến trend nào cần canh vì nến trigger đã được quyết bằng nến cũ hơn (``_watch``) và nến nào đã ghi ``Claim`` (``_claimed``). Chỉ nằm trong bộ nhớ: tiến trình khởi động lại (hoặc ô đổi config) thì sổ của nó mất, cửa sổ đếm lại và một tín hiệu thô đã bị bỏ có thể
    được xét lại nếu còn hiệu lực. ``clock`` là đồng hồ THẬT đơn điệu tính bằng giây (``time.monotonic``) do người gọi đưa vào, đọc MỘT lần mỗi lần ``decide``; sổ không dùng giờ nến, giờ máy hay giờ ảo của publisher."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self.clock = clock
        self._seen: dict[Cell, dict[pd.Timestamp, _Window]] = {}
        self._deadlines: dict[tuple[Cell, pd.Timestamp], float] = {}
        self._skipped: dict[Cell, set[pd.Timestamp]] = {}
        self._watch: dict[Cell, dict[tuple[pd.Timestamp, str], pd.Timestamp | None]] = {}
        self._watched: dict[Cell, set[pd.Timestamp]] = {}
        self._claimed: dict[Cell, set[pd.Timestamp]] = {}

    def decide(
        self,
        signals: pd.DataFrame | None,
        candles: pd.DataFrame,
        trends: Mapping[str, pd.DataFrame | None],
        registration: Registration,
        *,
        wait_limit: float,
        max_shift_bars: int,
        lookback_bars: int,
        atr_period: int,
        stop_entry: bool,
    ) -> Decision:
        """``evaluate`` có cửa sổ chờ ``wait_limit`` (giây). Các bước theo thứ tự: (1) nến đã hết cửa sổ là nến mà DE đã đánh giá từ lúc cách đây ít nhất ``wait_limit`` giây (đúng bằng ``wait_limit`` là đã hết), hoặc nến cũ hơn
        nến mới nhất trong bảng (khi độ dài khung trigger không ngắn hơn ``wait_limit``); (2) ``evaluate`` quyết các nến đã hết cửa sổ hoặc mà MỌI yếu tố đã PRESENT (quyết sớm, không ghi mốc chờ), và dừng ở nến chưa hết cửa sổ mà còn yếu tố chưa PRESENT; (3) nến mới dừng chờ thì ghi mốc bắt đầu (một lần cho mỗi nến, không
        bị đẩy lùi qua các lần đánh giá lại) và hẹn giờ cho ``due_cells``; (4) tín hiệu thô bị bỏ thì nhớ để nến trend về sau không cứu được; (5) nến vừa được quyết bằng nến trend cũ hơn thì canh xem nến trend đóng đúng
        giờ đó về sau không (``Late``). Nến ra khỏi bảng nến thì sổ quên."""
        now = self.clock()
        cell = (registration.strategy, registration.symbol, registration.trigger_tf)
        seen = self._seen.setdefault(cell, {})
        skipped = self._skipped.setdefault(cell, set())
        claimed = self._claimed.setdefault(cell, set())
        settled = {candle for candle, window in seen.items() if window.deadline <= now}
        if registration.trigger_length.total_seconds() >= wait_limit:
            settled.update(candles.loc[candles["bartime"] < candles["bartime"].max(), "bartime"])
        result = evaluate(
            signals, candles, trends, registration, max_shift_bars=max_shift_bars, lookback_bars=lookback_bars, atr_period=atr_period, stop_entry=stop_entry, skipped=skipped, settled=settled,
            claimed=claimed,
        )
        for candle in result.waiting:
            if candle not in seen:
                seen[candle] = _Window(now, now + wait_limit)
                self._deadlines[(cell, candle)] = now + wait_limit
        dropped = []
        for stamp, candle in result.dropped:
            skipped.add(stamp)
            window = seen.get(candle)
            dropped.append((stamp, now - window.began if window else 0.0))
        late = self._late(cell, registration, trends, settled, now)
        claimed.update(claim.bartime for claim in result.claims)
        self._forget(cell, candles)
        return Decision(result.fires, dropped, late, result.claims)

    def keep(self, cells: Collection[Cell]) -> None:
        """Chỉ giữ sổ của ``cells``; mọi ô khác bắt đầu lại như mới."""
        for book in (self._seen, self._skipped, self._watch, self._watched, self._claimed):
            for cell in [cell for cell in book if cell not in cells]:
                del book[cell]
        for key in [key for key in self._deadlines if key[0] not in cells]:
            del self._deadlines[key]

    def due_cells(self) -> list[Cell]:
        """Các ô có nến vừa hết cửa sổ chờ kể từ lần hỏi trước (mỗi hẹn giờ chỉ báo một lần): vòng lặp đánh giá lại các ô này vì không có sự kiện nào đánh thức ô đúng lúc hết cửa sổ. Đọc đồng hồ MỘT lần."""
        now = self.clock()
        expired = [key for key, deadline in self._deadlines.items() if deadline <= now]
        for key in expired:
            del self._deadlines[key]
        return sorted({cell for cell, _ in expired})

    def _late(self, cell: Cell, registration: Registration, trends: Mapping[str, pd.DataFrame | None], settled: Collection[pd.Timestamp], now: float) -> list[Late]:
        """Canh các nến trend không phải điểm epoch (NONE) lúc nến trigger vừa được quyết; nến trend đóng đúng giờ đó về sau thì báo ``Late`` một lần rồi thôi canh."""
        seen, watch, watched = self._seen[cell], self._watch.setdefault(cell, {}), self._watched.setdefault(cell, set())
        for candle in seen:
            if candle in watched or candle not in settled:
                continue
            watched.add(candle)
            close_time = candle + registration.trigger_length
            for ref in registration.refs:
                reference = trends.get(ref.name)
                reference = _EMPTY_TREND if reference is None else reference
                if reference_state(reference, close_time, ref.length) != NONE:
                    continue  # PRESENT: nến đã về lúc quyết; DUE: tín hiệu thô bị bỏ rồi, không còn gì để canh
                earlier = reference.loc[reference["close_time"] <= close_time, "close_time"]
                watch[(candle, ref.name)] = earlier.max() if len(earlier) else None
        found: list[Late] = []
        for (candle, name), used in list(watch.items()):
            reference = trends.get(name)
            if reference is not None and not reference.empty and (reference["close_time"] == candle + registration.trigger_length).any():
                window = seen.get(candle)
                found.append(Late(candle, name, used, now - window.began if window else 0.0))
                del watch[(candle, name)]
        return found

    def _forget(self, cell: Cell, candles: pd.DataFrame) -> None:
        """Nến ra khỏi bảng nến thì không bao giờ được xét lại: sổ không cần nhớ tín hiệu thô bị bỏ, cửa sổ chờ hay nến trend đang canh của nó. Bảng nến không rỗng (rỗng thì data_engine trả None và process_decision dừng trước)."""
        oldest = candles["bartime"].min()
        self._skipped[cell] = {stamp for stamp in self._skipped[cell] if stamp >= oldest}
        self._claimed[cell] = {stamp for stamp in self._claimed[cell] if stamp >= oldest}
        for candle in [candle for candle in self._seen[cell] if candle < oldest]:
            del self._seen[cell][candle]
            self._deadlines.pop((cell, candle), None)
            self._watched[cell].discard(candle)
        for key in [key for key in self._watch[cell] if key[0] < oldest]:
            del self._watch[cell][key]


# -- đối chiếu với Core --------------------------------------------------------------------------------------------------------------------------------

OK = "ok"
TIME_DIFFERS = "time_differs"  # Core ghi giờ đóng khác giờ engine tin, nhưng nến engine dùng vẫn đúng nến phải dùng (vd nến bị cắt ngắn lúc nghỉ phiên)
MISMATCH = "mismatch"
UNKNOWN = "unknown"
NOT_APPLICABLE = "n/a"

EPOCH_POINT = "epoch_point"
TRIGGER_CLOSE_TIME = "trigger_close_time"
TREND_CLOSE_TIME = "trend_close_time"


class Check(NamedTuple):
    """Kết quả MỘT phép đối chiếu: ``name`` (``EPOCH_POINT``, ``TRIGGER_CLOSE_TIME``, ``TREND_CLOSE_TIME``), ``result`` (``OK``, ``TIME_DIFFERS``, ``MISMATCH``, ``UNKNOWN`` khi Core không cho đủ dữ liệu, ``NOT_APPLICABLE``) và ``detail`` ngắn."""

    name: str
    result: str
    detail: str = ""


def _clock(stamp: pd.Timestamp) -> str:
    return pd.Timestamp(stamp).strftime("%Y-%m-%d %H:%M:%S")


def confirm_epoch(
    claim: Claim,
    *,
    trigger_frame: str,
    trigger_closing: frozenset[str] | None,
    trigger_closingtime: pd.Timestamp | None,
    used_closingtime: pd.Timestamp | None,
    next_closingtime: pd.Timestamp | None,
) -> tuple[Check, ...]:
    """Đối chiếu kết luận của engine (``claim``) với hai trường Core ghi trên nến, ba phép kiểm. Hàm thuần: không đổi ``claim``, không có tác dụng phụ; thiếu dữ liệu của Core thì ``UNKNOWN``, không phải ``MISMATCH``.

    ``EPOCH_POINT``: ``trigger_closing`` là các khung Core nói đóng cùng lúc với nến trigger. Engine coi yếu tố là điểm epoch khi ``PRESENT`` hoặc ``DUE``. Khớp khi hai bên cùng nói có hoặc cùng nói không; lệch có ba kiểu:
    engine không coi là điểm epoch mà Core nói khung đó đóng (``engine_missed_epoch_point``); engine thấy nến trend đóng đúng giờ mà Core nói khung đó không đóng (``engine_extra_epoch_point``); engine đang chờ một nến mà
    Core nói sẽ không có (``engine_waits_for_candle_core_denies``). Chuỗi ``closing`` thiếu, hoặc không chứa chính khung trigger (Core luôn ghi khung của nến), thì ``UNKNOWN``.
    ``TRIGGER_CLOSE_TIME``: ``trigger_closingtime`` (giờ đóng Core ghi trên nến trigger) phải bằng ``claim.close_time`` (giờ DE tự tính: giờ mở cộng độ dài khung).
    ``TREND_CLOSE_TIME``: ``used_closingtime`` (giờ đóng Core ghi trên nến trend engine đã dùng) không được sau ``claim.close_time`` (không nhìn trước tương lai), và ``next_closingtime`` (giờ đóng Core ghi trên nến trend
    KẾ TIẾP đã về, ``claim.next_open``) không được trước hoặc bằng ``claim.close_time`` (nếu có thì Core nói nến kế tiếp đã đóng kịp mà engine lại dùng nến cũ hơn: ``newer_candle_closed``). Giờ Core khác giờ engine tin
    mà hai điều trên đều ổn thì nến engine dùng vẫn là nến phải dùng: ``TIME_DIFFERS`` (``UNKNOWN`` nếu có nến kế tiếp mà Core không ghi giờ đóng của nó). Chưa dùng nến trend nào thì ``NOT_APPLICABLE``."""
    return (_epoch_point(claim, trigger_frame, trigger_closing), _trigger_close_time(claim, trigger_closingtime), _trend_close_time(claim, used_closingtime, next_closingtime))


def _epoch_point(claim: Claim, trigger_frame: str, closing: frozenset[str] | None) -> Check:
    if closing is None:
        return Check(EPOCH_POINT, UNKNOWN, "closing_missing")
    if trigger_frame.upper() not in closing:
        return Check(EPOCH_POINT, UNKNOWN, "closing_inconsistent")
    engine_point = claim.state in (PRESENT, DUE)
    core_closes = claim.frame.upper() in closing
    if engine_point == core_closes:
        return Check(EPOCH_POINT, OK)
    if core_closes:
        return Check(EPOCH_POINT, MISMATCH, "engine_missed_epoch_point")
    if claim.state == PRESENT:
        return Check(EPOCH_POINT, MISMATCH, "engine_extra_epoch_point")
    return Check(EPOCH_POINT, MISMATCH, "engine_waits_for_candle_core_denies")


def _trigger_close_time(claim: Claim, closingtime: pd.Timestamp | None) -> Check:
    if closingtime is None:
        return Check(TRIGGER_CLOSE_TIME, UNKNOWN, "closingtime_missing")
    if pd.Timestamp(closingtime) != claim.close_time:
        return Check(TRIGGER_CLOSE_TIME, MISMATCH, f"core={_clock(closingtime)} engine={_clock(claim.close_time)}")
    return Check(TRIGGER_CLOSE_TIME, OK)


def _trend_close_time(claim: Claim, closingtime: pd.Timestamp | None, next_closingtime: pd.Timestamp | None) -> Check:
    if claim.used_close is None:
        return Check(TREND_CLOSE_TIME, NOT_APPLICABLE, "no_trend_candle_used")
    if claim.next_open is not None and next_closingtime is not None and next_closingtime <= claim.close_time:
        return Check(TREND_CLOSE_TIME, MISMATCH, f"newer_candle_closed next_open={_clock(claim.next_open)} core={_clock(next_closingtime)} trigger_close={_clock(claim.close_time)}")
    if closingtime is None:
        return Check(TREND_CLOSE_TIME, UNKNOWN, "closingtime_missing")
    if pd.Timestamp(closingtime) > claim.close_time:
        return Check(TREND_CLOSE_TIME, MISMATCH, f"look_ahead core={_clock(closingtime)} trigger_close={_clock(claim.close_time)}")
    if pd.Timestamp(closingtime) != claim.used_close:
        times = f"core={_clock(closingtime)} engine={_clock(claim.used_close)}"
        if claim.next_open is not None and next_closingtime is None:
            return Check(TREND_CLOSE_TIME, UNKNOWN, f"closingtime_missing_next {times}")  # không biết nến kế tiếp đóng lúc nào: chưa nói được là cùng nến
        return Check(TREND_CLOSE_TIME, TIME_DIFFERS, f"{times} same_candle")
    return Check(TREND_CLOSE_TIME, OK)


def confirmation_result(checks: Sequence[Check]) -> str:
    """Gộp các phép kiểm của một ``Claim``: ``MISMATCH`` nếu có phép nào lệch, ngược lại ``UNKNOWN`` nếu có phép Core không cho đủ dữ liệu, ngược lại ``TIME_DIFFERS`` nếu Core ghi giờ khác mà vẫn đúng nến, còn lại ``OK``."""
    results = {check.result for check in checks}
    for result in (MISMATCH, UNKNOWN, TIME_DIFFERS):
        if result in results:
            return result
    return OK
