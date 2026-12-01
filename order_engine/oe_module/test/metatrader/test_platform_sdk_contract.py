"""Hợp đồng giữa nhóm engine/platform_interaction/ (+ fake_mtapi.py) và gói pmt5api THẬT (lõi .NET thật). Toàn bộ bộ test nền tảng dựa vào việc FakeClient cư xử và có hình dạng như client thật; test này chạy lại
mỗi khi nâng phiên bản gói/lõi và nổ nếu gói đổi tên hàm/trường/lớp lỗi/từ vựng.

TỰ BỎ QUA khi chưa cài pmt5api (hoặc không dựng được lõi .NET: đặt DOTNET_ROOT trỏ tới .NET 8 runtime). Chạy với Python của môi trường có gói: `C:\\Users\\Administrator\\mtapi_env\\venv112\\Scripts\\python.exe -m pytest`.
AN TOÀN: hoàn toàn offline — `Client(...)` dựng KHÔNG nối mạng, KHÔNG xin license, KHÔNG gửi gì tới broker; mọi lời gọi dữ liệu trên client chưa nối chỉ trả `NotConnectedError`."""

import dataclasses
import inspect
import time

import pytest

pmt5api = pytest.importorskip("pmt5api", reason='chưa cài pmt5api (pip install "pmt5api>=1.1.2"; cần .NET 8 runtime)')

import fake_mtapi  # noqa: E402
from engine.platform_interaction import event_transformation as et  # noqa: E402
from engine.platform_interaction import connector  # noqa: E402
from engine.platform_interaction.data_types import BUY, SELL  # noqa: E402
from fake_mtapi import FakeClient  # noqa: E402
from fake_platform import SYMBOL, converter_for, group_signal, make_gateway  # noqa: E402

errors = pmt5api.errors


@pytest.fixture(scope="module")
def real_client():
    try:
        return pmt5api.Client(1, "x", "127.0.0.1", 443, api_key="wk_contract_offline")
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"không dựng được lõi .NET của pmt5api ({type(exc).__name__}: {str(exc)[:100]}) — đặt DOTNET_ROOT")


# ---------------------------------------------------------------------------------------------- lỗi

CLASSIFIED_ERROR_NAMES = et.LINK_ERRORS | et.NOT_FOUND_ERRORS | et.FATAL_CONFIG_ERRORS | {"WmtError", "ServerError", "InvestorModeError", "LoginRejectedError", "LicenseError", "RequestTimeout"}


@pytest.mark.parametrize("name", sorted(CLASSIFIED_ERROR_NAMES))
def test_every_error_class_the_platform_group_classifies_by_name_exists_and_is_a_wmt_error(name):
    assert issubclass(getattr(errors, name), errors.WmtError)


def test_the_hierarchy_the_platform_group_relies_on():
    assert issubclass(errors.LoginRejectedError, errors.ServerError) and issubclass(errors.InvestorModeError, errors.ServerError)
    assert not issubclass(errors.RequestTimeout, errors.ServerError)  # timeout trên lệnh = chưa rõ; ServerError có mã = broker đã trả lời
    assert issubclass(errors.InvalidRequestError, ValueError) and issubclass(errors.RequestTimeout, TimeoutError)
    assert errors.ServerError("m", "NO_MONEY", 10019).code_value == 10019 and errors.LicenseError("m", "Expired").reason == "Expired"


def test_the_licence_reasons_treated_as_permanent_are_documented_reasons_and_rate_limiting_is_not_among_them():
    documented = errors.LicenseError.__doc__
    assert all(reason in documented for reason in et.AUTH_LICENSE_REASONS) and "RateLimited" in documented
    assert "RateLimited" not in et.AUTH_LICENSE_REASONS and "Unknown" not in et.AUTH_LICENSE_REASONS  # tạm thời -> thử lại, không dừng cấu hình


@pytest.mark.parametrize("fake_class", fake_mtapi.EXCEPTIONS, ids=lambda cls: cls.__name__)
def test_the_fake_errors_mirror_the_real_ones(fake_class):
    real_class = getattr(errors, fake_class.__name__)
    assert [k.__name__ for k in fake_class.__mro__] == [k.__name__ for k in real_class.__mro__]
    assert list(inspect.signature(fake_class.__init__).parameters) == list(inspect.signature(real_class.__init__).parameters)


# ---------------------------------------------------------------------------------------------- mô hình dữ liệu

@pytest.mark.parametrize("model, fields", sorted(fake_mtapi.MODEL_FIELDS.items()))
def test_every_field_the_code_reads_exists_in_the_real_model(model, fields):
    real = {field.name for field in dataclasses.fields(getattr(pmt5api, model))}
    assert set(fields) <= real, f"{model}: gói thật không có trường {sorted(set(fields) - real)}"


def test_the_code_reads_no_margin_field():
    # ký quỹ của mtapi sai hàng nghìn lần với CFD (đo trên 1.0.0 và 1.1.2): nếu ai thêm trường này vào MODEL_FIELDS thì phải có bằng chứng đã sửa
    assert not {"margin", "free_margin", "margin_level"} & set(fake_mtapi.MODEL_FIELDS["AccountInfo"])


# ---------------------------------------------------------------------------------------------- bề mặt Client

def comparable(function):
    return [(p.name, p.kind, p.default) for p in list(inspect.signature(function).parameters.values())[1:]]  # bỏ `self`


@pytest.mark.parametrize("name", fake_mtapi.CLIENT_METHODS)
def test_the_fake_client_has_the_real_clients_signature(name):
    assert comparable(getattr(FakeClient, name)) == comparable(getattr(pmt5api.Client, name)), name


@pytest.mark.parametrize("name", fake_mtapi.CLIENT_PROPERTIES)
def test_the_client_attributes_the_code_reads_are_properties_on_the_real_client(name):
    assert isinstance(getattr(pmt5api.Client, name), property)


def drive_every_operation(client: FakeClient):
    """Chạy MỌI thao tác của nhóm platform_interaction ở mọi biến thể (lệnh chờ, lệnh thị trường, kiểu khớp, huỷ, đóng cả/một phần, lịch sử, hộp thư) trên client giả để ghi lại mọi lời gọi tới Client."""
    gateway = make_gateway(client)
    converter = converter_for(gateway)
    gateway.market.symbol_specs([SYMBOL])
    gateway.market.symbol_spec(SYMBOL)
    gateway.market.quote(SYMBOL)
    spec = converter.get(SYMBOL)
    for side in (BUY, SELL):
        gateway.market.loss_per_volume(spec, side, 100.0, 1.0)
    gateway.account.trader()
    gateway.account.unrealized_pnl()
    expiry = time.time() + 3600
    tickets = []
    for side, price, sl, tp in ((BUY, 51750.0, 51611.95, 51973.37), (SELL, 51650.0, 51788.0, 51426.0), (BUY, 51760.0, 0.0, 0.0)):
        prepared = gateway.orders.prepare_stop_order(symbol=SYMBOL, trade_side=side, volume=1.0, stop_price=price, stop_loss=sl or None, take_profit=tp or None, expiration_epoch=expiry,
                                                     strategy="combo", timeframe="H1", leg=1, comment="signal text", client_order_id=f"c{price}")
        tickets.append(gateway.orders.submit(prepared).order_id)
    client.reject_fok = True  # buộc đi qua cả chuỗi kiểu khớp
    for side in (BUY, SELL):
        prepared = gateway.orders.prepare_market_order(symbol=SYMBOL, trade_side=side, volume=1.0, stop_loss=51000.0 if side == BUY else 52500.0, take_profit=52500.0 if side == BUY else 51000.0,
                                                       stop_loss_distance=700.0, take_profit_distance=800.0, strategy="ma_cross", timeframe="H1", leg=1, comment="signal text", client_order_id=f"m{side}")
        tickets.append(gateway.orders.submit(prepared).order_id)
    gateway.account.snapshot()
    gateway.orders.cancel_order(tickets[0])
    client.fill(tickets[1])
    gateway.events.next()
    gateway.events.next()
    gateway.account.order_history(tickets[1])
    gateway.account.position_deals(tickets[1], "2020-01-01T00:00:00+00:00")
    gateway.orders.close_position(tickets[1], 0.4)
    gateway.orders.close_position(tickets[1], 0.6)
    gateway.orders.close_position(tickets[3], 1.0)
    gateway.events.next()
    gateway.close()


def test_every_call_the_code_makes_binds_to_the_real_clients_signature():
    client = FakeClient()
    client.add_symbol(SYMBOL)
    drive_every_operation(client)
    names = {name for name, _, _ in client.calls}
    assert names >= {"connect", "disconnect", "on_order_update", "account", "has_symbol", "subscribe", "symbol", "tick_value", "quote", "order_profit", "orders", "positions", "update_profits",
                     "history", "place_order", "buy", "sell", "cancel", "close"}  # driver thật sự đã chạm mọi hàm
    for name, args, kwargs in client.calls:
        try:
            inspect.signature(getattr(pmt5api.Client, name)).bind(None, *args, **kwargs)
        except TypeError as exc:
            pytest.fail(f"Client.{name}{args} {kwargs} không khớp chữ ký thật: {exc}")
    init = client.init
    inspect.signature(pmt5api.Client.__init__).bind(None, init.login, init.password, init.host, init.port, **init.options)


def test_the_string_vocabularies_sent_are_the_ones_the_real_client_accepts():
    # từ điển trong pmt5api/_trading.py (đọc từ mã nguồn gói đã cài): kind, fill_policy, expiration
    from pmt5api import _trading
    assert {"buy_stop", "sell_stop"} <= set(_trading._PENDING)
    assert {"fok", "ioc", "any"} <= set(_trading._FILL)
    client = FakeClient()
    client.add_symbol(SYMBOL)
    drive_every_operation(client)
    for _, kwargs in client.calls_to("place_order"):
        assert kwargs["fill_policy"] in (None, *_trading._FILL) and hasattr(kwargs["expiration"], "year")
    for name in ("buy", "sell", "close"):
        for _, kwargs in client.calls_to(name):
            assert kwargs["fill_policy"] in (None, *_trading._FILL)


# ---------------------------------------------------------------------------------------------- lõi

def core_enum_names(client):
    """Tên thành viên của các enum công khai của lõi .NET (phản chiếu): KHÔNG dịch ngược, chỉ liệt kê tên."""
    import System  # có sẵn khi pmt5api đã nạp .NET
    assembly = client.raw.GetType().Assembly
    return {kind.Name: set(System.Enum.GetNames(kind)) for kind in assembly.GetExportedTypes() if kind.IsEnum}


def test_the_cores_enum_names_cover_every_name_event_transformation_translates(real_client):
    names = core_enum_names(real_client)
    assert set(et._ORDER_KIND) <= names["OrderType"]
    assert set(et._DEAL_SIDE) <= names["DealType"]
    assert set(et._TRADE_MODE) <= names["TradeMode"]
    assert set(et._GTC_MODE) <= names["GTCMode"]
    assert {"In", "Out", "InOut", "OutBy"} <= names["Direction"]
    assert {"Cancelled", "Expired", "Rejected", "Filled"} <= names["OrderState"]


def test_the_installed_core_is_new_enough(real_client):
    assert connector._version_tuple(real_client.core_version) >= connector._MIN_CORE_VERSION


def test_a_client_that_is_not_connected_refuses_every_data_call_with_a_link_error(real_client):
    assert real_client.connected is False
    calls = {
        "account": lambda: real_client.account(), "positions": lambda: real_client.positions(), "orders": lambda: real_client.orders(),
        "history": lambda: real_client.history(), "quote": lambda: real_client.quote("X"), "symbol": lambda: real_client.symbol("X"),
        "has_symbol": lambda: real_client.has_symbol("X"), "subscribe": lambda: real_client.subscribe("X"), "tick_value": lambda: real_client.tick_value("X"),
        "order_profit": lambda: real_client.order_profit("X", 1.0, 2.0, 1.0), "update_profits": lambda: real_client.update_profits(),
        "place_order": lambda: real_client.place_order("X", "buy_stop", 0.01, 1.0), "buy": lambda: real_client.buy("X", 0.01), "sell": lambda: real_client.sell("X", 0.01),
        "cancel": lambda: real_client.cancel(1), "close": lambda: real_client.close(1),
    }
    for name, call in calls.items():
        with pytest.raises(errors.WmtError) as caught:
            call()
        assert type(caught.value).__name__ in et.LINK_ERRORS, (name, type(caught.value).__name__)  # -> Connection.ask đổi thành SdkError, main.run dựng lại kết nối


def test_listening_for_events_works_before_connecting_and_returns_an_unsubscribe_function(real_client):
    unsubscribe = real_client.on_order_update(lambda update: None)
    assert callable(unsubscribe)
    unsubscribe()
