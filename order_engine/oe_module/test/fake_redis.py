"""Redis GIẢ trong RAM cho test: chỉ đủ các lệnh mà engine/redis_connector.py dùng (LedgerConnection bọc FakeRedisClient), trả đúng KIỂU như redis-py thật (decode_responses=True): chuỗi, int, bool, list, dict.

Cố ý nghiêm hơn mức cần để bắt lỗi sớm:
  * lệnh ngoài danh sách -> AttributeError (state_redis mà dùng lệnh mới thì test gãy ngay, không trôi qua âm thầm);
  * giá trị ghi vào được mã hoá như redis-py (int/float -> repr, bool/None/kiểu lạ -> redis.DataError);
  * lệnh vào sai kiểu key -> redis.ResponseError("WRONGTYPE ...") như server thật.

Bơm lỗi (`server.down`, `server.fail(...)`) để mô phỏng mất kết nối, kể cả ca khó nhất: server ĐÃ chạy lệnh nhưng client không nhận được phản hồi (`lost_reply=True`).
Không mô phỏng thời gian, TTL, bộ nhớ hay AOF — những thứ đó chỉ chứng minh được trên Redis thật (xem ctrader/docs/redis_state_6380_de_xuat_2026_10_08.md, pha 3).
"""

import os
from typing import Dict, List, Optional

import redis

_COMMANDS = ("exists", "hexists", "hget", "hmget", "hgetall", "hset", "hsetnx", "hincrbyfloat", "rpush", "lrange", "ping")


def _enc(value) -> str:
    """Như redis.connection.Encoder.encode (rồi decode lại vì decode_responses=True)."""
    if isinstance(value, bool):
        raise redis.DataError("Invalid input of type: 'bool'. Convert to a bytes, string, int or float first.")
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return value
    if isinstance(value, bytes):
        return value.decode()
    raise redis.DataError(f"Invalid input of type: '{type(value).__name__}'. Convert to a bytes, string, int or float first.")


def _span(length: int, start: int, end: int):
    """Chỉ số LRANGE (âm = tính từ cuối, end bao gồm) -> (start, end) đã cắt vào khoảng hợp lệ, hoặc None nếu rỗng."""
    if start < 0:
        start = max(length + start, 0)
    if end < 0:
        end = length + end
    if start > end or start >= length:
        return None
    return start, min(end, length - 1)


class FakeRedisServer:
    def __init__(self):
        self.data: Dict[str, object] = {}  # key -> dict (HASH) | list (LIST)
        self.down = False  # True: mọi lệnh ném redis.ConnectionError (server tắt / đứt mạng), KHÔNG lệnh nào được chạy
        self.log: List[tuple] = []  # [(lệnh, args)] các lệnh ĐÃ chạy, theo thứ tự (kể cả trong pipeline)
        self._faults: List[dict] = []

    # ---- bơm lỗi ----
    def fail(self, command: str, *, after: int = 0, times: int = 1, lost_reply: bool = False, exc: Optional[Exception] = None) -> None:
        """Lần gọi thứ (after+1) của `command` (và `times`-1 lần liền sau) ném `exc` (mặc định redis.ConnectionError).
        lost_reply=False: lệnh KHÔNG được chạy. lost_reply=True: lệnh ĐÃ chạy xong rồi mới ném lỗi (server làm xong, client không nhận được trả lời)."""
        self._faults.append({"command": command, "skip": after, "left": times, "lost_reply": lost_reply,
                             "exc": exc if exc is not None else redis.ConnectionError("injected: connection lost")})

    def _take_fault(self, command: str) -> Optional[dict]:
        for fault in self._faults:
            if fault["command"] != command or fault["left"] <= 0:
                continue
            if fault["skip"] > 0:
                fault["skip"] -= 1
                return None
            fault["left"] -= 1
            return fault
        return None

    # ---- đọc nội dung để test khẳng định ----
    def keys(self) -> List[str]:
        return sorted(self.data)

    def hash(self, key: str) -> Dict[str, str]:
        value = self.data.get(key, {})
        assert isinstance(value, dict), f"{key} is not a HASH"
        return dict(value)

    def items(self, key: str) -> List[str]:
        value = self.data.get(key, [])
        assert isinstance(value, list), f"{key} is not a LIST"
        return list(value)

    def commands(self, *names: str) -> List[str]:
        """Tên các lệnh đã chạy (lọc theo `names` nếu có), theo thứ tự."""
        return [name for name, _ in self.log if not names or name in names]

    # ---- thực thi ----
    def execute(self, command: str, *args, **kwargs):
        if self.down:
            raise redis.ConnectionError("injected: server down")
        fault = self._take_fault(command)
        if fault is not None and not fault["lost_reply"]:
            raise fault["exc"]
        result = getattr(self, "_cmd_" + command)(*args, **kwargs)
        self.log.append((command, args))
        if fault is not None:
            raise fault["exc"]
        return result

    def _hash(self, key: str, *, create: bool = False) -> dict:
        value = self.data.get(key)
        if value is None:
            if not create:
                return {}
            value = self.data[key] = {}
        if not isinstance(value, dict):
            raise redis.ResponseError("WRONGTYPE Operation against a key holding the wrong kind of value")
        return value

    def _list(self, key: str, *, create: bool = False) -> list:
        value = self.data.get(key)
        if value is None:
            if not create:
                return []
            value = self.data[key] = []
        if not isinstance(value, list):
            raise redis.ResponseError("WRONGTYPE Operation against a key holding the wrong kind of value")
        return value

    def _cmd_ping(self):
        return True

    def _cmd_exists(self, *keys):
        return sum(1 for key in keys if key in self.data)

    def _cmd_hexists(self, key, field):
        return _enc(field) in self._hash(key)

    def _cmd_hget(self, key, field):
        return self._hash(key).get(_enc(field))

    def _cmd_hmget(self, key, fields, *more):
        names = list(fields) + list(more)
        h = self._hash(key)
        return [h.get(_enc(name)) for name in names]

    def _cmd_hgetall(self, key):
        return dict(self._hash(key))

    def _cmd_hset(self, key, field=None, value=None, mapping=None, items=None):
        pairs = []
        if field is not None or value is not None:
            pairs.append((field, value))
        if mapping:
            pairs += list(mapping.items())
        if items:
            pairs += list(items)
        if not pairs:
            raise redis.DataError("'hset' with no key value pairs")
        encoded = [(_enc(f), _enc(v)) for f, v in pairs]  # mã hoá hết TRƯỚC khi ghi: lỗi kiểu thì không ghi nửa chừng
        h = self._hash(key, create=True)
        added = 0
        for f, v in encoded:
            added += f not in h
            h[f] = v
        return added

    def _cmd_hsetnx(self, key, field, value):
        f, v = _enc(field), _enc(value)
        h = self._hash(key, create=True)
        if f in h:
            return 0
        h[f] = v
        return 1

    def _cmd_hincrbyfloat(self, key, field, amount):
        h = self._hash(key, create=True)
        f = _enc(field)
        try:
            new = float(h.get(f, "0")) + float(amount)
        except ValueError:
            raise redis.ResponseError("ERR hash value is not a float") from None
        text = repr(new)
        h[f] = text[:-2] if text.endswith(".0") else text
        return new

    def _cmd_rpush(self, key, *values):
        encoded = [_enc(v) for v in values]
        items = self._list(key, create=True)
        items.extend(encoded)
        return len(items)

    def _cmd_lrange(self, key, start, end):
        items = self._list(key)
        span = _span(len(items), start, end)
        return [] if span is None else items[span[0]:span[1] + 1]


class FakePipeline:
    """pipeline(transaction=False): lệnh xếp hàng, execute() chạy hết rồi trả danh sách kết quả; lỗi đầu tiên được ném SAU khi chạy xong cả lô (như redis-py)."""

    def __init__(self, server: FakeRedisServer):
        self._server = server
        self._queued: List[tuple] = []

    def __getattr__(self, name):
        if name not in _COMMANDS:
            raise AttributeError(name)

        def queue(*args, **kwargs):
            self._queued.append((name, args, kwargs))
            return self
        return queue

    def execute(self, raise_on_error: bool = True):
        queued, self._queued = self._queued, []
        results, first_error = [], None
        for name, args, kwargs in queued:
            try:
                results.append(self._server.execute(name, *args, **kwargs))
            except redis.RedisError as exc:
                results.append(exc)
                first_error = first_error or exc
        if first_error is not None and raise_on_error:
            raise first_error
        return results


class FakeRedisClient:
    """Bề mặt của redis.Redis mà state_redis dùng."""

    def __init__(self, server: FakeRedisServer):
        self.server = server
        self.closed = False

    def pipeline(self, transaction: bool = True) -> FakePipeline:
        return FakePipeline(self.server)

    def close(self) -> None:
        self.closed = True

    def __getattr__(self, name):
        if name not in _COMMANDS:
            raise AttributeError(name)
        return lambda *args, **kwargs: self.server.execute(name, *args, **kwargs)


# ----------------------------------------------------------------------------------------------
# Sổ lệnh trên Redis giả cho test — không test nào nối Redis thật (conftest gắn `fake_redis_factory` cho mọi test của lõi và hai nhánh)
# ----------------------------------------------------------------------------------------------

_SERVERS: Dict[object, FakeRedisServer] = {}  # (host, port, db) hoặc đường dẫn "file state" -> server giả (mở lại cùng khoá = cùng dữ liệu)


def fake_redis_factory(**kwargs):
    """Thay cho `redis.Redis(...)`: client giả trên server giả theo (host, port, db); cùng địa chỉ thì cùng dữ liệu."""
    return FakeRedisClient(_SERVERS.setdefault((kwargs.get("host"), kwargs.get("port"), kwargs.get("db")), FakeRedisServer()))


def redis_backed_state_store(db_path: str):
    """Sổ lệnh cho test (thay cho StateStore(db_path) cũ): cùng đường dẫn thì cùng dữ liệu (test 'restart' mở lại kho)."""
    from engine.redis_connector import LedgerConnection
    from engine.state_redis import RedisStateStore

    server = _SERVERS.setdefault(os.path.abspath(db_path), FakeRedisServer())

    class _SuiteStore(RedisStateStore):
        def check_ready(self, *, initialize: bool = False) -> bool:
            return False  # test cũ không chạy `--init-state`; thẻ META có test riêng (test_state_redis.py)

        def _lists(self):
            # Bộ test cũ dùng đủ loại (symbol, khung) mà không khai trước: lấy MỌI LIST đang có trong server giả thay vì suy từ config (production suy từ instruments, không SCAN).
            return [key for key, value in server.data.items() if isinstance(value, list) and key.startswith("L_OE_ACC1_")]

    return _SuiteStore(LedgerConnection(FakeRedisClient(server)), orders_pattern="L_OE_ACC1_{STRATEGY}_{SYMBOL}_{TF}", meta_key="L_OE_ACC1_META", scan_depth=50, account_id=123)


def reset_servers() -> None:
    _SERVERS.clear()
    _DE_CARDS.clear()


# ----------------------------------------------------------------------------------------------
# Phía TÍN HIỆU của DE (khác sổ phiếu ở trên): kết nối tín hiệu giả, hộp thư Pub/Sub giả và một tín hiệu combo mẫu
# ----------------------------------------------------------------------------------------------

_DE_CARDS: Dict[str, Dict[str, str]] = {}  # tên HASH `L_DE_{STRATEGY}_{SYMBOL}_{TF}:{mốc}` -> thẻ tín hiệu, như db0 của Redis DE; channel_message ghi vào đây, reset_servers xoá


class FakeSignalConnection:
    """Kết nối tín hiệu GIẢ, cùng giao diện với engine.redis_connector.SignalConnection ở phần OE còn dùng: `close()` và `hash_all(key)` (đọc thẻ của tín hiệu). `reads` ghi lại các key đã đọc."""

    def __init__(self, cards=None):
        self.closed = False
        self.cards = _DE_CARDS if cards is None else cards
        self.reads = []

    def hash_all(self, key):
        self.reads.append(key)
        return dict(self.cards.get(key, {}))

    def close(self):
        self.closed = True


class FakeSubscription:
    """Đang nghe hộp thư GIẢ, cùng giao diện với redis_connector.Subscription. `queued`: các message dạng dict như redis-py trả (xem channel_message)."""

    def __init__(self, queued):
        self._queued = list(queued)
        self.closed = False

    def next_message(self, timeout):
        from engine.redis_connector import Message
        if not self._queued:
            return None
        message = self._queued.pop(0)
        if message.get("type") != "message":
            return None
        return Message(channel=message.get("channel"), data=message.get("data"))

    def close(self):
        self.closed = True


GROUP_ID = "combo:H1:US30:20261001T040000Z"
SIGNAL_CHANNEL = "L_CHANNEL_COMBO_US30_H1"  # tên KÊNH Pub/Sub


def de_hash(side="SELL"):
    """Nội dung tín hiệu combo đúng dạng DE gửi (message kênh == HASH): KHÔNG có stopLoss/takeProfit/ksl/ktp (DE đã bỏ)."""
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    return {
        "symbol": "US30", "timeframe": "H1", "strategy": "combo", "bartime": "2026-10-01T04:00:00Z",
        "tradeSide": side, "orderType": "STOP", "stopPrice": "51712.7", "atr": "85.32",
        "valid_from": (now - timedelta(seconds=60)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expirationTimestamp": str(int(now.timestamp()) + 3600), "clientOrderId": GROUP_ID,
        "comment": "integration test",
    }


def card_stamp(payload):
    """Mốc "YYYY-MM-DD HH:MM:SS" (giờ MỞ nến) của một tín hiệu, suy từ `bartime` ISO của nó."""
    from datetime import datetime
    return datetime.strptime(payload["bartime"], "%Y-%m-%dT%H:%M:%SZ").strftime("%Y-%m-%d %H:%M:%S")


def channel_message(payload, channel=SIGNAL_CHANNEL):
    """Message Pub/Sub trên kênh của tổ hợp, đúng hợp đồng DE: data CHỈ là mốc của tín hiệu. `payload` (dict các field của thẻ) được ghi vào thẻ
    `L_DE_{STRATEGY}_{SYMBOL}_{TF}:{mốc}` của Redis giả — chiến lược, mã và khung lấy từ TÊN KÊNH `L_CHANNEL_{STRATEGY}_{SYMBOL}_{TF}` như production (quy tắc của DE từ 2026-11-20).
    `payload` không phải dict (chuỗi hỏng...) thì giữ nguyên làm data."""
    if not isinstance(payload, dict):
        return {"type": "message", "pattern": None, "channel": channel, "data": payload}
    stamp = card_stamp(payload)
    _DE_CARDS[f"L_DE_{channel.split('_', 2)[2]}:{stamp}"] = {key: str(value) for key, value in payload.items()}
    return {"type": "message", "pattern": None, "channel": channel, "data": stamp}


def signal_feed(config, queued, spec=None, signals=None):
    """SignalFeed với các kênh đúng như de_signal.subscribe tạo, nhưng hộp thư và kết nối đọc thẻ là bản giả."""
    from engine import de_signal
    return de_signal.new_feed(FakeSubscription(queued), config, spec, signals=signals or FakeSignalConnection())  # spec=None: mọi kênh của account
