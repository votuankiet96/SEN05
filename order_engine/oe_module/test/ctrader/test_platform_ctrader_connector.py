"""engine/platform_interaction/connector.py — đối tượng `Gateway` (một tài khoản, bốn điểm nghiệp vụ) và cấu trúc của cả nhóm platform_interaction/.
Đường truyền `Connection` được test trong test_platform_connection.py."""

import ast
import os
import oe_paths
import subprocess
import sys

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

from fake_platform import CTID, STRATEGIES, FakeLink, incoming  # noqa: E402

from engine.platform_interaction import connector as gateway_module  # noqa: E402
from engine.platform_interaction.account_status import Account  # noqa: E402
from engine.platform_interaction.event_transformation import Events  # noqa: E402
from engine.platform_interaction.connector import AuthError, Gateway  # noqa: E402
from engine.platform_interaction.transaction_spec import Market  # noqa: E402
from engine.platform_interaction.order_preparation import Orders  # noqa: E402

_PACKAGE_DIR = os.path.join(_SRC_DIR, "engine", "platform_interaction")


def _trader_reply(message):
    """Sàn giả trả lời câu hỏi tài khoản mà sign_in hỏi một lần: số dư + tiền gốc (asset 18) + loại tài khoản mặc định (HEDGED)."""
    if isinstance(message, messages.ProtoOATraderReq):
        res = messages.ProtoOATraderRes()
        res.trader.balance, res.trader.moneyDigits, res.trader.depositAssetId = 100_000, 2, 18
        return res
    return None


def _gateway(**kwargs):
    kwargs.setdefault("reply", _trader_reply)
    link = FakeLink(**kwargs)
    return Gateway(link, CTID, STRATEGIES), link


# ----------------------------------------------------------------------------------------------
# Gateway: một tài khoản, bốn điểm nghiệp vụ trên cùng một đường truyền
# ----------------------------------------------------------------------------------------------

def test_the_four_business_points_share_the_link_and_the_account():
    gateway, link = _gateway()
    assert isinstance(gateway.account, Account) and isinstance(gateway.market, Market)
    assert isinstance(gateway.orders, Orders) and isinstance(gateway.events, Events)
    for point in (gateway.account, gateway.market, gateway.orders, gateway.events):
        assert point._link is link
    for point in (gateway.account, gateway.market, gateway.orders):
        assert point._ctid == CTID


def test_the_points_share_one_name_table_and_the_account_and_the_events_know_the_strategies():
    gateway, _ = _gateway()
    assert gateway.market._index is gateway.account._index is gateway.orders._index is gateway.events._index  # dữ liệu thuần dùng chung, chỉ Market điền
    assert gateway.account._strategies == gateway.events._strategies == tuple(STRATEGIES)


def test_requests_of_different_points_all_carry_the_same_account_id():
    def reply(message):
        if isinstance(message, messages.ProtoOATraderReq):
            res = messages.ProtoOATraderRes()
            res.trader.balance, res.trader.moneyDigits = 100_000, 2
            return res
        if isinstance(message, messages.ProtoOASymbolsListReq):
            return messages.ProtoOASymbolsListRes()
        event = messages.ProtoOAExecutionEvent()
        event.executionType = model_messages.ProtoOAExecutionType.ORDER_CANCELLED
        event.order.orderId = 5
        return event

    gateway, link = _gateway(reply=reply)
    gateway.account.balance()
    with pytest.raises(ValueError):
        gateway.market.symbol_specs({"X"})
    gateway.orders.cancel_order(5)
    assert [type(m).__name__ for m in link.sent] == ["ProtoOATraderReq", "ProtoOASymbolsListReq", "ProtoOACancelOrderReq"]
    assert {m.ctidTraderAccountId for m in link.sent} == {CTID}


def test_open_builds_a_connection_from_the_settings_and_binds_the_account(monkeypatch):
    built = {}

    class _FakeConnection:
        def __init__(self, **kwargs):
            built.update(kwargs)

    monkeypatch.setattr(gateway_module, "Connection", _FakeConnection)
    gateway = Gateway.open(account_id=CTID, strategies=("combo",), timeframes=("H1",), environment="demo", host="h", port=5035, heartbeat_seconds=10, token_file="t.json",
                           oauth_token_url="http://oauth", client_id="id", client_secret="secret")
    assert built == {"host": "h", "port": 5035, "heartbeat_seconds": 10, "token_file": "t.json", "oauth_token_url": "http://oauth",
                     "client_id": "id", "client_secret": "secret"}
    assert isinstance(gateway._link, _FakeConnection) and gateway.account._ctid == CTID and gateway.events._strategies == ("combo",)


# ----------------------------------------------------------------------------------------------
# Vòng đời
# ----------------------------------------------------------------------------------------------

def test_open_derives_the_host_from_the_environment_unless_a_host_is_given(monkeypatch):
    built = []

    class _FakeConnection:
        def __init__(self, **kwargs):
            built.append(kwargs["host"])

    monkeypatch.setattr(gateway_module, "Connection", _FakeConnection)
    settings = dict(account_id=CTID, strategies=(), timeframes=(), port=5035, heartbeat_seconds=10, token_file="t", oauth_token_url="u", client_id="i", client_secret="s")
    Gateway.open(environment="demo", **settings)
    Gateway.open(environment="LIVE", **settings)
    Gateway.open(environment="live", host="custom.test", **settings)
    assert built == ["demo.ctraderapi.com", "live.ctraderapi.com", "custom.test"]
    with pytest.raises(ValueError, match="environment"):
        Gateway.open(environment="nonsense", **settings)


def test_the_gateway_holds_its_own_symbol_book_and_has_no_platform_error_that_stops_the_run():
    from engine.platform_interaction.transaction_spec import SymbolConverter
    gateway, _ = _gateway()
    assert isinstance(gateway.converter, SymbolConverter)
    assert gateway_module.FATAL_ERRORS == () and gateway_module.WEDGED_ERRORS == ()  # cTrader không có kiểu lỗi buộc dừng hẳn hay thoát process


def test_connect_keep_alive_and_close_go_straight_to_the_link():
    gateway, link = _gateway()
    gateway.connect()
    gateway.keep_alive()
    gateway.close()
    assert link.calls == ["connect", "heartbeat", "close"]


def test_sign_in_refreshes_a_token_that_is_about_to_expire_then_authenticates():
    gateway, link = _gateway()
    gateway.sign_in()
    assert link.calls == ["refresh_if_expiring", f"authenticate:{CTID}"]


def test_sign_in_loads_the_account_facts_once_and_hands_the_deposit_asset_to_the_market():
    gateway, link = _gateway()
    gateway.sign_in()
    assert [type(m).__name__ for m in link.sent] == ["ProtoOATraderReq"]  # tiền gốc + loại tài khoản: hỏi một lần ngay sau khi vào được
    assert (gateway.account.get_deposit_asset_id(), gateway.account.get_account_type()) == (18, "HEDGED")
    assert gateway.market._deposit_asset_id == 18  # Market nhận tiền gốc như một con số để tính lỗ trên mỗi đơn vị khối lượng


def test_sign_in_refreshes_and_retries_exactly_once_after_an_auth_error():
    gateway, link = _gateway()
    link.auth_failures = 1
    gateway.sign_in()
    assert link.calls == ["refresh_if_expiring", f"authenticate:{CTID}", "refresh", f"authenticate:{CTID}"]


def test_sign_in_gives_up_when_the_second_auth_also_fails():
    gateway, link = _gateway()
    link.auth_failures = 2
    with pytest.raises(AuthError):
        gateway.sign_in()
    assert link.calls.count(f"authenticate:{CTID}") == 2 and link.calls.count("refresh") == 1


def test_the_events_point_reads_what_the_link_received_and_drops_the_price_ticks():
    spot = messages.ProtoOASpotEvent()
    execution = messages.ProtoOAExecutionEvent()
    execution.executionType = model_messages.ProtoOAExecutionType.ORDER_CANCELLED
    gateway, _ = _gateway(inbox=[incoming(spot), incoming(execution)])
    assert type(gateway.events.next()).__name__ == "ExecutionEvent"  # tin giá đứng trước bị bỏ ngay trong hộp thư
    assert gateway.events.next() is None


# ----------------------------------------------------------------------------------------------
# Cấu trúc của nhóm: mỗi file một việc, đúng chiều phụ thuộc, không dính file logic
# ----------------------------------------------------------------------------------------------

# file nào được import file nào TRONG nhóm (không vòng tròn, đáy là data_types.py, đỉnh là connector.py)
_INTRA_PACKAGE = {
    "data_types": set(),
    "event_transformation": {"data_types"},
    "account_status": {"event_transformation", "data_types"},
    "transaction_spec": {"event_transformation", "data_types"},
    "order_preparation": {"event_transformation", "data_types"},
    "connector": {"account_status", "data_types", "event_transformation", "transaction_spec", "order_preparation"},
}
_FORBIDDEN_TOP_LEVEL = {"main", "configuration", "redis", "sqlite3", "yaml"}


def _modules():
    return sorted(name[:-3] for name in os.listdir(_PACKAGE_DIR) if name.endswith(".py") and name != "__init__.py")


def _imports(name):
    tree = ast.parse(open(os.path.join(_PACKAGE_DIR, name + ".py"), encoding="utf-8").read())
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            found.append(node.module)
    return found


def test_the_group_has_exactly_the_agreed_files():
    assert _modules() == sorted(_INTRA_PACKAGE)


@pytest.mark.parametrize("name", sorted(_INTRA_PACKAGE))
def test_a_file_only_imports_what_its_job_allows(name):
    package = "engine.platform_interaction."
    inside, outside_oe, forbidden = set(), set(), set()
    for module in _imports(name):
        if module.startswith(package):
            inside.add(module[len(package):])
        elif module.startswith("engine."):
            outside_oe.add(module)
        elif module.split(".")[0] in _FORBIDDEN_TOP_LEVEL:
            forbidden.add(module)
    assert inside <= _INTRA_PACKAGE[name], f"{name}.py import nhầm file cùng nhóm: {inside - _INTRA_PACKAGE[name]}"
    assert outside_oe <= ({"engine.record.log"} if name in ("connector", "transaction_spec") else set()), f"{name}.py import file ngoài nhóm: {outside_oe}"
    assert forbidden == set()


@pytest.mark.parametrize("name", sorted(_INTRA_PACKAGE))
def test_every_file_states_its_single_job_and_what_it_does_not_do(name):
    docstring = ast.get_docstring(ast.parse(open(os.path.join(_PACKAGE_DIR, name + ".py"), encoding="utf-8").read()))
    assert "Việc duy nhất:" in docstring and "Không làm:" in docstring


@pytest.mark.parametrize("name", sorted(_INTRA_PACKAGE))
def test_every_file_imports_on_its_own_with_only_src_on_the_path(name, tmp_path):
    # Không có __init__.py: mỗi file tự đặt thư mục protobuf vào sys.path. Chạy trong tiến trình sạch, chỉ có src/ trên đường dẫn.
    code = f"import sys; sys.path[:0] = {oe_paths.PYTHON_PATH!r}; import engine.platform_interaction.{name}"
    result = subprocess.run([sys.executable, "-B", "-I", "-c", code], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_the_gateway_docstring_lists_every_file_of_the_group():
    docstring = ast.get_docstring(ast.parse(open(os.path.join(_PACKAGE_DIR, "connector.py"), encoding="utf-8").read()))
    assert [name for name in _INTRA_PACKAGE if f"{name}.py" not in docstring] == []


# ----------------------------------------------------------------------------------------------
# Ranh giới việc giữa các file: mỗi việc chỉ có một chủ
# ----------------------------------------------------------------------------------------------

def _source(name):
    return open(os.path.join(_PACKAGE_DIR, name + ".py"), encoding="utf-8").read()


def test_only_the_gateway_waits_for_replies_and_paces_requests():
    # gửi-chờ-khớp-báo lỗi và giới hạn tốc độ là việc của cổng; account / market / orders chỉ gọi ask / ask_order
    for name in ("account_status", "transaction_spec", "order_preparation"):
        text = _source(name)
        assert "time.sleep" not in text, f"{name}.py tự giãn cách request"
        assert "_link.wait_for(" not in text.replace("self._link.wait_for(\n                messages.ProtoOASpotEvent", "")  # trừ lần chờ tin giá đầu tiên (thông báo, không phải phản hồi)
        assert "_link.send(" not in text.replace("self._link.send(subscribe_req)", "")  # trừ đăng ký nhận giá (không có phản hồi để chờ)


def test_only_the_translator_reads_the_wire_into_plain_data():
    # dịch dạng dây -> dữ liệu thuần là việc của event_transformation.py: các file khác không tự dựng dataclass dữ liệu từ protobuf
    for name in ("account_status", "transaction_spec", "order_preparation"):
        text = _source(name)
        for constructor in ("SymbolSpec(", "SentOrder(", "PositionData(", "OrderData(", "AccountSnapshot(", "Holiday(", "OrderErrorEvent(", "RequestErrorEvent("):
            assert constructor not in text, f"{name}.py tự dịch dạng dây: {constructor}"
        assert ".errorCode" not in text and ".description" not in text, f"{name}.py tự đọc mã/mô tả lỗi (dùng error_of)"


def test_the_price_scale_is_applied_in_one_place():
    for name in ("account_status", "transaction_spec", "order_preparation", "event_transformation", "connector"):
        assert "PRICE_SCALE" not in _source(name), f"{name}.py tự đổi thang giá (dùng price_from_wire / price_to_wire)"


def test_the_symbol_book_does_not_hold_the_link():
    tree = ast.parse(_source("transaction_spec"))
    book = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "SymbolConverter")
    used = {node.id for node in ast.walk(book) if isinstance(node, ast.Name)} | {node.attr for node in ast.walk(book) if isinstance(node, ast.Attribute)}
    assert not {"Market", "_link", "_market", "_ctid"} & used  # lớp sổ quy cách không biết đường truyền hay Market (chỉ so tên trong code, không tính docstring)


def test_display_names_are_not_platform_data():
    for name in _INTRA_PACKAGE:
        assert "de_name" not in _source(name), f"{name}.py còn nhắc de_name"
