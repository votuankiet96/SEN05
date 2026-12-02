"""Chặng 8 · Sàn báo về và chặng 9 · Kết thúc (vòng lặp): đưa sự thật của sàn vào trí nhớ. Chạy LIÊN TỤC suốt phiên (khác order_booking.py, chỉ chạy 1 lần mỗi lệnh).

Việc duy nhất: sàn báo gì thì cập nhật sổ phiếu, sổ vị thế sống, nhật ký và Discord đúng như thế — tin đang tới (khớp, đóng, huỷ, hết hạn, từ chối muộn, mã đổi quy cách) và, ở mỗi lần
khởi động và mỗi lần nối lại, những gì đã xảy ra lúc OE không nghe (resolve_pending: chốt phiếu dở dang, ghi nhận vị thế đã đóng — bằng lịch sử của sàn).
Không làm: tự quyết định gì, đặt lệnh mới, đóng lệnh.

Nền tảng báo mọi thay đổi vòng đời order/position bằng thông báo thực thi (ExecutionEvent) — kể
cả khi việc đó xảy ra rất lâu sau, không liên quan gì tới lần gửi gần nhất (vd 1 STOP order khớp
sau 3 tiếng); nền tảng không đẩy tin thì tự suy ra rồi trả cùng khuôn. File này đọc (qua platform_interaction, đã là dữ liệu thuần), phân loại theo `event.kind`, rồi cập nhật sổ phiếu (bền vững)
và sổ của position_management.py (sống).

Mỗi tín hiệu là 1 NHÓM leg (xem position_management.py): mỗi leg khớp/đóng/bị bỏ là 1 event riêng, nhưng người đọc
Discord chỉ cần 1 tin cho cả nhóm khi các leg bị bỏ CÙNG LÚC (hết hạn/huỷ) và 1 tin tổng kết khi leg CUỐI
đóng — nên tin "bị bỏ"/"tổng kết" chỉ gửi khi trạng thái nhóm trong state cho thấy đó là leg cuối.
"""

import logging
import time
from typing import Optional

from engine.platform_interaction.data_types import BUY, SELL, ExecutionEvent
from engine.record.log import log_event
from engine.redis_connector import RedisConnectorError
from engine.state_redis import STATUS_ACCEPTED, STATUS_CANCELLED, STATUS_CLOSED, STATUS_EXPIRED, STATUS_FILLED, STATUS_SENDING
from engine.record import discord, journal

_LOGGER = logging.getLogger(__name__)
# Lỗi mất kết nối (sàn hoặc sổ lệnh Redis): phải nổi lên để main.run nối lại rồi phục hồi LẠI từ đầu — không được coi là "lịch sử không đủ" rồi chốt phiếu thiếu số.
_CONNECTION_ERRORS = (ConnectionError, OSError, TimeoutError, RedisConnectorError)
_MAX_MESSAGES_PER_POLL = 500
_MAX_POLL_SECONDS = 0.5
_VOLUME_EPSILON = 1e-9  # khối lượng còn lại nhỏ hơn mức này coi như 0 (nền tảng khối lượng thực số)


def poll_once(
    *,
    gateway,
    converter,
    book,
    state,
    config,
) -> None:
    """`config` cho tên các chiến lược account chạy (config.strategies) và tên hiển thị của mã.

    Gọi 1 lần mỗi vòng lặp chính của main.py — xử lý HẾT message đang có sẵn (có trần), rồi trả
    về. gateway.events.next() chỉ chặn tối đa 1 giây khi buffer không còn message trọn vẹn nào, và bỏ qua tin giá bên trong
    nên không làm tin khớp/đóng bị xử lý trễ. Trần số lượng/thời gian để heartbeat và Redis vẫn được phục vụ đều mỗi vòng.
    """
    deadline = time.monotonic() + _MAX_POLL_SECONDS
    for _ in range(_MAX_MESSAGES_PER_POLL):
        event = gateway.events.next()
        if event is None:
            return
        _dispatch(event, gateway=gateway, converter=converter, book=book, state=state, config=config)
        if time.monotonic() >= deadline:
            return


def _dispatch(event, *, gateway, converter, book, state, config) -> None:
    """Phân loại theo `event.kind` (thuộc tính của lớp dữ liệu): "execution" | "order_error" | "request_error" | "symbols_changed"."""
    if event.kind == "execution":
        log_event(
            _LOGGER, "INFO", "EXECUTION_EVENT_RECEIVED", "NONE", component="listener",
            execution_type=event.execution_type,
        )
        if not _belongs_to_us(event):
            return
        _handle_execution_event(event, gateway=gateway, converter=converter, book=book, state=state, config=config)
    elif event.kind == "order_error":
        log_event(
            _LOGGER, "ERROR", "CLEANUP_FAILED", "HIGH", component="listener",
            target_id=event.order_id, action="unsolicited_order_error",
            error_code=event.error_code, error_description=event.error_description,
        )
        discord.notify(
            "CLEANUP_FAILED",
            f"🔴 **Unsolicited error** — orderId {event.order_id}\n"
            f"{discord.escape_markdown(event.error_code)}: {discord.escape_markdown(event.error_description)}",
        )
    elif event.kind == "symbols_changed":
        # Event chỉ báo "symbol đã đổi", không kèm nội dung — phải tự hỏi lại spec, nếu không
        # digits/volume step trong cache sẽ cũ dần và lệnh bắt đầu bị từ chối. Mã không thuộc OE thì không cần hỏi.
        for symbol in event.symbols:
            if converter.find(symbol) is not None:
                converter.refresh(gateway.market.symbol_spec(symbol))
    elif event.kind == "request_error":
        log_event(
            _LOGGER, "ERROR", "CLEANUP_FAILED", "HIGH", component="listener",
            target_id="unknown", action="unsolicited_error",
            error_code=event.error_code, error_description=event.error_description,
        )
        discord.notify(
            "CLEANUP_FAILED",
            f"🔴 **Unsolicited error**\n"
            f"{discord.escape_markdown(event.error_code)}: {discord.escape_markdown(event.error_description)}",
        )


def _identity(event: ExecutionEvent):
    """(chiến lược, khung, chân) của lệnh/vị thế OE trong tin này — do nền tảng đọc sẵn từ nhãn/magic. Xét vị thế trước rồi tới lệnh (lệnh có thể mang nhãn rỗng); không có -> (None, None, None)."""
    for holder in (event.position, event.order):
        if holder is not None and holder.strategy is not None:
            return holder.strategy, holder.timeframe, holder.leg
    return None, None, None


def _display(name, strategy: Optional[str], config) -> str:
    """Tên symbol hiển thị Discord: account chạy NHIỀU chiến lược thì ghi rõ chiến lược ("macd_break HK50"); 1 chiến lược giữ nguyên "HK50"."""
    return f"{strategy} {name}" if len(config.strategies) > 1 else str(name)


def _symbol_text(config, symbol: Optional[str]) -> str:
    """Tên hiển thị của mã trong tin Discord (mã không có tên — tin không mang tradeData — hiện "unknown")."""
    return config.display_name(symbol) if symbol else "unknown"


def _client_order_id(state, order) -> str:
    """Mã lệnh khách của lệnh trong tin: nền tảng có trả lại thì lấy luôn; không (MT5) thì tra sổ phiếu theo mã lệnh của sàn."""
    if order.client_order_id:
        return order.client_order_id
    record = state.get_by_order_id(order.order_id)
    return record.client_order_id if record is not None else f"order {order.order_id}"


def _belongs_to_us(event: ExecutionEvent) -> bool:
    """Chỉ xử lý event của lệnh do CHÍNH OE đặt (nền tảng đã nhận ra định danh: `strategy` khác None trên vị thế hoặc lệnh).

    Account có thể có lệnh tay của người dùng hoặc lệnh của chiến lược khác — nếu không lọc, chúng
    sẽ được nhét vào sổ vị thế sống (PositionBook) và làm sai mọi quyết định vào lệnh sau đó. Bot gốc lọc
    đúng như vậy ở mọi handler: `if (position.Label != Label || position.SymbolName != SymbolName)
    return;` (Combo.cs, OnPendingOrderFilled/OnPositionClosed).
    """
    return _identity(event)[0] is not None


def _leg_tag(timeframe: Optional[str], leg: Optional[int] = None) -> str:
    """"H1 L2" / "H1" / "" — phần định danh nhóm/leg đưa vào dòng đầu tin Discord; rỗng với lệnh kiểu cũ
    (label chưa có timeframe/leg) để tin nhắn của chúng giữ nguyên như trước."""
    return " ".join(part for part in (timeframe, f"L{leg}" if leg else None) if part)


def _title(display_symbol: str, *parts: str) -> str:
    return " ".join(part for part in (display_symbol, *parts) if part)


def _handle_execution_event(event: ExecutionEvent, *, gateway, converter, book, state, config) -> None:
    # PHẢI kiểm tra đóng vị thế TRƯỚC loại thực thi: sàn báo ORDER_FILLED cho CẢ
    # 2 trường hợp — mở lệnh mới VÀ đóng lệnh do SL/TP tự kích hoạt (order.order_type=
    # STOP_LOSS_TAKE_PROFIT lúc đó, order.stop_price = giá SL/TP, không phải giá vào lệnh mới) — xác
    # nhận qua staff Spotware: "ProtoOAOrder.ProtoOAOrderType should contain the information you
    # need" (community.ctrader.com/forum/connect-api-support/40134) + dữ liệu cộng đồng cho thấy
    # closingOrder=true/orderType=STOP_LOSS_TAKE_PROFIT trên chính event FILLED đó
    # (forum/connect-api-support/38747). Loại thực thi không phân biệt được 2 trường hợp — CHỈ
    # chi tiết đóng vị thế của deal (deal.close) phân biệt được.
    # Bug thật đã xảy ra (2026-09-25, BTCUSD+GOLD dính SL): kiểm loại thực thi trước làm nhánh dưới
    # không bao giờ chạy tới, OE tưởng nhầm "mở vị thế mới" trong khi thực ra vừa đóng.
    if event.deal is not None and event.deal.close is not None:
        _handle_position_closed(event, gateway=gateway, converter=converter, book=book, state=state, config=config)
        return

    execution_type = event.execution_type

    if execution_type == "ORDER_FILLED":
        _handle_filled(event, converter=converter, book=book, state=state, config=config)
        return

    if execution_type in ("ORDER_CANCELLED", "ORDER_EXPIRED"):
        _handle_dropped(event, book=book, state=state, config=config)
        return

    if execution_type == "ORDER_REJECTED":
        _handle_rejected(event, book=book, state=state, config=config)
        return

    # ORDER_PARTIAL_FILL, ORDER_REPLACED, SWAP...: chưa cần xử lý sâu ở bản mẫu combo/STOP v1.


def _handle_rejected(event: ExecutionEvent, *, book, state, config) -> None:
    """ORDER_REJECTED tới đây = server từ chối 1 lệnh mà trước đó ĐÃ NHẬN (ORDER_ACCEPTED): vd lệnh chờ tới lúc kích hoạt thì hết margin,
    hoặc lệnh MARKET được nhận rồi mới bị từ chối lúc khớp. Từ chối NGAY lúc gửi do order_booking._send_and_confirm lấy mất (gateway.submit) nên không
    tới đây. Bản trước bỏ qua tin này: record kẹt ACCEPTED và leg "bóng ma" nằm mãi trong sổ — chặn tín hiệu cùng hướng của khung đó và
    chiếm 1 chỗ trong trần max_concurrent_trades. Chỉ xử lý record còn ACCEPTED: lệnh đã khớp/đã đóng/không phải của OE thì không đụng vào."""
    order = event.order
    record = state.get_by_order_id(order.order_id)
    if record is None or record.status != STATUS_ACCEPTED:
        return
    state.mark_rejected(record.client_order_id)
    journal.order_rejected_late(order.order_id, event.error_code)
    book.on_pending_order_dropped(order.order_id)
    log_event(
        _LOGGER, "WARNING", "ORDER_REJECTED_LATE", "MEDIUM", component="listener",
        client_order_id=record.client_order_id, order_id=order.order_id, error_code=event.error_code,
    )
    strategy, timeframe, _ = _identity(event)
    display_symbol = discord.escape_markdown(_display(_symbol_text(config, order.symbol), strategy, config))
    title = _title(
        display_symbol,
        discord.side_label(order.trade_side) if order.trade_side is not None else "",
        _leg_tag(timeframe, record.leg),
    )
    discord.notify(
        "ORDER_REJECTED",
        f"🔴 **{title}** — Rejected after it was accepted\n"
        f"Reason: {discord.escape_markdown(event.error_code or 'unknown')}\n"
        f"`{discord.escape_markdown(record.client_order_id)}`",
    )


def _handle_filled(event: ExecutionEvent, *, converter, book, state, config) -> None:
    order = event.order
    position = event.position
    symbol_info = converter.find(position.symbol)
    if symbol_info is None:
        # Symbol không nằm trong danh sách OE load — không đủ dữ liệu (quy cách) để tính
        # gì cả. Bỏ qua thay vì raise: tiến trình chạy 24/7 không được sập vì 1 event lạ.
        return
    direction = 1 if position.trade_side == BUY else -1

    state.mark_filled(order.order_id, position.position_id)
    book.on_pending_order_dropped(order.order_id)
    if event.deal is not None and event.deal.net_profit:
        # Nền tảng tính phí ở deal VÀO (MT5: hoa hồng cả hai chiều): lãi/lỗ ròng của vị thế gồm cả phần đó. Deal vào của cTrader là 0 (phí đã nằm ở deal đóng) nên không cộng gì.
        state.accumulate_net_profit(position.position_id, event.deal.net_profit)
    # Chiến lược + khung + chân do nền tảng đọc sẵn từ nhãn/magic. Lấy của VỊ THẾ trước, như _belongs_to_us và seed_from_reconcile: định danh của lệnh có thể rỗng
    # -> vị thế vào sổ với timeframe=None, chặn nhầm mọi khung cùng chiều trên mã đó.
    strategy, timeframe, leg = _identity(event)
    book.on_position_opened(
        position.position_id, symbol_info.name, position.trade_side, position.volume,
        timeframe=timeframe, leg=leg, strategy=strategy,
    )

    # Giá kích hoạt chỉ biết khi nền tảng biết (lệnh chờ từng thấy còn sống); không biết thì coi giá khớp là giá kích hoạt (trượt giá 0) — không bịa một giá khác.
    trigger_price = order.stop_price if order.stop_price is not None else position.price
    fill_price = position.price
    slippage = direction * (fill_price - trigger_price)  # khoảng GIÁ (dương = khớp xấu hơn giá kích hoạt)

    journal.order_filled(event, fill_price=fill_price, trigger_price=trigger_price, slippage=slippage)

    client_order_id = _client_order_id(state, order)
    log_event(
        _LOGGER, "INFO", "ORDER_FILLED", "NONE", component="listener",
        client_order_id=client_order_id, order_id=order.order_id, position_id=position.position_id,
        fill_price=fill_price, trigger_price=trigger_price, slippage=slippage,
    )
    title = _title(
        discord.escape_markdown(_display(config.display_name(symbol_info.name), strategy, config)), discord.side_label(position.trade_side),
        _leg_tag(timeframe, leg),
    )
    discord.notify(
        "ORDER_FILLED",
        f"🟢 **{title}** — Filled\n"
        f"Fill price: {fill_price}\n"
        f"`{discord.escape_markdown(client_order_id)}`",
    )


def _handle_dropped(event: ExecutionEvent, *, book, state, config) -> None:
    order = event.order
    order_id = order.order_id
    if order.closing_order:
        # Lệnh BẢO VỆ SL/TP do SERVER tạo cho 1 vị thế (nền tảng đánh dấu `closing_order`), KHÔNG phải lệnh chờ do OE đặt. Bằng chứng thật (OE10 acc1, 2026-10-01 04:01,
        # ProtoOAOrderDetailsReq): lệnh vào 249080442 là orderType=STOP, closingOrder=false; ngay sau nó server tạo lệnh 249080443 với orderType=STOP_LOSS_TAKE_PROFIT, closingOrder=true,
        # positionId=<vị thế vừa khớp>, MANG LẠI cùng clientOrderId + label của lệnh vào. Khi vị thế bị đóng tay/đảo chiều, server huỷ lệnh bảo vệ đó -> 1 ORDER_CANCELLED tới listener;
        # bản trước coi đó là "lệnh chờ bị bỏ" và báo Discord "Pending order dropped" thừa. Khi vị thế đóng do chạm SL/TP thì lệnh bảo vệ KHỚP (không phải huỷ) và đi đường deal.close, không qua đây.
        # Không phải lệnh chờ của OE: state/sổ không có gì để cập nhật (state không giữ orderId của lệnh bảo vệ,
        # sổ chỉ giữ lệnh chờ + vị thế), và không đáng báo Discord — chỉ ghi vết để đối chiếu.
        log_event(
            _LOGGER, "INFO", "PROTECTIVE_ORDER_REMOVED", "NONE", component="listener",
            client_order_id=order.client_order_id, order_id=order_id,
            position_id=order.position_id,
            execution_type=event.execution_type,
        )
        return
    refused_by_broker = False
    if event.execution_type == "ORDER_CANCELLED":
        state.mark_cancelled(order_id)
        # Lệnh MARKET khớp ngay: bị huỷ SAU khi được nhận = bên thanh khoản từ chối nó (đo 2026-11-30 22:20:45Z ở IC: lệnh MARKET bị huỷ, deal REJECTED), KHÔNG phải lệnh chờ bị đảo chiều hay huỷ tay —
        # nhãn cũ che mất một lệnh vào thất bại (log vẫn ghi ORDERS_PLACED đủ chân vì lúc đặt sàn đã nhận).
        refused_by_broker = order.order_type == "MARKET"
        status, reason = STATUS_CANCELLED, "market_order_cancelled_by_broker" if refused_by_broker else "reversed_or_manually_cancelled"
    else:
        state.mark_expired(order_id)
        status, reason = STATUS_EXPIRED, "expired_good_till_date"
    journal.order_dropped(order_id, status, server_time=order.server_time)
    book.on_pending_order_dropped(order_id)
    client_order_id = _client_order_id(state, order)
    log_event(
        _LOGGER, "WARNING" if refused_by_broker else "INFO", "ORDER_DROPPED", "MEDIUM" if refused_by_broker else "NONE", component="listener",
        client_order_id=client_order_id, order_id=order_id, reason=reason, error_code=event.error_code or None,
    )
    strategy, timeframe, _ = _identity(event)
    display_symbol = discord.escape_markdown(_display(_symbol_text(config, order.symbol), strategy, config))

    record = state.get_by_order_id(order_id)
    group_id = record.group_id if record is not None else None
    if group_id is None:
        # Không có nhóm để gộp tin (sổ không tìm thấy lệnh này): 1 tin cho 1 lệnh.
        discord.notify(
            "ORDER_DROPPED",
            f"⚪ **{display_symbol}** — Pending order dropped\n"
            f"Reason: {discord.escape_markdown(discord.translate_reason(reason))}\n"
            f"`{discord.escape_markdown(client_order_id)}`",
        )
        return

    # Các leg của 1 nhóm hết hạn/bị huỷ CÙNG LÚC (cùng giá vào, cùng expiration) -> N event liên tiếp. Chỉ
    # gửi 1 tin chung khi leg còn-chờ CUỐI CÙNG của nhóm bị bỏ; leg khác còn chờ -> chưa gửi, event sau sẽ gửi.
    counts = state.group_status_counts(group_id)
    if counts.get(STATUS_SENDING, 0) + counts.get(STATUS_ACCEPTED, 0) > 0:
        return
    dropped = counts.get(STATUS_CANCELLED, 0) + counts.get(STATUS_EXPIRED, 0)
    title = _title(display_symbol, _leg_tag(timeframe))
    discord.notify(
        "ORDER_DROPPED",
        f"⚪ **{title}** — {dropped} pending order(s) dropped\n"
        f"Reason: {discord.escape_markdown(discord.translate_reason(reason))}\n"
        f"`{discord.escape_markdown(group_id)}`",
    )


def _close_distance(position_side: int, deal) -> float:
    """Khoảng GIÁ có dấu của một deal đóng: chiều vị thế × (giá đóng − giá vào của vị thế); dương = lãi. Dùng chung cho tin đóng đang tới và vị thế đóng lúc OE không nghe."""
    return (1 if position_side == BUY else -1) * ((deal.execution_price or 0.0) - deal.close.entry_price)


def _balance_text(gateway, balance_after: Optional[float]) -> str:
    """Số dư sau lần đóng cho dòng báo cáo: nền tảng báo sẵn trên deal thì lấy luôn (cTrader); không thì hỏi tài khoản (MT5). Chỉ để hiển thị nên lỗi nào cũng thành "n/a" (state/sổ đã cập nhật xong
    trước đó — lỗi nối thật sẽ nổi lên ở lần gọi kế tiếp)."""
    if balance_after is None:
        try:
            balance_after = gateway.account.balance()
        except Exception:  # noqa: BLE001
            return "n/a"
    return f"${balance_after:.2f}"


def _handle_position_closed(event: ExecutionEvent, *, gateway, converter, book, state, config) -> None:
    position = event.position
    deal = event.deal
    detail = deal.close
    symbol_info = converter.find(position.symbol)
    if symbol_info is None:
        return

    distance = _close_distance(position.trade_side, deal)
    remaining_volume = position.volume or 0  # khối lượng CÒN LẠI sau deal này, không phải khối lượng vừa đóng

    net_profit = deal.net_profit  # lãi/lỗ ròng của deal: tổng các số CÓ DẤU broker trả về (công thức và bằng chứng: data_types)
    # Một vị thế có thể đóng qua nhiều deal (mỗi deal một tin, mang khối lượng CÒN LẠI): chỉ coi là đóng HẾT khi khối lượng còn lại = 0 hoặc vị thế
    # đã CLOSED (hai điều kiện độc lập để không sót deal cuối); chốt ở deal giữa sẽ xoá vị thế khỏi sổ sống quá sớm.
    is_final_close = (
        remaining_volume <= _VOLUME_EPSILON
        or position.status == "POSITION_STATUS_CLOSED"
    )
    if is_final_close:
        # Chốt sổ phiếu + sổ sống TRƯỚC (việc đặt lệnh dựa vào), cộng lãi/lỗ (chỉ cho báo cáo) sau: lỗi ở bước sau không để lại vị thế "ma" trong sổ.
        state.mark_closed(position.position_id)
        book.on_position_closed(position.position_id)
    state.accumulate_net_profit(position.position_id, net_profit)
    journal.position_closed(event, distance=distance, is_final_close=is_final_close)

    log_event(
        _LOGGER, "INFO", "POSITION_CLOSED", "NONE", component="listener",
        position_id=position.position_id, symbol=symbol_info.name, side=position.trade_side,
        reason=deal.reason or "sl_tp_or_manual_close", entry_price=detail.entry_price, close_price=deal.execution_price,
        distance=distance, remaining_volume=remaining_volume, is_final_close=is_final_close,
        gross_profit=detail.gross_profit, commission=detail.commission,
        swap=detail.swap, fee=detail.fee,
        deal_net_profit=net_profit, balance_after=detail.balance_after,
    )
    if not is_final_close:
        return  # partial close: đã log đủ trace + cộng dồn net_profit, KHÔNG báo Discord riêng đợt này

    total_net_profit = state.get_net_profit(position.position_id)
    strategy, timeframe, leg = _identity(event)
    balance_text = _balance_text(gateway, detail.balance_after)
    title = _title(discord.escape_markdown(_display(config.display_name(symbol_info.name), strategy, config)), _leg_tag(timeframe, leg))
    discord.notify(
        "POSITION_CLOSED",
        f"🏁 **{title}** — Position closed{discord.reason_suffix(deal.reason)}\n"
        f"Close price: {deal.execution_price} | Net P&L: ${total_net_profit:.2f} | Balance: {balance_text}",
    )

    # Tổng kết NHÓM khi leg CUỐI đóng (không còn leg nào đang chờ/mở). Nhóm 1 leg thì tin trên đã là tổng
    # kết rồi — không gửi trùng.
    record = state.get_by_position_id(position.position_id)
    if record is None or not record.group_id:
        return
    counts = state.group_status_counts(record.group_id)
    live = sum(counts.get(status, 0) for status in (STATUS_SENDING, STATUS_ACCEPTED, STATUS_FILLED))
    if live > 0 or sum(counts.values()) <= 1:
        return
    group_title = _title(discord.escape_markdown(_display(config.display_name(symbol_info.name), strategy, config)), _leg_tag(timeframe))
    discord.notify(
        "GROUP_CLOSED",
        f"🏁 **{group_title}** — Trade closed ({counts.get(STATUS_CLOSED, 0)} leg(s))\n"
        f"Net P&L: ${state.group_net_profit(record.group_id):.2f} | Balance: {balance_text}\n"
        f"`{discord.escape_markdown(record.group_id)}`",
    )


# --------------------------------------------------------------------------------------------------
# Khôi phục lúc bật lại: cùng một việc (sự thật của sàn -> phiếu), nhưng lấy từ lịch sử, chạy một lần lúc khởi động
# --------------------------------------------------------------------------------------------------

def resolve_pending(snapshot, *, state, gateway) -> None:
    """Chốt sổ những gì OE không nghe được lúc tắt / mất kết nối (chạy ở mỗi lần khởi động và mỗi lần nối lại): record còn dở dang
    (SENDING/ACCEPTED), THỬ LẠI record đã UNRESOLVED nhưng có orderId, và vị thế đã đóng trong lúc đó. Chỉ là SỔ SÁCH — sổ vị thế sống (book)
    đã được seed thẳng từ chính reconcile này, không phụ thuộc bước này.

    1. Lệnh còn sống trên server: phiếu đã có orderId thì nối theo orderId (còn là lệnh chờ -> sống); phiếu chưa có orderId thì nối theo (symbol, tag) — phiếu lưu đúng `tag` đã gửi (cTrader: mã lệnh khách;
       MT5: comment) và sàn trả lại nguyên văn — -> ACCEPTED (lệnh chờ) hoặc ACCEPTED + FILLED (nền tảng gắn được dấu lên vị thế: lệnh thị trường đã thành vị thế lúc OE không nghe).
    2. Có orderId nhưng không còn là lệnh chờ: tra lịch sử lệnh (`account.order_history`; cTrader: ProtoOAOrderDetailsReq — "Request for getting Order
       and its related Deals", deal mang `positionId`) -> biết CHÍNH XÁC lệnh đã khớp
       vào vị thế nào / bị huỷ / hết hạn / bị từ chối. Trước đây nhánh này đoán không được vì
       vị thế cTrader không mang clientOrderId -> chốt UNRESOLVED (case thật: OE11 UK100 28/9, lệnh
       MARKET khớp ngay nhưng tin khớp kẹt trong hàng đợi rồi mất kết nối).
    3. Không có orderId (chết ngay sau khi gửi) hoặc tra không ra: UNRESOLVED như cũ, không đoán. Record
       đã UNRESOLVED từ trước mà vẫn không ra thì chỉ log, không báo động lặp lại mỗi lần khởi động.
    4. Record FILLED mà vị thế không còn trong reconcile: vị thế đã đóng lúc OE không nghe -> _record_offline_close (lãi/lỗ, CLOSED,
       nhật ký đủ như lúc đóng bình thường, khoảng giá đóng tính từ deal), báo như mục 2. Vị thế còn mở thì không hỏi gì.

    Mọi lỗi khi tra lịch sử bị chặn TẠI ĐÂY: sổ sách không bao giờ được cản engine khởi động.
    """
    live_orders = {(order.symbol, order.tag): order.order_id for order in snapshot.orders if order.tag}
    live_order_ids = {order.order_id for order in snapshot.orders}
    live_positions = {(position.symbol, position.tag): position.position_id for position in snapshot.positions if position.tag}
    open_positions = {position.position_id for position in snapshot.positions}
    candidates = [(record, True) for record in state.pending_since_last_run()]
    candidates += [(record, False) for record in state.unresolved_with_order_id()]
    for record, newly_pending in candidates:
        live_order_id = live_orders.get((record.symbol, record.label))
        if live_order_id is None and record.order_id in live_order_ids:
            live_order_id = record.order_id  # phiếu đã biết orderId và lệnh đó vẫn là lệnh chờ trên server: còn sống (không cần khớp dấu — phiếu cũ có thể mang dấu khác `tag` hiện hành)
        if live_order_id is not None:
            state.mark_accepted(record.client_order_id, live_order_id)
            journal.order_reconciled(record.client_order_id, order_id=live_order_id, status="ACCEPTED",
                                     outcome="still pending on server")
            continue
        live_position_id = live_positions.get((record.symbol, record.label)) if record.order_id is None else None
        if live_position_id is not None:
            state.mark_accepted(record.client_order_id, live_position_id)
            state.mark_filled(live_position_id, live_position_id)
            journal.order_reconciled(record.client_order_id, order_id=live_position_id, status="FILLED",
                                     outcome="market order filled while offline, position still open")
            continue

        outcome = None
        if record.order_id is not None:
            try:
                outcome = _recover_from_order_history(record, state=state, gateway=gateway, open_positions=open_positions)
            except _CONNECTION_ERRORS:
                raise
            except Exception as exc:
                log_event(_LOGGER, "WARNING", "STARTUP_RECOVERY_FAILED", "LOW", component="runtime",
                          client_order_id=record.client_order_id, order_id=record.order_id, error=exc)
        if outcome is not None:
            _report_recovered(record, outcome, state=state)
            continue

        if not newly_pending:
            log_event(_LOGGER, "INFO", "STARTUP_STILL_UNRESOLVED", "LOW", component="runtime",
                      client_order_id=record.client_order_id, order_id=record.order_id)
            continue
        state.mark_unresolved(record.client_order_id)
        journal.order_reconciled(record.client_order_id, order_id=record.order_id, status="UNRESOLVED",
                                 outcome="could not reconcile with server")
        log_event(_LOGGER, "ERROR", "STARTUP_UNRESOLVED", "MEDIUM", component="runtime",
                  client_order_id=record.client_order_id, status=record.status)
        discord.notify(
            "STARTUP_UNRESOLVED",
            f"🔴 **Needs manual check** — could not reconcile with server\n"
            f"Previous status: {discord.escape_markdown(record.status)}\n"
            f"`{discord.escape_markdown(record.client_order_id)}`",
        )

    for record in state.filled_records():
        if record.position_id is None or record.position_id in open_positions:
            continue
        net_text = _record_offline_close(record, record.position_id, state=state, gateway=gateway)
        _report_recovered(record, f"position {record.position_id} closed while offline, {net_text}", state=state)


def _report_recovered(record, outcome: str, *, state) -> None:
    """Một record đã chốt lại được từ lịch sử: log + nhật ký (STARTUP_RECONCILED) + 1 tin Discord."""
    log_event(_LOGGER, "INFO", "STARTUP_RECOVERED", "NONE", component="runtime",
              client_order_id=record.client_order_id, previous_status=record.status, outcome=outcome)
    recovered = state.get_by_order_id(record.order_id)
    journal.order_reconciled(record.client_order_id, order_id=record.order_id,
                             status=recovered.status if recovered is not None else record.status, outcome=outcome)
    discord.notify(
        "STARTUP_RECOVERED",
        f"🟢 **Recovered after restart** — {discord.escape_markdown(outcome)}\n"
        f"Previous status: {discord.escape_markdown(record.status)}\n"
        f"`{discord.escape_markdown(record.client_order_id)}`",
    )


def _recover_from_order_history(record, *, state, gateway, open_positions: set) -> Optional[str]:
    """Mô tả kết quả đã ghi vào state, hoặc None nếu lịch sử lệnh không đủ để kết luận chắc chắn."""
    history = gateway.account.order_history(record.order_id)
    status = history.status
    position_ids = history.position_ids

    if status == "ORDER_STATUS_FILLED" or position_ids:
        if len(position_ids) != 1:
            return None  # 0 hoặc nhiều vị thế cho 1 lệnh — không đủ chắc để tự nối
        position_id = next(iter(position_ids))
        if position_id in open_positions:
            state.mark_filled(record.order_id, position_id)
            return f"order filled while offline, position {position_id} still open"
        # Khớp rồi ĐÓNG luôn trong lúc mất kết nối (reconcile là nguồn sự thật về vị thế đang mở).
        state.mark_filled(record.order_id, position_id)
        net_text = _record_offline_close(record, position_id, state=state, gateway=gateway)
        return f"order filled and position {position_id} closed while offline, {net_text}"
    if status == "ORDER_STATUS_CANCELLED":
        state.mark_cancelled(record.order_id)
        return "order cancelled while offline"
    if status == "ORDER_STATUS_EXPIRED":
        state.mark_expired(record.order_id)
        return "order expired while offline"
    if status == "ORDER_STATUS_REJECTED":
        state.mark_rejected(record.client_order_id)
        return "order rejected"
    return None


def _record_offline_close(record, position_id: int, *, state, gateway) -> str:
    """Vị thế đã đóng lúc OE không nghe (reconcile là nguồn sự thật về vị thế đang mở): cộng phần lãi/lỗ sổ chưa có (phần đóng bớt lúc OE còn nghe
    đã cộng rồi), chốt CLOSED, ghi nhật ký đủ như lúc đóng bình thường. Không lấy được số liệu -> vẫn chốt CLOSED, chỉ thiếu số. Trả mô tả lãi/lỗ cho tin báo."""
    deals, closing_history = _closing_history(gateway, position_id, record.created_at)
    net = sum(deal.close.net_profit for deal in deals if deal.close is not None) if deals else None
    if net is not None:
        state.accumulate_net_profit(position_id, net - state.get_net_profit(position_id))
    state.mark_closed(position_id)
    if deals:
        last = max((deal for deal in deals if deal.close is not None), key=lambda deal: deal.execution_timestamp)
        position_side = SELL if last.trade_side == BUY else BUY  # deal đóng luôn ngược chiều vị thế
        journal.position_closed_offline(record.client_order_id, deals, closing_history=closing_history, distance=_close_distance(position_side, last))
    return f"net ${net:.2f}" if net is not None else "net P&L unavailable"


def _closing_history(gateway, position_id: int, created_at_iso: str) -> tuple:
    """(mọi deal của vị thế, lịch sử lệnh đã đóng nó) hỏi lại từ sàn. Không có deal đóng nào / sàn trả lỗi -> (None, None);
    chỉ không tra được lệnh đóng -> (deals, None): vẫn đủ lãi/lỗ, chỉ thiếu lý do đóng (nền tảng báo lý do ngay trên deal thì không cần lịch sử).
    Mất kết nối thì nổi lên (_CONNECTION_ERRORS): chốt CLOSED lúc đó sẽ để sổ thiếu lãi/lỗ vĩnh viễn."""
    try:
        deals = gateway.account.position_deals(position_id, created_at_iso)
    except _CONNECTION_ERRORS:
        raise
    except Exception as exc:
        log_event(_LOGGER, "WARNING", "STARTUP_RECOVERY_NET_UNAVAILABLE", "LOW", component="runtime", position_id=position_id, error=exc)
        return None, None
    closes = [deal for deal in deals or () if deal.close is not None]
    if not closes:
        log_event(_LOGGER, "WARNING", "STARTUP_RECOVERY_NET_UNAVAILABLE", "LOW", component="runtime", position_id=position_id,
                  error="position history incomplete or without a closing deal")
        return None, None
    try:
        return deals, gateway.account.order_history(max(closes, key=lambda deal: deal.execution_timestamp).order_id)
    except _CONNECTION_ERRORS:
        raise
    except Exception as exc:
        log_event(_LOGGER, "WARNING", "STARTUP_RECOVERY_REASON_UNAVAILABLE", "LOW", component="runtime", position_id=position_id, error=exc)
        return deals, None
