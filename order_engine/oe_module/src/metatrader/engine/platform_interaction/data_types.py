"""Kiểu dữ liệu THUẦN mà nhóm platform_interaction trả về cho phần còn lại của OE.

Việc duy nhất: định nghĩa dữ liệu — tài khoản, vị thế, lệnh, deal, quy cách mã giao dịch, thông báo, phản hồi — ở dạng dataclass đã đổi hết sang số/chữ thường (không giữ đối tượng pmt5api nào);
cùng thang đo của nền tảng (khối lượng tính bằng LOT, tiền theo tiền tài khoản, mọi mốc thời gian là epoch UTC) và phép tính lãi/lỗ ròng của một deal. Đồng hồ của broker (`BrokerClock`) cũng ở đây vì nó là một thang đo.
Không làm: gửi hay nhận gì với broker, dịch dữ liệu của pmt5api (event_transformation.py), quyết định giao dịch.

Khác bản cTrader (ctrader/src/engine/platform_interaction/data_types.py): MT5 không có mã số của mã giao dịch (symbolId) — tên mã trên broker LÀ khoá; khối lượng là LOT (số thực) chứ không phải "0.01 unit";
tiền là số thực theo tiền tài khoản (không chia moneyDigits); lệnh/vị thế KHÔNG mang nhãn do OE đặt mà mang `magic` (số nguyên) và `comment` — cách OE mã hoá chiến lược/khung/chân vào magic nằm ở event_transformation.py,
còn ở đây lệnh/vị thế mang sẵn định danh đã giải mã (`strategy`, `timeframe`, `leg`) theo tiếng của lõi.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import ClassVar, Optional, Tuple
from zoneinfo import ZoneInfo

BUY = 1
SELL = 2


class BrokerClock:
    """Đồng hồ của broker: pmt5api trả mọi mốc thời gian dạng datetime "naive" theo GIỜ SERVER của broker (đã đo trên demo FxPro: UTC+3 vào tháng 10), còn phần còn lại của OE chỉ dùng epoch UTC.
    `server_timezone` là "UTC" hoặc tên IANA của múi giờ máy chủ broker (vd "Europe/Athens"). Sai giá trị này làm quote bị coi là cũ/tương lai và lệnh chờ hết hạn lệch giờ."""

    def __init__(self, server_timezone: str = "UTC"):
        self._tz = timezone.utc if server_timezone == "UTC" else ZoneInfo(server_timezone)

    def to_utc_epoch(self, wall: Optional[datetime]) -> Optional[float]:
        """Giờ treo tường (naive) của server -> epoch UTC. None -> None (trường vắng). Giờ lặp lại lúc lùi giờ mùa hè (fold) là mơ hồ — lấy lần xuất hiện thứ nhất."""
        if wall is None:
            return None
        return wall.replace(tzinfo=self._tz).timestamp()

    def to_wall(self, utc_epoch: float) -> datetime:
        """Epoch UTC -> giờ treo tường (naive) của server — dạng pmt5api nhận cho giờ hết hạn của lệnh chờ."""
        return datetime.fromtimestamp(utc_epoch, tz=self._tz).replace(tzinfo=None)

    def utc_offset_seconds(self, utc_epoch: float) -> float:
        return datetime.fromtimestamp(utc_epoch, tz=self._tz).utcoffset().total_seconds()


@dataclass(frozen=True)
class SessionInfo:
    """Phiên tới máy chủ giao dịch của broker (không có terminal: "nối được" = phiên TCP tới server còn sống)."""
    connected: bool
    can_trade: bool
    is_investor: bool  # đang dùng mật khẩu investor (chỉ đọc)
    trading_disabled_by_server: bool
    is_confirmed: bool
    utc_offset_seconds: Optional[int]


@dataclass(frozen=True)
class TraderInfo:
    login: int
    balance: float  # số dư của các lệnh đã đóng, chưa cộng lãi lỗ đang treo
    equity: float  # số dư + lãi/lỗ đang treo
    currency: str
    leverage: int
    account_type: str  # "HEDGED" | "NETTED"


@dataclass(frozen=True)
class Quote:
    bid: float
    ask: float
    time_utc: float  # epoch UTC của tick


@dataclass(frozen=True)
class SymbolSpec:
    """Quy cách một mã giao dịch, theo tên THẬT trên broker. Tên hiển thị cho người vận hành (vd "US30" của DE) KHÔNG nằm ở đây — đó là dữ liệu của phía logic (cấu hình kênh).
    mtapi KHÔNG cung cấp mặt nạ kiểu khớp/loại lệnh/kiểu hết hạn, mức đóng băng và giới hạn khối lượng tổng: các trường đó báo "không giới hạn" (0) để broker tự từ chối bằng mã rõ ràng."""
    name: str
    digits: int
    point: float
    tick_size: float
    tick_value: float  # giá trị 1 tick của 1 lot theo tiền tài khoản (phía mua)
    tick_value_loss: float  # như trên, phía bán — dùng cho lỗ
    contract_size: float
    min_volume: float  # lot
    max_volume: float
    step_volume: float
    volume_limit: float  # 0 = không giới hạn
    stops_level: int  # điểm
    trading_mode: str  # "FULL" | "DISABLED" | "LONGONLY" | "SHORTONLY" | "CLOSEONLY" | "UNKNOWN"
    gtc_mode: str  # "GTC" | "DAILY" | "DAILY_NO_STOPS" | "UNKNOWN"

    def lots(self, volume: float) -> float:
        """Khối lượng của MT5 ĐÃ là lot nên đổi ra lot là chính nó."""
        return volume


@dataclass(frozen=True)
class OrderHistory:
    status: str  # "ORDER_STATUS_FILLED" | "..._CANCELLED" | "..._EXPIRED" | "..._REJECTED" | "..._PENDING" | "..._UNKNOWN"
    position_ids: frozenset  # vị thế mà các deal của lệnh này đã mở
    order_type: str  # "STOP" | "MARKET" | "OTHER" | "UNKNOWN"
    is_stop_out: bool  # sàn tự cắt vì thiếu ký quỹ
    close_reason: Optional[str] = None  # MT5 báo lý do đóng ngay trên deal (Deal.reason) nên lịch sử lệnh không cần nói thêm: luôn None


def net_profit_of(profit: float, swap: float, commission: float, fee: float) -> float:
    """Lãi/lỗ ròng của 1 deal = TỔNG các số CÓ DẤU broker trả về (hoa hồng/phí/swap thường là số âm). Deal vào có profit = 0 nhưng có thể mang hoa hồng; deal ra mang lãi/lỗ.
    mtapi không có trường phí (fee) trên deal nên fee luôn 0 (hoa hồng nằm ở `commission`, đã đo: −0,04 USD mỗi 0,01 lot GOLD mỗi chiều)."""
    return float(profit + swap + commission + fee)


@dataclass(frozen=True)
class CloseDetail:
    """Chi tiết của MỘT deal đóng vị thế; tiền theo tiền tài khoản."""
    entry_price: float  # giá mở của vị thế (lõi >= 3.1.1 mới đúng: deal ra mang `open_price`)
    gross_profit: float
    swap: float
    commission: float
    fee: float
    balance_after: Optional[float] = None  # MT5 không báo số dư sau deal: nơi cần thì hỏi tài khoản (Account.balance)

    @property
    def net_profit(self) -> float:
        return net_profit_of(self.gross_profit, self.swap, self.commission, self.fee)


@dataclass(frozen=True)
class Deal:
    deal_id: int
    position_id: int
    order_id: int
    symbol: str
    trade_side: int  # chiều CỦA DEAL (deal đóng vị thế mua là SELL)
    volume: float  # lot của deal
    execution_price: float
    execution_timestamp: float  # epoch UTC
    magic: int
    comment: str
    reason: Optional[str]  # "stop_loss" | "take_profit" | "stop_out" | None — suy từ comment của deal do broker ghi ("[sl ...]", "[tp ...]", "[so ...]"); None = đóng tay / bởi một EA / bởi OE (lõi tự biết đảo chiều)
    commission: float
    swap: float
    profit: float
    close: Optional[CloseDetail]  # có = deal ĐÓNG vị thế

    @property
    def net_profit(self) -> float:
        """Phần lãi/lỗ của riêng deal này cộng vào vị thế: broker tính hoa hồng ở CẢ HAI deal (đã đo: −0,04 USD mỗi 0,01 lot GOLD mỗi chiều) nên deal VÀO cũng mang số này; deal đóng mang thêm lãi/lỗ."""
        return net_profit_of(self.profit, self.swap, self.commission, 0.0)


@dataclass(frozen=True)
class OrderData:
    order_id: int  # ticket
    order_type: str  # "STOP" | "MARKET" | "OTHER"
    symbol: str
    trade_side: int
    volume: float
    stop_price: Optional[float]  # giá kích hoạt của lệnh chờ STOP
    stop_loss: Optional[float]
    take_profit: Optional[float]
    magic: int
    comment: str
    position_id: Optional[int]
    expiration_timestamp: Optional[float]  # epoch UTC
    closing_order: bool = False  # MT5 gắn SL/TP thẳng vào vị thế (không tạo lệnh bảo vệ riêng) nên luôn False — giữ cho cùng khuôn với bản cTrader
    client_order_id: Optional[str] = None  # MT5 không có mã lệnh khách: luôn None (lõi tra sổ phiếu theo mã lệnh của sàn)
    server_time: Optional[float] = None  # không có mốc cập nhật cuối của server
    strategy: Optional[str] = None  # chiến lược/khung/chân giải mã từ magic; strategy None = KHÔNG phải lệnh của OE (lệnh tay magic 0, EA khác)
    timeframe: Optional[str] = None
    leg: Optional[int] = None

    @property
    def tag(self) -> Optional[str]:
        """Dấu sàn trả lại nguyên văn để nhận ra lệnh của OE: comment (trùng PreparedOrder.tag lúc gửi)."""
        return self.comment or None


@dataclass(frozen=True)
class PositionData:
    position_id: int  # ticket của lệnh mở ra nó (đã đo: không đổi suốt vòng đời)
    status: str  # "POSITION_STATUS_OPEN" | "POSITION_STATUS_CLOSED"
    symbol: str
    trade_side: int
    volume: float  # lot CÒN LẠI
    price: float  # giá mở
    stop_loss: Optional[float]
    take_profit: Optional[float]
    magic: int
    comment: str
    open_timestamp: Optional[float]  # epoch UTC
    strategy: Optional[str] = None  # như OrderData: giải mã từ magic; None = không phải vị thế của OE
    timeframe: Optional[str] = None
    leg: Optional[int] = None

    @property
    def server_time(self) -> Optional[float]:
        """Mốc của sàn dùng khi tin khớp không mang deal: giờ mở vị thế."""
        return self.open_timestamp

    @property
    def tag(self) -> Optional[str]:
        """Dấu sàn trả lại nguyên văn: comment của vị thế (lệnh thị trường đã khớp mang lại comment đã gửi)."""
        return self.comment or None


@dataclass(frozen=True)
class AccountSnapshot:
    """Ảnh chụp sự thật phía server: vị thế đang mở + lệnh chờ — cùng kiểu dữ liệu với những gì tin khớp lệnh mang theo (PositionData / OrderData)."""
    positions: Tuple[PositionData, ...] = ()
    orders: Tuple[OrderData, ...] = ()


@dataclass(frozen=True)
class ExecutionEvent:
    """Một thay đổi vòng đời lệnh/vị thế. MT5 không đẩy tin này cho OE: event_transformation.Events SUY RA nó bằng cách hỏi lại lịch sử của broker (xem Events). Chỉ có loại tin này (MT5 không có tin lỗi không ai hỏi
    hay tin đổi quy cách): lõi phân loại theo `kind`."""
    kind: ClassVar[str] = "execution"
    execution_type: str  # "ORDER_FILLED" | "ORDER_CANCELLED" | "ORDER_EXPIRED" | "ORDER_REJECTED"
    error_code: str
    order: OrderData
    position: Optional[PositionData]
    deal: Optional[Deal]


@dataclass(frozen=True)
class SentOrder:
    """Lệnh đúng như LÊN DÂY (giá đã làm tròn) — để nhật ký ghi lại TRƯỚC khi gửi."""
    order_type: str
    volume: float
    stop_price: Optional[float]
    stop_loss: Optional[float]
    take_profit: Optional[float]
    stop_loss_distance: Optional[float]  # lệnh MARKET: khoảng cách giá tới SL / TP mà nơi tính đã định (SL/TP tuyệt đối gửi đi được dựng từ giá thị trường lúc gửi)
    take_profit_distance: Optional[float]
    time_in_force: Optional[str]
    expiration_timestamp: Optional[float]  # epoch UTC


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
