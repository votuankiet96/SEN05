"""Mọi thứ dạng protobuf -> dữ liệu thuần.

Việc duy nhất: là NƠI DUY NHẤT dịch dạng dây của cTrader sang dataclass của data_types.py — tin cTrader gửi tới mà OE không hỏi (khớp lệnh, đóng vị thế, lệnh bị huỷ/hết hạn/từ chối, lỗi, symbol đổi),
các phần của phản hồi (vị thế, lệnh, deal, đóng vị thế, ảnh chụp tài khoản, quy cách mã), lệnh sắp gửi (`SentOrder`) và mã/mô tả lỗi của mọi loại phản hồi lỗi. Cũng giữ hộp thư `Events`
(tin kế tiếp của cTrader ở dạng dữ liệu thuần).
Dịch sang tiếng của lõi tại đây: symbolId -> tên mã (qua `SymbolIndex`), tiền nguyên của sàn -> số thực, epoch mili-giây -> giây, và NHÃN lệnh/vị thế <-> định danh (chiến lược, khung, chân) — quy ước
nhãn "<chiến lược>_<khung>_L<chân>" (vd "ma_cross_M20_L1") được định nghĩa MỘT chỗ ở đây: `leg_label` để tạo (order_preparation dùng), `identity_from_label` để đọc lại. Nhãn kiểu cũ (chưa có khung/chân) vẫn đọc được.
Tin chỉ để người lập trình nghe (giá, loại tin lạ) bị bỏ ngay ở đây, không đi tiếp.
Không làm: xử lý tin (cập nhật sổ, báo Discord — việc của event_listener.py), gửi yêu cầu hay chờ phản hồi (connector.py).
"""

import os
import re
import sys
import time
from dataclasses import replace
from typing import Optional, Tuple

_PROTO_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "proto", "generated")
if _PROTO_DIR not in sys.path:
    sys.path.insert(0, _PROTO_DIR)

import OpenApiCommonMessages_pb2 as common_messages  # noqa: E402
import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

from engine.platform_interaction.data_types import (
    AccountSnapshot, CloseDetail, Deal, ExecutionEvent, Holiday, OrderData, OrderErrorEvent, PositionData, RequestErrorEvent, SentOrder, SymbolChangedEvent, SymbolIndex, SymbolSpec,
    money_scale, net_profit_of, price_from_wire,
)

_MAX_DRAIN_SECONDS = 0.5  # `Events.next` bỏ tin giá liên tục tới chừng này giây rồi trả None, để vòng chính vẫn được phục vụ khi tin giá dồn dập
_LEG_SUFFIX = re.compile(r"^L(\d+)$")


def optional_field(message, name: str):
    """Giá trị field optional của proto, hoặc None nếu vắng."""
    return getattr(message, name) if message.HasField(name) else None


def _seconds(milliseconds: Optional[int]) -> Optional[float]:
    """Mốc thời gian mili-giây của cTrader -> epoch giây (None vẫn là None)."""
    return None if milliseconds is None else milliseconds / 1000.0


# --------------------------------------------------------------------------------------------------
# Nhãn lệnh <-> định danh (chiến lược, khung, chân)
# --------------------------------------------------------------------------------------------------

def leg_label(strategy: str, timeframe: str, leg: int) -> str:
    """Nhãn thật sự gửi lên cTrader của một chân — vd leg_label("combo", "H1", 2) = "combo_H1_L2"."""
    return f"{strategy}_{timeframe}_L{leg}"


def identity_from_label(label: Optional[str], strategies) -> Tuple[Optional[str], Optional[str], Optional[int]]:
    """(chiến lược, khung, chân) của một nhãn lệnh/vị thế OE; (None, None, None) nếu nhãn không thuộc chiến lược nào trong `strategies` (lệnh tay, chiến lược khác, không có nhãn).
    Nhãn có dạng `<chiến lược>[_<khung>[_L<chân>]]`: nhãn cũ nhất (đúng tên chiến lược) cho khung/chân None. Hai tên chiến lược có tiền tố chung không bao giờ lẫn nhau: chọn tên DÀI nhất khớp.
    None coi như rỗng. `strategies` là tên các chiến lược account chạy (dữ liệu thuần do cổng đưa vào)."""
    label = label or ""
    strategy = None
    for name in strategies:
        if (label == name or label.startswith(name + "_")) and (strategy is None or len(name) > len(strategy)):
            strategy = name
    if strategy is None:
        return None, None, None
    parts = label[len(strategy) + 1:].split("_") if label.startswith(strategy + "_") else []
    timeframe = parts[0] if parts and parts[0] else None
    leg = None
    if len(parts) >= 2:
        match = _LEG_SUFFIX.match(parts[1])
        if match:
            leg = int(match.group(1))
    return strategy, timeframe, leg


# --------------------------------------------------------------------------------------------------
# Dịch từng đối tượng
# --------------------------------------------------------------------------------------------------

def _trade_data(message) -> Tuple[Optional[str], Optional[int], Optional[int], Optional[int]]:
    """(label, symbol_id, trade_side, volume) trong `tradeData` của lệnh/vị thế; cả bốn là None nếu thông báo không mang tradeData."""
    if not message.HasField("tradeData"):
        return None, None, None, None
    trade = message.tradeData
    return trade.label, trade.symbolId, optional_field(trade, "tradeSide"), trade.volume


def _order_from_wire(order, index: SymbolIndex, strategies) -> OrderData:
    label, symbol_id, trade_side, volume = _trade_data(order)
    strategy, timeframe, leg = identity_from_label(label, strategies)
    order_type = model_messages.ProtoOAOrderType.Name(order.orderType)
    return OrderData(
        order_id=order.orderId, client_order_id=order.clientOrderId, order_type=order_type,
        closing_order=order_type == "STOP_LOSS_TAKE_PROFIT" or (bool(order.closingOrder) if order.HasField("closingOrder") else False),
        is_stop_out=bool(order.isStopOut) if order.HasField("isStopOut") else False,
        stop_price=optional_field(order, "stopPrice"), stop_loss=optional_field(order, "stopLoss"),
        relative_stop_loss_distance=price_from_wire(order.relativeStopLoss) if order.HasField("relativeStopLoss") else None,
        position_id=optional_field(order, "positionId"), server_time=_seconds(optional_field(order, "utcLastUpdateTimestamp")),
        symbol=index.name_of(symbol_id), trade_side=trade_side, volume=volume, strategy=strategy, timeframe=timeframe, leg=leg,
    )


def _position_from_wire(position, index: SymbolIndex, strategies) -> PositionData:
    label, symbol_id, trade_side, volume = _trade_data(position)
    strategy, timeframe, leg = identity_from_label(label, strategies)
    return PositionData(
        position_id=position.positionId, status=model_messages.ProtoOAPositionStatus.Name(position.positionStatus), price=position.price,
        stop_loss=optional_field(position, "stopLoss"), server_time=_seconds(optional_field(position, "utcLastUpdateTimestamp")),
        symbol=index.name_of(symbol_id), trade_side=trade_side, volume=volume, strategy=strategy, timeframe=timeframe, leg=leg,
    )


def close_detail_from_wire(detail) -> CloseDetail:
    digits = optional_field(detail, "moneyDigits")
    scale = money_scale(digits)
    fee = optional_field(detail, "pnlConversionFee") or 0
    return CloseDetail(
        entry_price=detail.entryPrice, gross_profit=detail.grossProfit / scale, swap=detail.swap / scale, commission=detail.commission / scale, fee=fee / scale,
        net_profit=net_profit_of(detail.grossProfit, detail.swap, detail.commission, fee, digits), balance_after=detail.balance / scale,
    )


def deal_from_wire(deal, index: SymbolIndex) -> Deal:
    """ProtoOADeal -> Deal (deal đóng vị thế thì có `close`)."""
    return Deal(
        deal_id=deal.dealId, position_id=deal.positionId, order_id=deal.orderId, symbol=index.name_of(deal.symbolId), trade_side=deal.tradeSide,
        status=model_messages.ProtoOADealStatus.Name(deal.dealStatus), volume=deal.volume, execution_price=optional_field(deal, "executionPrice"),
        execution_timestamp=deal.executionTimestamp / 1000.0,
        close=close_detail_from_wire(deal.closePositionDetail) if deal.HasField("closePositionDetail") else None,
    )


def snapshot_from_wire(reconcile_res, index: SymbolIndex, strategies) -> AccountSnapshot:
    """ProtoOAReconcileRes -> AccountSnapshot. Vị thế và lệnh trong phản hồi này là CÙNG kiểu ProtoOAPosition / ProtoOAOrder với tin khớp lệnh nên dùng chung bộ dịch."""
    return AccountSnapshot(
        positions=tuple(_position_from_wire(p, index, strategies) for p in reconcile_res.position),
        orders=tuple(_order_from_wire(o, index, strategies) for o in reconcile_res.order),
    )


def spec_from_wire(full, quote_asset_id: Optional[int], name: str = "") -> SymbolSpec:
    """ProtoOASymbol (đầy đủ) -> SymbolSpec. `quote_asset_id` chỉ biết khi tra qua danh sách nhẹ; `name` do nơi gọi (Market) cho biết."""
    return SymbolSpec(
        symbol_id=full.symbolId, digits=full.digits, pip_position=full.pipPosition, lot_size=full.lotSize, min_volume=full.minVolume,
        max_volume=full.maxVolume, step_volume=full.stepVolume, trading_mode=model_messages.ProtoOATradingMode.Name(full.tradingMode),
        schedule_time_zone=full.scheduleTimeZone, schedule=[(interval.startSecond, interval.endSecond) for interval in full.schedule],
        holidays=[
            Holiday(
                name=holiday.name, time_zone=holiday.scheduleTimeZone, date_days=holiday.holidayDate, is_recurring=holiday.isRecurring,
                start_second=optional_field(holiday, "startSecond"), end_second=optional_field(holiday, "endSecond"),
            )
            for holiday in full.holiday
        ],
        quote_asset_id=quote_asset_id, name=name,
    )


def sent_order_from_wire(order) -> SentOrder:
    """ProtoOANewOrderReq đã soạn -> SentOrder: nội dung ĐÚNG như lên dây (giá đã làm tròn), để nhật ký ghi lại trước khi gửi."""
    return SentOrder(
        order_type=model_messages.ProtoOAOrderType.Name(order.orderType), volume=order.volume,
        stop_price=optional_field(order, "stopPrice"), stop_loss=optional_field(order, "stopLoss"), take_profit=optional_field(order, "takeProfit"),
        stop_loss_distance=price_from_wire(order.relativeStopLoss) if order.HasField("relativeStopLoss") else None,
        take_profit_distance=price_from_wire(order.relativeTakeProfit) if order.HasField("relativeTakeProfit") else None,
        time_in_force=model_messages.ProtoOATimeInForce.Name(order.timeInForce) if order.HasField("timeInForce") else None,
        expiration_timestamp=_seconds(optional_field(order, "expirationTimestamp")),
    )


def error_of(response) -> Tuple[str, str]:
    """(mã lỗi, mô tả) của một phản hồi lỗi — chỗ DUY NHẤT đọc mã/mô tả lỗi từ dạng dây.
    ProtoOAErrorRes / ProtoErrorRes / ProtoOAOrderErrorEvent mang cả mã lẫn mô tả; ProtoOAExecutionEvent (ORDER_REJECTED...) chỉ mang mã nên mô tả rỗng; loại khác không phải phản hồi lỗi."""
    if isinstance(response, (messages.ProtoOAOrderErrorEvent, messages.ProtoOAErrorRes, common_messages.ProtoErrorRes)):
        return response.errorCode, response.description
    if isinstance(response, messages.ProtoOAExecutionEvent):
        return response.errorCode, ""
    return "UNKNOWN", "không nhận được phản hồi rõ ràng trong thời gian chờ"


def close_failure_of(response) -> Tuple[str, str]:
    """(mã lỗi, mô tả) của một việc đóng vị thế KHÔNG thành. ExecutionEvent (huỷ / từ chối / hết hạn, hay loại tin lạ) mang errorCode của sàn nếu có; không có thì mã là tên loại tin, kèm trạng thái deal của sàn
    (bên thanh khoản từ chối -> deal REJECTED) để dòng log nói đúng điều đã xảy ra. Loại phản hồi lỗi khác đọc bằng error_of."""
    if not isinstance(response, messages.ProtoOAExecutionEvent):
        return error_of(response)
    kind = model_messages.ProtoOAExecutionType.Name(response.executionType)
    deal = f"; deal {model_messages.ProtoOADealStatus.Name(response.deal.dealStatus)}" if response.HasField("deal") else ""
    return response.errorCode or f"CLOSING_ORDER_{kind}", f"the closing order ended {kind}{deal}; the position stays open"


def close_reason_of(order_type: str, is_stop_out: bool) -> Optional[str]:
    """Lý do đóng suy từ LỆNH ĐÓNG (cTrader không gửi "đóng vì sao" trên deal): lệnh bảo vệ SL/TP do server tạo -> "sl_or_tp" (lõi tự phân SL hay TP theo giá đóng); server tự cắt vì thiếu ký quỹ -> "stop_out";
    còn lại None (đóng tay, đảo chiều, --close-all: lõi tự biết). Bảo vệ xét TRƯỚC stop-out, đúng như bản cũ."""
    if order_type == "STOP_LOSS_TAKE_PROFIT":
        return "sl_or_tp"
    return "stop_out" if is_stop_out else None


def event_from_wire(event, index: SymbolIndex, strategies) -> ExecutionEvent:
    """ProtoOAExecutionEvent -> ExecutionEvent. Deal ĐÓNG mang lý do đóng suy từ lệnh của chính tin này (close_reason_of)."""
    order = _order_from_wire(event.order, index, strategies)
    deal = deal_from_wire(event.deal, index) if event.HasField("deal") else None
    if deal is not None and deal.close is not None:
        deal = replace(deal, reason=close_reason_of(order.order_type, order.is_stop_out))
    return ExecutionEvent(
        execution_type=model_messages.ProtoOAExecutionType.Name(event.executionType), error_code=event.errorCode,
        order=order, position=_position_from_wire(event.position, index, strategies), deal=deal,
    )


def event_from_incoming(incoming, index: SymbolIndex, strategies):
    """Tin của cTrader -> dữ liệu thuần; None với tin OE không cần (giá, loại tin lạ)."""
    message = incoming.message
    if isinstance(message, messages.ProtoOAExecutionEvent):
        return event_from_wire(message, index, strategies)
    if isinstance(message, messages.ProtoOAOrderErrorEvent):
        error_code, error_description = error_of(message)
        return OrderErrorEvent(order_id=message.orderId, error_code=error_code, error_description=error_description)
    if isinstance(message, messages.ProtoOASymbolChangedEvent):
        return SymbolChangedEvent(symbols=tuple(name for name in (index.name_of(symbol_id) for symbol_id in message.symbolId) if name is not None))
    if isinstance(message, messages.ProtoOAErrorRes):
        error_code, error_description = error_of(message)
        return RequestErrorEvent(error_code=error_code, error_description=error_description)
    return None


class Events:
    """Hộp thư thông báo của MỘT kết nối cTrader. `index` và `strategies` là dữ liệu thuần do cổng đưa vào (bảng tên mã; tên các chiến lược của account)."""

    def __init__(self, link, index: SymbolIndex, strategies):
        self._link = link
        self._index = index
        self._strategies = tuple(strategies)

    def next(self):
        """Tin kế tiếp của cTrader ở dạng dữ liệu thuần (ExecutionEvent, OrderErrorEvent, RequestErrorEvent hoặc SymbolChangedEvent), hoặc None nếu chưa có tin nào (None KHÔNG phải lỗi; chỉ chặn
        tối đa 1 giây khi bộ đệm không còn tin trọn vẹn nào). Tin giá và tin lạ bị bỏ ngay ở đây rồi đọc tiếp — chỉ trả None sau `_MAX_DRAIN_SECONDS` nếu tin giá dồn dập, để vòng chính vẫn được phục vụ."""
        deadline = time.monotonic() + _MAX_DRAIN_SECONDS
        while True:
            incoming = self._link.receive()
            if incoming is None:
                return None
            event = event_from_incoming(incoming, self._index, self._strategies)
            if event is not None:
                return event
            if time.monotonic() >= deadline:
                return None
