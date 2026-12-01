"""Trade journal: sổ nhật ký giao dịch có cấu trúc (SQLite, state/<account>/journal.sqlite) để truy vấn và phân tích —
ghi trọn chuỗi tín hiệu -> quyết định -> lệnh -> khớp -> đóng, giữ vĩnh viễn.

Khác 2 nơi ghi còn lại:
- record/log.py: dòng chữ cho người dò lỗi, gồm cả trace kỹ thuật; xoay vòng ~60 MB mỗi account rồi mất.
- state_redis.py (sổ lệnh trên Redis): sổ VẬN HÀNH của engine (chống trùng, đối soát khi khởi động lại) — 1 dòng/lệnh, trạng thái ghi đè.
journal.sqlite KHÔNG được engine đọc lại để ra quyết định; xoá file này đi thì OE vẫn chạy y như cũ.

Nguyên tắc:
1. Không bao giờ cản giao dịch: mọi hàm công khai tự nuốt lỗi của chính nó (log WARNING JOURNAL_WRITE_FAILED), không raise.
2. Chỉ ghi những gì nơi gọi đưa vào; chỉ dùng log.py (ghi lỗi của chính nó) và kiểu dữ liệu thuần của platform_interaction/data_types.py.
   Một phép suy ra duy nhất là `close_reason` (nền tảng chỉ báo lý do khi biết; còn lại suy từ sổ) — cách suy ghi ở _close_reason().
3. Chưa configure() (chế độ --check/--close-all, test) -> mọi hàm không làm gì.
4. Thời gian: chuỗi ISO 8601 UTC có mili-giây ("2026-10-02T13:01:22.123Z"). Cột `*_at` = đồng hồ OE lúc ghi; cột `server_*_at`,
   `filled_at`, `closed_at` = đồng hồ của sàn (đã đổi sang epoch giây ở nền tảng).
5. Tiền theo tiền tệ tài khoản (số thực). `volume` = ĐƠN VỊ CỦA NỀN TẢNG (cTrader: 1/100 unit; MT5: lot), lõi không đổi nó. Trượt giá và khoảng đóng ghi bằng KHOẢNG GIÁ (đơn vị giá của mã), không phải pip/point.
   Schema 4 (tiếng trung lập cho mọi nền tảng); file nhật ký của schema cũ không dùng tiếp được — configure() đổi tên nó thành `<file>.v<N>` (giữ làm lưu trữ) rồi tạo file mới.

Bảng: signals (1 dòng/tín hiệu), orders (1 dòng/lệnh = 1 leg, tóm tắt cả đời lệnh), deals (1 dòng/lần khớp hoặc đóng trên server,
giữ nguyên số liệu server), events (dòng thời gian, chỉ thêm), snapshots (ảnh chụp tài khoản định kỳ). View `trades` = orders nối signals.
"""

import json
import logging
import os
import sqlite3
import time
from datetime import datetime, timezone
from functools import wraps
from typing import Any, Optional

from engine.platform_interaction.data_types import BUY, SELL, Deal, ExecutionEvent, SentOrder
from engine.record.log import log_event, safe_error

_LOGGER = logging.getLogger(__name__)

SCHEMA_VERSION = 4  # ghi vào PRAGMA user_version của file nhật ký; 3 = bỏ 4 cột og_* (2026-11-08); 4 = tiếng trung lập: khoảng giá thay cho pip, khối lượng theo đơn vị nền tảng, tiền số thực

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS signals (
        signal_key TEXT PRIMARY KEY,          -- khoá nhật ký: tên kênh Pub/Sub + ":" + giờ mở nến, vd L_CHANNEL_KNN_MACDBREAK_GER40_M45:2026-11-03T07:00:00Z (từ 2026-11-05; dòng cũ hơn: khoá HASH của DE L_DE_<STRATEGY>_<SYM>_<TF>:<stamp>)
        signal_id TEXT,                       -- clientOrderId do DE tạo = group_id của các leg (NULL nếu tin không có clientOrderId)
        strategy TEXT, symbol TEXT, timeframe TEXT, bartime TEXT,
        source TEXT,                          -- nguồn tín hiệu DE mà kênh nghe: raw | knn | breakout | zigzag | tstat | cloud
        side TEXT, order_type TEXT, entry_price REAL, atr REAL,
        valid_from TEXT, expires_at TEXT, comment TEXT,
        raw_json TEXT,                        -- nguyên message/HASH DE gửi
        received_at TEXT, delay_seconds REAL, -- delay = lúc OE nhận - valid_from (nến đóng)
        risk_percent REAL, risk_basis TEXT, ksl REAL, legs_ktp TEXT, max_concurrent_trades INTEGER,  -- config lúc đó
        exposure TEXT, open_groups INTEGER,   -- kết luận luật vị thế + số nhóm đang mở lúc xét
        decision TEXT, reason TEXT, decided_at TEXT,  -- placed | partial | rejected | skipped
        broker_symbol TEXT, balance REAL, risk_amount REAL, stop_loss REAL, sl_distance REAL,
        loss_per_volume REAL, raw_volume REAL, leg_volume REAL, legs INTEGER, expected_loss REAL, expected_profit REAL,
        digits INTEGER, min_volume REAL, max_volume REAL, step_volume REAL
    )""",
    "CREATE INDEX IF NOT EXISTS signals_signal_id ON signals (signal_id)",
    """CREATE TABLE IF NOT EXISTS orders (
        client_order_id TEXT PRIMARY KEY,
        signal_id TEXT, leg INTEGER, label TEXT,  -- label = dấu nền tảng gắn lên lệnh (PreparedOrder.tag)
        symbol TEXT, side TEXT, order_type TEXT,
        volume REAL,                          -- đơn vị của nền tảng
        entry_price REAL, stop_loss REAL, take_profit REAL, sl_distance REAL, tp_distance REAL,
        time_in_force TEXT, expires_at TEXT, risk_amount REAL, comment TEXT,
        status TEXT NOT NULL,                 -- SENDING ACCEPTED REJECTED FILLED CLOSED EXPIRED CANCELLED UNRESOLVED
        sent_at TEXT, order_id INTEGER, answered_at TEXT, server_accepted_at TEXT, response_ms REAL,
        error_code TEXT, error_description TEXT,
        position_id INTEGER, filled_at TEXT, fill_price REAL, trigger_price REAL, slippage REAL,  -- slippage: khoảng GIÁ, dương = khớp xấu hơn giá kích hoạt
        dropped_at TEXT, superseded_by TEXT,  -- superseded_by = signal_id của tín hiệu ngược chiều đã đóng/huỷ lệnh này
        closed_at TEXT, close_price REAL, close_reason TEXT, price_distance REAL,  -- price_distance: khoảng GIÁ có dấu của deal đóng cuối, dương = lãi
        gross_profit REAL, swap REAL, commission REAL, fee REAL, net_profit REAL, balance_after REAL,
        updated_at TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS orders_order_id ON orders (order_id)",
    "CREATE INDEX IF NOT EXISTS orders_position_id ON orders (position_id)",
    "CREATE INDEX IF NOT EXISTS orders_signal_id ON orders (signal_id)",
    """CREATE TABLE IF NOT EXISTS deals (
        deal_id INTEGER PRIMARY KEY,
        position_id INTEGER, order_id INTEGER, client_order_id TEXT, symbol TEXT, side TEXT,
        kind TEXT,                            -- open | close
        volume REAL, execution_price REAL, executed_at TEXT, reason TEXT,
        entry_price REAL,                     -- deal đóng: giá mở của vị thế
        gross_profit REAL, swap REAL, commission REAL, fee REAL, net_profit REAL, balance_after REAL,
        recorded_at TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS deals_position_id ON deals (position_id)",
    """CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        at TEXT NOT NULL, server_at TEXT, kind TEXT NOT NULL,
        signal_id TEXT, client_order_id TEXT, order_id INTEGER, position_id INTEGER, symbol TEXT,
        detail TEXT                           -- JSON
    )""",
    "CREATE INDEX IF NOT EXISTS events_at ON events (at)",
    "CREATE INDEX IF NOT EXISTS events_client_order_id ON events (client_order_id)",
    """CREATE TABLE IF NOT EXISTS snapshots (
        at TEXT PRIMARY KEY, balance REAL, floating_pnl REAL, equity REAL,
        positions INTEGER, pending_orders INTEGER, groups INTEGER
    )""",
    """CREATE VIEW IF NOT EXISTS trades AS
        SELECT o.*, s.strategy, s.timeframe, s.atr, s.valid_from, s.delay_seconds, s.balance AS balance_before,
               s.risk_percent, s.ksl, s.exposure
        FROM orders o LEFT JOIN signals s ON s.signal_id = o.signal_id""",
)

_TRADE_SIDE = {BUY: "BUY", SELL: "SELL"}

_conn: Optional[sqlite3.Connection] = None
_context: dict = {}


# --------------------------------------------------------------------------------------------------
# Tiện ích
# --------------------------------------------------------------------------------------------------

def _iso(epoch_seconds: Optional[float]) -> Optional[str]:
    if epoch_seconds is None:
        return None
    text = datetime.fromtimestamp(epoch_seconds, tz=timezone.utc).isoformat(timespec="milliseconds")
    return text.replace("+00:00", "Z")


def _now() -> str:
    return _iso(time.time())


def _server(ms) -> Optional[str]:
    """Mốc mili-giây của sàn (chỉ còn `OrderReply.server_ms`) -> chuỗi ISO."""
    return _iso(ms / 1000.0) if ms else None


def _at(seconds: Optional[float]) -> Optional[str]:
    """Mốc epoch giây của sàn (không có hoặc 0 -> None) -> chuỗi ISO."""
    return _iso(seconds) if seconds else None


def _number(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _epoch_from_iso(text) -> Optional[float]:
    try:
        parsed = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _side(trade_side) -> Optional[str]:
    if isinstance(trade_side, str):
        return trade_side.upper() or None
    return _TRADE_SIDE.get(trade_side)


def _safe(func):
    """Ghi nhật ký không bao giờ được làm hỏng giao dịch: lỗi chỉ log WARNING. Chưa configure() -> không làm gì."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        if _conn is None:
            return None
        try:
            result = func(*args, **kwargs)
            _conn.commit()
            return result
        except Exception as exc:
            try:
                _conn.rollback()
            except Exception:
                pass
            log_event(_LOGGER, "WARNING", "JOURNAL_WRITE_FAILED", "LOW", component="journal",
                      action=func.__name__, error=exc)
            return None
    return wrapper


def _event(kind: str, *, signal_id=None, client_order_id=None, order_id=None, position_id=None, symbol=None,
           server_at=None, **detail: Any) -> None:
    _conn.execute(
        "INSERT INTO events (at, server_at, kind, signal_id, client_order_id, order_id, position_id, symbol, detail) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (_now(), server_at, kind, signal_id, client_order_id, order_id, position_id, symbol,
         json.dumps(detail, ensure_ascii=False, default=str) if detail else None),
    )


def _update(table: str, where: str, key, **values) -> int:
    columns = ", ".join(f"{name} = ?" for name in values)
    cursor = _conn.execute(f"UPDATE {table} SET {columns} WHERE {where} = ?", (*values.values(), key))
    return cursor.rowcount


def _signal_id_for(signal_ref: str) -> str:
    """signal_ref có thể là khoá nhật ký của tín hiệu (de_signal) hoặc id DE = clientOrderId (từ position_management trở đi) — trả id DE nếu đã biết."""
    row = _conn.execute(
        "SELECT signal_id FROM signals WHERE signal_key = ? OR signal_id = ? LIMIT 1", (signal_ref, signal_ref)
    ).fetchone()
    return row[0] if row and row[0] else signal_ref


def _insert_deal(deal: Deal, *, client_order_id: Optional[str]) -> None:
    detail = deal.close
    _conn.execute(
        "INSERT OR IGNORE INTO deals (deal_id, position_id, order_id, client_order_id, symbol, side, kind, volume, execution_price, "
        "executed_at, reason, entry_price, gross_profit, swap, commission, fee, net_profit, balance_after, recorded_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            deal.deal_id, deal.position_id, deal.order_id, client_order_id, deal.symbol, _side(deal.trade_side),
            "close" if detail is not None else "open",
            deal.volume, deal.execution_price, _at(deal.execution_timestamp), deal.reason,
            detail.entry_price if detail is not None else None,
            detail.gross_profit if detail is not None else None,
            detail.swap if detail is not None else None,
            detail.commission if detail is not None else None,
            detail.fee if detail is not None else None,
            deal.net_profit,  # phần của riêng deal này cộng vào vị thế (deal vào: 0 hoặc hoa hồng của deal vào, tuỳ nền tảng) — cùng con số mà sổ lệnh cộng dồn
            detail.balance_after if detail is not None else None,
            _now(),
        ),
    )


# --------------------------------------------------------------------------------------------------
# Mở / đóng
# --------------------------------------------------------------------------------------------------

def configure(db_path: str, *, account: str, account_id: int, strategies, risk, protection) -> None:
    """Gọi 1 lần lúc khởi động chế độ chạy thật (main.run). Không mở được DB -> log WARNING, OE chạy tiếp không có nhật ký."""
    global _conn, _context
    close()
    try:
        directory = os.path.dirname(db_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        _archive_old_schema(db_path)
        conn = sqlite3.connect(db_path)
        # WAL: đọc/copy/truy vấn file này lúc OE đang ghi mà không chặn nhau.
        conn.execute("PRAGMA journal_mode=WAL")
        for statement in _SCHEMA:
            conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    except Exception as exc:
        log_event(_LOGGER, "WARNING", "JOURNAL_UNAVAILABLE", "LOW", component="journal", path=db_path, error=exc)
        return
    _conn = conn
    _context = {
        "account": account, "account_id": account_id, "strategy": ",".join(strategies),
        # Account chạy nhiều kênh: rủi ro của NHÓM là của TỪNG kênh (signal_received nhận risk_percent của kênh); ở đây chỉ còn tổng T. kSL và kTP từng chân là
        # `protection` chung của account (signal_levels vẫn ghi lại số thật dùng cho từng tín hiệu).
        "risk_percent": None, "total_risk_percent": risk.total_percent, "risk_basis": risk.risk_basis, "ksl": protection.ksl,
        "legs_ktp": json.dumps(list(protection.legs_ktp)),
        "max_concurrent_trades": risk.max_concurrent_trades,
    }


def _archive_old_schema(db_path: str) -> None:
    """File nhật ký của schema khác (cột đã đổi) không ghi tiếp được: đổi tên nó thành `<file>.v<N>` (cùng các file -wal/-shm), để lại làm lưu trữ, cho file mới được tạo. Chưa có file / đúng schema -> không làm gì."""
    if not os.path.exists(db_path):
        return
    conn = sqlite3.connect(db_path)
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()
    if version in (0, SCHEMA_VERSION):
        return
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(db_path + suffix):
            os.replace(db_path + suffix, f"{db_path}.v{version}{suffix}")


def close() -> None:
    global _conn
    if _conn is not None:
        try:
            _conn.close()
        except Exception:
            pass
    _conn = None


# --------------------------------------------------------------------------------------------------
# Vận hành
# --------------------------------------------------------------------------------------------------

@_safe
def run_started(*, account_type: str, symbol_count: int, position_count: int, pending_order_count: int) -> None:
    _event("STARTUP", account_type=account_type, symbol_count=symbol_count, position_count=position_count,
           pending_order_count=pending_order_count, **_context)


@_safe
def connection_lost(error: BaseException) -> None:
    _event("CONNECTION_LOST", error=safe_error(error))


@_safe
def account_snapshot(*, balance: float, floating_pnl: float, positions: int, pending_orders: int, groups: int) -> None:
    """floating_pnl chỉ tính các vị thế của chiến lược này (đúng phạm vi snapshot Discord), không phải mọi vị thế trên tài khoản."""
    _conn.execute(
        "INSERT OR REPLACE INTO snapshots (at, balance, floating_pnl, equity, positions, pending_orders, groups) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (_now(), balance, floating_pnl, balance + floating_pnl, positions, pending_orders, groups),
    )


# --------------------------------------------------------------------------------------------------
# Tín hiệu
# --------------------------------------------------------------------------------------------------

@_safe
def signal_received(signal_key: str, raw: dict, *, strategy: str, symbol: str, timeframe: str, risk_percent: Optional[float] = None,
                    source: Optional[str] = None) -> None:
    """Ghi NGUYÊN dữ liệu DE gửi, trước mọi bước kiểm tra — kể cả HASH rỗng/sai. DE phát lại cùng tín hiệu -> giữ dòng đầu,
    chỉ thêm 1 event duplicate=true."""
    received = time.time()
    valid_from_epoch = _epoch_from_iso(raw.get("valid_from")) if raw.get("valid_from") else None
    expiration = _number(raw.get("expirationTimestamp"))
    cursor = _conn.execute(
        "INSERT OR IGNORE INTO signals (signal_key, signal_id, strategy, symbol, timeframe, bartime, source, side, order_type, "
        "entry_price, atr, valid_from, expires_at, comment, raw_json, "
        "received_at, delay_seconds, risk_percent, risk_basis, ksl, legs_ktp, max_concurrent_trades) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            signal_key, raw.get("clientOrderId"), raw.get("strategy", strategy), raw.get("symbol", symbol),
            raw.get("timeframe", timeframe), raw.get("bartime"), source, _side(raw.get("tradeSide", "")), raw.get("orderType"),
            _number(raw.get("stopPrice")), _number(raw.get("atr")), raw.get("valid_from"),
            _iso(expiration) if expiration else None,
            raw.get("comment"), json.dumps(raw, ensure_ascii=False, sort_keys=True), _iso(received),
            round(received - valid_from_epoch, 3) if valid_from_epoch is not None else None,
            risk_percent if risk_percent is not None else _context.get("risk_percent"), _context.get("risk_basis"), _context.get("ksl"), _context.get("legs_ktp"),
            _context.get("max_concurrent_trades"),
        ),
    )
    _event("SIGNAL_RECEIVED", signal_id=raw.get("clientOrderId") or signal_key, symbol=symbol,
           timeframe=timeframe, duplicate=cursor.rowcount == 0)


@_safe
def signal_levels(signal_id: str, ksl: float, legs_ktp) -> None:
    """kSL và kTP từng leg THỰC SỰ dùng cho tín hiệu này (`protection` chung của account) — DE không còn gửi."""
    _update("signals", "signal_id", signal_id, ksl=ksl, legs_ktp=json.dumps(list(legs_ktp)))


@_safe
def signal_decided(signal_ref: str, decision: str, reason: Optional[str] = None) -> None:
    """Kết luận cuối cho 1 tín hiệu: placed | partial | rejected | skipped (+ lý do)."""
    _conn.execute(
        "UPDATE signals SET decision = ?, reason = ?, decided_at = ? WHERE signal_key = ? OR signal_id = ?",
        (decision, reason, _now(), signal_ref, signal_ref),
    )
    _event(f"SIGNAL_{decision.upper()}", signal_id=_signal_id_for(signal_ref), reason=reason)


@_safe
def exposure_decided(signal_id: str, decision: str, reason: str, *, open_groups: int) -> None:
    """Kết luận của luật vị thế (position_management.decide_exposure). decision="skip" cũng là kết luận cuối của tín hiệu."""
    values = {"exposure": reason, "open_groups": open_groups}
    if decision == "skip":
        values.update(decision="skipped", reason=reason, decided_at=_now())
    _update("signals", "signal_id", signal_id, **values)
    _event("EXPOSURE_DECISION", signal_id=signal_id, decision=decision, reason=reason, open_groups=open_groups)


@_safe
def signal_planned(signal_id: str, plan, symbol_info, *, expected_loss: Optional[float], expected_profit: Optional[float]) -> None:
    """Kết quả position_sizing.calculate_plan cho cả nhóm (số dư, lỗ trên mỗi đơn vị khối lượng, khối lượng...) và thông số symbol lúc đó. Không đo được lỗ đáng tin -> các số phụ thuộc nó là NULL."""
    _update(
        "signals", "signal_id", signal_id,
        broker_symbol=symbol_info.name, balance=plan.balance, risk_amount=plan.risk_amount, stop_loss=plan.stop_loss,
        sl_distance=plan.sl_distance_price, loss_per_volume=plan.loss_per_volume, raw_volume=plan.raw_volume,
        leg_volume=plan.legs[0].volume, legs=len(plan.legs),
        expected_loss=expected_loss, expected_profit=expected_profit, digits=symbol_info.digits,
        min_volume=symbol_info.min_volume, max_volume=symbol_info.max_volume, step_volume=symbol_info.step_volume,
    )
    _event("PLAN_COMPUTED", signal_id=signal_id, symbol=symbol_info.name, balance=plan.balance,
           risk_amount=plan.risk_amount, leg_volume=plan.legs[0].volume, legs=len(plan.legs))


# --------------------------------------------------------------------------------------------------
# Lệnh
# --------------------------------------------------------------------------------------------------

@_safe
def order_sent(request, sent: SentOrder, *, tag: str) -> None:
    """Ngay TRƯỚC khi gửi: `request` = StopOrderRequest/MarketOrderRequest của OE, `sent` = lệnh đúng như lên dây (giá đã làm tròn), `tag` = dấu nền tảng gắn lên lệnh."""
    now = _now()
    _conn.execute(
        "INSERT OR IGNORE INTO orders (client_order_id, signal_id, leg, label, symbol, side, order_type, volume, "
        "entry_price, stop_loss, take_profit, sl_distance, tp_distance, time_in_force, expires_at, risk_amount, comment, "
        "status, sent_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            request.client_order_id, request.group_id, request.leg, tag, request.symbol_name,
            _side(request.trade_side), sent.order_type, sent.volume,
            sent.stop_price, sent.stop_loss, sent.take_profit, sent.stop_loss_distance, sent.take_profit_distance,
            sent.time_in_force, _at(sent.expiration_timestamp), request.risk_amount, request.comment, "SENDING", now, now,
        ),
    )
    _event("ORDER_SENT", signal_id=request.group_id, client_order_id=request.client_order_id, symbol=request.symbol_name,
           volume=sent.volume)


@_safe
def order_answered(client_order_id: str, *, accepted: bool, order_id: Optional[int], response_ms: float,
                   server_ms: Optional[int] = None, error_code: Optional[str] = None,
                   error_description: Optional[str] = None) -> None:
    status = "ACCEPTED" if accepted else "REJECTED"
    now = _now()
    _update("orders", "client_order_id", client_order_id, status=status, order_id=order_id, answered_at=now,
            server_accepted_at=_server(server_ms), response_ms=round(response_ms, 1), error_code=error_code,
            error_description=error_description, updated_at=now)
    _event(f"ORDER_{status}", client_order_id=client_order_id, order_id=order_id, server_at=_server(server_ms),
           response_ms=round(response_ms, 1), error_code=error_code)


@_safe
def order_filled(event: ExecutionEvent, *, fill_price: float, trigger_price: float, slippage: float) -> None:
    """ORDER_FILLED (mở vị thế). `event` = ExecutionEvent của gateway; số liệu OE đã tính (trượt giá, khoảng GIÁ) truyền riêng."""
    order, position = event.order, event.position
    deal = event.deal
    client_order_id = getattr(order, "client_order_id", None) or None  # nền tảng không có mã lệnh khách trên lệnh thì dòng orders nối theo order_id
    if deal is not None:
        _insert_deal(deal, client_order_id=client_order_id)
    filled_at = deal.execution_timestamp if deal is not None else position.server_time
    _update(
        "orders", "order_id", order.order_id,
        status="FILLED", position_id=position.position_id, filled_at=_at(filled_at), fill_price=fill_price,
        trigger_price=trigger_price, slippage=slippage, updated_at=_now(),
    )
    _event("ORDER_FILLED", client_order_id=client_order_id, order_id=order.order_id,
           position_id=position.position_id, server_at=_at(filled_at), fill_price=fill_price,
           slippage=slippage)


def _protection_levels(row) -> tuple:
    """(mức SL, mức TP) của lệnh: giá đã gửi (lệnh STOP gửi mức giá); lệnh MARKET chỉ gửi KHOẢNG CÁCH nên mức = giá khớp -/+ khoảng cách
    (BUY: SL dưới, TP trên; SELL ngược lại). Thiếu số liệu -> None."""
    if row is None:
        return None, None
    stop_loss, take_profit = row["stop_loss"], row["take_profit"]
    fill, side = row["fill_price"], row["side"]
    if fill is not None and side in ("BUY", "SELL"):
        sign = 1 if side == "BUY" else -1
        if stop_loss is None and row["sl_distance"] is not None:
            stop_loss = fill - sign * row["sl_distance"]
        if take_profit is None and row["tp_distance"] is not None:
            take_profit = fill + sign * row["tp_distance"]
    return stop_loss, take_profit


def _close_reason(row, reason: Optional[str], close_price: float) -> str:
    """"Đóng vì sao": nền tảng chỉ báo khi nó biết (`reason` của deal / lịch sử lệnh đóng), phần còn lại suy từ sổ, theo thứ tự:
    1. Lệnh bảo vệ SL/TP do server tạo ("sl_or_tp": cTrader chỉ biết đó là SL hoặc TP) -> stop_loss hoặc take_profit, tuỳ giá đóng gần mức SL
       hay mức TP hơn (mức lấy ở _protection_levels; vẫn thiếu số liệu -> sl_or_tp). Nền tảng biết chắc ("stop_loss" / "take_profit") thì lấy luôn. Xét TRƯỚC đảo chiều:
       vị thế có thể tự chạm SL/TP đúng lúc OE định đóng nó (order_booking.close_and_report coi vị thế đã đóng sẵn là thành công).
    2. Server tự cắt vì thiếu ký quỹ -> stop_out.
    3. Lệnh mà OE đã ghi là đóng để đảo chiều (superseded_by có giá trị) -> reversal.
    4. Còn lại (đóng tay trên nền tảng, --close-all) -> manual_or_other."""
    if reason == "sl_or_tp":
        stop_loss, take_profit = _protection_levels(row)
        if stop_loss is None or take_profit is None:
            return "sl_or_tp"
        return "stop_loss" if abs(close_price - stop_loss) <= abs(close_price - take_profit) else "take_profit"
    if reason in ("stop_loss", "take_profit", "stop_out"):
        return reason
    if row is not None and row["superseded_by"]:
        return "reversal"
    return "manual_or_other"


def _query_one(sql: str, params: tuple):
    """Một dòng kết quả, đọc được theo tên cột."""
    _conn.row_factory = sqlite3.Row
    try:
        return _conn.execute(sql, params).fetchone()
    finally:
        _conn.row_factory = None


def _order_for_close(column: str, key):
    """Dòng orders đủ cột để suy lý do đóng (_close_reason)."""
    return _query_one(
        "SELECT client_order_id, side, fill_price, stop_loss, take_profit, sl_distance, tp_distance, superseded_by "
        f"FROM orders WHERE {column} = ?", (key,))


def _close_order_row(column: str, key, row, *, last: Deal, reason: Optional[str], known: bool, distance: Optional[float], **detail) -> None:
    """Chốt dòng orders của vị thế đã đóng hết: giờ/giá đóng (deal đóng cuối), lý do (`known` False = không tra được -> "unknown"),
    khoảng giá, lãi/lỗ (gộp/swap/hoa hồng/phí cộng từ các deal ĐÓNG; `net_profit` cộng từ MỌI deal của vị thế — cùng con số với sổ lệnh, nên gồm cả phần của deal vào nếu nền tảng tính phí ở đó), số dư sau; + 1 sự kiện POSITION_CLOSED."""
    totals = _query_one(
        "SELECT SUM(CASE WHEN kind = 'close' THEN gross_profit END) AS gross, SUM(CASE WHEN kind = 'close' THEN swap END) AS swap, "
        "SUM(CASE WHEN kind = 'close' THEN commission END) AS commission, SUM(CASE WHEN kind = 'close' THEN fee END) AS fee, "
        "SUM(net_profit) AS net FROM deals WHERE position_id = ?", (last.position_id,))
    reason = _close_reason(row, reason, last.execution_price) if known else "unknown"
    closed_at = _at(last.execution_timestamp)
    _update(
        "orders", column, key,
        status="CLOSED", closed_at=closed_at, close_price=last.execution_price, close_reason=reason, price_distance=distance,
        gross_profit=totals["gross"], swap=totals["swap"], commission=totals["commission"],
        fee=totals["fee"], net_profit=totals["net"],
        balance_after=last.close.balance_after, updated_at=_now(),
    )
    _event("POSITION_CLOSED", client_order_id=row["client_order_id"] if row is not None else None,
           position_id=last.position_id, server_at=closed_at, close_price=last.execution_price, reason=reason,
           net_profit=totals["net"], **detail)


@_safe
def position_closed(event: ExecutionEvent, *, distance: float, is_final_close: bool) -> None:
    """Mỗi deal đóng (kể cả đóng từng phần) -> 1 dòng deals. Đóng hết -> chốt dòng orders (_close_order_row)."""
    position, deal, order = event.position, event.deal, event.order
    _insert_deal(deal, client_order_id=getattr(order, "client_order_id", None) or None)
    if not is_final_close:
        _event("POSITION_PARTIAL_CLOSE", position_id=position.position_id, server_at=_at(deal.execution_timestamp),
               close_price=deal.execution_price, remaining_volume=position.volume)
        return
    row = _order_for_close("position_id", position.position_id)
    _close_order_row("position_id", position.position_id, row, last=deal, reason=deal.reason, known=True, distance=distance)


@_safe
def position_closed_offline(client_order_id: str, deals: list, *, closing_history, distance: Optional[float]) -> None:
    """Vị thế đóng lúc OE không nghe (tắt / mất kết nối): event_listener.resolve_pending hỏi lại sàn mọi deal của vị thế (có ít nhất 1 deal đóng)
    và lịch sử lệnh đã đóng nó (`closing_history`, None nếu không tra được), tự tính khoảng giá như lúc đóng bình thường. Lý do đóng: deal đóng cuối báo sẵn thì lấy, không thì lấy của lịch sử lệnh đóng
    (không có cả hai -> "unknown"). Ghi như position_closed: các deal (deal đã ghi lúc đang nghe thì bỏ qua), rồi chốt
    dòng orders, sự kiện có while_offline. Dòng orders chưa có giá khớp (lệnh cũng khớp lúc OE không nghe) thì lấy giờ/giá khớp từ deal mở."""
    for deal in deals:
        _insert_deal(deal, client_order_id=client_order_id)
    last = max((deal for deal in deals if deal.close is not None), key=lambda deal: deal.execution_timestamp)
    opening = min((deal for deal in deals if deal.close is None), key=lambda deal: deal.execution_timestamp, default=None)
    if opening is not None:
        _conn.execute("UPDATE orders SET position_id = ?, filled_at = ?, fill_price = ? WHERE client_order_id = ? AND fill_price IS NULL",
                      (opening.position_id, _at(opening.execution_timestamp), opening.execution_price, client_order_id))
    row = _order_for_close("client_order_id", client_order_id)
    reason = last.reason or (closing_history.close_reason if closing_history is not None else None)
    _close_order_row("client_order_id", client_order_id, row, last=last, reason=reason, known=last.reason is not None or closing_history is not None, distance=distance, while_offline=True)


@_safe
def order_dropped(order_id: int, status: str, *, server_time: Optional[float] = None) -> None:
    """Lệnh chờ không còn: EXPIRED (hết hạn GTD) hoặc CANCELLED (OE huỷ để đảo chiều, hoặc huỷ tay)."""
    _update("orders", "order_id", order_id, status=status, dropped_at=_at(server_time) or _now(), updated_at=_now())
    _event(f"ORDER_{status}", order_id=order_id, server_at=_at(server_time))


@_safe
def order_rejected_late(order_id: int, error_code: str) -> None:
    _update("orders", "order_id", order_id, status="REJECTED", error_code=error_code, updated_at=_now())
    _event("ORDER_REJECTED_LATE", order_id=order_id, error_code=error_code)


@_safe
def superseded(kind: str, item_id: int, *, by_signal: str) -> None:
    """position_management sắp đóng vị thế (kind="position") / huỷ lệnh chờ (kind="pending_order") này vì tín hiệu ngược chiều `by_signal`."""
    _update("orders", "position_id" if kind == "position" else "order_id", item_id, superseded_by=by_signal)
    _event("REVERSAL_REQUESTED", signal_id=by_signal, **({"position_id": item_id} if kind == "position" else {"order_id": item_id}))


@_safe
def order_reconciled(client_order_id: str, *, order_id: Optional[int], status: str, outcome: str) -> None:
    """Đối soát lúc khởi động / nối lại (event_listener.resolve_pending): lệnh còn dở từ lần chạy trước, hoặc vị thế đã đóng lúc OE không nghe."""
    _update("orders", "client_order_id", client_order_id, status=status, updated_at=_now())
    _event("STARTUP_RECONCILED", client_order_id=client_order_id, order_id=order_id, status=status, outcome=outcome)
