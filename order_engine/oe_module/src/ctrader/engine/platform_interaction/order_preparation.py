"""Đặt, huỷ, đóng LỆNH trên cTrader.

Việc duy nhất: soạn lệnh chờ (STOP) hoặc lệnh thị trường (MARKET) thành yêu cầu hợp lệ, mô tả đúng nội dung sẽ gửi (`SentOrder`, để nhật ký ghi TRƯỚC khi gửi), gửi và chờ ĐÚNG phản hồi của lệnh đó,
huỷ lệnh chờ, đóng vị thế; trả về kết quả thuần (OrderReply / CancelReply / CloseReply). Ở đây chỉ nói phản hồi nào thuộc về lệnh nào (theo mã lệnh khách, mã lệnh, mã vị thế).
Không làm: quyết định đặt lệnh nào, bao nhiêu lot, giá nào, có vào lệnh hay không (position_management.py, position_sizing.py, order_booking.py), ghi sổ; gửi/chờ/báo lỗi (cổng connector.py làm qua
`ask_order`); dịch dạng dây (event_transformation.py).
"""

import os
import sys
import time
from typing import Optional

_PROTO_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "proto", "generated")
if _PROTO_DIR not in sys.path:
    sys.path.insert(0, _PROTO_DIR)

import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

from engine.platform_interaction.event_transformation import error_of, leg_label, sent_order_from_wire
from engine.platform_interaction.data_types import CancelReply, CloseReply, OrderReply, SentOrder, SymbolIndex, price_to_wire

_POSITION_ALREADY_CLOSED_ERRORS = ("POSITION_NOT_FOUND", "POSITION_NOT_OPEN")  # vị thế KHÔNG còn mở (đã đóng sẵn vì chạm SL/TP hoặc bị đóng tay)
# Proto ghi `comment` tối đa 512, nhưng FxPro và IC Markets từ chối từ 101 ký tự trở lên ("Field comment is too long", INVALID_REQUEST — đo 2026-11-18 bằng yêu cầu khối lượng 0: 100 qua,
# 101 trượt, bước kiểm comment chạy TRƯỚC bước kiểm khối lượng). Comment của DE (MA Cross kèm lý do trend) dài tới 157 ký tự -> cắt ở đây, nơi duy nhất biết giới hạn của sàn.
_MAX_COMMENT_CHARS = 100


def _fit_comment(comment: str) -> str:
    return comment[:_MAX_COMMENT_CHARS]


class PreparedOrder:
    """Lệnh đã soạn xong, chưa gửi. Nội dung dây giữ kín bên trong; bên ngoài chỉ thấy `sent` (mô tả), `client_order_id` và `tag`."""

    def __init__(self, message, sent: SentOrder, client_order_id: str, market: bool):
        self._message = message
        self.sent = sent
        self.client_order_id = client_order_id
        self.market = market

    @property
    def tag(self) -> str:
        """Dấu sàn trả lại nguyên văn để nhận ra lệnh này sau khi nối lại (OrderData.tag): cTrader trả lại mã lệnh khách."""
        return self.client_order_id


def _response_matcher(sent_msg_id: str, client_order_id: str):
    """Chỉ nhận phản hồi ĐÚNG của lệnh vừa gửi.

    2 cách khớp, chấp nhận cả hai vì mỗi cách có giới hạn riêng:
      - `clientMsgId` trên envelope: cách chính thức để khớp response tức thời với request (report gốc), do chính OE sinh ra nên chắc chắn duy nhất.
      - `order.clientOrderId`: phòng trường hợp server không echo clientMsgId trên ExecutionEvent — field này cTrader "trả nguyên lại trong execution report" (xác nhận từ
        tài liệu DE), và nơi gọi đặt nó là mã riêng của từng lệnh nên cũng là duy nhất.
    `ProtoOAOrderErrorEvent`/`ProtoOAErrorRes` KHÔNG mang clientOrderId nên không lọc chính xác được — chấp nhận chúng (lỗi bay về ngay sau khi gửi gần như chắc chắn là của
    chính lệnh này). Đây là giới hạn đã biết, cần xác nhận lại trên demo."""

    def matches(incoming) -> bool:
        if incoming.client_msg_id == sent_msg_id:
            return True
        if isinstance(incoming.message, messages.ProtoOAExecutionEvent):
            return incoming.message.order.clientOrderId == client_order_id
        return True

    return matches


def _market_response_matcher(sent_msg_id: str, client_order_id: str):
    """Như _response_matcher nhưng KHÔNG nhận tin ORDER_FILLED: lệnh MARKET khớp ngay nên tin khớp tới sát sau ORDER_ACCEPTED; nếu nó bị nuốt ở đây thì người nghe tin không bao giờ
    biết vị thế đã mở (nơi gọi kẹt ở trạng thái "đã nhận", vẫn coi là lệnh chờ). Tin khớp thuộc về hộp thư thông báo (event_transformation.Events)."""
    base = _response_matcher(sent_msg_id, client_order_id)

    def matches(incoming) -> bool:
        if (isinstance(incoming.message, messages.ProtoOAExecutionEvent)
                and incoming.message.executionType == model_messages.ProtoOAExecutionType.ORDER_FILLED):
            return False
        return base(incoming)

    return matches


def _order_id_matcher(sent_msg_id: str, order_id: int):
    def matches(incoming) -> bool:
        if incoming.client_msg_id == sent_msg_id:
            return True
        if isinstance(incoming.message, messages.ProtoOAExecutionEvent):
            return incoming.message.order.orderId == order_id
        if isinstance(incoming.message, messages.ProtoOAOrderErrorEvent):
            return incoming.message.orderId == order_id
        return True

    return matches


def _position_id_matcher(sent_msg_id: str, position_id: int):
    def matches(incoming) -> bool:
        if incoming.client_msg_id == sent_msg_id:
            return True
        if isinstance(incoming.message, messages.ProtoOAExecutionEvent):
            return incoming.message.position.positionId == position_id
        if isinstance(incoming.message, messages.ProtoOAOrderErrorEvent):
            return incoming.message.positionId == position_id
        return True

    return matches


class Orders:
    """Các thao tác lệnh trên MỘT tài khoản cTrader, gửi qua đường truyền `link`. `index` là bảng tên mã (dữ liệu thuần) để đổi tên mã ra symbolId."""

    def __init__(self, link, ctid_trader_account_id: int, index: SymbolIndex):
        self._link = link
        self._ctid = ctid_trader_account_id
        self._index = index

    def prepare_stop_order(self, *, symbol: str, trade_side: int, volume: int, stop_price: float, stop_loss: Optional[float],
                           take_profit: Optional[float], expiration_epoch: float, strategy: str, timeframe: str, leg: int, comment: str, client_order_id: str) -> PreparedOrder:
        """Soạn lệnh CHỜ (STOP) với SL/TP tuyệt đối, hết hạn GOOD_TILL_DATE lúc `expiration_epoch` (giây). Giá phải được LÀM TRÒN theo số lẻ của mã trước khi tới đây (server
        TỪ CHỐI chứ không tự làm tròn). Định danh (chiến lược, khung, chân) được mã hoá thành nhãn của lệnh (event_transformation.leg_label)."""
        order = messages.ProtoOANewOrderReq()
        order.ctidTraderAccountId = self._ctid
        order.symbolId = self._index.id_of(symbol)
        order.orderType = model_messages.ProtoOAOrderType.STOP
        order.tradeSide = trade_side
        order.volume = volume
        order.stopPrice = stop_price
        if stop_loss is not None:
            order.stopLoss = stop_loss
        if take_profit is not None:
            order.takeProfit = take_profit
        # timeInForce mặc định proto2 = GOOD_TILL_CANCEL nếu bỏ trống — đặt tường minh GOOD_TILL_DATE vì nơi gọi đã có sẵn giờ hết hạn thật, để cTrader tự huỷ đúng giờ.
        order.timeInForce = model_messages.ProtoOATimeInForce.GOOD_TILL_DATE
        order.expirationTimestamp = int(expiration_epoch * 1000)  # giây (đầu vào) -> ms (cTrader)
        order.label = leg_label(strategy, timeframe, leg)
        order.comment = _fit_comment(comment)
        order.clientOrderId = client_order_id
        return PreparedOrder(order, sent_order_from_wire(order), client_order_id, market=False)

    def prepare_market_order(self, *, symbol: str, trade_side: int, volume: int, stop_loss: Optional[float], take_profit: Optional[float], stop_loss_distance: float,
                             take_profit_distance: float, strategy: str, timeframe: str, leg: int, comment: str, client_order_id: str) -> PreparedOrder:
        """Soạn lệnh THỊ TRƯỜNG. Proto ghi stopLoss/takeProfit tuyệt đối "không hỗ trợ cho lệnh MARKET" -> SL/TP là KHOẢNG CÁCH tương đối từ giá khớp (thang 1/100000 giá); `stop_loss` và `take_profit`
        tuyệt đối (nền tảng khác cần) vì thế bị bỏ qua. Không đặt stopPrice/timeInForce/expirationTimestamp: lệnh MARKET khớp ngay, không có hạn trên server. Khoảng cách SL/TP phải dương:
        nơi tính (position_sizing) đã bảo đảm, hàm này không kiểm lại."""
        relative_stop_loss = price_to_wire(stop_loss_distance)
        relative_take_profit = price_to_wire(take_profit_distance)
        order = messages.ProtoOANewOrderReq()
        order.ctidTraderAccountId = self._ctid
        order.symbolId = self._index.id_of(symbol)
        order.orderType = model_messages.ProtoOAOrderType.MARKET
        order.tradeSide = trade_side
        order.volume = volume
        order.relativeStopLoss = relative_stop_loss
        order.relativeTakeProfit = relative_take_profit
        order.label = leg_label(strategy, timeframe, leg)
        order.comment = _fit_comment(comment)
        order.clientOrderId = client_order_id
        return PreparedOrder(order, sent_order_from_wire(order), client_order_id, market=True)

    def submit(self, prepared: PreparedOrder, *, is_booked=None) -> OrderReply:
        """Gửi lệnh đã soạn và chờ đúng phản hồi của nó (tối đa 15 giây; hết giờ thì TimeoutError nổi lên cho nơi gọi). ORDER_ACCEPTED -> accepted; mọi thứ khác là bị từ chối.
        `is_booked` (nền tảng không có mã lệnh khách cần nó để nhận ra lệnh vừa gửi) cTrader không dùng: phản hồi khớp theo clientOrderId."""
        started = time.monotonic()
        matcher = _market_response_matcher if prepared.market else _response_matcher
        response = self._link.ask_order(prepared._message, lambda sent_msg_id: matcher(sent_msg_id, prepared.client_order_id))
        response_ms = (time.monotonic() - started) * 1000
        if (isinstance(response, messages.ProtoOAExecutionEvent)
                and response.executionType == model_messages.ProtoOAExecutionType.ORDER_ACCEPTED):
            return OrderReply(accepted=True, order_id=response.order.orderId, error_code=None, error_description=None, response_ms=response_ms,
                              server_ms=response.order.utcLastUpdateTimestamp if response.order.HasField("utcLastUpdateTimestamp") else None)
        error_code, error_description = error_of(response)
        return OrderReply(accepted=False, order_id=None, error_code=error_code, error_description=error_description, response_ms=response_ms, server_ms=None)

    def cancel_order(self, order_id: int) -> CancelReply:
        req = messages.ProtoOACancelOrderReq()
        req.ctidTraderAccountId = self._ctid
        req.orderId = order_id
        response = self._link.ask_order(req, lambda sent_msg_id: _order_id_matcher(sent_msg_id, order_id))
        if (isinstance(response, messages.ProtoOAExecutionEvent)
                and response.executionType == model_messages.ProtoOAExecutionType.ORDER_CANCELLED):
            return CancelReply(ok=True, error_code=None, error_description=None)
        error_code, error_description = error_of(response)
        return CancelReply(ok=False, error_code=error_code, error_description=error_description)

    def close_position(self, position_id: int, volume: int) -> CloseReply:
        req = messages.ProtoOAClosePositionReq()
        req.ctidTraderAccountId = self._ctid
        req.positionId = position_id
        req.volume = volume
        response = self._link.ask_order(req, lambda sent_msg_id: _position_id_matcher(sent_msg_id, position_id))
        # ORDER_REJECTED cũng là 1 ProtoOAExecutionEvent (mang errorCode) — KHÔNG phải thành công.
        if (isinstance(response, messages.ProtoOAExecutionEvent)
                and response.executionType != model_messages.ProtoOAExecutionType.ORDER_REJECTED):
            return CloseReply(ok=True, already_closed=False, error_code=None, error_description=None)
        error_code, error_description = error_of(response)
        if error_code in _POSITION_ALREADY_CLOSED_ERRORS:
            return CloseReply(ok=True, already_closed=True, error_code=error_code, error_description=error_description)
        return CloseReply(ok=False, already_closed=False, error_code=error_code, error_description=error_description)
