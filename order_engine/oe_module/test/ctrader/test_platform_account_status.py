"""engine/platform_interaction/account_status.py — câu hỏi về tài khoản cTrader."""

import os
import oe_paths
import sys
import types
from datetime import datetime

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

from fake_platform import CTID, STRATEGIES, FakeLink, incoming, symbol_index  # noqa: E402

from engine.platform_interaction import account_status as account_module  # noqa: E402
from engine.platform_interaction.account_status import Account  # noqa: E402
from engine.platform_interaction.connector import RequestRejected  # noqa: E402

_BUY = model_messages.ProtoOATradeSide.BUY
_SELL = model_messages.ProtoOATradeSide.SELL


def _account(reply=None):
    link = FakeLink(reply=reply)
    return Account(link, CTID, symbol_index(), STRATEGIES), link


@pytest.fixture
def fixed_clock(monkeypatch):
    """Đồng hồ cố định cho position_deals (mốc `toTimestamp`). Cố ý KHÔNG có `sleep`: giãn cách request lịch sử là việc của cổng (test_platform_connection.py), account_status không được tự ngủ."""
    monkeypatch.setattr(account_module, "time", types.SimpleNamespace(time=lambda: 1_790_000_000.0))


# ----------------------------------------------------------------------------------------------
# Người giao dịch: số dư, loại tài khoản
# ----------------------------------------------------------------------------------------------

def _trader_reply(balance=1_234_567, digits=3, deposit_asset=18, account_type=None):
    def reply(message):
        res = messages.ProtoOATraderRes()
        res.trader.balance = balance
        res.trader.moneyDigits = digits
        res.trader.depositAssetId = deposit_asset
        if account_type is not None:
            res.trader.accountType = account_type
        return res

    return reply


def test_trader_scales_the_balance_by_money_digits_and_reports_the_deposit_asset_and_account_type():
    account, link = _account(_trader_reply(account_type=model_messages.ProtoOAAccountType.NETTED))
    info = account.trader()
    assert (info.balance, info.deposit_asset_id, info.account_type) == (1234.567, 18, "NETTED")
    assert isinstance(link.sent[0], messages.ProtoOATraderReq) and link.sent[0].ctidTraderAccountId == CTID


def test_the_account_type_defaults_to_hedged_when_the_server_omits_it():
    # proto: `optional ProtoOAAccountType accountType = 15 [default = HEDGED]`
    assert _account(_trader_reply())[0].trader().account_type == "HEDGED"


def test_balance_is_asked_fresh_every_time():
    account, link = _account(_trader_reply(balance=10_000_00, digits=2))
    assert account.balance() == 10_000.0
    assert account.balance() == 10_000.0
    assert len(link.sent) == 2  # không cache: số dư đổi liên tục theo lệnh


def test_deposit_asset_and_account_type_are_asked_once_at_startup_and_remembered():
    account, link = _account(_trader_reply(deposit_asset=18, account_type=model_messages.ProtoOAAccountType.NETTED))
    with pytest.raises(RuntimeError, match="load"):
        account.get_deposit_asset_id()
    with pytest.raises(RuntimeError, match="load"):
        account.get_account_type()
    account.load()
    account.load()
    assert (account.get_deposit_asset_id(), account.get_account_type()) == (18, "NETTED")
    assert len(link.sent) == 1  # tiền gốc không đổi giữa phiên: không hỏi lại


def test_the_remembered_account_type_is_hedged_when_the_server_omits_it():
    account, _ = _account(_trader_reply())
    account.load()
    assert account.get_account_type() == "HEDGED"


# ----------------------------------------------------------------------------------------------
# Lãi/lỗ đang treo
# ----------------------------------------------------------------------------------------------

def _pnl_reply(message):
    res = messages.ProtoOAGetPositionUnrealizedPnLRes()
    res.moneyDigits = 2
    for position_id, gross, net in ((10, 12345, 12000), (11, -500, -550)):
        item = res.positionUnrealizedPnL.add()
        item.positionId, item.grossUnrealizedPnL, item.netUnrealizedPnL = position_id, gross, net
    return res


def test_unrealized_pnl_uses_the_servers_net_values_scaled_by_money_digits():
    account, link = _account(_pnl_reply)
    assert account.unrealized_pnl() == {10: 120.0, 11: -5.5}  # netUnrealizedPnL, không phải gross
    assert isinstance(link.sent[0], messages.ProtoOAGetPositionUnrealizedPnLReq) and link.sent[0].ctidTraderAccountId == CTID


def test_unrealized_pnl_scale_follows_the_money_digits_of_the_response():
    def reply(message):
        res = messages.ProtoOAGetPositionUnrealizedPnLRes()
        res.moneyDigits = 3
        item = res.positionUnrealizedPnL.add()
        item.positionId, item.grossUnrealizedPnL, item.netUnrealizedPnL = 10, 0, 12_345
        return res

    assert _account(reply)[0].unrealized_pnl() == {10: 12.345}


def test_unrealized_pnl_raises_with_the_servers_error_code():
    def reply(message):
        err = messages.ProtoOAErrorRes()
        err.errorCode, err.description = "SOME_ERROR", "not available"
        return err

    account, _ = _account(reply)
    with pytest.raises(RequestRejected, match="ProtoOAGetPositionUnrealizedPnLReq failed: SOME_ERROR not available") as info:
        account.unrealized_pnl()
    assert isinstance(info.value, RuntimeError)  # nơi cũ bắt RuntimeError vẫn bắt được
    assert (info.value.error_code, info.value.error_description) == ("SOME_ERROR", "not available")


def test_unrealized_pnl_ignores_an_error_that_belongs_to_another_request():
    account, link = _account(_pnl_reply)
    account.unrealized_pnl()
    accept = link.last_predicate()
    other_error = messages.ProtoOAErrorRes()
    assert accept(incoming(messages.ProtoOAGetPositionUnrealizedPnLRes(), "whatever")) is True  # phản hồi đúng kiểu: nhận
    assert accept(incoming(other_error, "msg-1")) is True  # lỗi của CHÍNH request này (cùng clientMsgId): nhận
    assert accept(incoming(other_error, "another-request")) is False  # lỗi của việc khác đang bay về: không nuốt


# ----------------------------------------------------------------------------------------------
# Vị thế + lệnh chờ đang có
# ----------------------------------------------------------------------------------------------

def _reconcile():
    res = messages.ProtoOAReconcileRes()
    for position_id, symbol_id, side, volume, label in ((11, 1132, _BUY, 108, "combo_H1_L1"), (77, 41, _SELL, 1600, "manual")):
        position = res.position.add()
        position.positionId = position_id
        position.tradeData.symbolId, position.tradeData.tradeSide, position.tradeData.volume, position.tradeData.label = symbol_id, side, volume, label
    order = res.order.add()
    order.orderId, order.clientOrderId = 12, "combo:H1:US30:X:L2"
    order.tradeData.symbolId, order.tradeData.tradeSide, order.tradeData.volume, order.tradeData.label = 1132, _SELL, 109, "combo_H1_L2"
    return res


def test_snapshot_asks_the_server_for_this_account():
    account, link = _account(lambda message: _reconcile())
    snapshot = account.snapshot()
    assert isinstance(link.sent[0], messages.ProtoOAReconcileReq) and link.sent[0].ctidTraderAccountId == CTID
    assert len(snapshot.positions) == 2 and len(snapshot.orders) == 1  # cách dịch vị thế/lệnh: test_platform_event_transformation.py
    assert [(p.symbol, p.strategy) for p in snapshot.positions] == [("#US30", "combo"), ("XAUUSD", None)]  # tên mã và định danh do bảng tên mã + tên chiến lược cổng đưa vào


def test_equity_is_the_balance_plus_the_floating_profit_of_every_position():
    def reply(message):
        if isinstance(message, messages.ProtoOATraderReq):
            return _trader_reply(balance=10_000_00, digits=2)(message)
        return _pnl_reply(message)

    account, link = _account(reply)
    assert account.equity() == pytest.approx(10_000.0 + 120.0 - 5.5)  # số dư + lãi/lỗ ròng của server (10 -> 120.00, 11 -> -5.50)
    assert [type(m).__name__ for m in link.sent] == ["ProtoOATraderReq", "ProtoOAGetPositionUnrealizedPnLReq"]


# ----------------------------------------------------------------------------------------------
# Lịch sử (giãn cách riêng của cTrader)
# ----------------------------------------------------------------------------------------------

def _order_details(order_id=363380229, status=model_messages.ProtoOAOrderStatus.ORDER_STATUS_FILLED, deal_positions=(243900001, 0),
                   order_type=model_messages.ProtoOAOrderType.STOP_LOSS_TAKE_PROFIT, stop_out=None):
    def reply(message):
        res = messages.ProtoOAOrderDetailsRes()
        res.order.orderId = order_id
        res.order.orderStatus = status
        res.order.orderType = order_type
        if stop_out is not None:
            res.order.isStopOut = stop_out
        for position_id in deal_positions:
            deal = res.deal.add()
            deal.orderId, deal.positionId = order_id, position_id
        return res

    return reply


def test_order_history_gives_the_status_name_and_only_real_position_ids(fixed_clock):
    account, link = _account(_order_details())
    history = account.order_history(363380229)
    assert history.status == "ORDER_STATUS_FILLED"
    assert history.position_ids == frozenset({243900001})  # deal không mang vị thế (positionId 0) không tính
    assert (history.order_type, history.is_stop_out, history.close_reason) == ("STOP_LOSS_TAKE_PROFIT", False, "sl_or_tp")  # isStopOut không gửi = không phải; lệnh bảo vệ của sàn = SL hoặc TP
    assert isinstance(link.sent[0], messages.ProtoOAOrderDetailsReq)
    assert (link.sent[0].ctidTraderAccountId, link.sent[0].orderId) == (CTID, 363380229)


def test_order_history_tells_a_close_forced_by_the_server_for_missing_margin(fixed_clock):
    history = _account(_order_details(order_type=model_messages.ProtoOAOrderType.MARKET, stop_out=True))[0].order_history(363380229)
    assert (history.order_type, history.is_stop_out, history.close_reason) == ("MARKET", True, "stop_out")


def test_order_history_only_accepts_the_details_of_the_order_it_asked_about(fixed_clock):
    account, link = _account(_order_details(order_id=5))
    account.order_history(5)
    accept = link.last_predicate()
    mine, other = messages.ProtoOAOrderDetailsRes(), messages.ProtoOAOrderDetailsRes()
    mine.order.orderId, other.order.orderId = 5, 6
    assert accept(incoming(mine, "x")) is True
    assert accept(incoming(other, "x")) is False  # chi tiết của lệnh khác
    assert accept(incoming(messages.ProtoOAErrorRes(), "msg-1")) is True  # lỗi của chính request này


def test_a_history_error_raises_naming_the_request(fixed_clock):
    def reply(message):
        err = messages.ProtoOAErrorRes()
        err.errorCode, err.description = "CH_ORDER_NOT_FOUND", "no such order"
        return err

    account, _ = _account(reply)
    with pytest.raises(RequestRejected, match="ProtoOAOrderDetailsReq failed: CH_ORDER_NOT_FOUND") as info:
        account.order_history(1)
    assert info.value.error_description == "no such order"


def _deals(position_id=9, has_more=False, closing=((7308, -120, 0), (-100, 0, 0)), digits=2, opening=True, foreign_close=True):
    def reply(message):
        res = messages.ProtoOADealListByPositionIdRes()
        res.hasMore = has_more
        if opening:
            res.deal.add().positionId = position_id
        for gross, commission, swap in closing:
            deal = res.deal.add()
            deal.positionId = position_id
            deal.closePositionDetail.grossProfit, deal.closePositionDetail.commission, deal.closePositionDetail.swap = gross, commission, swap
            deal.closePositionDetail.moneyDigits = digits
        if foreign_close:
            other = res.deal.add()
            other.positionId = position_id + 1000
            other.closePositionDetail.grossProfit = 999_999
        return res

    return reply


def test_position_deals_gives_every_deal_of_that_position_only(fixed_clock):
    account, _ = _account(_deals())
    deals = account.position_deals(9, "2026-11-01T00:00:00+00:00")
    assert [deal.close is not None for deal in deals] == [False, True, True]  # deal mở + 2 deal đóng; deal đóng của vị thế khác không lấy
    assert sum(deal.close.net_profit for deal in deals if deal.close is not None) == pytest.approx(70.88)  # (7308 - 120 + 0) + (-100) = 7088 -> 70.88


def test_position_deals_is_unknown_when_the_server_has_more_pages(fixed_clock):
    assert _account(_deals(has_more=True))[0].position_deals(9, "2026-11-01T00:00:00+00:00") is None


def test_position_deals_looks_back_an_hour_before_the_order_was_written(fixed_clock):
    account, link = _account(_deals())
    created = "2026-11-01T00:00:00+00:00"
    account.position_deals(9, created)
    request = link.sent[0]
    assert isinstance(request, messages.ProtoOADealListByPositionIdReq)
    assert (request.ctidTraderAccountId, request.positionId) == (CTID, 9)
    assert request.fromTimestamp == int((datetime.fromisoformat(created).timestamp() - 3600) * 1000)
    assert request.toTimestamp == 1_790_000_000_000  # bây giờ, tính bằng mili-giây
