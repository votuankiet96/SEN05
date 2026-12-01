"""Test account_status.py: số dư, vốn, loại tài khoản, lãi/lỗ đang treo, ảnh chụp, trạng thái một lệnh và mọi deal của một vị thế."""

from datetime import datetime, timezone

import pytest

from fake_platform import LOGIN, SYMBOL, make_client, make_gateway


def test_the_account_is_read_fresh_but_its_identity_is_cached_once():
    client = make_client(balance=10_000.0, currency="EUR")
    gateway = make_gateway(client)
    account = gateway.account
    assert (account.get_login(), account.get_account_type()) == (LOGIN, "HEDGED")
    assert client.calls_to("account")[0][1] == {"refresh": False}
    client.balance = 12_000.0
    assert account.balance() == 12_000.0  # số dư hỏi MỚI mỗi lần
    assert client.calls_to("account")[-1][1] == {"refresh": True}
    assert account.trader().currency == "EUR"


def test_the_identity_getters_demand_load_first():
    gateway = make_gateway(make_client(), signed_in=False)
    with pytest.raises(RuntimeError, match="load"):
        gateway.account.get_account_type()
    with pytest.raises(RuntimeError, match="load"):
        gateway.account.get_login()


def test_a_netting_account_is_reported_as_netted():
    gateway = make_gateway(make_client(hedging=False))
    assert gateway.account.get_account_type() == "NETTED"


def test_equity_includes_the_floating_profit_of_open_positions():
    client = make_client(balance=10_000.0)
    gateway = make_gateway(client)
    client.add_position(7201, symbol=SYMBOL, magic=1, price=51700.0, lots=2.0)
    client.set_quote(SYMBOL, 51710.0, 51711.0)
    client.update_profits()
    assert gateway.account.equity() == pytest.approx(10_000.0 + 20.0)


def test_unrealized_pnl_is_recomputed_from_current_quotes_per_position():
    client = make_client()
    gateway = make_gateway(client)
    client.add_position(7202, symbol=SYMBOL, magic=1, side="BUY", price=51700.0, lots=1.0)
    client.add_position(7203, symbol=SYMBOL, magic=1, side="SELL", price=51700.0, lots=1.0)
    client.set_quote(SYMBOL, 51710.0, 51711.0)
    pnl = gateway.account.unrealized_pnl()
    assert pnl[7202] == pytest.approx(10.0) and pnl[7203] == pytest.approx(-11.0)


def test_the_snapshot_separates_positions_from_pending_orders_and_converts_times_to_utc():
    client = make_client()
    gateway = make_gateway(client)
    client.add_position(7204, symbol=SYMBOL, magic=3, price=51700.0)
    client.add_pending(7205, symbol=SYMBOL, magic=4, side="SELL", price=51600.0)
    snapshot = gateway.account.snapshot()
    assert [p.position_id for p in snapshot.positions] == [7204] and [o.order_id for o in snapshot.orders] == [7205]
    assert snapshot.orders[0].order_type == "STOP" and snapshot.orders[0].expiration_timestamp > datetime.now(timezone.utc).timestamp()


def test_order_history_of_a_still_open_position_is_filled_with_that_position():
    client = make_client()
    gateway = make_gateway(client)
    client.add_pending(7206, symbol=SYMBOL, magic=1)
    client.fill(7206)
    history = gateway.account.order_history(7206)
    assert history.status == "ORDER_STATUS_FILLED" and history.position_ids == frozenset({7206})


@pytest.mark.parametrize("action,status", [("expire", "ORDER_STATUS_EXPIRED"), ("cancel", "ORDER_STATUS_CANCELLED"), ("server_delete", "ORDER_STATUS_REJECTED")])
def test_order_history_of_a_gone_pending_order_gives_how_it_ended(action, status):
    client = make_client()
    gateway = make_gateway(client)
    client.add_pending(7207, symbol=SYMBOL, magic=1)
    getattr(client, action)(7207)
    assert gateway.account.order_history(7207).status == status


def test_order_history_of_a_closed_position_still_names_the_position_it_opened():
    client = make_client()
    gateway = make_gateway(client)
    client.add_pending(7208, symbol=SYMBOL, magic=1)
    client.fill(7208)
    client.close_by_server(7208, 51600.0, kind="sl")
    history = gateway.account.order_history(7208)
    assert history.position_ids == frozenset({7208})


def test_order_history_of_an_unknown_order_says_unknown():
    gateway = make_gateway(make_client())
    history = gateway.account.order_history(424242)
    assert history.status == "ORDER_STATUS_UNKNOWN" and history.position_ids == frozenset()


def test_position_deals_lists_open_and_close_deals_oldest_first_and_only_that_position():
    client = make_client()
    gateway = make_gateway(client)
    client.add_pending(7209, symbol=SYMBOL, magic=1)
    client.add_pending(7210, symbol=SYMBOL, magic=1)
    client.fill(7209)
    client.fill(7210)
    client.manual_close(7209, 51760.0)
    deals = gateway.account.position_deals(7209, datetime.now(timezone.utc).isoformat())
    assert [d.close is None for d in deals] == [True, False]
    assert {d.position_id for d in deals} == {7209}
    assert deals[1].close.entry_price == 51750.0
