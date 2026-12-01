"""Hợp đồng giữa lõi chung và hai nhánh nền tảng — đo khoảng cách thật, không đoán.

Ba phép đo (đều chỉ đọc mã nguồn bằng AST, không nạp lõi nên chạy được với mọi nhánh):
  1. IMPORT: mọi tên lõi nhập từ engine.platform_interaction.* — nhánh cTrader phải có đủ; nhánh MT5 thiếu đúng các tên trong _MT5_MISSING_IMPORTS.
  2. LỜI GỌI: mọi hàm lõi gọi trên cổng và sổ quy cách (gateway.*, converter.*, Gateway.open) — cùng chữ ký ở cả hai nhánh, trừ _DIFFERENT_SIGNATURE (chữ ký khác nhau)
     và _ONLY_CTRADER (MT5 chưa có hàm đó).
  3. DỮ LIỆU: các lớp dữ liệu đã giống nhau giữa hai nhánh không được trôi lệch.
Các tập hằng số bên dưới là khoảng cách còn lại giữa hai nhánh (sau khi gộp lõi chỉ còn `Gateway.open`, khác theo thiết kế). Test khoá bằng đúng số đo: khoảng cách rộng thêm hay hẹp bớt mà chưa sửa bảng
đều báo lỗi — một hàm lõi gọi mà nhánh nào đó không có, hoặc có với chữ ký khác, thì không còn chạy được trên nhánh đó."""

import ast
import os

import oe_paths

_SRC_ROOT = os.path.dirname(oe_paths.CORE_DIR)  # .../src

_MT5_MISSING_IMPORTS: set = set()  # tên lõi nhập mà nhánh MT5 không có: rỗng — lõi chỉ nhập những tên cả hai nhánh đều có
_DIFFERENT_SIGNATURE = {"open"}  # `Gateway.open` khác nhau theo thiết kế: mỗi nền tảng tự khai thông số `platform:` của mình (lõi đưa nguyên, nền tảng kiểm)
_ONLY_CTRADER: set = set()  # hàm lõi gọi mà MT5 chưa có: rỗng
_ONLY_MT5: set = set()  # hàm lõi gọi mà cTrader không có: luôn rỗng (cTrader là chuẩn của lõi)
_CALL_ROOTS = {"gateway", "converter", "Gateway"}  # đối tượng mà lõi gọi vào lớp platform
_PLATFORM_CLASSES = ("Account", "Market", "Orders", "Events", "SymbolConverter", "Gateway")
# lớp dữ liệu dùng chung -> "types" (tên + kiểu từng trường phải giống hệt) | "names" (chỉ tên trường phải giống)
_SHARED_DATA_CLASSES = {"AccountSnapshot": "types", "CancelReply": "types", "CloseReply": "types", "OrderHistory": "types", "OrderReply": "types", "ExecutionEvent": "names"}


def _platform_dir(branch):
    return os.path.join(_SRC_ROOT, branch, "engine", "platform_interaction")


def _tree(path):
    return ast.parse(open(path, encoding="utf-8").read())


def _core_trees():
    for root, _, files in os.walk(oe_paths.CORE_DIR):
        for name in sorted(files):
            if name.endswith(".py"):
                yield _tree(os.path.join(root, name))


def _public_names(path):
    names = set()
    for node in _tree(path).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names |= {target.id for target in node.targets if isinstance(target, ast.Name)}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names |= {(alias.asname or alias.name).split(".")[0] for alias in node.names}
    return names


def _core_imports():
    needed = set()
    for tree in _core_trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("engine.platform_interaction."):
                needed |= {f"{node.module.split('.')[-1]}.{alias.name}" for alias in node.names}
    return needed


def _missing_imports(branch):
    missing = set()
    for item in _core_imports():
        module, name = item.split(".")
        path = os.path.join(_platform_dir(branch), module + ".py")
        if not os.path.exists(path) or name not in _public_names(path):
            missing.add(item)
    return missing


def _methods(branch):
    found = {}
    directory = _platform_dir(branch)
    for filename in sorted(os.listdir(directory)):
        if not filename.endswith(".py"):
            continue
        for node in _tree(os.path.join(directory, filename)).body:
            if isinstance(node, ast.ClassDef) and node.name in _PLATFORM_CLASSES:
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and not item.name.startswith("_"):
                        args = item.args
                        signature = tuple([a.arg for a in args.args if a.arg not in ("self", "cls")] + (["*"] if args.kwonlyargs else []) + [a.arg for a in args.kwonlyargs])
                        found.setdefault(item.name, {})[node.name] = signature
    return found


def _core_calls(known):
    used = set()
    for tree in _core_trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in known:
                root = node
                while isinstance(root, ast.Attribute):
                    root = root.value
                if isinstance(root, ast.Name) and root.id in _CALL_ROOTS:
                    used.add(node.attr)
    return used


def _call_gaps():
    ctrader, metatrader = _methods("ctrader"), _methods("metatrader")
    different, only_ctrader, only_mt5 = set(), set(), set()
    for name in _core_calls(set(ctrader) | set(metatrader)):
        c, m = ctrader.get(name), metatrader.get(name)
        if c and m:
            if not all(c[owner] == m[owner] for owner in c if owner in m):
                different.add(name)
        elif c:
            only_ctrader.add(name)
        else:
            only_mt5.add(name)
    return different, only_ctrader, only_mt5


def _data_class_fields(branch, class_name):
    for node in _tree(os.path.join(_platform_dir(branch), "data_types.py")).body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return [(item.target.id, ast.unparse(item.annotation)) for item in node.body if isinstance(item, ast.AnnAssign)]
    return None


def test_the_ctrader_branch_provides_everything_the_core_imports():
    assert _missing_imports("ctrader") == set()  # cTrader là chuẩn hiện tại của lõi


def test_the_mt5_branch_misses_exactly_the_agreed_imports():
    missing = _missing_imports("metatrader")
    assert missing == _MT5_MISSING_IMPORTS, f"thiếu thêm: {sorted(missing - _MT5_MISSING_IMPORTS)} | đã bổ sung (xoá khỏi bảng): {sorted(_MT5_MISSING_IMPORTS - missing)}"


def test_the_core_calls_the_platform_the_same_way_on_both_branches_except_the_agreed_gaps():
    different, only_ctrader, only_mt5 = _call_gaps()
    assert (different, only_ctrader, only_mt5) == (_DIFFERENT_SIGNATURE, _ONLY_CTRADER, _ONLY_MT5), (
        f"chữ ký khác: thêm {sorted(different - _DIFFERENT_SIGNATURE)} / bớt {sorted(_DIFFERENT_SIGNATURE - different)}; "
        f"chỉ cTrader có: thêm {sorted(only_ctrader - _ONLY_CTRADER)} / bớt {sorted(_ONLY_CTRADER - only_ctrader)}; chỉ MT5 có: {sorted(only_mt5)}")


def test_the_shared_data_classes_are_defined_the_same_in_both_branches():
    for class_name, mode in _SHARED_DATA_CLASSES.items():
        ctrader, metatrader = _data_class_fields("ctrader", class_name), _data_class_fields("metatrader", class_name)
        assert ctrader is not None and metatrader is not None, f"{class_name} phải có ở cả hai nhánh"
        if mode == "names":
            ctrader, metatrader = [name for name, _ in ctrader], [name for name, _ in metatrader]
        assert ctrader == metatrader, f"{class_name} trôi lệch giữa hai nhánh: cTrader {ctrader} / MT5 {metatrader}"
