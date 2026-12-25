"""Từ một yêu cầu của trang cấu hình ra MỘT thay đổi (cụm ghi, cụm xoá), bản xem trước của nó và bản đảo ngược. Không đọc hay ghi Redis: người gọi đưa ảnh chụp cụm vào và ghi bằng ``configuration.apply_change_set``.
Chỉ tạo ra cụm TRIGGER, MODULE, DEPLOY; mọi lựa chọn phải nằm trong ``catalog`` và ``GLOBAL:CANDLES``; luật của config là của ``configuration.parse_plan``."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from de.src import configuration
from de.src.admin import catalog
from de.src.util import module_token

Clusters = dict[str, dict[str, str]]
DEPLOY_FIELDS = ("order_type", "atr_period", "max_shift_bars", "trend_wait_seconds")
VALIDITY_FIELDS = ("validity_seconds", "validity_bars")
RUNNING, NOT_RUNNING, UNKNOWN = "running", "not running", "unknown"


@dataclass(frozen=True)
class Change:
    action: str
    put: Clusters = field(default_factory=dict)
    remove: tuple[str, ...] = ()


def _public(fields: Mapping[str, str]) -> dict[str, str]:
    return {key: value for key, value in fields.items() if not key.startswith("_")}


def choices(clusters: Clusters) -> dict[str, Any]:
    """Danh sách cho chọn: symbol và khung từ ``GLOBAL:CANDLES``, loại lệnh từ ``GLOBAL:OUTPUT``, chiến lược và loại trend từ mã."""
    candles, output = clusters["GLOBAL:CANDLES"], clusters["GLOBAL:OUTPUT"]
    return {
        "symbols": list(configuration.decode_value(candles["symbols"])),
        "timeframes": list(configuration.decode_value(candles["timeframes"])),
        "order_types": list(configuration.decode_value(output["order_types"])),
        "strategies": catalog.strategies(),
        "trend_types": catalog.trend_types(),
    }


def _one_of(value: Any, allowed: list[str] | dict[str, Any], what: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"{what}: '{value}' is not one of {', '.join(allowed)}")
    return value


def _number(value: Any, what: str) -> int | float:
    number = configuration.decode_value(value.strip()) if isinstance(value, str) and value.strip() else value
    if isinstance(number, bool) or not isinstance(number, int | float) or not math.isfinite(number) or number < 0:
        raise ValueError(f"{what}: enter a number (got '{'' if value is None else value}')")
    return number


def _numbers(given: Any, expected: list[dict[str, Any]], what: str) -> dict[str, int | float]:
    names = [item["name"] for item in expected]
    if not isinstance(given, dict) or set(given) - set(names):
        raise ValueError(f"{what}: the parameters are {', '.join(names)}")
    return {name: _number(given.get(name), f"{what} {name}") for name in names}


def _encoded(fields: Mapping[str, Any]) -> dict[str, str]:
    return {key: configuration.encode_value(value) for key, value in fields.items()}


def _deploy_label(clusters: Clusters, value: Any) -> str:
    return _one_of(value, [label for label in clusters if label.startswith("DEPLOY:")], "deploy")


def _save(clusters: Clusters, request: Mapping[str, Any]) -> Change:
    """Thêm (``add``) hoặc sửa (``edit``) một lần triển khai: TRIGGER, DEPLOY, MODULE mới hoặc đổi, và MODULE cũ không còn ai dùng."""
    available = choices(clusters)
    editing = request["action"] == "edit"
    if editing:
        cluster_id = _deploy_label(clusters, request.get("deploy_label")).partition(":")[2]
        old_trigger, old_deploy = clusters[f"TRIGGER:{cluster_id}"], clusters[f"DEPLOY:{cluster_id}"]
        _, symbol, frame = cluster_id.split("_")
        strategy = str(configuration.decode_value(old_trigger["type"]))
        _one_of(strategy, available["strategies"], "strategy")
    else:
        strategy = _one_of(request.get("strategy"), available["strategies"], "strategy")
        symbol = _one_of(request.get("symbol"), available["symbols"], "symbol")
        frame = _one_of(request.get("timeframe"), available["timeframes"], "timeframe")
        cluster_id = f"{module_token(strategy)}_{symbol}_{frame}"
        if f"DEPLOY:{cluster_id}" in clusters or f"TRIGGER:{cluster_id}" in clusters:
            raise ValueError(f"{cluster_id} already exists: edit it instead")
        old_trigger, old_deploy = {}, {}
    spec = available["strategies"][strategy]
    trigger = {
        "type": strategy, "file": spec["file"], "rev": configuration.decode_value(old_trigger.get("rev", "1")),
        **_numbers(request.get("params"), spec["params"], strategy),
    }
    put: Clusters = {f"TRIGGER:{cluster_id}": _encoded(trigger)}

    trends = request.get("trends")
    if not isinstance(trends, list) or not trends:
        raise ValueError("choose at least one trend")
    references: list[str] = []
    for item in trends:
        if not isinstance(item, dict):
            raise TypeError("each trend needs a type, a time frame and its parameters")
        kind = _one_of(item.get("type"), available["trend_types"], "trend type")
        trend_frame = _one_of(item.get("timeframe"), available["timeframes"], "trend time frame")
        params = _numbers(item.get("params"), available["trend_types"][kind], kind)
        name = catalog.trend_name(kind, params)
        label = f"MODULE:{module_token(name)}_{symbol}_{trend_frame}"
        if label in put or f"MODULE:{label.partition(':')[2]}" in references:
            raise ValueError(f"trend {name} on {trend_frame} is listed twice")
        references.append(label)
        rev = configuration.decode_value(clusters[label]["rev"]) if label in clusters else 1
        put[label] = _encoded({"name": name, "type": kind, "rev": rev, **params})

    given = request.get("deploy")
    if not isinstance(given, dict) or set(given) - {*DEPLOY_FIELDS, *VALIDITY_FIELDS}:
        raise ValueError(f"the deploy fields are {', '.join((*DEPLOY_FIELDS, *VALIDITY_FIELDS))}")
    validity = [name for name in VALIDITY_FIELDS if str(given.get(name) or "").strip()]
    if len(validity) != 1:
        raise ValueError("enter exactly one of validity_seconds and validity_bars")
    deploy = {
        "enabled": configuration.decode_value(old_deploy["enabled"]) if editing else True,
        "trigger": f"TRIGGER:{cluster_id}",
        "trends": references,
        "order_type": _one_of(given.get("order_type"), available["order_types"], "order type"),
        **{name: _number(given.get(name), name) for name in (*DEPLOY_FIELDS[1:], validity[0])},
    }
    put[f"DEPLOY:{cluster_id}"] = _encoded(deploy)
    put = {label: fields for label, fields in put.items() if _public(clusters.get(label, {})) != fields}  # cụm không đổi giữ nguyên _changed_at
    if not put:
        raise ValueError("nothing changes")
    remove: tuple[str, ...] = ()
    if editing:
        before = configuration.decode_value(old_deploy["trends"])
        remove = tuple(sorted(configuration.orphaned_modules({**clusters, **put}, before)))
    return Change(request["action"], put, remove)


def build(clusters: Clusters, request: Mapping[str, Any]) -> Change:
    action = request.get("action")
    if action in ("add", "edit"):
        return _save(clusters, request)
    if action in ("enable", "disable"):
        label = _deploy_label(clusters, request.get("deploy_label"))
        fields = {**_public(clusters[label]), "enabled": configuration.encode_value(action == "enable")}
        if fields == _public(clusters[label]):
            raise ValueError("nothing changes")
        return Change(action, {label: fields})
    if action == "remove":
        label = _deploy_label(clusters, request.get("deploy_label"))
        return Change(action, {}, tuple(sorted(configuration.removal_set(clusters, [label]))))
    raise ValueError(f"unknown action '{action}'")


def inverse(before: Clusters, change: Change) -> Change:
    """Thay đổi đảo ngược ``change`` đã áp lên ảnh ``before``: trả cụm đã sửa hay xoá về như cũ, xoá cụm nó đã tạo."""
    put = {label: _public(before[label]) for label in (*change.put, *change.remove) if label in before}
    return Change("undo", put, tuple(sorted(label for label in change.put if label not in before)))


def _merged(clusters: Clusters, change: Change) -> Clusters:
    merged = {label: fields for label, fields in clusters.items() if label not in change.remove}
    merged.update(change.put)
    return merged


def _needs(clusters: Clusters, deploy: str) -> list[str]:
    """Tên các runner mà một DEPLOY cần: chiến lược và từng yếu tố trend."""
    fields = clusters[deploy]
    trigger = clusters[f"TRIGGER:{deploy.partition(':')[2]}"]
    return [str(configuration.decode_value(trigger["type"])), *(str(configuration.decode_value(clusters[ref]["name"])) for ref in configuration.decode_value(fields["trends"]))]


def preview(clusters: Clusters, servers: dict[str, dict[str, Any]], change: Change, runner_state: Callable[[str], str]) -> dict[str, Any]:
    """Kiểm trọn kết quả (``parse_plan``) và nói điều sẽ xảy ra: cụm đổi, mọi DEPLOY bị ảnh hưởng, runner chưa chạy, nến bị bỏ qua (D1(a)), lệnh đang mở. Không đạt thì raise."""
    merged = _merged(clusters, change)
    configuration.parse_plan(configuration.clusters_to_doc(merged), servers)
    rows = []
    for label in sorted({*change.put, *change.remove}):
        old, new = _public(clusters.get(label, {})), change.put.get(label, {})
        status = "removed" if label in change.remove else "changed" if label in clusters else "created"
        rows.append({"label": label, "status": status, "fields": [[key, old.get(key), new.get(key)] for key in sorted({*old, *new}) if old.get(key) != new.get(key)]})

    affected, turned_off = [], []
    for label, fields in merged.items():
        if not label.startswith("DEPLOY:"):
            continue
        touched = label in change.put or f"TRIGGER:{label.partition(':')[2]}" in change.put or any(ref in change.put for ref in configuration.decode_value(fields["trends"]))
        if not touched:
            continue
        if configuration.decode_value(fields["enabled"]) is True:
            affected.append(label)
        else:
            turned_off.append(label)
    stopping = bool(turned_off) or any(label.startswith("DEPLOY:") for label in change.remove)

    notes: list[str] = []
    if affected:
        notes.append(f"Affected: {', '.join(sorted(affected))}. Each of them skips signals of bars that closed before you confirm.")
    states = {name: runner_state(name) for label in affected for name in _needs(merged, label)}
    for label in sorted(affected):
        for name in _needs(merged, label):
            if states[name] == NOT_RUNNING:
                notes.append(f"{label}: runner '{name}' is NOT running, so it gives NO signals until that runner starts (run_de.sh, Start DE).")
            elif states[name] == UNKNOWN:
                notes.append(f"{label}: the state of runner '{name}' is UNKNOWN; if it does not run, there are NO signals until it starts.")
    if stopping:
        notes.append(configuration.OPEN_POSITION_WARNING)
    return {"action": change.action, "clusters": rows, "affected": sorted(affected), "notes": notes, "open_position": stopping}
