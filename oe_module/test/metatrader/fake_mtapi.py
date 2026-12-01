"""CLIENT GIẢ kiểu `pmt5api.Client` (gói 1.1.2, lõi 3.1.2) đứng phía sau engine/platform_interaction/connector.Connection — mọi test của nhóm platform_interaction chạy code THẬT trên client giả này.

File này nói TIẾNG CỦA MTAPI để kiểm chính phần dịch của event_transformation. Hình dạng dữ liệu lấy từ các
phép đo trên tài khoản demo (research_notes/mtapi.one SDK MT4 MT5/evidence/, lõi 3.1.2):
- `orders()` trả CẢ lệnh chờ lẫn vị thế (vị thế có order_type "Buy"/"Sell"); `positions()` chỉ trả vị thế. Vị thế = chính bản ghi lệnh chờ đã khớp, ticket không đổi.
- lệnh chờ khớp: bản ghi chuyển loại BuyStop -> Buy, `open_price` thành GIÁ KHỚP (giá kích hoạt mất), `state` "Filled"; deal vào mang đúng giá khớp.
- vị thế đóng: bản ghi sang lịch sử với `state` "Started" (không đáng tin), `close_price` = giá đóng, `close_comment` = "[sl ...]"/"[tp ...]" nếu server đóng;
  deal ra có `order_ticket` MỚI (lệnh đóng), `position_ticket` = ticket vị thế, `comment` của broker ("[sl 4180.72]"), hoa hồng ở CẢ HAI deal.
- lệnh chờ không khớp vào lịch sử với state Cancelled/Expired; server tự xoá vì thiếu tiền: Cancelled + comment "deleted [no money]"; hết hạn: comment "expired [...]".
- thời gian là datetime "naive" theo GIỜ SERVER; hết hạn của lệnh chờ bị làm tròn xuống phút; fok/ioc cho lệnh chờ bị từ chối 10030.
Mọi thứ khác (khớp lệnh, SL/TP chạm, hết hạn...) do test điều khiển bằng các hàm trợ giúp bên dưới.
"""

import collections
import functools
import itertools
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Optional



# ---------------------------------------------------------------------------------------------- ngoại lệ (đúng tên + lớp cha của pmt5api.errors)

class WmtError(Exception):
    pass


class CoreNotFoundError(WmtError):
    pass


class RuntimeNotFoundError(WmtError):
    pass


class LicenseError(WmtError):
    def __init__(self, message, reason="Unknown"):
        super().__init__(message)
        self.reason = reason


class TokenServiceError(WmtError):
    pass


class ConnectError(WmtError):
    pass


class NotConnectedError(WmtError):
    pass


class ConnectionLostError(WmtError):
    pass


class ServerError(WmtError):
    def __init__(self, message, code=None, code_value=None):
        super().__init__(message)
        self.code = code
        self.code_value = code_value


class LoginRejectedError(ServerError):
    pass


class InvestorModeError(ServerError):
    pass


class ProxyError(WmtError):
    pass


class RequestTimeout(WmtError, TimeoutError):
    pass


class NoQuoteError(WmtError, TimeoutError):
    pass


class BusyError(WmtError):
    pass


class InvalidRequestError(WmtError, ValueError):
    pass


EXCEPTIONS = (WmtError, CoreNotFoundError, RuntimeNotFoundError, LicenseError, TokenServiceError, ConnectError, NotConnectedError, ConnectionLostError,
              ServerError, LoginRejectedError, InvestorModeError, ProxyError, RequestTimeout, NoQuoteError, BusyError, InvalidRequestError)

# ---------------------------------------------------------------------------------------------- mô hình dữ liệu: ĐÚNG các trường mà MtapiSdk đọc

# test_platform_sdk_contract.py kiểm bảng này với lớp thật của pmt5api; đối tượng của fake chỉ mang đúng các trường này nên mã đọc thêm trường nào là test nổ ngay.
MODEL_FIELDS = {
    "Order": ("ticket", "symbol", "order_type", "state", "lots", "open_price", "open_time", "close_price", "close_time", "stop_loss", "take_profit",
              "profit", "swap", "comment", "magic", "expiration_time", "close_comment"),
    "Deal": ("ticket", "order_ticket", "position_ticket", "symbol", "type", "direction", "time", "price", "open_price", "stop_loss", "take_profit", "lots",
             "profit", "commission", "swap", "comment", "magic"),
    "SymbolInfo": ("name", "digits", "point", "contract_size", "raw_tick_size", "trade_mode", "gtc_mode", "min_lots", "max_lots", "lots_step",
                   "min_stop_distance"),
    "Quote": ("bid", "ask", "time", "last", "volume"),
    "AccountInfo": ("login", "balance", "equity", "currency", "leverage"),
    "History": ("orders", "deals"),
}

# Hàm/thuộc tính của Client mà mã gọi (chữ ký được test_platform_sdk_contract.py so với gói thật)
CLIENT_PROPERTIES = ("connected", "can_trade", "is_investor", "trading_disabled_by_server", "is_confirmed", "server_utc_offset", "server_time",
                     "core_version", "account_method", "raw")
CLIENT_METHODS = ("on_order_update", "on_connect_progress", "connect", "disconnect", "account", "has_symbol", "subscribe", "symbol", "tick_value", "quote", "order_profit",
                  "orders", "positions", "update_profits", "history", "place_order", "buy", "sell", "cancel", "close")


def _build(kind: str, defaults: dict, fields: dict) -> SimpleNamespace:
    unknown = set(fields) - set(MODEL_FIELDS[kind])
    assert not unknown, f"{kind}: trường {sorted(unknown)} không nằm trong MODEL_FIELDS"
    return SimpleNamespace(**{name: fields.get(name, defaults.get(name)) for name in MODEL_FIELDS[kind]})


def make_order(**fields) -> SimpleNamespace:
    defaults = dict(ticket=1, symbol="X", order_type="BuyStop", state="Started", lots=0.01, open_price=0.0, open_time=None, close_price=0.0, close_time=None,
                    stop_loss=0.0, take_profit=0.0, profit=0.0, swap=0.0, comment="", magic=0, expiration_time=None, close_comment="")
    return _build("Order", defaults, fields)


def make_deal(**fields) -> SimpleNamespace:
    defaults = dict(ticket=1, order_ticket=1, position_ticket=1, symbol="X", type="DealBuy", direction="In", time=None, price=0.0, open_price=0.0, stop_loss=0.0,
                    take_profit=0.0, lots=0.01, profit=0.0, commission=0.0, swap=0.0, comment="", magic=0)
    return _build("Deal", defaults, fields)


def make_spec(**fields) -> SimpleNamespace:
    defaults = dict(name="X", digits=2, point=0.01, contract_size=1.0, raw_tick_size=0.01, trade_mode="FullAccess", gtc_mode="Cancelled", min_lots=0.01,
                    max_lots=500.0, lots_step=0.01, min_stop_distance=0)
    return _build("SymbolInfo", defaults, fields)


def make_quote(**fields) -> SimpleNamespace:
    return _build("Quote", dict(bid=0.0, ask=0.0, time=None, last=0.0, volume=0), fields)


def make_account(**fields) -> SimpleNamespace:
    return _build("AccountInfo", dict(login=1, balance=0.0, equity=0.0, currency="USD", leverage=100), fields)


def make_history(orders=(), deals=()) -> SimpleNamespace:
    return SimpleNamespace(orders=list(orders), deals=list(deals))


# ---------------------------------------------------------------------------------------------- điều khiển lời gọi: kịch bản, trễ, ghi lại

class Raise:
    """Lời gọi kế tiếp ném `exc`. `execute=True`: server VẪN xử lý yêu cầu thật rồi mới ném — mô phỏng xác nhận bị mất/quá hạn trong khi lệnh đã tới sàn."""

    def __init__(self, exc: BaseException, *, execute: bool = False):
        self.exc, self.execute = exc, execute


class Return:
    """Lời gọi kế tiếp trả `value` (không chạy hành vi thật)."""

    def __init__(self, value):
        self.value = value


def _api(method):
    """Mọi hàm công khai của Client đi qua đây: ghi lại lời gọi, đếm số lời gọi đồng thời, trễ/kịch bản theo yêu cầu của test."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        name = method.__name__
        self.calls.append((name, args, kwargs))
        with self._guard:
            self.in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self.delay.get(name):
                time.sleep(self.delay[name])
            queue = self._scripted[name]
            step = queue.popleft() if queue else None
            if isinstance(step, Return):
                return step.value
            if isinstance(step, Raise):
                if step.execute:
                    try:
                        method(self, *args, **kwargs)
                    except Exception:  # noqa: BLE001 — chỉ PHẢN HỒI bị thay bằng kịch bản
                        pass
                raise step.exc
            return method(self, *args, **kwargs)
        finally:
            with self._guard:
                self.in_flight -= 1
    return wrapper


# ---------------------------------------------------------------------------------------------- client giả

class FakeClient:
    core_version = "3.1.2.0"

    def __init__(self, *, login: int = 1234567, balance: float = 100_000.0, currency: str = "USD", hedging: bool = True,
                 utc_offset: timedelta = timedelta(hours=3)):
        self.login, self.balance, self.currency = login, balance, currency
        self.account_method = "Hedging" if hedging else "Netting"
        self.server_utc_offset = utc_offset
        self.raw = SimpleNamespace(name="fake-core")
        self.connected = False
        self.can_trade = True
        self.is_investor = False
        self.trading_disabled_by_server = False
        self.is_confirmed = True
        self.connect_error: Optional[BaseException] = None
        self.commission_per_lot = 4.0  # USD mỗi lot mỗi chiều (đo: -0,04 cho 0,01 lot)
        self.requote_next = 0
        self.symbols = {}
        self.live = {}  # ticket -> Order: lệnh chờ VÀ vị thế đang mở
        self.closed_orders = {}  # ticket -> Order (lịch sử)
        self.deals = []
        self.callbacks = []
        self.connect_callbacks = []
        self.init = None
        self.calls = []
        self.delay = {}
        self.in_flight = 0
        self.max_in_flight = 0
        self.history_calls = 0
        self._tickets = itertools.count(5001)
        self._deal_tickets = itertools.count(9001)
        self._scripted = collections.defaultdict(collections.deque)
        self._guard = threading.Lock()

    # --- điều khiển từ test ----------------------------------------------------------------------

    def factory(self, login, password, host, port=443, **options):
        """`client_factory` của MtapiSdk: ghi lại tham số dựng Client; trả chính đối tượng này (sàn vẫn giữ nguyên trạng thái qua các lần nối lại)."""
        self.init = SimpleNamespace(login=login, password=password, host=host, port=port, options=options)
        self.callbacks = []
        self.connect_callbacks = []
        return self

    def script(self, name: str, *steps) -> None:
        self._scripted[name].extend(steps)

    def calls_to(self, name: str) -> list:
        return [(args, kwargs) for called, args, kwargs in self.calls if called == name]

    @property
    def server_time(self) -> datetime:
        return self._naive_now()

    def _naive_now(self) -> datetime:
        return datetime.fromtimestamp(time.time(), timezone.utc).replace(tzinfo=None) + self.server_utc_offset

    def drop_link(self) -> None:
        self.connected = False

    def emit(self, kind: str, order) -> None:
        for callback in list(self.callbacks):
            callback(SimpleNamespace(type=kind, order=order, ticket=order.ticket))

    def add_symbol(self, name: str, *, bid: float = 51700.0, ask: float = 51701.0, conversion: float = 1.0, tick_value_ask: Optional[float] = None,
                   tick_value_bid: Optional[float] = None, **spec) -> SimpleNamespace:
        """Mặc định giống 1 chỉ số CFD: 1 lot = 1 đơn vị giá, tick 0,01. `conversion` = tiền lợi nhuận -> tiền tài khoản. tick_value_* ghi đè giá trị 1 đơn vị giá
        theo phía (mặc định cả hai = contract_size × conversion)."""
        entry = SimpleNamespace(spec=make_spec(name=name, **spec), bid=bid, ask=ask, quote_time=self._naive_now(), conversion=conversion, no_quote=False,
                                tick_values={"ask": tick_value_ask, "bid": tick_value_bid})
        self.symbols[name] = entry
        return entry

    def set_quote(self, name: str, bid: float, ask: float, *, age: float = 0.0) -> None:
        entry = self.symbols[name]
        entry.bid, entry.ask, entry.quote_time = bid, ask, self._naive_now() - timedelta(seconds=age)

    def add_pending(self, ticket: int, *, symbol: str, magic: int, side: str = "BUY", lots: float = 1.0, price: float = 51750.0, comment: str = "") -> SimpleNamespace:
        order = make_order(ticket=ticket, symbol=symbol, order_type="BuyStop" if side == "BUY" else "SellStop", lots=lots, open_price=price,
                           open_time=self._naive_now(), magic=magic, comment=comment, expiration_time=self._naive_now() + timedelta(hours=1))
        self.live[ticket] = order
        return order

    def add_position(self, ticket: int, *, symbol: str, magic: int, side: str = "BUY", lots: float = 1.0, price: float = 51750.0,
                     sl: float = 0.0, tp: float = 0.0, comment: str = "") -> SimpleNamespace:
        order = make_order(ticket=ticket, symbol=symbol, order_type="Buy" if side == "BUY" else "Sell", state="Filled", lots=lots, open_price=price,
                           close_price=price, open_time=self._naive_now(), stop_loss=sl, take_profit=tp, magic=magic, comment=comment)
        self.live[ticket] = order
        return order

    def fill(self, ticket: int, *, price: Optional[float] = None, slippage: float = 0.0) -> SimpleNamespace:
        """Lệnh chờ khớp: cùng bản ghi thành vị thế (loại Buy/Sell, giá = GIÁ KHỚP), sinh deal vào mang đúng giá khớp, đẩy sự kiện."""
        order = self.live[ticket]
        assert order.order_type in ("BuyStop", "SellStop"), order.order_type
        fill_price = (order.open_price if price is None else price) + slippage
        is_buy = order.order_type == "BuyStop"
        order.order_type, order.state, order.open_price, order.open_time = "Buy" if is_buy else "Sell", "Filled", fill_price, self._naive_now()
        order.close_price, order.expiration_time = fill_price, None  # vị thế đang mở: close_price = giá hiện tại (đo: 4156.98 khi chưa đóng)
        self._deal(order, order.ticket, "In", "DealBuy" if is_buy else "DealSell", order.lots, fill_price, 0.0, order.comment, order.magic)
        self.emit("MarketOpen", order)
        return order

    def close_by_server(self, ticket: int, price: float, *, kind: str = "sl", magic: int = 0) -> SimpleNamespace:
        """Vị thế chạm SL/TP/stop-out: deal ra mang comment của broker ("[sl <mức>]"). Deal ra do server tự đóng mang magic 0 theo mặc định (engine không được dựa vào nó)."""
        order = self.live[ticket]
        level = {"sl": order.stop_loss, "tp": order.take_profit}.get(kind, price)
        return self._close(order, order.lots, price, comment=f"[{kind} {level}]", magic=magic, event={"sl": "OnStopLoss", "tp": "OnTakeProfit"}.get(kind, "OnStopOut"))

    def manual_close(self, ticket: int, price: float, *, lots: Optional[float] = None) -> SimpleNamespace:
        """Đóng tay trên terminal: comment rỗng, magic 0."""
        order = self.live[ticket]
        return self._close(order, order.lots if lots is None else lots, price, comment="", magic=0, event="MarketClose")

    def expire(self, ticket: int) -> None:
        order = self.live.pop(ticket)
        order.state, order.close_time = "Expired", self._naive_now()
        order.comment = f"expired [{order.close_time:%Y.%m.%d %H:%M}]"
        self.closed_orders[ticket] = order
        self.emit("Expired", order)

    def server_delete(self, ticket: int, comment: str = "deleted [no money]") -> None:
        order = self.live.pop(ticket)
        order.state, order.close_time, order.comment = "Cancelled", self._naive_now(), comment
        self.closed_orders[ticket] = order
        self.emit("PendingClose", order)

    def add_balance_deal(self, amount: float = 1000.0) -> SimpleNamespace:
        deal = make_deal(ticket=next(self._deal_tickets), order_ticket=0, position_ticket=0, symbol="", type="Balance", direction="In", time=self._naive_now(),
                         price=0.0, lots=0.0, profit=amount, comment="deposit")
        self.deals.append(deal)
        self.balance += amount
        return deal

    # --- nội bộ -------------------------------------------------------------------------------

    def _deal(self, source, position_ticket, direction, deal_type, lots, price, profit, comment, magic, order_ticket=None, open_price=None) -> SimpleNamespace:
        deal = make_deal(
            ticket=next(self._deal_tickets), order_ticket=source.ticket if order_ticket is None else order_ticket, position_ticket=position_ticket,
            symbol=source.symbol, type=deal_type, direction=direction, time=self._naive_now(), price=price, open_price=source.open_price if open_price is None else open_price,
            stop_loss=source.stop_loss, take_profit=source.take_profit, lots=lots, profit=profit,
            commission=-round(self.commission_per_lot * lots, 10), comment=comment, magic=magic,
        )
        self.deals.append(deal)
        self.balance += profit + deal.commission
        return deal

    def _close(self, order, lots: float, price: float, *, comment: str, magic: int, event: str) -> SimpleNamespace:
        symbol = self.symbols[order.symbol]
        sign = 1 if order.order_type == "Buy" else -1
        profit = round(sign * (price - order.open_price) * symbol.spec.contract_size * lots * symbol.conversion, 10)
        deal = self._deal(order, order.ticket, "Out", "DealSell" if sign == 1 else "DealBuy", lots, price, profit, comment, magic, order_ticket=next(self._tickets), open_price=order.open_price)
        if lots >= order.lots - 1e-9:
            del self.live[order.ticket]
            order.close_price, order.close_time, order.close_comment, order.profit = price, self._naive_now(), comment, profit
            self.closed_orders[order.ticket] = order
        else:
            order.lots = round(order.lots - lots, 10)
        self.emit(event, order)
        return deal

    def _need_link(self) -> None:
        if not self.connected:
            raise NotConnectedError("Not connected")

    def _entry(self, name: str) -> SimpleNamespace:
        entry = self.symbols.get(name)
        if entry is None:
            raise InvalidRequestError(f"Unknown symbol {name}")
        return entry

    # --- bề mặt Client (chữ ký khớp pmt5api.Client: test_sdk_contract.py so với gói thật) -----------

    @_api
    def on_order_update(self, callback):
        self.callbacks.append(callback)
        return lambda: self.callbacks.remove(callback)

    @_api
    def on_connect_progress(self, callback):
        self.connect_callbacks.append(callback)
        return lambda: self.connect_callbacks.remove(callback)

    def emit_connect_progress(self, stage: str, error=None) -> None:
        """Như lõi báo 1 bước nối (hoặc 1 lần rớt: stage "Disconnect"/"Exception" kèm lỗi) — `ConnectEvent(stage, error)` của pmt5api."""
        for callback in list(self.connect_callbacks):
            callback(SimpleNamespace(stage=stage, error=error))

    @_api
    def connect(self):
        if self.connect_error is not None:
            raise self.connect_error
        self.connected = True
        return self

    @_api
    def disconnect(self):
        self.connected = False

    @_api
    def account(self, refresh: bool = True):
        self._need_link()
        equity = self.balance + sum(order.profit for order in self.live.values() if order.order_type in ("Buy", "Sell"))
        return make_account(login=self.login, balance=self.balance, equity=equity, currency=self.currency, leverage=100)

    @_api
    def has_symbol(self, name: str) -> bool:
        self._need_link()
        return name in self.symbols

    @_api
    def subscribe(self, *symbols: str) -> None:
        self._need_link()
        for name in symbols:
            self._entry(name)

    @_api
    def symbol(self, name: str):
        self._need_link()
        return self._entry(name).spec

    @_api
    def tick_value(self, symbol: str, side: str = "ask", timeout: Optional[float] = None) -> float:
        self._need_link()
        entry = self._entry(symbol)
        override = entry.tick_values.get(side)
        return entry.spec.contract_size * entry.conversion if override is None else override

    @_api
    def quote(self, symbol: str, timeout: Optional[float] = None):
        self._need_link()
        entry = self._entry(symbol)
        if entry.no_quote:
            raise NoQuoteError(f"No quote for {symbol}")
        return make_quote(bid=entry.bid, ask=entry.ask, time=entry.quote_time)

    @_api
    def order_profit(self, symbol: str, open_price: float, close_price: float, lots: float, buy: bool = True) -> float:
        self._need_link()
        entry = self._entry(symbol)
        return (1 if buy else -1) * (close_price - open_price) * entry.spec.contract_size * lots * entry.conversion

    @_api
    def orders(self):
        self._need_link()
        return list(self.live.values())

    @_api
    def positions(self):
        self._need_link()
        return [order for order in self.live.values() if order.order_type in ("Buy", "Sell")]

    @_api
    def update_profits(self) -> None:
        self._need_link()
        for order in self.live.values():
            if order.order_type in ("Buy", "Sell"):
                entry = self.symbols[order.symbol]
                sign, price = (1, entry.bid) if order.order_type == "Buy" else (-1, entry.ask)
                order.close_price = price
                order.profit = round(sign * (price - order.open_price) * entry.spec.contract_size * order.lots * entry.conversion, 10)

    @_api
    def history(self, start: datetime, end: datetime, timeout: Optional[float] = None):
        self._need_link()
        self.history_calls += 1

        def inside(moment):
            return moment is not None and (start is None or moment >= start) and (end is None or moment <= end)
        orders = [o for o in self.closed_orders.values() if inside(o.close_time or o.open_time)]
        deals = [d for d in self.deals if inside(d.time)]
        return make_history(orders, deals)

    @_api
    def place_order(self, symbol: str, kind: str, lots: float, price: float, *, sl: float = 0.0, tp: float = 0.0, stop_limit: float = 0.0,
                    expiration=None, deviation: int = 0, comment: Optional[str] = None, magic: int = 0, fill_policy: Optional[str] = None,
                    trade_type: Optional[str] = None, placed_type: Optional[str] = None):
        self._need_link()
        entry = self._entry(symbol)
        if kind not in ("buy_stop", "sell_stop"):
            raise InvalidRequestError(f"fake: loại lệnh {kind!r} chưa mô phỏng")
        spec, is_buy = entry.spec, kind == "buy_stop"
        if not spec.min_lots <= lots <= spec.max_lots or abs(round(lots / spec.lots_step) * spec.lots_step - lots) > 1e-9:
            raise ServerError("Invalid volume", "INVALID_VOLUME", 10014)
        if abs(price / spec.raw_tick_size - round(price / spec.raw_tick_size)) > 1e-6:
            raise ServerError("Invalid price", "INVALID_PRICE", 10015)
        if (is_buy and price <= entry.ask) or (not is_buy and price >= entry.bid):
            raise ServerError("Invalid price", "INVALID_PRICE", 10015)
        distance = spec.min_stop_distance * spec.point
        if (is_buy and price < entry.ask + distance) or (not is_buy and price > entry.bid - distance):
            raise ServerError("Invalid stops", "INVALID_STOPS", 10016)
        if fill_policy in ("fok", "ioc"):
            raise ServerError("Unsupported filling mode", "INVALID_FILL", 10030)
        expires = None
        if isinstance(expiration, datetime):
            expires = expiration.replace(second=0, microsecond=0)  # đo: làm tròn xuống phút
            if expires <= self._naive_now():
                raise ServerError("Invalid expiration", "INVALID_EXPIRATION", 10022)
        order = make_order(ticket=next(self._tickets), symbol=symbol, order_type="BuyStop" if is_buy else "SellStop", state="Started", lots=lots,
                           open_price=price, open_time=self._naive_now(), stop_loss=sl, take_profit=tp, magic=magic, comment=comment or "",
                           expiration_time=expires)
        self.live[order.ticket] = order
        self.emit("PendingOpen", order)
        return order

    def _market(self, is_buy: bool, symbol: str, lots: float, sl: float, tp: float, comment, magic: int, fill_policy):
        self._need_link()
        entry = self._entry(symbol)
        spec = entry.spec
        if not spec.min_lots <= lots <= spec.max_lots or abs(round(lots / spec.lots_step) * spec.lots_step - lots) > 1e-9:
            raise ServerError("Invalid volume", "INVALID_VOLUME", 10014)
        if self.requote_next > 0:
            self.requote_next -= 1
            raise ServerError("Requote", "REQUOTE", 10004)
        if fill_policy == "fok" and getattr(self, "reject_fok", False):
            raise ServerError("Unsupported filling mode", "INVALID_FILL", 10030)
        price = entry.ask if is_buy else entry.bid
        order = make_order(ticket=next(self._tickets), symbol=symbol, order_type="Buy" if is_buy else "Sell", state="Filled", lots=lots, open_price=price, close_price=price,
                           open_time=self._naive_now(), stop_loss=sl, take_profit=tp, magic=magic, comment=comment or "")
        self.live[order.ticket] = order
        self._deal(order, order.ticket, "In", "DealBuy" if is_buy else "DealSell", lots, price, 0.0, order.comment, magic)
        self.emit("MarketOpen", order)
        return order

    @_api
    def buy(self, symbol: str, lots: float, *, sl: float = 0.0, tp: float = 0.0, deviation: int = 0, comment: Optional[str] = None, magic: int = 0,
            fill_policy: Optional[str] = None, trade_type: Optional[str] = None, placed_type: Optional[str] = None):
        return self._market(True, symbol, lots, sl, tp, comment, magic, fill_policy)

    @_api
    def sell(self, symbol: str, lots: float, *, sl: float = 0.0, tp: float = 0.0, deviation: int = 0, comment: Optional[str] = None, magic: int = 0,
             fill_policy: Optional[str] = None, trade_type: Optional[str] = None, placed_type: Optional[str] = None):
        return self._market(False, symbol, lots, sl, tp, comment, magic, fill_policy)

    @_api
    def cancel(self, ticket: int, *, fill_policy: Optional[str] = None, comment: Optional[str] = None, placed_type: Optional[str] = None):
        self._need_link()
        order = self.live.get(ticket)
        if order is None or order.order_type in ("Buy", "Sell"):
            raise InvalidRequestError(f"No pending order {ticket}")
        del self.live[ticket]
        order.state, order.close_time = "Cancelled", self._naive_now()
        self.closed_orders[ticket] = order
        self.emit("PendingClose", order)
        return order

    @_api
    def close(self, ticket: int, lots: Optional[float] = None, *, deviation: int = 0, comment: Optional[str] = None, fill_policy: Optional[str] = None,
              close_by: Optional[int] = None, placed_type: Optional[str] = None):
        self._need_link()
        order = self.live.get(ticket)
        if order is None or order.order_type not in ("Buy", "Sell"):
            raise ServerError("Position doesn't exist", "POSITION_CLOSED", 10036)
        entry = self.symbols[order.symbol]
        if self.requote_next > 0:
            self.requote_next -= 1
            raise ServerError("Requote", "REQUOTE", 10004)
        price = entry.bid if order.order_type == "Buy" else entry.ask
        closing = order.lots if lots is None else lots
        self._close(order, closing, price, comment=comment or "", magic=order.magic, event="MarketClose")
        return order  # đo 2026-10-15: close() trả bản ghi của CHÍNH vị thế (ticket vị thế), không phải lệnh đóng mới; deal ra mới mang ticket lệnh đóng
