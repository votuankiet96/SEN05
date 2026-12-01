"""Test record/journal.py: sổ nhật ký giao dịch ghi trọn chuỗi tín hiệu -> quyết định -> lệnh -> khớp -> đóng; không bao giờ cản giao dịch; chưa configure thì không làm gì."""

import json
import sqlite3

import pytest

from engine import event_listener
from engine.record import journal
from test_de_contract import _H1, _config, _payload, _poll
from fake_redis import channel_message


@pytest.fixture
def jenv(env, tmp_path):
    path = str(tmp_path / "journal.sqlite")
    journal.configure(path, account="acc1", account_id=1234567, strategies=env.config.strategies, risk=env.config.risk, protection=env.config.protection)
    env.config = _config(tmp_path)
    env.path = path
    yield env
    journal.close()


def rows(env, sql, params=()):
    connection = sqlite3.connect(env.path)
    connection.row_factory = sqlite3.Row
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()


def listen(env):
    event_listener.poll_once(gateway=env.gateway, converter=env.converter, book=env.book, state=env.state, config=env.config)


def test_without_configure_every_call_is_a_no_op(env):
    journal.signal_decided("x", "placed")
    journal.order_dropped(1, "CANCELLED")
    assert journal._conn is None


def test_an_unwritable_path_never_breaks_trading(env, tmp_path):
    journal.configure(str(tmp_path / "no" / "such" / "dir" / "x" / "\0bad"), account="a", account_id=1, strategies=[], risk=env.config.risk, protection=env.config.protection)
    journal.signal_decided("x", "placed")  # không raise


def test_the_schema_has_the_documented_tables_and_the_trades_view(jenv):
    names = {row["name"] for row in rows(jenv, "SELECT name FROM sqlite_master")}
    assert {"signals", "orders", "deals", "events", "snapshots", "trades"} <= names
    assert rows(jenv, "PRAGMA user_version")[0][0] == journal.SCHEMA_VERSION


def test_a_signal_that_places_a_group_is_journaled_from_receipt_to_the_order_row(jenv):
    payload = _payload()
    _poll(jenv, jenv.config, [channel_message(payload, channel=_H1)])
    signal = rows(jenv, "SELECT * FROM signals")[0]
    assert signal["signal_id"] == payload["clientOrderId"] and signal["strategy"] == "combo" and signal["source"] == "raw" and signal["side"] == "BUY"
    assert signal["decision"] == "placed" and signal["exposure"] == "no_existing_exposure" and signal["broker_symbol"] == "US30.cash"
    assert signal["leg_volume"] > 0 and signal["legs"] == 1 and signal["loss_per_volume"] == pytest.approx(1.618 * 85.32) and signal["expected_loss"] > 0  # tính trên khoảng cách ksl × atr (như cTrader), không trên SL đã làm tròn theo tick
    assert signal["risk_percent"] == 1.0 and signal["delay_seconds"] > 0
    assert json.loads(signal["raw_json"])["clientOrderId"] == payload["clientOrderId"]
    (order,) = rows(jenv, "SELECT * FROM orders")
    assert order["status"] == "ACCEPTED" and order["order_type"] == "STOP" and order["order_id"] is not None
    assert order["label"].startswith("combo_H1_L1.") and order["volume"] == signal["leg_volume"]  # label = dấu mà sàn trả lại nguyên văn (comment MT5 gửi lên)


def test_a_signal_skipped_by_a_rule_is_journaled_with_its_reason_and_no_order(jenv):
    jenv.client.set_quote("US30.cash", 51700.0, 51701.0, age=7200)
    _poll(jenv, jenv.config, [channel_message(_payload(), channel=_H1)])
    (signal,) = rows(jenv, "SELECT * FROM signals")
    assert signal["decision"] == "skipped" and "no_recent_quote" in signal["reason"] and rows(jenv, "SELECT * FROM orders") == []


def test_a_fill_and_a_take_profit_close_complete_the_order_row_with_every_deal(jenv):
    payload = _payload()
    _poll(jenv, jenv.config, [channel_message(payload, channel=_H1)])
    (order,) = jenv.client.live.values()
    listen(jenv)
    jenv.client.fill(order.ticket, slippage=2.0)
    listen(jenv)
    filled = rows(jenv, "SELECT * FROM orders")[0]
    assert filled["status"] == "FILLED" and filled["fill_price"] == 51714.7 and filled["trigger_price"] == 51712.7 and filled["slippage"] == pytest.approx(2.0)  # khoảng GIÁ (2,0 = 200 điểm), dương = xấu hơn
    jenv.client.close_by_server(order.ticket, order.take_profit, kind="tp")
    listen(jenv)
    done = rows(jenv, "SELECT * FROM orders")[0]
    assert done["status"] == "CLOSED" and done["close_reason"] == "take_profit" and done["close_price"] == order.take_profit
    deals = rows(jenv, "SELECT * FROM deals ORDER BY deal_id")
    assert done["net_profit"] == pytest.approx(done["gross_profit"] + done["commission"] + done["swap"] + deals[0]["net_profit"]) and done["net_profit"] > 0  # gồm hoa hồng của deal vào
    assert [d["kind"] for d in deals] == ["open", "close"] and deals[1]["entry_price"] == 51714.7 and deals[1]["reason"] == "take_profit"
    assert done["price_distance"] == pytest.approx(order.take_profit - 51714.7)
    assert done["net_profit"] == pytest.approx(sum(d["net_profit"] for d in deals))  # gồm cả hoa hồng của deal vào
    kinds = [e["kind"] for e in rows(jenv, "SELECT kind FROM events ORDER BY id")]
    assert {"SIGNAL_RECEIVED", "PLAN_COMPUTED", "ORDER_SENT", "ORDER_ACCEPTED", "ORDER_FILLED", "POSITION_CLOSED", "SIGNAL_PLACED"} <= set(kinds)


def test_a_partial_close_writes_a_deal_and_a_partial_event_without_closing_the_row(jenv):
    _poll(jenv, jenv.config, [channel_message(_payload(), channel=_H1)])
    (order,) = jenv.client.live.values()
    listen(jenv)
    jenv.client.fill(order.ticket)
    listen(jenv)
    jenv.client.manual_close(order.ticket, 51720.0, lots=order.lots / 2)
    listen(jenv)
    assert rows(jenv, "SELECT status FROM orders")[0]["status"] == "FILLED"
    assert [e["kind"] for e in rows(jenv, "SELECT kind FROM events") if e["kind"].startswith("POSITION")] == ["POSITION_PARTIAL_CLOSE"]
    assert len(rows(jenv, "SELECT * FROM deals WHERE kind = 'close'")) == 1


def test_the_close_reason_distinguishes_stop_loss_reversal_and_manual(jenv):
    from fake_platform import group_signal
    from engine.position_management import handle_signal
    from engine.platform_interaction.data_types import SELL

    def open_one(group):
        handle_signal(group_signal(group_id=group, timeframe="H4"), gateway=jenv.gateway, converter=jenv.converter, book=jenv.book, state=jenv.state, config=jenv.config,
                      risk_percent=1.0)
        (order,) = [o for o in jenv.client.live.values()]
        listen(jenv)
        jenv.client.fill(order.ticket)
        listen(jenv)
        return order

    order = open_one("combo:H4:US30:20261001T040000Z")
    jenv.client.close_by_server(order.ticket, order.stop_loss, kind="sl")
    listen(jenv)
    assert rows(jenv, "SELECT close_reason FROM orders WHERE signal_id = 'combo:H4:US30:20261001T040000Z'")[0][0] == "stop_loss"
    jenv.book._items.clear()
    order = open_one("combo:H4:US30:20261002T040000Z")
    jenv.client.manual_close(order.ticket, 51750.0)
    listen(jenv)
    assert rows(jenv, "SELECT close_reason FROM orders WHERE signal_id = 'combo:H4:US30:20261002T040000Z'")[0][0] == "manual_or_other"
    jenv.book._items.clear()
    order = open_one("combo:H4:US30:20261003T040000Z")
    journal.superseded("position", order.ticket, by_signal="new")
    jenv.gateway.orders.close_position(order.ticket, order.lots)
    listen(jenv)
    assert rows(jenv, "SELECT close_reason, superseded_by FROM orders WHERE signal_id = 'combo:H4:US30:20261003T040000Z'")[0][:] == ("reversal", "new")


def test_a_pending_order_that_expires_or_is_cancelled_is_stamped(jenv):
    _poll(jenv, jenv.config, [channel_message(_payload(), channel=_H1)])
    (order,) = jenv.client.live.values()
    listen(jenv)
    jenv.client.expire(order.ticket)
    listen(jenv)
    row = rows(jenv, "SELECT status, dropped_at FROM orders")[0]
    assert row["status"] == "EXPIRED" and row["dropped_at"]


def test_a_late_rejection_is_journaled(jenv):
    _poll(jenv, jenv.config, [channel_message(_payload(), channel=_H1)])
    (order,) = jenv.client.live.values()
    listen(jenv)
    jenv.client.server_delete(order.ticket)
    listen(jenv)
    row = rows(jenv, "SELECT status, error_code FROM orders")[0]
    assert row["status"] == "REJECTED" and row["error_code"] == "REJECTED_AT_ACTIVATION"


def test_a_position_closed_while_oe_was_off_is_journaled_from_the_brokers_history(jenv):
    _poll(jenv, jenv.config, [channel_message(_payload(), channel=_H1)])
    (order,) = jenv.client.live.values()
    jenv.client.fill(order.ticket)
    jenv.client.close_by_server(order.ticket, order.stop_loss, kind="sl")
    from fake_platform import make_gateway
    jenv.gateway = make_gateway(jenv.client)  # "bật lại"
    event_listener.resolve_pending(jenv.gateway.account.snapshot(), state=jenv.state, gateway=jenv.gateway)
    row = rows(jenv, "SELECT * FROM orders")[0]
    assert row["status"] == "CLOSED" and row["close_reason"] == "stop_loss" and row["net_profit"] < 0 and row["fill_price"] is not None
    assert any(json.loads(e["detail"] or "{}").get("while_offline") for e in rows(jenv, "SELECT detail FROM events WHERE kind = 'POSITION_CLOSED'"))


def test_the_account_snapshot_and_the_startup_and_connection_events_are_recorded(jenv):
    journal.run_started(account_type="HEDGED", symbol_count=2, position_count=0, pending_order_count=0)
    journal.connection_lost(ConnectionError("link lost"))
    journal.account_snapshot(balance=1000.0, floating_pnl=-50.0, positions=2, pending_orders=1, groups=2)
    snapshot = rows(jenv, "SELECT * FROM snapshots")[0]
    assert (snapshot["balance"], snapshot["equity"], snapshot["groups"]) == (1000.0, 950.0, 2)
    kinds = [e["kind"] for e in rows(jenv, "SELECT kind FROM events")]
    assert "STARTUP" in kinds and "CONNECTION_LOST" in kinds
    startup = [e for e in rows(jenv, "SELECT kind, detail FROM events") if e["kind"] == "STARTUP"][0]
    assert json.loads(startup["detail"])["account_id"] == 1234567


def test_a_signal_received_twice_keeps_the_first_row_and_marks_the_second_as_a_duplicate(jenv):
    payload = _payload()
    journal.signal_received("k", payload, strategy="combo", symbol="US30", timeframe="H1")
    journal.signal_received("k", payload, strategy="combo", symbol="US30", timeframe="H1")
    assert len(rows(jenv, "SELECT * FROM signals")) == 1
    flags = [json.loads(e["detail"])["duplicate"] for e in rows(jenv, "SELECT detail FROM events WHERE kind = 'SIGNAL_RECEIVED'")]
    assert flags == [False, True]
