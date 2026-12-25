"""Những gì trang cấu hình được cho chọn, đọc từ MÃ (không có danh sách thứ hai): chiến lược là file trong de_module/ khai ``STRATEGY_TYPE``; loại trend là các hàm ``bias_<loại>`` của trend.py."""

from __future__ import annotations

import importlib
import inspect
from pathlib import Path
from typing import Any

from de.src.de_module import trend

BIAS_PREFIX = "bias_"


def _parameters(function: Any, defaults: dict[str, Any]) -> list[dict[str, Any]]:
    """Tham số của hàm tính (bỏ bảng nến đầu tiên), kèm giá trị khai sẵn (``None`` = phải nhập)."""
    return [{"name": name, "default": defaults.get(name)} for name in list(inspect.signature(function).parameters)[1:]]


def strategies() -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for path in sorted(Path(trend.__file__).parent.glob("*.py")):
        module = importlib.import_module(f"{trend.__name__.rpartition('.')[0]}.{path.stem}")
        kind = getattr(module, "STRATEGY_TYPE", None)
        if kind:
            found[kind] = {"file": path.stem, "params": _parameters(module.detect, module.DEFAULTS), "deploy": dict(module.DEPLOY_DEFAULTS)}
    return found


def trend_types() -> dict[str, list[dict[str, Any]]]:
    return {
        name.removeprefix(BIAS_PREFIX): _parameters(function, trend.TREND_DEFAULTS.get(name.removeprefix(BIAS_PREFIX), {}))
        for name, function in sorted(vars(trend).items())
        if name.startswith(BIAS_PREFIX) and callable(function)
    }


def trend_name(kind: str, params: dict[str, Any]) -> str:
    """Tên module trend (cũng là tên runner), suy ra chứ không gõ: ``macd``; loại chỉ có MỘT tham số thì kèm giá trị của nó (``sma20``, ``break20``)."""
    return f"{kind}{next(iter(params.values()))}" if len(params) == 1 else kind
