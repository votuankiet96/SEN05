"""Lõi chung (core_engine) không được nói tiếng riêng của một nền tảng.

Thước đo của việc gộp lõi: số định danh TRONG CODE (tên biến, hàm, lớp, thuộc tính, tham số, từ khoá gọi hàm, tên import; KHÔNG tính comment, docstring hay chuỗi chữ) của core_engine mang từ riêng của
cTrader hay MT5. Test khoá mốc bằng đúng số đo hiện tại: mốc tăng = lõi nhiễm thêm tiếng riêng; mốc giảm = phải hạ con số ở bảng dưới cho khớp (ratchet — mỗi lát gộp lõi hạ mốc cùng lúc với code).
Từ có mốc 0 là luật cứng: lõi không được biết protobuf của cTrader, cũng không được biết magic/login/SDK của MT5. Đích cuối: mọi mốc về 0.
Chỉ đọc mã nguồn (không nạp lõi), nên chạy được với mọi nhánh."""

import ast
import os
import re

import oe_paths

# từ -> (biểu thức khớp tên định danh, mốc hiện tại). `pip` không tính "pipeline" của Redis.
_PLATFORM_WORDS = {
    # đã bằng 0: luật cứng
    "ctid (cTrader)": (r"ctid", 0),
    "ctrader (tên nền tảng)": (r"ctrader", 0),
    "symbol_id (cTrader)": (r"symbol_?id", 0),
    "VOLUME_SCALE (cTrader)": (r"volume_scale", 0),
    "money_scale / money_digits (cTrader)": (r"money_scale|money_digits", 0),
    "pip / pips (cTrader)": (r"pip(?!e)", 0),
    "hàm đọc nhãn lệnh (cTrader)": (r"^(match_label|leg_from_label|timeframe_from_label|label_in_family|_label_parts|_LEG_SUFFIX|family_label|label_bases)$", 0),
    "protobuf (cTrader)": (r"protooa|_pb2", 0),
    "magic (MT5)": (r"magic", 0),
    "login (MT5)": (r"login", 0),
    "mt5 / mtapi (MT5)": (r"mt5|mtapi|pmt5", 0),
}


def _identifiers(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            yield node.id
        elif isinstance(node, ast.Attribute):
            yield node.attr
        elif isinstance(node, ast.arg):
            yield node.arg
        elif isinstance(node, ast.keyword) and node.arg:
            yield node.arg
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node.name
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                yield node.module.split(".")[-1]
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".")[-1]


def _measure():
    counts = {word: 0 for word in _PLATFORM_WORDS}
    where = {word: {} for word in _PLATFORM_WORDS}
    for root, _, files in os.walk(oe_paths.CORE_DIR):
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = os.path.join(root, name)
            relative = os.path.relpath(path, oe_paths.CORE_DIR).replace(os.sep, "/")
            for identifier in _identifiers(ast.parse(open(path, encoding="utf-8").read())):
                for word, (pattern, _) in _PLATFORM_WORDS.items():
                    if re.search(pattern, identifier, re.IGNORECASE):
                        counts[word] += 1
                        where[word][relative] = where[word].get(relative, 0) + 1
    return counts, where


def test_the_core_speaks_no_more_platform_words_than_the_agreed_milestone():
    counts, where = _measure()
    wrong = []
    for word, (_, milestone) in _PLATFORM_WORDS.items():
        if counts[word] > milestone:
            wrong.append(f"{word}: {counts[word]} > mốc {milestone} — lõi nhiễm thêm tiếng riêng của nền tảng ({where[word]})")
        elif counts[word] < milestone:
            wrong.append(f"{word}: {counts[word]} < mốc {milestone} — đã giảm, hạ mốc ở _PLATFORM_WORDS xuống {counts[word]}")
    assert not wrong, "\n".join(wrong)


def test_a_word_that_reached_zero_is_a_hard_rule_and_the_end_state_is_all_zero():
    counts, _ = _measure()
    zero_rules = [word for word, (_, milestone) in _PLATFORM_WORDS.items() if milestone == 0]
    assert zero_rules, "phải có ít nhất các từ của nền tảng kia (protobuf / magic / login / mt5) làm luật cứng"
    assert all(counts[word] == 0 for word in zero_rules)


# --------------------------------------------------------------------------------------------------
# Vai trò của hai file: configuration.py = THÔNG SỐ; main.py = điểm vào + điều phối
# --------------------------------------------------------------------------------------------------

def _top_level_engine_imports(path):
    names = set()
    for node in ast.parse(open(path, encoding="utf-8").read()).body:
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("engine"):
            names.add(node.module)
        elif isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names if alias.name.startswith("engine"))
    return names


def _function_names(path):
    return {node.name for node in ast.parse(open(path, encoding="utf-8").read()).body if isinstance(node, ast.FunctionDef)}


def test_configuration_holds_the_settings_only_and_imports_no_logic_file_of_the_engine():
    # chỉ được nhập điểm chạm Redis và log: nhờ vậy de_signal / state_redis nhập configuration mà không có vòng nhập, không cần nhập trễ ở đâu cả
    assert _top_level_engine_imports(os.path.join(oe_paths.CORE_DIR, "configuration.py")) <= {"engine.redis_connector", "engine.record.log"}


def test_main_holds_the_orchestration_and_configuration_does_not():
    orchestration = {"run", "print_channels", "_run_once", "_loop", "_open_state", "_new_gateway", "_startup_complete", "_open_session"}
    assert orchestration | {"main"} <= _function_names(os.path.join(oe_paths.CORE_DIR, "main.py"))
    assert not orchestration & _function_names(os.path.join(oe_paths.CORE_DIR, "configuration.py"))
