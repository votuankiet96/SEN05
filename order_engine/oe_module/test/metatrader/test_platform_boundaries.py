"""Ranh giới của nhóm engine/platform_interaction/ của nhánh MetaTrader: mỗi file một việc, đúng chiều phụ thuộc, chỉ cổng chạm SDK, không dính file logic.

Bản tương đương của phần "Cấu trúc của nhóm" trong test/ctrader/test_platform_ctrader_connector.py. Chỉ đọc mã nguồn (không nạp lõi), nên chạy được cả khi lõi chưa ghép được với nhánh này.
Khác bản cTrader (ghi rõ để không bị nhầm là sót): MT5 hiện cho BỐN file ghi log (cổng, bộ dịch kiêm hộp thư, đặt lệnh, quy cách; cTrader chỉ hai) và cổng được nhập cả data_types.
Hai điểm đó là hiện trạng của nhánh; test khoá không cho mở rộng thêm."""

import ast
import os
import subprocess
import sys

import oe_paths
import pytest

_PACKAGE_DIR = os.path.join(oe_paths.BRANCH_DIR, "engine", "platform_interaction")
_GATEWAY = "connector"

# file nào được import file nào TRONG nhóm (không vòng tròn, đáy là data_types.py, đỉnh là cổng)
_INTRA_PACKAGE = {
    "data_types": set(),
    "event_transformation": {"data_types"},
    "account_status": {"event_transformation", "data_types"},
    "transaction_spec": {"event_transformation", "data_types"},
    "order_preparation": {"event_transformation", "data_types"},
    _GATEWAY: {"account_status", "data_types", "event_transformation", "order_preparation", "transaction_spec"},
}
_MAY_LOG = {_GATEWAY, "event_transformation", "order_preparation", "transaction_spec"}  # được nhập engine.record.log; file khác thì không
_FORBIDDEN_TOP_LEVEL = {"main", "configuration", "redis", "sqlite3", "yaml"}
_DATA_CONSTRUCTORS = ("SymbolSpec(", "SentOrder(", "PositionData(", "OrderData(", "AccountSnapshot(", "Deal(", "TraderInfo(", "OrderHistory(", "Quote(", "CloseDetail(")


def _source(name):
    return open(os.path.join(_PACKAGE_DIR, name + ".py"), encoding="utf-8").read()


def _modules():
    return sorted(name[:-3] for name in os.listdir(_PACKAGE_DIR) if name.endswith(".py") and name != "__init__.py")


def _imports(name):
    found = []
    for node in ast.walk(ast.parse(_source(name))):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "engine.platform_interaction":
                found += [f"engine.platform_interaction.{alias.name}" for alias in node.names]
            else:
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
    assert outside_oe <= ({"engine.record.log"} if name in _MAY_LOG else set()), f"{name}.py import file ngoài nhóm: {outside_oe}"
    assert forbidden == set()


@pytest.mark.parametrize("name", sorted(_INTRA_PACKAGE))
def test_every_file_states_its_single_job_and_what_it_does_not_do(name):
    docstring = ast.get_docstring(ast.parse(_source(name)))
    assert "Việc duy nhất:" in docstring and "Không làm:" in docstring


@pytest.mark.parametrize("name", sorted(_INTRA_PACKAGE))
def test_every_file_imports_on_its_own_with_only_src_on_the_path(name, tmp_path):
    # Không có __init__.py: mỗi file phải tự nạp được trong tiến trình sạch, chỉ có src/ trên đường dẫn (thiếu gói pmt5api của máy này thì bỏ qua, không tính là lỗi ranh giới).
    code = f"import sys; sys.path[:0] = {oe_paths.PYTHON_PATH!r}; import engine.platform_interaction.{name}"
    result = subprocess.run([sys.executable, "-B", "-I", "-c", code], cwd=tmp_path, capture_output=True, text=True)
    if result.returncode != 0 and "pmt5api" in result.stderr:
        pytest.skip("gói pmt5api không có trong trình thông dịch đang chạy test")
    assert result.returncode == 0, result.stderr


def test_the_gateway_docstring_lists_every_file_of_the_group():
    docstring = ast.get_docstring(ast.parse(_source(_GATEWAY)))
    assert [name for name in _INTRA_PACKAGE if f"{name}.py" not in docstring] == []


# ----------------------------------------------------------------------------------------------
# Ranh giới việc giữa các file: mỗi việc chỉ có một chủ
# ----------------------------------------------------------------------------------------------

def test_only_the_gateway_touches_the_sdk():
    # gọi pmt5api (và mọi cơ chế chạy lời gọi có hạn chót) là việc của cổng; các file còn lại chỉ nhận dữ liệu qua cổng
    for name in _INTRA_PACKAGE:
        sdk = {module for module in _imports(name) if module.split(".")[0] == "pmt5api"}
        assert (sdk == set()) if name != _GATEWAY else True, f"{name}.py tự nhập pmt5api: {sdk}"


def test_only_the_translator_builds_plain_data_from_the_sdk():
    # dịch dữ liệu pmt5api -> dữ liệu thuần là việc của event_transformation.py: các file khác không tự dựng dataclass dữ liệu
    for name in ("account_status", "transaction_spec", "order_preparation"):
        text = _source(name)
        for constructor in _DATA_CONSTRUCTORS:
            assert constructor not in text, f"{name}.py tự dịch dữ liệu của SDK: {constructor}"


def test_the_symbol_book_does_not_hold_the_link():
    tree = ast.parse(_source("transaction_spec"))
    book = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "SymbolConverter")
    used = {node.id for node in ast.walk(book) if isinstance(node, ast.Name)} | {node.attr for node in ast.walk(book) if isinstance(node, ast.Attribute)}
    assert not {"Market", "_link", "_client"} & used  # lớp sổ quy cách không biết đường truyền hay Market (chỉ so tên trong code, không tính docstring)


def test_the_account_and_order_files_never_sleep():
    # chờ và giãn cách là việc của cổng; account / market / orders không tự ngủ
    for name in ("account_status", "transaction_spec", "order_preparation"):
        assert "time.sleep" not in _source(name), f"{name}.py tự ngủ"
