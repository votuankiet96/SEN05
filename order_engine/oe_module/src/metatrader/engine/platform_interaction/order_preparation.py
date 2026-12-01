"""Đặt, huỷ, đóng LỆNH trên MetaTrader 5.

Việc duy nhất: soạn lệnh chờ (STOP) hoặc lệnh thị trường (MARKET) thành yêu cầu hợp lệ, mô tả đúng nội dung sẽ gửi (`SentOrder`, để nhật ký ghi TRƯỚC khi gửi), gửi và phân loại kết quả của ĐÚNG lệnh đó,
huỷ lệnh chờ, đóng vị thế; trả về kết quả thuần (OrderReply / CancelReply / CloseReply). Ở đây chỉ nói kết quả nào thuộc về lệnh nào và nghĩa của mã broker trả về.
Không làm: quyết định đặt lệnh nào, bao nhiêu lot, giá nào, có vào lệnh hay không (position_management.py, position_sizing.py, order_booking.py), ghi sổ; chạy lời gọi có hạn chót và báo lỗi tầng nối (cổng
connector.py làm qua `ask`); dịch dữ liệu pmt5api (event_transformation.py).

Khác bản cTrader: MT5 không có clientOrderId để server chống trùng, nên "đã gửi chưa" chỉ dựa vào sổ phiếu ghi TRƯỚC khi gửi (order_booking); khi kết quả KHÔNG RÕ (hết giờ chờ, mất kết nối, broker không phán quyết)
TUYỆT ĐỐI không gửi lại — tìm lệnh trong danh sách đang sống rồi mới quyết định (`_confirm_unknown`), không thấy thì ném `OrderOutcomeUnknown` (là ConnectionError nên main.run dựng lại cả chuỗi kết nối
và event_listener.resolve_pending chốt phiếu theo lịch sử). Lệnh MARKET khớp ngay và khớp theo giá thị trường lúc gửi (đã đo) nên SL/TP gửi đi là GIÁ TUYỆT ĐỐI do nơi gọi dựng từ giá thị trường lúc đó (MT5 không nhận SL/TP
tương đối; không có giá thì từ chối với NO_QUOTE, không gửi lệnh không SL). Không gọi order_check trước mỗi lệnh: broker tự trả mã từ chối rõ ràng, thêm 1 vòng chờ server cho mỗi leg chỉ làm chậm cả nhóm.
"""

import logging
import math
import time
from typing import Callable, Optional

from engine.platform_interaction.data_types import BUY, CancelReply, CloseReply, OrderReply, SentOrder
from engine.platform_interaction.event_transformation import (
    MAX_COMMENT_LENGTH, RETCODE_INVALID_FILL, RETCODE_POSITION_CLOSED, RETCODE_PRICE_CHANGED, RETCODE_PRICE_OFF, RETCODE_REQUOTE, RETCODE_TRADE_DISABLED, RequestRejected, SdkWedged, error_of,
    exception_names, is_pmt5api_error, leg_comment, make_magic, retcode_name, sent_order, server_code_of,
)
from engine.record.log import log_event

_LOGGER = logging.getLogger(__name__)

_CLOSE_COMMENT = "OE close"
_FILL_POLICIES = ("fok", "ioc", "any")  # thử lần lượt khi broker trả 10030 (kiểu khớp không hợp lệ): mtapi không cho biết kiểu nào symbol chấp nhận
_RETRY_WITH_FRESH_PRICE = (RETCODE_REQUOTE, RETCODE_PRICE_OFF, RETCODE_PRICE_CHANGED)
_MAX_PRICE_ATTEMPTS = 3  # đóng vị thế: thử lại với giá mới tối đa bấy nhiêu lần khi bị requote


class OrderOutcomeUnknown(ConnectionError):
    """Gửi lệnh mà không biết lệnh đã tới server hay chưa, và tìm trong danh sách đang sống cũng không thấy. Phiếu vẫn ở SENDING — KHÔNG gửi lại; lần khởi động sau resolve_pending đối chiếu với lịch sử lệnh.
    Là ConnectionError nên main.run dựng lại toàn bộ chuỗi kết nối như mọi lỗi kết nối."""


class PreparedOrder:
    """Lệnh đã soạn xong, chưa gửi. Nội dung dây giữ kín bên trong; bên ngoài chỉ thấy `sent` (mô tả), `client_order_id` và `tag`."""

    def __init__(self, *, kind: str, symbol: str, trade_side: int, volume: float, price: float, stop_loss: float, take_profit: float, magic: int, comment: str,
                 expiration_wall, client_order_id: str, market: bool, sent: SentOrder):
        self._kind = kind  # "buy_stop" | "sell_stop" (lệnh chờ); "" với lệnh thị trường
        self.symbol = symbol
        self.trade_side = trade_side
        self.volume = volume
        self.price = price  # giá kích hoạt (lệnh chờ); 0.0 với lệnh thị trường
        self.stop_loss = stop_loss  # 0.0 = không đặt
        self.take_profit = take_profit
        self.magic = magic
        self.comment = comment
        self._expiration_wall = expiration_wall
        self.sent = sent
        self.client_order_id = client_order_id
        self.market = market

    @property
    def tag(self) -> str:
        """Dấu sàn trả lại nguyên văn để nối phiếu dở dang với lệnh còn sống sau khi nối lại (OrderData.tag / PositionData.tag): MT5 trả lại comment."""
        return self.comment


def _check_comment(comment: str) -> None:
    if len(comment) > MAX_COMMENT_LENGTH:
        raise ValueError(f"comment dài {len(comment)} ký tự, tối đa {MAX_COMMENT_LENGTH}: {comment!r}")


class Orders:
    """Các thao tác lệnh trên MỘT tài khoản MT5, gửi qua đường truyền `link`. `deviation_points` = độ trượt giá chấp nhận khi khớp lệnh thị trường và khi đóng vị thế."""

    def __init__(self, link, *, deviation_points: int = 10, monotonic=time.monotonic):
        self._link = link
        self._deviation = int(deviation_points)
        self._monotonic = monotonic

    # --- soạn ---------------------------------------------------------------------------------

    def prepare_stop_order(self, *, symbol: str, trade_side: int, volume: float, stop_price: float, stop_loss: Optional[float], take_profit: Optional[float],
                           expiration_epoch: float, strategy: str, timeframe: str, leg: int, comment: str, client_order_id: str) -> PreparedOrder:
        """Soạn lệnh CHỜ (STOP) với SL/TP tuyệt đối, hết hạn lúc `expiration_epoch` (giây, UTC; tự đổi sang giờ server của broker). Giá phải được LÀM TRÒN theo tick size trước khi tới đây (server TỪ CHỐI giá không
        phải bội tick chứ không tự làm tròn). Lệnh chờ luôn dùng kiểu khớp mặc định của broker (đã đo: FOK/IOC cho lệnh chờ bị broker từ chối 10030). Định danh (chiến lược, khung, chân) được mã hoá thành `magic`;
        `comment` của tín hiệu (dài, chữ tự do) KHÔNG đi lên sàn — MT5 chỉ nhận <= 29 ký tự nên comment gửi đi là `leg_comment` (nhãn chân + băm mã lệnh khách), cũng là dấu `tag` để nối phiếu."""
        magic, comment = make_magic(strategy, timeframe, leg), leg_comment(strategy, timeframe, leg, client_order_id)
        _check_comment(comment)
        return PreparedOrder(
            kind="buy_stop" if trade_side == BUY else "sell_stop", symbol=symbol, trade_side=trade_side, volume=float(volume), price=float(stop_price), stop_loss=float(stop_loss or 0.0),
            take_profit=float(take_profit or 0.0), magic=int(magic), comment=comment, expiration_wall=self._link.clock.to_wall(expiration_epoch), client_order_id=client_order_id, market=False,
            sent=sent_order(order_type="STOP", volume=float(volume), stop_price=float(stop_price), stop_loss=stop_loss, take_profit=take_profit, expiration_timestamp=expiration_epoch),
        )

    def prepare_market_order(self, *, symbol: str, trade_side: int, volume: float, stop_loss: Optional[float], take_profit: Optional[float], stop_loss_distance: float,
                             take_profit_distance: float, strategy: str, timeframe: str, leg: int, comment: str, client_order_id: str) -> PreparedOrder:
        """Soạn lệnh THỊ TRƯỜNG: khớp ngay theo giá thị trường lúc gửi, không có hạn trên server. MT5 chỉ nhận SL/TP là GIÁ TUYỆT ĐỐI nên nơi gọi dựng chúng từ giá thị trường lúc soạn (ask với lệnh mua, bid với lệnh bán) cộng/trừ
        khoảng cách đã tính; khoảng cách được giữ lại trong `SentOrder` để nhật ký đối chiếu. Giá khớp thật có thể lệch giá tham chiếu trong phạm vi `deviation_points`. Không có giá thị trường để dựng (`stop_loss` None) thì
        lệnh vẫn soạn được nhưng `submit` từ chối nó (NO_QUOTE): KHÔNG BAO GIỜ gửi lệnh thị trường không SL. Định danh và comment như prepare_stop_order."""
        magic, comment = make_magic(strategy, timeframe, leg), leg_comment(strategy, timeframe, leg, client_order_id)
        _check_comment(comment)
        return PreparedOrder(
            kind="", symbol=symbol, trade_side=trade_side, volume=float(volume), price=0.0, stop_loss=float(stop_loss or 0.0), take_profit=float(take_profit or 0.0), magic=int(magic), comment=comment,
            expiration_wall=None, client_order_id=client_order_id, market=True,
            sent=sent_order(order_type="MARKET", volume=float(volume), stop_loss=stop_loss, take_profit=take_profit, stop_loss_distance=stop_loss_distance, take_profit_distance=take_profit_distance),
        )

    # --- gửi ----------------------------------------------------------------------------------

    def submit(self, prepared: PreparedOrder, *, is_booked: Callable[[int], bool] = lambda order_id: False) -> OrderReply:
        """Gửi lệnh đã soạn. Broker nhận -> accepted (order_id = ticket; với lệnh thị trường chính là ticket của vị thế vừa mở). Broker từ chối rõ ràng (mã trả về) hoặc pmt5api chặn trước khi gửi -> không accepted, kèm mã.
        Kết quả KHÔNG RÕ -> tìm lệnh vừa gửi trong danh sách đang sống (`is_booked(ticket)` cho biết ticket nào sổ phiếu đã gắn với lệnh khác, để không nhận nhầm); không thấy -> OrderOutcomeUnknown, KHÔNG gửi lại."""
        started = self._monotonic()

        def reply(order_id: int) -> OrderReply:
            return OrderReply(accepted=True, order_id=order_id, error_code=None, error_description=None, response_ms=(self._monotonic() - started) * 1000, server_ms=None)

        def rejected(code: str, description: str) -> OrderReply:
            return OrderReply(accepted=False, order_id=None, error_code=code, error_description=description, response_ms=(self._monotonic() - started) * 1000, server_ms=None)

        if prepared.market and not prepared.stop_loss:  # MT5 hiểu SL 0.0 là "không đặt": không có giá để dựng SL thì không gửi
            return rejected("NO_QUOTE", "no market price to build the stop levels of a market order from — not sent")
        policies = _FILL_POLICIES if prepared.market else (None,)
        for position, policy in enumerate(policies):
            try:
                order = self._link.ask("place_order", lambda client, policy=policy: self._place(client, prepared, policy))
            except RequestRejected as exc:  # pmt5api chặn TRƯỚC khi gửi (mã lạ, khối lượng/giá sai, chưa có giá): chưa có gì tới server
                return rejected("REQUEST_REFUSED_BY_SDK", exc.error_description)
            except SdkWedged:
                raise
            except ConnectionError as exc:  # mất phiên giữa chừng: không biết lệnh đã tới server chưa
                return self._confirm_unknown(prepared, is_booked, reply, f"link error: {exc}")
            except Exception as exc:  # noqa: BLE001
                if not is_pmt5api_error(exc):
                    raise
                if "InvestorModeError" in exception_names(exc):
                    return rejected(retcode_name(RETCODE_TRADE_DISABLED), str(exc))
                code = server_code_of(exc)
                if code == RETCODE_INVALID_FILL and position + 1 < len(policies):
                    continue  # kiểu khớp không hợp lệ cho symbol này: thử kiểu kế tiếp (broker đã từ chối rõ ràng nên chưa có lệnh nào)
                if code is not None:
                    return rejected(retcode_name(code), str(exc))  # broker trả lời rõ ràng (10019 NO_MONEY, 10015, 10030, 10024...)
                # RequestTimeout, hoặc ServerError KHÔNG kèm mã của broker ("the server did not confirm the order; check orders() before sending again"): không có phán quyết nào của broker ->
                # kết quả KHÔNG RÕ, tuyệt đối không coi là bị từ chối (lệnh có thể đã được nhận; coi là từ chối thì lệnh sống thành lệnh mồ côi).
                return self._confirm_unknown(prepared, is_booked, reply, f"{type(exc).__name__}: {exc}")
            ticket = int(order.ticket)
            if not prepared.market:
                self._link.triggers[ticket] = prepared.price
            return reply(ticket)
        return rejected(retcode_name(RETCODE_INVALID_FILL), "no fill policy accepted by the broker")

    def _place(self, client, prepared: PreparedOrder, policy: Optional[str]):
        if prepared.market:
            send = client.buy if prepared.trade_side == BUY else client.sell
            return send(prepared.symbol, prepared.volume, sl=prepared.stop_loss, tp=prepared.take_profit, deviation=self._deviation, comment=prepared.comment, magic=prepared.magic, fill_policy=policy)
        return client.place_order(
            prepared.symbol, prepared._kind, prepared.volume, prepared.price, sl=prepared.stop_loss, tp=prepared.take_profit, expiration=prepared._expiration_wall,
            fill_policy=policy, magic=prepared.magic, comment=prepared.comment,
        )

    def _confirm_unknown(self, prepared: PreparedOrder, is_booked, reply, why: str) -> OrderReply:
        """Không biết lệnh đã tới server chưa -> KHÔNG gửi lại. Tìm trong lệnh chờ (hoặc vị thế, với lệnh thị trường) đang sống một cái khớp (cùng mã, magic, chiều, khối lượng, giá) mà sổ phiếu CHƯA gắn với
        phiếu nào: thấy thì chính là lệnh vừa gửi."""
        candidates = self._link.positions() if prepared.market else self._link.orders()
        for order in candidates:
            is_buy = order.order_type in ("Buy", "BuyStop")
            if (
                str(order.symbol) == prepared.symbol and int(order.magic) == prepared.magic and is_buy == (prepared.trade_side == BUY)
                and math.isclose(float(order.lots), prepared.volume, rel_tol=0, abs_tol=1e-9)
                and (prepared.market or math.isclose(float(order.open_price), prepared.price, rel_tol=1e-7, abs_tol=1e-9))
                and not is_booked(int(order.ticket))
            ):
                log_event(_LOGGER, "WARNING", "ORDER_OUTCOME_RECOVERED", "MEDIUM", component="orders", client_order_id=prepared.client_order_id, order_id=int(order.ticket), reason=why)
                return reply(int(order.ticket))
        log_event(_LOGGER, "ERROR", "ORDER_OUTCOME_UNKNOWN", "HIGH", component="orders", client_order_id=prepared.client_order_id, symbol=prepared.symbol, reason=why)
        raise OrderOutcomeUnknown(f"{prepared.client_order_id}: {why}; not found among live orders — not resent")

    # --- huỷ, đóng ------------------------------------------------------------------------------

    def cancel_order(self, order_id: int) -> CancelReply:
        """Huỷ một lệnh chờ. ok=True nếu lệnh chờ không còn nữa (đã huỷ, hoặc đã khớp/hết hạn/huỷ từ trước). Không được xác nhận thì KHÔNG đoán theo mã lỗi (mã của "lệnh không tồn tại" chưa kiểm chứng trên server thật)
        mà hỏi danh sách lệnh chờ đang sống — nguồn sự thật. Lệnh do chính OE huỷ được ghi vào `link.own_cancels` để hộp thư thông báo không sinh tin "bị huỷ" cho nó."""
        def run(client):
            if not any(int(o.ticket) == order_id and o.order_type not in ("Buy", "Sell") for o in client.orders()):
                return False
            client.cancel(order_id)
            return True
        try:
            cancelled = self._link.ask("cancel_order", run)
        except (SdkWedged, ConnectionError):
            raise
        except Exception as exc:  # noqa: BLE001
            if not isinstance(exc, RequestRejected) and not is_pmt5api_error(exc):
                raise
            if self._gone(order_id):
                return CancelReply(ok=True, error_code=None, error_description=None)
            code, description = error_of(exc)
            return CancelReply(ok=False, error_code=code, error_description=description)
        if cancelled:
            self._link.own_cancels.add(order_id)
        return CancelReply(ok=True, error_code=None, error_description=None)

    def _gone(self, order_id: int) -> bool:
        return all(int(o.ticket) != order_id for o in self._link.orders())

    def close_position(self, position_id: int, volume: float) -> CloseReply:
        """Đóng một vị thế bằng lệnh thị trường ngược chiều (hedging: chỉ rõ vị thế bằng ticket), giá do mtapi lấy MỚI lúc gửi. Gặp 10030 (kiểu khớp không hợp lệ) thì thử kiểu khớp kế tiếp; gặp requote thì thử lại với
        giá mới tối đa _MAX_PRICE_ATTEMPTS lần. ok=True nếu vị thế không còn mở; already_closed=True nếu nó đã không còn mở từ trước khi ta gửi (vừa chạm SL/TP hoặc bị đóng tay)."""
        error = None
        for policy in _FILL_POLICIES:
            for _ in range(_MAX_PRICE_ATTEMPTS):
                try:
                    state = self._link.ask("close_position", lambda client, policy=policy: self._close(client, position_id, volume, policy))
                except (SdkWedged, ConnectionError):
                    raise
                except Exception as exc:  # noqa: BLE001
                    if not isinstance(exc, RequestRejected) and not is_pmt5api_error(exc):
                        raise
                    error = exc
                    if server_code_of(exc) in _RETRY_WITH_FRESH_PRICE:
                        continue
                    break
                if state == "gone":
                    return CloseReply(ok=True, already_closed=True, error_code=retcode_name(RETCODE_POSITION_CLOSED), error_description="Position doesn't exist")
                return CloseReply(ok=True, already_closed=False, error_code=None, error_description=None)
            if server_code_of(error) != RETCODE_INVALID_FILL:
                break
        if all(int(p.ticket) != position_id for p in self._link.positions()):  # không được báo thành công: hỏi danh sách vị thế đang sống (có thể SL/TP vừa chạm)
            return CloseReply(ok=True, already_closed=True, error_code=None, error_description=None)
        code, description = error_of(error) if error is not None else ("UNKNOWN", "không đóng được vị thế")
        return CloseReply(ok=False, already_closed=False, error_code=code, error_description=description)

    def _close(self, client, position_id: int, volume: float, policy: str) -> str:
        position = next((o for o in client.positions() if int(o.ticket) == position_id), None)
        if position is None:
            return "gone"
        partial = volume < float(position.lots) - 1e-9
        client.close(position_id, volume if partial else None, deviation=self._deviation, comment=_CLOSE_COMMENT, fill_policy=policy)
        return "closed"
