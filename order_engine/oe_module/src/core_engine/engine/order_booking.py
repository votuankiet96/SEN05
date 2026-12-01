"""Chặng 6 · Đặt lệnh — mọi hành động THẬT lên lệnh.

Việc duy nhất: đặt một lệnh (place_stop_order / place_market_order), đặt cả nhóm leg của một tín hiệu (place_group: tự dựng yêu cầu từng leg từ tín hiệu + kế hoạch rồi đặt), huỷ (cancel_and_report), đóng (close_and_report), xoá nhóm cũ khi đảo chiều
(clear_group) và đóng khẩn cấp mọi lệnh của OE (close_all, cho `--close-all`); ghi sổ phiếu TRƯỚC khi gửi, ghi kết quả sau khi sàn trả lời, và ghi vào sổ vị thế sống cho phần mình vừa xử lý. Trước khi gửi mỗi lệnh còn đúng hai chốt cuối (`_blocked_before_send`): chân này đã có phiếu chưa, tín hiệu còn hạn không. Sau chúng, sổ phiếu vẫn là lớp chặn gửi trùng cuối cùng — ghi `clientOrderId` lần hai thì báo lỗi TRƯỚC khi gửi.
Không làm: quyết định vào lệnh hay đảo chiều (position_management), tính khối lượng (position_sizing), soạn và gửi lệnh ở mức giao thức (platform_interaction).
Không import position_management: sổ vị thế sống do nơi gọi đưa vào.

Khác position_sizing.py (thuần tính toán, an toàn gọi lại vô hạn lần): mỗi hàm ở đây chỉ nên chạy ĐÚNG 1 LẦN cho mỗi tín hiệu — gửi trùng là 2 lệnh thật ngoài thị trường, không sửa lại được.

place_stop_order (combo: lệnh STOP, SL/TP tuyệt đối, hết hạn GTD) và place_market_order (ma_cross, macd_break: lệnh MARKET, SL/TP tương đối từ giá khớp).

Quy ước MÃ LỆNH của OE nằm ở đầu file này: leg_client_order_id tạo mã của từng chân (id tín hiệu + ":L<n>"); state_redis dùng lại để đọc mã. Định danh (chiến lược, khung, chân) được GẮN lên lệnh
và ĐỌC LẠI từ vị thế/lệnh bởi nền tảng (nhãn của cTrader, magic của MT5) — lõi chỉ đưa (strategy, timeframe, leg) vào prepare_* và đọc lại ba giá trị đó trên dữ liệu thuần.

Báo cáo (nhật ký, log, tin Discord) nằm ở khối `_report_*` cuối file; hàm hành động chỉ GỌI chúng, không tự ghi lời nào. Ghi sổ phiếu và sổ sống ở lại trong hàm hành động vì bắt buộc đi liền với hành động.
Khi làm bước thông báo, cả khối `_report_*` là phần dời đi.
"""

import logging
import time
from dataclasses import dataclass
from typing import Optional

from engine.platform_interaction.data_types import BUY, AccountSnapshot
from engine.platform_interaction.order_preparation import PreparedOrder
from engine.record.log import log_event
from engine.record import discord, journal

_LOGGER = logging.getLogger(__name__)


def leg_client_order_id(group_id: str, leg: int) -> str:
    """clientOrderId của từng leg = id tín hiệu + ":L{n}" (cTrader giới hạn 50 ký tự; id DE dài ~30)."""
    return f"{group_id}:L{leg}"


@dataclass
class StopOrderRequest:
    client_order_id: str
    strategy: str
    timeframe: str
    comment: str
    symbol_name: str
    trade_side: int  # data_types.BUY hoặc .SELL
    volume: float  # đơn vị của nền tảng (position_sizing)
    stop_price: float  # đã làm tròn theo quy cách của mã (position_sizing)
    stop_loss: Optional[float]
    take_profit: Optional[float]
    valid_from_epoch: float
    expiration_epoch: float  # giây — platform_interaction tự đổi sang thang của nền tảng khi gửi
    risk_amount: float  # $ dự kiến rủi ro nếu SL bị chạm — lưu lại để đối chiếu với rủi ro THẬT lúc fill
    group_id: Optional[str] = None  # id tín hiệu chung của các leg (None = lệnh đơn kiểu cũ)
    leg: Optional[int] = None  # 1..N trong nhóm


@dataclass
class MarketOrderRequest:
    """Lệnh MARKET của ma_cross/macd_break: khớp ngay nên KHÔNG có giá đặt trước. SL/TP gửi dạng KHOẢNG CÁCH tương đối từ giá khớp (xem order_preparation.prepare_market_order)."""
    client_order_id: str
    strategy: str
    timeframe: str
    comment: str
    symbol_name: str
    trade_side: int  # data_types.BUY hoặc .SELL
    volume: float  # đơn vị của nền tảng (position_sizing)
    stop_loss_distance: float  # khoảng cách giá tới SL (đơn vị giá, đã làm tròn theo quy cách mã) — cùng cho mọi leg của nhóm
    take_profit_distance: float  # khoảng cách giá tới TP của riêng leg này
    valid_from_epoch: float
    expiration_epoch: float  # giây — chỉ để kiểm hạn của tín hiệu (lệnh MARKET không có hạn trên server)
    risk_amount: float  # $ dự kiến rủi ro nếu SL bị chạm — lưu lại để đối chiếu với rủi ro THẬT lúc fill
    group_id: Optional[str] = None  # id tín hiệu chung của các leg
    leg: Optional[int] = None  # 1..N trong nhóm


def _blocked_before_send(request, state) -> bool:
    """True nếu lệnh này KHÔNG được gửi: chân này đã có phiếu (clientOrderId trùng) hoặc tín hiệu đã hết hạn. Đây là hai chốt CUỐI, ngay trước khi gửi lệnh thật.
    Tạm giữ lại theo lệnh của người dùng (2026-11-05, "có khi sẽ cần") dù chưa lần nào chạm trong dữ liệu thật 26/10–04/11. Phía trước không còn cổng cửa sổ hiệu lực nào,
    nên ở đây chỉ kiểm "chưa hết hạn" (không kiểm "chưa tới giờ"). Dùng chung cho lệnh STOP (combo) và MARKET (ma_cross, macd_break)."""
    if state.has_sent(request.client_order_id):
        _report_send_blocked(request, "duplicate_client_order_id")
        return True

    now = time.time()
    if now >= request.expiration_epoch:
        _report_send_blocked(
            request, "signal_expired_before_send",
            now=int(now), valid_from=int(request.valid_from_epoch), expiration=int(request.expiration_epoch),
        )
        return True
    return False


def _send_and_confirm(prepared: PreparedOrder, request, *, gateway, state, display: str, accepted_fields: dict) -> Optional[int]:
    """Ghi sổ "đang gửi", gửi lệnh đã soạn, đợi đúng phản hồi của lệnh này. Trả orderId nếu ORDER_ACCEPTED; None nếu bị từ chối
    (đã ghi state REJECTED + log + báo Discord). `display` là tên hiển thị của mã trong tin Discord. Kết quả không rõ (nền tảng ném lỗi kết nối) -> nổi lên, phiếu ở lại SENDING và KHÔNG gửi lại."""
    # Ghi "đang gửi" TRƯỚC khi biết kết quả — để crash ngay sau dòng gửi vẫn để lại dấu vết.
    # Phiếu lưu `prepared.tag` — dấu mà sàn trả lại nguyên văn để nối phiếu dở dang với lệnh còn sống sau restart (event_listener.resolve_pending).
    state.mark_sending(request.client_order_id, request.symbol_name, prepared.tag, request.risk_amount,
                       group_id=request.group_id, leg=request.leg)
    _report_order_sent(request, prepared)
    reply = gateway.orders.submit(prepared, is_booked=lambda order_id: state.get_by_order_id(order_id) is not None)

    if reply.accepted:
        state.mark_accepted(request.client_order_id, reply.order_id)
        _report_order_accepted(request, reply, accepted_fields)
        return reply.order_id

    state.mark_rejected(request.client_order_id)
    _report_order_rejected(request, reply, display)
    return None


def place_stop_order(
    request: StopOrderRequest,
    *,
    gateway,
    converter,
    state,
    display: str,
) -> Optional[int]:
    """Trả về orderId nếu được chấp nhận, None nếu bị chặn (đã có phiếu/hết hạn) hoặc bị từ chối. `converter` không dùng ở lệnh STOP (giá đã làm tròn từ kế hoạch) — giữ cho cùng chữ ký với lệnh MARKET."""
    if _blocked_before_send(request, state):
        return None

    # Giá đi nguyên từ kế hoạch: position_sizing đã làm tròn theo quy cách của mã (server TỪ CHỐI giá lệch quy cách chứ không tự làm tròn), nên ở đây không làm tròn lại.
    prepared = gateway.orders.prepare_stop_order(
        symbol=request.symbol_name,
        trade_side=request.trade_side,
        volume=request.volume,
        stop_price=request.stop_price,
        stop_loss=request.stop_loss,
        take_profit=request.take_profit,
        expiration_epoch=request.expiration_epoch,
        strategy=request.strategy,
        timeframe=request.timeframe,
        leg=request.leg,
        comment=request.comment,
        client_order_id=request.client_order_id,
    )
    return _send_and_confirm(
        prepared, request, gateway=gateway, state=state, display=display,
        accepted_fields=dict(
            stop_price=request.stop_price, stop_loss=request.stop_loss, take_profit=request.take_profit,
            expiration=request.expiration_epoch,
        ),
    )


def place_market_order(
    request: MarketOrderRequest,
    *,
    gateway,
    converter,
    state,
    display: str,
) -> Optional[int]:
    """Đặt 1 lệnh MARKET (1 leg của nhóm ma_cross/macd_break). Trả về orderId nếu được chấp nhận, None nếu bị chặn (đã có phiếu/hết hạn) hoặc bị từ chối.
    Tin ORDER_FILLED tới sát sau ORDER_ACCEPTED và thuộc về event_listener.

    Lệnh khớp ngay theo giá thị trường lúc gửi. Nền tảng nào chỉ nhận SL/TP tuyệt đối thì có giá thị trường (`gateway.market.quote`): SL/TP dựng ở đây từ giá tham chiếu lúc này (ask khi mua, bid khi bán) ∓/± khoảng
    cách đã tính, làm tròn theo quy cách mã. Nền tảng nhận SL/TP tương đối (không có giá để đưa) thì nhận nguyên khoảng cách."""
    if _blocked_before_send(request, state):
        return None

    quote = gateway.market.quote(request.symbol_name)
    stop_loss = take_profit = reference = None
    if quote is not None:
        direction = 1 if request.trade_side == BUY else -1
        reference = quote.ask if request.trade_side == BUY else quote.bid
        stop_loss = converter.round_price(request.symbol_name, reference - direction * request.stop_loss_distance)
        take_profit = converter.round_price(request.symbol_name, reference + direction * request.take_profit_distance)
    prepared = gateway.orders.prepare_market_order(
        symbol=request.symbol_name,
        trade_side=request.trade_side,
        volume=request.volume,
        stop_loss=stop_loss,
        take_profit=take_profit,
        stop_loss_distance=request.stop_loss_distance,
        take_profit_distance=request.take_profit_distance,
        strategy=request.strategy,
        timeframe=request.timeframe,
        leg=request.leg,
        comment=request.comment,
        client_order_id=request.client_order_id,
    )
    return _send_and_confirm(
        prepared, request, gateway=gateway, state=state, display=display,
        accepted_fields=dict(
            order_type="MARKET", stop_loss_distance=request.stop_loss_distance,
            take_profit_distance=request.take_profit_distance,
            relative_stop_loss=prepared.sent.stop_loss_distance, relative_take_profit=prepared.sent.take_profit_distance,
            reference_price=reference, stop_loss=stop_loss, take_profit=take_profit,
        ),
    )


def _leg_requests(signal, plan) -> list:
    """Yêu cầu đặt lệnh của từng leg, đúng thứ tự leg: định danh (chiến lược của tín hiệu, khung, chân) và clientOrderId theo quy ước ở đầu file này. Lệnh MARKET: SL/TP là KHOẢNG CÁCH từ giá khớp (cùng khoảng
    cách SL cho mọi leg; giá SL tuyệt đối của các leg có thể lệch nhau vài tick vì các lệnh khớp ở giá hơi khác nhau). Lệnh STOP: SL/TP là giá tuyệt đối. Mọi giá lấy nguyên từ kế hoạch (position_sizing đã làm tròn theo quy cách của mã)."""
    market = signal.order_type == "MARKET"
    requests = []
    for leg in plan.legs:
        common = dict(
            client_order_id=leg_client_order_id(signal.group_id, leg.leg),
            strategy=signal.strategy,
            timeframe=signal.timeframe,
            comment=signal.comment,
            symbol_name=signal.broker_symbol,
            trade_side=signal.trade_side,
            volume=leg.volume,
            valid_from_epoch=signal.valid_from_epoch,
            expiration_epoch=signal.expiration_epoch,
            risk_amount=leg.risk_amount,
            group_id=signal.group_id,
            leg=leg.leg,
        )
        if market:
            requests.append(MarketOrderRequest(stop_loss_distance=plan.sl_distance_price, take_profit_distance=leg.tp_distance_price, **common))
        else:
            requests.append(StopOrderRequest(stop_price=plan.entry_price, stop_loss=plan.stop_loss, take_profit=leg.take_profit, **common))
    return requests


def place_group(signal, plan, *, symbol_info, display: str, gateway, converter, book, state) -> None:
    """Đặt lần lượt từng leg của MỘT nhóm: dựng yêu cầu từng leg từ tín hiệu + kế hoạch (`_leg_requests`, đúng thứ tự leg) rồi đặt. DỪNG ở leg đầu tiên không đặt được (bị từ chối/hết hạn): lý do thường dùng
    chung cho mọi leg (giá/margin/thị trường) nên bắn tiếp chỉ thêm lệnh chắc chắn lỗi, và không có cách đúng để chọn "leg nào nên còn" — các leg ĐÃ nhận giữ nguyên (Pub/Sub không
    phát lại tín hiệu nên không tự bù được), cảnh báo Discord để người vận hành biết nhóm này thiếu leg.
    `signal` và `plan` chỉ được đọc (TradeSignal của position_management, SizingPlan của position_sizing); `book` là sổ vị thế sống: leg được nhận vào sổ NGAY. Lỗi bất thường giữa chừng (mất kết nối, sổ phiếu hỏng) không bị bắt ở đây mà đi thẳng lên vòng chính."""
    requests = _leg_requests(signal, plan)
    placed = 0
    failed_leg: Optional[int] = None
    place_order = place_market_order if signal.order_type == "MARKET" else place_stop_order
    for request in requests:
        # Lỗi nổ giữa chừng (mất kết nối, hết giờ chờ, sổ phiếu hỏng) KHÔNG bị bắt ở đây: nó đi thẳng lên vòng chính của configuration để báo và nối lại.
        # Chân đang bay đã có phiếu "đang gửi" nên sau khi nối lại event_listener.resolve_pending chốt nó theo sàn (ACCEPTED nếu lệnh còn sống);
        # các chân chưa gửi KHÔNG tự bù (Pub/Sub không phát lại tín hiệu).
        order_id = place_order(request, gateway=gateway, converter=converter, state=state, display=display)
        if order_id is None:
            failed_leg = request.leg
            break
        # Lệnh chờ PHẢI vào sổ ngay khi được nhận: nếu không, tín hiệu cùng hướng tới khi lệnh còn chờ
        # sẽ không bị chặn và tín hiệu ngược hướng sẽ không huỷ được nó. Lệnh khớp -> listener đổi sang vị thế.
        book.on_pending_order_opened(
            order_id, symbol_info.name, signal.trade_side, request.volume,
            timeframe=signal.timeframe, leg=request.leg, strategy=signal.strategy,
        )
        placed += 1

    _report_group_result(signal, plan, symbol_info, display, placed, len(requests), failed_leg)


def cancel_and_report(order_id: int, *, gateway) -> bool:
    """Huỷ một lệnh chờ trên sàn (gọi bản của platform_interaction). True nếu sàn xác nhận; thất bại thì ghi log + báo Discord rồi trả False."""
    reply = gateway.orders.cancel_order(order_id)
    if reply.ok:
        return True
    _report_cleanup_failed("cancel_order", order_id, reply, f"cancel pending order {order_id}")
    return False


def close_and_report(position_id: int, volume: float, *, gateway) -> bool:
    """Đóng một vị thế trên sàn (gọi bản của platform_interaction). True nếu đã đóng, hoặc vị thế vừa tự đóng sẵn (mục tiêu "không còn mở" đã đạt); thất bại thì ghi log + báo Discord rồi trả False."""
    reply = gateway.orders.close_position(position_id, volume)
    if reply.ok:
        if reply.already_closed:
            # Vị thế vừa chạm SL/TP (hoặc bị đóng tay) đúng lúc ta định đóng: tin đóng thật còn nằm trong hàng đợi của event_listener. Mục tiêu "vị
            # thế này không còn mở" ĐÃ đạt -> thành công. Coi là thất bại thì cả lần đảo chiều bị huỷ ("could_not_clear_opposing_position"):
            # nhóm cũ đã tự đóng mà nhóm mới cũng không được mở, và tín hiệu không được phát lại.
            _report_already_closed(position_id, reply)
        return True
    _report_cleanup_failed("close_position", position_id, reply, f"close position {position_id}")
    return False


def clear_group(items, *, gateway, state, book, by_signal: str):
    """Xoá nhóm cũ khi đảo chiều: lần lượt đóng từng vị thế, huỷ từng lệnh chờ trong `items` (do position_management liệt kê). Trả None nếu xoá hết; trả chân đầu tiên KHÔNG xoá được
    (đã dừng ở đó; các chân trước nó đã xoá rồi).
    Ghi SAU khi server đã nhận lệnh đóng/huỷ (chưa nhận thì vị thế còn nguyên, có thể đóng sau vì SL/TP) và TRƯỚC khi listener xử lý deal đóng ở vòng sau — nhờ vậy nhật ký ghi đúng lý do
    đóng là "đảo chiều".
    QUAN TRỌNG: tin xác nhận đã huỷ bị cancel_and_report()/close_and_report() "giữ lại" để trả về True/False (qua ask_order bên trong platform_interaction) nên KHÔNG BAO GIỜ tới
    event_listener.py — nơi vốn phụ trách cập nhật sổ. Nếu không tự xoá ngay ở đây, item sẽ nằm "bóng ma" trong sổ vị thế sống mãi, làm sai trần max_concurrent_trades và có thể chặn nhầm
    lần đảo chiều sau. Lệnh chờ: tin ORDER_CANCELLED là DUY NHẤT 1 tin nên cũng không bao giờ tới listener -> tự ghi CANCELLED vào sổ phiếu ở đây (nếu không, record kẹt ACCEPTED tới lần
    khởi động sau và báo cáo nhóm đếm sai). Vị thế: sau tin ORDER_ACCEPTED (đã bị chờ phản hồi lấy) còn có tin ORDER_FILLED của deal đóng, tin này TỚI listener nên lãi/lỗ + CLOSED do
    listener ghi như mọi lần đóng khác."""
    for item in items:
        if item.kind == "position":
            success = close_and_report(item.id, item.volume, gateway=gateway)
        else:
            success = cancel_and_report(item.id, gateway=gateway)
        if not success:
            return item
        _report_superseded(item, by_signal)
        if item.kind == "position":
            book.on_position_closed(item.id)
        else:
            state.mark_cancelled(item.id)
            _report_order_dropped(item)
            book.on_pending_order_dropped(item.id)
    return None


def close_all(snapshot: AccountSnapshot, *, gateway) -> None:
    """Đóng NGAY mọi vị thế + huỷ mọi lệnh chờ của OE — dùng cho `--close-all` (tình huống khẩn cấp cần dừng tất cả ngay lập tức). KHÔNG phải luồng tự động: chỉ chạy khi người vận hành
    chủ động gọi qua CLI, và chỉ đụng tới đúng lệnh/vị thế của các chiến lược account chạy (nền tảng đã nhận ra qua định danh: `strategy` khác None) — không ảnh hưởng lệnh tay hay chiến lược khác trên cùng account."""
    closed = cancelled = failed = 0
    for position in snapshot.positions:
        if position.strategy is None:
            continue
        if close_and_report(position.position_id, position.volume, gateway=gateway):
            closed += 1
        else:
            failed += 1
    for order in snapshot.orders:
        if order.strategy is None:
            continue
        if cancel_and_report(order.order_id, gateway=gateway):
            cancelled += 1
        else:
            failed += 1
    _report_close_all(closed, cancelled, failed)


# --------------------------------------------------------------------------------------------------
# Báo cáo: nhật ký, log, tin Discord. Hàm hành động ở trên chỉ GỌI các hàm này, không tự ghi lời nào.
# Ghi sổ phiếu và sổ sống KHÔNG nằm ở đây: chúng bắt buộc đi liền với hành động nên ở lại trong hàm hành động.
# Khi làm bước thông báo, cả khối này là phần dời đi.
# --------------------------------------------------------------------------------------------------

def _report_send_blocked(request, reason: str, **fields) -> None:
    log_event(
        _LOGGER, "INFO", "SEND_BLOCKED", "LOW", component="orders",
        client_order_id=request.client_order_id, symbol=request.symbol_name, side=request.trade_side, reason=reason, **fields,
    )


def _report_order_sent(request, prepared) -> None:
    journal.order_sent(request, prepared.sent, tag=prepared.tag)


def _report_order_accepted(request, reply, accepted_fields: dict) -> None:
    journal.order_answered(
        request.client_order_id, accepted=True, order_id=reply.order_id, response_ms=reply.response_ms, server_ms=reply.server_ms,
    )
    log_event(
        _LOGGER, "INFO", "ORDER_ACCEPTED", "NONE", component="orders",
        client_order_id=request.client_order_id, order_id=reply.order_id, symbol=request.symbol_name,
        side=request.trade_side, volume=request.volume, **accepted_fields,
    )
    # Discord: KHÔNG báo từng leg ở đây — _report_group_result gửi 1 tin chung cho cả nhóm sau khi đặt
    # xong (N tin giống nhau cho mỗi tín hiệu chỉ là nhiễu). Lệnh bị TỪ CHỐI vẫn báo riêng (_report_order_rejected).


def _report_order_rejected(request, reply, display: str) -> None:
    journal.order_answered(request.client_order_id, accepted=False, order_id=None, response_ms=reply.response_ms,
                           error_code=reply.error_code, error_description=reply.error_description)
    log_event(
        _LOGGER, "WARNING", "ORDER_REJECTED", "MEDIUM", component="orders",
        client_order_id=request.client_order_id, symbol=request.symbol_name, side=request.trade_side,
        error_code=reply.error_code, error_description=reply.error_description,
    )
    discord.notify(
        "ORDER_REJECTED",
        f"🔴 **{discord.escape_markdown(display)} {discord.side_label(request.trade_side)}** — Rejected\n"
        f"Reason: {discord.escape_markdown(reply.error_code)} ({discord.escape_markdown(reply.error_description)})\n"
        f"`{discord.escape_markdown(request.client_order_id)}`",
    )


def _group_title_and_code(signal, display: str):
    title = f"{discord.escape_markdown(display)} {discord.side_label(signal.trade_side)} {signal.timeframe}"
    code = f"`{discord.escape_markdown(signal.group_id)}`"
    return title, code


def _report_group_result(signal, plan, symbol_info, display: str, placed: int, total: int, failed_leg) -> None:
    title, code = _group_title_and_code(signal, display)
    market = signal.order_type == "MARKET"
    log_event(
        _LOGGER, "INFO" if placed == total else "WARNING", "ORDERS_PLACED", "NONE" if placed == total else "MEDIUM",
        component="orders", client_order_id=signal.group_id, symbol=signal.broker_symbol, side=signal.trade_side,
        timeframe=signal.timeframe, legs_placed=placed, legs_planned=total, failed_leg=failed_leg,
    )
    if placed == total:
        journal.signal_decided(signal.group_id, "placed")
    else:
        journal.signal_decided(signal.group_id, "partial" if placed else "rejected", f"leg_{failed_leg}_not_accepted")
    size = discord.size_label(symbol_info.lots(plan.legs[0].volume))
    if placed == total:
        if market:
            # MARKET khớp ngay nên chưa có giá SL/TP tuyệt đối: báo KHOẢNG CÁCH (giá khớp từng leg có ở tin "Filled" ngay sau).
            take_profits = " / ".join(str(leg.tp_distance_price) for leg in plan.legs)
            discord.notify(
                "ORDER_ACCEPTED",
                f"🟡 **{title}** — {total} market order(s) accepted\n"
                f"SL distance: {plan.sl_distance_price} | TP distance: {take_profits} | {total} × {size}\n"
                f"{code}",
            )
        else:
            take_profits = " / ".join(str(leg.take_profit) for leg in plan.legs)
            discord.notify(
                "ORDER_ACCEPTED",
                f"🟡 **{title}** — {total} pending order(s) placed\n"
                f"Trigger price: {plan.entry_price} | SL: {plan.stop_loss}\n"
                f"TP: {take_profits} | {total} × {size}\n"
                f"{code}",
            )
    elif placed > 0:
        kind = "market orders accepted" if market else "pending orders placed"
        discord.notify(
            "GROUP_PARTIAL",
            f"⚠️ **{title}** — Only {placed} of {total} {kind}\n"
            f"Leg {failed_leg} was not accepted (see the rejection message / log); the {placed} placed leg(s) stay active\n"
            f"{code}",
        )


def _report_cleanup_failed(action: str, target_id: int, reply, what: str) -> None:
    log_event(
        _LOGGER, "ERROR", "CLEANUP_FAILED", "HIGH", component="orders",
        target_id=target_id, action=action, error_code=reply.error_code, error_description=reply.error_description,
    )
    discord.notify(
        "CLEANUP_FAILED",
        f"🔴 **Cleanup failed** — {what}\n"
        f"{discord.escape_markdown(reply.error_code)}: {discord.escape_markdown(reply.error_description)}",
    )


def _report_already_closed(position_id: int, reply) -> None:
    log_event(
        _LOGGER, "INFO", "POSITION_ALREADY_CLOSED", "LOW", component="orders",
        position_id=position_id, error_code=reply.error_code,
    )


def _report_superseded(item, by_signal: str) -> None:
    journal.superseded(item.kind, item.id, by_signal=by_signal)


def _report_order_dropped(item) -> None:
    journal.order_dropped(item.id, "CANCELLED")


def _report_close_all(closed: int, cancelled: int, failed: int) -> None:
    log_event(
        _LOGGER, "WARNING", "CLOSE_ALL_EXECUTED", "HIGH", component="orders",
        closed_count=closed, cancelled_count=cancelled, failed_count=failed,
    )
    discord.notify(
        "CLOSE_ALL_EXECUTED",
        f"🛑 **CLOSE-ALL EXECUTED**\n"
        f"Closed {closed} position(s), cancelled {cancelled} pending order(s), {failed} failed",
    )
