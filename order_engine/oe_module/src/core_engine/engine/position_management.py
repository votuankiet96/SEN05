"""Chặng 4 · Quyết định vào lệnh: ai đang giữ gì, tín hiệu mới được làm gì, và điều phối cả đường đi của MỘT tín hiệu do de_signal giao.

KHÁI NIỆM. Mỗi tín hiệu DE tạo 1 NHÓM (group) gồm N leg, N = số phần tử `legs_ktp` trong config (1..3).
Mỗi leg là 1 lệnh riêng (STOP với combo, MARKET với ma_cross, macd_break) — Open API chỉ có 1 stopLoss/1 takeProfit cho mỗi lệnh và không có request
đặt hàng loạt (ProtoOANewOrderReq, OpenApiMessages.proto) — cùng giá vào, CHUNG 1 SL, mỗi leg 1 TP riêng
(kTP_i × ATR) và 1/N ngân sách rủi ro (tổng cả nhóm = risk_percent của kênh). Trên account HEDGED mỗi
lệnh khớp thành 1 vị thế riêng ("multiple positions of the same type ... for the same symbol",
help.ctrader.com/ctrader/trading-accounts/) nên SL/TP từng leg chạy độc lập; trên account NETTED các leg
bị gộp thành 1 vị thế và thiết kế này KHÔNG dùng được (phải kiểm accountType trước khi chạy thật).

Việc duy nhất:
1. Sổ vị thế sống (PositionBook): mọi vị thế đang mở + lệnh chờ của chiến lược. Dựng lại từ ảnh chụp tài khoản lúc khởi động chỉ bằng định danh (chiến lược, khung, chân) mà nền tảng đã đọc sẵn
   từ nhãn/magic của vị thế và lệnh (clientOrderId thì KHÔNG có trên vị thế), cập nhật sống bởi event_listener.py và order_booking.py. Không tự đọc socket.
2. Luật vào lệnh (decide_exposure), giống hệt Combo.cs/MA Cross.cs: tối đa 1 NHÓM mỗi KÊNH = (chiến lược, symbol, timeframe) tại 1 thời điểm. Tín hiệu cùng hướng, cùng timeframe -> bỏ qua.
   Ngược hướng -> liệt kê TẤT CẢ leg của nhóm cũ cần xoá. 2 timeframe khác nhau trên cùng symbol là 2 nhóm độc lập hoàn toàn. Trần max_concurrent_trades đếm NHÓM (không đếm leg).
   decide_exposure CHỈ QUYẾT, không đóng lệnh: việc xoá nhóm cũ do order_booking.clear_group làm, SAU khi kế hoạch (chặng 5) đã chắc chắn đặt được.
3. Điều phối (handle_signal): hỏi lại quy cách của mã (mỗi tín hiệu; broker không còn biết mã -> bỏ tín hiệu) -> kiểm giờ giao dịch -> luật vào lệnh -> position_sizing.calculate_plan (1 lần cho cả nhóm) -> xoá nhóm cũ nếu đảo chiều -> order_booking.place_group (order_booking tự dựng yêu cầu từng leg, gắn nhãn và mã lệnh).
Cách mã hoá/đọc định danh lên lệnh (nhãn của cTrader, magic của MT5) KHÔNG nằm ở đây cũng không ở lõi: nó thuộc nền tảng; file này chỉ dùng định danh có sẵn trên vị thế/lệnh để nhận ra của OE.
Không làm: đóng hay đặt lệnh, kể cả đóng khẩn cấp `--close-all` (order_booking), tính SL/TP/khối lượng (position_sizing), biết Redis/DE (de_signal dịch tín hiệu sang TradeSignal rồi giao vào đây), tự đọc kết nối với sàn.

Lệnh MARKET (ma_cross, macd_break; TradeSignal.order_type="MARKET"): khớp ngay nên không có giá đặt trước; SL/TP của mỗi leg gửi dạng KHOẢNG
CÁCH tương đối từ giá khớp (proto không cho SL/TP tuyệt đối với MARKET) — cùng khoảng cách SL (kSL × ATR) cho mọi leg, kTP riêng từng
leg; giá SL tuyệt đối của các leg có thể lệch nhau vài tick vì các lệnh khớp ở giá hơi khác nhau. Định danh (chiến lược, khung, chân) của ma_cross tách hẳn
của combo nên các chiến lược không lẫn lệnh/vị thế của nhau.
"""

import logging
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from engine.platform_interaction.data_types import BUY, AccountSnapshot
from engine.record.log import log_event
from engine import order_booking, position_sizing  # luồng 1 chiều: position_management -> order_booking / position_sizing; order_booking KHÔNG import file này
from engine.record import discord, journal

_LOGGER = logging.getLogger(__name__)


# --------------------------------------------------------------------------------------------------
# Sổ vị thế
# --------------------------------------------------------------------------------------------------

@dataclass
class _Item:
    id: int
    kind: str  # "position" hoặc "pending_order"
    symbol: str  # tên mã trên broker
    trade_side: int
    volume: float  # đơn vị của nền tảng
    timeframe: Optional[str] = None  # None = không rõ (nhãn cũ chưa có khung) -> chặn bảo thủ mọi timeframe
    leg: Optional[int] = None
    strategy: Optional[str] = None  # tên chiến lược; None = không rõ -> khớp mọi chiến lược (bảo thủ)


class PositionBook:
    def __init__(self):
        # Khoá (kind, id), không chỉ id: positionId và orderId là 2 dãy số riêng của sàn, trùng số
        # tuy hiếm nhưng không bị loại trừ — khoá riêng theo loại để 1 vị thế không bao giờ đè 1 lệnh chờ.
        self._items: Dict[Tuple[str, int], _Item] = {}

    def seed_from_reconcile(self, snapshot: AccountSnapshot) -> None:
        """Mỗi vị thế/lệnh chờ mà nền tảng nhận ra là của OE (có `strategy`) được dựng lại kèm chiến lược, khung và chân đọc sẵn từ nhãn/magic."""
        self._items.clear()
        for position in snapshot.positions:
            if position.strategy is not None:
                self.on_position_opened(
                    position.position_id, position.symbol, position.trade_side, position.volume,
                    timeframe=position.timeframe, leg=position.leg, strategy=position.strategy,
                )
        for order in snapshot.orders:
            if order.strategy is not None:
                self.on_pending_order_opened(
                    order.order_id, order.symbol, order.trade_side, order.volume,
                    timeframe=order.timeframe, leg=order.leg, strategy=order.strategy,
                )

    def on_position_opened(self, position_id: int, symbol: str, trade_side: int, volume: float,
                           timeframe: Optional[str] = None, leg: Optional[int] = None, strategy: Optional[str] = None) -> None:
        self._items[("position", position_id)] = _Item(
            id=position_id, kind="position", symbol=symbol, trade_side=trade_side, volume=volume,
            timeframe=timeframe, leg=leg, strategy=strategy)

    def on_position_closed(self, position_id: int) -> None:
        self._items.pop(("position", position_id), None)

    def on_pending_order_opened(self, order_id: int, symbol: str, trade_side: int, volume: float,
                                timeframe: Optional[str] = None, leg: Optional[int] = None, strategy: Optional[str] = None) -> None:
        self._items[("pending_order", order_id)] = _Item(
            id=order_id, kind="pending_order", symbol=symbol, trade_side=trade_side, volume=volume,
            timeframe=timeframe, leg=leg, strategy=strategy)

    def on_pending_order_dropped(self, order_id: int) -> None:
        self._items.pop(("pending_order", order_id), None)

    def for_instrument(self, symbol: str, timeframe: str, strategy: Optional[str] = None) -> List[_Item]:
        """Mọi leg (vị thế + lệnh chờ) của ĐÚNG kênh (chiến lược, symbol, timeframe) này — item.timeframe=None (nhãn
        cũ, chưa rõ timeframe) luôn khớp, coi như chặn bảo thủ mọi timeframe của symbol đó cho tới khi tự đóng. `strategy=None` (hoặc item chưa rõ chiến lược)
        khớp mọi chiến lược; kênh của chiến lược KHÁC trên cùng symbol/khung hoàn toàn độc lập (có thể đang mua khi kênh này bán)."""
        return [
            item for item in self._items.values()
            if item.symbol == symbol and (item.timeframe == timeframe or item.timeframe is None)
            and (strategy is None or item.strategy is None or item.strategy == strategy)
        ]

    def group_count(self) -> int:
        """Số NHÓM đang có (mỗi KÊNH = (chiến lược, symbol, timeframe) có ít nhất 1 vị thế/lệnh chờ = 1 nhóm), TÍNH TRÊN MỌI
        SYMBOL — dùng cho trần "tối đa N nhóm cùng lúc". Đếm nhóm chứ không đếm leg: 3 leg của cùng 1 tín
        hiệu là 1 chỗ, không phải 3."""
        return len({(item.strategy, item.symbol, item.timeframe) for item in self._items.values()})


# --------------------------------------------------------------------------------------------------
# Luật vào lệnh (chỉ quyết)
# --------------------------------------------------------------------------------------------------

def decide_exposure(
    *,
    book: PositionBook,
    client_order_id: str,
    symbol_name: str,
    timeframe: str,
    new_trade_side: int,
    max_concurrent_trades: Optional[int],
    strategy: Optional[str] = None,
) -> Optional[List[_Item]]:
    """Phán quyết cho tín hiệu mới. None = BỎ qua tín hiệu (đã ghi lý do). Một danh sách = được vào; danh sách là các leg của nhóm cũ NGƯỢC chiều cần xoá trước khi mở nhóm mới
    (rỗng nếu không có gì phải xoá). Hàm này KHÔNG đóng hay huỷ gì: việc xoá do order_booking.clear_group làm, sau khi kế hoạch đã chắc chắn đặt được.
    Luật xét theo KÊNH (chiến lược, symbol, khung) như BacktestBot: exposure của kênh khác (chiến lược khác, khung khác, symbol khác) hoàn toàn không liên quan.
    `max_concurrent_trades=None` = không có trần."""
    existing = book.for_instrument(symbol_name, timeframe, strategy)
    open_groups = book.group_count()

    same_direction = [item for item in existing if item.trade_side == new_trade_side]
    if same_direction:
        _report(client_order_id, symbol_name, new_trade_side, "skip", "same_direction_exposure_open", open_groups)
        return None

    # Trần "tối đa N nhóm cùng lúc" — CHỈ áp khi (symbol, timeframe) này CHƯA có gì (mở thêm 1 "chỗ" mới
    # thật sự). Đảo chiều (nhóm cũ ngược chiều) không tính, vì nó thay nhóm cũ bằng nhóm mới trên
    # ĐÚNG (symbol, timeframe) đó — tổng số nhóm đang mở không đổi.
    if not existing and max_concurrent_trades is not None and open_groups >= max_concurrent_trades:
        _report(client_order_id, symbol_name, new_trade_side, "skip",
                f"max_concurrent_trades_reached_{max_concurrent_trades}", open_groups)
        return None

    return [item for item in existing if item.trade_side != new_trade_side]


def _report(client_order_id: str, symbol_name: str, side: int, decision: str, reason: str, open_groups: int) -> None:
    risk = "NONE" if decision == "proceed" else "LOW"
    # Chỉ ghi file log — EXPOSURE_DECISION không đẩy Discord (trace nội bộ, fire trên mọi tín hiệu).
    log_event(
        _LOGGER, "INFO", "EXPOSURE_DECISION", risk, component="posman",
        client_order_id=client_order_id, symbol=symbol_name, side=side, decision=decision, reason=reason,
    )
    journal.exposure_decided(client_order_id, decision, reason, open_groups=open_groups)


# --------------------------------------------------------------------------------------------------
# Điều phối: 1 tín hiệu -> 1 nhóm leg
# --------------------------------------------------------------------------------------------------

@dataclass
class TradeSignal:
    """Tín hiệu đã chuẩn hoá de_signal giao cho position_management — file này không biết Redis/DE trông thế nào."""
    group_id: str  # id duy nhất của tín hiệu (clientOrderId do DE tạo); id từng leg = group_id + ":L{n}"
    broker_symbol: str  # tên THẬT trên broker (de_signal đã dịch từ tên DE)
    timeframe: str
    trade_side: int
    entry_price: Optional[float]  # giá kích hoạt của lệnh STOP (combo); None với lệnh MARKET (ma_cross, macd_break: khớp ngay)
    atr: float
    valid_from_epoch: float
    expiration_epoch: float  # giây
    comment: str
    order_type: str = "STOP"  # "STOP" (combo) | "MARKET" (ma_cross, macd_break) — quyết định cách tính + gửi SL/TP của cả nhóm
    strategy: Optional[str] = None  # tên chiến lược của kênh — khoá của luật vào lệnh và của sổ vị thế (None = test/kiểu cũ: khớp mọi chiến lược)


def signal_skipped(signal_id: str, symbol: str, reason: str, *, component: str = "posman") -> None:
    log_event(_LOGGER, "WARNING", "SIGNAL_SKIPPED", "LOW", component=component,
              signal_id=signal_id, symbol=symbol, reason=reason)
    journal.signal_decided(signal_id, "skipped", reason)
    discord.notify(
        "SIGNAL_SKIPPED",
        f"⏭️ **{discord.escape_markdown(symbol)}** — Signal skipped\n"
        f"Reason: {discord.escape_markdown(reason)}\n"
        f"`{discord.escape_markdown(signal_id)}`",
    )


def handle_signal(
    signal: TradeSignal,
    *,
    gateway,
    converter,
    book: PositionBook,
    state,
    config,
    risk_percent: float,
) -> None:
    """Đưa MỘT tín hiệu đã qua cổng (de_signal) đi hết các chặng 4 -> 5 -> (xoá nhóm cũ) -> 6. `config` cho kSL/kTP (protection), trần số nhóm, cơ sở rủi ro, ngưỡng lệch của phép đo lỗ và tên hiển thị;
    `risk_percent` là rủi ro của kênh đã đăng ký tín hiệu này. Phía trước không còn cổng kiểm hiệu lực hay chống trùng; order_booking có hai chốt cuối trước khi gửi (chân đã có phiếu, tín hiệu hết hạn)."""
    protection = config.protection
    legs_ktp = list(protection.legs_ktp)
    journal.signal_levels(signal.group_id, protection.ksl, legs_ktp)

    display = config.display_name(signal.broker_symbol)

    # Quy cách của mã đổi theo thời gian (tick value theo tỷ giá từng giây, mức dừng tối thiểu, chế độ giao dịch; nền tảng không có tin "symbol đã đổi" thì đổi lúc nào không báo): hỏi lại cho MỖI tín hiệu.
    # Broker không còn biết mã (ValueError) -> bỏ tín hiệu, chưa đụng gì.
    try:
        converter.refresh(gateway.market.symbol_spec(signal.broker_symbol))
    except ValueError:
        signal_skipped(signal.group_id, display, "symbol_unknown_to_broker")
        return
    symbol_info = converter.get(signal.broker_symbol)

    # Symbol có thể đang đóng cửa/nghỉ lễ/bị broker khoá, hoặc giá vào đã bị thị trường chạy qua — gửi lệnh lúc đó chỉ nhận về lỗi. Chặn TRƯỚC luật vào lệnh để 1 tín hiệu không đặt được cũng không
    # kích hoạt đảo chiều đóng nhóm cũ. Giá thị trường (nền tảng nào có) đưa vào để nền tảng tự suy "đang đóng cửa" (tuổi của giá) và kiểm giá vào của lệnh STOP; nền tảng có lịch giao dịch thì không cần.
    quote = gateway.market.quote(signal.broker_symbol)
    unavailable = converter.unavailable_reason(signal.broker_symbol, quote, time.time(), signal.trade_side, signal.entry_price)
    if unavailable is not None:
        signal_skipped(signal.group_id, display, unavailable)
        return

    open_groups = book.group_count()
    to_clear = decide_exposure(
        book=book, client_order_id=signal.group_id, symbol_name=signal.broker_symbol,
        timeframe=signal.timeframe, new_trade_side=signal.trade_side, max_concurrent_trades=config.risk.max_concurrent_trades,
        strategy=signal.strategy,
    )
    if to_clear is None:
        return
    if not to_clear:
        _report(signal.group_id, signal.broker_symbol, signal.trade_side, "proceed", "no_existing_exposure", open_groups)

    direction = 1 if signal.trade_side == BUY else -1
    plan = position_sizing.calculate_plan(
        gateway=gateway, converter=converter,
        symbol_name=signal.broker_symbol, direction=direction, entry_price=signal.entry_price, atr=signal.atr,
        ksl=protection.ksl, legs_ktp=legs_ktp, risk_percent=risk_percent, client_order_id=signal.group_id,
        display=display, order_type=signal.order_type, risk_basis=config.risk.risk_basis, quote=quote,
        max_discrepancy_percent=config.risk.max_loss_discrepancy_percent,
    )
    position_sizing.record_plan(
        plan, signal_id=signal.group_id, symbol_name=signal.broker_symbol, side=signal.trade_side, timeframe=signal.timeframe, order_type=signal.order_type,
        atr=signal.atr, ksl=protection.ksl, risk_percent=risk_percent, spec=symbol_info,
    )

    if not plan.placeable:
        # position_sizing.py đã tự log + báo Discord lý do cụ thể (SIZE_TOO_SMALL / SIZE_UNRELIABLE) — nhóm luôn đủ N leg hoặc không
        # đặt gì, không đặt thiếu leg vì khối lượng. Nhóm cũ (nếu có) CÒN NGUYÊN vì chưa xoá gì.
        journal.signal_decided(signal.group_id, "skipped", "size_unreliable" if plan.problem else "size_too_small")
        return

    if signal.order_type == "MARKET":
        # SL của lệnh MARKET phải đủ xa giá mà sàn dùng để đo nó (nền tảng có luật đó mới trả lý do): hỏi TRƯỚC khi xoá nhóm cũ, nếu không một nhóm mới sẽ bị từ chối ngay sau khi nhóm cũ đã đóng.
        stops_problem = converter.stops_problem(signal.broker_symbol, plan.sl_distance_price, quote)
        if stops_problem is not None:
            signal_skipped(signal.group_id, display, stops_problem)
            return

    if to_clear:
        # Kế hoạch đã chắc chắn đặt được -> mới xoá nhóm cũ: khối lượng quá nhỏ thì không bao giờ làm mất vị thế cũ mà không có nhóm mới. Hạn của tín hiệu KHÔNG được kiểm ở đây:
        # tín hiệu đã hết hạn vẫn xoá nhóm cũ, rồi chốt hết hạn của order_booking chặn việc gửi nhóm mới (đo bằng thí nghiệm 2026-11-05; chưa lần nào xảy ra trong dữ liệu thật).
        stuck = order_booking.clear_group(to_clear, gateway=gateway, state=state, book=book, by_signal=signal.group_id)
        if stuck is not None:
            _report(signal.group_id, signal.broker_symbol, signal.trade_side, "skip", f"could_not_clear_opposing_{stuck.kind}_{stuck.id}", open_groups)
            return
        _report(signal.group_id, signal.broker_symbol, signal.trade_side, "proceed", "reversed_closed_previous_exposure", open_groups)

    order_booking.place_group(
        signal, plan, symbol_info=symbol_info, display=display,
        gateway=gateway, converter=converter, book=book, state=state,
    )
