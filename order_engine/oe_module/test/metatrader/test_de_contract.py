"""Test de_signal.py: hợp đồng DE (tên kênh theo nguồn, đọc tin thành tín hiệu, một pubsub cho mọi kênh) và đường đi từ tin trên kênh tới lệnh trên sàn giả MT5."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from configuration import Strategy
from engine import de_signal
from engine.platform_interaction.data_types import BUY, SELL
from engine.platform_interaction.event_transformation import make_magic
from engine.state_redis import STATUS_ACCEPTED
from fake_platform import CONFIG_YAML, SYMBOL, make_config
from fake_redis import FakeSignalConnection, FakeSubscription, channel_message, de_hash, signal_feed

_H1 = "L_CHANNEL_COMBO_US30_H1"
_COMBO = Strategy(name="combo", order_type="STOP")
_MARKET = Strategy(name="ma_cross", order_type="MARKET")

_H1_YAML = CONFIG_YAML.replace("strategy: combo, symbol: US30, timeframe: H4", "strategy: combo, symbol: US30, timeframe: H1")


def _config(tmp_path, risk=None):
    """Config thật có kênh combo US30 H1 (và ma_cross US30 H1); `risk` = khối `risk:`+`protection:` thay thế (cùng dạng test_configuration)."""
    text = _H1_YAML
    if risk is not None:
        start = text.index("    risk:")
        end = text.index("    channels:")
        text = text[:start] + risk + "\n" + text[end:]
    return make_config(str(tmp_path), text)


def _payload(side="BUY"):
    """Tin combo đúng dạng DE gửi, đặt được trên US30.cash của sàn giả (mua tại 51712,7 > ask 51701; bán phải dưới bid nên dùng BUY)."""
    return de_hash(side)


def _poll(env, config, queued):
    feed = signal_feed(config, queued)
    de_signal.poll_once(feed, config=config, gateway=env.gateway, converter=env.converter, book=env.book, state=env.state)
    return feed


def _new_orders(env):
    return sorted(env.client.live.values(), key=lambda order: order.ticket)


def _market_payload():
    now = datetime.now(timezone.utc)
    return {
        "symbol": "US30", "timeframe": "H1", "strategy": "ma_cross", "bartime": "2026-10-01T04:00:00Z", "tradeSide": "BUY", "orderType": "MARKET", "atr": "85.32",
        "valid_from": (now - timedelta(seconds=60)).strftime("%Y-%m-%dT%H:%M:%SZ"), "expirationTimestamp": str(int(now.timestamp()) + 600),
        "clientOrderId": "ma_cross:H1:US30:20261001T040000Z", "comment": "",
    }


# --------------------------------------------------------------------------------------------------
# Tên kênh
# --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("source,expected", [
    ("raw", "L_CHANNEL_COMBO_US30_H4"), ("knn", "L_CHANNEL_KNN_COMBO_US30_H4"), ("cloud", "L_CHANNEL_CLOUD_COMBO_US30_H4"),
])
def test_the_channel_name_follows_the_de_naming_by_source(tmp_path, source, expected):
    assert de_signal.channel_name(_config(tmp_path), _COMBO, "us30", "h4", source) == expected


def test_a_strategy_with_an_underscore_is_written_together_in_the_channel_name(tmp_path):
    macd = Strategy(name="macd_break", order_type="MARKET")
    assert de_signal.channel_name(_config(tmp_path), macd, "GER40", "M45", "knn") == "L_CHANNEL_KNN_MACDBREAK_GER40_M45"


def test_an_unknown_source_is_refused(tmp_path):
    with pytest.raises(ValueError, match="nguồn"):
        de_signal.channel_name(_config(tmp_path), _COMBO, "US30", "H1", "mystery")


def test_the_feed_has_one_channel_per_registered_channel_with_its_strategy_and_source(tmp_path):
    config = _config(tmp_path)
    feed = de_signal.new_feed(FakeSubscription([]), config)
    assert feed.channels == {_H1: ("US30", "H1"), "L_CHANNEL_MACROSS_US30_H1": ("US30", "H1")}
    assert feed.specs[_H1].name == "combo" and feed.sources[_H1] == "raw"


def test_subscribing_listens_to_exactly_the_registered_channels_with_one_pubsub(tmp_path):
    seen = []

    class Signals(FakeSignalConnection):
        def subscribe(self, channels):
            seen.append(list(channels))
            return FakeSubscription([])

    feed = de_signal.subscribe(Signals(), _config(tmp_path))
    assert len(seen) == 1 and set(seen[0]) == set(feed.channels) and len(seen[0]) == 2


# --------------------------------------------------------------------------------------------------
# Đọc tin
# --------------------------------------------------------------------------------------------------

def test_a_combo_message_is_read_into_a_signal_with_a_utc_validity_window():
    signal = de_signal.parse_signal(_COMBO, _payload("SELL"))
    assert (signal.trade_side, signal.stop_price, signal.atr, signal.client_order_id) == (SELL, 51712.7, 85.32, "combo:H1:US30:20261001T040000Z")
    assert signal.expiration_epoch > signal.valid_from_epoch


def test_a_market_message_has_no_entry_price_even_if_one_is_sent():
    raw = {**_market_payload(), "stopPrice": "123"}
    assert de_signal.parse_signal(_MARKET, raw).stop_price is None


def test_a_valid_from_without_a_timezone_is_refused_not_guessed():
    raw = {**_payload(), "valid_from": "2026-10-01T04:00:00"}
    with pytest.raises(ValueError, match="múi giờ"):
        de_signal.parse_signal(_COMBO, raw)


def test_a_message_missing_a_field_raises_instead_of_being_guessed():
    raw = _payload()
    del raw["atr"]
    with pytest.raises(KeyError):
        de_signal.parse_signal(_COMBO, raw)


def test_decode_stamp_accepts_only_the_bar_stamp():
    assert de_signal.decode_stamp("2026-11-18 07:30:00") == "2026-11-18 07:30:00"
    assert de_signal.decode_stamp(json.dumps({"a": 1})) is None and de_signal.decode_stamp("not a stamp") is None and de_signal.decode_stamp(None) is None


# --------------------------------------------------------------------------------------------------
# Từ tin tới lệnh
# --------------------------------------------------------------------------------------------------

def test_a_combo_message_becomes_a_stop_order_with_the_channel_magic(env, tmp_path):
    config = _config(tmp_path)
    _poll(env, config, [channel_message(_payload(), channel=_H1)])
    (order,) = _new_orders(env)
    assert order.order_type == "BuyStop" and order.symbol == SYMBOL and order.open_price == 51712.7
    assert order.magic == make_magic("combo", "H1", 1)
    record = env.state.get_by_order_id(order.ticket)
    assert record.client_order_id == "combo:H1:US30:20261001T040000Z:L1" and record.status == STATUS_ACCEPTED


def test_a_market_message_opens_a_position_through_the_market_path(env, tmp_path):
    config = _config(tmp_path)
    _poll(env, config, [channel_message(_market_payload(), channel="L_CHANNEL_MACROSS_US30_H1")])
    (order,) = _new_orders(env)
    assert order.order_type == "Buy" and order.magic == make_magic("ma_cross", "H1", 1)


def test_a_message_on_a_channel_the_account_did_not_subscribe_is_ignored(env, tmp_path):
    _poll(env, _config(tmp_path), [channel_message(_payload(), channel="L_CHANNEL_COMBO_XAUUSD_H4")])
    assert _new_orders(env) == [] and env.sent == []


def test_an_unreadable_message_is_logged_and_nothing_is_placed(env, tmp_path):
    _poll(env, _config(tmp_path), [{"type": "message", "pattern": None, "channel": _H1, "data": "{broken"}])
    assert _new_orders(env) == []


def test_a_non_message_event_is_skipped(env, tmp_path):
    _poll(env, _config(tmp_path), [{"type": "subscribe", "channel": _H1, "data": 1}])
    assert _new_orders(env) == []


def test_the_same_signal_delivered_twice_is_placed_once_because_the_ledger_refuses_the_second(env, tmp_path):
    config = _config(tmp_path)
    _poll(env, config, [channel_message(_payload(), channel=_H1)])
    env.book.seed_from_reconcile(env.gateway.account.snapshot())
    _poll(env, config, [channel_message(_payload(), channel=_H1)])
    assert len(_new_orders(env)) == 1
