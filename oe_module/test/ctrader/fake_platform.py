"""Dây giả cho các test của nhóm engine/platform_interaction/: cùng giao diện với `Connection` (send / wait_for / receive / get_latest_spot; ask / ask_order kế thừa từ `Conversation` nên chạy đúng code thật) và trả message protobuf THẬT, nên phần dịch yêu
cầu/phản hồi của từng file trong nhóm chạy bằng code production. Dùng chung cho test_platform_*.py."""

import os
import oe_paths
import sys

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

from engine.platform_interaction.connector import AuthError, Conversation, Gateway, IncomingMessage  # noqa: E402

CTID = 4242
STRATEGIES = ("combo", "ma_cross", "macd_break", "ichimoku")  # tên chiến lược các test dùng (nhãn lệnh "<chiến lược>_<khung>_L<chân>")
SYMBOL_NAMES = {1132: "#US30", 41: "XAUUSD", 11: "#HongKong50", 12: "#USNDAQ100", 14: "#Japan225"}  # symbolId -> tên mã mà các test dùng (production điền bảng này ở Market.symbol_specs)


class FakeLink(Conversation):
    """`reply(message)` dựng phản hồi cho từng request gửi đi — một tin, hoặc một DANH SÁCH tin (lần chờ thứ n của request đó nhận tin thứ n; tin cuối được dùng lại cho các lần chờ sau). `inbox` là hàng tin
    không kèm yêu cầu (receive). `spots` là giá raw đã nhận. `waits` ghi lại mỗi lần chờ (các lớp chờ + predicate) để test gọi thử predicate; `kept` là các tin mà nơi gọi đã dặn `keep` (để lại cho
    event_listener); `on_spot_wait` chạy khi code chờ tin giá."""

    def __init__(self, reply=None, inbox=(), spots=None):
        self.sent = []
        self.waits = []
        self.kept = []
        self.calls = []
        self.inbox = list(inbox)
        self.spots = dict(spots or {})
        self.on_spot_wait = None
        self.auth_failures = 0
        self._reply_for = reply
        self._pending = None

    # --- yêu cầu / phản hồi
    def send(self, message, client_msg_id=None):
        self.sent.append(message)
        msg_id = f"msg-{len(self.sent)}"
        reply = self._reply_for(message) if self._reply_for else None
        self._pending = (list(reply) if isinstance(reply, (list, tuple)) else [reply], msg_id)
        return msg_id

    def wait_for(self, *classes, predicate=None, timeout_seconds=15.0, keep=None):
        self.waits.append((classes, predicate))
        if self.on_spot_wait is not None and messages.ProtoOASpotEvent in classes:
            self.on_spot_wait()
            return None
        replies, msg_id = self._pending
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        assert isinstance(reply, classes), f"{type(reply).__name__} không thuộc {classes}"
        arrived = IncomingMessage(0, reply, b"", msg_id)
        assert predicate is None or predicate(arrived), "predicate từ chối chính phản hồi của yêu cầu này"
        if keep is not None and keep(arrived):
            self.kept.append(reply)
        return reply

    def last_predicate(self):
        return self.waits[-1][1]

    # --- tin không kèm yêu cầu, giá
    def receive(self):
        return self.inbox.pop(0) if self.inbox else None

    def get_latest_spot(self, symbol_id):
        return self.spots.get(symbol_id)

    # --- vòng đời
    def connect(self):
        self.calls.append("connect")

    def refresh_access_token_if_expiring(self):
        self.calls.append("refresh_if_expiring")

    def refresh_access_token(self):
        self.calls.append("refresh")

    def authenticate(self, ctid):
        self.calls.append(f"authenticate:{ctid}")
        if self.auth_failures:
            self.auth_failures -= 1
            raise AuthError("rejected")

    def maybe_send_heartbeat(self):
        self.calls.append("heartbeat")

    def check_alive(self):
        self.calls.append("check_alive")

    def close(self):
        self.calls.append("close")


def incoming(message, client_msg_id=None):
    return IncomingMessage(0, message, b"", client_msg_id)


class FakeBroker(FakeLink):
    """Sàn giả đầy đủ cho test của các file logic: trả message protobuf THẬT — số dư + loại tài khoản, danh sách mã và quy cách mã, vị thế/lệnh chờ (`reconcile`), nhận lệnh (ORDER_ACCEPTED),
    từ chối một số chân (`reject_legs`: OrderErrorEvent), đứt kết nối (`drop_on_leg`: ConnectionError) hoặc quá hạn chờ (`timeout_leg`: TimeoutError) ở một chân, huỷ lệnh chờ,
    đóng vị thế (hoặc báo lỗi `close_error`). Các thuộc tính đổi được giữa chừng test (vd `broker.reject_legs = {2}`)."""

    def __init__(self, *, balance=100_000.0, deposit_asset=1, account_type=None, reject_legs=(), drop_on_leg=None, timeout_leg=None, close_error=None, close_outcome="FILLED",
                 reconcile=None, symbols=((1132, "#US30", 18),), specs=None, inbox=()):
        super().__init__(reply=self._build_reply, inbox=inbox)
        self.balance = balance
        self.deposit_asset = deposit_asset
        self.account_type = account_type
        self.reject_legs = set(reject_legs)
        self.drop_on_leg = drop_on_leg
        self.timeout_leg = timeout_leg
        self.close_error = close_error
        self.close_outcome = close_outcome  # "FILLED" | "CANCELLED" | "REJECTED": cách sàn giả kết thúc lệnh đóng đã nhận
        self.reconcile = reconcile
        self.symbols = tuple(symbols)
        self.specs = dict(specs or {})  # symbolId -> SymbolSpec: quy cách mà sàn giả trả cho ProtoOASymbolByIdReq (không có thì dùng quy cách mặc định bên dưới)
        self.unrealized = {}  # positionId -> lãi/lỗ đang treo (cent) mà sàn giả báo
        self._next_order_id = 1000

    def sent_of(self, cls):
        return [m for m in self.sent if isinstance(m, cls)]

    def _build_reply(self, message):
        if isinstance(message, messages.ProtoOATraderReq):
            res = messages.ProtoOATraderRes()
            res.trader.balance = int(round(self.balance * 100))
            res.trader.moneyDigits = 2
            res.trader.depositAssetId = self.deposit_asset
            if self.account_type is not None:
                res.trader.accountType = self.account_type
            return res
        if isinstance(message, messages.ProtoOASymbolsListReq):
            res = messages.ProtoOASymbolsListRes()
            for symbol_id, name, quote_asset_id in self.symbols:
                light = res.symbol.add()
                light.symbolId, light.symbolName, light.quoteAssetId = symbol_id, name, quote_asset_id
            return res
        if isinstance(message, messages.ProtoOASymbolByIdReq):
            res = messages.ProtoOASymbolByIdRes()
            for symbol_id in message.symbolId:
                full = res.symbol.add()
                spec = self.specs.get(symbol_id)
                if spec is not None:
                    full.symbolId, full.digits, full.pipPosition, full.lotSize = symbol_id, spec.digits, spec.pip_position, spec.lot_size
                    full.minVolume, full.maxVolume, full.stepVolume = spec.min_volume, spec.max_volume, spec.step_volume
                    full.tradingMode = getattr(model_messages.ProtoOATradingMode, spec.trading_mode)
                    full.scheduleTimeZone = spec.schedule_time_zone
                    for start, end in spec.schedule:
                        interval = full.schedule.add()
                        interval.startSecond, interval.endSecond = start, end
                    continue
                full.symbolId, full.digits, full.pipPosition, full.lotSize = symbol_id, 2, 1, 100
                full.minVolume, full.maxVolume, full.stepVolume = 1, 100_000, 1
                full.tradingMode = model_messages.ProtoOATradingMode.ENABLED
                full.scheduleTimeZone = "Europe/Berlin"
                interval = full.schedule.add()
                interval.startSecond, interval.endSecond = 0, 7 * 86400
            return res
        if isinstance(message, messages.ProtoOAGetPositionUnrealizedPnLReq):
            res = messages.ProtoOAGetPositionUnrealizedPnLRes()
            res.moneyDigits = 2
            for position_id, net_cents in self.unrealized.items():
                item = res.positionUnrealizedPnL.add()
                item.positionId, item.netUnrealizedPnL = position_id, net_cents
            return res
        if isinstance(message, messages.ProtoOAReconcileReq):
            return self.reconcile if self.reconcile is not None else messages.ProtoOAReconcileRes()
        if isinstance(message, messages.ProtoOANewOrderReq):
            leg = int(message.clientOrderId.rsplit(":L", 1)[1])
            if leg == self.drop_on_leg:
                raise ConnectionError("mất kết nối giữa chừng")
            if leg == self.timeout_leg:
                raise TimeoutError("Expected response not received within 15.0s")
            if leg in self.reject_legs:
                error = messages.ProtoOAOrderErrorEvent()
                error.errorCode, error.description = "MARKET_CLOSED", "rejected by the fake broker"
                return error
            self._next_order_id += 1
            event = messages.ProtoOAExecutionEvent()
            event.executionType = model_messages.ProtoOAExecutionType.ORDER_ACCEPTED
            event.order.orderId, event.order.clientOrderId = self._next_order_id, message.clientOrderId
            return event
        if isinstance(message, messages.ProtoOACancelOrderReq):
            event = messages.ProtoOAExecutionEvent()
            event.executionType = model_messages.ProtoOAExecutionType.ORDER_CANCELLED
            event.order.orderId = message.orderId
            return event
        if isinstance(message, messages.ProtoOAClosePositionReq):
            if self.close_error is not None:
                error = messages.ProtoOAOrderErrorEvent()
                error.errorCode, error.description, error.positionId = self.close_error, "fake close error", message.positionId
                return error
            accepted = messages.ProtoOAExecutionEvent()
            accepted.executionType = model_messages.ProtoOAExecutionType.ORDER_ACCEPTED
            accepted.position.positionId = message.positionId
            outcome = messages.ProtoOAExecutionEvent()
            if self.close_outcome == "FILLED":  # như sàn thật: lệnh đóng khớp, deal mang chi tiết đóng vị thế
                outcome.executionType = model_messages.ProtoOAExecutionType.ORDER_FILLED
                outcome.position.positionId = message.positionId
                outcome.deal.closePositionDetail.SetInParent()
            else:  # bên thanh khoản từ chối lệnh đóng sau khi sàn đã nhận (đo 2026-11-30 22:20:44Z): lệnh đóng MARKET bị huỷ, deal REJECTED, vị thế còn mở
                outcome.executionType = getattr(model_messages.ProtoOAExecutionType, "ORDER_" + self.close_outcome)
                outcome.order.positionId, outcome.order.closingOrder = message.positionId, True
                outcome.order.orderType = model_messages.ProtoOAOrderType.MARKET
                outcome.deal.dealStatus = model_messages.ProtoOADealStatus.REJECTED
            return [accepted, outcome]
        raise AssertionError(f"request không mong đợi: {type(message).__name__}")


def broker_reply(**options):
    """Hàm `reply` cho FakeLink: cùng sàn giả của FakeBroker, dùng khi test tự dựng FakeLink."""
    return FakeBroker(**options)._build_reply


def make_gateway(link, ctid=CTID, strategies=STRATEGIES, names=None):
    """Gateway thật trên dây giả, bảng tên mã đã điền sẵn (production điền ở Market.symbol_specs lúc đăng nhập)."""
    gateway = Gateway(link, ctid, strategies)
    gateway.market._index.fill(dict(SYMBOL_NAMES, **(names or {})))
    return gateway


def symbol_index(names=None):
    """Bảng tên mã (SymbolIndex) đã điền, cho test gọi thẳng các bộ dịch."""
    from engine.platform_interaction.data_types import SymbolIndex
    index = SymbolIndex()
    index.fill(dict(SYMBOL_NAMES, **(names or {})))
    return index


def symbol_spec(**overrides):
    """Quy cách mã mặc định của test: "#US30" (DE: US30), id 1132, 1 pip = 0.1, 1 lot = 100 đơn vị, khối lượng 1..100000 bước 1, mở cửa cả tuần."""
    from engine.platform_interaction.data_types import SymbolSpec
    values = dict(symbol_id=1132, name="#US30", digits=2, pip_position=1, lot_size=100, min_volume=1, max_volume=100_000, step_volume=1, quote_asset_id=1,
                  trading_mode="ENABLED", schedule_time_zone="Europe/Berlin", schedule=[(0, 7 * 86400)], holidays=[])
    values.update(overrides)
    return SymbolSpec(**values)


def converter_for(spec):
    """SymbolConverter đã nạp đúng một mã."""
    from engine.platform_interaction.transaction_spec import SymbolConverter
    converter = SymbolConverter()
    converter.load({spec.name: spec})
    return converter


def account_snapshot(positions=(), orders=()):
    """Ảnh chụp tài khoản qua đúng bộ dịch production: positions = [(id, symbolId, side, volume, label)], orders = [(id, clientOrderId, symbolId, side, volume, label)]."""
    import OpenApiMessages_pb2 as messages
    from engine.platform_interaction.event_transformation import snapshot_from_wire
    res = messages.ProtoOAReconcileRes()
    for position_id, symbol_id, side, volume, label in positions:
        position = res.position.add()
        position.positionId = position_id
        position.tradeData.symbolId, position.tradeData.tradeSide, position.tradeData.volume, position.tradeData.label = symbol_id, side, volume, label
    for order_id, client_order_id, symbol_id, side, volume, label in orders:
        order = res.order.add()
        order.orderId, order.clientOrderId = order_id, client_order_id
        order.tradeData.symbolId, order.tradeData.tradeSide, order.tradeData.volume, order.tradeData.label = symbol_id, side, volume, label
    return snapshot_from_wire(res, symbol_index(), STRATEGIES)


def book_items(book, symbol):
    """Mọi mục của một mã (tên, hoặc symbolId của test) trong sổ vị thế sống (mọi chân, mọi khung, mọi chiến lược) — chỉ để test soi sổ; code chạy thật không cần (nó tra theo kênh bằng PositionBook.for_instrument)."""
    name = SYMBOL_NAMES.get(symbol, symbol)
    return [item for item in book._items.values() if item.symbol == name]


def wire_event(event, names=None, strategies=STRATEGIES):
    """ProtoOAExecutionEvent -> ExecutionEvent qua đúng bộ dịch production (bảng tên mã mặc định của test)."""
    from engine.platform_interaction.event_transformation import event_from_wire
    return event_from_wire(event, symbol_index(names), strategies)


def wire_snapshot(res, names=None, strategies=STRATEGIES):
    from engine.platform_interaction.event_transformation import snapshot_from_wire
    return snapshot_from_wire(res, symbol_index(names), strategies)


def wire_incoming(message, names=None, strategies=STRATEGIES):
    from engine.platform_interaction.event_transformation import event_from_incoming
    return event_from_incoming(message, symbol_index(names), strategies)


def wire_deal(deal, names=None):
    from engine.platform_interaction.event_transformation import deal_from_wire
    return deal_from_wire(deal, symbol_index(names))
