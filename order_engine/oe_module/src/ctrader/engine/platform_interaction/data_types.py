"""Kiểu dữ liệu THUẦN mà nhóm platform_interaction trả về cho phần còn lại của OE.

Việc duy nhất: định nghĩa dữ liệu — tài khoản, vị thế, lệnh, deal, quy cách mã giao dịch, thông báo, phản hồi — ở dạng dataclass đã đổi hết sang số/chữ thường (không giữ đối tượng protobuf nào);
cùng thang đo của nền tảng (giá, khoảng cách giá, khối lượng) và phép tính lãi/lỗ ròng của một deal.
Tiếng của lõi (core_engine): mã giao dịch là TÊN trên broker (bảng symbolId <-> tên là `SymbolIndex`, dữ liệu thuần do `Market` điền, các điểm nghiệp vụ khác chỉ đọc); khối lượng là con số đúng đơn vị của
cTrader ("0.01 of a unit", lõi không đổi nó); tiền là số thực theo tiền tài khoản; mốc thời gian là epoch GIÂY; lệnh/vị thế mang sẵn định danh (chiến lược, khung, chân) do event_transformation giải mã từ nhãn.
Không làm: gửi hay nhận gì với cTrader, dịch tin (event_transformation.py), quyết định giao dịch.
"""

import os
import sys
from dataclasses import dataclass
from typing import ClassVar, Dict, List, Optional, Tuple

_PROTO_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "proto", "generated")
if _PROTO_DIR not in sys.path:
    sys.path.insert(0, _PROTO_DIR)

import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

PRICE_SCALE = 100_000  # bid/ask trong ProtoOASpotEvent và relativeStopLoss/relativeTakeProfit: "1/100000 of unit of a price" (xác nhận từ proto gốc)
VOLUME_SCALE = 100  # mọi field volume: "0.01 of a unit" (xác nhận từ proto gốc, OpenApiMessages.proto:89) — số UNIT thật = volume / VOLUME_SCALE
BUY = model_messages.ProtoOATradeSide.BUY
SELL = model_messages.ProtoOATradeSide.SELL


def price_from_wire(raw: int) -> float:
    """Số nguyên ở thang 1/100000 (bid/ask, relativeStopLoss/relativeTakeProfit) -> giá hoặc khoảng cách giá thật."""
    return raw / PRICE_SCALE


def price_to_wire(price: float) -> int:
    """Giá hoặc khoảng cách giá thật -> số nguyên ở thang 1/100000 (ngược của price_from_wire)."""
    return int(round(price * PRICE_SCALE))


class SymbolIndex:
    """Bảng mã giao dịch của tài khoản: symbolId <-> tên trên broker. Dữ liệu thuần, không có đường truyền: `Market.symbol_specs` điền từ danh sách mã ĐẦY ĐỦ của tài khoản (không chỉ các mã OE giao dịch,
    để tin về lệnh tay của mã khác vẫn đọc ra tên), còn Account / Orders / Events chỉ đọc. symbolId KHÔNG portable giữa broker nên bảng dựng lại mỗi lần nối."""

    def __init__(self):
        self._names: Dict[int, str] = {}
        self._ids: Dict[str, int] = {}

    def fill(self, names_by_id: Dict[int, str]) -> None:
        self._names = dict(names_by_id)
        self._ids = {name: symbol_id for symbol_id, name in names_by_id.items()}

    def name_of(self, symbol_id: Optional[int]) -> Optional[str]:
        """Tên của mã; None nếu chưa biết mã đó (hoặc `symbol_id` là None: thông báo không mang tradeData)."""
        return self._names.get(symbol_id)

    def id_of(self, name: str) -> int:
        """symbolId của mã theo tên. KeyError nếu tài khoản không có mã đó (nơi gọi chỉ hỏi các mã đã nạp)."""
        return self._ids[name]


@dataclass(frozen=True)
class TraderInfo:
    balance: float  # số dư của các lệnh đã đóng (đã chia 10^moneyDigits), chưa cộng lãi lỗ đang treo
    deposit_asset_id: int
    account_type: str  # "HEDGED" | "NETTED" | "SPREAD_BETTING"


@dataclass(frozen=True)
class Holiday:
    name: str
    time_zone: str
    date_days: int  # số ngày kể từ 1/1/1970 (proto: OpenApiModelMessages.proto:698)
    is_recurring: bool
    start_second: Optional[int]  # giây kể từ 00:00 ngày nghỉ; None = nghỉ trọn ngày
    end_second: Optional[int]


@dataclass(frozen=True)
class SymbolSpec:
    """Quy cách một mã giao dịch. `name` (tên trên broker) do `Market` điền; `quote_asset_id` chỉ có khi tra qua danh sách nhẹ (Market.symbol_specs), tra lại theo tên (Market.symbol_spec) thì None.
    Tên hiển thị cho người vận hành (vd "US30" của DE) KHÔNG nằm ở đây — đó là dữ liệu của phía logic (cấu hình kênh), không phải của nền tảng."""
    symbol_id: int
    digits: int
    pip_position: int
    lot_size: int
    min_volume: int
    max_volume: int
    step_volume: int
    trading_mode: str  # "ENABLED" | "DISABLED_WITHOUT_PENDINGS_EXECUTION" | ...
    schedule_time_zone: str  # rỗng nếu broker không khai
    schedule: List[Tuple[int, int]]  # (startSecond, endSecond) kể từ CHỦ NHẬT 00:00 theo schedule_time_zone
    holidays: List[Holiday]
    quote_asset_id: Optional[int] = None
    name: str = ""

    @property
    def pip_size(self) -> float:
        """Giá trị 1 pip theo đơn vị giá của mã (pipPosition = số chữ số thập phân của 1 pip)."""
        return 10 ** (-self.pip_position)

    def lots(self, volume: float) -> float:
        """Khối lượng (đơn vị của cTrader) -> số LOT cho người đọc: volume / lotSize (hai số cùng thang của sàn; volume / VOLUME_SCALE là số unit, không phải lot). Không có lotSize thì trả số unit."""
        return volume / self.lot_size if self.lot_size else volume / VOLUME_SCALE


@dataclass(frozen=True)
class ConversionLeg:
    symbol_id: int
    base_asset_id: int
    quote_asset_id: int


@dataclass(frozen=True)
class OrderHistory:
    status: str  # tên ProtoOAOrderStatus, vd "ORDER_STATUS_FILLED"
    position_ids: frozenset  # vị thế mà các deal của lệnh này đã mở
    order_type: str  # tên ProtoOAOrderType, vd "STOP_LOSS_TAKE_PROFIT" = lệnh SL/TP do sàn tạo
    is_stop_out: bool  # sàn tự cắt vì thiếu ký quỹ
    close_reason: Optional[str] = None  # lý do đóng nếu lệnh này là lệnh ĐÓNG vị thế ("sl_or_tp" | "stop_out" | None) — cùng nghĩa với Deal.reason


def money_scale(money_digits: Optional[int]) -> int:
    """Số chia để đổi số tiền nguyên của sàn ra tiền thật: 10^moneyDigits (không có moneyDigits thì không chia)."""
    return (10 ** money_digits) if money_digits else 1


def net_profit_of(gross: int, swap: int, commission: int, conversion_fee: int, money_digits: Optional[int]) -> float:
    """Lãi/lỗ ròng của 1 deal đóng = TỔNG các số CÓ DẤU broker trả về (khoản phí là số âm), chia 10^moneyDigits — cộng các số NGUYÊN rồi mới chia.

    Bằng chứng (chuỗi balance_after của 7 lần đóng liên tiếp OE10, 26-28/9): delta số dư khớp 7/7 với gross + commission + swap. Công thức cũ (gross - commission) sai đúng lần duy
    nhất có phí: GOLD 28/9, 742.39 + (-5.04) = 737.35 = mức tăng số dư thật. Swap: OE11 (Pepperstone) 26/9 gross -50.16, swap +1.66, số dư 10000.00 -> 9951.50 = -50.16 + 1.66.
    pnlConversionFee: OE11 JPN225 28/9 vẫn = 0 — chưa thấy giá trị khác 0, giả định cùng quy ước."""
    return (gross + swap + commission + conversion_fee) / money_scale(money_digits)


@dataclass(frozen=True)
class CloseDetail:
    """Chi tiết của MỘT deal đóng (ProtoOAClosePositionDetail), tiền đã đổi sang số thực theo tiền tài khoản (chia 10^moneyDigits). `net_profit` tính từ các số NGUYÊN (xem net_profit_of)."""
    entry_price: float
    gross_profit: float
    swap: float
    commission: float
    fee: float  # pnlConversionFee
    net_profit: float
    balance_after: float


@dataclass(frozen=True)
class Deal:
    deal_id: int
    position_id: int
    order_id: int
    symbol: Optional[str]  # tên mã trên broker; None nếu bảng mã không có mã đó
    trade_side: int
    status: str  # tên ProtoOADealStatus
    volume: int
    execution_price: Optional[float]
    execution_timestamp: float  # epoch giây
    close: Optional[CloseDetail]  # có = deal ĐÓNG vị thế
    reason: Optional[str] = None  # cTrader không báo lý do đóng trên deal: lõi tự suy từ lệnh đóng (xem OrderData.closing_order) — luôn None ở đây

    @property
    def net_profit(self) -> float:
        """Phần lãi/lỗ của riêng deal này cộng vào vị thế: deal đóng = lãi/lỗ ròng của nó; deal mở = 0 (cTrader tính đủ phí ở deal đóng — xem CloseDetail)."""
        return self.close.net_profit if self.close is not None else 0.0


@dataclass(frozen=True)
class OrderData:
    order_id: int
    client_order_id: str
    order_type: str  # tên ProtoOAOrderType: "STOP", "MARKET", "STOP_LOSS_TAKE_PROFIT"...
    closing_order: bool  # True = lệnh bảo vệ SL/TP do SERVER tạo cho một vị thế (không phải lệnh chờ của OE): orderType STOP_LOSS_TAKE_PROFIT hoặc closingOrder
    is_stop_out: bool
    stop_price: Optional[float]
    stop_loss: Optional[float]
    relative_stop_loss_distance: Optional[float]  # khoảng cách giá tới SL (lệnh MARKET); đã đổi từ thang 1/100000
    position_id: Optional[int]
    server_time: Optional[float]  # epoch giây lần cập nhật cuối ở server (utcLastUpdateTimestamp)
    symbol: Optional[str]  # tên mã trên broker; None = thông báo không mang tradeData (hoặc mã lạ)
    trade_side: Optional[int]
    volume: Optional[int]
    strategy: Optional[str] = None  # chiến lược/khung/chân giải mã từ nhãn; strategy None = KHÔNG phải lệnh của OE (lệnh tay, chiến lược khác, không có nhãn)
    timeframe: Optional[str] = None
    leg: Optional[int] = None

    @property
    def tag(self) -> Optional[str]:
        """Dấu sàn trả lại nguyên văn để nhận ra lệnh của OE: mã lệnh khách (clientOrderId); trùng PreparedOrder.tag lúc gửi."""
        return self.client_order_id or None


@dataclass(frozen=True)
class PositionData:
    position_id: int
    status: str  # tên ProtoOAPositionStatus, vd "POSITION_STATUS_CLOSED"
    price: float
    stop_loss: Optional[float]
    server_time: Optional[float]  # epoch giây lần cập nhật cuối ở server (utcLastUpdateTimestamp)
    symbol: Optional[str]  # tên mã trên broker; None = thông báo không mang tradeData (hoặc mã lạ)
    trade_side: Optional[int]
    volume: Optional[int]
    strategy: Optional[str] = None  # như OrderData: giải mã từ nhãn; None = không phải vị thế của OE
    timeframe: Optional[str] = None
    leg: Optional[int] = None

    @property
    def tag(self) -> Optional[str]:
        """cTrader không gắn mã lệnh khách lên vị thế (chỉ lệnh mới có) nên không có dấu nào để nối vị thế với phiếu."""
        return None


@dataclass(frozen=True)
class AccountSnapshot:
    """Ảnh chụp sự thật phía server: vị thế đang mở + lệnh chờ — cùng kiểu dữ liệu với những gì tin khớp lệnh mang theo (PositionData / OrderData)."""
    positions: Tuple[PositionData, ...] = ()
    orders: Tuple[OrderData, ...] = ()


@dataclass(frozen=True)
class ExecutionEvent:
    kind: ClassVar[str] = "execution"  # lõi phân loại tin theo `kind`, không import từng lớp (nền tảng khác không có đủ các lớp)
    execution_type: str  # tên ProtoOAExecutionType: "ORDER_FILLED", "ORDER_CANCELLED", "ORDER_EXPIRED", "ORDER_REJECTED"...
    error_code: str
    order: OrderData
    position: PositionData
    deal: Optional[Deal]


@dataclass(frozen=True)
class OrderErrorEvent:
    kind: ClassVar[str] = "order_error"
    order_id: int
    error_code: str
    error_description: str


@dataclass(frozen=True)
class RequestErrorEvent:
    kind: ClassVar[str] = "request_error"
    error_code: str
    error_description: str


@dataclass(frozen=True)
class SymbolChangedEvent:
    kind: ClassVar[str] = "symbols_changed"
    symbols: Tuple[str, ...]  # tên các mã đổi quy cách (mã chưa có tên trong bảng mã thì bị bỏ ở nơi dịch)


@dataclass(frozen=True)
class SentOrder:
    """Lệnh đúng như LÊN DÂY (giá đã làm tròn) — để nhật ký ghi lại TRƯỚC khi gửi."""
    order_type: str
    volume: int
    stop_price: Optional[float]
    stop_loss: Optional[float]
    take_profit: Optional[float]
    stop_loss_distance: Optional[float]  # lệnh MARKET: khoảng cách giá tới SL / TP (đã đổi từ thang 1/100000)
    take_profit_distance: Optional[float]
    time_in_force: Optional[str]
    expiration_timestamp: Optional[float]  # epoch giây


@dataclass(frozen=True)
class OrderReply:
    accepted: bool
    order_id: Optional[int]
    error_code: Optional[str]
    error_description: Optional[str]
    response_ms: float
    server_ms: Optional[int]


@dataclass(frozen=True)
class CancelReply:
    ok: bool
    error_code: Optional[str]
    error_description: Optional[str]


@dataclass(frozen=True)
class CloseReply:
    ok: bool
    already_closed: bool  # True: vị thế đã không còn mở (mục tiêu "vị thế này không còn mở" đã đạt)
    error_code: Optional[str]
    error_description: Optional[str]
